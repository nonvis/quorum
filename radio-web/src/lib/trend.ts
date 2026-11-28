import type { Trend, TrendDay, TrendView } from './types';
import { usd } from './story';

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

/** "since Tue 13 Oct", or null when the day it opened is not in the window. */
export function sinceText(since: string | null | undefined): string | null {
  return since ? `since ${dayLabel(since)}` : null;
}

/** The first sentence of a big picture, for the timeline. */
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

export interface TimelineRow {
  day: string;
  label: string;
  today: boolean;
  gap: boolean;
  counts: string;
  outputs: string;
  /** The first sentence of the day's first big picture ('' for a gap). */
  line: string;
}

/** The timeline as shown: the API's order (oldest first, today last), each day labelled; a gap stays a gap. */
export function timelineRows(days: readonly TrendDay[]): TimelineRow[] {
  const last = days.length ? days[days.length - 1].day : null;
  return days.map((d) => ({
    day: d.day,
    label: dayLabel(d.day),
    today: d.day === last,
    gap: !d.has_story,
    counts: dayCounts(d),
    outputs: d.has_story ? outputsText(d.outputs) : '',
    line: d.has_story ? firstSentence(d.big_pictures[0]) : '',
  }));
}

/** Whether any day of the window has a story kept (else there is nothing to tell). */
export const anyStory = (days: readonly TrendDay[]) => days.some((d) => d.has_story);

// ── the told trend ────────────────────────────────────────────────────────────────────────────────────

export type TrendSectionKey = 'threads' | 'built_on' | 'finished' | 'still_open' | 'heading';

export const SECTION_TITLE: Record<TrendSectionKey, string> = {
  threads: 'Threads',
  built_on: 'Built on earlier decisions',
  finished: 'Finished',
  still_open: 'Still open',
  heading: 'Where it’s heading',
};

/** The sections after the overview, in their fixed order; an empty one is left out. */
export function trendSections(t: Trend): TrendSectionKey[] {
  const has: Record<TrendSectionKey, boolean> = {
    threads: t.threads.length > 0,
    built_on: t.built_on.length > 0,
    finished: t.finished.length > 0,
    still_open: t.still_open.length > 0,
    heading: !!t.heading.trim(),
  };
  return (Object.keys(SECTION_TITLE) as TrendSectionKey[]).filter((k) => has[k]);
}

/** What a press cost: "one call · $0.02", or "kept from before · $0.00" when no story had changed. */
export function tellCost(r: Pick<TrendView, 'cost_usd' | 'cached'>): string {
  return r.cached ? 'kept from before · $0.00 — no story changed since' : `one call · ${usd(r.cost_usd)}`;
}

/** The kept trend's line: "Told for Sun 11 Oct – Sat 17 Oct · $0.02". */
export function toldText(t: Pick<Trend, 'window' | 'cost_usd'>): string {
  return `Told for ${dayLabel(t.window.from)} – ${dayLabel(t.window.to)} · ${usd(t.cost_usd)}`;
}
