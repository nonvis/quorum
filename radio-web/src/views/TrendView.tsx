import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { CircleCheck, CircleDashed, FolderKanban, LoaderCircle, Sparkles, TrendingUp } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { href } from '@/lib/route';
import { choosePick, readPick, writePick } from '@/lib/story';
import { projectTerms } from '@/lib/terms';
import {
  SECTION_TITLE, anyStory, daysText, sinceText, tellCost, timelineRows, toldText, trendSections,
  type TimelineRow, type TrendSectionKey,
} from '@/lib/trend';
import type { Trend, TrendView as TrendData } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Empty, ProjectTile } from '@/components/bits';
import { Marked, Reading, TermCard, useTermExplain, type TermMarks } from '@/components/Terms';

const SECTION = 'text-[11px] font-semibold uppercase tracking-wider text-muted-fg';
const message = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

interface Telling {
  project: string;
  loading: boolean;
  error: string | null;
  result: TrendData | null;
}

/** Trend (#140): the last 7 days on a project, told from the stories kept each day. */
export function TrendView() {
  const qc = useQueryClient();
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects });
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 30_000 });
  const active = (projects.data ?? []).filter((p) => p.active);
  const [picked, setPicked] = useState<string | null>(() => readPick());
  const pid = choosePick(active, picked);
  const pick = (id: string) => {
    setPicked(id);
    writePick(id); // the same pick as Story's: the two tabs look at one project
  };
  const q = useQuery({ queryKey: ['trend', pid], queryFn: () => api.trend(pid!), enabled: !!pid });
  const data = q.data && q.data.project === pid ? q.data : null;
  const name = data?.name ?? active.find((p) => p.id === pid)?.name ?? pid ?? '';
  const noKey = !!health.data && !health.data.fake && !health.data.agent.present;

  // Terms (#139): the project's own list, marked in the trend; a mark opens the term's card.
  const termsQ = useQuery({ queryKey: ['terms', pid], queryFn: () => api.terms(pid!), enabled: !!pid });
  const termList = termsQ.data && termsQ.data.project === pid ? termsQ.data : null;
  const ex = useTermExplain(pid);
  const [card, setCard] = useState<{ project: string; term: string } | null>(null);
  const cardTerm = card && card.project === pid ? card.term : null;
  const marks: TermMarks = { terms: projectTerms(termList, pid), open: (term) => pid && setCard({ project: pid, term }) };

  const [telling, setTelling] = useState<Telling | null>(null);
  const mine = telling && telling.project === pid ? telling : null;
  const tell = () => {
    if (!pid || mine?.loading) return;
    const project = pid;
    setTelling({ project, loading: true, error: null, result: null });
    api.tellTrend(project).then(
      (result) => {
        setTelling({ project, loading: false, error: null, result });
        qc.setQueryData(['trend', project], { ...result, cached: undefined });
        if (!result.cached) {
          void qc.invalidateQueries({ queryKey: ['agent'] }); // the month's spend
          void qc.invalidateQueries({ queryKey: ['stories'] });
        }
      },
      (e) => setTelling({ project, loading: false, error: message(e), result: null }),
    );
  };

  return (
    <div className="mx-auto max-w-7xl space-y-5 px-4 py-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Trend</h1>
        <p className="text-sm text-muted-fg">The last 7 days on this project, told from the stories kept each day.</p>
      </div>

      {projects.isLoading ? (
        <div className="h-16 animate-pulse rounded-xl bg-muted" />
      ) : active.length === 0 ? (
        <Card>
          <Empty icon={<FolderKanban />} title="No active project">
            Activate or add one on the <a className="text-accent hover:underline" href={href({ view: 'projects' })}>Projects</a> page.
          </Empty>
        </Card>
      ) : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {active.map((p) => (
            <ProjectTile key={p.id} p={p} on={p.id === pid} onClick={() => pick(p.id)} />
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

      {!pid ? null : q.isLoading ? (
        <div className="grid gap-5 lg:grid-cols-[320px_minmax(0,1fr)]">
          <div className="h-96 animate-pulse rounded-xl bg-muted" />
          <div className="h-64 animate-pulse rounded-xl bg-muted" />
        </div>
      ) : q.isError || !data ? (
        <Card className="p-6 text-sm text-danger">
          Could not read the week: {q.error ? message(q.error) : 'no answer'}
        </Card>
      ) : (
        <div className="grid gap-5 lg:grid-cols-[320px_minmax(0,1fr)] lg:items-start">
          <Card className="p-5 lg:sticky lg:top-20">
            <h2 className={SECTION}>The days</h2>
            <Timeline rows={timelineRows(data.days)} marks={marks} />
          </Card>
          <TrendPanel
            data={data}
            name={name}
            marks={marks}
            telling={mine}
            noKey={noKey}
            onTell={tell}
          />
        </div>
      )}
    </div>
  );
}

function Timeline({ rows, marks }: { rows: TimelineRow[]; marks: TermMarks }) {
  return (
    <ol className="mt-4">
      {rows.map((r, i) => (
        <li key={r.day} className="relative flex gap-3 pb-5 last:pb-0">
          {i < rows.length - 1 && <span className="absolute left-[5px] top-4 h-[calc(100%-0.5rem)] w-px bg-border" aria-hidden />}
          <span
            className={cn(
              'relative mt-1.5 size-[11px] shrink-0 rounded-full',
              r.gap ? 'border border-muted-fg/40 bg-card' : 'bg-accent',
            )}
            aria-hidden
          />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <span className={cn('text-sm font-medium tabular-nums', r.gap && 'text-muted-fg')}>{r.label}</span>
              {r.today && <Badge variant="outline" className="px-1.5 py-0 text-[10px]">today</Badge>}
            </div>
            {r.gap ? (
              <div className="text-xs italic text-muted-fg/80">no story kept</div>
            ) : (
              <>
                <div className="text-xs text-muted-fg">
                  {r.counts}
                  {r.outputs && <span> · {r.outputs}</span>}
                </div>
                {r.line && (
                  <p className="mt-1 text-sm leading-snug">
                    <Marked text={r.line} marks={marks} />
                  </p>
                )}
              </>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

function TrendPanel({
  data, name, marks, telling, noKey, onTell,
}: {
  data: TrendData;
  name: string;
  marks: TermMarks;
  telling: Telling | null;
  noKey: boolean;
  onTell: () => void;
}) {
  const t = data.trend;
  const loading = !!telling?.loading;
  const any = anyStory(data.days);
  const cost = telling?.result ? tellCost(telling.result) : null;
  const press = (
    <Button size={t ? 'sm' : 'default'} variant={t && !data.stale ? 'outline' : 'default'} disabled={loading || !any || noKey} onClick={onTell}>
      {loading ? <LoaderCircle className="animate-spin" /> : <Sparkles />} {t && data.stale ? 'Tell the week again' : 'Tell the week'}
    </Button>
  );
  return (
    <Card className="min-w-0 p-6">
      {!t ? (
        <div className="space-y-4">
          <h2 className={SECTION}>The week</h2>
          <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-dashed px-5 py-4">
            <p className="max-w-md text-sm text-muted-fg">
              {any
                ? `One call (about a cent or two) tells ${name}’s week from these stories: the threads, what built on what, what finished and what is still open. It is kept until a story changes.`
                : `No story is kept for ${name} in these 7 days yet. Refresh on Story tells today’s sessions; then the week can be told.`}
            </p>
            {press}
          </div>
          {noKey && any && <p className="text-xs text-muted-fg">Telling the week needs your key: add it on <a className="text-accent hover:underline" href={href({ view: 'agent' })}>Agent</a>.</p>}
          {telling?.error && <p className="text-sm text-danger">{telling.error}</p>}
        </div>
      ) : (
        <TrendBody
          t={t}
          stale={data.stale}
          marks={marks}
          press={press}
          cost={cost}
          error={telling?.error ?? null}
        />
      )}
    </Card>
  );
}

function TrendBody({
  t, stale, marks, press, cost, error,
}: {
  t: Trend;
  stale: boolean;
  marks: TermMarks;
  press: React.ReactNode;
  cost: string | null;
  error: string | null;
}) {
  return (
    <div className="space-y-8">
      <section>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className={SECTION}>The week</h2>
            {stale && <Badge variant="accent">a story changed since</Badge>}
          </div>
          {press}
        </div>
        <div className="mt-3">
          <Reading text={t.overview} marks={marks} />
          <div className="mt-1.5 text-[11px] tabular-nums text-muted-fg">
            {toldText(t)}
            {cost && <span> · this press: {cost}</span>}
          </div>
        </div>
        {error && <p className="mt-2 text-sm text-danger">{error}</p>}
      </section>
      {trendSections(t).map((k) => (
        <section key={k}>
          <h3 className={SECTION}>{SECTION_TITLE[k]}</h3>
          <div className="mt-3">
            <Section k={k} t={t} marks={marks} />
          </div>
        </section>
      ))}
    </div>
  );
}

function Days({ days }: { days: string[] }) {
  if (days.length === 0) return null;
  return <div className="mt-0.5 text-xs tabular-nums text-muted-fg">{daysText(days)}</div>;
}

function Section({ k, t, marks }: { k: TrendSectionKey; t: Trend; marks: TermMarks }) {
  if (k === 'threads')
    return (
      <div className="space-y-4">
        {t.threads.map((x, i) => (
          <div key={i} className="rounded-lg bg-muted/40 px-5 py-4">
            <div className="text-[15px] font-medium leading-snug">
              <Marked text={x.title} marks={marks} />
            </div>
            <Days days={x.days} />
            <p className="mt-2 max-w-prose text-[15px] leading-7">
              <Marked text={x.text} marks={marks} />
            </p>
          </div>
        ))}
      </div>
    );
  if (k === 'built_on')
    return (
      <ul className="space-y-3">
        {t.built_on.map((x, i) => (
          <li key={i} className="border-l-2 border-accent/40 pl-4">
            <p className="max-w-prose text-[15px] leading-7">
              <Marked text={x.text} marks={marks} />
            </p>
            <Days days={x.days} />
          </li>
        ))}
      </ul>
    );
  if (k === 'finished')
    return (
      <ul className="space-y-2">
        {t.finished.map((x, i) => (
          <li key={i} className="flex gap-2.5">
            <CircleCheck className="mt-1 size-4 shrink-0 text-ok" />
            <span className="text-[15px] leading-7">
              <Marked text={x} marks={marks} />
            </span>
          </li>
        ))}
      </ul>
    );
  if (k === 'still_open')
    return (
      <ul className="space-y-2">
        {t.still_open.map((x, i) => (
          <li key={i} className="flex gap-2.5">
            <CircleDashed className="mt-1 size-4 shrink-0 text-accent" />
            <span className="text-[15px] leading-7">
              <Marked text={x.text} marks={marks} />
              {sinceText(x.since) && <span className="ml-2 whitespace-nowrap text-xs text-muted-fg">{sinceText(x.since)}</span>}
            </span>
          </li>
        ))}
      </ul>
    );
  return (
    <div className="flex gap-2.5">
      <TrendingUp className="mt-1.5 size-4 shrink-0 text-accent" />
      <p className="max-w-prose text-[15px] leading-7">
        <Marked text={t.heading} marks={marks} />
      </p>
    </div>
  );
}
