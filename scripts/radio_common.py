#!/usr/bin/env python3
"""What Radio Studio's modules share (story.py, trend.py, radio_web.py): KST and the day's window, the clock,
the vault and repo roots from the environment, the vault's projects, a note's summary, the option parser.
Python stdlib only; the core never imports it.
"""
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import radio_projects  # noqa: E402
import radio_store  # noqa: E402

KST = radio_store.KST


def parse_when(s):
    s = s.strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def load_projects(vault):
    """QR-24: the projects file is in the vault (06_Metadata/quorum-projects.json), each with `active`."""
    return radio_projects.load(vault)


def today_kst(now):
    """QR-7: the default window opens at today's midnight in KST."""
    local = now.astimezone(KST)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def _frontmatter_summary(text):
    if not text.startswith("---"):
        return ""
    end = text.find("\n---", 3)
    m = re.search(r'(?m)^summary:\s*"?(.*?)"?\s*$', text[:end if end > 0 else 0])
    return m.group(1).strip() if m else ""


def _now():
    v = os.environ.get("QUORUM_RADIO_NOW")
    return parse_when(v) if v else datetime.now(timezone.utc).replace(microsecond=0)


def _vault():
    return Path(os.environ.get("QUORUM_VAULT") or os.path.expanduser("~/nonvis/second-brain")).resolve()


def _roots():
    home = Path(os.path.expanduser("~"))
    return [home / "nonvis", home / "projects"]


def _opts(args, valued, bools):
    o, i = {}, 0
    while i < len(args):
        a = args[i]
        if a in valued and i + 1 < len(args):
            o[a] = args[i + 1]
            i += 2
        elif a in bools:
            o[a] = True
            i += 1
        else:
            raise ValueError(a)
    return o
