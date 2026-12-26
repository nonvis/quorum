#!/usr/bin/env python3
"""Radio Studio's one door to a model (#131): the Anthropic Messages API on Quorum's own key.
Python stdlib only (#98): urllib, no SDK, no install.

  ~/.config/quorum/ (0700; QUORUM_CONFIG_DIR overrides, for tests)
    anthropic.key          the key (0600), never Sidebar's; shown only as its last 4
    agent.json             {"model": ...}, the model list of the last key check, and what stopped the last
                           call while it still stands (stopped(): a key refused, the month's cap)
    anthropic-spend.json   per KST month: {"usd", "calls"} (0600)

The cap is a hard stop at the transport: before a request leaves, this month's
spend plus the request's worst case (the UTF-8 bytes of system + user + schema
counted as input tokens, plus max_tokens as output, at the model's list rate)
must fit MONTHLY_CAP_USD, else CapReached and nothing is sent. A ledger that cannot
be read whole is no $0: nothing is sent on it and it is never written over. After a
reply, its real cost (from `usage`) goes to the ledger. Rates come from
spend_readout's table: one rate table in the repo.

QUORUM_MODEL_FAKE=1 (or an injected transport) answers without a network:
deterministic canned replies, schema-shaped JSON when a schema is given (or the
caller's own `fake_reply`), $0, no key read, no ledger written. The key never
appears in a reply, an error or a log.
"""
import fcntl
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import spend_readout

API = "https://api.anthropic.com"
VERSION = "2026-10-21"
DEFAULT_MODEL = "claude-sonnet-5-6"
MONTHLY_CAP_USD = 40.0       # #141 (12-18: $20 → $40; #138 had $5 → $20); no knob
FALLBACK_BETA = "server-side-fallback-2026-07-01"
FALLBACK_MODELS = ("claude-sonnet-5-6", "claude-sonnet-5-5", "claude-opus-5-6", "claude-opus-5-5")   # and every Fable model; never Haiku
RETRY_STATUS = (429, 500, 502, 503, 529)
RETRIES = 2
TIMEOUT = 240
KEY_FILE, AGENT_FILE, SPEND_FILE = "anthropic.key", "agent.json", "anthropic-spend.json"
KEY_PREFIX = "sk-ant-"
KEY_RE = re.compile(r"^sk-ant-[A-Za-z0-9_\-]{8,400}$")
MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]{2,80}(\[1m\])?$")
KST = timezone(timedelta(hours=9))


class ModelError(Exception):
    """A call that did not give a usable reply: HTTP, refusal, max_tokens, no key. `answered` is False when the request got no answer
    (no network, a time-out, a connection that broke off, 429, 529, 5xx): it is in no ledger and passes by itself, so a caller that
    counts its tries does not count it."""

    def __init__(self, message="", answered=True):
        super().__init__(message)
        self.answered = answered


class CallsStopped(ModelError):
    """No other call would do better until the owner acts: no key, a refused key, the cap. A refresh stops at it."""


class CapReached(CallsStopped):
    """The month's cap would be passed, or what was spent of it cannot be read: refused before the request left."""


# ── files ───────────────────────────────────────────────────────────────────

def config_dir():
    v = os.environ.get("QUORUM_CONFIG_DIR")
    return Path(v) if v else Path(os.path.expanduser("~/.config/quorum"))


def _ensure_dir():
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(d, 0o700)
    return d


def _write_private(path, text):
    """Atomically, created 0600: the temp file is opened with its mode (a rename does not fix a mode)."""
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    try:
        tmp.unlink()
    except FileNotFoundError:
        pass
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())              # on the disk before the rename: a power cut must not leave an empty file
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


def _read_json(name):
    p = config_dir() / name
    try:
        o = json.loads(p.read_text())
        return o if isinstance(o, dict) else {}
    except (OSError, ValueError):
        return {}


def _raw_key():
    p = config_dir() / KEY_FILE
    try:
        return p.read_text().strip() or None
    except OSError:
        return None


def _key():
    """The key on file, or None when there is none or the file holds something else."""
    k = _raw_key()
    return k if k and KEY_RE.match(k) else None


def _tail(k):
    return "…" + k[-4:] if k else None


def _scrub(text, key=None):
    """No key in any message: the stored one, the one in hand, or anything shaped like one."""
    t = str(text)
    for k in {key, _key()} - {None}:
        t = t.replace(k, _tail(k))
    return re.sub(r"sk-ant-[A-Za-z0-9_\-]{4,}", "sk-ant-…", t)


# ── the key ─────────────────────────────────────────────────────────────────

def key_status():
    """{"present", "tail": "…abcd" | None, "mode_ok": the file 0600 or stricter in a 0700 folder (None
    when no key), "path"}. The key itself never leaves this module."""
    p = config_dir() / KEY_FILE
    k = _key()
    mode_ok = None
    if k:
        try:
            mode_ok = (os.stat(p).st_mode & 0o077) == 0 and (os.stat(p.parent).st_mode & 0o077) == 0
        except OSError:
            mode_ok = False
    problem = None
    if not k and _raw_key():
        problem = "The key file does not hold an Anthropic key (one starts %s). Paste the key below to replace it." % KEY_PREFIX
    return {"present": bool(k), "tail": _tail(k), "mode_ok": mode_ok, "path": str(p), "problem": problem}


def save_key(key):
    k = str(key or "").strip()
    if not KEY_RE.match(k):
        raise ValueError("that is not an Anthropic API key (it starts with sk-ant-, no spaces)")
    d = _ensure_dir()
    _write_private(d / KEY_FILE, k + "\n")
    _unstop("key")
    return key_status()


def remove_key():
    try:
        (config_dir() / KEY_FILE).unlink()
    except FileNotFoundError:
        pass
    return key_status()


# ── what stops every call ───────────────────────────────────────────────────

def _next_month(now=None):
    """The first day of the next month, KST: when the cap starts over."""
    d = (now or datetime.now(timezone.utc)).astimezone(KST).date().replace(day=1)
    return (d + timedelta(days=32)).replace(day=1)


def _day(d):
    return "%d %s" % (d.day, d.strftime("%B"))


def stopped(now=None):
    """What stops every call now, so a page opened later can say it. A ledger that cannot be read whole, read from the
    file itself: {"why": "ledger", "at": None, "until": None, "path", "usd": the least it shows, or None}. Else what
    stopped the last call and still stands: {"why": "key", "at", "until":
    None} while the key on file is the one that was refused, {"why": "cap", "at", "until": the day the next month
    starts} for the rest of that month; None when nothing does. A call that works ends either."""
    led, text = _read_ledger()
    if led is None:
        return {"why": "ledger", "at": None, "until": None, "path": str(config_dir() / SPEND_FILE), "usd": _at_least(text, month_of(now))[0]}
    return _remembered(now)


def stop_line(now=None):
    """What stops every call, as one plain line with the one thing to do, for the command line: no key, or what
    stopped() says; None when nothing does. No request is sent and nothing is written."""
    if not _key():
        held = "the key file does not hold an Anthropic key" if _raw_key() else "no key on file"
        return "%s: nothing new can be told; paste %s on Agent (Radio Studio)" % (held, "a new one" if _raw_key() else "one")
    s = stopped(now)
    if not s:
        return None
    if s["why"] == "ledger":
        return _unread(now, "is")
    if s["why"] == "key":
        try:
            at = datetime.strptime(s["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(KST)
            since = ", since %s KST" % at.strftime("%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            since = ""
        return "Anthropic refused the key on file%s: nothing new can be told; paste a new one on Agent (Radio Studio)" % since
    return "this month's $%.2f cap is reached: nothing new can be told until %s (KST)" % (MONTHLY_CAP_USD, _day(_next_month(now)))


def _remembered(now=None):
    s = _read_json(AGENT_FILE).get("stopped")
    if not isinstance(s, dict):
        return None
    if s.get("why") == "key" and _key() and s.get("tail") == _tail(_key()):
        return {"why": "key", "at": s.get("at"), "until": None}
    if s.get("why") == "cap" and s.get("month") == month_of(now):
        return {"why": "cap", "at": s.get("at"), "until": _next_month(now).isoformat()}
    return None


def _keep_agent(o):
    try:
        _write_private(_ensure_dir() / AGENT_FILE, json.dumps(o, indent=1) + "\n")
    except OSError:
        pass                                  # not remembered: the error itself is still told


def _stop(why, now=None):
    """Remember what stopped a call (key | cap); one that already stands keeps the time it began."""
    cur = _remembered(now)
    if not cur or cur["why"] != why:
        at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        _keep_agent(dict(_read_json(AGENT_FILE), stopped={"why": why, "at": at, "month": month_of(now), "tail": _tail(_key())}))


def _unstop(*whys):
    o = _read_json(AGENT_FILE)
    if isinstance(o.get("stopped"), dict) and o["stopped"].get("why") in whys:
        del o["stopped"]
        _keep_agent(o)


# ── the model and its price ─────────────────────────────────────────────────

def price(model):
    """{"in", "out", "cache_read" ($/MTok), "source": exact | family} from spend_readout's table, or None."""
    rates, source, _ = spend_readout.resolve_rate(model)
    if not rates:
        return None
    return {"in": rates["in"], "out": rates["out"], "cache_read": spend_readout.cache_read_rate(model, rates["in"]),
            "source": source}


def get_model():
    m = _read_json(AGENT_FILE).get("model")
    return m if isinstance(m, str) and MODEL_RE.match(m) else DEFAULT_MODEL


def set_model(model):
    m = str(model or "").strip()
    if not MODEL_RE.match(m):
        raise ValueError("not a model id: %r" % m)
    if price(m) is None:
        raise ValueError("%s has no price in the rate table, so the cap could not hold it" % m)
    d = _ensure_dir()
    o = _read_json(AGENT_FILE)
    o["model"] = m
    _write_private(d / AGENT_FILE, json.dumps(o, indent=1) + "\n")
    return m


def cached_models():
    ms = _read_json(AGENT_FILE).get("models")
    return ms if isinstance(ms, list) else []


def _cache_models(models):
    d = _ensure_dir()
    o = _read_json(AGENT_FILE)
    o["models"] = models
    _write_private(d / AGENT_FILE, json.dumps(o, indent=1) + "\n")


def uses_fallback(model):
    m = (model or "").lower()
    return "haiku" not in m and (any(m == x or m.startswith(x + "[") for x in FALLBACK_MODELS) or "fable" in m)


# ── the ledger ──────────────────────────────────────────────────────────────

def month_of(now=None):
    return (now or datetime.now(timezone.utc)).astimezone(KST).strftime("%Y-%m")


def _amount(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and 0 <= x < float("inf")


def _read_ledger():
    """(the ledger, None), or (None, what its file holds) when it is there and cannot be read whole: cut short, or a
    month without its two numbers. No file is a ledger not begun."""
    try:
        text = (config_dir() / SPEND_FILE).read_text()
    except FileNotFoundError:
        return {"months": {}}, None
    except (OSError, ValueError):
        return None, ""
    try:
        o = json.loads(text)
    except ValueError:
        return None, text
    months = o.get("months") if isinstance(o, dict) else None
    if isinstance(months, dict) and all(isinstance(r, dict) and _amount(r.get("usd")) and _amount(r.get("calls")) for r in months.values()):
        return o, None
    return None, text


def _at_least(text, m):
    """(usd or None, calls) of month `m` in a ledger that cannot be read whole; a number the cut may have shortened is not counted."""
    row = re.search(r'"%s"\s*:\s*\{\s*"usd"\s*:\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*[,}](?:\s*"calls"\s*:\s*(\d+)\s*\})?' % re.escape(m), text)
    return (float(row.group(1)), int(row.group(2) or 0)) if row else (None, 0)


class _Ledger:
    """anthropic-spend.json under an exclusive lock for one read-check-write. `broken`: it cannot be read whole, so
    nothing may be spent on it and it is never written over."""

    def __enter__(self):
        d = _ensure_dir()
        self.path = d / SPEND_FILE
        self.lk = open(d / ".spend.lock", "a")
        fcntl.flock(self.lk, fcntl.LOCK_EX)
        self.data, text = _read_ledger()
        self.broken = text is not None
        return self

    def month(self, m):
        return self.data["months"].setdefault(m, {"usd": 0.0, "calls": 0})

    def save(self):
        _write_private(self.path, json.dumps(self.data, indent=1) + "\n")

    def __exit__(self, *a):
        fcntl.flock(self.lk, fcntl.LOCK_UN)
        self.lk.close()


def spend_month(now=None):
    """The month's spend against the cap; with `broken` when the ledger cannot be read whole: then `usd` and `calls`
    are only what is still readable of it, a least."""
    m = month_of(now)
    led, text = _read_ledger()
    if led is None:
        usd, calls = _at_least(text, m)
        return {"month": m, "usd": round(usd or 0.0, 6), "calls": calls, "cap_usd": MONTHLY_CAP_USD, "broken": True}
    row = led["months"].get(m) or {"usd": 0.0, "calls": 0}
    return {"month": m, "usd": round(float(row["usd"]), 6), "calls": int(row["calls"]), "cap_usd": MONTHLY_CAP_USD}


def _unread(now=None, was="was"):
    """What a ledger that cannot be read whole stops, and the one thing to do."""
    least = _at_least(_read_ledger()[1] or "", month_of(now))[0]
    return ("this month's spend cannot be read%s, so the $%.2f cap cannot be held; nothing %s sent: have a Claude Code session "
            "repair %s" % ("" if least is None else " (at least $%.2f)" % least, MONTHLY_CAP_USD, was, config_dir() / SPEND_FILE))


def worst_case(model, system, user, schema, max_tokens):
    """$: the prompt's UTF-8 bytes as input tokens (a byte is never less than a token) + max_tokens as output."""
    p = price(model)
    if p is None:
        return None
    n_in = len((system or "").encode()) + len((user or "").encode()) + (len(json.dumps(schema).encode()) if schema else 0)
    return (n_in * p["in"] + max_tokens * p["out"]) / 1e6


def cost_of(model, usage):
    u = usage or {}
    cw5, cw1h, cwu = spend_readout.split_cache_creation(u)
    est = spend_readout.est_usd(model, int(u.get("input_tokens") or 0), int(u.get("output_tokens") or 0),
                                cw5, cw1h, cwu, int(u.get("cache_read_input_tokens") or 0))
    return float(est or 0.0)


# ── transports ──────────────────────────────────────────────────────────────

def http_transport(method, url, headers, body, timeout):
    """(status, headers {lower: value}, body bytes); HTTP errors are a status, not an exception."""
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, {k.lower(): v for k, v in (e.headers or {}).items()}, e.read()
    except http.client.HTTPException:
        raise ModelError("the connection to Anthropic broke off before the answer ended: try again", answered=False)
    except OSError as e:                      # URLError is one, and so is a time-out while the answer is read
        why = getattr(e, "reason", e)
        if isinstance(why, TimeoutError):
            raise ModelError("Anthropic did not answer in %d s: try again in a few minutes" % timeout, answered=False)
        raise ModelError("could not reach Anthropic (%s): check this Mac's network, then try again" % (
            getattr(why, "strerror", None) or why), answered=False)


FAKE_MODELS = [{"id": "claude-sonnet-5-6", "display_name": "Claude Sonnet 5.6"},
               {"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"},
               {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5"},
               {"id": "claude-haiku-5-5", "display_name": "Claude Haiku 5.5"}]


def fake_value(schema, name="value"):
    """A deterministic value of a JSON schema's shape."""
    s = schema or {}
    t = s.get("type")
    if "enum" in s:
        return s["enum"][0]
    if t == "object":
        props = s.get("properties") or {}
        return {k: fake_value(v, k) for k, v in props.items()}
    if t == "array":
        return [fake_value(s.get("items") or {"type": "string"}, name)]
    if t in ("integer", "number"):
        return 0
    if t == "boolean":
        return False
    return "fake %s" % name


def fake_transport(method, url, headers, body, timeout, reply=None):
    """QUORUM_MODEL_FAKE=1: no network. GET /v1/models lists three models; POST /v1/messages answers
    schema-shaped JSON (or a short text) with usage counted from the request's size. `reply(request)`,
    when given, writes the reply's text instead (a caller's own deterministic stand-in)."""
    if method == "GET" and "/v1/models" in url:
        return 200, {}, json.dumps({"data": FAKE_MODELS, "has_more": False}).encode()
    req = json.loads(body or b"{}")
    fmt = (req.get("output_config") or {}).get("format") or {}
    if reply:
        text = reply(req)
    else:
        text = json.dumps(fake_value(fmt.get("schema"))) if fmt.get("type") == "json_schema" else "Fake reply."
    out = {"id": "msg_fake", "type": "message", "role": "assistant", "model": req.get("model"),
           "content": [{"type": "text", "text": text}], "stop_reason": "end_turn",
           "usage": {"input_tokens": max(1, len(body or b"") // 4), "output_tokens": max(1, len(text) // 4)}}
    return 200, {}, json.dumps(out).encode()


def _fake_env():
    return os.environ.get("QUORUM_MODEL_FAKE") == "1"


def fake_api():
    """The failure walk's seam (radio-web/walk-faults.mjs), read only where the fake was asked for: with
    QUORUM_MODEL_FAKE_API=http://127.0.0.1:<port> the fake is the whole real door (the key on file, the cap, the
    ledger, the retries, urllib) against a scripted API on this machine. None without it. It wants a
    QUORUM_CONFIG_DIR of its own, so the owner's key is never what it sends."""
    v = os.environ.get("QUORUM_MODEL_FAKE_API")
    if not v:
        return None
    if not re.match(r"^http://127\.0\.0\.1:\d{1,5}\Z", v) or not os.environ.get("QUORUM_CONFIG_DIR"):
        raise ModelError("QUORUM_MODEL_FAKE_API takes http://127.0.0.1:<port>, with a QUORUM_CONFIG_DIR of its own")
    return v


def fake_door():
    """The fake's transport: the canned replies, or the real one pointed at fake_api() (a wait of 3 s at most)."""
    base = fake_api()
    if not base:
        return fake_transport
    return lambda method, url, headers, body, timeout: http_transport(method, url.replace(API, base, 1), headers, body, min(timeout, 3))


def _sleep(s):
    time.sleep(s)


def _error_text(status, body):
    try:
        e = json.loads(body).get("error") or {}
        return "HTTP %d: %s%s" % (status, e.get("type") or "error", (": " + str(e.get("message"))[:300]) if e.get("message") else "")
    except (ValueError, AttributeError):
        return "HTTP %d" % status


REFUSED = "the key was refused (%d): paste a new one on the Agent tab"


def _answered(status):
    """A status that is an answer to the request; 429, 529 and 5xx are none."""
    return status != 429 and status < 500


def _failed(status, body):
    """A status that is not an answer, in plain words with the one thing to do; one with no words of its own keeps the API's."""
    if status == 429:
        return "Anthropic asks this key to slow down (429): wait a minute, then try again"
    if status == 529:
        return "Anthropic is overloaded (529): try again in a few minutes"
    if status >= 500:
        return "Anthropic had an error of its own (%d): try again in a few minutes" % status
    return _error_text(status, body)


_KINDS = {"string": (str, "a string"), "array": (list, "a list"), "object": (dict, "an object"), "boolean": (bool, "true or false"),
          "integer": (int, "a number"), "number": ((int, float), "a number")}


def _misfit(schema, js):
    """Where a reply breaks its schema's shape ("now is not a string"), or None: an object with every required key,
    each of its own kind. What is inside a list is the caller's to read (each drops an entry it cannot use)."""
    if schema.get("type") != "object":
        return None
    if not isinstance(js, dict):
        return "it is not an object"
    for k in schema.get("required") or []:
        if k not in js:
            return "no %s" % k
    for k, s in (schema.get("properties") or {}).items():
        kind, words = _KINDS.get(s.get("type"), (object, ""))
        if k in js and (not isinstance(js[k], kind) or (words == "a number" and isinstance(js[k], bool))):
            return "%s is not %s" % (k, words)
    return None


def _send(transport, method, url, headers, body, key, timeout=TIMEOUT):
    """The request with up to RETRIES retries on 429/5xx/529, honouring retry-after."""
    for attempt in range(RETRIES + 1):
        status, h, data = transport(method, url, headers, body, timeout)
        if status in RETRY_STATUS and attempt < RETRIES:
            try:
                wait = float(h.get("retry-after"))
            except (TypeError, ValueError):
                wait = 2.0 * (attempt + 1)
            _sleep(max(0.0, min(wait, 60.0)))
            continue
        return status, h, data
    return status, h, data


# ── the API ─────────────────────────────────────────────────────────────────

def list_models(key=None, transport=None):
    """GET /v1/models (no tokens): [{"id", "name", "in", "out"}], prices from the rate table or None.
    The list is kept in agent.json for the Agent tab's model picker."""
    fake = transport is None and _fake_env()
    if fake and fake_api():
        fake, transport = False, fake_door()
    tr = transport or (fake_transport if fake else http_transport)
    k = str(key).strip() if key else (None if fake else _key())
    if not k and not fake:
        raise ModelError("no key on file: paste one on the Agent tab (or save it to %s)" % (config_dir() / KEY_FILE))
    out, after = [], None
    for _ in range(10):
        url = API + "/v1/models?limit=100" + ("&after_id=" + after if after else "")
        status, _h, data = _send(tr, "GET", url, {"x-api-key": k or "fake", "anthropic-version": VERSION}, None, k, timeout=30)
        on_file = not fake and k == _key()          # a pasted key's check says nothing of the one on file
        if status in (401, 403):
            if on_file:
                _stop("key")
            raise CallsStopped(REFUSED % status)
        if status != 200:
            raise ModelError(_scrub("the key was not checked: " + _failed(status, data), k), _answered(status))
        try:
            o = json.loads(data)
        except ValueError:
            raise ModelError("the key was not checked: Anthropic's answer could not be read; try again")
        if on_file:
            _unstop("key")
        for m in o.get("data") or []:
            mid = str(m.get("id") or "")
            if not mid:
                continue
            p = price(mid)
            out.append({"id": mid, "name": str(m.get("display_name") or mid),
                        "in": p["in"] if p else None, "out": p["out"] if p else None})
        if not o.get("has_more") or not o.get("last_id"):
            break
        after = str(o["last_id"])
    try:
        _cache_models(out)
    except OSError:
        pass
    return out


def call(system, user, *, model=None, schema=None, max_tokens=4000, effort=None, purpose="", transport=None, now=None,
         fake_reply=None, fake=None):
    """One Messages API call. Returns {"text", "json", "usage", "cost_usd", "model"}; raises CapReached
    (nothing sent) or ModelError. No temperature, top_p or top_k is ever sent. `fake_reply(request)` writes
    the reply's text when the fake answers (QUORUM_MODEL_FAKE=1, no transport given); it is never called
    otherwise. `fake` (True | False) overrides that for an in-process caller (Radio Studio's fake mode):
    True answers with the fake whatever the transport, False is the real door even under the env."""
    model = model or get_model()
    if fake is None:
        fake = transport is None and _fake_env()
    if fake and fake_api():
        fake, transport = False, fake_door()
    if fake:
        tr = (lambda *a: fake_transport(*a, reply=fake_reply)) if fake_reply else fake_transport
    else:
        tr = transport or http_transport
    body = {"model": model, "max_tokens": int(max_tokens), "system": system,
            "messages": [{"role": "user", "content": user}]}
    oc = {}
    if schema:
        oc["format"] = {"type": "json_schema", "schema": schema}
    if effort:
        oc["effort"] = effort
    if oc:
        body["output_config"] = oc
    headers = {"anthropic-version": VERSION, "content-type": "application/json"}
    if uses_fallback(model):
        headers["anthropic-beta"] = FALLBACK_BETA
        body["fallbacks"] = "default"
    data = json.dumps(body).encode()
    key = None
    if not fake:
        key = _key()
        if not key:
            raise CallsStopped("no key on file: paste one on the Agent tab (%s)" % (config_dir() / KEY_FILE))
        headers["x-api-key"] = key
        worst = worst_case(model, system, user, schema, max_tokens)
        if worst is None:
            raise CapReached("%s has no price in the rate table, so the cap cannot hold it; nothing was sent" % model)
        m = month_of(now)
        with _Ledger() as led:
            if led.broken:
                raise CapReached(_unread(now))
            spent = float(led.month(m)["usd"])
        if spent + worst > MONTHLY_CAP_USD + 1e-12:
            _stop("cap", now)
            raise CapReached("this month's cap is $%.2f: $%.4f spent + this request's worst case $%.4f would pass it; "
                             "nothing was sent; it starts over on %s (KST)" % (MONTHLY_CAP_USD, spent, worst, _day(_next_month(now))))
    status, _h, raw = _send(tr, "POST", API + "/v1/messages", headers, data, key)
    if status in (401, 403):
        if not fake:
            _stop("key", now)
        raise CallsStopped(REFUSED % status)
    if status != 200:
        raise ModelError(_scrub(_failed(status, raw), key), _answered(status))
    try:
        o = json.loads(raw)
    except ValueError:
        raise ModelError("Anthropic's answer could not be read: try again")
    used = o.get("model") or model
    usage = o.get("usage") or {}
    cost = 0.0 if fake else cost_of(used, usage)
    if not fake:
        with _Ledger() as led:
            if not led.broken:                # broken while the call ran: kept as it is, and no other call leaves on it
                row = led.month(month_of(now))
                row["usd"] = round(float(row["usd"]) + cost, 8)
                row["calls"] = int(row["calls"]) + 1
                led.save()
        _unstop("key", "cap")
    lost = "so it was not kept; it cost $%.4f: try again" % cost
    text = "".join(b.get("text") or "" for b in (o.get("content") or []) if b.get("type") == "text")
    stop = o.get("stop_reason")
    if stop == "refusal":
        cat = (o.get("stop_details") or {}).get("category") or "unspecified"
        raise ModelError("the model refused (%s)" % cat)
    if stop == "max_tokens":
        raise ModelError("Claude's answer was cut off at its limit (%d tokens), %s" % (int(max_tokens), lost))
    if stop == "schema_enforcement_failed":   # Sonnet 5.6, Opus 5.6: the output never fit the schema; its JSON may be cut short
        raise ModelError("Claude's answer was stopped by the API: it did not come out in the form asked for, %s" % lost)
    js = None
    if schema:
        try:
            js = json.loads(text)
            bad = _misfit(schema, js)
        except ValueError:
            bad = "not JSON"
        if bad:                               # an answer of another shape is not an empty one: nothing may read it as told
            raise ModelError("Claude's answer was not in the form asked for (%s), %s" % (bad, lost))
    return {"text": text, "json": js, "usage": usage, "cost_usd": round(cost, 8), "model": used}
