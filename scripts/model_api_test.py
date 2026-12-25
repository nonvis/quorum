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
from http.server import BaseHTTPRequestHandler, HTTPServer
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
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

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
        self.assertEqual(b["model"], "claude-sonnet-5-5")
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
        for model, beta in (("claude-haiku-5-5", False), ("claude-opus-5-5", True), ("claude-fable-5-2", True)):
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

    def test_max_tokens_is_an_error(self):
        with self.assertRaisesRegex(model_api.ModelError, "max_tokens"):
            model_api.call("s", "u", transport=Recorder(reply("half", stop="max_tokens")))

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
        with self.assertRaisesRegex(model_api.ModelError, "HTTP 529: overloaded_error"):
            model_api.call("s", "u", transport=t)
        self.assertEqual(len(t.requests), 3)           # the first try and two retries

    def test_the_key_never_appears_in_an_error(self):
        echo = (400, {}, json.dumps({"type": "error", "error": {"type": "invalid_request_error",
                                                                "message": "bad header x-api-key: %s" % KEY}}).encode())
        with self.assertRaises(model_api.ModelError) as cm:
            model_api.call("s", "u", transport=Recorder(echo))
        self.assertNotIn(KEY, str(cm.exception))
        self.assertIn("invalid_request_error", str(cm.exception))
        with self.assertRaisesRegex(model_api.ModelError, r"^the key was refused \(401\)$"):
            model_api.call("s", "u", transport=Recorder((401, {}, b"{}")))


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
        self.assertEqual(model_api.get_model(), "claude-sonnet-5-5")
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
        self.assertEqual([m["id"] for m in model_api.list_models()][0], "claude-sonnet-5-5")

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
