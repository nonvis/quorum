/** Episodes are recaps only (#132). */
export type Kind = 'recap';
export type Status = 'generating' | 'voicing' | 'ready' | 'unvoiced' | 'failed';

export interface EpisodeMeta {
  id: string;
  kind: Kind;
  project: string;
  project_name?: string;
  title: string;
  created: string;
  kept: boolean;
  status: Status;
  expires: string | null;
  days_left: number | null;
  has_audio: boolean;
  label?: string;
  duration?: number;
  lines?: number;
  calls?: number;
  cap?: number;
  spend?: string | null;
  model?: string | null;
  spoke?: string[];
  threads?: string[] | null;
  error?: string;
  timings?: Record<string, number>;
}

export interface Source {
  id: string;
  kind: string;
  ref: string;
  text?: string;
  subject?: string;
}

/** What a line of a one-call script covers (#137): a session (S), a decision (D), a thing that came out (O), an open item (W). */
export interface LineSource {
  id: string;
  kind: 'session' | 'decision' | 'output' | 'open';
  text: string;
}

/**
 * A recap line. A one-call script (#137): `kind` is its section (open, thread, decision, calls, came_out,
 * waiting, signoff), with `refs`, `sources` and `appended`. An older panel episode: ask, answer, pass, withdraw,
 * repeat, followup, confirm, correct, open, signoff, with one `source`, a `label`, a `verdict`.
 */
export interface Line {
  i: number;
  speaker: string;
  name?: string;
  kind: string;
  text: string;
  label?: 'grounded' | 'inferred' | null;
  source?: Source | null;
  about?: number | null;
  on_air: boolean;
  withdrawn?: boolean;
  verdict?: string;
  evidence?: { cmd: string; ok: boolean; chars: number }[];
  /** The ids of what the line covers (a one-call script only). */
  refs?: string[];
  sources?: LineSource[];
  /** Appended by the program: the script left out a decision of yours or an open item (or gave no open, thread or sign-off). */
  appended?: boolean;
}

export interface AudioTiming {
  duration: number;
  lines: { i: number; speaker: string; start: number; end: number }[];
}

export interface Script {
  kind?: Kind;
  /** "script": one call wrote it (#137); absent on an older panel episode. */
  format?: 'script';
  lines: Line[];
  threads?: string[];
  log?: string[];
  audio?: AudioTiming | null;
  calls?: { total: number; cap?: number };
  /** The ids the script left out and the program appended, verbatim. */
  appended?: { decisions: string[]; open: string[] };
}

export interface Project {
  id: string;
  name: string;
  active: boolean;
  notes: string[];
  folders: string[];
  repos: string[];
  concept: string[];
}

export interface ProjectCheck {
  notes: { pattern: string; matches: string[] }[];
  concept: { pattern: string; matches: string[] }[];
  folders: { path: string; exists: boolean }[];
  repos: { name: string; path: string | null; remote: string; own: boolean }[];
  errors: string[];
}

export interface SaveResult {
  committed: string | null;
  pushed: boolean;
  push_error: string | null;
  project?: string;
}

export interface Health {
  ok: boolean;
  fake: boolean;
  voice: boolean;
  agent: { present: boolean };
  vault: string;
  store: string;
  running: JobView[];
}

/** A job on the server: a recap (an episode) or a story refresh. */
export type JobKind = Kind | 'story';

export interface JobView {
  id: string;
  kind: JobKind;
  project: string;
  episode: string | null;
  done: boolean;
  code: number | null;
  started: string;
}

export type JobEvent =
  | { event: 'started'; id: string; kind: Kind; project: string }
  | { event: 'line'; line: Line }
  | { event: 'log'; text: string }
  | { event: 'status'; id: string; status: Status }
  | { event: 'done'; id: string; status: Status; duration?: number }
  | { event: 'error'; message: string; id?: string; status?: string }
  | { event: 'exit'; code: number };

/** A recap of today (#136): a project, nothing else (the Operator's invite went with #137). */
export interface GenerateRequest {
  project: string;
}

export interface Candidate {
  repo: string;
  path: string;
  folder: string | null;
  notes: number;
}

export interface Derived {
  spec: Omit<Project, 'active'>;
  warnings: string[];
  mentions: Record<string, number>;
  check: ProjectCheck;
}

export interface Feedback {
  id: string;
  target: 'turn' | 'line';
  n: number;
  speaker: string;
  vote: 'up' | 'down';
  note: string;
  at: string;
}

export interface RoleSummary {
  id: string;
  name: string;
  voice: string;
  angle: string | null;
  question: string | null;
  has_role: boolean;
  up: number;
  down: number;
}

export interface RoleFeedback extends Feedback {
  episode: string;
  title: string;
  kind: Kind;
  excerpt: string;
}

export interface Role {
  id: string;
  text: string;
  path: string;
  feedback: RoleFeedback[];
  committed?: string | null;
}

// ── Story (#133, #134): today's sessions of a project, told in three parts ────────────────────────────

export interface StoryDecision {
  text: string;
  by: 'you' | 'claude';
  /** Your words from the prompt, when you decided. */
  quote?: string | null;
  at?: string | null;
  /** Added by the most recent check that added anything. */
  new?: boolean;
}

export type OutputKind = 'note' | 'commit' | 'push' | 'server' | 'file';

export interface StoryOutput {
  kind: OutputKind;
  /** What it is: a note's gist, a commit's subject, a server's line. */
  text: string;
  /** A note's path, a commit's sha, a push's remote, a server's address. */
  ref?: string | null;
  at?: string | null;
  new?: boolean;
}

/** A stop on a session's route (#150): a stage it went through, is in, has said comes next, or is stuck at. */
export type RouteState = 'done' | 'now' | 'todo' | 'stuck';
export interface RouteStop {
  label: string;
  state: RouteState;
}

export interface Story {
  big_picture: string;
  /** What the session is about, in at most 8 words (#150); null for a story told before it. */
  headline?: string | null;
  /** Its stages in order, at most 6; empty for a story told before #150. */
  route?: RouteStop[];
  /** What the session is doing right now (said for a live one). */
  now?: string | null;
  decisions: StoryDecision[];
  outputs: StoryOutput[];
  open: string[];
}

export interface StorySession {
  id: string;
  short: string;
  started: string;
  last: string;
  /** Written to in the last 10 minutes. */
  live: boolean;
  /** Null on an earlier day: it is read from the store alone (#151). */
  first_prompt: string | null;
  cwd: string | null;
  checked_at: string | null;
  last_check_usd: number | null;
  /** Bytes written since the last check: content not yet told. */
  pending: number;
  story: Story | null;
}

export interface Spend {
  month: string;
  usd: number;
  cap_usd: number;
}

export interface Stories {
  project: string;
  name: string;
  day: string;
  sessions: StorySession[];
  spend: Spend;
  agent: { present: boolean };
}

/** What Story's tiles draw (#149): the days the store keeps, and each active project's count of stories a day. */
export interface StoryOverview {
  today: string;
  /** The store's clock: today's lanes end at its next full hour. */
  now: string;
  /** Oldest first, today the last. */
  days: string[];
  projects: { id: string; name: string; cells: number[]; today: { sessions: number; live: number } }[];
}

export interface StoryRefreshRequest {
  project: string;
  session?: string;
}

export interface SessionChecked {
  id: string;
  changed: boolean;
  cost_usd: number;
  added: { decisions: number; outputs: number };
}

export type StoryEvent =
  | { event: 'started'; kind: 'story'; project: string }
  | { event: 'log'; text: string }
  | ({ event: 'session' } & SessionChecked)
  | { event: 'error'; message: string }
  | { event: 'done'; cost_usd: number }
  | { event: 'exit'; code: number };

// ── Agent (#135): Quorum's own Anthropic key, the model, the month's spend ───────────────────────────

export interface AgentModel {
  id: string;
  name: string;
  /** Dollars per million input tokens. */
  in: number;
  /** Dollars per million output tokens. */
  out: number;
}

export interface Agent {
  key: { present: boolean; tail: string | null; mode_ok: boolean; problem?: string | null };
  model: string;
  models: AgentModel[];
  spend: Spend & { calls: number };
  sent_line: string;
}

export interface AgentCheck {
  ok: true;
  models: AgentModel[];
}

export interface AgentSave {
  key?: string;
  model?: string;
}

// ── Terms (#139): a project's ids, looked up in its own notes, listed, explained ────────────────

/** A definition site's shape (strongest first), or `note` for a folder ref (Notes/34) that names the note. */
export type TermKind = 'row' | 'title' | 'heading' | 'bold' | 'cell' | 'note';

export interface TermMention {
  path: string;
  title: string;
  /** The note as the vault says it: "Notes/10". */
  ref: string;
  line: number;
  text: string;
  updated?: string | null;
  /** How many lines of the note use the term. */
  count?: number;
}

/** What a lookup found ($0): the name and where the project's notes define it, or that they never do. */
export interface TermLookup {
  term: string;
  project: string;
  project_name: string;
  found: boolean;
  name: string | null;
  path: string | null;
  title: string | null;
  ref: string | null;
  line: number | null;
  kind: TermKind | null;
  section: string | null;
  /** The defining row, section or summary itself (≤ ~1,500 tokens). */
  passage: string;
  /** Newest uses first; when not defined, the notes that use it most. */
  mentions: TermMention[];
  source?: 'index' | 'scan';
}

/** A term on a project's list, with its kept explanation (null until Simple / More detail is pressed). */
export interface Term extends Omit<TermLookup, 'project' | 'project_name' | 'source'> {
  added_at: string;
  simple: string | null;
  detailed: string | null;
  related: string[];
  explained_at: string | null;
  cost_usd: number | null;
}

export interface TermList {
  project: string;
  terms: Term[];
}

export interface TermExplained {
  term: string;
  simple: string;
  detailed: string;
  related: string[];
  /** $0 when the kept explanation was returned (its passage had not changed). */
  cost_usd: number;
  cached: boolean;
  model?: string | null;
  explained_at?: string | null;
}

// ── Trend (#140): the last 7 days of a project, from the stories kept each day ────────────────────────

/** One KST day of the timeline, as code reads that day's kept stories ($0). A day with none is a gap. */
export interface TrendDay {
  /** YYYY-MM-DD (KST). */
  day: string;
  sessions: number;
  decisions_you: number;
  decisions_claude: number;
  outputs: { notes: number; commits: number; pushes: number; servers: number };
  big_pictures: string[];
  open: string[];
  has_story: boolean;
}

export interface TrendThread {
  title: string;
  text: string;
  days: string[];
}

/** The week as one call told it, kept until a story changes. */
export interface Trend {
  overview: string;
  threads: TrendThread[];
  built_on: { text: string; days: string[] }[];
  finished: string[];
  /** `since`: the day it was first open, or null when that day is not in the window. */
  still_open: { text: string; since: string | null }[];
  heading: string;
  told_at: string;
  model?: string | null;
  cost_usd: number;
  window: { from: string; to: string };
  days_told: string[];
}

export interface TrendView {
  project: string;
  name: string;
  /** The last 7 days, oldest first, today last. */
  days: TrendDay[];
  trend: Trend | null;
  /** A story changed since the trend was told (or the window moved on). */
  stale: boolean;
  /** What this request cost: $0 for a read and for a press with nothing new. */
  cost_usd: number;
  /** A press only: the kept trend came back (no call). */
  cached?: boolean;
}
