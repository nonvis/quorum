import { describe, expect, it } from 'vitest';
import { coverLabel, headingAt, isScriptLine, lineLook, SECTIONS, speakersOf } from './script';
import type { Line } from './types';

/** An episode made before #137: the desk panel, in the shape its script.json holds (synthetic SAMPLE text). */
const PANEL: Line[] = [
  { i: 0, speaker: 'host', kind: 'open', text: 'SAMPLE open: here’s the sample project. Where do things stand?', on_air: true, label: null, source: null, about: null },
  {
    i: 1, speaker: 'chronicler', kind: 'answer', text: 'SAMPLE answer: the session ended with everything pushed.', on_air: true, label: 'grounded',
    source: { id: 'W1', kind: 'timeline', ref: 'session:5a00a1e0', text: 'SAMPLE session 5a00a1e0, 10:00–11:00 KST: …' }, about: null,
  },
  { i: 2, speaker: 'host', kind: 'ask', text: 'SAMPLE ask: what changed?', on_air: true, label: null, source: null, about: null },
  {
    i: 3, speaker: 'builder', kind: 'answer', text: 'SAMPLE answer: most commits were notes.', on_air: true, label: 'grounded',
    source: { id: 'C5', kind: 'commit', ref: 'commit:5a3b1e000', text: 'SAMPLE commit …' }, about: null, withdrawn: true,
  },
  {
    i: 5, speaker: 'verifier', kind: 'answer', text: 'SAMPLE: not proven yet.', on_air: true, label: 'grounded', verdict: 'not_proven', about: 3,
    source: { id: 'E1', kind: 'evidence', ref: 'git -C ~/nonvis/sample-repo log --oneline -n 10' },
    evidence: [{ cmd: 'git log', ok: true, chars: 3000 }],
  },
  { i: 6, speaker: 'host', kind: 'repeat', text: 'SAMPLE repeat: so you’re saying …?', on_air: true },
  { i: 7, speaker: 'builder', kind: 'withdraw', text: 'SAMPLE withdraw: no source, so it is withdrawn.', on_air: true },
  { i: 9, speaker: 'architect', kind: 'answer', text: 'SAMPLE guess: the cost is unclear.', on_air: true, label: 'inferred' },
  { i: 10, speaker: 'host', kind: 'followup', text: 'SAMPLE follow-up: which measurement …?', on_air: true },
  { i: 11, speaker: 'builder', kind: 'pass', text: 'No opinion here.', on_air: true },
  { i: 12, speaker: 'host', kind: 'signoff', text: 'SAMPLE sign-off.', on_air: true },
];

const SCRIPT: Line[] = [
  { i: 0, speaker: 'host', kind: 'open', text: 'SAMPLE open: the sample project for its sample day.', on_air: true, refs: [], sources: [], appended: false },
  {
    i: 1, speaker: 'chronicler', kind: 'thread', text: 'SAMPLE thread: the purpose was settled.', on_air: true, refs: ['S1'],
    sources: [{ id: 'S1', kind: 'session', text: 'SAMPLE-SESSION: a question was asked.' }], appended: false,
  },
  {
    i: 2, speaker: 'architect', kind: 'decision', text: 'SAMPLE decision: the widget goes.', on_air: true, refs: ['D2', 'O6'], appended: false,
    sources: [{ id: 'D2', kind: 'decision', text: 'SAMPLE-D2: no widget.' }, { id: 'O6', kind: 'output', text: 'SAMPLE-O6: the widget is gone.' }],
  },
  {
    i: 3, speaker: 'architect', kind: 'decision', text: 'You decided: SAMPLE-D1 open a sample folder.', on_air: true, refs: ['D1'],
    sources: [{ id: 'D1', kind: 'decision', text: 'SAMPLE-D1 open a sample folder.' }], appended: true,
  },
  { i: 4, speaker: 'architect', kind: 'calls', text: 'SAMPLE call: Claude kept the sample tab simple.', on_air: true, refs: ['D7'], sources: [], appended: false },
  { i: 5, speaker: 'builder', kind: 'came_out', text: 'SAMPLE: three commits, all pushed.', on_air: true, refs: [], sources: [], appended: false },
  { i: 6, speaker: 'operator', kind: 'waiting', text: 'SAMPLE-W1: walk the sample tab.', on_air: true, refs: ['W1'], sources: [], appended: false },
  { i: 7, speaker: 'host', kind: 'signoff', text: 'SAMPLE sign-off.', on_air: true, refs: [], sources: [], appended: false },
];

describe('an older panel episode still displays', () => {
  it('shows its badges, its sources, its pass faded and its withdrawal struck, with no section headings', () => {
    expect(PANEL.every((l) => !isScriptLine(l))).toBe(true);
    expect(PANEL.map((_, k) => headingAt(PANEL, k))).toEqual(PANEL.map(() => null));
    const look = Object.fromEntries(PANEL.map((l) => [l.i, lineLook(l)]));
    expect(look[1]).toMatchObject({ host: false, dim: false, votable: true, note: 'timeline · session:5a00a1e0', badges: [] });
    expect(look[3]).toMatchObject({ struck: true, badges: [{ label: 'withdrawn', variant: 'danger' }], note: 'commit · commit:5a3b1e000' });
    expect(look[5]).toMatchObject({ badges: [{ label: 'not proven', variant: 'danger' }], note: 'read · git -C ~/nonvis/sample-repo log --oneline -n 10' });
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
    expect(look[2].detail).toBe('SAMPLE-D2: no widget.\nSAMPLE-O6: the widget is gone.');
    expect(look[0]).toMatchObject({ host: true, votable: true, note: null, dim: false, struck: false });
    expect(look.every((x) => x.votable)).toBe(true);
    expect(coverLabel([{ id: 'W1', kind: 'open', text: 'a' }, { id: 'W2', kind: 'open', text: 'b' }])).toBe('covers 2 open items');
    expect(coverLabel([])).toBeNull();
  });

  it('names each voice that has a line', () => {
    expect(speakersOf(SCRIPT)).toEqual(['chronicler', 'architect', 'builder', 'operator']);
  });
});
