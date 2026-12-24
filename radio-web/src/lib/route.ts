import { useEffect, useState } from 'react';

/** The tabs (#133, #140, #143): Story · Trend · Projects · Agent. */
export type Route =
  | { view: 'story' }
  | { view: 'trend' }
  | { view: 'projects' }
  | { view: 'agent' };

export function parse(hash: string): Route {
  const [view] = hash.replace(/^#\/?/, '').split('/');
  if (view === 'trend') return { view: 'trend' };
  if (view === 'projects') return { view: 'projects' };
  if (view === 'agent') return { view: 'agent' };
  // Anything else opens Story, an old link to Listen, Recap or Roles (removed with #143) included.
  return { view: 'story' };
}

export function href(r: Route): string {
  return `#/${r.view}`;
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
