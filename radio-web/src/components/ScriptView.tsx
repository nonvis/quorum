import { Fragment, useEffect, useRef } from 'react';
import { CornerDownRight } from 'lucide-react';
import { cn } from '@/lib/utils';
import { headingAt, lineLook } from '@/lib/script';
import { speakerColor } from '@/lib/speakers';
import type { Feedback, Line } from '@/lib/types';
import { Vote } from './Vote';

export interface FeedbackCtl {
  list: Feedback[];
  vote: (target: 'turn' | 'line', n: number, vote: 'up' | 'down', note?: string) => void;
  clear: (id: string) => void;
}

import { Badge } from './ui/badge';
import { Tip } from './ui/tooltip';

interface Props {
  lines: Line[];
  active?: number | null;
  onSeek?: (i: number) => void;
  seekable?: Set<number>;
  follow?: boolean;
  compact?: boolean;
  feedback?: FeedbackCtl;
}

/** A recap's lines: a one-call script by section (#137), or an older panel episode as it was. */
export function ScriptView({ lines, active, onSeek, seekable, follow = true, compact = false, feedback }: Props) {
  const box = useRef<HTMLOListElement>(null);
  useEffect(() => {
    if (!follow || active === null || active === undefined) return;
    box.current?.querySelector(`[data-line="${active}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }, [active, follow]);

  const jump = (i: number) =>
    box.current?.querySelector(`[data-line="${i}"]`)?.scrollIntoView({ block: 'center', behavior: 'smooth' });

  const on = lines.filter((l) => l.on_air);
  return (
    <ol ref={box} className={cn('space-y-1', compact && 'text-sm')}>
      {on.map((l, k) => {
        const look = lineLook(l);
        const heading = headingAt(on, k);
        const can = !!onSeek && (!seekable || seekable.has(l.i));
        return (
          <Fragment key={l.i}>
            {heading && (
              <li aria-hidden className="px-3 pb-0.5 pt-3 text-[11px] font-semibold uppercase tracking-wider text-muted-fg">
                {heading}
              </li>
            )}
            <li
              data-line={l.i}
              onClick={can ? () => onSeek?.(l.i) : undefined}
              className={cn(
                'group relative rounded-lg border-l-[3px] px-3 py-2 transition-colors',
                can && 'cursor-pointer hover:bg-muted/60',
                active === l.i && 'bg-accent-soft/70',
                look.host && 'border-l-transparent',
                look.dim && 'opacity-55',
              )}
              style={look.host ? undefined : { borderLeftColor: speakerColor(l.speaker) }}
            >
              <div className="mb-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
                <span className="font-semibold" style={{ color: speakerColor(l.speaker) }}>
                  {l.name ?? l.speaker}
                </span>
                <span className="font-mono text-[10px] text-muted-fg/60">{l.i}</span>
                {look.badges.map((b) => (
                  <Badge key={b.label} variant={b.variant}>
                    {b.label}
                  </Badge>
                ))}
                {feedback && look.votable && (
                  <span className="ml-auto">
                    <Vote
                      mine={feedback.list.find((f) => f.target === 'line' && f.n === l.i)}
                      onVote={(v, note) => feedback.vote('line', l.i, v, note)}
                      onClear={feedback.clear}
                    />
                  </span>
                )}
                {l.about !== null && l.about !== undefined && !look.host && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      jump(l.about!);
                    }}
                    className="inline-flex items-center gap-0.5 text-muted-fg hover:text-fg"
                  >
                    <CornerDownRight className="size-3" /> on line {l.about}
                  </button>
                )}
              </div>
              <p className={cn('leading-relaxed', look.host && 'text-muted-fg italic', look.struck && 'line-through')}>{l.text}</p>
              {look.note && !compact && (
                <Tip content={look.detail ?? undefined}>
                  <p className="mt-1 truncate font-mono text-[11px] text-muted-fg/80">{look.note}</p>
                </Tip>
              )}
            </li>
          </Fragment>
        );
      })}
    </ol>
  );
}
