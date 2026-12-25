#!/usr/bin/env python3
"""Tests for radio_web.py — the Radio Studio API (QR-22, QR-25, #131–#136, #143): a real server on
an ephemeral port over a fixture vault, store, HOME (today's sessions) and config dir (the key),
the story refresh runs in its fake mode; no network, never the real key."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import model_api_test  # noqa: E402
import radio_web  # noqa: E402
import story  # noqa: E402
import story_test  # noqa: E402

KEY_TAIL = "…abcd"        # the fixture's key ends in abcd

# The projects file lives in the vault (QR-24); the fixture vault gets this copy.
PROJECTS_JSON = {'v': 1,
                 'note': "Radio's projects (QR-8, QR-24): briefing notes, vault folders, repos, concept note; `active` defaults to "
                         'true.',
                 'projects': {'sampleidle': {'name': 'SampleIdle',
                                           'notes': ['01_Projects/SampleIdle/08 - *.md'],
                                           'folders': ['01_Projects/SampleIdle'],
                                           'repos': ['sampleidle'],
                                           'concept': ['01_Projects/SampleIdle/00 - *.md']},
                              'sampletwo': {'name': 'SampleTwo',
                                             'notes': ['01_Projects/SampleTwo/28 - *.md', '01_Projects/SampleThree/Plans/00 - *.md'],
                                             'folders': ['01_Projects/SampleTwo', '01_Projects/SampleThree'],
                                             'repos': ['sampletwo', 'sample-repo'],
                                             'concept': ['01_Projects/SampleTwo/00 - *.md']},
                              'sampleapp': {'name': 'SampleApp',
                                          'notes': ['01_Projects/SampleApp/13 - *.md'],
                                          'folders': ['01_Projects/SampleApp'],
                                          'repos': ['sampleapp', 'sampleapp-screen'],
                                          'concept': ['01_Projects/SampleApp/00 - *.md']},
                              'samplepartner': {'name': 'SamplePartner',
                                          'notes': ['01_Projects/Partners/SampleCo/SampleProj/21 - *.md',
                                                    '01_Projects/Partners/SampleCo/SampleSub/00 - *.md'],
                                          'folders': ['01_Projects/Partners/SampleCo'],
                                          'repos': [],
                                          'concept': ['01_Projects/Partners/SampleCo/SampleProj/00 - *.md']},
                              'sampletool': {'name': 'SampleTool',
                                             'notes': ['01_Projects/SampleTool/15 - *.md'],
                                             'folders': ['01_Projects/SampleTool'],
                                             'repos': ['sampletool'],
                                             'concept': ['01_Projects/SampleTool/00 - *.md']}}}


def git(cwd, *args, env=None):
    e = dict(os.environ)
    e.update({"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
              "GIT_COMMITTER_EMAIL": "t@t"})
    e.update(env or {})
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=e, check=True,
                          capture_output=True, text=True).stdout


# ── a fixture: a git vault + repos + today's sessions, "now" = 14:00 KST ────

NOW = datetime(2026, 10, 17, 5, 0, tzinfo=timezone.utc)       # 14:00 KST
GATE_NOTE = "01_Projects/SampleApp/57 - SAMPLE Gate Wired In (Build Log, 2026-10-17).md"
MERGE = "Merge sample-v0.6-wire: the sample gate wired in"


class Fixture:
    """A vault and repos with things git and the notes say happened today that no session did, and one SampleApp
    session whose transcript says what it did."""

    def __init__(self, root):
        self.root = root
        self.home = root / "home"
        self.vault = self.home / "vault"
        self.memory = root / "memory"
        self.store_root = root / "store"
        self.config = root / "config"
        for p in (self.vault / "06_Metadata", self.memory, self.home / "nonvis"):
            p.mkdir(parents=True)
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(PROJECTS_JSON, indent=2))
        git(self.vault, "init", "-q", "-b", "main")
        self.note("01_Projects/SampleApp/13 - Briefing — Where SampleApp Is (rolling).md",
                  "---\nsummary: \"SampleApp's briefing\"\n---\n# S\n\n## §3 Owed\n- BRIEFING-OWED-ROW\n", NOW - timedelta(days=3))
        self.note(GATE_NOTE, "---\nsummary: \"The gate merged; 31 tests green\"\n---\n# G\n\nTests: 31 green.\n",
                  NOW - timedelta(days=1))
        self.note("01_Projects/SampleApp/58 - Rooms (Design, 2026-10-17).md",
                  "---\nsummary: \"rooms\"\n---\n# R\n\nRuled: ZEBRA-NOTE-DIFF.\n", NOW - timedelta(hours=2))  # git only
        self.note("01_Projects/SampleIdle/08 - Briefing — Where SampleIdle Is (rolling).md", "# M\n", NOW - timedelta(days=3))
        self.repo("sampleapp", [("old sampleapp work", "2026-10-10T00:00:00Z"),
                              ("GIT-ONLY-COMMIT: nobody's session made this", "2026-10-17T00:20:00Z"),
                              (MERGE, "2026-10-17T00:40:00Z")])
        self.repo("sampleapp-screen", [("SAMPLE gate candidate", "2026-10-17T00:39:00Z")])
        self.repo("sampleidle", [("old sampleidle work", "2026-10-10T00:00:00Z")])
        self.keep = {k: os.environ.get(k) for k in ("HOME", "QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE")}
        os.environ.update(HOME=str(self.home), QUORUM_CONFIG_DIR=str(self.config))
        os.environ.pop("QUORUM_MODEL_FAKE", None)
        model_api.save_key("sk-ant-SAMPLE-abcd")                # a made-up key, shorter than a real one
        story._REPO_OF.clear()
        # Today's one SampleApp session, run inside the repo.
        repo = self.home / "nonvis" / "sampleapp"
        t = self.transcript = story_test.Transcript(
            self.home / ".claude" / "projects" / "".join("-" if c in "/." else c for c in str(repo))
            / "5e551000-0000-0000-0000-0000000000aa.jsonl", repo)
        t.prompt("put the safety check first, ahead of everything else; keep it simple", story_test.ts(0, 30))
        t.say("Wiring the gate in, then I'll merge and log the walk.", story_test.ts(0, 31))
        tid = t.tool("Bash", {"command": 'git commit -m "%s"' % MERGE}, story_test.ts(0, 40))
        t.result(tid, "[main %s] %s\n 3 files changed" % (self.sha("sampleapp", MERGE), MERGE), story_test.ts(0, 40, 5))
        t.tool("Write", {"file_path": str(self.vault / GATE_NOTE), "content": "x"}, story_test.ts(0, 45))
        (self.vault / GATE_NOTE).write_text("---\nsummary: \"The gate merged; 31 tests green\"\n---\n# G\n\nTests: 31 green.\n"
                                            "Walked on main at 09:45.\n")
        tid = t.tool("Bash", {"command": "git push"}, story_test.ts(0, 50))
        t.result(tid, "To github.com:nonvis/sampleapp.git\n   1111111..2222222  main -> main", story_test.ts(0, 50, 5))
        t.say("Done: merged, walked and logged.", story_test.ts(0, 55))

    def restore(self):
        for k, v in self.keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def note(self, rel, text, when):
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        self.commit(when.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def commit(self, when):
        git(self.vault, "add", "-A")
        git(self.vault, "commit", "-q", "--allow-empty", "-m", "notes",
            env={"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})

    def repo(self, name, commits):
        r = self.home / "nonvis" / name
        r.mkdir()
        git(r, "init", "-q", "-b", "main")
        for i, c in enumerate(commits):
            subject, when = c[0], c[1]
            f = r / ("src/f%d.txt" % i)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(subject + "\n")
            git(r, "add", ".")
            git(r, "commit", "-q", "-m", subject, env={"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})

    def sha(self, repo, subject):
        for line in git(self.home / "nonvis" / repo, "log", "--format=%h %s").splitlines():
            if line.split(" ", 1)[1] == subject:
                return line.split(" ", 1)[0]

    def env(self):
        return {"HOME": str(self.home), "QUORUM_VAULT": str(self.vault), "QUORUM_MEMORY": str(self.memory),
                "QUORUM_RADIO_NOW": NOW.isoformat(), "QUORUM_RADIO_STORE": str(self.store_root),
                "QUORUM_CONFIG_DIR": str(self.config)}


class WebCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.fx = Fixture(root)
        git(cls.fx.vault, "add", "-A")
        git(cls.fx.vault, "commit", "-qm", "projects", "--allow-empty")
        dist = root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<!doctype html><title>Radio</title>")
        (dist / "assets" / "app.js").write_text("console.log(1)")
        (root / "outside.json").write_text("{}")              # beside dist, never served
        cls.app = radio_web.App(vault=cls.fx.vault, store_root=cls.fx.store_root, roots=[cls.fx.home / "nonvis"],
                                fake=True, env=cls.fx.env(), dist=dist)
        cls.server = radio_web.make_server(cls.app, "127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.fx.restore()
        cls.tmp.cleanup()

    def req(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=60) as resp:
                return resp.status, dict(resp.headers), resp.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, dict(e.headers), e.read()

    def j(self, method, path, body=None, **kw):
        s, h, b = self.req(method, path, body, **kw)
        return s, json.loads(b or b"null")

    def events(self, job):
        s, h, b = self.req("GET", "/api/jobs/%s/events" % job)
        self.assertEqual(s, 200)
        self.assertIn("text/event-stream", h.get("Content-Type", ""))
        return [json.loads(x[6:]) for x in b.decode().split("\n") if x.startswith("data: ")]

    def refresh(self, body):
        s, o = self.j("POST", "/api/stories/refresh", body)
        self.assertEqual(s, 202, o)
        ev = self.events(o["job"])
        return o["job"], ev

    # ── health, static ─────────────────────────────────────────────────────

    def test_health(self):
        s, o = self.j("GET", "/api/health")
        self.assertEqual(s, 200)
        self.assertTrue(o["ok"])
        self.assertTrue(o["fake"])
        self.assertEqual((o["agent"], o["stopped"]), ({"present": True}, None))
        self.assertNotIn('claude', o)          # health has no claude check (#131)

    def test_health_carries_no_voice(self):
        """#143: the voice install went with the recap; health says nothing of it."""
        o = self.j("GET", "/api/health")[1]
        self.assertEqual(set(o), {"ok", "fake", "agent", "stopped", "vault", "store", "running"})

    def test_the_built_app_is_served_with_a_spa_fallback(self):
        s, h, b = self.req("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn(b"<title>Radio</title>", b)
        s, h, b = self.req("GET", "/assets/app.js")
        self.assertEqual(s, 200)
        self.assertIn("javascript", h["Content-Type"])
        s, h, b = self.req("GET", "/episodes/some-id")
        self.assertEqual((s, b"<title>Radio</title>" in b), (200, True))
        s, h, b = self.req("GET", "/assets/../../outside.json")
        self.assertNotEqual(s, 200)

    def test_an_unknown_api_path_is_404_json(self):
        s, o = self.j("GET", "/api/nope")
        self.assertEqual(s, 404)
        self.assertIn("error", o)

    def test_the_recap_endpoints_are_gone(self):
        """#143: the episodes, their feedback, the roles and generate answer as any path that never was."""
        for m, p, body in (("GET", "/api/episodes", None), ("GET", "/api/episodes/x", None), ("DELETE", "/api/episodes/x", None),
                           ("POST", "/api/episodes/x/keep", {"kept": True}), ("GET", "/api/episodes/x/script.md", None),
                           ("GET", "/api/episodes/x/audio", None), ("GET", "/api/episodes/x/feedback", None),
                           ("POST", "/api/episodes/x/feedback", {"target": "line", "n": 0, "vote": "up"}),
                           ("DELETE", "/api/episodes/x/feedback/f1", None), ("GET", "/api/roles", None),
                           ("GET", "/api/roles/host", None), ("PUT", "/api/roles/host", {"text": "x"}),
                           ("POST", "/api/generate", {"project": "nope"})):
            with self.subTest(path="%s %s" % (m, p)):
                s, o = self.j(m, p, body)
                self.assertEqual((s, o.get("error")), (404, "no such API: %s %s" % (m, p)))

    def test_what_stays_answers(self):
        for p in ("health", "stories?project=sampleapp", "stories/overview", "trend?project=sampleapp", "terms?project=sampleapp",
                  "projects", "agent", "jobs"):
            with self.subTest(path=p):
                self.assertEqual(self.j("GET", "/api/" + p)[0], 200)

    # ── the walls ──────────────────────────────────────────────────────────

    def test_a_foreign_origin_is_refused(self):
        s, o = self.j("POST", "/api/stories/refresh", {"project": "sampleapp"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(s, 403)

    def test_a_foreign_host_header_is_refused(self):
        s, o = self.j("GET", "/api/health", headers={"Host": "evil.example"})
        self.assertEqual(s, 403)

    def test_the_vite_dev_origin_is_allowed(self):
        s, o = self.j("GET", "/api/health", headers={"Origin": "http://localhost:5173"})
        self.assertEqual(s, 200)

    # ── projects ───────────────────────────────────────────────────────────

    def test_projects_list_check_and_toggle(self):
        s, o = self.j("GET", "/api/projects")
        self.assertEqual(s, 200)
        ids = [p["id"] for p in o["projects"]]
        self.assertIn("sampleapp", ids)
        self.assertTrue(all("active" in p for p in o["projects"]))
        s, c = self.j("POST", "/api/projects/check", {"id": "sampleapp", "name": "S", "notes": ["01_Projects/SampleApp/13 - *.md"],
                                                       "folders": ["01_Projects/SampleApp"], "repos": [], "concept": []})
        self.assertEqual(s, 200)
        self.assertTrue(any("already exists" in e for e in c["errors"]))
        s, r = self.j("PATCH", "/api/projects/sampleidle", {"active": False})
        self.assertEqual(s, 200, r)
        self.assertFalse(next(p for p in self.j("GET", "/api/projects")[1]["projects"] if p["id"] == "sampleidle")["active"])
        self.j("PATCH", "/api/projects/sampleidle", {"active": True})
        s, r = self.j("PATCH", "/api/projects/nope", {"active": True})
        self.assertEqual(s, 404)

    def test_candidates_and_derive(self):
        s, o = self.j("GET", "/api/projects/candidates")
        self.assertEqual(s, 200)
        self.assertIn("repos", o)
        self.assertNotIn("01_Projects/SampleApp", o["folders"])            # taken
        s, d = self.j("POST", "/api/projects/derive", {"folder": "01_Projects/SampleApp"})
        self.assertEqual(s, 200, d)
        self.assertEqual(d["spec"]["id"], "sampleapp")
        self.assertTrue(any("already" in e for e in d["check"]["errors"]))
        self.assertEqual(self.j("POST", "/api/projects/derive", {})[0], 400)

    def test_adding_a_project_with_errors_is_400_with_the_errors(self):
        s, o = self.j("POST", "/api/projects", {"id": "x", "name": "X", "notes": ["01_Projects/X/*.md"],
                                                 "folders": ["01_Projects/X"], "repos": [], "concept": []})
        self.assertEqual(s, 400)
        self.assertTrue(o["errors"])

    # ── stories (#133, #134) ───────────────────────────────────────────────

    def test_stories_read_then_refresh_as_a_job(self):
        for f in (self.fx.store_root / "stories").rglob("*.json"):
            f.unlink()
        s, v = self.j("GET", "/api/stories?project=sampleapp")
        self.assertEqual(s, 200, v)
        self.assertEqual(set(v), {"project", "name", "day", "sessions", "telling", "spend", "agent"})
        self.assertEqual((v["project"], v["name"], v["day"], v["telling"]), ("sampleapp", "SampleApp", "2026-10-17", None))
        self.assertEqual(set(v["spend"]), {"month", "usd", "cap_usd"})
        self.assertEqual((v["spend"]["cap_usd"], v["agent"]), (40.0, {"present": True}))
        [sess] = v["sessions"]
        self.assertEqual(set(sess), {"id", "short", "started", "last", "live", "first_prompt", "cwd", "checked_at",
                                     "last_check_usd", "pending", "story"})
        self.assertEqual((sess["short"], sess["story"], sess["checked_at"], sess["last_check_usd"]),
                         ("5e551000", None, None, None))
        self.assertTrue(sess["first_prompt"].startswith("put the safety check first"))
        self.assertGreater(sess["pending"], 0)
        job, ev = self.refresh({"project": "sampleapp"})
        kinds = [e["event"] for e in ev]
        self.assertEqual((kinds[0], kinds[-2], kinds[-1]), ("started", "done", "exit"))
        self.assertEqual((ev[0]["kind"], ev[0]["project"], ev[-1]["code"]), ("story", "sampleapp", 0))
        [se] = [e for e in ev if e["event"] == "session"]
        self.assertEqual((se["id"], se["changed"], se["cost_usd"]), (sess["id"], True, 0.0))
        self.assertEqual(set(se["added"]), {"decisions", "outputs"})
        self.assertEqual([(e["told"], e["cost_usd"]) for e in ev if e["event"] == "day"], [(True, 0.0)])     # the project's day, after its sessions
        self.assertEqual(kinds.index("day"), len(kinds) - 4)                                                 # its line and the job's two ends after it
        t = self.j("GET", "/api/stories?project=sampleapp")[1]["telling"]
        self.assertEqual(set(t), {"day", "standing", "waiting", "next", "sessions", "told_at", "model", "cost_usd", "stale", "unread", "tells_today"})
        self.assertEqual((t["day"], t["stale"], t["unread"], t["tells_today"], [x["sessions"] for x in t["waiting"]]), ("2026-10-17", False, 0, False, [[sess["id"]]]))
        self.assertEqual(self.j("GET", "/api/stories?project=sampleapp&day=2026-10-17")[1]["telling"], t)
        self.assertIn("story", [j["kind"] for j in self.j("GET", "/api/jobs")[1]["jobs"]])
        [sess] = self.j("GET", "/api/stories?project=sampleapp")[1]["sessions"]
        st = sess["story"]
        self.assertEqual(set(st), {"big_picture", "now", "headline", "route", "decisions", "outputs", "open"})
        self.assertEqual((st["headline"], st["route"]), ("fake headline", [{"label": "fake label", "state": "done"}]))
        self.assertEqual(sess["pending"], 0)
        self.assertEqual(sess["last_check_usd"], 0.0)
        self.assertTrue(all(set(o) == {"kind", "text", "ref", "at", "new"} for o in st["outputs"]))
        self.assertTrue(all(set(d) == {"text", "by", "quote", "at", "new"} for d in st["decisions"]))
        job, ev = self.refresh({"project": "sampleapp", "session": sess["id"]})
        self.assertEqual([e for e in ev if e["event"] == "session"][0]["changed"], False)   # nothing new: no call
        self.assertNotIn("day", [e["event"] for e in ev])                                   # and one session's Refresh does not tell the day

    def test_stories_refusals(self):
        for q in ("", "?project=nope", "?project=samplepartner-x"):
            s, o = self.j("GET", "/api/stories" + q)
            self.assertEqual((s, set(o)), (400, {"error"}), q)
        self.j("PATCH", "/api/projects/sampleidle", {"active": False})
        try:
            self.assertEqual(self.j("GET", "/api/stories?project=sampleidle")[0], 400)          # inactive
            self.assertEqual(self.j("POST", "/api/stories/refresh", {"project": "sampleidle"})[0], 400)
        finally:
            self.j("PATCH", "/api/projects/sampleidle", {"active": True})
        self.assertEqual(self.j("POST", "/api/stories/refresh", {"project": "nope"})[0], 400)
        self.assertEqual(self.j("POST", "/api/stories/refresh", {"project": "sampleapp", "session": "../x"})[0], 400)

    def test_the_overview_and_an_earlier_day(self):
        s, v = self.j("GET", "/api/stories/overview")
        self.assertEqual(s, 200, v)
        self.assertEqual(set(v), {"today", "now", "days", "projects"})
        self.assertEqual((v["today"], len(v["days"]), v["days"][-1]), ("2026-10-17", 14, "2026-10-17"))
        app = next(p for p in v["projects"] if p["id"] == "sampleapp")
        self.assertEqual(set(app), {"id", "name", "cells", "today"})
        self.assertEqual((len(app["cells"]), set(app["today"])), (14, {"sessions", "live"}))
        self.assertGreaterEqual(app["today"]["sessions"], 1)
        s, v = self.j("GET", "/api/stories?project=sampleapp&day=2026-10-16")
        self.assertEqual((s, v.get("day"), v.get("sessions")), (200, "2026-10-16", []), v)
        self.assertEqual(set(v), {"project", "name", "day", "sessions", "telling", "spend", "agent"})
        for bad in ("2026-10-01", "2026-10-18", "nope"):
            s, o = self.j("GET", "/api/stories?project=sampleapp&day=" + bad)
            self.assertEqual((s, set(o)), (400, {"error"}), bad)

    def test_one_job_at_a_time(self):
        job = self.app._start("story", "sampleapp", [sys.executable, "-c", "import time; time.sleep(20)"])
        try:
            s, o = self.j("POST", "/api/stories/refresh", {"project": "sampleapp"})
            self.assertEqual((s, set(o)), (409, {"error"}))
            running = self.j("GET", "/api/health")[1]["running"]
            self.assertEqual([(r["kind"], r["project"], r["done"]) for r in running], [("story", "sampleapp", False)])
            self.assertTrue({"id", "kind", "project", "started", "done"} <= set(running[0]))
        finally:
            self.j("POST", "/api/jobs/%s/cancel" % job.id)

    # ── trend (#140): the last 7 days ($0), the week told in one call ─────────

    def test_trend_days_then_the_week_told_once_and_kept(self):
        for f in (self.fx.store_root / "stories").rglob("*.json"):
            f.unlink()
        shutil.rmtree(self.fx.store_root / "trends", ignore_errors=True)
        s, v = self.j("GET", "/api/trend?project=sampleapp")
        self.assertEqual(s, 200, v)
        self.assertEqual(set(v), {"project", "name", "days", "trend", "stale", "cost_usd"})
        self.assertEqual((v["project"], v["name"], v["trend"], v["stale"], v["cost_usd"]), ("sampleapp", "SampleApp", None, False, 0.0))
        self.assertEqual([d["day"] for d in v["days"]], ["2026-10-%02d" % n for n in range(11, 18)])
        self.assertFalse(any(d["has_story"] for d in v["days"]))
        s, o = self.j("POST", "/api/trend", {"project": "sampleapp"})
        self.assertEqual((s, set(o)), (400, {"error"}))                  # nothing kept yet: nothing to tell
        self.assertIn("no story is kept", o["error"])
        job, ev = self.refresh({"project": "sampleapp"})
        self.assertEqual(ev[-1]["code"], 0)
        today = self.j("GET", "/api/trend?project=sampleapp")[1]["days"][-1]
        self.assertEqual((today["day"], today["has_story"], today["sessions"]), ("2026-10-17", True, 1))
        s, t = self.j("POST", "/api/trend", {"project": "sampleapp"})
        self.assertEqual(s, 200, t)
        self.assertEqual(set(t), {"project", "name", "days", "trend", "stale", "cost_usd", "cached"})
        self.assertEqual((t["cached"], t["stale"], t["cost_usd"]), (False, False, 0.0))
        self.assertEqual(set(t["trend"]) >= {"overview", "threads", "built_on", "finished", "still_open", "heading",
                                             "told_at", "cost_usd", "window", "days_told"}, True)
        self.assertEqual(t["trend"]["days_told"], ["2026-10-17"])
        s, again = self.j("POST", "/api/trend", {"project": "sampleapp"})
        self.assertEqual((s, again["cached"], again["trend"]), (200, True, t["trend"]))
        s, v = self.j("GET", "/api/trend?project=sampleapp")
        self.assertEqual((v["trend"], v["stale"]), (t["trend"], False))

    def test_trend_refusals_and_walls(self):
        for q in ("", "?project=nope"):
            s, o = self.j("GET", "/api/trend" + q)
            self.assertEqual((s, set(o)), (400, {"error"}), q)
        for body in ({}, {"project": "nope"}, {"project": 3}):
            s, o = self.j("POST", "/api/trend", body)
            self.assertEqual((s, set(o)), (400, {"error"}), body)
        self.j("PATCH", "/api/projects/sampleidle", {"active": False})
        try:
            self.assertEqual(self.j("GET", "/api/trend?project=sampleidle")[0], 400)          # inactive
            self.assertEqual(self.j("POST", "/api/trend", {"project": "sampleidle"})[0], 400)
        finally:
            self.j("PATCH", "/api/projects/sampleidle", {"active": True})
        self.assertEqual(self.j("GET", "/api/trend?project=sampleapp", headers={"Host": "evil.example:80"})[0], 403)
        self.assertEqual(self.j("POST", "/api/trend", {"project": "sampleapp"}, headers={"Origin": "http://evil.example"})[0], 403)

    def test_trend_at_the_cap_is_a_clear_error_and_nothing_leaves(self):
        import model_api

        def must_not_send(*a):
            raise AssertionError("a request was sent")
        job, ev = self.refresh({"project": "sampleapp"})
        shutil.rmtree(self.fx.store_root / "trends", ignore_errors=True)
        spend = self.fx.config / "anthropic-spend.json"
        kept = spend.read_text() if spend.exists() else None
        self.app.fake, self.app._transport = False, (lambda: must_not_send)
        try:
            spend.write_text(json.dumps({"months": {model_api.month_of(NOW): {"usd": model_api.MONTHLY_CAP_USD - 0.001, "calls": 1}}}))
            s, o = self.j("POST", "/api/trend", {"project": "sampleapp"})
            self.assertEqual((s, set(o)), (402, {"error"}))
            self.assertIn("nothing was sent", o["error"])
            self.assertEqual(self.j("GET", "/api/health")[1]["stopped"],
                             {"why": "cap", "at": "2026-10-17T05:00:00Z", "until": "2026-11-01"})
        finally:
            self.app.fake = True
            del self.app._transport
            if kept is None:
                spend.unlink()
            else:
                spend.write_text(kept)
        self.assertFalse((self.fx.store_root / "trends" / "sampleapp.json").exists())

    def test_a_ledger_that_cannot_be_read_is_told_by_every_door(self):
        spend = self.fx.config / "anthropic-spend.json"
        kept = spend.read_text() if spend.exists() else None
        half = '{"months": {"2026-10": {"usd": 39.5, "ca'
        spend.write_text(half)
        try:
            stop = {"why": "ledger", "at": None, "until": None, "path": str(spend), "usd": 39.5}
            self.assertEqual(self.j("GET", "/api/health")[1]["stopped"], stop)
            a = self.j("GET", "/api/agent")[1]
            self.assertEqual((a["stopped"], a["spend"]["usd"], a["spend"]["broken"]), (stop, 39.5, True))
            self.assertEqual(self.j("GET", "/api/stories?project=sampleapp")[1]["spend"],
                             {"month": "2026-10", "usd": 39.5, "cap_usd": 40.0, "broken": True})
            self.assertEqual(spend.read_text(), half)
        finally:
            spend.unlink() if kept is None else spend.write_text(kept)
        self.assertNotIn("broken", self.j("GET", "/api/stories?project=sampleapp")[1]["spend"])

    # ── the agent (#135): the key is never returned ────────────────────────

    def test_the_agent_key_model_and_spend(self):
        key = "sk-ant-api03-RADIOTEST-000000000000-abcd"
        s, h, b = self.req("GET", "/api/agent")
        self.assertEqual(s, 200)
        self.assertNotIn(key.encode(), b)
        o = json.loads(b)
        self.assertEqual(set(o), {"key", "model", "models", "spend", "sent_line", "stopped"})
        self.assertEqual(o["key"], {"present": True, "tail": KEY_TAIL, "mode_ok": True, "problem": None})
        self.assertEqual(o["model"], "claude-sonnet-5-6")
        self.assertEqual(o["models"], [{"id": "claude-sonnet-5-6", "name": "claude-sonnet-5-6", "in": 2.0, "out": 10.0}])
        self.assertEqual(set(o["spend"]), {"month", "usd", "calls", "cap_usd"})
        self.assertIn("Anthropic", o["sent_line"])
        self.assertIn("Trend", o["sent_line"])
        s, c = self.j("POST", "/api/agent/check", {})                  # the key on file
        self.assertEqual((s, c["ok"]), (200, True))
        self.assertEqual(set(c["models"][0]), {"id", "name", "in", "out"})
        self.assertIn("claude-haiku-5-5", [m["id"] for m in self.j("GET", "/api/agent")[1]["models"]])
        self.assertEqual(self.j("POST", "/api/agent/check", {"key": "not-a-key"})[0], 400)
        s, o = self.j("PUT", "/api/agent", {"model": "claude-haiku-5-5"})
        self.assertEqual((s, o["model"], o["key"]["present"]), (200, "claude-haiku-5-5", True))
        self.assertEqual(self.j("PUT", "/api/agent", {"model": "gpt-9"})[0], 400)
        self.assertEqual(self.j("PUT", "/api/agent", {"key": "sk-nope"})[0], 400)
        self.assertEqual(self.j("PUT", "/api/agent", {})[0], 400)
        other = "sk-ant-api03-ANOTHERKEY-11111111111-wxyz"
        s, h, b = self.req("PUT", "/api/agent", {"key": other, "model": "claude-sonnet-5-5"})
        self.assertEqual(s, 200)
        self.assertNotIn(other.encode(), b)
        self.assertEqual(json.loads(b)["key"]["tail"], "…wxyz")
        s, o = self.j("DELETE", "/api/agent/key")
        self.assertEqual((s, o["key"]), (200, {"present": False, "tail": None, "mode_ok": None, "problem": None}))
        s, o = self.j("POST", "/api/agent/check", {})
        self.assertEqual((s, set(o)), (400, {"error"}))
        self.j("PUT", "/api/agent", {"key": key})
        self.assertEqual(self.j("GET", "/api/agent")[1]["key"]["tail"], KEY_TAIL)

    def test_a_refused_key_is_told_by_every_door_and_stands_until_there_is_a_new_one(self):
        api = model_api_test.LocalApi(model_api_test.answers(401, b"{}"))
        key = (self.fx.config / "anthropic.key").read_text().strip()
        self.app.env["QUORUM_MODEL_FAKE_API"] = os.environ["QUORUM_MODEL_FAKE_API"] = api.url
        words = "the key was refused (401): paste a new one on the Agent tab"
        try:
            self.fx.transcript.prompt("SAMPLE: one thing more", story_test.ts(1, 30))
            job, ev = self.refresh({"project": "sampleapp"})
            self.assertEqual([e["message"] for e in ev if e["event"] == "error"], [words])
            self.assertEqual(ev[-1], {"event": "exit", "code": 1})
            h = self.j("GET", "/api/health")[1]
            self.assertFalse(h["fake"])                     # the page as the real door makes it
            self.assertEqual((h["agent"]["present"], h["stopped"]["why"]), (True, "key"))
            self.assertEqual(self.j("GET", "/api/agent")[1]["stopped"], h["stopped"])
            self.assertEqual(self.j("POST", "/api/agent/check", {}), (400, {"error": words}))
            self.j("POST", "/api/terms", {"project": "sampleapp", "term": "SampleApp/57"})
            self.assertEqual(self.j("POST", "/api/terms/explain", {"project": "sampleapp", "term": "SampleApp/57"}),
                             (502, {"error": words}))
            self.assertFalse((self.fx.config / "anthropic-spend.json").exists())         # refused: nothing was paid
            o = self.j("PUT", "/api/agent", {"key": "sk-ant-SAMPLE-a-second-one"})[1]
            self.assertIsNone(o["stopped"])
        finally:
            api.close()
            del os.environ["QUORUM_MODEL_FAKE_API"], self.app.env["QUORUM_MODEL_FAKE_API"]
            self.j("PUT", "/api/agent", {"key": key})

    # ── jobs and gone routes ───────────────────────────────────────────────

    def test_a_job_that_fails_ends_with_the_reason(self):
        job = self.app._start("story", "sampleapp", [sys.executable, "-c", "import sys; sys.exit('SAMPLE reason')"])
        ev = self.events(job.id)
        self.assertEqual([(e["event"], e.get("message"), e.get("code")) for e in ev],
                         [("error", "SAMPLE reason", None), ("exit", None, 1)])

    def test_the_brainstorm_routes_are_gone(self):
        for m, p in (("GET", "/api/cast"), ("POST", "/api/cast"), ("POST", "/api/roles/builder/replay")):
            self.assertEqual(self.j(m, p, {} if m == "POST" else None)[0], 404, p)



class DistCase(unittest.TestCase):
    """--dist: the command serves another build than radio-web/dist. The page walk (make web-walk) builds into
    its own scratch, so the build a running Radio Studio serves is never rewritten under it."""

    def test_the_command_serves_the_build_it_is_pointed_at(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "vault" / "06_Metadata").mkdir(parents=True)
            (root / "vault" / "06_Metadata" / "quorum-projects.json").write_text(json.dumps({"v": 1, "projects": {}}))
            dist = root / "walk-dist"
            dist.mkdir()
            (dist / "index.html").write_text("<!doctype html><title>SAMPLE-WALK-BUILD</title>")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            env = dict(os.environ, HOME=str(root), QUORUM_VAULT=str(root / "vault"), QUORUM_RADIO_STORE=str(root / "store"),
                       QUORUM_CONFIG_DIR=str(root / "config"), QUORUM_WEB_QUIET="1")
            p = subprocess.Popen([sys.executable, str(HERE / "radio_web.py"), "--port", str(port), "--fake", "--dist", str(dist)],
                                 env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                body = None
                for _ in range(100):
                    if p.poll() is not None:
                        break
                    try:
                        with urllib.request.urlopen("http://127.0.0.1:%d/" % port, timeout=1) as r:
                            body = r.read()
                        break
                    except OSError:
                        time.sleep(0.1)
                self.assertIsNotNone(body, "the server did not answer%s" % (": " + p.stderr.read() if p.poll() is not None else ""))
                self.assertIn(b"SAMPLE-WALK-BUILD", body)
            finally:
                p.terminate()
                p.wait(timeout=10)
                p.stdout.close()
                p.stderr.close()


if __name__ == "__main__":
    unittest.main()
