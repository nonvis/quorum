import { Fragment, useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import * as DialogPrimitive from '@radix-ui/react-dialog';
import { BookOpen, BookText, ChevronDown, ChevronLeft, ChevronRight, FolderKanban, KeyRound, RefreshCw, X } from 'lucide-react';
import { api, ApiError, type Failure } from '@/lib/api';
import { hm, span, when } from '@/lib/format';
import { href } from '@/lib/route';
import {
  OUTPUT_LABEL, OUTPUT_ORDER, checkText, choosePick, dayLabel, dayTotals, flow, lane, laneHours, laneTicks, marksNew,
  notePath, openFrom, openItems, orderSessions, readPick, refreshTells, rowHover, rowTitle, runBusy, shownRoute, stepDay, storyCounts, usd,
  writePick,
  type DayTotals, type FlowEntry, type MarkKind, type ShownRoute, type StopState, type StoryRun,
} from '@/lib/story';
import { useStoryJob } from '@/lib/storyjob';
import { projectTerms } from '@/lib/terms';
import type { SessionChecked, StoryOutput, StorySession } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Tip } from '@/components/ui/tooltip';
import { Elapsed, Empty, OnAir, ProjectTile, spentText, type TileSignal } from '@/components/bits';
import { DayTelling } from '@/components/DayTelling';
import { LaneAxis, LaneSvg } from '@/components/StoryLane';
import { MARK_LABEL, Mark, StopGlyph } from '@/components/StoryMarks';
import { Marked, TermCard, TermsPanel, useTermExplain, type TermMarks } from '@/components/Terms';

const errText = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

/** The lane's width in px: the day from 00:00 to its last hour. */
const LANE_W = 300;
/** One grid for the header and every row, so the lanes share one time axis. Below lg only the title and what is open show. */
const COLS =
  'grid grid-cols-[28px_minmax(0,1fr)_64px_14px] items-center gap-x-3 lg:grid-cols-[28px_minmax(0,1fr)_314px_104px_116px_64px_14px]';
/**
 * From lg to xl the title's column is too narrow for a headline, so there a row is two lines: the headline, its news and
 * its time over the lane, as far as what is open; the route, the lane and the rest under them, in the columns above.
 */
const BAND = {
  row: 'lg:max-xl:py-1',
  both: 'lg:max-xl:row-span-2 lg:max-xl:row-start-1',
  title: 'lg:max-xl:contents',
  head: 'lg:max-xl:col-span-4 lg:max-xl:col-start-2 lg:max-xl:row-start-1 lg:max-xl:min-w-0',
  under: 'lg:max-xl:row-start-2',
};
const LABEL = 'mt-1.5 text-[11px] uppercase tracking-wider text-muted-fg';
const BOX_HEAD = 'mb-1 text-[10.5px] font-semibold uppercase tracking-wider';
const NO_SIGNAL: TileSignal = { cells: Array(14).fill(0), today: { sessions: 0, live: 0 } };

/**
 * Story (#133), read by looking (#149): a project's day at a glance. The tiles say which projects moved, the
 * telling says what is going on, what waits on him and what can come next, the band counts the day, each session is one row with its lane on the day's time axis, and a click opens the
 * session's whole story in the order it happened. Earlier days are one step back (#151).
 */
export function StoryView({ linked = null }: { linked?: string | null }) {
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects });
  const active = (projects.data ?? []).filter((p) => p.active);
  const [picked, setPicked] = useState<string | null>(() => readPick());
  const pid = choosePick(active, picked);
  const over = useQuery({ queryKey: ['stories', 'overview'], queryFn: api.storiesOverview, refetchInterval: 60_000 });
  const today = over.data?.today ?? null;
  const days = over.data?.days ?? [];
  // An earlier day (a link from Trend opens on one), or null for today. A pick that has left the days kept falls back to today.
  const [dayPick, setDayPick] = useState<string | null>(linked);
  const day = dayPick && dayPick !== today && days.includes(dayPick) ? dayPick : null;
  const [openId, setOpenId] = useState<string | null>(null);
  const pick = (id: string) => {
    setPicked(id);
    writePick(id);
    setOpenId(null);
  };
  // An item of the day's telling opens the session it rests on: its row here, or on the kept day its story is on. The row is
  // brought into the window once it is there.
  const goTo = useRef<string | null>(null);
  const openSession = (id: string, to: string) => {
    goTo.current = id;
    if (to === 'here' && openId === id) return bring(); // open already: nothing is drawn again, so nothing else would
    if (to !== 'here') setDayPick(to === today ? null : to);
    setOpenId(id);
  };
  const bring = () => {
    const row = goTo.current && openId === goTo.current ? document.querySelector(`[data-session="${goTo.current}"]`) : null;
    if (!row) return;
    goTo.current = null;
    const b = row.getBoundingClientRect();
    const past = b.bottom + 16 - window.innerHeight;
    if (past > 0) window.scrollBy({ top: Math.min(past, b.top - 72) }); // under the bar at the top, however much is open
    else if (b.top < 72) window.scrollBy({ top: b.top - 72 });
  };
  useEffect(bring);
  const q = useQuery({
    queryKey: ['stories', pid, day],
    queryFn: () => api.stories(pid!, day),
    enabled: !!pid,
    refetchInterval: day ? false : 60_000, // $0: keeps the live dots and the news marks current
  });
  const sj = useStoryJob();
  const checking = runBusy(sj.phase);
  const data = q.data && q.data.project === pid ? q.data : undefined;
  const noKey = data?.agent.present === false;
  const sessions = orderSessions(data?.sessions ?? []);
  const mine = sj.project === pid;
  const results: Record<string, SessionChecked> = mine ? sj.results : {};
  const blocked = checking || noKey;
  const tells = data ? refreshTells(sessions, noKey, data.telling, data.untold ?? null) : null; // with no session today too: a day left unfinished is finished by it
  const name = data?.name ?? active.find((p) => p.id === pid)?.name ?? pid ?? '';
  const shown = data?.day ?? day ?? today;
  const hours = shown ? laneHours(shown, today ?? shown, over.data?.now ? new Date(over.data.now) : new Date()) : 24;
  const ticks = laneTicks(hours, LANE_W);
  const totals = dayTotals(sessions);
  const signals = new Map((over.data?.projects ?? []).map((p) => [p.id, p as TileSignal]));
  // Terms (#139): the project's own list, marked in its stories; a mark opens the term's card.
  const termsQ = useQuery({ queryKey: ['terms', pid], queryFn: () => api.terms(pid!), enabled: !!pid });
  const termList = termsQ.data && termsQ.data.project === pid ? termsQ.data : null;
  const ex = useTermExplain(pid);
  const [card, setCard] = useState<{ project: string; term: string } | null>(null);
  const [termsOpen, setTermsOpen] = useState(false);
  const cardTerm = card && card.project === pid ? card.term : null;
  const marks: TermMarks = { terms: projectTerms(termList, pid), open: (term) => pid && setCard({ project: pid, term }) };

  return (
    <div className="mx-auto max-w-7xl space-y-3 px-4 pb-6 pt-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Story</h1>
          <p className="text-sm text-muted-fg">
            {day && today
              ? `${name}’s work on ${dayLabel(day, today)}, as its stories were kept.`
              : 'Today’s work on this project, told from its Claude Code sessions.'}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {today && shown && (
            <DayStep
              days={days}
              day={day ?? today}
              today={today}
              onPick={(d) => {
                setDayPick(d === today ? null : d);
                setOpenId(null);
              }}
            />
          )}
          {pid && (
            <Button variant="outline" size="sm" onClick={() => setTermsOpen(true)}>
              <BookText /> Terms{termList ? ` · ${termList.terms.length}` : ''}
            </Button>
          )}
          {data && <span className="text-xs text-muted-fg">This month: {spentText(data.spend)}</span>}
          {!day && (
            <Button
              disabled={!pid || blocked || (sessions.length === 0 && !tells)}
              onClick={() => pid && sj.refresh(pid)}
              title="Check every session of this project: only what is new since the last check is read."
            >
              <RefreshCw className={cn(checking && mine && !sj.session && 'animate-spin')} /> Refresh
            </Button>
          )}
        </div>
      </div>

      {projects.isLoading ? (
        <div className="h-16 animate-pulse rounded-xl bg-muted" />
      ) : projects.isError && !projects.data ? (
        <Card className="p-6 text-sm text-danger">Could not read the projects: {errText(projects.error)}</Card>
      ) : active.length === 0 ? (
        <Card>
          <Empty icon={<FolderKanban />} title="No active project">
            Activate or add one on the <a className="text-accent hover:underline" href={href({ view: 'projects' })}>Projects</a> page.
          </Empty>
        </Card>
      ) : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-[repeat(auto-fit,minmax(150px,1fr))]">
          {active.map((p) => (
            <ProjectTile
              key={p.id}
              p={p}
              on={p.id === pid}
              onClick={() => pick(p.id)}
              signal={signals.get(p.id) ?? (over.isError ? null : NO_SIGNAL)}
            />
          ))}
        </div>
      )}

      {pid && (
        <TermCard
          project={pid}
          name={name}
          term={cardTerm}
          entry={termList?.terms.find((t) => t.term === cardTerm) ?? null}
          ex={ex}
          onClose={() => setCard(null)}
        />
      )}
      {pid && (
        <Dialog open={termsOpen} onOpenChange={setTermsOpen}>
          <DialogContent className="max-w-md gap-0 p-3 pt-11">
            <DialogPrimitive.Title className="sr-only">Terms</DialogPrimitive.Title>
            <DialogPrimitive.Description className="sr-only">Ids from this project’s notes, marked in its stories.</DialogPrimitive.Description>
            <TermsPanel
              project={pid}
              name={name}
              list={termList}
              loading={termsQ.isLoading}
              ex={ex}
              onOpen={(term) => {
                setTermsOpen(false);
                setCard({ project: pid, term });
              }}
            />
          </DialogContent>
        </Dialog>
      )}

      {sj.phase !== 'idle' && mine && <RunPanel run={sj} sessions={sessions} onDismiss={sj.dismiss} />}
      {sj.phase !== 'idle' && !mine && checking && (
        <p className="text-xs text-muted-fg">
          A story check on {active.find((p) => p.id === sj.project)?.name ?? sj.project} is running; Refresh waits for it.
        </p>
      )}

      {noKey && !day && (
        <Card className="flex flex-wrap items-center gap-3 p-4">
          <KeyRound className="size-5 shrink-0 text-accent" />
          <div className="min-w-0 flex-1 text-sm">
            <div className="font-medium">No key yet</div>
            <div className="text-muted-fg">Stories are told on your own Anthropic key. Reading what is already told costs nothing.</div>
          </div>
          <Button asChild variant="outline">
            <a href={href({ view: 'agent' })}>Add your key on Agent</a>
          </Button>
        </Card>
      )}

      {data?.unreadable && (
        <Card className="space-y-1 p-4 text-sm">
          <div className="font-medium text-danger">
            {data.unreadable.length === 1 ? 'A story kept' : `${data.unreadable.length} stories kept`} on this day cannot be read, so the day may be missing work.
          </div>
          <div className="text-muted-fg">
            A finished day’s stories are not told again. Nothing was deleted: a Claude Code session can look at what is in{' '}
            <span className="break-all font-mono text-xs">{data.unreadable.join(', ')}</span>.
          </div>
        </Card>
      )}

      {data?.telling_unreadable && (
        <Card className="space-y-1 px-5 py-3 text-sm">
          <div className="font-medium text-danger">{day ? 'The telling of this day' : 'Today’s telling'} cannot be read: its file is broken.</div>
          <div className="text-muted-fg">
            {day ? 'It is not told again from here. Nothing was deleted:' : 'Refresh tells it again (one call); the broken file is kept beside it:'}{' '}
            <span className="break-all font-mono text-xs">{data.telling_unreadable}</span>
          </div>
        </Card>
      )}
      {data?.telling && shown ? (
        <DayTelling
          key={`${pid} ${data.telling.told_at}`}
          t={data.telling}
          day={shown}
          today={today ?? shown}
          rows={sessions}
          days={days}
          tells={tells}
          untold={data.untold}
          marks={marks}
          onOpen={openSession}
        />
      ) : (
        data && !day && !data.telling_unreadable && (sessions.length > 0 || data.untold) && (
          <p className="px-1 text-sm text-muted-fg">{data.untold && (tells === 'day' || !sessions.length) ? dayLabel(data.untold, '') : 'The day'} is not told yet{tells ? ': Refresh tells it.' : '.'}</p>
        )
      )}

      {!pid ? null : !data && q.isError ? (
        <Card className="p-6 text-sm text-danger">Could not read the stories: {errText(q.error)}</Card>
      ) : !data || !shown ? (
        <div className="space-y-3">
          <div className="h-16 animate-pulse rounded-xl bg-muted" />
          <div className="h-64 animate-pulse rounded-xl bg-muted" />
        </div>
      ) : sessions.length === 0 ? (
        <Card>
          {day && today ? (
            <Empty icon={<BookOpen />} title="No story kept">
              Nothing was told for {name} on {dayLabel(day, today)}.
            </Empty>
          ) : (
            <Empty icon={<BookOpen />} title="Nothing today yet">
              No Claude Code sessions touched {name} today.
            </Empty>
          )}
        </Card>
      ) : (
        <>
          <DayBand t={totals} />
          <Card className="overflow-hidden">
            <div className={cn(COLS, 'border-b px-4 pb-1.5 pt-2.5 text-[10.5px] uppercase tracking-wider text-muted-fg')}>
              <span />
              <span>Session</span>
              <span className="hidden lg:block">
                <LaneAxis ticks={ticks} width={LANE_W} />
              </span>
              <span className="hidden lg:block">Who decided</span>
              <span className="hidden lg:block">What came out</span>
              <span>Open</span>
              <span />
            </div>
            {sessions.map((s) => (
              <SessionRow
                key={s.id}
                s={s}
                day={shown}
                past={!!day}
                hours={hours}
                ticks={ticks}
                open={openId === s.id}
                onToggle={() => setOpenId(openId === s.id ? null : s.id)}
              >
                <SessionOpen
                  s={s}
                  result={results[s.id] ?? null}
                  marks={marks}
                  readOnly={!!day}
                  disabled={blocked}
                  spinning={checking && mine && (sj.session === s.id || !sj.session)}
                  noKey={noKey}
                  onRefresh={() => pid && sj.refresh(pid, s.id)}
                />
              </SessionRow>
            ))}
          </Card>
          <Legend />
        </>
      )}
    </div>
  );
}

/** ‹ Today · Sat 17 Oct ›: a step over the days the store keeps (#151). */
function DayStep({ days, day, today, onPick }: { days: string[]; day: string; today: string; onPick: (day: string) => void }) {
  const prev = stepDay(days, day, -1);
  const next = stepDay(days, day, 1);
  return (
    <div className="flex items-center gap-1">
      <Button size="icon-sm" variant="outline" disabled={!prev} onClick={() => prev && onPick(prev)} aria-label="The day before">
        <ChevronLeft />
      </Button>
      <span className="min-w-[9.5rem] text-center text-sm font-medium tabular-nums">{dayLabel(day, today)}</span>
      <Button size="icon-sm" variant="outline" disabled={!next} onClick={() => next && onPick(next)} aria-label="The day after">
        <ChevronRight />
      </Button>
    </div>
  );
}

/** His share of the decisions, filled; Claude's is the rest of the outline. */
function SplitBar({ you, total, className }: { you: number; total: number; className?: string }) {
  return (
    <div className={cn('overflow-hidden rounded-full border border-muted-fg/70', className)}>
      <div className="h-full bg-accent" style={{ width: `${total ? (you / total) * 100 : 0}%` }} />
    </div>
  );
}

/** The day in five numbers. */
function DayBand({ t }: { t: DayTotals }) {
  const kinds = OUTPUT_ORDER.filter((k) => t.kinds[k] > 0);
  return (
    <Card data-band className="flex flex-wrap items-center gap-x-8 gap-y-3 px-5 py-2">
      <div>
        <div className="text-2xl font-semibold leading-none tabular-nums">{t.sessions}</div>
        <div className={LABEL}>
          {t.sessions === 1 ? 'session' : 'sessions'}
          {t.live > 0 && (
            <>
              {' · '}
              <span className="text-ok">{t.live} live</span>
            </>
          )}
        </div>
      </div>
      {t.told === 0 ? (
        <>
          <p className="text-sm text-muted-fg">Not told yet — Refresh tells them.</p>
          {t.open > 0 && <StillOpen n={t.open} />}
        </>
      ) : (
        <>
          <div className="w-56">
            <SplitBar you={t.you} total={t.you + t.claude} className="h-3" />
            <div className={LABEL}>
              <span className="font-semibold text-accent">{t.you} yours</span> · {t.claude} Claude’s decisions
            </div>
          </div>
          <div>
            <div className="flex min-h-6 items-center gap-4 text-lg font-semibold leading-none tabular-nums">
              {kinds.map((k) => (
                <span key={k} className="inline-flex items-center gap-1.5">
                  <Mark kind={k} className="scale-125" />
                  {t.kinds[k]}
                </span>
              ))}
            </div>
            <div className={LABEL}>{kinds.map((k) => OUTPUT_LABEL[k].toLowerCase()).join(' · ') || 'nothing came out yet'}</div>
          </div>
          <StillOpen n={t.open} />
        </>
      )}
    </Card>
  );
}

function StillOpen({ n }: { n: number }) {
  return (
    <div className="ml-auto text-right">
      <div className="text-2xl font-semibold leading-none tabular-nums text-warn">{n}</div>
      <div className={LABEL}>still open</div>
    </div>
  );
}

function Legend() {
  const kinds: MarkKind[] = ['you', 'claude', 'commit', 'note', 'push'];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-muted-fg">
      {kinds.map((k) => (
        <span key={k} className="inline-flex items-center gap-1.5">
          <Mark kind={k} />
          {MARK_LABEL[k]}
        </span>
      ))}
      <span className="ml-auto">Times are KST.</span>
    </div>
  );
}

const STOP: Record<StopState, string> = {
  done: 'bg-muted text-muted-fg',
  now: 'bg-ok/20 font-semibold text-ok',
  last: 'bg-muted text-fg',
  todo: 'border border-dashed text-muted-fg',
  stuck: 'bg-warn/20 font-semibold text-warn',
};

/** A session's stages as a line of stops (#150): passed, here now, next, stuck. The marks and the gaps are drawn, not written. */
function RouteLine({ route }: { route: ShownRoute }) {
  if (route.stops.length === 0) return null;
  return (
    <span className="flex items-center gap-1 whitespace-nowrap text-[11px]">
      {route.before > 0 && <span className="rounded-full bg-muted px-1.5 py-px text-muted-fg">+{route.before}</span>}
      {route.stops.map((r, i) => (
        <Fragment key={i}>
          {(i > 0 || route.before > 0) && <span aria-hidden className="text-muted-fg/40 before:content-['›']" />}
          <span className={cn('inline-flex items-center gap-1 rounded-full px-1.5 py-px', STOP[r.state])}>
            <StopGlyph state={r.state} />
            {r.label}
          </span>
        </Fragment>
      ))}
    </span>
  );
}

/** One session, one line: is it live, what it is, when it ran and what happened on its lane, who decided, what came out, what is open. */
function SessionRow({
  s, day, past, hours, ticks, open, onToggle, children,
}: {
  s: StorySession;
  day: string;
  /** An earlier kept day. */
  past: boolean;
  hours: number;
  ticks: { x: number; label: string }[];
  open: boolean;
  onToggle: () => void;
  children: React.ReactNode;
}) {
  const c = storyCounts(s.story);
  const stillOpen = openItems(s).length;
  const decided = c.you + c.claude;
  const kinds = OUTPUT_ORDER.filter((k) => c.kinds[k] > 0);
  return (
    <div data-session={s.id} className={cn('border-b last:border-b-0', s.live && 'bg-ok/[0.06]')}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className={cn(COLS, 'w-full px-4 py-1.5 text-left transition-colors hover:bg-muted/40', BAND.row)}
      >
        <span className={cn('flex justify-center lg:max-xl:col-start-1', BAND.both)}>
          {s.live ? (
            <span className="relative inline-flex size-3" aria-label="live">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-ok opacity-60" />
              <span className="relative inline-flex size-3 rounded-full bg-ok" />
            </span>
          ) : (
            <span className={cn('inline-flex size-3 rounded-full border border-muted-fg/60', !s.story && 'border-dashed')} />
          )}
        </span>
        <span className={cn('min-w-0', BAND.title)}>
          {/*
            The headline has the line. Beside the lane the time shows when there is room and gives way whole when
            there is not (it wraps under the line and is clipped there: clip, so nothing can scroll it back into
            view); from lg to xl the line runs over the lane and has room for both (BAND); with no lane the time
            stays and the headline is cut. Live is the dot, never a word here.
          */}
          <span className={cn('flex h-[calc(14.5px*1.25)] flex-nowrap items-baseline gap-x-2 gap-y-4 overflow-clip whitespace-nowrap lg:flex-wrap', BAND.head)}>
            <span className="flex min-w-0 max-w-full items-baseline gap-2">
              <span className="truncate text-[14.5px] font-semibold leading-tight" title={rowHover(s)}>
                {rowTitle(s, 60)}
              </span>
              {s.carried && (
                <span
                  className="shrink-0 rounded-full border px-1.5 text-[10px] text-muted-fg"
                  title={`Nothing ${past ? 'was told of this session on the day shown' : 'is told of this session today yet'}: this is the line it had on that day.`}
                >
                  from {dayLabel(s.carried.day, day)}
                </span>
              )}
              {s.pending > 0 && (
                <Badge variant="accent" className="shrink-0 px-1.5 py-0 text-[10px]">
                  news
                </Badge>
              )}
            </span>
            <span className="shrink-0 text-xs tabular-nums text-muted-fg">{span(s.started, s.last)}</span>
          </span>
          <span className={cn('mt-1 flex h-[18px] items-center overflow-hidden whitespace-nowrap text-[11px] text-muted-fg lg:max-xl:col-start-2 lg:max-xl:mt-0', BAND.under)}>
            {s.unreadable ? (
              <span className="text-danger">Its kept story cannot be read</span>
            ) : s.carried ? (
              past ? 'Nothing told that day' : 'Nothing told today yet'
            ) : s.story ? (
              <RouteLine route={shownRoute(s.story.route, s.live)} />
            ) : (
              'Not told yet'
            )}
          </span>
        </span>
        <span className={cn('hidden lg:block lg:max-xl:col-start-3', BAND.under)}>
          <LaneSvg l={lane(s, day, hours, LANE_W)} ticks={ticks} width={LANE_W} />
        </span>
        <span className={cn('hidden lg:block lg:max-xl:col-start-4', BAND.under)}>
          {decided > 0 && (
            <>
              <SplitBar you={c.you} total={decided} className="h-2" />
              <span className="mt-1 block text-[11px] text-muted-fg">
                <span className="font-semibold text-accent">{c.you}</span> you · {c.claude} Claude
              </span>
            </>
          )}
        </span>
        <span className={cn('hidden items-center gap-2.5 text-[13px] font-semibold tabular-nums lg:flex lg:max-xl:col-start-5', BAND.under)}>
          {kinds.map((k) => (
            <span key={k} className="inline-flex items-center gap-1">
              <Mark kind={k} />
              {c.kinds[k]}
            </span>
          ))}
        </span>
        <span className={cn('lg:max-xl:col-start-6', BAND.both)}>
          {stillOpen > 0 && (
            <span className="whitespace-nowrap rounded-full border border-warn/50 px-2 py-0.5 text-xs font-semibold text-warn">
              {stillOpen} open
            </span>
          )}
        </span>
        {open ? (
          <ChevronDown className={cn('size-4 text-muted-fg lg:max-xl:col-start-7', BAND.both)} />
        ) : (
          <ChevronRight className={cn('size-4 text-muted-fg lg:max-xl:col-start-7', BAND.both)} />
        )}
      </button>
      {open && children}
    </div>
  );
}

/**
 * The session's whole story: right now and what is still open first, then everything in the order it happened. With no
 * words that day, the first two are where it stood at the end of an earlier day, and say so.
 */
function SessionOpen({
  s, result, marks, readOnly, disabled, spinning, noKey, onRefresh,
}: {
  s: StorySession;
  result: SessionChecked | null;
  marks: TermMarks;
  readOnly: boolean;
  disabled: boolean;
  spinning: boolean;
  noKey: boolean;
  onRefresh: () => void;
}) {
  const story = s.story;
  const cost = checkText(s, result);
  const now = s.live && story?.now ? story.now : null;
  const was = s.carried ?? null;
  const stood = (d?: string | null) => (d ? ` · as it stood on ${dayLabel(d, '')}` : '');
  const open = openItems(s);
  return (
    <div className="space-y-4 border-t bg-muted/20 px-4 pb-4 pt-3 lg:pl-[3.25rem]">
      {(story || was) && (
        <>
          {shownRoute(story?.route, s.live).before > 0 && <RouteLine route={shownRoute(story?.route, s.live, Infinity)} />}
          <div className="grid gap-3 md:grid-cols-2">
            <div className={cn('rounded-lg px-3.5 py-2.5', now ? 'bg-ok/10' : 'bg-muted/50')}>
              {now ? (
                <>
                  <div className={cn(BOX_HEAD, 'text-ok')}>Right now</div>
                  <p className="text-sm leading-relaxed">
                    <Marked text={now} marks={marks} />
                  </p>
                  <p className="mt-1.5 text-[13px] leading-relaxed text-muted-fg">
                    <Marked text={story?.big_picture} marks={marks} />
                  </p>
                </>
              ) : (
                <>
                  <div className={cn(BOX_HEAD, 'text-muted-fg')}>{`Big picture${stood(was?.day)}`}</div>
                  <p className="text-sm leading-relaxed">
                    <Marked text={was ? was.big_picture : story?.big_picture} marks={marks} />
                  </p>
                </>
              )}
            </div>
            <div className="rounded-lg bg-warn/10 px-3.5 py-2.5">
              <div className={cn(BOX_HEAD, 'text-warn')}>{`Still open · ${open.length}${stood(openFrom(s))}`}</div>
              {open.length === 0 ? (
                <p className="text-sm text-muted-fg">Nothing.</p>
              ) : (
                <ul className="list-disc space-y-1 pl-4 text-[13px] leading-snug">
                  {open.map((t, k) => (
                    <li key={k}>
                      <Marked text={t} marks={marks} />
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
          {story && <FlowList entries={flow(story)} showNew={marksNew(story)} marks={marks} />}
        </>
      )}
      {!story && (
        <p className="rounded-lg bg-muted/50 px-3 py-2 text-sm text-muted-fg">
          {s.unreadable
            ? `The story kept for this session cannot be read: its file is broken. ${noKey ? 'Add your key on Agent to tell it' : 'Refresh tells it'} again from the start of the day (a new call); the broken file is kept beside it.`
            : readOnly ? 'Not told.' : noKey ? 'Not told yet — add your key on Agent to tell it.' : 'Not told yet — Refresh tells it.'}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-fg">
        {s.checked_at && <span>Last check {when(s.checked_at)}</span>}
        {s.checked_at && cost && <span>·</span>}
        {cost && <span className="tabular-nums">{cost}</span>}
        {(s.checked_at || cost) && <span>·</span>}
        <Tip content={s.cwd || undefined}>
          <span className="font-mono text-[11px]">{s.short}</span>
        </Tip>
        {!readOnly && (
          <Button size="sm" variant="outline" disabled={disabled} onClick={onRefresh} className="ml-auto">
            <RefreshCw className={cn(spinning && 'animate-spin')} /> Refresh
          </Button>
        )}
      </div>
    </div>
  );
}

function NewMark() {
  return <Badge variant="accent" className="shrink-0 px-1.5 py-0 text-[10px]">new</Badge>;
}

/** The story in time order: his rulings on the left in his colour, Claude's calls and what came out on the right. */
function FlowList({ entries, showNew, marks }: { entries: FlowEntry[]; showNew: boolean; marks: TermMarks }) {
  let last = '';
  return (
    <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-x-2.5 gap-y-1.5">
      {entries.map((e, k) => {
        const t = e.at ? hm(e.at) : '';
        const time = t !== last ? t : '';
        last = t;
        return (
          <Fragment key={k}>
            <span className="pt-2 text-right text-[11px] tabular-nums text-muted-fg">{time}</span>
            <FlowItem e={e} showNew={showNew} marks={marks} />
          </Fragment>
        );
      })}
    </div>
  );
}

const RIGHT = 'ml-[18%]';

function FlowItem({ e, showNew, marks }: { e: FlowEntry; showNew: boolean; marks: TermMarks }) {
  if (e.type === 'decision') {
    const you = e.d.by === 'you';
    return (
      <div className={cn('rounded-lg px-3 py-2', you ? 'mr-[18%] border-l-[3px] border-accent bg-accent-soft/60' : cn(RIGHT, 'bg-muted/50'))}>
        <div className="flex items-start gap-2">
          <Mark kind={you ? 'you' : 'claude'} className="mt-1" />
          <span className="min-w-0 flex-1 text-sm leading-snug">
            <Marked text={e.d.text} marks={marks} />
          </span>
          {showNew && e.d.new && <NewMark />}
        </div>
        {you && e.d.quote && (
          <blockquote className="mt-1 pl-[18px] text-xs italic leading-relaxed text-muted-fg">
            “<Marked text={e.d.quote} marks={marks} />”
          </blockquote>
        )}
      </div>
    );
  }
  if (e.type === 'commits') {
    const n = e.list.length;
    return (
      <details className={RIGHT}>
        <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 rounded-lg border border-dashed px-3 py-1 text-xs text-muted-fg hover:bg-muted/40 [&::-webkit-details-marker]:hidden">
          <Mark kind="commit" />
          {n} {n === 1 ? 'commit' : 'commits'}
          {e.at && e.to && e.to !== e.at && hm(e.to) !== hm(e.at) && <span>· to {hm(e.to)}</span>}
          {showNew && e.list.some((o) => o.new) && <NewMark />}
        </summary>
        <ul className="mt-1.5 space-y-1">
          {e.list.map((o, k) => (
            <li key={k} className="flex items-start gap-2 rounded-lg bg-muted/40 px-3 py-1.5">
              <span className="min-w-0 flex-1 text-sm leading-snug">
                <Marked text={o.text} marks={marks} />
              </span>
              {o.ref && <code className="shrink-0 font-mono text-[11px] text-muted-fg">{o.ref.slice(0, 8)}</code>}
              {showNew && o.new && <NewMark />}
            </li>
          ))}
        </ul>
      </details>
    );
  }
  return <OutputItem o={e.o} showNew={showNew} marks={marks} />;
}

function OutputItem({ o, showNew, marks }: { o: StoryOutput; showNew: boolean; marks: TermMarks }) {
  if (o.kind === 'note' || o.kind === 'file')
    return (
      <div className={cn(RIGHT, 'rounded-lg px-3 py-2', o.kind === 'note' ? 'bg-note/10' : 'bg-muted/50')}>
        <div className="flex items-start gap-2">
          <Mark kind={o.kind} className="mt-1" />
          <Tip content={o.ref || undefined}>
            <code className="min-w-0 flex-1 truncate font-mono text-xs">{notePath(o.ref || o.text)}</code>
          </Tip>
          {showNew && o.new && <NewMark />}
        </div>
        {o.ref && o.text && (
          <p className="mt-0.5 pl-[18px] text-[13px] leading-snug text-muted-fg">
            <Marked text={o.text} marks={marks} />
          </p>
        )}
      </div>
    );
  return (
    <div className={cn(RIGHT, 'flex items-start gap-2 rounded-lg bg-muted/50 px-3 py-2')}>
      <Mark kind={o.kind} className="mt-1" />
      <span className="min-w-0 flex-1 text-sm leading-snug">
        <Marked text={o.text} marks={marks} />
      </span>
      {o.ref && <code className="shrink-0 font-mono text-[11px] text-muted-fg">{o.ref}</code>}
      {showNew && o.new && <NewMark />}
    </div>
  );
}

/** A session as its row names it, or by its id when it is not on the page. */
function titleOf(sessions: StorySession[], short: string): string {
  const s = sessions.find((x) => x.short === short);
  return s ? rowTitle(s, 60) : `session ${short}`;
}

function RunPanel({ run, sessions, onDismiss }: { run: StoryRun & { failures: Failure[] }; sessions: StorySession[]; onDismiss: () => void }) {
  const live = runBusy(run.phase);
  const failed = run.failures.reduce((n, f) => n + f.sessions.length, 0);
  const dayFailed = run.failures.some((f) => /^the day( \d{4}-\d\d-\d\d)?: /.test(f.text)); // its own trouble: nothing stopped the calls
  const one = run.session ? sessions.find((s) => s.id === run.session) : null;
  const checked = Object.keys(run.results).length;
  return (
    <Card className="p-4">
      <div className="flex items-center gap-3">
        <OnAir live={live} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">
            {run.session ? `Checking session ${one?.short ?? run.session.slice(0, 8)}` : 'Checking every session'}
          </div>
          <div className="text-xs text-muted-fg">
            {run.phase === 'starting' && 'Starting…'}
            {run.phase === 'running' && (
              <>
                {checked ? `${checked} checked · ` : ''}
                <Elapsed since={run.startedAt} />
              </>
            )}
            {run.phase === 'done' && `Done · ${checked || !run.told ? `${checked} checked` : ''}${checked && run.told ? ', ' : ''}${run.told ? 'the day told' : ''} · ${usd(run.cost)}`}
            {run.phase === 'failed' && (
              <span className="text-danger">
                {failed ? `${checked} checked, ${failed} not` : dayFailed ? `${checked} checked, the day not told` : `Stopped${checked ? ` · ${checked} checked` : ''}`}
              </span>
            )}
          </div>
        </div>
        {!live && (
          <Button size="icon-sm" variant="ghost" onClick={onDismiss} aria-label="Dismiss">
            <X />
          </Button>
        )}
      </div>
      {run.failures.map((f) => (
        <p key={f.text} className="mt-2 whitespace-pre-wrap text-sm text-danger first-letter:uppercase">
          {f.sessions.length === 1 && <span className="font-medium">{titleOf(sessions, f.sessions[0])}: </span>}
          {f.sessions.length > 1 && <span className="font-medium">{f.sessions.length} sessions: </span>}
          {f.text}
        </p>
      ))}
      {run.phase === 'failed' && <p className="mt-1 text-sm text-muted-fg">What is already told is kept; the next Refresh goes on from there.</p>}
      {run.logs.length > 0 && (
        <div className="mt-3 max-h-40 space-y-0.5 overflow-y-auto rounded-lg bg-muted p-3 font-mono text-[11px] leading-relaxed text-muted-fg">
          {run.logs.slice(-60).map((l, k) => (
            <div key={k}>{l}</div>
          ))}
        </div>
      )}
    </Card>
  );
}
