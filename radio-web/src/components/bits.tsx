import { useEffect, useState } from 'react';
import { Radio } from 'lucide-react';
import { cn } from '@/lib/utils';
import { speakerColor } from '@/lib/speakers';
import type { Project } from '@/lib/types';

export function OnAir({ live = false, className }: { live?: boolean; className?: string }) {
  return (
    <span className={cn('relative inline-flex size-2.5', className)}>
      {live && <span className="absolute inline-flex size-full animate-ping rounded-full bg-accent opacity-60" />}
      <span className={cn('relative inline-flex size-2.5 rounded-full', live ? 'bg-accent' : 'bg-muted-fg/40')} />
    </span>
  );
}

export function SpeakerDot({ id, className }: { id: string; className?: string }) {
  return <span className={cn('inline-block size-2 shrink-0 rounded-full', className)} style={{ background: speakerColor(id) }} />;
}

export function EpisodeIcon({ className }: { className?: string }) {
  return <Radio className={cn('size-4', className)} aria-label="recap" />;
}

/** An active project to pick (Story, Recap). */
export function ProjectTile({ p, on, onClick }: { p: Project; on: boolean; onClick: () => void }) {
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
