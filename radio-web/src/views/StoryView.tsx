import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  BookOpen, File, FileText, FolderKanban, GitCommitHorizontal, KeyRound, RefreshCw, Server, Upload, X,
} from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { span, when } from '@/lib/format';
import { running, useGeneration } from '@/lib/generation';
import { href } from '@/lib/route';
import {
  OUTPUT_LABEL, checkText, choosePick, groupOutputs, notePath, orderSessions, readPick, runBusy, spendText, usd, writePick,
  type StoryRun,
} from '@/lib/story';
import { useStoryJob } from '@/lib/storyjob';
import { projectTerms } from '@/lib/terms';
import type { OutputKind, SessionChecked, Story, StoryOutput, StorySession } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Tip } from '@/components/ui/tooltip';
import { Elapsed, Empty, LiveDot, OnAir, ProjectTile } from '@/components/bits';
import { Marked, TermCard, TermsPanel, useTermExplain, type TermMarks } from '@/components/Terms';

const OUTPUT_ICON: Record<OutputKind, typeof FileText> = {
  note: FileText,
  commit: GitCommitHorizontal,
  push: Upload,
  server: Server,
  file: File,
};

/** Story (#133): an active project's today, told from its Claude Code sessions. */
export function StoryView() {
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects });
  const active = (projects.data ?? []).filter((p) => p.active);
  const [picked, setPicked] = useState<string | null>(() => readPick());
  const pid = choosePick(active, picked);
  const pick = (id: string) => {
    setPicked(id);
    writePick(id);
  };
  const q = useQuery({
    queryKey: ['stories', pid],
    queryFn: () => api.stories(pid!),
    enabled: !!pid,
    refetchInterval: 60_000, // $0: keeps the live dots and the news marks current
  });
  const sj = useStoryJob();
  const g = useGeneration();
  const recapOn = running(g.phase);
  const checking = runBusy(sj.phase);
  const data = q.data;
  const noKey = data?.agent.present === false;
  const sessions = orderSessions(data?.sessions ?? []);
  const mine = sj.project === pid;
  const results: Record<string, SessionChecked> = mine ? sj.results : {};
  const blocked = checking || recapOn || noKey;
  const name = data?.name ?? active.find((p) => p.id === pid)?.name ?? pid ?? '';
  // Terms (#139): the project's own list, marked in its stories; a mark opens the term's card.
  const termsQ = useQuery({ queryKey: ['terms', pid], queryFn: () => api.terms(pid!), enabled: !!pid });
  const termList = termsQ.data && termsQ.data.project === pid ? termsQ.data : null;
  const ex = useTermExplain(pid);
  const [card, setCard] = useState<{ project: string; term: string } | null>(null);
  const cardTerm = card && card.project === pid ? card.term : null;
  const marks: TermMarks = { terms: projectTerms(termList, pid), open: (term) => pid && setCard({ project: pid, term }) };

  return (
    <div className="mx-auto max-w-7xl space-y-5 px-4 py-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Story</h1>
          <p className="text-sm text-muted-fg">Today’s work on this project, told from its Claude Code sessions.</p>
        </div>
        <div className="flex items-center gap-3">
          {data && <span className="text-xs text-muted-fg">This month: {spendText(data.spend)}</span>}
          <Button
            disabled={!pid || blocked || sessions.length === 0}
            onClick={() => pid && sj.refresh(pid)}
            title="Check every session of this project: only what is new since the last check is read."
          >
            <RefreshCw className={cn(checking && mine && !sj.session && 'animate-spin')} /> Refresh
          </Button>
        </div>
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

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
        <div className="min-w-0 space-y-5">
      {sj.phase !== 'idle' && mine && <RunPanel run={sj} sessions={sessions} onDismiss={sj.dismiss} />}
      {sj.phase !== 'idle' && !mine && checking && (
        <p className="text-xs text-muted-fg">
          A story check on {active.find((p) => p.id === sj.project)?.name ?? sj.project} is running; Refresh waits for it.
        </p>
      )}
      {recapOn && <p className="text-xs text-muted-fg">A recap is running; Refresh waits for it.</p>}

      {noKey && (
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

      {!pid ? null : q.isLoading ? (
        <div className="space-y-3">
          {[0, 1].map((i) => (
            <div key={i} className="h-48 animate-pulse rounded-xl bg-muted" />
          ))}
        </div>
      ) : q.isError ? (
        <Card className="p-6 text-sm text-danger">
          Could not read the stories: {q.error instanceof ApiError ? q.error.message : String(q.error)}
        </Card>
      ) : sessions.length === 0 ? (
        <Card>
          <Empty icon={<BookOpen />} title="Nothing today yet">
            No Claude Code sessions touched {name} today.
          </Empty>
        </Card>
      ) : (
        <div className="space-y-4">
          {sessions.map((s) => (
            <SessionCard
              key={s.id}
              s={s}
              result={results[s.id] ?? null}
              disabled={blocked}
              spinning={checking && mine && (sj.session === s.id || !sj.session)}
              noKey={noKey}
              marks={marks}
              onRefresh={() => pid && sj.refresh(pid, s.id)}
            />
          ))}
        </div>
      )}
        </div>
        {pid && (
          <aside className="order-first lg:order-last lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:overflow-y-auto">
            <TermsPanel
              project={pid}
              name={name}
              list={termList}
              loading={termsQ.isLoading}
              ex={ex}
              onOpen={(term) => setCard({ project: pid, term })}
            />
          </aside>
        )}
      </div>
    </div>
  );
}

function RunPanel({ run, sessions, onDismiss }: { run: StoryRun; sessions: StorySession[]; onDismiss: () => void }) {
  const live = runBusy(run.phase);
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
            {run.phase === 'done' && `Done · ${checked} checked · ${usd(run.cost)}`}
            {run.phase === 'failed' && <span className="text-danger">Stopped{run.error ? '' : ': failed'}</span>}
          </div>
        </div>
        {!live && (
          <Button size="icon-sm" variant="ghost" onClick={onDismiss} aria-label="Dismiss">
            <X />
          </Button>
        )}
      </div>
      {run.error && <p className="mt-2 whitespace-pre-wrap text-sm text-danger">{run.error}</p>}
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

function SessionCard({
  s, result, disabled, spinning, noKey, marks, onRefresh,
}: {
  s: StorySession;
  result: SessionChecked | null;
  disabled: boolean;
  spinning: boolean;
  noKey: boolean;
  marks: TermMarks;
  onRefresh: () => void;
}) {
  const cost = checkText(s, result);
  return (
    <Card className="p-5">
      <div className="flex items-start gap-3">
        <LiveDot live={s.live} className="mt-1.5 shrink-0" />
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-fg">
            <span className="font-medium tabular-nums text-fg">{span(s.started, s.last)}</span>
            {s.live && <span className="font-medium text-ok">live</span>}
            <Tip content={s.cwd || undefined}>
              <span className="font-mono text-[11px]">{s.short}</span>
            </Tip>
            {s.pending && (
              <Tip content="Written to since the last check: Refresh tells it.">
                <Badge variant="accent">news</Badge>
              </Tip>
            )}
          </div>
          {s.first_prompt && <p className="mt-1 line-clamp-2 text-sm text-muted-fg">“{s.first_prompt}”</p>}
        </div>
        <Button size="sm" variant="outline" disabled={disabled} onClick={onRefresh} className="shrink-0">
          <RefreshCw className={cn(spinning && 'animate-spin')} /> Refresh
        </Button>
      </div>

      {s.story ? (
        <StoryBody story={s.story} live={s.live} marks={marks} />
      ) : (
        <p className="mt-4 rounded-lg bg-muted/50 px-3 py-2 text-sm text-muted-fg">
          {noKey ? 'Not told yet — add your key on Agent to tell it.' : 'Not told yet — Refresh tells it.'}
        </p>
      )}

      {(s.checked_at || cost) && (
        <div className="mt-4 flex flex-wrap gap-x-2 border-t pt-3 text-xs text-muted-fg">
          {s.checked_at && <span>Last check {when(s.checked_at)}</span>}
          {s.checked_at && cost && <span>·</span>}
          {cost && <span className="tabular-nums">{cost}</span>}
        </div>
      )}
    </Card>
  );
}

function Heading({ children }: { children: React.ReactNode }) {
  return <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-muted-fg">{children}</h3>;
}

function NewMark() {
  return <Badge variant="accent" className="shrink-0 px-1.5 py-0 text-[10px]">new</Badge>;
}

function StoryBody({ story, live, marks }: { story: Story; live: boolean; marks: TermMarks }) {
  const groups = groupOutputs(story.outputs);
  return (
    <div className="mt-4 space-y-5">
      <section>
        <Heading>Big picture</Heading>
        <p className="text-sm leading-relaxed">
          <Marked text={story.big_picture} marks={marks} />
        </p>
        {live && story.now && (
          <div className="mt-2 rounded-lg bg-ok/10 px-3 py-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-ok">Right now</div>
            <p className="text-sm leading-relaxed">
              <Marked text={story.now} marks={marks} />
            </p>
          </div>
        )}
      </section>

      <div className="grid gap-5 md:grid-cols-2">
        <section className="min-w-0">
          <Heading>Decisions</Heading>
          {story.decisions.length === 0 ? (
            <p className="text-sm text-muted-fg">None yet.</p>
          ) : (
            <ul className="space-y-1.5">
              {story.decisions.map((d, k) => (
                <li key={k} className={cn('rounded-lg px-3 py-2', d.new ? 'bg-accent-soft/50' : 'bg-muted/40')}>
                  <div className="flex items-start gap-2">
                    <Badge variant={d.by === 'you' ? 'accent' : 'outline'} className="mt-0.5 shrink-0">
                      {d.by === 'you' ? 'you' : 'Claude'}
                    </Badge>
                    <span className="min-w-0 flex-1 text-sm leading-snug">
                      <Marked text={d.text} marks={marks} />
                    </span>
                    {d.new && <NewMark />}
                  </div>
                  {d.by === 'you' && d.quote && (
                    <blockquote className="mt-1.5 border-l-2 border-accent/40 pl-2 text-xs italic leading-relaxed text-muted-fg">
                      “<Marked text={d.quote} marks={marks} />”
                    </blockquote>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="min-w-0">
          <Heading>What came out</Heading>
          {groups.length === 0 ? (
            <p className="text-sm text-muted-fg">Nothing yet.</p>
          ) : (
            <div className="space-y-3">
              {groups.map(([kind, list]) => {
                const I = OUTPUT_ICON[kind];
                return (
                  <div key={kind}>
                    <div className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-muted-fg">
                      <I className="size-3.5" /> {OUTPUT_LABEL[kind]}
                    </div>
                    <ul className="space-y-1">
                      {list.map((o, k) => (
                        <OutputItem key={k} o={o} kind={kind} marks={marks} />
                      ))}
                    </ul>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {story.open.length > 0 && (
        <section>
          <Heading>Still open</Heading>
          <ul className="space-y-1 text-sm">
            {story.open.map((t, k) => (
              <li key={k} className="flex gap-2">
                <span className="mt-2 size-1.5 shrink-0 rounded-full bg-accent" />
                <span>
                  <Marked text={t} marks={marks} />
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function OutputItem({ o, kind, marks }: { o: StoryOutput; kind: OutputKind; marks: TermMarks }) {
  const box = cn('rounded-lg px-3 py-1.5', o.new ? 'bg-accent-soft/50' : 'bg-muted/40');
  if (kind === 'note' || kind === 'file')
    return (
      <li className={box}>
        <div className="flex items-start gap-2">
          <Tip content={o.ref || undefined}>
            <code className="min-w-0 flex-1 truncate font-mono text-xs">{notePath(o.ref || o.text)}</code>
          </Tip>
          {o.new && <NewMark />}
        </div>
        {o.ref && o.text && (
          <p className="mt-0.5 text-sm leading-snug text-muted-fg">
            <Marked text={o.text} marks={marks} />
          </p>
        )}
      </li>
    );
  return (
    <li className={cn(box, 'flex items-start gap-2')}>
      <span className="min-w-0 flex-1 text-sm leading-snug">
        <Marked text={o.text} marks={marks} />
      </span>
      {o.ref && <code className="shrink-0 font-mono text-[11px] text-muted-fg">{kind === 'commit' ? o.ref.slice(0, 8) : o.ref}</code>}
      {o.new && <NewMark />}
    </li>
  );
}
