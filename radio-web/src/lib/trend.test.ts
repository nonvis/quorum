import { describe, expect, it } from 'vitest';
import {
  LANES_PX, anyStory, dayCounts, dayLabel, daysText, finishedLine, firstSentence, folded, lineOf, openLane, outputsText, placed, strip, tellCost, threadLane, toldText, tilesShown, unreadableText, weekShown,
} from './trend';
import { markTerms } from './terms';
import type { Trend, TrendDay } from './types';

const NONE = { notes: 0, commits: 0, pushes: 0, servers: 0 };

const gap = (day: string): TrendDay => ({
  day, sessions: 0, decisions_you: 0, decisions_claude: 0, outputs: NONE, big_pictures: [], open: [], has_story: false,
});

const told = (day: string, over: Partial<TrendDay> = {}): TrendDay => ({
  ...gap(day),
  sessions: 2,
  decisions_you: 2,
  decisions_claude: 3,
  outputs: { notes: 4, commits: 2, pushes: 1, servers: 0 },
  big_pictures: ['SAMPLE: the gate is planned. It waits on a walk.', 'SAMPLE: a second session.'],
  open: ['SAMPLE-OPEN'],
  has_story: true,
  ...over,
});

const TREND: Trend = {
  overview: 'SAMPLE overview. Two sentences.',
  threads: [{ title: 'The sample gate', text: 'SAMPLE thread.', days: ['2026-10-12', '2026-10-17'] }],
  built_on: [],
  finished: ['SAMPLE finished'],
  still_open: [{ text: 'SAMPLE open', since: '2026-10-13' }, { text: 'SAMPLE older', since: null }],
  heading: '',
  told_at: '2026-10-17T05:00:00Z',
  cost_usd: 0.0213,
  window: { from: '2026-10-11', to: '2026-10-17' },
  days_told: ['2026-10-12', '2026-10-17'],
};

describe('the days', () => {
  it('labels a KST day by its calendar date, whatever the clock’s zone', () => {
    expect(dayLabel('2026-10-17')).toBe('Sat 17 Oct');
    expect(dayLabel('2026-11-01')).toBe('Sun 1 Nov');
    expect(dayLabel('2026-12-31')).toBe('Thu 31 Dec');
    expect(dayLabel('nope')).toBe('nope');
    expect(daysText(['2026-10-12', '2026-10-17'])).toBe('Mon 12 Oct · Sat 17 Oct');
  });

  it('says a day’s counts, and a gap as a gap', () => {
    expect(dayCounts(told('2026-10-12'))).toBe('2 sessions · 5 decisions (2 yours)');
    expect(dayCounts(told('2026-10-12', { sessions: 1, decisions_you: 0, decisions_claude: 1 }))).toBe('1 session · 1 decision');
    expect(dayCounts(told('2026-10-12', { decisions_you: 0, decisions_claude: 0 }))).toBe('2 sessions · no decisions');
    expect(dayCounts(gap('2026-10-13'))).toBe('no story kept');
    expect(outputsText({ notes: 4, commits: 2, pushes: 1, servers: 0 })).toBe('4 notes, 2 commits, 1 push');
    expect(outputsText({ notes: 1, commits: 0, pushes: 2, servers: 1 })).toBe('1 note, 2 pushes, 1 server');
    expect(outputsText(NONE)).toBe('');
  });

  it('takes the first sentence of a big picture', () => {
    expect(firstSentence('SAMPLE: the gate is planned. It waits on a walk.')).toBe('SAMPLE: the gate is planned.');
    expect(firstSentence('  no stop at all  ')).toBe('no stop at all');
    expect(firstSentence('v0.5 stays. Then more.')).toBe('v0.5 stays.');
    expect(firstSentence(null)).toBe('');
  });

  it('draws the week as seven columns, today last, a gap hollow', () => {
    const days = [gap('2026-10-11'), told('2026-10-12'), gap('2026-10-13'), told('2026-10-17', { outputs: { notes: 0, commits: 1, pushes: 0, servers: 2 } })];
    const s = strip(days);
    expect(s.map((d) => [d.day, d.label, d.gap, d.today])).toEqual([
      ['2026-10-11', 'Sun 11 Oct', true, false], // the first column says the month
      ['2026-10-12', 'Mon 12', false, false],
      ['2026-10-13', 'Tue 13', true, false],
      ['2026-10-17', 'Sat 17', false, true],
    ]);
    expect([s[1].sessions, s[1].you, s[1].claude]).toEqual([2, 2, 3]);
    expect(s[1].kinds).toEqual([['note', 4], ['commit', 2], ['push', 1]]); // Story's kinds, in Story's order, none at zero
    expect(s[3].kinds).toEqual([['commit', 1], ['server', 2]]);
    expect(s[0].kinds).toEqual([]);
    expect(s[0].hover).toBe('Sun 11 Oct: no story kept');
    expect(s[1].hover).toBe('Mon 12 Oct: 2 sessions · 5 decisions (2 yours) · 4 notes, 2 commits, 1 push. SAMPLE: the gate is planned.');
    expect(anyStory(days)).toBe(true);
    expect(anyStory([gap('2026-10-11')])).toBe(false);
    expect(strip([])).toEqual([]);
  });

  it('says the month again on a first', () => {
    expect(strip([gap('2026-10-31'), gap('2026-11-01'), gap('2026-11-02')]).map((d) => d.label)).toEqual(['Sat 31 Oct', 'Sun 1 Nov', 'Mon 2']);
  });
});

const WEEK = ['2026-10-11', '2026-10-12', '2026-10-13', '2026-10-14', '2026-10-15', '2026-10-16', '2026-10-17'];

describe('the lanes under the strip', () => {
  it('puts a thread on the columns of its days, first to last', () => {
    expect(threadLane(['2026-10-12', '2026-10-17'], WEEK)).toEqual({ cols: [1, 6], before: false });
    expect(threadLane(['2026-10-17', '2026-10-12', '2026-10-12'], WEEK)).toEqual({ cols: [1, 6], before: false });
    expect(threadLane([], WEEK)).toEqual({ cols: [], before: false });
  });

  it('says a day that has left the strip as before it: a trend told yesterday is drawn on today’s week', () => {
    expect(threadLane(['2026-10-10', '2026-10-13'], WEEK)).toEqual({ cols: [2], before: true });
    expect(threadLane(['2026-10-10'], WEEK)).toEqual({ cols: [], before: true });
  });

  it('runs an open item from its day to today, with its age in days', () => {
    expect(openLane('2026-10-13', WEEK, WEEK[0])).toEqual({ col: 2, before: false, age: '4d', hover: 'open 4 days, since Tue 13 Oct' });
    expect(openLane('2026-10-16', WEEK, WEEK[0])).toEqual({ col: 5, before: false, age: '1d', hover: 'open 1 day, since Fri 16 Oct' });
    expect(openLane('2026-10-17', WEEK, WEEK[0])).toEqual({ col: 6, before: false, age: 'today', hover: 'open since today' });
  });

  it('starts an item from before the week at the left edge, and never makes up its age', () => {
    expect(openLane(null, WEEK, WEEK[0])).toEqual({ col: 0, before: true, age: '7d+', hover: 'open from before Sun 11 Oct' });
    // Told on the 16th (its week began on the 10th): the known day keeps its age, the unknown one is at least that week's.
    expect(openLane('2026-10-10', WEEK, '2026-10-10')).toEqual({ col: 0, before: true, age: '7d', hover: 'open 7 days, since Sat 10 Oct' });
    expect(openLane(null, WEEK, '2026-10-10')).toEqual({ col: 0, before: true, age: '8d+', hover: 'open from before Sat 10 Oct' });
  });

  it('counts days over a month’s end and a clock change', () => {
    const w = ['2026-10-30', '2026-10-31', '2026-11-01', '2026-11-02'];
    expect(openLane('2026-10-30', w, w[0]).age).toBe('3d');
  });

  it('cuts a line at a word and leaves a short one alone', () => {
    expect(lineOf('SAMPLE: the announcement')).toBe('SAMPLE: the announcement');
    const long = 'SAMPLE: the export’s file format is not ruled, and the plan names three that would do';
    expect(lineOf(long).endsWith('…')).toBe(true);
    expect(lineOf(long).length).toBeLessThanOrEqual(43);
    expect(long.startsWith(lineOf(long).slice(0, -1))).toBe(true);
  });
});

describe('a finished and an open item on its thread', () => {
  const th = (title: string) => ({ title, text: 'SAMPLE', days: ['2026-10-12'] });
  const t = (over: Partial<Trend>): Trend => ({ ...TREND, threads: [th('SAMPLE a'), th('SAMPLE b')], finished: [], still_open: [], ...over });

  it('puts a finished item on its thread’s lane, on its day', () => {
    const p = placed(t({ finished: [
      { text: 'SAMPLE one', day: '2026-10-13', thread: 1 },
      { text: 'SAMPLE two', day: '2026-10-17', thread: 0 },
      { text: 'SAMPLE three', day: '2026-10-13', thread: 1 },
    ] }), WEEK);
    expect(p.threads.map((x) => x.ticks)).toEqual([
      [{ i: 1, text: 'SAMPLE two', day: '2026-10-17', col: 6 }],
      [{ i: 0, text: 'SAMPLE one', day: '2026-10-13', col: 2 }, { i: 2, text: 'SAMPLE three', day: '2026-10-13', col: 2 }],
    ]);
    expect(p.finished).toEqual([]);
  });

  it('lists one with no thread, no day, or a day that has left the strip: none is lost', () => {
    const p = placed(t({ finished: [
      { text: 'SAMPLE no thread', day: '2026-10-13', thread: null },
      { text: 'SAMPLE no day', day: null, thread: 0 },
      { text: 'SAMPLE before', day: '2026-10-10', thread: 0 },
      { text: 'SAMPLE no such thread', day: '2026-10-13', thread: 2 },
    ] }), WEEK);
    expect(p.threads.every((x) => x.ticks.length === 0)).toBe(true);
    expect(p.finished.map((x) => [x.i, x.text])).toEqual([[0, 'SAMPLE no thread'], [1, 'SAMPLE no day'], [2, 'SAMPLE before'], [3, 'SAMPLE no such thread']]);
  });

  it('puts an open item under its thread and leaves the rest together, the oldest first', () => {
    const p = placed(t({ still_open: [
      { text: 'SAMPLE d', since: '2026-10-17', thread: 1 },
      { text: 'SAMPLE a', since: null },
      { text: 'SAMPLE c', since: '2026-10-13', thread: 1 },
      { text: 'SAMPLE b', since: '2026-10-12', thread: null },
      { text: 'SAMPLE e', since: '2026-10-12', thread: 7 },
    ] }), WEEK);
    expect(p.threads.map((x) => x.open.map((o) => o.text))).toEqual([[], ['SAMPLE c', 'SAMPLE d']]);
    expect(p.open.map((o) => [o.i, o.text])).toEqual([[1, 'SAMPLE a'], [3, 'SAMPLE b'], [4, 'SAMPLE e']]);
  });

  it('draws a trend kept before these fields as it was: every item in its own list', () => {
    const p = placed(TREND, WEEK);
    expect(p.threads).toEqual([{ ticks: [], open: [] }]);
    expect(p.finished).toEqual([{ i: 0, text: 'SAMPLE finished' }]);
    expect(p.open.map((o) => [o.i, o.text, o.since])).toEqual([[1, 'SAMPLE older', null], [0, 'SAMPLE open', '2026-10-13']]);
  });
});

describe('a week with more than its page holds', () => {
  const days = strip(WEEK.map((d) => told(d, { big_pictures: [] })));
  const quiet = strip(WEEK.map((d) => gap(d)));
  const th = (i: number, title = `SAMPLE thread ${i}`) => ({ title, text: 'SAMPLE', days: ['2026-10-12'] });
  const many = <T,>(n: number, f: (i: number) => T): T[] => Array.from({ length: n }, (_, i) => f(i));
  const line = (i: number) => `SAMPLE item ${i}: seven words and then some more`;
  /** Open items `on` the threads named (null: on none), each a day younger than the one before, from the oldest day. */
  const open = (on: (number | null)[]) => on.map((thread, i) => ({ text: line(i), since: WEEK[Math.min(6, Math.floor(i / 2))], thread }));
  const t = (over: Partial<Trend>): Trend => ({ ...TREND, threads: many(4, th), built_on: [], finished: [], still_open: [], ...over });
  const built = (n: number) => many(n, (i) => ({ text: line(i), days: ['2026-10-12', '2026-10-15'] }));
  const bare = (n: number) => many(n, line);
  const rows = (n: number, shown: number) => (shown < n ? shown + 1 : n); // the +N line is a line too

  /** What the lanes come to in px, added up from what is shown: the page's own heights. */
  const px = (x: Trend, f: ReturnType<typeof folded>) => {
    const open_ = f.threads.reduce((n, g) => n + rows(g.open.length, g.shown), 0);
    const loose = rows(f.open.length, f.shown);
    const sections = [x.threads.length, x.built_on.length, loose, f.finished.length].filter(Boolean).length;
    return sections * 7 + x.threads.length * (f.row + 4) + (open_ + rows(x.built_on.length, f.built) + loose + Math.ceil(f.finished.length / 3)) * f.row;
  };

  it('shows a week that fits whole, and says no +N', () => {
    const f = folded(t({ built_on: built(2), finished: bare(3), still_open: open([null, 1, 1, 0, null, null, null]) }), quiet, false);
    expect(f.threads.map((g) => [g.open.length, g.shown])).toEqual([[1, 1], [2, 2], [0, 0], [0, 0]]);
    expect([f.open.length, f.shown, f.built, f.row]).toEqual([4, 4, 2, 23]);
  });

  it('keeps the oldest of a long list and folds the rest', () => {
    const f = folded(t({ threads: many(6, th), built_on: built(3), finished: bare(7), still_open: open(Array(12).fill(null)).reverse() }), quiet, true);
    expect(f.shown).toBeGreaterThanOrEqual(2);
    expect(f.shown).toBeLessThanOrEqual(10);
    expect(f.open.slice(0, f.shown).map((o) => o.since)).toEqual([...f.open].map((o) => o.since).sort().slice(0, f.shown));
    expect(f.open).toHaveLength(12); // what is folded is still there to open
  });

  it('folds under the thread that holds many first, and leaves the short ones', () => {
    const f = folded(t({ built_on: built(3), finished: bare(4), still_open: open([1, 1, 1, 1, 1, 1, 1, 1, 0, 2, null, null]) }), days, true);
    expect(f.threads[1].shown).toBeLessThan(8);
    expect([f.threads[0].shown, f.threads[2].shown, f.shown]).toEqual([1, 1, 2]);
  });

  it('never folds one item alone: +1 would take the line it saves', () => {
    for (let n = 0; n <= 12; n++) {
      const x = t({ threads: many(8, th), built_on: built(8), finished: bare(12), still_open: open(many(n, (i) => (i % 3 ? null : 0))) });
      const f = folded(x, days, true);
      for (const [all, shown] of [...f.threads.map((g) => [g.open.length, g.shown]), [f.open.length, f.shown], [x.built_on.length, f.built]])
        expect(all - shown, `${n}: ${shown} of ${all}`).not.toBe(1);
    }
  });

  it('folds what was built on before the two oldest of a list', () => {
    const threads = many(8, (i) => th(i, i < 2 ? 'SAMPLE night gate: the flaky walk found, fixed and logged' : undefined));
    const f = folded(t({ threads, built_on: built(8), finished: bare(12), still_open: open(Array(12).fill(null)) }), quiet, false);
    expect(f.shown).toBe(2);
    expect(f.built).toBeLessThan(8);
  });

  it('is one screen at the most a trend can hold, wherever its items stand', () => {
    const at = WEEK[3];
    const fin: Record<string, Trend['finished']> = {
      listed: bare(12),
      ticks: many(12, (i) => ({ text: line(i), day: at, thread: i % 8 })),
    };
    const on: Record<string, (number | null)[]> = {
      'on none': Array(12).fill(null),
      'on one thread': Array(12).fill(3),
      'one a thread, the rest on none': many(12, (i) => (i < 8 ? i : null)),
      'spread': many(12, (i) => i % 8),
    };
    for (const [a, finished] of Object.entries(fin))
      for (const [b, places] of Object.entries(on)) {
        const x = t({ threads: many(8, th), built_on: built(8), finished, still_open: open(places) });
        const f = folded(x, days, true);
        expect(px(x, f), `finished ${a}, open ${b}`).toBeLessThanOrEqual(LANES_PX);
      }
  });

  it('leaves room for the line that asks for a key', () => {
    // A week that says just under 250 words folds once the page also says that telling it needs a key.
    const x = (n: number) => t({ built_on: built(3), finished: bare(5), still_open: open(Array(n).fill(null)) });
    const n = Array.from({ length: 12 }, (_, i) => i + 1).filter((k) => folded(x(k), quiet, true).shown === k).pop()!;
    expect(n).toBeLessThan(12);
    expect(folded(x(n), quiet, true, true).shown).toBeLessThan(n);
  });

  it('gives a title of two lines its room', () => {
    const long = 'SAMPLE night gate: the flaky walk found, fixed and logged, then watched';
    const x = (title?: string) => t({ threads: many(8, (i) => th(i, title)), built_on: built(3), still_open: open(Array(12).fill(null)) });
    expect(folded(x(long), quiet, false).shown).toBeLessThan(folded(x(), quiet, false).shown);
  });
});

describe('what the page shows when something cannot be read', () => {
  const file = '/SAMPLE/trends/sampleapp.json';
  const stories = (n: number) => Array.from({ length: n }, (_, i) => `/SAMPLE/stories/2026-10-1${i}/s.json`);
  const BROKEN = 'The week told last cannot be read: its file is broken. Tell the week tells it again (one call); the broken file is kept beside it.';

  it('says nothing when every kept file was read, or a server that never says', () => {
    expect(unreadableText(undefined)).toEqual([]);
    expect(unreadableText({ trend: null, stories: [] })).toEqual([]);
  });

  it('says a broken week and how it comes back', () => {
    expect(unreadableText({ trend: file, stories: [] })).toEqual([BROKEN]);
  });

  it('counts the broken stories of the week', () => {
    expect(unreadableText({ trend: null, stories: stories(3) })).toEqual(['3 kept stories of these days cannot be read, so a day may be missing work.']);
    expect(unreadableText({ trend: null, stories: stories(1) })).toEqual(['1 kept story of these days cannot be read, so a day may be missing work.']);
    expect(unreadableText({ trend: file, stories: stories(2) })).toEqual([BROKEN, '2 kept stories of these days cannot be read, so a day may be missing work.']);
  });

  it('keeps a week already on the page when the server is gone', () => {
    expect(weekShown({ isLoading: false }, true)).toBe('week'); // a failed read behind it changes nothing
    expect(weekShown({ isLoading: false }, false)).toBe('error');
    expect(weekShown({ isLoading: true }, false)).toBe('loading');
  });

  it('never reads a server that is down as no active project', () => {
    expect(tilesShown({ isLoading: true, isError: false, data: undefined }, 0)).toBe('loading');
    expect(tilesShown({ isLoading: false, isError: true, data: undefined }, 0)).toBe('error');
    expect(tilesShown({ isLoading: false, isError: false, data: [] }, 0)).toBe('none');
    expect(tilesShown({ isLoading: false, isError: false, data: [{}] }, 1)).toBe('tiles');
    expect(tilesShown({ isLoading: false, isError: true, data: [{}] }, 1)).toBe('tiles'); // read before the server went
    expect(tilesShown({ isLoading: false, isError: true, data: [] }, 0)).toBe('none');
  });
});

describe('the told trend', () => {
  it('reads a finished item as its line, however it was kept', () => {
    // A tree that draws no day and no thread reads a week told with them through this: a plain line each.
    expect([...TREND.finished, { text: 'SAMPLE with a day', day: '2026-10-13', thread: 0 }, { text: 'SAMPLE without', day: null, thread: null }].map(finishedLine)).toEqual([
      'SAMPLE finished', 'SAMPLE with a day', 'SAMPLE without',
    ]);
  });

  it('says what a press cost and what the kept trend covers', () => {
    expect(tellCost({ cost_usd: 0.0213, cached: false })).toBe('one call · $0.02');
    expect(tellCost({ cost_usd: 0, cached: true })).toBe('kept from before · $0.00 — no story changed since');
    expect(toldText(TREND)).toBe('Told for Sun 11 Oct – Sat 17 Oct · $0.02');
  });

  it('marks a listed term in the trend text as in a story', () => {
    const parts = markTerms('SAMPLE: P3 moved on Monday; P30 did not.', ['P3']).filter((p) => p.term);
    expect(parts.map((p) => p.text)).toEqual(['P3']);
  });
});
