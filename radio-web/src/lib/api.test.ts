import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError, failures, onAnswer, SERVER_DOWN } from './api';
import type { Agent, Stories, TermList, TermLookup } from './types';

interface Sent {
  url: string;
  method: string;
  body: unknown;
  headers: Record<string, string> | undefined;
}

/** fetch answered by `reply`, every request kept as it was sent. */
function serve(reply: (s: Sent) => { status?: number; body?: unknown }) {
  const sent: Sent[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const s: Sent = {
      url,
      method: init?.method ?? 'GET',
      body: init?.body === undefined ? undefined : JSON.parse(String(init.body)),
      headers: init?.headers as Record<string, string> | undefined,
    };
    sent.push(s);
    const r = reply(s);
    const text = r.body === undefined ? '' : JSON.stringify(r.body);
    return new Response(text, { status: r.status ?? 200 });
  }));
  return sent;
}

afterEach(() => vi.unstubAllGlobals());

const STORIES: Stories = {
  project: 'sampletool',
  name: 'Sample Tool',
  day: '2026-11-28',
  sessions: [
    {
      id: '5e551000-0000-4000-8000-000000000001',
      short: '5e551000',
      started: '2026-11-28T09:12:00Z',
      last: '2026-11-28T10:40:00Z',
      live: true,
      first_prompt: 'SAMPLE: move the radio onto the API',
      cwd: '/Users/x/vault',
      checked_at: '2026-11-28T10:30:00Z',
      last_check_usd: 0.012,
      pending: 2048,
      story: {
        big_picture: 'Radio moves to the API.',
        now: 'Writing the Story view.',
        decisions: [{ text: 'Radio calls the API', by: 'you', quote: 'SAMPLE: call the API', at: '2026-11-28T09:20:00Z', new: true }],
        outputs: [{ kind: 'note', text: 'The design', ref: '01_Projects/Sample/Notes/35 - Story.md', at: '2026-11-28T09:30:00Z', new: false }],
        open: ['the Python lane'],
      },
    },
  ],
  telling: {
    day: '2026-11-28', standing: 'SAMPLE: the radio is moving onto the API.', next: [], told_at: '2026-11-28T10:31:00Z', cost_usd: 0.01, stale: false, unread: 0, tells_today: false,
    waiting: [{ text: 'SAMPLE: a look at the Python lane', refs: ['S1.open.1'], sessions: ['5e551000-0000-4000-8000-000000000001'] }],
    sessions: [{ id: '5e551000-0000-4000-8000-000000000001', title: 'SAMPLE: radio onto the API', day: '2026-11-28' }],
  },
  spend: { month: '2026-11', usd: 0.42, cap_usd: 20 },
  agent: { present: true },
};

const AGENT: Agent = {
  key: { present: true, tail: '…abcd', mode_ok: true },
  model: 'claude-sonnet-5-5',
  models: [{ id: 'claude-sonnet-5-5', name: 'Sonnet 5.5', in: 3, out: 15 }],
  spend: { month: '2026-11', usd: 0.42, calls: 12, cap_usd: 20 },
  sent_line: 'Story sends your prompts, Claude’s replies and the names of the tools it used to Anthropic, on this key.',
};

describe('stories', () => {
  it('reads one project’s day', async () => {
    const sent = serve(() => ({ body: STORIES }));
    const r = await api.stories('sampletool');
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ url: '/api/stories?project=sampletool', method: 'GET', body: undefined });
    expect(r.sessions[0].story?.decisions[0].by).toBe('you');
    expect(r.spend.cap_usd).toBe(20);
  });

  it('escapes the project id', async () => {
    const sent = serve(() => ({ body: STORIES }));
    await api.stories('a b&c');
    expect(sent[0].url).toBe('/api/stories?project=a%20b%26c');
  });

  it('refreshes a project, or one session, as a job', async () => {
    const sent = serve(() => ({ status: 202, body: { job: 'j1' } }));
    expect(await api.refreshStories({ project: 'sampletool' })).toEqual({ job: 'j1' });
    await api.refreshStories({ project: 'sampletool', session: 's1' });
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([
      ['POST', '/api/stories/refresh', { project: 'sampletool' }],
      ['POST', '/api/stories/refresh', { project: 'sampletool', session: 's1' }],
    ]);
    expect(sent[0].headers).toEqual({ 'Content-Type': 'application/json' });
  });

  it('says 409 when a job runs', async () => {
    serve(() => ({ status: 409, body: { error: 'a job is already running' } }));
    const e = await api.refreshStories({ project: 'sampletool' }).catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(409);
    expect(e.message).toBe('a job is already running');
  });
});

describe('agent', () => {
  it('reads the key’s tail, the model, the spend', async () => {
    const sent = serve(() => ({ body: AGENT }));
    const r = await api.agent();
    expect(sent[0]).toMatchObject({ url: '/api/agent', method: 'GET' });
    expect(r.key).toEqual({ present: true, tail: '…abcd', mode_ok: true });
    expect(r.spend.calls).toBe(12);
  });

  it('checks a pasted key, or the key on file', async () => {
    const sent = serve(() => ({ body: { ok: true, models: AGENT.models } }));
    const r = await api.checkKey('sk-ant-test');
    await api.checkKey();
    await api.checkKey('');
    expect(r.models[0].id).toBe('claude-sonnet-5-5');
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([
      ['POST', '/api/agent/check', { key: 'sk-ant-test' }],
      ['POST', '/api/agent/check', {}],
      ['POST', '/api/agent/check', {}],
    ]);
  });

  it('brings a refused key back as the server’s error', async () => {
    serve(() => ({ status: 400, body: { error: 'Anthropic refused the key (401)' } }));
    const e = await api.checkKey('sk-ant-bad').catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(400);
    expect(e.message).toBe('Anthropic refused the key (401)');
  });

  it('saves the key and the model, or the model alone; removes the key', async () => {
    const sent = serve(() => ({ body: AGENT }));
    expect((await api.saveAgent({ key: 'sk-ant-test', model: 'claude-sonnet-5-5' })).key.tail).toBe('…abcd');
    await api.saveAgent({ model: 'claude-sonnet-5-5' });
    await api.removeKey();
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([
      ['PUT', '/api/agent', { key: 'sk-ant-test', model: 'claude-sonnet-5-5' }],
      ['PUT', '/api/agent', { model: 'claude-sonnet-5-5' }],
      ['DELETE', '/api/agent/key', undefined],
    ]);
  });

  it('never puts the key in an address', async () => {
    const sent = serve(() => ({ body: AGENT }));
    await api.checkKey('sk-ant-secret');
    await api.saveAgent({ key: 'sk-ant-secret' });
    expect(sent.every((s) => !s.url.includes('sk-ant'))).toBe(true);
  });
});

const LOOKUP: TermLookup = {
  term: 'P3', project: 'sample', project_name: 'Sample Project', found: true, name: 'SAMPLE lantern step',
  path: '01_Projects/Sample/Plans/10 - SAMPLE Plan.md', title: 'SAMPLE Plan', ref: 'Plans/10', line: 12, kind: 'row',
  section: '5 · SAMPLE phases', passage: 'Phase: **P3 · SAMPLE lantern step**',
  mentions: [{ path: '01_Projects/Sample/Logs/34 - SAMPLE Log.md', title: 'SAMPLE Log', ref: 'Logs/34', line: 6, text: 'SAMPLE: P3 ran.' }],
  source: 'index',
};
const LIST: TermList = {
  project: 'sample',
  terms: [{
    term: 'P3', found: true, name: 'SAMPLE lantern step', path: LOOKUP.path, title: 'SAMPLE Plan', ref: 'Plans/10', line: 12,
    kind: 'row', section: '5 · SAMPLE phases', passage: LOOKUP.passage, mentions: LOOKUP.mentions, added_at: '2026-11-28T12:00:00Z',
    simple: null, detailed: null, related: [], explained_at: null, cost_usd: null,
  }],
};

describe('terms', () => {
  it('reads a project’s list', async () => {
    const sent = serve(() => ({ body: LIST }));
    const r = await api.terms('sample');
    expect(sent[0]).toMatchObject({ url: '/api/terms?project=sample', method: 'GET', body: undefined });
    expect(r.terms[0].name).toBe('SAMPLE lantern step');
  });

  it('looks a term up without adding it, then adds it', async () => {
    const sent = serve((s) => ({ body: s.url === '/api/terms/lookup' ? LOOKUP : LIST }));
    expect((await api.lookupTerm('sample', 'P3')).ref).toBe('Plans/10');
    expect((await api.addTerm('sample', 'P3')).terms).toHaveLength(1);
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([
      ['POST', '/api/terms/lookup', { project: 'sample', term: 'P3' }],
      ['POST', '/api/terms', { project: 'sample', term: 'P3' }],
    ]);
    expect(sent[0].headers).toEqual({ 'Content-Type': 'application/json' });
  });

  it('explains a listed term in one call', async () => {
    const sent = serve(() => ({ body: { term: 'P3', simple: 's', detailed: 'd', related: ['D17'], cost_usd: 0.012, cached: false } }));
    const r = await api.explainTerm('sample', 'P3');
    expect([r.simple, r.detailed, r.related, r.cost_usd, r.cached]).toEqual(['s', 'd', ['D17'], 0.012, false]);
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([['POST', '/api/terms/explain', { project: 'sample', term: 'P3' }]]);
  });

  it('removes a term by its escaped id, a slash or a hash kept inside it', async () => {
    const sent = serve(() => ({ body: { project: 'sample', terms: [] } }));
    await api.removeTerm('sample', 'P3');
    await api.removeTerm('sample', 'Notes/34');
    await api.removeTerm('sample', '#12');
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([
      ['DELETE', '/api/terms/sample/P3', undefined],
      ['DELETE', '/api/terms/sample/Notes%2F34', undefined],
      ['DELETE', '/api/terms/sample/%2312', undefined],
    ]);
  });

  it('brings the cap back as the server’s error', async () => {
    serve(() => ({ status: 402, body: { error: "this month's cap is $20.00: nothing was sent" } }));
    const e = await api.explainTerm('sample', 'P3').catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(402);
    expect(e.message).toContain('nothing was sent');
  });
});

describe('a model call that failed', () => {
  it('brings the server’s words and its status', async () => {
    serve(() => ({ status: 502, body: { error: 'the key was refused (401): paste a new one on the Agent tab' } }));
    for (const ask of [() => api.tellTrend('sample'), () => api.explainTerm('sample', 'P3'), () => api.checkKey()]) {
      const e = await ask().catch((x) => x);
      expect(e).toBeInstanceOf(ApiError);
      expect([e.status, e.message]).toEqual([502, 'the key was refused (401): paste a new one on the Agent tab']);
    }
  });
});

describe('the studio’s own server gone', () => {
  it('says so and what to do, never "TypeError: Failed to fetch"', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))));
    const e = await api.stories('sample').catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect([e.status, e.message]).toEqual([0, SERVER_DOWN]);
    expect(SERVER_DOWN).toContain('quorum web start');
  });

  it('is the same when it goes while it answers', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, text: () => Promise.reject(new TypeError('network error')) })));
    expect((await api.agent().catch((x) => x)).status).toBe(0);
  });

  it('is heard by the app, and so is its coming back', async () => {
    const heard: [string, number | null][] = [];
    const off = onAnswer((method, e) => heard.push([method, e ? e.status : null]));
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))));
    await api.health().catch(() => undefined);
    serve((s) => (s.method === 'GET' ? { body: {} } : { status: 409, body: { error: 'a job is already running' } }));
    await api.health();
    await api.refreshStories({ project: 'sample' }).catch(() => undefined);
    off();
    await api.health();
    expect(heard).toEqual([['GET', 0], ['GET', null], ['POST', 409]]);
  });
});

describe('a refresh’s errors by reason', () => {
  it('says a reason once, with every session it stopped', () => {
    expect(failures([
      'session 5e551001: the key was refused (401): paste a new one on the Agent tab',
      'session 5e551002: the key was refused (401): paste a new one on the Agent tab',
      'session 5e551003: Anthropic is overloaded (529): try again in a few minutes',
    ])).toEqual([
      { text: 'the key was refused (401): paste a new one on the Agent tab', sessions: ['5e551001', '5e551002'] },
      { text: 'Anthropic is overloaded (529): try again in a few minutes', sessions: ['5e551003'] },
    ]);
  });

  it('keeps an error that names no session as it is', () => {
    expect(failures(['this month’s cap is $40.00: nothing was sent', 'yesterday: SAMPLE'])).toEqual([
      { text: 'this month’s cap is $40.00: nothing was sent', sessions: [] },
      { text: 'yesterday: SAMPLE', sessions: [] },
    ]);
    expect(failures([])).toEqual([]);
  });
});

describe('call', () => {
  it('keeps the status when an error is not JSON', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<html>bad gateway</html>', { status: 502, statusText: 'Bad Gateway' })));
    const e = await api.agent().catch((x) => x);
    expect(e).toBeInstanceOf(ApiError);
    expect(e.status).toBe(502);
  });
});
