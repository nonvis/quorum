#!/usr/bin/env python3
"""Tests for radio_store.py — where the per-host store is."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import radio_store  # noqa: E402


class RootCase(unittest.TestCase):
    def test_the_default_root_is_the_checkouts_dot_quorum(self):
        self.assertEqual(radio_store.default_root({}), radio_store.REPO / ".quorum" / "radio")
        self.assertEqual(radio_store.default_root({"QUORUM_RADIO_STORE": "/x/y"}), Path("/x/y"))


if __name__ == "__main__":
    unittest.main()
