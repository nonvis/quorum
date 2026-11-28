import { describe, expect, it } from 'vitest';
import { fromStored } from './draft';
import { href, parse, type Route } from './route';

describe('route', () => {
  it('has the six tabs', () => {
    const tabs: Route[] = [
      { view: 'listen' }, { view: 'story' }, { view: 'recap' }, { view: 'projects' }, { view: 'roles' }, { view: 'agent' },
    ];
    for (const r of tabs) expect(parse(href(r))).toEqual(r.view === 'listen' || r.view === 'roles' ? { ...r, id: undefined } : r);
    expect(tabs.map(href)).toEqual(['#/listen', '#/story', '#/recap', '#/projects', '#/roles', '#/agent']);
  });

  it('keeps ids, and lands an old Generate address on Recap', () => {
    expect(parse('#/listen/ep%201')).toEqual({ view: 'listen', id: 'ep 1' });
    expect(parse('#/roles/builder')).toEqual({ view: 'roles', id: 'builder' });
    expect(parse('#/generate')).toEqual({ view: 'recap' });
    expect(parse('')).toEqual({ view: 'listen', id: undefined });
    expect(parse('#/nowhere')).toEqual({ view: 'listen', id: undefined });
    expect(href({ view: 'listen', id: 'ep 1' })).toBe('#/listen/ep%201');
  });
});

describe('the recap draft', () => {
  it('keeps only the project and an Operator invite from an older stored draft', () => {
    expect(fromStored({
      kind: 'recap', project: 'quorum', range: 'week', date: '2026-11-01', invite: ['product', 'operator', 3],
      question: 'q', specialties: ['builder'], context: ['e1'],
    })).toEqual({ project: 'quorum', invite: ['operator'] });
    expect(fromStored(null)).toEqual({});
    expect(fromStored('x')).toEqual({});
    expect(fromStored({ project: 7 })).toEqual({});
  });
});
