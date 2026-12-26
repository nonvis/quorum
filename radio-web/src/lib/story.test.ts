import { describe, expect, it } from 'vitest';
import {
  IDLE_RUN, cellOpacity, checkText, choosePick, cleanPrompt, cut, dayLabel, dayTotals, firstSentence, flow, foldTelling, groupOutputs, kstHours,
  lane, laneHours, laneTicks, marksNew, modelOption, money, newCount, notePath, openFrom, openItems, orderSessions, priceText, readPick, reduceRun,
  refreshTells, restsOn, rowHover, rowTitle, runBusy, shownRoute, spendText, stepDay, toldAt, usd, writePick, PICK_KEY, type StoryRun,
} from './story';
import type { RouteStop, Story, StoryDecision, StoryEvent, StoryOutput, StorySession, Telling, TellingItem } from './types';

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
  cwd: '', checked_at: null, last_check_usd: null, pending: 0, story: null, ...over,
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
    // what it cost went to an earlier day of the session, told in the same check
    expect(checkText(s, { id: 'x', changed: false, cost_usd: 0.05, added: { decisions: 0, outputs: 0 }, earlier: ['2026-10-16', '2026-10-17'] }))
      .toBe('$0.05 — Fri 16 Oct, Sat 17 Oct told, nothing new since');
    expect(checkText(s, { id: 'x', changed: true, cost_usd: 0.07, added: { decisions: 2, outputs: 0 }, earlier: ['2026-10-17'] }))
      .toBe('$0.07 — Sat 17 Oct told, 2 new decisions');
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
    expect(r.results.s1.earlier).toBeUndefined();
  });

  it('keeps the earlier days a check told', () => {
    const r = play([{ event: 'session', id: 's1', changed: false, cost_usd: 0.05, added: { decisions: 0, outputs: 0 }, earlier: ['2026-10-17'] }]);
    expect(r.results.s1.earlier).toEqual(['2026-10-17']);
  });
});


// ── the day at a glance (#149) and earlier days (#151) ────────────────────────────────────────────────

const DAY = '2026-10-17';
/** A KST clock time of DAY as the ISO instant the store keeps. */
const at = (h: number, m = 0) => new Date(Date.parse(`${DAY}T00:00:00+09:00`) + (h * 60 + m) * 60_000).toISOString();
const told = (over: Partial<Story> = {}): Story => ({ big_picture: 'SAMPLE.', now: null, decisions: [], outputs: [], open: [], ...over });
const dec = (by: StoryDecision['by'], t: string | null, isNew = false, text = 'SAMPLE decision'): StoryDecision =>
  ({ text, by, quote: by === 'you' ? 'SAMPLE words' : null, at: t, new: isNew });
const outp = (kind: StoryOutput['kind'], t: string | null, isNew = false, text = 'SAMPLE output'): StoryOutput =>
  ({ kind, text, ref: null, at: t, new: isNew });

describe('the day at a glance', () => {
  it('counts the day: sessions, live ones, who decided, what came out, what is open', () => {
    const a = session({ id: 'a', live: true, story: told({
      decisions: [dec('you', at(9)), dec('you', at(9)), dec('claude', at(10))],
      outputs: [outp('commit', at(9)), outp('commit', at(10)), outp('note', at(10)), outp('push', at(11))],
      open: ['x', 'y'],
    }) });
    const b = session({ id: 'b', story: told({ decisions: [dec('claude', at(12))], outputs: [outp('server', at(12))], open: ['z'] }) });
    const c = session({ id: 'c', story: null });
    expect(dayTotals([a, b, c])).toEqual({
      sessions: 3, live: 1, told: 2, you: 2, claude: 2, open: 3,
      kinds: { note: 1, commit: 2, push: 1, server: 1, file: 0 },
    });
    expect(dayTotals([])).toEqual({ sessions: 0, live: 0, told: 0, you: 0, claude: 0, open: 0, kinds: { note: 0, commit: 0, push: 0, server: 0, file: 0 } });
  });

  it('reads a KST hour whatever zone the host is in', () => {
    expect(kstHours('2026-10-17T03:42:00Z', DAY)).toBeCloseTo(12.7, 5);
    expect(kstHours('2026-10-16T15:00:00Z', DAY)).toBe(0);              // KST midnight
    expect(kstHours('2026-10-16T14:00:00Z', DAY)).toBe(-1);             // the evening before
  });

  it('ends the lane of today at the next full hour, at least 6, and an earlier day at 24', () => {
    expect(laneHours(DAY, DAY, new Date(at(16, 50)))).toBe(17);
    expect(laneHours(DAY, DAY, new Date(at(17)))).toBe(17);
    expect(laneHours(DAY, DAY, new Date(at(1, 10)))).toBe(6);
    expect(laneHours(DAY, DAY, new Date(at(23, 59)))).toBe(24);
    expect(laneHours('2026-10-15', DAY, new Date(at(16, 50)))).toBe(24);
    expect(laneHours(DAY, DAY, new Date(Number.NaN))).toBe(24);          // no clock (an older server): the whole day, never a throw
  });

  it('places a session on the lane and spreads the marks of one minute apart', () => {
    const s = session({ started: at(12), last: at(16), live: true, story: told({
      decisions: [dec('claude', at(14)), dec('you', at(14)), dec('you', at(14)), dec('you', at(18))],
      outputs: [outp('commit', at(14)), outp('note', at(15))],
    }) });
    const l = lane(s, DAY, 24, 240);
    expect([l.start, l.end, l.live]).toEqual([120, 160, true]);
    expect(l.decisions).toEqual([{ x: 140, kind: 'claude' }, { x: 146, kind: 'you' }, { x: 152, kind: 'you' }, { x: 180, kind: 'you' }]);
    expect(l.outputs).toEqual([{ x: 140, kind: 'commit' }, { x: 150, kind: 'note' }]);
  });

  it('draws a crowd of marks closer together so it ends where the session does', () => {
    const many = Array.from({ length: 11 }, () => dec('you', at(15)));
    const l = lane(session({ started: at(12), last: at(16), story: told({ decisions: many }) }), DAY, 24, 240);
    expect(l.decisions.length).toBe(11);
    expect(l.decisions[0].x).toBe(150);
    expect(l.decisions[10].x).toBeLessThanOrEqual(l.end + 8 + 20);      // 6 px apart would end at 210
    expect(l.decisions[10].x).toBeLessThan(210);
    expect(l.decisions[1].x - l.decisions[0].x).toBeGreaterThanOrEqual(3.5);
  });

  it('keeps a session of two minutes visible and one begun the day before inside the lane', () => {
    const short = lane(session({ started: at(1), last: at(1, 2), story: null }), DAY, 24, 240);
    expect([short.start, short.end]).toEqual([10, 13]);
    const early = lane(session({ started: '2026-10-16T12:00:00Z', last: at(2), story: null }), DAY, 24, 240);
    expect([early.start, early.end, early.decisions, early.outputs]).toEqual([0, 20, [], []]);
    expect(lane(session({ started: at(1), last: at(1), story: told({ outputs: [outp('commit', null)] }) }), DAY, 24, 240).outputs).toEqual([]);
  });

  it('labels the lane every 3 hours', () => {
    expect(laneTicks(17, 340)).toEqual([0, 3, 6, 9, 12, 15].map((h) => ({ x: h * 20, label: `${String(h).padStart(2, '0')}:00` })));
    expect(laneTicks(24, 240).map((t) => t.label)).toEqual(['00:00', '03:00', '06:00', '09:00', '12:00', '15:00', '18:00', '21:00']);
    expect(laneTicks(6, 60).map((t) => t.x)).toEqual([0, 30]);
  });

  it('tells a story in the order it happened, his decision first within a minute, commits folded into runs', () => {
    const s = told({
      decisions: [dec('you', at(14, 25), false, 'A'), dec('claude', at(14, 33), false, 'B')],
      outputs: [
        outp('commit', at(12, 46), false, 'c1'), outp('commit', at(13), false, 'c2'), outp('note', at(14, 12), false, 'n1'),
        outp('commit', at(14, 14), false, 'c3'), outp('commit', at(14, 27), false, 'c4'), outp('commit', at(14, 33), false, 'c5'),
        outp('push', at(15), false, 'p1'), outp('commit', null, false, 'c6'),
      ],
    });
    const f = flow(s);
    expect(f.map((e) => (e.type === 'commits' ? `commits:${e.list.map((o) => o.text).join('+')}` : e.type === 'decision' ? e.d.text : e.o.text))).toEqual([
      'commits:c1+c2', 'n1', 'commits:c3', 'A', 'commits:c4', 'B', 'commits:c5', 'p1', 'commits:c6',
    ]);
    const run = f[0];
    expect(run.type === 'commits' && [run.at, run.to]).toEqual([at(12, 46), at(13)]);
    expect(flow(told())).toEqual([]);
  });

  it('marks nothing new when every item is new: a first check tells the whole session', () => {
    expect(marksNew(told({ decisions: [dec('you', at(9), true)], outputs: [outp('commit', at(9), true)] }))).toBe(false);
    expect(marksNew(told({ decisions: [dec('you', at(9), false)], outputs: [outp('commit', at(9), true)] }))).toBe(true);
    expect(marksNew(told({ decisions: [dec('you', at(9), false)], outputs: [outp('commit', at(9), false)] }))).toBe(false);
    expect(marksNew(told())).toBe(false);
  });

  it('titles a row: the first sentence of the big picture, else the prompt without its paste tags, else the id', () => {
    const bp = 'The gate moved before the screen. Then the note was written.';
    expect(rowTitle(session({ short: '5e551000', first_prompt: 'ignored', story: told({ big_picture: bp }) }))).toBe('The gate moved before the screen');
    expect(rowTitle(session({ short: '5e551000', first_prompt: '<pasted_content id="1a2b"> Run the SAMPLE prompt.\n  My readings: one </pasted_content>', story: null })))
      .toBe('Run the SAMPLE prompt. My readings: one');
    expect(rowTitle(session({ short: '5e551000', first_prompt: 'x', story: told({ big_picture: '' }) }))).toBe('x');
    expect(rowTitle(session({ short: '5e551000', first_prompt: null, story: null }))).toBe('Session 5e551000');
    expect(rowTitle(session({ short: '5e551000', first_prompt: '   ', story: null }))).toBe('Session 5e551000');
  });

  it('cuts a long title at a word and never mid-word', () => {
    const long = 'Sang asked for one shared set of testnet settings for every testnet registry on the Mac and the cloud box';
    expect(cut(long, 40)).toBe('Sang asked for one shared set of testnet…');
    expect(cut(long, 43)).toBe('Sang asked for one shared set of testnet…');
    expect(cut('short', 40)).toBe('short');
    expect(cut('one two, three', 9)).toBe('one two…');
    expect(rowTitle(session({ story: told({ big_picture: long + '. More.' }) }), 40)).toBe('Sang asked for one shared set of testnet…');
    expect(firstSentence('v0.5 stays the default. Next.')).toBe('v0.5 stays the default');
    expect(cleanPrompt('a <pasted_content id="x">b</pasted_content>\n\n c')).toBe('a b c');
  });

  it('steps the day and stops at both ends', () => {
    const days = ['2026-10-15', '2026-10-16', '2026-10-17'];
    expect(stepDay(days, '2026-10-16', -1)).toBe('2026-10-15');
    expect(stepDay(days, '2026-10-16', 1)).toBe('2026-10-17');
    expect(stepDay(days, '2026-10-15', -1)).toBeNull();
    expect(stepDay(days, '2026-10-17', 1)).toBeNull();
    expect(stepDay(days, '2026-01-01', 1)).toBeNull();
  });

  it('labels a day by its date, today by name', () => {
    expect(dayLabel('2026-10-17', '2026-10-17')).toBe('Today · Sat 17 Oct');
    expect(dayLabel('2026-10-16', '2026-10-17')).toBe('Fri 16 Oct');
    expect(dayLabel('2026-12-13', '2026-12-24')).toBe('Sun 13 Dec');
  });

  it('shades a tile cell by its count', () => {
    expect(cellOpacity(0, 11)).toBe(0);
    expect(cellOpacity(11, 11)).toBe(1);
    expect(cellOpacity(1, 11)).toBeGreaterThan(0.3);
    expect(cellOpacity(1, 11)).toBeLessThan(cellOpacity(6, 11));
    expect(cellOpacity(3, 0)).toBe(0);
  });
});

// ── the headline and the route (#150) ─────────────────────────────────────────────────────────────────

describe('a session that began before today and has no words today', () => {
  const carried = { day: '2026-10-16', headline: 'SAMPLE index in four parts', big_picture: 'SAMPLE: three parts are built.', now: null, open: ['SAMPLE a', 'SAMPLE b'] };
  const none: Story = { big_picture: '', decisions: [], outputs: [{ kind: 'commit', text: 'SAMPLE part four' }], open: [] };

  it('is titled by the line it had, never by its id', () => {
    expect(rowTitle(session({ short: '5a3b1e13', carried }))).toBe('SAMPLE index in four parts');
    expect(rowTitle(session({ short: '5a3b1e13', carried, story: none, first_prompt: 'SAMPLE: go on' }))).toBe('SAMPLE index in four parts');
    expect(rowTitle(session({ short: '5a3b1e13', carried: { ...carried, headline: null } }))).toBe('SAMPLE: three parts are built');
    expect(rowHover(session({ carried }))).toMatch(/^SAMPLE index in four parts · /);
  });

  it('counts what it left open in the row and in the band, told today or not', () => {
    expect(openItems(session({ carried }))).toEqual(['SAMPLE a', 'SAMPLE b']);
    expect(openItems(session({ carried, story: none }))).toEqual(['SAMPLE a', 'SAMPLE b']);
    expect(openItems(session({ story: { ...none, open: ['SAMPLE c'] } }))).toEqual(['SAMPLE c']);
    expect(openItems(session({}))).toEqual([]);
    expect([openFrom(session({ carried })), openFrom(session({ carried, story: { ...none, open: ['SAMPLE c'] } })), openFrom(session({ story: none }))]).toEqual(['2026-10-16', null, null]);
    const t = dayTotals([session({ carried }), session({ story: { ...none, open: ['SAMPLE c'] } })]);
    expect([t.sessions, t.told, t.open]).toEqual([2, 1, 3]);
  });
});

describe('the day in words', () => {
  const t: Telling = {
    day: '2026-10-17', standing: 'SAMPLE.', waiting: [], next: [], told_at: '2026-10-17T05:00:00Z', cost_usd: 0.01, stale: false, unread: 0, tells_today: false,
    sessions: [{ id: 'a', title: 'SAMPLE export planned in three options', day: '2026-10-17' }, { id: 'b', title: 'SAMPLE index in four parts', day: '2026-10-16' }],
  };
  const item = (...sessions: string[]): TellingItem => ({ text: 'SAMPLE', refs: ['S1.open.1'], sessions });
  const days = ['2026-10-16', '2026-10-17'];

  it('names each session an item rests on, by its row when it is on the page, and says where a click goes', () => {
    const rows = [session({ id: 'a', story: told({ headline: 'SAMPLE export, option two' }) })];
    expect(restsOn(item('a'), t, rows, days)).toEqual([{ id: 'a', name: 'SAMPLE export, option two', to: 'here' }]);
    expect(restsOn(item('b', 'a'), t, rows, days)).toEqual([
      { id: 'b', name: 'SAMPLE index in four parts', to: '2026-10-16' },
      { id: 'a', name: 'SAMPLE export, option two', to: 'here' },
    ]);
  });

  it('names a session whose row has no title of its own as the telling named it, never by its id', () => {
    const bare = session({ id: 'b', short: '5a3b1e13', story: told({ big_picture: '' }) });
    expect(restsOn(item('b'), t, [bare], days)).toEqual([{ id: 'b', name: 'SAMPLE index in four parts', to: 'here' }]);
    expect(restsOn(item('b'), t, [{ ...bare, first_prompt: 'SAMPLE: go on with it' }], days)[0].name).toBe('SAMPLE index in four parts');
    const carried = { day: '2026-10-16', headline: 'SAMPLE its own line', big_picture: '', now: null, open: [] };
    expect(restsOn(item('b'), t, [{ ...bare, carried }], days)[0].name).toBe('SAMPLE its own line');
  });

  it('says what a Refresh would tell, and only when it can', () => {
    const words = session({ story: told() });
    const line = session({ story: told({ big_picture: '' }), carried: { day: '2026-10-16', headline: 'SAMPLE', big_picture: '', now: null, open: [] } });
    const stands = { stale: false, unread: 0, tells_today: false };
    expect(refreshTells([], false, stands)).toBeNull(); // no session today and nothing left of that day: Refresh is off
    expect(refreshTells([line, words], false, stands)).toBeNull(); // the last telling was told from these very words
    expect(refreshTells([{ ...line, pending: 9 }], false, stands)).toBe('today'); // something unread in it may be words
    expect(refreshTells([words], false, { ...stands, stale: true, tells_today: true })).toBe('today'); // a story of today changed since
    expect(refreshTells([words], true, { stale: true, unread: 1, tells_today: true })).toBeNull(); // no key
    const tools = session({ story: told({ big_picture: '' }) });
    expect([refreshTells([tools], false, null), refreshTells([], false, null)]).toEqual([null, null]); // none kept, and no words to tell one from
    expect([refreshTells([line], false, null), refreshTells([words], false, null), refreshTells([{ ...tools, pending: 9 }], false, null)]).toEqual(['today', 'today', 'today']);
  });

  it('offers to finish the day of a telling that stands in, with a session today or with none', () => {
    const line = session({ story: told({ big_picture: '' }), carried: { day: '2026-10-16', headline: 'SAMPLE', big_picture: '', now: null, open: [] } });
    for (const left of [{ stale: true, unread: 0 }, { stale: false, unread: 1 }, { stale: true, unread: 2 }]) {
      expect(refreshTells([], false, { ...left, tells_today: false })).toBe('day');
      expect(refreshTells([line], false, { ...left, tells_today: false })).toBe('day'); // today's session has only its line
      expect(refreshTells([line], false, { ...left, tells_today: true })).toBe('today'); // that day, and then today
      expect(refreshTells([], true, { ...left, tells_today: false })).toBeNull(); // no key
    }
  });

  it('offers to tell an earlier day no one told, with no telling to stand in', () => {
    const line = session({ story: told({ big_picture: '' }), carried: { day: '2026-10-16', headline: 'SAMPLE', big_picture: '', now: null, open: [] } });
    expect(refreshTells([], false, null, '2026-10-16')).toBe('day');
    expect(refreshTells([line], false, null, '2026-10-16')).toBe('day'); // today's session has only its line of that day
    expect(refreshTells([line], false, null, '2026-10-15')).toBe('today'); // its line is of another day: today is told from it
    expect(refreshTells([line, session({ story: told() })], false, null, '2026-10-16')).toBe('today'); // that day, and then today
    expect(refreshTells([], true, null, '2026-10-16')).toBeNull(); // no key
  });

  it('says when it was told, with the day when that is not the day it tells', () => {
    expect(toldAt(t)).toBe('14:00');
    expect(toldAt({ day: '2026-10-17', told_at: '2026-10-17T14:59:00Z' })).toBe('23:59');
    expect(toldAt({ day: '2026-10-17', told_at: '2026-10-18T00:05:00Z' })).toBe('Sun 18 Oct 09:05'); // finished the morning after
  });

  it('goes nowhere for a session whose day is no longer kept, and names one it does not know by its id', () => {
    expect(restsOn(item('b'), t, [], ['2026-10-17'])[0].to).toBeNull();
    expect(restsOn(item('5a3b1e09-x'), t, [], days)[0]).toEqual({ id: '5a3b1e09-x', name: 'Session 5a3b1e09', to: null });
    expect(restsOn(item('a'), t, [], days)[0].name).toBe('SAMPLE export planned in…');
  });

  it('opens an item kept from an earlier telling on the day whose story it rests on, not on the session’s last', () => {
    const kept = { ...item('b'), days: ['2026-10-14'], since: '2026-10-14' };
    expect(restsOn(kept, t, [], ['2026-10-14', ...days])[0].to).toBe('2026-10-14');
    expect(restsOn(kept, t, [], days)[0].to).toBeNull();
    expect(restsOn(kept, t, [session({ id: 'b' })], days)[0].to).toBe('here');
  });

  it('folds each long list from its own end, and what is next never folds to nothing', () => {
    const lines = (n: number, k: number, since?: string) => Array.from({ length: k }, () => ({ ...item('a'), text: 'x'.repeat(n), ...(since ? { since } : {}) }));
    const fold = (waiting: TellingItem[], next: TellingItem[]) => foldTelling({ waiting, next });
    expect(fold(lines(40, 5), lines(40, 4))).toEqual({ waiting: 5, next: 4, wide: false }); // it all fits
    expect(fold(lines(60, 5), lines(120, 4))).toEqual({ waiting: 5, next: 3, wide: false }); // a long Next folds alone
    expect(fold(lines(120, 5), lines(120, 4))).toEqual({ waiting: 3, next: 3, wide: false }); // twenty words each: each folds on its own
    expect(fold(lines(120, 5, '2026-10-14'), [])).toEqual({ waiting: 5, next: 0, wide: true }); // nothing next: Waiting takes its room
    expect(fold(lines(90, 5), lines(20, 1))).toEqual({ waiting: 5, next: 1, wide: false });
    expect(fold(lines(90, 5, '2026-10-14'), lines(20, 1))).toEqual({ waiting: 3, next: 1, wide: false }); // its day takes room too
    expect(fold([], [])).toEqual({ waiting: 0, next: 0, wide: false });
  });

  it('shows where to head next beside five things of fifteen words that wait on him', () => {
    const lines = (n: number, k: number) => Array.from({ length: k }, () => ({ ...item('a'), text: 'x'.repeat(n) }));
    const f = foldTelling({ waiting: [...lines(90, 4), { ...lines(90, 1)[0], since: '2026-10-14' }], next: lines(80, 4) });
    expect(f.next).toBeGreaterThanOrEqual(2);
    expect(f).toEqual({ waiting: 4, next: 4, wide: false }); // one more than ten lines hold: the last that waits folds
  });

  it('hears that the day was told', () => {
    const r = [{ event: 'started', kind: 'story', project: 'x' }, { event: 'day', told: true, cost_usd: 0.01 }].reduce((s, e) => reduceRun(s, e as StoryEvent), IDLE_RUN);
    expect(r.told).toBe(true);
    expect(reduceRun(r, { event: 'day', day: '2026-10-17', told: false, cost_usd: 0 }).told).toBe(true); // an earlier day was, today had nothing to tell
    expect(reduceRun(r, { event: 'started', kind: 'story', project: 'x' }).told).toBe(false);
  });
});

describe('the headline and the route', () => {
  it('says on hover when a session ran and its first prompt: a time that gave way to a long headline is one hover away', () => {
    const s = session({ started: '2026-11-28T00:10:00Z', last: '2026-11-28T02:40:00Z', first_prompt: 'SAMPLE: rebuild\n  the parser' });
    expect(rowHover(s)).toBe('09:10–11:40 · SAMPLE: rebuild the parser');
    expect(rowHover(session({ started: '2026-11-28T00:10:00Z', last: '2026-11-28T00:10:30Z', first_prompt: null }))).toBe('09:10');
  });

  it('leads the hover with the whole headline, so one the row cuts is still read', () => {
    const at = { started: '2026-11-28T00:10:00Z', last: '2026-11-28T02:40:00Z', first_prompt: 'SAMPLE: rebuild\n  the parser' };
    const headline = 'SAMPLE parser rebuilt around the token table, three passes moved';
    const s = session({ ...at, story: told({ headline }) });
    expect(rowTitle(s, 60)).toBe('SAMPLE parser rebuilt around the token table, three passes…');
    expect(rowHover(s)).toBe(`${headline} · 09:10–11:40 · SAMPLE: rebuild the parser`);
    expect(rowHover(session({ ...at, story: told({ headline: null }) }))).toBe('09:10–11:40 · SAMPLE: rebuild the parser');   // told before headlines
    expect(rowHover(session({ ...at, story: null }))).toBe('09:10–11:40 · SAMPLE: rebuild the parser');
  });

  it('titles a row by its headline when the story has one', () => {
    const bp = 'The gate moved before the screen. Then the note was written.';
    expect(rowTitle(session({ story: told({ headline: 'SAMPLE gate before the screen', big_picture: bp }) }))).toBe('SAMPLE gate before the screen');
    expect(rowTitle(session({ story: told({ headline: null, big_picture: bp }) }))).toBe('The gate moved before the screen');
    expect(rowTitle(session({ story: told({ headline: '', big_picture: bp }) }))).toBe('The gate moved before the screen');
  });

  it('shows a route as told, and the lit stop of a session gone quiet as where it stopped', () => {
    const route: RouteStop[] = [{ label: 'Gate moved', state: 'done' }, { label: 'Note', state: 'now' }, { label: 'Walk', state: 'todo' }];
    expect(shownRoute(route, true)).toEqual({ before: 0, stops: route });
    expect(shownRoute(route, false).stops.map((s) => s.state)).toEqual(['done', 'last', 'todo']);
    expect(shownRoute(undefined, true)).toEqual({ before: 0, stops: [] });
    expect(shownRoute([], false)).toEqual({ before: 0, stops: [] });
  });

  it('folds the earliest stops of a route too long for its line, says how many, and never drops the last', () => {
    const long: RouteStop[] = ['SAMPLE first stage', 'SAMPLE second stage', 'SAMPLE third stage', 'SAMPLE fourth stage', 'Gate walk']
      .map((label, i) => ({ label, state: i === 4 ? 'now' : 'done' }));
    const r = shownRoute(long, true, 50);
    expect(r.before).toBe(3);
    expect(r.stops.map((s) => s.label)).toEqual(['SAMPLE fourth stage', 'Gate walk']);
    expect(shownRoute(long, true, 5)).toEqual({ before: 4, stops: [{ label: 'Gate walk', state: 'now' }] });
    expect(shownRoute(long, true, 500).before).toBe(0);
  });
});
