import type { TermExplained, TermKind, TermList, TermLookup } from './types';
import { usd } from './story';

// ── marking a project's listed terms in its stories ───────────────────────────────────────────────────

/** A piece of story text: plain, or one listed term (marked; a click opens its card). */
export interface Piece {
  text: string;
  term?: string;
}

const ID = /^(?:[A-Za-z]{1,4}-?\d+[a-z]?|#\d+)$/;
const FOLDER_REF = /^(?:[A-Za-z][\w&]* )?[A-Za-z][\w&]*\/\d{1,3}$/;

/** An id (P3, D17, SX-2, #12, Notes/34) is matched by case; a word or phrase in any case (scripts/terms.py). */
export const isId = (term: string) => ID.test(term) || FOLDER_REF.test(term);

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** The term as a whole token: P3 is not inside P30, MP3 or P3a; "P3's" is P3. */
export function termRegex(term: string): RegExp {
  const body = escape(term).replace(/ +/g, '\\s+');
  return new RegExp(`(?<![A-Za-z0-9_])${body}(?![A-Za-z0-9_])`, isId(term) ? 'g' : 'gi');
}

/** Text cut at each listed term it uses as a whole token; where two start together, the longer one is marked. */
export function markTerms(text: string, terms: readonly string[]): Piece[] {
  if (!text) return [];
  const spans: { start: number; end: number; term: string }[] = [];
  for (const term of new Set(terms.filter((t) => t.trim()))) {
    for (const m of text.matchAll(termRegex(term))) {
      if (m[0]) spans.push({ start: m.index, end: m.index + m[0].length, term });
    }
  }
  if (spans.length === 0) return [{ text }];
  spans.sort((a, b) => a.start - b.start || b.end - a.end);
  const out: Piece[] = [];
  let at = 0;
  for (const s of spans) {
    if (s.start < at) continue;
    if (s.start > at) out.push({ text: text.slice(at, s.start) });
    out.push({ text: text.slice(s.start, s.end), term: s.term });
    at = s.end;
  }
  if (at < text.length) out.push({ text: text.slice(at) });
  return out;
}

/** The terms to mark in a project's stories: that project's own list, never another project's (a list still on
 *  screen from the last pick marks nothing). */
export function projectTerms(list: TermList | null | undefined, project: string | null): string[] {
  if (!list || !project || list.project !== project) return [];
  return list.terms.map((t) => t.term);
}

// ── what a card says ──────────────────────────────────────────────────────────────────────────────────

export const KIND_LABEL: Record<TermKind, string> = {
  row: 'a table row',
  title: 'the note’s title',
  heading: 'a heading',
  bold: 'a bold term',
  cell: 'a table row',
  note: 'the note itself',
};

type Where = Pick<TermLookup, 'found' | 'title' | 'ref' | 'section' | 'line' | 'kind'>;

/** Where the notes define it: "Plan (Notes/10) · § 5 · Phases · line 12"; null when they never do. */
export function whereText(t: Where): string | null {
  if (!t.found || !t.title) return null;
  const note = t.ref ? `${t.title} (${t.ref})` : t.title;
  if (t.kind === 'note') return note;
  return [note, t.section ? `§ ${t.section}` : '', t.line ? `line ${t.line}` : ''].filter(Boolean).join(' · ');
}

/** A term's headline: the name the notes give it, its note's title, or that they never define it. */
export function nameText(t: Pick<TermLookup, 'found' | 'name' | 'title'>, projectName: string): string {
  if (!t.found) return `not defined in ${projectName}’s notes`;
  return t.name || t.title || '(no name given)';
}

/** A passage as plain reading text: bold marks dropped, the rest as the note has it. */
export function passageText(s: string): string {
  return s.replace(/\*\*/g, '');
}

/** What an explanation cost: "one call · $0.01", or "kept from before · $0.00" when its passage had not changed. */
export function explainCost(r: Pick<TermExplained, 'cost_usd' | 'cached'>): string {
  return r.cached ? 'kept from before · $0.00' : `one call · ${usd(r.cost_usd)}`;
}
