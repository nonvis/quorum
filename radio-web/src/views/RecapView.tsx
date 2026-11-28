import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Ban, KeyRound, Radio, Sparkles, X } from 'lucide-react';
import { api } from '@/lib/api';
import { INVITABLE, useDraft } from '@/lib/draft';
import { kstDate } from '@/lib/format';
import { running, useGeneration } from '@/lib/generation';
import { usePlayer } from '@/lib/player';
import { go, href } from '@/lib/route';
import { speakerColor } from '@/lib/speakers';
import { runBusy } from '@/lib/story';
import { useStoryJob } from '@/lib/storyjob';
import type { Project } from '@/lib/types';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Label } from '@/components/ui/input';
import { Switch } from '@/components/ui/switch';
import { Elapsed, Empty, OnAir, ProjectTile, SpeakerDot } from '@/components/bits';
import { ScriptView } from '@/components/ScriptView';

/** Recap (#136): one project's today, told from its stories; Today only. */
export function RecapView() {
  const { draft, patch } = useDraft();
  const g = useGeneration();
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects });
  const active = (projects.data ?? []).filter((p) => p.active);
  const project = active.find((p) => p.id === draft.project) ?? null;

  useEffect(() => {
    if (!project && active.length) patch({ project: active[0].id });
  }, [project, active, patch]);

  return (
    <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <div className="min-w-0 space-y-5">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Recap</h1>
          <p className="text-sm text-muted-fg">Recap tells today from this project’s stories; it refreshes them first.</p>
        </div>

        <section className="space-y-2">
          <Label>Project</Label>
          {projects.isLoading ? (
            <div className="h-16 animate-pulse rounded-xl bg-muted" />
          ) : active.length === 0 ? (
            <Card>
              <Empty icon={<Radio />} title="No active project">
                Activate or add one on the Projects page.
              </Empty>
            </Card>
          ) : (
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              {active.map((p) => (
                <ProjectTile key={p.id} p={p} on={p.id === draft.project} onClick={() => patch({ project: p.id })} />
              ))}
            </div>
          )}
        </section>

        <RecapForm project={project} busy={running(g.phase)} />
      </div>
      <div className="min-w-0">
        <LiveSession />
      </div>
    </div>
  );
}

function RecapForm({ project, busy }: { project: Project | null; busy: boolean }) {
  const { draft, patch } = useDraft();
  const g = useGeneration();
  const sj = useStoryJob();
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, staleTime: 30_000 });
  const noKey = health.data?.agent?.present === false;
  const checking = runBusy(sj.phase);
  const invite = (draft.invite ?? []).filter((x) => INVITABLE.includes(x));
  const start = () =>
    project && g.start(invite.length ? { project: project.id, with: invite } : { project: project.id }, `${project.name} · Today`);
  return (
    <>
      <section className="space-y-1">
        <Label>Window</Label>
        <p className="text-sm">
          Today <span className="text-muted-fg">· {kstDate()} (KST)</span>
        </p>
        <p className="text-xs text-muted-fg">Recaps you don’t keep are deleted 7 days after they’re made.</p>
      </section>
      <section className="space-y-2 rounded-xl border bg-card p-4">
        <div className="text-sm font-medium">On air</div>
        <p className="text-xs text-muted-fg">
          The Chronicler opens (where things stand), then the Builder, the Architect and the Verifier, each from the stories. Bring in:
        </p>
        <div className="space-y-2 pt-1">
          <label className="flex items-center justify-between gap-4">
            <span>
              <span className="flex items-center gap-2 text-sm">
                <SpeakerDot id="operator" /> Operator
              </span>
              <span className="block text-xs text-muted-fg">What is still open and waiting on you.</span>
            </span>
            <Switch
              checked={invite.includes('operator')}
              onCheckedChange={(v) => patch({ invite: v ? [...invite, 'operator'] : invite.filter((i) => i !== 'operator') })}
            />
          </label>
        </div>
      </section>
      {noKey && (
        <p className="flex items-center gap-2 rounded-lg border border-accent/40 bg-accent-soft/40 px-3 py-2 text-sm">
          <KeyRound className="size-4 shrink-0 text-accent" />
          <span>
            A recap is told on your Anthropic key. <a className="font-medium text-accent hover:underline" href={href({ view: 'agent' })}>Add it on Agent</a>.
          </span>
        </p>
      )}
      <Button size="lg" className="w-full" disabled={!project || busy || checking || noKey} onClick={start}>
        <Sparkles /> {busy ? 'A recap is running' : checking ? 'A story check is running' : 'Make today’s recap'}
      </Button>
    </>
  );
}

function LiveSession() {
  const g = useGeneration();
  const p = usePlayer();
  const [showLog, setShowLog] = useState(false);
  const live = running(g.phase);

  if (g.phase === 'idle')
    return (
      <Card className="lg:sticky lg:top-20">
        <Empty icon={<Radio />} title="Nothing on air">
          The lines show here as the desks speak. A recap brings the day’s stories up to date (only what is new is read), then
          goes on air and is voiced: a few minutes.
        </Empty>
      </Card>
    );

  const openEpisode = async (autoplay: boolean) => {
    if (!g.episode) return;
    go({ view: 'listen', id: g.episode });
    if (autoplay) {
      const { meta, script } = await api.episode(g.episode);
      if (meta.has_audio) p.load(meta, script, { autoplay: true });
    }
  };

  const spoke = new Set(g.lines.filter((l) => l.kind === 'answer').map((l) => l.speaker));
  const lastLog = g.logs[g.logs.length - 1];
  return (
    <Card className="flex max-h-[calc(100vh-7rem)] flex-col lg:sticky lg:top-20">
      <div className="flex items-center gap-3 border-b p-4">
        <OnAir live={live} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{g.title ?? 'Recap'}</div>
          <div className="text-xs text-muted-fg">
            {g.phase === 'starting' && 'Starting…'}
            {g.phase === 'generating' && (
              <>
                {g.lines.length ? `On air · ${g.lines.length} lines` : 'Refreshing the stories, then on air'} · <Elapsed since={g.startedAt} />
              </>
            )}
            {g.phase === 'voicing' && (
              <>
                Voicing the script · <Elapsed since={g.startedAt} />
              </>
            )}
            {g.phase === 'done' && (g.status === 'ready' ? 'Ready to play' : 'Script ready (no audio)')}
            {g.phase === 'failed' && <span className="text-danger">Stopped: {g.error ?? 'failed'}</span>}
            {g.phase === 'cancelled' && 'Cancelled; nothing kept'}
          </div>
        </div>
        {live ? (
          <Button size="sm" variant="outline" onClick={g.cancel}>
            <Ban /> Cancel
          </Button>
        ) : (
          <Button size="icon-sm" variant="ghost" onClick={g.dismiss} aria-label="Dismiss">
            <X />
          </Button>
        )}
      </div>
      {spoke.size > 0 && (
        <div className="flex flex-wrap gap-3 border-b px-4 py-2 text-xs">
          {[...spoke].map((sid) => (
            <span key={sid} className="inline-flex items-center gap-1.5" style={{ color: speakerColor(sid) }}>
              <SpeakerDot id={sid} /> {g.lines.find((l) => l.speaker === sid)?.name ?? sid}
            </span>
          ))}
        </div>
      )}
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {g.lines.length ? (
          <ScriptView lines={g.lines} active={live ? g.lines[g.lines.length - 1]?.i : null} compact />
        ) : live ? (
          <div className="space-y-1 p-6 text-center text-sm text-muted-fg">
            <div>Waiting for the host to open…</div>
            {lastLog && <div className="truncate font-mono text-[11px] text-muted-fg/80">{lastLog}</div>}
          </div>
        ) : null}
        {showLog && (
          <div className="mt-3 space-y-0.5 rounded-lg bg-muted p-3 font-mono text-[11px] text-muted-fg">
            {g.logs.map((l, k) => (
              <div key={k}>{l}</div>
            ))}
          </div>
        )}
      </div>
      <div className="flex items-center gap-2 border-t p-3">
        <Button size="sm" variant="ghost" onClick={() => setShowLog(!showLog)}>
          {showLog ? 'Hide' : 'Show'} log
        </Button>
        {g.phase === 'done' && g.episode && (
          <div className="ml-auto flex gap-2">
            <Button size="sm" variant="outline" onClick={() => openEpisode(false)}>
              Open
            </Button>
            {g.status === 'ready' && (
              <Button size="sm" onClick={() => openEpisode(true)}>
                Listen now
              </Button>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}
