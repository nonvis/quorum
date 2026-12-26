#!/usr/bin/env python3
"""A SAMPLE home, vault, store and config for the page walk (make web-walk): one project, one pinned KST day of
seven told sessions (one of them live, written to since its last check, under the longest headline), one that began
the day before and has only run tools since midnight, and one not told, and one earlier kept day, each of the two days told in words; for Trend, the week around them (three more kept days, two gaps) and that week
told once. Built with story_test.py's fixture helpers through the story code itself, each
check answered by a scripted model: never the network, never a real key. Every word in it is made up.

  python3 scripts/story_sample.py <dir>     one JSON line: where things are, the pinned clock, the live session
"""
import contextlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import story  # noqa: E402
import story_test  # noqa: E402
import trend  # noqa: E402

NOW = datetime(2026, 10, 17, 13, 30, tzinfo=timezone.utc)      # Sat 17 Oct, 22:30 KST: the walk's clock
DAY, EARLIER = "2026-10-17", "2026-10-16"
WEEK = trend.window(NOW)                                       # Sun 11 to Sat 17 Oct
PROJECT = "sampleapp"
LONG_HEADLINE = "Migrating SAMPLE order ledgers onto monthly tables, staged"   # 8 words, 58 characters
# The session begun the day before: what its row carries into today, as its last kept story left it.
CARRIED = {"headline": "SAMPLE search index rebuilt in four parts", "big_picture": "SAMPLE: the search index is being rebuilt in four parts. "
           "Three are built and counted against the old index, and the fourth is running.",
           "open": ["SAMPLE: part four is still building", "SAMPLE: the old index goes only when he says so",
                    "SAMPLE: the search page still reads the old index"]}
SID = "5a3b1e%02d-0000-4000-8000-000000000000"
NOTES = "01_Projects/SampleApp/"


class SampleFixture(story_test.StoryFixture):
    PROJECTS = {"v": 1, "projects": {PROJECT: dict(story_test.StoryFixture.PROJECTS["projects"][PROJECT])}}


def at(day, h, m=0):
    """A KST wall-clock time on `day`, as a moment."""
    return (datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=story.KST) + timedelta(hours=h, minutes=m)).astimezone(timezone.utc)


def stops(*labels, last="done"):
    """A route: every stop done but the last, which is `last`."""
    return [{"label": x, "state": "done"} for x in labels[:-1]] + [{"label": labels[-1], "state": last}]


def you(text, quote):
    return {"text": text, "by": "you", "quote": quote, "at": ""}


def claude(text):
    return {"text": text, "by": "claude", "quote": "", "at": ""}


class Session:
    """One session's transcript, written a part at a time and checked after each part, as a day of Refreshes does."""

    def __init__(self, fx, n, cwd, day=DAY):
        self.fx, self.day, self.last = fx, day, None
        self.t = fx.session(cwd, sid=SID % n)

    def _ts(self, hm):
        self.last = at(self.day, *hm)
        return self.last.strftime("%Y-%m-%dT%H:%M:%S.000Z")

    def you(self, hm, text):
        self.t.prompt(text, self._ts(hm))

    def claude(self, hm, text):
        self.t.say(text, self._ts(hm))

    def note(self, hm, name, summary, *lines):
        p = self.fx.note(NOTES + name, '---\nsummary: "%s"\n---\n# %s\n\n%s\n' % (summary, name[:-3], "\n".join(lines)))
        tid = self.t.tool("Write", {"file_path": str(p), "content": "SAMPLE"}, self._ts(hm))
        self.t.result(tid, "File created.", self._ts(hm))

    def commit(self, hm, subject, sha):
        tid = self.t.tool("Bash", {"command": 'git commit -q -m "%s" && git log --oneline -1' % subject}, self._ts(hm))
        self.t.result(tid, "%s %s" % (sha, subject), self._ts(hm))

    def push(self, hm):
        tid = self.t.tool("Bash", {"command": "git push origin main"}, self._ts(hm))
        self.t.result(tid, "To example.com:sample/sampleapp.git\n   1111111..2222222  main -> main", self._ts(hm))

    def server(self, hm):
        tid = self.t.tool("Bash", {"command": "npm run dev"}, self._ts(hm))
        self.t.result(tid, "  SAMPLE ready\n  Local: http://127.0.0.1:5173/", self._ts(hm))

    def check(self, hm, headline, route, big_picture, decisions, now="", lines=None, open_=()):
        """One Refresh of this session at `hm`, answered by the scripted model."""
        reply = {"big_picture": big_picture, "now": now, "headline": headline, "route": route, "new_decisions": decisions,
                 "output_lines": [{"ref": NOTES + k, "text": v} for k, v in (lines or {}).items()], "open": list(open_)}
        r = self.fx.refresh(PROJECT, story_test.Recording(reply), now=at(self.day, *hm), session=self.t.sid)
        if r["errors"] or len(r["sessions"]) != 1 or r["sessions"][0]["calls"] != 1:
            raise RuntimeError("the SAMPLE check of %s did not land: %r" % (self.t.sid, r))

    def quiet_check(self, hm):
        """One Refresh of this session at `hm` that finds no words in its new part: no call."""
        r = self.fx.refresh(PROJECT, story_test.never, now=at(self.day, *hm), session=self.t.sid)
        if r["errors"] or len(r["sessions"]) != 1 or r["sessions"][0]["calls"]:
            raise RuntimeError("the SAMPLE check of %s was to find nothing new: %r" % (self.t.sid, r))

    def close(self, when=None):
        """The file was last written at its last record (or `when`): what the scan reads as live or quiet."""
        t = (when or self.last).timestamp()
        os.utime(self.t.path, (t, t))


def _earlier(fx):
    a = Session(fx, 11, fx.repo, EARLIER)
    a.you((20, 0), "tidy the SAMPLE settings page before tomorrow")
    a.claude((20, 5), "Reading the page, then merging its two columns.")
    a.commit((20, 40), "SAMPLE settings: one column", "0a1b201")
    a.claude((21, 0), "The settings page is one column and its tests are updated.")
    a.check((21, 5), "SAMPLE settings page tidied into one column",
            stops("Page read", "Columns merged", "Labels shortened", "Tests updated", "Committed", "Closed"),
            "SAMPLE: the settings page was tidied into one column and its tests were updated.",
            [you("Tidy the settings page", "tidy the SAMPLE settings page"), claude("Merged the two columns into one")])
    b = Session(fx, 12, fx.vault, EARLIER)
    b.you((21, 30), "write down what the SAMPLE week shipped")
    b.note((22, 50), "20 - SAMPLE Week 41 in Review.md", "SAMPLE: what week 41 shipped", "SAMPLE: three things shipped.")
    b.claude((23, 10), "The week's review is written.")
    b.check((23, 15), "Writing down what the SAMPLE week shipped",
            stops("Commits read", "Notes read", "Three items", "Review written", "Linked", "Closed"),
            "SAMPLE: the week's review was written from its commits and notes.",
            [you("Write down what the week shipped", "write down what the SAMPLE week shipped"),
             claude("Listed three items and left the small fixes out")],
            lines={"20 - SAMPLE Week 41 in Review.md": "SAMPLE: the three things week 41 shipped."},
            open_=["SAMPLE: next week's first item"])
    c = Session(fx, 13, fx.repo, EARLIER)                         # goes on past midnight, with tools alone (_day)
    c.you((22, 5), "rebuild the SAMPLE search index in four parts, and keep the old one until I say so")
    c.claude((22, 10), "Building the parts one after another; each is counted against the old index.")
    c.commit((22, 40), "SAMPLE index: parts one and two", "0a1b301")
    c.claude((23, 40), "Three parts are built and counted. The fourth runs past midnight.")
    c.check((23, 45), CARRIED["headline"], stops("Old index read", "Parts one, two", "Part three", "Part four", last="now"),
            CARRIED["big_picture"],
            [you("The old index stays until he says so", "keep the old one until I say so"), claude("Counted each part against the old index")],
            now="Building the fourth part.", open_=CARRIED["open"])
    return [a, b, c]


def _day(fx, night):
    out = []

    night.day = DAY                                               # 00:20–16:05: two commits and no word since midnight
    night.commit((0, 20), "SAMPLE index: part four", "0a1b302")
    night.commit((16, 5), "SAMPLE index: the four parts counted", "0a1b303")
    night.quiet_check((16, 10))

    s = Session(fx, 1, fx.repo)                                   # 00:10–02:40, two checks
    head = "SAMPLE parser rebuilt around the new token table"
    s.you((0, 10), "rebuild the SAMPLE parser around the token table, and keep the old entry point so nothing that calls it changes")
    s.claude((0, 12), "I will read the old parser first, then build the token table and move the passes onto it one at a time.")
    s.commit((0, 35), "SAMPLE parser: the token table", "a1b2c01")
    s.commit((0, 58), "SAMPLE parser: pass one reads from the table", "a1b2c02")
    s.claude((1, 15), "Pass one is on the table. I split the rewrite into three passes so each can be tested alone.")
    s.check((1, 20), head, stops("Read old parser", "Token table", "Rewrite passes", last="now"),
            "SAMPLE: the parser is being rebuilt around a token table. The first of three passes has moved.",
            [you("Rebuild the parser around the token table, with the old entry point kept", "keep the old entry point"),
             claude("Split the rewrite into three passes so each one is tested alone")],
            now="Moving the second pass onto the table.", open_=["SAMPLE: passes two and three still read the old table"])
    s.you((1, 25), "fine, and drop the legacy flag while you are there")
    s.commit((1, 50), "SAMPLE parser: passes two and three", "a1b2c03")
    s.commit((2, 10), "SAMPLE parser: the legacy flag is gone", "a1b2c04")
    s.note((2, 25), "21 - SAMPLE Parser Rebuild (Build Log).md", "SAMPLE build log: the parser on the token table",
           "SAMPLE: three passes moved.", "SAMPLE: the gate is green.")
    s.push((2, 35))
    s.claude((2, 40), "All three passes read the table, the gate is green and the build log is written.")
    s.check((2, 45), head, stops("Read old parser", "Token table", "Rewrite passes", "Unit tests", "Gate green", "Log written"),
            "SAMPLE: the parser now reads a token table in three passes. The gate is green and the work is pushed.",
            [you("Drop the legacy flag", "drop the legacy flag"),
             claude("Kept every error message word for word so the callers' tests hold")],
            lines={"21 - SAMPLE Parser Rebuild (Build Log).md": "SAMPLE: what moved in each pass and the gate's numbers."},
            open_=["SAMPLE: one slow test on very large inputs"])
    out.append(s)

    s = Session(fx, 2, fx.repo)                                   # 03:05–04:20
    s.you((3, 5), "the SAMPLE night gate went red, find out why. rerun it once, and if it is red again stop and tell me")
    s.claude((3, 8), "Reading the gate's log before I rerun anything.")
    s.claude((3, 30), "One walk timed out waiting on a page that had already loaded. I fixed the walk's wait and left the page alone.")
    s.commit((3, 45), "SAMPLE walk: wait on the row, not on a timer", "b2c3d01")
    s.claude((4, 15), "Rerun once: green, 24 of 24 walks.")
    s.note((4, 18), "22 - SAMPLE Gate Rerun (Log).md", "SAMPLE log: the night gate's red and its rerun", "SAMPLE: 24 of 24 walks.")
    s.claude((4, 20), "The red and the rerun are in the log note.")
    s.check((4, 22), "SAMPLE night gate rerun after the flaky walk",
            stops("Gate red", "Log read", "Flaky walk found", "Wait fixed", "Gate rerun", "Green and logged"),
            "SAMPLE: the night gate was red because one walk waited on a timer. The wait was fixed and the rerun is green.",
            [you("Rerun the gate once and stop if it is red again", "rerun it once, and if it is red again stop and tell me"),
             claude("Fixed the walk's wait and left the page alone"), claude("Recorded the flaky case in the log note")],
            lines={"22 - SAMPLE Gate Rerun (Log).md": "SAMPLE: why the gate was red and what the rerun showed."})
    out.append(s)

    s = Session(fx, 3, fx.vault)                                  # 08:15–09:05
    s.you((8, 15), "read the SAMPLE vendor essay against our charter. only what changes our plan, skip the rest")
    s.claude((8, 18), "Reading the essay against the charter's five rules.")
    s.claude((8, 50), "Three points touch the plan; the rest repeats what the charter already says.")
    s.note((8, 55), "23 - SAMPLE Vendor Essay Against the Charter (Assessment).md", "SAMPLE: three gaps the essay shows in the plan",
           "SAMPLE: gap one.", "SAMPLE: gap two.", "SAMPLE: gap three.")
    s.commit((9, 0), "SampleApp 23: the SAMPLE vendor essay against the charter", "c3d4e01")
    s.push((9, 2))
    s.claude((9, 5), "The assessment is written, committed and pushed.")
    s.check((9, 6), "Reading the SAMPLE vendor essay against the charter",
            stops("Essay read", "Charter compared", "Three gaps", "Note written", "Committed and pushed", "Closed"),
            "SAMPLE: a vendor essay was read against the charter. Three of its points change the plan and are written down.",
            [you("Keep only what changes the plan", "only what changes our plan, skip the rest"),
             claude("Left the essay's pricing section out: nothing in it touches the charter")],
            lines={"23 - SAMPLE Vendor Essay Against the Charter (Assessment).md": "SAMPLE: the three gaps, each with what it changes."},
            open_=["SAMPLE: decide whether gap two needs a design note"])
    out.append(s)

    s = Session(fx, 4, fx.repo)                                   # 09:30–12:45, two checks
    head = "SAMPLE checkout page gets its one-screen layout"
    s.you((9, 30), "make the SAMPLE checkout page fit one screen. picture first, text on a click")
    s.claude((9, 35), "I will build the grid first, then draw one lane per order.")
    s.commit((10, 5), "SAMPLE checkout: the one-screen grid", "d4e5f01")
    s.commit((10, 40), "SAMPLE checkout: one lane per order", "d4e5f02")
    s.server((10, 50))
    s.claude((10, 55), "The grid and the lanes are up on the preview server.")
    s.check((11, 0), head, stops("Mock agreed", "Grid built", "Lanes drawn", "Preview server", last="now"),
            "SAMPLE: the checkout page is being rebuilt to fit one screen. The grid and the lanes are on a preview server.",
            [you("The checkout page fits one screen, picture first and text on a click", "picture first, text on a click"),
             claude("One lane per order, drawn as plain shapes with no chart library")],
            now="Showing the page on the preview server.", open_=["SAMPLE: the walk at 1440 is still to run"])
    s.you((11, 5), "the rows are too tall, keep seven on a screen")
    s.commit((11, 40), "SAMPLE checkout: rows at 57 px", "d4e5f03")
    s.commit((12, 10), "SAMPLE checkout: counts fold past seven", "d4e5f04")
    s.note((12, 30), "24 - SAMPLE Checkout on One Screen (Build Log).md", "SAMPLE build log: the checkout page on one screen",
           "SAMPLE: seven rows at 1440 by 900.")
    s.claude((12, 45), "Seven rows fit at 1440 by 900 and the walk is green.")
    s.check((12, 50), head, stops("Mock agreed", "Grid built", "Lanes drawn", "Preview server", "Walk at 1440", "Log and wrap-up"),
            "SAMPLE: the checkout page fits one screen with seven rows. The walk is green and the build log is written.",
            [you("Seven rows on a screen", "keep seven on a screen"), claude("Folded the counts past seven into one number"),
             claude("Left the colours as they were")],
            lines={"24 - SAMPLE Checkout on One Screen (Build Log).md": "SAMPLE: the grid, the lanes and the walk's readings."},
            open_=["SAMPLE: the dark theme's lane contrast", "SAMPLE: a phone-width pass"])
    out.append(s)

    s = Session(fx, 5, fx.vault)                                  # 13:10–15:50, two checks, ends waiting
    head = "Planning the SAMPLE export feature in three options"
    s.you((13, 10), "plan the SAMPLE export feature. give me three options with what each costs")
    s.claude((13, 15), "Drafting three options and pricing each one.")
    s.note((14, 10), "25 - SAMPLE Export — Three Options (Design).md", "SAMPLE design: three ways to build the export",
           "SAMPLE: option one.", "SAMPLE: option two.", "SAMPLE: option three.")
    s.claude((14, 15), "Three options are written with a cost each.")
    s.check((14, 20), head, stops("Ask read", "Options drafted", "Costs priced", last="now"),
            "SAMPLE: the export feature is being planned as three options, each with its cost.",
            [you("Three options, each with its cost", "give me three options with what each costs"),
             claude("Priced each option in days of work, not in lines")],
            now="Pricing the third option.",
            lines={"25 - SAMPLE Export — Three Options (Design).md": "SAMPLE: the three options and what each costs."},
            open_=["SAMPLE: which option"])
    s.you((14, 30), "option two. write the run prompt but do not start it")
    s.you((15, 20), "keep it under four hours")
    s.note((15, 40), "26 - SAMPLE Run Prompt — Export, Option Two.md", "SAMPLE run prompt: the export by option two",
           "SAMPLE: four hours at most.")
    s.claude((15, 50), "The run prompt is written and waits for your word.")
    s.check((15, 55), head, stops("Ask read", "Options drafted", "Costs priced", "Option two picked", "Run prompt written",
                                  "Waits for go", last="stuck"),
            "SAMPLE: option two was picked for the export. Its run prompt is written and has not been started.",
            [you("Option two", "option two"), you("The run prompt is written and not started", "write the run prompt but do not start it"),
             you("The run stays under four hours", "keep it under four hours")],
            lines={"26 - SAMPLE Run Prompt — Export, Option Two.md": "SAMPLE: what the run builds, in four hours at most."},
            open_=["SAMPLE: the run prompt waits for his word", "SAMPLE: the export's file format is not ruled"])
    out.append(s)

    s = Session(fx, 6, fx.repo)                                   # 16:20–19:10, two checks
    head = "SAMPLE release notes drafted and the tag pushed"
    s.you((16, 20), "draft the SAMPLE release notes from the week's commits. plain words, no commit ids")
    s.claude((16, 25), "Listing the week's changes by what a user sees.")
    s.commit((17, 10), "SAMPLE release notes: first draft", "e5f6a01")
    s.note((17, 30), "27 - SAMPLE Release Notes, Week 42.md", "SAMPLE: the release notes for week 42", "SAMPLE: four changes.")
    s.claude((17, 35), "The first draft is written.")
    s.check((17, 40), head, stops("Changes listed", "Notes drafted", last="now"),
            "SAMPLE: the week's release notes are drafted in plain words and wait for his edits.",
            [you("Release notes in plain words with no commit ids", "plain words, no commit ids"),
             claude("Grouped the changes by what a user sees")],
            now="Waiting for edits to the draft.",
            lines={"27 - SAMPLE Release Notes, Week 42.md": "SAMPLE: the week's four changes in plain words."},
            open_=["SAMPLE: his edits to the draft"])
    s.you((17, 50), "cut the second paragraph and ship it. tag it v0.42")
    s.commit((18, 20), "SAMPLE release notes: his edits", "e5f6a02")
    s.push((18, 40))
    s.claude((19, 10), "Tagged v0.42 and pushed. The announcement is next.")
    s.check((19, 15), head, stops("Changes listed", "Notes drafted", "Edits applied", "Tag cut", "Pushed", "Announce next", last="todo"),
            "SAMPLE: the release notes were edited, tagged v0.42 and pushed. The announcement is what is left.",
            [you("The second paragraph is cut", "cut the second paragraph"), you("Tagged v0.42", "tag it v0.42"),
             claude("Pushed the tag and the notes in one push")],
            open_=["SAMPLE: the announcement"])
    out.append(s)

    s = Session(fx, 7, fx.repo)                                   # 19:40–22:28, three checks, live, written to since
    s.you((19, 40), "move the SAMPLE order ledgers onto monthly tables. three stages, one at a time, and show me each before the next")
    s.claude((19, 45), "Stage one first: the monthly table and a reader for it.")
    s.commit((20, 0), "SAMPLE ledgers: the monthly table (stage one)", "f6a7b01")
    s.commit((20, 15), "SAMPLE ledgers: its reader (stage one)", "f6a7b02")
    s.note((20, 25), "28 - SAMPLE Monthly Ledgers, Stage One (Build Log).md", "SAMPLE build log: stage one, the monthly table and its reader",
           "SAMPLE: one table a month.")
    s.claude((20, 28), "Stage one is built and its build log is written.")
    s.check((20, 30), LONG_HEADLINE, stops("Table laid out", "Reader wired", last="now"),
            "SAMPLE: the order ledgers are moving onto monthly tables in three stages. The first one is built.",
            [you("Three stages, one at a time, each shown before the next", "three stages, one at a time"),
             claude("One table a month instead of one a day")],
            now="Wiring the reader to the monthly table.",
            lines={"28 - SAMPLE Monthly Ledgers, Stage One (Build Log).md": "SAMPLE: what stage one built and its gate."},
            open_=["SAMPLE: stages two and three are still to run"])
    s.you((20, 35), "looks right, go on. run the full gate before each merge")
    s.commit((20, 50), "SAMPLE ledgers: the writer (stage two)", "f6a7b03")
    s.commit((21, 5), "SAMPLE ledgers: a month's end rolls over (stage two)", "f6a7b04")
    s.commit((21, 20), "SAMPLE ledgers: tests at a month's edge (stage two)", "f6a7b05")
    s.claude((21, 28), "Stage two is built; two reviewers are reading it.")
    s.check((21, 30), LONG_HEADLINE, stops("Table laid out", "Reader wired", "Writer added", "Two reviews", last="now"),
            "SAMPLE: two of the three stages are built. The second is being reviewed before its merge.",
            [you("The full gate runs before each merge", "run the full gate before each merge"),
             claude("A month's end rolls over by one row, never by a copy"), claude("The month's edge gets tests of its own")],
            now="Waiting on the two reviews of stage two.", open_=["SAMPLE: stage three is still to run", "SAMPLE: the reviews of stage two"])
    s.you((21, 35), "merge stage two once the gate passes, and keep stage three for tomorrow")
    s.commit((21, 55), "SAMPLE ledgers: what the reviews found (stage two)", "f6a7b06")
    s.note((22, 5), "29 - SAMPLE Monthly Ledgers, Stage Two (Build Log).md", "SAMPLE build log: stage two, the writer and the month's edge",
           "SAMPLE: the gate passed.")
    s.push((22, 10))
    s.claude((22, 14), "The gate passed and stage two is merged and pushed. Writing it up.")
    route = stops("Table laid out", "Reader wired", "Writer added", "Two reviews", "Write-up", last="now")
    s.check((22, 15), LONG_HEADLINE, route + [{"label": "Stage three tomorrow", "state": "todo"}],
            "SAMPLE: two of the three stages are built, merged and pushed. The third waits for tomorrow.",
            [you("Stage two merges once its gate passes", "merge stage two once the gate passes"),
             you("Stage three waits for tomorrow", "keep stage three for tomorrow"),
             claude("Two review findings fixed before the merge, a third kept as a note")],
            now="Writing up stage two and what stage three starts from.",
            lines={"29 - SAMPLE Monthly Ledgers, Stage Two (Build Log).md": "SAMPLE: what stage two built, its reviews and its gate."},
            open_=["SAMPLE: stage three waits for tomorrow", "SAMPLE: one review finding kept as a note", "SAMPLE: the write-up of stage two"])
    s.you((22, 26), "also list what stage three needs first")       # after the last check: the row's news
    s.claude((22, 28), "Listing what stage three reads before it starts.")
    out.append(s)

    s = Session(fx, 8, fx.repo)                                   # 21:05–21:20, never checked: not told
    s.you((21, 5), "SAMPLE: check why the export button is grey on the settings page")
    s.claude((21, 20), "Looking at the settings page's export button.")
    out.append(s)
    return out

def _week(fx):
    """Trend's week before the pinned day and the kept one: three more kept days (11, 13 and 15 Oct), 12 and 14 Oct gaps."""
    out = []

    def told(n, day, cwd, start, prompt, end, reply, headline, route, big, decisions, work, open_=()):
        """A whole session told by one check: his prompt, what came out (each a call on the session), its last words."""
        s = Session(fx, n, cwd, day)
        s.you(start, prompt)
        for name, hm, *args in work:
            getattr(s, name)(hm, *args)
        s.claude(end, reply)
        s.check((end[0], end[1] + 5), headline, stops(*route), big, decisions, open_=open_)
        out.append(s)

    d1, _, d3, _, d5 = WEEK[:5]
    told(21, d1, fx.repo, (10, 0), "sketch the SAMPLE checkout page on one screen before anyone builds it", (11, 40), "The sketch is committed.",
         "SAMPLE checkout page sketched on one screen", ("Page read", "Sketch drawn", "Sketch agreed"),
         "SAMPLE: the checkout page was sketched on one screen, picture first.",
         [you("The checkout page is sketched before it is built", "sketch the SAMPLE checkout page on one screen"),
          claude("Drew the sketch from last month's orders")],
         [("commit", (11, 20), "SAMPLE checkout: the sketch", "1a2b301"),
          ("note", (11, 30), "15 - SAMPLE Checkout Sketch.md", "SAMPLE: the checkout page on one screen, sketched", "SAMPLE: one lane per order.")],
         ["SAMPLE: a phone-width pass on the checkout page"])
    told(22, d1, fx.vault, (14, 0), "list what the SAMPLE export needs, nothing more", (14, 50), "The list is written.",
         "Listing what the SAMPLE export needs first", ("Asks read", "List written"),
         "SAMPLE: what the export needs was listed, with nothing planned yet.",
         [you("Only a list for the export, no plan yet", "list what the SAMPLE export needs, nothing more"),
          claude("Left the file format out: nobody has asked for one")],
         [("note", (14, 40), "16 - SAMPLE Export Needs.md", "SAMPLE: what the export needs", "SAMPLE: four needs.")],
         ["SAMPLE: the export's file format is not ruled"])
    told(23, d3, fx.repo, (9, 0), "count the SAMPLE order ledgers and say how big a month is", (11, 15), "A month fits one table.",
         "Counting the SAMPLE order ledgers month by month", ("Ledgers counted", "Month sized", "Note written"),
         "SAMPLE: the order ledgers were counted. A month of them fits one table.",
         [you("Count the ledgers before moving them", "count the SAMPLE order ledgers"),
          claude("Counted by month, because a day is too small to matter"), claude("Kept the daily tables until the move is done")],
         [("commit", (10, 10), "SAMPLE ledgers: the count", "2b3c401"), ("commit", (10, 50), "SAMPLE ledgers: the count by month", "2b3c402"),
          ("note", (11, 5), "17 - SAMPLE Order Ledgers, Counted.md", "SAMPLE: how big a month of ledgers is", "SAMPLE: one table a month."),
          ("push", (11, 10))],
         ["SAMPLE: the ledgers move is not planned yet"])
    told(24, d3, fx.repo, (13, 0), "start the SAMPLE checkout page from the sketch", (16, 30), "The page draws its first lanes.",
         "SAMPLE checkout page started from its sketch", ("Sketch read", "Grid started", "First lanes"),
         "SAMPLE: the checkout page was started from its sketch and draws its first lanes.",
         [you("Build the checkout page from the sketch as it is", "start the SAMPLE checkout page from the sketch"),
          claude("Built the grid before the lanes")],
         [("commit", (14, 0), "SAMPLE checkout: the first grid", "2b3c403"), ("commit", (16, 0), "SAMPLE checkout: the first lanes", "2b3c404"),
          ("server", (16, 10))],
         ["SAMPLE: the dark theme's lane contrast on the checkout page"])
    told(25, d5, fx.repo, (10, 0), "the SAMPLE night gate is red one night in three. find out which walk", (12, 20), "It is the settings walk.",
         "Finding which SAMPLE walk turns the gate red", ("Logs read", "Walk named", "Case logged"),
         "SAMPLE: the night gate is red one night in three because of one walk on the settings page.",
         [you("Find the flaky walk before fixing anything", "find out which walk"), claude("Read ten nights of logs instead of rerunning")],
         [("commit", (11, 50), "SAMPLE walk: say which row it waits on", "3c4d501"),
          ("note", (12, 10), "18 - SAMPLE Night Gate, Ten Nights Read.md", "SAMPLE: which walk is flaky and when", "SAMPLE: three nights in ten."),
          ("push", (12, 15))],
         ["SAMPLE: the settings walk waits on a timer"])
    told(26, d5, fx.vault, (15, 0), "write the SAMPLE ledgers move down in three stages, each one small enough to undo", (16, 40), "Three stages are written.",
         "Planning the SAMPLE ledgers move in three stages", ("Count read", "Stages written", "Undo checked"),
         "SAMPLE: the ledgers move is planned in three stages, each small enough to undo.",
         [you("Three stages, each one small enough to undo", "three stages, each one small enough to undo"),
          claude("The writer moves second, after its reader is proven")],
         [("note", (16, 20), "19 - SAMPLE Ledgers Move, Three Stages (Design).md", "SAMPLE design: the ledgers move in three stages", "SAMPLE: reader, writer, clean-up."),
          ("commit", (16, 30), "SampleApp 19: the SAMPLE ledgers move in three stages", "3c4d502")],
         ["SAMPLE: stage three of the ledgers move has no date"])
    return out


# The week as one call would tell it: four threads (one of one day, one over the whole week), two built-on, three
# finished, seven open (one from before the week, two from today); two of the finished and three of the open on a thread.
TREND = {
    "overview": "SAMPLE: the week moved the order ledgers onto monthly tables and put the checkout page on one screen. It began with a sketch and a "
                "count, and both became built work by the weekend. The night gate, red one night in three, was traced to one walk and is green "
                "again. The export has its plan and waits for your word. You asked for steps small enough to undo, and that held all week: nothing "
                "was built before it was drawn or counted, and nothing had to be taken back. Two of the ledger move's three stages are merged, and "
                "the third is next.",
    "threads": [
        {"title": "SAMPLE order ledgers onto monthly tables", "days": [WEEK[2], WEEK[4], DAY],
         "text": "On Tuesday the SAMPLE ledgers were counted and a month turned out to fit one table. On Thursday you asked for a move in three "
                 "stages, \"each one small enough to undo\", and the plan was written down. On Saturday the first two stages were built, read by two "
                 "reviewers and merged, each after a full gate. Stage three, the clean-up, waits for tomorrow."},
        {"title": "SAMPLE checkout page on one screen", "days": [WEEK[0], WEEK[2], DAY],
         "text": "The SAMPLE page began on Sunday as a sketch you wanted before anyone built it. On Tuesday the grid and the first lanes went up from "
                 "that sketch. On Saturday the page was finished: seven rows on a screen, picture first and text on a click. Its colours are as "
                 "they were, and a phone-width pass is still to do."},
        {"title": "SAMPLE night gate: the flaky walk found, fixed and logged", "days": [WEEK[4], DAY],
         "text": "The SAMPLE gate was red one night in three. On Thursday ten nights of logs were read and one walk was named: it waited on a timer, "
                 "not on the page. On Saturday the wait was fixed, the gate was rerun once and came back green, 24 of 24, and the case was logged."},
        {"title": "SAMPLE settings page tidied", "days": [EARLIER],
         "text": "On Friday evening the SAMPLE settings page went from two columns to one and its tests were updated. Nothing else hangs on it."}],
    "built_on": [
        {"text": "SAMPLE: you asked for a sketch of the checkout page before anyone built it. The page that was finished on Saturday follows that "
                 "sketch, lane for lane.", "days": [WEEK[0], DAY]},
        {"text": "SAMPLE: the count showed that a month of ledgers fits one table, so the plan in three stages was written around monthly tables.",
         "days": [WEEK[2], WEEK[4]]}],
    "finished": [
        {"text": "SAMPLE checkout page fits one screen with seven rows", "day": DAY, "thread": 1},
        {"text": "SAMPLE settings page in one column, its tests updated", "day": EARLIER, "thread": 3},
        {"text": "SAMPLE release notes edited, tagged v0.42 and pushed", "day": DAY}],      # of no thread
    "still_open": [
        {"text": "SAMPLE: the vendor contract is not signed", "since": "2026-10-03"},
        {"text": "SAMPLE: a phone-width pass on the checkout page", "since": WEEK[0], "thread": 1},
        {"text": "SAMPLE: the export's file format is not ruled, and the plan for option two names three that would do, each with its own cost", "since": WEEK[0]},
        {"text": "SAMPLE: the dark theme's lane contrast on the checkout page", "since": WEEK[2], "thread": 1},
        {"text": "SAMPLE: stage three of the ledgers move, the clean-up", "since": WEEK[4], "thread": 0},
        {"text": "SAMPLE: the export's run prompt waits for his word before anything is started", "since": DAY},
        {"text": "SAMPLE: the announcement of v0.42", "since": DAY}],
    "heading": "SAMPLE: stage three of the ledgers move comes next, then the export by option two once you say go. The phone-width pass and the "
               "announcement are both small and can go in between at any time.",
}


def _open(fx):
    """What is still open today, read from the files: each story told today, and the one that has only its line from the day before."""
    kept = [json.loads(f.read_text())["story"] for f in story.day_files(fx.store_root / "stories", DAY)]
    return sum(len(s["open"]) for s in kept) + len(CARRIED["open"])


def _tell(fx):
    """The week told once by the scripted model and kept in the store, as a press on Tell the week keeps it."""
    pr = {k: dict(v, active=True) for k, v in fx.projects().items()}
    v = trend.tell_trend(PROJECT, pr, fx.vault, store_root=fx.store_root, now=NOW, roots=fx.roots, home=str(fx.home),
                         transport=story_test.Recording(TREND))
    return {"file": str(trend.trend_path(PROJECT, fx.store_root).resolve()), "gaps": [d["day"] for d in v["days"] if not d["has_story"]],
            **{k: len(v["trend"][k]) for k in ("threads", "built_on", "finished", "still_open")}}


# The day as one call would tell it, after 22:15's checks, and the day before as it stood at its last Refresh. S1 to S8 are the day's
# told sessions in the order they began: the parser, the index begun the day before (its line alone), the night gate, the essay, the
# checkout page, the export, the release notes, the ledgers.
TELLING = {
    "standing": "SAMPLE: the order ledgers are moving onto monthly tables. Two of three stages are merged, and the write-up is running now. Since "
                "yesterday the parser, the checkout page and the release notes were finished and pushed. The export is planned and has not begun.",
    "waiting": [
        {"text": "SAMPLE: say whether the export's run starts; its prompt is written", "refs": ["S6.open.1", "S6.route.6"]},
        {"text": "SAMPLE: rule the export's file format before that run", "refs": ["S6.open.2"]},
        {"text": "SAMPLE: decide whether gap two of the vendor essay needs a design note", "refs": ["S4.open.1"]},
        {"text": "SAMPLE: say when the old search index can go", "refs": ["S2.open.2"]}],
    "next": [
        {"text": "SAMPLE: stage three of the ledgers move, kept for tomorrow", "refs": ["S8.open.1", "S8.route.6"]},
        {"text": "SAMPLE: the announcement of v0.42, now that the tag is pushed", "refs": ["S7.open.1"]},
        {"text": "SAMPLE: the checkout page's dark theme and its phone-width pass", "refs": ["S5.open.1", "S5.open.2"]},
        {"text": "SAMPLE: next week's first item, named in the review", "refs": ["Y.next.1"]}]}      # of a session with no part in today: kept from the day before
TELLING_BEFORE = {
    "standing": "SAMPLE: the settings page is one column and closed. The search index is being rebuilt in four parts and runs on past midnight. "
                "The week's review is written.",
    "waiting": [{"text": "SAMPLE: say when the old search index can go", "refs": ["S3.open.2"]}],
    "next": [{"text": "SAMPLE: next week's first item, named in the review", "refs": ["S2.open.1"]}]}


def _tell_day(fx, day, hm, telling):
    """A day told once by the scripted model at `hm`, from its stories as they are then: what a project's Refresh does after its checks."""
    pr, now = {k: dict(v, active=True) for k, v in fx.projects().items()}, at(day, *hm)
    v = story.project_story(PROJECT, pr, fx.vault, store_root=fx.store_root, now=now, roots=fx.roots, home=str(fx.home), detail=True)
    r = story.tell_day(PROJECT, pr, story.stories_dir(fx.store_root), day, v["sessions"], now, story_test.Recording(day=telling))
    if v["day"] != day or not r["told"]:
        raise RuntimeError("the SAMPLE telling of %s did not land: %r" % (day, r))
    return str(story.day_path(story.stories_dir(fx.store_root).resolve(), PROJECT, day))


@contextlib.contextmanager
def _off_the_ledger(fx):
    """What Trend's part of the SAMPLE spends is put back: Story's page shows the month's spend, as the day made it."""
    p = fx.config / model_api.SPEND_FILE
    was = p.read_bytes() if p.exists() else None
    yield
    if was is None:
        p.unlink()
    else:
        p.write_bytes(was)


def build(root):
    """Build the SAMPLE under `root` (an empty directory). Returns (the fixture, what main prints); the caller
    restores the environment with fixture.restore()."""
    fx = SampleFixture(root)
    with _off_the_ledger(fx):
        for s in _week(fx):
            s.close()
    earlier = _earlier(fx)
    before = _tell_day(fx, EARLIER, (23, 50), TELLING_BEFORE)
    for s in earlier + _day(fx, earlier[-1]):
        s.close()
    telling = _tell_day(fx, DAY, (22, 16), TELLING)
    live = SID % 7
    t = (NOW - timedelta(minutes=2)).timestamp()
    os.utime(fx.session(fx.repo, sid=live).path, (t, t))
    with _off_the_ledger(fx):
        told = _tell(fx)
    return fx, {"home": str(fx.home), "vault": str(fx.vault), "store": str(fx.store_root), "config": str(fx.config),
                "now": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "project": PROJECT, "day": DAY, "earlier": EARLIER, "live": live,
                "long_headline": LONG_HEADLINE, "rows": 9, "earlier_rows": 3, "trend": told, "open": _open(fx), "telling": {"file": telling, "earlier": before},
                "carried": dict(CARRIED, id=SID % 13, day=EARLIER)}


def main(argv):
    if len(argv) != 1 or argv[0] in ("-h", "--help"):
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 0 if argv[:1] in (["-h"], ["--help"]) else 2
    root = Path(argv[0])
    root.mkdir(parents=True, exist_ok=True)
    if any(root.iterdir()):
        print("ERROR: %s is not empty" % root, file=sys.stderr)
        return 2
    fx, info = build(root)
    fx.restore()
    print(json.dumps(info))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
