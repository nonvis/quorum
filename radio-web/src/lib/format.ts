const KST = 'Asia/Seoul';

/** "Today 14:05", "Yesterday 22:10", "Thu 16 Oct, 09:12" — in KST, the store's clock (QR-7). */
export function when(iso: string, now: Date = new Date()): string {
  const d = new Date(iso);
  const day = (x: Date) => x.toLocaleDateString('en-CA', { timeZone: KST });
  const time = d.toLocaleTimeString('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit' });
  if (day(d) === day(now)) return `Today ${time}`;
  if (day(d) === day(new Date(now.getTime() - 86_400_000))) return `Yesterday ${time}`;
  const date = d.toLocaleDateString('en-GB', { timeZone: KST, weekday: 'short', day: 'numeric', month: 'short' });
  return `${date}, ${time}`;
}

/** "14:05", in KST. */
export function hm(iso: string): string {
  return new Date(iso).toLocaleTimeString('en-GB', { timeZone: KST, hour: '2-digit', minute: '2-digit' });
}

/** When a session ran: "09:12–11:40", or "09:12" when it started and stopped in the same minute. */
export function span(from: string, to: string): string {
  const a = hm(from);
  const b = hm(to);
  return a === b ? a : `${a}–${b}`;
}
