import { lazy, Suspense, useEffect, useState } from 'react';
import { Toaster } from 'sonner';
import { useRoute } from '@/lib/route';
import { applyTheme, initialTheme, type Theme } from '@/lib/theme';
import { TopBar } from '@/components/TopBar';

// Each tab's code loads the first time it is opened, so the first paint ships only the shell.
const AgentView = lazy(() => import('@/views/AgentView').then((m) => ({ default: m.AgentView })));
const ProjectsView = lazy(() => import('@/views/ProjectsView').then((m) => ({ default: m.ProjectsView })));
const StoryView = lazy(() => import('@/views/StoryView').then((m) => ({ default: m.StoryView })));
const TrendView = lazy(() => import('@/views/TrendView').then((m) => ({ default: m.TrendView })));

function Loading() {
  return (
    <div className="mx-auto max-w-5xl px-4 py-6">
      <div className="h-24 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}

export function App() {
  const route = useRoute();
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => applyTheme(theme), [theme]);

  return (
    <div className="min-h-full">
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
