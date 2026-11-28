import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';

/** The Recap form, kept while you browse (and across reloads, per browser). A recap is always of today (#136). */
export interface Draft {
  project: string | null;
  invite: string[]; // QR-40: the Operator joins a recap only when invited
}

/** Who can be invited to a recap. */
export const INVITABLE = ['operator'];

const DEFAULT: Draft = { project: null, invite: [] };
const KEY = 'quorum-radio-draft';

/** The stored draft, keeping only what the form still has (an older draft held more). */
export function fromStored(raw: unknown): Partial<Draft> {
  if (!raw || typeof raw !== 'object') return {};
  const r = raw as Record<string, unknown>;
  const out: Partial<Draft> = {};
  if (typeof r.project === 'string') out.project = r.project;
  if (Array.isArray(r.invite)) out.invite = r.invite.filter((x): x is string => typeof x === 'string' && INVITABLE.includes(x));
  return out;
}

function stored(): Partial<Draft> {
  try {
    return fromStored(JSON.parse(localStorage.getItem(KEY) ?? '{}'));
  } catch {
    return {};
  }
}

const Ctx = createContext<{ draft: Draft; patch: (d: Partial<Draft>) => void } | null>(null);

export function DraftProvider({ children }: { children: ReactNode }) {
  const [draft, setDraft] = useState<Draft>(() => ({ ...DEFAULT, ...stored() }));
  useEffect(() => {
    try {
      localStorage.setItem(KEY, JSON.stringify(draft));
    } catch {
      /* private window: the draft just isn't remembered */
    }
  }, [draft]);
  return <Ctx.Provider value={{ draft, patch: (d) => setDraft((p) => ({ ...p, ...d })) }}>{children}</Ctx.Provider>;
}

export function useDraft() {
  const c = useContext(Ctx);
  if (!c) throw new Error('useDraft outside DraftProvider');
  return c;
}
