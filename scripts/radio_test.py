#!/usr/bin/env python3
"""Tests for scripts/radio.py — `quorum radio <project>`: the cast file and its voice lock, the projects
file, today's inputs from the day's stories (never git or note diffs), the recap as ONE call that writes
the whole script (#137) with the voices given by section and the coverage guaranteed by code, the script
and the voice job handed to the sidecar, and the CLI (Today only; the stories made first; no `claude` on
PATH). The model is a recording transport or model_api's fake: never the network, never the real key.
Run: python3 scripts/radio_test.py
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

import model_api  # noqa: E402
import radio  # noqa: E402
import story  # noqa: E402
import story_test  # noqa: E402

CAST = REPO / "radio" / "cast.json"
LOCK = REPO / "radio" / "voices.lock"
import radio_store  # noqa: E402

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


def J(o):
    return json.dumps(o)


# ── the cast ────────────────────────────────────────────────────────────────

class CastCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, cast, lock=None):
        c = self.dir / "cast.json"
        c.write_text(json.dumps({"v": 1, "cast": cast}))
        lk = self.dir / "voices.lock"
        lk.write_text(json.dumps({"v": 1, "voices": lock or {}}))
        return c, lk

    def test_the_tracked_cast_is_the_perspective_table(self):
        """QR-9/QR-12: the perspective specialties, re-bound once."""
        cast = radio.load_cast(CAST, LOCK)
        got = {d["id"]: (d["name"], d["voice"], d["pan"]) for d in cast if d["recap"]}
        self.assertEqual(got, {
            "host": ("Host", "af_heart", "centre"),
            "builder": ("Builder", "am_michael", "left"),
            "architect": ("Architect", "bf_emma", "right"),
            "verifier": ("Verifier", "am_fenrir", "centre-left"),
            "operator": ("Operator", "am_puck", "centre-right"),
            "product": ("Product", "af_bella", "far right"),
            "chronicler": ("Chronicler", "bf_lily", "left"),         # QR-40: in recaps by default
            "historian": ("Historian", "bm_george", "far left"),
        })
        for d in cast:
            if not d["recap"]:
                continue
            self.assertEqual(set(d) - {"pan_value", "recap"}, {"id", "name", "voice", "pan", "reads"})
            if d["id"] != "host":
                self.assertTrue(d["reads"]["question"].endswith("?"))
                self.assertTrue(d["reads"]["never"])

    def test_the_lock_holds_only_the_new_ids_and_records_the_rebinding(self):
        lock = json.loads(LOCK.read_text())
        self.assertEqual(radio.effective_voices(lock), {d["id"]: d["voice"] for d in radio.load_cast(CAST, LOCK)})
        self.assertIn("QR-12", lock["note"])
        for gone in ("meridian", "permafrost", "sidebar", "bastion", "skeptic", "accountant"):
            self.assertNotIn(gone, lock["voices"])

    def test_the_tracked_lock_records_the_qr16_owner_override(self):
        lock = json.loads(LOCK.read_text())
        self.assertEqual(lock["voices"]["product"], "af_nicole")    # the original binding stays recorded
        ov = [o for o in lock["overrides"] if o["id"] == "product"]
        self.assertEqual(ov, [dict(ov[0], id="product", **{"from": "af_nicole", "to": "af_bella", "ruling": "QR-16"})])
        self.assertIn("af_nicole", radio.reserved_voices(lock))

    def write_lock(self, cast, lock):
        c = self.dir / "cast.json"
        c.write_text(json.dumps({"v": 1, "cast": cast}))
        lk = self.dir / "voices.lock"
        lk.write_text(json.dumps(lock))
        return c, lk

    def test_an_owner_override_needs_a_ruling_id(self):
        cast = [{"id": "p", "name": "P", "voice": "af_bella", "pan": "left", "reads": {}}]
        c, lk = self.write_lock(cast, {"voices": {"p": "af_nicole"}})              # a silent edit
        with self.assertRaisesRegex(radio.CastError, "never reassigned"):
            radio.load_cast(c, lk)
        c, lk = self.write_lock(cast, {"voices": {"p": "af_nicole"},
                                       "overrides": [{"id": "p", "from": "af_nicole", "to": "af_bella"}]})
        with self.assertRaisesRegex(radio.CastError, "ruling"):
            radio.load_cast(c, lk)
        c, lk = self.write_lock(cast, {"voices": {"p": "af_nicole"},
                                       "overrides": [{"id": "p", "from": "af_sky", "to": "af_bella", "ruling": "QR-16"}]})
        with self.assertRaisesRegex(radio.CastError, "from"):
            radio.load_cast(c, lk)
        c, lk = self.write_lock(cast, {"voices": {"p": "af_nicole"},
                                       "overrides": [{"id": "p", "from": "af_nicole", "to": "af_bella", "ruling": "QR-16"}]})
        self.assertEqual(radio.load_cast(c, lk)[0]["voice"], "af_bella")

    def test_an_overridden_voice_stays_reserved(self):
        cast = [{"id": "p", "name": "P", "voice": "af_bella", "pan": "left", "reads": {}},
                {"id": "q", "name": "Q", "voice": "af_nicole", "pan": "right", "reads": {}}]
        c, lk = self.write_lock(cast, {"voices": {"p": "af_nicole"},
                                       "overrides": [{"id": "p", "from": "af_nicole", "to": "af_bella", "ruling": "QR-16"}]})
        with self.assertRaisesRegex(radio.CastError, "reserved"):
            radio.load_cast(c, lk)

    def test_a_duplicate_voice_is_refused(self):
        c, lk = self.write([
            {"id": "a", "name": "A", "voice": "am_michael", "pan": "left", "reads": {}},
            {"id": "b", "name": "B", "voice": "am_michael", "pan": "right", "reads": {}}])
        with self.assertRaisesRegex(radio.CastError, "am_michael"):
            radio.load_cast(c, lk)

    def test_a_voice_outside_the_english_presets_is_refused(self):
        for v in ("ff_siwis", "jf_alpha", "am_nobody", "zf_xiaobei"):
            c, lk = self.write([{"id": "a", "name": "A", "voice": v, "pan": "left", "reads": {}}])
            with self.assertRaisesRegex(radio.CastError, "preset"):
                radio.load_cast(c, lk)

    def test_an_unknown_pan_is_refused(self):
        c, lk = self.write([{"id": "a", "name": "A", "voice": "am_puck", "pan": "upstairs", "reads": {}}])
        with self.assertRaisesRegex(radio.CastError, "pan"):
            radio.load_cast(c, lk)

    def test_a_changed_voice_for_a_locked_id_is_refused(self):
        c, lk = self.write([{"id": "a", "name": "A", "voice": "am_puck", "pan": "left", "reads": {}}],
                           {"a": "am_michael"})
        with self.assertRaisesRegex(radio.CastError, "never reassigned"):
            radio.load_cast(c, lk)

    def test_a_retired_ids_voice_stays_reserved(self):
        c, lk = self.write([{"id": "new", "name": "N", "voice": "am_michael", "pan": "left", "reads": {}}],
                           {"old": "am_michael"})
        with self.assertRaisesRegex(radio.CastError, "reserved"):
            radio.load_cast(c, lk)

    def test_record_appends_a_new_id_and_never_rewrites_an_old_one(self):
        c, lk = self.write([{"id": "a", "name": "A", "voice": "am_puck", "pan": "left", "reads": {}},
                            {"id": "b", "name": "B", "voice": "bf_emma", "pan": "right", "reads": {}}],
                           {"a": "am_puck", "gone": "am_echo"})
        radio.load_cast(c, lk, record=True)
        self.assertEqual(json.loads(lk.read_text())["voices"],
                         {"a": "am_puck", "gone": "am_echo", "b": "bf_emma"})

    def test_pans_map_to_numbers_left_negative(self):
        p = {d["id"]: d["pan_value"] for d in radio.load_cast(CAST, LOCK)}
        self.assertEqual(p["host"], 0.0)
        self.assertLess(p["builder"], p["verifier"])
        self.assertLess(p["verifier"], 0)
        self.assertGreater(p["operator"], 0)
        self.assertLess(p["operator"], p["architect"])
        self.assertLess(p["architect"], p["product"])


class ProjectsCase(unittest.TestCase):
    def test_the_projects_file_is_read_from_the_vault(self):
        """QR-8, QR-24: the file is in the vault's 06_Metadata, each project active unless it says not."""
        with tempfile.TemporaryDirectory() as td:
            v = Path(td)
            (v / "06_Metadata").mkdir()
            d = json.loads(json.dumps(PROJECTS_JSON))
            d["projects"]["samplepartner"]["active"] = False
            (v / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(d))
            pr = radio.load_projects(v)
            self.assertEqual(sorted(pr), ["sampleapp", "sampleidle", "samplepartner", "sampletool", "sampletwo"])
            self.assertEqual(pr["sampleapp"]["repos"], ["sampleapp", "sampleapp-screen"])
            self.assertTrue(pr["sampleapp"]["active"])
            self.assertFalse(pr["samplepartner"]["active"])

    def test_the_repo_no_longer_tracks_a_projects_file(self):
        """QR-24: vault paths stay out of the public repo."""
        self.assertFalse((REPO / "radio" / "projects.json").exists())


# ── a fixture: a git vault + repos + today's sessions, "now" = 14:00 KST ────

NOW = datetime(2026, 10, 17, 5, 0, tzinfo=timezone.utc)       # 14:00 KST
TODAY = datetime(2026, 10, 16, 15, 0, tzinfo=timezone.utc)     # 00:00 KST
GATE_NOTE = "01_Projects/SampleApp/57 - SAMPLE Gate Wired In (Build Log, 2026-10-17).md"
MERGE = "Merge sample-v0.6-wire: the sample gate wired in"
TOLD = {"big_picture": "A short session on the safety of chat: one change landed and its run was logged.",
        "now": "",
        "new_decisions": [{"text": "Run the safety check before anything else", "by": "you",
                           "quote": "put the safety check first"},
                          {"text": "Keep v0.5.0 as the default for now", "by": 'claude', "quote": ""}],
        "output_lines": [], "open": ["listen to the radio", "ship v0.6 as default"]}


class Fixture:
    """A vault and repos with things git and the notes say happened today that no session did (they must never
    reach a recap), and one SampleApp session whose transcript says what it did."""

    def __init__(self, root):
        self.root = root
        self.home = root / "home"
        self.vault = self.home / "vault"
        self.memory = root / "memory"
        self.store_root = root / "store"
        self.config = root / "config"
        self.store = radio_store.Store(self.store_root)
        for p in (self.vault / "06_Metadata", self.memory, self.home / "nonvis"):
            p.mkdir(parents=True)
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(PROJECTS_JSON, indent=2))
        # A daily SampleApp recap recorded earlier in the week, in the store (QR-19).
        e = self.store.new("recap", "sampleapp", NOW - timedelta(days=2), {"title": "SampleApp (2026-10-15)",
                                                                         "label": "2026-10-15", "status": "ready"})
        self.store.write_script(e, {"lines": [{"i": 1, "speaker": "builder", "name": "Builder", "on_air": True,
                                               "text": "I know the sample gate landed."}]}, "# x\n")
        self.store.keep(e, True)
        git(self.vault, "init", "-q", "-b", "main")
        self.note("01_Projects/SampleApp/13 - Briefing — Where SampleApp Is (rolling).md",
                  "---\nsummary: \"SampleApp's briefing\"\n---\n# S\n\n## §3 Owed\n- BRIEFING-OWED-ROW\n", NOW - timedelta(days=3))
        self.note(GATE_NOTE, "---\nsummary: \"The gate merged; 31 tests green\"\n---\n# G\n\nTests: 31 green.\n",
                  NOW - timedelta(days=1))
        self.note("01_Projects/SampleApp/58 - Rooms (Design, 2026-10-17).md",
                  "---\nsummary: \"rooms\"\n---\n# R\n\nRuled: ZEBRA-NOTE-DIFF.\n", NOW - timedelta(hours=2))  # git only
        self.note("01_Projects/SampleIdle/08 - Briefing — Where SampleIdle Is (rolling).md", "# M\n", NOW - timedelta(days=3))
        (self.memory / "MEMORY_VERIFICATION.md").write_text(
            "# V\n\n- [☠☠☠ TESTED ≠ CALLED](x.md) — 16 tests, 0 call sites\n- [☠ minor](y.md) — small\n")
        self.repo("sampleapp", [("old sampleapp work", "2026-10-10T00:00:00Z"),
                              ("GIT-ONLY-COMMIT: nobody's session made this", "2026-10-17T00:20:00Z"),
                              (MERGE, "2026-10-17T00:40:00Z")])
        self.repo("sampleapp-screen", [("SAMPLE gate candidate", "2026-10-17T00:39:00Z")])
        self.repo("sampleidle", [("old sampleidle work", "2026-10-10T00:00:00Z")])
        self.keep = {k: os.environ.get(k) for k in ("HOME", "QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE")}
        os.environ.update(HOME=str(self.home), QUORUM_CONFIG_DIR=str(self.config))
        os.environ.pop("QUORUM_MODEL_FAKE", None)
        model_api.save_key("sk-ant-api03-RADIOTEST-000000000000-abcd")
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

    def projects(self):
        return radio.load_projects(self.vault)

    def tell(self, reply=None):
        """Today's stories, told afresh with a scripted model."""
        for f in (self.store_root / "stories").rglob("*.json"):
            f.unlink()
        return story.refresh_project("sampleapp", self.projects(), self.vault, [self.home / "nonvis"], NOW,
                                     store_root=self.store_root, transport=story_test.Recording(reply or TOLD))

    def inputs(self, project="sampleapp"):
        return radio.gather_stories(project, self.projects(), self.vault, [self.home / "nonvis"],
                                    now=NOW, store_root=self.store_root, home=self.home)


class FixtureCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(Path(self.tmp.name))

    def tearDown(self):
        self.fx.restore()
        self.tmp.cleanup()


class InputsCase(FixtureCase):
    def test_the_inputs_are_the_days_stories(self):
        self.fx.tell()
        inp = self.fx.inputs()
        self.assertEqual((inp["project"], inp["label"], inp["sessions"], inp["told"], inp["active"]),
                         ("sampleapp", "2026-10-17", 1, 1, True))
        self.assertEqual(inp["since"][:19], "2026-10-16T15:00:00")              # today in KST
        self.assertEqual([o["kind"] for o in inp["outputs"]], ["commit", "push", "note"])
        self.assertEqual(inp["why"], "1 session(s), 2 decision(s), 3 thing(s) came out")
        self.assertEqual([t["big_picture"] for t in inp["timeline"]], [TOLD["big_picture"]])
        self.assertTrue(inp["timeline"][0]["first_prompt"].startswith("put the safety check first"))
        self.assertEqual([x["text"] for x in inp["open"]], TOLD["open"])
        for gone in ("repos", "commits", "merges", "breaks", "rules", "notes"):     # the panel's inputs (#137)
            self.assertNotIn(gone, inp)

    def test_no_session_today_is_inactive(self):
        inp = self.fx.inputs("sampleidle")
        self.assertEqual((inp["active"], inp["sessions"], inp["decisions"], inp["outputs"]), (False, 0, [], []))


# ── the recap: one call, the whole script (#137) ───────────────────────────

class RecapModel:
    """The recap's one call: records each request and answers {"lines": …} (a list, or a callable of the request)."""

    def __init__(self, lines=None, status=200):
        self.lines, self.status = lines, status
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        b = json.loads(body)
        self.requests.append(b)
        if self.status != 200:
            return self.status, {}, b'{"type":"error","error":{"type":"api_error","message":"down"}}'
        lines = self.lines(b) if callable(self.lines) else self.lines
        return 200, {}, json.dumps({"model": b["model"], "content": [{"type": "text", "text": json.dumps({"lines": lines})}],
                                    "stop_reason": "end_turn",
                                    "usage": {"input_tokens": len(body) // 4, "output_tokens": 400}}).encode()


def L(section, text, *refs):
    return {"section": section, "text": text, "refs": list(refs)}


FULL = [L("open", "Sang, here's SampleApp for Saturday, October 17: one session."),
        L("thread", "A short session on the safety of chat: the gate was wired in, merged and walked."),
        L("decision", "You put the safety check first, in your words: put the safety check first. It led to the merge.",
          "D1", "O1"),
        L("calls", "Claude kept v0.5.0 as the default for now.", "D2"),
        L("came_out", "One commit merged the gate, it was pushed, and the gate's build log was updated.", "O1", "O2", "O3"),
        L("waiting", "Listen to the radio, and ship v0.6 as the default.", "W1", "W2"),
        L("signoff", "That's SampleApp today. Good night.")]


def on_air(ep):
    return [l for l in ep["lines"] if l["on_air"]]


class RecapCase(FixtureCase):
    def setUp(self):
        super().setUp()
        self.cast = radio.load_cast(CAST, LOCK)
        self.fx.tell()
        self.inp = self.fx.inputs()

    def recap(self, lines=FULL, **kw):
        m = RecapModel(lines)
        return radio.run_recap(self.inp, self.cast, transport=m, now=NOW, **kw), m

    def test_one_call_writes_the_whole_script(self):
        before = model_api.spend_month(NOW)["calls"]
        ep, m = self.recap()
        self.assertEqual(len(m.requests), 1)                                       # one call per recap
        self.assertEqual(model_api.spend_month(NOW)["calls"] - before, 1)
        req = m.requests[0]
        self.assertEqual(req["model"], model_api.get_model())                     # the Agent's model
        self.assertEqual(req["output_config"]["effort"], "medium")
        self.assertEqual(req["max_tokens"], radio.RECAP_MAX_TOKENS)
        sec = req["output_config"]["format"]["schema"]["properties"]["lines"]["items"]["properties"]["section"]
        self.assertEqual(sec["enum"], ["open", "thread", "decision", "calls", "came_out", "waiting", "signoff"])
        self.assertEqual(ep["calls"], {"recap": 1, "total": 1})
        self.assertGreater(ep["cost_usd"], 0)
        self.assertEqual([l["kind"] for l in on_air(ep)],
                         ["open", "thread", "decision", "calls", "came_out", "waiting", "signoff"])
        self.assertEqual([l["text"] for l in on_air(ep)], [x["text"] for x in FULL])
        self.assertEqual(ep["appended"], {"decisions": [], "open": []})
        self.assertEqual(ep["spoke"], ["chronicler", "architect", "builder", "operator"])

    def test_each_section_has_its_voice_from_the_cast_never_the_models(self):
        lines = [dict(x, speaker="verifier", name="Verifier") for x in FULL]        # whatever else the reply says
        ep, _ = self.recap(lines)
        self.assertEqual([(l["kind"], l["speaker"]) for l in on_air(ep)],
                         [("open", "host"), ("thread", "chronicler"), ("decision", "architect"), ("calls", "architect"),
                          ("came_out", "builder"), ("waiting", "operator"), ("signoff", "host")])
        job = radio.voice_job(ep, self.cast)
        by = {d["id"]: d for d in self.cast}
        self.assertEqual([j["voice"] for j in job["lines"]], [by[l["speaker"]]["voice"] for l in on_air(ep)])
        self.assertEqual([j["pan"] for j in job["lines"]], [by[l["speaker"]]["pan_value"] for l in on_air(ep)])
        # A cast without the Operator: the host reads what waits.
        ep = radio.run_recap(self.inp, [d for d in self.cast if d["id"] != "operator"], transport=RecapModel(FULL), now=NOW)
        self.assertEqual(next(l["speaker"] for l in ep["lines"] if l["kind"] == "waiting"), "host")

    def test_a_missed_decision_of_sangs_and_a_missed_open_item_are_appended_verbatim(self):
        lines = [L("open", "Sang, here's SampleApp."),
                 L("thread", "The gate was wired in; you chose it first.", "D1"),   # a thread line does not count
                 L("came_out", "The gate merged.", "O1"),
                 L("waiting", "Listen to the radio.", "W1"),
                 L("signoff", "Good night.")]
        ep, _ = self.recap(lines)
        self.assertEqual(ep["appended"], {"decisions": ["D1"], "open": ["W2"]})
        kinds = [l["kind"] for l in on_air(ep)]
        self.assertEqual(kinds, ["open", "thread", "decision", "came_out", "waiting", "waiting", "signoff"])
        d = next(l for l in on_air(ep) if l["kind"] == "decision")
        self.assertTrue(d["appended"])
        self.assertEqual(d["speaker"], "architect")
        self.assertIn("Run the safety check before anything else", d["text"])     # the decision, verbatim
        self.assertIn('"put the safety check first"', d["text"])                   # and Sang's own words
        self.assertEqual(d["refs"], ["D1"])
        w = [l for l in on_air(ep) if l["kind"] == "waiting"][-1]
        self.assertEqual((w["text"], w["appended"], w["speaker"]), ("Still open: ship v0.6 as default.", True, "operator"))
        self.assertFalse(any(l["kind"] == "calls" for l in ep["lines"]))           # Claude's calls: no guarantee
        self.assertTrue(any("coverage" in x and "D1" in x and "W2" in x for x in ep["log"]))

    def test_the_sections_keep_their_order_one_open_one_sign_off(self):
        lines = [L("signoff", "Good night."), L("waiting", "Both items wait.", "W1", "W2"), L("signoff", "Again, good night."),
                 L("decision", "You put the safety check first.", "D1"), L("bogus", "Not a section."),
                 L("thread", "The gate went in.")]
        ep, _ = self.recap(lines)
        self.assertEqual([(l["kind"], l["text"]) for l in on_air(ep)],
                         [("open", "Sang, here's SampleApp for Saturday, October 17."), ("thread", "The gate went in."),
                          ("decision", "You put the safety check first."), ("waiting", "Both items wait."),
                          ("signoff", "Good night.")])
        self.assertTrue(on_air(ep)[0]["appended"])                                  # the program's own open line
        # No thread at all: each session's big picture, as the story has it.
        ep, _ = self.recap([L("decision", "x", "D1"), L("waiting", "y", "W1", "W2")])
        t = next(l for l in ep["lines"] if l["kind"] == "thread")
        self.assertEqual((t["text"], t["appended"]), (TOLD["big_picture"], True))
        self.assertEqual(ep["lines"][-1]["kind"], "signoff")
        # An empty reply still airs every decision of Sang's and every open item.
        ep, _ = self.recap([])
        self.assertEqual(ep["appended"], {"decisions": ["D1"], "open": ["W1", "W2"]})

    def test_no_hand_over_no_doubt_no_id_reaches_the_air(self):
        lines = [L("open", "SAMPLE open line. Let's hear from the specialists."),
                 L("thread", "The gate moved first (D1). Builder, what changed today? It was merged [O1]."),
                 L("came_out", "One commit merged the gate. That is not proven yet.", "O1"),
                 L("decision", "You put the safety check first.", "D1"), L("waiting", "Both wait.", "W1", "W2"),
                 L("signoff", "Over to you, Builder. Good night.")]
        ep, _ = self.recap(lines)
        said = [l["text"] for l in on_air(ep)]
        self.assertEqual(said[:3], ["SAMPLE open line.", "The gate moved first. It was merged.", "You put the safety check first."])
        self.assertIn("One commit merged the gate.", said)
        self.assertEqual(said[-1], "Good night.")
        self.assertTrue(any("dropped" in x and "Let's hear" in x for x in ep["log"]))

    def test_the_prompt_is_the_stories_and_the_hosts_recap_section_only(self):
        roles = Path(self.tmp.name) / "roles"
        roles.mkdir()
        (roles / "host.md").write_text("# Host\n\nHOST-BODY-NOT-READ\n\n## Recap\n- HOST-RECAP-STYLE: lead with the decisions.\n")
        (roles / "builder.md").write_text("# Builder\n\nBUILDER-ROLE-NOT-READ\n\n## Recap\n- BUILDER-RECAP-NOT-READ\n")
        ep, m = self.recap(roles_dir=roles)
        system, user = m.requests[0]["system"], m.requests[0]["messages"][0]["content"]
        self.assertIn("HOST-RECAP-STYLE: lead with the decisions.", system)
        for not_read in ("HOST-BODY-NOT-READ", "BUILDER-ROLE-NOT-READ", "BUILDER-RECAP-NOT-READ"):
            self.assertNotIn(not_read, system + user)
        self.assertIn('D1. [09:30 KST] Run the safety check before anything else His words: "put the safety check first"', user)
        self.assertIn("D2. [09:55 KST] Keep v0.5.0 as the default for now", user)
        self.assertIn("W2. ship v0.6 as default", user)
        self.assertIn(TOLD["big_picture"], user)
        self.assertIn("[commit in sampleapp] %s" % MERGE, user)
        self.assertIn('[note "SampleApp/57 - SAMPLE Gate Wired In (Build Log, 2026-10-17)", edited today] updated', user)
        # #136: git and the notes say more happened today than the session did; only the story reaches the recap.
        for git_or_notes in ("GIT-ONLY-COMMIT", "old sampleapp work", "SAMPLE gate candidate", "ZEBRA-NOTE-DIFF",
                             "BRIEFING-OWED-ROW", "Rooms (Design", "31 green", "TESTED"):
            self.assertNotIn(git_or_notes, system + user)
        self.assertEqual(radio.recap_style(Path(self.tmp.name) / "nowhere"), "")

    def test_the_lines_carry_what_the_player_the_script_view_and_the_voice_read(self):
        ep, _ = self.recap()
        for l in ep["lines"]:
            self.assertLessEqual({"i", "speaker", "kind", "text", "on_air", "label", "about", "source", "sources", "refs",
                                  "appended", "reason"}, set(l))
            self.assertEqual(l["i"], ep["lines"].index(l))
        d = next(l for l in ep["lines"] if l["kind"] == "decision")
        self.assertEqual([(s["id"], s["kind"]) for s in d["sources"]], [("D1", "decision"), ("O1", "output")])
        self.assertEqual(d["sources"][0]["text"], "Run the safety check before anything else")
        self.assertEqual((ep["v"], ep["format"]), (6, "script"))

    def test_the_fake_tells_every_section_at_zero_cost(self):
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        ep = radio.run_recap(self.inp, self.cast, now=NOW)
        self.assertEqual([l["kind"] for l in ep["lines"]],
                         ["open", "thread", "decision", "calls", "came_out", "waiting", "waiting", "signoff"])
        self.assertEqual((ep["cost_usd"], ep["appended"]), (0.0, {"decisions": [], "open": []}))

    def test_a_failed_call_is_raised(self):
        with self.assertRaises(radio.ModelError):
            radio.run_recap(self.inp, self.cast, transport=RecapModel(FULL, status=500), now=NOW)

    def test_the_panel_is_gone(self):
        """#137: the desk Q&A loop, the Verifier's reads, the uninvited Operator, the slices and the invite."""
        for gone in ("run_episode", "run_read", "find_breaks", "project_sources", "sources_for_specialty", "FakeModel",
                     "ApiModel", "RECAP_OPT_IN", "verification_rules", "host_question_ok", "with_label"):
            self.assertFalse(hasattr(radio, gone), gone)


class NoteAndVoiceCase(FixtureCase):
    def setUp(self):
        super().setUp()
        self.cast = radio.load_cast(CAST, LOCK)
        self.fx.tell()
        self.inp = self.fx.inputs()
        lines = [x for x in FULL if x["section"] != "waiting"] + [L("waiting", "Listen to the radio.", "W1")]
        self.ep = radio.run_recap(self.inp, self.cast, transport=RecapModel(lines), now=NOW)

    def test_the_script_is_markdown_ready_to_paste(self):
        """QR-19: script.md is the export: frontmatter, the voices, the script by section with what each line covers."""
        t = radio.script_md(self.ep, self.cast, {"kind": "recap", "title": "SampleApp (2026-10-17)",
                                                 "created": "2026-10-17T05:00:00Z"}, spend="spend: $0.01 = …")
        fm = t.split("---")[1]
        for k in ('title: "SampleApp (2026-10-17)"', "date: 2026-10-17", "tags: [quorum, radio, recap, sampleapp]", "summary:"):
            self.assertIn(k, fm)
        self.assertIn("calls: 1 (the script, one call, effort medium)", t)
        self.assertIn("inputs: the day's stories (1 of 1 session(s) told; no git log, no note diffs)", t)
        self.assertIn("the script left out W2; the program appended them verbatim", t)
        self.assertIn("## Script", t)
        for h in ("### The day's thread", "### Your decisions", "### Claude's own calls", "### What came out", "### Waiting on you"):
            self.assertIn(h, t)
        self.assertIn("added by the program (the script left it out)", t)
        self.assertIn("D1 · O1", t)
        self.assertIn("- spend: $0.01", t)
        for l in self.ep["lines"]:
            self.assertIn(l["text"], t)
            self.assertIn(radio.voice_of(self.cast, l["speaker"]), t)

    def test_an_on_line_callback_sees_each_line(self):
        seen = []
        ep = radio.run_recap(self.inp, self.cast, transport=RecapModel(FULL), now=NOW, on_line=seen.append)
        self.assertEqual([l["i"] for l in seen], [l["i"] for l in ep["lines"]])

    def test_the_voice_job_speaks_no_symbols(self):
        ep = {"lines": [{"i": 0, "speaker": "host", "kind": "open", "text": "Good ☠☠☠ evening ⭐ ✅ — all.",
                         "on_air": True}]}
        self.assertEqual(radio.voice_job(ep, self.cast)["lines"][0]["text"], "Good evening — all.")

    def test_pauses_come_from_structure(self):
        P = radio.pause_before
        a = {"speaker": "architect", "kind": "decision", "text": "x"}
        c = {"speaker": "architect", "kind": "calls", "text": "y"}
        s = {"speaker": "host", "kind": "signoff", "text": "Good night."}
        self.assertGreater(P(a, c), P(a, dict(a, text="z")))                   # a new section, a longer gap
        self.assertGreater(P(c, s), P(a, c))
        self.assertEqual(P(None, a), radio.PAUSES["lead"] * radio.NIGHT_STRETCH)
        old = {"speaker": "host", "kind": "ask", "text": "What moved?"}            # an older episode still voices
        self.assertGreater(P(old, {"speaker": "builder", "kind": "answer", "text": "x"}), P(a, c))

    @unittest.skipUnless(shutil.which("node") and shutil.which("ffmpeg") and shutil.which("ffprobe"),
                         "node + ffmpeg needed")
    def test_the_sidecar_renders_one_mp3_with_a_fake_tts(self):
        out = Path(self.tmp.name) / "ep.mp3"
        r = radio.render(self.ep, self.cast, out, fake_tts=True)
        self.assertTrue(out.exists())
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout)
        self.assertAlmostEqual(dur, r["duration"], delta=0.5)
        self.assertEqual(len(r["lines"]), len([l for l in self.ep["lines"] if l["on_air"]]))

    @unittest.skipUnless(shutil.which("node"), "node needed")
    def test_the_sidecar_refuses_a_voice_not_in_the_cast_file(self):
        job = radio.voice_job(self.ep, self.cast)
        job["lines"][0]["voice"] = "af_sky"
        jp = Path(self.tmp.name) / "job.json"
        jp.write_text(json.dumps(job))
        p = subprocess.run(["node", str(REPO / "radio-voice" / "render.mjs"), "--fake-tts",
                            "--cast", str(CAST), str(jp), str(Path(self.tmp.name) / "x.mp3")],
                           capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("af_sky", p.stderr + p.stdout)


class CliCase(FixtureCase):
    def cli(self, *args, path=None):
        env = dict(os.environ)
        env.update(self.fx.env())
        env.pop("QUORUM_MODEL_FAKE", None)
        if path:
            env["PATH"] = path
        return subprocess.run([sys.executable, str(HERE / "quorum_cli.py"), "radio"] + list(args),
                              env=env, capture_output=True, text=True)

    def episodes(self):
        return [m for m in self.fx.store.list(NOW) if m["title"] != "SampleApp (2026-10-15)"]

    def test_a_recap_with_no_stories_makes_them_first_with_no_claude_on_path(self):
        """#136 + §6.1/§6.5: the stories are made first (fake model), then the episode; no `claude` anywhere."""
        bare = "/usr/bin:/bin"
        self.assertIsNone(shutil.which('claude', path=bare))
        self.assertFalse((self.fx.store_root / "stories").exists())
        p = self.cli("sampleapp", "--fake", "--no-voice", path=bare)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((self.fx.store_root / "stories" / "2026-10-17" / "5e551000-0000-0000-0000-0000000000aa.json").exists())
        [m] = self.episodes()
        self.assertEqual((m["kind"], m["project"], m["title"], m["status"], m["kept"], m["calls"]),
                         ("recap", "sampleapp", "SampleApp (2026-10-17)", "unvoiced", False, 1))
        self.assertEqual(m["spend"], "spend: $0.0000 = recap 1 call $0.0000 + story checks 1 call(s) $0.0000 "
                                     "(the fake model: nothing was sent)")
        self.assertNotIn("with", m)
        self.assertIn(m["id"], p.stdout)
        md = self.fx.store.script_md(m["id"])
        for name in ("Chronicler", "Architect", "Builder", "Operator"):
            self.assertIn(name, md)
        self.assertIn("1 of 1 session(s) told", md)
        self.assertIn("stories: checking 1 session(s) of sampleapp first", p.stderr)
        self.assertFalse((self.fx.config / "anthropic-spend.json").exists())        # the fake spends nothing

    def test_one_model_call_per_recap(self):
        """The story checks it needs, then exactly one call for the script (counted at model_api's door)."""
        env = self.fx.env()
        keep = {k: os.environ.get(k) for k in env}
        calls, real = [], model_api.call

        def counting(*a, **kw):
            calls.append(kw.get("purpose"))
            return real(*a, **kw)
        os.environ.update(env)
        model_api.call = counting
        quiet = io.StringIO()
        try:
            with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                self.assertEqual(radio.main(["sampleapp", "--fake", "--no-voice"]), 0)
                self.assertEqual(calls, ["story", "recap"])
                calls.clear()
                self.assertEqual(radio.main(["sampleapp", "--fake", "--no-voice"]), 0)    # the stories are up to date
                self.assertEqual(calls, ["recap"])
        finally:
            model_api.call = real
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_the_spend_line_counts_the_close_out_of_yesterday(self):
        """A session that stopped before midnight is finished by the recap's story refresh (one close-out call): the
        spend line counts that call and its cost with today's checks (from usage, list rates; a recording transport)."""
        fx = self.fx
        repo = fx.home / "nonvis" / "sampleapp"
        y = story_test.Transcript(fx.home / ".claude" / "projects" / "".join("-" if c in "/." else c for c in str(repo))
                                  / "5e551000-0000-0000-0000-0000000000bb.jsonl", repo)
        y.prompt("SAMPLE-YESTERDAY: tidy the sample docs", "2026-10-16T05:00:00.000Z")            # 14:00 KST, 10-16
        y.say("Tidying them.", "2026-10-16T05:01:00.000Z")
        story.refresh_project("sampleapp", fx.projects(), fx.vault, [fx.home / "nonvis"], NOW - timedelta(days=1),
                              store_root=fx.store_root, session=y.sid,
                              transport=story_test.Recording({"big_picture": "SAMPLE yesterday"}))
        y.prompt("SAMPLE-EVENING: one more pass", "2026-10-16T13:00:00.000Z")                    # 22:00 KST, after it
        y.say("Done for tonight.", "2026-10-16T13:01:00.000Z")
        os.utime(y.path, ((NOW - timedelta(hours=16)).timestamp(),) * 2)                        # then it stopped
        told, recap = story_test.Recording(TOLD), RecapModel(FULL)
        env = self.fx.env()
        keep = {k: os.environ.get(k) for k in env}
        calls, real = [], model_api.call

        def routed(*a, **kw):
            kw["transport"] = kw.get("transport") or (told if kw.get("purpose") == "story" else recap)
            r = real(*a, **kw)
            calls.append((kw.get("purpose"), r["cost_usd"]))
            return r
        os.environ.update(env)
        model_api.call = routed
        quiet = io.StringIO()
        try:
            with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                self.assertEqual(radio.main(["sampleapp", "--no-voice"]), 0, quiet.getvalue())
        finally:
            model_api.call = real
            for k, v in keep.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual([p for p, _c in calls], ["story", "story", "recap"])                   # the close-out, today, the script
        self.assertIn("SAMPLE-EVENING", told.prompts[0])                                       # the close-out told yesterday's evening
        self.assertNotIn("SAMPLE-EVENING", told.prompts[1])
        story_usd = sum(c for p, c in calls if p == "story")
        self.assertTrue(all(c > 0 for _p, c in calls))
        [m] = self.episodes()
        self.assertEqual(m["spend"], radio.spend_line(calls[2][1], 2, story_usd))
        self.assertIn("+ story checks 2 call(s) $%.4f (from usage, list rates)" % story_usd, m["spend"])

    def test_events_stream_each_line_then_done(self):
        p = self.cli("sampleapp", "--fake", "--no-voice", "--events")
        self.assertEqual(p.returncode, 0, p.stderr)
        ev = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual((ev[0]["event"], ev[0]["kind"]), ("started", "recap"))
        self.assertEqual(ev[-1]["event"], "done")
        self.assertEqual(ev[-1]["id"], ev[0]["id"])
        lines = [e["line"] for e in ev if e["event"] == "line"]
        self.assertEqual([(lines[0]["speaker"], lines[0]["kind"]), (lines[-1]["speaker"], lines[-1]["kind"])],
                         [("host", "open"), ("host", "signoff")])
        # The fake story holds one decision of Sang's and none of Claude's: every section but Claude's calls.
        self.assertEqual({l["kind"] for l in lines}, set(radio.SECTIONS) - {"calls"})
        self.assertTrue(all({"refs", "sources", "appended"} <= set(l) for l in lines))
        self.assertFalse([e for e in ev if e["event"] == "room"])
        ts = [e["t"] for e in ev]
        self.assertEqual(ts, sorted(ts))
        self.assertEqual(sorted(self.episodes()[0]["timings"]), ["script", "stories", "total"])

    def test_nothing_today_refuses_at_zero_cost(self):
        p = self.cli("sampleidle", "--no-voice")       # not --fake: a model call would fail the test env
        self.assertEqual(p.returncode, 1)
        self.assertIn("nothing on sampleidle today", p.stderr)
        self.assertEqual(self.episodes(), [])
        self.assertFalse((self.fx.config / "anthropic-spend.json").exists())

    def test_an_inactive_project_is_refused(self):
        f = self.fx.vault / "06_Metadata" / "quorum-projects.json"
        d = json.loads(f.read_text())
        d["projects"]["sampleapp"]["active"] = False
        f.write_text(json.dumps(d))
        p = self.cli("sampleapp", "--fake", "--no-voice")
        self.assertEqual(p.returncode, 2)
        self.assertIn("inactive", p.stderr)

    def test_inputs_prints_todays_stories_as_json(self):
        self.fx.tell()
        p = self.cli("inputs", "sampleapp")
        self.assertEqual(p.returncode, 0, p.stderr)
        o = json.loads(p.stdout)
        self.assertEqual((o["project"], o["since"][:19], o["told"]), ("sampleapp", "2026-10-16T15:00:00", 1))

    def test_the_operator_invite_is_gone(self):
        """#137: what waits on Sang is always in the script."""
        p = self.cli("sampleapp", "--fake", "--no-voice", "--with", "operator")
        self.assertEqual(p.returncode, 2)
        self.assertIn("--with was removed", p.stderr)
        self.assertEqual(self.episodes(), [])

    def test_today_only(self):
        for args in (["sampleapp", "week"], ["sampleapp", "yesterday"], ["sampleapp", "2026-10-15"],
                     ["sampleapp", "--since", "2026-10-16T00:00:00Z"], ["sampleapp", "--until", "2026-10-16T00:00:00Z"]):
            p = self.cli(*args, "--fake", "--no-voice")
            self.assertEqual(p.returncode, 2, args)
            self.assertIn("Today only", p.stderr)
        self.assertEqual(self.episodes(), [])

    def test_brainstorm_and_tonight_are_gone(self):
        p = self.cli("brainstorm", "sampleapp", "Should the gate run first?")
        self.assertEqual(p.returncode, 2)
        self.assertIn("removed", p.stderr)
        p = self.cli("tonight")
        self.assertEqual(p.returncode, 2)
        self.assertIn("quorum radio <project>", p.stderr)
        p = self.cli("dance")
        self.assertEqual(p.returncode, 2)
        self.assertIn("sampleapp", p.stderr)


class SpokenCase(unittest.TestCase):
    def test_an_id_is_never_read_aloud_and_a_hand_over_never_airs(self):
        dropped = []
        self.assertEqual(radio.spoken("The gate moved (D1, O3). It merged [O1]. Let's hear from the Builder.", dropped),
                         "The gate moved. It merged.")
        self.assertEqual(dropped, ["Let's hear from the Builder."])
        self.assertEqual(radio.spoken("Line one (the opener) stays. SAMPLE-X9 waits on **you**."),
                         "Line one (the opener) stays. SAMPLE-X9 waits on you.")
        self.assertEqual(radio.spoken("Architect, over to you."), "")
        self.assertEqual(radio.spoken("Over to you, Builder. Good night."), "Good night.")
        kept = "Radio moved over to the API. The settings panel went, and the desks of the team stay."
        self.assertEqual(radio.spoken(kept), kept)                          # content, not a hand-over

    def test_the_verbatim_lines(self):
        self.assertEqual(radio.decision_line({"text": "SAMPLE-D1 no widget", "quote": "we don't need the widget"}),
                         'You decided: SAMPLE-D1 no widget. In your words: "we don\'t need the widget".')
        self.assertEqual(radio.decision_line({"text": "SAMPLE-D2 first.", "quote": None}), "You decided: SAMPLE-D2 first.")
        self.assertEqual(radio.open_line({"text": "SAMPLE-W1: walk the sample tab."}), "Still open: SAMPLE-W1: walk the sample tab.")
        self.assertEqual(radio.spoken_day("2026-11-28"), "Saturday, November 28")


class WallCase(unittest.TestCase):
    def test_the_stdlib_core_never_imports_radio(self):
        for f in ("quorum_cli.py", "vault_index.py", "repo_index.py", "spend_readout.py", "lint.py"):
            src = (HERE / f).read_text()
            self.assertNotRegex(src, r"(?m)^\s*(import radio|from radio|import story|import model_api)", f)
            self.assertNotIn("kokoro", src.lower(), f)

    def test_no_claude_p_is_reachable_from_radio(self):
        """§6.1: Radio calls the API on its own key; `claude -p` stays with overnight only."""
        import re
        for f in ("radio.py", "radio_web.py", "radio_store.py", "radio_projects.py", "story.py", "model_api.py"):
            code = "\n".join(l.split("#", 1)[0] for l in (HERE / f).read_text().splitlines())
            code = re.sub(r'"""[\s\S]*?"""', "", code)
            self.assertNotRegex(code, r'claude\s-p|["]claude["]|QUORUM_CLAUDE', f)
        self.assertFalse((HERE / "radio_room.py").exists())

    def test_the_readme_has_no_vault_ref(self):
        import lint
        body = (REPO / "README.md").read_text()
        nofence = lint.FENCE.sub("", body)
        prose = lint.WIKI.sub(lambda m: m.group(0), lint.INLINE.sub("", nofence))
        self.assertIsNone(lint.VAULT_PROSE.search(prose))
        self.assertIsNone(lint.VAULT_CITE.search(nofence))

    def test_the_voice_sidecar_pins_kokoro_exactly(self):
        pkg = json.loads((REPO / "radio-voice" / "package.json").read_text())
        self.assertEqual(pkg["dependencies"]["kokoro-js"], "1.2.1")
        self.assertIn("node_modules/", (REPO / ".gitignore").read_text())


if __name__ == "__main__":
    unittest.main()
