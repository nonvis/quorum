#!/usr/bin/env python3
"""Radio Studio's per-host store: where it is, and how long a day's stories stay.

The root is ~/nonvis/quorum/.quorum/radio (QUORUM_RADIO_STORE overrides). The stories
are in <root>/stories/<YYYY-MM-DD>/, one per session per KST day (scripts/story.py),
kept 14 days by that day (STORY_KEEP_DAYS, #140: the Trend reads a week of them), with
each project's day in words in day/<project>.json there; a
project's terms are <root>/terms/<project>.json (scripts/terms.py) and its last told
trend <root>/trends/<project>.json (scripts/trend.py). Python stdlib only.
"""
import os
import re
from datetime import timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
STORY_KEEP_DAYS = 14        # a day's stories, by the day in their path (#140)
PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def default_root(env=None):
    env = os.environ if env is None else env
    v = env.get("QUORUM_RADIO_STORE")
    return Path(v) if v else REPO / ".quorum" / "radio"


def keep_aside(p):
    """A file of the store that cannot be read (cut short, not JSON), moved beside itself (<name>.unreadable, then -2,
    -3) before another takes its place: what was in it is lost only when someone decides so."""
    n, q = 1, p.with_name(p.name + ".unreadable")
    while q.exists():
        n += 1
        q = p.with_name("%s.unreadable-%d" % (p.name, n))
    os.replace(p, q)
