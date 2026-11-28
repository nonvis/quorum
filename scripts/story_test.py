#!/usr/bin/env python3
"""Tests for scripts/story.py — today's sessions and the session→project rule, the condensed span,
what came out (by code), the vault-note deltas, and the incremental checks: nothing new = no call, a
second check sends only the new part (with the story so far and the note lines added since), a file
that shrank or changed under the offset rebuilds, a long span is cut into chunks, the cap stops a
check before anything is sent. Synthetic JSONL transcripts under a temp HOME, a temp git vault, a temp
store and config; the model is a recording transport (never the network, never the real key).
Run: python3 scripts/story_test.py
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import story  # noqa: E402

NOW = datetime(2026, 10, 17, 5, 0, tzinfo=timezone.utc)       # 14:00 KST
KEY = "sk-ant-api03-STORYTESTKEY-0000000000-abcd"


def ts(h, m=0, s=0):
    return "2026-10-17T%02d:%02d:%02d.000Z" % (h, m, s)


def git(cwd, *args, env=None):
    e = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    e.update(env or {})
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=e, check=True, capture_output=True, text=True).stdout


class Transcript:
    """One session file: records appended one JSON object a line, as Claude Code writes them."""

    def __init__(self, path, cwd):
        self.path, self.cwd, self.n = Path(path), str(cwd), 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch()

    @property
    def sid(self):
        return self.path.stem

    def add(self, rec, mtime=None):
        self.n += 1
        rec.setdefault("uuid", "%s-%04d" % (self.sid[:8], self.n))
        rec.setdefault("cwd", self.cwd)
        rec.setdefault("sessionId", self.sid)
        with open(self.path, "a") as f:
            f.write(json.dumps(rec) + "\n")
        t = (mtime or NOW - timedelta(minutes=2)).timestamp()
        os.utime(self.path, (t, t))
        return rec

    def prompt(self, text, at):
        return self.add({"type": "user", "timestamp": at, "origin": {"kind": "human"}, "promptSource": "typed",
                         "message": {"role": "user", "content": text}})

    def say(self, text, at):
        return self.add({"type": "assistant", "timestamp": at,
                         "message": {"role": "assistant", "content": [{"type": "text", "text": text}]}})

    def think(self, at):
        return self.add({"type": "assistant", "timestamp": at,
                         "message": {"role": "assistant", "content": [{"type": "thinking", "thinking": "SECRET-THOUGHT"}]}})

    def tool(self, name, inp, at, tid=None):
        tid = tid or "toolu_%s_%04d" % (self.sid[:6], self.n + 1)
        self.add({"type": "assistant", "timestamp": at, "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
        return tid

    def result(self, tid, text, at, is_error=False):
        return self.add({"type": "user", "timestamp": at, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": text, "is_error": is_error}]}})

    def noise(self, at):
        self.add({"type": "attachment", "timestamp": at, "attachment": {"type": "x", "content": "ATTACHMENT-NOISE"}})
        self.add({"type": "api-request", "timestamp": at, "params": {"x": "API-NOISE"}})
        self.add({"type": "user", "timestamp": at, "isMeta": True, "message": {"role": "user", "content": "META-NOISE"}})
        self.add({"type": "user", "timestamp": at, "origin": {"kind": "task-notification"},
                  "message": {"role": "user", "content": "<task-notification>TASK-NOISE</task-notification>"}})
        self.add({"type": "mode", "mode": "x"})


class Recording:
    """The model: records each request's prompt and answers with the next scripted story reply."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self, method, url, headers, body, timeout):
        b = json.loads(body)
        self.prompts.append(b["messages"][0]["content"])
        r = self.replies.pop(0) if len(self.replies) > 1 else (self.replies[0] if self.replies else {})
        full = {"big_picture": "", "now": "", "new_decisions": [], "output_lines": [], "open": []}
        full.update(r)
        return 200, {}, json.dumps({"model": b["model"], "content": [{"type": "text", "text": json.dumps(full)}],
                                    "stop_reason": "end_turn",
                                    "usage": {"input_tokens": len(body) // 4, "output_tokens": 40}}).encode()


def never(*a):
    raise AssertionError("a call was made")


class StoryFixture:
    PROJECTS = {"v": 1, "projects": {
        "sidebar": {"name": "Sidebar", "notes": ["01_Projects/Sidebar/13 - *.md"], "folders": ["01_Projects/Sidebar"],
                    "repos": ["sidebar"], "concept": []},
        "quorum": {"name": "Quorum", "notes": ["01_Projects/Quorum/15 - *.md"], "folders": ["01_Projects/Quorum"],
                   "repos": ["quorum"], "concept": []},
        "meridian": {"name": "Meridian", "notes": ["01_Projects/Meridian/08 - *.md"], "folders": ["01_Projects/Meridian"],
                     "repos": ["meridian"], "concept": []}}}

    def __init__(self, root):
        self.root = Path(root)
        self.home = self.root / "home"
        self.vault = self.home / "vault"
        self.store_root = self.root / "store"
        self.config = self.root / "config"
        self.projects_dir = self.home / ".claude" / "projects"
        (self.vault / "06_Metadata").mkdir(parents=True)
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(self.PROJECTS))
        git(self.vault, "init", "-q", "-b", "main")
        self.note("01_Projects/Sidebar/13 - Briefing (rolling).md", "---\nsummary: \"the briefing\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\n")
        self.note("01_Projects/Quorum/15 - Briefing (rolling).md", "---\nsummary: \"q\"\n---\n# Q\n")
        self.commit("2026-10-16T10:00:00Z")
        self.repo = self.home / "nonvis" / "sidebar"
        self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("a\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "first")
        self.roots = [self.home / "nonvis"]
        self.env_keep = {k: os.environ.get(k) for k in ("HOME", "QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE")}
        os.environ["HOME"] = str(self.home)
        os.environ["QUORUM_CONFIG_DIR"] = str(self.config)
        os.environ.pop("QUORUM_MODEL_FAKE", None)
        model_api.save_key(KEY)
        story._REPO_OF.clear()

    def restore(self):
        for k, v in self.env_keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def note(self, rel, text):
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return p

    def commit(self, when):
        git(self.vault, "add", "-A")
        git(self.vault, "commit", "-qm", "notes", "--allow-empty", env={"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when})

    def session(self, cwd, sid="5e551000-aaaa-bbbb-cccc-000000000001", where=None):
        munged = "".join("-" if c in "/." else c for c in str(where or cwd))
        return Transcript(self.projects_dir / munged / ("%s.jsonl" % sid), cwd)

    def projects(self):
        return json.loads(json.dumps(self.PROJECTS))["projects"]

    def sessions(self, pid):
        pr = {k: dict(v, active=True) for k, v in self.projects().items()}
        return story.today_sessions(pid, pr, self.vault, self.roots, NOW, store_root=self.store_root)

    def refresh(self, pid, transport, **kw):
        pr = {k: dict(v, active=True) for k, v in self.projects().items()}
        logs = []
        r = story.refresh_project(pid, pr, self.vault, self.roots, kw.pop("now", NOW), store_root=self.store_root,
                                  transport=transport, log=logs.append, **kw)
        r["logs"] = logs
        return r

    def view(self, pid, **kw):
        pr = {k: dict(v, active=True) for k, v in self.projects().items()}
        return story.project_story(pid, pr, self.vault, store_root=self.store_root, now=kw.pop("now", NOW),
                                   roots=self.roots, **kw)

    def a_day(self):
        """A vault session about Sidebar: a prompt, a reply, a note written, a commit and a push, noise."""
        t = self.session(self.vault)
        t.prompt("<system-reminder>REMINDER-NOISE</system-reminder>let's move the gate before the screen, "
                 "and keep v0.5 as the default", ts(1))
        t.noise(ts(1, 1))
        t.think(ts(1, 2))
        t.say("I'll move the gate first and write the design note.", ts(1, 3))
        note = self.note("01_Projects/Sidebar/13 - Briefing (rolling).md",
                         "---\nsummary: \"the briefing, gate first\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\nNEW-LINE-THREE\n")
        tid = t.tool("Edit", {"file_path": str(note), "old_string": "x", "new_string": "y"}, ts(1, 4))
        t.result(tid, "The file was edited. " + "R" * 500, ts(1, 5))
        tid = t.tool("Bash", {"command": 'git add "01_Projects/Sidebar/13 - Briefing (rolling).md" && '
                                         'git commit -q -m "Sidebar 13: the gate moves first" && git log --oneline -1'}, ts(1, 6))
        t.result(tid, "abc1234 Sidebar 13: the gate moves first", ts(1, 7))
        tid = t.tool("Bash", {"command": "git push -q origin main"}, ts(1, 8))
        t.result(tid, "", ts(1, 9))
        return t


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = StoryFixture(self.tmp.name)

    def tearDown(self):
        self.fx.restore()
        self.tmp.cleanup()


class SessionsCase(Base):
    def test_the_session_to_project_rule(self):
        fx = self.fx
        a = fx.session(fx.repo, "aaaaaaaa-0000-0000-0000-000000000001")                # cwd inside the repo
        a.prompt("fix the screen", ts(1))
        b = fx.session(fx.vault, "bbbbbbbb-0000-0000-0000-000000000002")               # a vault session writing Quorum
        b.prompt("write the radio note", ts(2))
        b.tool("Write", {"file_path": str(fx.vault / "01_Projects/Quorum/18 - Radio.md"), "content": "x"}, ts(2, 1))
        c = fx.session(fx.vault, "cccccccc-0000-0000-0000-000000000003")               # writes under both: shows under both
        c.prompt("both", ts(3))
        c.tool("Write", {"file_path": str(fx.vault / "01_Projects/Quorum/19 - X.md"), "content": "x"}, ts(3, 1))
        c.tool("Edit", {"file_path": str(fx.repo / "a.txt")}, ts(3, 2))
        d = fx.session(fx.home / ".cache" / "quorum" / "radio" / "session", "dddddddd-0000-0000-0000-000000000004")
        d.prompt("a claude -p call", ts(3))                                            # Radio's own old sessions
        e = fx.session(fx.repo, "eeeeeeee-0000-0000-0000-000000000005")
        e.prompt("yesterday", "2026-10-16T05:00:00.000Z")
        os.utime(e.path, (NOW.timestamp() - 86400, NOW.timestamp() - 86400))          # not written today
        sub = fx.projects_dir / a.path.parent.name / a.sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(a.path.read_text())                         # a subagent's own transcript
        wt = fx.home / "nonvis" / "sidebar-wt"
        git(fx.repo, "worktree", "add", "-q", "--detach", str(wt))                    # a worktree counts as its repo
        f = fx.session(wt, "ffffffff-0000-0000-0000-000000000006")
        f.prompt("in a worktree", ts(4))
        ids = lambda pid: sorted(s["id"][:8] for s in fx.sessions(pid))
        self.assertEqual(ids("sidebar"), ["aaaaaaaa", "cccccccc", "ffffffff"])
        self.assertEqual(ids("quorum"), ["bbbbbbbb", "cccccccc"])
        self.assertEqual(ids("meridian"), [])
        s = next(x for x in fx.sessions("sidebar") if x["id"].startswith("aaaa"))
        self.assertEqual((s["prompt"], s["started"], s["live"]), ("fix the screen", ts(1), True))

    def test_the_scan_is_cached_per_file_and_reads_only_new_bytes(self):
        t = self.fx.a_day()
        self.fx.sessions("sidebar")
        cache = json.loads((self.fx.store_root / "stories" / ".scan.json").read_text())
        e = cache["files"][str(t.path)]
        self.assertEqual(e["offset"], t.path.stat().st_size)
        t.prompt("more", ts(2))
        [s] = self.fx.sessions("sidebar")
        self.assertEqual(s["offset"], t.path.stat().st_size)
        self.assertEqual(s["last"], ts(2))


class SpanCase(Base):
    def test_the_condensed_span(self):
        t = self.fx.a_day()
        tid = t.tool("Agent", {"description": "read the gate", "subagent_type": "reader", "prompt": "P" * 900}, ts(2))
        t.result(tid, "REPORT " + "x" * 3000, ts(2, 1))
        t.add({"type": "user", "timestamp": ts(2, 2), "origin": {"kind": "human"},
               "message": {"role": "user", "content": "<command-name>/clear</command-name>"}})
        items = story.read_span(t.path, 0, t.path.stat().st_size, {}, os.path.realpath(self.fx.vault), str(self.fx.home))
        text = "\n".join(x for it in items for x in it["lines"])
        self.assertIn("[10:00] SANG: let's move the gate before the screen, and keep v0.5 as the default", text)
        self.assertIn("[10:03] CLAUDE: I'll move the gate first", text)
        self.assertIn("TOOL Edit 01_Projects/Sidebar/13 - Briefing (rolling).md", text)
        self.assertIn("TOOL Agent read the gate (reader)", text)
        for noise in ("REMINDER-NOISE", "ATTACHMENT-NOISE", "API-NOISE", "META-NOISE", "TASK-NOISE", "SECRET-THOUGHT",
                      "/clear", "P" * 300):
            self.assertNotIn(noise, text)
        res = [x for x in text.splitlines() if x.startswith("RESULT: The file was edited")][0]
        self.assertLessEqual(len(res) - len("RESULT: "), story.RESULT_CHARS)   # a tool's output: its first 200 characters
        rep = [x for x in text.splitlines() if x.startswith("AGENT REPORT: REPORT")][0]
        self.assertGreater(len(rep), 1000)                                  # a subagent's report: up to 1500
        self.assertLessEqual(len(rep) - len("AGENT REPORT: "), story.AGENT_CHARS)
        self.assertTrue(all(len(x) <= story.TOOL_CHARS for x in text.splitlines() if x.startswith("TOOL ")))

    def test_what_came_out_is_found_by_code(self):
        t = self.fx.a_day()
        tid = t.tool("Bash", {"command": "quorum web start 2>&1 | tail -3"}, ts(2))
        t.result(tid, "Radio Studio on http://127.0.0.1:4747", ts(2, 1))
        tid = t.tool("Bash", {"command": "grep -n 'npm run dev' README.md"}, ts(2, 2))      # an argument, not a server
        t.result(tid, "12: npm run dev", ts(2, 3))
        tid = t.tool("Bash", {"command": 'git commit -m "will fail"'}, ts(2, 4))
        t.result(tid, "nothing to commit, working tree clean", ts(2, 5), is_error=True)
        tid = t.tool("Bash", {"command": "cd x && git commit -m \"$(cat <<'EOF'\nHeredoc subject line\n\nbody\nEOF\n)\""}, ts(2, 6))
        t.result(tid, "[main 9f9f9f9] Heredoc subject line\n 1 file changed", ts(2, 7))
        self.fx.refresh("sidebar", Recording({"big_picture": "bp"}))
        out = self.fx.view("sidebar")["sessions"][0]["story"]["outputs"]
        got = [(o["kind"], o["text"], o["ref"]) for o in out]
        self.assertIn(("commit", "Sidebar 13: the gate moves first", "abc1234"), got)
        self.assertIn(("commit", "Heredoc subject line", "9f9f9f9"), got)
        self.assertIn(("push", "pushed vault", "origin/main"), got)
        self.assertIn(("server", "started quorum web start", "http://127.0.0.1:4747"), got)
        # The briefing existed before the session: with no line from the model it reads "Updated", never its summary.
        self.assertIn(("note", "Updated: 13 - Briefing (rolling)", "01_Projects/Sidebar/13 - Briefing (rolling).md"), got)
        self.assertEqual(len(got), 5, got)
        self.assertEqual(set(out[0]), {"kind", "text", "ref", "at", "new"})


class CheckCase(Base):
    def test_a_first_check_sends_the_span_and_only_the_note_lines_added_today(self):
        self.fx.a_day()
        self.fx.note("01_Projects/Sidebar/60 - New Design.md", "---\nsummary: \"new\"\n---\n# N\n\nUNTRACKED-LINE\n")
        t = self.fx.session(self.fx.vault)
        t.tool("Write", {"file_path": str(self.fx.vault / "01_Projects/Sidebar/60 - New Design.md"), "content": "x"}, ts(1, 10))
        rec = Recording({"big_picture": "The gate moves first.", "now": "writing the note",
                         "new_decisions": [{"text": "Move the gate before the screen", "by": "you",
                                            "quote": "move the gate before the screen"},
                                           {"text": "Keep the old default", "by": "claude", "quote": "ignored"}],
                         "open": ["walk the gate"]})
        r = self.fx.refresh("sidebar", rec)
        self.assertEqual(len(rec.prompts), 1)
        p = rec.prompts[0]
        self.assertIn("nothing yet", p)
        self.assertIn("SANG: let's move the gate", p)
        self.assertIn("NEW-LINE-THREE", p)                    # the line the session added
        self.assertNotIn("OLD-LINE-ONE", p)                   # lines from before the session are not sent
        self.assertIn("summary: the briefing, gate first", p)
        self.assertIn("UNTRACKED-LINE", p)                    # a new, untracked note is all added
        self.assertIn("ref commit:abc1234", p)
        s = self.fx.view("sidebar")["sessions"][0]
        st = s["story"]
        self.assertEqual((st["big_picture"], st["now"], st["open"]), ("The gate moves first.", "writing the note", ["walk the gate"]))
        self.assertEqual([(d["by"], d["quote"], d["new"]) for d in st["decisions"]],
                         [("you", "move the gate before the screen", True), ("claude", None, True)])
        self.assertEqual(st["decisions"][0]["at"], ts(1))     # a quoted decision is dated by its prompt
        self.assertGreater(s["last_check_usd"], 0)
        self.assertEqual(s["pending"], 0)
        self.assertEqual(r["sessions"][0]["added"], {"decisions": 2, "outputs": 4})

    def test_an_unchanged_second_check_makes_no_call(self):
        self.fx.a_day()
        self.fx.refresh("sidebar", Recording({"big_picture": "bp"}))
        r = self.fx.refresh("sidebar", never)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["cost_usd"], 0.0)
        self.assertEqual(r["sessions"][0]["calls"], 0)
        s = self.fx.view("sidebar")["sessions"][0]
        self.assertEqual(s["last_check_usd"], 0.0)            # the last check found nothing new: $0
        self.assertIsNotNone(s["checked_at"])

    def test_a_second_check_sends_only_the_new_part_and_the_note_lines_added_since(self):
        t = self.fx.a_day()
        self.fx.refresh("sidebar", Recording({"big_picture": "The gate moves first.",
                                               "new_decisions": [{"text": "Move the gate first", "by": "you",
                                                                  "quote": "move the gate before the screen"}],
                                               "open": ["walk the gate"]}))
        t.prompt("now walk it and tell me", ts(3))
        t.say("Walking it.", ts(3, 1))
        p = self.fx.note("01_Projects/Sidebar/13 - Briefing (rolling).md",
                         "---\nsummary: \"the briefing, gate first\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\nNEW-LINE-THREE\nLINE-FOUR-LATER\n")
        t.tool("Edit", {"file_path": str(p)}, ts(3, 2))
        rec = Recording({"big_picture": "The gate moved first and was walked.",
                         "new_decisions": [{"text": "Move the gate first", "by": "you", "quote": ""},
                                           {"text": "Walk it on main", "by": "claude", "quote": ""}],
                         "open": []})
        self.fx.refresh("sidebar", rec)
        [p2] = rec.prompts
        self.assertIn("Big picture: The gate moves first.", p2)              # the story so far
        self.assertIn("1. [you] Move the gate first", p2)
        self.assertIn("SANG: now walk it and tell me", p2)                   # the new part
        self.assertNotIn("let's move the gate", p2)                          # not the part already told
        self.assertNotIn("Sidebar 13: the gate moves first", p2)
        self.assertIn("LINE-FOUR-LATER", p2)                                 # the note's lines added since the last check
        self.assertNotIn("NEW-LINE-THREE", p2)
        st = self.fx.view("sidebar")["sessions"][0]["story"]
        self.assertEqual([d["text"] for d in st["decisions"]], ["Move the gate first", "Walk it on main"])  # appended, never rewritten
        self.assertEqual([d["new"] for d in st["decisions"]], [False, True])
        self.assertEqual(st["decisions"][0]["quote"], "move the gate before the screen")
        self.assertEqual(st["big_picture"], "The gate moved first and was walked.")
        self.assertEqual(st["open"], [])

    def test_a_span_of_tools_only_makes_no_call_but_keeps_what_came_out(self):
        t = self.fx.a_day()
        self.fx.refresh("sidebar", Recording({"big_picture": "bp"}))
        tid = t.tool("Bash", {"command": 'git commit -qm "Tools only" && git log --oneline -1'}, ts(4))
        t.result(tid, "def5678 Tools only", ts(4, 1))
        r = self.fx.refresh("sidebar", never)
        self.assertEqual(r["sessions"][0]["added"], {"decisions": 0, "outputs": 1})
        out = self.fx.view("sidebar")["sessions"][0]["story"]["outputs"]
        self.assertEqual([(o["text"], o["new"]) for o in out if o["kind"] == "commit"][-1], ("Tools only", True))
        self.assertTrue(any("no call" in x for x in r["logs"]))

    def test_a_shrunk_file_rebuilds_from_the_start(self):
        t = self.fx.a_day()
        self.fx.refresh("sidebar", Recording({"big_picture": "first"}))
        lines = t.path.read_text().splitlines(keepends=True)
        t.path.write_text("".join(lines[:10]))              # still the prompt and the note's edit
        os.utime(t.path, (NOW.timestamp() - 60,) * 2)
        rec = Recording({"big_picture": "rebuilt"})
        r = self.fx.refresh("sidebar", rec)
        self.assertTrue(r["sessions"][0]["rebuilt"])
        self.assertIn("nothing yet", rec.prompts[0])
        self.assertIn("SANG: let's move the gate", rec.prompts[0])
        self.assertEqual(self.fx.view("sidebar")["sessions"][0]["story"]["big_picture"], "rebuilt")

    def test_another_record_at_the_offset_rebuilds(self):
        t = self.fx.a_day()
        self.fx.refresh("sidebar", Recording({"big_picture": "first"}))
        lines = t.path.read_text().splitlines(keepends=True)
        last = json.loads(lines[-1])
        last["uuid"] = "x" * len(last["uuid"])                  # same length, another record
        lines[-1] = json.dumps(last) + "\n"
        t.path.write_text("".join(lines))
        os.utime(t.path, (NOW.timestamp() - 60,) * 2)
        rec = Recording({"big_picture": "rebuilt"})
        self.assertTrue(self.fx.refresh("sidebar", rec)["sessions"][0]["rebuilt"])
        self.assertEqual(len(rec.prompts), 1)

    def test_a_long_first_span_is_cut_into_chunks_one_call_each_in_order(self):
        t = self.fx.session(self.fx.vault)
        t.tool("Write", {"file_path": str(self.fx.vault / "01_Projects/Sidebar/61 - Long.md")}, ts(1))
        self.fx.note("01_Projects/Sidebar/61 - Long.md", "# L\n\nLONG-NOTE\n")
        for k in range(30):
            t.prompt("PROMPT-%02d " % k + "w" * 900, ts(1, k + 1))
        old = story.CHUNK_CHARS
        story.CHUNK_CHARS = 5000
        try:
            rec = Recording({"big_picture": "after part 1"}, {"big_picture": "after part 2"}, {"big_picture": "after the rest"})
            r = self.fx.refresh("sidebar", rec)
        finally:
            story.CHUNK_CHARS = old
        n = len(rec.prompts)
        self.assertGreaterEqual(n, 5)
        self.assertEqual(r["sessions"][0]["calls"], n)
        self.assertIn("PROMPT-00", rec.prompts[0])
        self.assertNotIn("PROMPT-29", rec.prompts[0])
        self.assertIn("Big picture: after part 1", rec.prompts[1])          # each chunk carries the story so far
        self.assertIn("part 2 of %d" % n, rec.prompts[1])
        self.assertIn("PROMPT-29", rec.prompts[-1])
        self.assertTrue(all(len(p) < 5000 + 4000 for p in rec.prompts))

    def test_the_cap_stops_a_check_before_anything_is_sent(self):
        self.fx.a_day()
        m = model_api.month_of(NOW)
        (self.fx.config / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": 19.999, "calls": 1}}}))
        r = self.fx.refresh("sidebar", never)
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("cap", r["errors"][0])
        self.assertIsNone(self.fx.view("sidebar")["sessions"][0]["story"])   # nothing landed; the next check starts over

    def test_an_edited_note_never_shows_its_old_summary(self):
        """11-28: "00 - Concept" read its old summary ("empty at creation") after an edit. An edited note says what
        changed (the model is asked for a line for every note) or only "Updated: <title>"; only a note the session
        made may be told by its summary."""
        fx = self.fx
        fx.note("01_Projects/Sidebar/00 - Concept.md", "---\nsummary: \"OLD-SUMMARY empty at creation\"\n---\n# C\n\nOld.\n")
        fx.commit("2026-10-16T11:00:00Z")
        t = fx.session(fx.vault)
        t.prompt("rewrite the concept for the specialist", ts(1))
        p = fx.note("01_Projects/Sidebar/00 - Concept.md",
                    "---\nsummary: \"OLD-SUMMARY empty at creation\"\n---\n# C\n\nOld.\nNow for the SPECIALIST.\n")
        t.tool("Edit", {"file_path": str(p)}, ts(1, 1))
        n = fx.note("01_Projects/Sidebar/62 - Fresh Design.md", "---\nsummary: \"FRESH-SUMMARY the new design\"\n---\n# F\n")
        t.tool("Write", {"file_path": str(n)}, ts(1, 2))
        rec = Recording({"big_picture": "bp"})
        fx.refresh("sidebar", rec)
        prompt = rec.prompts[0]
        self.assertIn("output_lines entry for each", prompt)
        self.assertIn("<<<note ref 01_Projects/Sidebar/00 - Concept.md", prompt)
        self.assertIn("edited today", prompt)
        self.assertIn("new today", prompt)
        self.assertIn("EVERY vault note", story.SYSTEM)
        notes = {o["ref"]: o["text"] for o in fx.view("sidebar")["sessions"][0]["story"]["outputs"] if o["kind"] == "note"}
        self.assertEqual(notes["01_Projects/Sidebar/00 - Concept.md"], "Updated: 00 - Concept")
        self.assertEqual(notes["01_Projects/Sidebar/62 - Fresh Design.md"], "FRESH-SUMMARY the new design")
        self.assertNotIn("OLD-SUMMARY", json.dumps(fx.view("sidebar")))
        # The model's line wins; a later check shows it as the line so far and may replace it.
        t.prompt("and a second pass", ts(2))
        fx.note("01_Projects/Sidebar/00 - Concept.md",
                "---\nsummary: \"OLD-SUMMARY empty at creation\"\n---\n# C\n\nOld.\nNow for the SPECIALIST.\nDesk first.\n")
        t.tool("Edit", {"file_path": str(p)}, ts(2, 1))
        rec = Recording({"big_picture": "bp", "output_lines": [{"ref": "00 - Concept", "text": "Now leads with the specialist."}]})
        fx.refresh("sidebar", rec)
        notes = {o["ref"]: o["text"] for o in fx.view("sidebar")["sessions"][0]["story"]["outputs"] if o["kind"] == "note"}
        self.assertEqual(notes["01_Projects/Sidebar/00 - Concept.md"], "Now leads with the specialist.")
        t.prompt("a third pass", ts(3))
        fx.note("01_Projects/Sidebar/00 - Concept.md",
                "---\nsummary: \"OLD-SUMMARY empty at creation\"\n---\n# C\n\nOld.\nNow for the SPECIALIST.\nDesk first.\nZ.\n")
        t.tool("Edit", {"file_path": str(p)}, ts(3, 1))
        rec = Recording({"big_picture": "bp"})
        fx.refresh("sidebar", rec)
        self.assertIn("line so far: Now leads with the specialist.", rec.prompts[0])

    def test_housekeeping_notes_never_come_out_and_are_never_sent(self):
        """A note map, the repo catalog and any "Auto-generated" note are housekeeping, not what came out."""
        fx = self.fx
        t = fx.session(fx.vault)
        t.prompt("write the design and file it", ts(1))
        for rel, text in (("01_Projects/Sidebar/201 - Note Map.md", "---\nsummary: \"An index\"\n---\nMAP-ROW\n"),
                          ("03_Resources/Dev Environment/07 - Repo Catalog — Checkouts (rolling).md",
                           "---\nsummary: \"The repos\"\n---\nCATALOG-ROW\n"),
                          ("01_Projects/Sidebar/202 - Index.md", "---\nsummary: \"Auto-generated index of notes\"\n---\nINDEX-ROW\n"),
                          ("01_Projects/Sidebar/63 - Real Design.md", "---\nsummary: \"the real design\"\n---\nREAL-ROW\n")):
            t.tool("Write", {"file_path": str(fx.note(rel, text))}, ts(1, 1))
        rec = Recording({"big_picture": "bp"})
        fx.refresh("sidebar", rec)
        sent = rec.prompts[0].split(">>>", 1)[1]           # past the transcript (its TOOL lines name every path)
        for gone in ("MAP-ROW", "CATALOG-ROW", "INDEX-ROW", "201 - Note Map", "Repo Catalog", "202 - Index"):
            self.assertNotIn(gone, sent)
        self.assertIn("REAL-ROW", sent)
        refs = [o["ref"] for o in fx.view("sidebar")["sessions"][0]["story"]["outputs"] if o["kind"] == "note"]
        self.assertEqual(refs, ["01_Projects/Sidebar/63 - Real Design.md"])
        self.assertTrue(story.housekeeping("x/201 - Note Map.md"))
        self.assertTrue(story.housekeeping("x/a.md", "Auto-generated index"))
        self.assertFalse(story.housekeeping("x/13 - Briefing (rolling).md", "Sidebar's rolling briefing"))

    def test_a_story_kept_before_the_fix_is_read_by_the_rule(self):
        """A state written before 11-28's fix (no `created`, the summary as the line, a note map listed) reads by the
        new rule: the edited note as "Updated", the note map gone."""
        self.fx.a_day()
        self.fx.refresh("sidebar", Recording({"big_picture": "bp"}))
        sp = self.fx.store_root / "stories" / "5e551000-aaaa-bbbb-cccc-000000000001.json"
        st = json.loads(sp.read_text())
        for o in st["story"]["outputs"]:
            if o["kind"] == "note":
                o.pop("created", None)
                o["text"] = "STALE-SUMMARY of the briefing"
        st["story"]["outputs"].append({"kind": "note", "text": "Auto-generated index of Sidebar notes", "key": "01_Projects/Sidebar/201 - Note Map.md",
                                       "ref": "01_Projects/Sidebar/201 - Note Map.md", "at": ts(1, 4), "auto": True, "check": 1})
        sp.write_text(json.dumps(st))
        out = self.fx.view("sidebar")["sessions"][0]["story"]["outputs"]
        self.assertEqual([o["text"] for o in out if o["kind"] == "note"], ["Updated: 13 - Briefing (rolling)"])

    def test_the_view_shape_is_the_contract(self):
        self.fx.a_day()
        v = self.fx.view("sidebar")
        self.assertEqual(set(v), {"project", "name", "day", "sessions"})
        self.assertEqual(v["day"], "2026-10-17")
        s = v["sessions"][0]
        self.assertEqual(set(s), {"id", "short", "started", "last", "live", "first_prompt", "cwd", "checked_at",
                                  "last_check_usd", "pending", "story"})
        self.assertEqual((s["story"], s["checked_at"], s["last_check_usd"]), (None, None, None))   # never checked
        self.assertGreater(s["pending"], 0)
        self.fx.refresh("sidebar", Recording({"big_picture": "bp", "new_decisions": [{"text": "d", "by": "claude", "quote": ""}]}))
        st = self.fx.view("sidebar")["sessions"][0]["story"]
        self.assertEqual(set(st), {"big_picture", "now", "decisions", "outputs", "open"})
        self.assertIsNone(st["now"])
        self.assertEqual(set(st["decisions"][0]), {"text", "by", "quote", "at", "new"})

    def test_stories_follow_the_seven_day_sweep(self):
        d = self.fx.store_root / "stories"
        d.mkdir(parents=True)
        old, fresh = d / "0ld0ld00-session.json", d / "fresh000-session.json"
        for f in (old, fresh):
            f.write_text("{}")
        os.utime(old, (NOW.timestamp() - 8 * 86400,) * 2)
        os.utime(fresh, (NOW.timestamp() - 86400,) * 2)
        story.sweep(d, NOW)
        self.assertEqual(sorted(x.name for x in d.glob("*.json")), [fresh.name])

    def test_the_cli_runs_a_fake_refresh_with_events(self):
        self.fx.a_day()
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        p = subprocess.run([sys.executable, str(HERE / "story.py"), "refresh", "sidebar", "--events", "--fake"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        ev = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual(ev[0], dict(ev[0], event="started", kind="story", project="sidebar"))
        sess = [e for e in ev if e["event"] == "session"]
        self.assertEqual(len(sess), 1)
        self.assertEqual(set(sess[0]) - {"t"}, {"event", "id", "changed", "cost_usd", "added"})
        self.assertTrue(sess[0]["changed"])
        self.assertEqual(ev[-1]["event"], "done")
        self.assertEqual(ev[-1]["cost_usd"], 0.0)
        self.assertFalse((self.fx.config / "anthropic-spend.json").exists())   # the fake spends nothing
        self.assertNotIn(KEY, p.stdout + p.stderr)
        p = subprocess.run([sys.executable, str(HERE / "story.py"), "sidebar"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Big picture: fake big_picture", p.stdout)
        self.assertIn("commit Sidebar 13: the gate moves first", p.stdout)


class SubagentCase(Base):
    """A subagent's writes are its parent session's (membership, what came out, the note deltas); its words never
    leave the Mac."""
    SECRETS = ("SUBAGENT-PROMPT-SECRET", "SUBAGENT-REPLY-SECRET", "SUBAGENT-RESULT-SECRET", "SUBAGENT-CONTENT-SECRET",
               "SUBAGENT-THOUGHT-SECRET")

    def parent_and_sub(self):
        fx = self.fx
        t = fx.session(fx.vault, "7a7a7a7a-0000-0000-0000-000000000007")      # a vault session that writes nothing itself
        t.prompt("have a subagent write the design note", ts(1))
        aid = t.tool("Agent", {"description": "write the design", "subagent_type": "doer", "prompt": "do it"}, ts(1, 1))
        sub = Transcript(t.path.with_suffix("") / "subagents" / "agent-a1b2c3d4.jsonl", fx.vault)
        sub.add({"type": "user", "timestamp": ts(1, 2), "isSidechain": True,
                 "message": {"role": "user", "content": "SUBAGENT-PROMPT-SECRET: write the design"}})
        sub.say("SUBAGENT-REPLY-SECRET writing it now", ts(1, 3))
        sub.add({"type": "assistant", "timestamp": ts(1, 3, 30), "message": {"role": "assistant", "content": [
            {"type": "thinking", "thinking": "SUBAGENT-THOUGHT-SECRET"}]}})
        n = fx.note("01_Projects/Sidebar/64 - Sub Design.md", "---\nsummary: \"the sub's design\"\n---\n# D\n\nSUB-NOTE-LINE\n")
        wid = sub.tool("Write", {"file_path": str(n), "content": "SUBAGENT-CONTENT-SECRET"}, ts(1, 4))
        sub.result(wid, "SUBAGENT-RESULT-SECRET file written", ts(1, 5))
        cid = sub.tool("Bash", {"command": 'git commit -q -m "Sub design note" && git log --oneline -1'}, ts(1, 6))
        sub.result(cid, "beef123 Sub design note", ts(1, 7))
        pid = sub.tool("Bash", {"command": "git push -q origin main"}, ts(1, 8))
        sub.result(pid, "", ts(1, 9))
        t.result(aid, "REPORT-FROM-THE-SUB: wrote the design note and committed it", ts(1, 10))
        pid = t.tool("Bash", {"command": "git push -q origin main"}, ts(1, 11))        # the parent pushes too: one push
        t.result(pid, "", ts(1, 12))
        return t, sub

    def test_a_subagents_note_puts_its_parent_under_the_project_and_its_lines_in_the_prompt(self):
        t, sub = self.parent_and_sub()
        self.assertEqual([x["id"][:8] for x in self.fx.sessions("sidebar")], ["7a7a7a7a"])
        self.assertEqual(self.fx.sessions("quorum"), [])
        cache = json.loads((self.fx.store_root / "stories" / ".scan.json").read_text())["files"]
        self.assertEqual(cache[str(sub.path)]["offset"], sub.path.stat().st_size)    # the scan cache covers it
        rec = Recording({"big_picture": "bp"})
        r = self.fx.refresh("sidebar", rec)
        self.assertEqual(r["sessions"][0]["calls"], 1)
        [prompt] = rec.prompts
        self.assertIn("SUB-NOTE-LINE", prompt)                               # the note's added lines
        self.assertIn("<<<note ref 01_Projects/Sidebar/64 - Sub Design.md", prompt)
        self.assertIn("REPORT-FROM-THE-SUB", prompt)                         # its report, in the parent's transcript
        self.assertIn("ref commit:beef123", prompt)
        for secret in self.SECRETS:
            self.assertNotIn(secret, prompt)
        out = [(o["kind"], o["text"], o["ref"]) for o in self.fx.view("sidebar")["sessions"][0]["story"]["outputs"]]
        self.assertIn(("note", "the sub's design", "01_Projects/Sidebar/64 - Sub Design.md"), out)
        self.assertIn(("commit", "Sub design note", "beef123"), out)
        self.assertEqual([o for o in out if o[0] == "push"], [("push", "pushed vault", "origin/main")])

    def test_no_new_subagent_bytes_no_call_and_a_subagent_only_write_marks_the_parent_pending(self):
        t, sub = self.parent_and_sub()
        self.fx.refresh("sidebar", Recording({"big_picture": "bp"}))
        [s] = self.fx.view("sidebar")["sessions"]
        self.assertEqual(s["pending"], 0)
        r = self.fx.refresh("sidebar", never)                                 # nothing new anywhere: no call
        self.assertEqual((r["errors"], r["sessions"][0]["calls"]), ([], 0))
        sub.say("SUBAGENT-REPLY-SECRET more words, no write", ts(2))         # new bytes, nothing written: still no call
        self.assertGreater(self.fx.view("sidebar")["sessions"][0]["pending"], 0)
        r = self.fx.refresh("sidebar", never)
        self.assertEqual((r["errors"], r["sessions"][0]["calls"]), ([], 0))
        self.assertEqual(self.fx.view("sidebar")["sessions"][0]["pending"], 0)
        size = t.path.stat().st_size
        n = self.fx.note("01_Projects/Sidebar/65 - Later.md", "---\nsummary: \"later\"\n---\nLATER-LINE\n")
        sub.tool("Edit", {"file_path": str(n)}, ts(2, 5))                     # only the subagent writes
        self.assertEqual(t.path.stat().st_size, size)
        self.assertGreater(self.fx.view("sidebar")["sessions"][0]["pending"], 0)
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sidebar", rec)
        self.assertEqual(len(rec.prompts), 1)
        self.assertIn("LATER-LINE", rec.prompts[0])
        self.assertNotIn("SUB-NOTE-LINE", rec.prompts[0])                     # only what is new since the last check
        for secret in self.SECRETS:
            self.assertNotIn(secret, rec.prompts[0])
        self.assertEqual(self.fx.view("sidebar")["sessions"][0]["pending"], 0)

    def test_a_cd_before_git_names_the_repo_a_commit_is_in(self):
        """A subagent works in a repo (or its worktree) by `cd <dir> && git commit`: the commit is that repo's."""
        wt = self.fx.home / "nonvis" / "sidebar-wt"
        git(self.fx.repo, "worktree", "add", "-q", "--detach", str(wt))
        acts = story.git_actions('cd ~/nonvis/sidebar-wt && pwd && git add a.txt && git commit -q -m "In the worktree"',
                                 str(self.fx.vault))
        self.assertEqual([(a["git"], story._repo_name(a["dir"])) for a in acts], [("add", "sidebar"), ("commit", "sidebar")])
        self.assertEqual(acts[1]["subject"], "In the worktree")
        acts = story.git_actions("cd %s && git -C ../../vault push -q" % self.fx.repo, "/")
        self.assertEqual(story._repo_name(acts[0]["dir"]), "vault")
        acts = story.git_actions('grep cd x; git commit -m "Here"', str(self.fx.vault))     # `cd` as an argument is not a cd
        self.assertEqual(story._repo_name(acts[0]["dir"]), "vault")

    def test_a_working_subagent_keeps_a_quiet_parent_live(self):
        t, sub = self.parent_and_sub()
        os.utime(t.path, (NOW.timestamp() - 1800,) * 2)                       # the parent quiet for 30 minutes
        self.assertTrue(self.fx.sessions("sidebar")[0]["live"])               # its subagent wrote 2 minutes ago
        os.utime(sub.path, (NOW.timestamp() - 1800,) * 2)
        self.assertFalse(self.fx.sessions("sidebar")[0]["live"])


if __name__ == "__main__":
    unittest.main()
