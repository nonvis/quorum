import { describe, expect, it } from 'vitest';
import { hm, span, when } from './format';

const NOW = new Date('2026-10-17T05:00:00Z'); // 14:00 KST

describe('when', () => {
  it('reads in KST', () => {
    expect(when('2026-10-17T04:05:00Z', NOW)).toBe('Today 13:05');
    expect(when('2026-10-16T13:10:00Z', NOW)).toBe('Yesterday 22:10');
    expect(when('2026-10-16T14:59:00Z', NOW)).toBe('Yesterday 23:59');
    expect(when('2026-10-16T15:01:00Z', NOW)).toBe('Today 00:01');
    expect(when('2026-10-14T00:12:00Z', NOW)).toMatch(/^Wed 14 Oct, 09:12$/);
  });
});

describe('span', () => {
  it('says when a session ran, in KST', () => {
    expect(hm('2026-10-17T00:12:00Z')).toBe('09:12');
    expect(span('2026-10-17T00:12:00Z', '2026-10-17T02:40:30Z')).toBe('09:12–11:40');
    expect(span('2026-10-17T00:12:00Z', '2026-10-17T00:12:40Z')).toBe('09:12');
  });
});
