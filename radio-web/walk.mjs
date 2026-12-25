#!/usr/bin/env node
// Story's page, walked in headless Chrome (make web-walk; node 22 or later, no dependency).
//
// The bars the page was built to (one screen, read by looking) as a check that goes red when a change breaks
// one. It builds a SAMPLE day (scripts/story_sample.py) and the app into its own scratch, serves both with
// scripts/radio_web.py --fake on a free port with the clock pinned, and drives Chrome at 1440x900 over its
// DevTools port, once in light and once in dark ((j) alone has a narrower window, 1152x900):
//   (a) the day is one screen: every row ends inside the window, the document is no taller than it, nothing scrolled
//   (b) at most 400 words before a click
//   (c) the first row opened: right now and still open end inside the window, the page not scrolled
//   (d) the longest headline shows whole on the live row beside its news mark, and no row is taller than its lane makes it
//   (e) one step back shows the earlier day, and no Refresh
//   (f) the tabs are Story, Trend, Projects, Agent, and a link to a removed tab lands on Story
//   (g) the Terms dialog opens
//   (h) no console error and no exception anywhere in the walk
//   (i) light and dark both, the media state printed with every reading
//   (j) the narrow window, where a row is two lines: no sideways scroll, every row with its lane, its headline whole
//       (the longest beside its news mark) and its time, all one height and no taller than the two lines, all in the window
// (j) runs before (h), so (h) hears its window too, and hands the window back at 1440x900: (i) reads the page after it.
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
const MAX_WORDS = 400;
const WAIT_MS = 8000;
const WALK_MS = 180000;
const BUILD_MS = 120000;
const CHECKS = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j'];
const THEMES = ['light', 'dark'];
const TABS = ['Story', 'Trend', 'Projects', 'Agent'];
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
  return { rows, leaves, shown, px, media, byHead, buttons, words };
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
    });
    await send('Page.enable');
    await send('Runtime.enable');
    await send('Log.enable');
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
        const r = await evalPage((L) => {
          const rs = L.rows();
          return {
            n: rs.length, hidden: rs.filter((x) => !L.shown(x)).length, last: L.px(Math.max(0, ...rs.map((x) => x.getBoundingClientRect().bottom))),
            doc: document.documentElement.scrollHeight, y: Math.round(scrollY), h: innerHeight, media: L.media(),
          };
        });
        return {
          ok: r.n === info.rows && r.hidden === 0 && r.last <= r.h && r.doc <= r.h && r.y === 0, media: r.media,
          text: r.n + ' rows of ' + info.rows + ' (' + r.hidden + ' not shown), the last ends at ' + r.last + ' px of ' + r.h + ' (margin ' + px(r.h - r.last) + '), the document is ' + r.doc + ' px' +
            (r.doc <= r.h ? '' : ', TALLER than the window'),
        };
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
          const quiet = rs[rs.length - 1];
          return {
            ...out, found: true, text: L.px(range.getBoundingClientRect().width), box: L.px(box.width),
            room: L.px(cell.width - (news ? news.getBoundingClientRect().width + 8 : 0)), scroll: title.scrollWidth - title.clientWidth,
            shown: L.shown(title), inside: box.right <= cell.right + 0.5, news: L.shown(news),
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
          kept: document.body.innerText.includes('as its stories were kept'), media: L.media(),
        }), label);
        await shot(theme + '-earlier');
        return {
          ok: control >= 1 && r.label && r.kept && r.rows === info.earlier_rows && r.refresh === 0, media: r.media,
          text: 'one step back is ' + (r.label ? label : 'NOT ' + label) + ': ' + r.rows + ' rows of ' + info.earlier_rows + ', ' + r.refresh +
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
              read, last: L.px(Math.max(0, ...rs.map((x) => box(x).bottom))), h: innerHeight, w: innerWidth, wide: document.documentElement.scrollWidth, y: Math.round(scrollY),
              low: L.px(Math.min(...hs)), tall: L.px(Math.max(...hs)), over: L.px(Math.max(0, ...read.map((x) => x.over))), media: L.media(),
            };
          }, info.long_headline);
          await shot(theme + '-narrow');
          const n = (key) => r.read.filter((x) => x[key]).length;
          const all = r.read.length === info.rows && n('shown') === info.rows;
          const cut = r.read.filter((x) => !x.whole);
          const long = r.read.find((x) => x.long);
          const want = 'theme=' + theme + ' scheme=' + theme + ' ' + BAND_W + '×' + H + ' dpr=1 scrollY=0';
          return {
            ok: all && r.last <= r.h && r.wide <= r.w && n('lane') === info.rows && cut.length === 0 && !!long && n('time') === info.rows && r.tall - r.low <= 0.5 &&
              r.over <= 0.5 && r.media === want,
            media: r.media, own: true,
            text: [
              r.read.length + ' rows of ' + info.rows + (all ? '' : ' (' + n('shown') + ' SHOWN)') + ', the last ends at ' + r.last + ' px of ' + r.h +
                (r.last <= r.h ? ' (margin ' + px(r.h - r.last) + ')' : ', PAST THE WINDOW'),
              r.wide <= r.w ? 'no sideways scroll' : 'A SIDEWAYS SCROLL: the page is ' + r.wide + ' px wide in ' + r.w,
              n('lane') === info.rows ? 'every row shows its lane' : 'ONLY ' + n('lane') + ' rows show their lane',
              cut.length ? 'CUT or not shown: ' + cut.map((x) => x.name + ' (' + x.text + ' px in ' + x.box + ')').join(', ') : 'every headline is whole',
              'the ' + info.long_headline.length + '-character one ' + (long ? '(' + long.text + ' px) has its news beside it' : 'HAS NO NEWS beside it'),
              n('time') === info.rows ? 'every row shows its time' : 'ONLY ' + n('time') + ' rows show their time',
              r.tall - r.low <= 0.5 ? 'the rows are one height (' + r.tall + ' px)' : 'THE ROWS ARE NOT ONE HEIGHT (' + r.low + ' to ' + r.tall + ' px)',
              r.over <= 0.5 ? 'no taller than their two lines' : 'A ROW IS ' + r.over + ' px TALLER than its two lines',
              ...(r.media === want ? [] : ['NOT the window asked for (' + want + ')']),
            ].join('; '),
          };
        } finally {
          await size(W);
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
