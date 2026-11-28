import { Fragment, useState, type FormEvent } from 'react';
import * as DialogPrimitive from '@radix-ui/react-dialog';
import { useQueryClient } from '@tanstack/react-query';
import { BookText, Check, LoaderCircle, Plus, Search, Trash, X } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import {
  KIND_LABEL, explainCost, inlineParts, markTerms, nameText, paragraphs, passageRows, whereText,
} from '@/lib/terms';
import type { Term, TermExplained, TermList, TermLookup, TermMention } from '@/lib/types';
import { cn } from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Dialog, DialogContent } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';

const message = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

// ── marks in the story text ───────────────────────────────────────────────────────────────────────────

/** What a story needs to mark its project's listed terms. */
export interface TermMarks {
  terms: string[];
  open: (term: string) => void;
}

/** Story text with the project's listed terms marked (a subtle underline); a click opens the term's card. */
export function Marked({ text, marks }: { text: string | null | undefined; marks?: TermMarks | null }) {
  if (!text) return null;
  if (!marks || marks.terms.length === 0) return <>{text}</>;
  return (
    <>
      {markTerms(text, marks.terms).map((p, k) =>
        p.term ? (
          <button
            key={k}
            type="button"
            onClick={() => marks.open(p.term!)}
            title={`${p.term}: what it is`}
            className="cursor-help rounded-sm underline decoration-accent/50 decoration-dotted decoration-[1.5px] underline-offset-[3px] hover:decoration-accent hover:decoration-solid focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {p.text}
          </button>
        ) : (
          <Fragment key={k}>{p.text}</Fragment>
        ),
      )}
    </>
  );
}

// ── Simple / More detail: one press runs the one call, unless its explanation is kept ──────────────────

type Which = 'simple' | 'detailed';

interface Explaining {
  loading?: boolean;
  error?: string | null;
  result?: TermExplained | null;
  show?: Which | null;
}

export interface TermExplain {
  get: (term: string) => Explaining;
  press: (term: string, which: Which) => void;
  forget: (term: string) => void;
}

/** Per project: what each term's last press returned and which part is shown. */
export function useTermExplain(project: string | null): TermExplain {
  const qc = useQueryClient();
  const [state, setState] = useState<Record<string, Explaining>>({});
  const key = (term: string) => `${project ?? ''}\u0000${term}`;
  const put = (term: string, s: Explaining) => setState((m) => ({ ...m, [key(term)]: { ...m[key(term)], ...s } }));
  return {
    get: (term) => state[key(term)] ?? {},
    forget: (term) => setState((m) => {
      const next = { ...m };
      delete next[key(term)];
      return next;
    }),
    press: (term, which) => {
      if (!project) return;
      const cur = state[key(term)] ?? {};
      if (cur.loading) return;
      if (cur.show === which) return put(term, { show: null });
      if (cur.result) return put(term, { show: which });
      put(term, { loading: true, error: null, show: which });
      const pid = project;
      api.explainTerm(pid, term).then(
        (result) => {
          put(term, { loading: false, result });
          void qc.invalidateQueries({ queryKey: ['terms', pid] });
          if (!result.cached) {
            void qc.invalidateQueries({ queryKey: ['stories'] });   // the month's spend on the Story page
            void qc.invalidateQueries({ queryKey: ['agent'] });
          }
        },
        (e) => put(term, { loading: false, error: message(e), show: null }),
      );
    },
  };
}

function ExplainButtons({ term, ex, className }: { term: string; ex: TermExplain; className?: string }) {
  const st = ex.get(term);
  const one = (which: Which, label: string) => (
    <Button
      size="sm"
      variant={st.show === which ? 'secondary' : 'ghost'}
      disabled={st.loading}
      aria-pressed={st.show === which}
      onClick={() => ex.press(term, which)}
      title={st.result ? undefined : 'One short call (about a cent), kept until the passage changes.'}
    >
      {st.loading && st.show === which && <LoaderCircle className="animate-spin" />}
      {label}
    </Button>
  );
  return (
    <div className={cn('flex items-center gap-0.5', className)}>
      {one('simple', 'Simple')}
      {one('detailed', 'More detail')}
    </div>
  );
}

function Explanation({ term, ex }: { term: string; ex: TermExplain }) {
  const st = ex.get(term);
  if (st.error) return <p className="mt-2 text-sm text-danger">{st.error}</p>;
  if (!st.show) return null;
  if (!st.result) return <div className="mt-3 h-16 animate-pulse rounded-lg bg-muted" />;
  const r = st.result;
  return (
    <div className="mt-3">
      <Reading text={st.show === 'simple' ? r.simple : r.detailed} />
      <div className="mt-1.5 flex flex-wrap gap-x-2 text-[11px] text-muted-fg">
        <span className="tabular-nums">{explainCost(r)}</span>
        {st.show === 'detailed' && r.related.length > 0 && <span>· related: {r.related.join(', ')}</span>}
      </div>
    </div>
  );
}

// ── the parts of a card ───────────────────────────────────────────────────────────────────────────────

const SECTION = 'text-[11px] font-semibold uppercase tracking-wider text-muted-fg';

/** Note text with its **bold** and `code` shown as such. */
function Inline({ text }: { text: string }) {
  return (
    <>
      {inlineParts(text).map((p, i) =>
        p.kind === 'bold' ? (
          <strong key={i} className="font-semibold text-fg">{p.text}</strong>
        ) : p.kind === 'code' ? (
          <code key={i} className="rounded bg-muted px-1 py-0.5 font-mono text-[0.85em]">{p.text}</code>
        ) : (
          <Fragment key={i}>{p.text}</Fragment>
        ),
      )}
    </>
  );
}

/** An explanation to read: a lamp-coloured rule on the left, roomy text, two sentences a paragraph. */
function Reading({ text }: { text: string | null | undefined }) {
  const ps = paragraphs(text);
  if (ps.length === 0) return null;
  return (
    <div className="rounded-r-lg border-l-4 border-accent bg-accent-soft/30 px-5 py-4">
      {ps.map((p, i) => (
        <p key={i} className={cn('max-w-prose text-[15px] leading-7', i > 0 && 'mt-3')}>{p}</p>
      ))}
    </div>
  );
}

/** The defining passage as labelled rows (Phase, What, Done when …): the first two, the rest on a press. */
function Passage({ text }: { text: string }) {
  const rows = passageRows(text);
  const [all, setAll] = useState(false);
  if (rows.length === 0) return null;
  const shown = all ? rows : rows.slice(0, 2);
  return (
    <div className="mt-3">
      <dl className="divide-y overflow-hidden rounded-lg border">
        {shown.map((r, i) => (
          <div key={i} className="px-4 py-3">
            {r.label && <dt className={SECTION}>{r.label}</dt>}
            <dd className={cn('text-sm leading-6', r.label && 'mt-1')}><Inline text={r.value} /></dd>
          </div>
        ))}
      </dl>
      {rows.length > 2 && (
        <button type="button" onClick={() => setAll(!all)} className="mt-2 text-xs font-medium text-accent hover:underline">
          {all ? 'Show less' : `Show all ${rows.length} rows`}
        </button>
      )}
    </div>
  );
}

function Mentions({ list, found }: { list: TermMention[]; found: boolean }) {
  if (list.length === 0) return null;
  return (
    <section>
      <h3 className={SECTION}>{found ? 'Used in (newest first)' : 'The notes that use it most'}</h3>
      <ul className="mt-3 space-y-2">
        {list.map((m) => (
          <li key={`${m.path}:${m.line}`} className="rounded-lg bg-muted/40 px-4 py-3">
            <div className="text-sm font-medium">
              {m.title}
              <span className="font-normal text-muted-fg"> · {m.ref} · line {m.line}</span>
            </div>
            <p className="mt-1 line-clamp-2 text-sm leading-6 text-muted-fg"><Inline text={m.text} /></p>
          </li>
        ))}
      </ul>
    </section>
  );
}

type WhereFields = Pick<TermLookup, 'found' | 'title' | 'ref' | 'section' | 'line' | 'kind'>;

/** "Defined in Plan (Notes/10) · § 5 · Phases · line 12 — a table row", or null. */
function definedText(t: WhereFields): string | null {
  const where = whereText(t);
  if (!where) return null;
  return `Defined in ${where}${t.kind && t.kind !== 'note' ? ` — ${KIND_LABEL[t.kind]}` : ''}`;
}

function Defined({ t }: { t: WhereFields }) {
  const text = definedText(t);
  return text ? <div className="text-xs text-muted-fg">{text}</div> : null;
}

// ── the panel: look a term up, the project's list ─────────────────────────────────────────────────────

export function TermsPanel({
  project, name, list, loading, ex, onOpen,
}: {
  project: string;
  name: string;
  list: TermList | null;
  loading: boolean;
  ex: TermExplain;
  onOpen: (term: string) => void;
}) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState('');
  const [busy, setBusy] = useState(false);
  const [found, setFound] = useState<TermLookup | null>(null);
  const [error, setError] = useState<string | null>(null);
  const terms = list?.terms ?? [];
  const listed = new Set(terms.map((t) => t.term));

  const look = async (e: FormEvent) => {
    e.preventDefault();
    const term = q.trim();
    if (!term) return;
    setBusy(true);
    setError(null);
    try {
      setFound(await api.lookupTerm(project, term));
    } catch (x) {
      setFound(null);
      setError(message(x));
    } finally {
      setBusy(false);
    }
  };
  const add = async () => {
    if (!found) return;
    setBusy(true);
    setError(null);
    try {
      qc.setQueryData(['terms', project], await api.addTerm(project, found.term));
    } catch (x) {
      setError(message(x));
    } finally {
      setBusy(false);
    }
  };
  const close = () => {
    setOpen(false);
    setFound(null);
    setError(null);
    setQ('');
  };

  return (
    <Card className="p-4">
      <div className="flex flex-wrap items-center gap-3">
        <BookText className="size-5 shrink-0 text-accent" />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium">
            Terms{terms.length > 0 && <span className="font-normal text-muted-fg"> · {terms.length}</span>}
          </div>
          <div className="text-xs text-muted-fg">
            Ids from {name}’s own notes, marked in the stories below. Looking one up costs nothing.
          </div>
        </div>
        {!open && (
          <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
            <Search /> Look up a term
          </Button>
        )}
      </div>

      {open && (
        <form onSubmit={look} className="mt-3 flex items-center gap-2">
          <Input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="P3, D17, Notes/12 …"
            aria-label={`A term in ${name}’s notes`}
            maxLength={60}
            className="max-w-xs font-mono"
          />
          <Button type="submit" size="sm" disabled={busy || !q.trim()}>
            {busy && !found ? <LoaderCircle className="animate-spin" /> : <Search />} Look up
          </Button>
          <Button type="button" size="icon-sm" variant="ghost" onClick={close} aria-label="Close the lookup">
            <X />
          </Button>
        </form>
      )}
      {error && <p className="mt-2 text-sm text-danger">{error}</p>}

      {open && found && (
        <div className="mt-4 space-y-4 rounded-xl border bg-muted/20 p-5">
          <div className="flex items-start gap-3">
            <span className="mt-0.5 shrink-0 rounded-md bg-accent/15 px-2 py-1 font-mono text-sm font-semibold text-accent">{found.term}</span>
            <div className="min-w-0">
              <div className={cn('text-lg leading-tight', found.found ? 'font-semibold' : 'text-muted-fg')}>
                {nameText(found, found.project_name)}
              </div>
              <div className="mt-1"><Defined t={found} /></div>
            </div>
          </div>
          {found.found && found.passage && <Passage text={found.passage} />}
          <Mentions list={found.mentions} found={found.found} />
          {!found.found && found.mentions.length === 0 && (
            <p className="mt-1 text-xs text-muted-fg">No note of {found.project_name}’s uses it either.</p>
          )}
          <div className="mt-3">
            <Button size="sm" disabled={busy || listed.has(found.term)} onClick={add}>
              {listed.has(found.term) ? (
                <>
                  <Check /> On the list
                </>
              ) : (
                <>
                  <Plus /> Add to terms
                </>
              )}
            </Button>
          </div>
        </div>
      )}

      {loading ? (
        <div className="mt-3 h-10 animate-pulse rounded-lg bg-muted" />
      ) : terms.length === 0 ? (
        !open && <p className="mt-3 text-sm text-muted-fg">No terms yet: look one up and add it.</p>
      ) : (
        <ul className="mt-3 space-y-1.5">
          {terms.map((t) => (
            <TermRow key={t.term} t={t} name={name} ex={ex} onOpen={() => onOpen(t.term)} onRemove={() => removeTerm(qc, project, t.term, ex)} />
          ))}
        </ul>
      )}
    </Card>
  );
}

async function removeTerm(qc: ReturnType<typeof useQueryClient>, project: string, term: string, ex: TermExplain) {
  try {
    qc.setQueryData(['terms', project], await api.removeTerm(project, term));
    ex.forget(term);
  } catch {
    void qc.invalidateQueries({ queryKey: ['terms', project] });
  }
}

function TermRow({ t, name, ex, onOpen, onRemove }: { t: Term; name: string; ex: TermExplain; onOpen: () => void; onRemove: () => void }) {
  return (
    <li className="rounded-lg bg-muted/40 px-3 py-2">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <button type="button" onClick={onOpen} className="min-w-0 flex-1 text-left" title="Open its card">
          <span className="font-mono text-xs font-semibold">{t.term}</span>
          <span className={cn('ml-2 text-sm', !t.found && 'text-muted-fg')}>{nameText(t, name)}</span>
          {t.found && <span className="ml-2 text-[11px] text-muted-fg">{t.ref}</span>}
        </button>
        <ExplainButtons term={t.term} ex={ex} />
        <Button size="icon-sm" variant="ghost" onClick={onRemove} aria-label={`Remove ${t.term}`} title="Take it off the list">
          <Trash />
        </Button>
      </div>
      <Explanation term={t.term} ex={ex} />
    </li>
  );
}

// ── a term's card (a click on a mark) ─────────────────────────────────────────────────────────────────

export function TermCard({
  project, name, term, entry, ex, onClose,
}: {
  project: string;
  name: string;
  term: string | null;
  entry: Term | null;
  ex: TermExplain;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [which, setWhich] = useState<Which>('simple');
  const st = term ? ex.get(term) : {};
  const simple = st.result?.simple ?? entry?.simple ?? null;
  const detailed = st.result?.detailed ?? entry?.detailed ?? null;
  const explained = !!(simple || detailed);
  const cost = st.result
    ? explainCost(st.result)
    : entry?.cost_usd != null ? `explained once · $${entry.cost_usd.toFixed(4)} · kept until the note changes` : null;
  const where = entry ? definedText(entry) : null;
  const close = () => {
    setWhich('simple');
    onClose();
  };
  return (
    <Dialog open={!!term} onOpenChange={(o) => !o && close()}>
      <DialogContent className="max-w-2xl gap-0 p-0">
        {term && (
          <>
            <div className="border-b px-6 pb-5 pr-14 pt-6">
              <div className="flex items-start gap-3">
                <span className="mt-0.5 shrink-0 rounded-md bg-accent/15 px-2 py-1 font-mono text-sm font-semibold text-accent">{term}</span>
                <div className="min-w-0">
                  <DialogPrimitive.Title className="text-xl font-semibold leading-tight">
                    {entry ? nameText(entry, name) : term}
                  </DialogPrimitive.Title>
                  <DialogPrimitive.Description className="mt-1.5 text-xs text-muted-fg">
                    {name}{entry ? ` · ${where ?? `not defined in ${name}’s notes`}` : ` · not on ${name}’s terms`}
                  </DialogPrimitive.Description>
                </div>
              </div>
            </div>
            {entry && (
              <div className="space-y-7 px-6 py-6">
                <section>
                  <div className="flex items-center justify-between gap-3">
                    <h3 className={SECTION}>What it means</h3>
                    {explained && (
                      <div className="flex rounded-full bg-muted p-0.5 text-xs font-medium" role="tablist">
                        {(['simple', 'detailed'] as const).map((w) => (
                          <button
                            key={w}
                            type="button"
                            role="tab"
                            aria-selected={which === w}
                            onClick={() => setWhich(w)}
                            className={cn('rounded-full px-3 py-1 transition-colors', which === w ? 'bg-card text-fg shadow-sm' : 'text-muted-fg hover:text-fg')}
                          >
                            {w === 'simple' ? 'Simple' : 'More detail'}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                  {explained ? (
                    <div className="mt-3">
                      <Reading text={which === 'simple' ? simple : detailed} />
                      {cost && <div className="mt-1.5 text-[11px] tabular-nums text-muted-fg">{cost}</div>}
                    </div>
                  ) : (
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-dashed px-5 py-4">
                      <p className="max-w-md text-sm text-muted-fg">
                        One short call (about a cent) writes a simple and a detailed explanation. Both are kept until the note changes.
                      </p>
                      <Button size="sm" disabled={st.loading} onClick={() => ex.press(term, 'simple')}>
                        {st.loading && <LoaderCircle className="animate-spin" />} Explain
                      </Button>
                    </div>
                  )}
                  {st.error && <p className="mt-2 text-sm text-danger">{st.error}</p>}
                </section>
                {entry.found && entry.passage && (
                  <section>
                    <h3 className={SECTION}>From the note</h3>
                    <Passage text={entry.passage} />
                  </section>
                )}
                <Mentions list={entry.mentions} found={entry.found} />
              </div>
            )}
            {entry && (
              <div className="flex justify-end border-t px-6 py-3">
                <Button
                  size="sm"
                  variant="ghost"
                  className="text-muted-fg hover:text-danger"
                  onClick={() => {
                    void removeTerm(qc, project, term, ex);
                    close();
                  }}
                >
                  <Trash /> Remove from terms
                </Button>
              </div>
            )}
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
