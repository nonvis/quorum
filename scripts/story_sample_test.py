#!/usr/bin/env python3
"""Tests for scripts/story_sample.py — the SAMPLE day the page walk renders (make web-walk): what the walk's
checks lean on is there (eight rows on the pinned day, seven told and one not, one live with news and the
longest headline, every kind of output, an earlier kept day), and every word of it is made up.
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


class SampleCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.fx, cls.info = story_sample.build(cls.tmp.name)
        pr = {k: dict(v, active=True) for k, v in cls.fx.projects().items()}
        cls.projects = pr
        cls.day = story.project_story(story_sample.PROJECT, pr, cls.fx.vault, store_root=cls.fx.store_root,
                                      now=story_sample.NOW, roots=cls.fx.roots, home=str(cls.fx.home))
        cls.told = [s for s in cls.day["sessions"] if s["story"]]

    @classmethod
    def tearDownClass(cls):
        cls.fx.restore()
        cls.tmp.cleanup()

    def test_one_project_and_the_pinned_day(self):
        self.assertEqual(list(self.projects), [story_sample.PROJECT])
        self.assertEqual(self.day["day"], story_sample.DAY)
        self.assertEqual(self.info["now"], "2026-10-17T13:30:00Z")           # 22:30 KST, whatever the host's zone

    def test_eight_rows_seven_told_one_not_one_live_with_news(self):
        self.assertEqual((len(self.day["sessions"]), len(self.told)), (8, 7))
        live = [s for s in self.day["sessions"] if s["live"]]
        self.assertEqual(len(live), 1)
        self.assertTrue(live[0]["story"] and live[0]["pending"] > 0)          # told, and written to since: news
        self.assertEqual(live[0]["id"], self.info["live"])
        [untold] = [s for s in self.day["sessions"] if not s["story"]]
        self.assertIn("SAMPLE", untold["first_prompt"])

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

    def test_an_earlier_day_is_kept_and_reads_from_the_store(self):
        v = story.overview(self.projects, self.fx.vault, store_root=self.fx.store_root, now=story_sample.NOW,
                           roots=self.fx.roots, home=str(self.fx.home))
        [p] = v["projects"]
        cells = dict(zip(v["days"], p["cells"]))
        self.assertEqual((cells[story_sample.DAY], cells[story_sample.EARLIER]), (7, 2))
        self.assertEqual(p["today"], {"sessions": 8, "live": 1})
        d = story.day_story(story_sample.PROJECT, self.projects, self.fx.vault, story_sample.EARLIER,
                            store_root=self.fx.store_root, now=story_sample.NOW)
        self.assertEqual(len(d["sessions"]), 2)
        self.assertTrue(all("SAMPLE" in s["story"]["headline"] for s in d["sessions"]))

    def test_every_check_was_answered_by_the_scripted_model_and_the_key_is_the_fixture_s(self):
        checks = [c for f in (self.fx.store_root / "stories").rglob("5a3b1e*.json") for c in json.loads(f.read_text())["checks"]]
        self.assertGreaterEqual(len(checks), 9)
        self.assertTrue(all(c["tokens"] for c in checks))
        self.assertTrue((self.fx.config / "anthropic.key").read_text().strip().endswith("abcd"))

    def test_the_cli_prints_where_things_are(self):
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, str(HERE / "story_sample.py"), d], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            info = json.loads(p.stdout)
            self.assertEqual(set(info), {"home", "vault", "store", "config", "now", "project", "day", "earlier", "live",
                                         "long_headline", "rows", "earlier_rows"})
            self.assertEqual((info["project"], info["rows"], info["earlier_rows"]), ("sampleapp", 8, 2))
            for k in ("home", "vault", "store", "config"):
                self.assertTrue(Path(info[k]).is_dir(), k)
            for argv, code in (([], 2), ([d, d], 2), ([d], 2), (["--help"], 0)):      # no directory, two, one in use, help
                p = subprocess.run([sys.executable, str(HERE / "story_sample.py")] + argv, capture_output=True, text=True)
                self.assertEqual((p.returncode, p.stdout), (code, ""), argv)


if __name__ == "__main__":
    unittest.main()
