import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, ApiError } from './api';
import type { Agent, Stories } from './types';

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
  project: 'quorum',
  name: 'Quorum',
  day: '2026-11-28',
  sessions: [
    {
      id: '7717196f-dee2-41b6-9acb-c7a9e86d5d6f',
      short: '7717196f',
      started: '2026-11-28T09:12:00Z',
      last: '2026-11-28T10:40:00Z',
      live: true,
      first_prompt: 'let us move Radio onto the API',
      cwd: '/Users/x/nonvis/second-brain',
      checked_at: '2026-11-28T10:30:00Z',
      last_check_usd: 0.012,
      pending: true,
      story: {
        big_picture: 'Radio moves to the API.',
        now: 'Writing the Story view.',
        decisions: [{ text: 'Radio calls the API', by: 'you', quote: 'we use API also', at: '2026-11-28T09:20:00Z', new: true }],
        outputs: [{ kind: 'note', text: 'The design', ref: '01_Projects/Quorum/35 - Story.md', at: '2026-11-28T09:30:00Z', new: false }],
        open: ['the Python lane'],
      },
    },
  ],
  spend: { month: '2026-11', usd: 0.42, cap_usd: 5 },
  agent: { present: true },
};

const AGENT: Agent = {
  key: { present: true, tail: '…abcd', mode_ok: true },
  model: 'claude-sonnet-5-5',
  models: [{ id: 'claude-sonnet-5-5', name: 'Sonnet 5.5', in: 3, out: 15 }],
  spend: { month: '2026-11', usd: 0.42, calls: 12, cap_usd: 5 },
  sent_line: 'Story and Recap send your prompts, Claude’s replies and the names of the tools it used to Anthropic, on this key.',
};

describe('stories', () => {
  it('reads one project’s day', async () => {
    const sent = serve(() => ({ body: STORIES }));
    const r = await api.stories('quorum');
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ url: '/api/stories?project=quorum', method: 'GET', body: undefined });
    expect(r.sessions[0].story?.decisions[0].by).toBe('you');
    expect(r.spend.cap_usd).toBe(5);
  });

  it('escapes the project id', async () => {
    const sent = serve(() => ({ body: STORIES }));
    await api.stories('a b&c');
    expect(sent[0].url).toBe('/api/stories?project=a%20b%26c');
  });

  it('refreshes a project, or one session, as a job', async () => {
    const sent = serve(() => ({ status: 202, body: { job: 'j1' } }));
    expect(await api.refreshStories({ project: 'quorum' })).toEqual({ job: 'j1' });
    await api.refreshStories({ project: 'quorum', session: 's1' });
    expect(sent.map((s) => [s.method, s.url, s.body])).toEqual([
      ['POST', '/api/stories/refresh', { project: 'quorum' }],
      ['POST', '/api/stories/refresh', { project: 'quorum', session: 's1' }],
    ]);
    expect(sent[0].headers).toEqual({ 'Content-Type': 'application/json' });
  });

  it('says 409 when a job runs', async () => {
    serve(() => ({ status: 409, body: { error: 'a job is already running' } }));
    const e = await api.refreshStories({ project: 'quorum' }).catch((x) => x);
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

describe('generate', () => {
  it('asks for today’s recap: a project and who is invited, nothing else', async () => {
    const sent = serve(() => ({ status: 202, body: { job: 'g1' } }));
    await api.generate({ project: 'quorum', with: ['operator'] });
    await api.generate({ project: 'quorum' });
    expect(sent.map((s) => s.body)).toEqual([{ project: 'quorum', with: ['operator'] }, { project: 'quorum' }]);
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
