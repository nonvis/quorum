#!/usr/bin/env python3
"""Tests for scripts/radio_common.py — what Story, Trend and Radio Studio's server share — and the walls around
them: the core never imports them, no `claude -p` is reachable from them, the README points at no vault note.
"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import radio_common  # noqa: E402


class ProjectsCase(unittest.TestCase):
    def test_the_projects_file_is_read_from_the_vault(self):
        """QR-8, QR-24: the file is in the vault's 06_Metadata, each project active unless it says not."""
        def spec(name, repos, **kw):
            return dict({"name": name, "notes": ["01_Projects/%s/13 - *.md" % name], "folders": ["01_Projects/%s" % name],
                         "repos": repos, "concept": []}, **kw)
        with tempfile.TemporaryDirectory() as td:
            v = Path(td)
            (v / "06_Metadata").mkdir()
            (v / "06_Metadata" / "quorum-projects.json").write_text(json.dumps({"v": 1, "projects": {
                "sampleapp": spec("SampleApp", ["sampleapp", "sampleapp-screen"]),
                "samplepartner": spec("SamplePartner", [], active=False)}}))
            pr = radio_common.load_projects(v)
            self.assertEqual(sorted(pr), ["sampleapp", "samplepartner"])
            self.assertEqual(pr["sampleapp"]["repos"], ["sampleapp", "sampleapp-screen"])
            self.assertTrue(pr["sampleapp"]["active"])
            self.assertFalse(pr["samplepartner"]["active"])

    def test_the_repo_no_longer_tracks_a_projects_file(self):
        """QR-24: vault paths stay out of the public repo."""
        self.assertFalse((REPO / "radio" / "projects.json").exists())


class WallCase(unittest.TestCase):
    def test_the_stdlib_core_never_imports_radio(self):
        for f in ("quorum_cli.py", "vault_index.py", "repo_index.py", "spend_readout.py", "lint.py"):
            src = (HERE / f).read_text()
            self.assertNotRegex(src, r"(?m)^\s*(import radio|from radio|import story|import model_api)", f)

    def test_no_claude_p_is_reachable_from_radio(self):
        """§6.1: Radio Studio calls the API on its own key; `claude -p` stays with overnight only."""
        for f in ("radio_common.py", "radio_web.py", "radio_store.py", "radio_projects.py", "story.py", "model_api.py"):
            code = "\n".join(l.split("#", 1)[0] for l in (HERE / f).read_text().splitlines())
            code = re.sub(r'"""[\s\S]*?"""', "", code)
            self.assertNotRegex(code, r'claude\s-p|["]claude["]|QUORUM_CLAUDE', f)
        for gone in ("radio_room.py", "radio.py"):                   # the panel's room (#137), the recap (#143)
            self.assertFalse((HERE / gone).exists(), gone)

    def test_the_readme_has_no_vault_ref(self):
        import lint
        body = (REPO / "README.md").read_text()
        nofence = lint.FENCE.sub("", body)
        prose = lint.WIKI.sub(lambda m: m.group(0), lint.INLINE.sub("", nofence))
        self.assertIsNone(lint.VAULT_PROSE.search(prose))
        self.assertIsNone(lint.VAULT_CITE.search(nofence))


if __name__ == "__main__":
    unittest.main()
