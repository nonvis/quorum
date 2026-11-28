#!/usr/bin/env python3
"""Tests for radio_projects.py — Radio's projects file in the vault (QR-24, QR-25)."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import radio_projects as rp  # noqa: E402


def git(cwd, *args):
    p = subprocess.run(["git", "-C", str(cwd)] + list(args), capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr)
    return p.stdout


BASE = {"v": 1, "note": "n", "projects": {
    "sampletaken": {"name": "SampleTaken", "notes": ["01_Projects/SampleTaken/13 - *.md"], "folders": ["01_Projects/SampleTaken"],
                "repos": ["sampletaken"], "concept": ["01_Projects/SampleTaken/00 - *.md"]},
    "sampleoff": {"name": "SampleOff", "notes": ["01_Projects/SampleOff/21 - *.md"], "folders": ["01_Projects/SampleOff"],
                "repos": [], "concept": [], "active": False}}}


class ProjectsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.vault = root / "vault"
        self.nonvis = root / "nonvis"
        for p in ("06_Metadata", "01_Projects/SampleTaken", "01_Projects/SampleOff", "01_Projects/SampleNew"):
            (self.vault / p).mkdir(parents=True)
        (self.vault / "01_Projects/SampleTaken/13 - Briefing.md").write_text("# b")
        (self.vault / "01_Projects/SampleTaken/00 - Concept.md").write_text("# c")
        (self.vault / "01_Projects/SampleNew/05 - Briefing.md").write_text("# b")
        (self.vault / "01_Projects/SampleNew/00 - SampleNew Overview.md").write_text("# c")
        (self.vault / rp.ALLOWLIST).write_text("# allowlist\nsampletaken\n")
        (self.vault / rp.PROJECTS_REL).write_text(json.dumps(BASE, indent=2))
        git(self.vault, "init", "-q", "-b", "main")
        git(self.vault, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
        git(self.vault, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        self.repo("samplenew", "https://github.com/nonvis/samplenew.git")
        self.repo("samplethird", "git@github.com:sample-thirdparty/samplethird.git")
        self.roots = [self.nonvis]

    def tearDown(self):
        self.tmp.cleanup()

    def repo(self, name, url):
        r = self.nonvis / name
        r.mkdir(parents=True)
        git(r, "init", "-q")
        git(r, "remote", "add", "origin", url)

    def samplenew(self, **kw):
        s = {"id": "samplenew", "name": "SampleNew", "notes": ["01_Projects/SampleNew/05 - *.md"], "folders": ["01_Projects/SampleNew"],
             "repos": ["samplenew"], "concept": ["01_Projects/SampleNew/00 - *.md"]}
        s.update(kw)
        return s

    def test_load_marks_active_by_default(self):
        pr = rp.load(self.vault)
        self.assertTrue(pr["sampletaken"]["active"])
        self.assertFalse(pr["sampleoff"]["active"])
        self.assertEqual(sorted(rp.load(self.vault, active_only=True)), ["sampletaken"])

    def test_a_missing_file_says_where_it_belongs(self):
        (self.vault / rp.PROJECTS_REL).unlink()
        with self.assertRaises(rp.ProjectsError) as e:
            rp.load(self.vault)
        self.assertIn("06_Metadata/quorum-projects.json", str(e.exception))

    def test_check_resolves_every_path(self):
        c = rp.check(self.samplenew(), self.vault, self.roots)
        self.assertEqual(c["notes"][0]["matches"], ["01_Projects/SampleNew/05 - Briefing.md"])
        self.assertTrue(c["folders"][0]["exists"])
        self.assertTrue(c["repos"][0]["own"])
        self.assertEqual(c["errors"], [])

    def test_check_refuses_a_repo_that_is_not_his_own(self):
        """#99: own github.com/nonvis repos only, checked from the remote URL."""
        c = rp.check(self.samplenew(repos=["samplethird"]), self.vault, self.roots)
        self.assertFalse(c["repos"][0]["own"])
        self.assertTrue(any("samplethird" in e and "#99" in e for e in c["errors"]))

    def test_check_flags_a_missing_repo_folder_or_note(self):
        c = rp.check(self.samplenew(repos=["nope"], folders=["01_Projects/Nope"], notes=["01_Projects/SampleNew/99 - *.md"]),
                     self.vault, self.roots)
        self.assertEqual(len(c["errors"]), 3)

    def test_check_refuses_a_bad_id_and_a_duplicate(self):
        self.assertTrue(rp.check(self.samplenew(id="SampleNew X"), self.vault, self.roots)["errors"])
        self.assertTrue(rp.check(self.samplenew(id="sampletaken"), self.vault, self.roots, existing=rp.load(self.vault))["errors"])

    def test_check_refuses_a_path_outside_the_vault(self):
        c = rp.check(self.samplenew(folders=["../etc"]), self.vault, self.roots)
        self.assertTrue(c["errors"])

    def test_add_writes_the_file_extends_the_allowlist_and_commits_both(self):
        r = rp.add(self.vault, self.samplenew(), self.roots)
        self.assertTrue(r["committed"])
        pr = rp.load(self.vault)
        self.assertTrue(pr["samplenew"]["active"])
        self.assertEqual(pr["samplenew"]["repos"], ["samplenew"])
        self.assertIn("samplenew", (self.vault / rp.ALLOWLIST).read_text().split())
        self.assertEqual(git(self.vault, "status", "--porcelain").strip(), "")
        self.assertIn("samplenew", git(self.vault, "log", "-1", "--format=%s"))
        self.assertFalse(r["pushed"])                     # no remote in the fixture: reported, not raised
        self.assertTrue(r["push_error"])

    def test_add_with_errors_writes_nothing(self):
        with self.assertRaises(rp.ProjectsError):
            rp.add(self.vault, self.samplenew(repos=["samplethird"]), self.roots)
        self.assertNotIn("samplenew", rp.load(self.vault))

    def test_add_commits_only_its_own_files(self):
        (self.vault / "01_Projects/SampleTaken/13 - Briefing.md").write_text("# edited, not ours")
        rp.add(self.vault, self.samplenew(), self.roots)
        self.assertIn("13 - Briefing.md", git(self.vault, "status", "--porcelain"))

    def test_deactivate_and_reactivate(self):
        rp.set_active(self.vault, "sampletaken", False)
        self.assertFalse(rp.load(self.vault)["sampletaken"]["active"])
        self.assertIn("deactivate sampletaken", git(self.vault, "log", "-1", "--format=%s"))
        rp.set_active(self.vault, "sampletaken", True)
        self.assertTrue(rp.load(self.vault)["sampletaken"]["active"])
        with self.assertRaises(KeyError):
            rp.set_active(self.vault, "nope", True)

    def test_update_edits_paths_after_a_check(self):
        rp.update(self.vault, "sampletaken", {"concept": []}, self.roots)
        self.assertEqual(rp.load(self.vault)["sampletaken"]["concept"], [])
        with self.assertRaises(rp.ProjectsError):
            rp.update(self.vault, "sampletaken", {"repos": ["samplethird"]}, self.roots)


class DeriveCase(unittest.TestCase):
    """The streamlined add: the repo is the one input, the rest follows the vault's conventions."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.vault, self.nonvis = root / "vault", root / "nonvis"
        notes = {
            "01_Projects/SampleNew/00 - SampleNew Overview.md": "# SampleNew\n",
            "01_Projects/SampleNew/05 - Briefing — Where SampleNew Is (rolling).md": "The `samplenew` repo at ~/nonvis/samplenew.\n",
            "01_Projects/SampleNew/07 - SAMPLE Design (Design, 2026-10-01).md": "samplenew main abc.\n",
            "01_Projects/SampleStatus/00 - Overview.md": "# SampleStatus\n",
            "01_Projects/SampleStatus/01 - Current State.md": "old state, samplestatus-repo\n",
            "01_Projects/SampleStatus/Plans/00 - Index & Status.md": "samplestatus-repo main `5a3b1e0`\n",
            "01_Projects/SampleStatus/Plans/57 - SAMPLE Log.md": "~/nonvis/samplestatus-repo: tests green\n",
            "01_Projects/SampleOther/00 - Concept.md": "# P\n",
            "01_Projects/SampleOther/28 - Briefing — Where SampleOther Is (rolling).md": "sampleother; also samplestatus-repo once\n",
            "01_Projects/SampleTaken/13 - Briefing — Where SampleTaken Is (rolling).md": "sampletaken\n",
            "01_Projects/SampleTaken/00 - Concept.md": "# S\n",
            "01_Projects/Partners/SampleCo/SampleProj/21 - Briefing — Where SampleProj Is (rolling).md": "# B\n",
            "01_Projects/Partners/SampleCo/SampleProj/00 - Overview.md": "# B\n",
            "03_Resources/SampleNew notes.md": "samplenew samplenew samplenew samplenew samplenew\n",
        }
        for rel, text in notes.items():
            (self.vault / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.vault / rel).write_text(text)
        (self.vault / "06_Metadata").mkdir()
        (self.vault / rp.ALLOWLIST).write_text("sampletaken\n")
        (self.vault / rp.PROJECTS_REL).write_text(json.dumps({"v": 1, "projects": {
            "sampletaken": {"name": "SampleTaken", "notes": ["01_Projects/SampleTaken/13 - *.md"], "folders": ["01_Projects/SampleTaken"],
                        "repos": ["sampletaken"], "concept": ["01_Projects/SampleTaken/00 - *.md"]}}}))
        git(self.vault, "init", "-q", "-b", "main")
        git(self.vault, "-c", "user.name=t", "-c", "user.email=t@t", "add", "-A")
        git(self.vault, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        for name, url in (("samplenew", "https://github.com/nonvis/samplenew.git"), ("samplestatus-repo", "git@github.com:nonvis/samplestatus-repo.git"),
                          ("samplethird", "git@github.com:sample-thirdparty/samplethird.git"), ("sampletaken", "https://github.com/nonvis/sampletaken")):
            (self.nonvis / name).mkdir(parents=True)
            git(self.nonvis / name, "init", "-q")
            git(self.nonvis / name, "remote", "add", "origin", url)
        self.roots = [self.nonvis]

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_repo_derives_the_whole_project(self):
        d = rp.derive(self.vault, self.roots, repo="samplenew")
        s = d["spec"]
        self.assertEqual((s["id"], s["name"]), ("samplenew", "SampleNew"))
        self.assertEqual(s["folders"], ["01_Projects/SampleNew"])          # 03_Resources mentions don't count
        self.assertEqual(s["notes"], ["01_Projects/SampleNew/05 - *.md"])
        self.assertEqual(s["concept"], ["01_Projects/SampleNew/00 - *.md"])
        self.assertEqual(s["repos"], ["samplenew"])
        self.assertEqual(d["warnings"], [])
        self.assertEqual(rp.check(s, self.vault, self.roots, existing=rp.load(self.vault))["errors"], [])

    def test_a_folder_without_a_rolling_briefing_takes_its_status_note_and_warns(self):
        d = rp.derive(self.vault, self.roots, repo="samplestatus-repo")
        s = d["spec"]
        self.assertEqual(s["folders"], ["01_Projects/SampleStatus"])          # 2 notes beat SampleOther's 1
        self.assertEqual(s["notes"], ["01_Projects/SampleStatus/Plans/00 - *.md"])
        self.assertEqual(s["concept"], ["01_Projects/SampleStatus/00 - *.md"])
        self.assertTrue(any("no rolling briefing" in w for w in d["warnings"]))

    def test_a_vault_only_project_derives_from_its_folder(self):
        d = rp.derive(self.vault, self.roots, folder="01_Projects/Partners/SampleCo/SampleProj")
        s = d["spec"]
        self.assertEqual((s["id"], s["repos"]), ("sampleproj", []))
        self.assertEqual(s["notes"], ["01_Projects/Partners/SampleCo/SampleProj/21 - *.md"])

    def test_a_repo_with_no_mentions_says_so(self):
        (self.nonvis / "samplelonely").mkdir()
        git(self.nonvis / "samplelonely", "init", "-q")
        git(self.nonvis / "samplelonely", "remote", "add", "origin", "https://github.com/nonvis/samplelonely")
        d = rp.derive(self.vault, self.roots, repo="samplelonely")
        self.assertEqual(d["spec"]["folders"], [])
        self.assertTrue(any("no project folder" in w for w in d["warnings"]))

    def test_candidates_are_own_repos_not_in_a_project(self):
        git(self.vault, "remote", "add", "origin", "https://github.com/nonvis/sample-vault.git")
        (self.nonvis / "sample-vault").symlink_to(self.vault)    # the vault is never a project's repo
        c = {x["repo"]: x for x in rp.candidates(self.vault, self.roots)}
        self.assertEqual(sorted(c), ["samplenew", "samplestatus-repo"])           # not samplethird (#99), not sampletaken (taken)
        self.assertEqual(c["samplenew"]["folder"], "01_Projects/SampleNew")

    def test_folders_are_project_folders_not_taken(self):
        f = rp.free_folders(self.vault)
        self.assertIn("01_Projects/SampleNew", f)
        self.assertIn("01_Projects/Partners/SampleCo", f)          # a partner is a project folder; its subfolders are not
        self.assertNotIn("01_Projects/Partners/SampleCo/SampleProj", f)
        self.assertNotIn("01_Projects/Partners", f)
        self.assertNotIn("01_Projects/SampleTaken", f)
        self.assertNotIn("01_Projects/SampleStatus/Plans", f)

    # ── the rules ──────────────────────────────────────────────────────────

    def test_a_repo_in_another_project_is_refused(self):
        s = dict(rp.derive(self.vault, self.roots, repo="samplenew")["spec"], repos=["samplenew", "sampletaken"])
        e = rp.check(s, self.vault, self.roots, existing=rp.load(self.vault))["errors"]
        self.assertTrue(any("sampletaken" in x and "already in SampleTaken" in x for x in e), e)

    def test_a_folder_in_another_project_is_refused(self):
        s = dict(rp.derive(self.vault, self.roots, repo="samplenew")["spec"], folders=["01_Projects/SampleNew", "01_Projects/SampleTaken"])
        e = rp.check(s, self.vault, self.roots, existing=rp.load(self.vault))["errors"]
        self.assertTrue(any("already in SampleTaken" in x for x in e), e)

    def test_a_folder_outside_01_projects_is_refused(self):
        s = dict(rp.derive(self.vault, self.roots, repo="samplenew")["spec"], folders=["03_Resources"])
        self.assertTrue(any("01_Projects" in x for x in rp.check(s, self.vault, self.roots)["errors"]))

    def test_a_note_outside_the_projects_folders_is_refused(self):
        s = dict(rp.derive(self.vault, self.roots, repo="samplenew")["spec"], concept=["01_Projects/SampleTaken/00 - *.md"])
        self.assertTrue(any("outside its folders" in x for x in rp.check(s, self.vault, self.roots)["errors"]))

    def test_editing_a_project_does_not_collide_with_itself(self):
        rp.update(self.vault, "sampletaken", {"concept": []}, self.roots)
        self.assertEqual(rp.load(self.vault)["sampletaken"]["concept"], [])

    def test_editing_one_project_into_anothers_repo_is_refused(self):
        rp.add(self.vault, rp.derive(self.vault, self.roots, repo="samplenew")["spec"], self.roots)
        with self.assertRaises(rp.ProjectsError):
            rp.update(self.vault, "samplenew", {"repos": ["samplenew", "sampletaken"]}, self.roots)


if __name__ == "__main__":
    unittest.main()
