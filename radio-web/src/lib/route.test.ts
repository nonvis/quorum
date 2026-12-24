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

  it('opens on Story, and an address it does not know lands there', () => {
    expect(parse('')).toEqual({ view: 'story' });
    expect(parse('#/nowhere')).toEqual({ view: 'story' });
  });
});
