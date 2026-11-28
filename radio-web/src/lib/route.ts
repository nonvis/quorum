import { useEffect, useState } from 'react';

/** The tabs (#131–#136, #140): Listen · Story · Trend · Recap · Projects · Roles · Agent. */
export type Route =
  | { view: 'listen'; id?: string }
  | { view: 'story' }
  | { view: 'trend' }
  | { view: 'recap' }
  | { view: 'projects' }
  | { view: 'roles'; id?: string }
  | { view: 'agent' };

export function parse(hash: string): Route {
  const [view, id] = hash.replace(/^#\/?/, '').split('/');
  if (view === 'story') return { view: 'story' };
  if (view === 'trend') return { view: 'trend' };
  // `#/generate` was the Recap tab's old address; a bookmark still lands there.
  if (view === 'recap' || view === 'generate') return { view: 'recap' };
  if (view === 'projects') return { view: 'projects' };
  if (view === 'agent') return { view: 'agent' };
  if (view === 'roles') return { view: 'roles', id: id ? decodeURIComponent(id) : undefined };
  return { view: 'listen', id: view === 'listen' && id ? decodeURIComponent(id) : undefined };
}

export function href(r: Route): string {
  if (r.view === 'listen') return r.id ? `#/listen/${encodeURIComponent(r.id)}` : '#/listen';
  if (r.view === 'roles') return r.id ? `#/roles/${encodeURIComponent(r.id)}` : '#/roles';
  return `#/${r.view}`;
}

export function go(r: Route) {
  window.location.hash = href(r);
}

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(window.location.hash));
  useEffect(() => {
    const on = () => setRoute(parse(window.location.hash));
    window.addEventListener('hashchange', on);
    return () => window.removeEventListener('hashchange', on);
  }, []);
  return route;
}
