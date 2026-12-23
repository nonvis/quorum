#!/usr/bin/env python3
"""Tests for overnight.py — `quorum overnight <project>` (vault Quorum Decision #128): one owner-started
headless session that runs the vault's overnight run prompt for one project, a per-host record of the
night, and a $0 score read from the vault's ledger note. Real temp dirs, the fake runner."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import overnight  # noqa: E402

NOW = datetime(2026, 10, 29, 13, 0, tzinfo=timezone.utc)      # 22:00 KST, 10-29
RUN_PROMPT = "01_Projects/SampleTool/30 - Run Prompt — The Overnight.md"
LEDGER = "01_Projects/SampleTool/31 - Overnight Ledger.md"
S2 = "01_Projects/SampleTwo"
LATER = datetime(2026, 11, 20, 3, 0, tzinfo=timezone.utc)     # 12:00 KST, 11-20: nights to 11-13 are a week old


def git(d, *args):
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t"] + list(args),
                   check=True, capture_output=True)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.vault = root / "vault"
        (self.vault / "06_Metadata").mkdir(parents=True)
        (self.vault / "01_Projects" / "SampleTool").mkdir(parents=True)
        (self.vault / "01_Projects" / "SampleTwo").mkdir(parents=True)
        (self.vault / "01_Projects" / "SampleThird").mkdir(parents=True)
        (self.vault / "00_Inbox").mkdir()
        (self.vault / "Action Queue").mkdir()
        projects = {
            "v": 1,
            "overnight": {"run_prompt": RUN_PROMPT, "ledger": LEDGER},
            "projects": {
                "sampletwo": {"name": "SampleTwo", "notes": ["01_Projects/SampleTwo/28 - *.md"],
                              "folders": ["01_Projects/SampleTwo"], "repos": ["sampletwo"], "active": True},
                "samplethird": {"name": "SampleThird", "notes": ["01_Projects/SampleThird/08 - *.md"],
                                "folders": ["01_Projects/SampleThird"], "repos": ["samplethird"], "active": True},
                "sampleoff": {"name": "SampleOff", "notes": [], "folders": ["01_Projects/SampleOff"],
                              "repos": [], "active": False},
            },
        }
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps(projects))
        (self.vault / RUN_PROMPT).write_text(
            "---\ntitle: Run Prompt — The Overnight\n---\n# The Overnight\n\n## §0 Walls\n\n"
            "## Project: sampletwo\n\nwalls and gap sources for SampleTwo\n\n## §5 The morning\n")
        (self.vault / LEDGER).write_text(
            "---\ntitle: Overnight Ledger\n---\n# Overnight Ledger\n\n"
            "| Night | Project | Draft | Lane | Verdict | Landed |\n|---|---|---|---|---|---|\n"
            "| 2026-10-28 n1 | sampletwo | Inbox/00 SAMPLE draft A | research | Keep | Research/16 |\n"
            "| 2026-10-28 n1 | sampletwo | Inbox/01 SAMPLE draft B | research | Keep | Research/17 |\n"
            "| 2026-10-29 n3 | sampletwo | Inbox/00 SAMPLE draft C | depth | Discard | — |\n"
            "| 2026-10-29 n3 | sampletwo | Inbox/03 SAMPLE draft D | research |  |  |\n"
            "| 2026-10-30 n4 | samplethird | Inbox/00 SAMPLE draft E | research | Keep | Research/00 |\n")
        (self.vault / "01_Projects" / "SampleTwo" / "28 - Briefing.md").write_text("# S2\n")
        git(self.vault, "init", "-q", "-b", "main")
        git(self.vault, "add", "-A")
        git(self.vault, "commit", "-qm", "init")
        self.store = overnight.Store(root / "store")
        self.runner = overnight.FakeRunner()

    def tearDown(self):
        self.tmp.cleanup()


class PlanTest(Case):
    def test_a_project_resolves_to_its_appendix(self):
        p = overnight.plan(self.vault, "sampletwo")
        self.assertEqual(p["name"], "SampleTwo")
        self.assertEqual(p["run_prompt"], RUN_PROMPT)
        self.assertEqual(p["ledger"], LEDGER)
        self.assertEqual(p["folders"], ["01_Projects/SampleTwo"])
        self.assertTrue(p["run_prompt_path"].is_file())

    def test_no_appendix_no_night(self):
        with self.assertRaises(overnight.OvernightError) as cm:
            overnight.plan(self.vault, "samplethird")
        self.assertIn("## Project: samplethird", str(cm.exception))

    def test_unknown_and_inactive_projects_are_refused(self):
        with self.assertRaises(overnight.OvernightError):
            overnight.plan(self.vault, "nope")
        with self.assertRaises(overnight.OvernightError):
            overnight.plan(self.vault, "sampleoff")

    def test_the_projects_file_must_name_the_run_prompt(self):
        f = self.vault / "06_Metadata" / "quorum-projects.json"
        d = json.loads(f.read_text())
        del d["overnight"]
        f.write_text(json.dumps(d))
        with self.assertRaises(overnight.OvernightError) as cm:
            overnight.plan(self.vault, "sampletwo")
        self.assertIn("overnight", str(cm.exception))


class CommandTest(Case):
    def test_the_command_runs_headless_from_the_vault_with_the_walls_denied(self):
        p = overnight.plan(self.vault, "sampletwo")
        r = overnight.Runner()
        cmd = r.command(p, self.vault, "0123abcd-0000-4000-8000-000000000000")
        self.assertEqual(cmd[:2], [r.claude, "-p"])
        self.assertIn("--session-id", cmd)
        self.assertEqual(cmd[cmd.index("--session-id") + 1], "0123abcd-0000-4000-8000-000000000000")
        self.assertEqual(cmd[cmd.index("--model") + 1], overnight.MODEL)
        self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "acceptEdits")
        self.assertEqual(cmd[cmd.index("--max-budget-usd") + 1], overnight.BUDGET_USD)
        self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
        allowed = cmd[cmd.index("--allowedTools") + 1]
        for t in ("Agent", "WebFetch", "WebSearch", "Write", "Bash(git add:*)", "Bash(quorum:*)"):
            self.assertIn(t, allowed)
        denied = cmd[cmd.index("--disallowedTools") + 1]
        for t in ("Bash(gcloud:*)", "Bash(docker:*)", "Bash(git checkout:*)", "Bash(git stash:*)", "Bash(ssh:*)"):
            self.assertIn(t, denied)
        self.assertNotIn("--add-dir", cmd)                      # the vault is the cwd; repos stay read-only

    def test_only_the_vaults_project_settings_reach_the_night(self):
        # A host's `.claude/settings.local.json` (a bare "Bash" on the MSI, `scripts/pf up *`) and the user's
        # `~/.claude/settings.json` (a bare "Bash", "Write", "Edit" on the Mac) collect allows from hand sessions;
        # loaded into the night, they outrank the walls ALLOWED was written to be.
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault, "0123abcd-0000-4000-8000-000000000000")
        self.assertIn("--setting-sources", cmd)
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "project")  # the vault's hooks + tracked allows

    def test_the_night_runs_on_opus_5_6_with_an_exact_rate_row(self):
        # The default, read with the env override unset in a fresh interpreter; the night's spend line needs an
        # exact rate row for whatever model the verb names.
        env = {k: v for k, v in os.environ.items() if k != "QUORUM_OVERNIGHT_MODEL"}
        r = subprocess.run([sys.executable, "-c", "import overnight; print(overnight.MODEL)"], cwd=str(HERE), env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "claude-opus-5-6", r.stderr)
        import spend_readout
        self.assertEqual(spend_readout.resolve_rate(r.stdout.strip())[1], "exact")

    def test_the_effort_is_set_by_the_verb_not_the_users_settings(self):
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault, "0123abcd-0000-4000-8000-000000000000")
        self.assertIn("--effort", cmd)
        self.assertEqual(cmd[cmd.index("--effort") + 1], overnight.EFFORT)

    def test_a_night_never_starts_a_night_or_a_model_verb(self):
        # Bash(quorum:*) is for lookups, lint and curate; the run prompt quotes `quorum overnight <project>` itself.
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault, "0123abcd-0000-4000-8000-000000000000")
        denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
        for t in ("Bash(quorum overnight:*)", "Bash(quorum radio:*)", "Bash(quorum web:*)"):
            self.assertIn(t, denied)

    def test_textutil_is_allowed_to_read_a_docx_or_saved_html_into_scratch(self):
        # Two nights on the Mac (n6 11-01, n3 11-03): subagents asked for `textutil -convert txt`
        # ten times to read a .docx or a saved HTML page and were refused each time; a converter writing into
        # scratch is curl -o's shape, and the walls on where a night writes are prose either way.
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault, "0123abcd-0000-4000-8000-000000000000")
        self.assertIn("Bash(textutil:*)", cmd[cmd.index("--allowedTools") + 1].split(","))

    def test_openssl_x509_is_allowed_to_read_a_cert_but_no_other_openssl_verb(self):
        # Night n7 (11-07, the MSI): a subagent asked for `openssl x509 -noout -subject -issuer -dates` on two
        # downloaded attestation certs four times and was refused each time, then parsed the PEMs in Python. x509
        # reads a cert; a bare openssl:* would add s_client, enc and req.
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault, "0123abcd-0000-4000-8000-000000000000")
        allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
        self.assertIn("Bash(openssl x509:*)", allowed)
        self.assertEqual([t for t in allowed if t.startswith("Bash(openssl")], ["Bash(openssl x509:*)"])

    def test_repo_history_is_allowed_by_exact_path_never_a_bare_git_c(self):
        roots = Path(self.tmp.name) / "roots"
        (roots / "a" / "sampletwo" / ".git").mkdir(parents=True)
        (roots / "b" / "notarepo").mkdir(parents=True)
        p = {"repos": ["sampletwo", "notarepo", "missing"]}
        got = overnight.repo_allows(p, roots=(str(roots / "a"), str(roots / "b")))
        repo = roots / "a" / "sampletwo"
        # A 10-31 night: a subagent was refused `git -C <repo> status` and `git -C <repo> grep`, read the
        # refusals as "Bash denied" and skipped `quorum where` — status and grep join log and show.
        self.assertEqual(got, ["Bash(git -C %s %s:*)" % (repo, v) for v in ("log", "show", "status", "grep")])
        allowed = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault,
                                             "0123abcd-0000-4000-8000-000000000000")
        self.assertNotIn("Bash(git -C:*)", allowed[allowed.index("--allowedTools") + 1].split(","))

    def test_the_vaults_own_status_and_history_are_allowed_by_exact_path(self):
        # Night 2 (10-30) was refused `git -C <vault> status -sb` four times: only a bare `git status` was on
        # the list. The vault's read verbs by its exact path; a bare `git -C` would let a repo's checkout past DENIED.
        allowed = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault,
                                             "0123abcd-0000-4000-8000-000000000000")
        allowed = allowed[allowed.index("--allowedTools") + 1].split(",")
        for verb in ("status", "log", "show", "diff"):
            self.assertIn("Bash(git -C %s %s:*)" % (self.vault, verb), allowed)
        self.assertNotIn("Bash(git -C:*)", allowed)
        self.assertFalse([a for a in allowed if a.startswith("Bash(git -C %s checkout" % self.vault)])

    def test_the_scratch_dir_is_the_one_added_dir_never_a_repo(self):
        scratch = Path(self.tmp.name) / "store" / "sampletwo" / "2026-10-29-scratch"
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault,
                                         "0123abcd-0000-4000-8000-000000000000", scratch=scratch)
        self.assertEqual(cmd.count("--add-dir"), 1)
        self.assertEqual(cmd[cmd.index("--add-dir") + 1], str(scratch))

    def test_the_night_runs_sandboxed_writing_only_its_scratch_and_the_repo_indexes(self):
        # The prefix rules leak by their semantics: `Bash(python3:*)` runs anything, `ssh` included, past DENIED.
        # Probed headless 11-07 on 2.1.319 (MSI, bubblewrap): under this block a python3 write into a repo is
        # "Read-only file system", github.com:22 has no DNS, scratch and the vault (cwd) take writes, `quorum where`
        # refreshes a repo index, curl gets its 200, `git push --dry-run` reaches GitHub, and a commit in cwd lands.
        roots = Path(self.tmp.name) / "roots"
        for name in ("sampletwo", "sampleapp"):
            (roots / "a" / name / ".git").mkdir(parents=True)
        (self.vault / "06_Metadata" / "quorum-repos.txt").write_text("# repos\nsampletwo\nsampleapp  # ui\nmissing\n")
        scratch = Path(self.tmp.name) / "store" / "sampletwo" / "2026-10-29-scratch"
        s = overnight.sandbox_settings(self.vault, scratch, roots=(str(roots / "a"),))["sandbox"]
        self.assertIs(s["enabled"], True)
        self.assertIs(s["failIfUnavailable"], True)          # no bubblewrap = no night, never an unwalled one
        self.assertIs(s["allowUnsandboxedCommands"], False)  # the model cannot ask its way out
        self.assertIs(s["autoAllowBashIfSandboxed"], False)  # ALLOWED stays the gate; the sandbox is a second wall
        # Every allowlisted repo's index (a lookup from the vault refreshes them all), never a working tree.
        self.assertEqual(s["filesystem"]["allowWrite"],
                         [str(scratch), str(roots / "a" / "sampletwo" / ".quorum"), str(roots / "a" / "sampleapp" / ".quorum")])
        self.assertEqual(s["excludedCommands"], ["git push", "git pull"])  # SSH to GitHub needs a direct socket
        self.assertEqual(s["network"]["allowedDomains"], ["*"])  # curl is the gap lanes' fetcher (174 in one night)
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault,
                                         "0123abcd-0000-4000-8000-000000000000", scratch=scratch)
        self.assertEqual(json.loads(cmd[cmd.index("--settings") + 1]), overnight.sandbox_settings(self.vault, scratch))

    def test_write_and_edit_reach_only_the_vault_and_the_scratch(self):
        # A bare "Write" / "Edit" reached any path; the probe's Write into a repo was refused once scoped.
        scratch = Path(self.tmp.name) / "store" / "sampletwo" / "2026-10-29-scratch"
        cmd = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault,
                                         "0123abcd-0000-4000-8000-000000000000", scratch=scratch)
        allowed = cmd[cmd.index("--allowedTools") + 1].split(",")
        self.assertNotIn("Write", allowed)
        self.assertNotIn("Edit", allowed)
        for tool in ("Write", "Edit"):
            self.assertIn("%s(/%s/**)" % (tool, os.path.abspath(self.vault)), allowed)
            self.assertIn("%s(/%s/**)" % (tool, os.path.abspath(scratch)), allowed)
        bare = overnight.Runner().command(overnight.plan(self.vault, "sampletwo"), self.vault,
                                          "0123abcd-0000-4000-8000-000000000000")
        bare = bare[bare.index("--allowedTools") + 1].split(",")
        self.assertEqual([a for a in bare if a.startswith(("Write", "Edit"))],
                         ["Write(/%s/**)" % os.path.abspath(self.vault), "Edit(/%s/**)" % os.path.abspath(self.vault)])

    def test_the_prompt_names_the_note_the_appendix_and_the_session(self):
        p = overnight.plan(self.vault, "sampletwo")
        text = overnight.user_prompt(p, "0123abcd-0000-4000-8000-000000000000", NOW)
        self.assertIn(RUN_PROMPT, text)
        self.assertIn("## Project: sampletwo", text)
        self.assertIn("0123abcd", text)
        self.assertIn("2026-10-29 22:00 KST", text)
        self.assertNotIn("Sang is asleep", text)                # the note says what it is; the prompt only starts it

    def test_the_prompt_leaves_the_push_to_the_morning(self):
        # The vault's pre-push hook refuses a plain git push; only the owner's push script pushes, which a night can't run.
        text = overnight.user_prompt(overnight.plan(self.vault, "sampletwo"), "0123abcd-0000-4000-8000-000000000000", NOW)
        self.assertNotIn("pushed", text)
        self.assertIn("the morning session pushes", text)

    def test_the_nights_git_commits_unsigned(self):
        # The sandbox hides the signing key, so a signed commit fails mid-night; the night's own git signs nothing.
        env = overnight.night_env({"PATH": "/bin"})
        self.assertEqual(env["PATH"], "/bin")
        self.assertEqual(env["GIT_CONFIG_COUNT"], "2")
        self.assertEqual([(env["GIT_CONFIG_KEY_%d" % i], env["GIT_CONFIG_VALUE_%d" % i]) for i in range(2)],
                         [("commit.gpgsign", "false"), ("tag.gpgsign", "false")])

    def test_a_callers_git_config_env_is_kept_and_extended(self):
        env = overnight.night_env({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.pager", "GIT_CONFIG_VALUE_0": "cat"})
        self.assertEqual(env["GIT_CONFIG_COUNT"], "3")
        self.assertEqual((env["GIT_CONFIG_KEY_0"], env["GIT_CONFIG_VALUE_0"]), ("core.pager", "cat"))
        self.assertEqual((env["GIT_CONFIG_KEY_1"], env["GIT_CONFIG_KEY_2"]), ("commit.gpgsign", "tag.gpgsign"))

    def test_the_runner_starts_claude_with_the_nights_env(self):
        seen = {}

        def fake_popen(cmd, **kw):
            seen.update(kw)
            raise OSError("stub")
        real, overnight.subprocess.Popen = overnight.subprocess.Popen, fake_popen
        try:
            out = overnight.Runner()(overnight.plan(self.vault, "sampletwo"), self.vault,
                                     "0123abcd-0000-4000-8000-000000000000", "prompt")
        finally:
            overnight.subprocess.Popen = real
        self.assertEqual(out["status"], "error")
        self.assertEqual(seen["env"]["GIT_CONFIG_VALUE_%d" % (int(seen["env"]["GIT_CONFIG_COUNT"]) - 2)], "false")


class NightTest(Case):
    def test_a_night_records_its_drafts_report_cost_and_session(self):
        events = []
        row = overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW, on_event=events.append)
        self.assertEqual(row["project"], "sampletwo")
        self.assertEqual(row["date"], "2026-10-29")
        self.assertEqual(row["status"], "done")
        self.assertEqual(row["drafts"], ["00_Inbox/00 - Research draft — A (2026-10-29).md",
                                         "00_Inbox/01 - Depth draft — B (2026-10-29).md"])
        self.assertEqual(row["report"], "Action Queue/99 - Morning report — overnight, night 4: SampleTwo (2026-10-29).md")
        self.assertAlmostEqual(row["cost"], 12.5)
        self.assertEqual(row["tools"], 4)
        self.assertEqual(len(row["session"]), 36)
        self.assertEqual(row["run_prompt"], RUN_PROMPT)
        self.assertEqual(self.runner.calls[0]["cwd"], str(self.vault))
        self.assertIn("## Project: sampletwo", self.runner.calls[0]["prompt"])
        saved = self.store.night("sampletwo", "2026-10-29")
        self.assertEqual(saved["session"], row["session"])
        self.assertEqual([e["event"] for e in events][:2], ["started", "tool"])
        self.assertEqual(events[-1]["event"], "done")

    def test_a_night_gets_its_own_scratch_named_in_the_prompt_and_removed_when_done(self):
        # Night 2 put its scratch under ~/.claude/projects/<session>/ (refused: a sensitive path), then /tmp by hand.
        row = overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        call = self.runner.calls[0]
        scratch = self.store.scratch("sampletwo", "2026-10-29")
        self.assertEqual(call["scratch"], str(scratch))
        self.assertTrue(call["scratch_existed"])
        self.assertIn(str(scratch), call["prompt"])
        self.assertEqual(row["scratch"], str(scratch))
        self.assertFalse(scratch.exists())                      # a done night leaves no scratch behind
        self.assertEqual(self.store.nights()[0]["session"], row["session"])

    def test_a_failed_night_keeps_its_scratch_for_the_rerun(self):
        self.runner.fail = "claude -p exit 1: boom"
        with self.assertRaises(overnight.OvernightError):
            overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        self.assertTrue(self.store.scratch("sampletwo", "2026-10-29").is_dir())

    def test_a_draft_copied_in_by_bash_counts_another_projects_does_not(self):
        def draft(name, project, date):
            (self.vault / "00_Inbox" / name).write_text(
                '---\ntitle: "x"\ntags: [%s, research, overnight-draft]\nstatus: "DRAFT — overnight %s (SampleTool/30)"\n---\n# x\n'
                % (project, date), encoding="utf-8")
        draft("10 - Research draft — copied (2026-10-29).md", "sampletwo", "2026-10-29")
        draft("11 - Research draft — other project (2026-10-29).md", "samplethird", "2026-10-29")
        draft("12 - Research draft — last night (2026-10-28).md", "sampletwo", "2026-10-28")
        row = overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        self.assertEqual(row["drafts"], ["00_Inbox/00 - Research draft — A (2026-10-29).md",
                                         "00_Inbox/01 - Depth draft — B (2026-10-29).md",
                                         "00_Inbox/10 - Research draft — copied (2026-10-29).md"])

    def test_a_done_night_refuses_a_second_run_the_same_day(self):
        overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        with self.assertRaises(overnight.OvernightError) as cm:
            overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        self.assertIn("2026-10-29", str(cm.exception))
        self.assertEqual(len(self.runner.calls), 1)

    def test_a_failed_night_is_recorded_and_may_be_rerun(self):
        self.runner.fail = "claude -p exit 1: boom"
        with self.assertRaises(overnight.OvernightError):
            overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        row = self.store.night("sampletwo", "2026-10-29")
        self.assertEqual(row["status"], "error")
        self.assertIn("boom", row["error"])
        self.runner.fail = None
        row = overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        self.assertEqual(row["status"], "done")

    def test_a_session_that_ends_without_its_report_is_failed_keeps_its_scratch_and_may_be_rerun(self):
        # 12-05: the lead started its lanes in the background and ended its turn; claude -p exited, the lanes died.
        self.runner.no_report = True
        with self.assertRaises(overnight.OvernightError) as cm:
            overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        self.assertIn("morning report", str(cm.exception))
        row = self.store.night("sampletwo", "2026-10-29")
        self.assertEqual(row["status"], "no-report")
        self.assertIn("background", row["error"])
        self.assertTrue(self.store.scratch("sampletwo", "2026-10-29").is_dir())
        self.runner.no_report = False
        self.assertEqual(overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)["status"], "done")

    def test_dry_run_prints_and_writes_nothing(self):
        row = overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW, dry_run=True)
        self.assertEqual(row["status"], "dry-run")
        self.assertEqual(self.runner.calls, [])
        self.assertEqual(self.store.nights(), [])
        self.assertFalse(self.store.scratch("sampletwo", "2026-10-29").exists())
        self.assertIn("--add-dir", row["command"])

    def test_list_is_newest_first_across_projects(self):
        overnight.run(self.vault, "sampletwo", self.runner, self.store, NOW)
        (self.vault / RUN_PROMPT).write_text((self.vault / RUN_PROMPT).read_text() + "\n## Project: samplethird\n\nx\n")
        overnight.run(self.vault, "samplethird", self.runner, self.store, NOW.replace(day=30))
        rows = self.store.nights()
        self.assertEqual([(r["project"], r["date"]) for r in rows], [("samplethird", "2026-10-30"), ("sampletwo", "2026-10-29")])


class ContextTest(Case):
    def test_todays_commits_under_the_project_folders(self):
        self.assertEqual(overnight.commits_since(self.vault, ["01_Projects/SampleTwo"], "2000-01-01T00:00:00+09:00"), 1)
        # git's date parser treats a year >= 2100 as "now" and returns everything; 2099 is a real future
        self.assertEqual(overnight.commits_since(self.vault, ["01_Projects/SampleTwo"], "2099-01-01T00:00:00+09:00"), 0)
        self.assertEqual(overnight.commits_since(self.vault, ["01_Projects/SampleThird"], "2000-01-01T00:00:00+09:00"), 0)

    def test_kst_midnight(self):
        self.assertEqual(overnight.kst_midnight(NOW).isoformat(), "2026-10-29T00:00:00+09:00")
        self.assertEqual(overnight.kst_date(NOW), "2026-10-29")


class ScoreTest(Case):
    def test_score_reads_the_ledger_per_project(self):
        s = overnight.score(self.vault, LEDGER)
        self.assertEqual(s["sampletwo"], {"drafted": 4, "kept": 2, "discarded": 1, "pending": 1,
                                           "by_lane": {"research": {"drafted": 3, "kept": 2, "discarded": 0, "pending": 1},
                                                       "depth": {"drafted": 1, "kept": 0, "discarded": 1, "pending": 0}}})
        self.assertEqual(s["samplethird"]["kept"], 1)
        self.assertEqual(overnight.score(self.vault, LEDGER, "samplethird").keys(), {"samplethird"})

    def test_a_missing_ledger_scores_nothing(self):
        with self.assertRaises(overnight.OvernightError):
            overnight.score(self.vault, "01_Projects/SampleTool/99 - nope.md")

    # ── the cited score: fixtures ──
    def _note(self, rel, body=""):
        p = self.vault / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("---\ntitle: SAMPLE\n---\n%s\n" % body)

    def _ledger(self, *rows, above=""):
        (self.vault / LEDGER).write_text(
            "---\ntitle: Overnight Ledger\n---\n# Overnight Ledger\n\n%s\n\n"
            "| Night | Project | Draft | Lane | Verdict | Landed |\n|---|---|---|---|---|---|\n" % above
            + "".join("| %s |\n" % " | ".join(r) for r in rows))

    def _score_cli(self, now, *args):
        env = dict(os.environ, QUORUM_VAULT=str(self.vault), QUORUM_OVERNIGHT_NOW=now.isoformat(),
                   QUORUM_OVERNIGHT_STORE=str(Path(self.tmp.name) / "store"))
        return subprocess.run([sys.executable, str(HERE / "overnight.py"), "score"] + list(args), env=env,
                              capture_output=True, text=True)

    def test_cited_a_design_note_makes_it_cited_and_beyond(self):
        self._note(S2 + "/Research/16 - SAMPLE alpha.md")
        self._note(S2 + "/Design/03 - SAMPLE design.md", "built on [[16 - SAMPLE alpha]]")
        self._ledger(("2026-10-28 n1", "sampletwo", "Inbox/00 SAMPLE draft A", "research", "Keep", "Research/16"))
        c = overnight.cited(self.vault, LATER)
        self.assertEqual(c["through"], "2026-11-13")
        self.assertEqual(c["projects"], {"sampletwo": {"notes": 1, "cited": 1, "beyond": 1, "uncited": [], "missing": []}})

    def test_cited_only_by_the_briefing_the_roadmap_or_the_decisions_is_cited_not_beyond(self):
        for n, name in (("16", "alpha"), ("17", "beta"), ("18", "gamma"), ("19", "delta")):
            self._note(S2 + "/Research/%s - SAMPLE %s.md" % (n, name))
        self._note(S2 + "/28 - Briefing.md", "[[16 - SAMPLE alpha]]")        # the projects file's notes glob
        self._note(S2 + "/02 - Roadmap.md", "[[17 - SAMPLE beta]]")
        self._note(S2 + "/06 - Decisions (SAMPLE).md", "[[18 - SAMPLE gamma]]")
        # a note of that name in a subfolder is no index note: the morning step does not write it
        self._note(S2 + "/Design/02 - Roadmap of SAMPLE.md", "[[19 - SAMPLE delta]]")
        self._ledger(*[("2026-10-28 n1", "sampletwo", "Inbox/0%d SAMPLE draft" % i, "research", "Keep", "Research/%s" % n)
                       for i, n in enumerate(("16", "17", "18", "19"))])
        s = overnight.cited(self.vault, LATER)["projects"]["sampletwo"]
        self.assertEqual(s, {"notes": 4, "cited": 4, "beyond": 1, "uncited": [], "missing": []})

    def test_cited_the_overnights_own_files_and_a_note_map_do_not_count(self):
        self._note(S2 + "/Research/18 - SAMPLE gamma.md")
        self._note(S2 + "/Research/19 - SAMPLE sibling.md", "[[18 - SAMPLE gamma]]")
        self._note("Action Queue/05 - Morning report — overnight, sampletwo (SAMPLE).md", "[[18 - SAMPLE gamma]]")
        self._note("00_Inbox/00 - SAMPLE depth draft.md", "[[18 - SAMPLE gamma]]")
        self._note(S2 + "/07 - Note Map.md", "[[18 - SAMPLE gamma]]")
        with open(self.vault / RUN_PROMPT, "a") as f:
            f.write("\nnext gaps: [[18 - SAMPLE gamma]]\n")
        self._ledger(("2026-10-28 n1", "sampletwo", "Inbox/00 SAMPLE draft", "research", "Keep", "Research/18"),
                     above="landed as [[18 - SAMPLE gamma]]")
        s = overnight.cited(self.vault, LATER)["projects"]["sampletwo"]
        self.assertEqual(s, {"notes": 1, "cited": 0, "beyond": 0, "uncited": ["Research/18 - SAMPLE gamma"], "missing": []})
        r = self._score_cli(LATER)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sampletwo   cited 0/1 · beyond 0\n    uncited  Research/18 - SAMPLE gamma\n", r.stdout)

    def test_cited_a_depth_row_into_a_kept_note_scores_one_note(self):
        self._note(S2 + "/Research/16 - SAMPLE alpha.md")
        self._note(S2 + "/Design/03 - SAMPLE design.md", "[[16 - SAMPLE alpha]]")
        self._ledger(("2026-10-28 n1", "sampletwo", "Inbox/00 SAMPLE draft A", "research", "Keep", "Research/16"),
                     ("2026-10-29 n2", "sampletwo", "Inbox/00 Research/16 §4 SAMPLE", "depth", "Keep", "Research/16 §5"),
                     ("2026-10-30 n3", "sampletwo", "Inbox/01 Research/16 §5 SAMPLE", "depth", "Keep", "SampleTwo/Research/16 §6 (n3)"))
        s = overnight.cited(self.vault, LATER)["projects"]["sampletwo"]
        self.assertEqual((s["notes"], s["cited"], s["beyond"]), (1, 1, 1))

    def test_cited_leaves_out_a_night_younger_than_seven_kst_days(self):
        for n, name in (("16", "alpha"), ("17", "beta")):
            self._note(S2 + "/Research/%s - SAMPLE %s.md" % (n, name))
        self._ledger(("2026-11-13 n1", "sampletwo", "Inbox/00 SAMPLE draft A", "research", "Keep", "Research/16"),
                     ("2026-11-14 n2", "sampletwo", "Inbox/00 SAMPLE draft B", "research", "Keep", "Research/17"))
        # 2026-11-19 16:00 UTC is 11-20 01:00 KST: by the KST day the 11-13 night is 7 days old, by the UTC day 6
        edge = datetime(2026, 11, 19, 16, 0, tzinfo=timezone.utc)
        c = overnight.cited(self.vault, edge)
        self.assertEqual(c["through"], "2026-11-13")
        self.assertEqual(c["projects"]["sampletwo"]["uncited"], ["Research/16 - SAMPLE alpha"])
        r = self._score_cli(edge)
        self.assertIn("nights to 2026-11-13", r.stdout)
        self.assertIn("sampletwo   cited 0/1 · beyond 0", r.stdout)
        self.assertNotIn("SAMPLE beta", r.stdout)
        # six days on from the second night nothing is a week old: the cited block is not printed at all
        r = self._score_cli(datetime(2026, 11, 19, 3, 0, tzinfo=timezone.utc))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sampletwo   kept 2/2 (discarded 0, pending 0) · research 2/2", r.stdout)
        self.assertNotIn("cited", r.stdout)

    def test_cited_reads_the_landed_cell(self):
        for cell, want in (
                ("Research/31, /30, /28 §5", ["31", "30", "28"]),
                ("Research/42 §5 (n7)", ["42"]),
                ("Research/104; Design/05 S5 + Pitch/09 §3 marked edits", ["104"]),
                ("SampleTwo/Research/02 §5", ["02"]),
                ("Research/12 §5, /13 §4", ["12", "13"]),
                ("Research/46; ST/72 reworded", ["46"]),
                ("Research/26; Sample Mode/00 §2, §6 corrected (finding 3)", ["26"]),
                ("Research/41 §5 (n6); Pitch/04:17 reworded", ["41"]),
                ("Research/16, /16 §5", ["16"]),
                ("Research/16; Design/05, /06 §2", ["16"]),          # the bare /06 continues Design's list
                ("Design/05, /06; 3/4 of Pitch/09", []),
                ("—", []), ("", [])):
            self.assertEqual(overnight.landed_notes(cell), want, cell)

    def test_cited_a_landed_number_with_no_file_is_missing_and_named(self):
        self._note(S2 + "/Research/16 - SAMPLE alpha.md")
        self._note(S2 + "/Design/03 - SAMPLE design.md", "[[16 - SAMPLE alpha]]")
        self._ledger(("2026-10-28 n1", "sampletwo", "Inbox/00 SAMPLE draft A", "research", "Keep", "Research/16"),
                     ("2026-10-28 n1", "sampletwo", "Inbox/01 SAMPLE draft B", "research", "Keep", "Research/02"),
                     ("2026-10-29 n2", "sampletwo", "Inbox/00 Research/02 §4 SAMPLE", "depth", "Keep", "SampleTwo/Research/02 §5"),
                     ("2026-10-28 n1", "sampleold", "Inbox/02 SAMPLE draft C", "research", "Keep", "Research/00"))
        c = overnight.cited(self.vault, LATER)["projects"]
        self.assertEqual(c["sampletwo"], {"notes": 2, "cited": 1, "beyond": 1, "uncited": [], "missing": ["Research/02"]})
        self.assertIsNone(c["sampleold"])                                  # a ledger project the projects file no longer has
        r = self._score_cli(LATER)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("sampletwo   cited 1/2 · beyond 1\n    missing  Research/02\n", r.stdout)
        self.assertIn("sampleold   not in the projects file", r.stdout)
        r = self._score_cli(LATER, "sampletwo")
        self.assertNotIn("sampleold", r.stdout)

    def test_cited_scores_keep_rows_only(self):
        for n, name in (("16", "alpha"), ("40", "dropped"), ("41", "waiting")):
            self._note(S2 + "/Research/%s - SAMPLE %s.md" % (n, name))
        self._ledger(("2026-10-28 n1", "sampletwo", "Inbox/00 SAMPLE draft A", "research", "Keep", "Research/16"),
                     ("2026-10-28 n1", "sampletwo", "Inbox/01 SAMPLE draft B", "research", "Discard", "Research/40"),
                     ("2026-10-28 n1", "sampletwo", "Inbox/02 SAMPLE draft C", "research", "", "Research/41"))
        s = overnight.cited(self.vault, LATER)["projects"]["sampletwo"]
        self.assertEqual(s, {"notes": 1, "cited": 0, "beyond": 0, "uncited": ["Research/16 - SAMPLE alpha"], "missing": []})

    def test_cited_prints_under_the_kept_lines_which_stay_as_they_were(self):
        self._note(S2 + "/Research/16 - SAMPLE alpha.md")
        self._note(S2 + "/Design/03 - SAMPLE design.md", "[[16 - SAMPLE alpha]]")       # the setUp ledger: Research/16, /17, /00
        r = self._score_cli(LATER)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [
            "samplethird kept 1/1 (discarded 0, pending 0) · research 1/1",
            "sampletwo   kept 2/4 (discarded 1, pending 1) · depth 0/1 · research 2/3",
            "cited · kept notes of nights to 2026-11-13 · beyond = past the briefing, roadmap and decisions",
            "samplethird cited 0/1 · beyond 0",
            "    missing  Research/00",
            "sampletwo   cited 1/2 · beyond 1",
            "    missing  Research/17"])


class CliTest(Case):
    def setUp(self):
        super().setUp()
        self.env = dict(os.environ, QUORUM_VAULT=str(self.vault), QUORUM_OVERNIGHT_STORE=str(Path(self.tmp.name) / "store"),
                        QUORUM_OVERNIGHT_NOW=NOW.isoformat(), QUORUM_OVERNIGHT_FAKE="1")

    def cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / "overnight.py")] + list(args), env=self.env,
                              capture_output=True, text=True)

    def test_help_and_no_project(self):
        self.assertEqual(self.cli("--help").returncode, 0)
        r = self.cli()
        self.assertEqual(r.returncode, 2)
        self.assertIn("quorum overnight <project>", r.stderr)

    def test_a_fake_night_through_the_cli_with_events(self):
        r = self.cli("sampletwo", "--events")
        self.assertEqual(r.returncode, 0, r.stderr)
        evs = [json.loads(l) for l in r.stdout.splitlines() if l.strip()]
        self.assertEqual(evs[0]["event"], "started")
        self.assertEqual(evs[0]["project"], "sampletwo")
        self.assertEqual(evs[-1]["event"], "done")
        self.assertEqual(evs[-1]["drafts"], 2)
        r = self.cli("list")
        self.assertIn("sampletwo", r.stdout)
        self.assertIn("2026-10-29", r.stdout)
        r = self.cli("score")
        self.assertIn("sampletwo", r.stdout)
        self.assertIn("2/4", r.stdout)

    def test_no_appendix_is_an_error_naming_the_heading(self):
        r = self.cli("samplethird")
        self.assertEqual(r.returncode, 1)
        self.assertIn("## Project: samplethird", r.stderr)


if __name__ == "__main__":
    unittest.main()
