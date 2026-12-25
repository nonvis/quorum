import type { OutputKind, Trend, TrendDay, TrendView } from './types';
import { cut, usd } from './story';

// ── days ──────────────────────────────────────────────────────────────────────────────────────────────

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** A KST day (YYYY-MM-DD) as "Sat 28 Nov"; read as a calendar date, so no time zone can move it. */
export function dayLabel(day: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!m) return day;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return `${WEEKDAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

/** The days a thread moved on: "Mon 12 Oct · Sat 17 Oct". */
export function daysText(days: readonly string[]): string {
  return days.map(dayLabel).join(' · ');
}

/** The first sentence of a big picture, for a day's hover. */
export function firstSentence(s: string | null | undefined): string {
  const t = (s ?? '').replace(/\s+/g, ' ').trim();
  const m = /^(.+?[.!?])(?=\s|$)/.exec(t);
  return m ? m[1] : t;
}

const n = (k: number, one: string, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;

/** "3 sessions · 5 decisions (2 yours)", "1 session · no decisions", or "no story kept" for a gap. */
export function dayCounts(d: TrendDay): string {
  if (!d.has_story) return 'no story kept';
  const all = d.decisions_you + d.decisions_claude;
  const decisions = all === 0 ? 'no decisions' : `${n(all, 'decision')}${d.decisions_you ? ` (${d.decisions_you} yours)` : ''}`;
  return `${n(d.sessions, 'session')} · ${decisions}`;
}

/** What came out that day, by count, zeros left out: "4 notes, 2 commits, 1 push". */
export function outputsText(o: TrendDay['outputs']): string {
  return [
    o.notes ? n(o.notes, 'note') : '',
    o.commits ? n(o.commits, 'commit') : '',
    o.pushes ? n(o.pushes, 'push', 'pushes') : '',
    o.servers ? n(o.servers, 'server') : '',
  ].filter(Boolean).join(', ');
}

/** One column of the week: a KST day, its counts by kind in Story's order; a day with no story kept is hollow. */
export interface StripDay {
  day: string;
  /** "Thu 24"; the first column and a 1st say the month too: "Fri 1 Jan". */
  label: string;
  today: boolean;
  gap: boolean;
  sessions: number;
  you: number;
  claude: number;
  kinds: [OutputKind, number][];
  /** The day in words: its label, its counts, the first sentence of its first big picture. */
  hover: string;
}

/** The week as seven columns, as the API orders them (oldest first, today last). */
export function strip(days: readonly TrendDay[]): StripDay[] {
  return days.map((d, i) => {
    const full = dayLabel(d.day);
    const kinds: [OutputKind, number][] = [['note', d.outputs.notes], ['commit', d.outputs.commits], ['push', d.outputs.pushes], ['server', d.outputs.servers]];
    const said = [dayCounts(d), d.has_story ? outputsText(d.outputs) : ''].filter(Boolean).join(' · ');
    const line = d.has_story ? firstSentence(d.big_pictures[0]) : '';
    return {
      day: d.day,
      label: i === 0 || d.day.endsWith('-01') ? full : full.split(' ').slice(0, 2).join(' '),
      today: i === days.length - 1,
      gap: !d.has_story,
      sessions: d.sessions,
      you: d.decisions_you,
      claude: d.decisions_claude,
      kinds: kinds.filter(([, n]) => n > 0),
      hover: `${full}: ${said}${line ? `. ${line}` : ''}`,
    };
  });
}

/** Whether any day of the window has a story kept (else there is nothing to tell). */
export const anyStory = (days: readonly TrendDay[]) => days.some((d) => d.has_story);

// ── the told trend ────────────────────────────────────────────────────────────────────────────────────

/** Whole days from one KST date to another. */
const daysBetween = (from: string, to: string) => Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000);

/**
 * The columns a thread (or a built-on item) stands on, first to last. A trend told on an earlier day can name a
 * day that has left the strip: `before`, drawn at the left edge, never dropped.
 */
export function threadLane(days: readonly string[], week: readonly string[]): { cols: number[]; before: boolean } {
  const cols = [...new Set(days)].map((d) => week.indexOf(d)).filter((c) => c >= 0);
  return { cols: cols.sort((a, b) => a - b), before: days.some((d) => d < week[0]) };
}

export interface OpenLane {
  col: number;
  /** Open since before the week: it comes in at the left edge. */
  before: boolean;
  /** "4d", "today"; "7d+" when the day it opened is not known, only that it was before the told week. */
  age: string;
  hover: string;
}

/** A still-open item: from the day it opened to today. `toldFrom` is the first day of the week the trend was told for. */
export function openLane(since: string | null, week: readonly string[], toldFrom: string): OpenLane {
  const today = week[week.length - 1];
  if (!since) return { col: 0, before: true, age: `${daysBetween(toldFrom, today) + 1}d+`, hover: `open from before ${dayLabel(toldFrom)}` };
  const age = daysBetween(since, today);
  return {
    col: Math.max(0, week.indexOf(since)),
    before: since < week[0],
    age: age > 0 ? `${age}d` : 'today',
    hover: age > 0 ? `open ${n(age, 'day')}, since ${dayLabel(since)}` : 'open since today',
  };
}

/**
 * A finished item as its line, however it was kept: a bare line, or one with its day and its thread since Tell asks for
 * them. Everything that shows one reads it here, so a tree that draws neither shows a week told with them as a plain one.
 */
export const finishedLine = (x: Trend['finished'][number]): string => (typeof x === 'string' ? x : x.text);

/** An item with its place in the told list, which names its row. */
export interface Item {
  i: number;
  text: string;
}
export interface Tick extends Item {
  day: string;
  col: number;
}
export interface OpenItem extends Item {
  since: string | null;
}

/**
 * Where each finished and open item is drawn: a finished one as a tick on its thread's lane on its day, an open one
 * under its thread, the oldest first. One that names no thread of this trend, or a finished one with no day on the
 * strip, stays in its own list below, as every item of a trend told before these fields does. None is dropped.
 */
export function placed(t: Trend, week: readonly string[]): { threads: { ticks: Tick[]; open: OpenItem[] }[]; finished: Item[]; open: OpenItem[] } {
  const threads = t.threads.map(() => ({ ticks: [] as Tick[], open: [] as OpenItem[] }));
  const finished: Item[] = [];
  const open: OpenItem[] = [];
  t.finished.forEach((x, i) => {
    const text = finishedLine(x);
    const { day, thread } = typeof x === 'string' ? { day: null, thread: null } : x;
    const col = day ? week.indexOf(day) : -1;
    const at = threads[thread ?? -1];
    if (at && day && col >= 0) at.ticks.push({ i, text, day, col });
    else finished.push({ i, text });
  });
  t.still_open
    .map((x, i) => ({ i, text: x.text, since: x.since, thread: x.thread }))
    .sort((a, b) => (a.since ?? '').localeCompare(b.since ?? ''))
    .forEach(({ thread, ...x }) => (threads[thread ?? -1]?.open ?? open).push(x));
  return { threads, finished, open };
}

/** An item's one line before a click, cut at a word. */
export const lineOf = (text: string) => cut(text, 42);

// ── a week with more than its page holds ──────────────────────────────────────────────────────────────

/** The room of the week's words and the lanes on a 1440×900 page (the strip stands between them), in px, and the words such a page may say before a click. */
const PAGE_PX = 566;
const PAGE_WORDS = 420;
/** What the page says beside its words, days and lanes: the tabs, four projects, the press, the told line, the words' and the strip's labels; and the badge that a story changed, with the press's "again". */
const FRAME_WORDS = 57;
const STALE_WORDS = 5;
/** The line that says telling the week needs a key. */
const KEY_WORDS = 10;
/** The oldest of a list that stay while anything else can fold. */
const KEEP = 2;
/** About how much of a thread's title one line holds. */
const TITLE_CHARS = 46;

/** How the week's words stand over the strip: how many show before the rest is a press away; at least how much one line holds, how tall it is, and in how many columns they run. */
const WORDS = {
  overview: { label: 'The week in words', max: 130, chars: 68, line: 22, cols: 2 },
  heading: { label: 'Where it’s heading', max: 50, chars: 160, line: 20, cols: 1 },
} as const;
/** Their labels are two lines each, the least a row of them can be. */
const LABEL_PX = 33;
/** The space around them, and between the two. */
const WORDS_PAD = 19;
const WORDS_GAP = 6;
/** What the press that opens the rest takes of a line. */
const REST_CHARS = 16;

const wordsOf = (s: string) => s.split(/\s+/).filter(Boolean).length;

export interface WeekWord {
  key: keyof typeof WORDS;
  label: string;
  text: string;
  /** What is read before a press: the text whole, or its first words when it is longer than a told week's are. */
  shown: string;
  cut: boolean;
}

/** The week in words, then where it is heading: what a told week is read by, over its picture. */
export function weekWords(t: Pick<Trend, 'overview' | 'heading'>): WeekWord[] {
  return (['overview', 'heading'] as const).flatMap((key) => {
    const text = t[key].trim();
    if (!text) return [];
    const { label, max } = WORDS[key];
    const isCut = wordsOf(text) > max;
    const shown = isCut ? `${text.split(/\s+/).slice(0, max).join(' ').replace(/[,;:.]+$/, '')}…` : text;
    return [{ key, label, text, shown, cut: isCut }];
  });
}

/** The room the week's words leave its lanes, in px. */
export const lanesPx = (t: Pick<Trend, 'overview' | 'heading'>): number =>
  weekWords(t).reduce((px, w, i) => {
    const { chars, line, cols } = WORDS[w.key];
    const lines = Math.ceil((w.shown.length + (w.cut ? REST_CHARS : 0)) / chars);
    return px - (i === 0 ? WORDS_PAD : WORDS_GAP) - Math.max(LABEL_PX, Math.ceil(lines / cols) * line);
  }, PAGE_PX);
/** The lines a list takes with `shown` of its `all`: what is folded is one line more, its +N. */
const linesOf = (all: number, shown: number) => (shown < all ? shown + 1 : all);

export interface Folded {
  /** The height of a line; a thread's is 4 px more. */
  row: number;
  /** Each thread's ticks and its open items, the oldest first, of which `shown` are lines of their own. */
  threads: { ticks: Tick[]; open: OpenItem[]; shown: number }[];
  open: OpenItem[];
  shown: number;
  finished: Item[];
  /** How many of what finished show, three on a line; the rest are its +N, the last of a line. */
  done: number;
  /** How many of the built-on items are lines of their own. */
  built: number;
  /** The open items under the threads share one +N, since even one for each thread is too much. */
  gathered: boolean;
}

/**
 * The told week as its page holds it: one screen, and few enough words. The week's own words never give way: the longest
 * list of open items gives first, its youngest folding into one "+N more open" (as a long route folds into +N on Story),
 * then the next longest, down to the two oldest of each. A page still too tall folds what was built on, then what
 * finished, a line at a time, then those two, and last the threads' own +N into one.
 */
export function folded(t: Trend, week: readonly StripDay[], stale: boolean, noKey = false): Folded {
  const p = placed(t, week.map((d) => d.day));
  const lists = [...p.threads.map((x) => x.open), p.open];
  const shown = lists.map((l) => l.length);
  let built = t.built_on.length;
  let done = p.finished.length;
  let gathered = false;
  const loose = lists.length - 1;
  const room = lanesPx(t);
  const doneLines = () => Math.ceil(linesOf(p.finished.length, done) / 3);
  const titles = t.threads.reduce((n, x) => n + Math.max(1, Math.ceil(x.title.length / TITLE_CHARS)), 0);

  const lines = () => linesOf(t.built_on.length, built) + lists.reduce((n, l, k) => n + (gathered && k !== loose ? 0 : linesOf(l.length, shown[k])), gathered ? 1 : 0) + doneLines();
  const px = (row: number) => {
    const sections = [t.threads, t.built_on, p.open, p.finished].filter((l) => l.length > 0).length;
    return sections * 7 + t.threads.length * (row + 4) + (titles - t.threads.length) * 18 + lines() * row;
  };
  const said = (l: readonly { text: string }[], n: number, each: number) => l.slice(0, n).reduce((w, x) => w + wordsOf(lineOf(x.text)) + each, n < l.length ? 3 : 0);
  const words = () =>
    FRAME_WORDS + (stale ? STALE_WORDS : 0) + (noKey ? KEY_WORDS : 0) +
    week.reduce((w, d) => w + wordsOf(d.label) + (d.today ? 1 : 0) + (d.gap ? 0 : 1 + (d.you ? 1 : 0) + (d.claude ? 1 : 0) + d.kinds.length), 0) +
    t.threads.reduce((w, x) => w + wordsOf(x.title), 1) +
    (t.built_on.length ? 2 : 0) + said(t.built_on, built, 0) +
    lists.reduce((w, l, k) => w + (l.length ? (k === loose ? 2 : 1) : 0) + said(l, shown[k], 1), 0) +
    (p.finished.length ? 1 : 0) + said(p.finished, done, 0) +
    weekWords(t).reduce((w, x) => w + wordsOf(x.shown) + (x.cut ? 3 : 0), 0);

  /** One line less: the first fold takes two items, since +1 would take the line it saves. */
  const less = (all: number, n: number) => (n === all ? all - 2 : n - 1);
  for (;;) {
    const tall = px(20) > room;
    if (!tall && words() <= PAGE_WORDS) break;
    /** The longest list that can give one line and still show `least`. */
    const longest = (least: number) =>
      lists.reduce((most, l, k) => (less(l.length, shown[k]) >= least && (most < 0 || shown[k] >= shown[most]) ? k : most), -1);
    let k = longest(KEEP);
    if (k < 0 && tall) {
      if (less(t.built_on.length, built) >= 0) {
        built = less(t.built_on.length, built);
        continue;
      }
      if (doneLines() > 1) {
        done = 3 * (doneLines() - 1) - 1;
        continue;
      }
      k = longest(0);
      if (k < 0 && !gathered && p.threads.filter((x) => x.open.length > 0).length > 1) {
        gathered = true;
        p.threads.forEach((_, i) => (shown[i] = 0));
        continue;
      }
    }
    if (k < 0) break;
    shown[k] = less(lists[k].length, shown[k]);
  }
  // A full week's lines draw closer together, so that it is one screen too.
  const row = t.threads.length + lines() > 18 || px(23) > room ? 20 : 23;
  return { row, threads: p.threads.map((x, k) => ({ ...x, shown: shown[k] })), open: p.open, shown: shown[loose], finished: p.finished, done, built, gathered };
}

// ── when something cannot be read ─────────────────────────────────────────────────────────────────────

/** What the page says of the kept files the server could not read, a line each; nothing when it read them all. */
export function unreadableText(u: TrendView['unreadable']): string[] {
  const out: string[] = [];
  if (u?.trend) out.push('The week told last cannot be read: its file is broken. Tell the week tells it again (one call); the broken file is kept beside it.');
  if (u?.stories.length) out.push(`${n(u.stories.length, 'kept story', 'kept stories')} of these days cannot be read, so a day may be missing work.`);
  return out;
}

/** What stands where the week does: a week already read stays when a later read fails (the server gone). */
export function weekShown(q: { isLoading: boolean }, read: boolean): 'week' | 'loading' | 'error' {
  return read ? 'week' : q.isLoading ? 'loading' : 'error';
}

/** What stands where the project tiles do: a server that is down is an error, never "No active project". */
export function tilesShown(q: { isLoading: boolean; isError: boolean; data: unknown }, active: number): 'tiles' | 'none' | 'loading' | 'error' {
  if (q.isLoading) return 'loading';
  if (q.isError && !q.data) return 'error';
  return active > 0 ? 'tiles' : 'none';
}

/** What a press cost: "one call · $0.02", or "kept from before · $0.00" when no story had changed. */
export function tellCost(r: Pick<TrendView, 'cost_usd' | 'cached'>): string {
  return r.cached ? 'kept from before · $0.00 — no story changed since' : `one call · ${usd(r.cost_usd)}`;
}

/** The kept trend's line: "Told for Sun 11 Oct – Sat 17 Oct · $0.02". */
export function toldText(t: Pick<Trend, 'window' | 'cost_usd'>): string {
  return `Told for ${dayLabel(t.window.from)} – ${dayLabel(t.window.to)} · ${usd(t.cost_usd)}`;
}
