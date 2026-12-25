import { describe, expect, it } from 'vitest';
import { href, parse, type Route } from './route';

describe('route', () => {
  it('has the four tabs, Story first', () => {
    const tabs: Route[] = [{ view: 'story' }, { view: 'trend' }, { view: 'projects' }, { view: 'agent' }];
    for (const r of tabs) expect(parse(href(r))).toEqual(r);
    expect(tabs.map(href)).toEqual(['#/story', '#/trend', '#/projects', '#/agent']);
  });

  it('lands an old Listen, Recap or Roles link on Story (#143)', () => {
    for (const old of ['#/listen', '#/listen/ep%201', '#/recap', '#/generate', '#/roles', '#/roles/builder']) {
      expect(parse(old), old).toEqual({ view: 'story' });
    }
  });

  it('opens Story on a day from a link, and on today from the tab', () => {
    expect(href({ view: 'story', day: '2026-10-16' })).toBe('#/story/2026-10-16');
    expect(parse('#/story/2026-10-16')).toEqual({ view: 'story', day: '2026-10-16' });
    expect(parse('#/story')).toEqual({ view: 'story' });
    for (const bad of ['#/story/', '#/story/yesterday', '#/story/2026-1-6', '#/listen/2026-10-16']) expect(parse(bad), bad).toEqual({ view: 'story' });
  });

  it('opens on Story, and an address it does not know lands there', () => {
    expect(parse('')).toEqual({ view: 'story' });
    expect(parse('#/nowhere')).toEqual({ view: 'story' });
  });
});
