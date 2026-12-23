#!/usr/bin/env python3
"""
Deterministic gate for spend_readout.py (stdlib `unittest` only, no deps).

The property under test is ABSENT != ZERO: a transcript source the readout
cannot see must never be reported as `$0.00`. Each case drives the REAL CLI as a
subprocess with HOME pointed at a throwaway dir, so nothing here reads the
operator's `~/.claude` — HOME selects both the transcript root and the
settings.json that supplies `cleanupPeriodDays`.

ONE assertion per test method — unittest stops a method at its first failure, so
bundled assertions cannot be owned separately and a mutation would red them as a
block. Case map:
  absent dir      -> no "$0.00" anywhere · exit 3 · the ABSENT header wording ·
                     JSON status no_transcript_dir · JSON total.est_usd null
  old daemon db   -> never read: no "db cross-check" line, no JSON field
  empty dir       -> "$0.00" · exit 0 · "sessions scanned: 0"  — the LIVENESS
                     case the absent-refusal must NOT fire on
  exact rates     -> sonnet-5 $2/$10 vs sonnet-4-6 $3/$15 (the substring table
                     mispriced the first as the second) · a dated id resolves to
                     its base row · fable 1h cache creation bills 2x and 5m
                     1.25x · fable cache READ is flat $0.25/MTok while a
                     non-exempt model reads at 0.1x input · an untiered record
                     prices at 5m AND says so · an unlisted id that still
                     matches a family is priced at the family rate and FLAGGED
  unknown family  -> fable still priced · unknown est null · named in JSON ·
                     JSON total flagged a floor · human "TOTAL is a FLOOR" ·
                     the unrated row still shows its tokens
  --since old     -> the retention WARNING line
  --since recent  -> NO warning line          (liveness for the warning)
  settings.json   -> horizon + source read from cleanupPeriodDays, not the 30d
                     default; and the default when the key is absent
  bad --since     -> exit 2, distinct from 3

Run manually: python3 scripts/spend_readout_test.py   (exit 0 = pass)
"""
import json
import re
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "spend_readout.py"

PROJECT = "/tmp/quorum-spend-gate/proj"


def munge(abs_path):
    """The script's own path rule — kept independent so a drift in it reds."""
    return "".join("-" if c in "/." else c for c in abs_path)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def assistant_record(model, ts, tokens=1000):
    return usage_record(model, ts, input_tokens=tokens, output_tokens=tokens)


def usage_record(model, ts, **usage):
    """One assistant record with an arbitrary `usage` object.

    Defaults every counter to 0 so a case can name ONLY the field it prices —
    a rate test that silently carried 1000 input tokens would not isolate the
    multiplier it claims to measure.
    """
    u = {"input_tokens": 0, "output_tokens": 0,
         "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    u.update(usage)
    return json.dumps({
        "type": "assistant",
        "timestamp": iso(ts),
        "message": {"id": "msg_%s" % model, "model": model, "usage": u},
    })


class SpendReadoutCase(unittest.TestCase):

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="spend_gate_home_"))
        (self.home / ".claude" / "projects").mkdir(parents=True)
        # A REAL project dir (with a .quorum/, as a project has). Its transcript
        # dir is absent unless a case makes it.
        self.proj = Path(tempfile.mkdtemp(prefix="spend_gate_proj_"))
        (self.proj / ".quorum").mkdir()
        self.now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)
        shutil.rmtree(self.proj, ignore_errors=True)

    # -- helpers ---------------------------------------------------------

    def tdir(self):
        return self.home / ".claude" / "projects" / munge(PROJECT)

    def write_settings(self, obj):
        (self.home / ".claude" / "settings.json").write_text(json.dumps(obj))

    def run_readout(self, since, extra=(), project=PROJECT):
        env = dict(os.environ)
        env["HOME"] = str(self.home)
        p = subprocess.run(
            [sys.executable, str(SCRIPT), "--project", str(project),
             "--since", since] + list(extra),
            env=env, capture_output=True, text=True)
        return p

    # -- 1. absent dir: the refusal --------------------------------------
    # One assertion per method: a mutation stops at the first failure in a
    # method, so assertions bundled together cannot be owned separately.

    def test_absent_dir_never_prints_a_dollar_zero(self):
        """The headline property: a source we cannot see is not a $0 spend."""
        self.assertFalse(self.tdir().exists())
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertNotIn("$0.00", p.stdout,
                         "absent != zero: the readout printed a $0.00\n" + p.stdout)

    def test_absent_dir_exits_3(self):
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertEqual(p.returncode, 3,
                         "absent transcript dir must exit 3 (0=measured, "
                         "2=bad args)\n" + p.stdout)

    def test_absent_dir_header_names_the_reason(self):
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertIn(
            "transcripts: %s — ABSENT (never a session with this cwd, or "
            "pruned by Claude Code's transcript retention)" % self.tdir(),
            p.stdout)

    def test_absent_dir_json_status(self):
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        r = json.loads(p.stdout)
        self.assertEqual(r["status"], "no_transcript_dir")
        # No by-source split for a source we cannot see — absent, not zeros.
        self.assertNotIn("by_source", r)

    def test_absent_dir_json_total_is_null(self):
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        self.assertIsNone(json.loads(p.stdout)["total"]["est_usd"])

    # -- 1b. the retired daemon's ledger is never read ---------------------
    # The C++ daemon (retired 2026-10-16, vault Decision #98) kept its own
    # conversations.spent_usd in .quorum/quorum.db; a leftover file must not
    # bring that second reading back.

    def seed_old_daemon_db(self):
        con = sqlite3.connect(str(self.proj / ".quorum" / "quorum.db"))
        con.execute("CREATE TABLE conversations (spent_usd REAL, created_at TEXT)")
        con.execute("INSERT INTO conversations VALUES (3.75, ?)",
                    ((self.now - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),))
        con.commit()
        con.close()

    def test_a_leftover_daemon_db_is_not_read(self):
        self.seed_old_daemon_db()
        p = self.run_readout(iso(self.now - timedelta(hours=3)), project=self.proj)
        self.assertNotIn("db cross-check", p.stdout, p.stdout)

    def test_a_leftover_daemon_db_adds_no_json_field(self):
        self.seed_old_daemon_db()
        p = self.run_readout(iso(self.now - timedelta(hours=3)), ["--json"],
                             project=self.proj)
        self.assertNotIn("db_cross_check_usd", json.loads(p.stdout))

    def test_absent_dir_with_a_project_prints_no_dollar_zero(self):
        p = self.run_readout(iso(self.now - timedelta(hours=3)), project=self.proj)
        self.assertNotIn("$0.00", p.stdout, p.stdout)

    # -- 2. empty dir: the LIVENESS case the refusal must not fire on -----

    def test_empty_dir_prints_a_real_zero(self):
        """LIVENESS: dir present, nothing in it => $0.00. The refusal must NOT
        fire one step the other side of the boundary it guards."""
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertIn("$0.00", p.stdout,
                      "an empty (but PRESENT) dir IS zero\n" + p.stdout)

    def test_empty_dir_exits_0(self):
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertEqual(p.returncode, 0, p.stdout)

    def test_subagent_transcripts_are_counted(self):
        """Subagents write <session>/subagents/*.jsonl; missing them undercounted
        every run that fanned out (the autopilot's whole shape). $0.012 in the
        session + $0.018 in its subagent = $0.030."""
        d = self.tdir()
        (d / "s1" / "subagents").mkdir(parents=True)
        ts = self.now - timedelta(minutes=1)
        (d / "s1.jsonl").write_text(usage_record(
            "claude-sonnet-5", ts, input_tokens=1000, output_tokens=1000) + "\n")
        (d / "s1" / "subagents" / "agent-a1.jsonl").write_text(usage_record(
            "claude-sonnet-4-6", ts, input_tokens=1000, output_tokens=1000) + "\n")
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r["sessions_scanned"], 2)
        self.assertAlmostEqual(r["total"]["est_usd"], 0.030, places=6)

    def test_by_source_splits_main_and_subagents(self):
        """2 fable records in the session file, 1 in its subagent file: each
        source carries its own records/files/tokens, and the two $ add up to
        the TOTAL (same pricing path, no second one)."""
        d = self.tdir()
        (d / "s1" / "subagents").mkdir(parents=True)
        ts = self.now - timedelta(minutes=1)

        def rec(mid, i, o, cr):
            return json.dumps({
                "type": "assistant", "timestamp": iso(ts),
                "message": {"id": mid, "model": "claude-fable-5-1", "usage": {
                    "input_tokens": i, "output_tokens": o,
                    "cache_creation_input_tokens": 0,
                    "cache_read_input_tokens": cr}}})
        (d / "s1.jsonl").write_text(rec("msg_m1", 100, 200, 3000) + "\n" +
                                    rec("msg_m2", 10, 20, 300) + "\n")
        (d / "s1" / "subagents" / "a.jsonl").write_text(
            rec("msg_a1", 7, 9, 11) + "\n")
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        r = json.loads(p.stdout)
        bs = r["by_source"]
        self.assertEqual(bs["main"]["records"], 2)
        self.assertEqual(bs["subagents"]["records"], 1)
        self.assertEqual(bs["main"]["files"], 1)
        self.assertEqual(bs["subagents"]["files"], 1)
        self.assertEqual((bs["main"]["input_tokens"], bs["main"]["output_tokens"],
                          bs["main"]["cache_read_input_tokens"]), (110, 220, 3300))
        self.assertEqual((bs["subagents"]["input_tokens"],
                          bs["subagents"]["output_tokens"],
                          bs["subagents"]["cache_read_input_tokens"]), (7, 9, 11))
        self.assertEqual(round(bs["main"]["est_usd"] + bs["subagents"]["est_usd"], 2),
                         round(r["total"]["est_usd"], 2))
        out = self.run_readout(iso(self.now - timedelta(hours=1))).stdout
        self.assertIn("by source", out)
        self.assertIn("main sessions", out)
        self.assertRegex(out, r"\n  subagents\s+1\s+1\s")

    def test_by_source_no_subagents_is_zero_not_missing(self):
        """A present dir with no subagent transcripts: the subagents row is a
        measured zero, never an absent key."""
        self.seed_one("claude-fable-5-1", input_tokens=1000, output_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        sub = json.loads(p.stdout)["by_source"]["subagents"]
        self.assertEqual((sub["files"], sub["records"], sub["est_usd"]),
                         (0, 0, 0.0))

    def test_empty_dir_scans_zero_sessions(self):
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertIn("sessions scanned: 0", p.stdout)

    # -- 3. an unknown model family is n/a, and floors the TOTAL ----------

    def seed_two_families(self):
        d = self.tdir()
        d.mkdir(parents=True)
        ts = self.now - timedelta(minutes=1)
        (d / "s1.jsonl").write_text(
            assistant_record("claude-fable-5-1", ts) + "\n" +
            assistant_record("some-future-model-9", ts) + "\n")
        return d

    def json_two_families(self):
        self.seed_two_families()
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_known_family_still_priced(self):
        r = self.json_two_families()
        by_model = {m["model"]: m for m in r["models"]}
        # 1000 in @ $10/MTok + 1000 out @ $50/MTok = $0.06
        self.assertAlmostEqual(by_model["claude-fable-5-1"]["est_usd"], 0.06, 4)

    def test_unknown_family_json_est_is_null(self):
        r = self.json_two_families()
        by_model = {m["model"]: m for m in r["models"]}
        self.assertIsNone(by_model["some-future-model-9"]["est_usd"],
                          "an unrated family must be n/a, not $0")

    def test_unknown_family_is_named_in_json(self):
        self.assertEqual(self.json_two_families()["unknown_families"],
                         ["some-future-model-9"])

    def test_unknown_family_makes_json_total_a_floor(self):
        self.assertTrue(self.json_two_families()["total"]["est_is_floor"])

    def test_unknown_family_human_total_says_floor(self):
        self.seed_two_families()
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertIn("TOTAL is a FLOOR", p.stdout)

    def test_unknown_family_human_row_shows_tokens_and_na(self):
        """Absent rate != absent usage: the tokens are still on the row."""
        self.seed_two_families()
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertRegex(p.stdout, r"some-future-model-9\s+1,000\s+1,000.*n/a")

    # -- 3b. EXACT-id rates, cache tiers, and the flagged family fallback --
    # Source of the numbers under test: claude-api skill (Claude Code 2.1.261
    # bundle), pricing table cached 2026-06-24.

    def seed_one(self, model, **usage):
        d = self.tdir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "s1.jsonl").write_text(
            usage_record(model, self.now - timedelta(minutes=1), **usage) + "\n")

    def price_of(self, model, **usage):
        """EST $ for a single record of `model` with exactly this usage."""
        self.seed_one(model, **usage)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        rows = {m["model"]: m for m in json.loads(p.stdout)["models"]}
        return rows[model]["est_usd"]

    def test_sonnet_5_prices_at_its_own_rate(self):
        """$2/$10 — the substring table charged it Sonnet 4.6's $3/$15."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-5", input_tokens=1000,
                          output_tokens=1000), 0.012, places=6)

    def test_opus_5_5_prices_at_its_own_rate(self):
        """$4/$20 — it used to prefix-match claude-opus-5 and take $5/$25."""
        self.assertAlmostEqual(
            self.price_of("claude-opus-5-5", input_tokens=1000,
                          output_tokens=1000), 0.024, places=6)

    def test_opus_5_5_cache_read_is_flat(self):
        """$0.20/MTok flat, not 0.1x of anything."""
        self.assertAlmostEqual(
            self.price_of("claude-opus-5-5", cache_read_input_tokens=1_000_000),
            0.20, places=6)

    def test_mythos_5_1_prices_at_fables_tier(self):
        """$10/$50 — the Claude Code 2.1.292 model table tags claude-mythos-5-1
        `pricing:"tier_10_50_cache_read_0_25"`, the same tier as Fable 5.1.
        Before the row it had no family rate either, so it priced n/a."""
        self.assertAlmostEqual(
            self.price_of("claude-mythos-5-1", input_tokens=1000,
                          output_tokens=1000), 0.060, places=6)

    def test_mythos_5_1_is_an_exact_row_not_a_family_guess(self):
        self.seed_one("claude-mythos-5-1", input_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        rows = {m["model"]: m for m in json.loads(p.stdout)["models"]}
        self.assertEqual(rows["claude-mythos-5-1"]["rate_source"], "exact")

    def test_sonnet_5_5_prices_at_its_own_rate(self):
        """$2/$10 — the 2.1.301 model table tags it
        `tier_2_10_cache_read_0_10`; without a row it took the sonnet family's
        $3/$15 guess."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-5-5", input_tokens=1000,
                          output_tokens=1000), 0.012, places=6)

    def test_sonnet_5_5_cache_read_is_flat(self):
        """$0.10/MTok flat, not 0.1x$2=$0.20."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-5-5", cache_read_input_tokens=1_000_000),
            0.10, places=6)

    def test_haiku_5_5_prices_at_its_long_prompt_rate(self):
        """$0.50/$2.50 — `haiku_55` is $0.10/$0.50 up to a 100k-token prompt
        and $0.50/$2.50 above it; the readout sums tokens per model, so it takes
        the upper tier and never understates. The family guess was $1/$5."""
        self.assertAlmostEqual(
            self.price_of("claude-haiku-5-5", input_tokens=1000,
                          output_tokens=1000), 0.003, places=6)

    def test_haiku_5_5_cache_read_is_flat(self):
        """$0.05/MTok, the long-prompt tier's read rate."""
        self.assertAlmostEqual(
            self.price_of("claude-haiku-5-5", cache_read_input_tokens=1_000_000),
            0.05, places=6)

    def test_haiku_5_5_is_an_exact_row_not_a_family_guess(self):
        self.seed_one("claude-haiku-5-5", input_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        rows = {m["model"]: m for m in json.loads(p.stdout)["models"]}
        self.assertEqual(rows["claude-haiku-5-5"]["rate_source"], "exact")

    def test_fable_5_2_and_mythos_5_2_price_at_their_own_tier(self):
        """$8/$40 — the 2.1.322 model table tags both
        `tier_8_40_cache_read_0_20`; without rows they had no exact rate."""
        for mid in ("claude-fable-5-2", "claude-mythos-5-2"):
            with self.subTest(mid):
                self.assertAlmostEqual(
                    self.price_of(mid, input_tokens=1000, output_tokens=1000),
                    0.048, places=6)

    def test_fable_5_2_and_mythos_5_2_cache_read_is_flat(self):
        """$0.20/MTok flat, not 0.1x$8=$0.80."""
        for mid in ("claude-fable-5-2", "claude-mythos-5-2"):
            with self.subTest(mid):
                self.assertAlmostEqual(
                    self.price_of(mid, cache_read_input_tokens=1_000_000),
                    0.20, places=6)

    def test_fable_5_2_is_an_exact_row_not_a_family_guess(self):
        self.seed_one("claude-fable-5-2", input_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        rows = {m["model"]: m for m in json.loads(p.stdout)["models"]}
        self.assertEqual(rows["claude-fable-5-2"]["rate_source"], "exact")

    def test_opus_5_6_and_sonnet_5_6_price_at_their_own_rate(self):
        """Opus 5.6 $4/$20 and Sonnet 5.6 $2/$10, the 5.5 rows' prices (the
        claude-api skill's model table in the 2.1.357 bundle and the pricing
        page, 2026-12-23). Without rows they took the family guesses, $5/$25 and
        $3/$15."""
        for mid, want in (("claude-opus-5-6", 0.024), ("claude-sonnet-5-6", 0.012)):
            with self.subTest(mid):
                self.assertAlmostEqual(
                    self.price_of(mid, input_tokens=1000, output_tokens=1000),
                    want, places=6)

    def test_opus_5_6_and_sonnet_5_6_cache_read_is_flat(self):
        """$0.20 and $0.10 per MTok (0.05x input), not the 0.1x default."""
        for mid, want in (("claude-opus-5-6", 0.20), ("claude-sonnet-5-6", 0.10)):
            with self.subTest(mid):
                self.assertAlmostEqual(
                    self.price_of(mid, cache_read_input_tokens=1_000_000),
                    want, places=6)

    def test_opus_5_6_and_sonnet_5_6_are_exact_rows_not_family_guesses(self):
        for mid in ("claude-opus-5-6", "claude-sonnet-5-6"):
            with self.subTest(mid):
                self.seed_one(mid, input_tokens=1000)        # one transcript file: each seed replaces the last
                p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
                out = json.loads(p.stdout)
                rows = {m["model"]: m for m in out["models"]}
                self.assertEqual(rows[mid]["rate_source"], "exact")
                self.assertEqual(out["family_rate_models"], [])

    def test_a_longer_unseen_id_is_not_its_prefix_model(self):
        """claude-opus-5-7 is an unseen model, not claude-opus-5: it must be
        flagged as a family-rate guess, never silently priced as Opus 5."""
        self.seed_one("claude-opus-5-7", input_tokens=1000, output_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        self.assertIn("claude-opus-5-7", json.loads(p.stdout)["family_rate_models"])

    def test_sonnet_4_6_keeps_the_older_rate(self):
        """The discriminator: same family, different price. $3/$15."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-4-6", input_tokens=1000,
                          output_tokens=1000), 0.018, places=6)

    def test_dated_model_id_resolves_to_its_base_row(self):
        """Longest-prefix: a dated/suffixed id is not an unknown model."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-5-20260101", input_tokens=1000,
                          output_tokens=1000), 0.012, places=6)

    def test_bracket_suffix_id_still_reads_at_the_flat_rate(self):
        """The FLAT-read table matches by prefix too: `claude-fable-5-1[1m]`
        reads at $0.25/MTok, not 0.1x its input rate."""
        self.assertAlmostEqual(
            self.price_of("claude-fable-5-1[1m]",
                          cache_read_input_tokens=4000), 0.001, places=6)

    def test_bracket_suffix_id_resolves_as_an_exact_row(self):
        """…and it is EXACT, not a family guess — the price happens to match the
        family rate, so only rate_source can tell prefix resolution worked."""
        self.seed_one("claude-fable-5-1[1m]", input_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        rows = {m["model"]: m for m in json.loads(p.stdout)["models"]}
        self.assertEqual(rows["claude-fable-5-1[1m]"]["rate_source"], "exact")

    def test_one_hour_cache_creation_bills_double(self):
        """1h tier = 2x input. fable $10 => $20/MTok on 1000 tok = $0.02."""
        self.assertAlmostEqual(
            self.price_of("claude-fable-5-1",
                          cache_creation={"ephemeral_5m_input_tokens": 0,
                                          "ephemeral_1h_input_tokens": 1000}),
            0.02, places=6)

    def test_five_minute_cache_creation_bills_1_25x(self):
        """The tier's partner case: same tokens, 1.25x => $0.0125."""
        self.assertAlmostEqual(
            self.price_of("claude-fable-5-1",
                          cache_creation={"ephemeral_5m_input_tokens": 1000,
                                          "ephemeral_1h_input_tokens": 0}),
            0.0125, places=6)

    def test_fable_5_1_cache_read_is_a_flat_rate(self):
        """$0.25/MTok flat, NOT 0.1x$10=$1. 4000 tok => $0.001, not $0.004."""
        self.assertAlmostEqual(
            self.price_of("claude-fable-5-1", cache_read_input_tokens=4000),
            0.001, places=6)

    def test_non_exempt_cache_read_is_ten_percent_of_input(self):
        """The flat rate's liveness partner: sonnet-5 reads at 0.1x$2=$0.20."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-5", cache_read_input_tokens=4000),
            0.0008, places=6)

    def test_untiered_cache_creation_prices_at_the_5m_rate(self):
        """An older record with no TTL split: 1.25x, not 2x. 1000 tok @ $2."""
        self.assertAlmostEqual(
            self.price_of("claude-sonnet-5",
                          cache_creation_input_tokens=1000), 0.0025, places=6)

    def test_untiered_cache_creation_says_it_assumed_5m(self):
        """An assumption the reader cannot see is an assumption they'll quote."""
        self.seed_one("claude-sonnet-5", cache_creation_input_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertIn("cache-creation TTL split absent for claude-sonnet-5",
                      p.stdout)

    def test_tiered_record_does_not_claim_an_assumption(self):
        """Liveness for that warning: a split record must NOT print it."""
        self.seed_one("claude-sonnet-5",
                      cache_creation={"ephemeral_5m_input_tokens": 1000,
                                      "ephemeral_1h_input_tokens": 0})
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertNotIn("cache-creation TTL split absent", p.stdout)

    def test_unlisted_id_falls_back_to_the_family_rate(self):
        """No row for claude-opus-9, but 'opus' is known: $5/$25, not n/a."""
        self.assertAlmostEqual(
            self.price_of("claude-opus-9", input_tokens=1000,
                          output_tokens=1000), 0.03, places=6)

    def test_family_fallback_is_flagged_in_json(self):
        self.seed_one("claude-opus-9", input_tokens=1000, output_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)), ["--json"])
        rows = {m["model"]: m for m in json.loads(p.stdout)["models"]}
        self.assertEqual(rows["claude-opus-9"]["rate_source"], "family")

    def test_family_fallback_is_flagged_in_the_human_readout(self):
        """A guessed rate has to announce itself where the operator reads it."""
        self.seed_one("claude-opus-9", input_tokens=1000, output_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertIn("family-rate: claude-opus-9 has no row in the priced "
                      "table", p.stdout)

    def test_exact_id_is_not_flagged_as_a_family_rate(self):
        """Liveness for the flag: a priced id must not wear the warning."""
        self.seed_one("claude-sonnet-5", input_tokens=1000, output_tokens=1000)
        p = self.run_readout(iso(self.now - timedelta(hours=1)))
        self.assertNotIn("family-rate:", p.stdout)

    # -- 4/5. the retention horizon warning, and its liveness -------------

    def test_since_before_horizon_warns(self):
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(days=60)))
        self.assertIn("may have been pruned — totals are a FLOOR", p.stdout)

    def test_since_after_horizon_does_not_warn(self):
        """The warning's liveness partner: one step inside the horizon, silent."""
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertNotIn("may have been pruned", p.stdout)

    def test_horizon_line_always_prints(self):
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("retention horizon", p.stdout)

    def test_horizon_reads_settings_json(self):
        self.write_settings({"cleanupPeriodDays": 7})
        self.tdir().mkdir(parents=True)
        expected = (self.now - timedelta(days=7)).date().isoformat()
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("retention horizon ≈ %s" % expected, p.stdout)

    def test_horizon_names_settings_json_as_the_source(self):
        self.write_settings({"cleanupPeriodDays": 7})
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("source: settings.json", p.stdout)

    def test_horizon_falls_back_to_default_when_unset(self):
        """settings.json exists but sets no cleanupPeriodDays => 30, "default"."""
        self.write_settings({"model": "claude-fable-5-1[1m]"})
        self.tdir().mkdir(parents=True)
        expected = (self.now - timedelta(days=30)).date().isoformat()
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("retention horizon ≈ %s" % expected, p.stdout)

    def test_horizon_names_default_as_the_source(self):
        self.write_settings({"model": "claude-fable-5-1[1m]"})
        self.tdir().mkdir(parents=True)
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("source: default", p.stdout)

    def test_nonpositive_cleanup_period_falls_back(self):
        """A 0/negative setting must not become a zero-day horizon (which would
        warn on every window). Fall back rather than assert nonsense."""
        self.write_settings({"cleanupPeriodDays": 0})
        self.tdir().mkdir(parents=True)
        expected = (self.now - timedelta(days=30)).date().isoformat()
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("retention horizon ≈ %s  (cleanupPeriodDays=30, "
                      "source: default)" % expected, p.stdout)

    def test_unreadable_settings_falls_back(self):
        """A corrupt settings.json must not silently widen the horizon."""
        (self.home / ".claude" / "settings.json").write_text("{ not json")
        self.tdir().mkdir(parents=True)
        expected = (self.now - timedelta(days=30)).date().isoformat()
        p = self.run_readout(iso(self.now - timedelta(days=1)))
        self.assertIn("retention horizon ≈ %s  (cleanupPeriodDays=30, "
                      "source: default)" % expected, p.stdout)

    # -- 6. the other two exit codes stay distinct ------------------------

    def test_bad_since_exits_2(self):
        """2 (bad args) must not collide with 3 (absent source)."""
        p = self.run_readout("not-a-timestamp")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    # -- 7. --session: one main transcript + its own subagents, nothing else --
    # Why: a close line written for one project's session counted every session
    # in the cwd's window — on 2026-10-02 two projects' close lines,
    # four minutes apart, each carried the other's turns. The session is the
    # scope, so the window may be omitted and defaults to the session's records.

    def run_raw(self, args, project=PROJECT):
        env = dict(os.environ)
        env["HOME"] = str(self.home)
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--project", str(project)] + list(args),
            env=env, capture_output=True, text=True)

    def seed_two_sessions(self, ids=("s1", "s2")):
        """Two sessions, each a fable main ($0.06) + a sonnet-5 subagent
        ($0.012). Distinct message ids per file so dedupe cannot merge them."""
        d = self.tdir()
        ts = self.now - timedelta(minutes=1)
        for sid in ids:
            (d / sid / "subagents").mkdir(parents=True)
            main = json.loads(usage_record("claude-fable-5-1", ts,
                                           input_tokens=1000, output_tokens=1000))
            main["message"]["id"] = "msg_main_%s" % sid
            sub = json.loads(usage_record("claude-sonnet-5", ts,
                                          input_tokens=1000, output_tokens=1000))
            sub["message"]["id"] = "msg_sub_%s" % sid
            (d / ("%s.jsonl" % sid)).write_text(json.dumps(main) + "\n")
            (d / sid / "subagents" / "agent-a.jsonl").write_text(
                json.dumps(sub) + "\n")
        return d

    def test_session_counts_only_that_session_and_its_subagents(self):
        """s1 main $0.06 + s1 subagent $0.012 = $0.072; s2's $0.072 excluded."""
        self.seed_two_sessions()
        p = self.run_raw(["--session", "s1", "--json"])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertAlmostEqual(json.loads(p.stdout)["total"]["est_usd"],
                               0.072, places=6)

    def test_session_by_source_sees_one_main_and_one_subagent_file(self):
        self.seed_two_sessions()
        p = self.run_raw(["--session", "s1", "--json"])
        bs = json.loads(p.stdout)["by_source"]
        self.assertEqual((bs["main"]["files"], bs["subagents"]["files"]), (1, 1))

    def test_session_unique_prefix_resolves_to_the_full_id(self):
        """The scratchpad path shows the first 8 chars; a unique prefix is enough."""
        self.seed_two_sessions(ids=("abc123-x", "abd456-y"))
        p = self.run_raw(["--session", "abc", "--json"])
        self.assertEqual(json.loads(p.stdout)["session"], "abc123-x")

    def test_session_ambiguous_prefix_exits_2_and_names_the_matches(self):
        """Two sessions share the prefix: refuse, say which, never pick one."""
        self.seed_two_sessions(ids=("abc123-x", "abd456-y"))
        p = self.run_raw(["--session", "ab", "--json"])
        self.assertEqual(
            (p.returncode, "ambiguous" in p.stderr,
             "abc123-x" in p.stderr and "abd456-y" in p.stderr),
            (2, True, True), p.stdout + p.stderr)

    def test_session_unknown_exits_2_and_says_so(self):
        self.seed_two_sessions()
        p = self.run_raw(["--session", "zzz", "--json"])
        self.assertEqual((p.returncode, "no session" in p.stderr), (2, True),
                         p.stdout + p.stderr)

    def test_session_absent_dir_still_exits_3(self):
        """ABSENT != zero holds for a scoped read too: no dir, no session, 3."""
        p = self.run_raw(["--session", "s1"])
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)

    def test_session_without_since_counts_the_whole_session(self):
        """No --since: the window starts at the session's FIRST record. A record
        three hours old ($0.06) and one a minute old ($0.06) both count."""
        d = self.tdir()
        d.mkdir(parents=True)
        old = json.loads(usage_record("claude-fable-5-1",
                                      self.now - timedelta(hours=3),
                                      input_tokens=1000, output_tokens=1000))
        old["message"]["id"] = "msg_old"
        new = json.loads(usage_record("claude-fable-5-1",
                                      self.now - timedelta(minutes=1),
                                      input_tokens=1000, output_tokens=1000))
        new["message"]["id"] = "msg_new"
        (d / "s1.jsonl").write_text(json.dumps(old) + "\n" + json.dumps(new) + "\n")
        p = self.run_raw(["--session", "s1", "--json"])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertAlmostEqual(json.loads(p.stdout)["total"]["est_usd"],
                               0.12, places=6)

    def test_session_json_reports_the_derived_since(self):
        """The window line must say where it started: the first record's time."""
        d = self.tdir()
        d.mkdir(parents=True)
        first = self.now - timedelta(hours=3)
        (d / "s1.jsonl").write_text(
            json.dumps({"type": "user", "timestamp": iso(first)}) + "\n" +
            usage_record("claude-fable-5-1", self.now - timedelta(minutes=1),
                         input_tokens=1000) + "\n")
        p = self.run_raw(["--session", "s1", "--json"])
        r = json.loads(p.stdout)
        self.assertEqual((r["since"], r["since_from_session"]), (iso(first), True))

    def test_session_explicit_since_still_narrows(self):
        """--since given WITH --session: the window applies inside the session.
        The 3-hour-old record is outside a 1-hour window => only $0.06."""
        d = self.tdir()
        d.mkdir(parents=True)
        old = json.loads(usage_record("claude-fable-5-1",
                                      self.now - timedelta(hours=3),
                                      input_tokens=1000, output_tokens=1000))
        old["message"]["id"] = "msg_old"
        new = json.loads(usage_record("claude-fable-5-1",
                                      self.now - timedelta(minutes=1),
                                      input_tokens=1000, output_tokens=1000))
        new["message"]["id"] = "msg_new"
        (d / "s1.jsonl").write_text(json.dumps(old) + "\n" + json.dumps(new) + "\n")
        p = self.run_raw(["--session", "s1",
                          "--since", iso(self.now - timedelta(hours=1)), "--json"])
        self.assertAlmostEqual(json.loads(p.stdout)["total"]["est_usd"],
                               0.06, places=6)

    def test_session_human_readout_names_the_session(self):
        self.seed_two_sessions()
        p = self.run_raw(["--session", "s1"])
        self.assertIn("session: s1", p.stdout)

    def test_no_since_and_no_session_exits_2(self):
        """Unscoped AND unwindowed is a refusal, not a scan of everything."""
        self.tdir().mkdir(parents=True)
        p = self.run_raw(["--json"])
        self.assertEqual((p.returncode, "--since" in p.stderr), (2, True),
                         p.stdout + p.stderr)

    # -- 9. --line: the one-line close record ------------------------------
    # Every session close pastes a `spend:` line into a vault note by hand. In
    # the two days to 2026-10-09 ten sessions wrote 34 such lines in three
    # sentence shapes (one session left five progressive copies), so the
    # readout that must later dedupe them has no fixed form to parse. --line
    # emits the ONE canonical shape, and only for a --session read (#92: a
    # close line names the session, never the cwd window).

    def test_line_requires_session_exits_2(self):
        """A close line without a session would be the cwd window — refused."""
        self.tdir().mkdir(parents=True)
        p = self.run_raw(["--since", iso(self.now - timedelta(hours=1)), "--line"])
        self.assertEqual((p.returncode, "--line needs --session" in p.stderr),
                         (2, True), p.stdout + p.stderr)

    def test_line_and_json_together_exit_2(self):
        self.seed_two_sessions()
        p = self.run_raw(["--session", "s1", "--line", "--json"])
        self.assertEqual((p.returncode, "--line and --json" in p.stderr),
                         (2, True), p.stdout + p.stderr)

    def test_line_is_exactly_one_line(self):
        """No header, no table, no caveat — the line IS the output."""
        self.seed_two_sessions()
        p = self.run_raw(["--session", "s1", "--line"])
        self.assertEqual((p.returncode, p.stdout.strip().count("\n")), (0, 0),
                         p.stdout + p.stderr)

    def test_line_names_the_session_by_its_first_eight_chars(self):
        """The scratchpad path shows 8 chars; the line quotes the same prefix."""
        self.seed_two_sessions(ids=("0123456789abcdef", "zz"))
        p = self.run_raw(["--session", "0123", "--line"])
        self.assertIn("spend: `quorum spend --session 01234567` = ", p.stdout)

    def test_line_carries_main_subagents_and_total(self):
        """main fable $0.06 · subagents sonnet-5 $0.012 · total $0.072."""
        self.seed_two_sessions()
        line = self.run_raw(["--session", "s1", "--line"]).stdout
        self.assertEqual(("main $0.06 (" in line, "subagents $0.01 (" in line,
                          "total $0.07 EST" in line), (True, True, True), line)

    def test_line_gives_the_subagent_share(self):
        """$0.012 of $0.072 = 17%, with the subagent file count beside it."""
        self.seed_two_sessions()
        line = self.run_raw(["--session", "s1", "--line"]).stdout
        self.assertIn("(1 file, 17%)", line)

    def test_line_gives_main_context_per_turn(self):
        """(cache-w + cache-r) / main turns: (1,000 + 139,000) / 1 = ~140k."""
        d = self.tdir()
        d.mkdir(parents=True)
        (d / "s1.jsonl").write_text(
            usage_record("claude-fable-5-1", self.now - timedelta(minutes=1),
                         cache_creation_input_tokens=1000,
                         cache_read_input_tokens=139000) + "\n")
        line = self.run_raw(["--session", "s1", "--line"]).stdout
        self.assertIn("(1 turn, ~140k context/turn)", line)

    def test_line_shows_the_window_start(self):
        """The window starts at the session's first record (no --since)."""
        d = self.tdir()
        d.mkdir(parents=True)
        first = self.now - timedelta(hours=3)
        (d / "s1.jsonl").write_text(
            json.dumps({"type": "user", "timestamp": iso(first)}) + "\n" +
            usage_record("claude-fable-5-1", self.now - timedelta(minutes=1),
                         input_tokens=1000) + "\n")
        line = self.run_raw(["--session", "s1", "--line"]).stdout
        self.assertIn("window %s" % first.strftime("%Y-%m-%dT%H:%MZ"), line)

    def seed_closed_session(self):
        """A session whose last record (a subagent's) is 2h old, its main 3h."""
        d = self.tdir()
        (d / "s1" / "subagents").mkdir(parents=True)
        (d / "s1.jsonl").write_text(
            usage_record("claude-fable-5-1", self.now - timedelta(hours=3),
                         input_tokens=1000) + "\n")
        sub = json.loads(usage_record("claude-sonnet-5",
                                      self.now - timedelta(hours=2),
                                      input_tokens=1000))
        sub["message"]["id"] = "msg_sub"
        (d / "s1" / "subagents" / "agent-a.jsonl").write_text(json.dumps(sub) + "\n")
        return self.now - timedelta(hours=2)

    def test_line_shows_the_window_end_at_the_last_record(self):
        """No --until: a line read after the session closed (a backfill, 10-16)
        ends at its LAST record across main + subagents, not at the read time."""
        last = self.seed_closed_session()
        line = self.run_raw(["--session", "s1", "--line"]).stdout
        # The end repeats its date when the window crosses UTC midnight.
        self.assertRegex(line, r"→ (%s)?%s" % (re.escape(last.strftime("%Y-%m-%dT")),
                                                re.escape(last.strftime("%H:%MZ"))))

    def test_session_json_reports_the_derived_until(self):
        last = self.seed_closed_session()
        r = json.loads(self.run_raw(["--session", "s1", "--json"]).stdout)
        self.assertEqual((r["until"], r["until_from_session"]), (iso(last), True))

    def test_session_explicit_until_is_kept(self):
        self.seed_closed_session()
        until = iso(self.now - timedelta(minutes=30))
        r = json.loads(self.run_raw(["--session", "s1", "--until", until,
                                     "--json"]).stdout)
        self.assertEqual((r["until"], r["until_from_session"]), (until, False))

    def test_line_marks_a_floored_total_with_a_plus(self):
        """An unrated subagent model: its tokens count, its $ does not — the
        total says so with the same '+' the table uses, never a clean figure."""
        d = self.seed_two_sessions()
        (d / "s1" / "subagents" / "agent-b.jsonl").write_text(
            usage_record("claude-zeta-9", self.now - timedelta(minutes=1),
                         input_tokens=1000, output_tokens=1000) + "\n")
        line = self.run_raw(["--session", "s1", "--line"]).stdout
        self.assertIn("total $0.07+ EST", line)

    def test_line_absent_dir_prints_no_dollar_and_exits_3(self):
        """ABSENT != zero on the one-line form too."""
        p = self.run_raw(["--session", "s1", "--line"])
        self.assertEqual((p.returncode, "$" in p.stdout, "n/a" in p.stdout),
                         (3, False, True), p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
