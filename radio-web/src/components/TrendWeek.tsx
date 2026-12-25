import { Fragment, useState } from 'react';
import { href } from '@/lib/route';
import { OUTPUT_LABEL, OUTPUT_ORDER } from '@/lib/story';
import { dayLabel, daysText, folded, lineOf, openLane, threadLane, weekWords, type OpenItem, type StripDay, type Tick } from '@/lib/trend';
import type { Trend } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Mark, StopGlyph } from '@/components/StoryMarks';
import { Marked, type TermMarks } from '@/components/Terms';

/** One grid for the strip and every lane: a day is one column from the top of the card to its foot. */
const GRID = 'grid grid-cols-[76px_minmax(0,1fr)] gap-x-3 px-4 lg:grid-cols-[76px_minmax(0,300px)_minmax(0,1fr)] xl:grid-cols-[76px_minmax(0,344px)_minmax(0,1fr)]';
/** The seven days' cell of that grid; below lg it is a line of its own. */
const DAYS = 'col-span-full lg:col-span-1 lg:col-start-3';
const LABEL = 'text-[10.5px] uppercase tracking-wider text-muted-fg';
/** The strip's lines, the same heights in the labels and in each day: the date, the sessions, who decided, what came out. */
const LINE = ['sm:h-[22px]', 'sm:h-[18px]', 'sm:h-[18px]', 'sm:h-[34px]'];
/** A session is a bar, as on Story's lanes; past this many the number says it. */
const BARS = 5;

/** The middle of a day's column, in the lanes' own width; `by` moves it by a part of a column. */
const at = (col: number, days: number, by = 0) => `${((col + 0.5 + by) / days) * 100}%`;
/** Half of a thread's mark, as a part of its day's column. */
const HALF = 0.23;

// ── the strip ($0): the week from the stories alone ───────────────────────────────────────────────────

/** The week (#140, read by looking): seven days, each with its sessions, who decided and what came out. A day opens on Story. */
export function WeekStrip({ week }: { week: StripDay[] }) {
  return (
    <div className={cn(GRID, 'relative py-1.5')}>
      <div className="hidden text-[11.5px] text-muted-fg lg:col-span-2 lg:grid lg:grid-cols-[76px_minmax(0,1fr)] lg:items-center lg:gap-x-3">
        <span className={cn(LINE[0], 'col-span-2')} />
        <span className={cn(LABEL, LINE[1], 'col-span-2 leading-[18px]')}>Sessions</span>
        <span className={cn(LABEL, LINE[2], 'leading-[18px]')}>Decisions</span>
        <span className={cn(LINE[2], 'flex items-center gap-4')}>
          <Legend mark="you" text="yours" />
          <Legend mark="claude" text="Claude’s own" />
        </span>
        <span className={cn(LABEL, LINE[3], 'leading-[18px]')}>Came out</span>
        <span className={cn(LINE[3], 'flex flex-wrap content-start items-center gap-x-4 leading-[18px]')}>
          {OUTPUT_ORDER.filter((k) => k !== 'file').map((k) => (
            <Legend key={k} mark={k} text={OUTPUT_LABEL[k].toLowerCase()} />
          ))}
        </span>
      </div>
      <div className={cn(DAYS, 'grid grid-cols-7')}>
        {week.map((d) => (
          <DayColumn key={d.day} d={d} />
        ))}
      </div>
    </div>
  );
}

function Legend({ mark, text }: { mark: Parameters<typeof Mark>[0]['kind']; text: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <Mark kind={mark} />
      {text}
    </span>
  );
}

function DayColumn({ d }: { d: StripDay }) {
  return (
    <a
      href={href({ view: 'story', day: d.day })}
      title={d.hover}
      aria-label={d.hover}
      data-day={d.day}
      className="min-w-0 rounded-md px-1.5 text-xs tabular-nums transition-colors hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:px-2.5"
    >
      <span className={cn(LINE[0], 'flex items-center gap-x-1.5 text-[13px] font-semibold max-sm:flex-wrap sm:whitespace-nowrap', d.gap && 'font-normal text-muted-fg')}>
        {d.label}
        {d.today && <Badge variant="outline" className="px-1.5 py-0 text-[10px]">today</Badge>}
      </span>
      {d.gap ? (
        <span className="mt-1 block h-[56px] rounded-md border border-dashed border-muted-fg/35" aria-hidden />
      ) : (
        <>
          <span className={cn(LINE[1], 'flex items-center gap-[3px]')}>
            {Array.from({ length: Math.min(d.sessions, BARS) }, (_, i) => (
              <span key={i} className="h-[5px] w-2 rounded-full bg-muted-fg/45 max-sm:hidden" aria-hidden />
            ))}
            <span className="ml-1 font-semibold">{d.sessions}</span>
          </span>
          <span className={cn(LINE[2], 'flex items-center gap-x-3 font-semibold max-sm:flex-wrap')}>
            {d.you > 0 && <span className="inline-flex items-center gap-1 text-accent"><Mark kind="you" />{d.you}</span>}
            {d.claude > 0 && <span className="inline-flex items-center gap-1"><Mark kind="claude" />{d.claude}</span>}
          </span>
          <span className={cn(LINE[3], 'flex flex-wrap content-start items-center gap-x-2.5 font-semibold leading-[17px]')}>
            {d.kinds.map(([k, n]) => (
              <span key={k} className="inline-flex items-center gap-1">
                <Mark kind={k} />
                {n}
              </span>
            ))}
          </span>
        </>
      )}
    </a>
  );
}

/** The day columns drawn behind the whole card: a line between days, today's column tinted. */
export function WeekColumns({ week }: { week: StripDay[] }) {
  return (
    <div className={cn(GRID, 'pointer-events-none absolute inset-0 hidden lg:grid')} aria-hidden>
      <div className="grid grid-cols-7 lg:col-start-3">
        {week.map((d) => (
          <span key={d.day} className={cn('border-l border-dashed', d.today && 'bg-muted/50')} />
        ))}
      </div>
    </div>
  );
}

// ── the told week as lanes under the strip ────────────────────────────────────────────────────────────

/** What is open on the page: one thing at a time ("thread-0", "open-3", …), so what a click opens stays in the window. */
export interface Opened {
  key: string | null;
  toggle: (key: string) => void;
}

/**
 * The week's lanes: each thread with a tick where one of its items finished and its open items under it, what was built
 * on an earlier decision, then what is still open and what finished with no thread to stand on. A list longer than the
 * page holds ends in a "+N more open" that opens the rest in place.
 */
export function TrendLanes({
  t, week, stale, noKey, opened, marks,
}: {
  t: Trend;
  week: StripDay[];
  stale: boolean;
  /** The page also says that telling the week needs a key: a line the lanes leave room for. */
  noKey: boolean;
  opened: Opened;
  marks: TermMarks;
}) {
  const days = week.map((d) => d.day);
  const n = days.length;
  const p = folded(t, week, stale, noKey);
  const row = p.row;
  const [whole, setWhole] = useState<string[]>([]); // the lists a +N has opened
  const flip = (key: string) => setWhole((w) => (w.includes(key) ? w.filter((x) => x !== key) : [...w, key]));
  /** A list's lines as shown, then its +N when some are folded. */
  const list = <T,>(key: string, all: readonly T[], shown: number, what: string, line: (x: T, k: number) => React.ReactNode, name: (first: boolean) => React.ReactNode, under = false) => {
    const open = whole.includes(key);
    return (
      <Fragment key={key}>
        {(open ? all : all.slice(0, shown)).map(line)}
        {shown < all.length && (
          <More
            id={key}
            text={shown > 0 ? `more ${what}` : what}
            count={all.length - shown}
            open={open}
            onToggle={() => flip(key)}
            under={under}
            height={under ? row : undefined}
          >
            {name(shown === 0 && !open)}
          </More>
        )}
      </Fragment>
    );
  };
  const openName = (name: string) => (first: boolean) => (
    <Name first={first} className="text-warn">
      {name}
    </Name>
  );
  const openRow = (x: OpenItem, name: string, first: boolean, under = false) => {
    const key = `open-${x.i}`;
    const open = opened.key === key;
    const l = openLane(x.since, days, t.window.from);
    return (
      <Row key={key} id={key} label={`${x.text} (${l.hover})`} open={open} onToggle={opened.toggle} height={under ? row : undefined}>
        {openName(name)(first)}
        <Text open={open} className={cn('text-[12.5px]', under && 'pl-3')}>
          <Line text={x.text} open={open} marks={marks} under={l.hover} />
        </Text>
        <OpenMarks l={l} n={n} />
      </Row>
    );
  };
  const threadsOpen = whole.includes('more-threads');
  const doneOpen = whole.includes('more-finished');
  return (
    <>
      {t.threads.length > 0 && (
        <Section row={row + 4}>
          {t.threads.map((x, i) => {
            const key = `thread-${i}`;
            const open = opened.key === key;
            return (
              <Fragment key={key}>
                <Row id={key} label={x.title} open={open} onToggle={opened.toggle}>
                  <Name first={i === 0}>Threads</Name>
                  <Text open={open} className="py-[calc((var(--row)-18px)/2)] text-[13.5px] font-semibold leading-[18px]">
                    {open ? <Marked text={x.title} marks={marks} /> : x.title}
                  </Text>
                  <ThreadMarks l={threadLane(x.days, days)} n={n} ticks={p.threads[i].ticks} onTick={() => opened.toggle(key)} />
                </Row>
                {open && (
                  <div className={cn(GRID, 'relative pb-2 pt-0.5')}>
                    <div className="col-span-full rounded-lg bg-muted px-4 py-3 lg:col-span-2 lg:col-start-2" data-opened={key}>
                      {x.days.length > 0 && <div className="text-xs tabular-nums text-muted-fg">{daysText(x.days)}</div>}
                      <p className="mt-1 max-w-prose text-[15px] leading-7">
                        <Marked text={x.text} marks={marks} />
                      </p>
                      {p.threads[i].ticks.map((f) => (
                        <div key={f.i} className="mt-1.5 flex max-w-prose items-baseline gap-2 text-[13.5px] leading-5">
                          <span className="text-ok">
                            <StopGlyph state="done" />
                          </span>
                          <span>
                            <Marked text={f.text} marks={marks} />
                            <span className="ml-2 whitespace-nowrap text-[11px] tabular-nums text-muted-fg">{dayLabel(f.day)}</span>
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                {p.gathered
                  ? threadsOpen && p.threads[i].open.map((o, k) => openRow(o, 'Open', k === 0, true))
                  : list(`more-${i}`, p.threads[i].open, p.threads[i].shown, 'open', (o, k) => openRow(o, 'Open', k === 0, true), openName('Open'), true)}
              </Fragment>
            );
          })}
          {p.gathered && (
            <More id="more-threads" text="open" count={p.threads.reduce((k, x) => k + x.open.length, 0)} open={threadsOpen} onToggle={() => flip('more-threads')} under height={row}>
              {openName('Open')(!threadsOpen)}
            </More>
          )}
        </Section>
      )}
      {t.built_on.length > 0 && (
        <Section row={row}>
          {list('more-built', t.built_on, p.built, 'built on', (x, i) => {
            const key = `built-${i}`;
            const open = opened.key === key;
            return (
              <Row key={key} id={key} label={x.text} open={open} onToggle={opened.toggle}>
                <Name first={i === 0}>Built on</Name>
                <Text open={open} className="text-[12.5px] text-muted-fg">
                  <Line text={x.text} open={open} marks={marks} under={daysText(x.days)} />
                </Text>
                <LinkMarks l={threadLane(x.days, days)} n={n} />
              </Row>
            );
          }, (first) => <Name first={first}>Built on</Name>)}
        </Section>
      )}
      {p.open.length > 0 && (
        <Section row={row}>{list('more-open', p.open, p.shown, 'open', (o, k) => openRow(o, 'Still open', k === 0), openName('Still open'))}</Section>
      )}
      {p.finished.length > 0 && (
        <Section row={row} className="bg-card">
          <div className={cn(GRID, 'relative')}>
            <Name first>Finished</Name>
            <div className="grid gap-x-3 sm:grid-cols-2 lg:col-span-2 lg:grid-cols-3">
              {(doneOpen ? p.finished : p.finished.slice(0, p.done)).map((x) => {
                const key = `finished-${x.i}`;
                const open = opened.key === key;
                return (
                  <Row key={key} id={key} label={x.text} open={open} onToggle={opened.toggle} bare>
                    <span className="flex h-[var(--row)] items-center text-ok">
                      <StopGlyph state="done" />
                    </span>
                    <Text open={open} className="text-[12.5px]">
                      <Line text={x.text} open={open} marks={marks} />
                    </Text>
                  </Row>
                );
              })}
              {p.done < p.finished.length && (
                <More id="more-finished" text="more finished" count={p.finished.length - p.done} open={doneOpen} onToggle={() => flip('more-finished')} bare />
              )}
            </div>
          </div>
        </Section>
      )}
    </>
  );
}

/** One kind of line; `row` is how tall one is. */
function Section({ row, className, children }: { row: number; className?: string; children: React.ReactNode }) {
  return (
    <div className={cn('relative border-t py-[3px]', className)} style={{ '--row': `${row}px` } as React.CSSProperties}>
      {children}
    </div>
  );
}

/** The section's name, on its first row only. */
function Name({ first, className, children }: { first: boolean; className?: string; children: React.ReactNode }) {
  return <span className={cn(LABEL, 'leading-[var(--row)]', className)}>{first && children}</span>;
}

/**
 * One line that opens on a click. The button lies under the row's own words, so a listed term inside opened text can
 * be a button too and that text can be selected; a click anywhere else on the row closes it.
 */
function Row({
  id, label, open, onToggle, bare, height, children,
}: {
  id: string;
  label: string;
  open: boolean;
  onToggle: (key: string) => void;
  /** A finished item: its glyph and its line, no lane. */
  bare?: boolean;
  /** Its own height, where its section's lines are taller: an open item under its thread. */
  height?: number;
  children: React.ReactNode;
}) {
  return (
    <div data-row={id} className={cn('relative items-start', bare ? 'flex gap-2' : GRID)} style={height ? ({ '--row': `${height}px` } as React.CSSProperties) : undefined}>
      <button
        type="button"
        aria-expanded={open}
        aria-label={label}
        title={open ? undefined : label}
        onClick={() => onToggle(id)}
        className={cn('absolute inset-y-0 rounded-md transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', bare ? '-inset-x-1.5' : 'inset-x-2')}
      />
      {children}
    </div>
  );
}

/** What a list folds: "+4 more open", drawn as Story draws a route's folded stops; a click opens the rest in place, a second folds them again. */
function More({
  id, text, count, open, onToggle, under, bare, height, children,
}: {
  id: string;
  text: string;
  count: number;
  open: boolean;
  onToggle: () => void;
  under?: boolean;
  /** Among the finished items: one of the three on a line, no lane. */
  bare?: boolean;
  height?: number;
  children?: React.ReactNode;
}) {
  return (
    <div data-more={id} className={cn('relative items-start', bare ? 'flex' : GRID)} style={height ? ({ '--row': `${height}px` } as React.CSSProperties) : undefined}>
      <button
        type="button"
        aria-expanded={open}
        aria-label={open ? 'Show less' : `+${count} ${text}`}
        onClick={onToggle}
        className={cn('absolute inset-y-0 rounded-md transition-colors hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring', bare ? '-inset-x-1.5' : 'inset-x-2')}
      />
      {children}
      <span className={cn('pointer-events-none relative text-[11.5px] leading-[var(--row)] text-muted-fg', under && 'pl-3')}>
        {open ? 'Show less' : (
          <>
            <span className="rounded-full bg-muted px-1.5 py-px font-medium">+{count}</span> {text}
          </>
        )}
      </span>
    </div>
  );
}

/** A row's words, over its button: closed they let the click through, open they are read, selected and their terms pressed. */
function Text({ open, className, children }: { open: boolean; className?: string; children: React.ReactNode }) {
  return <span data-text className={cn('relative min-w-0', !open && 'pointer-events-none', className)}>{children}</span>;
}

function Line({ text, open, marks, under }: { text: string; open: boolean; marks: TermMarks; under?: string }) {
  if (!open) return <span className="block truncate leading-[var(--row)]">{lineOf(text)}</span>;
  return (
    <span className="block py-[3px] text-[13.5px] leading-5 text-fg">
      <Marked text={text} marks={marks} />
      {under && <span className="mt-0.5 block text-[11px] tabular-nums text-muted-fg">{under}</span>}
    </span>
  );
}

const LANE = 'pointer-events-none relative h-[var(--row)]';

/** From before the week: three dots at the left edge, and the lane goes on from them. */
function Before() {
  return (
    <svg data-before className="absolute left-[3px] top-1/2 -translate-y-1/2" width="14" height="4" viewBox="0 0 14 4" aria-hidden>
      {[2, 7, 12].map((x) => (
        <circle key={x} cx={x} cy="2" r="1.5" className="fill-current" />
      ))}
    </svg>
  );
}
/** Where a lane goes on from those dots. */
const EDGE = '20px';

/** The ring a lane starts from, drawn like Story's: the stroke, nothing inside. */
function Ring({ left, size }: { left: string; size: number }) {
  return (
    <svg data-mark className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2" style={{ left }} width={size} height={size} viewBox="0 0 10 10" aria-hidden>
      <circle cx="5" cy="5" r="3.9" className="fill-none stroke-current" strokeWidth="2" />
    </svg>
  );
}

/**
 * A thread: a mark in each day it moved on, joined from its first day to its last. What finished is a tick under the lane
 * on its day (as what came out is under a session's on Story): its line on hover, the thread's words on a click.
 */
function ThreadMarks({ l, n, ticks, onTick }: { l: ReturnType<typeof threadLane>; n: number; ticks: Tick[]; onTick: () => void }) {
  const line = ticks.length > 0 ? 'top-[36%]' : 'top-1/2'; // room for the ticks under it
  const sameDay = (x: Tick) => ticks.filter((y) => y.col === x.col);
  // The joins run between the marks, never behind them: the marks let the day's column through.
  const joins = l.cols.map((c, i) => ({ to: c, from: i > 0 ? l.cols[i - 1] : null })).filter((j) => j.from !== null || l.before);
  return (
    <span className={cn(DAYS, LANE, 'text-fg/70')}>
      {l.before && <Before />}
      {joins.map((j) => (
        <span
          key={j.to}
          className={cn('absolute h-[3px] -translate-y-1/2 bg-muted-fg/45', line)}
          style={{ left: j.from === null ? EDGE : at(j.from, n, HALF), right: `calc(100% - ${at(j.to, n, -HALF)})` }}
        />
      ))}
      {l.cols.map((c) => (
        <span key={c} data-mark className={cn('absolute h-[9px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-current', line)} style={{ left: at(c, n), width: `${(2 * HALF * 100) / n}%` }} />
      ))}
      {ticks.map((x) => {
        const day = sameDay(x);
        const step = Math.min(0.11, 0.84 / day.length); // as parts of the day's column: every tick stays in its day
        const said = `Finished ${dayLabel(x.day)}: ${x.text}`;
        return (
          <button
            key={x.i}
            type="button"
            data-tick={x.i}
            title={said}
            aria-label={said}
            onClick={onTick}
            className="pointer-events-auto absolute top-[82%] flex -translate-x-1/2 -translate-y-1/2 scale-115 rounded-sm text-ok focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            style={{ left: at(x.col, n, (day.indexOf(x) - (day.length - 1) / 2) * step) }}
          >
            <StopGlyph state="done" />
          </button>
        );
      })}
    </span>
  );
}

/** Built on an earlier decision: a quiet dashed link from the decision's day to what came of it. */
function LinkMarks({ l, n }: { l: ReturnType<typeof threadLane>; n: number }) {
  const last = l.cols[l.cols.length - 1];
  if (last === undefined) return <span className={cn(DAYS, LANE, 'text-muted-fg')}>{l.before && <Before />}</span>;
  const one = !l.before && l.cols.length === 1; // the same day: a short link inside its column
  return (
    <span className={cn(DAYS, LANE, 'text-muted-fg')}>
      {l.before && <Before />}
      <span
        className="absolute top-1/2 h-[1.5px] -translate-y-1/2 bg-[repeating-linear-gradient(to_right,currentColor_0_4px,transparent_4px_8px)] opacity-70"
        style={{ left: l.before ? EDGE : `calc(${at(l.cols[0], n)} + ${one ? -14 : 4}px)`, right: `calc(100% - ${at(last, n)} + 4px)` }}
      />
      {one && <Ring left={`calc(${at(last, n)} - 18px)`} size={8} />}
      {l.cols.map((c, i) =>
        i === l.cols.length - 1 ? (
          <span key={c} data-mark className="absolute top-1/2 size-[7px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-current" style={{ left: at(c, n) }} />
        ) : (
          <Ring key={c} left={at(c, n)} size={8} />
        ),
      )}
    </span>
  );
}

/** Still open: from the day it opened to today and on, with its age in days at the end. */
function OpenMarks({ l, n }: { l: ReturnType<typeof openLane>; n: number }) {
  const end = at(n - 1, n);
  return (
    <span className={cn(DAYS, LANE, 'text-warn')}>
      {l.before ? <Before /> : <Ring left={at(l.col, n)} size={10} />}
      <span
        className="absolute top-1/2 h-[2px] -translate-y-1/2 bg-current opacity-60"
        style={{ left: l.before ? EDGE : `calc(${at(l.col, n)} + 5px)`, right: `calc(100% - ${end} - 10px)` }}
      />
      <svg className="absolute top-1/2 -translate-y-1/2" style={{ left: `calc(${end} + 6px)` }} width="6" height="9" viewBox="0 0 6 9" aria-hidden>
        <path d="M1 1 L5 4.5 L1 8" className="fill-none stroke-current" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span data-age className="absolute top-1/2 -translate-y-1/2 whitespace-nowrap text-[11px] font-semibold tabular-nums" style={{ left: `calc(${end} + 15px)` }}>
        {l.age}
      </span>
    </span>
  );
}

// ── the week in words, over the strip ─────────────────────────────────────────────────────────────────

/** The week in words, read without a press, and where it is heading under it, smaller; one longer than a told week's is opened in place. */
export function WeekWords({ t, opened, marks }: { t: Trend; opened: Opened; marks: TermMarks }) {
  const words = weekWords(t);
  if (words.length === 0) return null;
  return (
    <div className="relative space-y-1.5 border-b bg-card px-4 pb-2.5 pt-2">
      {words.map((w) => {
        const open = opened.key === w.key;
        const big = w.key === 'overview';
        return (
          <div key={w.key} className="grid grid-cols-[76px_minmax(0,1fr)] gap-x-3" data-opened={open ? w.key : undefined}>
            <span className={cn(LABEL, 'leading-[14px]', big ? 'pt-[5px]' : 'pt-[4px]')}>{w.label}</span>
            <p className={big ? 'text-[15px] leading-[22px] lg:columns-2 lg:gap-x-8' : 'text-[13px] leading-5'}>
              <Marked text={open ? w.text : w.shown} marks={marks} />
              {w.cut && (
                <button
                  type="button"
                  aria-expanded={open}
                  onClick={() => opened.toggle(w.key)}
                  className="ml-2 whitespace-nowrap rounded-md text-[13px] font-medium text-accent hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {open ? 'Show less' : 'Read the rest'}
                </button>
              )}
            </p>
          </div>
        );
      })}
    </div>
  );
}
