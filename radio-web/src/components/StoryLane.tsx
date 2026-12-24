import type { Lane } from '@/lib/story';

/** The lane is drawn 2 px in from its left edge and leaves room for the live ring past the last hour. */
export const LANE_PAD = 14;

/** One session on the day's time axis (#149): the bar is when it ran, the marks above who decided, below what came out. */
export function LaneSvg({ l, ticks, width }: { l: Lane; ticks: { x: number }[]; width: number }) {
  return (
    <svg width={width + LANE_PAD} height={40} viewBox={`-2 0 ${width + LANE_PAD} 40`} className="block" aria-hidden>
      {ticks.map((t) => (
        <line key={t.x} x1={t.x} x2={t.x} y1={0} y2={40} className="stroke-border" strokeDasharray="2 3" />
      ))}
      <rect x={l.start} y={18} width={l.end - l.start} height={5} rx={2.5} className={l.live ? 'fill-ok' : 'fill-muted-fg/45'} />
      {l.live && (
        <>
          <circle cx={l.end} cy={20.5} r={8} className="fill-none stroke-ok/40" />
          <circle cx={l.end} cy={20.5} r={4.5} className="fill-ok" />
        </>
      )}
      {l.outputs.map((m, k) =>
        m.kind === 'commit' ? (
          <rect key={k} x={m.x - 0.75} y={27} width={1.5} height={9} className="fill-fg/55" />
        ) : m.kind === 'note' ? (
          <rect key={k} x={m.x - 3} y={28} width={6} height={6} rx={1} className="fill-note" />
        ) : m.kind === 'push' ? (
          <path key={k} d={`M${m.x - 4} 36 L${m.x} 28 L${m.x + 4} 36 Z`} className="fill-ok" />
        ) : (
          <circle key={k} cx={m.x} cy={32} r={3} className="fill-muted-fg" />
        ),
      )}
      {l.decisions.map((m, k) =>
        m.kind === 'you' ? (
          <path key={k} d={`M${m.x} 3 L${m.x + 4} 8.5 L${m.x} 14 L${m.x - 4} 8.5 Z`} className="fill-accent" />
        ) : (
          <circle key={k} cx={m.x} cy={8.5} r={3.1} className="fill-none stroke-muted-fg" strokeWidth={1.4} />
        ),
      )}
    </svg>
  );
}

/** The hours over the lanes, in KST (the store's clock). */
export function LaneAxis({ ticks, width }: { ticks: { x: number; label: string }[]; width: number }) {
  return (
    <div className="relative h-3.5 normal-case tracking-normal" style={{ width: width + LANE_PAD }}>
      {ticks.map((t) => (
        <span key={t.x} className="absolute -translate-x-1/2 tabular-nums" style={{ left: t.x + 2 }}>
          {t.label}
        </span>
      ))}
    </div>
  );
}
