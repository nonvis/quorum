import { describe, expect, it } from 'vitest';
import { explainCost, inlineParts, isId, markTerms, nameText, paragraphs, passageRows, passageText, projectTerms, termRegex, whereText } from './terms';
import type { Term, TermList } from './types';

const marked = (text: string, terms: string[]) =>
  markTerms(text, terms).filter((p) => p.term).map((p) => [p.text, p.term]);

describe('marking', () => {
  it('marks a listed term only as a whole token', () => {
    const text = 'SAMPLE: P3 landed; P30 and MP3 and P3a did not, but P3’s list and (P3) did.';
    expect(marked(text, ['P3'])).toEqual([['P3', 'P3'], ['P3', 'P3'], ['P3', 'P3']]);
    expect(markTerms(text, ['P3']).map((p) => p.text).join('')).toBe(text);     // nothing lost or doubled
  });

  it('matches an id by case and a word in any case', () => {
    expect(marked('p3 is not P3', ['P3'])).toEqual([['P3', 'P3']]);
    expect(marked('The Sample lantern, the sample\nlantern', ['sample lantern'])).toEqual([
      ['Sample lantern', 'sample lantern'],
      ['sample\nlantern', 'sample lantern'],
    ]);
    expect(isId('P3') && isId('SX-2') && isId('#12') && isId('Notes/34') && isId('Run Notes/28')).toBe(true);
    expect(isId('sample lantern')).toBe(false);
  });

  it('marks ids with dashes, hashes and slashes, never inside a longer one', () => {
    expect(marked('SX-2 and SX-22, #12 and #120, Notes/34 and Notes/345', ['SX-2', '#12', 'Notes/34'])).toEqual([
      ['SX-2', 'SX-2'],
      ['#12', '#12'],
      ['Notes/34', 'Notes/34'],
    ]);
  });

  it('prefers the longer term where two start together, and escapes the rest', () => {
    expect(marked('See Run Notes/28 and Run', ['Run', 'Run Notes/28'])).toEqual([
      ['Run Notes/28', 'Run Notes/28'],
      ['Run', 'Run'],
    ]);
    expect(marked('a.b and a+b', ['a+b'])).toEqual([['a+b', 'a+b']]);
    expect(termRegex('a.b').test('axb')).toBe(false);
  });

  it('leaves text alone with nothing listed', () => {
    expect(markTerms('P3 landed', [])).toEqual([{ text: 'P3 landed' }]);
    expect(markTerms('', ['P3'])).toEqual([]);
    expect(markTerms('P3', ['', '  '])).toEqual([{ text: 'P3' }]);
  });
});

const term = (over: Partial<Term>): Term => ({
  term: 'P3', found: true, name: 'SAMPLE lantern step', path: '01_Projects/Sample/Plans/10 - SAMPLE Plan.md', title: 'SAMPLE Plan',
  ref: 'Plans/10', line: 12, kind: 'row', section: '5 · SAMPLE phases', passage: '', mentions: [], added_at: '2026-11-28T12:00:00Z',
  simple: null, detailed: null, related: [], explained_at: null, cost_usd: null, ...over,
});

describe('per project', () => {
  const sample: TermList = { project: 'sample', terms: [term({}), term({ term: 'D17' })] };
  const other: TermList = { project: 'other', terms: [term({ term: 'SX-2', name: 'SAMPLE other name' })] };

  it('marks a project’s stories with that project’s list only', () => {
    expect(projectTerms(sample, 'sample')).toEqual(['P3', 'D17']);
    expect(projectTerms(other, 'other')).toEqual(['SX-2']);
    expect(projectTerms(sample, 'other')).toEqual([]);              // the last pick's list, still on screen
    expect(projectTerms(undefined, 'sample')).toEqual([]);
    expect(projectTerms(sample, null)).toEqual([]);
    const text = 'SAMPLE: P3 waits on D17 and SX-2.';
    expect(marked(text, projectTerms(sample, 'sample'))).toEqual([['P3', 'P3'], ['D17', 'D17']]);
    expect(marked(text, projectTerms(other, 'other'))).toEqual([['SX-2', 'SX-2']]);
  });
});

describe('the card', () => {
  it('says where a term is defined', () => {
    expect(whereText(term({}))).toBe('SAMPLE Plan (Plans/10) · § 5 · SAMPLE phases · line 12');
    expect(whereText(term({ kind: 'title', section: null, line: 2 }))).toBe('SAMPLE Plan (Plans/10) · line 2');
    expect(whereText(term({ kind: 'note', title: 'SAMPLE Log', ref: 'Logs/34' }))).toBe('SAMPLE Log (Logs/34)');
    expect(whereText(term({ found: false, title: null }))).toBeNull();
  });

  it('names it, or says the notes never define it', () => {
    expect(nameText(term({}), 'Sample Project')).toBe('SAMPLE lantern step');
    expect(nameText(term({ name: '' }), 'Sample Project')).toBe('SAMPLE Plan');
    expect(nameText(term({ found: false, name: null }), 'Sample Project')).toBe('not defined in Sample Project’s notes');
  });

  it('reads a passage and a cost', () => {
    expect(passageText('Phase: **P3 · SAMPLE lantern step** (SAMPLE aside)')).toBe('Phase: P3 · SAMPLE lantern step (SAMPLE aside)');
    expect(explainCost({ cost_usd: 0.012, cached: false })).toBe('one call · $0.01');
    expect(explainCost({ cost_usd: 0.004, cached: false })).toBe('one call · <$0.01');
    expect(explainCost({ cost_usd: 0, cached: true })).toBe('kept from before · $0.00');
  });
});

describe('reading a card', () => {
  it('splits a passage into labelled rows and keeps an unlabelled line', () => {
    expect(passageRows('Phase: **P3 · SAMPLE step** (the highlight)\nWhat: SAMPLE work, in two parts\nloose SAMPLE line')).toEqual([
      { label: 'Phase', value: '**P3 · SAMPLE step** (the highlight)' },
      { label: 'What', value: 'SAMPLE work, in two parts' },
      { label: null, value: 'loose SAMPLE line' },
    ]);
    expect(passageRows('')).toEqual([]);
  });

  it('groups sentences into short paragraphs', () => {
    expect(paragraphs('One SAMPLE. Two SAMPLE. Three SAMPLE.')).toEqual(['One SAMPLE. Two SAMPLE.', 'Three SAMPLE.']);
    expect(paragraphs('As of 2026-11-28 it is built. Next is SX-2.', 1)).toEqual(['As of 2026-11-28 it is built.', 'Next is SX-2.']);
    expect(paragraphs(null)).toEqual([]);
  });

  it('finds bold and code inline', () => {
    expect(inlineParts('a **BUILT** at `sample/path` end')).toEqual([
      { kind: 'text', text: 'a ' },
      { kind: 'bold', text: 'BUILT' },
      { kind: 'text', text: ' at ' },
      { kind: 'code', text: 'sample/path' },
      { kind: 'text', text: ' end' },
    ]);
    expect(inlineParts('plain')).toEqual([{ kind: 'text', text: 'plain' }]);
  });
});
