#!/usr/bin/env python3
"""Tests for scripts/model_api.py — the key on file (0600, never returned), the request shape (no
sampling knobs, structured output, the refusal fallback), the cap as a hard stop at the transport,
the ledger, retries, the model list and the fake. Every test runs in a temp QUORUM_CONFIG_DIR with a
fake transport: no network, and the real key file is never read.
Run: python3 scripts/model_api_test.py
"""
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402

KEY = "sk-ant-api03-TESTKEYabcdefghijklmnop-WXYZ"


def reply(text="ok", stop="end_turn", usage=None, content=None, model="claude-sonnet-5-5", **extra):
    o = {"id": "msg_1", "type": "message", "role": "assistant", "model": model,
         "content": content if content is not None else [{"type": "text", "text": text}],
         "stop_reason": stop, "usage": usage or {"input_tokens": 1000, "output_tokens": 500}}
    o.update(extra)
    return 200, {}, json.dumps(o).encode()


class Recorder:
    """A transport that records each request and answers from a list (the last answer repeats)."""

    def __init__(self, *answers):
        self.answers = list(answers) or [reply()]
        self.requests = []

    def __call__(self, method, url, headers, body, timeout):
        self.requests.append({"method": method, "url": url, "headers": dict(headers),
                              "body": json.loads(body) if body else None})
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        return a


def must_not_send(*a):
    raise AssertionError("the transport was called")


class LocalApi:
    """A scripted API on 127.0.0.1 for the real transport: `answer(handler)` writes each reply on the socket."""

    def __init__(self, answer):
        seen = self.seen = []

        class H(BaseHTTPRequestHandler):
            def _any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append((self.command, self.path, self.headers.get("x-api-key"), body))
                answer(self)
            do_GET = do_POST = _any

            def log_message(self, *a):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


def answers(status, body, length=None):
    """An answer for LocalApi; `length` other than the body's makes a reply that breaks off."""
    def go(h):
        h.send_response(status)
        h.send_header("Content-Length", str(len(body) if length is None else length))
        h.end_headers()
        h.wfile.write(body)
    return go


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "quorum"
        self.env = {k: os.environ.get(k) for k in ("QUORUM_CONFIG_DIR", "QUORUM_MODEL_FAKE", "QUORUM_MODEL_FAKE_API")}
        os.environ["QUORUM_CONFIG_DIR"] = str(self.dir)
        for k in ("QUORUM_MODEL_FAKE", "QUORUM_MODEL_FAKE_API"):
            os.environ.pop(k, None)
        self.sleeps = []
        self._sleep = model_api._sleep
        model_api._sleep = self.sleeps.append

    def tearDown(self):
        model_api._sleep = self._sleep
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()


class KeyCase(Base):
    def test_the_key_is_written_0600_in_a_0700_folder_and_shown_only_as_its_last_4(self):
        old = os.umask(0)          # a permissive umask must not widen the file
        try:
            st = model_api.save_key("  %s\n" % KEY)
        finally:
            os.umask(old)
        f = self.dir / "anthropic.key"
        self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.dir.stat().st_mode), 0o700)
        self.assertEqual(f.read_text().strip(), KEY)
        self.assertEqual(st, {"present": True, "tail": "…WXYZ", "mode_ok": True, "path": str(f), "problem": None})
        self.assertNotIn(KEY, json.dumps(model_api.key_status()))
        self.assertFalse([p for p in self.dir.iterdir() if p.name.endswith(".tmp")])

    def test_a_widened_mode_is_reported(self):
        model_api.save_key(KEY)
        os.chmod(self.dir / "anthropic.key", 0o644)
        self.assertFalse(model_api.key_status()["mode_ok"])

    def test_a_bad_key_is_refused_and_nothing_written(self):
        for bad in ("", "abc", "sk-ant-has space here", "sk-proj-abcdefghijkl", "sk-ant-"):
            with self.assertRaises(ValueError):
                model_api.save_key(bad)
        self.assertFalse((self.dir / "anthropic.key").exists())
        self.assertEqual(model_api.key_status()["present"], False)
        self.assertIsNone(model_api.key_status()["mode_ok"])

    def test_a_file_that_holds_no_key_is_not_a_key_and_says_so(self):
        # 11-28: the file held a pasted shell command; it read as "key on file …key)" and every call got a 401.
        self.dir.mkdir(mode=0o700)
        junk = "mkdir -p -m 700 ~/.config/quorum && (umask 077; pbpaste > ~/.config/quorum/anthropic.key)"
        (self.dir / "anthropic.key").write_text(junk + "\n")
        st = model_api.key_status()
        self.assertFalse(st["present"])
        self.assertIsNone(st["tail"])
        self.assertIn("does not hold an Anthropic key", st["problem"])
        self.assertNotIn("pbpaste", json.dumps(st))
        with self.assertRaises(model_api.ModelError):
            model_api.call("s", "u", transport=lambda *a: self.fail("sent with no key"))

    def test_remove_key(self):
        model_api.save_key(KEY)
        self.assertFalse(model_api.remove_key()["present"])
        self.assertFalse(model_api.remove_key()["present"])      # twice is fine


class CallCase(Base):
    def setUp(self):
        super().setUp()
        model_api.save_key(KEY)

    def test_the_request_shape(self):
        t = Recorder(reply(json.dumps({"a": "x"})))
        schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"], "additionalProperties": False}
        r = model_api.call("sys", "hello", schema=schema, max_tokens=1234, effort="low", transport=t)
        req = t.requests[0]
        self.assertEqual((req["method"], req["url"]), ("POST", "https://api.anthropic.com/v1/messages"))
        h = req["headers"]
        self.assertEqual(h["x-api-key"], KEY)
        self.assertEqual(h["anthropic-version"], "2026-10-21")
        self.assertEqual(h["content-type"], "application/json")
        self.assertEqual(h["anthropic-beta"], "server-side-fallback-2026-07-01")
        b = req["body"]
        self.assertEqual(b["model"], "claude-sonnet-5-6")
        self.assertEqual(b["max_tokens"], 1234)
        self.assertEqual(b["system"], "sys")
        self.assertEqual(b["messages"], [{"role": "user", "content": "hello"}])
        self.assertEqual(b["output_config"], {"format": {"type": "json_schema", "schema": schema}, "effort": "low"})
        self.assertEqual(b["fallbacks"], "default")
        for k in ("temperature", "top_p", "top_k"):
            self.assertNotIn(k, b)
        self.assertEqual(r["json"], {"a": "x"})
        self.assertEqual(set(r), {"text", "json", "usage", "cost_usd", "model"})
        self.assertNotIn(KEY, json.dumps(r))

    def test_haiku_gets_no_fallback_and_opus_and_fable_do(self):
        for model, beta in (("claude-haiku-5-5", False), ("claude-opus-5-5", True), ("claude-fable-5-2", True),
                            ("claude-sonnet-5-5", True), ("claude-sonnet-5-6", True), ("claude-opus-5-6", True)):
            t = Recorder(reply(model=model))
            model_api.call("s", "u", model=model, transport=t)
            req = t.requests[0]
            self.assertEqual("anthropic-beta" in req["headers"], beta, model)
            self.assertEqual("fallbacks" in req["body"], beta, model)
            self.assertNotIn("output_config", req["body"])

    def test_only_text_blocks_are_read(self):
        t = Recorder(reply(content=[{"type": "thinking", "thinking": "hmm"}, {"type": "text", "text": "a"},
                                    {"type": "fallback", "from": "x"}, {"type": "text", "text": "b"}]))
        self.assertEqual(model_api.call("s", "u", transport=t)["text"], "ab")

    def test_a_refusal_names_its_category_and_its_cost_is_kept(self):
        t = Recorder(reply("", stop="refusal", stop_details={"category": "cyber"}))
        with self.assertRaisesRegex(model_api.ModelError, "refused \\(cyber\\)"):
            model_api.call("s", "u", transport=t)
        self.assertEqual(model_api.spend_month()["calls"], 1)

    def test_an_answer_cut_short_says_so_and_what_it_cost(self):
        with self.assertRaisesRegex(model_api.ModelError, r"cut off at its limit \(4000 tokens\).*not kept; it cost \$0\.0070: try again"):
            model_api.call("s", "u", transport=Recorder(reply("half", stop="max_tokens")))
        self.assertEqual(model_api.spend_month()["calls"], 1)

    def test_an_answer_the_api_stopped_for_its_form_is_never_read(self):
        # Sonnet 5.6 and Opus 5.6 can end a schema-bound answer as a 200 with this stop reason: what came back may be cut short
        # or, as here, look whole. It is paid for and never taken as the answer.
        schema = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}
        with self.assertRaisesRegex(model_api.ModelError,
                                    r"stopped by the API: it did not come out in the form asked for, so it was not kept; it cost \$0\.0070: try again"):
            model_api.call("s", "u", schema=schema, transport=Recorder(reply('{"a": "x"}', stop="schema_enforcement_failed")))
        self.assertEqual(model_api.spend_month()["calls"], 1)

    def test_an_answer_that_breaks_its_schema_is_an_error_and_not_an_empty_answer(self):
        # A reply of another shape read as an empty one: the caller moved past what it had asked about and it was never told.
        item = {"type": "object", "properties": {"by": {"type": "string", "enum": ["you", "claude"]}}, "required": ["by"]}
        schema = {"type": "object", "additionalProperties": False, "required": ["a", "xs"],
                  "properties": {"a": {"type": "string"}, "xs": {"type": "array", "items": item}, "n": {"type": "integer"},
                                 "b": {"type": "boolean"}, "any": {}}}
        for bad, where in (("SAMPLE: not JSON", "not JSON"), ("[]", "it is not an object"), ('{"answer": "SAMPLE"}', "no a"),
                           ('{"a": "x"}', "no xs"), ('{"a": {"text": "x"}, "xs": []}', "a is not a string"),
                           ('{"a": "x", "xs": {"by": "you"}}', "xs is not a list"),
                           ('{"a": "x", "xs": [], "n": true}', "n is not a number"), ('{"a": "x", "xs": [], "b": 1}', "b is not true or false")):
            with self.assertRaises(model_api.ModelError, msg=bad) as cm:
                model_api.call("s", "u", schema=schema, transport=Recorder(reply(bad)))
            self.assertRegex(str(cm.exception), r"not in the form asked for \(%s\).*it cost \$0\.0070: try again" % where)
        # An extra key is let by, and what is inside a list is the caller's to read: it drops an entry it cannot use.
        good = {"a": "x", "xs": [{"by": "you"}, {"by": "someone"}, 3], "n": 3, "b": False, "any": True, "more": "SAMPLE"}
        self.assertEqual(model_api.call("s", "u", schema=schema, transport=Recorder(reply(json.dumps(good))))["json"], good)
        self.assertEqual(model_api.spend_month()["calls"], 9)          # each one was answered, so each one was paid

    def test_the_ledger_takes_the_real_cost_from_usage(self):
        t = Recorder(reply(usage={"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 1_000_000,
                                  "cache_creation_input_tokens": 0}))
        r = model_api.call("s", "u", transport=t)
        # Sonnet 5.5: $2 in, $10 out, a flat $0.10 cache read (spend_readout's table).
        self.assertAlmostEqual(r["cost_usd"], 1000 * 2 / 1e6 + 500 * 10 / 1e6 + 0.10, places=9)
        sp = model_api.spend_month()
        self.assertAlmostEqual(sp["usd"], r["cost_usd"], places=6)
        self.assertEqual((sp["calls"], sp["cap_usd"]), (1, 40.0))
        self.assertEqual(stat.S_IMODE((self.dir / "anthropic-spend.json").stat().st_mode), 0o600)

    def test_the_cap_is_forty_dollars_a_month(self):
        """#141 (12-18: $20 → $40; a month of daily story checks passes $20): a fixed cap, no knob."""
        self.assertEqual(model_api.MONTHLY_CAP_USD, 40.0)
        self.assertEqual(model_api.spend_month()["cap_usd"], 40.0)
        m = model_api.month_of()
        (self.dir / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": 25.0, "calls": 70}}}))
        r = model_api.call("s", "u", max_tokens=100, transport=Recorder(reply(usage={"input_tokens": 2, "output_tokens": 1})))
        self.assertGreater(r["cost_usd"], 0)                       # $25 spent no longer stops a request
        with self.assertRaisesRegex(model_api.CapReached, r"cap is \$40\.00"):
            (self.dir / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": 39.999, "calls": 70}}}))
            model_api.call("s", "u" * 10_000, max_tokens=4000, transport=must_not_send)

    def test_the_cap_refuses_before_the_request_leaves(self):
        m = model_api.month_of()
        (self.dir / "anthropic-spend.json").write_text(json.dumps({"months": {m: {"usd": 39.99, "calls": 7}}}))
        with self.assertRaises(model_api.CapReached):
            model_api.call("s", "u" * 10_000, max_tokens=4000, transport=must_not_send)
        self.assertEqual(model_api.spend_month()["usd"], 39.99)
        # The worst case is the prompt's bytes as input tokens plus max_tokens as output: this one fits.
        small = model_api.worst_case("claude-sonnet-5-5", "s", "u", None, 100)
        self.assertAlmostEqual(small, (2 * 2 + 100 * 10) / 1e6)
        model_api.call("s", "u", max_tokens=100, transport=Recorder(reply(usage={"input_tokens": 2, "output_tokens": 1})))

    def test_a_model_without_a_price_is_refused_before_it_leaves(self):
        with self.assertRaises(model_api.CapReached):
            model_api.call("s", "u", model="gpt-9", transport=must_not_send)

    def test_no_key_no_request(self):
        model_api.remove_key()
        with self.assertRaisesRegex(model_api.ModelError, "no key"):
            model_api.call("s", "u", transport=must_not_send)

    def test_retries_honour_retry_after_then_give_up(self):
        busy = (529, {"retry-after": "3"}, b'{"type":"error","error":{"type":"overloaded_error","message":"busy"}}')
        t = Recorder(busy, (429, {}, b"{}"), reply("fine"))
        self.assertEqual(model_api.call("s", "u", transport=t)["text"], "fine")
        self.assertEqual(len(t.requests), 3)
        self.assertEqual(self.sleeps, [3.0, 4.0])
        t = Recorder(busy)
        with self.assertRaisesRegex(model_api.ModelError, r"^Anthropic is overloaded \(529\): try again in a few minutes$"):
            model_api.call("s", "u", transport=t)
        self.assertEqual(len(t.requests), 3)           # the first try and two retries
        for status, words in ((429, r"slow down \(429\): wait a minute, then try again"), (500, r"error of its own \(500\): try again in a few minutes")):
            with self.assertRaisesRegex(model_api.ModelError, words):
                model_api.call("s", "u", transport=Recorder((status, {}, b"{}")))
        self.assertEqual(model_api.spend_month()["calls"], 1)          # no row for what was never answered

    def test_an_error_says_whether_the_request_was_answered(self):
        """What was not passes by itself and is in no ledger: a caller that counts its tries counts the others."""
        schema = {"type": "object", "additionalProperties": False, "required": ["a"], "properties": {"a": {"type": "string"}}}
        for answer, answered in (((429, {}, b"{}"), False), ((529, {}, b"{}"), False), ((500, {}, b"{}"), False), ((503, {}, b"{}"), False), ((504, {}, b"{}"), False),
                                 ((400, {}, b"{}"), True), ((404, {}, b"{}"), True), ((200, {}, b"SAMPLE: not JSON"), True), (reply('{"a": "x', stop="max_tokens"), True),
                                 (reply("", stop="refusal"), True), (reply("{}", stop="schema_enforcement_failed"), True), (reply("[]"), True)):
            with self.assertRaises(model_api.ModelError) as cm:
                model_api.call("s", "u", schema=schema, transport=Recorder(answer))
            self.assertIs(cm.exception.answered, answered, cm.exception)

    def test_the_key_never_appears_in_an_error(self):
        echo = (400, {}, json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                                "message": "bad header x-api-key: %s" % KEY}}).encode())
        with self.assertRaises(model_api.ModelError) as cm:
            model_api.call("s", "u", transport=Recorder(echo))
        self.assertNotIn(KEY, str(cm.exception))
        self.assertIn("invalid_request_error", str(cm.exception))
        with self.assertRaisesRegex(model_api.ModelError, r"^the key was refused \(401\): paste a new one on the Agent tab$"):
            model_api.call("s", "u", transport=Recorder((401, {}, b"{}")))

    def test_the_cap_says_when_it_starts_over(self):
        for now, day in ((datetime(2026, 10, 17, 13, 30, tzinfo=timezone.utc), "1 November"),
                         (datetime(2026, 12, 31, 14, 0, tzinfo=timezone.utc), "1 January"),
                         (datetime(2026, 10, 31, 16, 0, tzinfo=timezone.utc), "1 December")):     # already November in KST
            (self.dir / "anthropic-spend.json").write_text(json.dumps({"months": {model_api.month_of(now): {"usd": 39.9999, "calls": 7}}}))
            with self.assertRaisesRegex(model_api.CapReached, r"nothing was sent; it starts over on %s \(KST\)$" % day):
                model_api.call("s", "u", transport=must_not_send, now=now)


class ReachCase(Base):
    """The real transport against a socket on this machine: every way a request can fail to be answered is a ModelError in
    plain words, never an exception the caller does not catch (the page showed its traceback)."""

    def go(self, answer, timeout=5):
        api = LocalApi(answer)
        self.addCleanup(api.close)
        return model_api.http_transport("POST", api.url + "/v1/messages", {}, b"{}", timeout)

    def test_a_connection_that_breaks_off_half_way(self):
        with self.assertRaisesRegex(model_api.ModelError, "^the connection to Anthropic broke off before the answer ended: try again$"):
            self.go(answers(200, b'{"half":', length=100))
        with self.assertRaisesRegex(model_api.ModelError, "broke off") as cm:            # an error's own body can break off too
            self.go(answers(500, b'{"half":', length=100))
        self.assertIs(cm.exception.answered, False)

    def test_no_answer_in_time_is_not_no_network(self):
        gate = threading.Event()
        self.addCleanup(gate.set)
        with self.assertRaisesRegex(model_api.ModelError, "^Anthropic did not answer in 1 s: try again in a few minutes$"):
            self.go(lambda h: gate.wait(5), timeout=1)

        def slow_body(h):
            h.send_response(200)
            h.send_header("Content-Length", "10")
            h.end_headers()
            h.wfile.flush()
            gate.wait(5)
        with self.assertRaisesRegex(model_api.ModelError, "did not answer in 1 s") as cm:
            self.go(slow_body, timeout=1)
        self.assertIs(cm.exception.answered, False)

    def test_nothing_there(self):
        api = LocalApi(answers(200, b"{}"))
        api.close()
        with self.assertRaisesRegex(model_api.ModelError, r"^could not reach Anthropic \(Connection refused\): check this Mac's network, then try again$") as cm:
            model_api.http_transport("GET", api.url, {}, None, 5)
        self.assertIs(cm.exception.answered, False)


class LedgerCase(Base):
    """A ledger that cannot be read whole: it read as $0 spent, and the cap let another month's worth through."""

    NOW = datetime(2026, 10, 17, 13, 30, tzinfo=timezone.utc)
    WHOLE = json.dumps({"months": {"2026-09": {"usd": 12.5, "calls": 40}, "2026-10": {"usd": 39.5, "calls": 91}}}, indent=1) + "\n"

    def setUp(self):
        super().setUp()
        model_api.save_key(KEY)
        self.spend = self.dir / "anthropic-spend.json"

    def broken(self, text):
        self.spend.write_text(text)
        sp = model_api.spend_month(self.NOW)
        with self.assertRaises(model_api.CapReached) as cm:           # what stops a refresh, and a 402 on the web
            model_api.call("s", "u", transport=must_not_send, now=self.NOW)
        self.assertEqual(self.spend.read_text(), text)                # kept as it is, and nothing beside it
        self.assertFalse([p for p in self.dir.iterdir() if p.name.startswith("anthropic-spend") and p != self.spend])
        return sp, str(cm.exception), model_api.stopped(self.NOW)

    def test_no_paid_call_leaves_on_a_ledger_cut_short_and_it_is_never_written_over(self):
        cut = self.WHOLE[:self.WHOLE.rindex('"calls"')]               # October's spend is whole, the rest is gone
        sp, said, stop = self.broken(cut)
        self.assertEqual(sp, {"month": "2026-10", "usd": 39.5, "calls": 0, "cap_usd": 40.0, "broken": True})
        self.assertEqual(said, "this month's spend cannot be read (at least $39.50), so the $40.00 cap cannot be held; nothing was sent: "
                               "have a Claude Code session repair %s" % self.spend)
        self.assertEqual(stop, {"why": "ledger", "at": None, "until": None, "path": str(self.spend), "usd": 39.5})

    def test_a_number_cut_short_is_not_counted(self):
        cut = self.WHOLE[:self.WHOLE.rindex("9.5")]                    # "usd": 3 is what is left of 39.5
        sp, said, stop = self.broken(cut)
        self.assertEqual((sp["usd"], sp["broken"], stop["usd"]), (0.0, True, None))
        self.assertIn("this month's spend cannot be read, so the $40.00 cap", said)

    def test_whatever_is_not_a_ledger_holds_every_call(self):
        for text in ("", "[]", "{}", '{"months": []}', '{"months": {"2026-10": {}}}', '{"months": {"2026-10": {"usd": NaN, "calls": 1}}}',
                     '{"months": {"2026-10": {"usd": -5, "calls": 1}}}', '{"months": {"2026-10": {"usd": "39", "calls": 1}}}',
                     '{"months": {"2026-10": {"usd": true, "calls": 1}}}'):
            self.assertEqual(self.broken(text)[2]["why"], "ledger", text)

    def test_no_ledger_yet_is_a_month_not_begun_and_a_repaired_one_goes_on(self):
        self.assertEqual(model_api.spend_month(self.NOW), {"month": "2026-10", "usd": 0.0, "calls": 0, "cap_usd": 40.0})
        self.broken(self.WHOLE[:40])
        self.spend.write_text(self.WHOLE)
        self.assertIsNone(model_api.stopped(self.NOW))
        model_api.call("s", "u", max_tokens=100, transport=Recorder(reply(usage={"input_tokens": 2, "output_tokens": 1})), now=self.NOW)
        self.assertEqual(model_api.spend_month(self.NOW)["calls"], 92)

    def test_a_key_refused_before_it_broke_keeps_its_time(self):
        with self.assertRaises(model_api.ModelError):
            model_api.call("s", "u", transport=Recorder((401, {}, b"{}")), now=self.NOW)
        self.spend.write_text("{")
        with self.assertRaises(model_api.ModelError):
            model_api.list_models(transport=Recorder((401, {}, b"{}")))
        self.spend.unlink()
        self.assertEqual(model_api.stopped(self.NOW), {"why": "key", "at": "2026-10-17T13:30:00Z", "until": None})

    def test_the_line_for_the_command_line(self):
        self.assertIsNone(model_api.stop_line(self.NOW))
        self.spend.write_text(self.WHOLE[:self.WHOLE.rindex('"calls"')])
        self.assertEqual(model_api.stop_line(self.NOW), "this month's spend cannot be read (at least $39.50), so the $40.00 cap cannot be held; "
                         "nothing is sent: have a Claude Code session repair %s" % self.spend)

    def test_the_key_check_costs_nothing_and_still_goes(self):
        self.spend.write_text("{")
        model_api.list_models(transport=Recorder((200, {}, b'{"data": []}')))
        self.assertEqual(self.spend.read_text(), "{")

    def test_one_that_breaks_while_a_call_runs_is_not_written_over(self):
        def t(*a):
            self.spend.write_text("{ half")
            return reply("fine")
        self.assertEqual(model_api.call("s", "u", transport=t, now=self.NOW)["text"], "fine")        # paid for: it is given
        self.assertEqual(self.spend.read_text(), "{ half")

    def test_a_file_is_on_the_disk_before_it_takes_the_old_ones_place(self):
        # Without it a power cut can leave the new name on an empty file: the one way our own write could cut it.
        did, fsync, replace = [], os.fsync, os.replace
        os.fsync = lambda fd: (did.append("fsync"), fsync(fd))[1]
        os.replace = lambda a, b: (did.append("replace"), replace(a, b))[1]
        try:
            model_api._write_private(self.spend, self.WHOLE)
        finally:
            os.fsync, os.replace = fsync, replace
        self.assertEqual((did, self.spend.read_text()), (["fsync", "replace"], self.WHOLE))


class StoppedCase(Base):
    """What made the last call impossible is remembered while it stands, so a page opened later says it: a key refused
    on 12-13 was found on 12-24."""

    NOW = datetime(2026, 10, 17, 13, 30, tzinfo=timezone.utc)
    REFUSED = (401, {}, b"{}")

    def setUp(self):
        super().setUp()
        model_api.save_key(KEY)

    def refused(self, now=None):
        with self.assertRaises(model_api.ModelError):
            model_api.call("s", "u", transport=Recorder(self.REFUSED), now=now or self.NOW)

    def test_a_refused_key_stands_until_a_call_works(self):
        self.assertIsNone(model_api.stopped(self.NOW))
        self.refused()
        want = {"why": "key", "at": "2026-10-17T13:30:00Z", "until": None}
        self.assertEqual(model_api.stopped(self.NOW), want)
        self.refused(self.NOW + timedelta(days=9))                    # still refused: since when is what it says
        self.assertEqual(model_api.stopped(self.NOW + timedelta(days=40)), want)
        self.assertNotIn(KEY, (self.dir / "agent.json").read_text())
        self.assertEqual(stat.S_IMODE((self.dir / "agent.json").stat().st_mode), 0o600)
        model_api.call("s", "u", transport=Recorder(reply()), now=self.NOW)
        self.assertIsNone(model_api.stopped(self.NOW))

    def test_a_new_key_or_no_key_ends_it(self):
        self.refused()
        model_api.save_key(KEY[:-4] + "ABCD")
        self.assertIsNone(model_api.stopped(self.NOW))
        self.refused()
        (self.dir / "anthropic.key").write_text(KEY + "\n")           # put there by hand
        self.assertIsNone(model_api.stopped(self.NOW))
        self.refused()
        model_api.save_key(KEY)                                       # the same one saved again: he has seen to it
        self.assertIsNone(model_api.stopped(self.NOW))
        self.refused()
        model_api.remove_key()
        self.assertIsNone(model_api.stopped(self.NOW))

    def test_the_key_check_says_it_too_and_only_of_the_key_on_file(self):
        with self.assertRaises(model_api.ModelError):
            model_api.list_models(KEY[:-4] + "ABCD", transport=Recorder(self.REFUSED))      # a pasted one, not saved
        self.assertIsNone(model_api.stopped(self.NOW))
        with self.assertRaises(model_api.ModelError):
            model_api.list_models(transport=Recorder(self.REFUSED))
        self.assertEqual(model_api.stopped(self.NOW)["why"], "key")
        model_api.list_models(transport=Recorder((200, {}, b'{"data": []}')))
        self.assertIsNone(model_api.stopped(self.NOW))

    def test_the_one_line_for_the_command_line(self):
        self.assertIsNone(model_api.stop_line(self.NOW))
        self.refused()
        self.assertEqual(model_api.stop_line(self.NOW + timedelta(days=11)), "Anthropic refused the key on file, since 2026-10-17 22:30 KST: "
                         "nothing new can be told; paste a new one on Agent (Radio Studio)")
        o = json.loads((self.dir / "agent.json").read_text())
        o["stopped"]["at"] = None                                     # a hand-edited file never breaks the readout
        (self.dir / "agent.json").write_text(json.dumps(o))
        self.assertEqual(model_api.stop_line(self.NOW), "Anthropic refused the key on file: nothing new can be told; paste a new one on Agent (Radio Studio)")
        model_api.remove_key()
        self.assertEqual(model_api.stop_line(self.NOW), "no key on file: nothing new can be told; paste one on Agent (Radio Studio)")
        (self.dir / "anthropic.key").write_text("SAMPLE: not a key\n")
        self.assertEqual(model_api.stop_line(self.NOW), "the key file does not hold an Anthropic key: nothing new can be told; "
                         "paste a new one on Agent (Radio Studio)")
        model_api.save_key(KEY)
        (self.dir / "anthropic-spend.json").write_text(json.dumps({"months": {"2026-10": {"usd": 39.9999, "calls": 7}}}))
        with self.assertRaises(model_api.CapReached):
            model_api.call("s", "u", transport=must_not_send, now=self.NOW)
        self.assertEqual(model_api.stop_line(self.NOW), "this month's $40.00 cap is reached: nothing new can be told until 1 November (KST)")
        self.assertIsNone(model_api.stop_line(self.NOW + timedelta(days=20)))

    def test_the_cap_stands_for_its_month(self):
        spend = self.dir / "anthropic-spend.json"
        spend.write_text(json.dumps({"months": {"2026-10": {"usd": 39.9999, "calls": 7}}}))
        with self.assertRaises(model_api.CapReached):
            model_api.call("s", "u", transport=must_not_send, now=self.NOW)
        self.assertEqual(model_api.stopped(self.NOW), {"why": "cap", "at": "2026-10-17T13:30:00Z", "until": "2026-11-01"})
        self.assertIsNone(model_api.stopped(self.NOW + timedelta(days=20)))
        model_api.list_models(transport=Recorder((200, {}, b'{"data": []}')))      # the key works: the cap still stands
        model_api.save_key(KEY)
        self.assertEqual(model_api.stopped(self.NOW)["why"], "cap")
        self.assertEqual(json.loads(spend.read_text())["months"]["2026-10"]["calls"], 7)

    def test_a_busy_hour_and_the_fake_leave_nothing_behind(self):
        with self.assertRaises(model_api.ModelError):
            model_api.call("s", "u", transport=Recorder((529, {}, b"{}")), now=self.NOW)
        self.assertIsNone(model_api.stopped(self.NOW))
        self.refused()
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        model_api.call("s", "u")
        self.assertEqual(model_api.stopped(self.NOW)["why"], "key")


class ModelsCase(Base):
    def test_list_models_prices_from_the_rate_table_and_pages(self):
        model_api.save_key(KEY)
        t = Recorder((200, {}, json.dumps({"data": [{"id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"}],
                                           "has_more": True, "last_id": "claude-sonnet-5-5"}).encode()),
                     (200, {}, json.dumps({"data": [{"id": "claude-zzz-1", "display_name": "Z"}], "has_more": False}).encode()))
        ms = model_api.list_models(transport=t)
        self.assertEqual(ms, [{"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5", "in": 2.0, "out": 10.0},
                              {"id": "claude-zzz-1", "name": "Z", "in": None, "out": None}])
        self.assertEqual(t.requests[0]["method"], "GET")
        self.assertIn("/v1/models", t.requests[0]["url"])
        self.assertIn("after_id=claude-sonnet-5-5", t.requests[1]["url"])
        self.assertEqual(model_api.cached_models(), ms)
        self.assertNotIn(KEY, json.dumps(ms))

    def test_a_refused_key_on_the_models_list(self):
        with self.assertRaisesRegex(model_api.ModelError, r"the key was refused \(401\)"):
            model_api.list_models(KEY, transport=Recorder((401, {}, b"{}")))
        with self.assertRaisesRegex(model_api.ModelError, "no key"):
            model_api.list_models(transport=must_not_send)

    def test_the_model_defaults_to_sonnet_and_must_have_a_price(self):
        self.assertEqual(model_api.get_model(), "claude-sonnet-5-6")
        model_api.set_model("claude-haiku-5-5")
        self.assertEqual(model_api.get_model(), "claude-haiku-5-5")
        for bad in ("gpt-4o", "", "claude sonnet"):
            with self.assertRaises(ValueError):
                model_api.set_model(bad)
        self.assertEqual(model_api.price("claude-opus-5-5")["in"], 4.0)
        self.assertIsNone(model_api.price("llama-3"))


class FakeCase(Base):
    def test_the_fake_answers_schema_shaped_json_at_zero_with_no_key(self):
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        schema = {"type": "object", "properties": {"t": {"type": "string"}, "by": {"type": "string", "enum": ["you", "claude"]},
                                                   "xs": {"type": "array", "items": {"type": "string"}}}}
        r = model_api.call("s", "u", schema=schema)
        self.assertEqual(r["json"], {"t": "fake t", "by": "you", "xs": ["fake xs"]})
        self.assertEqual(r["cost_usd"], 0.0)
        self.assertEqual(model_api.call("s", "u")["text"], "Fake reply.")
        self.assertFalse((self.dir / "anthropic-spend.json").exists())
        self.assertFalse((self.dir / "anthropic.key").exists())
        self.assertEqual([m["id"] for m in model_api.list_models()][0], "claude-sonnet-5-6")

    def test_a_callers_fake_reply_writes_the_fake_text_and_is_used_only_by_the_fake(self):
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        seen = []
        schema = {"type": "object", "properties": {"lines": {"type": "array", "items": {"type": "string"}}}}

        def mine(req):
            seen.append(req)
            return json.dumps({"lines": ["one", "two"]})
        r = model_api.call("s", "the user part", schema=schema, effort="medium", fake_reply=mine)
        self.assertEqual((r["json"], r["cost_usd"]), ({"lines": ["one", "two"]}, 0.0))
        self.assertEqual(seen[0]["messages"][0]["content"], "the user part")
        self.assertEqual(seen[0]["output_config"]["effort"], "medium")
        self.assertFalse((self.dir / "anthropic-spend.json").exists())
        os.environ.pop("QUORUM_MODEL_FAKE")
        model_api.save_key(KEY)
        t = Recorder(reply(json.dumps({"lines": ["real"]})))
        r = model_api.call("s", "u", schema=schema, transport=t, fake_reply=must_not_send)
        self.assertEqual(r["json"], {"lines": ["real"]})

    def test_an_in_process_caller_can_ask_for_the_fake_without_the_env(self):
        # Radio Studio's fake mode (Terms' explain runs in the server's own process: no env to set per request).
        schema = {"type": "object", "properties": {"simple": {"type": "string"}}}
        r = model_api.call("s", "u", schema=schema, fake=True, transport=must_not_send)
        self.assertEqual((r["json"], r["cost_usd"]), ({"simple": "fake simple"}, 0.0))
        r = model_api.call("s", "u", schema=schema, fake=True, fake_reply=lambda req: json.dumps({"simple": "mine"}))
        self.assertEqual(r["json"], {"simple": "mine"})
        self.assertFalse((self.dir / "anthropic-spend.json").exists())
        self.assertFalse((self.dir / "anthropic.key").exists())
        os.environ["QUORUM_MODEL_FAKE"] = "1"                    # fake=False is the real door, even under the env
        with self.assertRaises(model_api.ModelError):
            model_api.call("s", "u", schema=schema, fake=False, transport=must_not_send)      # no key: nothing sent


class FakeApiCase(Base):
    """QUORUM_MODEL_FAKE_API: the failure walk's scripted API. Under the fake only, the whole real door (the key on
    file, the cap, the ledger, urllib) runs against an address on this machine."""

    def scripted(self, answer):
        api = LocalApi(answer)
        self.addCleanup(api.close)
        os.environ["QUORUM_MODEL_FAKE_API"] = api.url
        return api

    def test_under_the_fake_the_real_door_runs_against_the_scripted_api(self):
        _s, _h, body = reply("fine", usage={"input_tokens": 1000, "output_tokens": 100})
        api = self.scripted(answers(200, body))
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        with self.assertRaisesRegex(model_api.ModelError, "no key"):
            model_api.call("s", "u")
        self.assertEqual(api.seen, [])
        model_api.save_key(KEY)
        self.assertEqual(model_api.call("s", "u")["text"], "fine")
        self.assertEqual([(m, p, k) for m, p, k, _b in api.seen], [("POST", "/v1/messages", KEY)])
        self.assertEqual(model_api.spend_month()["calls"], 1)
        self.assertEqual(model_api.call("s", "u", fake=True, transport=must_not_send)["text"], "fine")   # the web server's way
        (self.dir / "anthropic-spend.json").write_text(json.dumps({"months": {model_api.month_of(): {"usd": 39.9999, "calls": 7}}}))
        with self.assertRaises(model_api.CapReached):
            model_api.call("s", "u")
        self.assertEqual(len(api.seen), 2)

    def test_the_models_list_asks_the_scripted_api_too(self):
        api = self.scripted(answers(401, b"{}"))
        model_api.save_key(KEY)
        for kw in ({"transport": model_api.fake_door()}, {}):
            os.environ["QUORUM_MODEL_FAKE"] = "1"
            with self.assertRaisesRegex(model_api.ModelError, "refused"):
                model_api.list_models(**kw)
        self.assertEqual([p.split("?")[0] for _m, p, _k, _b in api.seen], ["/v1/models"] * 2)

    def test_without_the_fake_it_changes_nothing(self):
        os.environ["QUORUM_MODEL_FAKE_API"] = "http://127.0.0.1:9"
        model_api.save_key(KEY)
        t = Recorder(reply("fine"))
        keep, model_api.http_transport = model_api.http_transport, t
        try:
            self.assertEqual(model_api.call("s", "u")["text"], "fine")
        finally:
            model_api.http_transport = keep
        self.assertEqual(t.requests[0]["url"], "https://api.anthropic.com/v1/messages")

    def test_only_this_machine_and_only_with_its_own_config_folder(self):
        os.environ["QUORUM_MODEL_FAKE"] = "1"
        model_api.save_key(KEY)
        for bad in ("https://api.example.com", "http://127.0.0.1:80.example.com", "http://127.0.0.1:4801/x", "http://localhost:4801"):
            os.environ["QUORUM_MODEL_FAKE_API"] = bad
            with self.assertRaisesRegex(model_api.ModelError, "QUORUM_MODEL_FAKE_API"):
                model_api.call("s", "u")
        os.environ["QUORUM_MODEL_FAKE_API"] = "http://127.0.0.1:9"
        os.environ.pop("QUORUM_CONFIG_DIR")          # the owner's own key is never sent there
        with self.assertRaisesRegex(model_api.ModelError, "QUORUM_CONFIG_DIR"):
            model_api.call("s", "u")


if __name__ == "__main__":
    unittest.main()
