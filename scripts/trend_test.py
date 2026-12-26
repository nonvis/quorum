#!/usr/bin/env python3
"""Tests for scripts/trend.py — the last 7 days of a project from the stories kept per (session, day) (#140):
the days oldest first with the gaps said, the counts by code, the condensed week bounded (note titles cut
first), ONE call to tell it with days outside the window dropped, a re-press kept at $0, a new or changed
story making it stale, the cap refusing before anything is sent, and the CLI. Synthetic stories in a temp
store, a temp vault and config; the model is a recording transport (never the network, never the real key).
Run: python3 scripts/trend_test.py
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import radio_common  # noqa: E402
import radio_web  # noqa: E402
import story  # noqa: E402
import story_test  # noqa: E402
import trend  # noqa: E402

NOW = datetime(2026, 10, 17, 5, 0, tzinfo=timezone.utc)       # 14:00 KST, Sat 17 Oct
DAYS = ["2026-10-11", "2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15", "2026-10-16", "2026-10-17"]
KEY = "sk-ant-api03-TRENDTESTKEY-000000000-abcd"
PROJECTS = {"v": 1, "projects": {
    "sampleapp": {"name": "SampleApp", "notes": ["01_Projects/SampleApp/13 - *.md"], "folders": ["01_Projects/SampleApp"],
                  "repos": ["sampleapp"], "concept": []},
    "sampletool": {"name": "SampleTool", "notes": ["01_Projects/SampleTool/15 - *.md"], "folders": ["01_Projects/SampleTool"],
                   "repos": ["sampletool"], "concept": []}}}

TOLD = {
    "overview": "SAMPLE-OVERVIEW: the week moved the sample gate forward. It ends with one open item.",
    "threads": [{"title": "The sample gate", "text": "SAMPLE-THREAD moved on two days.",
                 "days": ["2026-10-12", "2026-09-30", "2026-10-17", "junk", "2026-10-18"]}],
    "built_on": [{"text": "SAMPLE-BUILT on the early call.", "days": ["2026-10-12", "2026-10-15"]},
                 {"text": "", "days": ["2026-10-12"]}],
    "finished": [{"text": "SAMPLE-FINISHED the first walk", "day": "2026-10-15", "thread": 0}, {"text": "", "day": "2026-10-15"}],
    "still_open": [{"text": "SAMPLE-OPEN-OLD", "since": "2026-10-01"}, {"text": "SAMPLE-OPEN-NEW", "since": "2026-10-15", "thread": 0}],
    "heading": "SAMPLE-HEADING: the second walk next.",
}


def must_not_send(*a):
    raise AssertionError("a request was sent")


class Recorder:
    """The model: records each request and answers with the given trend (and a token count)."""

    def __init__(self, reply=None):
        self.reply = reply or TOLD
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        b = json.loads(body)
        self.requests.append(b)
        return 200, {}, json.dumps({"model": b["model"], "content": [{"type": "text", "text": json.dumps(self.reply)}],
                                    "stop_reason": "end_turn",
                                    "usage": {"input_tokens": len(body) // 4, "output_tokens": 400}}).encode()


def decision(text, by="you", quote=None):
    return {"text": text, "by": by, "quote": quote, "at": None, "check": 1}


def output(kind, text, ref=None, repo=None):
    return dict({"kind": kind, "text": text, "ref": ref, "key": ref or "%s:%s" % (kind, text), "at": None, "created": True,
                 "auto": True, "check": 1}, **({"repo": repo} if repo else {}))


class Fixture:
    def __init__(self, root):
        self.root = Path(root)
        self.home = self.root / "home"
        self.vault = self.home / "vault"
        self.store_root = self.root / "store"
        self.config = self.root / "config"
        (self.vault / "06_Metadata").mkdir(parents=True)
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(PROJECTS))
        story_test.git(self.vault, "init", "-q", "-b", "main")
        self.keep = {k: os.environ.get(k) for k in ("HOME", "QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE")}
        os.environ.update(HOME=str(self.home), QUORUM_CONFIG_DIR=str(self.config))
        os.environ.pop("QUORUM_MODEL_FAKE", None)
        model_api.save_key(KEY)
        story._REPO_OF.clear()

    def restore(self):
        for k, v in self.keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def projects(self):
        return radio_common.load_projects(self.vault)

    @property
    def sdir(self):
        return story.stories_dir(self.store_root)

    def put(self, day, sid, projects=("sampleapp",), big_picture="", decisions=(), outputs=(), open_=(), started=None):
        st = story.new_state(day, 0)
        if projects is not None:
            st["projects"] = list(projects)
        st["started"] = started
        st["story"].update(big_picture=big_picture, decisions=list(decisions), outputs=list(outputs), open=list(open_))
        p = story.state_path(self.sdir, sid, day)
        story.save_state(p, st)
        return p

    def a_week(self):
        """SampleApp on 10-12 (two sessions), 10-15 and 10-17; a checked-but-empty story on 10-13; SampleTool on
        10-17; and a SampleApp story on 10-09, before the window."""
        self.put("2026-10-09", "5e551000-0000-0000-0000-000000000009", big_picture="SAMPLE-BEFORE-THE-WINDOW")
        self.put("2026-10-12", "5e551000-0000-0000-0000-000000000122", started="2026-10-12T05:00:00Z",
                 big_picture="SAMPLE-BP-LATER: the second session of the day.",
                 decisions=[decision("SAMPLE-CALL-TWO", by="claude")], open_=["SAMPLE-OPEN-A"])
        self.put("2026-10-12", "5e551000-0000-0000-0000-000000000121", started="2026-10-12T01:00:00Z",
                 big_picture="SAMPLE-BP-EARLY: the sample gate is planned. It waits on a walk.",
                 decisions=[decision("SAMPLE-DECISION-ONE", quote="SAMPLE-QUOTE put the gate first"),
                            decision("SAMPLE-CALL-ONE", by="claude")],
                 outputs=[output("note", "a plan", "01_Projects/SampleApp/20 - SAMPLE Plan.md"),
                          output("note", "Auto-generated index", "01_Projects/SampleApp/201 - Note Map.md"),
                          output("commit", "SAMPLE commit", "abc1234", "sampleapp"), output("push", "pushed sampleapp", None, "sampleapp"),
                          output("server", "started a sample server")],
                 open_=["SAMPLE-OPEN-A", "SAMPLE-OPEN-B"])
        self.put("2026-10-13", "5e551000-0000-0000-0000-000000000131")                  # checked, nothing told
        self.put("2026-10-15", "5e551000-0000-0000-0000-000000000151", big_picture="SAMPLE-BP-MIDWEEK.",
                 decisions=[decision("SAMPLE-DECISION-TWO", quote="SAMPLE-QUOTE two")],
                 outputs=[output("note", "x", "01_Projects/SampleApp/21 - SAMPLE Walk.md")], open_=["SAMPLE-OPEN-C"])
        self.put("2026-10-17", "5e551000-0000-0000-0000-000000000171", big_picture="SAMPLE-BP-TODAY.",
                 decisions=[decision("SAMPLE-CALL-THREE", by="claude")])
        self.put("2026-10-17", "5e551000-0000-0000-0000-000000000172", projects=("sampletool",),
                 big_picture="SAMPLETOOL-ONLY", decisions=[decision("SAMPLETOOL-DECISION")])

    def days(self, pid="sampleapp", now=NOW):
        return trend.trend_days(pid, self.projects(), self.vault, store_root=self.store_root, now=now, roots=[self.home])

    def view(self, pid="sampleapp", now=NOW):
        return trend.trend_view(pid, self.projects(), self.vault, store_root=self.store_root, now=now, roots=[self.home])

    def tell(self, transport, pid="sampleapp", now=NOW):
        return trend.tell_trend(pid, self.projects(), self.vault, store_root=self.store_root, now=now, roots=[self.home],
                                transport=transport)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name)

    def tearDown(self):
        self.fx.restore()
        self.tmp.cleanup()


class DaysCase(Base):
    def test_the_last_seven_days_oldest_first_with_the_gaps_said(self):
        self.fx.a_week()
        days = self.fx.days()
        self.assertEqual([d["day"] for d in days], DAYS)
        self.assertEqual([d["has_story"] for d in days], [False, True, False, False, True, False, True])
        gap = {"day": "2026-10-13", "sessions": 0, "decisions_you": 0, "decisions_claude": 0,
               "outputs": {"notes": 0, "commits": 0, "pushes": 0, "servers": 0}, "big_pictures": [], "open": [],
               "has_story": False}
        self.assertEqual(days[2], gap)                                   # a story with nothing told is a gap too
        d = days[1]
        self.assertEqual((d["sessions"], d["decisions_you"], d["decisions_claude"]), (2, 1, 2))
        self.assertEqual(d["outputs"], {"notes": 1, "commits": 1, "pushes": 1, "servers": 1})   # the note map is left out
        self.assertEqual(d["big_pictures"], ["SAMPLE-BP-EARLY: the sample gate is planned. It waits on a walk.",
                                             "SAMPLE-BP-LATER: the second session of the day."])  # by when they started
        self.assertEqual(d["open"], ["SAMPLE-OPEN-A", "SAMPLE-OPEN-B"])
        today = days[-1]
        self.assertEqual((today["sessions"], today["decisions_you"], today["decisions_claude"], today["big_pictures"]),
                         (1, 0, 1, ["SAMPLE-BP-TODAY."]))                # SampleTool's story is not SampleApp's
        self.assertEqual([d["has_story"] for d in self.fx.days("sampletool")], [False] * 6 + [True])

    def test_a_story_kept_without_its_projects_gets_them_once(self):
        fx = self.fx
        t = story_test.Transcript(fx.home / ".claude" / "projects" / "-vault" / "5e551000-0000-0000-0000-0000000000ee.jsonl",
                                  fx.vault)
        t.prompt("SAMPLE: a note", "2026-10-15T01:00:00.000Z")
        t.tool("Write", {"file_path": str(fx.vault / "01_Projects/SampleTool/30 - SAMPLE.md")}, "2026-10-15T01:01:00.000Z")
        p = fx.put("2026-10-15", t.sid, projects=None, big_picture="SAMPLE-NO-PROJECTS")
        self.assertNotIn("projects", json.loads(p.read_text()))
        self.assertTrue(fx.days("sampletool")[4]["has_story"])
        self.assertFalse(fx.days("sampleapp")[4]["has_story"])
        self.assertEqual(json.loads(p.read_text())["projects"], ["sampletool"])


class TellCase(Base):
    def test_telling_is_one_call_and_days_outside_the_window_are_dropped(self):
        self.fx.a_week()
        model_api.set_model("claude-haiku-5-5")                          # the Agent's model
        rec = Recorder()
        v = self.fx.tell(rec)
        self.assertEqual(len(rec.requests), 1)
        b = rec.requests[0]
        self.assertEqual(b["model"], "claude-haiku-5-5")
        self.assertEqual(b["output_config"]["effort"], "medium")
        self.assertEqual(b["output_config"]["format"]["schema"], trend.SCHEMA)
        self.assertEqual(b["max_tokens"], trend.MAX_TOKENS)
        sent = b["messages"][0]["content"]
        for want in ("=== 2026-10-11 (Sun): no story kept ===", "=== 2026-10-12 (Mon): 2 sessions ===",
                     "Days with no story kept (gaps: nothing is known about them): 2026-10-11, 2026-10-13, 2026-10-14, 2026-10-16.",
                     'SAMPLE-DECISION-ONE (your words: "SAMPLE-QUOTE put the gate first")', "SAMPLE-CALL-ONE",
                     "What came out for this project: 1 note, 1 commit, 1 push; elsewhere: 1 server", "Notes: 20 - SAMPLE Plan", "SAMPLE-OPEN-B"):
            self.assertIn(want, sent)
        for gone in ("SAMPLETOOL", "SAMPLE-BEFORE-THE-WINDOW", "Note Map"):
            self.assertNotIn(gone, sent)
        self.assertLess(sent.index("2026-10-12 (Mon)"), sent.index("2026-10-15 (Thu)"))     # oldest first
        self.assertEqual(set(v), {"project", "name", "days", "trend", "stale", "cost_usd", "cached"})
        self.assertEqual((v["project"], v["name"], v["stale"], v["cached"]), ("sampleapp", "SampleApp", False, False))
        self.assertGreater(v["cost_usd"], 0)
        t = v["trend"]
        self.assertEqual(t["overview"], TOLD["overview"])
        self.assertEqual(t["threads"], [{"title": "The sample gate", "text": "SAMPLE-THREAD moved on two days.",
                                         "days": ["2026-10-12", "2026-10-17"]}])
        self.assertEqual(t["built_on"], [{"text": "SAMPLE-BUILT on the early call.", "days": ["2026-10-12", "2026-10-15"]}])
        self.assertEqual(t["finished"], [{"text": "SAMPLE-FINISHED the first walk", "day": "2026-10-15", "thread": 0}])
        self.assertEqual(t["still_open"], [{"text": "SAMPLE-OPEN-OLD", "since": None, "thread": None},
                                           {"text": "SAMPLE-OPEN-NEW", "since": "2026-10-15", "thread": 0}])
        self.assertEqual(t["heading"], TOLD["heading"])
        self.assertEqual((t["window"], t["days_told"], t["model"], t["cost_usd"]),
                         ({"from": "2026-10-11", "to": "2026-10-17"}, ["2026-10-12", "2026-10-15", "2026-10-17"],
                          "claude-haiku-5-5", v["cost_usd"]))
        self.assertEqual(model_api.spend_month(NOW)["calls"], 1)

    def test_a_finished_item_s_day_and_an_item_s_thread_are_kept_only_when_they_are_real(self):
        th = lambda title, text="SAMPLE text": {"title": title, "text": text, "days": ["2026-10-12"]}
        js = {"overview": "SAMPLE", "heading": "", "built_on": [],
              "threads": [th("SAMPLE-A"), th("SAMPLE-NO-TEXT", ""), None, th("SAMPLE-B")],   # the reply's 3 is the kept 1
              "finished": [{"text": "f%d" % i, "day": d, "thread": k} for i, (d, k) in enumerate([
                  ("2026-10-15", 0), ("2026-10-15", 3), ("2026-10-18", 0), ("2026-09-30", 3), ("junk", 0), (None, 0),
                  ("2026-10-12", 4), ("2026-10-12", -1), ("2026-10-12", 1), ("2026-10-12", True), ("2026-10-12", "0"), ("2026-10-12", 0.0)])],
              "still_open": [{"text": "o0", "since": "2026-10-12", "thread": 3}, {"text": "o1", "since": "2026-10-12", "thread": 2},
                             {"text": "o2", "since": "2026-10-12"}]}
        t = trend.clean(js, DAYS)
        self.assertEqual([x["title"] for x in t["threads"]], ["SAMPLE-A", "SAMPLE-B"])
        self.assertEqual([(x["day"], x["thread"]) for x in t["finished"]], [
            ("2026-10-15", 0), ("2026-10-15", 1), (None, 0), (None, 1), (None, 0), (None, 0),
            ("2026-10-12", None), ("2026-10-12", None), ("2026-10-12", None), ("2026-10-12", None), ("2026-10-12", None), ("2026-10-12", None)])
        self.assertEqual([x["thread"] for x in t["still_open"]], [1, None, None])
        self.assertEqual(trend.clean({"finished": ["SAMPLE as a bare line"]}, DAYS)["finished"],
                         [{"text": "SAMPLE as a bare line", "day": None, "thread": None}])

    def test_the_call_asks_for_a_finished_item_s_day_and_leaves_a_thread_optional(self):
        p = trend.SCHEMA["properties"]
        fin, opened = p["finished"]["items"], p["still_open"]["items"]
        self.assertEqual((fin["required"], sorted(fin["properties"]), fin["additionalProperties"]), (["text", "day"], ["day", "text", "thread"], False))
        self.assertEqual((opened["required"], sorted(opened["properties"])), (["text", "since"], ["since", "text", "thread"]))
        self.assertEqual({fin["properties"]["thread"]["type"], opened["properties"]["thread"]["type"]}, {"integer"})
        self.assertLess(list(p).index("threads"), list(p).index("finished"))     # the threads are written before what points at them
        self.assertIn("counting from 0", trend.SYSTEM)

    def test_a_trend_kept_before_the_day_and_the_thread_is_shown_as_it_was(self):
        self.fx.a_week()
        self.fx.tell(Recorder())
        p = trend.trend_path("sampleapp", self.fx.store_root)
        o = json.loads(p.read_text())
        o["trend"]["finished"] = ["SAMPLE-FINISHED the first walk"]
        o["trend"]["still_open"] = [{"text": "SAMPLE-OPEN-NEW", "since": "2026-10-15"}]
        p.write_text(json.dumps(o))
        v = self.fx.view()
        self.assertEqual((v["trend"], v["stale"]), (o["trend"], False))           # nothing is added to it
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            trend.print_view(v)
        self.assertIn("    - SAMPLE-FINISHED the first walk\n", out.getvalue())
        self.assertIn("    - SAMPLE-OPEN-NEW (since Thu 15 Oct)\n", out.getvalue())

    def test_a_finished_item_reads_as_its_line_however_it_was_kept(self):
        self.assertEqual([trend.finished_line(x) for x in ("SAMPLE bare", {"text": "SAMPLE placed", "day": "2026-10-15", "thread": 0},
                                                          {"text": "SAMPLE loose", "day": None, "thread": None})],
                         ["SAMPLE bare", "SAMPLE placed", "SAMPLE loose"])

    def test_the_command_says_a_finished_item_s_day(self):
        self.fx.a_week()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            trend.print_view(self.fx.tell(Recorder()))
        self.assertIn("    - SAMPLE-FINISHED the first walk (Thu 15 Oct)\n", out.getvalue())

    def test_a_re_press_is_kept_at_zero(self):
        self.fx.a_week()
        first = self.fx.tell(Recorder())
        again = self.fx.tell(must_not_send)
        self.assertEqual((again["cached"], again["cost_usd"], again["stale"]), (True, 0.0, False))
        self.assertEqual(again["trend"], first["trend"])
        v = self.fx.view()
        self.assertEqual((v["trend"], v["stale"], v["cost_usd"]), (first["trend"], False, 0.0))
        self.assertEqual(set(v), {"project", "name", "days", "trend", "stale", "cost_usd"})
        self.assertEqual(model_api.spend_month(NOW)["calls"], 1)

    def test_a_new_or_changed_story_makes_it_stale_and_it_is_told_again(self):
        fx = self.fx
        fx.a_week()
        self.assertEqual((fx.view()["trend"], fx.view()["stale"]), (None, False))   # nothing told yet: not stale
        fx.tell(Recorder())
        fx.put("2026-10-17", "5e551000-0000-0000-0000-000000000173", projects=("sampletool",), big_picture="SAMPLETOOL-MORE")
        self.assertFalse(fx.view()["stale"])                             # another project's story
        fx.put("2026-10-16", "5e551000-0000-0000-0000-000000000161", big_picture="SAMPLE-BP-NEW-DAY.")
        self.assertTrue(fx.view()["stale"])
        rec = Recorder()
        v = fx.tell(rec)
        self.assertEqual((len(rec.requests), v["cached"], v["stale"]), (1, False, False))
        self.assertIn("SAMPLE-BP-NEW-DAY.", rec.requests[0]["messages"][0]["content"])
        p = story.state_path(fx.sdir, "5e551000-0000-0000-0000-000000000171", "2026-10-17")
        st = json.loads(p.read_text())
        st["story"]["open"] = ["SAMPLE-OPEN-TODAY"]                       # today's story grew
        p.write_text(json.dumps(st))
        self.assertTrue(fx.view()["stale"])
        self.assertFalse(fx.tell(Recorder())["cached"])
        self.assertTrue(fx.view(now=NOW + timedelta(days=1))["stale"])   # the window moved on

    def test_the_cap_refuses_before_anything_is_sent(self):
        self.fx.a_week()
        m = model_api.month_of(NOW)
        (self.fx.config / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": model_api.MONTHLY_CAP_USD - 0.001, "calls": 1}}}))
        with self.assertRaisesRegex(model_api.CapReached, "nothing was sent"):
            self.fx.tell(must_not_send)
        self.assertFalse(trend.trend_path("sampleapp", self.fx.store_root).exists())
        self.assertIsNone(self.fx.view()["trend"])

    def test_no_story_in_the_window_is_nothing_to_tell(self):
        self.fx.put("2026-10-09", "5e551000-0000-0000-0000-000000000009", big_picture="SAMPLE-OLD")
        with self.assertRaisesRegex(trend.NothingToTell, "no story is kept for SampleApp"):
            self.fx.tell(must_not_send)

    def test_a_told_week_that_cannot_be_read_says_so_and_is_kept_when_it_is_told_again(self):
        self.fx.a_week()
        self.fx.tell(Recorder())
        p = trend.trend_path("sampleapp", self.fx.store_root)
        half = p.read_bytes()[:200]
        p.write_bytes(half)
        v = self.fx.view()
        self.assertEqual((v["trend"], v["unreadable"]), (None, {"trend": str(p), "stories": []}))

        def down(*a):
            raise model_api.ModelError("SAMPLE: no network")
        with self.assertRaises(model_api.ModelError):
            self.fx.tell(down)
        self.assertEqual(p.read_bytes(), half)
        v = self.fx.tell(Recorder())
        self.assertTrue(v["trend"]["overview"].startswith("SAMPLE-OVERVIEW"))
        self.assertEqual(p.with_name(p.name + ".unreadable").read_bytes(), half)
        self.assertNotIn("unreadable", self.fx.view())
        f = story.day_files(story.stories_dir(self.fx.store_root), DAYS[-1])[0]
        f.write_text("{ half")
        broken = {"trend": None, "stories": [str(f)]}
        self.assertEqual(self.fx.view()["unreadable"], broken)
        self.assertEqual([self.fx.tell(Recorder())["unreadable"], self.fx.tell(must_not_send)["unreadable"]], [broken] * 2)     # a press says it too

    def test_the_fake_answers_at_zero_with_no_key(self):
        self.fx.a_week()
        model_api.remove_key()
        v = trend.tell_trend("sampleapp", self.fx.projects(), self.fx.vault, store_root=self.fx.store_root, now=NOW,
                             roots=[self.fx.home], fake=True)
        self.assertEqual(v["cost_usd"], 0.0)
        self.assertIn("fake trend over 3 days", v["trend"]["overview"])
        self.assertEqual(v["trend"]["threads"][0]["days"], ["2026-10-12", "2026-10-15", "2026-10-17"])


class OneProjectCase(Base):
    """A session of two projects is in both their weeks: each week names the other, tells what came out for it apart from the rest, and
    the model is told to leave the other's work out."""

    def test_the_week_names_a_session_s_other_projects_and_what_came_out_for_this_one_apart(self):
        self.fx.put("2026-10-15", "5e551000-0000-0000-0000-000000000151", projects=("sampleapp", "sampletool"), started="2026-10-15T01:00:00Z",
                    big_picture="SAMPLE-BP-SHARED.", decisions=[decision("SAMPLE-RULING", quote="SAMPLE-HIS"), decision("SAMPLE-CALL", by="claude")],
                    outputs=[output("note", "x", "01_Projects/SampleApp/21 - SAMPLE Here.md"), output("note", "x", "01_Projects/SampleTool/31 - SAMPLE There.md"),
                             output("commit", "SAMPLE a", "abc1234", "sampleapp"), output("commit", "SAMPLE b", "abc1235", "vault"),
                             output("push", "pushed sampletool", None, "sampletool")], open_=["SAMPLE-OPEN-SHARED"])
        self.fx.put("2026-10-15", "5e551000-0000-0000-0000-000000000152", started="2026-10-15T02:00:00Z", big_picture="SAMPLE-BP-ALONE.", open_=["SAMPLE-OPEN-ALONE"])
        self.fx.put("2026-10-16", "5e551000-0000-0000-0000-000000000151", big_picture="SAMPLE-BP-NEXT-DAY.", open_=["SAMPLE-OPEN-SHARED"])   # on this one alone
        rec = Recorder()
        self.fx.tell(rec)
        sent = rec.requests[0]["messages"][0]["content"]
        self.assertTrue(sent.startswith("Project: SampleApp\n"))
        self.assertIn("\nThis project: SampleApp, its vault folders 01_Projects/SampleApp, its repos sampleapp.", sent)
        self.assertRegex(sent, r"(?m)^  - \[10:00–10:00 KST\] \(also worked on: SampleTool\) SAMPLE-BP-SHARED\.$")
        self.assertRegex(sent, r"(?m)^  - \[11:00–11:00 KST\] SAMPLE-BP-ALONE\.$")
        self.assertIn("  - (also worked on: SampleTool) SAMPLE-BP-NEXT-DAY.\n", sent)   # what it left open before may be the other's
        self.assertIn("What came out for this project: 1 note, 1 commit; elsewhere: 1 note, 1 commit, 1 push\n  Notes: 21 - SAMPLE Here\n", sent)
        self.assertNotIn("31 - SAMPLE There", sent)                      # another project's note is counted, not named
        for shared in ('SAMPLE-RULING (your words: "SAMPLE-HIS") (shared)', "SAMPLE-CALL (shared)", "SAMPLE-OPEN-SHARED (shared)"):
            self.assertIn("  - %s\n" % shared, sent)                     # its lines say which session kind they are from
        self.assertIn("  - SAMPLE-OPEN-ALONE\n", sent)
        self.assertEqual(self.fx.days()[4]["outputs"], {"notes": 2, "commits": 2, "pushes": 1, "servers": 0})       # the page's counts are as they were
        self.fx.tell(must_not_send)
        other = Recorder()
        self.fx.tell(other, pid="sampletool")
        self.assertIn("What came out for this project: 1 note, 1 push; elsewhere: 1 note, 2 commits\n  Notes: 31 - SAMPLE There\n", other.requests[0]["messages"][0]["content"])

    def test_the_rule_is_the_day_s(self):
        for rule in ("Tell only this project's part", "leave out every line that is about another one, even when its session also worked here",
                     "When you cannot tell whose a line is, leave it out of threads, built_on, finished and still_open", "misleads more than a missing one"):
            self.assertIn(rule, trend.SYSTEM)

    def test_the_week_never_asks_for_its_own_telling(self):
        self.assertIn("Leave out an item that only asks for this project's own day or week to be told or refreshed: this telling is that.", trend.SYSTEM)


class SentLineCase(Base):
    """The Agent tab tells the owner what Tell the week sends (Trend's clause of radio_web.SENT_LINE): every line is of a kind that clause names,
    whole. A line under a head is read by that head; one of no kind here is a new one, and the sentence is changed first. The words of a line are
    the ones its story holds ({T}), so a part put before, between or after them is a new one too."""
    D, WEEK, WHO = r"\d{4}-\d\d-\d\d", "the week's kept stories", "the project's name, vault folders and repos"
    N = r"\d+ (?:notes?|commits?|push(?:es)?|servers?)"
    OUT, HIS, WORDS, CLAUDES, OPEN = "how much came out for this project and how much elsewhere", "your decisions", "with your own words beside them", "Claude's", "open items"
    HEADS = [(r"Project: SampleApp", WHO), (r"This project: SampleApp, its vault folders 01_Projects/SampleApp, its repos sampleapp\. What came out elsewhere is another project's, or of the vault they share\.", WHO),
             (r"A line marked \(shared\) is from a session that also worked on other projects; its big picture names them\.", WEEK),
             (r"The window: the last 7 days, %s to %s \(KST\)\. Today is %s; its stories may still grow\." % (D, D, D), WEEK),
             (r"Days with no story kept \(gaps: nothing is known about them\): (?:none|%s(?:, %s)*)\." % (D, D), WEEK),
             (r"=== %s \(\w{3}\): (?:no story kept|\d+ sessions?) ===" % D, WEEK), (r"Big picture, session by session:", "its big picture"),
             (r"Your decisions:", HIS), (r"Claude's own calls:(?: \d+)?", CLAUDES),
             (r"What came out for this project: (?:nothing|%s(?:, %s)*)(?:; elsewhere: %s(?:, %s)*)?" % (N, N, N, N), OUT), (r"Open at the end of the day:", OPEN)]
    # Under each head: its line, and the parts of it that are of a kind of their own.
    UNDER = {"Big picture, session by session:": (r"  - (?P<when>\[\d\d:\d\d–\d\d:\d\d KST\] )?(?P<also>\(also worked on: SampleTool\) )?(?:{T}|\(no big picture\))",
                                                  {"when": "when each session ran", "also": "the names of the other projects it worked on"}),
             "Your decisions:": (r"  (?:- {T}(?P<his> \(your words: \"{T}\"\))?(?: \(shared\))?|\(none\))", {"his": WORDS}),
             "Claude's own calls:": (r"  (?:- {T}(?: \(shared\))?|\(none\)|\(\+\d+ more\))", {}), "What came out for this project:": (r"  Notes: {T}(?:; {T})*(?: \(\+\d+ more\))?", {}),
             "Open at the end of the day:": (r"  (?:- {T}(?: \(shared\))?|\(none\))", {})}
    CALL = r"SAMPLE-CALL \d+ y+…?"                                       # the long week's: cut where a line is cut

    def texts(self):
        """Every text the kept stories of SampleApp hold, with the titles of their notes: what a line's words can be."""
        out = {"SAMPLE"}
        for p in self.fx.sdir.glob("*/*.json"):
            s = json.loads(p.read_text())["story"]
            out.update([s["big_picture"]] + s["open"] + [x for d in s["decisions"] for x in (d["text"], d["quote"]) if x] +
                       [story.note_title(o["ref"]) for o in s["outputs"] if o["kind"] == "note"])
        return "(?:%s|%s)" % ("|".join(re.escape(x) for x in sorted(out - {""})), self.CALL)

    def kinds_of(self, text, said="SAMPLE"):
        """[(the line, the kinds it is of)], each line read whole."""
        out, under = [], None
        for line in [x for x in text.split("\n") if x]:
            if line.startswith("  ") and under:
                m = None if line == "  (cut)" else re.fullmatch(self.UNDER[under][0].replace("{T}", said), line)
                kinds = [k for rx, k in self.HEADS if re.fullmatch(rx, under + ("" if under != "What came out for this project:" else " nothing"))] if m or line == "  (cut)" else []
                kinds += ["note titles"] if m and line.startswith("  Notes: ") else []
                kinds += [k for part, k in self.UNDER[under][1].items() if m and m[part]]
            else:
                kinds = [k for rx, k in self.HEADS if re.fullmatch(rx, line)]
                under = next((h for h in self.UNDER if line.startswith(h)), None)
            out.append((line, kinds))
        return out

    def clause(self):
        """What the sentence says of Tell the week, and of nothing else."""
        clause = radio_web.SENT_LINE[radio_web.SENT_LINE.index("Trend's Tell the week sends "):]
        return clause[:clause.index(". ") + 1]

    def test_every_line_of_the_week_is_of_a_kind_the_owner_was_told(self):
        self.fx.a_week()
        self.fx.put("2026-10-16", "5e551000-0000-0000-0000-000000000161", projects=("sampleapp", "sampletool"), started="2026-10-16T01:00:00Z",
                    big_picture="SAMPLE-SHARED.", decisions=[decision("SAMPLE-HIS", quote="SAMPLE-WORDS"), decision("SAMPLE-ITS", by="claude")], open_=["SAMPLE-OPEN-SHARED"])
        rec = Recorder()
        self.fx.tell(rec)
        said = self.texts()
        who, long = story.project_of("sampleapp", PROJECTS["projects"]), {"id": "s", "started": None, "last": None, "big_picture": "SAMPLE", "open": [], "outputs": [],
                                                                          "decisions": [decision("SAMPLE-CALL %d %s" % (n, "y" * 280), by="claude") for n in range(300)]}
        seen, week = set(), rec.requests[0]["messages"][0]["content"]
        for text in (week, trend._render(who, {d: [long] for d in DAYS}, DAYS, 3), trend._render(who, {d: [long] for d in DAYS}, DAYS, 4)):
            for line, kinds in self.kinds_of(text, said):
                self.assertTrue(kinds, line)
                seen.update(kinds)
        for block in trend._render(who, {d: [long] for d in DAYS}, DAYS, 0, share=500).split("\n\n")[1:]:       # a day cut to its share ends inside a line
            self.assertEqual([x for x, kinds in self.kinds_of(block, said)[:-2] if not kinds], [])
            self.assertEqual(self.kinds_of(block, said)[-1], ("  (cut)", [self.CLAUDES]))
        for kind in seen:
            self.assertIn(kind, self.clause())
        self.assertEqual(seen, {self.WHO, self.WEEK, "its big picture", "the names of the other projects it worked on", "when each session ran", self.HIS, self.WORDS, self.CLAUDES,
                                self.OUT, "note titles", self.OPEN})
        for new in ("SAMPLE: a line of its own", "Your prompts:", "Your decisions: SAMPLE", "=== SAMPLE ===", "What came out for this project: SAMPLE a commit's subject"):
            self.assertEqual(self.kinds_of(new)[0][1], [], new)
        self.assertEqual(self.kinds_of("What came out for this project: 1 note\n  Commits: SAMPLE")[1][1], [])
        lines = [x for x, _kinds in self.kinds_of(week, said)]                   # nor is a line of the week with a part put in it or after it
        for k, x in enumerate(lines):
            text = max(re.findall(r"SAMPLE[^()\[\]\"]*", x), key=len, default=None)
            for new in [x + " (at 14:00)"] + ([x.replace(text, "(in SAMPLE-DIR) " + text, 1)] if text else []):
                self.assertEqual(self.kinds_of("\n".join(lines[:k] + [new]), said)[-1][1], [], new)


class CondenseCase(unittest.TestCase):
    def setUp(self):
        self.WHO = story.project_of("sampleapp", PROJECTS["projects"])

    def week(self, sessions):
        return {d: sessions for d in DAYS}

    def test_the_input_is_bounded_note_titles_first_then_claudes_calls(self):
        notes = [output("note", "n", "01_Projects/SampleApp/%04d - SAMPLE %s.md" % (i, "x" * 110)) for i in range(400)]
        s = {"id": "s", "started": None, "last": None, "big_picture": "SAMPLE-BP.", "open": ["SAMPLE-OPEN"],
             "decisions": [decision("SAMPLE-YOURS", quote="SAMPLE-HIS-WORDS"), decision("SAMPLE-CALL", by="claude")],
             "outputs": notes}
        text = trend.condense(self.WHO, self.week([s, dict(s, id="t")]), DAYS)
        self.assertLessEqual(len(text), trend.INPUT_CHARS)
        self.assertIn("(+392 more)", text)                    # 8 titles a day kept of 400 (both sessions wrote the same)
        self.assertIn("What came out for this project: 400 notes", text)
        self.assertIn('SAMPLE-YOURS (your words: "SAMPLE-HIS-WORDS")', text)
        self.assertIn("  - SAMPLE-CALL", text)
        calls = [decision("SAMPLE-CALL-%04d %s" % (i, "y" * 250), by="claude") for i in range(300)]
        big = dict(s, decisions=s["decisions"] + calls)
        text = trend.condense(self.WHO, self.week([big, dict(big, id="t")]), DAYS)
        self.assertLessEqual(len(text), trend.INPUT_CHARS)
        self.assertNotIn("Notes:", text)
        self.assertIn('SAMPLE-YOURS (your words: "SAMPLE-HIS-WORDS")', text)   # his decisions stay
        self.assertTrue("Claude's own calls: 602" in text or "(+597 more)" in text)
        self.assertEqual(text, trend.condense(self.WHO, self.week([big, dict(big, id="t")]), DAYS))  # deterministic

    def test_a_week_still_too_long_is_cut_by_day(self):
        yours = [decision("SAMPLE-MINE-%04d %s" % (i, "z" * 280), quote="q") for i in range(200)]
        s = {"id": "s", "started": None, "last": None, "big_picture": "SAMPLE-BP.", "open": [], "decisions": yours,
             "outputs": []}
        text = trend.condense(self.WHO, self.week([s]), DAYS)
        self.assertLessEqual(len(text), trend.INPUT_CHARS)
        self.assertEqual(text.count("(cut)"), 7)
        for d in DAYS:
            self.assertIn("=== %s" % d, text)


class CliCase(Base):
    def run_cli(self, *args):
        env = dict(os.environ, HOME=str(self.fx.home), QUORUM_VAULT=str(self.fx.vault), QUORUM_RADIO_NOW=NOW.isoformat(),
                   QUORUM_RADIO_STORE=str(self.fx.store_root), QUORUM_CONFIG_DIR=str(self.fx.config))
        env.pop("QUORUM_MODEL_FAKE", None)
        return subprocess.run([sys.executable, str(HERE / "trend.py")] + list(args), env=env, capture_output=True, text=True)

    def test_the_days_then_a_fake_telling(self):
        self.fx.a_week()
        p = self.run_cli("sampleapp")
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], "SampleApp — the last 7 days, Sun 11 Oct to Sat 17 Oct (KST)")
        self.assertIn("  Sun 11 Oct  no story kept", lines)
        self.assertTrue(any(l.startswith("  Mon 12 Oct  2 sessions · 3 decisions (1 yours, 2 Claude's) · 1 notes") for l in lines))
        self.assertIn("SAMPLE-BP-EARLY: the sample gate is planned.", p.stdout)
        self.assertNotIn("It waits on a walk", p.stdout)                 # the first sentence only
        self.assertIn("Trend: not told yet", p.stdout)
        p = self.run_cli("sampleapp", "--tell", "--fake")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("A fake trend over 3 days", p.stdout)
        p = self.run_cli("sampleapp", "--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        v = json.loads(p.stdout)
        self.assertEqual((len(v["days"]), v["stale"], bool(v["trend"])), (7, False, True))
        p = self.run_cli("sampleapp", "--tell", "--fake")
        self.assertIn("kept from before", p.stdout)

    def test_a_file_that_cannot_be_read_is_said_as_the_page_says_it(self):
        # "not told yet" stood for a told week whose file was cut short, and a day lost a story without a word.
        self.fx.a_week()
        self.fx.tell(Recorder())
        p = trend.trend_path("sampleapp", self.fx.store_root)
        p.write_bytes(p.read_bytes()[:200])
        r = self.run_cli("sampleapp")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Trend: the week told last cannot be read: its file is broken (%s). quorum trend sampleapp --tell tells it again "
                      "(one call, about a cent or two); the broken file is kept beside it" % p, r.stdout)
        self.assertNotIn("not told yet", r.stdout)
        self.assertNotIn("kept stories", r.stdout)
        fs = [story.day_files(self.fx.sdir, d)[0] for d in ("2026-10-12", "2026-10-15")]
        line = "a kept story of these days cannot be read, so a day may be missing work: %s"
        fs[0].write_text("{ half")
        self.assertIn("  " + line % fs[0], self.run_cli("sampleapp").stdout)
        fs[1].write_text("{ half")
        said = "  2 kept stories of these days cannot be read, so a day may be missing work: %s, %s" % tuple(fs)
        self.assertIn(said, self.run_cli("sampleapp").stdout)
        r = self.run_cli("sampleapp", "--tell", "--fake")            # told from what can be read, and it says so
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("A fake trend over", r.stdout)
        self.assertIn(said, r.stdout)
        self.assertNotIn("told last cannot be read", r.stdout)
        self.assertTrue(p.with_name(p.name + ".unreadable").exists())

    def test_refusals(self):
        self.assertEqual(self.run_cli("nope").returncode, 2)
        self.assertEqual(self.run_cli("sampleapp", "--week").returncode, 2)
        p = self.run_cli("sampletool", "--tell", "--fake")
        self.assertEqual(p.returncode, 1)
        self.assertIn("no story is kept for SampleTool", p.stderr)
        self.assertEqual(self.run_cli("--help").returncode, 0)


if __name__ == "__main__":
    unittest.main()
