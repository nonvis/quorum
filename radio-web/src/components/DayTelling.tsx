import { Fragment, useState } from 'react';
import { dayLabel, foldTelling, restsOn, toldAt } from '@/lib/story';
import type { StorySession, Telling, TellingItem } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Card } from '@/components/ui/card';
import { Marked, type TermMarks } from '@/components/Terms';

const HEAD = 'mb-1 text-[10.5px] font-semibold uppercase tracking-wider';

/** Open a session: its row on this page, or the kept day its story is on. */
export type OpenSession = (id: string, to: string) => void;

/**
 * The project's day in words, on top of Story: what is going on, what waits on him, where it can head next. Each item names the
 * session it rests on, and a click opens that row; one kept from an earlier telling says since which day. Until today is told it
 * is the last one kept, with its day, and it says what a Refresh would do: tell today, or first finish what that day was left with.
 */
export function DayTelling({ t, day, today, rows, days, tells, untold, marks, onOpen }: {
  t: Telling;
  /** The day on the page. */
  day: string;
  today: string;
  rows: StorySession[];
  days: string[];
  /** What a Refresh would tell: today, or only an earlier day: the untold one, or the day of this one. */
  tells: 'today' | 'day' | null;
  untold?: string;
  marks: TermMarks;
  onOpen: OpenSession;
}) {
  const own = t.day === day;
  const [all, setAll] = useState(false);
  const fold = all ? { waiting: t.waiting.length, next: t.next.length, wide: false } : foldTelling(t);
  const list = { t, rows, days, marks, onOpen, onAll: () => setAll(true) };
  return (
    <Card
      data-telling={t.day}
      className={cn('grid gap-x-6 gap-y-3 px-5 py-2.5', fold.wide ? 'lg:grid-cols-[minmax(0,1fr)_minmax(0,2.1fr)_5.5rem]' : 'lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)_minmax(0,1.15fr)]')}
    >
      <div>
        <div className="mb-1 flex flex-wrap items-baseline gap-x-2 text-[11px] text-muted-fg">
          <span className={cn(HEAD, 'mb-0')}>{own ? (day === today ? 'Going on today' : 'Going on that day') : `Where ${dayLabel(t.day, '')} stood`}</span>
          <span className="tabular-nums">
            told {toldAt(t)}
            {!own && tells && (tells === 'today' ? ' · Refresh tells today' : untold ? ` · Refresh tells ${dayLabel(untold, '')}` : ' · Refresh finishes that day')}
          </span>
          {(t.stale || t.unread > 0) && (
            <Badge variant="accent" className="px-1.5 py-0 text-[10px]">
              {t.stale ? 'a story changed since' : t.unread === 1 ? '1 session not read to its end' : `${t.unread} sessions not read to their end`}
            </Badge>
          )}
        </div>
        <p className="text-[13.5px] leading-[1.45]">
          <Marked text={t.standing} marks={marks} />
        </p>
      </div>
      <Items name="waiting" head="Waiting on you" items={t.waiting} n={fold.waiting} none="Nothing." colour="text-warn" {...list} />
      <Items name="next" head="Next" items={t.next} n={fold.next} none="Nothing named." colour="text-ok" {...list} />
    </Card>
  );
}

function Items({ name, head, items, n, none, colour, t, rows, days, marks, onOpen, onAll }: {
  name: 'waiting' | 'next';
  head: string;
  items: TellingItem[];
  /** How many show; the rest are a "+N more". */
  n: number;
  none: string;
  colour: string;
  t: Telling;
  rows: StorySession[];
  days: string[];
  marks: TermMarks;
  onOpen: OpenSession;
  onAll: () => void;
}) {
  return (
    <div>
      <div className={cn(HEAD, colour)}>{head}</div>
      {items.length === 0 && <p className="text-[13px] text-muted-fg">{none}</p>}
      <ul className="space-y-1">
        {items.slice(0, n).map((x, i) => {
          const on = restsOn(x, t, rows, days);
          const first = on.find((s) => s.to);
          return (
            <li
              key={i}
              data-item={`${name}-${i}`}
              onClick={(e) => first?.to && !(e.target as Element).closest('button') && onOpen(first.id, first.to)}
              className={cn('relative pl-3 text-[13px] leading-[1.35]', first && 'cursor-pointer')}
            >
              <span aria-hidden className={cn('absolute left-0 top-[0.5em] size-1.5 rounded-full bg-current', colour)} />
              <span data-words>
                <Marked text={x.text} marks={marks} />
              </span>
              {x.since && <span className="whitespace-nowrap text-[11px] text-muted-fg"> since {dayLabel(x.since, '')}</span>}
              {on.map((s) => (
                <Fragment key={s.id}>
                  {' '}
                  <button
                    type="button"
                    data-rests={s.id}
                    disabled={!s.to}
                    onClick={() => s.to && onOpen(s.id, s.to)}
                    className="ml-0.5 inline-block whitespace-nowrap rounded bg-muted px-1 text-[11px] leading-[1.35] text-muted-fg hover:text-accent disabled:hover:text-muted-fg"
                  >
                    {s.name}
                  </button>
                </Fragment>
              ))}
            </li>
          );
        })}
      </ul>
      {n < items.length && (
        <button type="button" data-telling-more onClick={onAll} className="mt-1 pl-3 text-[11px] text-accent hover:underline">
          +{items.length - n} more
        </button>
      )}
    </div>
  );
}
