import { useEffect, useState } from 'react';
import { cn } from '@/lib/utils';
import { cellOpacity, money, spendText, usd } from '@/lib/story';
import { when } from '@/lib/format';
import type { Stopped } from '@/lib/api';
import type { Project, Spend, StoryOverview } from '@/lib/types';

export function OnAir({ live = false, className }: { live?: boolean; className?: string }) {
  return (
    <span className={cn('relative inline-flex size-2.5', className)}>
      {live && <span className="absolute inline-flex size-full animate-ping rounded-full bg-accent opacity-60" />}
      <span className={cn('relative inline-flex size-2.5 rounded-full', live ? 'bg-accent' : 'bg-muted-fg/40')} />
    </span>
  );
}

export type TileSignal = Pick<StoryOverview['projects'][number], 'cells' | 'today'>;

/**
 * An active project to pick (Story, Trend). With a `signal` (Story, #149) the tile says what moved: a cell
 * for each kept day, darker for more stories, today outlined, today's sessions and a dot when one is live.
 */
export function ProjectTile({ p, on, onClick, signal }: { p: Project; on: boolean; onClick: () => void; signal?: TileSignal | null }) {
  if (signal) {
    const max = Math.max(...signal.cells, 1);
    const n = signal.today.sessions;
    return (
      <button
        type="button"
        onClick={onClick}
        aria-pressed={on}
        className={cn(
          'flex min-w-0 flex-col items-stretch rounded-xl border bg-card px-3 py-2.5 text-left shadow-sm transition-colors hover:border-muted-fg/40',
          on && 'border-accent ring-1 ring-accent',
        )}
      >
        <span className="flex items-center gap-1.5">
          <span className="truncate text-sm font-medium">{p.name}</span>
          {signal.today.live > 0 && <LiveDot live className="shrink-0" />}
          <span className="ml-auto shrink-0 text-[11px] tabular-nums text-muted-fg">{n ? `${n} today` : '—'}</span>
        </span>
        <span className="mt-2 flex gap-[3px]" aria-hidden>
          {signal.cells.map((c, i) => (
            <span
              key={i}
              className={cn('relative h-3 flex-1 overflow-hidden rounded-[3px] bg-muted', i === signal.cells.length - 1 && 'outline outline-1 outline-offset-1 outline-fg/70')}
            >
              {c > 0 && <span className="absolute inset-0 bg-accent" style={{ opacity: cellOpacity(c, max) }} />}
            </span>
          ))}
        </span>
      </button>
    );
  }
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={on}
      className={cn(
        'flex min-w-0 flex-col items-start rounded-xl border bg-card px-3 py-2.5 text-left shadow-sm transition-colors hover:border-muted-fg/40',
        on && 'border-accent ring-1 ring-accent',
      )}
    >
      <span className="text-sm font-medium">{p.name}</span>
      <span className="mt-0.5 w-full truncate text-[11px] text-muted-fg">
        {p.repos.length ? p.repos.join(', ') : 'vault notes only'}
      </span>
    </button>
  );
}

/** A live dot: written to in the last 10 minutes. */
export function LiveDot({ live, className }: { live: boolean; className?: string }) {
  return (
    <span className={cn('relative inline-flex size-2', className)} aria-label={live ? 'live' : undefined}>
      {live && <span className="absolute inline-flex size-full animate-ping rounded-full bg-ok opacity-60" />}
      <span className={cn('relative inline-flex size-2 rounded-full', live ? 'bg-ok' : 'bg-muted-fg/30')} />
    </span>
  );
}

export function Empty({ icon, title, children }: { icon: React.ReactNode; title: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-16 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-muted text-muted-fg [&_svg]:size-6">{icon}</div>
      <div className="font-medium">{title}</div>
      {children && <div className="max-w-sm text-sm text-muted-fg">{children}</div>}
    </div>
  );
}

/** The day a month's cap starts over: "1 November". */
export const capDay = (until: string | null | undefined) =>
  until ? new Date(`${until}T00:00:00Z`).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'long' }) : 'the 1st';

/** This month against the cap, never a ledger that cannot be read as nothing spent: "at least $39.50 of $40". */
export const spentText = (s: Spend) =>
  !s.broken ? spendText(s) : s.usd ? `at least ${spendText(s)}` : `not known, of ${money(s.cap_usd)}`;

/**
 * One line over every tab for what stops the whole app, and the one thing to do: the studio's own server gone, the key
 * refused, the month's cap reached, the spend ledger unreadable. Nothing when nothing does.
 */
export function StopLine({ down, stopped }: { down: boolean; stopped: Stopped | null | undefined }) {
  if (!down && !stopped) return null;
  return (
    <div role="alert" className="border-b border-danger/30 bg-danger/10 px-4 py-2 text-center text-sm">
      {down ? (
        <>
          <span className="font-medium text-danger">Radio Studio’s server is not answering.</span> Start it again in a terminal:{' '}
          <code className="font-mono text-xs">quorum web start</code>. This page comes back by itself.
        </>
      ) : stopped!.why === 'ledger' ? (
        <>
          <span className="font-medium text-danger">
            This month’s spend cannot be read{stopped!.usd ? ` (at least ${usd(stopped!.usd)})` : ''}, so the cap cannot be held.
          </span>{' '}
          Nothing new is sent until a Claude Code session repairs <code className="break-all font-mono text-xs">{stopped!.path}</code>; what is already told can
          be read.
        </>
      ) : stopped!.why === 'key' ? (
        <>
          <span className="font-medium text-danger">Anthropic refused the key on file ({when(stopped!.at)}).</span> Nothing new can be told until you{' '}
          <a className="font-medium text-accent underline underline-offset-2" href="#/agent">
            paste a new one on Agent
          </a>
          .
        </>
      ) : (
        <>
          <span className="font-medium text-danger">This month’s cap is reached.</span> Nothing new can be told until {capDay(stopped!.until)} (KST); what is
          already told can be read.
        </>
      )}
    </div>
  );
}

/** m:ss since a moment, ticking each second. */
export function Elapsed({ since }: { since: number | null }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  if (!since) return null;
  const s = Math.max(0, Math.round((now - since) / 1000));
  return <span className="font-mono tabular-nums">{Math.floor(s / 60)}:{String(s % 60).padStart(2, '0')}</span>;
}
