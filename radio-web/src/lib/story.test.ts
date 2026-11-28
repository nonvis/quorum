import { describe, expect, it } from 'vitest';
import {
  IDLE_RUN, checkText, choosePick, groupOutputs, modelOption, money, newCount, notePath, orderSessions, priceText,
  readPick, reduceRun, runBusy, spendText, usd, writePick, PICK_KEY, type StoryRun,
} from './story';
import type { StoryEvent, StoryOutput, StorySession } from './types';

describe('money', () => {
  it('reads costs so that a cent never vanishes', () => {
    expect(usd(0)).toBe('$0.00');
    expect(usd(null)).toBe('$0.00');
    expect(usd(0.004)).toBe('<$0.01');
    expect(usd(0.012)).toBe('$0.01');
    expect(usd(1.2)).toBe('$1.20');
    expect(money(5)).toBe('$5');
    expect(money(0.8)).toBe('$0.80');
    expect(spendText({ usd: 0.42, cap_usd: 20 })).toBe('$0.42 of $20');     // the cap is $20 a month (#138)
    expect(spendText({ usd: 0, cap_usd: 20 })).toBe('$0.00 of $20');
  });

  it('prices a model per million tokens', () => {
    const m = { id: 'claude-sonnet-5-5', name: 'Sonnet 5.5', in: 3, out: 15 };
    expect(priceText(m)).toBe('$3 / $15 per million tokens (in / out)');
    expect(modelOption(m)).toBe('Sonnet 5.5 · $3 in, $15 out');
    expect(modelOption({ ...m, name: '', in: 0.8, out: 4 })).toBe('claude-sonnet-5-5 · $0.80 in, $4 out');
  });
});

const session = (over: Partial<StorySession>): StorySession => ({
  id: 'x', short: 'x', started: '2026-11-28T00:00:00Z', last: '2026-11-28T01:00:00Z', live: false, first_prompt: '',
  cwd: '', checked_at: null, last_check_usd: null, pending: false, story: null, ...over,
});

describe('sessions', () => {
  it('puts live ones first, then the most recently written', () => {
    const list = [
      session({ id: 'old', last: '2026-11-28T01:00:00Z' }),
      session({ id: 'new', last: '2026-11-28T05:00:00Z' }),
      session({ id: 'live', last: '2026-11-28T03:00:00Z', live: true }),
    ];
    expect(orderSessions(list).map((s) => s.id)).toEqual(['live', 'new', 'old']);
    expect(list[0].id).toBe('old'); // not sorted in place
  });

  it('counts what the last check added', () => {
    expect(newCount(null)).toBe(0);
    expect(newCount({
      big_picture: '', decisions: [{ text: 'a', by: 'you', new: true }, { text: 'b', by: 'claude' }],
      outputs: [{ kind: 'commit', text: 'c', new: true }], open: [],
    })).toBe(2);
  });

  it('says what a check cost and found', () => {
    expect(checkText(session({}))).toBeNull();
    expect(checkText(session({ checked_at: '2026-11-28T01:00:00Z', last_check_usd: 0 }))).toBe('$0.00 — nothing new');
    expect(checkText(session({ checked_at: '2026-11-28T01:00:00Z', last_check_usd: 0.031 }))).toBe('$0.03');
    const s = session({ checked_at: '2026-11-28T01:00:00Z', last_check_usd: 0.031 });
    expect(checkText(s, { id: 'x', changed: false, cost_usd: 0, added: { decisions: 0, outputs: 0 } })).toBe('$0.00 — nothing new');
    expect(checkText(s, { id: 'x', changed: true, cost_usd: 0.02, added: { decisions: 2, outputs: 1 } }))
      .toBe('$0.02 — 2 new decisions, 1 new output');
    expect(checkText(s, { id: 'x', changed: true, cost_usd: 0.004, added: { decisions: 0, outputs: 0 } }))
      .toBe('<$0.01 — the story moved on');
  });
});

describe('what came out', () => {
  it('groups by kind in a fixed order, unknown kinds as files', () => {
    const outs = [
      { kind: 'push', text: 'main → origin' },
      { kind: 'note', text: 'n', ref: 'a.md' },
      { kind: 'commit', text: 'c1' },
      { kind: 'weird', text: 'w' },
      { kind: 'commit', text: 'c2' },
    ] as StoryOutput[];
    expect(groupOutputs(outs).map(([k, l]) => [k, l.map((o) => o.text)])).toEqual([
      ['note', ['n']],
      ['commit', ['c1', 'c2']],
      ['push', ['main → origin']],
      ['file', ['w']],
    ]);
    expect(groupOutputs([])).toEqual([]);
  });

  it('shortens a note’s path to its folder and name', () => {
    expect(notePath('01_Projects/Sample/Notes/35 - Story.md')).toBe('Notes/35 - Story');
    expect(notePath('Notes/35.md')).toBe('Notes/35');
    expect(notePath('README.md')).toBe('README');
  });
});

/** A Storage in memory; `broken` throws on every access, as a locked-down browser can. */
function memory(broken = false): Storage {
  const m = new Map<string, string>();
  const no = () => {
    throw new Error('SecurityError');
  };
  return {
    get length() {
      return m.size;
    },
    clear: () => m.clear(),
    getItem: (k: string) => (broken ? no() : m.get(k) ?? null),
    setItem: (k: string, v: string) => (broken ? no() : void m.set(k, v)),
    removeItem: (k: string) => void m.delete(k),
    key: (i: number) => [...m.keys()][i] ?? null,
  };
}

describe('the last pick', () => {
  it('is remembered per browser', () => {
    const s = memory();
    expect(readPick(s)).toBeNull();
    writePick('sampletool', s);
    expect(s.getItem(PICK_KEY)).toBe('sampletool');
    expect(readPick(s)).toBe('sampletool');
  });

  it('never throws when storage does, or when there is none', () => {
    expect(() => writePick('sampletool', memory(true))).not.toThrow();
    expect(readPick(memory(true))).toBeNull();
    expect(readPick(null)).toBeNull();
    expect(readPick()).toBeNull(); // node: no localStorage
    expect(() => writePick('sampletool')).not.toThrow();
  });

  it('falls back to the first active project', () => {
    const active = [{ id: 'a' }, { id: 'b' }];
    expect(choosePick(active, 'b')).toBe('b');
    expect(choosePick(active, 'gone')).toBe('a');
    expect(choosePick(active, null)).toBe('a');
    expect(choosePick([], 'b')).toBeNull();
  });
});

describe('a refresh, from its events', () => {
  const play = (evs: StoryEvent[], from: StoryRun = { ...IDLE_RUN, phase: 'starting', project: 'sampletool' }) =>
    evs.reduce(reduceRun, from);

  it('runs, checks each session, ends', () => {
    const r = play([
      { event: 'started', kind: 'story', project: 'sampletool' },
      { event: 'log', text: 'session 5e551000: 3.1K new tokens' },
      { event: 'session', id: 's1', changed: true, cost_usd: 0.02, added: { decisions: 1, outputs: 2 } },
      { event: 'session', id: 's2', changed: false, cost_usd: 0, added: { decisions: 0, outputs: 0 } },
    ]);
    expect(r.phase).toBe('running');
    expect(runBusy(r.phase)).toBe(true);
    expect(r.logs).toEqual(['session 5e551000: 3.1K new tokens']);
    expect(Object.keys(r.results)).toEqual(['s1', 's2']);
    const end = play([{ event: 'done', cost_usd: 0.02 }, { event: 'exit', code: 0 }], r);
    expect(end.phase).toBe('done');
    expect(end.cost).toBe(0.02);
    expect(runBusy(end.phase)).toBe(false);
  });

  it('fails with the error it was told', () => {
    const r = play([
      { event: 'started', kind: 'story', project: 'sampletool' },
      { event: 'error', message: 'the month’s cap is reached' },
      { event: 'exit', code: 1 },
    ]);
    expect(r.phase).toBe('failed');
    expect(r.error).toBe('the month’s cap is reached');
  });

  it('starts over when a reconnect sends the job again', () => {
    const r = play([
      { event: 'started', kind: 'story', project: 'sampletool' },
      { event: 'log', text: 'one' },
      { event: 'session', id: 's1', changed: true, cost_usd: 0.01, added: { decisions: 1, outputs: 0 } },
      { event: 'started', kind: 'story', project: 'sampletool' },
      { event: 'log', text: 'one' },
    ]);
    expect(r.logs).toEqual(['one']);
    expect(r.results).toEqual({});
  });

  it('keeps the last 200 log lines', () => {
    const evs: StoryEvent[] = Array.from({ length: 250 }, (_, i) => ({ event: 'log', text: String(i) }));
    const r = play(evs);
    expect(r.logs).toHaveLength(200);
    expect(r.logs[0]).toBe('50');
  });

  it('takes a session event without `added` as nothing added', () => {
    const r = play([{ event: 'session', id: 's1', changed: false, cost_usd: 0 } as unknown as StoryEvent]);
    expect(r.results.s1.added).toEqual({ decisions: 0, outputs: 0 });
  });
});
