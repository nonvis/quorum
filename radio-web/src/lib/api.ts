import type {
  Agent,
  AgentCheck,
  AgentSave,
  Candidate,
  Derived,
  Health,
  Project,
  ProjectCheck,
  SaveResult,
  Stories,
  StoryOverview,
  StoryRefreshRequest,
  TermExplained,
  TermList,
  TermLookup,
  TrendView,
} from './types';

/**
 * What stops every model call now: the key on file refused since `at`, the month's cap until `until` (YYYY-MM-DD), or the
 * spend ledger at `path`, which cannot be read whole (`usd`: the least it still shows).
 */
export type Stopped =
  | { why: 'key'; at: string; until: null }
  | { why: 'cap'; at: string; until: string }
  | { why: 'ledger'; at: null; until: null; path: string; usd: number | null };

// The fields a failing state adds to what the server answers; absent when nothing is wrong.
declare module './types' {
  interface Health {
    stopped?: Stopped | null;
  }
  interface Agent {
    stopped?: Stopped | null;
  }
  interface Spend {
    /** The ledger cannot be read whole: `usd` is the least it still shows. */
    broken?: boolean;
  }
  interface StorySession {
    /** Its kept story is there and cannot be read: `story` is null. */
    unreadable?: boolean;
  }
  interface Stories {
    /** An earlier day's files that cannot be read, whosever they are. */
    unreadable?: string[];
  }
  interface TermList {
    /** Its file, when it is there and cannot be read: `terms` is empty. */
    unreadable?: string;
  }
  interface TrendView {
    /** The told week's file, and the window's story files, that cannot be read. */
    unreadable?: { trend: string | null; stories: string[] };
  }
}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public errors: string[] = [],
  ) {
    super(message);
  }
}

/** An ApiError of status 0: the studio's own server gave no answer. */
export const SERVER_DOWN = 'Radio Studio’s server is not answering. Start it again in a terminal: quorum web start';

type Heard = (method: string, e: ApiError | null) => void;
const hearing = new Set<Heard>();

/** Hear how every request ended (null: answered), for what the whole app shows; returns how to stop hearing. */
export function onAnswer(f: Heard): () => void {
  hearing.add(f);
  return () => void hearing.delete(f);
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  try {
    const data = await ask<T>(method, path, body);
    hearing.forEach((f) => f(method, null));
    return data;
  } catch (e) {
    if (e instanceof ApiError) hearing.forEach((f) => f(method, e));
    throw e;
  }
}

async function ask<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  let text: string;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    text = await res.text();
  } catch {
    throw new ApiError(0, SERVER_DOWN);
  }
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    if (res.ok) throw new ApiError(res.status, 'the server sent something that is not JSON');
  }
  if (!res.ok) throw new ApiError(res.status, data?.error ?? res.statusText, data?.errors ?? []);
  return data as T;
}

export const api = {
  health: () => call<Health>('GET', '/health'),
  projects: () => call<{ projects: Project[] }>('GET', '/projects').then((r) => r.projects),
  checkProject: (spec: Partial<Project> & { editing?: string }) => call<ProjectCheck>('POST', '/projects/check', spec),
  candidates: () => call<{ repos: Candidate[]; folders: string[] }>('GET', '/projects/candidates'),
  derive: (from: { repo?: string; folder?: string }) => call<Derived>('POST', '/projects/derive', from),
  addProject: (spec: Omit<Project, 'active'>) => call<SaveResult>('POST', '/projects', spec),
  setActive: (id: string, active: boolean) => call<SaveResult>('PATCH', `/projects/${id}`, { active }),
  editProject: (id: string, fields: Partial<Project>) => call<SaveResult>('PATCH', `/projects/${id}`, fields),
  // Story (#133): $0 to read; a refresh is a job (409 while any job runs), its events on /jobs/<id>/events.
  // `day` (YYYY-MM-DD) reads an earlier kept day from the store alone (#151); the overview feeds the tiles (#149).
  stories: (project: string, day?: string | null) =>
    call<Stories>('GET', `/stories?project=${encodeURIComponent(project)}${day ? `&day=${encodeURIComponent(day)}` : ''}`),
  storiesOverview: () => call<StoryOverview>('GET', '/stories/overview'),
  refreshStories: (req: StoryRefreshRequest) => call<{ job: string }>('POST', '/stories/refresh', req),
  // Terms (#139): a lookup is $0 and adds nothing; explain is one short call, $0 while its passage holds.
  terms: (project: string) => call<TermList>('GET', `/terms?project=${encodeURIComponent(project)}`),
  lookupTerm: (project: string, term: string) => call<TermLookup>('POST', '/terms/lookup', { project, term }),
  addTerm: (project: string, term: string) => call<TermList>('POST', '/terms', { project, term }),
  explainTerm: (project: string, term: string) => call<TermExplained>('POST', '/terms/explain', { project, term }),
  removeTerm: (project: string, term: string) =>
    call<TermList>('DELETE', `/terms/${encodeURIComponent(project)}/${encodeURIComponent(term)}`),
  // Trend (#140): the days are $0; Tell the week is one call, $0 again until a story changes.
  trend: (project: string) => call<TrendView>('GET', `/trend?project=${encodeURIComponent(project)}`),
  tellTrend: (project: string) => call<TrendView>('POST', '/trend', { project }),
  // Agent (#135): the key goes in (check, save) and never comes back: only its tail.
  agent: () => call<Agent>('GET', '/agent'),
  checkKey: (key?: string) => call<AgentCheck>('POST', '/agent/check', key ? { key } : {}),
  saveAgent: (body: AgentSave) => call<Agent>('PUT', '/agent', body),
  removeKey: () => call<Agent>('DELETE', '/agent/key'),
};

/** Why some sessions were not checked: the reason once, and the sessions (their first 8 characters) it stopped. */
export interface Failure {
  text: string;
  sessions: string[];
}

/** A run's errors by reason. A refresh goes on past a session that failed, so there can be several. */
export function failures(errors: string[]): Failure[] {
  const out: Failure[] = [];
  for (const e of errors) {
    const m = /^session ([0-9a-f]{8}): ([\s\S]*)$/.exec(e);
    const text = m ? m[2] : e;
    let f = out.find((x) => x.text === text);
    if (!f) out.push((f = { text, sessions: [] }));
    if (m) f.sessions.push(m[1]);
  }
  return out;
}
