#!/usr/bin/env python3
"""Radio Studio's API (QR-22): Python stdlib, 127.0.0.1 only, one port for the API
and the built React app (radio-web/dist).

  python3 scripts/radio_web.py [--port 4747] [--fake]

Episodes come from the per-host store (radio_store), projects from the vault
(radio_projects), stories from scripts/story.py (#133), a project's terms from
scripts/terms.py (#139: looked up $0, listed in the store, explained in one
short call), a project's last 7 days from scripts/trend.py (#140: the days $0, the
week told in one synchronous call), the key, model and spend from scripts/model_api.py
(#131, #135; the key is never returned). A recap runs
`radio.py <project> --events` and a story refresh `story.py refresh <project>
--events` as a child process, one job at a time; their JSON lines are relayed
over SSE. Started and stopped by `quorum web start|stop` (scripts/web_ctl.py);
never a login item.
"""
import argparse
import json
import mimetypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import model_api  # noqa: E402
import radio  # noqa: E402
import radio_common  # noqa: E402
import radio_projects  # noqa: E402
import radio_store  # noqa: E402
import story  # noqa: E402
import terms  # noqa: E402
import trend  # noqa: E402

DIST = REPO / "radio-web" / "dist"
DEFAULT_PORT = 4747
DEV_PORT = 5173
JOB_KEEP = 50
# What leaves the Mac (#135): the condensed transcript (story.py's limits) and the added lines of the vault notes.
SENT_LINE = ("Story and Recap send these to Anthropic, on this key: your prompts, Claude's replies, the names of the tools it "
             "used with their short arguments and the first 200 characters of each tool's output, subagents' reports, "
             "and the lines added to the vault notes a session wrote. A term's Simple / More detail sends the passage "
             "that defines it and the lines of up to three notes that use it. Trend's Tell the week sends the week's kept "
             "stories: their big pictures, decisions, note titles and open items. Source code and whole files are not sent.")


class HttpError(Exception):
    def __init__(self, code, msg, **extra):
        super().__init__(msg)
        self.code, self.extra = code, extra


def voice_ready():
    """The sidecar, its pinned weights' package and ffmpeg: what an MP3 needs."""
    return bool(shutil.which("node") and shutil.which("ffmpeg")
                and (REPO / "radio-voice" / "node_modules" / "kokoro-js").is_dir())


class Job:
    def __init__(self, kind, project, argv, env):
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.project = kind, project
        self.events, self.cond = [], threading.Condition()
        self.episode, self.code, self.stderr = None, None, []
        self.started = time.time()
        self.proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                     start_new_session=True)
        threading.Thread(target=self._read_err, daemon=True).start()
        threading.Thread(target=self._read_out, daemon=True).start()

    def push(self, ev):
        with self.cond:
            self.events.append(ev)
            self.cond.notify_all()

    def _read_err(self):
        for line in self.proc.stderr:
            self.stderr = (self.stderr + [line.rstrip()])[-40:]
        self.proc.stderr.close()

    def _read_out(self):
        for line in self.proc.stdout:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("event") == "started":
                self.episode = ev.get("id")
            self.push(ev)
        self.proc.stdout.close()
        self.code = self.proc.wait()
        if self.code != 0 and not any(e.get("event") == "error" for e in self.events):
            self.push({"event": "error", "message": "\n".join(self.stderr[-6:]) or "exit %d" % self.code})
        self.push({"event": "exit", "code": self.code})

    @property
    def done(self):
        return self.code is not None and self.events and self.events[-1].get("event") == "exit"

    def cancel(self):
        if self.code is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def view(self):
        return {"id": self.id, "kind": self.kind, "project": self.project, "episode": self.episode,
                "done": bool(self.done), "code": self.code, "events": len(self.events),
                "started": datetime.fromtimestamp(self.started, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


class App:
    def __init__(self, vault, store_root=None, roots=None, fake=False, voice=None, env=None, dist=DIST,
                 cast_path=radio.CAST_FILE, lock_path=radio.LOCK_FILE, commit_cast=True, roles_dir=None):
        """env: what the child jobs run with (and HOME / QUORUM_RADIO_NOW for the in-process story read)."""
        self.vault = Path(vault)
        self.env = dict(os.environ, **(env or {}))
        # the sweep runs on the same clock the episodes are made with
        self.store = radio_store.Store(store_root, now=self.env.get("QUORUM_RADIO_NOW"))
        self.roots = roots or radio_common._roots()
        self.fake = fake
        self.voice = voice_ready() if voice is None else voice
        self.env.setdefault("QUORUM_RADIO_STORE", str(self.store.root))
        self.env.setdefault("QUORUM_VAULT", str(self.vault))
        self.dist = Path(dist)
        self.cast_path, self.lock_path, self.commit_cast = Path(cast_path), Path(lock_path), commit_cast
        self.roles_dir = Path(roles_dir or radio.ROLES_DIR)
        self.jobs, self.lock = {}, threading.Lock()

    # ── projects ────────────────────────────────────────────────────────────
    def projects(self):
        return [dict(cfg, id=pid) for pid, cfg in radio_projects.load(self.vault).items()]

    # ── roles and feedback (the tuning loop) ────────────────────────────────
    def _speaker_of(self, eid, target, n):
        sc = self.store.script(eid) or {}
        rows = (sc.get("room") or {}).get("turns", []) if target == "turn" else sc.get("lines", [])
        row = next((x for x in rows if x.get("n", x.get("i")) == n), None)
        if not row or row["speaker"] == radio.HOST and target == "turn" and row.get("kind") != "close":
            return None, None
        return row["speaker"], row["text"]

    def add_feedback(self, eid, body):
        if body.get("target") != "line":
            raise HttpError(400, "feedback is on a recap line (target: line); room turns went with Brainstorm (#132)")
        try:
            n = int(body.get("n"))
        except (TypeError, ValueError):
            raise HttpError(400, "n must be a line number")
        speaker, _ = self._speaker_of(eid, "line", n)
        if not speaker:
            raise HttpError(400, "no such line %s in this episode" % body.get("n"))
        if (self.store.script(eid) or {}).get("format") == "script":
            # #137: one call writes the whole script, shaped by the host role's `## Recap` section alone, so a vote
            # on any of its lines is the host's to tune (an older episode's votes stay with their speakers).
            speaker = radio.HOST
        try:
            return self.store.add_feedback(eid, dict(body, n=n, speaker=speaker))
        except ValueError as e:
            raise HttpError(400, str(e))

    def roles(self):
        counts = {}
        for m in self.store.list():
            for f in self.store.feedback(m["id"]):
                c = counts.setdefault(f["speaker"], {"up": 0, "down": 0})
                c[f["vote"]] += 1
        return [{"id": d["id"], "name": d["name"], "voice": d["voice"], "recap": d["recap"],
                 "question": d["reads"].get("question") or None, "has_role": (self.roles_dir / ("%s.md" % d["id"])).exists(),
                 **counts.get(d["id"], {"up": 0, "down": 0})}
                for d in radio.load_cast(self.cast_path, self.lock_path)]

    def role(self, sid):
        if sid not in {d["id"] for d in radio.load_cast(self.cast_path, self.lock_path)}:
            raise HttpError(404, "no specialty %s" % sid)
        p = self.roles_dir / ("%s.md" % sid)
        fb = []
        for m in self.store.list():
            for f in self.store.feedback(m["id"]):
                if f["speaker"] == sid:
                    _, text = self._speaker_of(m["id"], f["target"], f["n"])   # old room-turn votes stay readable
                    fb.append(dict(f, episode=m["id"], title=m.get("title"), kind=m["kind"], excerpt=(text or "")[:600]))
        fb.sort(key=lambda x: x["at"], reverse=True)
        return {"id": sid, "text": p.read_text() if p.exists() else "", "path": str(p), "feedback": fb}

    def save_role(self, sid, text):
        self.role(sid)
        text = (text or "").strip()
        if len(text) < 20:
            raise HttpError(400, "a role needs some text")
        p = self.roles_dir / ("%s.md" % sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text + "\n")
        committed = None
        if self.commit_cast:
            rel = str(p.relative_to(REPO))
            subprocess.run(["git", "-C", str(REPO), "add", "--", rel], capture_output=True)
            c = subprocess.run(["git", "-C", str(REPO), "commit", "-q", "-m", "radio: tune the %s role" % sid, "--", rel],
                               capture_output=True, text=True)
            if c.returncode == 0:
                committed = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                                           capture_output=True, text=True).stdout.strip()
        return dict(self.role(sid), committed=committed)

    # ── stories (#133) ──────────────────────────────────────────────────────
    def now(self):
        v = self.env.get("QUORUM_RADIO_NOW")
        return radio_common.parse_when(v) if v else datetime.now(timezone.utc)

    def _active(self, pid):
        projects = radio_projects.load(self.vault)
        if pid not in projects:
            raise HttpError(400, "unknown project %r" % pid)
        if not projects[pid]["active"]:
            raise HttpError(400, "%s is inactive" % pid)
        return projects

    def stories(self, pid, day=None):
        """Today's story of the project; with `day`, an earlier kept day, read only (#151)."""
        projects = self._active(pid)
        try:
            v = story.project_story(pid, projects, self.vault, store_root=self.store.root, now=self.now(),
                                    roots=self.roots, home=self.env.get("HOME"), day=day)
        except ValueError as e:
            raise HttpError(400, str(e))
        sp = model_api.spend_month(self.now())
        v["spend"] = {"month": sp["month"], "usd": sp["usd"], "cap_usd": sp["cap_usd"]}
        v["agent"] = {"present": model_api.key_status()["present"]}
        return v

    def stories_overview(self):
        """What Story's tiles draw (#149): each active project's 14 kept days and today's sessions ($0)."""
        return story.overview(radio_projects.load(self.vault), self.vault, store_root=self.store.root, now=self.now(),
                              roots=self.roots, home=self.env.get("HOME"))

    def refresh(self, body):
        pid = body.get("project")
        self._active(pid)
        argv = [sys.executable, str(HERE / "story.py"), "refresh", pid]
        sid = body.get("session")
        if sid is not None:
            if not isinstance(sid, str) or not story.SESSION_ID.match(sid):
                raise HttpError(400, "not a session id: %r" % sid)
            argv += ["--session", sid]
        return self._start("story", pid, argv + ["--events"] + (["--fake"] if self.fake else []))

    # ── terms (#139): a project's ids, looked up ($0), listed, explained ──
    def _term_body(self, body):
        pid = body.get("project")
        projects = self._active(pid)
        term = body.get("term")
        if not isinstance(term, str):
            raise HttpError(400, "a term is needed")
        return pid, projects, term

    def term_list(self, pid):
        self._active(pid)
        return terms.list_terms(pid, self.store.root)

    def term_lookup(self, body):
        pid, projects, term = self._term_body(body)
        try:
            return terms.lookup(pid, term, self.vault, projects)
        except ValueError as e:
            raise HttpError(400, str(e))

    def term_add(self, body):
        pid, projects, term = self._term_body(body)
        try:
            return terms.add(pid, term, self.vault, self.store.root, projects, now=self.now())
        except ValueError as e:
            raise HttpError(400, str(e))

    def term_explain(self, body):
        """One short call, synchronous; $0 when what it would read is what the kept explanation read."""
        pid, projects, term = self._term_body(body)
        try:
            return terms.explain(pid, term, self.vault, self.store.root, projects, transport=self._transport(),
                                 fake=True if self.fake else None, now=self.now())
        except KeyError:
            raise HttpError(404, "%s is not on %s's terms: add it first" % (term.strip(), projects[pid]["name"]))
        except ValueError as e:
            raise HttpError(400, str(e))
        except model_api.CapReached as e:
            raise HttpError(402, str(e))
        except model_api.ModelError as e:
            raise HttpError(502, model_api._scrub(e))

    def term_remove(self, pid, term):
        self._active(pid)
        try:
            return terms.remove(pid, term, self.store.root)
        except ValueError as e:
            raise HttpError(400, str(e))
        except KeyError:
            raise HttpError(404, "%s is not on %s's terms" % (term, pid))

    # ── trend (#140): the last 7 days ($0), the week told in one call ─────
    def trend(self, pid):
        projects = self._active(pid)
        return trend.trend_view(pid, projects, self.vault, store_root=self.store.root, now=self.now(), roots=self.roots,
                                home=self.env.get("HOME"))

    def trend_tell(self, body):
        """One call, synchronous (the server is threaded); $0 when no story changed since the last telling."""
        pid = body.get("project")
        projects = self._active(pid)
        try:
            return trend.tell_trend(pid, projects, self.vault, store_root=self.store.root, now=self.now(), roots=self.roots,
                                    home=self.env.get("HOME"), transport=self._transport(),
                                    fake=True if self.fake else None)
        except trend.NothingToTell as e:
            raise HttpError(400, str(e))
        except model_api.CapReached as e:
            raise HttpError(402, str(e))
        except model_api.ModelError as e:
            raise HttpError(502, model_api._scrub(e))

    # ── the agent (#135): key, model, spend; the key never leaves ─────────────
    def _transport(self):
        return model_api.fake_transport if self.fake else None

    def agent(self):
        k = model_api.key_status()
        model = model_api.get_model()
        models = [m for m in model_api.cached_models() if isinstance(m, dict) and m.get("id")]
        if model not in [m["id"] for m in models]:
            p = model_api.price(model)
            models.append({"id": model, "name": model, "in": p["in"] if p else None, "out": p["out"] if p else None})
        return {"key": {"present": k["present"], "tail": k["tail"], "mode_ok": k["mode_ok"], "problem": k.get("problem")}, "model": model,
                "models": models, "spend": model_api.spend_month(self.now()), "sent_line": SENT_LINE}

    def agent_check(self, body):
        key = body.get("key")
        if key is not None and not model_api.KEY_RE.match(str(key).strip()):
            raise HttpError(400, "that is not an Anthropic API key (it starts with sk-ant-, no spaces)")
        if key is None and not model_api.key_status()["present"]:
            raise HttpError(400, "no key on file: paste one first")
        try:
            models = model_api.list_models(str(key).strip() if key else None, transport=self._transport())
        except model_api.ModelError as e:
            raise HttpError(400, model_api._scrub(e, key))
        return {"ok": True, "models": models}

    def agent_put(self, body):
        key, model = body.get("key"), body.get("model")
        if key is None and model is None:
            raise HttpError(400, "send a key, a model, or both")
        if key is not None and not model_api.KEY_RE.match(str(key).strip()):
            raise HttpError(400, "that is not an Anthropic API key (it starts with sk-ant-, no spaces)")
        if model is not None:
            m = str(model).strip()
            known = [x.get("id") for x in model_api.cached_models() if isinstance(x, dict)]
            if not model_api.MODEL_RE.match(m) or model_api.price(m) is None or (known and m not in known
                                                                                and m != model_api.get_model()):
                raise HttpError(400, "unknown model %r" % m)
        try:
            if key is not None:
                model_api.save_key(key)
            if model is not None:
                model_api.set_model(model)
        except ValueError as e:
            raise HttpError(400, str(e))
        return self.agent()

    def agent_remove_key(self):
        model_api.remove_key()
        return self.agent()

    # ── jobs: a recap or a story refresh, one at a time ─────────────────────
    def _start(self, kind, pid, argv):
        with self.lock:
            if any(not j.done for j in self.jobs.values()):
                raise HttpError(409, "a job is already running (a recap or a story refresh); wait for it or cancel it")
            job = Job(kind, pid, argv, self.env)
            self.jobs[job.id] = job
            for old in sorted(self.jobs.values(), key=lambda j: j.started)[:-JOB_KEEP]:
                self.jobs.pop(old.id, None)
        return job

    def generate(self, body):
        """A recap of today (#136): {project}. A `with` (the Operator's invite, removed with #137: what waits on Sang is
        always in the script) is ignored, so an old browser tab that still sends it is not refused."""
        if body.get("kind") not in (None, "recap"):
            raise HttpError(400, "only a recap is made here (Brainstorm was removed, #132)")
        if body.get("range") not in (None, "today") or body.get("question") is not None:
            raise HttpError(400, "Today only: a recap covers today (ranges, dates and questions were removed, #136)")
        pid = body.get("project")
        self._active(pid)
        argv = [sys.executable, str(HERE / "radio.py"), pid]
        argv += ["--events"] + (["--fake"] if self.fake else []) + ([] if self.voice else ["--no-voice"])
        return self._start("recap", pid, argv)

    def job(self, jid):
        j = self.jobs.get(jid)
        if not j:
            raise HttpError(404, "no job %s" % jid)
        return j


def _allowed_hosts(port):
    return {"127.0.0.1:%d" % port, "localhost:%d" % port, "127.0.0.1", "localhost"}


class Handler(BaseHTTPRequestHandler):
    server_version = "QuorumRadio/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if os.environ.get("QUORUM_WEB_QUIET") != "1":
            sys.stderr.write("%s %s\n" % (datetime.now().strftime("%H:%M:%S"), fmt % args))

    @property
    def app(self):
        return self.server.app

    # ── plumbing ────────────────────────────────────────────────────────────
    def _send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if ctype.startswith("application/json") else "no-cache")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if not n:
            return {}
        try:
            o = json.loads(self.rfile.read(n))
        except ValueError:
            raise HttpError(400, "the body is not JSON")
        if not isinstance(o, dict):
            raise HttpError(400, "the body must be a JSON object")
        return o

    def _guard(self):
        """127.0.0.1 only, and no other site may drive it: the Host must be ours (no DNS
        rebinding) and an Origin, when sent, must be this server or the Vite dev server."""
        port = self.server.server_address[1]
        if (self.headers.get("Host") or "") not in _allowed_hosts(port):
            raise HttpError(403, "foreign Host")
        origin = self.headers.get("Origin")
        if origin and origin not in {"http://%s" % h for h in _allowed_hosts(port) if ":" in h} | {
                "http://localhost:%d" % DEV_PORT, "http://127.0.0.1:%d" % DEV_PORT}:
            raise HttpError(403, "foreign Origin")

    def _dispatch(self):
        try:
            self._guard()
            u = urlparse(self.path)
            if u.path.startswith("/api/"):
                return self._api(u)
            if self.command not in ("GET", "HEAD"):
                raise HttpError(405, "method not allowed")
            return self._static(unquote(u.path))
        except HttpError as e:
            self._send(e.code, dict({"error": str(e)}, **e.extra))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001 — the server keeps serving; the error goes to the client and the log
            self.log_message("ERROR %s: %r", self.path, e)
            try:
                self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})
            except OSError:
                pass

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _dispatch

    # ── static ──────────────────────────────────────────────────────────────
    def _static(self, path):
        dist = self.app.dist.resolve()
        if not (dist / "index.html").exists():
            return self._send(503, "<!doctype html><meta charset=utf-8><title>Radio</title><p>The Radio web app is not "
                                   "built: run <code>quorum web start</code>.", "text/html; charset=utf-8")
        rel = path.lstrip("/")
        f = (dist / rel).resolve() if rel else dist / "index.html"
        if dist not in f.parents and f != dist / "index.html":
            raise HttpError(404, "not found")
        if not f.is_file():
            if rel.startswith("assets/") or "." in rel.rsplit("/", 1)[-1]:
                raise HttpError(404, "not found")
            f = dist / "index.html"   # the app's own routes
        ctype = mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        cache = {"Cache-Control": "public, max-age=31536000, immutable"} if rel.startswith("assets/") else {}
        self._send(200, f.read_bytes(), ctype, cache)

    # ── the API ─────────────────────────────────────────────────────────────
    def _api(self, u):
        parts = [unquote(p) for p in u.path.split("/")[2:] if p]
        m, a = self.command, self.app
        q = parse_qs(u.query)
        if parts == ["health"] and m == "GET":
            return self._send(200, {"ok": True, "fake": a.fake, "voice": a.voice,
                                    "agent": {"present": model_api.key_status()["present"]},
                                    "vault": str(a.vault), "store": str(a.store.root),
                                    "running": [j.view() for j in a.jobs.values() if not j.done]})
        if parts[:1] == ["projects"]:
            return self._projects(parts[1:], m)
        if parts == ["stories"] and m == "GET":
            return self._send(200, a.stories((q.get("project") or [None])[0], (q.get("day") or [None])[0]))
        if parts == ["stories", "overview"] and m == "GET":
            return self._send(200, a.stories_overview())
        if parts == ["stories", "refresh"] and m == "POST":
            return self._send(202, {"job": a.refresh(self._json_body()).id})
        if parts[:1] == ["terms"]:
            return self._terms(parts[1:], m, q)
        if parts == ["trend"] and m == "GET":
            return self._send(200, a.trend((q.get("project") or [None])[0]))
        if parts == ["trend"] and m == "POST":
            return self._send(200, a.trend_tell(self._json_body()))
        if parts == ["agent"] and m == "GET":
            return self._send(200, a.agent())
        if parts == ["agent"] and m == "PUT":
            return self._send(200, a.agent_put(self._json_body()))
        if parts == ["agent", "check"] and m == "POST":
            return self._send(200, a.agent_check(self._json_body()))
        if parts == ["agent", "key"] and m == "DELETE":
            return self._send(200, a.agent_remove_key())
        if parts[:1] == ["episodes"] and len(parts) >= 3 and parts[2] == "feedback":
            if len(parts) == 3 and m == "GET":
                try:
                    return self._send(200, {"feedback": a.store.feedback(parts[1])})
                except KeyError:
                    raise HttpError(404, "no episode %s" % parts[1])
            if len(parts) == 3 and m == "POST":
                try:
                    return self._send(200, a.add_feedback(parts[1], self._json_body()))
                except KeyError:
                    raise HttpError(404, "no episode %s" % parts[1])
            if len(parts) == 4 and m == "DELETE":
                try:
                    a.store.remove_feedback(parts[1], parts[3])
                except KeyError:
                    raise HttpError(404, "no episode %s" % parts[1])
                return self._send(200, {"deleted": parts[3]})
        if parts[:1] == ["episodes"]:
            return self._episodes(parts[1:], m, q)
        if parts == ["roles"] and m == "GET":
            return self._send(200, {"roles": a.roles()})
        if len(parts) == 2 and parts[0] == "roles":
            if m == "GET":
                return self._send(200, a.role(parts[1]))
            if m == "PUT":
                return self._send(200, a.save_role(parts[1], self._json_body().get("text")))
        if parts == ["generate"] and m == "POST":
            job = a.generate(self._json_body())
            return self._send(202, {"job": job.id})
        if parts == ["jobs"] and m == "GET":
            return self._send(200, {"jobs": [j.view() for j in sorted(a.jobs.values(), key=lambda j: -j.started)]})
        if len(parts) == 3 and parts[0] == "jobs" and parts[2] == "events" and m == "GET":
            return self._sse(a.job(parts[1]))
        if len(parts) == 3 and parts[0] == "jobs" and parts[2] == "cancel" and m == "POST":
            j = a.job(parts[1])
            j.cancel()
            for _ in range(50):
                if j.done:
                    break
                time.sleep(0.1)
            if j.episode:
                try:
                    a.store.delete(j.episode)
                except KeyError:
                    pass
            return self._send(200, j.view())
        raise HttpError(404, "no such API: %s %s" % (m, u.path))

    def _projects(self, rest, m):
        a = self.app
        try:
            if not rest and m == "GET":
                return self._send(200, {"projects": a.projects()})
            if rest == ["candidates"] and m == "GET":
                return self._send(200, {"repos": radio_projects.candidates(a.vault, a.roots),
                                        "folders": radio_projects.free_folders(a.vault)})
            if rest == ["derive"] and m == "POST":
                body = self._json_body()
                if not (body.get("repo") or body.get("folder")):
                    raise HttpError(400, "derive takes a repo or a folder")
                if body.get("folder") and not radio_projects._safe(body["folder"]):
                    raise HttpError(400, "not a vault folder")
                d = radio_projects.derive(a.vault, a.roots, repo=body.get("repo"), folder=body.get("folder"))
                d["check"] = radio_projects.check(d["spec"], a.vault, a.roots, existing=radio_projects.load(a.vault))
                return self._send(200, d)
            if rest == ["check"] and m == "POST":
                body = self._json_body()
                editing = body.pop("editing", None)   # an edit is never in conflict with itself
                others = {k: v for k, v in radio_projects.load(a.vault).items() if k != editing}
                return self._send(200, radio_projects.check(body, a.vault, a.roots, existing=others))
            if not rest and m == "POST":
                return self._send(200, radio_projects.add(a.vault, self._json_body(), a.roots))
            if len(rest) == 1 and m == "PATCH":
                body = self._json_body()
                if set(body) == {"active"}:
                    r = radio_projects.set_active(a.vault, rest[0], body["active"])
                else:
                    r = radio_projects.update(a.vault, rest[0], body, a.roots)
                return self._send(200, r)
        except radio_projects.ProjectsError as e:
            raise HttpError(400, str(e), errors=e.errors)
        except KeyError as e:
            raise HttpError(404, "no project %s" % e)
        raise HttpError(404, "no such API")

    def _terms(self, rest, m, q):
        a = self.app
        if not rest and m == "GET":
            return self._send(200, a.term_list((q.get("project") or [None])[0]))
        if not rest and m == "POST":
            return self._send(200, a.term_add(self._json_body()))
        if rest == ["lookup"] and m == "POST":
            return self._send(200, a.term_lookup(self._json_body()))
        if rest == ["explain"] and m == "POST":
            return self._send(200, a.term_explain(self._json_body()))
        if len(rest) >= 2 and m == "DELETE":          # a term with a slash (Notes/34) may come unescaped
            return self._send(200, a.term_remove(rest[0], "/".join(rest[1:])))
        raise HttpError(404, "no such API")

    def _episodes(self, rest, m, q):
        st = self.app.store
        try:
            if not rest and m == "GET":
                eps = st.list()
                for k in ("project", "kind"):
                    if q.get(k):
                        eps = [e for e in eps if e.get(k) == q[k][0]]
                return self._send(200, {"episodes": eps})
            if len(rest) == 1 and m == "GET":
                meta = next((e for e in st.list(sweep=False) if e["id"] == rest[0]), None) or st.meta(rest[0])
                return self._send(200, {"meta": meta, "script": st.script(rest[0])})
            if len(rest) == 1 and m == "DELETE":
                st.delete(rest[0])
                return self._send(200, {"deleted": rest[0]})
            if rest[1:] == ["keep"] and m == "POST":
                return self._send(200, st.keep(rest[0], bool(self._json_body().get("kept", True))))
            if rest[1:] == ["script.md"] and m == "GET":
                md = st.script_md(rest[0])
                if md is None:
                    raise HttpError(404, "no script yet")
                h = {"Content-Disposition": 'attachment; filename="%s.md"' % rest[0]} if q.get("download") else {}
                return self._send(200, md, "text/markdown; charset=utf-8", h)
            if rest[1:] == ["audio"] and m in ("GET", "HEAD"):
                return self._audio(st, rest[0])
        except KeyError:
            raise HttpError(404, "no episode %s" % rest[0])
        raise HttpError(404, "no such API")

    def _audio(self, st, eid):
        p = st.audio(eid)
        if not p:
            raise HttpError(404, "no audio for %s" % eid)
        size = p.stat().st_size
        rng = self.headers.get("Range")
        base = {"Accept-Ranges": "bytes"}
        if not rng:
            return self._send(200, p.read_bytes(), "audio/mpeg", base)
        mm = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
        if not mm or (not mm.group(1) and not mm.group(2)):
            raise HttpError(416, "bad range")
        if mm.group(1):
            start = int(mm.group(1))
            end = min(int(mm.group(2)), size - 1) if mm.group(2) else size - 1
        else:
            start, end = max(0, size - int(mm.group(2))), size - 1
        if start >= size or end < start:
            self.send_response(416)
            self.send_header("Content-Range", "bytes */%d" % size)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        with open(p, "rb") as f:
            f.seek(start)
            body = f.read(end - start + 1)
        self._send(206, body, "audio/mpeg", dict(base, **{"Content-Range": "bytes %d-%d/%d" % (start, end, size)}))

    def _sse(self, job):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        sent = 0
        while True:
            with job.cond:
                if sent >= len(job.events) and not job.done:
                    job.cond.wait(timeout=15)
                batch = job.events[sent:]
            try:
                if batch:
                    for ev in batch:
                        self.wfile.write(("data: %s\n\n" % json.dumps(ev, ensure_ascii=False)).encode())
                    sent += len(batch)
                else:
                    self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return
            if job.done and sent >= len(job.events):
                return


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(app, host="127.0.0.1", port=DEFAULT_PORT):
    if host not in ("127.0.0.1", "localhost"):
        raise SystemExit("Radio's web binds 127.0.0.1 only (QR-22)")
    s = Server((host, port), Handler)
    s.app = app
    return s


def main(argv):
    ap = argparse.ArgumentParser(prog="radio_web", description="Radio Studio's API + the built web app, on 127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("QUORUM_WEB_PORT") or DEFAULT_PORT))
    ap.add_argument("--fake", action="store_true", help="generate with the fake model and the fake voice (no calls)")
    o = ap.parse_args(argv)
    fake = o.fake or os.environ.get("QUORUM_RADIO_FAKE") == "1"
    app = App(vault=radio_common._vault(), fake=fake)
    srv = make_server(app, "127.0.0.1", o.port)
    print("Radio Studio on http://127.0.0.1:%d (vault %s, store %s%s)" % (
        o.port, app.vault, app.store.root, ", FAKE model" if fake else ""), flush=True)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown, daemon=True).start())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for j in app.jobs.values():
            j.cancel()
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
