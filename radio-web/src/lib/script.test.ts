import { describe, expect, it } from 'vitest';
import { coverLabel, headingAt, isScriptLine, lineLook, SECTIONS, speakersOf } from './script';
import type { Line } from './types';

/** An episode made before #137: the desk panel, as its script.json holds it (20261128-195820-recap-sidebar). */
const PANEL: Line[] = [
  { i: 0, speaker: 'host', kind: 'open', text: 'Sang, here’s Sidebar. Where do things stand?', on_air: true, label: null, source: null, about: null },
  {
    i: 1, speaker: 'chronicler', kind: 'answer', text: 'I know the session ended with everything pushed.', on_air: true, label: 'grounded',
    source: { id: 'W1', kind: 'timeline', ref: 'session:8dacde00', text: 'session 8dacde00, 16:50–19:40 KST: …' }, about: null,
  },
  { i: 2, speaker: 'host', kind: 'ask', text: 'What actually changed today?', on_air: true, label: null, source: null, about: null },
  {
    i: 3, speaker: 'builder', kind: 'answer', text: 'I know most of the day’s commits were notes.', on_air: true, label: 'grounded',
    source: { id: 'C5', kind: 'commit', ref: 'commit:7a47a5b19', text: 'a commit …' }, about: null, withdrawn: true,
  },
  {
    i: 5, speaker: 'verifier', kind: 'answer', text: 'Not proven yet.', on_air: true, label: 'grounded', verdict: 'not_proven', about: 3,
    source: { id: 'E1', kind: 'evidence', ref: 'git -C ~/nonvis/sidebar log --oneline -n 10' },
    evidence: [{ cmd: 'git log', ok: true, chars: 3000 }],
  },
  { i: 6, speaker: 'host', kind: 'repeat', text: 'So, Builder, you’re saying …?', on_air: true },
  { i: 7, speaker: 'builder', kind: 'withdraw', text: 'I can’t source that, so I withdraw it.', on_air: true },
  { i: 9, speaker: 'architect', kind: 'answer', text: 'My guess is the cost is no bird’s-eye view.', on_air: true, label: 'inferred' },
  { i: 10, speaker: 'host', kind: 'followup', text: 'Builder, what is the one measurement …?', on_air: true },
  { i: 11, speaker: 'builder', kind: 'pass', text: 'No opinion here.', on_air: true },
  { i: 12, speaker: 'host', kind: 'signoff', text: 'Good night.', on_air: true },
];

const SCRIPT: Line[] = [
  { i: 0, speaker: 'host', kind: 'open', text: 'Sang, here’s Sidebar for Saturday, November 28.', on_air: true, refs: [], sources: [], appended: false },
  {
    i: 1, speaker: 'chronicler', kind: 'thread', text: 'You settled what Sidebar is for.', on_air: true, refs: ['S1'],
    sources: [{ id: 'S1', kind: 'session', text: 'Sang asked whether Baalda could help.' }], appended: false,
  },
  {
    i: 2, speaker: 'architect', kind: 'decision', text: 'You dropped the editor.', on_air: true, refs: ['D2', 'O6'], appended: false,
    sources: [{ id: 'D2', kind: 'decision', text: 'Sidebar gets no editor.' }, { id: 'O6', kind: 'output', text: 'Both editors are gone.' }],
  },
  {
    i: 3, speaker: 'architect', kind: 'decision', text: 'You decided: Open a vault watch folder for Baalda.', on_air: true, refs: ['D1'],
    sources: [{ id: 'D1', kind: 'decision', text: 'Open a vault watch folder for Baalda.' }], appended: true,
  },
  { i: 4, speaker: 'architect', kind: 'calls', text: 'Claude kept the Domain tab model-free.', on_air: true, refs: ['D7'], sources: [], appended: false },
  { i: 5, speaker: 'builder', kind: 'came_out', text: 'Seven commits, all pushed.', on_air: true, refs: [], sources: [], appended: false },
  { i: 6, speaker: 'operator', kind: 'waiting', text: 'Walk the Domain tab.', on_air: true, refs: ['W1'], sources: [], appended: false },
  { i: 7, speaker: 'host', kind: 'signoff', text: 'Good night, Sang.', on_air: true, refs: [], sources: [], appended: false },
];

describe('an older panel episode still displays', () => {
  it('shows its badges, its sources, its pass faded and its withdrawal struck, with no section headings', () => {
    expect(PANEL.every((l) => !isScriptLine(l))).toBe(true);
    expect(PANEL.map((_, k) => headingAt(PANEL, k))).toEqual(PANEL.map(() => null));
    const look = Object.fromEntries(PANEL.map((l) => [l.i, lineLook(l)]));
    expect(look[1]).toMatchObject({ host: false, dim: false, votable: true, note: 'timeline · session:8dacde00', badges: [] });
    expect(look[3]).toMatchObject({ struck: true, badges: [{ label: 'withdrawn', variant: 'danger' }], note: 'commit · commit:7a47a5b19' });
    expect(look[5]).toMatchObject({ badges: [{ label: 'not proven', variant: 'danger' }], note: 'read · git -C ~/nonvis/sidebar log --oneline -n 10' });
    expect(look[9].badges).toEqual([{ label: 'guess', variant: 'outline' }]);
    expect(look[11]).toMatchObject({ dim: true, votable: false });
    expect([look[0], look[2], look[6], look[10], look[12]].every((x) => x.host && !x.votable)).toBe(true);
    expect(look[7]).toMatchObject({ votable: true, note: null });
  });

  it('names who spoke by their answers', () => {
    expect(speakersOf(PANEL)).toEqual(['chronicler', 'builder', 'verifier', 'architect']);
  });
});

describe('a one-call script (#137)', () => {
  it('heads each section where it starts', () => {
    expect(SCRIPT.map((_, k) => headingAt(SCRIPT, k))).toEqual([
      null, 'The day’s thread', 'Your decisions', null, 'Claude’s own calls', 'What came out', 'Waiting on you', null,
    ]);
    expect(SECTIONS).toEqual(['open', 'thread', 'decision', 'calls', 'came_out', 'waiting', 'signoff']);
  });

  it('marks what the program appended, says what a line covers, and takes a vote on any line', () => {
    const look = SCRIPT.map(lineLook);
    expect(look[3].badges).toEqual([{ label: 'added by the program', variant: 'outline' }]);
    expect(look[2].badges).toEqual([]);
    expect(look[2].note).toBe('covers 1 decision · 1 thing that came out');
    expect(look[2].detail).toBe('Sidebar gets no editor.\nBoth editors are gone.');
    expect(look[0]).toMatchObject({ host: true, votable: true, note: null, dim: false, struck: false });
    expect(look.every((x) => x.votable)).toBe(true);
    expect(coverLabel([{ id: 'W1', kind: 'open', text: 'a' }, { id: 'W2', kind: 'open', text: 'b' }])).toBe('covers 2 open items');
    expect(coverLabel([])).toBeNull();
  });

  it('names each voice that has a line', () => {
    expect(speakersOf(SCRIPT)).toEqual(['chronicler', 'architect', 'builder', 'operator']);
  });
});
