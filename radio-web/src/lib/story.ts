import type {
  AgentModel,
  OutputKind,
  SessionChecked,
  Spend,
  Story,
  StoryEvent,
  StoryOutput,
  StorySession,
} from './types';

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
    if (!result.changed) return `${usd(result.cost_usd)} — nothing new`;
    const parts = [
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
  error: string | null;
  cost: number | null;
  startedAt: number | null;
}

export const IDLE_RUN: StoryRun = {
  phase: 'idle', job: null, project: null, session: null, logs: [], results: {}, error: null, cost: null, startedAt: null,
};

export const runBusy = (p: RunPhase) => p === 'starting' || p === 'running';

/** One event into the run. A reconnect gets the job's events again from `started`, so `started` starts over. */
export function reduceRun(r: StoryRun, ev: StoryEvent): StoryRun {
  switch (ev.event) {
    case 'started':
      return { ...r, phase: 'running', project: ev.project ?? r.project, logs: [], results: {}, error: null, cost: null };
    case 'log':
      return { ...r, logs: [...r.logs, ev.text].slice(-200) };
    case 'session': {
      const { id, changed, cost_usd, added } = ev;
      return { ...r, results: { ...r.results, [id]: { id, changed, cost_usd, added: added ?? { decisions: 0, outputs: 0 } } } };
    }
    case 'error':
      return { ...r, error: ev.message };
    case 'done':
      return { ...r, cost: ev.cost_usd };
    case 'exit':
      return { ...r, phase: ev.code === 0 ? 'done' : 'failed' };
  }
  return r;
}
