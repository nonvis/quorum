import type {
  AgentModel,
  OutputKind,
  RouteState,
  RouteStop,
  SessionChecked,
  Spend,
  Story,
  StoryDecision,
  StoryEvent,
  StoryOutput,
  StorySession,
  Telling,
  TellingItem,
} from './types';
import { hm, span } from './format';

// ── money ─────────────────────────────────────────────────────────────────────────────────────────────

/** A cost: "$0.00", "<$0.01", "$0.42", "$1.20". A nonzero cost under a cent never reads as nothing. */
export function usd(n: number | null | undefined): string {
  if (!n || !Number.isFinite(n) || n <= 0) return '$0.00';
  if (n < 0.01) return '<$0.01';
  return `$${n.toFixed(2)}`;
}

/** A round amount without its cents: "$5", "$0.80", "$1.25". */
export function money(n: number): string {
  return Number.isInteger(n) ? `$${n}` : `$${n.toFixed(2)}`;
}

/** This month against the cap: "$0.42 of $20". */
export function spendText(s: Pick<Spend, 'usd' | 'cap_usd'>): string {
  return `${usd(s.usd)} of ${money(s.cap_usd)}`;
}

/** A model's price: "$3 / $15 per million tokens (in / out)". */
export function priceText(m: Pick<AgentModel, 'in' | 'out'>): string {
  return `${money(m.in)} / ${money(m.out)} per million tokens (in / out)`;
}

/** A model in the picker: "Sonnet 5.5 · $3 in, $15 out". */
export function modelOption(m: AgentModel): string {
  return `${m.name || m.id} · ${money(m.in)} in, ${money(m.out)} out`;
}

// ── sessions ──────────────────────────────────────────────────────────────────────────────────────────

/** Live ones first (still being written), then the most recently written. */
export function orderSessions(list: StorySession[]): StorySession[] {
  return [...list].sort((a, b) => Number(b.live) - Number(a.live) || Date.parse(b.last) - Date.parse(a.last));
}

/** How many items the most recent check added (decisions and outputs marked `new`). */
export function newCount(story: Story | null | undefined): number {
  if (!story) return 0;
  return story.decisions.filter((d) => d.new).length + story.outputs.filter((o) => o.new).length;
}

const plural = (n: number, one: string) => `${n} new ${one}${n === 1 ? '' : 's'}`;

/**
 * What a session's last check cost and found. `result` is from the refresh that just ran (its `session` event);
 * without one, the session's own `last_check_usd` says it ($0 = nothing was new, so no call was made, #134).
 * Null when the session has never been checked.
 */
export function checkText(s: Pick<StorySession, 'checked_at' | 'last_check_usd'>, result?: SessionChecked | null): string | null {
  if (result) {
    const days = result.earlier?.length ? `${result.earlier.map((d) => dayLabel(d, '')).join(', ')} told` : '';
    if (!result.changed) return `${usd(result.cost_usd)} — ${days ? `${days}, nothing new since` : 'nothing new'}`;
    const parts = [
      days,
      result.added.decisions ? plural(result.added.decisions, 'decision') : '',
      result.added.outputs ? plural(result.added.outputs, 'output') : '',
    ].filter(Boolean);
    return `${usd(result.cost_usd)} — ${parts.length ? parts.join(', ') : 'the story moved on'}`;
  }
  if (!s.checked_at) return null;
  return s.last_check_usd ? usd(s.last_check_usd) : '$0.00 — nothing new';
}

// ── what came out ─────────────────────────────────────────────────────────────────────────────────────

export const OUTPUT_ORDER: OutputKind[] = ['note', 'commit', 'push', 'server', 'file'];
export const OUTPUT_LABEL: Record<OutputKind, string> = {
  note: 'Notes',
  commit: 'Commits',
  push: 'Pushes',
  server: 'Servers',
  file: 'Files',
};

/** The outputs by kind, in a fixed order (notes, commits, pushes, servers, files); empty kinds left out. */
export function groupOutputs(outs: StoryOutput[]): [OutputKind, StoryOutput[]][] {
  const known = new Set<string>(OUTPUT_ORDER);
  const by = (k: OutputKind) => outs.filter((o) => (known.has(o.kind) ? o.kind : 'file') === k);
  return OUTPUT_ORDER.map((k) => [k, by(k)] as [OutputKind, StoryOutput[]]).filter(([, l]) => l.length > 0);
}

/** A note by its path, shortest readable form: "01_Projects/Quorum/35 - Story…" → "Quorum/35 - Story…". */
export function notePath(ref: string): string {
  const parts = ref.replace(/\.md$/, '').split('/').filter(Boolean);
  return parts.length > 2 ? parts.slice(-2).join('/') : parts.join('/');
}

// ── the last pick (per browser) ───────────────────────────────────────────────────────────────────────

export const PICK_KEY = 'quorum-radio-story-project';

function store(s?: Storage | null): Storage | null {
  if (s !== undefined) return s;
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

/** The project last picked on Story, or null (no storage, a private window, nothing saved). */
export function readPick(s?: Storage | null): string | null {
  try {
    return store(s)?.getItem(PICK_KEY) ?? null;
  } catch {
    return null;
  }
}

export function writePick(id: string, s?: Storage | null): void {
  try {
    store(s)?.setItem(PICK_KEY, id);
  } catch {
    /* not remembered: fine */
  }
}

/** The remembered project if it is still active, else the first active one, else none. */
export function choosePick(active: { id: string }[], remembered: string | null): string | null {
  if (remembered && active.some((p) => p.id === remembered)) return remembered;
  return active[0]?.id ?? null;
}

// ── a refresh, as its events tell it ──────────────────────────────────────────────────────────────────

export type RunPhase = 'idle' | 'starting' | 'running' | 'done' | 'failed';

export interface StoryRun {
  phase: RunPhase;
  job: string | null;
  project: string | null;
  /** The one session refreshed, or null for every session of the project. */
  session: string | null;
  logs: string[];
  /** Each checked session's result, by session id. */
  results: Record<string, SessionChecked>;
  /** A day of the project was told after them: today, or an earlier one they finished. */
  told: boolean;
  error: string | null;
  cost: number | null;
  startedAt: number | null;
}

export const IDLE_RUN: StoryRun = {
  phase: 'idle', job: null, project: null, session: null, logs: [], results: {}, told: false, error: null, cost: null, startedAt: null,
};

export const runBusy = (p: RunPhase) => p === 'starting' || p === 'running';

/** One event into the run. A reconnect gets the job's events again from `started`, so `started` starts over. */
export function reduceRun(r: StoryRun, ev: StoryEvent): StoryRun {
  switch (ev.event) {
    case 'started':
      return { ...r, phase: 'running', project: ev.project ?? r.project, logs: [], results: {}, told: false, error: null, cost: null };
    case 'log':
      return { ...r, logs: [...r.logs, ev.text].slice(-200) };
    case 'session': {
      const { id, changed, cost_usd, added, earlier } = ev;
      return { ...r, results: { ...r.results, [id]: { id, changed, cost_usd, added: added ?? { decisions: 0, outputs: 0 }, earlier } } };
    }
    case 'day':
      return { ...r, told: r.told || ev.told };
    case 'error':
      return { ...r, error: ev.message };
    case 'done':
      return { ...r, cost: ev.cost_usd };
    case 'exit':
      return { ...r, phase: ev.code === 0 ? 'done' : 'failed' };
  }
  return r;
}

// ── the day at a glance (#149): everything below is drawn from what the story already stores ──────────

const HOUR = 3_600_000;

/** Hours since the KST midnight that starts `day` (YYYY-MM-DD), whatever zone the host is in. */
export function kstHours(iso: string, day: string): number {
  return (Date.parse(iso) - Date.parse(`${day}T00:00:00+09:00`)) / HOUR;
}

/** Where a lane ends: an earlier day at 24:00; today at the next full hour, never before 06:00. */
export function laneHours(day: string, today: string, now: Date = new Date()): number {
  if (day !== today) return 24;
  const h = (now.getTime() - Date.parse(`${day}T00:00:00+09:00`)) / HOUR;
  return Number.isFinite(h) ? Math.min(24, Math.max(6, Math.ceil(h))) : 24;
}

export type MarkKind = 'you' | 'claude' | OutputKind;
export interface LaneMark {
  x: number;
  kind: MarkKind;
}
export interface Lane {
  start: number;
  end: number;
  live: boolean;
  /** Above the line: who decided. Marks of one minute sit `gap` apart so each one counts. */
  decisions: LaneMark[];
  /** Below the line: what came out. */
  outputs: LaneMark[];
}

const KNOWN_KINDS = new Set<string>(['note', 'commit', 'push', 'server', 'file']);
const kindOf = (o: StoryOutput): OutputKind => (KNOWN_KINDS.has(o.kind) ? o.kind : 'file');
const round1 = (n: number) => Math.round(n * 10) / 10;

/** One session on the day's time axis, `width` wide from 00:00 to `hours`. An item with no time is not drawn. */
export function lane(s: StorySession, day: string, hours: number, width: number, gap = 6): Lane {
  const x = (iso: string) => round1((Math.min(Math.max(kstHours(iso, day), 0), hours) / hours) * width);
  const start = x(s.started);
  const end = Math.max(x(s.last), start + 3);
  const ds = [...(s.story?.decisions ?? [])].filter((d) => d.at).sort((a, b) => Date.parse(a.at!) - Date.parse(b.at!));
  const true_ = ds.map((d) => x(d.at!));
  const place = (g: number) => {
    let last = -Infinity;
    return true_.map((t) => (last = Math.max(t, last + g)));
  };
  let placed = place(gap);
  // A crowd pushed past the session's end would read as decisions taken after it stopped: draw it closer together.
  const room = end + 8;
  if (placed.some((p, i) => p > true_[i] && p > room)) {
    const spread = placed[placed.length - 1] - true_[0];
    placed = place(Math.max(3.5, (gap * Math.max(room - true_[0], 0)) / spread));
  }
  const decisions: LaneMark[] = ds.map((d, i) => ({ x: round1(placed[i]), kind: d.by === 'you' ? 'you' : 'claude' }));
  const outputs = (s.story?.outputs ?? []).filter((o) => o.at).map((o) => ({ x: x(o.at!), kind: kindOf(o) as MarkKind }));
  return { start, end, live: s.live, decisions, outputs };
}

/** The lane's hour marks, every 3 hours from 00:00. */
export function laneTicks(hours: number, width: number): { x: number; label: string }[] {
  const out = [];
  for (let h = 0; h < hours; h += 3) out.push({ x: round1((h / hours) * width), label: `${String(h).padStart(2, '0')}:00` });
  return out;
}

export interface DayTotals {
  sessions: number;
  live: number;
  /** Sessions with a story. */
  told: number;
  you: number;
  claude: number;
  open: number;
  kinds: Record<OutputKind, number>;
}

const noKinds = (): Record<OutputKind, number> => ({ note: 0, commit: 0, push: 0, server: 0, file: 0 });

/** A story's counts: who decided, what came out by kind, what is open. */
export function storyCounts(story: Story | null | undefined): Pick<DayTotals, 'you' | 'claude' | 'open' | 'kinds'> {
  const kinds = noKinds();
  for (const o of story?.outputs ?? []) kinds[kindOf(o)] += 1;
  const you = (story?.decisions ?? []).filter((d) => d.by === 'you').length;
  return { you, claude: (story?.decisions.length ?? 0) - you, open: story?.open.length ?? 0, kinds };
}

/** What is open in a session: its story's list or, with no words today, what it left open on the day its line is from. */
export function openItems(s: Pick<StorySession, 'story' | 'carried'>): string[] {
  const own = s.story?.open ?? [];
  return own.length ? own : (s.carried?.open ?? []);
}

/** The day the open items shown are from, when they are not the story's own. */
export function openFrom(s: Pick<StorySession, 'story' | 'carried'>): string | null {
  return s.carried && !s.story?.open.length ? s.carried.day : null;
}

/** The day's band: every session's counts, added. */
export function dayTotals(sessions: StorySession[]): DayTotals {
  const t: DayTotals = { sessions: sessions.length, live: 0, told: 0, you: 0, claude: 0, open: 0, kinds: noKinds() };
  for (const s of sessions) {
    if (s.live) t.live += 1;
    t.open += openItems(s).length;
    if (!s.story) continue;
    t.told += 1;
    const c = storyCounts(s.story);
    t.you += c.you;
    t.claude += c.claude;
    for (const k of OUTPUT_ORDER) t.kinds[k] += c.kinds[k];
  }
  return t;
}

export type FlowEntry =
  | { type: 'decision'; at: string | null; d: StoryDecision }
  | { type: 'output'; at: string | null; o: StoryOutput }
  /** Commits with nothing else between them: one line, opened on a click. */
  | { type: 'commits'; at: string | null; to: string | null; list: StoryOutput[] };

/**
 * A story in the order it happened: decisions and outputs merged by their time (his decision before what came
 * out in the same minute, an item with no time last), then each run of commits folded into one entry.
 */
export function flow(story: Story): FlowEntry[] {
  const when = (at?: string | null) => (at ? Date.parse(at) : Infinity);
  const items = [
    ...story.decisions.map((d, i) => ({ t: when(d.at), rank: 0, i, e: { type: 'decision', at: d.at ?? null, d } as FlowEntry })),
    ...story.outputs.map((o, i) => ({ t: when(o.at), rank: 1, i, e: { type: 'output', at: o.at ?? null, o } as FlowEntry })),
  ].sort((a, b) => a.t - b.t || a.rank - b.rank || a.i - b.i);
  const out: FlowEntry[] = [];
  for (const { e } of items) {
    const prev = out[out.length - 1];
    if (e.type === 'output' && kindOf(e.o) === 'commit') {
      if (prev?.type === 'commits') {
        prev.list.push(e.o);
        prev.to = e.at;
      } else out.push({ type: 'commits', at: e.at, to: e.at, list: [e.o] });
    } else out.push(e);
  }
  return out;
}

/** Whether the `new` marks say anything: when every item carries one (a first check), none is shown. */
export function marksNew(story: Story): boolean {
  const items = [...story.decisions, ...story.outputs];
  return items.some((i) => i.new) && !items.every((i) => i.new);
}

/** A prompt as one line: paste tags gone, white space closed up. */
export function cleanPrompt(p: string | null | undefined): string {
  return (p ?? '').replace(/<\/?pasted_content[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
}

/** The text up to its first full stop, question or exclamation mark that ends a sentence. */
export function firstSentence(s: string | null | undefined): string {
  const t = (s ?? '').trim();
  const m = t.match(/^(.*?)[.!?](\s|$)/);
  return (m ? m[1] : t).trim();
}

/** At most `max` characters, cut at a word with an ellipsis. */
export function cut(s: string, max = 72): string {
  if (s.length <= max) return s;
  const head = s.slice(0, max + 1);
  const at = head.lastIndexOf(' ');
  return `${(at > 0 ? head.slice(0, at) : s.slice(0, max)).replace(/[\s,;:.]+$/, '')}…`;
}

/** What a session is about, in its own words: the headline (#150), else the big picture's first sentence; '' with neither. */
const about = (s?: Pick<Story, 'headline' | 'big_picture'> | null) => (s?.headline ?? '').trim() || firstSentence(s?.big_picture);

/** A row's one line: what today's story says it is about, else what an earlier day's did (carried), else the prompt, else the short id. */
export function rowTitle(s: Pick<StorySession, 'short' | 'first_prompt' | 'story' | 'carried'>, max = 72): string {
  return cut(about(s.story) || about(s.carried) || cleanPrompt(s.first_prompt) || `Session ${s.short}`, max);
}

/** What a row's title says on hover: its whole headline when it has one, when the session ran (KST), then its first prompt. */
export function rowHover(s: Pick<StorySession, 'started' | 'last' | 'first_prompt' | 'story' | 'carried'>): string {
  return [(s.story?.headline ?? s.carried?.headline ?? '').trim(), span(s.started, s.last), cleanPrompt(s.first_prompt)].filter(Boolean).join(' · ');
}

// ── the day in words ──────────────────────────────────────────────────────────────────────────────────

/**
 * The sessions an item rests on: each by its row's own title when that has one and else as the telling named it, and where a
 * click goes: `here` (its row), the kept day whose story of it the item reads, or nowhere once that day has gone.
 */
export function restsOn(
  item: Pick<TellingItem, 'sessions' | 'days'>, t: Pick<Telling, 'sessions'>, rows: StorySession[], days: string[],
): { id: string; name: string; to: 'here' | string | null }[] {
  return item.sessions.map((id, i) => {
    const row = rows.find((s) => s.id === id);
    const was = t.sessions.find((s) => s.id === id);
    const day = item.days?.[i] ?? was?.day;
    const name = cut((row && (about(row.story) || about(row.carried))) || was?.title || `Session ${id.slice(0, 8)}`, 26);
    return { id, name, to: row ? 'here' : day && days.includes(day) ? day : null };
  });
}

export interface Fold {
  /** How many of each list show before a click. */
  waiting: number;
  next: number;
  /** Waiting has Next's room beside its own: only the head of Next stands there, with how many are folded. */
  wide: boolean;
}

/**
 * What of a telling shows before a click, so the day under it stays in the window: about ten lines a list. A long Next folds
 * alone; when it is Waiting that is too long, Next gives up its place and folds whole before anything that waits on him does.
 */
export function foldTelling(t: Pick<Telling, 'waiting' | 'next'>): Fold {
  const fits = (items: TellingItem[], width: number) => {
    let lines = 0;
    const past = items.findIndex((x) => (lines += Math.ceil((x.text.length + (x.since ? 46 : 30)) / width)) > 10);
    return past < 0 ? items.length : Math.max(3, past);
  };
  const wide = fits(t.waiting, 62) < t.waiting.length;
  return { waiting: wide ? fits(t.waiting, 115) : t.waiting.length, next: wide ? 0 : fits(t.next, 62), wide };
}

/**
 * What a Refresh would tell, given the telling on the page (null: none is kept). Today: one of its stories is not as that telling
 * read it, or a session has something not read yet, or none is kept and a session has words to tell it from. Else an earlier day alone:
 * that of the telling that stands in for today, when a story of it changed since or a session of it was left with something not
 * read, or `untold`, the one no one told. Else nothing, and with no key nothing.
 */
export function refreshTells(rows: StorySession[], noKey: boolean, t: Pick<Telling, 'stale' | 'unread' | 'tells_today'> | null, untold: string | null = null): 'today' | 'day' | null {
  if (noKey) return null;
  const words = (s: StorySession) => !!about(s.story) || (!!about(s.carried) && s.carried?.day !== untold);
  if ((t ? t.tells_today : rows.some(words)) || rows.some((s) => s.pending > 0)) return 'today';
  return untold || (t && (t.stale || t.unread > 0)) ? 'day' : null;
}

/** When a telling was told: the time, with its day when that is not the day it tells (one finished the morning after). */
export function toldAt(t: Pick<Telling, 'day' | 'told_at'>): string {
  const on = new Date(t.told_at).toLocaleDateString('en-CA', { timeZone: 'Asia/Seoul' });
  return (on === t.day ? '' : dayLabel(on, '') + ' ') + hm(t.told_at);
}

/** How a stop is drawn: as told, or `last` for the lit stop of a session that has gone quiet (where it stopped). */
export type StopState = RouteState | 'last';
export interface ShownRoute {
  /** Earlier stops folded away because the line is full. */
  before: number;
  stops: { label: string; state: StopState }[];
}

/**
 * A route for one line of about `budget` characters (a stop costs its label and 5 for its mark and gap): the
 * earliest stops fold into a count, the last stop always shows.
 */
export function shownRoute(route: RouteStop[] | null | undefined, live: boolean, budget = 78): ShownRoute {
  const all = (route ?? []).map((r) => ({ label: r.label, state: (r.state === 'now' && !live ? 'last' : r.state) as StopState }));
  let used = 0;
  let from = all.length;
  while (from > 0) {
    const cost = all[from - 1].label.length + 5;
    const room = budget - (from - 1 > 0 ? 4 : 0); // the "+N" that stands for what stays folded
    if (from < all.length && used + cost > room) break;
    used += cost;
    from -= 1;
  }
  return { before: from, stops: all.slice(from) };
}

/** The day before or after among the days kept; null at either end (#151). */
export function stepDay(days: string[], day: string, by: -1 | 1): string | null {
  const i = days.indexOf(day);
  return i < 0 ? null : (days[i + by] ?? null);
}

const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "Sat 17 Oct"; today as "Today · Sat 17 Oct". */
export function dayLabel(day: string, today: string): string {
  const d = new Date(`${day}T00:00:00Z`);
  const text = `${WEEKDAYS[d.getUTCDay()]} ${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
  return day === today ? `Today · ${text}` : text;
}

/** How strongly a tile's day cell is filled: 0 for no story, up to 1 for the busiest day shown. */
export function cellOpacity(n: number, max: number): number {
  if (n <= 0 || max <= 0) return 0;
  return Math.min(1, 0.35 + (0.65 * n) / max);
}
