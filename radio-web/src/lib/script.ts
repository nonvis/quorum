import type { Line, LineSource, Source } from './types';

/**
 * How a recap's lines show (#137). A recap is now ONE script written in one call: each line's `kind` is its
 * section, it carries the ids it covers (`refs`) and their `sources`, and a line the program appended (the script
 * left out a decision of yours or an open item) is marked. An episode made before (the desk panel: ask, answer,
 * pass, withdraw, repeat, follow-up, confirm, correct) keeps showing as it did.
 */

export const SECTIONS = ['open', 'thread', 'decision', 'calls', 'came_out', 'waiting', 'signoff'] as const;
export type Section = (typeof SECTIONS)[number];

const HEADINGS: Record<Section, string | null> = {
  open: null,
  thread: 'The day’s thread',
  decision: 'Your decisions',
  calls: 'Claude’s own calls',
  came_out: 'What came out',
  waiting: 'Waiting on you',
  signoff: null,
};

/** A line of a one-call script (it carries `refs`); an older panel line does not. */
export function isScriptLine(l: Pick<Line, 'refs'>): boolean {
  return Array.isArray(l.refs);
}

/** The section heading to show above on-air line k, where a new section starts; none in an older episode. */
export function headingAt(lines: Line[], k: number): string | null {
  const l = lines[k];
  if (!l || !isScriptLine(l) || !(SECTIONS as readonly string[]).includes(l.kind)) return null;
  if (k > 0 && lines[k - 1].kind === l.kind) return null;
  return HEADINGS[l.kind as Section];
}

export type BadgeVariant = 'outline' | 'ok' | 'danger';

export interface LineLook {
  host: boolean;
  /** An older episode's pass ("No opinion here"), shown faded. */
  dim: boolean;
  struck: boolean;
  badges: { label: string; variant: BadgeVariant }[];
  /** 👍 / 👎 on it: any line of a one-call script (the votes go to the host's role); an older episode's specialty lines. */
  votable: boolean;
  /** The short line under the text: what it covers, or an older line's one source. */
  note: string | null;
  /** The tooltip over that line. */
  detail: string | null;
}

/** An older line's one source, as the panel showed it. */
export function sourceLabel(s: Source): string {
  if (s.kind === 'commit' || s.kind === 'code') return `${s.kind} · ${s.ref}`;
  if (s.kind === 'evidence' && !s.ref.endsWith('.md') && !s.ref.includes('#')) return `read · ${s.ref}`;
  const ref = s.ref.split('#')[0];
  const stem = ref.split('/').pop()?.replace(/\.md$/, '') ?? ref;
  return `${s.kind} · ${stem}`;
}

const PLURAL: Record<string, [string, string]> = {
  decision: ['decision', 'decisions'],
  output: ['thing that came out', 'things that came out'],
  open: ['open item', 'open items'],
  session: ['session', 'sessions'],
};

/** What a script line covers: "covers 1 decision · 2 things that came out". */
export function coverLabel(sources: LineSource[] | undefined): string | null {
  if (!sources?.length) return null;
  const n = new Map<string, number>();
  for (const s of sources) n.set(s.kind, (n.get(s.kind) ?? 0) + 1);
  const parts = [...n.entries()].map(([k, c]) => {
    const [one, many] = PLURAL[k] ?? [k, `${k}s`];
    return `${c} ${c === 1 ? one : many}`;
  });
  return `covers ${parts.join(' · ')}`;
}

export function lineLook(l: Line): LineLook {
  const host = l.speaker === 'host';
  if (isScriptLine(l)) {
    const badges: LineLook['badges'] = l.appended && l.kind !== 'open' && l.kind !== 'signoff' && l.kind !== 'thread'
      ? [{ label: 'added by the program', variant: 'outline' }]
      : [];
    return {
      host, dim: false, struck: false, badges, votable: true,
      note: coverLabel(l.sources),
      detail: l.sources?.length ? l.sources.map((s) => s.text).filter(Boolean).join('\n').slice(0, 600) || null : null,
    };
  }
  const pass = l.kind === 'pass';
  const badges: LineLook['badges'] = [];
  if (l.label === 'inferred') badges.push({ label: 'guess', variant: 'outline' });
  if (l.verdict === 'proven') badges.push({ label: 'proven', variant: 'ok' });
  if (l.verdict === 'not_proven') badges.push({ label: 'not proven', variant: 'danger' });
  if (l.withdrawn) badges.push({ label: 'withdrawn', variant: 'danger' });
  return {
    host, dim: pass, struck: !!l.withdrawn, badges, votable: !host && !pass,
    note: l.source ? sourceLabel(l.source) : null,
    detail: l.source?.text ? l.source.text.slice(0, 400) : null,
  };
}

/** Who spoke: the voices with a line on air (an older episode: the specialties that answered). */
export function speakersOf(lines: Line[]): string[] {
  const out: string[] = [];
  for (const l of lines) {
    if (!l.on_air || l.speaker === 'host') continue;
    if (!isScriptLine(l) && l.kind !== 'answer') continue;
    if (!out.includes(l.speaker)) out.push(l.speaker);
  }
  return out;
}
