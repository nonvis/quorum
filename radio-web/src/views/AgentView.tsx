import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, ExternalLink, KeyRound, TriangleAlert } from 'lucide-react';
import { api, ApiError } from '@/lib/api';
import { when } from '@/lib/format';
import { modelOption, priceText } from '@/lib/story';
import type { Agent, AgentModel } from '@/lib/types';
import { cn } from '@/lib/utils';
import { capDay, spentText } from '@/components/bits';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import { Input, Label } from '@/components/ui/input';

const KEYS_URL = 'https://console.anthropic.com/settings/keys';

type Msg = { ok: boolean; text: string } | null;

const errText = (e: unknown) => (e instanceof ApiError ? e.message : e instanceof Error ? e.message : String(e));

/**
 * Agent (#135), after Sidebar's Agent › Model: the key (paste → Check → Save; shown only as its last 4), the model with
 * its price, this month's spend against the cap. The key is held in this form only until it is saved or the form is
 * left: never in the query cache, never in storage, never in the address.
 */
export function AgentView() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['agent'], queryFn: api.agent });
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  const a = q.data;
  const capped = !!a && (a.stopped?.why === 'cap' || a.spend.usd >= a.spend.cap_usd);

  const run = async (f: () => Promise<void>) => {
    setBusy(true);
    setMsg(null);
    try {
      await f();
    } catch (e) {
      setMsg({ ok: false, text: errText(e) });
    } finally {
      setBusy(false);
      void qc.invalidateQueries({ queryKey: ['agent'] }); // a check may have met a refusal, or ended one
    }
  };
  const took = (r: Agent) => {
    qc.setQueryData(['agent'], r);
    void qc.invalidateQueries({ queryKey: ['health'] });
    void qc.invalidateQueries({ queryKey: ['stories'] });
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5 px-4 py-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">Agent</h1>
        <p className="text-sm text-muted-fg">
          Story calls Anthropic’s API on Quorum’s own key, kept on this Mac in{' '}
          <code className="font-mono text-xs">~/.config/quorum/anthropic.key</code> (readable by you only).
        </p>
      </div>

      {q.isLoading ? (
        <div className="h-48 animate-pulse rounded-xl bg-muted" />
      ) : !a ? (
        <Card className="p-6 text-sm text-danger">Could not read the agent: {errText(q.error)}</Card>
      ) : (
        <>
          <Card className="space-y-4 p-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-fg">Model key</h2>
            {a.key.present && !editing ? (
              <Saved a={a} busy={busy} run={run} took={took} setMsg={setMsg} onChange={() => { setMsg(null); setEditing(true); }} />
            ) : (
              <>
              {!a.key.present && (
                <p className={cn('text-sm', a.key.problem && 'text-danger')}>
                  {a.key.problem ?? 'No key on file yet. Story, Trend and a term’s Explain need one; what is already told can be read without it.'}
                </p>
              )}
              <KeyForm
                a={a}
                busy={busy}
                run={run}
                setMsg={setMsg}
                onCancel={a.key.present ? () => { setMsg(null); setEditing(false); } : undefined}
                onSaved={(r) => {
                  took(r);
                  setEditing(false);
                  setMsg({ ok: true, text: 'Saved. Story uses this key from now on.' });
                }}
              />
              </>
            )}
            {msg && (
              <p className={cn('text-sm', msg.ok ? 'text-ok' : 'text-danger')} role={msg.ok ? 'status' : 'alert'}>
                {msg.text}
              </p>
            )}
          </Card>

          <Card className="space-y-2 p-5">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-muted-fg">Spend</h2>
            <p className="text-sm">
              This month: <span className="font-medium tabular-nums">{spentText(a.spend)}</span>.{' '}
              {!a.spend.broken && (
                <span className="text-muted-fg">
                  {a.spend.calls} call{a.spend.calls === 1 ? '' : 's'}
                </span>
              )}
            </p>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
              <div
                className={cn('h-full rounded-full', capped ? 'bg-danger' : 'bg-accent')}
                style={{ width: `${Math.min(100, a.spend.cap_usd ? (a.spend.usd / a.spend.cap_usd) * 100 : 0)}%` }}
              />
            </div>
            {a.stopped?.why === 'ledger' && (
              <p className="text-sm text-danger">
                The record of what was spent cannot be read, so nothing new is sent. Have a Claude Code session repair{' '}
                <code className="break-all font-mono text-xs">{a.stopped.path}</code>.
              </p>
            )}
            {capped && (
              <p className="text-sm text-danger">
                The cap is reached: nothing more can be told until {capDay(a.stopped?.until)} (KST), when the month’s spend starts over.
              </p>
            )}
            <p className="text-xs text-muted-fg">
              The cap is fixed. A call that could take the month past it is refused before it leaves this Mac.
            </p>
            {a.sent_line && <p className="pt-1 text-sm text-muted-fg">{a.sent_line}</p>}
          </Card>
        </>
      )}
    </div>
  );
}

interface Common {
  a: Agent;
  busy: boolean;
  run: (f: () => Promise<void>) => Promise<void>;
  setMsg: (m: Msg) => void;
}

/** A key on file: its tail, the model (changeable without a new key), Change key / Remove key. */
function Saved({ a, busy, run, took, setMsg, onChange }: Common & { took: (r: Agent) => void; onChange: () => void }) {
  const [model, setModel] = useState<string | null>(null);
  const chosen = model ?? a.model;
  const m = a.models.find((x) => x.id === chosen);
  const dirty = chosen !== a.model;
  const refused = a.stopped?.why === 'key' ? a.stopped : null;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <KeyRound className="size-4 text-accent" />
        <span>Key on file</span>
        <Badge variant="outline" className="font-mono">{a.key.tail ?? '…'}</Badge>
        <span className="text-muted-fg">Anthropic</span>
      </div>
      {refused && (
        <p className="flex items-start gap-2 text-sm text-danger">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          Anthropic refused this key ({when(refused.at)}), so nothing new can be told on it. Press Change key and paste a new one.
        </p>
      )}
      {!a.key.mode_ok && (
        <p className="flex items-start gap-2 text-sm text-danger">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          The key file can be read by others on this Mac (it should be 0600). Save the key again, or run{' '}
          <code className="font-mono text-xs">chmod 600 ~/.config/quorum/anthropic.key</code>.
        </p>
      )}
      <ModelField models={a.models} value={chosen} onChange={setModel} disabled={busy} />
      <div className="flex flex-wrap gap-2">
        {dirty && (
          <Button
            disabled={busy || !m}
            onClick={() =>
              run(async () => {
                const r = await api.saveAgent({ model: chosen });
                took(r);
                setModel(null);
                setMsg({ ok: true, text: `Saved. Story uses ${m?.name ?? chosen} from now on.` });
              })
            }
          >
            Save
          </Button>
        )}
        <Button variant={refused ? 'default' : 'outline'} disabled={busy} onClick={onChange}>
          Change key
        </Button>
        <Button
          variant="outline"
          className="text-danger"
          disabled={busy}
          onClick={() =>
            run(async () => {
              took(await api.removeKey());
              setMsg({ ok: true, text: 'Removed from this Mac. Revoke the key in the Anthropic Console too if you no longer use it.' });
            })
          }
        >
          Remove key
        </Button>
        <Button
          variant="ghost"
          disabled={busy}
          onClick={() =>
            run(async () => {
              const r = await api.checkKey();
              setMsg({ ok: true, text: works(r.models) });
            })
          }
        >
          Check the key
        </Button>
      </div>
    </div>
  );
}

const works = (models: AgentModel[]) =>
  `The key works: Anthropic lists ${models.length} model${models.length === 1 ? '' : 's'}. No tokens were spent.`;

/** Paste → Check the key (lists the models, no tokens) → Model → Save. The pasted key lives only here. */
function KeyForm({ a, busy, run, setMsg, onCancel, onSaved }: Common & { onCancel?: () => void; onSaved: (r: Agent) => void }) {
  const [key, setKeyText] = useState('');
  const [models, setModels] = useState<AgentModel[] | null>(null);
  const [model, setModel] = useState('');
  // A changed key needs a new check.
  const setKey = (k: string) => {
    setKeyText(k);
    setModels(null);
  };
  const check = () =>
    run(async () => {
      const r = await api.checkKey(key.trim());
      const list = r.models.length ? r.models : a.models;
      setModels(list);
      setModel((list.find((x) => x.id === a.model) ?? list[0])?.id ?? '');
      setMsg({ ok: true, text: works(r.models) });
    });
  const save = () =>
    run(async () => {
      if (!models || !model) throw new Error('Check the key first.');
      const r = await api.saveAgent({ key: key.trim(), model });
      setKeyText('');
      setModels(null);
      onSaved(r);
    });
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-fg">
        <a href={KEYS_URL} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-accent hover:underline">
          Create a key in the Anthropic Console <ExternalLink className="size-3" />
        </a>
        . Make one key for Quorum and set a monthly spend limit there; you can revoke it any time.
      </p>
      <div className="space-y-1.5">
        <Label htmlFor="agent-key">Your key</Label>
        <Input
          id="agent-key"
          type="password"
          value={key}
          disabled={busy}
          onChange={(e) => setKey(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && key.trim() && !models) void check();
          }}
          placeholder="sk-ant-…"
          autoComplete="off"
          spellCheck={false}
          className="font-mono"
        />
      </div>
      <div className="flex flex-wrap gap-2">
        <Button variant={models ? 'outline' : 'default'} disabled={busy || !key.trim()} onClick={() => void check()}>
          {models ? <CheckCircle2 className="text-ok" /> : null}
          {busy && !models ? 'Checking…' : 'Check the key'}
        </Button>
        {onCancel && (
          <Button
            variant="ghost"
            disabled={busy}
            onClick={() => {
              setKeyText('');
              setModels(null);
              onCancel();
            }}
          >
            Cancel
          </Button>
        )}
      </div>
      {models && (
        <>
          <ModelField models={models} value={model} onChange={setModel} disabled={busy} />
          <Button disabled={busy || !model} onClick={() => void save()}>
            {busy ? 'Saving…' : 'Save'}
          </Button>
        </>
      )}
    </div>
  );
}

function ModelField({
  models, value, onChange, disabled,
}: { models: AgentModel[]; value: string; onChange: (id: string) => void; disabled: boolean }) {
  const m = models.find((x) => x.id === value);
  return (
    <div className="space-y-1.5">
      <Label htmlFor="agent-model">Model</Label>
      <select
        id="agent-model"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(e.target.value)}
        className="flex h-9 w-full rounded-lg border bg-card px-3 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
      >
        {!m && value && <option value={value}>{value}</option>}
        {models.map((x) => (
          <option key={x.id} value={x.id}>
            {modelOption(x)}
          </option>
        ))}
      </select>
      {m && <p className="text-xs text-muted-fg">{priceText(m)}</p>}
    </div>
  );
}
