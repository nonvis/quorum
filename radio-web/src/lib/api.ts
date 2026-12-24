import type {
  Agent,
  AgentCheck,
  AgentSave,
  Candidate,
  Feedback,
  Role,
  RoleSummary,
  Derived,
  EpisodeMeta,
  GenerateRequest,
  Health,
  Project,
  ProjectCheck,
  SaveResult,
  Script,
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
  episodes: () => call<{ episodes: EpisodeMeta[] }>('GET', '/episodes').then((r) => r.episodes),
  episode: (id: string) => call<{ meta: EpisodeMeta; script: Script | null }>('GET', `/episodes/${id}`),
  keep: (id: string, kept: boolean) => call<EpisodeMeta>('POST', `/episodes/${id}/keep`, { kept }),
  remove: (id: string) => call<{ deleted: string }>('DELETE', `/episodes/${id}`),
  scriptMd: async (id: string) => {
    const res = await fetch(`/api/episodes/${id}/script.md`);
    if (!res.ok) throw new ApiError(res.status, 'no script yet');
    return res.text();
  },
  scriptUrl: (id: string) => `/api/episodes/${id}/script.md?download=1`,
  audioUrl: (id: string) => `/api/episodes/${id}/audio`,
  generate: (req: GenerateRequest) => call<{ job: string }>('POST', '/generate', req),
  cancel: (job: string) => call('POST', `/jobs/${job}/cancel`),
  projects: () => call<{ projects: Project[] }>('GET', '/projects').then((r) => r.projects),
  checkProject: (spec: Partial<Project> & { editing?: string }) => call<ProjectCheck>('POST', '/projects/check', spec),
  candidates: () => call<{ repos: Candidate[]; folders: string[] }>('GET', '/projects/candidates'),
  derive: (from: { repo?: string; folder?: string }) => call<Derived>('POST', '/projects/derive', from),
  addProject: (spec: Omit<Project, 'active'>) => call<SaveResult>('POST', '/projects', spec),
  setActive: (id: string, active: boolean) => call<SaveResult>('PATCH', `/projects/${id}`, { active }),
  editProject: (id: string, fields: Partial<Project>) => call<SaveResult>('PATCH', `/projects/${id}`, fields),
  feedback: (id: string) => call<{ feedback: Feedback[] }>('GET', `/episodes/${id}/feedback`).then((r) => r.feedback),
  vote: (id: string, f: { target: 'turn' | 'line'; n: number; vote: 'up' | 'down'; note?: string }) =>
    call<Feedback>('POST', `/episodes/${id}/feedback`, f),
  unvote: (id: string, fid: string) => call('DELETE', `/episodes/${id}/feedback/${fid}`),
  roles: () => call<{ roles: RoleSummary[] }>('GET', '/roles').then((r) => r.roles),
  role: (sid: string) => call<Role>('GET', `/roles/${sid}`),
  saveRole: (sid: string, text: string) => call<Role>('PUT', `/roles/${sid}`, { text }),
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
