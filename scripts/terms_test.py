#!/usr/bin/env python3
"""Tests for scripts/terms.py — Terms (Quorum/36 §4): a project's ids looked up in that project's notes only
(the definition shapes, strongest first; ties to the newest note; whole tokens by case), the list
(add / list / remove), the one cached explanation (remade only when its passage changes; the cap refuses
before anything is sent), and the API (radio_web.py). A temp vault, store and config; the model is a
recording transport or the fake — never the network, never the real key.
Run: python3 scripts/terms_test.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import terms  # noqa: E402

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
KEY = "sk-ant-api03-TERMSTESTKEY-0000000000-abcd"
PROJECTS = {"v": 1, "projects": {
    "sample": {"name": "Sample Project", "notes": ["01_Projects/Sample/00 - *.md"], "folders": ["01_Projects/Sample"],
               "repos": [], "concept": []},
    "other": {"name": "Other Sample", "notes": ["01_Projects/Other/13 - *.md"], "folders": ["01_Projects/Other"],
              "repos": [], "concept": []},
    "parked": {"name": "Parked Sample", "notes": [], "folders": ["01_Projects/Parked"], "repos": [], "concept": [],
               "active": False},
}}

PLAN = """---
title: SAMPLE Plan — The Plan Note
updated: 2026-11-27
summary: "SAMPLE plan."
---

# SAMPLE Plan

## 4 · SAMPLE how phases run

SAMPLE: P3 comes first; P30 is far off, and the MP3 of the demo is not a phase.

## 5 · SAMPLE phases

| Phase | What | Done when |
|---|---|---|
| **P0 · SAMPLE first cut** | SAMPLE-WHAT-0 | SAMPLE-DONE-0 |
| **P3 · SAMPLE lantern step** (SAMPLE aside) | SAMPLE-WHAT: the lantern is lit, then [[Designs/27 - P3 Design — SAMPLE Lantern Step\\|Designs/27]] | SAMPLE-DONE: the owner walks it |
| **P30 · SAMPLE not this one** | SAMPLE far off | SAMPLE later |
| **P3 in all** | a total, not a definition | — |

## 6 · SAMPLE after

SAMPLE nothing here.
"""

DESIGN = """---
title: P3 Design — SAMPLE Lantern Step
updated: 2026-11-28
summary: "SAMPLE-SUMMARY: the design for P3, the lantern step."
---

# P3 Design — SAMPLE Lantern Step

SAMPLE design.
"""

BUILD_LOG = """---
title: SAMPLE Log
updated: 2026-11-28
summary: "SAMPLE run."
---

# SAMPLE Log

P3's SAMPLE backlog is in D9.
SAMPLE: added in P3.
"""

DECISIONS = """---
title: SAMPLE Decisions
updated: 2026-11-20
summary: "SAMPLE rulings."
---

# SAMPLE Decisions

## D17 · 2026-11-28 ~07:2x KST: SAMPLE rulings (Plans/26 §8) and P3's (Designs/27 §11)

SAMPLE-RULED: all of them.

## D16 · SAMPLE older

- **C4** — SAMPLE card, kept lit at all times.
- p3 in lower case and a P30 and an MP3: none of them is the phase.
- SX-43 waits, SX-43 again.

```
| **P3 · Inside code** | never a definition |
```
"""

OLDER = """---
title: SAMPLE Old Notes
updated: 2026-10-01
summary: "SAMPLE old."
---

SX-43 here once. And P3 here too.
"""

STATUS_ONLY = """---
title: SAMPLE Running
updated: 2026-11-26
status: "ZQ-19 is SAMPLE-waiting"
---

# SAMPLE Running

SAMPLE nothing else.
"""

OTHER_PLAN = """---
title: SAMPLE Other Plan
updated: 2026-11-01
---

| Phase | What |
|---|---|
| **P3 · SAMPLE other step** | SAMPLE-OTHER-WHAT |
"""

ELSEWHERE = """---
title: SAMPLE not a project note
updated: 2026-11-28
---

| **P3 · SAMPLE wrong project** | SAMPLE never the sample's |
"""


PLAN_REL = "01_Projects/Sample/Plans/10 - SAMPLE Plan.md"
OLD_REL = "01_Projects/Sample/Archive/03 - SAMPLE Old Notes.md"
OTHER_REL = "01_Projects/Other/20 - SAMPLE Other Plan.md"


def write(vault, rel, text, when):
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    os.utime(p, (when, when))
    return p


class Recorder:
    """The explain call: records each request and answers a {simple, detailed, related}."""

    def __init__(self):
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        b = json.loads(body)
        self.requests.append(b)
        js = {"simple": "SAMPLE: P3 is the lantern step (%d)." % len(self.requests),
              "detailed": "SAMPLE: a longer paragraph.", "related": ["D17", "Logs/34"]}
        return 200, {}, json.dumps({"model": b["model"], "content": [{"type": "text", "text": json.dumps(js)}],
                                    "stop_reason": "end_turn",
                                    "usage": {"input_tokens": 1200, "output_tokens": 150}}).encode()


def must_not_send(*a):
    raise AssertionError("a request was sent")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.vault, self.store, self.config = root / "vault", root / "store", root / "config"
        self.keep = {k: os.environ.get(k) for k in ("QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE", "QUORUM_MEMORY",
                                                     "QUORUM_WEB_QUIET")}
        os.environ.update(QUORUM_CONFIG_DIR=str(self.config), QUORUM_MEMORY=str(root / "no-memory"), QUORUM_WEB_QUIET="1")
        os.environ.pop("QUORUM_MODEL_FAKE", None)
        (self.vault / "06_Metadata").mkdir(parents=True)
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(PROJECTS))
        t = time.time() - 86400
        write(self.vault, PLAN_REL, PLAN, t)
        write(self.vault, "01_Projects/Sample/Designs/27 - P3 Design — SAMPLE Lantern Step.md", DESIGN, t + 100)
        write(self.vault, "01_Projects/Sample/Logs/34 - SAMPLE Log.md", BUILD_LOG, t + 200)
        write(self.vault, "01_Projects/Sample/09 - SAMPLE Decisions.md", DECISIONS, t + 300)
        write(self.vault, OLD_REL, OLDER, t + 400)
        write(self.vault, "01_Projects/Sample/Running/40 - SAMPLE Running.md", STATUS_ONLY, t + 500)
        write(self.vault, OTHER_REL, OTHER_PLAN, t)
        write(self.vault, "03_Resources/SAMPLE Elsewhere.md", ELSEWHERE, t + 600)
        (self.vault / "01_Projects" / "Parked").mkdir(parents=True)

    def tearDown(self):
        for k, v in self.keep.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def look(self, project, term):
        return terms.lookup(project, term, self.vault)

    def line_of(self, rel, needle):
        lines = (self.vault / rel).read_text().split("\n")
        return next(i for i, x in enumerate(lines, 1) if needle in x)


# ── lookup ($0) ─────────────────────────────────────────────────────────────

class LookupCase(Base):
    def test_p3_is_named_by_its_phases_row_not_the_newer_design_title(self):
        r = self.look("sample", "P3")
        rel = PLAN_REL
        self.assertEqual((r["found"], r["kind"], r["name"], r["path"], r["ref"], r["section"]),
                         (True, "row", "SAMPLE lantern step", rel, "Plans/10", "5 · SAMPLE phases"))
        self.assertEqual(r["line"], self.line_of(rel, "**P3 · SAMPLE lantern"))
        self.assertEqual(r["title"], "SAMPLE Plan — The Plan Note")
        self.assertEqual(r["project_name"], "Sample Project")
        # the row, read as "Header: cell" lines; the wikilink as its alias; no other row
        self.assertIn("Phase: **P3 · SAMPLE lantern step** (SAMPLE aside)", r["passage"])
        self.assertIn("What: SAMPLE-WHAT: the lantern is lit, then Designs/27", r["passage"])
        self.assertIn("Done when: SAMPLE-DONE: the owner walks it", r["passage"])
        self.assertNotIn("SAMPLE first cut", r["passage"])
        self.assertNotIn("SAMPLE not this one", r["passage"])

    def test_a_title_defines_when_no_row_does_and_says_its_name(self):
        os.remove(self.vault / PLAN_REL)
        r = self.look("sample", "P3")
        self.assertEqual((r["kind"], r["name"], r["ref"]), ("title", "SAMPLE Lantern Step", "Designs/27"))
        self.assertIn("SAMPLE-SUMMARY: the design for P3", r["passage"])

    def test_a_tie_goes_to_the_newest_note(self):
        write(self.vault, "01_Projects/Sample/Designs/50 - P3 Design — SAMPLE Newer Name.md",
              "---\ntitle: P3 Design — SAMPLE Newer Name\nupdated: 2026-11-29\n---\n", time.time())
        os.remove(self.vault / PLAN_REL)
        self.assertEqual(self.look("sample", "P3")["name"], "SAMPLE Newer Name")

    def test_a_heading_and_a_bold_term_define_too(self):
        r = self.look("sample", "D17")
        self.assertEqual((r["kind"], r["name"], r["ref"]), ("heading", "SAMPLE rulings", "Sample/09"))
        self.assertIn("SAMPLE-RULED: all of them.", r["passage"])
        self.assertNotIn("D16", r["passage"])                       # the section ends at the next heading
        r = self.look("sample", "C4")
        self.assertEqual((r["kind"], r["name"]), ("bold", "SAMPLE card, kept lit at all times"))

    def test_p3_is_a_whole_token_by_case(self):
        r = self.look("sample", "P3")
        texts = " ".join(m["text"] for m in r["mentions"])
        self.assertEqual(sorted(m["ref"] for m in r["mentions"]),
                         ["Archive/03", "Designs/27", "Logs/34", "Plans/10", "Sample/09"])
        d = next(m for m in r["mentions"] if m["ref"] == "Sample/09")
        self.assertIn("P3's (Designs/27 §11)", d["text"])          # the heading, not "p3 … P30 … MP3"
        self.assertNotIn("lower case", texts)
        r = self.look("sample", "P30")
        self.assertEqual((r["kind"], r["name"]), ("row", "SAMPLE not this one"))
        self.assertEqual(self.look("sample", "MP3")["found"], False)
        p = self.look("sample", "p3")                               # an id is matched as typed
        self.assertFalse(p["found"])
        self.assertEqual([m["ref"] for m in p["mentions"]], ["Sample/09"])

    def test_a_row_that_only_starts_with_the_term_is_no_definition(self):
        r = self.look("sample", "P3")
        self.assertNotEqual(r["name"], "in all")
        for name in ("P3 in all", "P3's list"):
            self.assertFalse(terms._names_it(name[2:]))
        for name in (" · SAMPLE name", " Design — X", "** | x", ""):
            self.assertTrue(terms._names_it(name), name)

    def test_newest_mentions_first_and_the_definition_line_is_not_one(self):
        r = self.look("sample", "P3")
        self.assertEqual([m["ref"] for m in r["mentions"]][:2], ["Logs/34", "Designs/27"])   # by updated, then mtime
        self.assertEqual(r["mentions"][-1]["ref"], "Archive/03")
        plan = next(m for m in r["mentions"] if m["ref"] == "Plans/10")
        self.assertIn("P3 comes first", plan["text"])            # its other line; the row is the definition
        self.assertTrue(all(set(m) >= {"path", "title", "line", "text"} for m in r["mentions"]))

    def test_each_project_has_its_own_p3(self):
        self.assertEqual(self.look("sample", "P3")["name"], "SAMPLE lantern step")
        s = self.look("other", "P3")
        self.assertEqual((s["name"], s["path"]), ("SAMPLE other step", OTHER_REL))
        self.assertTrue(all(m["path"].startswith("01_Projects/Other/") for m in s["mentions"]))
        for pid in ("sample", "other"):                              # the vault's other P3 is no project's
            r = self.look(pid, "P3")
            self.assertNotIn("SAMPLE wrong project", r["passage"])
            self.assertFalse(any("Elsewhere" in m["path"] for m in r["mentions"]))

    def test_not_defined_shows_the_notes_that_use_it_most(self):
        r = self.look("sample", "SX-43")
        self.assertEqual((r["found"], r["name"], r["path"], r["kind"], r["passage"]), (False, None, None, None, ""))
        self.assertEqual([(m["ref"], m["count"]) for m in r["mentions"]], [("Sample/09", 1), ("Archive/03", 1)])
        self.assertEqual(self.look("sample", "SX-4")["mentions"], [])          # not inside SX-43

    def test_a_use_the_index_does_not_hold_is_found_by_the_scan(self):
        r = self.look("sample", "ZQ-19")                # only in a status line: the index does not hold it
        self.assertEqual((r["found"], r["source"]), (False, "scan"))
        self.assertEqual([m["ref"] for m in r["mentions"]], ["Running/40"])

    def test_without_the_index_the_scan_still_finds_the_row(self):
        (self.vault / ".quorum").write_text("not a folder")          # the index cannot open
        r = self.look("sample", "P3")
        self.assertEqual((r["source"], r["name"], r["ref"]), ("scan", "SAMPLE lantern step", "Plans/10"))

    def test_the_index_is_used_and_bounded_to_the_project(self):
        r = self.look("sample", "P3")
        self.assertEqual(r["source"], "index")
        self.assertTrue((self.vault / ".quorum" / "index.db").exists())

    def test_a_folder_ref_is_that_note(self):
        r = self.look("sample", "Designs/27")
        self.assertEqual((r["found"], r["kind"], r["ref"], r["name"]),
                         (True, "note", "Designs/27", "P3 Design — SAMPLE Lantern Step"))
        self.assertIn("SAMPLE-SUMMARY: the design for P3", r["passage"])
        self.assertEqual([m["ref"] for m in r["mentions"]], ["Plans/10", "Sample/09"])
        self.assertEqual(self.look("sample", "Sample/09")["title"], "SAMPLE Decisions")
        self.assertFalse(self.look("sample", "Plans/99")["found"])
        self.assertFalse(self.look("other", "Designs/27")["found"])  # not in the other project's folders

    def test_a_bad_term_or_project_is_refused(self):
        for bad in ("", "   ", "x" * 61, "***"):
            with self.assertRaises(ValueError):
                self.look("sample", bad)
        with self.assertRaises(ValueError):
            self.look("nope", "P3")
        with self.assertRaises(ValueError):
            self.look("parked", "P3")
        self.assertEqual(self.look("sample", "  P3 ")["term"], "P3")


# ── the list ────────────────────────────────────────────────────────────────

class ListCase(Base):
    def test_add_list_remove(self):
        self.assertEqual(terms.list_terms("sample", self.store), {"project": "sample", "terms": []})
        v = terms.add("sample", "P3", self.vault, self.store, now=NOW)
        self.assertEqual([(t["term"], t["name"], t["found"], t["added_at"]) for t in v["terms"]],
                         [("P3", "SAMPLE lantern step", True, "2026-11-28T12:00:00Z")])
        self.assertIsNone(v["terms"][0]["simple"])
        self.assertTrue((self.store / "terms" / "sample.json").exists())
        later = datetime(2026, 11, 29, tzinfo=timezone.utc)
        v = terms.add("sample", "P3", self.vault, self.store, now=later)            # again: one entry, same added_at
        self.assertEqual([(t["term"], t["added_at"]) for t in v["terms"]], [("P3", "2026-11-28T12:00:00Z")])
        terms.add("sample", "SX-43", self.vault, self.store, now=later)            # not defined: still listed
        terms.add("other", "P3", self.vault, self.store, now=later)
        self.assertEqual([t["term"] for t in terms.list_terms("sample", self.store)["terms"]], ["P3", "SX-43"])
        self.assertEqual(terms.list_terms("other", self.store)["terms"][0]["name"], "SAMPLE other step")
        v = terms.remove("sample", "P3", self.store)
        self.assertEqual([t["term"] for t in v["terms"]], ["SX-43"])
        self.assertEqual(len(terms.list_terms("other", self.store)["terms"]), 1)  # its own list
        with self.assertRaises(KeyError):
            terms.remove("sample", "P3", self.store)
        with self.assertRaises(ValueError):
            terms.add("nope", "P3", self.vault, self.store)

    def test_a_list_entry_carries_where_and_the_passage(self):
        t = terms.add("sample", "P3", self.vault, self.store, now=NOW)["terms"][0]
        self.assertEqual((t["path"], t["ref"], t["kind"], t["section"]),
                         (PLAN_REL, "Plans/10", "row", "5 · SAMPLE phases"))
        self.assertIn("SAMPLE-WHAT: the lantern is lit", t["passage"])
        self.assertTrue(t["mentions"])


class BrokenListCase(Base):
    """A list cut short on disk: it read as an empty one, and the next add wrote over it, explanations and all."""

    def setUp(self):
        super().setUp()
        model_api.save_key(KEY)
        terms.add("sample", "P3", self.vault, self.store, now=NOW)
        self.path = self.store / "terms" / "sample.json"
        self.half = self.path.read_bytes()[:200]
        self.path.write_bytes(self.half)
        self.aside = self.path.with_name("sample.json.unreadable")

    def files(self):
        return sorted(p.name for p in self.path.parent.iterdir() if not p.name.startswith("."))

    def test_it_says_so_and_nothing_that_fails_moves_it(self):
        self.assertEqual(terms.list_terms("sample", self.store), {"project": "sample", "terms": [], "unreadable": str(self.path)})
        with self.assertRaises(KeyError):
            terms.remove("sample", "P3", self.store)
        with self.assertRaises(KeyError):
            terms.explain("sample", "P3", self.vault, self.store, transport=must_not_send, now=NOW)
        with self.assertRaises(ValueError):
            terms.add("sample", "  ", self.vault, self.store, now=NOW)
        self.assertEqual((self.path.read_bytes(), self.files()), (self.half, ["sample.json"]))

    def test_the_next_add_keeps_it_beside_the_new_list(self):
        v = terms.add("sample", "SX-43", self.vault, self.store, now=NOW)
        self.assertEqual(([t["term"] for t in v["terms"]], "unreadable" in v), (["SX-43"], False))
        self.assertEqual(self.aside.read_bytes(), self.half)
        self.path.write_text("[]")                                    # broken another way: the first one keeps its place
        self.assertEqual(terms.list_terms("sample", self.store)["unreadable"], str(self.path))
        terms.add("sample", "P3", self.vault, self.store, now=NOW)
        self.assertEqual((self.aside.read_bytes(), self.files()),
                         (self.half, ["sample.json", "sample.json.unreadable", "sample.json.unreadable-2"]))


# ── explain: one call, cached by what it read ───────────────────────────────

class ExplainCase(Base):
    def setUp(self):
        super().setUp()
        model_api.save_key(KEY)
        terms.add("sample", "P3", self.vault, self.store, now=NOW)

    def explain(self, transport, term="P3"):
        return terms.explain("sample", term, self.vault, self.store, transport=transport, now=NOW)

    def test_one_call_then_kept_until_the_passage_changes(self):
        t = Recorder()
        r = self.explain(t)
        self.assertEqual(len(t.requests), 1)
        self.assertEqual((r["cached"], r["related"]), (False, ["D17", "Logs/34"]))
        self.assertTrue(r["simple"].startswith("SAMPLE: P3 is the lantern step") and r["detailed"])
        self.assertGreater(r["cost_usd"], 0)
        req = t.requests[0]
        self.assertEqual(req["output_config"]["effort"], "low")
        self.assertEqual(set(req["output_config"]["format"]["schema"]["properties"]), {"simple", "detailed", "related"})
        user = req["messages"][0]["content"]
        self.assertIn("Phase: **P3 · SAMPLE lantern step**", user)
        self.assertIn("Its name in the notes: SAMPLE lantern step", user)
        self.assertEqual(user.count("\n- "), 3)                      # the three newest mentions
        self.assertIn("P3's SAMPLE backlog", user)
        self.assertNotIn("SX-43 here once", user)                     # the oldest note is not among them
        listed = terms.list_terms("sample", self.store)["terms"][0]
        self.assertEqual((listed["simple"], listed["detailed"]), (r["simple"], r["detailed"]))

        r2 = self.explain(t)                                          # nothing changed: no call
        self.assertEqual((len(t.requests), r2["cached"], r2["cost_usd"], r2["simple"]), (1, True, 0.0, r["simple"]))
        old = self.vault / OLD_REL                                    # a change it did not read: no call
        old.write_text(OLDER + "\nP3 once more.\n")
        self.assertTrue(self.explain(t)["cached"])
        self.assertEqual(len(t.requests), 1)

        plan = self.vault / PLAN_REL
        plan.write_text(PLAN.replace("the owner walks it", "the owner walks it twice"))
        r3 = self.explain(t)                                          # the passage changed: one new call
        self.assertEqual((len(t.requests), r3["cached"]), (2, False))
        self.assertIn("walks it twice", t.requests[1]["messages"][0]["content"])
        self.assertTrue(r3["simple"].endswith("(2)."))

    def test_remove_drops_the_explanation(self):
        self.explain(Recorder())
        terms.remove("sample", "P3", self.store)
        terms.add("sample", "P3", self.vault, self.store, now=NOW)
        self.assertIsNone(terms.list_terms("sample", self.store)["terms"][0]["simple"])
        t = Recorder()
        self.assertFalse(self.explain(t)["cached"])
        self.assertEqual(len(t.requests), 1)

    def test_the_cap_refuses_before_anything_is_sent(self):
        m = model_api.month_of(NOW)
        (self.config / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": model_api.MONTHLY_CAP_USD - 0.001, "calls": 1}}}))
        with self.assertRaises(model_api.CapReached):
            self.explain(must_not_send)
        self.assertIsNone(terms.list_terms("sample", self.store)["terms"][0]["simple"])

    def test_only_a_listed_term_is_explained(self):
        with self.assertRaises(KeyError):
            self.explain(must_not_send, term="D17")

    def test_the_fake_answers_at_zero_with_no_key(self):
        model_api.remove_key()
        r = terms.explain("sample", "P3", self.vault, self.store, fake=True, now=NOW)
        self.assertEqual((r["cost_usd"], r["cached"]), (0.0, False))
        self.assertIn("SAMPLE lantern step", r["simple"])
        self.assertFalse((self.config / "anthropic-spend.json").exists())


# ── the API (radio_web.py) ──────────────────────────────────────────────────

class ApiCase(Base):
    def setUp(self):
        super().setUp()
        import radio_web
        dist = Path(self.tmp.name) / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<!doctype html><title>Radio</title>")
        self.app = radio_web.App(vault=self.vault, store_root=self.store, roots=[Path(self.tmp.name)], fake=True,
                                 env={"QUORUM_CONFIG_DIR": str(self.config)}, dist=dist)
        self.server = radio_web.make_server(self.app, "127.0.0.1", 0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def j(self, method, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        h = {"Content-Type": "application/json"} if body is not None else {}
        h.update(headers or {})
        r = urllib.request.Request("http://127.0.0.1:%d%s" % (self.port, path), data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(r, timeout=30) as resp:
                return resp.status, json.loads(resp.read() or b"null")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read() or b"null")

    def test_lookup_add_explain_remove(self):
        s, o = self.j("GET", "/api/terms?project=sample")
        self.assertEqual((s, o), (200, {"project": "sample", "terms": []}))
        s, o = self.j("POST", "/api/terms/lookup", {"project": "sample", "term": "P3"})
        self.assertEqual((s, o["found"], o["name"], o["ref"], o["kind"]), (200, True, "SAMPLE lantern step", "Plans/10", "row"))
        self.assertTrue(o["passage"] and o["mentions"])
        self.assertEqual(self.j("GET", "/api/terms?project=sample")[1]["terms"], [])     # a lookup adds nothing
        s, o = self.j("POST", "/api/terms", {"project": "sample", "term": "P3"})
        self.assertEqual(s, 200)
        t = o["terms"][0]
        self.assertTrue({"term", "name", "path", "title", "line", "kind", "found", "added_at", "simple", "detailed"} <= set(t))
        self.assertEqual((t["term"], t["name"], t["simple"]), ("P3", "SAMPLE lantern step", None))
        s, o = self.j("POST", "/api/terms/explain", {"project": "sample", "term": "P3"})
        self.assertEqual(s, 200, o)
        self.assertTrue({"simple", "detailed", "related", "cost_usd"} <= set(o))
        self.assertEqual((o["cost_usd"], o["cached"]), (0.0, False))                 # the fake: $0, no key
        self.assertTrue(self.j("POST", "/api/terms/explain", {"project": "sample", "term": "P3"})[1]["cached"])
        self.assertEqual(self.j("GET", "/api/terms?project=sample")[1]["terms"][0]["simple"], o["simple"])
        self.j("POST", "/api/terms", {"project": "sample", "term": "Logs/34"})
        s, o = self.j("DELETE", "/api/terms/sample/Logs%2F34")
        self.assertEqual((s, [x["term"] for x in o["terms"]]), (200, ["P3"]))
        s, o = self.j("DELETE", "/api/terms/sample/P3")
        self.assertEqual((s, o["terms"]), (200, []))
        s, o = self.j("DELETE", "/api/terms/sample/P3")
        self.assertEqual(s, 404)
        self.assertIn("error", o)

    def test_errors(self):
        for body in ({"project": "nope", "term": "P3"}, {"project": "parked", "term": "P3"}, {"term": "P3"},
                     {"project": "sample"}, {"project": "sample", "term": ""}, {"project": "sample", "term": 3}):
            for path in ("/api/terms/lookup", "/api/terms", "/api/terms/explain"):
                s, o = self.j("POST", path, body)
                self.assertEqual(s, 400, (path, body, o))
                self.assertIn("error", o)
        self.assertEqual(self.j("GET", "/api/terms?project=nope")[0], 400)
        self.assertEqual(self.j("GET", "/api/terms")[0], 400)
        self.assertEqual(self.j("DELETE", "/api/terms/nope/P3")[0], 400)
        s, o = self.j("POST", "/api/terms/explain", {"project": "sample", "term": "P3"})
        self.assertEqual(s, 404)                                     # not on the list
        self.assertIn("add it first", o["error"])

    def test_the_cap_is_a_clear_error(self):
        self.app.fake = False
        self.app._transport = lambda: must_not_send                 # the real door, and nothing may leave
        model_api.save_key(KEY)
        m = model_api.month_of(datetime.now(timezone.utc))
        (self.config / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": model_api.MONTHLY_CAP_USD - 0.001, "calls": 1}}}))
        self.j("POST", "/api/terms", {"project": "sample", "term": "P3"})
        s, o = self.j("POST", "/api/terms/explain", {"project": "sample", "term": "P3"})
        self.assertEqual(s, 402)
        self.assertIn("cap", o["error"])
        self.assertIn("nothing was sent", o["error"])

    def test_the_walls_hold(self):
        s, o = self.j("GET", "/api/terms?project=sample", headers={"Host": "evil.example:80"})
        self.assertEqual(s, 403)
        s, o = self.j("POST", "/api/terms", {"project": "sample", "term": "P3"}, headers={"Origin": "http://evil.example"})
        self.assertEqual(s, 403)
        self.assertEqual(self.j("GET", "/api/terms?project=sample")[1]["terms"], [])


# ── the CLI ─────────────────────────────────────────────────────────────────

class CliCase(Base):
    def run_cli(self, *args, script="terms.py"):
        env = dict(os.environ, QUORUM_VAULT=str(self.vault), QUORUM_RADIO_STORE=str(self.store))
        return subprocess.run([sys.executable, str(HERE / script)] + list(args), env=env, capture_output=True, text=True)

    def test_lookup_prints_the_name_and_where(self):
        p = self.run_cli("lookup", "sample", "P3")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("P3 in Sample Project: SAMPLE lantern step", p.stdout)
        self.assertIn("Plans/10", p.stdout)
        p = self.run_cli("lookup", "sample", "P3", "--json")
        self.assertEqual(json.loads(p.stdout)["name"], "SAMPLE lantern step")
        p = self.run_cli("lookup", "nope", "P3")
        self.assertEqual(p.returncode, 2)

    def test_a_list_that_cannot_be_read_is_said(self):
        self.run_cli("add", "sample", "P3")
        p = self.store / "terms" / "sample.json"
        p.write_text("{ half")
        r = self.run_cli("list", "sample")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "sample: its list of terms cannot be read (%s): the next add starts a new one and keeps this one beside it" % p)

    def test_add_list_remove_and_the_quorum_verb(self):
        self.assertEqual(self.run_cli("add", "sample", "P3").returncode, 0)
        p = self.run_cli("terms", "list", "sample", "--json", script="quorum_cli.py")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([t["term"] for t in json.loads(p.stdout)["terms"]], ["P3"])
        self.assertEqual(self.run_cli("remove", "sample", "P3").returncode, 0)
        self.assertEqual(self.run_cli("remove", "sample", "P3").returncode, 1)
        self.assertFalse(self.run_cli("list", "sample").returncode)


if __name__ == "__main__":
    unittest.main()
