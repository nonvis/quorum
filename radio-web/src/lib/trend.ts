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
    const { text, day, thread } = typeof x === 'string' ? { text: x, day: null, thread: null } : x;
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

/** What a press cost: "one call · $0.02", or "kept from before · $0.00" when no story had changed. */
export function tellCost(r: Pick<TrendView, 'cost_usd' | 'cached'>): string {
  return r.cached ? 'kept from before · $0.00 — no story changed since' : `one call · ${usd(r.cost_usd)}`;
}

/** The kept trend's line: "Told for Sun 11 Oct – Sat 17 Oct · $0.02". */
export function toldText(t: Pick<Trend, 'window' | 'cost_usd'>): string {
  return `Told for ${dayLabel(t.window.from)} – ${dayLabel(t.window.to)} · ${usd(t.cost_usd)}`;
}
