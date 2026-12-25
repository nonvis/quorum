#!/usr/bin/env python3
"""Tests for scripts/story_sample.py — the SAMPLE day the page walk renders (make web-walk): what the walk's
checks lean on is there (nine rows on the pinned day: seven told, one begun the day before with no words today and one
not told; one live with news and the longest headline, every kind of output, an earlier kept day), and every word of it is
made up.
Run: python3 scripts/story_sample_test.py
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import story  # noqa: E402
import story_sample  # noqa: E402
import trend  # noqa: E402


class SampleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fx, cls.info = story_sample.build(cls.tmp.name)
        pr = {k: dict(v, active=True) for k, v in cls.fx.projects().items()}
        cls.projects = pr
        cls.day = story.project_story(story_sample.PROJECT, pr, cls.fx.vault, store_root=cls.fx.store_root,
                                      now=story_sample.NOW, roots=cls.fx.roots, home=str(cls.fx.home))
        cls.told = [s for s in cls.day["sessions"] if s["story"] and s["story"]["big_picture"]]

    @classmethod
    def tearDownClass(cls):
        cls.fx.restore()
        cls.tmp.cleanup()

    def test_one_project_and_the_pinned_day(self):
        self.assertEqual(list(self.projects), [story_sample.PROJECT])
        self.assertEqual(self.day["day"], story_sample.DAY)
        self.assertEqual(self.info["now"], "2026-10-17T13:30:00Z")           # 22:30 KST, whatever the host's zone

    def test_nine_rows_seven_told_one_carried_one_not_one_live_with_news(self):
        self.assertEqual((len(self.day["sessions"]), len(self.told)), (9, 7))
        live = [s for s in self.day["sessions"] if s["live"]]
        self.assertEqual(len(live), 1)
        self.assertTrue(live[0]["story"] and live[0]["pending"] > 0)          # told, and written to since: news
        self.assertEqual(live[0]["id"], self.info["live"])
        [untold] = [s for s in self.day["sessions"] if not s["story"]]
        self.assertIn("SAMPLE", untold["first_prompt"])
        self.assertNotIn("carried", untold)                                  # it began today: there is no line to carry

    def test_one_session_began_the_day_before_and_has_no_words_today(self):
        [s] = [s for s in self.day["sessions"] if s.get("carried")]
        want = self.info["carried"]
        self.assertEqual((s["id"], s["carried"]["headline"], s["carried"]["day"]), (want["id"], want["headline"], story_sample.EARLIER))
        self.assertEqual((s["carried"]["big_picture"], s["carried"]["open"]), (want["big_picture"], want["open"]))
        self.assertEqual((len(s["carried"]["open"]), s["first_prompt"]), (3, None))         # nothing of his today: its row had only its id
        self.assertEqual((s["story"]["big_picture"], s["story"]["decisions"], [o["kind"] for o in s["story"]["outputs"]]), ("", [], ["commit"] * 2))
        self.assertEqual(s["last_check_usd"], 0.0)
        self.assertEqual(self.info["open"], sum(len(x["story"]["open"]) for x in self.told) + 3)

    def test_each_told_session_has_a_headline_and_a_route_at_their_limits(self):
        for s in self.told:
            st = s["story"]
            self.assertIn(len(st["headline"].split()), (6, 7, 8), st["headline"])
            self.assertIn("SAMPLE", st["headline"])
            self.assertEqual(len(st["route"]), 6, st["headline"])
            self.assertTrue(all(1 <= len(x["label"].split()) <= 3 for x in st["route"]), st["route"])
        states = {x["state"] for s in self.told for x in s["story"]["route"]}
        self.assertEqual(states, {"done", "now", "todo", "stuck"})

    def test_the_live_row_carries_the_longest_headline_the_walk_reads_whole(self):
        [live] = [s for s in self.told if s["live"]]
        head = live["story"]["headline"]
        self.assertEqual(head, self.info["long_headline"])
        self.assertEqual((len(head.split()), len(head)), (8, 58))            # a headline at the limits the walk reads whole
        self.assertTrue(live["story"]["now"])
        self.assertGreaterEqual(len(live["story"]["open"]), 1)

    def test_decisions_by_both_every_kind_of_output_and_open_items(self):
        who = {d["by"] for s in self.told for d in s["story"]["decisions"]}
        self.assertEqual(who, {"you", "claude"})
        self.assertTrue(all(s["story"]["decisions"] for s in self.told))
        self.assertTrue(all(d["quote"] for s in self.told for d in s["story"]["decisions"] if d["by"] == "you"))
        kinds = {o["kind"] for s in self.told for o in s["story"]["outputs"]}
        self.assertEqual(kinds, {"note", "commit", "push", "server"})
        self.assertTrue(all(o["at"] for s in self.told for o in s["story"]["outputs"]))
        self.assertGreater(sum(len(s["story"]["open"]) for s in self.told), 0)

    def test_the_day_is_told_and_so_was_the_day_before(self):
        now, before = self.day["telling"], story.day_story(story_sample.PROJECT, self.projects, self.fx.vault, story_sample.EARLIER,
                                                           store_root=self.fx.store_root, now=story_sample.NOW)["telling"]
        self.assertEqual([(t["day"], t["stale"], len(t["waiting"]), len(t["next"])) for t in (now, before)],
                         [(story_sample.DAY, False, 4, 4), (story_sample.EARLIER, False, 1, 1)])
        ids = {s["id"] for s in self.day["sessions"]}
        for t, scripted in ((now, story_sample.TELLING), (before, story_sample.TELLING_BEFORE)):
            for key in ("waiting", "next"):
                self.assertEqual([x["text"] for x in t[key]], [x["text"] for x in scripted[key]])      # none was dropped: each rests on a line of the day
            self.assertEqual(t["standing"], scripted["standing"])                                      # nor cut: within its words
            self.assertTrue(all("SAMPLE" in x for x in [t["standing"]] + [x["text"] for x in t["waiting"] + t["next"]] + [s["title"] for s in t["sessions"]]))
        on = {i for x in now["waiting"] + now["next"] for i in x["sessions"]}
        self.assertIn(self.info["carried"]["id"], on)                                                  # one rests on the session that has only its line
        review = story_sample.SID % 12
        self.assertEqual(on - ids, {review})                                                           # and one on a session with no part in today
        self.assertEqual(now["next"][-1], dict(before["next"][0], since=story_sample.EARLIER))         # kept from the day before, as it was
        self.assertEqual([x.get("since") for x in now["waiting"] + now["next"][:-1]], [None] * 3 + [story_sample.EARLIER] + [None] * 3)      # and one of today's rests on a line the day before told
        self.assertGreater(len(now["standing"].split()), 40)
        for k, day in (("file", story_sample.DAY), ("earlier", story_sample.EARLIER)):
            self.assertEqual(Path(self.info["telling"][k]), story.day_path(self.fx.store_root.resolve() / "stories", story_sample.PROJECT, day))
            self.assertEqual(json.loads(Path(self.info["telling"][k]).read_text())["dropped"], 0)

    def test_an_earlier_day_is_kept_and_reads_from_the_store(self):
        v = story.overview(self.projects, self.fx.vault, store_root=self.fx.store_root, now=story_sample.NOW,
                           roots=self.fx.roots, home=str(self.fx.home))
        [p] = v["projects"]
        cells = dict(zip(v["days"], p["cells"]))
        self.assertEqual((cells[story_sample.DAY], cells[story_sample.EARLIER]), (8, 3))
        self.assertEqual(p["today"], {"sessions": 9, "live": 1})
        d = story.day_story(story_sample.PROJECT, self.projects, self.fx.vault, story_sample.EARLIER,
                            store_root=self.fx.store_root, now=story_sample.NOW)
        self.assertEqual(len(d["sessions"]), 3)
        self.assertTrue(all("SAMPLE" in s["story"]["headline"] for s in d["sessions"]))

    def week(self):
        return trend.trend_view(story_sample.PROJECT, self.projects, self.fx.vault, store_root=self.fx.store_root,
                                now=story_sample.NOW, roots=self.fx.roots, home=str(self.fx.home))

    def test_a_week_of_stories_with_two_gap_days(self):
        days = self.week()["days"]
        self.assertEqual((days[0]["day"], days[-1]["day"], len(days)), ("2026-10-11", story_sample.DAY, 7))
        self.assertEqual([d["day"] for d in days if not d["has_story"]], self.info["trend"]["gaps"])
        self.assertEqual(self.info["trend"]["gaps"], ["2026-10-12", "2026-10-14"])
        for d in days:
            if d["has_story"]:
                self.assertGreater(min(d["sessions"], d["decisions_you"], d["decisions_claude"], d["outputs"]["commits"]), 0, d["day"])
                self.assertTrue(all(x.startswith("SAMPLE") for x in d["big_pictures"] + d["open"]), d["day"])

    def test_a_told_trend_the_walk_draws(self):
        v = self.week()
        t = v["trend"]
        self.assertFalse(v["stale"])
        self.assertEqual({k: len(t[k]) for k in ("threads", "built_on", "finished", "still_open")},
                         {"threads": 4, "built_on": 2, "finished": 3, "still_open": 7})
        kept = {d["day"] for d in v["days"] if d["has_story"]}
        for x in t["threads"] + t["built_on"]:
            self.assertTrue(x["days"] and set(x["days"]) <= kept, x)      # a gap day carries no work
        self.assertIn(1, [len(x["days"]) for x in t["threads"]])          # a thread of one day, and one over the whole week
        self.assertIn([story_sample.WEEK[0], story_sample.DAY], [[x["days"][0], x["days"][-1]] for x in t["threads"]])
        since = [x["since"] for x in t["still_open"]]
        self.assertEqual((since.count(None), since.count(story_sample.DAY)), (1, 2))      # one from before the week, two from today
        said = [t["overview"], t["heading"]] + [x["title"] for x in t["threads"]] + [x["text"] for k in ("threads", "built_on", "still_open") for x in t[k]]
        self.assertTrue(all("SAMPLE" in x for x in said + [x["text"] for x in t["finished"]]))
        self.assertEqual([(x["day"], x["thread"]) for x in t["finished"]], [(story_sample.DAY, 1), (story_sample.EARLIER, 3), (story_sample.DAY, None)])
        self.assertEqual([x["thread"] for x in t["still_open"]], [None, 1, None, 1, 0, None, None])
        self.assertGreater(max(len(x["text"]) for x in t["still_open"]), 100)             # one longer than its line
        words = [len(t[k].split()) for k in ("overview", "heading")]                      # as long as a real week's: the page reads both in place
        self.assertTrue(95 <= words[0] <= 110 and 32 <= words[1] <= 40, words)
        self.assertEqual(Path(self.info["trend"]["file"]), trend.trend_path(story_sample.PROJECT, self.fx.store_root).resolve())

    def test_the_week_is_not_on_the_day_s_ledger(self):
        # Story's page says the month's spend: the day must read as it did before the week was added.
        checks = [c for d in (story_sample.DAY, story_sample.EARLIER) for f in story.day_files(self.fx.store_root / "stories", d)
                  for c in json.loads(f.read_text())["checks"]]
        spent = json.loads((self.fx.config / "anthropic-spend.json").read_text())["months"]["2026-10"]
        told = [json.loads(Path(self.info["telling"][k]).read_text())["telling"]["cost_usd"] for k in ("file", "earlier")]
        self.assertEqual(spent["calls"], len([c for c in checks if c["tokens"]]) + 2)              # and each of the two days told once
        self.assertAlmostEqual(spent["usd"], sum(c["cost_usd"] for c in checks) + sum(told), places=4)

    def test_every_check_was_answered_by_the_scripted_model_and_the_key_is_the_fixture_s(self):
        checks = [c for f in (self.fx.store_root / "stories").rglob("5a3b1e*.json") for c in json.loads(f.read_text())["checks"]]
        self.assertGreaterEqual(len(checks), 9)
        self.assertEqual(len([c for c in checks if not c["tokens"]]), 1)      # the day of tools alone was checked with no call
        self.assertTrue((self.fx.config / "anthropic.key").read_text().strip().endswith("abcd"))

    def test_the_cli_prints_where_things_are(self):
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, str(HERE / "story_sample.py"), d], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            info = json.loads(p.stdout)
            self.assertEqual(set(info), {"home", "vault", "store", "config", "now", "project", "day", "earlier", "live",
                                         "long_headline", "rows", "earlier_rows", "trend", "carried", "open", "telling"})
            self.assertEqual((info["project"], info["rows"], info["earlier_rows"]), ("sampleapp", 9, 3))
            for k in ("home", "vault", "store", "config"):
                self.assertTrue(Path(info[k]).is_dir(), k)
            for argv, code in (([], 2), ([d, d], 2), ([d], 2), (["--help"], 0)):      # no directory, two, one in use, help
                p = subprocess.run([sys.executable, str(HERE / "story_sample.py")] + argv, capture_output=True, text=True)
                self.assertEqual((p.returncode, p.stdout), (code, ""), argv)


if __name__ == "__main__":
    unittest.main()
