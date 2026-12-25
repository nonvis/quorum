import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { StopLine } from '@/components/bits';
import { api, ApiError, failures, onAnswer, type Failure } from './api';
import { IDLE_RUN, reduceRun, runBusy, type StoryRun } from './story';
import type { StoryEvent } from './types';

interface Ctl extends StoryRun {
  /** What went wrong in it, by reason. */
  failures: Failure[];
  /** Check every session of the project, or the one session. */
  refresh: (project: string, session?: string) => Promise<void>;
  dismiss: () => void;
}

const Ctx = createContext<Ctl | null>(null);

/** The toast for a 409: one job at a time on the server. */
function busyToast() {
  toast.warning('A job is running', { description: 'A story check is on; try again when it finishes.' });
}

const LOST = 'the server stopped during this check; once it runs again, press Refresh';

/** Each tab's code. Loaded once the first one shows: a tab first opened after the server stopped took the whole app with it. */
const TABS = [
  () => import('@/views/StoryView'),
  () => import('@/views/TrendView'),
  () => import('@/views/ProjectsView'),
  () => import('@/views/AgentView'),
];

/**
 * A story refresh (#134), kept while you browse; a page reload re-attaches to one still running. Over the app, one line
 * for what stops all of it (StopLine).
 */
export function StoryJobProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [run, set] = useState<StoryRun>(IDLE_RUN);
  const [errors, setErrors] = useState<string[]>([]);
  const es = useRef<EventSource | null>(null);

  const [down, setDown] = useState(false);
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 30_000, retry: down ? false : 1, refetchInterval: down ? 5_000 : false });
  useEffect(
    () =>
      onAnswer((method, e) => {
        setDown(e?.status === 0);
        if (method !== 'GET' && e?.status !== 0) void qc.invalidateQueries({ queryKey: ['health'] }); // a call may have ended or met a stop
      }),
    [qc],
  );
  const wasDown = useRef(false);
  useEffect(() => {
    if (wasDown.current && !down) void qc.invalidateQueries(); // it is back: every tab reads again
    wasDown.current = down;
  }, [down, qc]);
  useEffect(() => {
    for (const tab of TABS) tab().catch(() => undefined);
  }, []);

  const reread = useCallback(() => {
    void qc.invalidateQueries({ queryKey: ['stories'] });
    void qc.invalidateQueries({ queryKey: ['agent'] });
    void qc.invalidateQueries({ queryKey: ['health'] });
  }, [qc]);

  const attach = useCallback(
    (job: string) => {
      es.current?.close();
      const src = new EventSource(`/api/jobs/${job}/events`);
      es.current = src;
      src.onmessage = (m) => {
        const ev = JSON.parse(m.data) as StoryEvent;
        set((r) => reduceRun(r, ev));
        if (ev.event === 'started') setErrors([]);
        if (ev.event === 'error') setErrors((l) => [...l, ev.message]);
        if (ev.event === 'session') void qc.invalidateQueries({ queryKey: ['stories'] });
        if (ev.event === 'exit') {
          src.close();
          reread();
        }
      };
      const lost = (there: boolean) => {
        if (es.current !== src) return;
        es.current = null;
        src.close();
        set((r) => (runBusy(r.phase) ? { ...r, phase: 'failed', error: LOST } : r));
        setErrors([LOST]);
        if (there) reread(); // with no server, everything is read again once it is back
      };
      src.onerror = () => {
        // Closed: the server is there and does not know the job, so it was started again. Else the stream broke off: with
        // the server there the browser picks it up by itself; with no server it asks for ever, and the check looked alive.
        if (src.readyState === EventSource.CLOSED) lost(true);
        else api.health().catch(() => lost(false));
      };
    },
    [qc, reread],
  );

  useEffect(() => {
    api.health().then((h) => {
      const j = h.running.find((x) => x.kind === 'story' && !x.done);
      if (j) {
        set({ ...IDLE_RUN, phase: 'running', job: j.id, project: j.project, startedAt: Date.parse(j.started) });
        attach(j.id);
      }
    }).catch(() => undefined);
    return () => es.current?.close();
  }, [attach]);

  const refresh = useCallback<Ctl['refresh']>(
    async (project, session) => {
      setErrors([]);
      set({ ...IDLE_RUN, phase: 'starting', project, session: session ?? null, startedAt: Date.now() });
      try {
        const { job } = await api.refreshStories(session ? { project, session } : { project });
        set((r) => ({ ...r, job, phase: r.phase === 'starting' ? 'running' : r.phase }));
        attach(job);
      } catch (e) {
        set(IDLE_RUN);
        if (e instanceof ApiError && e.status === 409) busyToast();
        else toast.error('Could not refresh', { description: e instanceof ApiError ? e.message : String(e) });
      }
    },
    [attach],
  );

  const dismiss = useCallback(() => set(IDLE_RUN), []);

  return (
    <Ctx.Provider value={{ ...run, failures: failures(errors), refresh, dismiss }}>
      <StopLine down={down} stopped={health.data?.stopped} />
      {children}
    </Ctx.Provider>
  );
}

export function useStoryJob(): Ctl {
  const c = useContext(Ctx);
  if (!c) throw new Error('useStoryJob outside StoryJobProvider');
  return c;
}
