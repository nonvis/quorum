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

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public errors: string[] = [],
  ) {
    super(message);
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const text = await res.text();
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
