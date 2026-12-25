import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Toaster } from 'sonner';
import { api, onAnswer } from '@/lib/api';
import { useRoute } from '@/lib/route';
import { applyTheme, initialTheme, type Theme } from '@/lib/theme';
import { StopLine } from '@/components/bits';
import { TopBar } from '@/components/TopBar';

// The first paint ships only the shell and the open tab's code; the other tabs' code loads right after it, so a tab first
// opened once the server has stopped is there (the import failed, and took the whole app with it).
const TABS = {
  agent: () => import('@/views/AgentView').then((m) => ({ default: m.AgentView })),
  projects: () => import('@/views/ProjectsView').then((m) => ({ default: m.ProjectsView })),
  story: () => import('@/views/StoryView').then((m) => ({ default: m.StoryView })),
  trend: () => import('@/views/TrendView').then((m) => ({ default: m.TrendView })),
};
const AgentView = lazy(TABS.agent);
const ProjectsView = lazy(TABS.projects);
const StoryView = lazy(TABS.story);
const TrendView = lazy(TABS.trend);

function Loading() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-6">
      <div className="h-24 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}

/** What stops the whole app: the studio's own server gone, heard from every request, or what health says stops a model call. */
function useStop() {
  const qc = useQueryClient();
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
  return { down, stopped: health.data?.stopped };
}

export function App() {
  const route = useRoute();
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => applyTheme(theme), [theme]);
  useEffect(() => {
    for (const tab of Object.values(TABS)) tab().catch(() => undefined);
  }, []);
  const stop = useStop();

  return (
    <div className="min-h-full">
      <StopLine {...stop} />
      <TopBar route={route} theme={theme} onTheme={() => setTheme(theme === 'dark' ? 'light' : 'dark')} />
      <Suspense fallback={<Loading />}>
        {route.view === 'story' && <StoryView key={route.day ?? ''} linked={route.day ?? null} />}
        {route.view === 'trend' && <TrendView />}
        {route.view === 'projects' && <ProjectsView />}
        {route.view === 'agent' && <AgentView />}
      </Suspense>
      <Toaster theme={theme} position="top-right" richColors closeButton />
    </div>
  );
}
