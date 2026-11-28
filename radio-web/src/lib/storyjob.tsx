import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { api, ApiError } from './api';
import { IDLE_RUN, reduceRun, type StoryRun } from './story';
import type { StoryEvent } from './types';

interface Ctl extends StoryRun {
  /** Check every session of the project, or the one session. */
  refresh: (project: string, session?: string) => Promise<void>;
  dismiss: () => void;
}

const Ctx = createContext<Ctl | null>(null);

/** The toast for a 409: one job at a time on the server (a story refresh or a recap). */
export function busyToast() {
  toast.warning('A job is running', { description: 'A story check or a recap is on; try again when it finishes.' });
}

/** A story refresh (#134), kept while you browse; a page reload re-attaches to one still running. */
export function StoryJobProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [run, set] = useState<StoryRun>(IDLE_RUN);
  const es = useRef<EventSource | null>(null);

  const reread = useCallback(() => {
    void qc.invalidateQueries({ queryKey: ['stories'] });
    void qc.invalidateQueries({ queryKey: ['agent'] });
  }, [qc]);

  const attach = useCallback(
    (job: string) => {
      es.current?.close();
      const src = new EventSource(`/api/jobs/${job}/events`);
      es.current = src;
      src.onmessage = (m) => {
        const ev = JSON.parse(m.data) as StoryEvent;
        set((r) => reduceRun(r, ev));
        if (ev.event === 'session') void qc.invalidateQueries({ queryKey: ['stories'] });
        if (ev.event === 'exit') {
          src.close();
          reread();
        }
      };
      src.onerror = () => {
        if (src.readyState === EventSource.CLOSED) {
          set((r) => (r.phase === 'running' ? { ...r, phase: 'failed', error: r.error ?? 'lost the job’s events' } : r));
          reread();
        }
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

  return <Ctx.Provider value={{ ...run, refresh, dismiss }}>{children}</Ctx.Provider>;
}

export function useStoryJob(): Ctl {
  const c = useContext(Ctx);
  if (!c) throw new Error('useStoryJob outside StoryJobProvider');
  return c;
}
