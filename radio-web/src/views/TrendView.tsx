import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { FolderKanban, LoaderCircle, Sparkles } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { href } from '@/lib/route';
import { choosePick, readPick, writePick } from '@/lib/story';
import { projectTerms } from '@/lib/terms';
import { anyStory, strip, tellCost, tilesShown, toldText, unreadableText, weekShown } from '@/lib/trend';
import type { TrendView as TrendData } from '@/lib/types';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Empty, ProjectTile } from '@/components/bits';
import { TermCard, useTermExplain, type TermMarks } from '@/components/Terms';
import { TrendLanes, WeekColumns, WeekStrip, WeekWords, type Opened } from '@/components/TrendWeek';

const message = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

interface Telling {
  project: string;
  loading: boolean;
  error: string | null;
  result: TrendData | null;
}

/**
 * Trend (#140), what happened: a project's week on one screen. A told week is read first, in its own words; under them the
 * strip counts the seven days from the kept stories ($0), and the told week is lanes under those days.
 */
export function TrendView() {
  const qc = useQueryClient();
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects });
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 30_000 });
  const active = (projects.data ?? []).filter((p) => p.active);
  const [picked, setPicked] = useState<string | null>(() => readPick());
  const pid = choosePick(active, picked);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const opened: Opened = { key: openKey, toggle: (key) => setOpenKey(openKey === key ? null : key) };
  const pick = (id: string) => {
    setPicked(id);
    writePick(id); // the same pick as Story's: the two tabs look at one project
    setOpenKey(null);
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
        setOpenKey(null); // a new trend's third thread is not the old one's
        qc.setQueryData(['trend', project], { ...result, cached: undefined });
        if (!result.cached) {
          void qc.invalidateQueries({ queryKey: ['agent'] }); // the month's spend
          void qc.invalidateQueries({ queryKey: ['stories'] });
        }
      },
      (e) => setTelling({ project, loading: false, error: message(e), result: null }),
    );
  };

  const t = data?.trend ?? null;
  const any = !!data && anyStory(data.days);
  const loading = !!mine?.loading;
  const press = (
    <Button variant={t && !data?.stale ? 'outline' : 'default'} disabled={loading || !any || noKey} onClick={tell}>
      {loading ? <LoaderCircle className="animate-spin" /> : <Sparkles />} {t && data?.stale ? 'Tell the week again' : 'Tell the week'}
    </Button>
  );
  // Wherever the press stands, it says why it is off for want of a key.
  const needsKey = noKey && any && (
    <p className="text-xs text-muted-fg">
      Telling the week needs your key: add it on <a className="text-accent hover:underline" href={href({ view: 'agent' })}>Agent</a>.
    </p>
  );
  const week = data ? strip(data.days) : [];
  const tiles = tilesShown(projects, active.length);
  const shown = weekShown(q, !!data);
  const broken = unreadableText(data?.unreadable);

  return (
    <div className="mx-auto max-w-7xl space-y-3 px-4 pb-4 pt-5">
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Trend</h1>
          <p className="flex flex-wrap items-center gap-x-2 text-sm text-muted-fg">
            <span>
              The last 7 days
              {t && ` · ${toldText(t)}`}
              {mine?.result && ` · this press: ${tellCost(mine.result)}`}
            </span>
            {t && data?.stale && <Badge variant="accent">a story changed since</Badge>}
          </p>
        </div>
        {t && (
          <div className="flex flex-wrap items-center gap-3">
            {needsKey}
            {press}
          </div>
        )}
      </div>

      {tiles === 'loading' ? (
        <div className="h-16 animate-pulse rounded-xl bg-muted" />
      ) : tiles === 'error' ? (
        <Card className="p-6 text-sm text-danger">Could not read the projects: {message(projects.error)}</Card>
      ) : tiles === 'none' ? (
        <Card>
          <Empty icon={<FolderKanban />} title="No active project">
            Activate or add one on the <a className="text-accent hover:underline" href={href({ view: 'projects' })}>Projects</a> page.
          </Empty>
        </Card>
      ) : (
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-[repeat(auto-fit,minmax(150px,1fr))]">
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
          entry={termList?.terms.find((x) => x.term === cardTerm) ?? null}
          ex={ex}
          onClose={() => setCard(null)}
        />
      )}

      {pid && broken.length > 0 && (
        <div className="space-y-1 rounded-lg bg-warn/15 px-4 py-2.5 text-sm">
          {broken.map((x) => (
            <p key={x}>{x}</p>
          ))}
        </div>
      )}

      {!pid ? null : shown === 'loading' ? (
        <div className="h-96 animate-pulse rounded-xl bg-muted" />
      ) : !data ? (
        <Card className="p-6 text-sm text-danger">
          Could not read the week: {q.error ? message(q.error) : 'no answer'}
        </Card>
      ) : (
        <Card className="relative overflow-hidden">
          <WeekColumns week={week} />
          {t && <WeekWords t={t} opened={opened} marks={marks} />}
          {t && mine?.error && <p className="relative border-b bg-card px-4 py-2 text-sm text-danger">{mine.error}</p>}
          <WeekStrip week={week} />
          {t ? (
            <TrendLanes key={`${pid} ${t.told_at}`} t={t} week={week} stale={data.stale} noKey={!!needsKey} opened={opened} marks={marks} />
          ) : (
            <div className="relative border-t bg-card px-4 py-4">
              <div className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-dashed px-5 py-4">
                <p className="max-w-xl text-sm text-muted-fg">
                  {any
                    ? `One call (about a cent or two) tells ${name}’s week from these stories: its threads, what finished and what is still open. It is kept until a story changes.`
                    : `No story is kept for ${name} in these 7 days yet. Refresh on Story tells today’s sessions; then the week can be told.`}
                </p>
                {press}
              </div>
              {needsKey && <div className="mt-3">{needsKey}</div>}
              {mine?.error && <p className="mt-3 text-sm text-danger">{mine.error}</p>}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
