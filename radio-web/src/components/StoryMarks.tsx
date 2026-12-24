import type { MarkKind, StopState } from '@/lib/story';
import { cn } from '@/lib/utils';

/**
 * One vocabulary for the lane, the counts and the legend (#149): a filled diamond is his decision, a ring is
 * Claude's own call, a tick is a commit, a square a note, a triangle a push, a dot a server or a file.
 */
export function Mark({ kind, className }: { kind: MarkKind; className?: string }) {
  const c = cn('inline-block shrink-0 align-[-1px]', className);
  switch (kind) {
    case 'you':
      return (
        <svg className={c} width="10" height="12" viewBox="0 0 10 12" aria-hidden>
          <path d="M5 0.5 L9.3 6 L5 11.5 L0.7 6 Z" className="fill-accent" />
        </svg>
      );
    case 'claude':
      return (
        <svg className={c} width="10" height="10" viewBox="0 0 10 10" aria-hidden>
          <circle cx="5" cy="5" r="3.4" className="fill-none stroke-muted-fg" strokeWidth="1.4" />
        </svg>
      );
    case 'commit':
      return (
        <svg className={c} width="6" height="11" viewBox="0 0 6 11" aria-hidden>
          <rect x="2.2" width="1.6" height="11" className="fill-fg/60" />
        </svg>
      );
    case 'note':
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 9 9" aria-hidden>
          <rect x="1" y="1" width="7" height="7" rx="1.2" className="fill-note" />
        </svg>
      );
    case 'push':
      return (
        <svg className={c} width="10" height="9" viewBox="0 0 10 9" aria-hidden>
          <path d="M1 8.5 L5 1 L9 8.5 Z" className="fill-ok" />
        </svg>
      );
    default:
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 9 9" aria-hidden>
          <circle cx="4.5" cy="4.5" r="3.2" className="fill-muted-fg" />
        </svg>
      );
  }
}

export const MARK_LABEL: Record<MarkKind, string> = {
  you: 'your decision',
  claude: 'Claude’s own call',
  commit: 'commit',
  note: 'note',
  push: 'push',
  server: 'server',
  file: 'file',
};

/** A route stop's state as a mark, so the line reads without its words: passed, here now, stopped here, next, stuck. */
export function StopGlyph({ state }: { state: StopState }) {
  const c = 'inline-block shrink-0';
  switch (state) {
    case 'done':
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 10 10" aria-hidden>
          <path d="M1.5 5.4 L4 7.8 L8.5 2.4" className="fill-none stroke-current" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      );
    case 'now':
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 10 10" aria-hidden>
          <circle cx="5" cy="5" r="3.4" className="fill-current" />
        </svg>
      );
    case 'stuck':
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 10 10" aria-hidden>
          <path d="M5 1.2 V6" className="stroke-current" strokeWidth="1.8" strokeLinecap="round" />
          <circle cx="5" cy="8.6" r="1.1" className="fill-current" />
        </svg>
      );
    case 'last':
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 10 10" aria-hidden>
          <circle cx="5" cy="5" r="3" className="fill-none stroke-current" strokeWidth="1.6" />
        </svg>
      );
    default:
      return (
        <svg className={c} width="9" height="9" viewBox="0 0 10 10" aria-hidden>
          <circle cx="5" cy="5" r="3" className="fill-none stroke-current" strokeWidth="1.2" strokeDasharray="2 1.6" />
        </svg>
      );
  }
}
