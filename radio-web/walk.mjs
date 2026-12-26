#!/usr/bin/env node
// Story's page and Trend's, walked in headless Chrome (make web-walk; node 22 or later, no dependency).
//
// The bars the pages were built to (one screen, read by looking) as checks that go red when a change breaks
// one. It builds a SAMPLE day in its week (scripts/story_sample.py) and the app into its own scratch, serves both with
// scripts/radio_web.py --fake on a free port with the clock pinned, and drives Chrome at 1440x900 over its
// DevTools port, once in light and once in dark ((j) and (o) have a narrower window, 1152x900):
//   (a) the day at a glance: its telling, the band and at least the first six rows end inside the window, nothing scrolled
//   (b) at most 600 words before a click
//   (c) the first row opened: right now and still open end inside the window, the page not scrolled
//   (d) the longest headline shows whole on the live row beside its news mark, and no row is taller than its lane makes it
//   (e) one step back shows the earlier day with its own telling, and no Refresh
//   (f) the tabs are Story, Trend, Projects, Agent, and a link to a removed tab lands on Story
//   (g) the Terms dialog opens
//   (h) no console error and no exception anywhere in the walk
//   (i) light and dark both, the media state printed with every reading
//   (j) the narrow window, where a row is two lines: no sideways scroll, every row with its lane, its headline whole
//       (the longest beside its news mark) and its time, all one height and no taller than the two lines
//   (t) the first row opened: the edge that marks each of his decisions is his colour, not the plain border's (a border's
//       colour is the one its own class asks for)
//   (v) a session that began the day before and has no words today: its row is titled by the headline it had, marked with
//       that day, the band counts its open items, and opened it shows its big picture and each open item as they stood then,
//       with today's own commits; no row is titled by an id, and nothing is asked of a model
//   (w) the day in words: its standing sentences above the band, each thing that waits on him and each next one whole, with
//       the name of the session it rests on, and a click opens that session's row in the window; one kept from an earlier telling
//       says since which day; with none told today, yesterday's with its day; a click on a session that is not on today's page
//       opens it on its own; the same item pressed again brings its open row back; it is there when the tiles' read fails; with
//       neither, one line
//   (z) an earlier kept day on which a session only ran tools: its row there is titled by the line it had the day before it, with that
//       day, opened it shows it, and the item of that day's telling that rests on it names it by it, never by an id
//   (y) after days off: with none told today or yesterday, the latest one kept, with its day, and not the one before it
//   (x) the most a telling can hold (60 words, five waiting and four next of 20 words each and an earlier day, a story changed since) keeps (a) and
//       (b), each list folded on its own, and with nothing next all that waits on him shows in that room
//   (aa) five long ones waiting and four next: at least two of what is next show before a click, and (a) holds
// Trend, a told week of four threads, two built-on, three finished and seven still open, with two gap days:
//   (k) the week is one screen: seven days, the gaps hollow, every line in the window, the document no taller than it,
//       each thread's title whole and its marks on the days it names, each open item from its day
//   (l) at most 420 words before a click, the week's own words among them
//   (m) each thread opened: its text and its days inside the window, the page not scrolled
//   (n) with no trend told: the week from the stories alone, one press to tell it, nothing asked of a model
//   (o) the narrow window: no sideways scroll, the week's words and every title whole, every lane and its age inside the week's columns
//   (p) a day's column opens Story on that day, and Story's tab is today again
//   (q) a finished item is a tick on its thread's lane on its day and an open item is under its thread; the same week
//       kept without those fields, as it was before them, has every item in its own list, on one screen
//   (r) the most a told week can hold (eight threads, eight built-on, twelve finished, twelve open) under the longest words a
//       week shows whole (130 and 50) is one screen too, with those fields, with an open item on every thread and without
//       them: the words stay whole, no open item is folded before a younger one, each "+N" says how many are and opens them in place
//   (s) with no key on file, a week told and none told: the press is off and one line says why, on one screen still and in
//       at most 420 words told, 250 not
//   (u) the week in words and where it is heading are read over the week without a press, whole, the heading under the other
//       and smaller; longer than 130 and 50 words each is cut there, and "Read the rest" opens it in place
// (j) to (aa) run before (h), so (h) hears them too, and hand the window back at 1440x900: (i) reads the page after them.
// Each check prints its own OK or RED line with its reading. The verdict line is WALK GREEN or WALK RED and the
// exit code says the same. A host that cannot walk (no Chrome, node before 22, radio-web not installed): one
// line saying so, exit 0. Nothing here reads the real store, a real key or radio-web/dist; no model is called.
// A headline's width is the host's font's: the app bundles none, so (d) names the font it measured.
//
//   node radio-web/walk.mjs [--shots <dir>] [--keep]
//     --shots <dir>   save a picture of each state there (the window only)
//     --keep          leave the scratch (the SAMPLE, the build, Chrome's profile) and print where it is, last
//     CHROME=<path>   the browser to drive (a path that does not exist is an error, not a skip)
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const WEB = dirname(fileURLToPath(import.meta.url));
const REPO = dirname(WEB);
const W = 1440;
const H = 900;
const BAND_W = 1152; // between Tailwind's lg and xl, where a row is two lines
const MAX_WORDS = 600;
const TREND_WORDS = 420;
const UNTOLD_WORDS = 250;
const WHOLE = { overview: 130, heading: 50 }; // the words the week in words and its heading each show whole
const WAIT_MS = 8000;
const WALK_MS = 240000;
const BUILD_MS = 120000;
const FIRST_ROWS = 6; // the rows a day shows with nothing scrolled, at least
const CHECKS = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'l', 'm', 'n', 'o', 'p', 'q', 'r', 's', 't', 'u', 'v', 'w', 'x', 'y', 'z', 'aa'];
const THEMES = ['light', 'dark'];
const TABS = ['Story', 'Trend', 'Projects', 'Agent'];
// A day with much of both lists, (aa)'s: fifteen words or so each.
const LONG = {
  waiting: [
    'SAMPLE: say which of the two export layouts the printed report keeps before the build starts',
    'SAMPLE: read the shortened import guide and say whether its second example can be dropped',
    'SAMPLE: choose the day the old ledger tables are archived, once the monthly ones are checked',
    'SAMPLE: confirm the name of the next release so that its notes and its tag can be written',
    'SAMPLE: decide if the phone layout waits for the export or goes out in a release of its own',
  ],
  next: [
    'SAMPLE: move the second ledger stage onto the monthly tables and show the counts',
    'SAMPLE: build the export by option two, with the check of it written before it',
    'SAMPLE: give the search box its empty state and look at it in the narrow window too',
    'SAMPLE: write the announcement from the list of changes and leave it as a draft',
  ],
};
const GONE = ['#/recap', '#/listen/x', '#/roles/y'];

const USAGE = 'usage: node radio-web/walk.mjs [--shots <dir>] [--keep]';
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
const px = (n) => Math.round(n * 10) / 10;

function skip(why) {
  say('web-walk: SKIPPED, ' + why);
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

/** A build step, to its end or to BUILD_MS: a step that hangs must not hang the walk (a timer cannot fire behind it). */
function run(cmd, args, opts) {
  const p = spawnSync(cmd, args, { encoding: 'utf8', timeout: BUILD_MS, ...opts });
  if (p.status !== 0) {
    const why = p.error && p.error.code === 'ETIMEDOUT' ? 'did not end in ' + BUILD_MS / 1000 + ' s' : 'failed';
    const tail = String(p.stderr || p.stdout || p.error || '').trim().split('\n').slice(-6).join(' | ');
    throw new Error(cmd.split('/').pop() + ' ' + args[0] + ' ' + why + ': ' + tail);
  }
  return p.stdout;
}

/** A child that is gone, however it went: its exit code, the signal that ended it, or why it never started. */
function gone(p, name) {
  if (p.failed) return name + ' did not start: ' + p.failed;
  if (p.exitCode !== null) return name + ' exited with ' + p.exitCode;
  if (p.signalCode !== null) return name + ' was ended by ' + p.signalCode;
  return null;
}

function start(cmd, args, opts) {
  const p = spawn(cmd, args, opts);
  p.on('error', (e) => (p.failed = e.message));
  return p;
}

function freePort() {
  return new Promise((res, rej) => {
    const s = createServer();
    s.once('error', rej);
    s.listen(0, '127.0.0.1', () => {
      const { port } = s.address();
      s.close(() => res(port));
    });
  });
}

/** Wait on a condition, never on a timer; 'dead' says why waiting is pointless. */
async function until(cond, what, ms, dead) {
  const t0 = Date.now();
  for (;;) {
    if (await cond()) return;
    const why = dead ? dead() : null;
    if (why) throw new Error(why);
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

/** Runs in the page: what every reading uses. */
function lib() {
  const rows = () => [...document.querySelectorAll('button[aria-expanded]')];
  const leaves = (text, root) =>
    [...(root || document.body).querySelectorAll('*')].filter((e) => e.childElementCount === 0 && (e.textContent || '').trim() === text);
  // Shown: rendered, with a box, and the thing a click at its centre would reach (a box alone is kept by content
  // the browser skips or clips).
  const shown = (e) => {
    if (!e || !e.checkVisibility()) return false;
    const b = e.getBoundingClientRect();
    if (!b.width || !b.height) return false;
    const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
    return !!hit && (hit === e || e.contains(hit));
  };
  const px = (n) => Math.round(n * 10) / 10;
  const media = () =>
    'theme=' + document.documentElement.dataset.theme +
    ' scheme=' + (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') +
    ' ' + innerWidth + '×' + innerHeight + ' dpr=' + devicePixelRatio + ' scrollY=' + Math.round(scrollY);
  // A box by its heading: the div whose first child is that line of text.
  const byHead = (re) =>
    [...document.querySelectorAll('div')].find((d) => {
      const h = d.firstElementChild;
      return !!h && h.childElementCount === 0 && re.test((h.textContent || '').trim());
    }) || null;
  const buttons = (re) => [...document.querySelectorAll('button')].filter((b) => re.test((b.innerText || '').trim()));
  const words = () => document.body.innerText.trim().split(/\s+/).filter(Boolean).length;
  // A text read in place: how many lines of it there are, how many are not on the screen (clipped, covered or past the window), and where it stands.
  const read = (text) => {
    const flat = (s) => (s || '').replace(/\s+/g, ' ').trim();
    const e = [...document.querySelectorAll('body *')].filter((x) => x.checkVisibility() && flat(x.innerText).includes(flat(text))).pop();
    if (!e) return null;
    const range = document.createRange();
    range.selectNodeContents(e);
    const boxes = [...range.getClientRects()].filter((b) => b.width && b.height);
    const seen = (b) => [b.left + 1, (b.left + b.right) / 2, b.right - 1].every((x) => { const hit = document.elementFromPoint(x, (b.top + b.bottom) / 2); return !!hit && e.contains(hit); });
    return {
      lines: new Set(boxes.map((b) => Math.round(b.left / 50) + ':' + Math.round(b.top))).size, hidden: boxes.filter((b) => !seen(b)).length,
      top: Math.min(...boxes.map((b) => b.top)), bottom: Math.max(...boxes.map((b) => b.bottom)), size: parseFloat(getComputedStyle(e).fontSize),
    };
  };
  // Trend's page: the seven day columns, and each line under them with its words, whether they are whole, and the days its marks stand on.
  const week = () => {
    const cols = [...document.querySelectorAll('a[data-day]')].map((a) => ({ day: a.dataset.day, text: (a.innerText || '').replace(/\s+/g, ' ').trim(), box: a.getBoundingClientRect() }));
    const lines = [...document.querySelectorAll('[data-row]')].map((e) => {
      const t = e.querySelector('[data-text]');
      const b = e.getBoundingClientRect();
      const inside = [...e.querySelectorAll('[data-mark], [data-age]')].every((x) => { const m = x.getBoundingClientRect(); return m.left >= cols[0].box.left && m.right <= cols[cols.length - 1].box.right; });
      const hit = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
      return {
        id: e.dataset.row, text: (t.innerText || '').replace(/\s+/g, ' ').trim(), whole: [t, ...t.querySelectorAll('*')].every((x) => x.scrollWidth <= x.clientWidth || !x.clientWidth),
        inside, shown: e.checkVisibility() && b.height > 0 && e.contains(hit), bottom: b.bottom,
        days: [...e.querySelectorAll('[data-mark]')].map((m) => { const x = m.getBoundingClientRect(); const c = (x.left + x.right) / 2; return (cols.find((d) => c > d.box.left && c < d.box.right) || {}).day || 'no day'; }),
      };
    });
    // A tick: the day it stands on and the line it is drawn in, by where it is on the screen.
    const ticks = [...document.querySelectorAll('[data-tick]')].map((e) => {
      const b = e.getBoundingClientRect();
      const x = (b.left + b.right) / 2;
      const y = (b.top + b.bottom) / 2;
      const on = [...document.querySelectorAll('[data-row]')].find((r) => y > r.getBoundingClientRect().top && y < r.getBoundingClientRect().bottom);
      return { i: Number(e.dataset.tick), day: (cols.find((d) => x > d.box.left && x < d.box.right) || {}).day || 'no day', line: on ? on.dataset.row : 'no line', shown: shown(e) };
    });
    // What a list folds: its +N, and the thread line it stands under.
    const more = [...document.querySelectorAll('[data-more]')].map((e) => ({ id: e.dataset.more, text: (e.innerText || '').replace(/\s+/g, ' ').trim(), n: Number((/\+(\d+)/.exec(e.innerText) || [])[1] || 0), shown: shown(e.querySelector('button')), bottom: e.getBoundingClientRect().bottom }));
    return { cols, lines, ticks, more };
  };
  return { rows, leaves, shown, px, media, byHead, buttons, words, read, week };
}

const inPage = (fn, arg) =>
  '(() => { const L = (' + lib.toString() + ')(); return (' + fn.toString() + ')(L, ' + JSON.stringify(arg === undefined ? null : arg) + '); })()';

function dayLabel(day) {
  const d = new Date(day + 'T00:00:00Z');
  const wd = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getUTCDay()];
  const mo = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getUTCMonth()];
  return wd + ' ' + d.getUTCDate() + ' ' + mo;
}

async function main() {
  if (typeof WebSocket === 'undefined') skip('node ' + process.version + ' has no WebSocket (22 or later drives Chrome)');
  const vite = join(WEB, 'node_modules', '.bin', 'vite');
  if (!existsSync(vite)) skip('radio-web is not installed (quorum web build)');
  const chrome = findChrome();
  if (!chrome) skip('no Chrome on this host (CHROME=<path> names one)');
  if (!existsSync(chrome)) {
    say('WALK RED: could not walk: CHROME=' + chrome + ' does not exist');
    process.exit(1);
  }

  const scratch = mkdtempSync(join(tmpdir(), 'quorum-web-walk-'));
  const results = Object.fromEntries(CHECKS.map((c) => [c, {}]));
  const errors = [];
  const asked = []; // every request that is not a read: a press that tells the week would be one
  const mediaSeen = { light: [], dark: [] };
  const bg = {};
  let server = null;
  let browser = null;
  let cdp = null;
  let where = 'start';
  let loads = 0;
  let ended = false;

  const stop = () => {
    if (ended) return;
    ended = true;
    if (cdp) cdp.close();
    for (const p of [browser, server]) if (p && p.exitCode === null && p.signalCode === null) p.kill('SIGTERM');
    if (keep) say('web-walk: scratch kept at ' + scratch);
    else rmSync(scratch, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  };
  // Ended from outside (Ctrl-C, a kill, the terminal closing): the server, the browser and the scratch go too.
  for (const [sig, code] of [['SIGINT', 130], ['SIGTERM', 143], ['SIGHUP', 129]])
    process.on(sig, () => {
      say('WALK RED: ended by ' + sig + ' (at ' + where + ')');
      stop();
      process.exit(code);
    });
  const watchdog = setTimeout(() => {
    say('WALK RED: the walk did not end in ' + WALK_MS / 1000 + ' s (at ' + where + ')');
    stop();
    process.exit(1);
  }, WALK_MS);

  try {
    // The SAMPLE day, the app as the tree has it, the server, the browser.
    const info = JSON.parse(run('python3', [join(REPO, 'scripts', 'story_sample.py'), join(scratch, 'sample')]));
    run(vite, ['build', '--outDir', join(scratch, 'dist'), '--emptyOutDir', '--logLevel', 'error'], { cwd: WEB });
    const port = await freePort();
    const base = 'http://127.0.0.1:' + port;
    const env = {
      ...process.env, HOME: info.home, QUORUM_VAULT: info.vault, QUORUM_RADIO_STORE: info.store, QUORUM_CONFIG_DIR: info.config,
      QUORUM_RADIO_NOW: info.now, QUORUM_WEB_QUIET: '1',
    };
    let serverErr = '';
    server = start('python3', [join(REPO, 'scripts', 'radio_web.py'), '--port', String(port), '--fake', '--dist', join(scratch, 'dist')],
      { env, stdio: ['ignore', 'ignore', 'pipe'] });
    server.stderr.on('data', (d) => (serverErr = (serverErr + d).slice(-2000)));
    const serverGone = () => {
      const why = gone(server, 'the server');
      return why ? why + (serverErr.trim() ? ': ' + serverErr.trim() : '') : null;
    };
    await until(
      async () => {
        try {
          return (await fetch(base + '/api/health')).ok;
        } catch {
          return false;
        }
      },
      'the server on ' + base, 10000, serverGone);

    const profile = join(scratch, 'chrome');
    const flags = [
      '--headless=new', '--remote-debugging-port=0', '--user-data-dir=' + profile, '--window-size=' + W + ',' + H,
      '--force-device-scale-factor=1', '--no-first-run', '--no-default-browser-check', '--disable-extensions',
      '--disable-background-networking', '--disable-component-update', '--disable-sync',
    ];
    if (process.getuid && process.getuid() === 0) flags.push('--no-sandbox');
    browser = start(chrome, [...flags, 'about:blank'], { stdio: 'ignore' });
    const portFile = join(profile, 'DevToolsActivePort');
    await until(() => existsSync(portFile) && readFileSync(portFile, 'utf8').trim().split('\n').length >= 2, "Chrome's DevTools port",
      20000, () => gone(browser, 'Chrome'));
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
      if (o.method === 'Runtime.exceptionThrown')
        errors.push({ where, text: 'exception: ' + ((p.exceptionDetails.exception || {}).description || p.exceptionDetails.text) });
      if (o.method === 'Runtime.consoleAPICalled' && (p.type === 'error' || p.type === 'assert'))
        errors.push({ where, text: 'console.' + p.type + ': ' + p.args.map((a) => (a.value !== undefined ? a.value : a.description || a.type)).join(' ') });
      if (o.method === 'Log.entryAdded' && p.entry.level === 'error')
        errors.push({ where, text: p.entry.source + ': ' + p.entry.text + (p.entry.url ? ' (' + p.entry.url + ')' : '') });
      if (o.method === 'Network.requestWillBeSent' && p.request.method !== 'GET') asked.push(p.request.method + ' ' + p.request.url);
    });
    await send('Page.enable');
    await send('Runtime.enable');
    await send('Log.enable');
    await send('Network.enable');
    await send('DOM.enable');
    await send('CSS.enable');
    const size = (width) => send('Emulation.setDeviceMetricsOverride', { width, height: H, deviceScaleFactor: 1, mobile: false });
    await size(W);
    if (shotsDir) mkdirSync(shotsDir, { recursive: true });
    say('web-walk: ' + version + ', node ' + process.version + ', ' + W + '×' + H + ', the SAMPLE day ' + info.day + ' (clock ' + info.now + '), ' + base);

    const evalPage = async (fn, arg) => {
      const r = await send('Runtime.evaluate', { expression: inPage(fn, arg), awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error('in the page: ' + ((r.exceptionDetails.exception || {}).description || r.exceptionDetails.text));
      return r.result.value;
    };
    // A page between two documents has no context to ask: that is "not yet", not an answer.
    const waitFor = (fn, arg, what, ms) =>
      until(async () => {
        try {
          return await evalPage(fn, arg);
        } catch {
          return false;
        }
      }, what, ms || WAIT_MS);
    const load = async (url, ready, what) => {
      await send('Page.navigate', { url: 'about:blank' });
      await waitFor(() => location.href === 'about:blank', null, 'a blank page');
      await send('Page.navigate', { url });
      loads += 1;
      await waitFor((L, a) => location.href.startsWith(a) && document.readyState === 'complete', base, 'the page at ' + url);
      await waitFor(ready, null, what);
    };
    /** The same reading three times in a row: the page has stopped drawing. */
    const settle = async (fn) => {
      let last = null;
      let same = 0;
      const t0 = Date.now();
      while (same < 3) {
        const v = JSON.stringify(await evalPage(fn || ((L) => L.rows().length + ':' + document.body.innerText.length)));
        same = v === last ? same + 1 : 0;
        last = v;
        if (Date.now() - t0 > 4000) throw new Error('the page kept changing for 4 s');
        await sleep(60);
      }
    };
    const today = async () => {
      await load(base + '/', (L) => L.rows().length > 0, "today's rows");
      await settle();
    };
    /** The day at a glance: its telling, the band and the first rows, each where it ends; read by (a) and by (x). */
    const glance = (L, first) => {
      const rs = L.rows();
      const end = (e) => (e ? L.px(e.getBoundingClientRect().bottom) : 0);
      const at = (s) => { const e = document.querySelector(s); return L.shown(e) && end(e) <= innerHeight ? end(e) : null; };
      return {
        n: rs.length, hidden: rs.slice(0, first).filter((x) => !L.shown(x)).length, last: end(rs[first - 1]), whole: rs.filter((x) => end(x) <= innerHeight).length,
        telling: at('[data-telling]'), band: at('[data-band]'), words: L.words(), doc: document.documentElement.scrollHeight, y: Math.round(scrollY), h: innerHeight, media: L.media(),
      };
    };
    const glanced = (r) => ({
      ok: r.n === info.rows && r.hidden === 0 && r.last > 0 && r.last <= r.h && r.telling !== null && r.band !== null && r.y === 0,
      text: (r.telling === null ? 'THE TELLING DOES NOT SHOW' : 'the telling ends at ' + r.telling + ' px') + ', ' + (r.band === null ? 'THE BAND DOES NOT SHOW' : 'the band at ' + r.band) +
        ' and the first ' + FIRST_ROWS + ' rows at ' + r.last + ' px of ' + r.h + ' (margin ' + px(r.h - r.last) + ', ' + r.hidden + ' not shown); ' + r.whole + ' of ' + info.rows +
        ' rows are inside the window' + (r.n === info.rows ? '' : ', THE PAGE HAS ' + r.n) + ', the document is ' + r.doc + ' px',
    });
    const told = JSON.parse(readFileSync(info.trend.file, 'utf8'));
    const onLane = told.trend.finished.map((x, i) => ({ ...x, i })).filter((x) => x.day && x.thread !== null);
    const lines = info.trend.threads + info.trend.built_on + info.trend.still_open + info.trend.finished - onLane.length;
    const trend = async (what) => {
      await load(base + '/#/trend', (L) => L.week().cols.length === 7 && (L.week().lines.length > 0 || L.buttons(/^Tell the week$/).length > 0), what || 'the week');
      await settle((L) => L.week().lines.length + ':' + document.body.innerText.length + ':' + document.documentElement.scrollHeight);
    };
    /** A real click at the element's centre; an element that is not on the screen is not clicked. */
    const click = async (fn, arg, what) => {
      const expr =
        '(() => { const L = (' + lib.toString() + ')(); const e = (' + fn.toString() + ')(L, ' + JSON.stringify(arg === undefined ? null : arg) +
        '); if (!e) return null; const b = e.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2, shown: L.shown(e) }; })()';
      const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true });
      const p = r.result && r.result.value;
      if (!p) throw new Error('no ' + what + ' on the page');
      if (!p.shown || p.y < 0 || p.y > H || p.x < 0 || p.x > W) throw new Error(what + ' is not on the screen');
      await send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: p.x, y: p.y });
      await send('Input.dispatchMouseEvent', { type: 'mousePressed', x: p.x, y: p.y, button: 'left', clickCount: 1 });
      await send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: p.x, y: p.y, button: 'left', clickCount: 1 });
    };
    const shot = async (name) => {
      if (!shotsDir) return;
      const r = await send('Page.captureScreenshot', { format: 'png' });
      writeFileSync(join(shotsDir, name + '.png'), Buffer.from(r.data, 'base64'));
    };
    /** The font Chrome drew an element's text with (the app bundles none, so it is the host's). Never part of a verdict. */
    const fontOf = async (fn, arg) => {
      try {
        await send('DOM.getDocument', { depth: 0 });
        const r = await send('Runtime.evaluate', { expression: inPage(fn, arg) });
        const { nodeId } = await send('DOM.requestNode', { objectId: r.result.objectId });
        const { fonts } = await send('CSS.getPlatformFontsForNode', { nodeId });
        return fonts.map((f) => f.familyName).join(' + ') || 'an unnamed font';
      } catch {
        return 'an unnamed font';
      }
    };
    /** One check in one theme: its own OK or RED line, whatever happens inside it. */
    const check = async (name, theme, fn) => {
      where = '(' + name + ') ' + theme;
      let r;
      try {
        r = await fn();
      } catch (e) {
        r = { ok: false, text: 'did not finish: ' + e.message };
      }
      if (r.media && !r.own) mediaSeen[theme].push(r.media.replace(/ scrollY=.*$/, '')); // own: (j) holds its own window
      results[name][theme] = r.ok;
      say((r.ok ? 'OK  ' : 'RED ') + '(' + name + ') ' + theme.padEnd(5) + ' ' + r.text + (r.media ? ' · ' + r.media : ''));
    };

    for (const theme of THEMES) {
      where = 'setting ' + theme;
      await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: theme }] });
      const before = errors.length;
      // The app remembers its theme and its project per browser: forget both, so each pass is a first visit.
      await load(base + '/', () => !!document.getElementById('root'), 'the app');
      await evalPage(() => localStorage.clear());

      await check('a', theme, async () => {
        await today();
        const r = await evalPage(glance, FIRST_ROWS);
        return { ...glanced(r), media: r.media };
      });

      await check('b', theme, async () => {
        await today();
        const r = await evalPage((L) => ({ words: L.words(), n: L.rows().length, media: L.media() }));
        await shot(theme + '-day');
        return {
          ok: r.n === info.rows && r.words > 0 && r.words <= MAX_WORDS, media: r.media,
          text: r.words + ' words before a click, ' + MAX_WORDS + ' at most (margin ' + (MAX_WORDS - r.words) + '), ' + r.n + ' rows',
        };
      });

      await check('c', theme, async () => {
        await today();
        const live = await evalPage((L, head) => !!L.rows()[0] && L.leaves(head, L.rows()[0]).length === 1, info.long_headline);
        await click((L) => L.rows()[0], null, 'the first row');
        await waitFor((L) => !!L.byHead(/^Right now$/) && !!L.byHead(/^Still open · \d+$/), null, 'right now and still open under the first row');
        await settle((L) => L.byHead(/^Still open · \d+$/).getBoundingClientRect().bottom);
        const r = await evalPage((L) => {
          const now = L.byHead(/^Right now$/);
          const open = L.byHead(/^Still open · \d+$/);
          return {
            now: L.px(now.getBoundingClientRect().bottom), open: L.px(open.getBoundingClientRect().bottom), shown: L.shown(now) && L.shown(open),
            y: Math.round(scrollY), h: innerHeight, media: L.media(),
          };
        });
        await shot(theme + '-opened');
        return {
          ok: live && r.shown && r.now <= r.h && r.open <= r.h && r.y === 0, media: r.media,
          text: 'the first row ' + (live ? 'is the live one' : 'IS NOT the live one') + '; opened, right now ends at ' + r.now + ' px and still open at ' + r.open + ' px of ' + r.h +
            ' (margin ' + px(r.h - Math.max(r.now, r.open)) + ')' + (r.shown ? '' : ', NOT SHOWN'),
        };
      });

      await check('d', theme, async () => {
        await today();
        const r = await evalPage((L, head) => {
          const rs = L.rows();
          // A row is as tall as its lane and its padding make it: the title's two lines may not add to that.
          const over = rs.map((x) => {
            const lane = x.children[2] && x.children[2].querySelector('svg');
            const cs = getComputedStyle(x);
            return lane ? x.getBoundingClientRect().height - lane.getBoundingClientRect().height - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) : null;
          });
          const out = {
            live: !!rs[0] && !!rs[0].querySelector('[aria-label="live"]'), lanes: over.filter((n) => n !== null).length,
            over: L.px(Math.max(...over.map((n) => n || 0))), tall: L.px(Math.max(...rs.map((x) => x.getBoundingClientRect().height))), media: L.media(),
          };
          const title = rs[0] ? L.leaves(head, rs[0])[0] : null;
          if (!title) return out;
          // Whole: the text is no wider than its box, the box ends inside its column, and it is what a click there reaches.
          const range = document.createRange();
          range.selectNodeContents(title);
          const box = title.getBoundingClientRect();
          const cell = rs[0].children[1].getBoundingClientRect();
          const news = L.leaves('news', rs[0])[0] || null;
          const quiet = rs[rs.length - 1]; // its time is read where a click would reach it: at the foot of the window
          const shown = { shown: L.shown(title), news: L.shown(news) };
          quiet.scrollIntoView({ block: 'end' });
          return {
            ...out, found: true, text: L.px(range.getBoundingClientRect().width), box: L.px(box.width),
            room: L.px(cell.width - (news ? news.getBoundingClientRect().width + 8 : 0)), scroll: title.scrollWidth - title.clientWidth,
            ...shown, inside: box.right <= cell.right + 0.5,
            time: [...quiet.querySelectorAll('*')].some((e) => e.childElementCount === 0 && /^\d\d:\d\d–\d\d:\d\d$/.test((e.textContent || '').trim()) && L.shown(e)),
          };
        }, info.long_headline);
        const size = info.long_headline.split(' ').length + '-word, ' + info.long_headline.length + '-character headline';
        if (!r.found) return { ok: false, media: r.media, text: 'the ' + size + ' is not on the first row as written' };
        const font = await fontOf((L, head) => L.leaves(head, L.rows()[0])[0], info.long_headline);
        const whole = r.shown && r.inside && r.text <= r.box + 0.5 && r.scroll <= 0;
        // Cut for want of room the line could have given, or because this host's font is wider than the cell.
        const why = whole ? ', whole'
          : r.box + 0.5 < Math.min(r.text, r.room) ? ', CUT: the line gives it ' + r.box + ' px of the ' + r.room + ' it could' : ', CUT: ' + font + ' needs more than the cell has';
        const flat = r.lanes === info.rows && r.over <= 0.5;
        return {
          ok: r.live && whole && r.news && r.time && flat, media: r.media,
          text: 'the ' + size + ' on the live row is ' + r.text + ' px of ' + font + ' in a ' + r.box + ' px box (' + r.room + ' px beside news)' + why + '; news ' +
            (r.news ? 'shows' : 'DOES NOT SHOW') + '; a short row ' + (r.time ? 'keeps its time' : 'HAS LOST its time') + '; ' +
            (flat ? 'no row is taller than its lane makes it (' + r.tall + ' px)' : r.lanes !== info.rows ? 'ONLY ' + r.lanes + ' rows of ' + info.rows + ' have a lane'
              : 'A ROW IS ' + r.over + ' px TALLER than its lane makes it (' + r.tall + ' px)') + (r.live ? '' : '; THE FIRST ROW IS NOT LIVE'),
        };
      });

      await check('e', theme, async () => {
        await today();
        const control = await evalPage((L) => L.buttons(/^Refresh$/).filter(L.shown).length);
        const label = dayLabel(info.earlier);
        await click(() => document.querySelector('button[aria-label="The day before"]'), null, 'the step to the day before');
        await waitFor((L, a) => L.leaves(a.label).length > 0 && L.rows().length === a.rows, { label, rows: info.earlier_rows },
          label + ' with its ' + info.earlier_rows + ' rows');
        await settle();
        await click((L) => L.rows()[0], null, "the earlier day's first row");
        await waitFor((L) => !!L.byHead(/^(Big picture|Right now)$/), null, "the earlier day's first row opened");
        const r = await evalPage((L, a) => ({
          rows: L.rows().length, refresh: L.buttons(/Refresh/).length, label: L.leaves(a).length > 0,
          kept: document.body.innerText.includes('as its stories were kept'), telling: ((document.querySelector('[data-telling]') || {}).innerText || '').replace(/\s+/g, ' '),
          media: L.media(),
        }), label);
        const its = r.telling.includes(JSON.parse(readFileSync(info.telling.earlier, 'utf8')).telling.standing);
        await shot(theme + '-earlier');
        return {
          ok: control >= 1 && r.label && r.kept && its && r.rows === info.earlier_rows && r.refresh === 0, media: r.media,
          text: 'one step back is ' + (r.label ? label : 'NOT ' + label) + (its ? ' with its own telling' : ', WITHOUT its telling') + ': ' + r.rows + ' rows of ' + info.earlier_rows + ', ' + r.refresh +
            ' Refresh with a row opened (today shows ' + control + ')' + (r.kept ? '' : ', the line under Story does not say the day is a kept one'),
        };
      });

      await check('f', theme, async () => {
        await today();
        const tabs = await evalPage(() => [...document.querySelectorAll('header nav a')].map((a) => a.innerText.trim()));
        const heading = async (hash) => {
          await load(base + '/' + hash, () => !!document.querySelector('h1'), 'a heading at ' + hash);
          return evalPage((L) => ({ h1: document.querySelector('h1').innerText.trim(), media: L.media() }));
        };
        const control = await heading('#/trend');
        const landed = [];
        let media = control.media;
        for (const g of GONE) {
          const r = await heading(g);
          landed.push(g + ' → ' + r.h1);
          media = r.media;
        }
        return {
          ok: JSON.stringify(tabs) === JSON.stringify(TABS) && control.h1 === 'Trend' && landed.every((x) => x.endsWith('→ Story')), media,
          text: 'the tabs are ' + tabs.join(', ') + '; ' + landed.join(', ') + ' (#/trend → ' + control.h1 + ')',
        };
      });

      await check('g', theme, async () => {
        await today();
        await click((L) => L.buttons(/^Terms( · \d+)?$/)[0], null, 'the Terms button');
        await waitFor((L) => L.shown(document.querySelector('[role="dialog"]')), null, 'the Terms dialog');
        await settle(() => {
          const b = document.querySelector('[role="dialog"]').getBoundingClientRect();
          return [b.top, b.bottom, b.left, b.right];
        });
        const r = await evalPage((L) => {
          const d = document.querySelector('[role="dialog"]');
          const b = d.getBoundingClientRect();
          return {
            top: L.px(b.top), bottom: L.px(b.bottom), inside: b.top >= 0 && b.left >= 0 && b.bottom <= innerHeight && b.right <= innerWidth,
            terms: /Terms/.test(d.textContent || ''), words: (d.innerText || '').trim().split(/\s+/).filter(Boolean).length, media: L.media(),
          };
        });
        await shot(theme + '-terms');
        await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
        await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27 });
        await waitFor(() => !document.querySelector('[role="dialog"]'), null, 'the Terms dialog to close on Escape');
        return {
          ok: r.inside && r.terms, media: r.media,
          text: 'the Terms dialog opened from ' + r.top + ' to ' + r.bottom + ' px' + (r.inside ? ', inside the window' : ', NOT inside the window') + ', ' + r.words +
            ' words' + (r.terms ? '' : ', and does not say Terms') + '; Escape closed it',
        };
      });

      await check('j', theme, async () => {
        try {
          await size(BAND_W);
          await today();
          const wide = await evalPage(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth));
          // A reading of every row needs every row on the screen: the last one is brought to its foot.
          await evalPage((L) => void L.rows()[L.rows().length - 1].scrollIntoView({ block: 'end' }));
          await settle((L) => Math.round(scrollY) + ':' + L.rows().length);
          const r = await evalPage((L, head) => {
            const rs = L.rows();
            const box = (e) => e.getBoundingClientRect();
            const read = rs.map((x) => {
              const line = x.children[1].firstElementChild; // the headline's line: the headline, its news, its time
              const title = line.querySelector('[title]');
              const time = [...line.querySelectorAll('*')].find((e) => e.childElementCount === 0 && /^\d\d:\d\d–\d\d:\d\d$/.test((e.textContent || '').trim()));
              const news = L.leaves('news', line)[0] || null;
              const lane = x.children[2].querySelector('svg');
              const range = document.createRange();
              if (title) range.selectNodeContents(title);
              const text = title ? box(range).width : 0;
              const cs = getComputedStyle(x);
              return {
                shown: L.shown(x), h: box(x).height, lane: L.shown(lane) && box(lane).right <= box(x).right,
                over: lane ? box(x).height - box(line).height - box(lane).height - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom) : 0,
                name: title ? title.textContent : 'a row with no headline', text: L.px(text), box: title ? L.px(box(title).width) : 0,
                whole: L.shown(title) && text <= box(title).width + 0.5 && title.scrollWidth <= title.clientWidth && box(title).right <= box(line).right + 0.5,
                long: !!title && title.textContent === head && L.shown(news),
                time: L.shown(time) && box(time).right <= box(line).right + 0.5,
              };
            });
            const hs = read.map((x) => x.h);
            return {
              read, w: innerWidth,
              low: L.px(Math.min(...hs)), tall: L.px(Math.max(...hs)), over: L.px(Math.max(0, ...read.map((x) => x.over))), media: L.media(),
            };
          }, info.long_headline);
          await shot(theme + '-narrow');
          const n = (key) => r.read.filter((x) => x[key]).length;
          const all = r.read.length === info.rows && n('shown') === info.rows;
          const cut = r.read.filter((x) => !x.whole);
          const long = r.read.find((x) => x.long);
          const want = 'theme=' + theme + ' scheme=' + theme + ' ' + BAND_W + '×' + H + ' dpr=1';
          const here = r.media.replace(/ scrollY=.*$/, '');
          return {
            ok: all && wide <= r.w && n('lane') === info.rows && cut.length === 0 && !!long && n('time') === info.rows && r.tall - r.low <= 0.5 &&
              r.over <= 0.5 && here === want,
            media: r.media, own: true,
            text: [
              r.read.length + ' rows of ' + info.rows + (all ? '' : ' (' + n('shown') + ' SHOWN)'),
              wide <= r.w ? 'no sideways scroll' : 'A SIDEWAYS SCROLL: the page is ' + wide + ' px wide in ' + r.w,
              n('lane') === info.rows ? 'every row shows its lane' : 'ONLY ' + n('lane') + ' rows show their lane',
              cut.length ? 'CUT or not shown: ' + cut.map((x) => x.name + ' (' + x.text + ' px in ' + x.box + ')').join(', ') : 'every headline is whole',
              'the ' + info.long_headline.length + '-character one ' + (long ? '(' + long.text + ' px) has its news beside it' : 'HAS NO NEWS beside it'),
              n('time') === info.rows ? 'every row shows its time' : 'ONLY ' + n('time') + ' rows show their time',
              r.tall - r.low <= 0.5 ? 'the rows are one height (' + r.tall + ' px)' : 'THE ROWS ARE NOT ONE HEIGHT (' + r.low + ' to ' + r.tall + ' px)',
              r.over <= 0.5 ? 'no taller than their two lines' : 'A ROW IS ' + r.over + ' px TALLER than its two lines',
              ...(here === want ? [] : ['NOT the window asked for (' + want + ')']),
            ].join('; '),
          };
        } finally {
          await size(W);
        }
      });

      await check('k', theme, async () => {
        await trend();
        const r = await evalPage((L) => ({ ...L.week(), doc: document.documentElement.scrollHeight, y: Math.round(scrollY), h: innerHeight, media: L.media() }));
        await shot(theme + '-week');
        const week = r.cols.map((c) => c.day);
        const gaps = r.cols.filter((c) => !/\d/.test(c.text.replace(/^\w+ \d+( \w+)?/, ''))).map((c) => c.day);
        const line = (id) => r.lines.find((x) => x.id === id) || { text: 'no line', days: ['no line'], whole: false };
        const wrong = [];
        told.trend.threads.forEach((x, i) => {
          const l = line('thread-' + i);
          if (l.text !== x.title || !l.whole) wrong.push('"' + x.title + '" reads "' + l.text + '"');
          if (l.days.join() !== x.days.join()) wrong.push('"' + x.title + '" stands on ' + (l.days.join(' ') || 'no day') + ', not ' + x.days.join(' '));
        });
        told.trend.built_on.forEach((x, i) => {
          if (line('built-' + i).days.join() !== x.days.join()) wrong.push('built-on ' + (i + 1) + ' stands on ' + line('built-' + i).days.join(' '));
        });
        told.trend.still_open.forEach((x, i) => {
          if (line('open-' + i).days.join() !== (x.since || '')) wrong.push('open ' + (i + 1) + ' starts on ' + (line('open-' + i).days.join(' ') || 'no day') + ', not ' + x.since);
        });
        const hidden = r.lines.filter((x) => !x.shown).length;
        const last = px(Math.max(0, ...r.lines.map((x) => x.bottom)));
        const days = week.length === 7 && week[6] === info.day && gaps.join() === info.trend.gaps.join();
        return {
          ok: r.lines.length === lines && hidden === 0 && last <= r.h && r.doc <= r.h && r.y === 0 && days && wrong.length === 0, media: r.media,
          text: r.lines.length + ' lines of ' + lines + ' (' + hidden + ' not shown) under ' + week.length + ' days with ' + gaps.length + ' gaps' + (days ? '' : ' (NOT the week of ' + info.day + ' with ' + info.trend.gaps.length + ')') +
            ', the last ends at ' + last + ' px of ' + r.h + ', the document is ' + r.doc + ' px' + (r.doc <= r.h ? '' : ', TALLER than the window') + '; ' +
            (wrong.length ? 'WRONG: ' + wrong.join('; ') : 'every title is whole, every mark on its day'),
        };
      });

      await check('l', theme, async () => {
        await trend();
        const r = await evalPage((L) => ({ words: L.words(), n: L.week().lines.length, media: L.media() }));
        return {
          ok: r.n === lines && r.words > 0 && r.words <= TREND_WORDS, media: r.media,
          text: r.words + ' words before a click, ' + TREND_WORDS + ' at most (margin ' + (TREND_WORDS - r.words) + '), ' + r.n + ' lines',
        };
      });

      await check('m', theme, async () => {
        await trend();
        const read = [];
        let media = '';
        for (const [i, x] of told.trend.threads.entries()) {
          const id = 'thread-' + i;
          await click((L, a) => document.querySelector('[data-row="' + a + '"] > button[aria-expanded="false"]'), id, 'thread ' + (i + 1));
          await waitFor((L, a) => !!document.querySelector('[data-opened="' + a + '"]'), id, 'thread ' + (i + 1) + ' to open');
          await settle((L) => [...document.querySelectorAll('[data-opened]')].map((e) => e.getBoundingClientRect().bottom));
          const r = await evalPage((L, a) => {
            const opened = [...document.querySelectorAll('[data-opened]')];
            const e = document.querySelector('[data-opened="' + a.id + '"]');
            const b = e.getBoundingClientRect();
            const text = (e.innerText || '').replace(/\s+/g, ' ');
            const l = L.week().lines.find((y) => y.id === a.id);
            return {
              one: opened.length === 1, text: text.includes(a.text), named: a.labels.every((d) => text.includes(d)), top: b.top, bottom: L.px(b.bottom), shown: L.shown(e),
              lane: l.shown && l.days.join() === a.days, y: Math.round(scrollY), h: innerHeight, media: L.media(),
            };
          }, { id, text: x.text.replace(/\s+/g, ' '), labels: x.days.map(dayLabel), days: x.days.join() });
          read.push(r);
          media = r.media;
          if (i === 0) await shot(theme + '-thread');
          // The same press closes it: each thread is opened from the page as it stands.
          await evalPage((L, a) => document.querySelector('[data-row="' + a + '"] > button').click(), id);
          await waitFor(() => !document.querySelector('[data-opened]'), null, 'thread ' + (i + 1) + ' to close');
        }
        const bad = read.map((r, i) => (r.one && r.text && r.named && r.shown && r.lane && r.top >= 0 && r.bottom <= r.h && r.y === 0 ? null
          : 'thread ' + (i + 1) + ': ' + [r.one ? '' : 'NOT the only one open', r.text ? '' : 'its text is NOT whole', r.named && r.lane ? '' : 'its days DO NOT show',
            r.bottom <= r.h && r.shown ? '' : 'it ends at ' + r.bottom + ' px, OUTSIDE the window', r.y === 0 ? '' : 'the page SCROLLED ' + r.y + ' px'].filter(Boolean).join(', '))).filter(Boolean);
        return {
          ok: read.length === info.trend.threads && bad.length === 0, media,
          text: read.length + ' threads opened one at a time; ' + (bad.length ? bad.join('; ') : 'each shows its whole text and its days, the lowest ends at ' + px(Math.max(...read.map((r) => r.bottom))) + ' px of ' + H + ', the page not scrolled'),
        };
      });

      await check('n', theme, async () => {
        const kept = readFileSync(info.trend.file);
        rmSync(info.trend.file);
        const n = asked.length;
        try {
          await trend('the week with no trend told');
          const r = await evalPage((L) => ({ ...L.week(), press: L.buttons(/^Tell the week/).map((b) => L.shown(b) && !b.disabled), doc: document.documentElement.scrollHeight, h: innerHeight, media: L.media() }));
          await shot(theme + '-untold');
          const told_ = r.cols.filter((c) => !info.trend.gaps.includes(c.day));
          const counted = told_.length === 5 && told_.every((c) => (c.text.replace(/^\w+ \d+( \w{3}\b)?/, '').match(/\d+/g) || []).length >= 4);
          const quiet = asked.length === n && !existsSync(info.trend.file);
          return {
            ok: r.cols.length === 7 && counted && r.lines.length === 0 && r.press.length === 1 && r.press[0] && r.doc <= r.h && quiet, media: r.media,
            text: r.cols.length + ' days from the stories alone, ' + (counted ? 'each kept one with its counts' : 'NOT every kept one with its counts') + ', ' + r.lines.length + ' lanes, ' + r.press.length + ' press to tell the week' +
              (r.press.length === 1 && r.press[0] ? '' : ' (ONE that works is asked for)') + '; ' + (quiet ? 'nothing was asked but reads and no trend was kept' : 'SOMETHING WAS ASKED: ' + (asked.slice(n).join(', ') || 'a trend was kept')),
          };
        } finally {
          writeFileSync(info.trend.file, kept);
        }
      });

      await check('o', theme, async () => {
        try {
          await size(BAND_W);
          await trend();
          const r = await evalPage((L, said) => ({ ...L.week(), said: said.map(L.read), wide: document.documentElement.scrollWidth, w: innerWidth, h: innerHeight, media: L.media() }), [told.trend.overview, told.trend.heading]);
          await shot(theme + '-week-narrow');
          const said = r.said.every((x) => x && x.hidden === 0);
          const want = 'theme=' + theme + ' scheme=' + theme + ' ' + BAND_W + '×' + H + ' dpr=1 scrollY=0';
          const cut = told.trend.threads.filter((x, i) => { const l = r.lines.find((y) => y.id === 'thread-' + i); return !l || l.text !== x.title || !l.whole; });
          const out = r.lines.filter((x) => !x.inside);
          return {
            ok: r.wide <= r.w && said && r.cols.length === 7 && r.lines.length === lines && cut.length === 0 && out.length === 0 && r.media === want, media: r.media, own: true,
            text: [
              r.wide <= r.w ? 'no sideways scroll' : 'A SIDEWAYS SCROLL: the page is ' + r.wide + ' px wide in ' + r.w,
              said ? "the week's words are whole" : "THE WEEK'S WORDS ARE NOT WHOLE",
              r.cols.length + ' days and ' + r.lines.length + ' lines of ' + lines,
              cut.length ? 'CUT: ' + cut.map((x) => x.title).join(', ') : 'every title is whole',
              out.length ? 'PAST THE WEEK: ' + out.map((x) => x.id).join(', ') : 'every lane and its age ends inside the week',
              ...(r.media === want ? [] : ['NOT the window asked for (' + want + ')']),
            ].join('; '),
          };
        } finally {
          await size(W);
        }
      });

      await check('p', theme, async () => {
        await trend();
        const label = dayLabel(info.earlier);
        await click((L, a) => document.querySelector('a[data-day="' + a + '"]'), info.earlier, "the earlier day's column");
        await waitFor((L, a) => document.querySelector('h1').innerText.trim() === 'Story' && L.rows().length === a, info.earlier_rows, 'Story on ' + label);
        const r = await evalPage((L, a) => ({ rows: L.rows().length, label: L.leaves(a).length > 0, kept: document.body.innerText.includes('as its stories were kept'), media: L.media() }), label);
        await click(() => [...document.querySelectorAll('header nav a')].find((a) => a.innerText.trim() === 'Story'), null, "Story's tab");
        await waitFor((L, a) => L.rows().length === a, info.rows, "today's rows from Story's tab");
        return {
          ok: r.label && r.kept && r.rows === info.earlier_rows, media: r.media,
          text: 'the column of ' + label + ' opens Story on ' + (r.label ? 'that day' : 'ANOTHER DAY') + ', ' + r.rows + ' rows of ' + info.earlier_rows + "; Story's tab is today again, " + info.rows + ' rows',
        };
      });

      await check('q', theme, async () => {
        const kept = readFileSync(info.trend.file);
        try {
          await trend();
          const a = await evalPage((L) => ({ ...L.week(), media: L.media() }));
          const wrong = [];
          for (const x of onLane) {
            const k = a.ticks.find((y) => y.i === x.i);
            if (!k || k.day !== x.day || k.line !== 'thread-' + x.thread || !k.shown)
              wrong.push('finished ' + (x.i + 1) + ' is ' + (k ? 'on ' + k.day + ' of ' + k.line + (k.shown ? '' : ', NOT shown') : 'not a tick') + ', not on ' + x.day + ' of thread-' + x.thread);
          }
          if (a.ticks.length !== onLane.length) wrong.push(a.ticks.length + ' ticks');
          // An open item's thread is the last thread line above it; one of no thread stands under the built-on lines.
          const over = (id) => a.lines.slice(0, a.lines.findIndex((l) => l.id === id)).map((l) => l.id).filter((l) => /^(thread|built)-/.test(l)).pop();
          told.trend.still_open.forEach((x, i) => {
            const want = x.thread === null ? 'built-' + (info.trend.built_on - 1) : 'thread-' + x.thread;
            if (over('open-' + i) !== want) wrong.push('open ' + (i + 1) + ' is under ' + over('open-' + i) + ', not ' + want);
          });
          const old = JSON.parse(kept);
          old.trend.finished = old.trend.finished.map((x) => x.text);
          for (const x of old.trend.still_open) delete x.thread;
          writeFileSync(info.trend.file, JSON.stringify(old));
          await trend('the week as it was kept before');
          const b = await evalPage((L) => ({ ...L.week(), doc: document.documentElement.scrollHeight, h: innerHeight }));
          await shot(theme + '-week-before');
          const order = b.lines.map((l) => l.id.replace(/-\d+$/, '')).filter((x, i, l) => x !== l[i - 1]).join(' ');
          const listed = b.lines.length === lines + onLane.length && b.ticks.length === 0 && order === 'thread built open finished';
          return {
            ok: onLane.length > 0 && wrong.length === 0 && listed && b.doc <= b.h, media: a.media,
            text: (wrong.length ? 'WRONG: ' + wrong.join('; ') : onLane.length + ' finished are ticks on their thread and day, ' + told.trend.still_open.filter((x) => x.thread !== null).length + ' open are under their thread and the rest on their own') +
              '; kept without the fields: ' + b.lines.length + ' lines, ' + b.ticks.length + ' ticks, ' + (listed ? 'every item in its own list' : 'NOT every item in its own list (' + order + ')') + ', the document is ' + b.doc + ' px',
          };
        } finally {
          writeFileSync(info.trend.file, kept);
        }
      });

      await check('r', theme, async () => {
        const kept = readFileSync(info.trend.file);
        const fill = (l, n) => Array.from({ length: n }, (_, i) => l[i % l.length]);
        const read = [];
        const NAMES = { placed: 'with the fields', spread: 'an open item on every thread', listed: 'without the fields' };
        try {
          for (const way of Object.keys(NAMES)) {
            const o = JSON.parse(kept);
            const t = o.trend;
            for (const k of ['overview', 'heading']) t[k] = fill(t[k].split(' '), WHOLE[k]).join(' ');
            [t.threads, t.built_on, t.finished, t.still_open] = [fill(t.threads, 8), fill(t.built_on, 8), fill(t.finished, 12), fill(t.still_open, 12)]; // trend.py's clean() keeps no more
            if (way === 'spread') t.still_open = t.still_open.map((x, i) => ({ ...x, thread: i % 8 }));
            if (way === 'listed') [t.finished, t.still_open] = [t.finished.map((x) => x.text), t.still_open.map((x) => ({ text: x.text, since: x.since }))];
            writeFileSync(info.trend.file, JSON.stringify(o));
            await trend('the largest week');
            const a = await evalPage((L, said) => ({ ...L.week(), said: said.map(L.read), doc: document.documentElement.scrollHeight, words: L.words(), h: innerHeight, media: L.media() }), [t.overview, t.heading]);
            await shot(theme + '-largest-' + way);
            const count = (w, k) => w.lines.filter((l) => l.id.startsWith(k + '-')).length;
            const kind = (m) => (m.id === 'more-built' ? 'built' : m.id === 'more-finished' ? 'finished' : 'open');
            const folds = (k) => a.more.filter((m) => kind(m) === k).reduce((n, m) => n + m.n, 0);
            const wrong = [];
            if (!a.said.every((x) => x && x.hidden === 0)) wrong.push("THE WEEK'S WORDS ARE NOT WHOLE");
            if (a.doc > a.h) wrong.push('the document is ' + a.doc + ' px, TALLER than the window');
            const hidden = [...a.lines, ...a.more].filter((x) => !x.shown || x.bottom > a.h).length;
            if (hidden) wrong.push(hidden + ' lines NOT shown');
            if (count(a, 'thread') !== 8) wrong.push('ONLY ' + count(a, 'thread') + ' threads');
            if (count(a, 'finished') + a.ticks.length + folds('finished') !== 12) wrong.push(count(a, 'finished') + ' finished, ' + a.ticks.length + ' ticks and +' + folds('finished') + ' are NOT 12');
            if (count(a, 'open') + folds('open') !== 12) wrong.push(count(a, 'open') + ' open and +' + folds('open') + ' are NOT 12');
            if (count(a, 'built') + folds('built') !== 8) wrong.push(count(a, 'built') + ' built-on and +' + folds('built') + ' are NOT 8');
            if (!a.more.some((m) => /^((Still )?open )?\+\d+ (more )?open$/i.test(m.text))) wrong.push('no +N open');
            // The oldest first: under each thread, and among those of none, nothing folded is older than what shows.
            const older = (i) => t.still_open[i].since || '';
            t.still_open.forEach((x, i) => {
              if (a.lines.some((l) => l.id === 'open-' + i)) return;
              const later = t.still_open.findIndex((y, k) => (y.thread ?? null) === (x.thread ?? null) && older(k) > older(i) && a.lines.some((l) => l.id === 'open-' + k));
              if (later >= 0) wrong.push('open ' + (i + 1) + ' is folded and the younger ' + (later + 1) + ' shows');
            });
            // Each +N opens its rest in place.
            await evalPage(() => [...document.querySelectorAll('[data-more] > button')].forEach((e) => e.click()));
            await settle((L) => L.week().lines.length);
            const b = await evalPage((L) => L.week());
            if (count(b, 'open') !== 12 || count(b, 'built') !== 8 || count(b, 'finished') + b.ticks.length !== 12)
              wrong.push('opened, ONLY ' + count(b, 'open') + ' open, ' + count(b, 'built') + ' built-on and ' + (count(b, 'finished') + b.ticks.length) + ' finished');
            t.still_open.forEach((x, i) => {
              const over = b.lines.slice(0, b.lines.findIndex((l) => l.id === 'open-' + i)).map((l) => l.id).filter((l) => /^(thread|built)-/.test(l)).pop();
              const want = x.thread === null || x.thread === undefined ? 'built-7' : 'thread-' + x.thread;
              if (over !== want) wrong.push('open ' + (i + 1) + ' opened under ' + over + ', not ' + want);
            });
            read.push({ wrong, media: a.media, text: NAMES[way] + ' ' + a.doc + ' px of ' + a.h + ', ' + count(a, 'open') + ' open shown and +' + folds('open') + ', ' + count(a, 'built') + ' built-on and +' + folds('built') + ', ' + count(a, 'finished') + ' finished and +' + folds('finished') + ', ' + a.words + ' words' });
          }
        } finally {
          writeFileSync(info.trend.file, kept);
        }
        const wrong = read.flatMap((r) => r.wrong);
        return {
          ok: read.length === 3 && wrong.length === 0, media: read[0].media,
          text: 'the largest week under ' + WHOLE.overview + ' and ' + WHOLE.heading + ' words: ' + read.map((r) => r.text).join('; ') + '; ' + (wrong.length ? 'WRONG: ' + wrong.join('; ') : 'the words are whole, none is folded before a younger one, and each +N opens the rest in place'),
        };
      });

      await check('s', theme, async () => {
        const NEEDS = 'Telling the week needs your key: add it on Agent.';
        const kept = readFileSync(info.trend.file);
        // The server runs the fake model, so its health is answered in the page as a server with no key answers it.
        const { identifier } = await send('Page.addScriptToEvaluateOnNewDocument', {
          source: 'const get = window.fetch; window.fetch = async (u, o) => { const r = await get(u, o); if (!String(u).endsWith("/api/health")) return r;' +
            ' const h = await r.json(); return new Response(JSON.stringify({ ...h, fake: false, agent: { ...h.agent, present: false } }), { status: r.status }); };',
        });
        const read = [];
        try {
          for (const told_ of [true, false]) {
            if (!told_) rmSync(info.trend.file);
            await trend('the week with no key');
            await waitFor((L) => L.leaves('no key').length > 0, null, 'the page to hear there is no key');
            const r = await evalPage((L, needs) => {
              const says = [...document.querySelectorAll('p')].filter((e) => (e.innerText || '').replace(/\s+/g, ' ').trim() === needs);
              const press = L.buttons(/^Tell the week/);
              return {
                says: says.length, shown: says.every(L.shown), link: says.every((e) => !!e.querySelector('a[href="#/agent"]')), off: press.length === 1 && press[0].disabled,
                lanes: L.week().lines.length, doc: document.documentElement.scrollHeight, h: innerHeight, words: L.words(), media: L.media(),
              };
            }, NEEDS);
            await shot(theme + '-no-key-' + (told_ ? 'told' : 'untold'));
            read.push({
              ...r, ok: r.says === 1 && r.shown && r.link && r.off && r.lanes > 0 === told_ && r.doc <= r.h && r.words <= (told_ ? TREND_WORDS : UNTOLD_WORDS),
              text: (told_ ? 'a week told: ' : 'none told: ') + (r.off ? 'the press is off' : 'THE PRESS IS NOT OFF') + ', ' +
                (r.says === 1 && r.shown && r.link ? 'the line says why' : 'THE LINE SAYING WHY SHOWS ' + (r.shown ? r.says : 0) + ' TIMES') + ', the document is ' + r.doc + ' px' +
                (r.doc <= r.h ? '' : ', TALLER than the window') + ', ' + r.words + ' words',
            });
          }
        } finally {
          await send('Page.removeScriptToEvaluateOnNewDocument', { identifier });
          writeFileSync(info.trend.file, kept);
        }
        return { ok: read.length === 2 && read.every((r) => r.ok), media: read[0].media, text: 'with no key, ' + read.map((r) => r.text).join('; ') };
      });

      await check('t', theme, async () => {
        await today();
        await click((L) => L.rows()[0], null, 'the first row');
        await waitFor(() => !!document.querySelector('div[class~="border-accent"][class*="border-l-"]'), null, 'a decision of his under the first row');
        const r = await evalPage((L) => {
          const his = [...document.querySelectorAll('div[class~="border-accent"][class*="border-l-"]')];
          const probe = document.body.appendChild(document.createElement('span'));
          const colour = (v) => {
            probe.style.color = 'var(' + v + ')';
            return getComputedStyle(probe).color;
          };
          const accent = colour('--accent');
          const plain = colour('--border');
          probe.remove();
          const edges = his.map((d) => getComputedStyle(d).borderLeftColor);
          return { n: his.length, accent, plain, off: edges.filter((c) => c !== accent).length, first: edges[0], media: L.media() };
        });
        return {
          ok: r.n > 0 && r.off === 0 && r.accent !== r.plain, media: r.media,
          text: r.n + ' of his decisions under the first row, ' + (r.off === 0 ? 'each edge his colour ' + r.accent : r.off + ' WITH AN EDGE OF ' + r.first + ', not his colour ' + r.accent) +
            ' (the plain border is ' + r.plain + ')',
        };
      });

      await check('u', theme, async () => {
        const kept = readFileSync(info.trend.file);
        const wrong = [];
        const NAMES = { overview: 'the week in words', heading: 'where it is heading' };
        const say = (o) => evalPage((L, a) => ({ overview: L.read(a.overview), heading: L.read(a.heading), days: Math.min(...L.week().cols.map((c) => c.box.top)), doc: document.documentElement.scrollHeight, h: innerHeight, media: L.media() }), o);
        try {
          await trend();
          const r = await say(told.trend);
          for (const k of Object.keys(NAMES))
            if (!r[k]) wrong.push(NAMES[k] + ' is NOT on the page before a press');
            else if (r[k].hidden || r[k].bottom > r.days) wrong.push(NAMES[k] + ' has ' + r[k].hidden + ' parts NOT shown and ends at ' + px(r[k].bottom) + ' px, the week begins at ' + px(r.days));
          if (r.overview && r.heading && !(r.heading.top >= r.overview.bottom && r.heading.size < r.overview.size)) wrong.push('where it is heading is NOT under the week in words, smaller');
          // Longer than a week shows whole: cut at the word, and the rest opens in place.
          const o = JSON.parse(kept);
          for (const [k, n] of Object.entries(WHOLE)) o.trend[k] = Array.from({ length: n + 60 }, (_, i) => told.trend[k].split(' ')[i % told.trend[k].split(' ').length]).join(' ');
          writeFileSync(info.trend.file, JSON.stringify(o));
          await trend('a week of more words');
          const cut = await say(Object.fromEntries(Object.entries(WHOLE).map(([k, n]) => [k, o.trend[k].split(' ').slice(0, n).join(' ').replace(/[,;:.]+$/, '') + '…'])));
          for (const k of Object.keys(NAMES)) if (!cut[k] || cut[k].hidden) wrong.push(NAMES[k] + ' of ' + (WHOLE[k] + 60) + ' words does NOT show its first ' + WHOLE[k]);
          if (cut.doc > cut.h) wrong.push('cut, the document is ' + cut.doc + ' px, TALLER than the window');
          await shot(theme + '-words-cut');
          for (const [i, k] of Object.keys(NAMES).entries()) {
            await click((L, a) => L.buttons(/^Read the rest$/)[a], i, 'a press that reads the rest of ' + NAMES[k]);
            await waitFor((L) => L.buttons(/^Show less$/).length === 1, null, NAMES[k] + ' to open');
            await settle();
            const whole = await say(o.trend);
            if (!whole[k] || whole[k].hidden) wrong.push(NAMES[k] + ' opened is NOT whole');
            if (i === 0) await shot(theme + '-words-opened');
            await click((L) => L.buttons(/^Show less$/)[0], null, 'Show less');
            await waitFor((L) => L.buttons(/^Read the rest$/).length === 2, null, NAMES[k] + ' to close');
            await settle();
          }
          const n = (k) => told.trend[k].split(' ').length + ' words in ' + r[k].lines + ' lines of ' + r[k].size + ' px';
          return {
            ok: wrong.length === 0, media: r.media,
            text: wrong.length ? 'WRONG: ' + wrong.join('; ') : 'read without a press, whole: the week in words (' + n('overview') + ') over where it is heading (' + n('heading') + '), over the week; of ' +
              (WHOLE.overview + 60) + ' and ' + (WHOLE.heading + 60) + ' words the first ' + WHOLE.overview + ' and ' + WHOLE.heading + ' show and the rest opens in place',
          };
        } catch (e) {
          if (wrong.length) throw new Error(wrong.join('; ') + '; ' + e.message);
          throw e;
        } finally {
          writeFileSync(info.trend.file, kept);
        }
      });

      await check('v', theme, async () => {
        const c = info.carried;
        const n = asked.length;
        const day = dayLabel(c.day);
        await today();
        const a = await evalPage((L, id) => {
          const row = document.querySelector('[data-session="' + id + '"] button[aria-expanded]');
          const flat = (e) => ((e && e.innerText) || '').replace(/\s+/g, ' ').trim();
          const title = row && row.querySelector('[title]');
          return {
            row: flat(row), title: title ? title.textContent : null, open: Number((/(\d+) open/.exec(flat(row)) || [])[1] || 0),
            band: Number((/(\d+) STILL OPEN/i.exec(flat(document.querySelector('[data-band]'))) || [])[1] || 0),
            ids: L.rows().filter((x) => /^Session [0-9a-f]{8}\b/.test((x.querySelector('[title]') || {}).textContent || '')).length,
          };
        }, c.id);
        const wrong = [];
        if (a.title !== c.headline) wrong.push('its row is titled "' + a.title + '", not "' + c.headline + '"');
        if (!a.row.includes('from ' + day)) wrong.push('its row does not say the line is from ' + day);
        if (a.open !== c.open.length) wrong.push('its row counts ' + a.open + ' open, not ' + c.open.length);
        if (a.band !== info.open) wrong.push('the band counts ' + a.band + ' still open, not ' + info.open);
        if (a.ids) wrong.push(a.ids + ' rows are titled by an id');
        await click((L, id) => document.querySelector('[data-session="' + id + '"] button[aria-expanded]'), c.id, 'its row');
        await waitFor((L, id) => !!document.querySelector('[data-session="' + id + '"] button[aria-expanded="true"]'), c.id, 'its row to open');
        await settle();
        const b = await evalPage((L, id) => {
          const flat = (e) => ((e && e.innerText) || '').replace(/\s+/g, ' ').trim();
          const box = document.querySelector('[data-session="' + id + '"]');
          return { big: flat(L.byHead(/^Big picture · as it stood on /)), open: flat(L.byHead(/^Still open · \d+ · as it stood on /)), all: flat(box), media: L.media() };
        }, c.id);
        await shot(theme + '-carried');
        const said = (t, what, head) => { if (!t.toLowerCase().startsWith(head.toLowerCase())) wrong.push('opened, no ' + what + ' as it stood on ' + day); };
        said(b.big, 'big picture', 'Big picture · as it stood on ' + day);
        said(b.open, 'open items', 'Still open · ' + c.open.length + ' · as it stood on ' + day);
        if (!b.big.includes(c.big_picture)) wrong.push('its big picture is not whole');
        const lost = c.open.filter((x) => !b.open.includes(x)).length;
        if (lost) wrong.push(lost + ' of its open items do not show');
        if (!/2 commits/.test(b.all)) wrong.push("today's own commits do not show");
        if (asked.length !== n) wrong.push('SOMETHING WAS ASKED: ' + asked.slice(n).join(', '));
        return {
          ok: wrong.length === 0, media: b.media,
          text: wrong.length ? 'WRONG: ' + wrong.join('; ') : 'the session begun the day before is titled "' + a.title + '", from ' + day + ', with its ' + a.open + ' open among the band\'s ' + a.band +
            '; opened, its big picture and each open item as they stood then, and today\'s 2 commits; no row is titled by an id; nothing was asked of a model',
        };
      });

      await check('w', theme, async () => {
        const files = [info.telling.file, info.telling.earlier].map((f) => [f, readFileSync(f)]);
        const [t, before] = files.map(([, b]) => JSON.parse(b).telling);
        const n = asked.length;
        const wrong = [];
        const read = () => evalPage((L) => {
          const flat = (e) => ((e && e.innerText) || '').replace(/\s+/g, ' ').trim();
          const card = document.querySelector('[data-telling]');
          return {
            card: flat(card), day: card && card.dataset.telling, above: !!card && card.getBoundingClientRect().bottom <= document.querySelector('[data-band]').getBoundingClientRect().top,
            items: [...document.querySelectorAll('[data-item]')].map((e) => ({ id: e.dataset.item, text: flat(e), on: [...e.querySelectorAll('button[data-rests]')].map((b) => ({ id: b.dataset.rests, name: flat(b) })), shown: L.shown(e) })),
            lines: (document.body.innerText.match(/The day is not told yet: Refresh tells it\./g) || []).length, media: L.media(),
          };
        });
        /** Each item is whole and names the sessions it rests on, each by the start of its headline. */
        const holds = (r, tell, whose) => {
          if (!r.card.includes(tell.standing)) wrong.push(whose + ' standing sentences are not whole');
          const want = ['waiting', 'next'].flatMap((k) => tell[k].map((x, i) => ({ ...x, id: k + '-' + i })));
          if (r.items.length !== want.length) wrong.push(whose + ' telling shows ' + r.items.length + ' items of ' + want.length);
          for (const x of want) {
            const e = r.items.find((y) => y.id === x.id);
            if (!e || !e.shown || !e.text.includes(x.text)) wrong.push(x.id + ' does not show whole');
            else if (/ since \w{3} \d/.test(e.text) !== !!x.since || (x.since && !e.text.includes(' since ' + dayLabel(x.since)))) wrong.push(x.id + ' DOES NOT SAY since ' + (x.since ? dayLabel(x.since) : 'nothing'));
            else if (e.on.map((y) => y.id).join() !== x.sessions.join()) wrong.push(x.id + ' rests on ' + (e.on.map((y) => y.id).join() || 'nothing'));
            else if (!e.on.every((y) => y.name.length > 8 && tell.sessions.find((s) => s.id === y.id).title.startsWith(y.name.replace(/…$/, '')))) wrong.push(x.id + ' does not name its session: ' + e.on.map((y) => y.name).join(', '));
          }
          return want;
        };
        /** Press what is given, and the session's row is the one open, its head in the window. */
        const opens = async (find, arg, id, what) => {
          await evalPage(() => scrollTo(0, 0));
          await click(find, arg, what);
          await waitFor((L, s) => { const e = document.querySelector('[data-session="' + s + '"] button[aria-expanded="true"]'); return !!e && L.shown(e); }, id, what + ' to open its session');
          await settle((L) => Math.round(scrollY) + ':' + document.body.innerText.length);
          const r = await evalPage((L, s) => {
            const open = [...document.querySelectorAll('[data-session] button[aria-expanded="true"]')];
            const b = open[0].getBoundingClientRect();
            return { one: open.length === 1 && open[0].parentElement.dataset.session === s, top: b.top, bottom: b.bottom };
          }, id);
          if (!r.one || r.top < 56 || r.bottom > H) wrong.push(what + ' opens ' + (r.one ? 'its session OUTSIDE the window' : 'ANOTHER session'));
        };
        let media = '';
        let pressed = 0;
        try {
          await today();
          const a = await read();
          media = a.media;
          if (!a.above) wrong.push('the telling is NOT above the band');
          if (a.day !== info.day || /a story changed since/.test(a.card)) wrong.push('it does not read as today\'s, as told');
          for (const x of holds(a, t, "today's")) {
            for (const s of x.sessions) {
              const here = await evalPage((L, id) => !!document.querySelector('[data-session="' + id + '"]'), s);
              await opens((L, q) => document.querySelector('[data-item="' + q[0] + '"] button[data-rests="' + q[1] + '"]'), [x.id, s], s, x.id);
              if (!here) {
                if (!(await evalPage((L, day) => L.leaves(day).length > 0, dayLabel(x.days[x.sessions.indexOf(s)])))) wrong.push(x.id + ' DOES NOT OPEN the day its story is on');
                await today();
              }
              pressed += 1;
            }
          }
          await today();
          await opens(() => document.querySelector('[data-item="waiting-0"] [data-words]'), null, t.waiting[0].sessions[0], 'the words of waiting-0');
          await shot(theme + '-telling-opened');
          const brought = await evalPage(() => Math.round(scrollY));
          for (const nth of ['second', 'third']) {
            await opens(() => document.querySelector('[data-item="waiting-0"] [data-words]'), null, t.waiting[0].sessions[0], 'a ' + nth + ' press of waiting-0, its row open,');
            const y = await evalPage(() => Math.round(scrollY));
            if (!brought || y !== brought) wrong.push('a ' + nth + ' press of waiting-0, its row open, leaves the page at ' + y + ' px, NOT at the row (' + brought + ')');
          }
          // The tiles' read fails: the telling is the stories' own, and is there.
          const { identifier } = await send('Page.addScriptToEvaluateOnNewDocument', {
            source: 'const get = window.fetch; window.fetch = async (u, o) => (String(u).endsWith("/api/stories/overview") ? new Response("{}", { status: 500 }) : get(u, o));',
          });
          try {
            await today();
            const alone = await read();
            if (alone.day !== info.day || alone.items.length !== t.waiting.length + t.next.length || alone.lines) wrong.push("without the tiles' read the telling IS NOT THERE" + (alone.lines ? ' and the page says it is not told' : ''));
          } finally {
            await send('Page.removeScriptToEvaluateOnNewDocument', { identifier });
          }

          rmSync(info.telling.file);
          await today();
          const y = await read();
          await shot(theme + '-telling-yesterday');
          if (y.day !== info.earlier || !y.card.toLowerCase().includes(dayLabel(info.earlier).toLowerCase())) wrong.push("yesterday's does not say its day");
          if (!/Refresh tells today/.test(y.card)) wrong.push('it does not say that Refresh tells today');
          const old = holds(y, before, "yesterday's");
          for (const x of old)
            for (const s of x.sessions) {
              await today();
              await opens((L, q) => document.querySelector('[data-item="' + q[0] + '"] button[data-rests="' + q[1] + '"]'), [x.id, s], s, "yesterday's " + x.id);
              const on = await evalPage((L, day) => L.leaves(day).length > 0, dayLabel(info.earlier));
              if (on !== (s !== info.carried.id)) wrong.push("yesterday's " + x.id + ' opened on ' + (on ? 'its day' : 'today'));   // one that goes on today opens on today's page
              pressed += 1;
            }

          rmSync(info.telling.earlier);
          await today();
          const none = await read();
          await shot(theme + '-telling-none');
          if (none.day !== null || none.lines !== 1) wrong.push('with none told, the line that says so shows ' + none.lines + ' times');
          if (asked.length !== n) wrong.push('SOMETHING WAS ASKED: ' + asked.slice(n).join(', '));
        } finally {
          for (const [f, b] of files) writeFileSync(f, b);
        }
        return {
          ok: wrong.length === 0, media,
          text: wrong.length ? 'WRONG: ' + wrong.join('; ') : "with or without the tiles' read, the standing sentences and " + t.waiting.length + ' waiting and ' + t.next.length + ' next show whole above the band, each names its session, ' + [...t.waiting, ...t.next].filter((x) => x.since).length + ' of them since an earlier day; ' + pressed +
            " presses each opened the session named, in the window, and one more brought it back; with none today, yesterday's with its day; with neither, one line; nothing was asked of a model",
        };
      });

      await check('z', theme, async () => {
        const stories = dirname(dirname(dirname(info.telling.earlier)));
        const before = new Date(Date.parse(info.earlier + 'T00:00:00Z') - 86400000).toISOString().slice(0, 10);
        const [f, g] = [info.earlier, before].map((d) => join(stories, d, info.carried.id + '.json'));
        const kept = readFileSync(f);
        const c = info.carried;
        const wrong = [];
        const n = asked.length;
        try {
          const o = JSON.parse(kept);
          writeFileSync(g, JSON.stringify({ ...o, day: before }));
          writeFileSync(f, JSON.stringify({ ...o, story: { ...o.story, headline: '', big_picture: '', now: '', route: [], decisions: [], open: [] } }));
          await today();
          await click(() => document.querySelector('button[aria-label="The day before"]'), null, 'the step to the day before');
          await waitFor((L, a) => L.rows().length === a, info.earlier_rows, "the earlier day's rows");
          await settle();
          const look = () => evalPage((L, id) => {
            const flat = (e) => ((e && e.innerText) || '').replace(/\s+/g, ' ').trim();
            const row = document.querySelector('[data-session="' + id + '"]');
            const title = row && row.querySelector('[title]');
            return {
              title: title ? title.textContent : null, row: flat(row), big: flat(L.byHead(/^Big picture · as it stood on /)), open: flat(L.byHead(/^Still open · \d+ · as it stood on /)),
              names: [...document.querySelectorAll('[data-item] button[data-rests="' + id + '"]')].map(flat), media: L.media(),
            };
          }, c.id);
          const a = await look();
          if (a.title !== c.headline) wrong.push('its row is titled "' + a.title + '"');
          if (!a.row.includes('from ' + dayLabel(before)) || !/Nothing told that day/.test(a.row)) wrong.push('its row does not say that the line is from ' + dayLabel(before) + ' and nothing was told that day');
          if (!a.names.length || !a.names.every((x) => x.length > 8 && c.headline.startsWith(x.replace(/…$/, '')))) wrong.push('the item that rests on it names it "' + a.names.join(', ') + '"');
          await click((L, id) => document.querySelector('[data-item] button[data-rests="' + id + '"]'), c.id, 'the item that rests on it');
          await waitFor((L, id) => !!document.querySelector('[data-session="' + id + '"] button[aria-expanded="true"]'), c.id, 'its row to open');
          await settle();
          const b = await look();
          await shot(theme + '-earlier-tools-alone');
          if (!b.big.includes(c.big_picture) || !c.open.every((x) => b.open.includes(x))) wrong.push('opened, it does NOT show where it stood');
          if (asked.length !== n) wrong.push('SOMETHING WAS ASKED');
          return {
            ok: wrong.length === 0, media: a.media,
            text: wrong.length ? 'WRONG: ' + wrong.join('; ') : 'on ' + dayLabel(info.earlier) + ' a session of tools alone is titled "' + a.title + '", from ' + dayLabel(before) + '; the telling\'s item names it "' + a.names[0] + '" and opens it, with where it stood; nothing was asked of a model',
          };
        } finally {
          writeFileSync(f, kept);
          rmSync(g, { force: true });
        }
      });

      await check('y', theme, async () => {
        const files = [info.telling.file, info.telling.earlier].map((f) => [f, readFileSync(f)]);
        const n = asked.length;
        const back = (k) => new Date(Date.parse(info.day + 'T00:00:00Z') - k * 86400000).toISOString().slice(0, 10);
        const made = [];
        try {
          for (const [f] of files) rmSync(f);
          for (const k of [3, 2]) {
            const o = JSON.parse(files[1][1]);
            o.day = back(k);
            o.telling.standing = 'SAMPLE: as it was told ' + k + ' days back.';
            const dir = dirname(info.telling.earlier).replace(info.earlier, back(k));
            made.push([existsSync(dirname(dir)) ? dir : dirname(dir)]);
            mkdirSync(dir, { recursive: true });
            writeFileSync(join(dir, info.project + '.json'), JSON.stringify(o));
          }
          await today();
          const r = await evalPage((L) => {
            const card = document.querySelector('[data-telling]');
            return { day: card && card.dataset.telling, text: ((card && card.innerText) || '').replace(/\s+/g, ' '), shown: L.shown(card), media: L.media() };
          });
          await shot(theme + '-telling-days-off');
          const latest = r.shown && r.day === back(2) && r.text.includes('told 2 days back.') && r.text.toLowerCase().includes('where ' + dayLabel(back(2)).toLowerCase() + ' stood');
          return {
            ok: latest && asked.length === n, media: r.media,
            text: 'with tellings kept two and three days back and none since, today opens on ' + (r.day === null ? 'NONE' : 'the one of ' + dayLabel(r.day)) + (latest ? ', the latest, with its day' : ', NOT the one of ' + dayLabel(back(2)) + ' with its day') +
              (asked.length === n ? '; nothing was asked of a model' : '; SOMETHING WAS ASKED'),
          };
        } finally {
          for (const [d] of made) rmSync(d, { recursive: true, force: true });
          for (const [f, b] of files) writeFileSync(f, b);
        }
      });

      await check('x', theme, async () => {
        const kept = readFileSync(info.telling.file);
        const more = 'before the next stage of the ledgers move begins and the announcement goes out to everyone on the sample list tomorrow morning at nine'.split(' ');
        const words = (s, n) => { const w = s.split(' '); while (w.length < n) w.push(more[w.length % more.length]); return w.slice(0, n).join(' '); };
        const fill = (l, n) => Array.from({ length: n }, (_, i) => ({ ...l[i % l.length], text: words(l[i % l.length].text, 20) }));
        try {
          const o = JSON.parse(kept);
          Object.assign(o.telling, { standing: words(o.telling.standing, 60), waiting: fill(o.telling.waiting, 5), next: fill(o.telling.next, 4) }); // story.py's clean_day() keeps no more
          for (const x of [...o.telling.waiting, ...o.telling.next]) x.since = info.earlier;
          o.read = {}; // as if no telling had read these stories
          writeFileSync(info.telling.file, JSON.stringify(o));
          await today();
          const r = await evalPage(glance, FIRST_ROWS);
          await shot(theme + '-telling-fullest');
          const g = glanced(r);
          const read = () => evalPage(() => ({ items: document.querySelectorAll('[data-item]').length, next: document.querySelectorAll('[data-item^="next-"]').length, folded: [...document.querySelectorAll('[data-telling-more]')].reduce((n, e) => n + Number((/\+(\d+)/.exec(e.innerText) || [])[1] || 0), 0),
            waiting: document.querySelectorAll('[data-item^="waiting-"]').length, stale: /a story changed since/.test((document.querySelector('[data-telling]') || {}).innerText || '') }));
          const a = await read();
          await evalPage(() => [...document.querySelectorAll('[data-telling-more]')].forEach((e) => e.click()));
          await settle();
          const b = await read();
          const whole = a.items + a.folded === 9 && b.items === 9;
          const both = a.waiting >= 3 && a.next >= 3;
          // With nothing next, what waits on him has that room.
          writeFileSync(info.telling.file, JSON.stringify({ ...o, telling: { ...o.telling, next: [] } }));
          await today();
          const alone = glanced(await evalPage(glance, FIRST_ROWS));
          await shot(theme + '-telling-nothing-next');
          const c = await read();
          const room = alone.ok && c.waiting === 5 && c.folded === 0;
          return {
            ok: g.ok && whole && both && room && a.stale && r.words <= MAX_WORDS, media: r.media,
            text: 'the fullest telling: ' + g.text + ', ' + r.words + ' words; ' + a.waiting + ' of the 5 that wait on him and ' + a.next + ' of the 4 next show' + (both ? '' : ', TOO FEW OF ONE') + (a.folded ? ' and +' + a.folded + (whole ? ' open in place' : ' DO NOT ALL OPEN') : whole ? '' : ', NOT ALL') + '; ' +
              (a.stale ? 'it says that a story changed since' : 'IT DOES NOT SAY that a story changed since') + '; with nothing next ' + (room ? 'all 5 that wait on him show on one screen' : c.waiting + ' of the 5 that wait on him show, ' + alone.text),
          };
        } finally {
          writeFileSync(info.telling.file, kept);
        }
      });

      await check('aa', theme, async () => {
        const kept = readFileSync(info.telling.file);
        try {
          const o = JSON.parse(kept);
          for (const k of ['waiting', 'next']) o.telling[k] = LONG[k].map((text, i) => ({ ...o.telling[k][i % o.telling[k].length], text, since: undefined }));
          o.telling.waiting[4].since = info.earlier;
          writeFileSync(info.telling.file, JSON.stringify(o));
          await today();
          const r = await evalPage(glance, FIRST_ROWS);
          await shot(theme + '-telling-long');
          const g = glanced(r);
          const n = await evalPage((L) => {
            const seen = (k) => [...document.querySelectorAll('[data-item^="' + k + '-"]')].filter((e) => L.shown(e) && e.getBoundingClientRect().bottom <= innerHeight).length;
            return { waiting: seen('waiting'), next: seen('next'), more: [...document.querySelectorAll('[data-telling-more]')].map((e) => e.innerText.trim()) };
          });
          return {
            ok: g.ok && n.next >= 2 && n.waiting >= 3, media: r.media,
            text: 'five long ones waiting and four next: ' + (n.next >= 2 ? '' : 'ONLY ') + n.next + ' of the 4 next show before a click and ' + n.waiting + ' of the 5 waiting' + (n.more.length ? ' (' + n.more.join(', ') + ')' : '') + '; ' + g.text,
          };
        } finally {
          writeFileSync(info.telling.file, kept);
        }
      });

      await check('h', theme, async () => {
        const mine = errors.slice(before);
        return {
          ok: mine.length === 0,
          text: mine.length === 0 ? 'no console error and no exception in this pass (' + loads + ' page loads so far)'
            : mine.length + ' in this pass: ' + mine.slice(0, 5).map((e) => 'at ' + e.where + ': ' + e.text).join(' ; ') +
              (mine.length > 5 ? ' ; and ' + (mine.length - 5) + ' more' : ''),
        };
      });

      await check('i', theme, async () => {
        await today();
        const r = await evalPage((L) => ({
          theme: document.documentElement.dataset.theme, dark: matchMedia('(prefers-color-scheme: dark)').matches,
          bg: getComputedStyle(document.body).backgroundColor, media: L.media(),
        }));
        bg[theme] = r.bg;
        const want = 'theme=' + theme + ' scheme=' + theme + ' ' + W + '×' + H + ' dpr=1';
        const seen = [...mediaSeen[theme], r.media.replace(/ scrollY=.*$/, '')];
        const one = seen.every((m) => m === want);
        const differs = theme === THEMES[0] || bg[THEMES[0]] !== r.bg;
        return {
          ok: r.theme === theme && r.dark === (theme === 'dark') && one && differs, media: r.media,
          text: 'the page is ' + r.theme + ' on a ' + (r.dark ? 'dark' : 'light') + ' scheme, background ' + r.bg +
            (differs ? '' : ' (THE SAME as ' + THEMES[0] + ')') + '; ' + seen.length + ' readings, ' + (one ? 'every one at ' + want : 'NOT every one at ' + want + ': ' + [...new Set(seen)].join(' | ')),
        };
      });
    }

    // The verdict: every check asked for, by its own line in each theme. A check with no line is red.
    const reds = [];
    for (const c of CHECKS) for (const t of THEMES) if (results[c][t] !== true) reds.push('(' + c + ') ' + t + (results[c][t] === undefined ? ' has no reading' : ''));
    say(reds.length ? 'WALK RED (' + reds.length + '): ' + reds.join(', ') : 'WALK GREEN: ' + CHECKS.length + ' checks (' + CHECKS.join(' ') + ') in ' + THEMES.join(' and '));
    process.exitCode = reds.length ? 1 : 0;
  } catch (e) {
    say('WALK RED: could not walk (at ' + where + '): ' + e.message);
    process.exitCode = 1;
  } finally {
    clearTimeout(watchdog);
    stop();
  }
}

main();
