import { describe, expect, it } from 'vitest';
import {
  anyStory, dayCounts, dayLabel, daysText, firstSentence, outputsText, sinceText, tellCost, timelineRows, toldText, trendSections,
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
    expect(sinceText('2026-10-13')).toBe('since Tue 13 Oct');
    expect(sinceText(null)).toBeNull();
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

  it('builds the timeline oldest first, today last, with the gaps muted', () => {
    const days = [gap('2026-10-11'), told('2026-10-12'), gap('2026-10-13'), told('2026-10-17', { big_pictures: [] })];
    const rows = timelineRows(days);
    expect(rows.map((r) => [r.label, r.gap, r.today])).toEqual([
      ['Sun 11 Oct', true, false],
      ['Mon 12 Oct', false, false],
      ['Tue 13 Oct', true, false],
      ['Sat 17 Oct', false, true],
    ]);
    expect(rows[1]).toEqual({
      day: '2026-10-12', label: 'Mon 12 Oct', today: false, gap: false, counts: '2 sessions · 5 decisions (2 yours)',
      outputs: '4 notes, 2 commits, 1 push', line: 'SAMPLE: the gate is planned.',
    });
    expect([rows[0].counts, rows[0].line, rows[0].outputs]).toEqual(['no story kept', '', '']);
    expect(rows[3].line).toBe('');
    expect(anyStory(days)).toBe(true);
    expect(anyStory([gap('2026-10-11')])).toBe(false);
    expect(timelineRows([])).toEqual([]);
  });
});

describe('the told trend', () => {
  it('lists the sections in their order, the empty ones left out', () => {
    expect(trendSections(TREND)).toEqual(['threads', 'finished', 'still_open']);
    expect(trendSections({ ...TREND, built_on: [{ text: 'x', days: [] }], heading: 'next' })).toEqual([
      'threads', 'built_on', 'finished', 'still_open', 'heading',
    ]);
    expect(trendSections({ ...TREND, threads: [], finished: [], still_open: [], heading: '  ' })).toEqual([]);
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
