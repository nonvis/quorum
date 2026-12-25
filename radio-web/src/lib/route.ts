import { useEffect, useState } from 'react';

/** The tabs (#133, #140, #143): Story · Trend · Projects · Agent. */
export type Route =
  | { view: 'story'; day?: string } // a day (YYYY-MM-DD) opens that kept day: Trend's columns link there
  | { view: 'trend' }
  | { view: 'projects' }
  | { view: 'agent' };

export function parse(hash: string): Route {
  const [view, day] = hash.replace(/^#\/?/, '').split('/');
  if (view === 'trend') return { view: 'trend' };
  if (view === 'projects') return { view: 'projects' };
  if (view === 'agent') return { view: 'agent' };
  if (view === 'story' && /^\d{4}-\d{2}-\d{2}$/.test(day ?? '')) return { view: 'story', day };
  // Anything else opens Story, an old link to Listen, Recap or Roles (removed with #143) included.
  return { view: 'story' };
}

export function href(r: Route): string {
  return r.view === 'story' && r.day ? `#/story/${r.day}` : `#/${r.view}`;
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
