#!/usr/bin/env node
// Radio Studio's failing states, walked in headless Chrome (make web-walk, after walk.mjs; node 22 or later, no dependency).
//
// walk.mjs holds the healthy pages. This one breaks something and holds what every tab says then: what happened and
// the one thing to do, no spinner that never ends, no error of the page's own; and that nothing told is lost or paid twice.
// It serves the SAMPLE week (scripts/story_sample.py; three sessions with something new) with scripts/radio_web.py --fake,
// where QUORUM_MODEL_FAKE_API points the real door (the key on file, the cap, the ledger, the retries, urllib) at a
// scripted API of its own on 127.0.0.1. Each state starts from the same store and config, and is one check:
//   (healthy)    the control: three sessions told by three calls, the project's day by a fourth, and no line over the tabs
//   (no-key)     no key file: nothing is sent, and each tab says to add one on Agent
//   (refused)    the API answers 401: asked once, not once a session; said by every press, and on every tab until there is a new
//                key, a reload and a day opened from Trend's week included
//   (cap)        the month's cap is reached: refused before a request leaves, with the day it starts over
//   (ledger)     the month's spend cut short on disk: no $0, so nothing leaves; said on every tab before any press, and kept
//   (overloaded) 529 on the second of the three sessions: the other two are told, and the day from them; the next Refresh asks for
//                that one alone, then for the day;
//                a week told before stays as it was, in the store and on the page (so in the four below)
//   (timeout)    the same with no answer in time
//   (not-json)   the second's answer is not JSON      } paid once, not kept, and asked for again:
//   (cut)        the second's answer is cut off       } never read as an empty answer
//   (shape)      the second's answer is another shape }
//   (offline)    no network: nothing arrives, nothing is lost
//   (stopped)    the studio's own server stops while the second is told: the open page, the other tabs, its return, the next Refresh
//   (terms)      the list of terms cut short on disk: the dialog says so, and the next add keeps it beside the new one
//   (broken)     a kept story, an earlier day's and the told week cut short on disk: said on Story and on Trend until each is told
//                again, and never written over; the day's telling cut short too
//   (day-refused) three sessions told by their own Refresh, so the day told before says that a story changed since; then the project's
//                Refresh has the day alone to ask for, and the API answers 401: asked once, said in a check's words, the telling
//                before it byte for byte and still on the page; with a key that works it is told once, and then not again
//   (day-cap)    the same with the month's cap reached: refused before the request leaves
//   (day-busy)   the same with a busy API: the sessions are checked, the day is not told, and the panel says which
//   (morning)    the day after, with no session of its own: two sessions went on after the last telling and stopped before midnight, and one
//                was never checked. Story stands on that day's telling and says so, and offers a Refresh; one press finishes both, tells
//                the third, tells that day again, and a second makes no call. That day told by no one, with a telling before it and with none: the page says so, and one press
//                tells it
// Each check prints its own OK or RED line with its reading. The verdict line is FAULTS GREEN or FAULTS RED and the exit
// code says the same. A host that cannot walk: one line saying so, exit 0. No real store, no real key, no model.
// A console error is one the page makes: an exception or a console.error. Chrome's own "Failed to load resource" line for
// a request the check made fail, or for a server that is gone, is printed with its count and never part of a verdict.
//
//   node radio-web/walk-faults.mjs [--shots <dir>] [--keep]
//     --shots <dir>   save a picture of each state there (the window only)
//     --keep          leave the scratch and print where it is, last
//     CHROME=<path>   the browser to drive (a path that does not exist is an error, not a skip)
import { spawn, spawnSync } from 'node:child_process';
import { appendFileSync, cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, unlinkSync, utimesSync, writeFileSync } from 'node:fs';
import { createServer as createHttp } from 'node:http';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB = dirname(fileURLToPath(import.meta.url));
const REPO = dirname(WEB);
const W = 1440;
const H = 900;
const WAIT_MS = 10000;
const WALK_MS = 300000;
const BUILD_MS = 120000;
const PORTS = 4820; // the first free one from here
const USAGE = 'usage: node radio-web/walk-faults.mjs [--shots <dir>] [--keep]';
const argv = process.argv.slice(2);
let shotsDir = null;
let keep = false;
for (let i = 0; i < argv.length; i += 1) {
  if (argv[i] === '--keep') keep = true;
  else if (argv[i] === '--shots' && argv[i + 1] && !argv[i + 1].startsWith('--')) shotsDir = argv[(i += 1)];
  else {
    console.error(USAGE);
    process.exit(argv[i] === '-h' || argv[i] === '--help' ? 0 : 2);
  }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const say = (s) => console.log(s);

function skip(why) {
  say('web-walk faults: SKIPPED, ' + why);
  process.exit(0);
}

function findChrome() {
  if (process.env.CHROME) return process.env.CHROME;
  const apps = ['Google Chrome', 'Chromium', 'Google Chrome for Testing'].map((n) => '/Applications/' + n + '.app/Contents/MacOS/' + n);
  for (const p of apps) if (existsSync(p)) return p;
  for (const name of ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'])
    for (const dir of (process.env.PATH || '').split(':')) if (dir && existsSync(join(dir, name))) return join(dir, name);
  return null;
}

function run(cmd, args, opts) {
  const p = spawnSync(cmd, args, { encoding: 'utf8', timeout: BUILD_MS, ...opts });
  if (p.status !== 0) throw new Error(cmd.split('/').pop() + ' ' + args[0] + ' failed: ' + String(p.stderr || p.stdout || p.error || '').trim().split('\n').slice(-6).join(' | '));
  return p.stdout;
}

function start(cmd, args, opts) {
  const p = spawn(cmd, args, opts);
  p.on('error', (e) => (p.failed = e.message));
  return p;
}

const alive = (p) => !!p && !p.failed && p.exitCode === null && p.signalCode === null;

function freePort(from) {
  return new Promise((res, rej) => {
    const s = createServer();
    s.once('error', () => (from < PORTS + 10 ? freePort(from + 1).then(res, rej) : rej(new Error('no free port from ' + PORTS))));
    s.listen(from, '127.0.0.1', () => s.close(() => res(from)));
  });
}

async function until(cond, what, ms) {
  const t0 = Date.now();
  for (;;) {
    if (await cond()) return;
    if (Date.now() - t0 > ms) throw new Error('waited ' + ms + ' ms for ' + what);
    await sleep(50);
  }
}

class Cdp {
  constructor(url) {
    this.ws = new WebSocket(url);
    this.n = 0;
    this.pending = new Map();
    this.listeners = [];
    this.ws.addEventListener('message', (m) => {
      const o = JSON.parse(m.data);
      if (!o.id) return this.listeners.forEach((f) => f(o));
      const p = this.pending.get(o.id);
      if (!p) return;
      this.pending.delete(o.id);
      clearTimeout(p.timer);
      if (o.error) p.rej(new Error(p.method + ': ' + o.error.message));
      else p.res(o.result);
    });
  }

  open() {
    return new Promise((res, rej) => {
      this.ws.addEventListener('open', () => res());
      this.ws.addEventListener('error', () => rej(new Error("Chrome's DevTools socket did not open")));
    });
  }

  send(method, params, sessionId) {
    const id = ++this.n;
    return new Promise((res, rej) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        rej(new Error(method + ': no answer from Chrome in 15 s'));
      }, 15000);
      this.pending.set(id, { res, rej, method, timer });
      this.ws.send(JSON.stringify({ id, method, params: params || {}, ...(sessionId ? { sessionId } : {}) }));
    });
  }

  close() {
    for (const p of this.pending.values()) clearTimeout(p.timer);
    try {
      this.ws.close();
    } catch {
      /* already closed */
    }
  }
}

// ── the scripted API ──────────────────────────────────────────────────────────────────────────────────

const NEWS = { 6: 'SAMPLE: send the announcement to the list too', 7: 'also list what stage three needs first', 8: 'why the export button is grey' };

/** A value of a schema's shape, every string saying SAMPLE. */
function shaped(s, name) {
  if (s.enum) return s.enum[0];
  if (s.type === 'object') return Object.fromEntries(Object.entries(s.properties || {}).map(([k, v]) => [k, shaped(v, k)]));
  if (s.type === 'array') return [shaped(s.items || { type: 'string' }, name)];
  return s.type === 'string' ? 'SAMPLE ' + String(name).replace(/_/g, ' ') : 0;
}

/**
 * Answers as `fault` says: every request (all), or only the second of the three sessions with Terms, Trend and the key check
 * (one). `asked` is what arrived, each named 6, 7, 8 (a session), day, term, week or key.
 */
class Api {
  constructor() {
    this.fault = null;
    this.all = false;
    this.asked = [];
    this.held = [];
    this.srv = createHttp((q, r) => {
      let b = '';
      q.on('data', (d) => (b += d));
      q.on('end', () => this.answer(q, r, b ? JSON.parse(b) : null));
    });
  }

  listen(port) {
    this.port = port;
    return new Promise((res, rej) => this.srv.once('error', rej).listen(port, '127.0.0.1', res));
  }

  close() {
    this.srv.closeAllConnections();
    return new Promise((res) => (this.srv.listening ? this.srv.close(() => res()) : res()));
  }

  /** The project's day, with one item resting on the first open line of what was sent. */
  day(text) {
    const ref = (/\[(S\d+\.open\.\d+)\]/.exec(text) || [])[1];
    return { standing: 'SAMPLE: the day as it was told again.', waiting: [{ text: 'SAMPLE: the first thing left open', refs: [ref] }], next: [] };
  }

  answer(q, r, body) {
    const text = body ? body.messages[0].content : '';
    const sid = Object.keys(NEWS).find((k) => text.includes(NEWS[k]));
    const who = !body ? 'key' : /^The project's day: /.test(text) ? 'day' : /^Project: .*\nTerm: /.test(text) ? 'term' : /^Project: /.test(text) ? 'week' : sid || 'other';
    this.asked.push(who);
    const send = (code, o, h) => {
      r.writeHead(code, { 'content-type': 'application/json', ...h });
      r.end(JSON.stringify(o));
    };
    const fault = this.all || !['6', '8', 'other', 'day'].includes(who) ? this.fault : null;
    if (fault === 'hang') return void this.held.push(r);
    if (fault === 401) return send(401, { type: 'error', error: { type: 'authentication_error', message: 'invalid x-api-key' } });
    if (fault === 529) return send(529, { type: 'error', error: { type: 'overloaded_error', message: 'Overloaded' } }, { 'retry-after': '0' });
    if (!body) return send(200, { data: [{ id: 'claude-sonnet-5-5', display_name: 'Claude Sonnet 5.5' }], has_more: false });
    const good = JSON.stringify(who === 'day' ? this.day(text) : shaped(body.output_config.format.schema));
    const said = fault === 'not-json' ? 'SAMPLE: here is what you asked for.' : fault === 'shape' ? '{"answer": "SAMPLE"}' : fault === 'cut' ? good.slice(0, 40) : good;
    return send(200, {
      id: 'msg_SAMPLE', type: 'message', role: 'assistant', model: body.model, content: [{ type: 'text', text: said }],
      stop_reason: fault === 'cut' ? 'max_tokens' : 'end_turn', usage: { input_tokens: 1000, output_tokens: 100 },
    });
  }
}

// ── what the page says ────────────────────────────────────────────────────────────────────────────────

const LINE = {
  refused: /Anthropic refused the key on file \([^)]*\)\. Nothing new can be told until you paste a new one on Agent\./,
  cap: /This month’s cap is reached\. Nothing new can be told until 1 November \(KST\)/,
  ledger: /This month’s spend cannot be read \(at least \$39\.50\), so the cap cannot be held\. Nothing new is sent until a Claude Code session repairs \S+anthropic-spend\.json/,
  stopped: /Radio Studio’s server is not answering\. Start it again in a terminal: quorum web start\./,
};
const ANY_LINE = /Anthropic refused the key on file|This month’s cap is reached|This month’s spend cannot be read|server is not answering/;
const KEPT = /What is already told is kept; the next Refresh goes on from there\./;

/** The states a model call meets, each walked the same way. told: the sessions the failing Refresh still tells. */
const CALLS = {
  refused: {
    fault: 401, all: true, words: /the key was refused \(401\): paste a new one on the Agent tab/, line: LINE.refused, told: [], asks: ['6'],
    paid: 0, key: true,
  },
  cap: {
    words: /cap is \$40\.00: .* nothing was sent; it starts over on 1 November \(KST\)/, line: LINE.cap, told: [], asks: [], paid: 0, spent: 39.9999,
  },
  ledger: {
    words: /spend cannot be read \(at least \$39\.50\), so the \$40\.00 cap cannot be held; nothing was sent: have a Claude Code session repair \S+anthropic-spend\.json/,
    line: LINE.ledger, told: [], asks: [], paid: 0, spent: 39.5, cut: true,
  },
  overloaded: { fault: 529, words: /Anthropic is overloaded \(529\): try again in a few minutes/, told: [6, 8], asks: ['6', '7', '7', '7', '8', 'day'], paid: 0, key: true },
  timeout: { fault: 'hang', words: /Anthropic did not answer in 3 s: try again in a few minutes/, told: [6, 8], asks: ['6', '7', '8', 'day'], paid: 0, key: true },
  'not-json': { fault: 'not-json', words: /answer was not in the form asked for \(not JSON\), so it was not kept; it cost \$0\.0030: try again/, told: [6, 8], asks: ['6', '7', '8', 'day'], paid: 1 },
  cut: { fault: 'cut', words: /answer was cut off at its limit \(\d+ tokens\), so it was not kept; it cost \$0\.0030: try again/, told: [6, 8], asks: ['6', '7', '8', 'day'], paid: 1 },
  shape: { fault: 'shape', words: /answer was not in the form asked for \(no \w+\), so it was not kept; it cost \$0\.0030: try again/, told: [6, 8], asks: ['6', '7', '8', 'day'], paid: 1 },
  offline: { offline: true, words: /could not reach Anthropic \(Connection refused\): check this Mac's network, then try again/, who: '3 sessions: ', told: [], asks: [], paid: 0, key: true },
};
const CHECKS = ['healthy', 'no-key', ...Object.keys(CALLS), 'stopped', 'terms', 'broken', 'day-refused', 'day-cap', 'day-busy', 'morning'];

async function main() {
  if (typeof WebSocket === 'undefined') skip('node ' + process.version + ' has no WebSocket (22 or later drives Chrome)');
  const vite = join(WEB, 'node_modules', '.bin', 'vite');
  if (!existsSync(vite)) skip('radio-web is not installed (quorum web build)');
  const chrome = findChrome();
  if (!chrome) skip('no Chrome on this host (CHROME=<path> names one)');
  if (!existsSync(chrome)) {
    say('FAULTS RED: could not walk: CHROME=' + chrome + ' does not exist');
    process.exit(1);
  }

  const scratch = mkdtempSync(join(tmpdir(), 'quorum-web-faults-'));
  const pristine = join(scratch, 'pristine');
  const results = {};
  const errors = []; // the page's own
  const chromes = []; // Chrome's lines for requests that failed
  const api = new Api();
  let server = null;
  let browser = null;
  let cdp = null;
  let where = 'start';
  let ended = false;

  const stop = () => {
    if (ended) return;
    ended = true;
    if (cdp) cdp.close();
    for (const p of [browser, server]) if (alive(p)) p.kill('SIGTERM');
    void api.close();
    if (keep) say('web-walk faults: scratch kept at ' + scratch);
    else rmSync(scratch, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  };
  for (const [sig, code] of [['SIGINT', 130], ['SIGTERM', 143], ['SIGHUP', 129]])
    process.on(sig, () => {
      say('FAULTS RED: ended by ' + sig + ' (at ' + where + ')');
      stop();
      process.exit(code);
    });
  const watchdog = setTimeout(() => {
    say('FAULTS RED: the walk did not end in ' + WALK_MS / 1000 + ' s (at ' + where + ')');
    stop();
    process.exit(1);
  }, WALK_MS);

  try {
    const info = JSON.parse(run('python3', [join(REPO, 'scripts', 'story_sample.py'), join(scratch, 'sample')]));
    run(vite, ['build', '--outDir', join(scratch, 'dist'), '--emptyOutDir', '--logLevel', 'error'], { cwd: WEB });
    const sid = (n) => info.live.replace(/^(.{6})../, (_m, a) => a + String(n).padStart(2, '0'));

    // A third session with something new: a prompt after session 6's last check. 7 (the live one) and 8 (never told) have
    // theirs in the SAMPLE day already.
    const homes = join(info.home, '.claude', 'projects');
    const six = readdirSync(homes).map((d) => join(homes, d, sid(6) + '.jsonl')).find((f) => existsSync(f));
    const first = readFileSync(six, 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)).find((r) => r.type === 'user' && r.promptSource);
    const at = info.day + 'T13:18:00.000Z';
    appendFileSync(six, JSON.stringify({ ...first, uuid: first.uuid.slice(0, 8) + '-9001', timestamp: at, message: { role: 'user', content: NEWS[6] } }) + '\n');
    utimesSync(six, new Date(at), new Date(at));

    const port = await freePort(PORTS);
    await api.listen(await freePort(port + 1));
    const base = 'http://127.0.0.1:' + port;
    const env = {
      ...process.env, HOME: info.home, QUORUM_VAULT: info.vault, QUORUM_RADIO_STORE: info.store, QUORUM_CONFIG_DIR: info.config, QUORUM_RADIO_NOW: info.now,
      QUORUM_MODEL_FAKE_API: 'http://127.0.0.1:' + api.port, QUORUM_WEB_QUIET: '1', no_proxy: '*',
    };
    const serve = async () => {
      server = start('python3', [join(REPO, 'scripts', 'radio_web.py'), '--port', String(port), '--fake', '--dist', join(scratch, 'dist')], { env, stdio: 'ignore' });
      await until(async () => {
        if (!alive(server)) throw new Error('the server ended before it answered');
        try {
          return (await fetch(base + '/api/health')).ok;
        } catch {
          return false;
        }
      }, 'the server on ' + base, 10000);
    };
    await serve();
    const post = (path, body) => fetch(base + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!(await post('/api/terms', { project: info.project, term: 'SampleApp/24' })).ok) throw new Error('the SAMPLE term was not added');
    for (const k of ['store', 'config']) cpSync(info[k], join(pristine, k), { recursive: true, preserveTimestamps: true });
    // The SAMPLE week is told. A state starts before that, so Tell the week has a call to make; the ones that tell a session
    // put it back, for a week told before whose stories have changed.
    const toldBefore = readFileSync(info.trend.file, 'utf8');
    rmSync(join(pristine, 'store', 'trends'), { recursive: true });

    const profile = join(scratch, 'chrome');
    const flags = [
      '--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + profile, '--window-size=' + W + ',' + H,
      '--force-device-scale-factor=1', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
      '--disable-background-networking', '--disable-component-update', '--disable-sync',
    ];
    if (process.getuid && process.getuid() === 0) flags.push('--no-sandbox');
    browser = start(chrome, [...flags, 'about:blank'], { stdio: 'ignore' });
    const portFile = join(profile, 'DevToolsActivePort');
    await until(() => existsSync(portFile) && readFileSync(portFile, 'utf8').trim().split('\n').length >= 2, "Chrome's DevTools port", 20000);
    const [devPort, wsPath] = readFileSync(portFile, 'utf8').trim().split('\n');
    cdp = new Cdp('ws://127.0.0.1:' + devPort + wsPath);
    await cdp.open();
    const version = (await cdp.send('Browser.getVersion')).product;
    const { targetId } = await cdp.send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await cdp.send('Target.attachToTarget', { targetId, flatten: true });
    const send = (method, params) => cdp.send(method, params, sessionId);
    cdp.listeners.push((o) => {
      if (o.sessionId !== sessionId) return;
      const p = o.params || {};
      if (o.method === 'Runtime.exceptionThrown') errors.push('exception: ' + ((p.exceptionDetails.exception || {}).description || p.exceptionDetails.text));
      if (o.method === 'Runtime.consoleAPICalled' && (p.type === 'error' || p.type === 'assert'))
        errors.push('console.' + p.type + ': ' + p.args.map((a) => (a.value !== undefined ? a.value : a.description || a.type)).join(' '));
      if (o.method === 'Log.entryAdded' && p.entry.level === 'error')
        chromes.push(((/status of (\d+)|net::(\w+)/.exec(p.entry.text) || []).slice(1).find(Boolean) || p.entry.text) + ' ' + (p.entry.url || '').replace(base, '').split('?')[0]);
    });
    for (const d of ['Page', 'Runtime', 'Log']) await send(d + '.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: W, height: H, deviceScaleFactor: 1, mobile: false });
    if (shotsDir) mkdirSync(shotsDir, { recursive: true });
    say('web-walk faults: ' + version + ', node ' + process.version + ', ' + W + '×' + H + ', the SAMPLE day ' + info.day + ' (clock ' + info.now + '), ' + base + ', the scripted API on ' + api.port);

    // ── the page ──
    const evalPage = async (fn, arg) => {
      const r = await send('Runtime.evaluate', { expression: '(' + fn.toString() + ')(' + JSON.stringify(arg === undefined ? null : arg) + ')', awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error('in the page: ' + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
      return r.result.value;
    };
    const waitFor = (fn, arg, what, ms) =>
      until(async () => {
        try {
          return await evalPage(fn, arg);
        } catch {
          return false; // between two documents: not yet
        }
      }, what, ms || WAIT_MS);
    const text = () => evalPage(() => document.body.innerText);
    const load = async (hash) => {
      await send('Page.navigate', { url: 'about:blank' });
      await waitFor(() => location.href === 'about:blank', null, 'a blank page');
      await send('Page.navigate', { url: base + '/' + hash });
      await waitFor((a) => location.href.startsWith(a) && !!document.querySelector('h1') && !document.querySelector('.animate-pulse'), base, 'the page at ' + (hash || '#/'));
      await sleep(250); // the health read behind the line over the tabs
    };
    /** Go to a tab as a click on it does: the page stays. */
    const tab = async (name) => {
      await evalPage((h) => void (location.hash = h), '#/' + name.toLowerCase());
      await sleep(300);
    };
    /** A real click on the first button that says it, or carries that label; what is disabled is said, not clicked. */
    const press = async (re, scope) => {
      const p = await evalPage(([src, sc]) => {
        const b = [...document.querySelectorAll((sc ? sc + ' ' : '') + 'button')].find((x) => new RegExp(src).test((x.innerText || '').trim() || x.getAttribute('aria-label') || ''));
        if (!b) return null;
        b.scrollIntoView({ block: 'center' });
        const r = b.getBoundingClientRect();
        return { x: r.left + r.width / 2, y: r.top + r.height / 2, off: b.disabled };
      }, [re.source, scope || '']);
      if (!p) throw new Error('no button ' + re + ' on the page');
      if (p.off) throw new Error('the button ' + re + ' is disabled');
      for (const type of ['mouseMoved', 'mousePressed', 'mouseReleased'])
        await send('Input.dispatchMouseEvent', { type, x: p.x, y: p.y, ...(type === 'mouseMoved' ? {} : { button: 'left', clickCount: 1 }) });
    };
    const off = (re) => evalPage((src) => [...document.querySelectorAll('button')].filter((b) => new RegExp(src).test((b.innerText || '').trim())).every((b) => b.disabled), re.source);
    const still = (what) => waitFor(() => !document.querySelector('.animate-spin'), null, what + ' to end (a spinner is still on)');
    const refresh = async () => {
      await press(/^Refresh$/);
      await waitFor(() => !!document.querySelector('[aria-label="Dismiss"]'), null, 'the check to end (its panel still counts)');
      await still('the check');
      await sleep(250); // the stories and the health read again
    };
    const explain = async () => {
      await press(/^Terms( · \d+)?$/);
      await waitFor(() => !!document.querySelector('[role="dialog"] li button'), null, 'the Terms dialog');
      await sleep(300); // it opens with a movement
      await press(/^SampleApp\/24/, '[role="dialog"]');
      await waitFor(() => [...document.querySelectorAll('[role="dialog"] button')].some((b) => b.innerText.trim() === 'Explain'), null, "the term's card");
      await sleep(300);
      await press(/^Explain$/, '[role="dialog"]');
      await sleep(150);
      await still('Explain');
      await sleep(100);
    };
    const tell = async () => {
      await press(/^Tell the week/);
      await sleep(150);
      await still('Tell the week');
      await sleep(100);
    };
    const checkKey = async () => {
      await press(/^Check the key$/);
      await waitFor(() => [...document.querySelectorAll('button')].some((b) => b.innerText.trim() === 'Check the key' && !b.disabled), null, 'the key check to end');
      await sleep(100);
    };
    const shot = async (name) => {
      if (!shotsDir) return;
      const r = await send('Page.captureScreenshot', { format: 'png' });
      writeFileSync(join(shotsDir, name + '.png'), Buffer.from(r.data, 'base64'));
    };

    // ── the store and the ledger ──
    const read = (p) => (existsSync(p) ? readFileSync(p, 'utf8') : null);
    const story = (n, day) => join(info.store, 'stories', day || info.day, sid(n) + '.json');
    const trend = join(info.store, 'trends', info.project + '.json');
    const terms = join(info.store, 'terms', info.project + '.json');
    const theDay = info.telling.file;
    const standing = (t) => JSON.parse(t).telling.standing;
    const again = 'SAMPLE: the day as it was told again.';
    const spend = join(info.config, 'anthropic-spend.json');
    const spent = (usd) => writeFileSync(spend, JSON.stringify({ months: { [info.day.slice(0, 7)]: { usd, calls: had } } }));
    const paid = () => Object.values(JSON.parse(read(join(info.config, 'anthropic-spend.json')) || '{"months":{}}').months).reduce((n, m) => n + m.calls, 0);
    /** What a state must hold, each with what it read: the first that fails makes the check red. */
    const holds = () => {
      const bad = [];
      const good = [];
      const said = new Set();
      return {
        ok(cond, words, red) {
          (cond ? good : bad).push(cond ? words : red || 'NOT: ' + words);
          return cond;
        },
        /** The page says it: the reading is its own words, once. */
        async says(on, re) {
          const m = re.exec((await text()).replace(/\s*\n\s*/g, ' '));
          const words = m ? m[0].slice(0, 170) : '';
          const again = said.has(words);
          said.add(words);
          return this.ok(!!m, on + (again ? ' says that too' : ' says "' + words + '"'), on + ' DOES NOT SAY ' + re.source.replace(/\\/g, '').slice(0, 90));
        },
        quiet() {
          const lines = [...new Set(chromes)].map((l) => l + (chromes.filter((x) => x === l).length > 1 ? ' ×' + chromes.filter((x) => x === l).length : ''));
          this.ok(errors.length === 0, "no error of the page's own", errors.length + " ERRORS OF THE PAGE'S OWN: " + [...new Set(errors)].slice(0, 3).join(' ; '));
          return this.ok(true, "Chrome's own lines: " + (chromes.length ? chromes.length + ' (' + lines.join(', ') + ')' : 'none'));
        },
        result: () => ({ ok: bad.length === 0, text: (bad.length ? bad.join('; ') + (good.length ? '; it holds: ' + good.length + ' others' : '') : good.join('; ')) }),
      };
    };

    const had = paid(); // the SAMPLE day's own calls

    /** Every state from the same store, config and page. */
    const fresh = async () => {
      api.fault = null;
      api.all = false;
      api.held.splice(0).forEach((r) => r.destroy());
      if (!api.srv.listening) await api.listen(api.port);
      if (!alive(server)) await serve();
      await send('Page.navigate', { url: 'about:blank' });
      for (const k of ['store', 'config']) {
        rmSync(info[k], { recursive: true, force: true });
        cpSync(join(pristine, k), info[k], { recursive: true, preserveTimestamps: true });
      }
      api.asked.length = 0;
      errors.length = 0;
      chromes.length = 0;
    };
    const check = async (name, fn) => {
      where = '(' + name + ')';
      const h = holds();
      let r;
      try {
        await fresh();
        await fn(h);
        r = h.result();
      } catch (e) {
        r = h.result();
        r = { ok: false, text: 'did not finish: ' + e.message + (r.ok ? '' : '; before it: ' + r.text) };
      }
      results[name] = r.ok;
      say((r.ok ? 'OK  ' : 'RED ') + '(' + name + ') ' + r.text);
    };

    await check('healthy', async (h) => {
      await load('');
      await refresh();
      h.ok(api.asked.join() === '6,7,8,day', 'three sessions had something new and three calls told them, then one the day', 'the calls were ' + api.asked.join());
      h.ok(paid() === had + 4, 'four rows in the ledger', 'the ledger has ' + (paid() - had) + ' new rows');
      await h.says('Story', new RegExp('Done · ' + info.rows + ' checked, the day told'));
      await h.says('its telling', new RegExp(again.replace(/\./g, '\\.') + ' WAITING ON YOU SAMPLE: the first thing left open SAMPLE \\S+', 'i'));
      await explain();
      await load('#/trend');
      await tell();
      h.ok(read(trend) !== null && JSON.parse(read(terms)).terms[0].explanation !== null, 'a term explained and the week told');
      await load('#/agent');
      await checkKey();
      await h.says('Agent', /The key works/);
      h.ok(!ANY_LINE.test(await text()), 'no line over the tabs');
      h.quiet();
    });

    await check('no-key', async (h) => {
      unlinkSync(join(info.config, 'anthropic.key'));
      const kept = read(story(7));
      await load('');
      await h.says('Story', /No key yet .* Add your key on Agent/);
      h.ok(await off(/^Refresh$/), 'Refresh is off');
      await shot('no-key-story');
      await explain();
      await h.says('Terms', /no key on file: paste one on the Agent tab/);
      await load('#/trend');
      await h.says('Trend', /Telling the week needs your key: add it on Agent\./);
      await load('#/agent');
      await h.says('Agent', /No key on file yet\. .* Your key/i);
      await shot('no-key-agent');
      h.ok(api.asked.length === 0 && paid() === had && read(story(7)) === kept, 'nothing was sent, paid or changed');
      h.quiet();
    });

    for (const [name, s] of Object.entries(CALLS))
      await check(name, async (h) => {
        if (s.spent) spent(s.spent);
        if (s.cut) writeFileSync(spend, read(spend).slice(0, read(spend).indexOf('"calls"')));
        const ledger = read(spend);
        if (s.offline) await api.close();
        api.fault = s.fault || null;
        api.all = !!s.all;
        const kept = Object.fromEntries([6, 7, 8].map((n) => [n, read(story(n))]));
        const toldDay = read(theDay);
        const day = s.told.length ? 1 : 0; // the day is told from what the check did tell
        const untold = [6, 7, 8].filter((n) => !s.told.includes(n));

        await load('');
        if (s.cut) await h.says('Story, before any press,', s.line);
        await refresh();
        const who = s.who || (!s.told.length ? 'Stopped · ' + (info.rows - 3) + ' checked ' + (s.key ? '' : 'this month.s ') : info.long_headline.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + ": (Claude's )?"); // the session by its row's name, never its id
        await h.says('Story', new RegExp(who + s.words.source, 'i'));
        await h.says('it', KEPT);
        await shot(name + '-story');
        h.ok(untold.every((n) => read(story(n)) === kept[n]), 'what it did not tell (' + untold.join(', ') + ') is byte for byte as it was', 'A STORY THAT WAS NOT TOLD CHANGED');
        h.ok(s.told.every((n) => read(story(n)) !== kept[n]), s.told.length ? 'the others (' + s.told.join(', ') + ') are told' : 'none was told', 'A SESSION AFTER IT WAS NOT TOLD');
        h.ok(api.asked.join() === s.asks.join(), 'the API was asked ' + (api.asked.length || 'nothing') + (api.asked.length ? ' (' + api.asked.join(' ') + ')' : ''), 'the API was asked ' + api.asked.join());
        if (day) h.ok(standing(read(theDay)) === again && (await text()).includes(again), 'the day is told from them', 'THE DAY WAS NOT TOLD FROM THEM');
        else h.ok(read(theDay) === toldDay && (await text()).includes(standing(toldDay)), 'the day told before is byte for byte as it was, and on the page', 'THE DAY TOLD BEFORE CHANGED');
        const rows = s.told.length + s.paid + day;
        if (s.cut) h.ok(read(spend) === ledger, 'the ledger is byte for byte as it was cut', 'THE LEDGER WAS WRITTEN OVER');
        else h.ok(paid() === had + rows, 'the ledger has ' + (rows || 'no') + ' new rows for as many answers', 'THE LEDGER HAS ' + (paid() - had) + ' new rows for ' + rows + ' answers');

        let before = s.cut ? 0 : paid();
        const listed = read(terms);
        await load('');
        if (s.line) await h.says('Story reloaded', s.line);
        await explain();
        await h.says('Terms', s.words);
        await shot(name + '-terms');
        h.ok(JSON.stringify(JSON.parse(read(terms)).terms[0].explanation) === JSON.stringify(JSON.parse(listed).terms[0].explanation), 'no explanation kept', 'THE FAILED ANSWER WAS KEPT AS THE EXPLANATION');
        const week = s.told.length ? toldBefore : null;
        if (week) {
          mkdirSync(dirname(trend), { recursive: true });
          writeFileSync(trend, week);
        }
        await load('#/trend');
        if (s.line) await h.says('Trend on opening', s.line);
        await tell();
        await h.says('Trend', s.words);
        await shot(name + '-trend');
        if (week) {
          const shown = await text();
          h.ok(read(trend) === week, 'the week told before is byte for byte as it was', 'THE WEEK TOLD BEFORE CHANGED');
          h.ok(JSON.parse(week).trend.threads.every((t) => shown.includes(t.title)), 'and still on the page', 'THE WEEK TOLD BEFORE LEFT THE PAGE');
        } else h.ok(read(trend) === null, 'no week kept', 'A WEEK WAS KEPT');
        if (s.cut) h.ok(read(spend) === ledger, 'the ledger is still as it was', 'THE LEDGER WAS WRITTEN OVER');
        else h.ok(paid() === before + 2 * s.paid, 'each paid ' + (s.paid ? 'once' : 'nothing'), 'TERMS AND TREND PAID ' + (paid() - before));
        if (name === 'refused') {
          await evalPage((d) => document.querySelector('a[data-day="' + d + '"]')?.click(), info.earlier);
          await waitFor((n) => document.querySelector('h1').innerText === 'Story' && document.querySelectorAll('button[aria-expanded]').length === n, info.earlier_rows, "Story to open on the day pressed in Trend's week");
          h.ok(/as its stories were kept/.test(await text()), "a day of Trend's week opens Story on that day");
          await h.says('there it', s.line);
        }
        await load('#/agent');
        if (s.line) await h.says('Agent', s.line);
        if (name === 'refused') await h.says('Agent', /Anthropic refused this key .* Press Change key and paste a new one\./);
        if (name === 'cap') await h.says('Agent', /The cap is reached: nothing more can be told until 1 November \(KST\)/);
        if (s.cut) await h.says('Agent', /This month: at least \$39\.50 of \$40\. .*The record of what was spent cannot be read, so nothing new is sent\. Have a Claude Code session repair/);
        if (s.key) {
          await checkKey();
          await h.says('its key check', s.words);
        }
        await shot(name + '-agent');
        if (s.line) {
          await load('#/projects');
          await h.says('Projects', s.line);
        }
        h.quiet();

        // The fault gone (and, for a stop that stands, seen to): the next Refresh asks for what is left, and for nothing else.
        api.fault = null;
        if (s.offline) await api.listen(api.port);
        if (s.spent) spent(0.01);
        api.asked.length = 0;
        before = paid();
        await load('');
        await refresh();
        h.ok(api.asked.join() === [...untold, 'day'].join() && paid() === before + untold.length + 1 && standing(read(theDay)) === again,
          'the next Refresh told ' + untold.join(', ') + ' and the day, and paid for nothing else', 'THE NEXT REFRESH ASKED FOR ' + (api.asked.join() || 'nothing') + ', not ' + untold.join() + ',day');
        h.ok(!ANY_LINE.test(await text()), s.line ? 'and the line is gone' : 'no line over the tabs', 'THE LINE IS STILL THERE');
      });

    await check('stopped', async (h) => {
      await load('');
      api.fault = 'hang';
      await press(/^Refresh$/);
      await until(() => api.held.length > 0, 'the second session to be asked for', WAIT_MS);
      const kept = [6, 7, 8].map((n) => read(story(n)));
      const before = paid();
      server.kill('SIGTERM');
      await until(() => !alive(server), 'the server to stop', WAIT_MS);
      await waitFor(() => !!document.querySelector('[aria-label="Dismiss"]'), null, 'the open page to say the check ended (it still counts)');
      await h.says('Story', LINE.stopped);
      await h.says('its check', /The server stopped during this check; once it runs again, press Refresh/i);
      await h.says('it', KEPT);
      h.ok(await evalPage((n) => !document.querySelector('.animate-spin') && document.querySelectorAll('button[aria-expanded]').length === n, info.rows), 'no spinner, and the day is still there');
      await shot('stopped-story');
      await explain();
      await h.says('Terms', /Explain .*Start it again in a terminal: quorum web start/);
      await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
      for (const t of ['Trend', 'Agent', 'Projects', 'Story']) {
        await tab(t);
        await waitFor((name) => (document.querySelector('h1') || {}).innerText === name, t, t + ' to open with the server gone (the app went blank)', 4000);
        await h.says(t, LINE.stopped);
        if (t === 'Trend') await shot('stopped-trend');
      }
      h.ok([6, 7, 8].every((n, i) => read(story(n)) === kept[i]) && paid() === before, 'the stop changed no story and paid nothing');

      api.fault = null;
      await serve();
      await waitFor((src) => !new RegExp(src).test(document.body.innerText), ANY_LINE.source, 'the line to go once the server is back');
      h.ok(true, 'the server back, the line went by itself');
      await load('');
      api.asked.length = 0;
      await refresh();
      h.ok(api.asked.join() === '7,8,day' && paid() === before + 3, 'the next Refresh told 7 and 8, not 6 again, and the day', 'THE NEXT REFRESH ASKED FOR ' + api.asked.join());
      h.quiet();
    });

    await check('terms', async (h) => {
      if (!(await post('/api/terms/explain', { project: info.project, term: 'SampleApp/24' })).ok) throw new Error('the term was not explained');
      const cut = read(terms).slice(0, 300);
      writeFileSync(terms, cut);
      api.asked.length = 0;
      const before = paid();
      await load('');
      await press(/^Terms( · \d+)?$/);
      await waitFor(() => !!document.querySelector('[role="dialog"]'), null, 'the Terms dialog');
      await sleep(300);
      await h.says('the dialog', /The terms kept for SampleApp cannot be read: their file is broken\. Look a term up and add it to start a new list; the broken file is kept beside it/);
      await shot('terms-broken');
      await press(/^Look up a term$/, '[role="dialog"]');
      await sleep(150);
      await send('Input.insertText', { text: 'SampleApp/25' });
      await press(/^Look up$/, '[role="dialog"]');
      await waitFor(() => /Add to terms/.test(document.querySelector('[role="dialog"]').innerText), null, 'the term looked up');
      h.ok(read(terms) === cut && !existsSync(terms + '.unreadable'), 'a lookup leaves the file where it is');
      await press(/^Add to terms$/, '[role="dialog"]');
      await waitFor(() => !!document.querySelector('[role="dialog"] li button'), null, 'the new list');
      h.ok(read(terms + '.unreadable') === cut && JSON.parse(read(terms)).terms.length === 1, 'the add starts a new list and keeps the broken one beside it, byte for byte', 'THE BROKEN LIST WAS WRITTEN OVER');
      h.ok(!/cannot be read/.test(await text()), 'and the dialog lists the new one');
      h.ok(api.asked.length === 0 && paid() === before, 'nothing sent, nothing paid');
      h.quiet();
    });

    await check('broken', async (h) => {
      if (!(await post('/api/trend', { project: info.project })).ok) throw new Error('the week was not told');
      const half = (p) => {
        const t = read(p);
        writeFileSync(p, t.slice(0, Math.floor(t.length / 2)));
        return read(p);
      };
      const five = half(story(5));
      const eleven = half(story(11, info.earlier));
      const week = half(trend);
      const day = half(theDay);
      const told = paid();
      await load('');
      await h.says('Story', /Today’s telling cannot be read: its file is broken\. Refresh tells it again \(one call\); the broken file is kept beside it: \S+sampleapp\.json/);
      h.ok((await text()).includes(standing(read(info.telling.earlier))), "yesterday's telling stands in for it");
      await h.says('its row', /Its kept story cannot be read/);
      await evalPage(() => [...document.querySelectorAll('button[aria-expanded]')].find((b) => /cannot be read/.test(b.innerText))?.click());
      await sleep(200);
      await h.says('opened, it', /The story kept for this session cannot be read: its file is broken\. Refresh tells it again/);
      await shot('broken-story');
      await press(/^The day before$/);
      await sleep(600);
      await h.says('the earlier day', /A story kept on this day cannot be read, so the day may be missing work\..* a Claude Code session can look at what is in /);
      await shot('broken-earlier');
      await load('#/trend');
      const [gone, two] = [/The week told last cannot be read: its file is broken\. Tell the week tells it again \(one call\); the broken file is kept beside it\./, /2 kept stories of these days cannot be read, so a day may be missing work\./];
      await h.says('Trend', gone);
      await h.says('and', two);
      await shot('broken-trend');
      await tell();
      h.ok(!gone.test(await text()), 'told again, the week is no longer said to be broken', 'TREND STILL SAYS THE WEEK IS BROKEN');
      await h.says('of the stories it', two);
      h.ok(read(trend + '.unreadable') === week && JSON.parse(read(trend)).trend.overview.startsWith('SAMPLE'), 'the week is told again and the broken file kept beside it', 'THE BROKEN WEEK WAS WRITTEN OVER');
      await load('');
      await refresh();
      h.ok(read(story(5) + '.unreadable') === five && JSON.parse(read(story(5))).story.big_picture.startsWith('SAMPLE'), 'the session is told again and its broken file kept beside it', 'THE BROKEN STORY WAS WRITTEN OVER');
      h.ok(read(story(11, info.earlier)) === eleven, 'the earlier one is left as it is');
      h.ok(read(theDay + '.unreadable') === day && standing(read(theDay)) === again && !/telling cannot be read/.test(await text()), 'the day is told again and its broken file kept beside it', 'THE BROKEN TELLING WAS WRITTEN OVER');
      h.ok(paid() === told + 6, 'six calls, six rows', 'the ledger has ' + (paid() - told) + ' new rows');
      h.quiet();
    });

    // The day alone: every session's news is told by its own Refresh, so what the project's Refresh has left to ask for is its telling.
    const DAY = {
      'day-refused': { ...CALLS.refused, asks: ['day'], panel: 'Stopped · ' + info.rows + ' checked ' },
      'day-cap': { ...CALLS.cap, asks: [], panel: 'Stopped · ' + info.rows + ' checked this month.s ' },
      'day-busy': { ...CALLS.overloaded, all: true, asks: ['day', 'day', 'day'], panel: info.rows + ' checked, the day not told the day: ' },
    };
    for (const [name, s] of Object.entries(DAY))
      await check(name, async (h) => {
        const kept = read(theDay);
        for (const n of [6, 7, 8]) {
          await load('');
          await evalPage((id) => document.querySelector('[data-session="' + id + '"] button[aria-expanded]').click(), sid(n));
          await press(/^Refresh$/, '[data-session="' + sid(n) + '"]');
          await waitFor(() => !!document.querySelector('[aria-label="Dismiss"]'), null, 'the check of session ' + n + ' to end');
        }
        h.ok(api.asked.join() === '6,7,8' && read(theDay) === kept, "three sessions' own Refresh asked for each and not for the day", 'THEIR OWN REFRESH ASKED FOR ' + api.asked.join());
        await load('');
        await h.says('the telling', /a story changed since/i);
        api.fault = s.fault || null;
        api.all = !!s.all;
        if (s.spent) spent(s.spent);
        api.asked.length = 0;
        let before = paid();
        await refresh();
        await h.says('Story', new RegExp(s.panel + s.words.source, 'i'));
        await h.says('it', KEPT);
        await shot(name);
        h.ok(api.asked.join() === s.asks.join(), s.asks.length ? 'the API was asked for the day alone (' + s.asks.length + ')' : 'nothing was sent', 'THE API WAS ASKED ' + (api.asked.join() || 'nothing'));
        h.ok(read(theDay) === kept && (await text()).includes(standing(kept)) && paid() === before, 'the day told before is byte for byte as it was and on the page, and nothing was paid', 'THE DAY TOLD BEFORE CHANGED, OR SOMETHING WAS PAID');
        await load('');
        if (s.line) await h.says('Story reloaded', s.line);

        api.fault = null;
        if (s.spent) spent(0.01);
        api.asked.length = 0;
        before = paid();
        await refresh();
        h.ok(api.asked.join() === 'day' && paid() === before + 1 && standing(read(theDay)) === again, 'the next Refresh told the day and paid for nothing else', 'THE NEXT REFRESH ASKED FOR ' + (api.asked.join() || 'nothing'));
        const shown = await text();
        h.ok(shown.includes(again) && !/a story changed since/i.test(shown) && !ANY_LINE.test(shown), 'it is on the page, as told now, with no line over the tabs', 'THE PAGE DOES NOT SHOW THE NEW TELLING AS TOLD');
        api.asked.length = 0;
        await load('');
        await refresh();
        h.ok(api.asked.length === 0 && paid() === before + 1, 'and one more Refresh asks for nothing', 'ONE MORE REFRESH ASKED FOR ' + api.asked.join());
        h.quiet();
      });

    await check('morning', async (h) => {
      const clock = async (now) => {
        if (alive(server)) server.kill('SIGTERM');
        await until(() => !alive(server), 'the server to end', 5000);
        env.QUORUM_RADIO_NOW = now;
        await serve();
      };
      try {
        await clock(new Date(Date.parse(info.now) + 11 * 3600000).toISOString()); // 09:30 KST the day after
        const kept = standing(read(theDay));
        const before = paid();
        await load('');
        await h.says('Story', /Where Sat 17 Oct stood told 22:16 · Refresh finishes that day 2 sessions not read to their end/i);
        h.ok((await text()).includes(kept) && /No Claude Code sessions touched SampleApp today/.test(await text()), 'its words are there, with no session today', 'THE DAY BEFORE IS NOT THERE, OR A SESSION IS');
        await shot('morning');
        await refresh();
        h.ok(api.asked.join() === '6,7,8,day' && paid() === before + 4 && standing(read(theDay)) === again, 'one press finished both, told the one no check saw and told that day again: four calls', 'ONE PRESS ASKED FOR ' + (api.asked.join() || 'nothing'));
        await h.says('it', /Where Sat 17 Oct stood told Sun 18 Oct 09:30/i);
        await h.says('the panel', /Done · the day told · <?\$0\.\d\d/);
        h.ok((await text()).includes(again) && !/not read to|a story changed since|Refresh (?:tells|finishes)/i.test(await text()) && (await off(/^Refresh$/)), 'and offers nothing more', 'IT STILL OFFERS A REFRESH');
        await shot('morning-finished');
        api.asked.length = 0;
        const { job } = await (await post('/api/stories/refresh', { project: info.project })).json();
        const said = await (await fetch(base + '/api/jobs/' + job + '/events')).text();
        h.ok(/"done"/.test(said) && api.asked.length === 0 && paid() === before + 4, 'a second one asks for nothing', 'A SECOND ONE ASKED FOR ' + api.asked.join());
        for (const [gone, says] of [[[theDay], /Where Fri 16 Oct stood told 23:50 · Refresh tells Sat 17 Oct a story changed since/i], [[theDay, info.telling.earlier], /Sat 17 Oct is not told yet: Refresh tells it\./]]) {
          for (const f of gone) rmSync(f);
          api.asked.length = 0;
          await load('');
          await h.says(gone.length === 1 ? 'with that day told by no one, it' : 'and with none before it', says);
          await shot('morning-untold-' + gone.length);
          await refresh();
          h.ok(api.asked.join() === 'day' && standing(read(theDay)) === again && (await off(/^Refresh$/)), 'one press tells it, and nothing more is offered', 'ONE PRESS ASKED FOR ' + (api.asked.join() || 'nothing'));
        }
        h.quiet();
      } finally {
        await clock(info.now);
      }
    });

    const reds = CHECKS.filter((c) => results[c] !== true).map((c) => '(' + c + ')' + (results[c] === undefined ? ' has no reading' : ''));
    say(reds.length ? 'FAULTS RED (' + reds.length + '): ' + reds.join(', ') : 'FAULTS GREEN: ' + CHECKS.length + ' checks (' + CHECKS.join(' ') + ')');
    process.exitCode = reds.length ? 1 : 0;
  } catch (e) {
    say('FAULTS RED: could not walk (at ' + where + '): ' + e.message);
    process.exitCode = 1;
  } finally {
    clearTimeout(watchdog);
    stop();
  }
}

main();
