#!/usr/bin/env python3
"""Tests for radio_web.py — the Radio Studio API (QR-22, QR-25, #131–#136): a real server on
an ephemeral port over a fixture vault, store, HOME (today's sessions) and config dir (the key),
the recap and the story refresh run in their fake mode; no network, never the real key."""
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import radio_web  # noqa: E402
from radio_test import CAST, LOCK, NOW, Fixture, git  # noqa: E402

KEY_TAIL = "…abcd"        # the fixture's key ends in abcd


class WebCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.fx = Fixture(root)
        git(cls.fx.vault, "add", "-A")
        git(cls.fx.vault, "commit", "-qm", "projects", "--allow-empty")
        cls.cast_p, cls.lock_p = root / "cast.json", root / "voices.lock"
        shutil.copy(CAST, cls.cast_p)
        shutil.copy(LOCK, cls.lock_p)
        dist = root / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<!doctype html><title>Radio</title>")
        (dist / "assets" / "app.js").write_text("console.log(1)")
        cls.roles = root / "roles"
        shutil.copytree(radio_web.radio.ROLES_DIR, cls.roles)
        cls.app = radio_web.App(vault=cls.fx.vault, store_root=cls.fx.store_root, roots=[cls.fx.home / "nonvis"],
                                fake=True, voice=False, env=cls.fx.env(), dist=dist, cast_path=cls.cast_p,
                                lock_path=cls.lock_p, commit_cast=False, roles_dir=cls.roles)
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

    def generate(self, body, path="/api/generate"):
        s, o = self.j("POST", path, body)
        self.assertEqual(s, 202, o)
        ev = self.events(o["job"])
        return o["job"], ev

    # ── health, static ─────────────────────────────────────────────────────

    def test_health(self):
        s, o = self.j("GET", "/api/health")
        self.assertEqual(s, 200)
        self.assertTrue(o["ok"])
        self.assertTrue(o["fake"])
        self.assertFalse(o["voice"])
        self.assertEqual(o["agent"], {"present": True})
        self.assertNotIn('claude', o)          # health has no claude check (#131)

    def test_the_built_app_is_served_with_a_spa_fallback(self):
        s, h, b = self.req("GET", "/")
        self.assertEqual(s, 200)
        self.assertIn(b"<title>Radio</title>", b)
        s, h, b = self.req("GET", "/assets/app.js")
        self.assertEqual(s, 200)
        self.assertIn("javascript", h["Content-Type"])
        s, h, b = self.req("GET", "/episodes/some-id")
        self.assertEqual((s, b"<title>Radio</title>" in b), (200, True))
        s, h, b = self.req("GET", "/assets/../../cast.json")
        self.assertNotEqual(s, 200)

    def test_an_unknown_api_path_is_404_json(self):
        s, o = self.j("GET", "/api/nope")
        self.assertEqual(s, 404)
        self.assertIn("error", o)

    # ── the walls ──────────────────────────────────────────────────────────

    def test_a_foreign_origin_is_refused(self):
        s, o = self.j("POST", "/api/episodes/x/keep", {"kept": True}, headers={"Origin": "http://evil.example"})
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
        self.assertEqual(set(v), {"project", "name", "day", "sessions", "spend", "agent"})
        self.assertEqual((v["project"], v["name"], v["day"]), ("sampleapp", "SampleApp", "2026-10-17"))
        self.assertEqual(set(v["spend"]), {"month", "usd", "cap_usd"})
        self.assertEqual((v["spend"]["cap_usd"], v["agent"]), (40.0, {"present": True}))
        [sess] = v["sessions"]
        self.assertEqual(set(sess), {"id", "short", "started", "last", "live", "first_prompt", "cwd", "checked_at",
                                     "last_check_usd", "pending", "story"})
        self.assertEqual((sess["short"], sess["story"], sess["checked_at"], sess["last_check_usd"]),
                         ("5e551000", None, None, None))
        self.assertTrue(sess["first_prompt"].startswith("put the safety check first"))
        self.assertGreater(sess["pending"], 0)
        job, ev = self.generate({"project": "sampleapp"}, "/api/stories/refresh")
        kinds = [e["event"] for e in ev]
        self.assertEqual((kinds[0], kinds[-2], kinds[-1]), ("started", "done", "exit"))
        self.assertEqual((ev[0]["kind"], ev[0]["project"], ev[-1]["code"]), ("story", "sampleapp", 0))
        [se] = [e for e in ev if e["event"] == "session"]
        self.assertEqual((se["id"], se["changed"], se["cost_usd"]), (sess["id"], True, 0.0))
        self.assertEqual(set(se["added"]), {"decisions", "outputs"})
        self.assertIn("story", [j["kind"] for j in self.j("GET", "/api/jobs")[1]["jobs"]])
        [sess] = self.j("GET", "/api/stories?project=sampleapp")[1]["sessions"]
        st = sess["story"]
        self.assertEqual(set(st), {"big_picture", "now", "headline", "route", "decisions", "outputs", "open"})
        self.assertEqual((st["headline"], st["route"]), ("fake headline", [{"label": "fake label", "state": "done"}]))
        self.assertEqual(sess["pending"], 0)
        self.assertEqual(sess["last_check_usd"], 0.0)
        self.assertTrue(all(set(o) == {"kind", "text", "ref", "at", "new"} for o in st["outputs"]))
        self.assertTrue(all(set(d) == {"text", "by", "quote", "at", "new"} for d in st["decisions"]))
        job, ev = self.generate({"project": "sampleapp", "session": sess["id"]}, "/api/stories/refresh")
        self.assertEqual([e for e in ev if e["event"] == "session"][0]["changed"], False)   # nothing new: no call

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
        self.assertEqual(set(v), {"project", "name", "day", "sessions", "spend", "agent"})
        for bad in ("2026-10-01", "2026-10-18", "nope"):
            s, o = self.j("GET", "/api/stories?project=sampleapp&day=" + bad)
            self.assertEqual((s, set(o)), (400, {"error"}), bad)

    def test_one_job_at_a_time_for_recaps_and_stories(self):
        job = self.app._start("story", "sampleapp", [sys.executable, "-c", "import time; time.sleep(20)"])
        try:
            for path, body in (("/api/generate", {"project": "sampleapp"}), ("/api/stories/refresh", {"project": "sampleapp"})):
                s, o = self.j("POST", path, body)
                self.assertEqual((s, set(o)), (409, {"error"}), path)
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
        job, ev = self.generate({"project": "sampleapp"}, "/api/stories/refresh")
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
        job, ev = self.generate({"project": "sampleapp"}, "/api/stories/refresh")
        shutil.rmtree(self.fx.store_root / "trends", ignore_errors=True)
        spend = self.fx.config / "anthropic-spend.json"
        kept = spend.read_text() if spend.exists() else None
        self.app.fake, self.app._transport = False, (lambda: must_not_send)
        try:
            spend.write_text(json.dumps({"months": {model_api.month_of(NOW): {"usd": model_api.MONTHLY_CAP_USD - 0.001, "calls": 1}}}))
            s, o = self.j("POST", "/api/trend", {"project": "sampleapp"})
            self.assertEqual(s, 402)
            self.assertIn("nothing was sent", o["error"])
        finally:
            self.app.fake = True
            del self.app._transport
            if kept is None:
                spend.unlink()
            else:
                spend.write_text(kept)
        self.assertFalse((self.fx.store_root / "trends" / "sampleapp.json").exists())

    # ── the agent (#135): the key is never returned ────────────────────────

    def test_the_agent_key_model_and_spend(self):
        key = "sk-ant-api03-RADIOTEST-000000000000-abcd"
        s, h, b = self.req("GET", "/api/agent")
        self.assertEqual(s, 200)
        self.assertNotIn(key.encode(), b)
        o = json.loads(b)
        self.assertEqual(set(o), {"key", "model", "models", "spend", "sent_line"})
        self.assertEqual(o["key"], {"present": True, "tail": KEY_TAIL, "mode_ok": True, "problem": None})
        self.assertEqual(o["model"], "claude-sonnet-5-5")
        self.assertEqual(o["models"], [{"id": "claude-sonnet-5-5", "name": "claude-sonnet-5-5", "in": 2.0, "out": 10.0}])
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

    # ── episodes ───────────────────────────────────────────────────────────

    def test_generate_a_recap_then_play_keep_export_and_delete(self):
        job, ev = self.generate({"project": "sampleapp"})
        kinds = [e["event"] for e in ev]
        self.assertEqual((kinds[0], ev[0]["kind"]), ("started", "recap"))
        self.assertIn("line", kinds)
        self.assertNotIn("room", kinds)
        self.assertEqual(kinds[-1], "exit")
        self.assertEqual(ev[-1]["code"], 0)
        eid = ev[0]["id"]
        s, o = self.j("GET", "/api/episodes")
        self.assertIn(eid, [m["id"] for m in o["episodes"]])
        s, o = self.j("GET", "/api/episodes/%s" % eid)
        self.assertEqual(o["meta"]["status"], "unvoiced")
        self.assertTrue(o["script"]["lines"])
        s, h, b = self.req("GET", "/api/episodes/%s/script.md?download=1" % eid)
        self.assertEqual(s, 200)
        self.assertIn("attachment", h["Content-Disposition"])
        self.assertIn(b"## Script", b)
        self.assertEqual(self.req("GET", "/api/episodes/%s/room.md" % eid)[0], 404)        # the room went with Brainstorm
        s, o = self.j("POST", "/api/episodes/%s/keep" % eid, {"kept": True})
        self.assertTrue(o["kept"])
        s, o = self.j("DELETE", "/api/episodes/%s" % eid)
        self.assertEqual(s, 200)
        self.assertEqual(self.j("GET", "/api/episodes/%s" % eid)[0], 404)

    def test_feedback_and_roles(self):
        """The tuning loop: vote on a recap line, read it on the role page that shapes it, edit the role. A one-call
        script (#137) is shaped by the host role's `## Recap` section alone: its votes are the host's; an older
        episode's votes stay with their speakers."""
        job, ev = self.generate({"project": "sampleapp"})
        eid = ev[0]["id"]
        sc = self.j("GET", "/api/episodes/%s" % eid)[1]["script"]
        self.assertEqual(sc["format"], "script")
        line = next(l for l in sc["lines"] if l["speaker"] == "builder")
        s, f = self.j("POST", "/api/episodes/%s/feedback" % eid, {"target": "line", "n": line["i"], "vote": "down",
                                                                  "note": "say the repo"})
        self.assertEqual((s, f["speaker"]), (200, "host"))
        self.assertEqual(self.j("POST", "/api/episodes/%s/feedback" % eid, {"target": "turn", "n": 0, "vote": "up"})[0], 400)
        self.assertEqual(self.j("POST", "/api/episodes/%s/feedback" % eid, {"target": "line", "n": 999, "vote": "up"})[0], 400)
        s, roles = self.j("GET", "/api/roles")
        h = next(r for r in roles["roles"] if r["id"] == "host")
        self.assertGreaterEqual(h["down"], 1)
        self.assertNotIn("angle", h)
        s, role = self.j("GET", "/api/roles/host")
        self.assertIn("## Recap", role["text"])
        self.assertNotIn("## Room", role["text"])
        fb = next(x for x in role["feedback"] if x["episode"] == eid)
        self.assertEqual((fb["note"], fb["excerpt"]), ("say the repo", line["text"]))
        st = __import__("radio_store").Store(self.fx.store_root)
        old = st.new("recap", "sampleapp", NOW, {"title": "SampleApp (old panel)", "status": "unvoiced"})
        st.write_script(old, {"v": 5, "lines": [{"i": 0, "speaker": "host", "kind": "ask", "text": "What changed?", "on_air": True},
                                                {"i": 1, "speaker": "builder", "kind": "answer", "text": "I know X.", "on_air": True}]}, "# x\n")
        s, f = self.j("POST", "/api/episodes/%s/feedback" % old, {"target": "line", "n": 1, "vote": "up"})
        self.assertEqual((s, f["speaker"]), (200, "builder"))
        s, role = self.j("GET", "/api/roles/builder")
        self.assertIn("## Method", role["text"])
        self.assertEqual(next(x for x in role["feedback"] if x["episode"] == old)["excerpt"], "I know X.")
        st.delete(old)
        s, r = self.j("PUT", "/api/roles/builder", {"text": "# Builder\n\nRead first, always.\n"})
        self.assertEqual(s, 200, r)
        self.assertEqual((self.roles / "builder.md").read_text(), "# Builder\n\nRead first, always.\n")
        self.assertEqual(self.j("PUT", "/api/roles/nobody", {"text": "x"})[0], 404)
        self.assertEqual(self.j("PUT", "/api/roles/builder", {"text": ""})[0], 400)
        fid = self.j("GET", "/api/episodes/%s/feedback" % eid)[1]["feedback"][0]["id"]
        self.assertEqual(self.j("DELETE", "/api/episodes/%s/feedback/%s" % (eid, fid))[0], 200)

    def test_generate_refusals(self):
        for body in ({"project": "nope"}, {"kind": "brainstorm", "project": "sampleapp", "question": "Gate first?"},
                     {"project": "sampleapp", "range": "week"}, {"project": "sampleapp", "question": "why?"}):
            s, o = self.j("POST", "/api/generate", body)
            self.assertEqual((s, set(o)), (400, {"error"}), body)

    def test_an_old_tabs_with_is_ignored(self):
        """#137: the Operator's invite is gone (what waits on Sang is always in the script); an old browser tab that
        still sends `with` gets its recap, not a 400."""
        for w in (["operator"], ["builder"], "x"):
            job, ev = self.generate({"project": "sampleapp", "with": w})
            self.assertEqual(ev[-1], dict(ev[-1], event="exit", code=0), w)
            argv = self.app.jobs[job].proc.args
            self.assertNotIn("--with", argv)
            self.j("DELETE", "/api/episodes/%s" % ev[0]["id"])

    def test_the_brainstorm_routes_are_gone(self):
        for m, p in (("GET", "/api/cast"), ("POST", "/api/cast"), ("POST", "/api/roles/builder/replay")):
            self.assertEqual(self.j(m, p, {} if m == "POST" else None)[0], 404, p)

    def test_a_refused_recap_ends_its_job_with_the_reason(self):
        job, ev = self.generate({"project": "sampleidle"})
        self.assertEqual(ev[-1]["event"], "exit")
        self.assertNotEqual(ev[-1]["code"], 0)
        self.assertTrue(any(e["event"] == "error" and "nothing on sampleidle" in e["message"] for e in ev))

    def test_audio_is_served_with_ranges(self):
        st = __import__("radio_store").Store(self.fx.store_root)
        eid = st.new("recap", "sampletool", NOW, {"title": "SampleTool (2026-10-17)", "status": "ready"})
        st.audio_path(eid).write_bytes(bytes(range(256)) * 4)
        s, h, b = self.req("GET", "/api/episodes/%s/audio" % eid)
        self.assertEqual((s, len(b), h["Accept-Ranges"]), (200, 1024, "bytes"))
        self.assertEqual(h["Content-Type"], "audio/mpeg")
        s, h, b = self.req("GET", "/api/episodes/%s/audio" % eid, headers={"Range": "bytes=10-19"})
        self.assertEqual((s, b, h["Content-Range"]), (206, bytes(range(10, 20)), "bytes 10-19/1024"))
        s, h, b = self.req("GET", "/api/episodes/%s/audio" % eid, headers={"Range": "bytes=1000-"})
        self.assertEqual((s, len(b)), (206, 24))
        s, h, b = self.req("GET", "/api/episodes/%s/audio" % eid, headers={"Range": "bytes=5000-"})
        self.assertEqual(s, 416)
        st.delete(eid)

    def test_a_bad_episode_id_is_404(self):
        for p in ("/api/episodes/..%2F..%2Fetc", "/api/episodes/nope", "/api/episodes/nope/audio"):
            self.assertEqual(self.req("GET", p)[0], 404, p)


if __name__ == "__main__":
    unittest.main()
