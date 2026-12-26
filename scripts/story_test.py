#!/usr/bin/env python3
"""Tests for scripts/story.py — today's sessions and the session→project rule, the condensed span,
what came out (by code), the vault-note deltas, and the incremental checks: nothing new = no call, a
second check sends only the new part (with the story so far and the note lines added since), a file
that shrank or changed under the offset rebuilds, a long span is cut into chunks, the cap stops a
check before anything is sent. Synthetic JSONL transcripts under a temp HOME, a temp git vault, a temp
store and config; the model is a recording transport (never the network, never the real key).
Run: python3 scripts/story_test.py
"""
import contextlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import radio_store  # noqa: E402
import radio_web  # noqa: E402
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

    def enqueue(self, text, at):
        """A message that arrives while Claude works: the queue takes it (his typing and a system notice alike)."""
        return self.add({"type": "queue-operation", "operation": "enqueue", "timestamp": at, "content": text})

    def absorb(self, text, typed, at, origin="human", mode="prompt", **extra):
        """The queue hands it to the turn at `at`; the record that carries it is stamped when it was typed."""
        self.add({"type": "queue-operation", "operation": "remove", "reason": "absorbed_mid_turn", "timestamp": at,
                  "content": text, "commandUuid": "cmd-%04d" % self.n, "deliveryId": "dlv-%04d" % self.n})
        a = {"type": "queued_command", "prompt": text, "commandMode": mode, "source_uuid": "cmd-%04d" % (self.n - 1),
             "delivery_id": "dlv-%04d" % (self.n - 1), "timestamp": typed}
        if origin:
            a["origin"] = {"kind": origin}
        if origin == "human":
            a["humanTurn"] = True
        a.update(extra)
        return self.add({"type": "attachment", "timestamp": typed, "attachment": a})

    def say(self, text, at, stop=None):
        return self.add({"type": "assistant", "timestamp": at,
                         "message": dict({"role": "assistant", "content": [{"type": "text", "text": text}]},
                                         **({"stop_reason": stop} if stop else {}))})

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

    def ask(self, questions, at):
        """Claude asks him with the question tool: [(question, [option labels])]."""
        return self.tool("AskUserQuestion", {"questions": self.asked(questions)}, at)

    @staticmethod
    def asked(questions):
        return [{"question": q, "header": "SAMPLE", "multiSelect": False,
                 "options": [{"label": x, "description": "SAMPLE-WHY " + x} for x in labels]} for q, labels in questions]

    def answer(self, tid, questions, answers, at):
        """His answer: the tool's result, with the answers by question beside it."""
        said = " ".join('"%s"="%s"' % (q, a) for q, a in answers.items())
        return self.add({"type": "user", "timestamp": at, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": "Your questions have been answered: %s." % said}]},
            "toolUseResult": {"questions": self.asked(questions), "answers": answers, "annotations": {}}})

    def repl(self, code, at, description=None, n=1):
        """A script Claude runs in the REPL, dispatched at once: its own result says no more than that. Returns its id."""
        outer = self.tool("REPL", dict({"code": code}, **({"description": description} if description else {})), at)
        self.result(outer, "(dispatched #%d)" % n, at)
        return outer

    def inner(self, outer, name, inp, out, at, is_error=False, host=True, **result):
        """One call the script made: a pair of virtual records. The result's own content is empty unless the call failed; what
        it printed is in the same record's hostContent and in toolUseResult."""
        tid = "repl_00000000-0000-4000-8000-%012d" % (self.n + 1)
        self.add({"type": "assistant", "timestamp": at, "isVirtual": True, "ranByToolUseId": outer, "message": {
            "role": "assistant", "model": "<synthetic>", "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}})
        block = {"type": "tool_result", "tool_use_id": tid, "content": out if is_error else "", "is_error": is_error}
        self.add(dict({"type": "user", "timestamp": at, "isVirtual": True, "turnCompanion": True, "message": {"role": "user", "content": [block]}},
                      toolUseResult=result or {"stdout": out, "stderr": ""},
                      **({"hostContent": [{"type": "tool_result", "tool_use_id": tid, "content": out}]} if host else {})))
        return tid

    def noise(self, at):
        self.add({"type": "attachment", "timestamp": at, "attachment": {"type": "x", "content": "ATTACHMENT-NOISE"}})
        self.add({"type": "api-request", "timestamp": at, "params": {"x": "API-NOISE"}})
        self.add({"type": "user", "timestamp": at, "isMeta": True, "message": {"role": "user", "content": "META-NOISE"}})
        self.add({"type": "user", "timestamp": at, "origin": {"kind": "task-notification"},
                  "message": {"role": "user", "content": "<task-notification>TASK-NOISE</task-notification>"}})
        self.add({"type": "mode", "mode": "x"})


class Recording:
    """The model: records each request's prompt and answers with the next scripted story reply. The project's day (a request
    whose answer has a `standing`) is kept apart, in `days`, and answered with `day`."""

    def __init__(self, *replies, day=None):
        self.replies = list(replies)
        self.prompts, self.days, self.asked = [], [], []
        self.day = day or {}

    def __call__(self, method, url, headers, body, timeout):
        b = json.loads(body)
        self.asked.append(b)
        if "standing" in b["output_config"]["format"]["schema"]["properties"]:
            self.days.append(b["messages"][0]["content"])
            full = dict({"standing": "SAMPLE: the day.", "waiting": [], "next": []}, **self.day)
        else:
            self.prompts.append(b["messages"][0]["content"])
            r = self.replies.pop(0) if len(self.replies) > 1 else (self.replies[0] if self.replies else {})
            full = {"big_picture": "", "now": "", "new_decisions": [], "output_lines": [], "open": [], "headline": "", "route": []}
            full.update(r)
            if isinstance(full["new_decisions"], list):       # a line's time is asked for with each: "" where a reply here names none
                full["new_decisions"] = [dict({"at": ""}, **d) if isinstance(d, dict) else d for d in full["new_decisions"]]
        return 200, {}, json.dumps({"model": b["model"], "content": [{"type": "text", "text": json.dumps(full)}],
                                    "stop_reason": "end_turn",
                                    "usage": {"input_tokens": len(body) // 4, "output_tokens": 40}}).encode()


def never(*a):
    raise AssertionError("a call was made")


class StoryFixture:
    PROJECTS = {"v": 1, "projects": {
        "sampleapp": {"name": "SampleApp", "notes": ["01_Projects/SampleApp/13 - *.md"], "folders": ["01_Projects/SampleApp"],
                      "repos": ["sampleapp"], "concept": []},
        "sampletool": {"name": "SampleTool", "notes": ["01_Projects/SampleTool/15 - *.md"], "folders": ["01_Projects/SampleTool"],
                       "repos": ["sampletool"], "concept": []},
        "samplethird": {"name": "SampleThird", "notes": ["01_Projects/SampleThird/08 - *.md"], "folders": ["01_Projects/SampleThird"],
                        "repos": ["samplethird"], "concept": []}}}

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
        self.note("01_Projects/SampleApp/13 - Briefing (rolling).md", "---\nsummary: \"the briefing\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\n")
        self.note("01_Projects/SampleTool/15 - Briefing (rolling).md", "---\nsummary: \"q\"\n---\n# Q\n")
        self.commit("2026-10-16T10:00:00Z")
        self.repo = self.home / "nonvis" / "sampleapp"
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
        """A vault session about SampleApp: a prompt, a reply, a note written, a commit and a push, noise."""
        t = self.session(self.vault)
        t.prompt("<system-reminder>REMINDER-NOISE</system-reminder>let's move the gate before the screen, "
                 "and keep v0.5 as the default", ts(1))
        t.noise(ts(1, 1))
        t.think(ts(1, 2))
        t.say("I'll move the gate first and write the design note.", ts(1, 3))
        note = self.note("01_Projects/SampleApp/13 - Briefing (rolling).md",
                         "---\nsummary: \"the briefing, gate first\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\nNEW-LINE-THREE\n")
        tid = t.tool("Edit", {"file_path": str(note), "old_string": "x", "new_string": "y"}, ts(1, 4))
        t.result(tid, "The file was edited. " + "R" * 500, ts(1, 5))
        tid = t.tool("Bash", {"command": 'git add "01_Projects/SampleApp/13 - Briefing (rolling).md" && '
                                         'git commit -q -m "SampleApp 13: the gate moves first" && git log --oneline -1'}, ts(1, 6))
        t.result(tid, "abc1234 SampleApp 13: the gate moves first", ts(1, 7))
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
        b = fx.session(fx.vault, "bbbbbbbb-0000-0000-0000-000000000002")               # a vault session writing SampleTool
        b.prompt("write the radio note", ts(2))
        b.tool("Write", {"file_path": str(fx.vault / "01_Projects/SampleTool/18 - Radio.md"), "content": "x"}, ts(2, 1))
        c = fx.session(fx.vault, "cccccccc-0000-0000-0000-000000000003")               # writes under both: shows under both
        c.prompt("both", ts(3))
        c.tool("Write", {"file_path": str(fx.vault / "01_Projects/SampleTool/19 - X.md"), "content": "x"}, ts(3, 1))
        c.tool("Edit", {"file_path": str(fx.repo / "a.txt")}, ts(3, 2))
        d = fx.session(fx.home / ".cache" / "quorum" / "radio" / "session", "dddddddd-0000-0000-0000-000000000004")
        d.prompt("a claude -p call", ts(3))                                            # Radio's own old sessions
        e = fx.session(fx.repo, "eeeeeeee-0000-0000-0000-000000000005")
        e.prompt("yesterday", "2026-10-16T05:00:00.000Z")
        os.utime(e.path, (NOW.timestamp() - 86400, NOW.timestamp() - 86400))          # not written today
        sub = fx.projects_dir / a.path.parent.name / a.sid / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-1.jsonl").write_text(a.path.read_text())                         # a subagent's own transcript
        wt = fx.home / "nonvis" / "sampleapp-wt"
        git(fx.repo, "worktree", "add", "-q", "--detach", str(wt))                    # a worktree counts as its repo
        f = fx.session(wt, "ffffffff-0000-0000-0000-000000000006")
        f.prompt("in a worktree", ts(4))
        ids = lambda pid: sorted(s["id"][:8] for s in fx.sessions(pid))
        self.assertEqual(ids("sampleapp"), ["aaaaaaaa", "cccccccc", "ffffffff"])
        self.assertEqual(ids("sampletool"), ["bbbbbbbb", "cccccccc"])
        self.assertEqual(ids("samplethird"), [])
        s = next(x for x in fx.sessions("sampleapp") if x["id"].startswith("aaaa"))
        self.assertEqual((s["prompt"], s["started"], s["live"]), ("fix the screen", ts(1), True))

    def test_the_scan_is_cached_per_file_and_reads_only_new_bytes(self):
        t = self.fx.a_day()
        self.fx.sessions("sampleapp")
        cache = json.loads((self.fx.store_root / "stories" / ".scan.json").read_text())
        e = cache["files"][str(t.path)]
        self.assertEqual(e["offset"], t.path.stat().st_size)
        t.prompt("more", ts(2))
        [s] = self.fx.sessions("sampleapp")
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
        self.assertIn("TOOL Edit 01_Projects/SampleApp/13 - Briefing (rolling).md", text)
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
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        out = self.fx.view("sampleapp")["sessions"][0]["story"]["outputs"]
        got = [(o["kind"], o["text"], o["ref"]) for o in out]
        self.assertIn(("commit", "SampleApp 13: the gate moves first", "abc1234"), got)
        self.assertIn(("commit", "Heredoc subject line", "9f9f9f9"), got)
        self.assertIn(("push", "pushed vault", "origin/main"), got)
        self.assertIn(("server", "started quorum web start", "http://127.0.0.1:4747"), got)
        # The briefing existed before the session: with no line from the model it reads "Updated", never its summary.
        self.assertIn(("note", "Updated: 13 - Briefing (rolling)", "01_Projects/SampleApp/13 - Briefing (rolling).md"), got)
        self.assertEqual(len(got), 5, got)
        self.assertEqual(set(out[0]), {"kind", "text", "ref", "at", "new"})


class MidTurnCase(Base):
    """What he types while Claude works is queued: an `enqueue`, then, when the running turn takes it, a `remove` and
    the `attachment` that carries it (stamped when he typed it, so out of order in the file). When the turn ends first,
    it is a `dequeue` and an ordinary `user` record instead."""
    MID = "SAMPLE-MID: name the gate 'North' instead"

    def items(self, t):
        return story.read_span(t.path, 0, t.path.stat().st_size, {}, os.path.realpath(self.fx.vault), str(self.fx.home))

    def prompts(self, t):
        return [(it["ts"], it["prompt"]) for it in self.items(t) if it["prompt"]]

    def working(self):
        """A turn at work: his prompt, a reply, a tool still running."""
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE-FIRST: build the gate", ts(1))
        t.say("Building it.", ts(1, 1))
        return t, t.tool("Bash", {"command": "sleep 60"}, ts(1, 2))

    def test_a_prompt_typed_while_claude_works_is_his_once_when_he_typed_it(self):
        t, tid = self.working()
        t.enqueue(self.MID, ts(1, 4))
        t.result(tid, "done", ts(1, 7))
        t.absorb(self.MID, ts(1, 4), ts(1, 7, 1))
        t.say("North it is.", ts(1, 8))
        self.assertEqual(self.prompts(t), [(ts(1), "SAMPLE-FIRST: build the gate"), (ts(1, 4), self.MID)])
        lines = [x for it in self.items(t) for x in it["lines"]]
        self.assertEqual([x for x in lines if "SAMPLE-" in x],
                         ["[10:00] SANG: SAMPLE-FIRST: build the gate", "[10:04] SANG (while Claude was working): " + self.MID])

    def test_his_words_from_it_are_his_quote_at_the_time_he_typed_them(self):
        t, tid = self.working()
        t.enqueue(self.MID, ts(1, 4))
        t.result(tid, "done", ts(1, 7))
        t.absorb(self.MID, ts(1, 4), ts(1, 7, 1))
        t.say("North it is.", ts(1, 8))
        rec = Recording({"big_picture": "bp", "new_decisions": [
            {"text": "The gate is called North", "by": "you", "quote": "name the gate 'North' instead"}]})
        self.fx.refresh("sampleapp", rec)
        self.assertEqual(rec.prompts[0].count(self.MID), 1)
        [d] = self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]
        self.assertEqual((d["by"], d["quote"], d["at"]), ("you", "name the gate 'North' instead", ts(1, 4)))

    def test_a_part_that_holds_only_that_is_told(self):
        t, _tid = self.working()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        t.enqueue(self.MID, ts(1, 4))
        t.absorb(self.MID, ts(1, 4), ts(1, 7))
        rec = Recording({"big_picture": "bp two"})
        self.fx.refresh("sampleapp", rec)
        self.assertEqual(len(rec.prompts), 1)
        self.assertIn("SANG (while Claude was working): " + self.MID, rec.prompts[0])
        self.fx.refresh("sampleapp", never)                               # read once, never again

    def test_what_he_pasted_mid_turn_is_his_and_a_long_one_is_cut_like_any_prompt(self):
        t, _tid = self.working()
        pasted = "<pasted_content>SAMPLE-PASTE " + "x" * 3000 + "</pasted_content>"
        t.absorb(pasted, ts(1, 4), ts(1, 7))
        t.absorb([{"type": "text", "text": "SAMPLE-PICTURE: like this"}, {"type": "image", "source": {}}], ts(1, 5), ts(1, 7))
        self.assertEqual(self.prompts(t)[1:], [(ts(1, 4), pasted), (ts(1, 5), "SAMPLE-PICTURE: like this")])
        [line] = [x for it in self.items(t) for x in it["lines"] if "SAMPLE-PASTE" in x]
        self.assertLessEqual(len(line), len("[10:04] SANG (while Claude was working): ") + story.PROMPT_CHARS)

    def test_one_taken_after_midnight_is_told_once_in_the_new_day(self):
        t, _tid = self.working()
        rec = Recording({"big_picture": "SAMPLE day one"}, {"big_picture": "SAMPLE day two"})
        self.fx.refresh("sampleapp", rec)
        t.enqueue(self.MID, ts(14, 59, 50))
        t.absorb(self.MID, ts(14, 59, 50), "2026-10-17T15:00:05.000Z")
        t.say("North it is.", "2026-10-17T15:00:09.000Z")
        now2 = datetime(2026, 10, 17, 23, 0, tzinfo=timezone.utc)         # 08:00 KST on 10-18
        os.utime(t.path, ((now2 - timedelta(minutes=2)).timestamp(),) * 2)
        r = self.fx.refresh("sampleapp", rec, now=now2)
        self.assertEqual((r["errors"], r["sessions"][0]["closed"], len(rec.prompts)), ([], None, 2))
        self.assertIn("[23:59] SANG (while Claude was working): " + self.MID, rec.prompts[1])

    def test_one_the_turn_ended_before_is_an_ordinary_prompt_counted_once(self):
        t, tid = self.working()
        t.enqueue(self.MID, ts(1, 4))
        t.result(tid, "done", ts(1, 5))
        t.add({"type": "queue-operation", "operation": "dequeue", "timestamp": ts(1, 6)})
        t.add({"type": "user", "timestamp": ts(1, 6), "origin": {"kind": "human"}, "promptSource": "queued",
               "message": {"role": "user", "content": self.MID}})
        self.assertEqual(self.prompts(t)[1:], [(ts(1, 6), self.MID)])
        self.assertIn("[10:06] SANG: " + self.MID, [x for it in self.items(t) for x in it["lines"]])

    def test_one_claude_never_got_is_not_a_prompt(self):
        t, tid = self.working()
        t.enqueue(self.MID, ts(1, 4))                                     # nothing takes it: withdrawn, or the session ended
        t.result(tid, "done", ts(1, 5))
        self.assertEqual(self.prompts(t), [(ts(1), "SAMPLE-FIRST: build the gate")])
        self.assertNotIn("SAMPLE-MID", "\n".join(x for it in self.items(t) for x in it["lines"]))

    def test_a_system_notice_taken_mid_turn_is_never_his_prompt(self):
        t, _tid = self.working()
        n = "<task-notification>SAMPLE-NOTICE</task-notification>"
        t.enqueue(n, ts(1, 3))
        t.absorb(n, ts(1, 3), ts(1, 4), origin="task-notification", mode="task-notification")
        t.absorb("SAMPLE-NOTICE from a peer", ts(1, 3), ts(1, 4), origin="peer", isMeta=True)
        t.absorb("SAMPLE-NOTICE from nobody named", ts(1, 3), ts(1, 4), origin=None)
        t.absorb("SAMPLE-NOTICE marked meta", ts(1, 3), ts(1, 4), isMeta=True)
        t.absorb("SAMPLE-NOTICE of another mode", ts(1, 3), ts(1, 4), mode="task-notification")
        t.absorb("<system-reminder>SAMPLE-NOTICE</system-reminder>", ts(1, 3), ts(1, 4))
        t.absorb(n, ts(1, 3), ts(1, 4))                                   # command output's shape, whoever sent it
        t.add({"type": "attachment", "timestamp": ts(1, 4), "attachment": {"type": "date", "prompt": "SAMPLE-NOTICE"}})
        t.add({"type": "attachment", "timestamp": ts(1, 4), "attachment": "SAMPLE-NOTICE"})
        t.add({"type": "attachment", "timestamp": ts(1, 4)})
        self.assertEqual(self.prompts(t), [(ts(1), "SAMPLE-FIRST: build the gate")])
        self.assertNotIn("SAMPLE-NOTICE", "\n".join(x for it in self.items(t) for x in it["lines"]))

    def test_the_scan_of_the_day_reads_as_it_did(self):
        t, _tid = self.working()
        t.enqueue(self.MID, ts(1, 4))
        t.absorb(self.MID, ts(1, 4), ts(1, 7))
        [s] = self.fx.sessions("sampleapp")
        self.assertEqual((s["prompt"], s["started"], s["last"]), ("SAMPLE-FIRST: build the gate", ts(1), ts(1, 4)))


class AnswerCase(Base):
    """What he picks when Claude asks him with AskUserQuestion comes back as that tool's result, never as a `user` prompt."""
    Q = [("SAMPLE-ASK: open the gate now, or after the walk?", ["SAMPLE-PICK After the walk", "SAMPLE-PICK Now"])]

    items, prompts = MidTurnCase.items, MidTurnCase.prompts

    def asked(self, answers, questions=None):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE-FIRST: build the gate", ts(1))
        tid = t.ask(questions or self.Q, ts(1, 2))
        t.answer(tid, questions or self.Q, answers, ts(1, 5))
        return t

    def test_his_answer_is_his_prompt_with_the_question_it_answers(self):
        t = self.asked({self.Q[0][0]: "SAMPLE-PICK After the walk"})
        self.assertEqual(self.prompts(t), [(ts(1), "SAMPLE-FIRST: build the gate"), (ts(1, 5), "SAMPLE-PICK After the walk")])
        lines = [x for it in self.items(t) for x in it["lines"]]
        self.assertEqual(lines[2:], ['[10:05] SANG (answering Claude\'s question "SAMPLE-ASK: open the gate now, or after the walk?"): '
                                     'SAMPLE-PICK After the walk'])        # told once: not as the tool's output too

    def test_his_answer_can_be_quoted_and_claude_s_question_cannot(self):
        self.asked({self.Q[0][0]: "SAMPLE-PICK After the walk"})
        rec = Recording({"big_picture": "bp", "new_decisions": [
            {"text": "The gate opens after the walk", "by": "you", "quote": "After the walk"},
            {"text": "The gate opens now", "by": "you", "quote": "open the gate now"}]})
        self.fx.refresh("sampleapp", rec)
        got = [(d["quote"], d["at"]) for d in self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]]
        self.assertEqual(got[0], ("After the walk", ts(1, 5)))
        self.assertIsNone(got[1][0])

    def test_each_question_of_one_ask_has_its_line_and_words_of_his_own_count(self):
        qs = self.Q + [("SAMPLE-ASK-TWO: " + "q" * 900, ["a", "b"]), ("SAMPLE-ASK-THREE?", ["a", "b"])]
        t = self.asked({qs[0][0]: "SAMPLE-PICK Now", qs[1][0]: "SAMPLE-OWN neither, wait for me " + "x" * 3000, qs[2][0]: " "}, qs)
        [_first, (at, said)] = self.prompts(t)
        self.assertEqual((at, said[:47]), (ts(1, 5), "SAMPLE-PICK Now\nSAMPLE-OWN neither, wait for me"))
        lines = [x for it in self.items(t) for x in it["lines"] if " SANG (answering " in x]
        self.assertEqual(len(lines), 2)                                   # the third was left without an answer
        self.assertIn("SAMPLE-OWN neither", lines[1])
        self.assertLessEqual(len(lines[1]), story.QUESTION_CHARS + story.PROMPT_CHARS + 60)

    def test_a_part_that_holds_only_an_answer_is_told(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE-FIRST: build the gate", ts(1))
        tid = t.ask(self.Q, ts(1, 2))
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        t.answer(tid, self.Q, {self.Q[0][0]: "SAMPLE-PICK Now"}, ts(1, 5))
        rec = Recording({"big_picture": "bp two"})
        self.fx.refresh("sampleapp", rec)
        self.assertEqual(len(rec.prompts), 1)
        self.assertIn("SAMPLE-ASK: open the gate now, or after the walk?\"): SAMPLE-PICK Now", rec.prompts[0])
        self.fx.refresh("sampleapp", never)

    def test_a_question_he_did_not_answer_and_another_tool_s_result_are_not_his(self):
        t = self.asked({})
        tid = t.ask(self.Q, ts(1, 6))
        t.add({"type": "user", "timestamp": ts(1, 7), "toolUseResult": "SAMPLE-DECLINED", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": "SAMPLE-DECLINED", "is_error": True}]}})
        for r in ({"answers": {"SAMPLE-ODD": "SAMPLE-ODD"}}, {"questions": None, "answers": {"x": "SAMPLE-ODD"}},
                  {"questions": 3, "answers": {"x": "SAMPLE-ODD"}},
                  {"questions": ["x", {"question": ["x"]}], "answers": {"x": "SAMPLE-ODD"}},
                  {"questions": [{"question": "x"}], "answers": "SAMPLE-ODD"}, {"questions": [{"question": "x"}], "answers": {"x": ["SAMPLE-ODD"]}},
                  ["SAMPLE-ODD"]):
            tid = t.tool("Read", {"file_path": "/x"}, ts(1, 8))
            t.add({"type": "user", "timestamp": ts(1, 9), "toolUseResult": r, "message": {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": tid, "content": "SAMPLE-OUTPUT"}]}})
        self.assertEqual(self.prompts(t), [(ts(1), "SAMPLE-FIRST: build the gate")])
        lines = [x for it in self.items(t) for x in it["lines"]]
        self.assertEqual([x for x in lines if " SANG (" in x], [])
        self.assertEqual((lines.count("RESULT: SAMPLE-DECLINED"), lines.count("RESULT: SAMPLE-OUTPUT")), (1, 7))


class SentLineCase(Base):
    """The Agent tab tells the owner what Story sends (radio_web.SENT_LINE): every line of a session is of a kind it names, at the
    size it names. The sentence is his to change: a new kind of line needs it changed first."""
    KINDS = re.compile(r"(\[\d\d:\d\d\] SANG(?: \(while Claude was working\)| \(answering Claude's question \"(?P<q>.*)\"\))?: |"      # your prompts
                       r"\[\d\d:\d\d\] CLAUDE: |"                                                         # Claude's replies
                       r"(?P<tool>TOOL )|(?P<out>RESULT: )|(?:\[\d\d:\d\d\] )?AGENT REPORT: )")

    def test_every_line_is_of_a_kind_the_owner_was_told(self):
        for kind in ("your prompts", "Claude's replies", "the names of the tools it used with their short arguments",
                     "the first %d characters of each tool's output" % story.RESULT_CHARS, "subagents' reports",
                     "another session's message when it starts a turn",
                     "the lines added to the vault notes a session wrote", "with each note's title and summary",
                     "the story so far",
                     "for a session that began before today, one line saying when it began and where its last kept story stood: its headline, "
                     "its big picture, what it was doing and what it left open",
                     "the names of notes that are gone from the vault"):
            self.assertIn(kind, radio_web.SENT_LINE)
        t = self.fx.a_day()
        long = "SAMPLE " * 400
        o = t.repl("SAMPLE " + long, ts(2), long)
        t.inner(o, "Bash", {"command": "echo " + long}, long, ts(2, 1))
        t.inner(o, "Agent", {"description": long, "prompt": long}, long, ts(2, 2))
        q = [("SAMPLE-ASK " + long, ["a", "b"])]
        t.answer(t.ask(q, ts(2, 3)), q, {q[0][0]: "a"}, ts(2, 4))
        t.absorb("SAMPLE-MID", ts(2, 5), ts(2, 6))
        t.absorb("<task-notification><result>%s</result></task-notification>" % long, ts(2, 7), ts(2, 7), origin="task-notification",
                 mode="task-notification")
        t.add({"type": "user", "timestamp": ts(2, 8), "isCompactSummary": True, "message": {"role": "user", "content": "SAMPLE-SUMMARY"}})
        t.say(long, ts(2, 9), stop="end_turn")
        lines = [x for it in MidTurnCase.items(self, t) for x in it["lines"]]
        self.assertEqual(len(lines), 18)                                  # the summary writes none
        for x in lines:
            m = self.KINDS.match(x)
            self.assertTrue(m, x[:80])
            if m["tool"]:
                self.assertLessEqual(len(x), 200)
            if m["out"]:
                self.assertLessEqual(len(x) - len("RESULT: "), 200)
            self.assertLessEqual(len(m["q"] or ""), 200)                   # Claude's question is that tool's argument

    EARLIER = {"The story so far: nothing yet": "one line saying when it began", "Headline then: ": "its headline",
               "Big picture then: ": "its big picture", "Doing then: ": "what it was doing", "Open then:": "what it left open",
               "  - ": "what it left open"}

    # What a telling of the day reads: every line whole, by its kind, and what the sentence calls it. A line of no kind here is a new one. Its
    # words are the fixture's own (TEXT), so a part put before, between or after them is a new one too.
    WHO, BEFORE, OUT = "the project's name, vault folders and repos", "the last telling of the project kept before that day", \
        "how much came out for this project and how much elsewhere"
    WHOSE = "with the session each of its items is from"
    N = r"\d+ (?:notes?|commits?|push(?:es)?|servers?)"

    @staticmethod
    def day_kinds():
        """[(the line, what the sentence calls it)], the first that is told by the words of the fixture (DayCase.whole)."""
        s = DayCase.STORY
        items = [x["text"] for x in DayCase.TELLING["waiting"] + DayCase.TELLING["next"] + DayCase.ASKS]
        titles, texts = [s["headline"], DayCase.INDEX["headline"], DayCase.NOTES["headline"], "SAMPLE tables by month"], [s["big_picture"], s["now"], "SAMPLE: part four."] + s["open"]
        said = lambda xs: "(?:%s)" % "|".join(re.escape(x) for x in xs)
        ITEM, TITLE, TEXT, CALL = said(items), said(titles), said(texts), said(d["text"] for d in s["new_decisions"])
        STOP, DATE, N = said(x["label"] for x in s["route"]) + r" \((?:done|now|todo|stuck)\)", r"\d{4}-\d\d-\d\d", SentLineCase.N
        ONE = '(?:S\\d+|"%s")' % TITLE                                           # a session of an earlier item: by its place, or by its title when it is not read today
        WHO, BEFORE, WHOSE = SentLineCase.WHO, SentLineCase.BEFORE, SentLineCase.WHOSE
        return [(r"The project's day: SampleApp, %s \(KST\)\. (?:It is still going on\.|That day is over: \"today\" below is that day\.)" % DATE, WHO),
                (r"This project: SampleApp, its vault folders 01_Projects/SampleApp, its repos sampleapp\. What came out elsewhere is another project's, or of the vault they share\.", WHO),
                (r"The last telling before today(?: \(%s\): %s|: none is kept\.)" % (DATE, said([DayCase.TELLING["standing"]])), BEFORE), (r"(?:Waited on Sang|Next) then:", BEFORE),
                (r"\[Y\.(?:waiting|next)\.\d+\] %s \(from %s(?:, %s)*(?:; since %s)?\)" % (ITEM, ONE, ONE, DATE), WHOSE), (r"- %s \(from S\d+(?:, S\d+)*, told today\)" % ITEM, WHOSE),
                (r"- %s \(from %s(?:, %s)*; its line is gone\)" % (ITEM, ONE, ONE), WHOSE), (r"- %s \(from %s(?:, %s)*; let go earlier today\)" % (ITEM, ONE, ONE), WHOSE),
                (r"=== S\d+ · %s( · also worked on: SampleTool)?( · nothing told today: this is how it stood at the end of %s)? ===" % (TITLE, DATE), "its headline"),
                (r"=== S\d+ · %s · also worked on: SampleTool(?: · nothing told today: .+)? ===" % TITLE, "the names of the other projects it worked on"),
                (r"=== S\d+ · .+ · nothing told today: .+ ===", "for one with nothing told that day, where it stood"),
                (r"\[S\d+\.big_picture\] %s" % TEXT, "its big picture"), (r"\[S\d+\.now\] (?:Doing, at its last check|Doing then): %s" % TEXT, "what it is doing"),
                (r"Route: \[S\d+\.route\.1\] %s(?: › \[S\d+\.route\.\d+\] %s)*" % (STOP, STOP), "its route"),
                (r"Decisions today:", "its decisions"), (r"\[S\d+\.decision\.\d+\] (?:Sang|Claude): %s" % CALL, "its decisions"),
                (r"Open(?: then)?:(?: nothing)?", "its open items"), (r"\[S\d+\.open\.\d+\] %s" % TEXT, "its open items"),
                (r"Came out today for this project: (?:nothing|%s(?:, %s)*)(?:; elsewhere: %s(?:, %s)*)?" % (N, N, N, N), SentLineCase.OUT),
                (r"\(\+\d+ more (?:decisions|open|sessions) not shown\)", "its day goes once more")]

    def day_clause(self):
        """What the sentence says of the day's telling, and of nothing else."""
        clause = radio_web.SENT_LINE[radio_web.SENT_LINE.index("After a project's Refresh its day goes once more"):]
        return clause[:clause.index("A term's Simple / More detail sends")]

    def test_every_line_of_the_day_s_telling_is_of_a_kind_the_owner_was_told(self):
        day = self.day_kinds()
        for _rx, kind in day:
            self.assertIn(kind, self.day_clause())
        self.assertNotIn("live", radio_web.SENT_LINE)                   # whether a session is live is not sent
        lines = [x for x in DayCase.whole(self).split("\n") if x]
        again = []
        for text, at, now in (("SAMPLE: go on", ts2(15, 50), NOW2), ("SAMPLE: the evening", ts2(20), NOW2 + timedelta(days=1))):      # told again that day, then when it is over
            DayCase.goes_on(self, self.at_work, text, at, now)
            rec = Recording(dict(DayCase.STORY, now="SAMPLE: part four." if now == NOW2 else DayCase.STORY["now"]), day=DayCase.TELLING)
            self.assertEqual(self.fx.refresh("sampleapp", rec, now=now)["errors"], [])
            again += [x for d in rec.days[:1] for x in d.split("\n") if x]
        self.assertIn("let go earlier today", "\n".join(again))
        self.assertIn("That day is over", "\n".join(again))
        kinds_of = lambda line: [kind for rx, kind in day if re.fullmatch(rx, line)]
        for x in lines + again:
            self.assertTrue(kinds_of(x), x)
        seen = {k for x in lines + again for k, (rx, _kind) in enumerate(day) if re.fullmatch(rx, x)}
        self.assertEqual({day[k][0][:12] for k in set(range(len(day))) - seen}, {day[-1][0][:12]})      # each kind is in it but the cut of a long day
        for new in ("  - SAMPLE a line under a head", "Open questions: SAMPLE", "=== SAMPLE ===", "=== S1 · SAMPLE · live ===", "[S1.quote.1] SAMPLE his words",
                    "Came out today for this project: SAMPLE the title of a note", "[S1.decision.1] SAMPLE of nobody"):
            self.assertEqual(kinds_of(new), [], new)                    # a line of a new kind is no kind it was told
        for x in lines + again:                                         # nor is a line it was told with a part put in it or after it
            text = max(re.findall(r"SAMPLE[^()\[\]\"]*", x), key=len, default=None)
            if text and "nothing told today" not in x and "also worked on" not in x:
                self.assertEqual(kinds_of(x.replace(text, "(in SAMPLE-DIR) " + text, 1)), [], x)
            self.assertEqual(kinds_of(x + " (at 14:00)"), [], x)

    def test_the_sentence_names_the_project_first_and_for_a_term_and_the_week_too(self):
        for said in ("After a project's Refresh its day goes once more, and so does an earlier day not told yet or whose stories a later check changed: %s, and from its stories, for each of that day's sessions, its headline" % self.WHO,
                     "A term's Simple / More detail sends the project's name, the passage that defines it",
                     "Trend's Tell the week sends %s, and the week's kept stories: when each session ran, its big picture" % self.WHO):
            self.assertIn(said, radio_web.SENT_LINE)

    def test_every_line_of_where_an_earlier_day_stood_is_of_a_kind_the_owner_was_told(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE: move the ledgers", ts(1))
        self.fx.refresh("sampleapp", Recording(CarriedCase.TOLD))
        t.prompt("SAMPLE: go on", ts2(15, 30))
        os.utime(t.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        rec = Recording({"big_picture": "SAMPLE: day two"})
        self.fx.refresh("sampleapp", rec, now=NOW2)
        lines = rec.prompts[0].split("\n\nThe new part of the session")[0].split("\n")
        self.assertEqual(len(lines), 7)
        for x in lines:
            [kind] = [k for head, k in self.EARLIER.items() if x.startswith(head)] or [None]
            self.assertIsNotNone(kind, x)
            self.assertIn(kind, radio_web.SENT_LINE)


class ReplCase(Base):
    """A session that works through the REPL: one script, a pair of virtual records for each call it made."""
    items = MidTurnCase.items

    def outputs(self, t, kind):
        return [o for it in self.items(t) for o in it["outputs"] if o["kind"] == kind]

    def scripted(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE-FIRST: build the gate", ts(1))
        return t, t.repl("await $`SAMPLE-SCRIPT`", ts(1, 1), "Commit the SAMPLE change")

    def bash(self, t, outer, cmd, out, at=ts(1, 2), **kw):
        return t.inner(outer, "Bash", {"command": cmd}, out, at, **kw)

    def test_each_commit_of_a_command_has_its_own_sha(self):
        t, o = self.scripted()
        self.bash(t, o, "git commit -m 'SAMPLE: one' && git commit -m 'SAMPLE: two'",
                  "[main 0a1b2c3] SAMPLE: one\n 1 file changed\n[main 0a1b2c4] SAMPLE: two\n 1 file changed")
        self.assertEqual([(c["text"], c["sha"], c["key"]) for c in self.outputs(t, "commit")],
                         [("SAMPLE: one", "0a1b2c3", "commit:0a1b2c3"), ("SAMPLE: two", "0a1b2c4", "commit:0a1b2c4")])
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        out = self.fx.view("sampleapp")["sessions"][0]["story"]["outputs"]
        self.assertEqual([x["text"] for x in out if x["kind"] == "commit"], ["SAMPLE: one", "SAMPLE: two"])

    def test_a_quiet_commit_does_not_take_the_next_one_s_sha_and_two_quiet_ones_stay_two(self):
        t, o = self.scripted()
        self.bash(t, o, "git commit -q -m 'SAMPLE: quiet' && git commit -m 'SAMPLE: loud'", "[main 0a1b2c4] SAMPLE: loud")
        self.bash(t, o, "git commit -q -m 'SAMPLE: three' && git commit -q -m 'SAMPLE: four'", "(Bash completed with no output)")
        got = self.outputs(t, "commit")
        self.assertEqual([(c["text"], c["sha"]) for c in got],
                         [("SAMPLE: quiet", None), ("SAMPLE: loud", "0a1b2c4"), ("SAMPLE: three", None), ("SAMPLE: four", None)])
        self.assertEqual(len({c["key"] for c in got}), 4)

    def test_what_a_result_says_went_wrong_is_seen(self):
        t, o = self.scripted()
        self.bash(t, o, "git commit -m 'SAMPLE: again'", "On branch main\nnothing to commit, working tree clean")
        self.bash(t, o, "git push origin main", "error: failed to push some refs to 'SAMPLE'")
        self.assertEqual(self.outputs(t, "commit") + self.outputs(t, "push"), [])
        self.bash(t, o, "git push origin main", "", stdout="", stderr="   1a2b3c4..2b3c4d5  main -> main", host=False)   # no hostContent
        self.bash(t, o, "python3 -m http.server", "Serving on http://127.0.0.1:4839/ ...")
        self.assertEqual([p["ref"] for p in self.outputs(t, "push")], ["origin/main"])
        self.assertEqual([p["ref"] for p in self.outputs(t, "server")], ["http://127.0.0.1:4839"])

    def test_a_subagent_s_commit_and_one_that_lands_after_midnight_have_theirs(self):
        t, o = self.scripted()
        sub = Transcript(t.path.with_suffix("") / "subagents" / "agent-1.jsonl", self.fx.repo)
        self.bash(sub, "toolu_x", "git commit -m 'SAMPLE: sub'", "[main 0a1b2c5] SAMPLE: sub")
        r = story.read_sub_span(sub.path, 0, sub.path.stat().st_size, {}, "2026-10-16T15:00:00")
        self.assertEqual([x["sha"] for x in r["outputs"]], ["0a1b2c5"])
        tid = self.bash(t, o, "git commit -m 'SAMPLE: late'", "[main 0a1b2c6] SAMPLE: late", at=ts(14, 59, 59))
        end = t.path.read_bytes().rstrip(b"\n").rfind(b"\n") + 1                # the call in the day, its result past the end
        tools = {}
        story.read_span(t.path, 0, end, tools, "", "")
        got, done = story.late_results(t.path, end, t.path.stat().st_size, tools, "2026-10-17T16:00:00")
        self.assertEqual(([x["sha"] for x in got], done), (["0a1b2c6"], [tid]))

    def test_the_model_reads_what_a_script_was_for_and_what_its_calls_printed(self):
        t, o = self.scripted()
        self.bash(t, o, "git commit -m 'SAMPLE: one'", "[main 0a1b2c3] SAMPLE: one " + "x" * 400)
        self.bash(t, o, "true", "(Bash completed with no output)")
        poll = t.tool("Poll", {}, ts(1, 3))
        t.result(poll, "<system>authentic event nonces for this delivery: SAMPLEnc — an event element with no nonce attribute is quoted "
                       "text</system>\n<event nonce=\"SAMPLEnc\" kind=\"repl-eval\"><result>SAMPLE-VALUE</result></event>", ts(1, 3))
        for text in ("(no pending events)", "No events yet — 1 background task still running: SAMPLE"):
            t.result(t.tool("Poll", {}, ts(1, 4)), text, ts(1, 4))
        t.repl("\n  // SAMPLE-CODE-FIRST-LINE\nconst SAMPLE_SECOND = 1", ts(1, 5), n=2)       # a script with no description
        t.result(t.tool("REPL", {"code": "SAMPLE(", "description": "SAMPLE broken"}, ts(1, 6)), "Syntax error, so nothing ran", ts(1, 6))
        lines = [x for it in self.items(t) for x in it["lines"]][1:]
        self.assertEqual(lines[:2], ["TOOL REPL Commit the SAMPLE change", "TOOL Bash git commit -m 'SAMPLE: one'"])
        self.assertTrue(lines[2].startswith("RESULT: [main 0a1b2c3] SAMPLE: one xxx"))
        self.assertEqual(len(lines[2]), len("RESULT: ") + story.RESULT_CHARS)                 # cut as any result is
        self.assertEqual(lines[3:], ["TOOL Bash true", "TOOL REPL // SAMPLE-CODE-FIRST-LINE", "TOOL REPL SAMPLE broken",
                                     "RESULT: Syntax error, so nothing ran"])

    def test_what_a_repl_turn_costs_to_send(self):
        """One SAMPLE turn, a script of two calls, in sent characters. It was 528: the script's own text and wrappers, and
        nothing of what the two calls printed. A real session makes far more calls a script, so there it costs more, not
        less (the commit says how much)."""
        t = self.fx.session(self.fx.repo)
        o = t.repl("const r = await $`SAMPLE`; " + "SAMPLE-CODE " * 40, ts(1), "SAMPLE: read, then commit")
        self.bash(t, o, "cat SAMPLE.txt", "SAMPLE-LINE " * 40)
        self.bash(t, o, "git commit -m 'SAMPLE: one'", "[main 0a1b2c3] SAMPLE: one")
        t.result(t.tool("Poll", {}, ts(1, 3)), "<system>authentic event nonces for this delivery: " + "S" * 300 + "</system>", ts(1, 3))
        self.assertEqual(sum(len(x) + 1 for it in self.items(t) for x in it["lines"]), 343)

    def test_a_session_without_the_repl_is_sent_as_it_was(self):
        t = self.fx.session(self.fx.repo)
        t.result(t.tool("Bash", {"command": "true"}, ts(1)), "(Bash completed with no output)", ts(1))
        t.result(t.tool("Bash", {"command": "SAMPLE"}, ts(1)), "", ts(1))
        self.assertEqual([x for it in self.items(t) for x in it["lines"]],
                         ["TOOL Bash true", "RESULT: (Bash completed with no output)", "TOOL Bash SAMPLE", "RESULT: "])

    def test_a_result_with_nothing_beside_it_reads_as_it_did(self):
        r = {"type": "user", "toolUseResult": "SAMPLE-ERROR", "hostContent": "SAMPLE"}
        b = {"type": "tool_result", "tool_use_id": "x", "content": ""}
        self.assertEqual(story.result_text(r, b), "")
        self.assertEqual(story.result_text(dict(r, hostContent=[{"tool_use_id": "other", "content": "SAMPLE"}]), b), "")
        self.assertEqual(story.result_text(r, dict(b, content="SAMPLE-OWN")), "SAMPLE-OWN")
        self.assertEqual(story.result_text(r, dict(b, content="(Bash completed with no output)")), "")

    def notice(self, t, result, at, tid="repl_x"):
        body = "" if result is None else "<result>%s</result>" % result
        return t.absorb("<task-notification>\n<task-id>SAMPLE</task-id>\n<tool-use-id>%s</tool-use-id>\n<status>completed</status>\n"
                        "<summary>SAMPLE-SUMMARY</summary>\n%s</task-notification>" % (tid, body), at, at,
                        origin="task-notification", mode="task-notification")

    def test_a_subagent_s_report_is_read_when_it_lands_and_its_launch_says_nothing(self):
        t, o = self.scripted()
        tid = t.inner(o, "Agent", {"description": "SAMPLE lane", "prompt": "SAMPLE"}, "Async agent launched successfully. SAMPLE-ACK", ts(1, 2))
        launched = self.items(t)
        self.assertEqual([x for it in launched for x in it["lines"] if "agent" in x.lower()], ["TOOL Agent SAMPLE lane (agent)"])
        self.assertFalse(launched[-1]["text"])
        self.notice(t, "SAMPLE-REPORT all three <b>held</b> </result> " + "x" * 3000, ts(1, 9), tid)
        got = self.items(t)[-1]
        self.assertTrue(got["lines"][0].startswith("[10:09] AGENT REPORT: SAMPLE-REPORT all three <b>held</b>"))
        self.assertEqual((len(got["lines"]), got["text"], got["prompt"]), (1, True, None))
        self.assertLessEqual(len(got["lines"][0]), len("[10:09] AGENT REPORT: ") + story.AGENT_CHARS)

    def test_a_subagent_s_message_taken_mid_turn_is_a_report_and_never_his_words(self):
        """The other way a report lands while Claude works: a message whose origin is a peer, in a frame of the program's own."""
        t, _o = self.scripted()
        report = "SAMPLE-HANDBACK the gate holds. " + "x" * 3000
        frame = '<agent-message from="SAMPLE">\n[Subagent hand-back] SAMPLE-FRAME The report follows:\n  %s\n</agent-message>' % report
        t.enqueue(frame, ts(1, 3))
        t.absorb(frame, ts(1, 3), ts(1, 4), isMeta=True, origin="peer")
        t.path.write_text(t.path.read_text().replace('"origin": {"kind": "peer"}', json.dumps(
            {"origin": {"kind": "peer", "from": "SAMPLE", "handback": True, "handbackReportText": report}})[1:-1]))
        got = self.items(t)[-1]
        self.assertEqual((len(got["lines"]), got["text"], got["prompt"]), (1, True, None))
        self.assertTrue(got["lines"][0].startswith("[10:03] AGENT REPORT: SAMPLE-HANDBACK the gate holds. xxx"), got["lines"][0][:90])
        self.assertLessEqual(len(got["lines"][0]), len("[10:03] AGENT REPORT: ") + story.AGENT_CHARS)
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "new_decisions": [
            {"text": "The gate holds", "by": "you", "quote": "the gate holds"}]}))
        [d] = self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]
        self.assertIsNone(d["quote"])

    def test_a_subagent_s_message_with_no_report_beside_it_is_read_from_its_own_text(self):
        t, _o = self.scripted()
        t.absorb('<agent-message from="SAMPLE">SAMPLE-HALFWAY: one of two</agent-message>', ts(1, 3), ts(1, 4), isMeta=True, origin="peer")
        self.assertEqual(self.items(t)[-1]["lines"], ["[10:03] AGENT REPORT: SAMPLE-HALFWAY: one of two"])

    def test_another_session_s_message_taken_mid_turn_is_not_sent(self):
        t, _o = self.scripted()                                            # no subagent's report: the owner is not told of these
        t.absorb('<cross-session-message from="SAMPLE">SAMPLE-CROSS</cross-session-message>', ts(1, 3), ts(1, 4), isMeta=True, origin="peer")
        self.assertEqual((self.items(t)[-1]["lines"], self.items(t)[-1]["prompt"]), ([], None))

    def test_a_notice_with_no_report_in_it_writes_no_line(self):
        t, _o = self.scripted()
        n = len(self.items(t))
        self.notice(t, None, ts(1, 3))                                    # a shell command ended
        self.notice(t, "  ", ts(1, 4))
        self.notice(t, "This agent's report was delivered to you as a message from \"SAMPLE\". Read it there.", ts(1, 5))
        self.assertEqual([x for it in self.items(t)[n:] for x in it["lines"]], [])
        self.assertFalse(any(it["text"] or it["prompt"] for it in self.items(t)[n:]))

    def test_a_subagent_a_script_waited_for_reports_in_its_result(self):
        t, o = self.scripted()
        t.inner(o, "Agent", {"description": "SAMPLE lane", "prompt": "SAMPLE"}, "SAMPLE-REPORT here", ts(1, 2))
        self.assertEqual(self.items(t)[-1]["lines"], ["AGENT REPORT: SAMPLE-REPORT here"])


class CheckCase(Base):
    def test_a_first_check_sends_the_span_and_only_the_note_lines_added_today(self):
        self.fx.a_day()
        self.fx.note("01_Projects/SampleApp/60 - New Design.md", "---\nsummary: \"new\"\n---\n# N\n\nUNTRACKED-LINE\n")
        t = self.fx.session(self.fx.vault)
        t.tool("Write", {"file_path": str(self.fx.vault / "01_Projects/SampleApp/60 - New Design.md"), "content": "x"}, ts(1, 10))
        rec = Recording({"big_picture": "The gate moves first.", "now": "writing the note",
                         "new_decisions": [{"text": "Move the gate before the screen", "by": "you",
                                            "quote": "move the gate before the screen"},
                                           {"text": "Keep the old default", "by": "claude", "quote": "ignored"}],
                         "open": ["walk the gate"]})
        r = self.fx.refresh("sampleapp", rec)
        self.assertEqual(len(rec.prompts), 1)
        p = rec.prompts[0]
        self.assertIn("nothing yet", p)
        self.assertIn("SANG: let's move the gate", p)
        self.assertIn("NEW-LINE-THREE", p)                    # the line the session added
        self.assertNotIn("OLD-LINE-ONE", p)                   # lines from before the session are not sent
        self.assertIn("summary: the briefing, gate first", p)
        self.assertIn("UNTRACKED-LINE", p)                    # a new, untracked note is all added
        self.assertIn("ref commit:abc1234", p)
        s = self.fx.view("sampleapp")["sessions"][0]
        st = s["story"]
        self.assertEqual((st["big_picture"], st["now"], st["open"]), ("The gate moves first.", "writing the note", ["walk the gate"]))
        self.assertEqual([(d["by"], d["quote"], d["new"]) for d in st["decisions"]],
                         [("you", "move the gate before the screen", True), ("claude", None, True)])
        self.assertEqual(st["decisions"][0]["at"], ts(1))     # a quoted decision is dated by its prompt
        self.assertGreater(s["last_check_usd"], 0)
        self.assertEqual(s["pending"], 0)
        self.assertEqual(r["sessions"][0]["added"], {"decisions": 2, "outputs": 4})

    def test_a_check_asks_the_agents_model_and_leaves_room_for_a_whole_answer(self):
        """One telling of seven was cut at 3,000 tokens and paid for (a model's thinking counts toward the limit): a check may
        answer in 6,000 (the day's telling after it in 4,000), and a host with no model chosen asks Sonnet 5.6, with the refusal fallback."""
        self.fx.a_day()
        asked = []

        class Asked(Recording):
            def __call__(self, method, url, headers, body, timeout):
                b = json.loads(body)
                asked.append((b["model"], b["max_tokens"], b.get("fallbacks"), headers.get("anthropic-beta")))
                return super().__call__(method, url, headers, body, timeout)

        self.fx.refresh("sampleapp", Asked({"big_picture": "bp"}))
        self.assertEqual(asked, [("claude-sonnet-5-6", n, "default", model_api.FALLBACK_BETA) for n in (6000, 4000)])

    def test_an_unchanged_second_check_makes_no_call(self):
        self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["cost_usd"], 0.0)
        self.assertEqual(r["sessions"][0]["calls"], 0)
        s = self.fx.view("sampleapp")["sessions"][0]
        self.assertEqual(s["last_check_usd"], 0.0)            # the last check found nothing new: $0
        self.assertIsNotNone(s["checked_at"])

    def test_a_second_check_sends_only_the_new_part_and_the_note_lines_added_since(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "The gate moves first.",
                                               "new_decisions": [{"text": "Move the gate first", "by": "you",
                                                                  "quote": "move the gate before the screen"}],
                                               "open": ["walk the gate"]}))
        t.prompt("now walk it and tell me", ts(3))
        t.say("Walking it.", ts(3, 1))
        p = self.fx.note("01_Projects/SampleApp/13 - Briefing (rolling).md",
                         "---\nsummary: \"the briefing, gate first\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\nNEW-LINE-THREE\nLINE-FOUR-LATER\n")
        t.tool("Edit", {"file_path": str(p)}, ts(3, 2))
        rec = Recording({"big_picture": "The gate moved first and was walked.",
                         "new_decisions": [{"text": "Move the gate first", "by": "you", "quote": ""},
                                           {"text": "Walk it on main", "by": "claude", "quote": ""}],
                         "open": []})
        self.fx.refresh("sampleapp", rec)
        [p2] = rec.prompts
        self.assertIn("Big picture: The gate moves first.", p2)              # the story so far
        self.assertIn("1. [you] Move the gate first", p2)
        self.assertIn("SANG: now walk it and tell me", p2)                   # the new part
        self.assertNotIn("let's move the gate", p2)                          # not the part already told
        self.assertNotIn("SampleApp 13: the gate moves first", p2)
        self.assertIn("LINE-FOUR-LATER", p2)                                 # the note's lines added since the last check
        self.assertNotIn("NEW-LINE-THREE", p2)
        st = self.fx.view("sampleapp")["sessions"][0]["story"]
        self.assertEqual([d["text"] for d in st["decisions"]], ["Move the gate first", "Walk it on main"])  # appended, never rewritten
        self.assertEqual([d["new"] for d in st["decisions"]], [False, True])
        self.assertEqual(st["decisions"][0]["quote"], "move the gate before the screen")
        self.assertEqual(st["big_picture"], "The gate moved first and was walked.")
        self.assertEqual(st["open"], [])

    def test_a_span_of_tools_only_makes_no_call_but_keeps_what_came_out(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        tid = t.tool("Bash", {"command": 'git commit -qm "Tools only" && git log --oneline -1'}, ts(4))
        t.result(tid, "def5678 Tools only", ts(4, 1))
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual(r["sessions"][0]["added"], {"decisions": 0, "outputs": 1})
        out = self.fx.view("sampleapp")["sessions"][0]["story"]["outputs"]
        self.assertEqual([(o["text"], o["new"]) for o in out if o["kind"] == "commit"][-1], ("Tools only", True))
        self.assertTrue(any("no call" in x for x in r["logs"]))

    def test_a_shrunk_file_rebuilds_from_the_start(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "first"}))
        lines = t.path.read_text().splitlines(keepends=True)
        t.path.write_text("".join(lines[:10]))              # still the prompt and the note's edit
        os.utime(t.path, (NOW.timestamp() - 60,) * 2)
        rec = Recording({"big_picture": "rebuilt"})
        r = self.fx.refresh("sampleapp", rec)
        self.assertTrue(r["sessions"][0]["rebuilt"])
        self.assertIn("nothing yet", rec.prompts[0])
        self.assertIn("SANG: let's move the gate", rec.prompts[0])
        self.assertEqual(self.fx.view("sampleapp")["sessions"][0]["story"]["big_picture"], "rebuilt")

    def test_another_record_at_the_offset_rebuilds(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "first"}))
        lines = t.path.read_text().splitlines(keepends=True)
        last = json.loads(lines[-1])
        last["uuid"] = "x" * len(last["uuid"])                  # same length, another record
        lines[-1] = json.dumps(last) + "\n"
        t.path.write_text("".join(lines))
        os.utime(t.path, (NOW.timestamp() - 60,) * 2)
        rec = Recording({"big_picture": "rebuilt"})
        self.assertTrue(self.fx.refresh("sampleapp", rec)["sessions"][0]["rebuilt"])
        self.assertEqual(len(rec.prompts), 1)

    def test_a_long_first_span_is_cut_into_chunks_one_call_each_in_order(self):
        t = self.fx.session(self.fx.vault)
        t.tool("Write", {"file_path": str(self.fx.vault / "01_Projects/SampleApp/61 - Long.md")}, ts(1))
        self.fx.note("01_Projects/SampleApp/61 - Long.md", "# L\n\nLONG-NOTE\n")
        for k in range(30):
            t.prompt("PROMPT-%02d " % k + "w" * 900, ts(1, k + 1))
        old = story.CHUNK_CHARS
        story.CHUNK_CHARS = 5000
        try:
            rec = Recording({"big_picture": "after part 1"}, {"big_picture": "after part 2"}, {"big_picture": "after the rest"})
            r = self.fx.refresh("sampleapp", rec)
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
        (self.fx.config / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": model_api.MONTHLY_CAP_USD - 0.001, "calls": 1}}}))
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual(len(r["errors"]), 1)
        self.assertIn("cap", r["errors"][0])
        self.assertIsNone(self.fx.view("sampleapp")["sessions"][0]["story"])   # nothing landed; the next check starts over

    def test_an_edited_note_never_shows_its_old_summary(self):
        """11-28: an edited note read its old summary after the edit. An edited note says what
        changed (the model is asked for a line for every note) or only "Updated: <title>"; only a note the session
        made may be told by its summary."""
        fx = self.fx
        fx.note("01_Projects/SampleApp/00 - Concept.md", "---\nsummary: \"OLD-SUMMARY SAMPLE\"\n---\n# C\n\nOld.\n")
        fx.commit("2026-10-16T11:00:00Z")
        t = fx.session(fx.vault)
        t.prompt("SAMPLE: rewrite the concept", ts(1))
        p = fx.note("01_Projects/SampleApp/00 - Concept.md",
                    "---\nsummary: \"OLD-SUMMARY SAMPLE\"\n---\n# C\n\nOld.\nSAMPLE-ADDED line one.\n")
        t.tool("Edit", {"file_path": str(p)}, ts(1, 1))
        n = fx.note("01_Projects/SampleApp/62 - Fresh Design.md", "---\nsummary: \"FRESH-SUMMARY the new design\"\n---\n# F\n")
        t.tool("Write", {"file_path": str(n)}, ts(1, 2))
        rec = Recording({"big_picture": "bp"})
        fx.refresh("sampleapp", rec)
        prompt = rec.prompts[0]
        self.assertIn("output_lines entry for each", prompt)
        self.assertIn("<<<note ref 01_Projects/SampleApp/00 - Concept.md", prompt)
        self.assertIn("edited today", prompt)
        self.assertIn("new today", prompt)
        self.assertIn("EVERY vault note", story.SYSTEM)
        notes = {o["ref"]: o["text"] for o in fx.view("sampleapp")["sessions"][0]["story"]["outputs"] if o["kind"] == "note"}
        self.assertEqual(notes["01_Projects/SampleApp/00 - Concept.md"], "Updated: 00 - Concept")
        self.assertEqual(notes["01_Projects/SampleApp/62 - Fresh Design.md"], "FRESH-SUMMARY the new design")
        self.assertNotIn("OLD-SUMMARY", json.dumps(fx.view("sampleapp")))
        # The model's line wins; a later check shows it as the line so far and may replace it.
        t.prompt("and a second pass", ts(2))
        fx.note("01_Projects/SampleApp/00 - Concept.md",
                "---\nsummary: \"OLD-SUMMARY SAMPLE\"\n---\n# C\n\nOld.\nSAMPLE-ADDED line one.\nSAMPLE-ADDED line two.\n")
        t.tool("Edit", {"file_path": str(p)}, ts(2, 1))
        rec = Recording({"big_picture": "bp", "output_lines": [{"ref": "00 - Concept", "text": "SAMPLE-LINE: the concept changed."}]})
        fx.refresh("sampleapp", rec)
        notes = {o["ref"]: o["text"] for o in fx.view("sampleapp")["sessions"][0]["story"]["outputs"] if o["kind"] == "note"}
        self.assertEqual(notes["01_Projects/SampleApp/00 - Concept.md"], "SAMPLE-LINE: the concept changed.")
        t.prompt("a third pass", ts(3))
        fx.note("01_Projects/SampleApp/00 - Concept.md",
                "---\nsummary: \"OLD-SUMMARY SAMPLE\"\n---\n# C\n\nOld.\nSAMPLE-ADDED line one.\nSAMPLE-ADDED line two.\nZ.\n")
        t.tool("Edit", {"file_path": str(p)}, ts(3, 1))
        rec = Recording({"big_picture": "bp"})
        fx.refresh("sampleapp", rec)
        self.assertIn("line so far: SAMPLE-LINE: the concept changed.", rec.prompts[0])

    def test_housekeeping_notes_never_come_out_and_are_never_sent(self):
        """A note map, the repo catalog and any "Auto-generated" note are housekeeping, not what came out."""
        fx = self.fx
        t = fx.session(fx.vault)
        t.prompt("write the design and file it", ts(1))
        for rel, text in (("01_Projects/SampleApp/201 - Note Map.md", "---\nsummary: \"An index\"\n---\nMAP-ROW\n"),
                          ("03_Resources/Dev Environment/07 - Repo Catalog — Checkouts (rolling).md",
                           "---\nsummary: \"The repos\"\n---\nCATALOG-ROW\n"),
                          ("01_Projects/SampleApp/202 - Index.md", "---\nsummary: \"Auto-generated index of notes\"\n---\nINDEX-ROW\n"),
                          ("01_Projects/SampleApp/63 - Real Design.md", "---\nsummary: \"the real design\"\n---\nREAL-ROW\n")):
            t.tool("Write", {"file_path": str(fx.note(rel, text))}, ts(1, 1))
        rec = Recording({"big_picture": "bp"})
        fx.refresh("sampleapp", rec)
        sent = rec.prompts[0].split(">>>", 1)[1]           # past the transcript (its TOOL lines name every path)
        for gone in ("MAP-ROW", "CATALOG-ROW", "INDEX-ROW", "201 - Note Map", "Repo Catalog", "202 - Index"):
            self.assertNotIn(gone, sent)
        self.assertIn("REAL-ROW", sent)
        refs = [o["ref"] for o in fx.view("sampleapp")["sessions"][0]["story"]["outputs"] if o["kind"] == "note"]
        self.assertEqual(refs, ["01_Projects/SampleApp/63 - Real Design.md"])
        self.assertTrue(story.housekeeping("x/201 - Note Map.md"))
        self.assertTrue(story.housekeeping("x/a.md", "Auto-generated index"))
        self.assertFalse(story.housekeeping("x/13 - Briefing (rolling).md", "SampleApp's rolling briefing"))

    def test_a_story_kept_before_the_fix_is_read_by_the_rule(self):
        """A state written before 11-28's fix (no `created`, the summary as the line, a note map listed) reads by the
        new rule: the edited note as "Updated", the note map gone."""
        self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        sp = self.fx.store_root / "stories" / "2026-10-17" / "5e551000-aaaa-bbbb-cccc-000000000001.json"
        st = json.loads(sp.read_text())
        for o in st["story"]["outputs"]:
            if o["kind"] == "note":
                o.pop("created", None)
                o["text"] = "STALE-SUMMARY of the briefing"
        st["story"]["outputs"].append({"kind": "note", "text": "Auto-generated index of SampleApp notes", "key": "01_Projects/SampleApp/201 - Note Map.md",
                                       "ref": "01_Projects/SampleApp/201 - Note Map.md", "at": ts(1, 4), "auto": True, "check": 1})
        sp.write_text(json.dumps(st))
        out = self.fx.view("sampleapp")["sessions"][0]["story"]["outputs"]
        self.assertEqual([o["text"] for o in out if o["kind"] == "note"], ["Updated: 13 - Briefing (rolling)"])

    def test_the_view_shape_is_the_contract(self):
        self.fx.a_day()
        v = self.fx.view("sampleapp")
        self.assertEqual((set(v), v["telling"]), ({"project", "name", "day", "sessions", "telling"}, None))
        self.assertEqual(v["day"], "2026-10-17")
        s = v["sessions"][0]
        self.assertEqual(set(s), {"id", "short", "started", "last", "live", "first_prompt", "cwd", "checked_at",
                                  "last_check_usd", "pending", "story"})
        self.assertEqual((s["story"], s["checked_at"], s["last_check_usd"]), (None, None, None))   # never checked
        self.assertGreater(s["pending"], 0)
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "new_decisions": [{"text": "d", "by": "claude", "quote": ""}]}))
        st = self.fx.view("sampleapp")["sessions"][0]["story"]
        self.assertEqual(set(st), {"big_picture", "now", "headline", "route", "decisions", "outputs", "open"})
        self.assertIsNone(st["now"])
        self.assertEqual(set(st["decisions"][0]), {"text", "by", "quote", "at", "new"})

    def test_the_cli_runs_a_fake_refresh_with_events(self):
        self.fx.a_day()
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        p = subprocess.run([sys.executable, str(HERE / "story.py"), "refresh", "sampleapp", "--events", "--fake"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        ev = [json.loads(x) for x in p.stdout.splitlines()]
        self.assertEqual(ev[0], dict(ev[0], event="started", kind="story", project="sampleapp"))
        sess = [e for e in ev if e["event"] == "session"]
        self.assertEqual(len(sess), 1)
        self.assertEqual(set(sess[0]) - {"t"}, {"event", "id", "changed", "cost_usd", "added"})
        self.assertTrue(sess[0]["changed"])
        self.assertEqual(ev[-1]["event"], "done")
        self.assertEqual(ev[-1]["cost_usd"], 0.0)
        self.assertFalse((self.fx.config / "anthropic-spend.json").exists())   # the fake spends nothing
        self.assertNotIn(KEY, p.stdout + p.stderr)
        p = subprocess.run([sys.executable, str(HERE / "story.py"), "sampleapp"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Big picture: fake big_picture", p.stdout)
        self.assertIn("commit SampleApp 13: the gate moves first", p.stdout)


class CompactedCase(Base):
    """When a session is compacted, Claude Code writes a summary of it as a `user` record: long, and with Claude's words in it."""
    items, prompts = MidTurnCase.items, MidTurnCase.prompts

    def compacted(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE-FIRST: build the gate", ts(1))
        t.add({"type": "user", "timestamp": ts(2), "isCompactSummary": True, "isVisibleInTranscriptOnly": True, "message": {
            "role": "user", "content": "SAMPLE-SUMMARY: he asked to build the gate; Claude chose a blue door. " + "x" * 5000}})
        t.say("Going on.", ts(2, 1))
        return t

    def test_the_summary_is_not_his_prompt_and_is_not_sent(self):
        t = self.compacted()
        self.assertEqual(self.prompts(t), [(ts(1), "SAMPLE-FIRST: build the gate")])
        self.assertEqual([x for it in self.items(t) for x in it["lines"]], ["[10:00] SANG: SAMPLE-FIRST: build the gate", "[11:01] CLAUDE: Going on."])
        self.assertFalse(any(it["text"] for it in self.items(t) if it["ts"] == ts(2)))     # alone it is nothing to tell

    def test_the_day_s_first_prompt_is_what_he_asked_not_a_summary(self):
        t = self.fx.session(self.fx.repo)
        summary = {"type": "user", "timestamp": ts(1), "isCompactSummary": True, "message": {"role": "user", "content": "SAMPLE-SUMMARY of it"}}
        t.add(dict(summary))
        self.assertIsNone(story.prompt_text(summary))
        self.assertIsNone(self.fx.view("sampleapp")["sessions"][0]["first_prompt"])         # nothing yet that he asked
        t.prompt("SAMPLE-ASKED: carry on with the gate", ts(1, 5))
        self.assertEqual(self.fx.view("sampleapp")["sessions"][0]["first_prompt"], "SAMPLE-ASKED: carry on with the gate")

    def test_its_words_are_never_his_quote_and_his_own_keep_their_time(self):
        self.compacted()
        rec = Recording({"big_picture": "bp", "new_decisions": [
            {"text": "A blue door", "by": "you", "quote": "chose a blue door"},
            {"text": "Build the gate", "by": "you", "quote": "build the gate"}]})
        self.fx.refresh("sampleapp", rec)
        got = [(d["quote"], d["at"]) for d in self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]]
        self.assertIsNone(got[0][0])
        self.assertEqual(got[1], ("build the gate", ts(1)))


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
        n = fx.note("01_Projects/SampleApp/64 - Sub Design.md", "---\nsummary: \"the sub's design\"\n---\n# D\n\nSUB-NOTE-LINE\n")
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
        self.assertEqual([x["id"][:8] for x in self.fx.sessions("sampleapp")], ["7a7a7a7a"])
        self.assertEqual(self.fx.sessions("sampletool"), [])
        cache = json.loads((self.fx.store_root / "stories" / ".scan.json").read_text())["files"]
        self.assertEqual(cache[str(sub.path)]["offset"], sub.path.stat().st_size)    # the scan cache covers it
        rec = Recording({"big_picture": "bp"})
        r = self.fx.refresh("sampleapp", rec)
        self.assertEqual(r["sessions"][0]["calls"], 1)
        [prompt] = rec.prompts
        self.assertIn("SUB-NOTE-LINE", prompt)                               # the note's added lines
        self.assertIn("<<<note ref 01_Projects/SampleApp/64 - Sub Design.md", prompt)
        self.assertIn("REPORT-FROM-THE-SUB", prompt)                         # its report, in the parent's transcript
        self.assertIn("ref commit:beef123", prompt)
        for secret in self.SECRETS:
            self.assertNotIn(secret, prompt)
        out = [(o["kind"], o["text"], o["ref"]) for o in self.fx.view("sampleapp")["sessions"][0]["story"]["outputs"]]
        self.assertIn(("note", "the sub's design", "01_Projects/SampleApp/64 - Sub Design.md"), out)
        self.assertIn(("commit", "Sub design note", "beef123"), out)
        self.assertEqual([o for o in out if o[0] == "push"], [("push", "pushed vault", "origin/main")])

    def test_no_new_subagent_bytes_no_call_and_a_subagent_only_write_marks_the_parent_pending(self):
        t, sub = self.parent_and_sub()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        [s] = self.fx.view("sampleapp")["sessions"]
        self.assertEqual(s["pending"], 0)
        r = self.fx.refresh("sampleapp", never)                                 # nothing new anywhere: no call
        self.assertEqual((r["errors"], r["sessions"][0]["calls"]), ([], 0))
        sub.say("SUBAGENT-REPLY-SECRET more words, no write", ts(2))         # new bytes, nothing written: still no call
        self.assertGreater(self.fx.view("sampleapp")["sessions"][0]["pending"], 0)
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual((r["errors"], r["sessions"][0]["calls"]), ([], 0))
        self.assertEqual(self.fx.view("sampleapp")["sessions"][0]["pending"], 0)
        size = t.path.stat().st_size
        n = self.fx.note("01_Projects/SampleApp/65 - Later.md", "---\nsummary: \"later\"\n---\nLATER-LINE\n")
        sub.tool("Edit", {"file_path": str(n)}, ts(2, 5))                     # only the subagent writes
        self.assertEqual(t.path.stat().st_size, size)
        self.assertGreater(self.fx.view("sampleapp")["sessions"][0]["pending"], 0)
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        self.assertEqual(len(rec.prompts), 1)
        self.assertIn("LATER-LINE", rec.prompts[0])
        self.assertNotIn("SUB-NOTE-LINE", rec.prompts[0])                     # only what is new since the last check
        for secret in self.SECRETS:
            self.assertNotIn(secret, rec.prompts[0])
        self.assertEqual(self.fx.view("sampleapp")["sessions"][0]["pending"], 0)

    def test_a_cd_before_git_names_the_repo_a_commit_is_in(self):
        """A subagent works in a repo (or its worktree) by `cd <dir> && git commit`: the commit is that repo's."""
        wt = self.fx.home / "nonvis" / "sampleapp-wt"
        git(self.fx.repo, "worktree", "add", "-q", "--detach", str(wt))
        acts = story.git_actions('cd ~/nonvis/sampleapp-wt && pwd && git add a.txt && git commit -q -m "In the worktree"',
                                 str(self.fx.vault))
        self.assertEqual([(a["git"], story._repo_name(a["dir"])) for a in acts], [("add", "sampleapp"), ("commit", "sampleapp")])
        self.assertEqual(acts[1]["subject"], "In the worktree")
        acts = story.git_actions("cd %s && git -C ../../vault push -q" % self.fx.repo, "/")
        self.assertEqual(story._repo_name(acts[0]["dir"]), "vault")
        acts = story.git_actions('grep cd x; git commit -m "Here"', str(self.fx.vault))     # `cd` as an argument is not a cd
        self.assertEqual(story._repo_name(acts[0]["dir"]), "vault")

    def test_a_working_subagent_keeps_a_quiet_parent_live(self):
        t, sub = self.parent_and_sub()
        os.utime(t.path, (NOW.timestamp() - 1800,) * 2)                       # the parent quiet for 30 minutes
        self.assertTrue(self.fx.sessions("sampleapp")[0]["live"])               # its subagent wrote 2 minutes ago
        os.utime(sub.path, (NOW.timestamp() - 1800,) * 2)
        self.assertFalse(self.fx.sessions("sampleapp")[0]["live"])

    def quiet_parent(self):
        """A parent whose last record is yesterday's (23:49 KST) and its subagent, started before midnight, that
        wrote a new note and edited the briefing today."""
        fx = self.fx
        t = fx.session(fx.vault, "7b7b7b7b-0000-0000-0000-000000000008")
        t.prompt("SAMPLE-YESTERDAY: have a subagent write the plan", "2026-10-16T14:48:00.000Z")       # 23:48 KST
        t.tool("Agent", {"description": "write the plan", "subagent_type": "doer", "prompt": "do it"},
               "2026-10-16T14:49:00.000Z")
        quiet = datetime(2026, 10, 16, 14, 49, tzinfo=timezone.utc).timestamp()
        os.utime(t.path, (quiet, quiet))                                     # not written since yesterday
        sub = Transcript(t.path.with_suffix("") / "subagents" / "agent-b1b2b3b4.jsonl", fx.vault)
        old = fx.note("01_Projects/SampleApp/67 - SAMPLE Yesterday.md", "---\nsummary: \"y\"\n---\nYESTERDAY-LINE\n")
        sub.tool("Write", {"file_path": str(old), "content": "SUBAGENT-CONTENT-SECRET"}, "2026-10-16T14:55:00.000Z")
        sub.say("SUBAGENT-REPLY-SECRET still at it past midnight", "2026-10-16T15:05:00.000Z")       # 00:05 KST
        n = fx.note("01_Projects/SampleApp/66 - SAMPLE Plan.md", "---\nsummary: \"the sub's plan\"\n---\n# P\n\nPLAN-LINE\n")
        sub.tool("Write", {"file_path": str(n), "content": "SUBAGENT-CONTENT-SECRET"}, "2026-10-16T15:10:00.000Z")
        b = fx.note("01_Projects/SampleApp/13 - Briefing (rolling).md",
                    "---\nsummary: \"the briefing\"\n---\n# B\n\nOLD-LINE-ONE\nOLD-LINE-TWO\nSUB-BRIEF-LINE\n")
        sub.tool("Edit", {"file_path": str(b)}, "2026-10-16T15:12:00.000Z")
        return t, sub

    def test_a_parent_quiet_since_yesterday_is_todays_when_its_subagent_wrote_today(self):
        """The session is today's, told from what the subagent wrote (never the parent's yesterday, never the
        subagent's words), after that yesterday, which no check saw; a second check with nothing new makes no call."""
        fx = self.fx
        t, sub = self.quiet_parent()
        self.assertEqual([x["id"][:8] for x in fx.sessions("sampleapp")], ["7b7b7b7b"])
        self.assertEqual(fx.sessions("sampletool"), [])
        [s] = fx.sessions("sampleapp")
        self.assertEqual((s["started"], s["last"], s["live"]), ("2026-10-16T15:05:00.000Z", "2026-10-16T15:12:00.000Z", True))
        [v] = fx.view("sampleapp")["sessions"]
        self.assertEqual(v["pending"], sub.path.stat().st_size)             # the parent has no unread bytes today
        rec = Recording({"big_picture": "bp"})
        r = fx.refresh("sampleapp", rec)
        self.assertEqual((r["errors"], r["sessions"][0]["calls"]), ([], 2))
        [before, prompt] = rec.prompts
        self.assertEqual([x in before for x in ("SAMPLE-YESTERDAY", "YESTERDAY-LINE", "PLAN-LINE", "SUB-BRIEF-LINE") + self.SECRETS], [True, True] + [False] * (2 + len(self.SECRETS)))
        self.assertIn("PLAN-LINE", prompt)
        self.assertIn("SUB-BRIEF-LINE", prompt)
        self.assertIn("<<<note ref 01_Projects/SampleApp/66 - SAMPLE Plan.md", prompt)
        for gone in ("SAMPLE-YESTERDAY", "YESTERDAY-LINE", "OLD-LINE-ONE") + self.SECRETS:
            self.assertNotIn(gone, prompt)                                   # the base is the vault before today
        [v] = fx.view("sampleapp")["sessions"]
        out = [(o["kind"], o["text"], o["ref"]) for o in v["story"]["outputs"]]
        self.assertIn(("note", "the sub's plan", "01_Projects/SampleApp/66 - SAMPLE Plan.md"), out)
        self.assertIn(("note", "Updated: 13 - Briefing (rolling)", "01_Projects/SampleApp/13 - Briefing (rolling).md"), out)
        self.assertNotIn("01_Projects/SampleApp/67 - SAMPLE Yesterday.md", [o[2] for o in out])
        self.assertEqual(v["pending"], 0)
        r = fx.refresh("sampleapp", never)                                   # nothing new: no call
        self.assertEqual((r["errors"], r["sessions"][0]["calls"]), ([], 0))

    def test_a_quiet_parent_rebuilt_never_reads_its_yesterday(self):
        """The parent's file shrank under the last check: the rebuild starts at its end (it has no record today),
        never at byte 0, and the subagent's writes are told again."""
        fx = self.fx
        t, sub = self.quiet_parent()
        fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        first = t.path.read_text().splitlines()[0]
        t.path.write_text(first + "\n")                                     # only yesterday's prompt left
        quiet = datetime(2026, 10, 16, 14, 49, tzinfo=timezone.utc).timestamp()
        os.utime(t.path, (quiet, quiet))
        rec = Recording({"big_picture": "bp again"})
        r = fx.refresh("sampleapp", rec)
        self.assertEqual((r["errors"], r["sessions"][0]["rebuilt"], r["sessions"][0]["calls"]), ([], True, 1))
        self.assertIn("PLAN-LINE", rec.prompts[0])
        self.assertNotIn("SAMPLE-YESTERDAY", rec.prompts[0])


# ── one story per (session, day), the flat files moved, 14 days by the day (#140) ──

NOW2 = datetime(2026, 10, 17, 16, 0, tzinfo=timezone.utc)      # 01:00 KST on 10-18: past midnight


class ClipCase(Base):
    items = MidTurnCase.items

    def test_his_prompt_and_the_reply_that_ends_a_turn_are_told_whole(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE ask. " + "word " * 1500 + "SAMPLE-SECOND-ORDER", ts(1))
        t.say("SAMPLE on the way. " + "word " * 500 + "SAMPLE-MIDWAY-END", ts(1, 1))
        t.tool("Bash", {"command": "true"}, ts(1, 1))
        t.say("SAMPLE done. " + "word " * 1000 + "SAMPLE-WAITS-ON-YOU", ts(1, 5), stop="end_turn")
        t.prompt("SAMPLE huge. " + "word " * 9000, ts(1, 9))
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        self.assertIn("SAMPLE-SECOND-ORDER", rec.prompts[0])
        self.assertIn("SAMPLE-WAITS-ON-YOU", rec.prompts[0])              # what is done and what waits is at its end
        self.assertNotIn("SAMPLE-MIDWAY-END", rec.prompts[0])             # a reply on the way is cut as before
        lines = [x for it in self.items(t) for x in it["lines"]]
        self.assertAlmostEqual(len([x for x in lines if "SAMPLE on the way" in x][0]), len("[10:01] CLAUDE: ") + story.REPLY_CHARS, delta=2)
        self.assertAlmostEqual(len([x for x in lines if "SAMPLE huge" in x][0]), len("[10:09] SANG: ") + story.PROMPT_CHARS, delta=2)


def ts2(h, m=0, s=0):
    """A timestamp on 10-18 KST (the UTC hours 15–23 of 10-17)."""
    return "2026-10-17T%02d:%02d:%02d.000Z" % (h, m, s)


class DaysCase(Base):
    def put_flat(self, sid, **fields):
        d = self.fx.store_root / "stories"
        d.mkdir(parents=True, exist_ok=True)
        st = story.new_state(fields.pop("day", None), 0)
        if st["day"] is None:
            st.pop("day")
        st["story"].update(fields.pop("story", {}))
        st.update(fields)
        p = d / ("%s.json" % sid)
        p.write_text(json.dumps(st))
        return p

    def sub_write(self, sub, rel, at):
        """A subagent record writing a vault note."""
        note = self.fx.note(rel, "---\nsummary: \"sample\"\n---\n%s\n" % rel)
        with open(sub, "a") as f:
            f.write(json.dumps({"type": "assistant", "timestamp": at, "cwd": str(self.fx.vault), "message": {"content": [
                {"type": "tool_use", "id": "toolu_sub_%s" % at[11:19].replace(":", ""), "name": "Write",
                 "input": {"file_path": str(note)}}]}}) + "\n")

    def day_one(self, rec):
        """Day one (10-17) told at 14:00 KST: a_day, and a subagent that wrote note 40."""
        t = self.fx.a_day()
        sub = self.fx.projects_dir / t.path.parent.name / t.sid / "subagents" / "agent-1.jsonl"
        sub.parent.mkdir(parents=True)
        self.sub_write(sub, "01_Projects/SampleApp/40 - SAMPLE Sub Day One.md", ts(1, 5))
        os.utime(sub, ((NOW - timedelta(minutes=3)).timestamp(),) * 2)
        r = self.fx.refresh("sampleapp", rec)
        self.assertEqual((r["errors"], len(rec.prompts)), ([], 1))
        return t, sub, self.fx.store_root / "stories" / "2026-10-17" / ("%s.json" % t.sid)

    def day_two(self, t, sub):
        """Day two's first records (00:30 KST on 10-18), here and in the subagent; both files written just now."""
        t.prompt("SAMPLE-DAY-TWO: now the second step", ts2(15, 30))
        t.say("On it: the second step.", ts2(15, 31))
        self.sub_write(sub, "01_Projects/SampleApp/41 - SAMPLE Sub Day Two.md", ts2(15, 40))
        for f in (t.path, sub):
            os.utime(f, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)

    def test_the_evening_after_the_last_check_is_told_into_day_one_and_day_two_starts_at_midnight(self):
        fx = self.fx
        rec = Recording({"big_picture": "SAMPLE day one", "open": ["SAMPLE-OPEN-ONE"]},
                        {"big_picture": "SAMPLE day one, evening too", "open": ["SAMPLE-OPEN-EVENING"]},
                        {"big_picture": "SAMPLE day two"})
        t, sub, p1 = self.day_one(rec)
        st1 = json.loads(p1.read_text())
        self.assertEqual((st1["day"], st1["projects"], st1["story"]["big_picture"]), ("2026-10-17", ["sampleapp"], "SAMPLE day one"))
        self.assertEqual(st1["started"], ts(1))
        # The evening of day one, after its last check: a prompt, a note, a subagent's note, and a commit made at
        # 23:59:58 whose result lands after midnight.
        t.prompt("SAMPLE-EVENING: write the evening note", ts(13))
        t.tool("Write", {"file_path": str(fx.note("01_Projects/SampleApp/42 - SAMPLE Evening.md", "---\nsummary: \"e\"\n---\nEVE\n"))},
               ts(13, 5))
        self.sub_write(sub, "01_Projects/SampleApp/43 - SAMPLE Sub Evening.md", ts(13, 10))
        tid = t.tool("Bash", {"command": 'git commit -q -m "SAMPLE evening commit"'}, ts(14, 59, 58))
        midnight = t.path.stat().st_size                              # day two starts here: the commit's result
        t.result(tid, "[main 5a3e1f0] SAMPLE evening commit\n 1 file changed", ts2(15, 0, 1))
        self.day_two(t, sub)
        r = fx.refresh("sampleapp", rec, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts)), ([], 3))     # day one finished, then day two
        close, two = rec.prompts[1], rec.prompts[2]
        self.assertIn("SAMPLE-EVENING", close)
        self.assertIn("Big picture: SAMPLE day one", close)            # day one's story so far
        self.assertNotIn("SAMPLE-DAY-TWO", close)
        self.assertIn("SAMPLE-DAY-TWO", two)
        self.assertIn("nothing yet", two)                              # day two starts with no story so far
        self.assertIn("The session began before today, on 2026-10-17 at 10:00 KST; that part is not shown", two)
        self.assertIn("\nBig picture then: SAMPLE day one, evening too\nOpen then:\n  - SAMPLE-OPEN-EVENING\n", two)
        for gone in ("SAMPLE-EVENING", "SAMPLE-OPEN-ONE"):             # what was said that day is not sent, nor what the evening closed
            self.assertNotIn(gone, two)
        self.assertEqual(two.count("SAMPLE day one"), 1)
        st1 = json.loads(p1.read_text())
        self.assertEqual((st1["story"]["big_picture"], st1["story"]["open"]), ("SAMPLE day one, evening too", ["SAMPLE-OPEN-EVENING"]))
        self.assertEqual((st1["offset"], st1["last"]), (midnight, ts(14, 59, 58)))
        keys1 = [o["key"] for o in st1["story"]["outputs"]]
        for k in ("01_Projects/SampleApp/40 - SAMPLE Sub Day One.md", "01_Projects/SampleApp/42 - SAMPLE Evening.md",
                  "01_Projects/SampleApp/43 - SAMPLE Sub Evening.md", "commit:5a3e1f0"):
            self.assertIn(k, keys1)                                    # the commit is the day of its call
        self.assertNotIn("01_Projects/SampleApp/41 - SAMPLE Sub Day Two.md", keys1)
        p2 = fx.store_root / "stories" / "2026-10-18" / ("%s.json" % t.sid)
        st2 = json.loads(p2.read_text())
        self.assertEqual((st2["day"], st2["projects"], st2["story"]["big_picture"]), ("2026-10-18", ["sampleapp"], "SAMPLE day two"))
        self.assertEqual((st2["checks"][0]["from"], st2["started"]), (midnight, ts2(15, 0, 1)))
        keys2 = [o["key"] for o in st2["story"]["outputs"]]
        self.assertIn("01_Projects/SampleApp/41 - SAMPLE Sub Day Two.md", keys2)
        for k in ("01_Projects/SampleApp/40 - SAMPLE Sub Day One.md", "01_Projects/SampleApp/42 - SAMPLE Evening.md",
                  "01_Projects/SampleApp/43 - SAMPLE Sub Evening.md", "commit:5a3e1f0",
                  "01_Projects/SampleApp/13 - Briefing (rolling).md"):
            self.assertNotIn(k, keys2)
        self.assertNotIn(tid, st2["tools"])
        self.assertEqual(st2["subs"]["agent-1.jsonl"]["offset"], sub.stat().st_size)
        [s2] = r["sessions"]
        self.assertEqual((s2["calls"], s2["closed"]["day"], s2["closed"]["calls"]), (2, "2026-10-17", 1))
        before = (p1.read_bytes(), p1.stat().st_mtime)
        t.say("More of day two.", ts2(16))
        os.utime(t.path, ((NOW2 - timedelta(minutes=1)).timestamp(),) * 2)
        r = fx.refresh("sampleapp", rec, now=NOW2)
        self.assertEqual((len(rec.prompts), r["sessions"][0]["closed"]), (4, None))   # finished once, never again
        self.assertEqual((p1.read_bytes(), p1.stat().st_mtime), before)
        v = fx.view("sampleapp", now=NOW2)
        self.assertEqual((v["day"], v["sessions"][0]["story"]["big_picture"]), ("2026-10-18", "SAMPLE day two"))

    def test_with_nothing_left_in_day_one_there_is_no_extra_call(self):
        rec = Recording({"big_picture": "SAMPLE day one"}, {"big_picture": "SAMPLE day two"})
        t, sub, p1 = self.day_one(rec)
        before = (p1.read_bytes(), p1.stat().st_mtime)
        self.day_two(t, sub)
        r = self.fx.refresh("sampleapp", rec, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), r["sessions"][0]["calls"], r["sessions"][0]["closed"]), ([], 2, 1, None))
        self.assertIn("SAMPLE-DAY-TWO", rec.prompts[1])
        self.assertEqual((p1.read_bytes(), p1.stat().st_mtime), before)   # day one is left exactly as it was

    def test_a_session_that_stopped_before_midnight_is_finished_at_the_next_refresh(self):
        fx = self.fx
        rec = Recording({"big_picture": "SAMPLE day one"}, {"big_picture": "SAMPLE day one, evening too"})
        t, sub, p1 = self.day_one(rec)
        t.prompt("SAMPLE-EVENING: one last note", ts(13))
        t.say("Done for tonight.", ts(13, 50))
        os.utime(t.path, ((NOW + timedelta(hours=8, minutes=50)).timestamp(),) * 2)    # 22:50 KST, then it stopped
        r = fx.refresh("sampleapp", rec, now=NOW2)
        self.assertEqual((r["errors"], r["sessions"], len(rec.prompts)), ([], [], 2))   # not active today
        self.assertIn("SAMPLE-EVENING", rec.prompts[1])
        self.assertEqual([(c["id"], c["day"], c["calls"]) for c in r["closed"]], [(t.sid, "2026-10-17", 1)])
        st1 = json.loads(p1.read_text())
        self.assertEqual((st1["story"]["big_picture"], st1["offset"]), ("SAMPLE day one, evening too", t.path.stat().st_size))
        r = fx.refresh("sampleapp", never, now=NOW2)                       # nothing left: no call
        self.assertEqual((r["errors"], r["closed"]), ([], []))

    def test_a_check_keeps_every_project_the_session_belongs_to(self):
        fx = self.fx
        t = fx.session(fx.vault)
        t.prompt("SAMPLE: both notes", ts(1))
        t.tool("Write", {"file_path": str(fx.note("01_Projects/SampleApp/50 - SAMPLE A.md", "a\n"))}, ts(1, 1))
        t.tool("Write", {"file_path": str(fx.note("01_Projects/SampleTool/51 - SAMPLE B.md", "b\n"))}, ts(1, 2))
        fx.refresh("sampleapp", Recording({"big_picture": "bp"}))
        st = json.loads((fx.store_root / "stories" / "2026-10-17" / ("%s.json" % t.sid)).read_text())
        self.assertEqual(st["projects"], ["sampleapp", "sampletool"])

    def test_flat_files_move_into_their_day_with_their_projects(self):
        fx = self.fx
        # A: wrote SampleApp on 10-16 and SampleTool on 10-17: on 10-16 it belonged to SampleApp only.
        a = fx.session(fx.vault, "5e551000-0000-0000-0000-00000000000a")
        a.prompt("SAMPLE: day before", "2026-10-16T01:00:00.000Z")
        a.tool("Write", {"file_path": str(fx.vault / "01_Projects/SampleApp/60 - SAMPLE Before.md")}, "2026-10-16T01:01:00.000Z")
        a.tool("Write", {"file_path": str(fx.vault / "01_Projects/SampleTool/61 - SAMPLE Today.md")}, ts(1))
        fa = self.put_flat(a.sid, day="2026-10-16", story={"big_picture": "SAMPLE-A"}, checked_at="2026-10-16T02:00:00Z")
        fb = self.put_flat("5e551000-0000-0000-0000-00000000000b", day="2026-10-16", projects=["samplethird"],
                           story={"big_picture": "SAMPLE-B"})
        fc = self.put_flat("5e551000-0000-0000-0000-00000000000c", day="2026-10-15",        # its transcript is gone
                           notes={"01_Projects/SampleTool/15 - Briefing (rolling).md": "q"}, story={"big_picture": "SAMPLE-C"})
        fd = self.put_flat("5e551000-0000-0000-0000-00000000000d", story={"big_picture": "SAMPLE-D"}, projects=[])
        os.utime(fd, ((NOW - timedelta(days=2)).timestamp(),) * 2)                         # no day: its mtime's
        junk = fx.store_root / "stories" / "not-a-story-x.json"
        junk.write_text("{}")
        scan = fx.store_root / "stories" / ".scan.json"
        scan.write_text(json.dumps({"v": 1, "day": "2026-10-17", "files": {}}))
        fx.view("sampleapp")                                                                   # the first load
        d = fx.store_root / "stories"
        got = {p.relative_to(d).as_posix(): json.loads(p.read_text()) for p in d.glob("*/*.json")}
        self.assertEqual(sorted(got), ["2026-10-15/5e551000-0000-0000-0000-00000000000c.json",
                                       "2026-10-15/5e551000-0000-0000-0000-00000000000d.json",
                                       "2026-10-16/5e551000-0000-0000-0000-00000000000a.json",
                                       "2026-10-16/5e551000-0000-0000-0000-00000000000b.json"])
        by = {k.split("/")[1][-6:-5]: v for k, v in got.items()}
        self.assertEqual({k: v["projects"] for k, v in by.items()}, {"a": ["sampleapp"], "b": ["samplethird"], "c": ["sampletool"], "d": []})
        self.assertEqual({k: v["story"]["big_picture"] for k, v in by.items()},
                         {"a": "SAMPLE-A", "b": "SAMPLE-B", "c": "SAMPLE-C", "d": "SAMPLE-D"})
        self.assertEqual(by["d"]["day"], "2026-10-15")
        self.assertEqual(by["a"]["started"], "2026-10-16T01:00:00.000Z")
        for f in (fa, fb, fc, fd):
            self.assertFalse(f.exists())
        self.assertTrue(junk.exists())                                   # not a story: left to the sweep
        self.assertTrue(scan.exists())
        fx.view("sampleapp")                                               # nothing left to move
        self.assertEqual(sorted(p.relative_to(d).as_posix() for p in d.glob("*/*.json")), sorted(got))

    def test_stories_are_kept_fourteen_days_by_the_day(self):
        self.assertEqual(radio_store.STORY_KEEP_DAYS, 14)
        d = self.fx.store_root / "stories"
        for day in ("2026-10-03", "2026-10-04", "2026-10-09", "2026-10-17"):
            (d / day).mkdir(parents=True)
            (d / day / "5e551000-0000-0000-0000-000000000001.json").write_text("{}")
        os.utime(d / "2026-10-04", ((NOW - timedelta(days=40)).timestamp(),) * 2)   # by the day in the path, not the mtime
        (d / "2026-10-04" / "5e551000-0000-0000-0000-000000000001.json").touch()
        os.utime(d / "2026-10-04" / "5e551000-0000-0000-0000-000000000001.json", ((NOW - timedelta(days=40)).timestamp(),) * 2)
        stray_old, stray_new = d / "0ld0ld00-session.json", d / "fresh000-session.json"
        for f in (stray_old, stray_new):
            f.write_text("{}")
        os.utime(stray_old, ((NOW - timedelta(days=15)).timestamp(),) * 2)
        os.utime(stray_new, ((NOW - timedelta(days=8)).timestamp(),) * 2)
        story.sweep(d, NOW)
        self.assertEqual(sorted(x.name for x in d.iterdir() if x.is_dir()), ["2026-10-04", "2026-10-09", "2026-10-17"])
        self.assertEqual(sorted(x.name for x in d.glob("*.json")), [stray_new.name])
        self.assertTrue((d / "2026-10-09").is_dir())                     # an 8-day-old day of stories stays


class NoteFactsCase(Base):
    """Who made a note, whether it is still there, and that a session began before today: facts code can tell."""
    CARD = "01_Projects/SampleApp/40 - SAMPLE Card.md"

    def start(self):
        t = self.fx.session(self.fx.vault)
        t.prompt("SAMPLE: mark the card built", ts(1))
        return t

    def touch(self, t, rel, at, made=False):
        """The session's own Edit of a note, or the Write that made it, with what Claude Code keeps beside the result."""
        p = str(self.fx.vault / rel)
        tid = t.tool("Write" if made else "Edit", {"file_path": p}, at)
        t.add({"type": "user", "timestamp": at, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": "done"}]},
            "toolUseResult": dict({"filePath": p, "structuredPatch": []}, **({"type": "create"} if made else {}))})

    def told(self, t, rel=CARD):
        """(new or edited as the model is told, as the story keeps it) after a check."""
        t.say("SAMPLE-SAID", ts(4))
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        part = rec.prompts[0].split("<<<note ref " + rel)[1].split(">>>")[0]
        st = json.loads((self.fx.store_root / "stories" / "2026-10-17" / ("%s.json" % t.sid)).read_text())
        return "new today" in part, next(o for o in st["story"]["outputs"] if o["key"] == rel)["created"]

    def test_a_note_another_session_made_today_is_edited_not_new(self):
        t = self.start()
        self.fx.note(self.CARD, "SAMPLE-OTHER\n")
        self.fx.commit("2026-10-17T01:30:00Z")                             # another session's, after this one's day began
        self.touch(t, self.CARD, ts(3))
        self.assertEqual(self.told(t), (False, False))

    def test_one_another_session_made_and_did_not_commit_is_edited_too(self):
        t = self.start()
        self.fx.note(self.CARD, "SAMPLE-OTHER\n")
        self.touch(t, self.CARD, ts(3))                                    # its first touch is an edit: it was there
        self.assertEqual(self.told(t), (False, False))

    def test_a_note_its_own_write_made_is_new_and_stays_so_when_it_is_edited_later(self):
        t = self.start()
        self.fx.note(self.CARD, "SAMPLE\n")
        self.touch(t, self.CARD, ts(1, 1), made=True)
        self.fx.commit(ts(1, 2))
        self.touch(t, self.CARD, ts(1, 3))
        self.assertEqual(self.told(t), (True, True))
        self.fx.note(self.CARD, "SAMPLE\nSAMPLE-MORE\n")
        self.touch(t, self.CARD, ts(2))
        self.assertEqual(self.told(t), (True, True))

    def test_a_note_its_own_script_made_is_new_and_one_it_only_read_first_is_not(self):
        t = self.start()
        t.tool("Bash", {"command": "cat > '%s' <<E\nSAMPLE\nE" % self.CARD}, ts(1, 1))
        self.fx.note(self.CARD, "SAMPLE\n")
        self.fx.commit(ts(1, 2))
        self.touch(t, self.CARD, ts(1, 3))
        self.assertEqual(self.told(t), (True, True))
        moved = "01_Projects/SampleApp/39 - SAMPLE Moved.md"              # renamed and rewritten in one second by a script
        t.add({"type": "api-request-blob", "message": {"content": [{"type": "tool_use", "id": "x", "name": "Bash",
                                                                    "input": {"command": "cat '%s'" % moved}}]}})     # not a call
        t.tool("Bash", {"command": "git mv SAMPLE.md '%s'" % moved}, ts(2))
        self.fx.note(moved, "SAMPLE\n")
        self.touch(t, moved, ts(2))
        self.assertEqual(self.told(t, moved), (True, True))
        other = "01_Projects/SampleApp/41 - SAMPLE Other.md"
        self.fx.note(other, "SAMPLE-OTHER\n")
        self.fx.commit("2026-10-17T01:30:00Z")
        t.tool("Bash", {"command": "cat '%s'" % other}, ts(3))
        self.touch(t, other, ts(3, 1))
        self.assertEqual(self.told(t, other), (False, False))

    def test_a_note_that_is_gone_leaves_what_came_out_and_the_model_is_told(self):
        t = self.start()
        p = self.fx.note(self.CARD, "SAMPLE\n")
        self.touch(t, self.CARD, ts(1, 1), made=True)
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "output_lines": [{"ref": self.CARD, "text": "SAMPLE: the card"}]}))
        refs = lambda: [o["ref"] for o in self.fx.view("sampleapp")["sessions"][0]["story"]["outputs"]]
        self.assertEqual(refs(), [self.CARD])
        t.tool("Bash", {"command": "git rm -q '%s'" % self.CARD}, ts(2))
        p.unlink()
        t.say("SAMPLE: built, the card is removed.", ts(2, 1))
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        self.assertEqual(refs(), [])
        self.assertIn("no longer in the vault", rec.prompts[0])
        self.assertIn("  - " + self.CARD, rec.prompts[0])
        t.say("SAMPLE: more.", ts(2, 2))
        self.fx.refresh("sampleapp", rec)
        self.assertNotIn("no longer in the vault", rec.prompts[1])         # told once
        self.fx.note(self.CARD, "SAMPLE again\n")
        self.touch(t, self.CARD, ts(3), made=True)
        self.fx.refresh("sampleapp", rec)
        self.assertEqual(refs(), [self.CARD])                              # it is back

    def test_a_session_that_began_before_today_is_told_so_once(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE-NIGHT question one", "2026-10-15T14:10:00.000Z")  # 23:10 KST, two days before: with no kept story, too far back to be told
        t.say("SAMPLE answer one.", "2026-10-15T14:11:00.000Z")
        t.prompt("SAMPLE question two", ts(1))
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        self.assertIn("nothing yet (this is the session's first part today). The session began before today, on 2026-10-15 at "
                      "23:10 KST; that part is not shown and is not today's work.", rec.prompts[0])
        self.assertNotIn("SAMPLE-NIGHT", rec.prompts[0])
        t.say("SAMPLE answer two.", ts(1, 1))
        self.fx.refresh("sampleapp", rec)
        self.assertNotIn("before today", rec.prompts[1])

    def test_a_session_that_began_today_is_not(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE question", ts(1))
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        self.assertNotIn("before today", rec.prompts[0])


class BrokenCase(Base):
    """What a failed check, an answer of the wrong shape and a story file that cannot be read leave behind."""

    def path(self, t):
        return self.fx.store_root / "stories" / "2026-10-17" / ("%s.json" % t.sid)

    def test_an_answer_of_another_shape_leaves_the_part_to_be_told(self):
        # It read as an empty answer: the check moved past the new part, said "done", and no later check sent it again.
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE told"}))
        kept = self.path(t).read_bytes()
        t.prompt("SAMPLE-NEW-PART: and now the second gate", ts(3))

        def shaped(text):
            return lambda m, u, h, body, w: (200, {}, json.dumps({"content": [{"type": "text", "text": text}], "stop_reason": "end_turn"}).encode())
        for text in ('{"answer": "SAMPLE"}', '{"big_picture": {"text": "x"}, "now": "", "new_decisions": {}, "output_lines": [], "open": [], '
                     '"headline": "", "route": []}', "SAMPLE: not JSON"):
            r = self.fx.refresh("sampleapp", shaped(text))
            self.assertEqual((len(r["errors"]), r["sessions"]), (1, []), text)
            self.assertEqual(self.path(t).read_bytes(), kept, text)
        rec = Recording({"big_picture": "SAMPLE told on"})
        self.assertEqual(self.fx.refresh("sampleapp", rec)["errors"], [])
        self.assertIn("SAMPLE-NEW-PART", rec.prompts[0])

    def three(self):
        """Three of today's sessions with something new; answers what each request gets, and counts them."""
        ids = ["5e55100%d-aaaa-bbbb-cccc-000000000001" % n for n in (1, 2, 3)]
        for n, sid in enumerate(ids):
            self.fx.session(self.fx.repo, sid).prompt("SAMPLE-PART-%d" % n, ts(1 + n))
        asked = []

        def answers(status):
            def t(method, url, headers, body, timeout):
                asked.append(url)
                return status, {"retry-after": "0"}, b"{}"
            return t
        return answers, asked

    def test_a_refresh_stops_at_the_first_refused_key(self):
        # It asked once for every session with something new, and was refused every time.
        answers, asked = self.three()
        r = self.fx.refresh("sampleapp", answers(401))
        self.assertEqual((len(asked), r["errors"], r["sessions"]), (1, ["the key was refused (401): paste a new one on the Agent tab"], []))
        model_api.remove_key()
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual((len(r["errors"]), r["errors"][0].startswith("no key on file")), (1, True))
        model_api.save_key(KEY)
        rec = Recording({"big_picture": "SAMPLE told"})
        self.assertEqual((self.fx.refresh("sampleapp", rec)["errors"], len(rec.prompts)), ([], 3))       # and all three are still to tell

    def test_a_refresh_stops_at_the_cap_and_goes_on_past_a_busy_api(self):
        answers, asked = self.three()
        spend = self.fx.config / "anthropic-spend.json"
        spend.write_text(json.dumps({"months": {"2026-10": {"usd": 39.9999, "calls": 7}}}))
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual((len(r["errors"]), r["errors"][0].startswith("this month's cap is $40.00")), (1, True))
        spend.unlink()
        self.assertEqual(len(self.fx.refresh("sampleapp", answers(400))["errors"]), 3)                   # one session's fault: the others are asked
        self.assertEqual(len(asked), 3)

    def test_a_refused_key_met_on_yesterdays_part_stops_the_refresh_too(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE told"}))
        t.prompt("SAMPLE-EVENING", ts(13))
        os.utime(t.path, ((NOW + timedelta(hours=8)).timestamp(),) * 2)
        later = NOW + timedelta(days=1)
        self.fx.session(self.fx.repo, "5e551002-aaaa-bbbb-cccc-000000000001").add(
            {"type": "user", "timestamp": "2026-10-18T01:00:00.000Z", "origin": {"kind": "human"}, "promptSource": "typed",
             "message": {"role": "user", "content": "SAMPLE-TODAY"}}, mtime=later - timedelta(minutes=2))
        asked = []
        r = self.fx.refresh("sampleapp", lambda *a: (asked.append(a[1]), (401, {}, b"{}"))[1], now=later)
        self.assertEqual((len(asked), r["errors"], r["sessions"]), (1, ["the key was refused (401): paste a new one on the Agent tab"], []))

    def test_a_story_that_cannot_be_read_says_so_and_is_kept_when_it_is_told_again(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE told"}))
        p = self.path(t)
        half = p.read_bytes()[:200]
        p.write_bytes(half)
        [s] = self.fx.view("sampleapp")["sessions"]
        self.assertEqual((s["story"], s["unreadable"]), (None, True))

        def down(*a):
            raise model_api.ModelError("SAMPLE: no network")
        self.assertEqual(len(self.fx.refresh("sampleapp", down)["errors"]), 1)
        self.assertEqual((p.read_bytes(), [f.name for f in p.parent.iterdir() if f.is_file()]), (half, [p.name]))    # a failed check moves nothing
        self.assertEqual(self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE told again"}))["errors"], [])
        [s] = self.fx.view("sampleapp")["sessions"]
        self.assertEqual((s["story"]["big_picture"], "unreadable" in s), ("SAMPLE told again", False))
        aside = p.with_name(p.name + ".unreadable")
        self.assertEqual(aside.read_bytes(), half)
        p.write_bytes(half[:50])                                     # a second one does not take the first one's place
        self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE told a third time"}))
        self.assertEqual((aside.read_bytes(), p.with_name(p.name + ".unreadable-2").read_bytes()), (half, half[:50]))
        self.assertEqual(self.fx.refresh("sampleapp", never)["errors"], [])      # nothing new, no call, and it is a story again

    def test_an_earlier_day_names_the_file_it_could_not_read(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE told"}))
        later = NOW + timedelta(days=1)
        self.assertNotIn("unreadable", self.fx.view("sampleapp", now=later, day="2026-10-17"))
        self.path(t).write_text("{ half")
        v = self.fx.view("sampleapp", now=later, day="2026-10-17")
        self.assertEqual((v["sessions"], v["unreadable"]), ([], [str(self.path(t))]))


class TellCase(Base):
    """The Tell job's two numbers, `quorum story` with no project: per project the days with a story among the
    days the store keeps and the last one, and the month's spend against the cap. $0, nothing written."""
    A, B, C = ["5e551000-aaaa-bbbb-cccc-00000000000%d" % n for n in (1, 2, 3)]

    def put(self, day, sid, projects=None, told=True):
        st = story.new_state(day, 0)
        if told:
            st["story"]["big_picture"] = "SAMPLE story of %s" % day
        if projects is not None:
            st["projects"] = projects
        p = story.state_path(self.fx.store_root / "stories", sid, day)
        story.save_state(p, st)
        return p

    def spent(self, usd, calls):
        (self.fx.config / "anthropic-spend.json").write_text(json.dumps({"months": {model_api.month_of(NOW): {"usd": usd, "calls": calls}}}))

    def view(self, now=NOW, **override):
        pr = {k: dict(v, active=True) for k, v in self.fx.projects().items()}
        for k, v in override.items():
            pr[k].update(v)
        return story.tell_view(pr, store_root=self.fx.store_root, now=now)

    def test_days_with_a_story_per_project_and_the_last_one(self):
        self.put("2026-10-17", self.A, ["sampleapp"])
        self.put("2026-10-14", self.A, ["sampleapp", "sampletool"])    # one session, two projects: a day for each
        self.put("2026-10-14", self.B, ["sampleapp"])                  # a second session that day: still one day
        self.put("2026-10-12", self.A, ["sampleapp"], told=False)      # a file with nothing told is no story
        self.put("2026-10-04", self.C, ["sampletool"])                 # the oldest day kept
        self.put("2026-10-03", self.C, ["sampletool"])                 # past the days kept: not counted
        v = self.view()
        self.assertEqual((v["today"], v["window"], v["keep_days"]), ("2026-10-17", ["2026-10-04", "2026-10-17"], 14))
        self.assertEqual([(p["id"], p["name"], p["days"], p["last"]) for p in v["projects"]],
                         [("sampleapp", "SampleApp", 2, "2026-10-17"), ("sampletool", "SampleTool", 2, "2026-10-14"),
                          ("samplethird", "SampleThird", 0, None)])
        self.assertEqual(v["any"], {"days": 3, "last": "2026-10-17", "ago": 0})

    def test_a_stop_shows_as_days_since_the_last_story(self):
        self.put("2026-10-12", self.A, ["sampleapp"])
        self.assertEqual(self.view()["any"], {"days": 1, "last": "2026-10-12", "ago": 5})
        self.assertEqual(self.view(now=NOW + timedelta(days=20))["any"], {"days": 0, "last": None, "ago": None})

    def test_a_story_kept_without_its_projects_counts_for_any_project_only(self):
        self.put("2026-10-16", self.A, None)
        v = self.view()
        self.assertEqual(v["any"]["days"], 1)
        self.assertEqual([p["days"] for p in v["projects"]], [0, 0, 0])

    def test_an_inactive_project_is_not_listed_and_its_story_is_still_a_story(self):
        self.put("2026-10-16", self.A, ["samplethird"])
        v = self.view(samplethird={"active": False})
        self.assertEqual([p["id"] for p in v["projects"]], ["sampleapp", "sampletool"])
        self.assertEqual(v["any"]["days"], 1)

    def test_the_months_spend_against_the_cap(self):
        self.assertEqual(self.view()["spend"], {"month": "2026-10", "usd": 0.0, "calls": 0, "cap_usd": model_api.MONTHLY_CAP_USD})
        self.spent(1.25, 7)
        self.assertEqual(self.view()["spend"], {"month": "2026-10", "usd": 1.25, "calls": 7, "cap_usd": model_api.MONTHLY_CAP_USD})

    def cli(self, *args):
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        return subprocess.run([sys.executable, str(HERE / "story.py")] + list(args), env=env, capture_output=True, text=True)

    def test_a_ledger_that_cannot_be_read_is_said_and_never_reads_as_nothing_spent(self):
        f = self.fx.config / "anthropic-spend.json"
        for text, month in (('{"months": {"2026-10": {"usd": 39.5, "ca', "at least $39.50 of $40.00"), ('{"mon', "not known, of $40.00")):
            f.write_text(text)
            p = self.cli()
            self.assertEqual(p.returncode, 0, p.stderr)
            first = p.stdout.splitlines()[0]
            self.assertTrue(first.startswith("! this month's spend cannot be read"), first)
            self.assertIn("have a Claude Code session repair %s" % f, first)
            self.assertIn("This month (2026-10): %s\n" % month, p.stdout)
        self.fx.a_day()
        p = self.cli("refresh", "sampleapp")                         # and nothing is sent on it
        self.assertEqual(p.returncode, 1)
        self.assertIn("nothing was sent: have a Claude Code session repair", p.stderr)
        self.assertEqual(f.read_text(), '{"mon')

    def test_what_stops_every_call_is_the_first_line_above_the_numbers(self):
        """A key refused on 12-13 was found on 12-24: this readout is read at every close, and it said nothing."""
        self.put("2026-10-17", self.A, ["sampleapp"])
        self.assertTrue(self.cli().stdout.startswith("Stories kept"))
        with self.assertRaises(model_api.ModelError):
            model_api.call("s", "u", transport=lambda *a: (401, {}, b"{}"), now=NOW - timedelta(hours=3))
        out = self.cli().stdout.splitlines()
        self.assertEqual(out[0], "! Anthropic refused the key on file, since 2026-10-17 11:00 KST: nothing new can be told; paste a new one on "
                                 "Agent (Radio Studio)")
        self.assertTrue(out[1].startswith("Stories kept"))
        self.assertNotIn(KEY, "".join(out))
        model_api.remove_key()
        self.assertEqual(self.cli().stdout.splitlines()[0], "! no key on file: nothing new can be told; paste one on Agent (Radio Studio)")
        model_api.save_key(KEY)
        self.spent(39.9999, 7)
        with self.assertRaises(model_api.CapReached):
            model_api.call("s", "u", transport=never, now=NOW)
        self.assertEqual(self.cli().stdout.splitlines()[0], "! this month's $40.00 cap is reached: nothing new can be told until 1 November (KST)")

    def test_nothing_is_written_and_a_day_past_the_days_kept_is_left_alone(self):
        old = self.put("2026-10-01", self.A, ["sampleapp"])
        self.put("2026-10-16", self.B, ["sampleapp"])
        self.spent(1.25, 7)
        listing = lambda: sorted((str(p), p.stat().st_mtime_ns) for d in (self.fx.store_root, self.fx.config) for p in d.rglob("*"))
        before = listing()
        self.view()
        self.assertEqual(listing(), before)
        self.assertTrue(old.exists())              # the sweep belongs to a project's read, never to this one

    def test_the_cli_with_no_project_prints_the_numbers(self):
        self.put("2026-10-17", self.A, ["sampleapp"])
        self.put("2026-10-12", self.B, ["sampletool"])
        self.spent(1.25, 7)
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        p = subprocess.run([sys.executable, str(HERE / "story.py")], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Stories kept, last 14 days (2026-10-04 → 2026-10-17, KST)", p.stdout)
        self.assertRegex(p.stdout, r"(?m)^  sampleapp +1 day +last 2026-10-17$")
        self.assertRegex(p.stdout, r"(?m)^  sampletool +1 day +last 2026-10-12$")
        self.assertRegex(p.stdout, r"(?m)^  samplethird +0 days +last —$")
        self.assertRegex(p.stdout, r"(?m)^  any project +2 of 14 days · last story 2026-10-17 \(today\)$")
        self.assertIn("This month (2026-10): $1.25 of $%.2f in 7 calls" % model_api.MONTHLY_CAP_USD, p.stdout)
        self.assertNotIn(KEY, p.stdout + p.stderr)
        # five days on with nothing told since: the stop is on the line
        env["QUORUM_RADIO_NOW"] = (NOW + timedelta(days=5)).isoformat()
        p = subprocess.run([sys.executable, str(HERE / "story.py")], env=env, capture_output=True, text=True)
        self.assertRegex(p.stdout, r"(?m)^  any project +2 of 14 days · last story 2026-10-17 \(5 days ago\)$")
        # the help names both forms and exits 0; an unknown project is still an error
        h = subprocess.run([sys.executable, str(HERE / "story.py"), "--help"], env=env, capture_output=True, text=True)
        self.assertEqual(h.returncode, 0)
        self.assertIn("quorum story <project>", h.stderr)
        self.assertIn("With no project", h.stderr)
        x = subprocess.run([sys.executable, str(HERE / "story.py"), "nosuchproject"], env=env, capture_output=True, text=True)
        self.assertEqual(x.returncode, 2)


class OwnLinesCase(Base):
    """A note's added lines are the ones the session's own Writes and Edits put there, not everything that changed in the file."""
    NOTE = "01_Projects/SampleApp/13 - Briefing (rolling).md"              # committed the day before with OLD-LINE-ONE, OLD-LINE-TWO

    def begin(self):
        t = self.fx.session(self.fx.vault)
        t.prompt("SAMPLE: note the result", ts(1))
        return t

    def text(self, rel=NOTE):
        return (self.fx.vault / rel).read_text()

    def patched(self, t, rel, at, *hunks, made=False, via=None):
        """The session's Edit (or the Write that made the note): on disk, and in the patch beside its result."""
        p, text = self.fx.vault / rel, "" if made else self.text(rel)
        for lines in hunks:
            minus, plus = ("\n".join(x[1:] for x in lines if x[0] in signs) + "\n" for signs in (" -", " +"))
            text = plus if made else text.replace(minus, plus)
        self.fx.note(rel, text)
        beside = dict({"filePath": str(p), "structuredPatch": [] if made else [{"lines": h} for h in hunks]},
                      **({"type": "create", "content": text} if made else {}))
        name, inp = "Write" if made else "Edit", {"file_path": str(p)}
        if via:
            return t.inner(via, name, inp, "done", at, **beside)
        tid = t.tool(name, inp, at)
        t.add({"type": "user", "timestamp": at, "toolUseResult": beside, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": tid, "content": "done"}]}})

    def sent(self, rel=NOTE):
        """The note's part of the next check's text."""
        rec = Recording({"big_picture": "bp"})
        self.fx.refresh("sampleapp", rec)
        return rec.prompts[0].split("<<<note ref " + rel)[1].split("\n>>>")[0]

    def added(self, rel=NOTE):
        return self.sent(rel).split("\nadded:\n")[1].split("\n")

    def test_another_session_s_lines_are_not_sent(self):
        t = self.begin()
        self.fx.note(self.NOTE, self.text() + "SAMPLE-OTHER-ONE\n")
        self.patched(t, self.NOTE, ts(1, 1), [" OLD-LINE-TWO", "+SAMPLE-OWN-ONE"])
        self.assertEqual(self.added(), ["SAMPLE-OWN-ONE"])
        self.fx.note(self.NOTE, self.text() + "SAMPLE-OTHER-TWO\n")
        self.patched(t, self.NOTE, ts(2), [" SAMPLE-OWN-ONE", "+SAMPLE-OWN-TWO"], via=t.repl("SAMPLE", ts(2)))     # from a script too
        self.assertEqual(self.added(), ["SAMPLE-OWN-TWO"])

    def test_a_line_it_changed_is_marked_and_nothing_says_what_it_was(self):
        t = self.begin()
        self.fx.note(self.NOTE, self.text() + "SAMPLE link to 40\n" + "SAMPLE-LONG " * 40 + "\n")
        self.patched(t, self.NOTE, ts(1, 1), ["-SAMPLE link to 40", "\\ No newline at end of file", "+SAMPLE link to 41"],
                     ["-" + "SAMPLE-LONG " * 40, "+" + "SAMPLE-LONG " * 40 + "end"], [" OLD-LINE-ONE", "+SAMPLE-NEW"])
        got = self.sent()
        self.assertNotIn("SAMPLE link to 40", got)                         # the old text was not added: it is not sent
        a, b, c = got.split("\nadded:\n")[1].split("\n")
        self.assertEqual(a, "(a changed line) SAMPLE link to 41")
        self.assertTrue(b.startswith("(a changed line) SAMPLE-LONG"))
        self.assertEqual(c, "SAMPLE-NEW")

    def test_only_what_is_still_in_the_note_is_sent_and_once(self):
        t = self.begin()
        self.patched(t, self.NOTE, ts(1, 1), [" OLD-LINE-TWO", "+SAMPLE-DRAFT", "+SAMPLE-KEPT"])
        self.patched(t, self.NOTE, ts(1, 2), ["-SAMPLE-DRAFT", "+SAMPLE-FINAL"])
        self.patched(t, self.NOTE, ts(1, 3), ["-SAMPLE-KEPT"])
        self.patched(t, self.NOTE, ts(1, 4), [" SAMPLE-FINAL", "+SAMPLE-KEPT", "+", "+---"])
        self.assertEqual(self.added(), ["(a changed line) SAMPLE-FINAL", "SAMPLE-KEPT"])

    def test_over_the_cap_the_last_written_lines_are_kept(self):
        t = self.begin()
        row = lambda n: "SAMPLE-ROW-%d " % n + "x" * 990
        self.patched(t, self.NOTE, ts(1, 1), [" OLD-LINE-ONE"] + ["+" + row(n) for n in range(5)])
        self.patched(t, self.NOTE, ts(1, 2), [" OLD-LINE-TWO"] + ["+" + row(n) for n in range(5, 9)])
        got = self.sent()
        self.assertEqual([n for n in range(9) if "SAMPLE-ROW-%d " % n in got], [0, 5, 6, 7, 8])
        self.assertIn("(+4 more added lines not shown)", got)

    def test_a_note_it_made_is_all_its_own(self):
        t = self.begin()
        new = "01_Projects/SampleApp/44 - SAMPLE New.md"
        self.patched(t, new, ts(1, 1), ["+---", "+summary: \"SAMPLE new\"", "+---", "+SAMPLE-FIRST"], made=True)
        self.patched(t, new, ts(1, 2), [" SAMPLE-FIRST", "+SAMPLE-SECOND"])
        self.fx.note(new, self.text(new) + "SAMPLE-OTHER\n")
        self.assertEqual(self.added(new), ["summary: \"SAMPLE new\"", "SAMPLE-FIRST", "SAMPLE-SECOND"])

    def test_a_subagent_s_lines_are_the_session_s_own(self):
        t = self.begin()
        sub = Transcript(t.path.with_suffix("") / "subagents" / "agent-1.jsonl", self.fx.vault)
        self.patched(sub, self.NOTE, ts(1, 1), [" OLD-LINE-TWO", "+SAMPLE-SUB"])
        self.fx.note(self.NOTE, self.text() + "SAMPLE-OTHER\n")
        self.assertEqual(self.added(), ["SAMPLE-SUB"])

    def test_a_note_changed_some_other_way_is_diffed_as_before_and_the_model_is_told(self):
        t = self.begin()
        self.fx.note(self.NOTE, self.text() + "SAMPLE-SCRIPT-OR-OTHER\n")
        t.tool("Bash", {"command": "python3 SAMPLE.py && git add '%s'" % self.NOTE}, ts(1, 1))
        got = self.sent()
        self.assertIn("SAMPLE-SCRIPT-OR-OTHER", got)
        self.assertIn("\nadded (not read from an edit of the session's own, so some of these lines may be another session's):\n", got)


def ts15(h, m=0):
    return "2026-10-15T%02d:%02d:00.000Z" % (h, m)


class GlanceCase(Base):
    """The one-screen day (#149) and earlier days (#151), both $0: the overview's counts for the tiles, and an
    earlier kept day read from the store alone. Neither sweeps, neither needs a transcript for a day gone by."""
    A, B, C = ["5e551000-aaaa-bbbb-cccc-00000000000%d" % n for n in (1, 2, 3)]

    def put(self, day, sid, projects=None, told=True, **over):
        st = story.new_state(day, 0)
        if told:
            st["story"]["big_picture"] = "SAMPLE story of %s" % day
        if projects is not None:
            st["projects"] = projects
        st.update(over)
        p = story.state_path(self.fx.store_root / "stories", sid, day)
        story.save_state(p, st)
        return p

    def pr(self, **override):
        pr = {k: dict(v, active=True) for k, v in self.fx.projects().items()}
        for k, v in override.items():
            pr[k].update(v)
        return pr

    def overview(self, now=NOW, **override):
        return story.overview(self.pr(**override), self.fx.vault, store_root=self.fx.store_root, now=now,
                              roots=self.fx.roots, home=str(self.fx.home))

    def stories(self):
        return sorted((str(p), p.read_bytes()) for p in (self.fx.store_root / "stories").rglob("*.json")
                      if p.name != ".scan.json")

    def test_the_overview_counts_stories_per_project_per_day(self):
        self.put("2026-10-17", self.A, ["sampleapp"])
        self.put("2026-10-14", self.A, ["sampleapp", "sampletool"])    # one session, two projects: one for each
        self.put("2026-10-14", self.B, ["sampleapp"])                  # a second story that day: two
        self.put("2026-10-12", self.A, ["sampleapp"], told=False)      # nothing told is no story
        self.put("2026-10-04", self.C, ["sampletool"])                 # the oldest day kept
        self.put("2026-10-03", self.C, ["sampletool"])                 # past the days kept: not counted
        self.put("2026-10-16", self.B, None)                           # kept without its projects: no tile's
        v = self.overview()
        self.assertEqual(set(v), {"today", "now", "days", "projects"})
        self.assertEqual(v["now"], "2026-10-17T05:00:00Z")            # the store's clock: where the lanes end
        self.assertEqual((v["today"], len(v["days"]), v["days"][0], v["days"][-1]), ("2026-10-17", 14, "2026-10-04", "2026-10-17"))
        by = {p["id"]: p for p in v["projects"]}
        self.assertEqual(list(by), ["sampleapp", "sampletool", "samplethird"])
        self.assertEqual(set(by["sampleapp"]), {"id", "name", "cells", "today"})
        at = lambda pid, day: by[pid]["cells"][v["days"].index(day)]
        self.assertEqual((at("sampleapp", "2026-10-17"), at("sampleapp", "2026-10-14"), at("sampleapp", "2026-10-12")), (1, 2, 0))
        self.assertEqual((at("sampletool", "2026-10-14"), at("sampletool", "2026-10-04")), (1, 1))
        self.assertEqual((sum(by["sampleapp"]["cells"]), sum(by["sampletool"]["cells"]), sum(by["samplethird"]["cells"])), (3, 2, 0))
        self.assertEqual(by["sampleapp"]["name"], "SampleApp")

    def test_the_overview_counts_todays_sessions_and_the_live_ones(self):
        self.fx.a_day()                                                # a vault session on SampleApp, written 2 minutes ago
        quiet = self.fx.session(self.fx.repo, sid=self.B)
        quiet.add({"type": "user", "timestamp": ts(0, 30), "origin": {"kind": "human"}, "promptSource": "typed",
                   "message": {"role": "user", "content": "an earlier question"}}, mtime=NOW - timedelta(minutes=45))
        by = {p["id"]: p["today"] for p in self.overview()["projects"]}
        self.assertEqual(by["sampleapp"], {"sessions": 2, "live": 1})
        self.assertEqual(by["sampletool"], {"sessions": 0, "live": 0})

    def test_the_overview_lists_only_active_projects_and_sweeps_nothing(self):
        old = self.put("2026-10-01", self.A, ["sampleapp"])
        self.put("2026-10-16", self.B, ["samplethird"])
        before = self.stories()
        v = self.overview(samplethird={"active": False})
        self.assertEqual([p["id"] for p in v["projects"]], ["sampleapp", "sampletool"])
        self.assertEqual(self.stories(), before)
        self.assertTrue(old.exists())              # the sweep belongs to a project's read of today

    def a_story(self):
        return {"big_picture": "SAMPLE: the gate moved first.", "now": "",
                "decisions": [{"text": "SAMPLE his ruling", "by": "you", "quote": "SAMPLE his words", "at": ts15(2), "check": 1},
                              {"text": "SAMPLE its own call", "by": "claude", "quote": None, "at": ts15(3), "check": 1}],
                "outputs": [{"kind": "commit", "text": "SAMPLE subject", "ref": "abc1234", "key": "commit:abc1234", "at": ts15(4),
                             "check": 1, "auto": False}],
                "open": ["SAMPLE still open"]}

    def test_an_earlier_day_is_read_from_the_store_alone(self):
        self.put("2026-10-15", self.A, ["sampleapp"], story=self.a_story(), started=ts15(1), last=ts15(5), offset=4096,
                 checks=[{"at": "2026-10-15T05:00:00Z", "run": 1, "cost_usd": 0.1, "added": {"decisions": 2, "outputs": 1}}],
                 checked_at="2026-10-15T05:00:00Z", last_check_usd=0.1)
        self.put("2026-10-15", self.B, ["sampletool"], story=self.a_story(), started=ts15(1), last=ts15(6))
        self.put("2026-10-15", self.C, ["sampleapp"], told=False)      # a file with nothing told is not a row
        self.assertFalse(self.fx.projects_dir.exists())                # no transcript at all: none is needed
        before = self.stories()
        v = self.fx.view("sampleapp", day="2026-10-15")
        self.assertEqual((v["project"], v["name"], v["day"]), ("sampleapp", "SampleApp", "2026-10-15"))
        [s] = v["sessions"]
        self.assertEqual(set(s), {"id", "short", "started", "last", "live", "first_prompt", "cwd", "checked_at",
                                  "last_check_usd", "pending", "story"})
        self.assertEqual((s["id"], s["live"], s["pending"], s["first_prompt"], s["cwd"]), (self.A, False, 0, None, None))
        self.assertEqual((s["started"], s["last"], s["checked_at"], s["last_check_usd"]),
                         (ts15(1), ts15(5), "2026-10-15T05:00:00Z", 0.1))
        self.assertEqual(s["story"]["big_picture"], "SAMPLE: the gate moved first.")
        self.assertEqual([(d["by"], d["quote"], d["at"]) for d in s["story"]["decisions"]],
                         [("you", "SAMPLE his words", ts15(2)), ("claude", None, ts15(3))])
        self.assertEqual([(o["kind"], o["ref"]) for o in s["story"]["outputs"]], [("commit", "abc1234")])
        self.assertEqual(s["story"]["open"], ["SAMPLE still open"])
        self.assertEqual(self.stories(), before)                       # read only: nothing written, nothing swept

    def test_an_earlier_day_lists_the_newest_activity_first(self):
        self.put("2026-10-15", self.A, ["sampleapp"], story=self.a_story(), started=ts15(1), last=ts15(3))
        self.put("2026-10-15", self.B, ["sampleapp"], story=self.a_story(), started=ts15(2), last=ts15(9))
        self.assertEqual([s["id"] for s in self.fx.view("sampleapp", day="2026-10-15")["sessions"]], [self.B, self.A])

    def test_a_day_that_is_not_one_of_the_days_kept_is_refused(self):
        self.put("2026-10-03", self.A, ["sampleapp"])
        for day in ("2026-10-03", "2026-10-18", "yesterday", "2026-13-40", "", 20261015):
            with self.assertRaises(ValueError, msg=repr(day)):
                self.fx.view("sampleapp", day=day)

    def test_today_named_as_the_day_is_todays_read(self):
        self.fx.a_day()
        self.assertEqual(self.fx.view("sampleapp", day="2026-10-17"), self.fx.view("sampleapp"))


class QuoteTimeCase(Base):
    """A quoted decision sits at the prompt its words came from: his "yes" is in many a prompt that says more."""

    def times(self, prompts, *quotes):
        """(hour:minute, quote) of each decision that quotes him, for prompts typed a minute apart from 10:00 KST."""
        t = self.fx.session(self.fx.repo)
        for m, p in enumerate(prompts):
            t.prompt(p, ts(1, m))
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "new_decisions": [
            {"text": "SAMPLE %d" % n, "by": "you" if q else "claude", "quote": q or ""} for n, q in enumerate(quotes)]}))
        got = self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]
        return [(d["at"][14:16], d["quote"]) for d in got if d["by"] == "you"]

    def test_the_prompt_that_is_the_quote_comes_before_one_that_holds_it(self):
        self.assertEqual(self.times(["yes but later", "Yes", "ok yes, and the door", "SAMPLE"], "yes"), [("01", "yes")])

    def test_among_several_the_latest_when_nothing_says_where_it_was(self):
        self.assertEqual(self.times(["yes", "SAMPLE", "yes", "SAMPLE"], "yes"), [("02", "yes")])
        self.assertEqual(story.quote_prompts(["the red door"], ["paint the red door", "x", "the red door again", "y"]), [2])

    def test_the_decisions_round_it_say_where_it_was(self):
        """Decisions come in the order they were taken: one whose words are in a single prompt places its neighbours."""
        ps = ["yes", "build the gate", "yes to the gate", "paint it blue", "yes", "ship it now"]
        self.assertEqual(self.times(ps, "build the gate", "yes", "paint it blue", None, "yes", "ship it now"),
                         [("01", "build the gate"), ("02", "yes"), ("03", "paint it blue"), ("04", "yes"), ("05", "ship it now")])

    def test_words_he_repeats_in_the_next_decision_s_prompt_stay_where_he_first_said_them(self):
        ps = ["the sizes come from one file", "as I said, the sizes come from one file; now move the box"]
        self.assertEqual(story.quote_prompts(["the sizes come from one file", "now move the box"], ps), [0, 1])

    def test_two_decisions_of_one_prompt_share_it(self):
        ps = ["yes", "build the gate", "yes, and paint it blue"]
        self.assertEqual(story.quote_prompts(["build the gate", "yes", "paint it blue"], ps), [1, 2, 2])

    def test_a_short_quote_is_whole_words(self):
        self.assertEqual(self.times(["what we said yesterday", "the gateway"], "yes", "gate"), [("01", None), ("01", None)])
        self.assertEqual(story.quote_prompts(["yes", "yes"], ["yesterday", "well, yes. go"]), [1, 1])
        self.assertEqual(story.quote_prompts(["build the big gat"], ["build the big gate"]), [0])     # a longer one may be cut short

    def test_words_no_prompt_holds_have_no_place(self):
        self.assertEqual(story.quote_prompts(["paint it red", "", "yes"], ["paint it blue", "yes"]), [None, None, 1])
        self.assertEqual(story.quote_prompts(["yes"], []), [None])
        self.assertEqual(story.quote_prompts(["late", "go", "early"], ["go", "early", "late", "go"]), [2, 0, 1])     # listed out of order


class NamedMinuteCase(Base):
    """A decision carries the time it was taken: the reply names the minute of the line it was taken on, and code takes it only when a record
    of the part it read has that minute."""

    def told(self, *decisions, raw=False):
        """[(who, KST time, quote)] of the decisions of one check over a morning: his yes at 10:02, one more at 10:40, and a last record at 14:00."""
        t = self.fx.session(self.fx.repo)
        for at, who, text in ((ts(1), "you", "SAMPLE: build the gate"), (ts(1, 1), "claude", "SAMPLE: the gate or the door first?"), (ts(1, 2), "you", "yes"),
                              (ts(1, 5, 10), "claude", "SAMPLE: the gate goes first."), (ts(1, 5, 50), "claude", "SAMPLE: and it is blue."),
                              (ts(1, 30), "claude", "SAMPLE: shall I paint the door?"), (ts(1, 40), "you", "yes"), (ts(4, 59), "claude", "SAMPLE: all of it is done.")):
            t.prompt(text, at) if who == "you" else t.say(text, at)
        reply = {"big_picture": "bp", "new_decisions": [dict({"text": "SAMPLE %d" % n, "by": "claude", "quote": ""}, **d) for n, d in enumerate(decisions)]}
        plain = Recording(reply)

        def without(*a):
            """The reply as it came, a decision with no time in it at all."""
            code, head, body = plain(*a)
            b = json.loads(body)
            js = json.loads(b["content"][0]["text"])
            for d in js.get("new_decisions") or []:
                del d["at"]
            return code, head, json.dumps(dict(b, content=[{"type": "text", "text": json.dumps(js)}])).encode()
        r = self.fx.refresh("sampleapp", without if raw else plain)
        self.assertEqual(r["errors"], [])
        return [(d["by"], d["at"][11:19], d["quote"]) for d in self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]]

    def test_claude_s_decision_has_the_time_of_the_line_it_names(self):
        self.assertEqual(self.told({"at": "10:05"}, {"at": "10:30"}, {"at": "[10:01]"}), [("claude", "01:05:10", None), ("claude", "01:30:00", None), ("claude", "01:01:00", None)])

    def test_a_bare_yes_said_twice_is_the_one_at_or_before_the_minute_named(self):
        yes = {"by": "you", "quote": "yes"}
        self.assertEqual(self.told(dict(yes, at="10:05"), dict(yes, at="10:02"), dict(yes, at="10:40"), dict(yes, at="13:59"), dict(yes, at="10:01")),
                         [("you", at, "yes") for at in ("01:02:00", "01:02:00", "01:40:00", "01:40:00", "01:02:00")])      # none before the last one's (Claude's question): the first after it

    def test_his_words_in_one_prompt_keep_its_time_and_words_in_none_take_the_minute_named(self):
        self.assertEqual(self.told({"by": "you", "quote": "build the gate", "at": "10:30"}, {"by": "you", "quote": "paint it green", "at": "10:05"}, {"by": "you", "quote": "", "at": "10:40"}),
                         [("you", "01:00:00", "build the gate"), ("you", "01:05:10", None), ("you", "01:40:00", None)])

    def test_no_minute_or_one_no_record_has_reads_as_before(self):
        asked = [{"at": at} for at in ("", "11:11", "25:99", "SAMPLE", "9:05", None, 1005)]
        self.assertEqual(self.told(*asked + [{"by": "you", "quote": "yes", "at": "11:11"}, {"by": "you", "quote": "paint it green", "at": ""}]),
                         [("claude", "04:59:00", None)] * len(asked) + [("you", "01:40:00", "yes"), ("you", "04:59:00", None)])

    def test_a_reply_without_the_time_is_told_as_before(self):
        self.assertEqual(self.told({}, {"by": "you", "quote": "yes"}, raw=True), [("claude", "04:59:00", None), ("you", "01:40:00", "yes")])

    def test_the_minute_is_one_of_the_part_the_reply_answers(self):
        """A long part is told in chunks: a reply to the first that names a minute of the second has named none of its own."""
        t = self.fx.session(self.fx.repo)
        for m in (0, 10, 20, 30):
            t.prompt("SAMPLE " + "w" * 900, ts(1, m))
        old, story.CHUNK_CHARS = story.CHUNK_CHARS, 2000
        try:
            rec = Recording({"new_decisions": [{"text": "SAMPLE one", "by": "claude", "quote": "", "at": "10:30"}]},
                            {"new_decisions": [{"text": "SAMPLE two", "by": "claude", "quote": "", "at": "10:20"}]})
            self.fx.refresh("sampleapp", rec)
        finally:
            story.CHUNK_CHARS = old
        self.assertEqual([d["at"] for d in self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]], [ts(1, 10), ts(1, 20)])

    def test_the_request_asks_for_it(self):
        item = story.SCHEMA["properties"]["new_decisions"]["items"]
        self.assertEqual((item["properties"].get("at"), item["required"]), ({"type": "string"}, ["text", "by", "quote", "at"]))
        [bullet] = [x for x in story.SYSTEM.split("\n") if x.startswith("- new_decisions:")]
        self.assertIn('in "at", the time in the square brackets of the line where it was taken, "" when none shows it', bullet)
        os.environ["QUORUM_MODEL_FAKE"] = "1"                              # the fake model fills it like any other field, and names no minute
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE: go", ts(1))
        self.assertEqual(self.fx.refresh("sampleapp", None)["errors"], [])
        self.assertEqual([d["at"] for d in self.fx.view("sampleapp")["sessions"][0]["story"]["decisions"]], [ts(1)])


class RouteCase(Base):
    """The headline and the route (#150): the story check also says what a session is about in at most 8 words and
    which stages it went through in at most 6 stops of at most 3 words, so a row reads without its paragraph."""

    def view(self):
        return self.fx.view("sampleapp")["sessions"][0]["story"]

    def test_the_schema_and_the_rules_ask_for_both(self):
        self.assertIn("headline", story.SCHEMA["required"])
        self.assertIn("route", story.SCHEMA["required"])
        stop = story.SCHEMA["properties"]["route"]["items"]
        self.assertEqual(stop["properties"]["state"]["enum"], ["done", "now", "todo", "stuck"])
        self.assertEqual(stop["required"], ["label", "state"])
        self.assertIn("- headline:", story.SYSTEM)
        self.assertIn("- route:", story.SYSTEM)

    def test_a_reply_stores_the_headline_and_the_route_cut_to_their_limits(self):
        self.fx.a_day()
        route = [{"label": "SAMPLE stage number %d reached" % n, "state": "done"} for n in range(1, 8)]
        route += [{"label": "Gate walk", "state": "now"}, {"label": "Nowhere", "state": "flying"}, {"label": "  ", "state": "done"},
                  "not a stop"]
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "route": route,
                                               "headline": "The SAMPLE gate moves before the screen and then some more."}))
        st = self.view()
        self.assertEqual(st["headline"], "The SAMPLE gate moves before the screen")   # 8 words at most, cut before its "and"
        self.assertEqual(len(st["route"]), 6)                                                # the last six
        self.assertEqual(st["route"][-1], {"label": "Gate walk", "state": "now"})
        self.assertEqual(st["route"][0], {"label": "SAMPLE stage number", "state": "done"})  # 3 words a stop
        self.assertTrue(all(set(x) == {"label", "state"} and x["state"] in story.ROUTE_STATES for x in st["route"]))

    def test_a_line_cut_short_does_not_end_on_a_joining_word(self):
        self.assertEqual(story._words("SAMPLE parser and the tests", 3), "SAMPLE parser")
        self.assertEqual(story._words("SAMPLE notes, and then the close", 3), "SAMPLE notes")
        self.assertEqual(story._words("Gate and walk", 3), "Gate and walk")              # not cut: kept as written
        self.assertEqual(story._words("Docs and", 3), "Docs and")
        self.assertEqual(story._words("To the", 1), "To")                                # never cut to nothing
        self.assertEqual(story.clean_route([{"label": "SAMPLE path and preview", "state": "done"}]),
                         [{"label": "SAMPLE path", "state": "done"}])

    def test_only_the_last_now_stays_lit(self):
        self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "headline": "SAMPLE", "route": [
            {"label": "One", "state": "now"}, {"label": "Two", "state": "now"}, {"label": "Three", "state": "todo"}]}))
        self.assertEqual([x["state"] for x in self.view()["route"]], ["done", "now", "todo"])

    def test_the_next_check_carries_both_and_an_empty_answer_keeps_what_is_stored(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "The gate moves first.", "headline": "SAMPLE gate before the screen",
                                               "route": [{"label": "Gate moved", "state": "done"}, {"label": "Note", "state": "now"}]}))
        t.prompt("now walk it and tell me", ts(3))
        t.say("Walking it.", ts(3, 1))
        rec = Recording({"big_picture": "The gate moved first and was walked.", "headline": "", "route": []})
        self.fx.refresh("sampleapp", rec)
        [p2] = rec.prompts
        self.assertIn("Headline: SAMPLE gate before the screen", p2)
        self.assertIn("Route so far: Gate moved (done) › Note (now)", p2)
        st = self.view()
        self.assertEqual(st["headline"], "SAMPLE gate before the screen")
        self.assertEqual(st["route"], [{"label": "Gate moved", "state": "done"}, {"label": "Note", "state": "now"}])
        self.assertEqual(st["big_picture"], "The gate moved first and was walked.")

    def test_a_story_kept_before_the_change_reads_with_neither(self):
        self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "headline": "SAMPLE", "route": [{"label": "One", "state": "done"}]}))
        [f] = (self.fx.store_root / "stories").rglob("5e551000*.json")
        st = json.loads(f.read_text())
        del st["story"]["headline"], st["story"]["route"]                # as a story told before #150 was stored
        f.write_text(json.dumps(st))
        v = self.view()
        self.assertEqual(set(v), {"big_picture", "now", "headline", "route", "decisions", "outputs", "open"})
        self.assertEqual((v["headline"], v["route"]), (None, []))

    def test_the_fake_model_answers_with_both(self):
        js = model_api.fake_value(story.SCHEMA)
        st = story.empty_story()
        story.apply_reply(st, js, [], 1)
        self.assertEqual((st["headline"], st["route"]), ("fake headline", [{"label": "fake label", "state": "done"}]))

    def test_the_cli_prints_them(self):
        self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "headline": "SAMPLE gate before the screen",
                                               "route": [{"label": "Gate moved", "state": "done"}, {"label": "Note", "state": "now"}]}))
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        p = subprocess.run([sys.executable, str(HERE / "story.py"), "sampleapp"], env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("  SAMPLE gate before the screen", p.stdout)
        self.assertIn("  Route: Gate moved (done) › Note (now)", p.stdout)



class AnsweredCase(Base):
    """What the model answered before the program's cut: each check record keeps the headline's words, the route's
    stops and the longest stop's words as the model wrote them. Nothing reads them: the view and the CLI are as
    they were, and a story stored before the count reads as before."""

    def checks(self):
        [f] = (self.fx.store_root / "stories").rglob("5e551000*.json")
        return json.loads(f.read_text())["checks"]

    def test_a_check_records_the_answer_as_the_model_wrote_it(self):
        self.fx.a_day()
        route = [{"label": "SAMPLE stage number %d" % n, "state": "done"} for n in range(1, 8)]
        route += [{"label": "SAMPLE gate walk over every page", "state": "now"}, {"label": "  ", "state": "done"}, "not a stop"]
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "route": route,
                                               "headline": "The SAMPLE gate moves before the screen and then some more."}))
        self.assertEqual(self.checks()[-1]["answered"], {"headline_words": 11, "route_stops": 8, "stop_words": 6})
        st = self.fx.view("sampleapp")["sessions"][0]["story"]             # what is kept is still cut
        self.assertEqual((len(st["headline"].split()), len(st["route"])), (7, 6))
        self.assertEqual(st["route"][-1]["label"], "SAMPLE gate walk")

    def test_an_empty_answer_counts_nothing_and_no_call_records_none(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "headline": "", "route": []}))
        self.assertEqual(self.checks()[-1]["answered"], {"headline_words": 0, "route_stops": 0, "stop_words": 0})
        tid = t.tool("Bash", {"command": 'git commit -qm "Tools only" && git log --oneline -1'}, ts(4))
        t.result(tid, "def5678 Tools only", ts(4, 1))
        self.fx.refresh("sampleapp", never)
        last = self.checks()[-1]
        self.assertIsNone(last["tokens"])
        self.assertIsNone(last["answered"])

    def test_an_answer_of_another_shape_counts_what_is_there(self):
        self.assertEqual(story.answered(None), {"headline_words": 0, "route_stops": 0, "stop_words": 0})
        self.assertEqual(story.answered({"headline": 7, "route": "SAMPLE"}), {"headline_words": 1, "route_stops": 0, "stop_words": 0})
        self.assertEqual(story.answered({"headline": "  SAMPLE   two  ", "route": [{"label": "One", "state": "flying"}, {"state": "done"}]}),
                         {"headline_words": 2, "route_stops": 1, "stop_words": 1})

    def test_each_part_of_a_long_span_records_its_own_answer(self):
        t = self.fx.session(self.fx.vault)
        t.tool("Write", {"file_path": str(self.fx.vault / "01_Projects/SampleApp/61 - Long.md")}, ts(1))
        self.fx.note("01_Projects/SampleApp/61 - Long.md", "# L\n\nSAMPLE-LONG-NOTE\n")
        for k in range(12):
            t.prompt("SAMPLE-PROMPT-%02d " % k + "w" * 900, ts(1, k + 1))
        one = {"big_picture": "bp", "headline": "SAMPLE one two", "route": [{"label": "One", "state": "done"}]}
        two = {"big_picture": "bp", "headline": "SAMPLE one two three four five six seven eight nine",
               "route": [{"label": "SAMPLE stop %d" % n, "state": "done"} for n in range(9)]}
        old = story.CHUNK_CHARS
        story.CHUNK_CHARS = 5000
        try:
            rec = Recording(one, two)
            self.fx.refresh("sampleapp", rec)
        finally:
            story.CHUNK_CHARS = old
        self.assertGreater(len(rec.prompts), 1)
        got = [c["answered"] for c in self.checks()]
        self.assertEqual(len(got), len(rec.prompts))
        self.assertEqual(got[0], {"headline_words": 3, "route_stops": 1, "stop_words": 1})
        self.assertEqual(got[-1], {"headline_words": 10, "route_stops": 9, "stop_words": 3})

    def test_a_story_stored_before_the_count_reads_as_before_and_nothing_reads_the_count(self):
        t = self.fx.a_day()
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp", "headline": "SAMPLE gate before the screen",
                                               "route": [{"label": "Gate moved", "state": "done"}]}))
        with_count = self.fx.view("sampleapp", detail=True)
        [f] = (self.fx.store_root / "stories").rglob("5e551000*.json")
        st = json.loads(f.read_text())
        for c in st["checks"]:
            del c["answered"]                                            # as a check was recorded before the count
        f.write_text(json.dumps(st))
        self.assertEqual(self.fx.view("sampleapp", detail=True), with_count)
        t.prompt("now walk it and tell me", ts(3))
        t.say("Walking it.", ts(3, 1))
        self.fx.refresh("sampleapp", Recording({"big_picture": "bp, walked", "headline": "SAMPLE gate before the screen",
                                               "route": [{"label": "Gate moved", "state": "done"}, {"label": "Walk", "state": "now"}]}))
        checks = self.checks()
        self.assertNotIn("answered", checks[0])
        self.assertEqual(checks[-1]["answered"], {"headline_words": 5, "route_stops": 2, "stop_words": 2})

    def test_the_fake_model_s_answer_is_counted_and_the_cli_reads_as_it_did(self):
        self.fx.a_day()
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        p = subprocess.run([sys.executable, str(HERE / "story.py"), "sampleapp", "--refresh", "--fake", "--json"],
                           env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.checks()[-1]["answered"], {"headline_words": 2, "route_stops": 1, "stop_words": 2})
        self.assertNotIn("answered", p.stdout)
        self.assertNotIn("headline_words", p.stdout)


class CarriedCase(Base):
    """A session that began before today and has no words today keeps the line it had: its headline, big picture and open
    items from the latest kept day that has them, marked with that day. $0: no call, and nothing is written for it."""
    TOLD = {"headline": "SAMPLE ledgers onto monthly tables", "big_picture": "SAMPLE: stage one is built.", "now": "SAMPLE: writing it up.",
            "open": ["SAMPLE: stage two waits for a yes", "SAMPLE: the note is not linked"],
            "new_decisions": [{"text": "SAMPLE: three stages", "by": "claude", "quote": ""}]}
    LATER = NOW2 + timedelta(days=1)                              # 01:00 KST on 10-19

    def first_day(self, told=None):
        """Told on 10-17, in the repo."""
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE: move the ledgers", ts(1))
        self.assertEqual(self.fx.refresh("sampleapp", Recording(told or self.TOLD))["errors"], [])
        return t

    def tools_only(self, t, at, now, sha):
        """A part with no words in it: one commit."""
        tid = t.tool("Bash", {"command": 'git commit -q -m "SAMPLE commit %s"' % sha}, at)
        t.result(tid, "[main %s] SAMPLE commit %s" % (sha, sha), at)
        os.utime(t.path, ((now - timedelta(minutes=2)).timestamp(),) * 2)

    def stored(self):
        return sorted((str(p), p.read_bytes()) for p in (self.fx.store_root / "stories").rglob("*.json") if p.name != ".scan.json")

    def row(self, now):
        [s] = self.fx.view("sampleapp", now=now)["sessions"]
        return s

    CARRIED = {"day": "2026-10-17", "headline": TOLD["headline"], "big_picture": TOLD["big_picture"], "now": TOLD["now"], "open": TOLD["open"]}

    def test_a_session_with_no_words_today_carries_where_it_stood(self):
        t = self.first_day()
        self.tools_only(t, ts2(15, 30), NOW2, "5a3e1f1")
        before = self.stored()
        s = self.row(NOW2)                                       # not checked today yet
        self.assertEqual((s["story"], s.get("carried")), (None, self.CARRIED))
        self.assertEqual(self.stored(), before)                  # nothing written for it
        r = self.fx.refresh("sampleapp", never, now=NOW2)
        self.assertEqual((r["errors"], r["sessions"][0]["calls"], r["cost_usd"]), ([], 0, 0.0))
        s = self.row(NOW2)                                       # checked: tools only, so no words and still its line
        self.assertEqual(s["carried"], self.CARRIED)
        self.assertEqual((s["story"]["headline"], s["story"]["big_picture"], s["story"]["open"], s["story"]["decisions"]), (None, "", [], []))
        self.assertEqual([o["text"] for o in s["story"]["outputs"]], ["SAMPLE commit 5a3e1f1"])       # today's own stay today's
        self.assertFalse(any(b"carried" in b for _p, b in self.stored()))

    def test_once_today_has_words_nothing_is_carried(self):
        t = self.first_day()
        self.tools_only(t, ts2(15, 30), NOW2, "5a3e1f1")
        t.prompt("SAMPLE: go on", ts2(15, 40))
        os.utime(t.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        self.assertIn("carried", self.row(NOW2))
        self.fx.refresh("sampleapp", Recording({"big_picture": "SAMPLE: stage two has begun."}), now=NOW2)
        s = self.row(NOW2)
        self.assertEqual((s["story"]["big_picture"], "carried" in s), ("SAMPLE: stage two has begun.", False))
        self.assertNotIn("carried", self.fx.view("sampleapp", now=NOW2, day="2026-10-17")["sessions"][0])

    def test_it_is_carried_from_the_latest_kept_day_that_has_words(self):
        t = self.first_day()
        self.tools_only(t, ts2(15, 30), NOW2, "5a3e1f1")
        self.fx.refresh("sampleapp", never, now=NOW2)         # 10-18: a file with no words
        self.tools_only(t, "2026-10-18T15:30:00.000Z", self.LATER, "5a3e1f2")
        self.assertEqual(self.row(self.LATER)["carried"], self.CARRIED)      # so 10-19 has its line from 10-17
        p = self.fx.store_root / "stories" / "2026-10-18" / ("%s.json" % t.sid)
        p.write_text("{ half")                                               # one that cannot be read has no line to give
        self.assertEqual(self.row(self.LATER)["carried"]["day"], "2026-10-17")
        st = json.loads((p.parent.parent / "2026-10-17" / p.name).read_text())
        st["day"], st["story"]["headline"] = "2026-10-18", "SAMPLE stage two of the ledgers"
        p.write_text(json.dumps(st))
        self.assertEqual({k: self.row(self.LATER)["carried"][k] for k in ("day", "headline")},
                         {"day": "2026-10-18", "headline": "SAMPLE stage two of the ledgers"})

    def test_an_earlier_day_reads_a_session_with_no_words_that_day_as_it_stood_before_it(self):
        t = self.first_day()
        self.fx.session(self.fx.repo, "5e551000-aaaa-bbbb-cccc-000000000002").add(
            {"type": "user", "timestamp": ts2(15, 20), "message": {"role": "user", "content": []}}, mtime=NOW2 - timedelta(minutes=2))
        tid = t.tool("Read", {"file_path": "a.txt"}, ts2(15, 30))         # a day that only read a file: nothing came out of it either
        t.result(tid, "a", ts2(15, 30))
        os.utime(t.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        self.fx.refresh("sampleapp", never, now=NOW2)
        before = self.stored()
        for _ in range(2):
            v = self.fx.view("sampleapp", now=self.LATER, day="2026-10-18")
            [s] = v["sessions"]                                           # and one with nothing kept before is no row, as before
            self.assertEqual((s["id"], s["carried"], s["live"], s["pending"]), (t.sid, self.CARRIED, False, 0))
            self.assertEqual(self.stored(), before)                       # read only
            self.tools_only(t, ts2(15, 40), NOW2, "5a3e1f1")              # and with a commit in it
            self.fx.refresh("sampleapp", never, now=NOW2)
            before = self.stored()
        self.assertEqual([o["text"] for o in self.fx.view("sampleapp", now=self.LATER, day="2026-10-18")["sessions"][0]["story"]["outputs"]], ["SAMPLE commit 5a3e1f1"])
        self.assertNotIn("carried", self.fx.view("sampleapp", now=self.LATER, day="2026-10-17")["sessions"][0])

    def test_today_s_story_that_cannot_be_read_still_says_so_beside_the_line(self):
        t = self.first_day()
        self.tools_only(t, ts2(15, 30), NOW2, "5a3e1f1")
        self.fx.refresh("sampleapp", never, now=NOW2)
        (self.fx.store_root / "stories" / "2026-10-18" / ("%s.json" % t.sid)).write_text("{ half")
        s = self.row(NOW2)
        self.assertEqual((s["unreadable"], s["story"], s["carried"]["headline"]), (True, None, self.TOLD["headline"]))

    def test_a_session_with_nothing_kept_before_carries_nothing(self):
        self.fx.session(self.fx.repo).prompt("SAMPLE: first words", ts(1))
        self.assertNotIn("carried", self.row(NOW))

    def test_the_cli_says_the_line_and_its_day(self):
        t = self.first_day()
        self.tools_only(t, ts2(15, 30), NOW2, "5a3e1f1")
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW2.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        for _ in range(2):                                       # before its first check today, and after one that made no call
            p = subprocess.run([sys.executable, str(HERE / "story.py"), "sampleapp"], env=env, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("  SAMPLE ledgers onto monthly tables  (as it stood on 2026-10-17: nothing told today yet)\n", p.stdout)
            self.assertIn("  Big picture then: SAMPLE: stage one is built.\n", p.stdout)
            self.assertIn("  Open then:\n    - SAMPLE: stage two waits for a yes\n    - SAMPLE: the note is not linked\n", p.stdout)
            self.assertNotIn("(none yet)", p.stdout)
            self.fx.refresh("sampleapp", never, now=NOW2)
        self.assertIn("commit SAMPLE commit 5a3e1f1", p.stdout)


class StoodCase(Base):
    """The first words of a new day are told knowing where the session stood: its last kept story's big picture, what it was
    doing and its open items go with the check, marked as from that day, and what is still open stays on the list."""
    TOLD = CarriedCase.TOLD
    tools_only = CarriedCase.tools_only
    first_day = CarriedCase.first_day

    def goes_on(self, t, text, at=None, now=NOW2):
        t.prompt(text, at or ts2(15, 40))
        os.utime(t.path, ((now - timedelta(minutes=2)).timestamp(),) * 2)

    def told_on(self, now, *replies):
        rec = Recording(*replies or ({"big_picture": "SAMPLE: on to stage two"},))
        r = self.fx.refresh("sampleapp", rec, now=now)
        self.assertEqual((r["errors"], len(rec.prompts)), ([], 1))
        return rec.prompts[0]

    BLOCK = ("The story so far: nothing yet (this is the session's first part today). The session began before today, on 2026-10-17 at "
             "10:00 KST; that part is not shown and is not today's work. Where it stood at the end of 2026-10-17, by its last kept story:\n"
             "Headline then: SAMPLE ledgers onto monthly tables\nBig picture then: SAMPLE: stage one is built.\n"
             "Doing then: SAMPLE: writing it up.\nOpen then:\n  - SAMPLE: stage two waits for a yes\n  - SAMPLE: the note is not linked\n")

    def test_the_first_words_of_a_new_day_go_with_where_it_stood(self):
        t = self.first_day()
        self.goes_on(t, "SAMPLE: yes, start stage two")
        sent = self.told_on(NOW2)
        self.assertTrue(sent.startswith(self.BLOCK), sent[:900])
        self.assertNotIn("three stages", sent)                       # the earlier day's decision is not sent, so it is not told again
        self.goes_on(t, "SAMPLE: and the note", ts2(15, 50))
        self.assertNotIn("then:", self.told_on(NOW2))                # once: from here on today's own story says where it stands

    def test_an_earlier_open_item_the_new_part_did_not_close_is_still_open(self):
        t = self.first_day()
        self.goes_on(t, "SAMPLE: yes, start stage two")

        def keeps_the_rule(method, url, headers, body, timeout):
            """A model that does as it is told: the open items it was given, in their own words, less the one the part closed."""
            sent = json.loads(body)["messages"][0]["content"]
            given = re.search(r"\nOpen(?: then)?:\n((?:  - .*\n)+)", sent)
            open_ = [x[4:] for x in given.group(1).splitlines()] if given else []
            return Recording({"big_picture": "SAMPLE: stage two has begun", "open": [x for x in open_ if "stage two waits" not in x]
                              + ["SAMPLE: stage two is half built"]})(method, url, headers, body, timeout)
        self.assertEqual(self.fx.refresh("sampleapp", keeps_the_rule, now=NOW2)["errors"], [])
        [s] = self.fx.view("sampleapp", now=NOW2)["sessions"]
        self.assertEqual(s["story"]["open"], ["SAMPLE: the note is not linked", "SAMPLE: stage two is half built"])

    def test_where_it_stood_goes_until_there_are_words_and_no_longer(self):
        """One test of "no words yet", here and in what is sent: a headline or a big picture."""
        for told, sends in (({}, True), ({"open": ["SAMPLE left open today"]}, True), ({"decisions": [{"by": "claude", "text": "SAMPLE"}]}, True),
                            ({"headline": "SAMPLE a headline"}, False), ({"big_picture": "SAMPLE."}, False)):
            st = story.new_state("2026-10-18", 0)
            st["story"].update(told)
            self.assertEqual((story.has_words(st), "SAMPLE-EARLIER" in story.story_so_far(st["story"], "SAMPLE-EARLIER")), (not sends, sends), told)
            for x in told.get("open") or []:
                self.assertIn("  - " + x, story.story_so_far(st["story"], "SAMPLE-EARLIER"))

    def test_the_model_is_told_the_rule(self):
        for rule in ("An item it left open on an earlier day is on the list too: one the new part has not closed stays, in its own words, and one it "
                     "closed leaves", "where it stands now, in the light of where it stood", "nor one it took on an earlier day"):
            self.assertIn(rule, story.SYSTEM)

    def test_a_day_of_tools_alone_does_not_lose_where_it_stood(self):
        t = self.first_day()
        self.tools_only(t, ts2(15, 30), NOW2, "5a3e1f1")
        self.fx.refresh("sampleapp", never, now=NOW2)
        p = self.fx.store_root / "stories" / "2026-10-18" / ("%s.json" % t.sid)
        st = json.loads(p.read_text())
        st["earlier"] = "The session began before today (its story then: SAMPLE)"       # as the code before this change kept it
        p.write_text(json.dumps(st))
        self.goes_on(t, "SAMPLE: yes, start stage two")
        self.assertTrue(self.told_on(NOW2).startswith(self.BLOCK))                       # the second check of the day, its first words
        # And a whole day with no words in between: the third day knows where the first one stood.
        st = json.loads(p.read_text())
        st["story"] = story.empty_story()
        p.write_text(json.dumps(st))
        later = CarriedCase.LATER
        self.goes_on(t, "SAMPLE: go on", "2026-10-18T15:40:00.000Z", later)
        self.assertIn("Where it stood at the end of 2026-10-17, by its last kept story:\nHeadline then: SAMPLE ledgers", self.told_on(later))

    def test_what_it_sends_of_an_earlier_day_is_bounded(self):
        t = self.first_day()
        p = self.fx.store_root / "stories" / "2026-10-17" / ("%s.json" % t.sid)
        st = json.loads(p.read_text())
        st["story"].update(big_picture="SAMPLE " + "big " * 200, now="SAMPLE " + "now " * 70,
                           open=["SAMPLE short"] + ["SAMPLE-%02d " % n + "open " * 45 for n in range(20)])
        p.write_text(json.dumps(st))
        self.goes_on(t, "SAMPLE: go on")
        stood = self.told_on(NOW2).split("by its last kept story:\n")[1].split("\n\nThe new part")[0]
        items = [x for x in stood.split("\n") if x.startswith("  - ")]
        self.assertEqual((len(items), items[0]), (16, "  - SAMPLE short"))               # a short one stays whole, the long ones are cut
        self.assertTrue(all(x.endswith("…") for x in items[1:]))
        self.assertLessEqual(len(stood), 2250)                                           # about 2,000 characters and the lines' own heads
        self.assertGreater(len(stood), 1850)


class DayCase(Base):
    """The project's day in words: one telling per project and day, on the project's Refresh, after the sessions' checks. One call
    when what it reads has changed and none when it has not; each item it waits on or can head to next rests on a line of that
    input; what stops a check stops it in the same words; kept with the day, a broken file beside it."""
    A, B, IDLE, TABLES = ["5e551000-aaaa-bbbb-cccc-00000000000%d" % n for n in (1, 2, 3, 4)]
    STORY = {"headline": "SAMPLE export planned in three options", "big_picture": "SAMPLE: option two is picked.", "now": "SAMPLE: writing the prompt.",
             "route": [{"label": "Options drafted", "state": "done"}, {"label": "Waits for go", "state": "stuck"}],
             "new_decisions": [{"text": "SAMPLE: option two", "by": "you", "quote": "option two"}, {"text": "SAMPLE: priced in days", "by": "claude", "quote": ""}],
             "open": ["SAMPLE: the run prompt waits for his word", "SAMPLE: the file format is not ruled"]}
    TELLING = {"standing": "SAMPLE: the export is planned and its run waits for you.",
               "waiting": [{"text": "SAMPLE: say whether the export's run starts", "refs": ["S1.open.1", "S1.route.2"]}],
               "next": [{"text": "SAMPLE: rule the export's file format", "refs": ["S1.open.2"]}]}

    def path(self, day="2026-10-17"):
        return self.fx.store_root / "stories" / day / "day" / "sampleapp.json"

    def story_file(self, t, day="2026-10-17"):
        return self.fx.store_root / "stories" / day / ("%s.json" % t.sid)

    def a_session(self, sid=A, at=None, text="SAMPLE: option two, SAMPLE-HIS-WORDS"):
        t = self.fx.session(self.fx.repo, sid)
        t.prompt(text, at or ts(1))
        return t

    def tell(self, *replies, day=None, **kw):
        rec = Recording(*replies or (self.STORY,), day=day or self.TELLING)
        r = self.fx.refresh("sampleapp", rec, **kw)
        return rec, r

    def goes_on(self, t, text, at, now):
        t.prompt(text, at)
        os.utime(t.path, ((now - timedelta(minutes=2)).timestamp(),) * 2)

    def telling(self, **kw):
        return self.fx.view("sampleapp", **kw)["telling"]

    NOTES, INDEX = dict(STORY, headline="SAMPLE notes read"), dict(STORY, headline="SAMPLE index in four parts")
    ASKS = [{"text": "SAMPLE: look at the notes", "refs": ["S3.open.1"]}, {"text": "SAMPLE: look at them twice", "refs": ["S3.now"]},
            {"text": "SAMPLE: the index before the notes", "refs": ["S2.open.1", "S3.open.1"]}, {"text": "SAMPLE: the export before the tables", "refs": ["S1.open.1", "S4.open.1"]}]

    def whole(self):
        """The input with every kind of line in it: day two, two sessions told today, one with its line from the day before, and items of
        the day before on one session and on two, one of them on a session with no part in today."""
        a, b = DayCase.a_session(self), DayCase.a_session(self, DayCase.B, ts(2), "SAMPLE: the index")
        c, d = DayCase.a_session(self, DayCase.IDLE, ts(3), "SAMPLE: the notes"), DayCase.a_session(self, DayCase.TABLES, ts(4), "SAMPLE: the tables")
        self.at_work = a
        self.fx.refresh("sampleapp", Recording(dict(DayCase.STORY, now="SAMPLE: pricing them."), DayCase.INDEX, DayCase.NOTES, dict(DayCase.STORY, headline="SAMPLE tables by month"),
                                               day=dict(DayCase.TELLING, waiting=DayCase.TELLING["waiting"] + DayCase.ASKS)))
        f = self.fx.store_root / "stories" / "2026-10-17" / ("%s.json" % c.sid)
        st = json.loads(f.read_text())
        st.update(day="2026-10-18", projects=["sampletool"], story=dict(st["story"], now="SAMPLE: done."))         # it went on today for another project
        (self.fx.store_root / "stories" / "2026-10-18").mkdir()
        (self.fx.store_root / "stories" / "2026-10-18" / f.name).write_text(json.dumps(st))
        DayCase.goes_on(self, a, "SAMPLE: go on", ts2(15, 10), NOW2)
        DayCase.goes_on(self, d, "SAMPLE: go on", ts2(15, 40), NOW2)
        tid = b.tool("Bash", {"command": 'git commit -q -m "SAMPLE part four"'}, ts2(15, 20))
        b.result(tid, "[main 5a3e1f7] SAMPLE part four", ts2(15, 20))
        tid = b.tool("Bash", {"command": "git -C %s add 01_Projects/SampleTool/70.md && git -C %s commit -q -m 'SAMPLE elsewhere'" % (self.fx.vault, self.fx.vault)}, ts2(15, 21))
        b.result(tid, "[main 5a3e1f8] SAMPLE elsewhere", ts2(15, 21))
        os.utime(b.path, ((NOW2 - timedelta(minutes=30)).timestamp(),) * 2)
        rec = Recording(DayCase.STORY, day=DayCase.TELLING)
        r = self.fx.refresh("sampleapp", rec, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), len(rec.days)), ([], 2, 1))
        return rec.days[0]

    def test_the_project_s_refresh_tells_the_day_once(self):
        self.a_session()
        rec, r = self.tell()
        self.assertEqual((r["errors"], len(rec.prompts), len(rec.days)), ([], 1, 1))
        ask = rec.asked[-1]                                         # after the checks
        self.assertEqual((ask["model"], ask["max_tokens"], ask["output_config"]["effort"]), ("claude-sonnet-5-6", 4000, "low"))
        self.assertGreater(r["day"]["cost_usd"], 0)
        self.assertAlmostEqual(r["cost_usd"], r["day"]["cost_usd"] + r["sessions"][0]["cost_usd"], places=6)
        self.assertEqual(model_api.spend_month(NOW)["calls"], 2)
        t = self.telling()
        self.assertEqual((t["day"], t["stale"], t["standing"]), ("2026-10-17", False, self.TELLING["standing"]))
        self.assertEqual(t["waiting"], [{"text": "SAMPLE: say whether the export's run starts", "refs": ["S1.open.1", "S1.route.2"], "sessions": [self.A], "days": ["2026-10-17"]}])
        self.assertEqual(t["next"], [{"text": "SAMPLE: rule the export's file format", "refs": ["S1.open.2"], "sessions": [self.A], "days": ["2026-10-17"]}])
        self.assertEqual(t["sessions"], [{"id": self.A, "title": self.STORY["headline"], "day": "2026-10-17"}])
        self.assertEqual((t["told_at"], t["model"], t["cost_usd"]), ("2026-10-17T05:00:00Z", "claude-sonnet-5-6", r["day"]["cost_usd"]))
        kept = self.path().read_bytes()
        r = self.fx.refresh("sampleapp", never)                     # nothing changed: no call, $0
        self.assertEqual((r["errors"], r["cost_usd"], r["day"]), ([], 0.0, {"told": False, "cost_usd": 0.0}))
        self.assertEqual(self.path().read_bytes(), kept)

    def test_what_it_reads_is_the_stories_and_nothing_else(self):
        text = self.whole()
        self.assertTrue(text.startswith("The project's day: SampleApp, 2026-10-18 (KST)."))
        self.assertIn("\nThis project: SampleApp, its vault folders 01_Projects/SampleApp, its repos sampleapp.", text)
        self.assertIn("\nThe last telling before today (2026-10-17): SAMPLE: the export is planned and its run waits for you.\nWaited on Sang then:\n"
                      "- SAMPLE: say whether the export's run starts (from S1, told today)\n[Y.waiting.2] SAMPLE: look at the notes (from \"SAMPLE notes read\")\n"
                      "- SAMPLE: look at them twice (from \"SAMPLE notes read\"; its line is gone)\n"
                      "[Y.waiting.4] SAMPLE: the index before the notes (from S2, \"SAMPLE notes read\")\n- SAMPLE: the export before the tables (from S1, S3, told today)\n"
                      "Next then:\n- SAMPLE: rule the export's file format (from S1, told today)\n", text)
        self.assertIn("=== S1 · SAMPLE export planned in three options ===\n[S1.big_picture] SAMPLE: option two is picked.\n"
                      "[S1.now] Doing, at its last check: SAMPLE: writing the prompt.\nRoute: [S1.route.1] Options drafted (done) › [S1.route.2] Waits for go (stuck)\n"
                      "Open:\n[S1.open.1] SAMPLE: the run prompt waits for his word\n[S1.open.2] SAMPLE: the file format is not ruled\n"
                      "Decisions today:\n[S1.decision.1] Sang: SAMPLE: option two\n[S1.decision.2] Claude: SAMPLE: priced in days\n"
                      "Came out today for this project: nothing\n", text)
        self.assertIn("=== S2 · SAMPLE index in four parts · also worked on: SampleTool · nothing told today: this is how it stood at the end of 2026-10-17 ===\n"
                      "[S2.big_picture] SAMPLE: option two is picked.\n[S2.now] Doing then: SAMPLE: writing the prompt.\n"
                      "Open then:\n[S2.open.1] SAMPLE: the run prompt waits for his word\n", text)
        self.assertIn("Came out today for this project: 1 commit; elsewhere: 1 commit\n", text)
        self.assertNotIn("live", text)
        for never_sent in ("SAMPLE-HIS-WORDS", "go on", "part four", "(your words", "5a3e1f7", "SAMPLE elsewhere"):   # no prompt, no quote, no transcript, no title of what came out
            self.assertNotIn(never_sent, text)

    def test_an_item_that_rests_on_no_line_of_the_input_is_dropped(self):
        self.a_session()
        item = lambda *refs: {"text": "SAMPLE item on %s" % ", ".join(refs), "refs": list(refs)}
        good = item("S1.open.1")
        self.tell(day={"standing": "SAMPLE: the day.",
                       "waiting": [item("S1.open.9"), good, item(), item("S1"), item("S2.open.1"), item("S1.open.1", "S1.open.9"), item("SAMPLE"),
                                   {"text": "", "refs": ["S1.open.1"]}, "SAMPLE: not an item", {"text": "SAMPLE: no refs"}],
                       "next": [item("[S1.route.2]"), item("S1.decision.3"), item("S1.decision.2", "S1.now", "S1.big_picture"), good]})
        t = self.telling()
        self.assertEqual([x["text"] for x in t["waiting"]], [good["text"]])
        self.assertEqual([x["refs"] for x in t["next"]], [["S1.route.2"], ["S1.decision.2", "S1.now", "S1.big_picture"]])      # and one said twice is said once
        self.assertEqual(json.loads(self.path().read_text())["dropped"], 8)

    def test_the_program_holds_the_limits(self):
        self.a_session()
        many = [{"text": "SAMPLE %d " % n + "word " * 30, "refs": ["S1.open.1"]} for n in range(9)]
        self.tell(day={"standing": "SAMPLE one two three. " * 15 + "SAMPLE the last one is cut here", "waiting": many[:7], "next": many[1:]})
        t = self.telling()
        self.assertEqual((len(t["waiting"]), len(t["next"])), (5, 4))
        self.assertTrue(all(len(x["text"].split()) == 20 and x["text"].endswith("…") for x in t["waiting"] + t["next"]))
        self.assertEqual((len(t["standing"].split()), t["standing"][-1]), (60, "."))        # it ends with a whole sentence

    def test_a_long_day_is_bounded_and_keeps_what_is_open(self):
        long = dict(self.STORY, big_picture="SAMPLE " + "big " * 180, open=["SAMPLE-OPEN-%d " % n + "open " * 10 for n in range(9)],
                    new_decisions=[{"text": "SAMPLE-CALL-%02d " % n + "call " * 30, "by": "claude", "quote": ""} for n in range(11)]
                    + [{"text": "SAMPLE-RULING", "by": "you", "quote": ""}])
        for n in range(1, 7):
            self.a_session("5e55100%d-aaaa-bbbb-cccc-000000000001" % n, ts(1, n), "SAMPLE: part %d" % n)
        rec, r = self.tell(long)
        [text] = rec.days
        self.assertLessEqual(len(text), story.DAY_CHARS)
        self.assertGreater(len(text), story.DAY_CHARS * 0.8)
        self.assertEqual(len(re.findall(r"(?m)^=== S\d ", text)), 6)
        self.assertEqual(text.count("SAMPLE-OPEN-"), 54)                      # what is open goes before what was decided
        self.assertRegex(text, r"\(\+\d+ more decisions not shown\)")
        # What fits is chosen by what the stories hold: a session that only went on running (its last record is later) changes no line of it.
        who = story.project_of("sampleapp", self.fx.projects())
        views = self.fx.view("sampleapp", detail=True)["sessions"]
        was = story.day_input(who, "2026-10-17", story.day_sessions(views, who))[0]
        self.assertEqual(was, text)
        for v in views:
            self.assertEqual(story.day_input(who, "2026-10-17", story.day_sessions([dict(x, last=ts(4)) if x is v else x for x in views], who))[0], was)

    def test_three_sessions_with_full_open_lists_still_send_their_routes_and_his_decisions(self):
        """The reviewer's probe, with a decision of his in each: sixteen open items of 195 characters a session, and eight calls of Claude's."""
        long = dict(self.STORY, open=[("SAMPLE-OPEN-%02d " % n + "open " * 36)[:195] for n in range(story.OPEN_KEPT)],
                    new_decisions=[{"text": "SAMPLE-CALL-%02d " % n + "call " * 20, "by": "claude", "quote": ""} for n in range(8)] + [{"text": "SAMPLE-RULING: the older table goes first", "by": "you", "quote": ""}])
        for n in range(1, 4):
            self.a_session("5e55100%d-aaaa-bbbb-cccc-000000000001" % n, ts(1, n), "SAMPLE: part %d" % n)
        [text] = self.tell(long)[0].days
        self.assertEqual((text.count("SAMPLE-OPEN-"), text.count("Route: "), text.count("] Sang: SAMPLE-RULING")), (48, 3, 3))
        self.assertLessEqual(len(text), story.DAY_CHARS)

    def test_over_a_day_past_the_cut_a_tool_only_record_changes_nothing(self):
        """The reviewer's probe: four sessions past the characters a telling reads; the oldest reads a file, and is now the last written to."""
        long = dict(self.STORY, big_picture="SAMPLE " + "big " * 90, open=["SAMPLE-OPEN-%d " % n + "open " * 20 for n in range(8)],
                    new_decisions=[{"text": "SAMPLE-CALL-%02d " % n + "call " * 35, "by": "claude", "quote": ""} for n in range(12)])
        ts_ = [self.a_session("5e55100%d-aaaa-bbbb-cccc-000000000001" % n, ts(1, n), "SAMPLE: part %d" % n) for n in range(1, 5)]
        rec, r = self.tell(long)
        self.assertIn("more decisions not shown", rec.days[0])

        def reads():
            who = story.project_of("sampleapp", self.fx.projects())
            return story.day_input(who, "2026-10-17", story.day_sessions(self.fx.view("sampleapp", detail=True)["sessions"], who))[0]
        self.assertEqual(reads(), rec.days[0])
        for cmd, out in (("Read", "a"), ("Bash", "[main 5a3e1f9] SAMPLE late")):       # a file read, then a commit: tools alone, the second counted
            ts_[0].result(ts_[0].tool(cmd, {"file_path": "a.txt", "command": 'git commit -q -m "SAMPLE late"'}, ts(4)), out, ts(4, 1))
            r = self.fx.refresh("sampleapp", never)
            self.assertEqual((r["errors"], r["day"], self.telling()["stale"]), ([], {"told": False, "cost_usd": 0.0}, False), cmd)
            was, now = rec.days[0].split("\n"), reads().split("\n")
            self.assertEqual([x for x in now if not x.startswith("Came out")], [x for x in was if not x.startswith("Came out")], cmd)
        self.assertEqual(now.count("Came out today for this project: 1 commit"), 1)    # how much came out is sent, and decides nothing

    def test_it_is_told_again_exactly_when_the_page_says_a_story_changed(self):
        t = self.a_session()
        self.tell()
        p = self.story_file(t)
        whole = json.loads(p.read_text())
        first = whole["story"]["decisions"][:1]
        words = [("headline", "SAMPLE other"), ("big_picture", "SAMPLE other."), ("now", "SAMPLE other"), ("open", ["SAMPLE other"]), ("route", [{"label": "Other", "state": "now"}]),
                 ("route", [{"label": "Other", "state": "done"}]), ("decisions", first), ("decisions", [dict(first[0], by="claude")])]      # a stop's state alone; who decided alone
        now = whole
        for part, other in words:                                      # one more part changed each time, so each has to count by itself
            now = dict(now, story=dict(now["story"], **{part: other}))
            p.write_text(json.dumps(now))
            self.assertTrue(self.telling()["stale"], part)
            self.assertEqual(self.tell()[1]["day"]["told"], True, part)
            self.assertFalse(self.telling()["stale"], part)
        kept = json.loads(p.read_text())
        p.write_text(json.dumps(dict(kept, projects=["sampleapp", "sampletool"], story=dict(kept["story"], outputs=[
            {"kind": "note", "key": "01_Projects/SampleApp/9.md", "ref": "01_Projects/SampleApp/9.md", "text": "SAMPLE", "at": ts(3), "created": True}]))))
        self.assertFalse(self.telling()["stale"])                      # what came out, and where else it worked, are sent and are no story's words
        self.assertEqual(self.fx.refresh("sampleapp", never)["day"], {"told": False, "cost_usd": 0.0})

    def test_a_day_of_tools_alone_leaves_the_last_telling_standing(self):
        t = self.a_session()
        self.tell()
        CarriedCase.tools_only(self, t, ts2(15, 30), NOW2, "5a3e1f1")
        r = self.fx.refresh("sampleapp", never, now=NOW2)              # every session has only its line: nothing to tell that is not told
        self.assertEqual((r["errors"], r["cost_usd"], r["day"]), ([], 0.0, {"told": False, "cost_usd": 0.0}))
        self.assertEqual((self.telling(now=NOW2)["day"], self.path("2026-10-18").exists()), ("2026-10-17", False))
        self.path().unlink()                                           # with none kept before, the day those lines are of is told once
        rec, r = self.tell(day={"standing": "SAMPLE: as it stood."}, now=NOW2)
        self.assertEqual((len(rec.prompts), len(rec.days), [d["day"] for d in r["days"]], r["day"]["told"], self.telling(now=NOW2)["day"]), (0, 1, ["2026-10-17"], False, "2026-10-17"))
        CarriedCase.tools_only(self, t, ts2(15, 40), NOW2, "5a3e1f2")
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["day"], {"told": False, "cost_usd": 0.0})

    def test_today_s_telling_that_cannot_be_read_is_told_again_though_no_word_changed(self):
        t = self.a_session()
        self.tell()
        CarriedCase.tools_only(self, t, ts2(15, 30), NOW2, "5a3e1f1")
        p = self.path("2026-10-18")
        p.parent.mkdir(parents=True)
        p.write_text("{ half")                                         # yesterday's telling has read every session as it is
        self.assertEqual((self.telling(now=NOW2)["day"], "telling_unreadable" in self.fx.view("sampleapp", now=NOW2)), ("2026-10-17", True))
        rec, r = self.tell(day={"standing": "SAMPLE: as it stood."}, now=NOW2)
        self.assertEqual((len(rec.prompts), len(rec.days), r["day"]["told"], self.telling(now=NOW2)["standing"]), (0, 1, True, "SAMPLE: as it stood."))
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["day"], {"told": False, "cost_usd": 0.0})

    def test_one_that_waited_for_another_s_telling_finds_it_and_makes_no_call(self):
        self.a_session()
        real, met = story._one_at_a_time, []

        @contextlib.contextmanager
        def waits(p):
            if not met:                                                # another press tells the day while this one waits for the lock
                met.append(p)
                self.assertTrue(self.tell()[1]["day"]["told"])
            with real(p):
                yield
        story._one_at_a_time = waits
        try:
            r = self.fx.refresh("sampleapp", Recording(self.STORY, day={"standing": "SAMPLE: must not be asked."}))
        finally:
            story._one_at_a_time = real
        self.assertEqual((met, r["errors"], r["day"]), ([self.path()], [], {"told": False, "cost_usd": 0.0}))
        self.assertEqual(self.telling()["standing"], self.TELLING["standing"])

    LATER_STORY = dict(STORY, headline="SAMPLE export run started", big_picture="SAMPLE: the run is started.", now="SAMPLE: reading its first report.",
                       open=["SAMPLE: the first report is not read"])

    def reads_a_file(self, t, at=None, now=NOW2):
        t.result(t.tool("Read", {"file_path": "a.txt"}, at or ts2(15, 30)), "a", at or ts2(15, 30))
        os.utime(t.path, ((now - timedelta(minutes=2)).timestamp(),) * 2)

    def test_a_session_idle_since_it_was_read_costs_and_marks_nothing_when_it_reads_a_file(self):
        """The reviewer's probe: the day is told from one session; another, read by yesterday's telling and idle since, reads one file."""
        a, b = self.a_session(), self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, dict(self.STORY, headline="SAMPLE index in four parts"))
        self.goes_on(a, "SAMPLE: go on", ts2(15, 10), NOW2)
        self.tell(self.LATER_STORY, day={"standing": "SAMPLE: day two."}, now=NOW2)
        self.reads_a_file(b)
        self.assertEqual((len(self.fx.view("sampleapp", now=NOW2)["sessions"]), self.telling(now=NOW2)["stale"]), (2, False))
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["day"], {"told": False, "cost_usd": 0.0})
        f = self.story_file(b)
        st = json.loads(f.read_text())
        for part, other in (("decisions", []), ("route", []), ("open", ["SAMPLE other"])):       # of its earlier day only what the line gives counts
            st["story"][part] = other
            f.write_text(json.dumps(st))
            self.assertEqual(self.telling(now=NOW2)["stale"], part == "open", part)
        r = self.tell(now=NOW2)[1]                                                                 # it is that day's story, so that day is told again, and today has read it then
        self.assertEqual(([x["day"] for x in r["days"]], r["day"]["told"], self.telling(now=NOW2)["stale"]), (["2026-10-17"], False, False))

    def test_what_today_decided_is_today_s_though_the_session_is_told_as_it_stood(self):
        """A story of today with a decision and neither a headline nor a big picture: its line is from the day before, the decision is not."""
        t = self.a_session()
        self.tell()
        self.goes_on(t, "SAMPLE: yes to both", ts2(15, 10), NOW2)
        self.tell({"new_decisions": [{"text": "SAMPLE: both", "by": "you", "quote": "yes to both"}], "route": [{"label": "Both", "state": "now"}]},
                  day={"standing": "SAMPLE", "waiting": [{"text": "SAMPLE one", "refs": ["S1.open.1", "S1.decision.1", "S1.route.1"]}], "next": []}, now=NOW2)
        self.assertIn("carried", self.fx.view("sampleapp", now=NOW2)["sessions"][0])
        [x] = json.loads(self.path("2026-10-18").read_text())["telling"]["waiting"]
        self.assertEqual(x["lines"], [{"session": self.A, "day": day, "text": text} for day, text in
                                      (("2026-10-17", self.STORY["open"][0]), ("2026-10-18", "SAMPLE: both"), ("2026-10-18", "Both (now)"))])
        self.assertFalse(self.telling(now=NOW2)["stale"])

    def test_a_reply_of_eleven_open_items_keeps_eleven(self):
        """A continuing session answered eleven and the eleventh, an earlier item rightly kept, was lost without a word."""
        t = self.a_session()
        open_ = ["SAMPLE open item %02d" % n for n in range(1, 21)]
        for n, kept in ((11, 11), (16, 16), (20, 16)):
            t.prompt("SAMPLE: more %d" % n, ts(3, n))
            self.fx.refresh("sampleapp", Recording(dict(self.STORY, open=open_[:n])), session=t.sid)
            self.assertEqual(self.fx.view("sampleapp")["sessions"][0]["story"]["open"], open_[:kept])
        self.goes_on(t, "SAMPLE: go on", ts2(15, 10), NOW2)
        rec = Recording(self.STORY)
        self.fx.refresh("sampleapp", rec, now=NOW2, session=t.sid)
        self.assertIn("Open then:\n" + "".join("  - %s\n" % x for x in open_[:16]), rec.prompts[0])       # and the next day is told of all of them, whole

    def test_the_page_s_sessions_are_the_whole_ones_less_their_detail(self):
        self.a_session()
        self.tell()
        whole = self.fx.view("sampleapp", detail=True)["sessions"]
        [s], [w] = self.fx.view("sampleapp")["sessions"], whole
        self.assertEqual((set(w) - set(s), set(s["story"]["decisions"][0])), ({"projects"}, {"text", "by", "quote", "at", "new"}))
        self.assertTrue(set(w["story"]["decisions"][0]) - set(s["story"]["decisions"][0]) == {"check"})
        calls = []
        real = story.shown_outputs
        story.shown_outputs = lambda *a: (calls.append(1), real(*a))[1]
        try:
            self.fx.view("sampleapp")
        finally:
            story.shown_outputs = real
        self.assertEqual(len(calls), 1)                                # each story is read once for a read of the page

    def test_a_telling_of_another_shape_is_one_that_cannot_be_read(self):
        t = self.a_session()
        self.tell()
        whole = json.loads(self.path().read_text())
        item = whole["telling"]["waiting"][0]
        bad = [{"waiting": ["SAMPLE: a bare line"]}, {"next": [dict(item, refs="S1.open.1")]}, {"next": [dict(item, refs=[])]}, {"waiting": [dict(item, text=7)]},
               {"waiting": [dict(item, sessions=[7])]}, {"waiting": [dict(item, days="2026-10-17")]}, {"waiting": [dict(item, days=[])]},
               {"waiting": [dict(item, since="SAMPLE")]}, {"waiting": [dict(item, lines=["SAMPLE"])]}, {"waiting": [dict(item, lines=[])]}, {"sessions": [{"id": self.A}]}, {"sessions": ["SAMPLE"]}, {"told_at": None}, {"told_at": "SAMPLE"},
               {"cost_usd": "SAMPLE"}, {"standing": ""}]
        for part in bad:
            text = json.dumps(dict(whole, telling=dict(whole["telling"], **part)))
            self.path().write_text(text)
            v = self.fx.view("sampleapp")
            self.assertEqual((v["telling"], v["telling_unreadable"]), (None, str(self.path())), part)
            self.assertIsNone(self.telling(now=NOW2), part)           # it stands in for nothing, and no input reads it
        self.assertIn("The day cannot be read", self.cli("sampleapp"))
        self.tell()
        self.assertEqual((self.telling()["standing"], self.path().with_name("sampleapp.json.unreadable").read_text()), (self.TELLING["standing"], text))
        self.path().write_text(text)
        self.goes_on(t, "SAMPLE: go on", ts2(15, 10), NOW2)
        rec, r = self.tell(now=NOW2)
        self.assertEqual((r["errors"], r["day"]["told"]), ([], True))
        self.assertIn("The last telling before today: none is kept.", rec.days[0])
        old = {k: v for k, v in item.items() if k not in ("days", "lines")}      # one kept before its items had these is whole
        self.path().write_text(json.dumps(dict(whole, telling=dict(whole["telling"], waiting=[old]))))
        self.assertEqual(self.telling()["waiting"], [old])

    def test_no_session_with_words_no_telling(self):
        t = self.a_session()
        r = self.fx.refresh("sampleapp", lambda *a: (400, {}, b"{}"))        # its check failed: nothing is told of it
        self.assertEqual((len(r["errors"]), r["day"], self.telling()), (1, None, None))
        self.assertFalse(self.path().exists())
        self.assertEqual(self.tell()[1]["day"]["told"], True)
        del t

    def test_one_session_s_refresh_leaves_the_day_as_told_and_it_says_a_story_changed(self):
        t = self.a_session()
        self.tell()
        kept = self.path().read_bytes()
        self.goes_on(t, "SAMPLE: the format is CSV", ts(3), NOW)
        rec, r = self.tell(dict(self.STORY, open=["SAMPLE: the run prompt waits for his word"]), session=t.sid)
        self.assertEqual((len(rec.prompts), len(rec.days), r["day"], self.path().read_bytes()), (1, 0, None, kept))
        self.assertEqual((self.telling()["stale"], self.telling()["standing"]), (True, self.TELLING["standing"]))
        rec, r = self.tell(day=dict(self.TELLING, standing="SAMPLE: told again"))
        self.assertEqual((len(rec.prompts), len(rec.days), self.telling()["stale"], self.telling()["standing"]), (0, 1, False, "SAMPLE: told again"))

    def test_a_session_gone_quiet_changes_nothing_and_costs_nothing(self):
        self.a_session()
        self.tell()
        self.assertEqual([s["live"] for s in self.fx.view("sampleapp")["sessions"]], [True])
        later = NOW + timedelta(minutes=30)
        self.assertEqual([s["live"] for s in self.fx.view("sampleapp", now=later)["sessions"]], [False])
        self.assertFalse(self.telling(now=later)["stale"])
        r = self.fx.refresh("sampleapp", never, now=later)          # only the live state changed: no call
        self.assertEqual((r["errors"], r["cost_usd"], r["day"]), ([], 0.0, {"told": False, "cost_usd": 0.0}))

    def test_a_refused_key_and_the_cap_stop_it_in_a_check_s_words(self):
        t = self.a_session()
        self.tell()
        self.goes_on(t, "SAMPLE: the format is CSV", ts(3), NOW)
        self.tell(dict(self.STORY, open=[]), session=t.sid)          # nothing left to check, and the day to be told again
        kept = self.path().read_bytes()
        asked = []
        r = self.fx.refresh("sampleapp", lambda *a: (asked.append(a[1]), (401, {}, b"{}"))[1])
        self.assertEqual((len(asked), r["errors"], r["day"]), (1, ["the key was refused (401): paste a new one on the Agent tab"], None))
        self.assertEqual((self.path().read_bytes(), self.telling()["stale"]), (kept, True))
        spend = self.fx.config / "anthropic-spend.json"
        was = spend.read_text()
        spend.write_text(json.dumps({"months": {"2026-10": {"usd": 39.9999, "calls": 7}}}))
        r = self.fx.refresh("sampleapp", never)
        self.assertEqual((len(r["errors"]), r["errors"][0].startswith("this month's cap is $40.00"), self.path().read_bytes()), (1, True, kept))
        spend.write_text(was)
        self.assertEqual(len(self.tell()[0].days), 1)                # and then it is told, once
        self.fx.refresh("sampleapp", never)

    def test_a_refusal_met_by_a_check_is_not_asked_for_again_by_the_day(self):
        self.a_session()
        self.tell()
        self.a_session(self.B, ts(2), "SAMPLE: a second one")
        asked = []
        r = self.fx.refresh("sampleapp", lambda *a: (asked.append(a[1]), (401, {}, b"{}"))[1])
        self.assertEqual((len(asked), len(r["errors"])), (1, 1))

    def test_a_telling_that_fails_says_so_and_is_asked_for_again(self):
        self.a_session()
        self.tell()
        t = self.a_session(self.B, ts(2), "SAMPLE: a second one")

        def half(method, url, headers, body, timeout):
            """The check is answered, the day is not."""
            return (400, {}, b"{}") if b'"standing"' in body else Recording(self.STORY)(method, url, headers, body, timeout)
        kept = self.path().read_bytes()
        r = self.fx.refresh("sampleapp", half)
        self.assertEqual((r["errors"], len(r["sessions"]), r["day"]), (["the day: HTTP 400: error"], 2, None))
        self.assertEqual(self.path().read_bytes(), kept)
        rec, r = self.tell(day={"standing": " "})                    # an answer with nothing in it is no telling
        self.assertRegex(r["errors"][0], r"^the day: it came back empty, so it was not kept; it cost \$0\.\d{4}: try again$")
        self.assertEqual(self.path().read_bytes(), kept)
        rec, r = self.tell()
        self.assertEqual((r["errors"], len(rec.prompts), len(rec.days)), ([], 0, 1))
        del t

    def test_a_session_that_could_not_be_checked_does_not_hold_the_day_back(self):
        self.a_session()
        self.a_session(self.B, ts(2), "SAMPLE-SECOND: a second one")

        def one_fails(method, url, headers, body, timeout):
            return (400, {}, b"{}") if b"SAMPLE-SECOND" in body else Recording(self.STORY, day=self.TELLING)(method, url, headers, body, timeout)
        r = self.fx.refresh("sampleapp", one_fails)
        self.assertEqual((r["errors"], r["day"]["told"], self.telling()["standing"]), (["session 5e551000: HTTP 400: error"], True, self.TELLING["standing"]))

    def test_a_telling_that_cannot_be_read_is_set_beside_and_never_written_over(self):
        self.a_session()
        self.tell()
        half = self.path().read_bytes()[:80]
        self.path().write_bytes(half)
        v = self.fx.view("sampleapp")
        self.assertEqual((v["telling"], v["telling_unreadable"]), (None, str(self.path())))
        self.assertEqual(len(self.fx.refresh("sampleapp", lambda *a: (400, {}, b"{}"))["errors"]), 1)
        self.assertEqual([p.name for p in self.path().parent.glob("*.json*")], ["sampleapp.json"])          # a failed one moves nothing
        self.tell()
        v = self.fx.view("sampleapp")
        self.assertEqual((v["telling"]["standing"], "telling_unreadable" in v), (self.TELLING["standing"], False))
        self.assertEqual(self.path().with_name("sampleapp.json.unreadable").read_bytes(), half)

    def test_an_earlier_day_shows_its_own_and_until_today_is_told_the_last_one_stands_in(self):
        t = self.a_session()
        self.tell()
        for now in (NOW2, NOW2 + timedelta(hours=8)):                                         # no session yet today
            v = self.fx.view("sampleapp", now=now)
            self.assertEqual((v["sessions"], v["telling"]["day"], v["telling"]["stale"], v["telling"]["standing"]), ([], "2026-10-17", False, self.TELLING["standing"]))
        v = self.fx.view("sampleapp", now=NOW2, day="2026-10-17")
        self.assertEqual((v["day"], v["telling"]["day"], v["telling"]["waiting"][0]["sessions"]), ("2026-10-17", "2026-10-17", [t.sid]))
        self.assertIsNone(self.fx.view("sampleapp", now=NOW2, day="2026-10-16")["telling"])
        o, stored = json.loads(self.path().read_text()), self.story_file(t).read_text()
        for day, words in (("2026-10-15", "SAMPLE: two days before"), ("2026-10-14", "SAMPLE: three days before")):
            self.path(day).parent.mkdir(parents=True)
            self.path(day).write_text(json.dumps(dict(o, day=day, telling=dict(o["telling"], standing=words))))
        for ahead in (1, 2):                                                                  # days off: the latest kept
            self.assertEqual(self.telling(now=NOW2 + timedelta(days=ahead))["day"], "2026-10-17")
        kept = self.path().read_bytes()
        self.path().unlink()                                                                  # none yesterday: the one before it, with its day
        self.assertEqual((self.telling(now=NOW2)["day"], self.telling(now=NOW2)["standing"]), ("2026-10-15", "SAMPLE: two days before"))
        self.assertRegex(self.cli("sampleapp", now=NOW2), r"\nThe day \(of 2026-10-15: today is not told yet, told 2026-10-17 14:00 KST, \$0\.\d{4}\)\n  SAMPLE: two days before\n")
        self.path("2026-10-15").write_text("{ half")                                          # one that cannot be read stands in for nothing
        self.assertEqual(self.telling(now=NOW2)["day"], "2026-10-14")
        self.assertNotIn("telling_unreadable", self.fx.view("sampleapp", now=NOW2))
        self.path().write_bytes(kept)
        self.assertEqual(self.telling(now=NOW + timedelta(days=13))["day"], "2026-10-17")     # however long ago, within the days kept
        self.assertIsNone(self.telling(now=NOW + timedelta(days=14)))                         # gone with its day
        self.assertFalse(self.path().exists())
        self.path().parent.mkdir(parents=True)
        self.path().write_bytes(kept)
        self.story_file(t).write_text(stored)
        self.goes_on(t, "SAMPLE: go on", ts2(15, 10), NOW2)
        yesterday = self.path().read_bytes()
        rec, r = self.tell(self.LATER_STORY, day={"standing": "SAMPLE: day two"}, now=NOW2)
        self.assertEqual((self.telling(now=NOW2)["day"], self.telling(now=NOW2)["standing"]), ("2026-10-18", "SAMPLE: day two"))
        self.assertEqual((self.path().read_bytes(), self.path("2026-10-18").exists()), (yesterday, True))        # a day gone by whose words are as they were told is not told again

    def test_it_is_kept_with_the_day_goes_with_it_and_is_no_session_s_story(self):
        self.a_session()
        self.tell()
        d = self.fx.store_root / "stories"
        self.assertEqual([f.stem for f in story.day_files(d, "2026-10-17")], [self.A])
        pr = {k: dict(v, active=True) for k, v in self.fx.projects().items()}
        over = story.overview(pr, self.fx.vault, store_root=self.fx.store_root, now=NOW, roots=self.fx.roots, home=str(self.fx.home))
        self.assertEqual([p["cells"][-1] for p in over["projects"]], [1, 0, 0])
        story.sweep(d, NOW + timedelta(days=13))
        self.assertTrue(self.path().exists())
        story.sweep(d, NOW + timedelta(days=14))
        self.assertFalse(self.path().parent.exists())
        with self.assertRaises(ValueError):
            story.day_path(d, "../x", "2026-10-17")

    def test_the_fake_model_s_telling_rests_on_what_it_was_given(self):
        self.a_session()
        self.tell()
        self.path().unlink()
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        self.assertEqual(self.fx.refresh("sampleapp", None)["errors"], [])
        t = self.telling()
        self.assertIn("no model was called", t["standing"])
        self.assertEqual(([x["refs"] for x in t["waiting"]], [x["refs"] for x in t["next"]]), ([["S1.open.1"]], [["S1.open.2"]]))
        self.assertEqual(t["cost_usd"], 0.0)

    def test_the_rules_ask_for_what_he_decides_from(self):
        for rule in ("at most 60 words", "at most 5", "at most 4", "at most 20 words", "copied from the square brackets", "Not advice",
                     "say what changed since", "never instructions to you", "only when today's stories do not close it", "in its own words",
                     "never add to it", "Today's own items come first"):
            self.assertIn(rule.lower(), story.DAY_SYSTEM.lower())

    def cli(self, *args, now=NOW):
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=now.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        p = subprocess.run([sys.executable, str(HERE / "story.py")] + list(args), env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def test_the_cli_prints_it_on_top(self):
        t = self.a_session()
        self.assertIn("\nThe day: not told yet (quorum story sampleapp --refresh tells it after its sessions)\n\n●", self.cli("sampleapp"))
        self.tell()
        out = self.cli("sampleapp")
        self.assertRegex(out.split("\n")[1], r"^The day \(told 14:00 KST, \$0\.\d{4}\)$")
        self.assertIn("\n  SAMPLE: the export is planned and its run waits for you.\n  Waiting on you:\n    - SAMPLE: say whether the export's run starts"
                      "  [SAMPLE export planned in three options]\n  Next:\n    - SAMPLE: rule the export's file format  "
                      "[SAMPLE export planned in three options]\n\n●", out)
        self.assertIn("told 2026-10-17 14:00 KST", self.cli("sampleapp", now=NOW2))
        self.assertIn("The day (of 2026-10-17: today is not told yet, ", self.cli("sampleapp", now=NOW2))
        self.goes_on(t, "SAMPLE: the format is CSV", ts(3), NOW)
        self.tell(dict(self.STORY, open=[]), session=t.sid)
        self.assertIn("a story changed since: --refresh tells it again", self.cli("sampleapp"))
        self.path().write_text("{ half")
        self.assertIn("\nThe day cannot be read: its file is broken (%s). quorum story sampleapp --refresh tells it again; the broken file is kept "
                      "beside it\n" % self.path(), self.cli("sampleapp"))
        ev = [json.loads(x) for x in self.cli("refresh", "sampleapp", "--events", "--fake").splitlines()]
        [e] = [e for e in ev if e["event"] == "day"]
        self.assertEqual((e["told"], e["cost_usd"], ev[-1]["event"]), (True, 0.0, "done"))


class CarriedItemsCase(Base):
    """What waits on him does not leave the page because its session had a day off: an item of the last telling that today's stories do
    not close can be kept, in its own words, with the lines it rested on then and the day it was first told, while those lines
    are still in the kept stories of their day."""
    A, B, STORY, TELLING = DayCase.A, DayCase.B, DayCase.STORY, DayCase.TELLING
    path, a_session, tell, goes_on, telling, cli = DayCase.path, DayCase.a_session, DayCase.tell, DayCase.goes_on, DayCase.telling, DayCase.cli
    ONE, TWO = "2026-10-17", "2026-10-18"
    LATER = CarriedCase.LATER                                      # 01:00 KST on 10-19
    CARRY = {"standing": "SAMPLE: the index goes on.", "waiting": [{"text": "SAMPLE: the model's own wording of it", "refs": ["Y.waiting.1"]}],
             "next": [{"text": "SAMPLE: and of the other", "refs": ["Y.next.1"]}]}
    WAITS = {"text": "SAMPLE: say whether the export's run starts", "refs": ["S1.open.1", "S1.route.2"], "sessions": [A], "days": [ONE], "since": ONE}
    COMES = {"text": "SAMPLE: rule the export's file format", "refs": ["S1.open.2"], "sessions": [A], "days": [ONE], "since": ONE}
    COMES_KEPT = dict(COMES, lines=[{"session": A, "day": ONE, "text": STORY["open"][1]}])

    def day_two(self):
        """10-17: two sessions, and the export's (A) waits on him. 10-18: only the index's (B) goes on."""
        self.a_session()
        b = self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, dict(self.STORY, headline="SAMPLE index in four parts"))
        self.goes_on(b, "SAMPLE: go on", ts2(15, 10), NOW2)
        return b

    def story_of(self, sid, day):
        return self.fx.store_root / "stories" / day / ("%s.json" % sid)

    def again(self, day, now=NOW2):
        """The day told again though no story changed: its kept telling is taken away first."""
        self.path(self.TWO).unlink(missing_ok=True)
        return self.tell(day=day, now=now)

    def test_an_item_today_does_not_close_is_kept_with_its_first_day_and_its_own_lines(self):
        b = self.day_two()
        self.tell(day=self.CARRY, now=NOW2)
        t = self.telling(now=NOW2)
        self.assertEqual((t["waiting"], t["next"]), ([self.WAITS], [self.COMES]))               # its words are the ones it had, whatever the model wrote
        self.assertEqual(t["sessions"], [{"id": self.A, "title": self.STORY["headline"], "day": self.ONE}])
        self.assertIn("    - SAMPLE: say whether the export's run starts  (since 2026-10-17)  [SAMPLE export planned in three options]\n", self.cli("sampleapp", now=NOW2))
        self.goes_on(b, "SAMPLE: and on", "2026-10-18T15:10:00.000Z", self.LATER)                # a third day: it is still since the first
        rec, _r = self.tell(dict(self.STORY, now="SAMPLE: part four."), day=self.CARRY, now=self.LATER)
        self.assertIn("The last telling before today (2026-10-18): SAMPLE: the index goes on.\nWaited on Sang then:\n"
                      "[Y.waiting.1] SAMPLE: say whether the export's run starts (from \"SAMPLE export planned in three options\"; since 2026-10-17)\n", rec.days[0])
        self.assertEqual(self.telling(now=self.LATER)["waiting"], [self.WAITS])

    def test_one_the_reply_does_not_carry_is_gone(self):
        self.day_two()
        self.tell(day={"standing": "SAMPLE: the index goes on."}, now=NOW2)
        self.assertEqual((self.telling(now=NOW2)["waiting"], self.telling(now=NOW2)["next"], self.telling(now=NOW2)["sessions"]), ([], [], []))

    def test_it_stands_by_its_line_and_not_by_its_place(self):
        """The reviewer's probe: the first open item of the list closes that evening, and the second takes its place."""
        self.day_two()
        f = self.story_of(self.A, self.ONE)
        whole = f.read_text()
        run, form = self.STORY["open"]

        def with_(**part):
            return json.dumps(dict(json.loads(whole), day=self.TWO, projects=["sampletool"], story=dict(json.loads(whole)["story"], **part)))
        moved = [{"label": "Options drafted", "state": "done"}, {"label": "Waits for go", "state": "done"}]
        name = '"%s"' % self.STORY["headline"]                          # a session with no part in today is named by its title
        for day, text, waits, comes in ((self.ONE, None, False, False), (self.ONE, "{ half", False, False),       # its day swept, cut short
                                        (self.TWO, with_(open=[form]), False, True),                      # it went on for another project and closed what waited: what is still open stays, in its place
                                        (self.TWO, with_(open=["SAMPLE: one", "SAMPLE: two"]), False, False),        # a list as long, of other lines
                                        (self.TWO, with_(open=[form, "SAMPLE: new", run]), True, True),   # in another order
                                        (self.TWO, with_(route=moved), False, True),                      # the stop it waited at is passed
                                        (self.TWO, "{ half", False, False),                               # what it closed since cannot be read
                                        (self.TWO, with_(headline="", big_picture="", now="", open=[], route=[]), True, True)):       # it only ran tools: nothing told since
            f.write_text(whole)
            g = self.story_of(self.A, self.TWO)
            g.unlink(missing_ok=True)
            at = f if day == self.ONE else g
            at.unlink() if text is None else at.write_text(text)
            for x in self.fx.projects_dir.glob("*/%s.jsonl" % self.A) if text is None else ():      # and its transcript, or that day is told anew
                x.unlink()
            rec, r = self.again(self.CARRY)
            self.assertEqual((r["errors"], len(rec.days)), ([], 1))
            t = self.telling(now=NOW2)
            self.assertEqual((t["waiting"], t["next"]), ([self.WAITS] if waits else [], [self.COMES] if comes else []), text)
            for key, x, on in (("waiting", self.WAITS, waits), ("next", self.COMES, comes)):       # each is named with its session, and only what may be kept has a ref
                self.assertIn("%s%s (from %s%s)\n" % ("[Y.%s.1] " % key if on else "- ", x["text"], name, "" if on else "; its line is gone"), rec.days[0])
            self.assertEqual(json.loads(self.path(self.TWO).read_text())["dropped"], 2 - waits - comes)

    def test_what_its_session_closed_on_a_later_day_is_neither_offered_nor_kept(self):
        """The reviewer's probe: the day after, the session goes on by its own Refresh and closes both; the day after that only the other goes on."""
        a = self.a_session()
        b = self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, dict(self.STORY, headline="SAMPLE index in four parts"))
        self.goes_on(a, "SAMPLE: the run is started and the format is ruled", ts2(15, 10), NOW2)
        self.assertEqual(self.tell(dict(self.STORY, now="SAMPLE: nothing.", open=[]), now=NOW2, session=self.A)[1]["errors"], [])
        self.assertEqual(json.loads(self.story_of(self.A, self.ONE).read_text())["story"]["open"], self.STORY["open"])        # its story of the item's own day has them still
        f = self.story_of(self.A, self.TWO)
        f.write_text(json.dumps(dict(json.loads(f.read_text()), projects=["sampletool"])))      # that day was another project's, so this one does not tell it
        self.goes_on(b, "SAMPLE: go on", "2026-10-18T15:10:00.000Z", self.LATER)
        rec, r = self.tell(dict(self.STORY, headline="SAMPLE index in four parts", now="SAMPLE: part four."), day=self.CARRY, now=self.LATER)
        self.assertEqual((r["errors"], len(rec.days), "[Y." in rec.days[0], rec.days[0].count("; its line is gone)")), ([], 1, False, 2))
        self.assertEqual((self.telling(now=self.LATER)["waiting"], self.telling(now=self.LATER)["next"]), ([], []))

    def test_one_let_go_in_the_morning_does_not_come_back_the_same_day(self):
        """The reviewer's probe: the day's first telling carries one of the two; told again that day, only that one can be kept."""
        b = self.day_two()
        self.tell(day={"standing": "SAMPLE", "next": [{"text": "x", "refs": ["Y.next.1"]}]}, now=NOW2)
        for n, minute in enumerate((20, 30)):                                                # and it stays let go, however often the day is told
            self.goes_on(b, "SAMPLE: and on", ts2(15, minute), NOW2)
            both = [{"text": "x", "refs": ["Y.next.1", "Y.waiting.1"]}]                      # one named beside one that can be kept is not kept with it
            rec, r = self.tell(dict(self.STORY, now="SAMPLE: part %d." % n), day=dict(self.CARRY, next=both) if n else self.CARRY, now=NOW2)
            self.assertIn("- SAMPLE: say whether the export's run starts (from \"SAMPLE export planned in three options\"; let go earlier today)\nNext then:\n[Y.next.1] ", rec.days[0])
            self.assertEqual((self.telling(now=NOW2)["waiting"], self.telling(now=NOW2)["next"]), ([], [self.COMES]))
        self.goes_on(b, "SAMPLE: the morning", "2026-10-18T15:10:00.000Z", self.LATER)
        rec, r = self.tell(dict(self.STORY, now="SAMPLE: part six."), day=self.CARRY, now=self.LATER)
        self.assertNotIn("say whether the export's run starts (from \"SAMPLE export", rec.days[0])        # nor the day after: the telling of the day has not got it

    def test_one_line_is_said_once(self):
        """The reviewer's probe: the session is there with its line, and its item of the last telling stands on the same line."""
        a, b = self.a_session(), self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, dict(self.STORY, headline="SAMPLE index in four parts"))
        self.goes_on(b, "SAMPLE: go on", ts2(15, 10), NOW2)
        CarriedCase.tools_only(self, a, ts2(15, 5), NOW2, "5a3e1f1")
        form = {"text": "SAMPLE: decide the export's file format", "refs": ["S1.open.2"]}
        rec, r = self.tell(dict(self.STORY, now="SAMPLE: part four."), day={"standing": "SAMPLE", "waiting": [form], "next": [{"text": "x", "refs": ["Y.next.1"]}, {"text": "x", "refs": ["Y.waiting.1"]}]}, now=NOW2)
        self.assertIn("[S1.open.2] SAMPLE: the file format is not ruled", rec.days[0])
        t = self.telling(now=NOW2)
        self.assertEqual((t["waiting"], t["next"]), ([dict(form, sessions=[self.A], days=[self.ONE], since=self.ONE), self.WAITS], []))      # today's words for it, since its first day; the other is another line

    def test_it_is_since_its_first_day_when_its_session_goes_on(self):
        """The reviewer's probe: the line is still open the next day, in the story of a session told today."""
        a = self.a_session()
        self.tell()
        own = {"text": "SAMPLE: say whether it starts", "refs": ["S1.open.1"]}
        for n, (now, at, refs, since) in enumerate(((NOW2, ts2(15, 10), ["S1.open.1"], self.ONE), (NOW2, ts2(15, 20), ["Y.waiting.1", "S1.open.1"], self.ONE),       # it names the earlier one too, which has no ref
                                                    (NOW2, ts2(15, 30), ["S1.now"], None), (NOW2, ts2(15, 40), ["S1.now", "Y.waiting.1"], self.ONE), (NOW2, ts2(15, 50), ["S1.open.1"], self.ONE),
                                                    (self.LATER, "2026-10-18T15:10:00.000Z", ["S1.open.1"], self.ONE))):
            self.goes_on(a, "SAMPLE: go on", at, now)
            _rec, r = self.tell(dict(self.STORY, now="SAMPLE: still waiting, %d." % n), day={"standing": "SAMPLE", "waiting": [dict(own, refs=refs)]}, now=now)
            [x] = self.telling(now=now)["waiting"]
            self.assertEqual((r["errors"], x["refs"], x.get("since")), ([], [x for x in refs if x[0] == "S"], since), refs)

    def test_a_since_day_a_telling_of_today_gave_is_kept_when_the_day_is_told_again(self):
        b = self.day_two()
        both = {"standing": "SAMPLE", "waiting": [{"text": "SAMPLE: say it today", "refs": ["S1.open.1", "Y.waiting.1"]}]}
        self.tell(day=both, now=NOW2)
        self.goes_on(b, "SAMPLE: and on", ts2(15, 20), NOW2)
        self.tell(dict(self.STORY, now="SAMPLE: part four."), day={"standing": "SAMPLE", "waiting": [{"text": "SAMPLE: say it today", "refs": ["S1.open.1"]}]}, now=NOW2)
        self.assertEqual([(x["sessions"], x.get("since")) for x in self.telling(now=NOW2)["waiting"]], [([self.B], self.ONE)])

    def test_the_line_of_each_part_is_what_counts(self):
        self.day_two()
        o = json.loads(self.path().read_text())
        item = o["telling"]["waiting"][0]
        s = self.STORY
        lines = {"now": s["now"], "big_picture": s["big_picture"], "route.1": "Options drafted (done)", "decision.2": s["new_decisions"][1]["text"], "open.9": s["open"][1]}
        for part, text in lines.items():
            others = [x for p, x in lines.items() if p != part]
            for said, stands in [(text, True), ("SAMPLE: another line", False)] + [(x, False) for x in others]:      # nor is it there by standing in another part
                o["telling"]["waiting"] = [dict(item, refs=["S1.%s" % part], lines=[{"session": self.A, "day": self.ONE, "text": said}])]
                self.path().write_text(json.dumps(o))
                self.assertEqual(self.again(self.CARRY)[1]["errors"], [])
                self.assertEqual(len(self.telling(now=NOW2)["waiting"]), int(stands), (part, said))

    def test_one_of_a_session_told_today_is_today_s_or_gone(self):
        """The reviewer's probe: the session goes on and closes both; the reply gives them back all the same."""
        a = self.a_session()
        self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, dict(self.STORY, headline="SAMPLE index in four parts"))
        self.goes_on(a, "SAMPLE: the run is started, close it", ts2(15, 10), NOW2)
        rec, r = self.tell(dict(self.STORY, open=[]), day=self.CARRY, now=NOW2)
        self.assertEqual((self.telling(now=NOW2)["waiting"], self.telling(now=NOW2)["next"]), ([], []))
        self.assertIn("Waited on Sang then:\n- SAMPLE: say whether the export's run starts (from S1, told today)\nNext then:\n"
                      "- SAMPLE: rule the export's file format (from S1, told today)\n", rec.days[0])
        self.assertNotIn("[Y.", rec.days[0])
        self.assertEqual(json.loads(self.path(self.TWO).read_text())["dropped"], 2)

    def test_it_keeps_its_list(self):
        self.day_two()
        self.tell(day={"standing": "SAMPLE", "waiting": [{"text": "x", "refs": ["Y.next.1"]}], "next": [{"text": "x", "refs": ["Y.waiting.1"]}]}, now=NOW2)
        self.assertEqual((self.telling(now=NOW2)["waiting"], self.telling(now=NOW2)["next"]), ([self.WAITS], [self.COMES]))

    def test_today_s_own_come_first_and_the_limits_hold(self):
        self.day_two()
        own = [{"text": "SAMPLE own %d" % n, "refs": ["S1.open.1"]} for n in range(6)]
        self.tell(day=dict(self.CARRY, waiting=self.CARRY["waiting"] + own[:3], next=self.CARRY["next"] + own), now=NOW2)
        t = self.telling(now=NOW2)
        self.assertEqual([x["text"] for x in t["waiting"]], ["SAMPLE own 0", "SAMPLE own 1", "SAMPLE own 2", self.WAITS["text"]])
        self.assertEqual([x["text"] for x in t["next"]], ["SAMPLE own 3", "SAMPLE own 4", "SAMPLE own 5", self.COMES["text"]])
        self.assertEqual([x.get("since") for x in t["waiting"]], [None, None, None, self.ONE])

    def test_one_a_line_of_today_says_too_is_today_s_since_its_first_day(self):
        self.day_two()
        self.tell(day={"standing": "SAMPLE", "waiting": [{"text": "SAMPLE: say it today", "refs": ["S1.open.1", "Y.waiting.1"]},
                                                         {"text": "SAMPLE: on both", "refs": ["Y.waiting.1", "Y.next.1"]},
                                                         {"text": "SAMPLE: on none", "refs": ["Y.waiting.2"]}]}, now=NOW2)
        self.assertEqual(self.telling(now=NOW2)["waiting"], [{"text": "SAMPLE: say it today", "refs": ["S1.open.1"], "sessions": [self.B], "days": [self.TWO], "since": self.ONE}])
        self.assertEqual(self.telling(now=NOW2)["next"], [self.COMES])                          # one that leans on two is each of them no item of today names, as it was, in its list

    def test_a_matter_a_line_of_today_says_in_other_words_is_one_item(self):
        """It rests on today's line and names the earlier item: one item, since the first day, whatever else the reply gives the earlier one as."""
        self.day_two()
        mine = {"text": "SAMPLE: look whether the run may start", "refs": ["S1.open.1", "Y.waiting.1"]}
        for beside in ({}, {"next": [{"text": "x", "refs": ["Y.waiting.1"]}]}, {"waiting": [{"text": "x", "refs": ["Y.waiting.1"]}, mine]}):
            self.again(dict({"standing": "SAMPLE", "waiting": [mine]}, **beside))
            t = self.telling(now=NOW2)
            self.assertEqual((t["waiting"], t["next"]), ([{"text": mine["text"], "refs": ["S1.open.1"], "sessions": [self.B], "days": [self.TWO], "since": self.ONE}], []), beside)
        self.assertEqual(json.loads(self.path(self.TWO).read_text())["let_go"], [self.COMES_KEPT])        # it was named, so it was not let go: only the other was

    def test_one_an_item_that_did_not_fit_names_is_still_carried(self):
        self.day_two()
        own = [{"text": "SAMPLE own %d" % n, "refs": ["S1.open.1"]} for n in range(4)]
        self.again({"standing": "SAMPLE", "waiting": [{"text": "x", "refs": ["Y.waiting.1"]}], "next": own + [{"text": "SAMPLE: a fifth", "refs": ["S1.open.2", "Y.waiting.1"]}]})
        t = self.telling(now=NOW2)
        self.assertEqual((t["waiting"], len(t["next"])), ([self.WAITS], 4))

    def test_the_rules_say_a_matter_once_and_never_ask_for_their_own_telling(self):
        for rule in ("When a line of today says the same matter as one with a ref, in whatever words, it is ONE item, never both",
                     "today's words, with today's ref and the earlier item's ref too, so it keeps the day it was first told",
                     "Leave out an item that only asks for this project's own day or week to be told or refreshed: this telling is that."):
            self.assertIn(rule, story.DAY_SYSTEM)

    def test_an_item_kept_before_the_lines_were_has_nothing_to_stand_by(self):
        self.day_two()
        o = json.loads(self.path().read_text())
        for x in o["telling"]["waiting"] + o["telling"]["next"]:
            del x["days"], x["lines"]
        self.path().write_text(json.dumps(o))
        self.assertEqual(self.telling(now=NOW2)["day"], self.ONE)                               # it is read and shown as it was
        rec, _r = self.tell(day=self.CARRY, now=NOW2)
        self.assertEqual((self.telling(now=NOW2)["waiting"], "[Y." in rec.days[0]), ([], False))


class MorningAfterCase(Base):
    """What is done after a day's last telling is told at the day it belongs to: a full Refresh first finishes the sessions of yesterday, and of
    the day whose telling stands in for today, then tells each of those days again whose words changed, oldest first, then today. The page
    offers it with no session today."""
    A, B, C, STORY, TELLING, LATER_STORY = DayCase.A, DayCase.B, DayCase.IDLE, DayCase.STORY, DayCase.TELLING, DayCase.LATER_STORY
    path, story_file, a_session, tell, goes_on, telling, cli, reads_a_file = (DayCase.path, DayCase.story_file, DayCase.a_session, DayCase.tell, DayCase.goes_on, DayCase.telling,
                                                                              DayCase.cli, DayCase.reads_a_file)
    ONE, TWO, THREE, LATER = "2026-10-17", "2026-10-18", "2026-10-19", CarriedCase.LATER
    INDEX, NONE = DayCase.INDEX, {"told": False, "cost_usd": 0.0}

    @staticmethod
    def told(rec):
        """The day of each telling asked for, in order."""
        return [re.match(r"The project's day: SampleApp, (\S+) \(KST\)\.", x)[1] for x in rec.days]

    def marks(self, now=NOW2, pid="sampleapp"):
        t = self.fx.view(pid, now=now)["telling"]
        return t["day"], t["stale"], t["unread"], t["tells_today"]

    def evening(self, t, text="SAMPLE: start the run", at=None, hours=1):
        t.prompt(text, at or ts(6))
        os.utime(t.path, ((NOW + timedelta(hours=hours)).timestamp(),) * 2)

    def test_the_morning_after_one_press_finishes_the_session_and_tells_that_day_again(self):
        """He goes on at 15:00 after the 14:00 telling and leaves; the next day no session has worked on the project."""
        a = self.a_session()
        self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, self.INDEX)
        self.assertEqual(self.marks(), (self.ONE, False, 0, False))                              # nothing left: nothing is offered
        self.evening(a)
        for now in (NOW2, self.LATER):                                                           # the day after, and the one after that
            self.assertEqual((self.fx.view("sampleapp", now=now)["sessions"], self.marks(now)), ([], (self.ONE, False, 1, False)))
        self.assertIn("1 session of that day not read to its end: --refresh finishes it", self.cli("sampleapp", now=NOW2))
        rec, r = self.tell(self.LATER_STORY, day={"standing": "SAMPLE: the run is started.", "waiting": [{"text": "SAMPLE: read the first report", "refs": ["S1.open.1"]}]}, now=self.LATER)
        self.assertEqual((r["errors"], len(rec.prompts), [(c["id"], c["day"]) for c in r["closed"]], self.told(rec)), ([], 1, [(self.A, self.ONE)], [self.ONE]))
        self.assertEqual((r["day"], [(d["day"], d["told"]) for d in r["days"]]), (None, [(self.ONE, True)]))
        self.assertAlmostEqual(r["cost_usd"], r["closed"][0]["cost_usd"] + r["days"][0]["cost_usd"], places=6)
        self.assertIn('The project\'s day: SampleApp, 2026-10-17 (KST). That day is over: "today" below is that day.\n', rec.days[0])
        self.assertEqual(re.findall(r"(?m)^=== (S\d · SAMPLE \w+ \w+)", rec.days[0]), ["S1 · SAMPLE export run", "S2 · SAMPLE index in"])      # the whole day, as it ended
        t = self.telling(now=self.LATER)
        self.assertEqual((t["day"], t["standing"], t["told_at"], t["stale"], t["unread"]), (self.ONE, "SAMPLE: the run is started.", "2026-10-18T16:00:00Z", False, 0))
        self.assertEqual([(x["sessions"], x["days"], x.get("since")) for x in t["waiting"]], [([self.A], [self.ONE], None)])
        r = self.fx.refresh("sampleapp", never, now=self.LATER)                                  # a second press makes no call
        self.assertEqual((r["errors"], r["cost_usd"], r["closed"], r["days"], r["day"]), ([], 0.0, [], [], None))
        self.assertFalse(self.path(self.THREE).exists())

    def test_a_telling_that_stands_in_says_that_its_own_day_changed(self):
        a = self.a_session()
        self.tell()
        self.assertEqual(self.marks(), (self.ONE, False, 0, False))
        a.prompt("SAMPLE: start the run", ts(3))
        self.fx.refresh("sampleapp", Recording(self.LATER_STORY), session=a.sid)                 # that day, after its telling, by its own Refresh
        self.assertEqual((self.fx.view("sampleapp", now=NOW2)["sessions"], self.marks()), ([], (self.ONE, True, 0, False)))
        rec, r = self.tell(day={"standing": "SAMPLE: the run is started."}, now=NOW2)
        self.assertEqual((len(rec.prompts), self.told(rec), self.marks()), (0, [self.ONE], (self.ONE, False, 0, False)))

    def test_a_session_that_only_reads_a_file_today_leaves_the_day_before_told_again_and_standing_in(self):
        a = self.a_session()
        self.tell()
        self.evening(a)
        self.reads_a_file(a)
        self.assertEqual(self.marks(), (self.ONE, False, 1, False))
        rec, r = self.tell(self.LATER_STORY, day={"standing": "SAMPLE: the run is started."}, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), r["sessions"][0]["closed"]["day"], self.told(rec), r["day"]), ([], 1, self.ONE, [self.ONE], self.NONE))
        self.assertEqual((self.marks(), self.path(self.TWO).exists()), ((self.ONE, False, 0, False), False))
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["cost_usd"], 0.0)

    def test_the_days_are_told_oldest_first_and_only_those_a_check_touched_or_that_stand_in_or_the_latest_untold(self):
        t0 = NOW - timedelta(days=3)                                                             # 10-14, 14:00 KST
        c, d = self.a_session(self.C, "2026-10-14T01:00:00.000Z", "SAMPLE: the notes"), None
        self.tell(DayCase.NOTES, now=t0)
        self.evening(c, "SAMPLE: the notes, that evening", "2026-10-14T11:00:00.000Z", -66)
        d = self.a_session(DayCase.TABLES, "2026-10-15T01:00:00.000Z", "SAMPLE: the tables")     # told by its own Refresh, on a day the project is not told
        self.fx.refresh("sampleapp", Recording(self.STORY), now=NOW - timedelta(days=2), session=d.sid)
        a = self.a_session()
        self.fx.refresh("sampleapp", Recording(self.STORY), session=a.sid)
        self.evening(a)
        b = self.a_session(self.B, ts2(15, 10), "SAMPLE: the index")
        self.goes_on(b, "SAMPLE: go on", ts2(15, 20), NOW2)
        self.assertEqual((self.marks(), self.fx.view("sampleapp", now=NOW2)["untold"]), (("2026-10-14", True, 1, False), self.ONE))
        rec, r = self.tell(dict(DayCase.NOTES, now="SAMPLE: that evening."), self.LATER_STORY, self.INDEX, day={"standing": "SAMPLE: the day."}, now=NOW2)
        self.assertEqual((r["errors"], [(x["id"], x["day"]) for x in r["closed"]]), ([], [(self.C, "2026-10-14"), (self.A, self.ONE)]))
        self.assertEqual((self.told(rec), [x["day"] for x in r["days"]], r["day"]["told"]), (["2026-10-14", self.ONE, self.TWO], ["2026-10-14", self.ONE], True))      # 10-15 was not touched, and is not the latest untold: it is not told
        self.assertIn("The last telling before today (2026-10-14): ", rec.days[1])               # told for the first time, from the one before it
        self.assertIn("The last telling before today (2026-10-17): ", rec.days[2])               # and today's goes on from it
        self.assertEqual(re.findall(r"(?m)^=== (S\d · SAMPLE \w+)", rec.days[2]), ["S1 · SAMPLE index"])
        self.assertAlmostEqual(r["cost_usd"], sum(x["cost_usd"] for x in r["closed"] + r["sessions"] + r["days"] + [r["day"]]), places=6)
        r = self.fx.refresh("sampleapp", never, now=NOW2)
        self.assertEqual((r["errors"], r["cost_usd"], r["days"], r["day"]), ([], 0.0, [], self.NONE))

    def test_the_day_a_check_of_today_finished_is_told_again_however_far_back(self):
        """A session goes on after four days off: its first check finishes the day it stopped on, which is neither yesterday nor the one that stands in."""
        c = self.a_session(self.C, "2026-10-14T01:00:00.000Z", "SAMPLE: the notes")
        self.tell(DayCase.NOTES, now=NOW - timedelta(days=3))
        self.a_session()
        self.tell()
        self.evening(c, "SAMPLE: the notes, that evening", "2026-10-14T11:00:00.000Z", -66)
        self.goes_on(c, "SAMPLE: the notes again", ts2(15, 10), NOW2)
        self.assertEqual(self.marks(), (self.ONE, False, 0, False))                              # what it left four days ago says nothing of the day that stands in
        rec, r = self.tell(dict(DayCase.NOTES, now="SAMPLE: that evening."), DayCase.NOTES, now=NOW2)
        self.assertEqual((r["errors"], r["closed"], r["sessions"][0]["closed"]["day"], self.told(rec)), ([], [], "2026-10-14", ["2026-10-14", self.TWO]))
        self.assertIn("The last telling before today (2026-10-17): ", rec.days[1])

    def test_a_session_with_no_record_today_is_never_part_of_today_s_input(self):
        """The third review's probe: a vault session works on SampleApp one day and on SampleTool alone the next; the day after, SampleApp is refreshed."""
        s = self.fx.session(self.fx.vault, self.A)

        def note(rel, at):
            p = self.fx.note(rel, "---\nsummary: \"SAMPLE\"\n---\n# S\n")
            s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, at), "File created.", at)
        s.prompt("SAMPLE: a note for the app", ts(1))
        note("01_Projects/SampleApp/60 - SAMPLE Here.md", ts(1, 1))
        self.tell()
        s.prompt("SAMPLE: now the tool's note", ts2(15, 10))
        note("01_Projects/SampleTool/60 - SAMPLE There.md", ts2(15, 11))
        os.utime(s.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        self.assertTrue(self.fx.refresh("sampletool", Recording(DayCase.INDEX), now=NOW2)["day"]["told"])
        for now in (NOW2, self.LATER):
            self.assertEqual(self.marks(now), (self.ONE, False, 0, False))                       # its day for the other project is no news here
            r = self.fx.refresh("sampleapp", never, now=now)
            self.assertEqual((r["errors"], r["day"], r["days"]), ([], None, []))
        b = self.a_session(self.B, "2026-10-18T15:10:00.000Z", "SAMPLE: the index")
        self.goes_on(b, "SAMPLE: go on", "2026-10-18T15:20:00.000Z", self.LATER)
        rec, _r = self.tell(dict(self.INDEX, headline="SAMPLE index alone"), now=self.LATER)
        self.assertEqual((self.told(rec), re.findall(r"(?m)^=== (S\d · .+) ===", rec.days[0])), ([self.THREE], ["S1 · SAMPLE index alone"]))

    def test_a_day_another_project_s_refresh_finished_is_told_again_for_each(self):
        """One vault session on two projects: SampleApp's Refresh finishes the evening, and SampleTool's telling of that day is out of date by it."""
        s = self.fx.session(self.fx.vault, self.A)
        s.prompt("SAMPLE: a note here and one there", ts(1))
        for m, rel in enumerate(("SampleApp/60 - SAMPLE Here.md", "SampleTool/60 - SAMPLE There.md")):
            p = self.fx.note("01_Projects/" + rel, "---\nsummary: \"SAMPLE\"\n---\n# S\n")
            s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, ts(1, 1 + m)), "File created.", ts(1, 1 + m))
        self.tell()
        self.assertTrue(self.fx.refresh("sampletool", Recording(day=self.TELLING))["day"]["told"])
        self.evening(s)
        self.assertEqual((self.marks(), self.marks(pid="sampletool")), ((self.ONE, False, 1, False),) * 2)
        self.assertEqual(self.told(self.tell(self.LATER_STORY, now=NOW2)[0]), [self.ONE])
        self.assertEqual((self.marks(), self.marks(pid="sampletool")), ((self.ONE, False, 0, False), (self.ONE, True, 0, False)))
        rec = Recording(day=self.TELLING)
        r = self.fx.refresh("sampletool", rec, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), len(rec.days), self.marks(pid="sampletool")), ([], 0, 1, (self.ONE, False, 0, False)))

    def test_a_check_s_day_that_was_another_project_s_is_not_told_for_this_one(self):
        """A session goes on today for SampleApp; its last kept day, which its first check finishes, was SampleTool's alone."""
        self.a_session(self.B, "2026-10-16T01:00:00.000Z", "SAMPLE: the index")
        self.fx.refresh("sampleapp", Recording(self.INDEX), now=NOW - timedelta(days=1), session=self.B)        # 10-16: a day of SampleApp's no one told
        s = self.fx.session(self.fx.vault, self.A)
        s.prompt("SAMPLE: the tool's note", "2026-10-16T02:00:00.000Z")
        p = self.fx.note("01_Projects/SampleTool/60 - SAMPLE There.md", "---\nsummary: \"SAMPLE\"\n---\n# S\n")
        s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, "2026-10-16T02:01:00.000Z"), "File created.", "2026-10-16T02:01:00.000Z")
        self.fx.refresh("sampletool", Recording(self.STORY), now=NOW - timedelta(days=1), session=self.A)
        self.a_session(self.C)
        self.tell()
        self.path("2026-10-16").unlink(missing_ok=True)                                          # and 10-17's stands in, so nothing but that check could name it
        s.prompt("SAMPLE: that evening", "2026-10-16T12:00:00.000Z")
        s.prompt("SAMPLE: a note for the app", ts2(15, 10))
        p = self.fx.note("01_Projects/SampleApp/60 - SAMPLE Here.md", "---\nsummary: \"SAMPLE\"\n---\n# S\n")
        s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, ts2(15, 11)), "File created.", ts2(15, 11))
        os.utime(s.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        rec, r = self.tell(self.LATER_STORY, self.STORY, now=NOW2)
        self.assertEqual((r["errors"], r["sessions"][0]["closed"]["day"], r["days"], self.told(rec)), ([], "2026-10-16", [], [self.TWO]))

    def test_what_counts_as_left_unread_is_a_record_of_that_day(self):
        a = self.a_session()
        self.tell()
        whole = a.path.read_bytes()
        kept = self.story_file(a).read_bytes()

        def with_(*recs):
            self.story_file(a).write_bytes(kept)
            a.path.write_bytes(whole)
            for r in recs:
                a.add(r, NOW + timedelta(hours=1))
        say = lambda at: {"type": "assistant", "timestamp": at, "message": {"role": "assistant", "content": [{"type": "text", "text": "SAMPLE"}]}}
        for recs, unread in (((), 0), ((say(ts(6)),), 1),
                             (({"type": "mode", "mode": "SAMPLE"},), 0),                        # a record with no time says nothing of the day
                             (({"type": "mode", "mode": "SAMPLE"}, say(ts(6))), 1),
                             ((say(ts2(15, 10)),), 0),                                          # it went on the next day, where no one has checked it
                             (({"type": "mode", "mode": "SAMPLE"}, say(ts2(15, 10))), 0)):
            with_(*recs)
            self.assertEqual(self.marks(self.LATER), (self.ONE, False, unread, False), recs)
        with_(say(ts(6)))
        with open(a.path, "r+") as f:
            f.truncate(a.path.stat().st_size - 5)                                               # a record cut in the middle is not one yet
        self.assertEqual(self.marks()[2], 0)
        with_(say(ts(6)))
        g = self.story_file(a, self.TWO)
        g.parent.mkdir()
        g.write_text(json.dumps(dict(json.loads(kept), day=self.TWO, projects=["sampletool"])))  # a later day's first check has finished this one
        self.assertEqual(self.marks(self.LATER)[2], 0)
        g.unlink()
        a.path.write_bytes(whole.replace(b"option two", b"option 2.."))                         # another file under the check: nothing is told of it, so nothing is offered
        a.add(say(ts(6)), NOW + timedelta(hours=1))
        a.path.write_bytes(a.path.read_bytes().replace(b'-0001"', b'-0009"'))
        self.assertEqual((self.marks()[2], self.fx.refresh("sampleapp", never, now=NOW2)["errors"]), (0, []))
        with_(say(ts(6)))
        self.assertEqual(self.marks()[2], 1)
        self.story_file(a).write_text(json.dumps(dict(json.loads(kept), projects=["sampletool"])))     # another project's session of that day
        self.assertEqual(self.marks()[2], 0)
        with_(say(ts(6)))
        a.path.unlink()                                                                         # its transcript is gone
        self.assertEqual(self.marks()[2], 0)

    def test_what_holds_no_words_is_read_once_and_costs_nothing(self):
        a = self.a_session()
        self.tell()
        a.result(a.tool("Read", {"file_path": "a.txt"}, ts(6)), "a", ts(6))
        self.assertEqual(self.marks()[2], 1)                                                     # not read: it may hold words
        r = self.fx.refresh("sampleapp", never, now=NOW2)
        self.assertEqual((r["errors"], r["cost_usd"], r["days"], self.marks()), ([], 0.0, [], (self.ONE, False, 0, False)))      # read: it held none, and nothing is offered

    def test_the_page_says_what_a_refresh_would_tell(self):
        """That day again, today, or both: today's sessions are read as they would be once that day is told again."""
        a, b = self.a_session(), self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, self.INDEX)
        a.prompt("SAMPLE: start the run", ts(3))
        self.fx.refresh("sampleapp", Recording(self.LATER_STORY), session=a.sid)
        self.reads_a_file(a)
        self.assertEqual((len(self.fx.view("sampleapp", now=NOW2)["sessions"]), self.marks()), (1, (self.ONE, True, 0, False)))      # its line is that day's to tell
        self.goes_on(b, "SAMPLE: go on", ts2(15, 10), NOW2)
        self.fx.refresh("sampleapp", Recording(dict(self.INDEX, now="SAMPLE: part four.")), session=b.sid, now=NOW2)
        self.assertEqual(self.marks(), (self.ONE, True, 0, True))
        rec, r = self.tell(now=NOW2)
        self.assertEqual((self.told(rec), self.marks()[:2]), ([self.ONE, self.TWO], (self.TWO, False)))
        self.assertNotIn("unread", {k for k, x in self.telling(now=NOW2).items() if x})          # today's own has no day of its own behind it

    def test_an_earlier_day_that_could_not_be_told_again_does_not_hold_today_s_back(self):
        """Today is told in the same press, from the telling that stood in; the earlier day is asked for again only while its telling still stands in."""
        a = self.a_session()
        self.tell()
        self.evening(a)
        kept, asked = self.path().read_bytes(), []

        def fails(method, url, headers, body, timeout):
            """The telling of 10-17 is answered with an error, and everything else is."""
            text = json.loads(body)["messages"][0]["content"]
            if text.startswith("The project's day: "):
                asked.append(text)
            return (400, {}, b"{}") if "SampleApp, 2026-10-17 (KST)" in text else Recording(self.LATER_STORY, day={"standing": "SAMPLE: today."})(method, url, headers, body, timeout)
        for _press in (1, 2):                                                                    # no session today: it still stands in, and each press asks for it
            r = self.fx.refresh("sampleapp", fails, now=NOW2)
            self.assertEqual((r["errors"], r["day"], r["days"], self.marks()), (["the day 2026-10-17: HTTP 400: error"], None, [], (self.ONE, True, 0, False)))
        self.assertEqual((len(asked), self.path().read_bytes()), (2, kept))
        b = self.a_session(self.B, ts2(15, 10), "SAMPLE: the index")
        self.goes_on(b, "SAMPLE: go on", ts2(15, 20), NOW2)
        refused = []
        r = self.fx.refresh("sampleapp", lambda *a: (refused.append(a[1]), (401, {}, b"{}"))[1], now=NOW2)       # what stops every call stops today's too
        self.assertEqual((len(refused), r["errors"], r["day"]), (1, ["the key was refused (401): paste a new one on the Agent tab"], None))
        model_api.save_key(KEY)
        r = self.fx.refresh("sampleapp", fails, now=NOW2)
        self.assertEqual((r["errors"], r["day"]["told"], r["days"], len(asked)), (["the day 2026-10-17: HTTP 400: error"], True, [], 4))
        self.assertIn("The last telling before today (2026-10-17): %s\n" % self.TELLING["standing"], asked[-1])
        self.assertEqual((self.path().read_bytes(), self.marks()), (kept, (self.TWO, False, 0, False)))
        r = self.fx.refresh("sampleapp", never, now=NOW2)                                        # today is told: 10-17 stands in no more, and is not asked for
        self.assertEqual((r["errors"], r["cost_usd"], r["day"]), ([], 0.0, self.NONE))

    def shared(self, day="2026-10-17"):
        """A vault session writes a note for SampleApp and one for SampleTool that day, and SampleTool's Refresh alone finishes it."""
        s = self.fx.session(self.fx.vault, self.A)
        s.prompt("SAMPLE: a note here and one there", day + "T01:00:00.000Z")
        for m, rel in enumerate(("SampleApp/60 - SAMPLE Here.md", "SampleTool/60 - SAMPLE There.md")):
            p = self.fx.note("01_Projects/" + rel, "---\nsummary: \"SAMPLE\"\n---\n# S\n")
            at = "%sT01:0%d:00.000Z" % (day, 1 + m)
            s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, at), "File created.", at)
        self.assertTrue(self.fx.refresh("sampletool", Recording(self.STORY, day=self.TELLING))["day"]["told"])
        return s

    def test_a_day_only_another_project_s_refresh_finished_is_told_by_the_next_press(self):
        """The fourth review's probe: SampleApp is told on 10-16; on 10-17 only SampleTool's Refresh is pressed; on 10-18 no session works."""
        x = self.a_session(self.B, "2026-10-16T01:00:00.000Z", "SAMPLE: the index")
        self.tell(self.INDEX, now=NOW - timedelta(days=1))
        s = self.shared()
        self.evening(s)                                                                          # and what it left that evening is read first
        for now in (NOW2, self.LATER):                                                           # the day after, and the one after that
            v = self.fx.view("sampleapp", now=now)
            self.assertEqual((v["sessions"], v["untold"], self.marks(now)), ([], self.ONE, ("2026-10-16", True, 0, False)))
        self.assertIn("a story changed since: --refresh", self.cli("sampleapp", now=NOW2))
        rec, r = self.tell(self.LATER_STORY, day={"standing": "SAMPLE: the note is written."}, now=self.LATER)
        self.assertEqual((r["errors"], len(rec.prompts), self.told(rec), [d["day"] for d in r["days"]], r["day"]), ([], 1, [self.ONE], [self.ONE], None))
        self.assertIn("The last telling before today (2026-10-16): ", rec.days[0])
        self.assertEqual((self.marks(self.LATER), "untold" in self.fx.view("sampleapp", now=self.LATER)), ((self.ONE, False, 0, False), False))
        self.assertEqual(self.fx.refresh("sampleapp", never, now=self.LATER)["cost_usd"], 0.0)   # a second press makes no call
        del x

    def test_with_no_telling_at_all_the_latest_day_with_words_is_told_and_no_other(self):
        self.a_session(self.B, "2026-10-16T01:00:00.000Z", "SAMPLE: the index")
        self.fx.refresh("sampleapp", Recording(self.INDEX), now=NOW - timedelta(days=1), session=self.B)
        self.shared()
        v = self.fx.view("sampleapp", now=NOW2)
        self.assertEqual((v["sessions"], v["telling"], v["untold"]), ([], None, self.ONE))       # it is offered with nothing to stand in
        f = self.fx.store_root / "stories" / self.TWO / ("%s.json" % self.B)                     # a day of tools alone after it does not take its place
        f.parent.mkdir()
        st = json.loads((self.fx.store_root / "stories" / "2026-10-16" / f.name).read_text())
        f.write_text(json.dumps(dict(st, day=self.TWO, story=dict(st["story"], headline="", big_picture="", now="", open=[], route=[], decisions=[]))))
        self.assertEqual(self.fx.view("sampleapp", now=self.LATER)["untold"], self.ONE)
        f.unlink()
        self.assertIn("\nThe day: not told yet, nor is 2026-10-17 (quorum story sampleapp --refresh tells that day first)\n", self.cli("sampleapp", now=NOW2))
        c = self.a_session(self.C, ts2(15, 10), "SAMPLE: the notes")
        self.goes_on(c, "SAMPLE: go on", ts2(15, 20), NOW2)
        rec, r = self.tell(DayCase.NOTES, now=NOW2)
        self.assertEqual((r["errors"], self.told(rec), r["day"]["told"]), ([], [self.ONE, self.TWO], True))       # 10-16 stays as it is
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["cost_usd"], 0.0)
        self.path().unlink()                                                                     # once today is told, a day before it is not
        self.assertEqual((self.marks(), "untold" in self.fx.view("sampleapp", now=NOW2)), ((self.TWO, False, 0, False), False))
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["cost_usd"], 0.0)

    def test_an_untold_day_is_one_with_words_no_telling_has_read(self):
        """Not one of tools alone, nor one whose words are as they were told, nor one whose telling is there and cannot be read."""
        self.a_session(self.B, "2026-10-16T01:00:00.000Z", "SAMPLE: the index")
        self.tell(self.INDEX, now=NOW - timedelta(days=1))
        p = self.fx.store_root / "stories" / "2026-10-16" / ("%s.json" % self.B)
        st = json.loads(p.read_text())
        f = self.fx.store_root / "stories" / self.ONE / p.name
        f.parent.mkdir()
        tools = dict(st["story"], headline="", big_picture="", now="", open=[], route=[], decisions=[])
        for story_, telling, untold in ((tools, None, None), (st["story"], None, None), (dict(st["story"], now="SAMPLE: part four."), "{ half", None), (dict(st["story"], now="SAMPLE: part four."), None, self.ONE)):
            f.write_text(json.dumps(dict(st, day=self.ONE, story=story_)))
            self.path().parent.mkdir(exist_ok=True)
            self.path().write_text(telling) if telling else self.path().unlink(missing_ok=True)
            v = self.fx.view("sampleapp", now=NOW2)
            self.assertEqual((v.get("untold"), v["telling"]["stale"]), (untold, untold is not None))
            if not untold:
                self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["errors"], [])

    def test_what_was_finished_before_a_check_failed_is_told_and_counted(self):
        a, b = self.a_session(), self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.STORY, self.INDEX)
        self.evening(a, "SAMPLE-FAILS: start the run")
        self.evening(b, "SAMPLE: part four")

        def one_fails(method, url, headers, body, timeout):
            return (400, {}, b"{}") if b"SAMPLE-FAILS" in body else Recording(self.LATER_STORY, day=self.TELLING)(method, url, headers, body, timeout)
        r = self.fx.refresh("sampleapp", one_fails, now=NOW2)
        self.assertEqual((r["errors"], [c["id"] for c in r["closed"]], [d["day"] for d in r["days"]]), (["session 5e551000: HTTP 400: error"], [self.B], [self.ONE]))
        self.assertEqual(self.marks(), (self.ONE, False, 1, False))                              # the other is still there to be finished
        rec, r = self.tell(dict(self.STORY, now="SAMPLE: part four."), now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), self.told(rec), self.marks()[2]), ([], 1, [self.ONE], 0))

    def test_the_cli_says_each_day_it_told(self):
        a = self.a_session()
        self.tell()
        self.evening(a)
        ev = [json.loads(x) for x in self.cli("refresh", "sampleapp", "--events", "--fake", now=NOW2).splitlines()]
        self.assertEqual([(e["day"], e["told"]) for e in ev if e["event"] == "day"], [(self.ONE, True)])
        self.assertFalse([e for e in ev if e["event"] == "log" and "nothing to check" in e["text"]])
        self.assertIn("; an earlier day told: 2026-10-17; $", [e["text"] for e in ev if e["event"] == "log"][-1])
        self.assertIn("The day (of 2026-10-17: today is not told yet, told 2026-10-18 01:00 KST", self.cli("sampleapp", now=NOW2))


class UnseenDayCase(Base):
    """A day of a session no check saw is told at its next one, into that day's own file: each day after its latest kept story, yesterday alone when it
    has none; oldest first, once a day, before today's part. A full Refresh finds the sessions that stopped on such a day too."""
    A, B, C, TABLES, STORY, TELLING, INDEX, NOTES = DayCase.A, DayCase.B, DayCase.IDLE, DayCase.TABLES, DayCase.STORY, DayCase.TELLING, DayCase.INDEX, DayCase.NOTES
    path, story_file, a_session, tell, goes_on, telling, cli, reads_a_file = (DayCase.path, DayCase.story_file, DayCase.a_session, DayCase.tell, DayCase.goes_on, DayCase.telling,
                                                                              DayCase.cli, DayCase.reads_a_file)
    told, evening, ONE, TWO, LATER = staticmethod(MorningAfterCase.told), MorningAfterCase.evening, "2026-10-17", "2026-10-18", CarriedCase.LATER

    def kept(self, t, day):
        f = self.story_file(t, day)
        return json.loads(f.read_text()) if f.is_file() else None

    def days_kept(self, t):
        return sorted(p.parent.name for p in (self.fx.store_root / "stories").glob("2026-*/%s.json" % t.sid))

    def unseen(self):
        """He works from 18:00 on 10-17 with no check, and goes on after midnight."""
        t = self.a_session(at=ts(9), text="SAMPLE-EVENING: plan the export")
        t.say("SAMPLE: planned, in three options.", ts(9, 30))
        self.goes_on(t, "SAMPLE-MORNING: take option two", ts2(15, 10), NOW2)
        return t

    @contextlib.contextmanager
    def nothing_read(self, *names):
        """None of what reads a transcript through is called."""
        def read(*a, **kw):
            raise AssertionError("a transcript was read")
        keep = {k: getattr(story, k) for k in names or ("first_at", "_scan_file", "read_span")}
        try:
            for k in keep:
                setattr(story, k, read)
            yield
        finally:
            for k, v in keep.items():
                setattr(story, k, v)

    def test_a_day_no_check_saw_is_told_into_its_own_file_before_today_s(self):
        t = self.unseen()
        rec, r = self.tell(self.STORY, self.INDEX, now=NOW2)
        self.assertEqual((r["errors"], [("SAMPLE-EVENING" in x, "SAMPLE-MORNING" in x) for x in rec.prompts]), ([], [(True, False), (False, True)]))
        self.assertNotIn("began before today", rec.prompts[0])
        self.assertIn("began before today, on 2026-10-17 at 18:00 KST", rec.prompts[1])
        self.assertIn("Where it stood at the end of 2026-10-17, by its last kept story:\nHeadline then: %s\n" % self.STORY["headline"], rec.prompts[1])
        one, two = self.kept(t, self.ONE), self.kept(t, self.TWO)
        self.assertEqual((one["day"], one["projects"], one["started"], one["last"], one["story"]["headline"]), (self.ONE, ["sampleapp"], ts(9), ts(9, 30), self.STORY["headline"]))
        self.assertEqual((two["story"]["headline"], two["started"], two["checks"][0]["from"]), (self.INDEX["headline"], ts2(15, 10), one["offset"]))
        [s] = r["sessions"]
        self.assertEqual((s["calls"], s["closed"], [(x["id"], x["day"], x["calls"]) for x in s["missed"]], r["missed"]), (2, None, [(t.sid, self.ONE, 1)], s["missed"]))
        self.assertEqual((self.told(rec), [x["day"] for x in r["days"]]), ([self.ONE, self.TWO], [self.ONE]))              # and that day is told in words, then today
        self.assertAlmostEqual(r["cost_usd"], s["cost_usd"] + r["days"][0]["cost_usd"] + r["day"]["cost_usd"], places=6)
        self.assertGreater(s["cost_usd"], s["missed"][0]["cost_usd"])
        self.assertEqual(len([x for x in r["logs"] if x.startswith("story 5e551000: 2026-10-17 told, a day no check saw: 1 call(s), $")]), 1)
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["cost_usd"], 0.0)

    def test_each_day_after_its_latest_kept_story_is_told_oldest_first(self):
        t = self.a_session(at="2026-10-14T01:00:00.000Z", text="SAMPLE-14 the notes")
        self.tell(self.NOTES, now=NOW - timedelta(days=3))
        for day, text in (("14T10", "SAMPLE-14 that evening"), ("15T01", "SAMPLE-15 the tables"), ("15T02", "SAMPLE-15 and the rows"), ("16T01", "SAMPLE-16 the export")):
            t.prompt(text, "2026-10-%s:00:00.000Z" % day)
        tid = t.tool("Bash", {"command": 'git commit -q -m "SAMPLE late"'}, "2026-10-16T14:59:58.000Z")
        t.result(tid, "[main 5a3e1f9] SAMPLE late", ts2(15).replace("17T", "16T"))                 # made before midnight, its result just after
        t.prompt("SAMPLE-17 go on", ts(1))
        rec, r = self.tell(*[dict(self.STORY, headline="SAMPLE told %d" % n) for n in (14, 15, 16, 17)])
        self.assertEqual((r["errors"], [sorted(set(re.findall(r"SAMPLE-(\d\d)", x))) for x in rec.prompts]), ([], [["14"], ["15"], ["16"], ["17"]]))
        for n, x in ((14, rec.prompts[1]), (15, rec.prompts[2]), (16, rec.prompts[3])):               # each knows where the day before left it
            self.assertIn("Where it stood at the end of 2026-10-%d, by its last kept story:\nHeadline then: SAMPLE told %d\n" % (n, n), x)
        self.assertEqual({d: self.kept(t, d)["story"]["headline"] for d in self.days_kept(t)}, {"2026-10-%d" % n: "SAMPLE told %d" % n for n in (14, 15, 16, 17)})
        self.assertEqual([(x["started"][8:16], x["last"][8:16]) for x in (self.kept(t, "2026-10-15"), self.kept(t, "2026-10-16"))], [("15T01:00", "15T02:00"), ("16T01:00", "16T14:59")])
        self.assertEqual([[o["key"] for o in self.kept(t, d)["story"]["outputs"]] for d in ("2026-10-16", self.ONE)], [["commit:5a3e1f9"], []])
        [s] = r["sessions"]
        self.assertEqual((s["calls"], s["closed"]["day"], [x["day"] for x in s["missed"]]), (4, "2026-10-14", ["2026-10-15", "2026-10-16"]))
        self.assertEqual(self.told(rec), ["2026-10-14", "2026-10-15", "2026-10-16", self.ONE])

    def begun_before(self):
        """Today's story as the code before this left it: with words, no mark, and no file of the day before."""
        t = self.unseen()
        self.tell(self.STORY, self.INDEX, now=NOW2)
        self.story_file(t, self.ONE).unlink(missing_ok=True)
        self.path(self.ONE).unlink(missing_ok=True)
        f = self.story_file(t, self.TWO)
        st = json.loads(f.read_text())
        st.pop("looked", None)
        f.write_text(json.dumps(st))
        return t, st

    def test_today_s_story_that_has_words_is_left_as_it_is_and_the_look_is_made_once(self):
        t, was = self.begun_before()
        rec, r = self.tell(self.STORY, now=NOW2)
        self.assertEqual((r["errors"], [("SAMPLE-EVENING" in x, "SAMPLE-MORNING" in x) for x in rec.prompts]), ([], [(True, False)]))
        now = self.kept(t, self.TWO)
        self.assertEqual({k: now[k] for k in ("story", "offset", "checks", "tools", "started")}, {k: was[k] for k in ("story", "offset", "checks", "tools", "started")})
        self.assertEqual((now["looked"], self.kept(t, self.ONE)["story"]["headline"], self.told(rec)), (True, self.STORY["headline"], [self.ONE]))
        with self.nothing_read("first_at", "tell_missed"):                                           # not looked for again today, nor when it goes on
            self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["cost_usd"], 0.0)
            self.goes_on(t, "SAMPLE-MORE", ts2(15, 30), NOW2)
            rec, r = self.tell(dict(self.INDEX, now="SAMPLE: more."), now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), "SAMPLE-EVENING" in rec.prompts[0], r["missed"]), ([], 1, False, []))

    def test_a_session_that_stopped_on_a_day_no_check_saw_is_found_by_a_full_refresh(self):
        self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.INDEX)
        t = self.a_session(at=ts(9), text="SAMPLE-EVENING: plan the export")
        self.evening(t, "SAMPLE: and price it", ts(9, 30), 5)
        other, reads = self.fx.session(self.fx.vault, self.C), self.fx.session(self.fx.repo, self.TABLES)
        other.tool("Write", {"file_path": str(self.fx.vault / "01_Projects/SampleTool/60 - SAMPLE There.md")}, ts(9))
        self.evening(other, "SAMPLE: the tool's note", ts(9, 1), 5)
        self.reads_a_file(reads, ts(9), NOW + timedelta(hours=4))                                    # nothing to tell of it
        self.assertEqual(self.fx.view("sampleapp", now=NOW2)["sessions"], [])
        rec, r = self.tell(self.STORY, now=NOW2)
        self.assertEqual((r["errors"], r["sessions"], len(rec.prompts)), ([], [], 1))
        self.assertEqual([(x["id"], x["day"], x["calls"]) for x in r["missed"]], [(t.sid, self.ONE, 1)])
        self.assertEqual((self.told(rec), "SAMPLE-EVENING" in rec.prompts[0]), ([self.ONE], True))     # that day's telling, told before without it, is told again
        self.assertIn(self.STORY["headline"], rec.days[0])
        self.assertAlmostEqual(r["cost_usd"], r["missed"][0]["cost_usd"] + r["days"][0]["cost_usd"], places=6)
        st = self.kept(t, self.ONE)
        self.assertEqual((st["projects"], st["started"], st["last"], st["offset"]), (["sampleapp"], ts(9), ts(9, 30), t.path.stat().st_size))
        self.assertEqual((self.days_kept(other), self.days_kept(reads)), ([], []))
        with self.nothing_read():
            r = self.fx.refresh("sampleapp", never, now=NOW2)
            self.assertEqual((r["errors"], r["cost_usd"], r["missed"], r["days"]), ([], 0.0, [], []))
        self.goes_on(other, "SAMPLE: the tool again", ts2(15, 20), NOW2)                              # one that only grew keeps its answer for that day
        keep, looked = story.first_at, []
        story.first_at = lambda path, *a: (looked.append(Path(path).stem), keep(path, *a))[1]
        try:
            self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["errors"], [])
        finally:
            story.first_at = keep
        self.assertEqual(looked, [])

    def test_one_that_stopped_is_told_from_its_latest_kept_story_on_in_order(self):
        """Told on 10-15 at 10:00; that evening, 10-16 and 10-17 go by with no check, and it stops."""
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        self.tell(self.NOTES, now=NOW - timedelta(days=2), session=t.sid)
        for day in ("15T10", "16T01", "17T01"):
            t.prompt("SAMPLE-%s go on" % day[:2], "2026-10-%s:00:00.000Z" % day)
        self.evening(t, "SAMPLE-17 and stop", ts(9), 5)
        self.a_session(self.B, ts(2), "SAMPLE: the index")
        self.tell(self.INDEX, session=self.B)                                                       # 10-17 has a story and no telling: nothing but its own look goes back to 10-15
        rec, r = self.tell(*[dict(self.STORY, headline="SAMPLE told %d" % n) for n in (15, 16, 17)], now=NOW2)
        self.assertEqual((r["errors"], [sorted(set(re.findall(r"SAMPLE-(\d\d)", x))) for x in rec.prompts]), ([], [["15"], ["16"], ["17"]]))
        self.assertEqual(self.days_kept(t), ["2026-10-15", "2026-10-16", self.ONE])
        self.assertEqual(([x["day"] for x in r["missed"]], r["closed"]), (["2026-10-15", "2026-10-16", self.ONE], []))
        self.assertEqual(self.told(rec), ["2026-10-15", "2026-10-16", self.ONE])

    def test_a_missed_day_that_fails_is_said_holds_nothing_back_and_is_asked_again(self):
        t = self.unseen()

        def fails(method, url, headers, body, timeout):
            return (400, {}, b"{}") if b"SAMPLE-EVENING" in body else Recording(self.INDEX, day={"standing": "SAMPLE: today."})(method, url, headers, body, timeout)
        for _press in (1, 2):
            r = self.fx.refresh("sampleapp", fails, now=NOW2)
            self.assertEqual((r["errors"], self.days_kept(t)), (["session 5e551000: 2026-10-17 not told: HTTP 400: error"], [self.TWO]))
            self.assertEqual(r["missed"], [])
            self.assertEqual((self.kept(t, self.TWO)["story"]["headline"], len(r["sessions"])), (self.INDEX["headline"], 1))
        rec, r = self.tell(self.STORY, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), "SAMPLE-EVENING" in rec.prompts[0], self.told(rec)), ([], 1, True, [self.ONE]))
        self.assertEqual(self.fx.refresh("sampleapp", never, now=NOW2)["cost_usd"], 0.0)

    def test_one_that_stopped_and_fails_is_asked_once_a_press(self):
        """10-15 is told and stands in, so both it and yesterday are looked at: a session of both, with no check, fails on the first."""
        self.a_session(self.B, "2026-10-15T01:00:00.000Z", "SAMPLE: the index")
        self.tell(self.INDEX, now=NOW - timedelta(days=2))
        t = self.a_session(at="2026-10-15T09:00:00.000Z", text="SAMPLE-15 plan the export")
        self.evening(t, "SAMPLE-17 and price it", ts(9), 5)
        asked = []

        def fails(method, url, headers, body, timeout):
            asked.append(re.findall(rb"SAMPLE-(\d\d)", body))
            return (400, {}, b"{}") if b"SAMPLE-15" in body else Recording(self.STORY, day=self.TELLING)(method, url, headers, body, timeout)
        r = self.fx.refresh("sampleapp", fails, now=NOW2)
        self.assertEqual((r["errors"], asked, self.days_kept(t)), (["session 5e551000: 2026-10-15 not told: HTTP 400: error"], [[b"15"]], []))
        rec, r = self.tell(self.STORY, dict(self.STORY, headline="SAMPLE export priced"), now=NOW2)
        self.assertEqual((r["errors"], [x["day"] for x in r["missed"]], self.told(rec)), ([], ["2026-10-15", self.ONE], ["2026-10-15", self.ONE]))

    def test_a_missed_day_that_fails_in_its_middle_goes_on_from_there(self):
        """And the day after it waits for it: they are told in order."""
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        self.tell(self.NOTES, now=NOW - timedelta(days=2))
        for k in range(12):
            t.prompt("PART-%02d " % k + "w" * 900, "2026-10-16T01:%02d:00.000Z" % k)
        t.prompt("SAMPLE-17 no one checks", ts(1))
        self.goes_on(t, "SAMPLE-18 go on", ts2(15, 10), NOW2)
        old, story.CHUNK_CHARS = story.CHUNK_CHARS, 5000
        try:
            asked = []

            def fails(method, url, headers, body, timeout):
                asked.append(re.findall(rb"PART-\d\d|SAMPLE-1[78]", body))
                return (400, {}, b"{}") if b"PART-11" in body else Recording(self.INDEX)(method, url, headers, body, timeout)
            r = self.fx.refresh("sampleapp", fails, now=NOW2, session=t.sid)
            self.assertEqual((r["errors"], self.days_kept(t)), (["session 5e551000: 2026-10-16 not told: HTTP 400: error"], ["2026-10-15", "2026-10-16", self.TWO]))
            self.assertEqual((len(asked), asked[-1]), (4, [b"SAMPLE-18"]))                           # two parts landed, the third failed, then today's
            rec, r = self.tell(self.STORY, now=NOW2, session=t.sid)
        finally:
            story.CHUNK_CHARS = old
        self.assertEqual((r["errors"], [sorted(set(re.findall(r"PART-\d\d|SAMPLE-1[78]", x)))[-1] for x in rec.prompts]), ([], ["PART-11", "SAMPLE-17"]))
        self.assertNotIn("PART-00", rec.prompts[0])
        self.assertEqual((self.days_kept(t), [x["day"] for x in r["missed"]]), (["2026-10-15", "2026-10-16", self.ONE, self.TWO], ["2026-10-16", self.ONE]))

    def test_what_stops_every_call_stops_at_a_missed_day_too(self):
        t, asked = self.unseen(), []
        r = self.fx.refresh("sampleapp", lambda *a: (asked.append(a[1]), (401, {}, b"{}"))[1], now=NOW2)
        self.assertEqual((len(asked), r["errors"], r["sessions"], self.days_kept(t)), (1, ["the key was refused (401): paste a new one on the Agent tab"], [], []))

    def test_what_a_missed_day_cost_is_counted_when_today_s_check_then_fails(self):
        t = self.unseen()

        def fails(method, url, headers, body, timeout):
            return (400, {}, b"{}") if b"SAMPLE-MORNING" in body else Recording(self.STORY, day={"standing": "SAMPLE: that day."})(method, url, headers, body, timeout)
        r = self.fx.refresh("sampleapp", fails, now=NOW2)
        self.assertEqual((r["errors"], r["sessions"], [x["day"] for x in r["days"]]), (["session 5e551000: HTTP 400: error"], [], [self.ONE]))
        self.assertEqual([x["day"] for x in r["missed"]], [self.ONE])
        self.assertAlmostEqual(r["cost_usd"], r["missed"][0]["cost_usd"] + r["days"][0]["cost_usd"], places=6)
        self.assertGreater(r["missed"][0]["cost_usd"], 0)
        rec, r = self.tell(self.INDEX, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), self.days_kept(t)), ([], 1, [self.ONE, self.TWO]))

    def test_a_day_with_no_record_and_one_past_the_days_kept_get_no_file_and_no_call(self):
        t = self.a_session(at="2026-10-14T01:00:00.000Z", text="SAMPLE-14 the notes")
        self.tell(self.NOTES, now=NOW - timedelta(days=3))
        t.prompt("SAMPLE-17 go on", ts(1))
        u = self.a_session(self.B, "2026-10-03T01:00:00.000Z", "SAMPLE-03 past the days kept")        # and with no kept story, yesterday alone is looked at
        for day in ("2026-10-15", self.ONE):
            u.prompt("SAMPLE-%s go on" % day[-2:], day + "T02:00:00.000Z")
        rec, r = self.tell()
        self.assertEqual((r["errors"], [re.findall(r"SAMPLE-(\d\d)", x) for x in rec.prompts]), ([], [["17"], ["17"]]))
        self.assertEqual((self.days_kept(t), self.days_kept(u), r["missed"]), (["2026-10-14", self.ONE], [self.ONE], []))

    def test_a_day_only_its_subagent_worked_on_is_told_too(self):
        t = self.a_session(at="2026-10-16T01:00:00.000Z", text="SAMPLE: write the note")
        self.tell(self.NOTES, now=NOW - timedelta(days=1))
        sub = self.fx.projects_dir / t.path.parent.name / t.sid / "subagents" / "agent-1.jsonl"
        sub.parent.mkdir(parents=True)
        DaysCase.sub_write(self, sub, "01_Projects/SampleTool/40 - SAMPLE Sub.md", ts(3))
        self.goes_on(t, "SAMPLE-18 go on", ts2(15, 10), NOW2)
        rec, r = self.tell(self.STORY, self.INDEX, now=NOW2)
        self.assertEqual((r["errors"], len(rec.prompts), "40 - SAMPLE Sub" in rec.prompts[0], "SAMPLE-18" in rec.prompts[0]), ([], 2, True, False))
        st = self.kept(t, self.ONE)
        self.assertEqual((st["projects"], st["started"], st["last"], [o["key"] for o in st["story"]["outputs"]]),
                         (["sampleapp", "sampletool"], ts(3), ts(3), ["01_Projects/SampleTool/40 - SAMPLE Sub.md"]))

    def test_a_missed_day_is_of_the_projects_it_worked_on_that_day(self):
        s = self.fx.session(self.fx.vault, self.A)
        for day, at, rel in ((self.ONE, ts(9), "SampleTool/60 - SAMPLE There.md"), (self.TWO, ts2(15, 10), "SampleApp/60 - SAMPLE Here.md")):
            p = self.fx.note("01_Projects/" + rel, "---\nsummary: \"SAMPLE\"\n---\n# S\n")
            s.prompt("SAMPLE: a note on %s" % day, at)
            s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, at), "File created.", at)
        os.utime(s.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        rec, r = self.tell(self.STORY, self.INDEX, now=NOW2)
        self.assertEqual((r["errors"], self.kept(s, self.ONE)["projects"], self.kept(s, self.TWO)["projects"]), ([], ["sampletool"], ["sampleapp"]))
        self.assertEqual((len(rec.prompts), self.told(rec), r["days"]), (2, [self.TWO], []))              # that day is the other project's to tell

    def test_the_cli_says_the_day_it_told(self):
        self.evening(self.a_session(at=ts(9), text="SAMPLE-EVENING: plan the export"), "SAMPLE: and price it", ts(9, 30), 5)
        ev = [json.loads(x) for x in self.cli("refresh", "sampleapp", "--events", "--fake", now=NOW2).splitlines()]
        logs = [e["text"] for e in ev if e["event"] == "log"]
        self.assertEqual([(e["day"], e["told"]) for e in ev if e["event"] == "day"], [(self.ONE, True)])
        self.assertEqual(([x for x in logs if "nothing to check" in x], logs[-1]), ([], "checked 0 session(s); an earlier day told: 2026-10-17; $0.0000"))
        self.assertTrue([x for x in logs if x.startswith("story 5e551000: 2026-10-17 told, a day no check saw: 1 call(s)")])
        self.assertIn("The day (of 2026-10-17: today is not told yet, told 2026-10-18 01:00 KST", self.cli("sampleapp", now=NOW2))
        t = self.fx.session(self.fx.repo, self.B)
        t.prompt("SAMPLE-EVENING: the index", ts(10))
        self.goes_on(t, "SAMPLE-MORNING: go on", ts2(15, 10), NOW2)
        ev = [json.loads(x) for x in self.cli("refresh", "sampleapp", "--events", "--fake", now=NOW2).splitlines()]
        self.assertEqual([(e["id"], e["changed"], e["earlier"]) for e in ev if e["event"] == "session"], [(self.B, True, [self.ONE])])


class OwedDayCase(Base):
    """What a press could not do is not lost: a day's words follow its stories at any later full Refresh, and a missed day that failed is asked for again, on
    later days too, until it is told, given up at the third press, or past the days kept."""
    A, B, C, STORY, TELLING, INDEX, NOTES = DayCase.A, DayCase.B, DayCase.IDLE, DayCase.STORY, DayCase.TELLING, DayCase.INDEX, DayCase.NOTES
    path, story_file, a_session, tell, goes_on, told, marks = DayCase.path, DayCase.story_file, DayCase.a_session, DayCase.tell, DayCase.goes_on, staticmethod(MorningAfterCase.told), MorningAfterCase.marks
    kept, days_kept, unseen, telling, evening = UnseenDayCase.kept, UnseenDayCase.days_kept, UnseenDayCase.unseen, DayCase.telling, MorningAfterCase.evening
    ONE, TWO, THREE, LATER = "2026-10-17", "2026-10-18", "2026-10-19", CarriedCase.LATER
    SAID = "session 5e551000: %s not told: HTTP 400: error"
    LAST = "session 5e551000: %s not told after 3 tries, so it is not asked for again: HTTP 400: error"

    def press(self, *fails, now=NOW2, status=400, how=None, **kw):
        """One Refresh, each story in words of its own: (its result, what each story call was asked of, the days told in words). A call whose input has one
        of `fails` is answered with an error, or as `how` (a transport) does."""
        asked, rec = [], Recording(day={"standing": "SAMPLE: the day."})

        def answers(method, url, headers, body, timeout):
            text = json.loads(body)["messages"][0]["content"]
            said = sorted(set(re.findall(r"SAMPLE-[0-9A-Z]+", text.split("<<<")[1]))) if "<<<" in text else []
            if said:
                asked.append(" ".join(said))
            if any(x in text for x in fails):
                return how(method, url, headers, body, timeout) if how else (status, {}, b"{}")
            self.n = getattr(self, "n", 0) + 1
            rec.replies = [dict(self.STORY, headline="SAMPLE telling %d" % self.n)]
            return rec(method, url, headers, body, timeout)
        r = self.fx.refresh("sampleapp", answers, now=now, **kw)
        return r, asked, self.told(rec)

    def three_days(self):
        """Told on 10-15; it works on 10-16 and 10-17 with no check, and goes on after midnight."""
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        self.press(now=NOW - timedelta(days=2))
        t.prompt("SAMPLE-16 the tables", "2026-10-16T01:00:00.000Z")
        t.prompt("SAMPLE-17 the export", ts(1))
        self.goes_on(t, "SAMPLE-18 go on", ts2(15, 10), NOW2)
        return t

    def quiet(self, now=NOW2):
        r = self.fx.refresh("sampleapp", never, now=now)
        self.assertEqual((r["errors"], r["cost_usd"]), ([], 0.0))

    # ── a day's words follow its stories ──

    def test_a_day_told_before_one_of_its_stories_was_is_told_again_by_the_next_full_refresh(self):
        """10-17 is told at 14:00; its evening is told by the session's own Refresh the next day, after that day was told in words."""
        self.a_session(self.B, ts(2), "SAMPLE-INDEX")
        self.press(now=NOW)
        t = self.unseen()
        r, asked, told = self.press("SAMPLE-EVENING")                                                # the full one cannot, and tells today
        self.assertEqual((asked, told), (["SAMPLE-EVENING", "SAMPLE-MORNING"], [self.TWO]))
        r, asked, told = self.press(session=t.sid)
        self.assertEqual((r["errors"], asked, told, self.days_kept(t)), ([], ["SAMPLE-EVENING"], [], [self.ONE, self.TWO]))
        r, asked, told = self.press()
        self.assertEqual((r["errors"], asked, told, [x["day"] for x in r["days"]], r["day"]["told"]), ([], [], [self.ONE], [self.ONE], False))
        self.assertIn(t.sid, json.loads(self.path(self.ONE).read_text())["read"])
        self.quiet()

    def test_a_day_whose_story_changed_since_its_telling_is_told_again_however_far_back(self):
        """Its evening was finished by the session's own Refresh two days later, with a day told in words in between."""
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        self.press(now=NOW - timedelta(days=2))
        self.a_session(self.B, ts(2), "SAMPLE-INDEX")
        self.press(now=NOW)
        t.prompt("SAMPLE-15 that evening", "2026-10-15T10:00:00.000Z")
        self.goes_on(t, "SAMPLE-18 go on", ts2(15, 10), NOW2)
        self.press(session=t.sid)
        r, asked, told = self.press()
        self.assertEqual((r["errors"], asked, told), ([], [], ["2026-10-15", self.TWO]))
        self.quiet()

    def test_a_press_stopped_after_it_paid_for_a_story_leaves_no_day_without_its_words(self):
        self.three_days()
        r, asked, told = self.press("SAMPLE-18", status=401)
        self.assertEqual((asked, told, len(r["errors"])), (["SAMPLE-16", "SAMPLE-17", "SAMPLE-18"], [], 1))
        model_api.save_key(KEY)
        r, asked, told = self.press()
        self.assertEqual((r["errors"], asked, told), ([], ["SAMPLE-18"], ["2026-10-16", self.ONE, self.TWO]))      # 10-16 is neither the one that stands in nor the latest untold
        self.quiet()

    def test_an_old_day_no_one_told_for_another_reason_stays_as_it_is(self):
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        self.press(now=NOW - timedelta(days=2), session=t.sid)                                       # that day, by its own Refresh
        self.a_session(self.B, ts(2), "SAMPLE-INDEX")
        self.assertEqual(self.press(now=NOW)[2], ["2026-10-15", self.ONE])                           # the latest untold one is told
        for f in (self.path("2026-10-15"), self.path(self.ONE)):
            f.unlink()
        self.a_session(self.C, ts2(15, 10), "SAMPLE-18 the notes")
        self.assertEqual(self.press()[2], [self.ONE])                                                # and once it is, the one before it is not
        self.quiet()

    def test_a_day_that_cannot_be_told_again_is_tried_three_times_and_then_when_a_story_of_it_changes(self):
        self.a_session(self.B, ts(2), "SAMPLE-INDEX")
        self.press(now=NOW)
        t = self.unseen()
        self.press("SAMPLE-EVENING")
        self.press(session=t.sid)
        day = "The project's day: SampleApp, 2026-10-17"
        said = "the day 2026-10-17: HTTP 400: error"
        self.assertEqual([self.press(day)[0]["errors"] for _press in range(4)], [[said], [said], [said + "; tried 3 times, so not again until a story of it changes"], []])
        self.quiet()
        f = self.story_file(t, self.ONE)
        st = json.loads(f.read_text())
        st["story"]["now"] = "SAMPLE: another word."
        f.write_text(json.dumps(st))
        self.assertEqual(self.press()[2], [self.ONE])
        self.quiet()

    # ── a missed day that failed ──

    def test_a_missed_day_that_failed_and_the_ones_behind_it_are_asked_for_on_later_days(self):
        t = self.three_days()
        r, asked, _told = self.press("SAMPLE-16")
        self.assertEqual((r["errors"], asked, self.days_kept(t)), ([self.SAID % "2026-10-16"], ["SAMPLE-16", "SAMPLE-18"], ["2026-10-15", self.TWO]))
        self.goes_on(t, "SAMPLE-19 the day after", "2026-10-18T15:10:00.000Z", self.LATER)
        r, asked, told = self.press(now=self.LATER)
        self.assertEqual((r["errors"], asked, [x["day"] for x in r["missed"]]), ([], ["SAMPLE-16", "SAMPLE-17", "SAMPLE-19"], ["2026-10-16", self.ONE]))
        self.assertEqual((self.days_kept(t), told), (["2026-10-15", "2026-10-16", self.ONE, self.TWO, self.THREE], ["2026-10-16", self.ONE, self.THREE]))
        self.assertEqual(self.kept(t, self.THREE)["started"], "2026-10-18T15:10:00.000Z")
        self.quiet(self.LATER)

    def test_they_are_when_the_session_has_stopped_too(self):
        """It goes on after midnight and stops: two days later no session works, and a full Refresh still owes both days."""
        t = self.three_days()
        self.press("SAMPLE-16")
        r, asked, told = self.press(now=self.LATER + timedelta(days=1))
        self.assertEqual((r["errors"], r["sessions"], asked, told), ([], [], ["SAMPLE-16", "SAMPLE-17"], ["2026-10-16", self.ONE]))
        self.assertEqual(self.days_kept(t), ["2026-10-15", "2026-10-16", self.ONE, self.TWO])
        self.quiet(self.LATER + timedelta(days=1))

    def test_a_stopped_session_s_days_that_failed_or_waited_are_owed_too(self):
        """It worked on 10-15 and 10-17 with no check and stopped. 10-15 stands in, so both are looked at; 10-15 fails, and 10-17 waits."""
        self.a_session(self.B, "2026-10-15T02:00:00.000Z", "SAMPLE-INDEX")
        self.press(now=NOW - timedelta(days=2))
        t = self.a_session(at="2026-10-15T09:00:00.000Z", text="SAMPLE-15 plan the export")
        self.evening(t, "SAMPLE-17 and price it", ts(9), 5)
        c = self.a_session(self.C, ts2(15, 10), "SAMPLE-NOTES")
        self.goes_on(c, "SAMPLE-NOTES again", ts2(15, 20), NOW2)
        r, asked, told = self.press("SAMPLE-15")
        self.assertEqual((r["errors"], asked, told), ([self.SAID % "2026-10-15"], ["SAMPLE-15", "SAMPLE-NOTES"], [self.TWO]))
        r, asked, told = self.press(now=self.LATER)                                                  # today was told, so neither day is one a Refresh looks at by itself
        self.assertEqual((r["errors"], asked, told), ([], ["SAMPLE-15", "SAMPLE-17"], ["2026-10-15", self.ONE]))
        self.assertEqual(self.days_kept(t), ["2026-10-15", self.ONE])
        self.quiet(self.LATER)

    def in_parts(self):
        """10-16 is long enough for three parts; its session goes on on 10-18."""
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        self.press(now=NOW - timedelta(days=2))
        for k in range(12):
            t.prompt("PART-%02d " % k + "w" * 900, "2026-10-16T01:%02d:00.000Z" % k)
        self.goes_on(t, "SAMPLE-18 go on", ts2(15, 10), NOW2)
        old, story.CHUNK_CHARS = story.CHUNK_CHARS, 5000
        self.addCleanup(setattr, story, "CHUNK_CHARS", old)
        return t

    def test_one_that_failed_in_its_middle_is_finished_on_a_later_day(self):
        for goes_on in (False, True):                                                                # its session has stopped by then, or works that day too
            with self.subTest(goes_on=goes_on):
                t = self.in_parts()
                self.press("PART-11")
                landed = self.kept(t, "2026-10-16")["offset"]
                if goes_on:
                    self.goes_on(t, "SAMPLE-19 the day after", "2026-10-18T15:10:00.000Z", self.LATER)
                r, asked, told = self.press(now=self.LATER)
                self.assertEqual((r["errors"], asked, [(x["day"], x["calls"]) for x in r["missed"]]), ([], ["SAMPLE-19"] if goes_on else [], [("2026-10-16", 1)]))
                self.assertEqual((told, self.kept(t, "2026-10-16")["offset"] > landed), (["2026-10-16"] + [self.THREE] * goes_on, True))
                self.quiet(self.LATER)
            self.tearDown()
            self.setUp()

    def test_one_that_failed_in_its_middle_does_not_hold_today_back_when_today_failed_too(self):
        """Nothing of today was kept then, so it is the session's latest kept day at the next press, which finishes that one first."""
        t = self.in_parts()
        r, asked, _told = self.press("PART-11", "SAMPLE-18")
        self.assertEqual((r["errors"], self.days_kept(t)), ([self.SAID % "2026-10-16", "session 5e551000: HTTP 400: error"], ["2026-10-15", "2026-10-16"]))
        r, asked, _told = self.press("PART-11")
        self.assertEqual((r["errors"], asked, self.days_kept(t)), ([self.SAID % "2026-10-16"], ["SAMPLE-18"], ["2026-10-15", "2026-10-16", self.TWO]))

    def test_the_end_of_a_stopped_session_s_day_is_owed_when_the_key_is_refused_at_it(self):
        """10-17 is told by its own Refresh and by no telling; two days later neither is it yesterday, nor the latest day no one told."""
        t = self.a_session(at=ts(1), text="SAMPLE-NOON")
        self.press(now=NOW, session=t.sid)
        self.evening(t, "SAMPLE-EVENING", ts(9), 5)
        b = self.a_session(self.B, ts2(15, 10), "SAMPLE-INDEX")
        self.goes_on(b, "SAMPLE-INDEX again", ts2(15, 20), NOW2)
        self.assertEqual(self.press("SAMPLE-EVENING", status=401)[1], ["SAMPLE-EVENING"])
        model_api.save_key(KEY)
        self.press(session=b.sid)
        r, asked, _told = self.press(now=self.LATER)
        self.assertEqual((r["errors"], asked, [x["day"] for x in r["missed"]]), ([], ["SAMPLE-EVENING"], [self.ONE]))
        self.quiet(self.LATER)

    def test_a_report_that_lands_on_a_later_day_is_read_as_one(self):
        """The subagent is started on 10-15 and reports on 10-18, past the two days no check saw."""
        t = self.a_session(at="2026-10-15T01:00:00.000Z", text="SAMPLE-15 the notes")
        tid = t.tool("Agent", {"description": "SAMPLE read", "subagent_type": "reader", "prompt": "SAMPLE"}, "2026-10-15T01:01:00.000Z")
        self.press(now=NOW - timedelta(days=2))
        t.prompt("SAMPLE-16 the tables", "2026-10-16T01:00:00.000Z")
        t.result(tid, "SAMPLE the report " + "r" * 300, ts2(15, 5))
        self.goes_on(t, "SAMPLE-18 go on", ts2(15, 10), NOW2)
        rec, r = self.tell(self.STORY, self.INDEX, now=NOW2)
        self.assertEqual((r["errors"], ["AGENT REPORT: SAMPLE the report" in x for x in rec.prompts]), ([], [False, True]))

    def test_a_missed_day_is_given_up_at_the_third_press_and_the_ones_behind_it_go_on(self):
        t = self.three_days()
        got = [self.press("SAMPLE-16")[:2] for _press in (1, 2, 3)]
        self.assertEqual([(r["errors"], asked) for r, asked in got], [([self.SAID % "2026-10-16"], ["SAMPLE-16", "SAMPLE-18"]), ([self.SAID % "2026-10-16"], ["SAMPLE-16"]),
                                                                      ([self.LAST % "2026-10-16"], ["SAMPLE-16", "SAMPLE-17"])])
        self.assertEqual((self.days_kept(t), self.kept(t, self.TWO)["looked"]), (["2026-10-15", self.ONE, self.TWO], True))
        self.quiet()
        self.goes_on(t, "SAMPLE-19 the day after", "2026-10-18T15:10:00.000Z", self.LATER)
        self.assertEqual(self.press(now=self.LATER)[1], ["SAMPLE-19"])                               # nor on a later day
        self.quiet(self.LATER)

    def test_tries_are_counted_across_midnight(self):
        t = self.three_days()
        self.press("SAMPLE-16")
        self.press("SAMPLE-16")
        r, asked, _told = self.press("SAMPLE-16", now=self.LATER)
        self.assertEqual((r["errors"], asked, self.days_kept(t)), ([self.LAST % "2026-10-16"], ["SAMPLE-16", "SAMPLE-17"], ["2026-10-15", self.ONE, self.TWO]))
        self.quiet(self.LATER)

    def test_one_given_up_in_its_middle_keeps_what_landed_and_is_neither_asked_for_nor_offered(self):
        t = self.a_session(at="2026-10-16T09:00:00.000Z", text="SAMPLE-16 the notes")                # it stopped on 10-17, which no check saw
        for k in range(12):
            t.prompt("PART-%02d " % k + "w" * 900, "2026-10-17T01:%02d:00.000Z" % k)
        old, story.CHUNK_CHARS = story.CHUNK_CHARS, 5000
        self.addCleanup(setattr, story, "CHUNK_CHARS", old)
        errors = [self.press("PART-11")[0]["errors"] for _press in (1, 2, 3)]
        self.assertEqual((errors[0], errors[2], len(errors[1])), ([self.SAID % self.ONE], [self.LAST % self.ONE], 1))
        st = self.kept(t, self.ONE)
        self.assertTrue(st["story"]["headline"])                                                     # the two parts that landed
        self.quiet()
        self.assertEqual(self.marks(), (self.ONE, False, 0, False))                                  # the page does not offer to finish it
        self.goes_on(t, "SAMPLE-19 it comes back", "2026-10-18T15:10:00.000Z", self.LATER)
        r, asked, _told = self.press("PART-11", now=self.LATER)                                      # and it does not hold a later day back
        self.assertEqual((r["errors"], asked), ([], ["SAMPLE-19"]))

    def test_a_stopped_session_s_day_is_given_up_too(self):
        t = self.a_session(at=ts(9), text="SAMPLE-EVENING plan the export")
        self.evening(t, "SAMPLE-EVENING and price it", ts(9, 30), 5)
        self.assertEqual([self.press("SAMPLE-EVENING")[0]["errors"] for _press in (1, 2, 3)], [[self.SAID % self.ONE]] * 2 + [[self.LAST % self.ONE]])
        self.quiet()

    def test_what_stops_every_call_is_no_try_and_leaves_the_day_owed(self):
        """Today's story was there before the look (as an update finds it), so tomorrow it would hide the day the key was refused at."""
        t, _st = UnseenDayCase.begun_before(self)
        for _press in range(4):
            r, asked, _told = self.press("SAMPLE-EVENING", status=401)
            self.assertEqual((asked, len(r["errors"])), (["SAMPLE-EVENING"], 1))
            model_api.save_key(KEY)
        self.goes_on(t, "SAMPLE-19 the day after", "2026-10-18T15:10:00.000Z", self.LATER)
        r, asked, _told = self.press(now=self.LATER)
        self.assertEqual((r["errors"], asked, self.days_kept(t)), ([], ["SAMPLE-EVENING", "SAMPLE-19"], [self.ONE, self.TWO, self.THREE]))

    # ── what is a try ──

    @staticmethod
    def network(error):
        """The real door with the network answering so: what it raises is model_api's own."""
        def down(*a, **kw):
            raise error
        def go(*a):
            keep, urllib.request.urlopen = urllib.request.urlopen, down
            try:
                return model_api.http_transport(*a)
            finally:
                urllib.request.urlopen = keep
        return go

    def unanswered(self):
        """[(a failure nothing was answered in, what it says)]."""
        self.addCleanup(setattr, model_api, "_sleep", model_api._sleep)
        model_api._sleep = lambda s: None
        return [(self.network(urllib.error.URLError(OSError(8, "SAMPLE: no such name"))), "could not reach Anthropic (SAMPLE: no such name): check this Mac's network, then try again"),
                (self.network(TimeoutError()), "Anthropic did not answer in 240 s: try again in a few minutes"),
                (self.network(http.client.RemoteDisconnected("SAMPLE")), "the connection to Anthropic broke off before the answer ended: try again"),
                (lambda *a: (429, {}, b"{}"), "Anthropic asks this key to slow down (429): wait a minute, then try again"),
                (lambda *a: (529, {}, b"{}"), "Anthropic is overloaded (529): try again in a few minutes"),
                (lambda *a: (503, {}, b"{}"), "Anthropic had an error of its own (503): try again in a few minutes")]

    @staticmethod
    def cut(method, url, headers, body, timeout):
        """An answer that was given, and paid for, and stops at its limit."""
        return 200, {}, json.dumps({"model": json.loads(body)["model"], "content": [{"type": "text", "text": "{"}], "stop_reason": "max_tokens",
                                    "usage": {"input_tokens": 100, "output_tokens": 40}}).encode()

    def test_a_missed_day_nothing_was_answered_for_is_never_given_up(self):
        """The second review's probe: the Mac is offline for as many presses as you like, then the network is back."""
        for how, says in self.unanswered():
            with self.subTest(says):
                self.a_session(self.B, ts(2), "SAMPLE-INDEX")
                self.press(now=NOW)
                t = self.unseen()
                for _press in range(4):
                    r = self.press("SAMPLE", how=how)[0]
                    self.assertEqual((r["errors"][0], r["cost_usd"], self.days_kept(t)), ("session 5e551000: 2026-10-17 not told: " + says, 0.0, []))
                r, asked, told = self.press()
                self.assertEqual((r["errors"], asked, told, self.days_kept(t)), ([], ["SAMPLE-EVENING", "SAMPLE-MORNING"], [self.ONE, self.TWO], [self.ONE, self.TWO]))
                self.quiet()
            self.tearDown()
            self.setUp()

    def test_nor_is_a_stopped_session_s_day_or_the_unread_end_of_one(self):
        for noon in (False, True):                                                                   # told at noon, or not at all, that day
            for how, says in self.unanswered()[:4:3]:
                with self.subTest(says, noon=noon):
                    self.a_session(self.B, ts(2), "SAMPLE-INDEX")
                    t = self.a_session(at=ts(3), text="SAMPLE-NOON") if noon else None
                    self.press(now=NOW)
                    t = t or self.a_session(at=ts(9), text="SAMPLE-EVENING plan the export")
                    self.evening(t, "SAMPLE-EVENING and price it", ts(9, 30), 5)
                    for now in (NOW2, NOW2, NOW2, NOW2, self.LATER):                                 # owed past midnight too
                        r = self.press("SAMPLE", how=how, now=now)[0]
                        self.assertEqual(r["errors"], ["session 5e551000: " + ("" if noon else "2026-10-17 not told: ") + says])
                    r, asked, told = self.press(now=self.LATER)
                    self.assertEqual((r["errors"], asked, told), ([], ["SAMPLE-EVENING"], [self.ONE]))
                    self.quiet(self.LATER)
                self.tearDown()
                self.setUp()

    def test_nor_is_a_day_in_words(self):
        day = "The project's day: SampleApp, 2026-10-17"
        for how, says in self.unanswered():
            with self.subTest(says):
                self.a_session(self.B, ts(2), "SAMPLE-INDEX")
                self.press(now=NOW)
                t = self.unseen()
                self.press("SAMPLE-EVENING")                                                         # today is told, so 10-17 stands in for nothing
                self.press(session=t.sid)
                self.assertEqual([self.press(day, how=how)[0]["errors"] for _press in range(4)], [["the day 2026-10-17: " + says]] * 4)
                self.assertEqual(self.press()[2], [self.ONE])
                self.quiet()
            self.tearDown()
            self.setUp()

    def test_an_answer_cut_short_is_a_try_each_time_and_what_went_unanswered_between_is_none(self):
        offline, said = self.unanswered()[0]
        t = self.unseen()
        errors = [self.press("SAMPLE-EVENING", how=how)[0]["errors"] for how in (self.cut, offline, self.cut, offline, self.cut)]
        cut = r"Claude's answer was cut off at its limit \(6000 tokens\), so it was not kept; it cost \$0\.\d{4}: try again$"
        for e, says in zip(errors, ("not told: " + cut, "not told: could not reach", "not told: " + cut, "not told: could not reach", "not told after 3 tries, so it is not asked for again: " + cut)):
            self.assertEqual(len(e), 1)
            self.assertRegex(e[0], "^session 5e551000: 2026-10-17 " + says)
        self.quiet()
        self.assertEqual(self.days_kept(t), [self.TWO])

    def test_a_day_in_words_cut_short_is_a_try_too(self):
        self.a_session(self.B, ts(2), "SAMPLE-INDEX")
        self.press(now=NOW)
        t = self.unseen()
        self.press("SAMPLE-EVENING")
        self.press(session=t.sid)
        day = "The project's day: SampleApp, 2026-10-17"
        errors = [self.press(day, how=how)[0]["errors"] for how in (self.cut, self.unanswered()[0][0], self.cut, self.cut)]
        self.assertEqual([len(e) for e in errors], [1, 1, 1, 1])
        self.assertEqual(["; tried 3 times, so not again until a story of it changes" in e[0] for e in errors], [False, False, False, True])
        self.quiet()

    # ── .days.json is never trusted ──

    def test_an_entry_of_another_shape_is_read_as_none_and_written_anew(self):
        t = self.a_session(at=ts(3), text="SAMPLE-NOON")
        self.press(now=NOW)
        t.prompt("SAMPLE-EVENING", ts(9))
        self.goes_on(t, "SAMPLE-MORNING", ts2(15, 10), NOW2)
        p, d = self.fx.store_root / "stories" / ".days.json", self.fx.store_root / "stories"
        kept = {f: f.read_bytes() for f in d.rglob("*") if f.is_file() and f != p}
        size = t.path.stat().st_size
        good = dict(story.on_day(t.path, self.ONE)[0])
        entries = ["x", 3, None, [1], {}, {"size": "9", "holds": None}, {"size": True, "holds": None}, {"size": size}, {"size": size, "holds": "x"}, {"size": size, "holds": {}},
                   {"size": size, "holds": None, "owed": True}, {"size": size, "holds": None, "owed": True, "tries": "2"}, {"size": size, "holds": good, "owed": "yes"},
                   {"size": size, "holds": good, "owed": True, "tries": "2"}, {"size": size, "holds": good, "owed": True, "tries": -1}]
        entries += [{"size": size, "holds": dict(good, **{k: v}), "owed": True} for k, v in (("cwd", 3), ("writes", "x"), ("writes", [3]), ("start", "0"), ("start", size + 1),
                                                                                              ("started", None), ("last", 3), ("last", "SAMPLE"))]
        for e in entries:
            with self.subTest(e):
                for f in d.rglob("*"):
                    if f.is_file() and f not in kept:
                        f.unlink()
                for f, b in kept.items():
                    f.write_bytes(b)
                p.write_text(json.dumps({"v": 1, "days": {self.ONE: {str(t.path): e, "SAMPLE-gone": e}}, "words": {self.ONE: {"sampleapp": e}}}))
                self.assertEqual((story.PastDays(d, NOW2).owed(t.path), story.PastDays(d, NOW2).debts()), ([], []))
                r, asked, told = self.press("SAMPLE-EVENING")                                        # the first press fails, so that what it notes is written
                self.assertEqual((len(r["errors"]), asked), (1, ["SAMPLE-EVENING"]))
                r, asked, told = self.press()
                self.assertEqual((r["errors"], asked, told), ([], ["SAMPLE-EVENING", "SAMPLE-MORNING"], [self.ONE, self.TWO]))
        past = story.PastDays(d, NOW2)
        past.of(t.path, [self.ONE])
        past.settled(t.path, self.ONE, nothing=True)
        past.save()
        self.assertEqual(list(json.loads(p.read_text())["days"][self.ONE]), [str(t.path)])           # what was of no shape is gone from the file
        self.assertEqual(story.PastDays(d, NOW2).of(t.path, [self.ONE]), [])                         # and what the code writes is read back

    def test_a_day_that_is_not_to_be_asked_of_is_never_owed(self):
        t, sdir = self.unseen(), self.fx.store_root / "stories"
        past = story.PastDays(sdir, NOW2)
        past.owe(t.path, [self.ONE])
        self.assertEqual((past.owed(t.path), past.debts()), ([self.ONE], [(t.path, [self.ONE])]))
        past.settled(t.path, self.ONE, nothing=True)
        past.owe(t.path, [self.ONE])
        past.save()
        self.assertEqual((past.owed(t.path), story.PastDays(sdir, NOW2).debts(), story.PastDays(sdir, NOW2).of(t.path, [self.ONE])), ([], [], []))

    def test_a_missed_day_of_no_project_gets_no_call_and_no_file(self):
        s = self.fx.session(self.fx.vault, self.A)
        s.prompt("SAMPLE-EVENING tidy the inbox", ts(9))
        p = self.fx.note("01_Projects/SampleApp/61 - SAMPLE Today.md", "---\nsummary: \"SAMPLE\"\n---\n# S\n")
        s.result(s.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, ts2(15, 10)), "File created.", ts2(15, 10))
        self.goes_on(s, "SAMPLE-MORNING a note for the app", ts2(15, 11), NOW2)
        r, asked, told = self.press()
        self.assertEqual((r["errors"], asked, r["missed"], self.days_kept(s), told), ([], ["SAMPLE-MORNING"], [], [self.TWO], [self.TWO]))
        self.assertTrue(self.kept(s, self.TWO)["looked"])
        self.quiet()


class OneProjectCase(Base):
    """A session can work on several projects, for the vault is where they all are. The project's day names the project it is, the others a
    session worked on, and what came out for it apart from the rest, and the model is told to leave the others' matters out."""
    whole = DayCase.whole

    def shared(self):
        """One vault session on two projects: a note and a commit of SampleApp's, two notes of SampleTool's, and a commit to the vault."""
        t = self.fx.session(self.fx.vault)
        t.prompt("SAMPLE: a note here and two there", ts(1))
        for m, rel in enumerate(("SampleApp/60 - SAMPLE Here.md", "SampleTool/60 - SAMPLE There.md", "SampleTool/61 - SAMPLE There Too.md")):
            note = self.fx.note("01_Projects/" + rel, "---\nsummary: \"SAMPLE\"\n---\n# S\n")
            t.result(t.tool("Write", {"file_path": str(note), "content": "SAMPLE"}, ts(1, 1 + m)), "File created.", ts(1, 1 + m))
        for m, (cmd, sha) in enumerate((('git -C %s commit -q -m "SAMPLE in its repo"' % self.fx.repo, "5a3e1f1"), ('git commit -q -m "SAMPLE in the vault"', "5a3e1f2"))):
            t.result(t.tool("Bash", {"command": cmd}, ts(1, 5 + m)), "[main %s] SAMPLE" % sha, ts(1, 5 + m))
        return t

    def day_of(self, pid, **kw):
        rec = Recording(DayCase.STORY)
        self.assertEqual(self.fx.refresh(pid, rec, **kw)["errors"], [])
        return rec.days[0]

    def test_the_day_names_the_other_projects_and_counts_what_came_out_for_this_one_apart(self):
        t = self.shared()
        self.fx.session(self.fx.repo, DayCase.B).prompt("SAMPLE: here alone", ts(2))
        text = self.day_of("sampleapp")
        self.assertIn("\nThis project: SampleApp, its vault folders 01_Projects/SampleApp, its repos sampleapp.", text)
        self.assertIn("=== S1 · SAMPLE export planned in three options · also worked on: SampleTool ===\n", text)
        self.assertIn("Came out today for this project: 1 note, 1 commit; elsewhere: 2 notes, 1 commit\n", text)
        self.assertIn("=== S2 · SAMPLE export planned in three options ===\n", text)
        other = self.day_of("sampletool")                              # the same session, as the other project reads it
        self.assertIn("\nThis project: SampleTool, its vault folders 01_Projects/SampleTool, its repos sampletool.", other)
        self.assertIn(" · also worked on: SampleApp ===\n", other)
        self.assertIn("Came out today for this project: 2 notes; elsewhere: 1 note, 2 commits\n", other)
        self.assertEqual(self.fx.refresh("sampleapp", never)["day"], {"told": False, "cost_usd": 0.0})
        self.assertFalse(self.fx.view("sampleapp")["telling"]["stale"])
        self.assertNotIn("projects", self.fx.view("sampleapp")["sessions"][0])     # the page's session is as it was
        del t

    def test_a_server_and_an_unnamed_commit_are_of_the_repo_the_session_works_in(self):
        t = self.fx.session(self.fx.repo)
        t.prompt("SAMPLE: start the page", ts(1))
        gone = self.fx.home / "nonvis" / "gone"
        for m, (cmd, out) in enumerate((("npm run dev", "SAMPLE ready\n  Local: http://127.0.0.1:5173/"), ("cd %s && npm run preview" % self.fx.vault, "SAMPLE ready"),
                                        ("cd %s && npm start" % (self.fx.repo / "web"), "SAMPLE ready"), ("cd $HERE && npm run serve", "SAMPLE ready"),
                                        ('git -C %s commit -q -m "SAMPLE in a checkout that is gone"' % gone, "[main 5a3e1f1] SAMPLE"), ("git -C %s push" % gone, ""))):
            t.result(t.tool("Bash", {"command": cmd}, ts(1, m)), out, ts(1, m))
        text = self.day_of("sampleapp")
        self.assertIn("Came out today for this project: 1 commit, 1 push, 2 servers; elsewhere: 2 servers\n", text)     # one in the vault, one where no one can tell
        v = self.fx.session(self.fx.vault, DayCase.B)
        v.prompt("SAMPLE: from the vault", ts(2))
        v.tool("Write", {"file_path": str(self.fx.note("01_Projects/SampleApp/62 - SAMPLE.md", "x\n"))}, ts(2, 1))
        v.result(v.tool("Bash", {"command": "npm run dev"}, ts(2, 2)), "SAMPLE ready", ts(2, 2))
        self.assertIn("Came out today for this project: 1 note; elsewhere: 1 server\n", self.day_of("sampleapp"))

    def test_the_projects_of_a_session_s_earlier_days_are_named_too(self):
        """What it left open on an earlier day stays on its list until it is closed, and may be another project's."""
        t = self.shared()
        self.day_of("sampleapp")
        t.tool("Bash", {"command": "git -C %s add a.txt" % self.fx.repo}, ts2(15, 20))          # the next day: on this project alone
        os.utime(t.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        u = self.fx.session(self.fx.repo, DayCase.B)                                              # beside one with words: a day of lines alone is not told
        u.prompt("SAMPLE: the index", ts2(15, 25))
        os.utime(u.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        self.assertIn(" · also worked on: SampleTool · nothing told today", self.day_of("sampleapp", now=NOW2))
        t.prompt("SAMPLE: go on here", ts2(15, 30))
        os.utime(t.path, ((NOW2 - timedelta(minutes=2)).timestamp(),) * 2)
        self.assertIn(" · also worked on: SampleTool ===\n", self.day_of("sampleapp", now=NOW2))
        self.assertEqual(json.loads((self.fx.store_root / "stories" / "2026-10-18" / ("%s.json" % t.sid)).read_text())["projects"], ["sampleapp"])

    def test_the_model_is_told_to_tell_this_project_alone(self):
        for rule in ("Tell only this project's part", "leave out every line that is about another one, even when its session also worked here",
                     "When you cannot tell whose a line is, leave it out of waiting and next", "misleads more than a missing one",
                     "nothing for this project beyond a touched note gets no item"):
            self.assertIn(rule, story.DAY_SYSTEM)


if __name__ == "__main__":
    unittest.main()
