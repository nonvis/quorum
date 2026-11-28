import { lazy, Suspense, useEffect, useState } from 'react';
import { Toaster } from 'sonner';
import { usePlayer } from '@/lib/player';
import { useRoute } from '@/lib/route';
import { applyTheme, initialTheme, type Theme } from '@/lib/theme';
import { cn } from '@/lib/utils';
import { PlayerBar } from '@/components/PlayerBar';
import { TopBar } from '@/components/TopBar';

// Each tab's code loads the first time it is opened, so the first paint ships only the shell.
const AgentView = lazy(() => import('@/views/AgentView').then((m) => ({ default: m.AgentView })));
const ListenView = lazy(() => import('@/views/ListenView').then((m) => ({ default: m.ListenView })));
const ProjectsView = lazy(() => import('@/views/ProjectsView').then((m) => ({ default: m.ProjectsView })));
const RecapView = lazy(() => import('@/views/RecapView').then((m) => ({ default: m.RecapView })));
const RolesView = lazy(() => import('@/views/RolesView').then((m) => ({ default: m.RolesView })));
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
  const player = usePlayer();
  const [theme, setTheme] = useState<Theme>(initialTheme);
  useEffect(() => applyTheme(theme), [theme]);

  return (
    <div className={cn('min-h-full', player.episode && 'pb-24')}>
      <TopBar route={route} theme={theme} onTheme={() => setTheme(theme === 'dark' ? 'light' : 'dark')} />
      <Suspense fallback={<Loading />}>
        {route.view === 'listen' && <ListenView id={route.id} />}
        {route.view === 'story' && <StoryView />}
        {route.view === 'trend' && <TrendView />}
        {route.view === 'recap' && <RecapView />}
        {route.view === 'projects' && <ProjectsView />}
        {route.view === 'roles' && <RolesView id={route.id} />}
        {route.view === 'agent' && <AgentView />}
      </Suspense>
      <PlayerBar />
      <Toaster theme={theme} position="top-right" richColors closeButton />
    </div>
  );
}
