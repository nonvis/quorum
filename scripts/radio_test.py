#!/usr/bin/env python3
"""Tests for scripts/radio.py — `quorum radio <project>`: the cast file and its
voice lock, the projects file, today's inputs from the day's stories (never git
or note diffs), the perspective round (on a fake model) with the Verifier's
bounded evidence reads, the script and the voice job handed to the sidecar, and
the CLI (Today only; the stories made first; no `claude` on PATH).
Run: python3 scripts/radio_test.py
"""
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
                 'projects': {'meridian': {'name': 'Meridian',
                                           'notes': ['01_Projects/Meridian/08 - *.md'],
                                           'folders': ['01_Projects/Meridian'],
                                           'repos': ['meridian'],
                                           'concept': ['01_Projects/Meridian/00 - *.md']},
                              'permafrost': {'name': 'Permafrost',
                                             'notes': ['01_Projects/Permafrost/28 - *.md', '01_Projects/Loqua/MVP/00 - *.md'],
                                             'folders': ['01_Projects/Permafrost', '01_Projects/Loqua'],
                                             'repos': ['permafrost', 'loqua-passkey'],
                                             'concept': ['01_Projects/Permafrost/00 - *.md']},
                              'sidebar': {'name': 'Sidebar',
                                          'notes': ['01_Projects/Sidebar/13 - *.md'],
                                          'folders': ['01_Projects/Sidebar'],
                                          'repos': ['sidebar', 'sidebar-screen'],
                                          'concept': ['01_Projects/Sidebar/00 - *.md']},
                              'bastion': {'name': 'Bastion',
                                          'notes': ['01_Projects/Partners/Samsung/Bastion/21 - *.md',
                                                    '01_Projects/Partners/Samsung/Linear/00 - *.md'],
                                          'folders': ['01_Projects/Partners/Samsung'],
                                          'repos': [],
                                          'concept': ['01_Projects/Partners/Samsung/Bastion/00 - *.md']},
                              'quorum': {'name': 'Quorum',
                                         'notes': ['01_Projects/Quorum/15 - *.md'],
                                         'folders': ['01_Projects/Quorum'],
                                         'repos': ['quorum'],
                                         'concept': ['01_Projects/Quorum/00 - *.md']}}}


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
            d["projects"]["bastion"]["active"] = False
            (v / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(d))
            pr = radio.load_projects(v)
            self.assertEqual(sorted(pr), ["bastion", "meridian", "permafrost", "quorum", "sidebar"])
            self.assertEqual(pr["sidebar"]["repos"], ["sidebar", "sidebar-screen"])
            self.assertTrue(pr["sidebar"]["active"])
            self.assertFalse(pr["bastion"]["active"])

    def test_the_repo_no_longer_tracks_a_projects_file(self):
        """QR-24: vault paths stay out of the public repo."""
        self.assertFalse((REPO / "radio" / "projects.json").exists())


# ── a fixture: a git vault + repos + today's sessions, "now" = 14:00 KST ────

NOW = datetime(2026, 10, 17, 5, 0, tzinfo=timezone.utc)       # 14:00 KST
TODAY = datetime(2026, 10, 16, 15, 0, tzinfo=timezone.utc)     # 00:00 KST
GATE_NOTE = "01_Projects/Sidebar/57 - The Violence Gate Wired In (Build Log, 2026-10-17).md"
MERGE = "Merge screen-v0.6-wire: the violence gate wired in"
TOLD = {"big_picture": "A short session on the safety of chat: one change landed and its run was logged.",
        "now": "",
        "new_decisions": [{"text": "Run the safety check before anything else", "by": "you",
                           "quote": "put the safety check first"},
                          {"text": "Keep v0.5.0 as the default for now", "by": 'claude', "quote": ""}],
        "output_lines": [], "open": ["listen to the radio", "ship v0.6 as default"]}


class Fixture:
    """A vault and repos with things git and the notes say happened today that no session did (they must never
    reach a recap), and one Sidebar session whose transcript says what it did."""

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
        # A daily Sidebar recap recorded earlier in the week, in the store (QR-19).
        e = self.store.new("recap", "sidebar", NOW - timedelta(days=2), {"title": "Sidebar (2026-10-15)",
                                                                         "label": "2026-10-15", "status": "ready"})
        self.store.write_script(e, {"lines": [{"i": 1, "speaker": "builder", "name": "Builder", "on_air": True,
                                               "text": "I know the moderator gate landed."}]}, "# x\n")
        self.store.keep(e, True)
        git(self.vault, "init", "-q", "-b", "main")
        self.note("01_Projects/Sidebar/13 - Briefing — Where Sidebar Is (rolling).md",
                  "---\nsummary: \"Sidebar's briefing\"\n---\n# S\n\n## §3 Owed\n- BRIEFING-OWED-ROW\n", NOW - timedelta(days=3))
        self.note(GATE_NOTE, "---\nsummary: \"The gate merged; 31 tests green\"\n---\n# G\n\nTests: 31 green.\n",
                  NOW - timedelta(days=1))
        self.note("01_Projects/Sidebar/58 - Rooms (Design, 2026-10-17).md",
                  "---\nsummary: \"rooms\"\n---\n# R\n\nRuled: ZEBRA-NOTE-DIFF.\n", NOW - timedelta(hours=2))  # git only
        self.note("01_Projects/Meridian/08 - Briefing — Where Meridian Is (rolling).md", "# M\n", NOW - timedelta(days=3))
        (self.memory / "MEMORY_VERIFICATION.md").write_text(
            "# V\n\n- [☠☠☠ TESTED ≠ CALLED](x.md) — 16 tests, 0 call sites\n- [☠ minor](y.md) — small\n")
        self.repo("sidebar", [("old sidebar work", "2026-10-10T00:00:00Z"),
                              ("GIT-ONLY-COMMIT: nobody's session made this", "2026-10-17T00:20:00Z"),
                              (MERGE, "2026-10-17T00:40:00Z")])
        self.repo("sidebar-screen", [("V1 violence gate candidate", "2026-10-17T00:39:00Z")])
        self.repo("meridian", [("old meridian work", "2026-10-10T00:00:00Z")])
        self.keep = {k: os.environ.get(k) for k in ("HOME", "QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE")}
        os.environ.update(HOME=str(self.home), QUORUM_CONFIG_DIR=str(self.config))
        os.environ.pop("QUORUM_MODEL_FAKE", None)
        model_api.save_key("sk-ant-api03-RADIOTEST-000000000000-abcd")
        story._REPO_OF.clear()
        # Today's one Sidebar session, run inside the repo.
        repo = self.home / "nonvis" / "sidebar"
        t = self.transcript = story_test.Transcript(
            self.home / ".claude" / "projects" / "".join("-" if c in "/." else c for c in str(repo))
            / "5e551000-0000-0000-0000-0000000000aa.jsonl", repo)
        t.prompt("put the safety check first, ahead of everything else; keep it simple", story_test.ts(0, 30))
        t.say("Wiring the gate in, then I'll merge and log the walk.", story_test.ts(0, 31))
        tid = t.tool("Bash", {"command": 'git commit -m "%s"' % MERGE}, story_test.ts(0, 40))
        t.result(tid, "[main %s] %s\n 3 files changed" % (self.sha("sidebar", MERGE), MERGE), story_test.ts(0, 40, 5))
        t.tool("Write", {"file_path": str(self.vault / GATE_NOTE), "content": "x"}, story_test.ts(0, 45))
        (self.vault / GATE_NOTE).write_text("---\nsummary: \"The gate merged; 31 tests green\"\n---\n# G\n\nTests: 31 green.\n"
                                            "Walked on main at 09:45.\n")
        tid = t.tool("Bash", {"command": "git push"}, story_test.ts(0, 50))
        t.result(tid, "To github.com:nonvis/sidebar.git\n   1111111..2222222  main -> main", story_test.ts(0, 50, 5))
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
        for f in (self.store_root / "stories").glob("*.json"):
            f.unlink()
        return story.refresh_project("sidebar", self.projects(), self.vault, [self.home / "nonvis"], NOW,
                                     store_root=self.store_root, transport=story_test.Recording(reply or TOLD))

    def inputs(self, project="sidebar"):
        return radio.gather_stories(project, self.projects(), self.vault, self.memory, [self.home / "nonvis"],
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
                         ("sidebar", "2026-10-17", 1, 1, True))
        self.assertEqual(inp["since"][:19], "2026-10-16T15:00:00")              # today in KST
        self.assertEqual([o["kind"] for o in inp["outputs"]], ["commit", "push", "note"])
        self.assertEqual(inp["commits"], [{"repo": "sidebar", "sha": self.fx.sha("sidebar", MERGE), "subject": MERGE}])
        self.assertEqual(inp["merges"], inp["commits"])
        self.assertEqual(inp["notes"], [GATE_NOTE])
        self.assertEqual(inp["why"], "1 session(s), 2 decision(s), 3 thing(s) came out")
        self.assertEqual(len(inp["rules"]), 1)

    def test_recap_sources_hold_no_commit_or_note_diff_input(self):
        """#136: git and the notes say more happened today than the session did; only the story reaches the recap."""
        self.fx.tell()
        src = radio.project_sources(self.fx.inputs())
        text = "\n".join(s["text"] for s in src)
        for git_or_notes in ("GIT-ONLY-COMMIT", "old sidebar work", "V1 violence gate candidate", "ZEBRA-NOTE-DIFF",
                             "BRIEFING-OWED-ROW", "Rooms (Design"):
            self.assertNotIn(git_or_notes, text)
        self.assertIn(MERGE, text)                                               # the session's own commit
        self.assertLessEqual({s["kind"] for s in src}, {"commit", "decision", "timeline", "owed", "rule"})
        by = {}
        for s in src:
            by.setdefault(s["kind"], []).append(s["id"])
        self.assertEqual(by, {"commit": ["C1", "C2", "C3"], "decision": ["R1", "R2"], "timeline": ["W1"],
                              "owed": ["O1", "O2"], "rule": ["V1"]})
        r1 = next(s for s in src if s["id"] == "R1")["text"]
        self.assertIn('Sang decided, in his words: "put the safety check first"', r1)
        self.assertIn("Claude decided on its own", next(s for s in src if s["id"] == "R2")["text"])

    def test_no_session_today_is_inactive(self):
        inp = self.fx.inputs("meridian")
        self.assertEqual((inp["active"], inp["sessions"], radio.project_sources(inp)[:-1]), (False, 0, []))

    def test_breaks_are_read_from_what_the_stories_say_now_and_still_open(self):
        self.fx.tell(dict(TOLD, open=["the screen e2e walk failed on main", "listen to the radio"]))
        b = self.fx.inputs()["breaks"]
        self.assertEqual([(x["signal"], x["where"]) for x in b], [("a red gate or walk", "session 5e551000")])

    def test_find_breaks(self):
        fb = lambda t: [b["signal"] for b in radio.find_breaks([("x", t)])]
        self.assertEqual(fb("BROKEN: the screen service is down"), ["marked BROKEN"])
        self.assertEqual(fb("the gate went red on main"), ["a red gate or walk"])
        self.assertEqual(fb("c3 operator 2.34 SUI: health FAILs below 5"), ["balance below its FAIL floor"])
        self.assertEqual(fb("the box is down for the night"), [])                # down, with no failure signal
        self.assertEqual(fb("a red gate or walk, a service down, a rolled back deploy"), [])   # the rule, not a report
        self.assertEqual(fb("the `gate failed` example"), [])                     # words in code are examples


# ── the Verifier's evidence reads (QR-10) ──────────────────────────────────

class EvidenceCase(FixtureCase):
    def setUp(self):
        super().setUp()
        self.fx.tell()
        self.inp = self.fx.inputs()

    def read(self, op):
        return radio.run_read(op, self.inp, self.fx.vault)

    def test_git_show_in_a_project_repo(self):
        sha = self.fx.sha("sidebar", MERGE)
        r = self.read({"op": "show", "repo": "sidebar", "rev": sha})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["cmd"], "git -C ~/nonvis/sidebar show --stat %s" % sha)
        self.assertIn("violence gate", r["out"])

    def test_git_log_and_grep_and_a_vault_note(self):
        r = self.read({"op": "log", "repo": "sidebar-screen", "n": 5})
        self.assertTrue(r["ok"], r)
        self.assertIn("V1 violence gate candidate", r["out"])
        r = self.read({"op": "grep", "repo": "sidebar", "rev": "HEAD", "pattern": "violence"})
        self.assertTrue(r["ok"], r)
        r = self.read({"op": "note", "path": GATE_NOTE, "grep": "Tests"})
        self.assertTrue(r["ok"], r)
        self.assertIn("31 green", r["out"])

    def test_reads_outside_the_project_are_refused(self):
        for op in ({"op": "log", "repo": "meridian"},
                   {"op": "show", "repo": "sidebar", "rev": "--output=/tmp/x"},
                   {"op": "show", "repo": "sidebar", "rev": "HEAD", "path": "../../etc/passwd"},
                   {"op": "note", "path": "../outside.md"},
                   {"op": "note", "path": "01_Projects/Meridian/08 - Briefing — Where Meridian Is (rolling).md"},
                   {"op": "rm", "repo": "sidebar"}):
            r = self.read(op)
            self.assertFalse(r["ok"], op)
            self.assertIn("refused", r["out"])

    def test_a_grep_with_no_match_is_evidence_not_a_failure(self):
        r = self.read({"op": "grep", "repo": "sidebar", "rev": "HEAD", "pattern": "kokoro-worker"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["out"], "(no matches)")

    def test_git_branch_contains_and_output_is_bounded(self):
        sha = self.fx.sha("sidebar", MERGE)
        r = self.read({"op": "contains", "repo": "sidebar", "rev": sha})
        self.assertEqual(r["cmd"], "git -C ~/nonvis/sidebar branch --contains %s" % sha)
        self.assertIn("main", r["out"])
        self.assertLessEqual(len(self.read({"op": "log", "repo": "sidebar", "n": 500})["out"]), radio.READ_CHARS)


# ── the round ───────────────────────────────────────────────────────────────

class Recorder(radio.FakeModel):
    """The fake model with per-step overrides: {(role, step) | (role, specialty): reply |
    callable(view) | [one-shot replies…]}; records every call as ((role, key), view)."""

    def __init__(self, overrides=None):
        super().__init__()
        self.overrides = overrides or {}
        self.calls = []

    def __call__(self, role, system, user, view):
        key = (role, view.get("mode") if role == "host" else view.get("specialty"))
        self.calls.append((key, view))
        o = self.overrides.get(key)
        if isinstance(o, list):
            o = o.pop(0) if o else None
        if callable(o):
            o = o(view)
        if o is None:
            return super().__call__(role, system, user, view)
        return o


def on_air(ep):
    return [l for l in ep["lines"] if l["on_air"]]


def speakers(ep):
    return [l["speaker"] for l in on_air(ep) if l["speaker"] != "host"]


class RoundCase(FixtureCase):
    def setUp(self):
        super().setUp()
        self.cast = radio.load_cast(CAST, LOCK)
        self.fx.tell()
        self.inp = self.fx.inputs()

    def run_ep(self, overrides=None, inp=None, **kw):
        m = Recorder(overrides)
        return radio.run_episode(inp or self.inp, self.cast, m, vault=self.fx.vault, memory=self.fx.memory, **kw), m

    def question(self, sid):
        return next(d for d in self.cast if d["id"] == sid)["reads"]["question"]

    def test_the_order_follows_the_questions_and_the_operator_is_off_by_default(self):
        """QR-40: the Chronicler opens the recap; the Operator is opt-in."""
        ep, m = self.run_ep()
        self.assertEqual(speakers(ep), ["chronicler", "builder", "verifier", "architect"])
        self.assertEqual(on_air(ep)[0]["kind"], "open")
        self.assertTrue(on_air(ep)[0]["text"].endswith("Where do things stand, and where did Sang leave off?"))
        self.assertIn("operator: off", " ".join(ep["log"]))
        self.assertEqual(on_air(ep)[-1]["kind"], "signoff")
        self.assertLessEqual(ep["calls"]["total"], 14)

    def test_product_and_the_historian_have_no_story_slice_and_are_not_asked(self):
        ep, m = self.run_ep(invite=("product",))
        self.assertNotIn("product", speakers(ep))
        self.assertNotIn("historian", speakers(ep))
        self.assertFalse([k for k, _ in m.calls if k[1] in ("product", "historian", "cartographer")])

    def test_the_host_asks_the_question_itself_not_the_roles_name(self):
        ep, m = self.run_ep()
        lines = on_air(ep)
        for i, l in enumerate(lines):
            if l["speaker"] == "host" or i == 0:
                continue
            ask = lines[i - 1]
            self.assertEqual(ask["speaker"], "host")
            self.assertIn(self.question(l["speaker"]), ask["text"])
            self.assertNotIn(next(d for d in self.cast if d["id"] == l["speaker"])["name"], ask["text"])

    def test_the_host_opens_with_the_shape_of_the_day_never_the_news(self):
        """QR-15 R3: the counts; no commit subjects, no note titles."""
        ep, m = self.run_ep()
        k, view = m.calls[0]
        self.assertEqual(k, ("host", "open"))
        self.assertEqual(view["day"], {"sessions": 1, "decisions": 2, "outputs": 3,
                                       "why": "1 session(s), 2 decision(s), 3 thing(s) came out"})
        self.assertTrue(on_air(ep)[0]["text"].startswith("Today on Sidebar: 1 session(s), 2 decision(s)"))

    def test_each_specialty_is_given_only_its_slice(self):
        ep, m = self.run_ep(with_operator=True)
        seen = set()
        for (role, sid), view in m.calls:
            if role != "desk":
                continue
            seen.add(sid)
            kinds = {x["kind"] for x in view["sources"]}
            allowed = set(next(d for d in self.cast if d["id"] == sid)["reads"]["sources"]) | {"evidence"}
            self.assertLessEqual(kinds, allowed, sid)
        self.assertEqual(seen, {"chronicler", "builder", "verifier", "architect", "operator"})

    def test_operator_with_invites_it_last_before_the_sign_off(self):
        ep, m = self.run_ep(with_operator=True)
        self.assertEqual(speakers(ep)[-1], "operator")
        self.assertEqual(on_air(ep)[-1]["kind"], "signoff")
        _, view = [c for c in m.calls if c[0] == ("desk", "operator")][0]
        self.assertEqual([x["text"] for x in view["sources"]],
                         ["still open (session 5e551000): listen to the radio", "still open (session 5e551000): ship v0.6 as default"])
        self.assertFalse(view["on_break"])

    def test_operator_joins_uninvited_on_a_break_and_says_only_the_break(self):
        self.fx.tell(dict(TOLD, open=["c3 operator 2.34 SUI: health FAILs below 5", "listen to the radio"]))
        ep, m = self.run_ep(inp=self.fx.inputs())
        self.assertEqual(speakers(ep)[-1], "operator")
        self.assertIn("operator joins: balance below its FAIL floor", " ".join(ep["log"]))
        _, view = [c for c in m.calls if c[0] == ("desk", "operator")][0]
        self.assertTrue(view["on_break"])
        texts = [x["text"] for x in view["sources"]]
        self.assertEqual(len(texts), 1)
        self.assertIn("2.34 SUI", texts[0])
        self.assertNotIn("listen", " ".join(texts))

    def test_a_specialty_with_an_empty_slice_is_not_asked(self):
        ep, m = self.run_ep(inp=dict(self.inp, decisions=[]))
        self.assertNotIn("architect", speakers(ep))
        self.assertNotIn(("desk", "architect"), [k for k, _ in m.calls])

    def test_no_opinion_here_is_free_and_normal(self):
        ep, m = self.run_ep({("desk", "architect"): J({"pass": True})})
        a = [l for l in on_air(ep) if l["speaker"] == "architect"]
        self.assertEqual([(l["kind"], l["text"]) for l in a], [("pass", "No opinion here.")])

    def test_the_cap_holds_and_the_last_call_is_the_sign_off(self):
        for cap in (14, 6, 4, 3):
            ep, m = self.run_ep(cap=cap, with_operator=True)
            self.assertLessEqual(ep["calls"]["total"], cap)
            self.assertEqual(m.calls[-1][0], ("host", "signoff"))

    def test_limits_answers_300_questions_200_signoff_told_its_limit(self):
        long = "The gate merged on main. " + "It also did many other things along the way. " * 12
        ep, m = self.run_ep({("desk", "builder"): J({"answer": long, "label": "grounded", "source": "C1"}),
                             ("host", "signoff"): J({"say": "Good night, Sang. " * 60})})
        b = [l for l in on_air(ep) if l["speaker"] == "builder"][0]
        self.assertLessEqual(len(b["text"]), 300)
        self.assertTrue(b["text"].endswith("."))
        for l in on_air(ep):
            if l["speaker"] == "host" and l["kind"] in ("ask", "repeat"):
                self.assertLessEqual(len(l["text"]), 200, l["text"])
        self.assertLessEqual(len(on_air(ep)[-1]["text"]), 480)
        sv = [v for k, v in m.calls if k == ("host", "signoff")][0]
        self.assertEqual(sv["limit"], radio.SIGNOFF_CHARS)

    def test_r2_no_prompt_echoes_on_air(self):
        ep, m = self.run_ep({("desk", "builder"): J({"answer": "I know the gate merged. That's not on air yet.",
                                                     "label": "grounded", "source": "C1"}),
                             ("desk", "verifier"): lambda v: J({"verdict": "proven", "answer": "Yes. The run is in the log.",
                                                                "source": "E1"})})
        b = [l for l in on_air(ep) if l["speaker"] == "builder"][0]
        self.assertEqual(b["text"], "I know the gate merged.")
        v = [l for l in on_air(ep) if l["speaker"] == "verifier"][0]
        self.assertEqual(v["text"], "Proven: the run is in the log.")

    def test_r6_one_optional_follow_up_before_the_operator(self):
        fu = J({"action": "ask", "to": "builder", "question": "Which part of that was hardest?", "reason": "unsaid"})
        ep, m = self.run_ep({("host", "followup"): fu, ("desk", "builder"): [None, J({
            "answer": "My guess is the screen wiring.", "label": "inferred", "source": "C2"})]}, with_operator=True)
        self.assertEqual(speakers(ep)[-2:], ["builder", "operator"])
        self.assertEqual(len([k for k, _ in m.calls if k == ("host", "followup")]), 1)
        self.assertEqual([l["text"] for l in on_air(ep) if l["kind"] == "followup"], ["Which part of that was hardest?"])

    def test_a_follow_up_goes_to_the_specialty_it_names(self):
        fu = J({"action": "ask", "to": "architect", "question": "Builder, which change carries the most risk?", "reason": "x"})
        ep, m = self.run_ep({("host", "followup"): fu, ("desk", "builder"): [None, J({
            "answer": "My guess is the merge.", "label": "inferred", "source": "C2"})]})
        i = next(l["i"] for l in on_air(ep) if l["kind"] == "followup")
        self.assertEqual([l for l in on_air(ep) if l["i"] > i][0]["speaker"], "builder")

    def test_a_follow_up_naming_someone_not_on_air_is_readdressed(self):
        fu = J({"action": "ask", "to": "architect", "question": "Product, what one measurement would settle it?", "reason": "x"})
        ep, m = self.run_ep({("host", "followup"): fu})
        ask = next(l for l in on_air(ep) if l["kind"] == "followup")
        self.assertEqual(ask["text"], "Architect, what one measurement would settle it?")

    def test_r6_no_follow_up_after_a_pass_and_the_host_may_decline(self):
        ep, m = self.run_ep({("desk", "architect"): J({"pass": True})})
        self.assertNotIn(("host", "followup"), [k for k, _ in m.calls])
        self.assertIn("GR-8", " ".join(ep["log"]))
        ep, m = self.run_ep()
        self.assertEqual(len([k for k, _ in m.calls if k == ("host", "followup")]), 1)
        self.assertFalse([l for l in ep["lines"] if l["kind"] == "followup"])

    def test_an_answer_without_a_resolvable_source_is_a_pass(self):
        ep, m = self.run_ep({("desk", "builder"): J({"answer": "Things.", "label": "grounded", "source": "Z9"})})
        self.assertEqual([l["kind"] for l in ep["lines"] if l["speaker"] == "builder"], ["pass"])

    def test_spoken_labels(self):
        self.assertTrue(radio.with_label("The gate merged.", "grounded").startswith("I know"))
        self.assertTrue(radio.with_label("It slips.", "inferred").lower().startswith("my guess"))
        self.assertTrue(radio.with_label("It merged.", "borrowed", "builder").startswith("The Builder says"))

    def test_the_first_failed_call_aborts_the_episode(self):
        def boom(role, system, user, view):
            raise radio.ModelError("the key was refused (401)")
        with self.assertRaises(radio.ModelError):
            radio.run_episode(self.inp, self.cast, boom, vault=self.fx.vault, memory=self.fx.memory)

    # ── the Verifier (QR-10) ──

    def test_the_verifier_reads_before_it_speaks_and_cites_the_builders_line(self):
        ep, m = self.run_ep()
        keys = [k for k, _ in m.calls]
        i = keys.index(("verify", "verifier"))
        self.assertEqual(keys[i + 1], ("desk", "verifier"))
        v = [l for l in on_air(ep) if l["speaker"] == "verifier"][0]
        b = [l for l in on_air(ep) if l["speaker"] == "builder"][0]
        self.assertEqual(v["about"], b["i"])
        self.assertEqual(v["evidence"][0]["cmd"], "git -C ~/nonvis/sidebar show --stat %s" % self.fx.sha("sidebar", MERGE))
        self.assertTrue(v["text"].startswith("Proven"), v["text"])
        ask = on_air(ep)[on_air(ep).index(v) - 1]
        self.assertEqual(ask["text"], self.question("verifier"))
        self.assertEqual(ask["about"], b["i"])
        _, rv = [c for c in m.calls if c[0] == ("verify", "verifier")][0]
        self.assertEqual(rv["notes"], [GATE_NOTE])

    def test_not_proven_names_the_one_check_or_is_not_aired(self):
        ep, m = self.run_ep({("desk", "verifier"): J({"verdict": "not_proven", "answer": "the merge shows no test run.",
                                                       "check": "run the screen e2e on the merge", "source": "E1"})})
        v = [l for l in on_air(ep) if l["speaker"] == "verifier"][0]
        self.assertTrue(v["text"].startswith("Not proven yet"), v["text"])
        self.assertIn("run the screen e2e on the merge", v["text"])
        ep, m = self.run_ep({("desk", "verifier"): J({"verdict": "not_proven", "answer": "I doubt it.", "source": "E1"})})
        self.assertEqual([l["kind"] for l in ep["lines"] if l["speaker"] == "verifier"], ["pass"])

    def test_a_verifier_that_read_nothing_does_not_speak_and_reads_are_bounded(self):
        ep, m = self.run_ep({("verify", "verifier"): J({"reads": []})})
        self.assertEqual([l["kind"] for l in ep["lines"] if l["speaker"] == "verifier"], ["pass"])
        self.assertNotIn(("desk", "verifier"), [k for k, _ in m.calls])
        ep, m = self.run_ep({("verify", "verifier"): J({"reads": [{"op": "log", "repo": "sidebar", "n": 3}] * 9})})
        self.assertEqual(len([l for l in ep["lines"] if l["speaker"] == "verifier"][0]["evidence"]), radio.MAX_READS)

    def test_r2_a_works_claim_needs_a_run_record_not_repository_evidence(self):
        works = J({"answer": "I know the gate walk passes now.", "label": "grounded", "source": "C1"})
        ep, m = self.run_ep({("desk", "builder"): works,
                             ("desk", "verifier"): J({"verdict": "proven", "answer": "the commit is on main.", "source": "E1"})})
        self.assertEqual([l for l in ep["lines"] if l["speaker"] == "verifier"][0]["kind"], "pass")
        self.assertIn("needs a run record", " ".join(ep["log"]))
        ep, m = self.run_ep({("desk", "builder"): works,
                             ("verify", "verifier"): J({"reads": [{"op": "note", "path": GATE_NOTE, "grep": "Tests"}]}),
                             ("desk", "verifier"): J({"verdict": "proven", "answer": "the build log shows 31 green.", "source": "E1"})})
        v = [l for l in on_air(ep) if l["speaker"] == "verifier"][0]
        self.assertEqual(v["claim_kind"], "works")
        self.assertTrue(v["text"].startswith("Proven"), v["text"])

    def test_a_not_proven_claim_is_put_back_and_its_withdrawal_stays_on_air(self):
        ep, m = self.run_ep({("desk", "verifier"): J({"verdict": "not_proven", "answer": "no run shown.",
                                                       "check": "run it", "source": "E1"}),
                             ("confirm", "builder"): J({"verdict": "withdraw", "say": ""})})
        b = [l for l in ep["lines"] if l["speaker"] == "builder"]
        self.assertTrue(b[0]["on_air"] and b[0]["withdrawn"])
        kinds = [(l["speaker"], l["kind"]) for l in on_air(ep)]
        i = kinds.index(("host", "repeat"))
        self.assertEqual((kinds[i - 1], kinds[i + 1]), (("verifier", "answer"), ("builder", "withdraw")))
        self.assertEqual(ep["withdrawn"], [b[0]["i"]])
        ep, m = self.run_ep()
        self.assertFalse([l for l in ep["lines"] if l["kind"] == "repeat"])          # a proven claim is never put back

    # ── QR7-1 / QR7-2 ──

    def test_a_host_question_is_a_question_only(self):
        ok = radio.host_question_ok
        for q in ("Is that actually proven?", "Architect, what did it cost?", "And Builder, which part was hardest?"):
            self.assertTrue(ok(q), q)
        for q in ("The README says it is built. Was that walk done today?", "So the gate merged?", "Good."):
            self.assertFalse(ok(q), q)
        for d in self.cast:
            if d["id"] != "host" and d["recap"] and d["reads"]["question"]:
                self.assertTrue(ok(d["reads"]["question"]), d["id"])

    def test_a_restating_follow_up_is_re_asked_once_then_templated(self):
        bad = J({"action": "ask", "to": "architect", "question": "The README says it is walked. Was that today?"})
        good = J({"action": "ask", "to": "architect", "question": "Architect, when was that decided?"})
        ep, m = self.run_ep({("host", "followup"): [bad, good]})
        fus = [v for k, v in m.calls if k == ("host", "followup")]
        self.assertEqual(len(fus), 2)
        self.assertIn("restate", fus[1]["retry"])
        self.assertEqual([l["text"] for l in on_air(ep) if l["kind"] == "followup"], ["Architect, when was that decided?"])
        ep, m = self.run_ep({("host", "followup"): [bad, bad]})
        self.assertEqual([l["text"] for l in on_air(ep) if l["kind"] == "followup"], ["Architect, can you say more about that?"])

    def test_an_unmerged_claim_about_a_merged_thing_is_refused_and_re_asked_once(self):
        wrong = J({"answer": "I know the violence gate is only a candidate release, unmerged.", "label": "grounded", "source": "C1"})
        right = J({"answer": "I know the violence gate is now part of the screen.", "label": "grounded", "source": "C1"})
        ep, m = self.run_ep({("desk", "builder"): [wrong, right]})
        calls = [v for k, v in m.calls if k == ("desk", "builder")]
        self.assertEqual(len(calls), 2)
        self.assertIn(MERGE, calls[1]["retry"])
        self.assertEqual([l["text"] for l in on_air(ep) if l["speaker"] == "builder"],
                         ["I know the violence gate is now part of the screen."])


class NoteAndVoiceCase(FixtureCase):
    def setUp(self):
        super().setUp()
        self.cast = radio.load_cast(CAST, LOCK)
        self.fx.tell()
        self.inp = self.fx.inputs()
        self.ep = radio.run_episode(self.inp, self.cast, radio.FakeModel(), vault=self.fx.vault, memory=self.fx.memory)

    def test_the_script_is_markdown_ready_to_paste(self):
        """QR-19: script.md is the export: frontmatter, the cast, one line per speaker turn with its source."""
        t = radio.script_md(self.ep, self.cast, {"kind": "recap", "title": "Sidebar (2026-10-17)",
                                                 "created": "2026-10-17T05:00:00Z"})
        fm = t.split("---")[1]
        for k in ('title: "Sidebar (2026-10-17)"', "date: 2026-10-17", "tags: [quorum, radio, recap, sidebar]", "summary:"):
            self.assertIn(k, fm)
        self.assertIn("calls: %d of 14" % self.ep["calls"]["total"], t)
        self.assertIn("inputs: the day's stories (1 of 1 session(s) told; no git log, no note diffs)", t)
        self.assertIn("## Script", t)
        self.assertIn("## Verifier reads", t)
        self.assertNotIn("brainstorm", t.lower())
        for l in self.ep["lines"]:
            if l["on_air"]:
                self.assertIn(l["text"], t)
                self.assertIn(radio.voice_of(self.cast, l["speaker"]), t)

    def test_an_on_line_callback_sees_each_line_as_it_lands(self):
        seen = []
        ep = radio.run_episode(self.inp, self.cast, radio.FakeModel(), vault=self.fx.vault, memory=self.fx.memory,
                               on_line=seen.append)
        self.assertEqual([l["i"] for l in seen], [l["i"] for l in ep["lines"]])

    def test_the_voice_job_binds_each_line_to_its_speakers_voice_and_pan(self):
        job = radio.voice_job(self.ep, self.cast)
        on = [l for l in self.ep["lines"] if l["on_air"]]
        self.assertEqual(len(job["lines"]), len(on))
        by = {d["id"]: d for d in self.cast}
        for j, l in zip(job["lines"], on):
            self.assertEqual(j["voice"], by[l["speaker"]]["voice"])
            self.assertEqual(j["pan"], by[l["speaker"]]["pan_value"])
            self.assertGreater(j["pause"], 0)

    def test_the_voice_job_speaks_no_symbols(self):
        ep = {"lines": [{"i": 0, "speaker": "host", "kind": "open", "text": "Good ☠☠☠ evening ⭐ ✅ — all.",
                         "on_air": True}]}
        self.assertEqual(radio.voice_job(ep, self.cast)["lines"][0]["text"], "Good evening — all.")

    def test_pauses_come_from_structure(self):
        P = radio.pause_before
        q = {"speaker": "host", "kind": "ask", "text": "What moved?"}
        a = {"speaker": "builder", "kind": "answer", "text": "x"}
        s = {"speaker": "host", "kind": "signoff", "text": "Good night."}
        self.assertGreater(P(q, a), P(a, {"speaker": "architect", "kind": "answer", "text": "y"}))
        self.assertGreater(P(a, s), P(q, a))
        self.assertEqual(P(None, q), radio.PAUSES["lead"] * radio.NIGHT_STRETCH)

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


class ApiModelCase(FixtureCase):
    def test_the_api_model_keeps_its_calls_cost(self):
        t = story_test.Recording({})
        m = radio.ApiModel(transport=lambda *a: (200, {}, json.dumps({
            "model": "claude-sonnet-5-5", "content": [{"type": "text", "text": "{\"say\": \"hi\"}"}], "stop_reason": "end_turn",
            "usage": {"input_tokens": 1000, "output_tokens": 100}}).encode()))
        self.assertEqual(m("host", "s", "u", {}), "{\"say\": \"hi\"}")
        m("host", "s", "u", {})
        self.assertEqual(m.calls, 2)
        self.assertAlmostEqual(m.cost, 2 * (1000 * 2 + 100 * 10) / 1e6)
        self.assertEqual(m.model, "claude-sonnet-5-5")
        del t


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
        return [m for m in self.fx.store.list(NOW) if m["title"] != "Sidebar (2026-10-15)"]

    def test_a_recap_with_no_stories_makes_them_first_with_no_claude_on_path(self):
        """#136 + §6.1/§6.5: the stories are made first (fake model), then the episode; no `claude` anywhere."""
        bare = "/usr/bin:/bin"
        self.assertIsNone(shutil.which('claude', path=bare))
        self.assertFalse((self.fx.store_root / "stories").exists())
        p = self.cli("sidebar", "--fake", "--no-voice", path=bare)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue((self.fx.store_root / "stories" / "5e551000-0000-0000-0000-0000000000aa.json").exists())
        [m] = self.episodes()
        self.assertEqual((m["kind"], m["project"], m["title"], m["status"], m["kept"]),
                         ("recap", "sidebar", "Sidebar (2026-10-17)", "unvoiced", False))
        self.assertIn(m["id"], p.stdout)
        md = self.fx.store.script_md(m["id"])
        self.assertIn("Builder", md)
        self.assertIn("1 of 1 session(s) told", md)
        self.assertIn("stories: checking 1 session(s) of sidebar first", p.stderr)
        self.assertFalse((self.fx.config / "anthropic-spend.json").exists())        # the fake spends nothing

    def test_events_stream_each_line_then_done(self):
        p = self.cli("sidebar", "--fake", "--no-voice", "--events")
        self.assertEqual(p.returncode, 0, p.stderr)
        ev = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual((ev[0]["event"], ev[0]["kind"]), ("started", "recap"))
        self.assertEqual(ev[-1]["event"], "done")
        self.assertEqual(ev[-1]["id"], ev[0]["id"])
        lines = [e for e in ev if e["event"] == "line"]
        self.assertEqual(lines[0]["line"]["speaker"], "host")
        self.assertFalse([e for e in ev if e["event"] == "room"])
        ts = [e["t"] for e in ev]
        self.assertEqual(ts, sorted(ts))
        self.assertEqual(sorted(self.episodes()[0]["timings"]), ["script", "stories", "total"])

    def test_nothing_today_refuses_at_zero_cost(self):
        p = self.cli("meridian", "--no-voice")       # not --fake: a model call would fail the test env
        self.assertEqual(p.returncode, 1)
        self.assertIn("nothing on meridian today", p.stderr)
        self.assertEqual(self.episodes(), [])
        self.assertFalse((self.fx.config / "anthropic-spend.json").exists())

    def test_an_inactive_project_is_refused(self):
        f = self.fx.vault / "06_Metadata" / "quorum-projects.json"
        d = json.loads(f.read_text())
        d["projects"]["sidebar"]["active"] = False
        f.write_text(json.dumps(d))
        p = self.cli("sidebar", "--fake", "--no-voice")
        self.assertEqual(p.returncode, 2)
        self.assertIn("inactive", p.stderr)

    def test_inputs_prints_todays_stories_as_json(self):
        self.fx.tell()
        p = self.cli("inputs", "sidebar")
        self.assertEqual(p.returncode, 0, p.stderr)
        o = json.loads(p.stdout)
        self.assertEqual((o["project"], o["since"][:19], o["told"]), ("sidebar", "2026-10-16T15:00:00", 1))

    def test_with_operator_and_an_unknown_with(self):
        p = self.cli("sidebar", "--fake", "--no-voice", "--with", "operator")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("| Operator | `am_puck` |", self.fx.store.script_md(self.episodes()[0]["id"]).split("## Script")[0])
        self.assertEqual(self.cli("sidebar", "--fake", "--no-voice", "--with", "builder").returncode, 2)

    def test_today_only(self):
        for args in (["sidebar", "week"], ["sidebar", "yesterday"], ["sidebar", "2026-10-15"],
                     ["sidebar", "--since", "2026-10-16T00:00:00Z"], ["sidebar", "--until", "2026-10-16T00:00:00Z"]):
            p = self.cli(*args, "--fake", "--no-voice")
            self.assertEqual(p.returncode, 2, args)
            self.assertIn("Today only", p.stderr)
        self.assertEqual(self.episodes(), [])

    def test_brainstorm_and_tonight_are_gone(self):
        p = self.cli("brainstorm", "sidebar", "Should the gate run first?")
        self.assertEqual(p.returncode, 2)
        self.assertIn("removed", p.stderr)
        p = self.cli("tonight")
        self.assertEqual(p.returncode, 2)
        self.assertIn("quorum radio <project>", p.stderr)
        p = self.cli("dance")
        self.assertEqual(p.returncode, 2)
        self.assertIn("sidebar", p.stderr)


class SpokenIdCase(unittest.TestCase):
    def test_a_cited_source_id_is_never_read_aloud(self):
        s = radio.strip_echoes("I know the API serves audio with Range (C2). So the smallest slice is one file (R1, E3).")
        self.assertEqual(s, "I know the API serves audio with Range. So the smallest slice is one file.")
        self.assertEqual(radio.strip_echoes("Line one (the opener) stays."), "Line one (the opener) stays.")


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
