#!/usr/bin/env python3
"""Tests for scripts/doctor.sh — the read-only setup check, run on a made-up host: its own HOME, vault and config
dir, and a PATH holding only what the script itself calls (no node, npm, ffmpeg or claude).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
TOOLS = ("bash", "dirname", "readlink", "uname", "stat", "cat", "cut", "shasum")


class DoctorCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home, self.bin, self.vault = root / "home", root / "bin", root / "vault"
        skills = self.home / ".claude" / "skills"
        for d in (skills, self.bin, self.vault / "06_Metadata"):
            d.mkdir(parents=True)
        for t in TOOLS:
            if shutil.which(t):
                (self.bin / t).symlink_to(shutil.which(t))
        py = self.bin / "python3"
        py.write_text('#!/bin/sh\nexec "%s" "$@"\n' % sys.executable)
        py.chmod(0o755)
        (self.bin / "quorum").symlink_to(HERE / "quorum_cli.py")
        for s in ("sui-dev-skills", "move-code-quality", "cpp-code-quality"):
            (skills / s).symlink_to(REPO / "templates" / "skills" / s)
        (self.vault / "06_Metadata" / "quorum-projects.json").write_text(json.dumps({"v": 1, "projects": {
            "sampleapp": {"name": "SampleApp", "notes": ["01_Projects/SampleApp/13 - *.md"], "folders": ["01_Projects/SampleApp"],
                          "repos": [], "concept": []}}}))
        self.env = {"HOME": str(self.home), "PATH": str(self.bin), "QUORUM_VAULT": str(self.vault),
                    "QUORUM_CONFIG_DIR": str(root / "config"), "PYTHONDONTWRITEBYTECODE": "1"}

    def tearDown(self):
        self.tmp.cleanup()

    def doctor(self):
        return subprocess.run([str(self.bin / "bash"), str(HERE / "doctor.sh")], env=self.env, capture_output=True, text=True,
                              timeout=60)

    def test_no_voice_line_and_still_0_failed_on_a_host_with_no_voice_tools(self):
        """#143: the recap's cast, sidecar, ffmpeg and Kokoro checks went with it."""
        for absent in ("node", "ffmpeg"):
            self.assertIsNone(shutil.which(absent, path=str(self.bin)))
        p = self.doctor()
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (0, "0 failed"), p.stdout + p.stderr)
        self.assertNotIn("FAIL", p.stdout)
        for gone in ("cast", "sidecar", "ffmpeg", "kokoro", "voice", "recap"):
            with self.subTest(gone=gone):
                self.assertNotIn(gone, p.stdout.lower())
        for kept in ("python3", "sqlite3 FTS5", "quorum on PATH", "no anthropic key", "radio projects file", "radio-web"):
            with self.subTest(kept=kept):
                self.assertIn(kept, p.stdout)

    def test_a_refused_or_missing_key_is_a_warning_with_what_to_do(self):
        """Read from agent.json, with no request sent: the key on file read "ok" for eleven days while the API refused it."""
        cfg = Path(self.env["QUORUM_CONFIG_DIR"])
        self.assertIn("  warn  no anthropic key at %s/anthropic.key: paste one on Agent (Radio Studio)" % cfg, self.doctor().stdout)
        cfg.mkdir(mode=0o700)
        key = "sk-ant-SAMPLE-abcd"
        (cfg / "anthropic.key").write_text(key + "\n")
        (cfg / "anthropic.key").chmod(0o600)
        p = self.doctor()
        self.assertIn("  ok    anthropic key on file", p.stdout)
        self.assertNotIn("refused", p.stdout)
        (cfg / "agent.json").write_text(json.dumps({"stopped": {"why": "key", "at": "2026-10-17T13:30:00Z", "month": "2026-10", "tail": "…abcd"}}))
        p = self.doctor()
        self.assertIn("  warn  Anthropic refused the key on file, since 2026-10-17 22:30 KST: nothing new can be told; paste a new one on Agent", p.stdout)
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (0, "0 failed"), p.stdout + p.stderr)
        self.assertNotIn(key, p.stdout + p.stderr)

    def test_a_missing_projects_file_still_fails(self):
        (self.vault / "06_Metadata" / "quorum-projects.json").unlink()
        p = self.doctor()
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (1, "FAILED"), p.stdout + p.stderr)
        self.assertIn("radio projects file missing", p.stdout)


if __name__ == "__main__":
    unittest.main()
