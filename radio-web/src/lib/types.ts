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
  agent: { present: boolean };
  vault: string;
  store: string;
  running: JobView[];
  /** What stops every model call now; null or not there when nothing does. */
  stopped?: Stopped | null;
}

/**
 * What stops every model call now: the key on file refused since `at`, the month's cap until `until` (YYYY-MM-DD), or the
 * spend ledger at `path`, which cannot be read whole (`usd`: the least it still shows).
 */
export type Stopped =
  | { why: 'key'; at: string; until: null }
  | { why: 'cap'; at: string; until: string }
  | { why: 'ledger'; at: null; until: null; path: string; usd: number | null };

/** A job on the server: a story refresh. */
export interface JobView {
  id: string;
  kind: 'story';
  project: string;
  done: boolean;
  code: number | null;
  started: string;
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

/** Where a session stood at the end of an earlier kept day, the latest whose story has words. */
export interface Carried {
  day: string;
  headline: string | null;
  big_picture: string;
  now: string | null;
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
  /** Its kept story is there and cannot be read: `story` is null. */
  unreadable?: boolean;
  /** It began before the day on the page, and its story of that day has no words (yet). Not there once it has. */
  carried?: Carried;
}

export interface Spend {
  month: string;
  usd: number;
  cap_usd: number;
  /** The ledger cannot be read whole: `usd` is the least it still shows. */
  broken?: boolean;
}

/** Something the day's telling says waits on him, or comes next: what it rests on (S1.open.3) and whose lines those are. */
export interface TellingItem {
  text: string;
  refs: string[];
  /** Session ids, in the order of its refs; each is in the telling's `sessions`. */
  sessions: string[];
  /** The day whose story of each session it reads, in the same order. */
  days?: string[];
  /** Kept from an earlier telling: the day it was first told. */
  since?: string;
}

/** The project's day in words, told once after a Refresh's checks. */
export interface Telling {
  /** The day it tells: until today is told, today's page shows the last one kept before it. */
  day: string;
  standing: string;
  waiting: TellingItem[];
  next: TellingItem[];
  /** The sessions its items rest on: what each was about, and the day its story is on. */
  sessions: { id: string; title: string; day: string }[];
  told_at: string;
  model?: string | null;
  cost_usd: number;
  /** A story changed since: one of today's, or, when it stands in for today, one of its own day or of a later day no one told. */
  stale: boolean;
  /** Standing in: how many sessions of its day have something no check has read, which a Refresh finishes first. */
  unread: number;
  /** One of today's stories is not as the last telling read it (once the day standing in is told again): a Refresh tells today. */
  tells_today: boolean;
}

export interface Stories {
  project: string;
  name: string;
  day: string;
  sessions: StorySession[];
  telling: Telling | null;
  /** The day's telling, by its path, when its file is there and cannot be read. */
  telling_unreadable?: string;
  /** The day before today a Refresh would tell for the first time: it has stories, and only another check finished them. */
  untold?: string;
  spend: Spend;
  agent: { present: boolean };
  /** An earlier day's files that cannot be read, whosever they are. */
  unreadable?: string[];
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
  /** Earlier days of the session the same check told or finished: their cost is in `cost_usd`. */
  earlier?: string[];
}

export type StoryEvent =
  | { event: 'started'; kind: 'story'; project: string }
  | { event: 'log'; text: string }
  | ({ event: 'session' } & SessionChecked)
  | { event: 'day'; day?: string; told: boolean; cost_usd: number }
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
  stopped?: Stopped | null;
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
  /** Its file, when it is there and cannot be read: `terms` is empty. */
  unreadable?: string;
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

/** What finished in the week: its day and the place of its thread, each null when the program could not hold it to the week. */
export interface TrendFinished {
  text: string;
  day: string | null;
  thread: number | null;
}

/** The week as one call told it, kept until a story changes. */
export interface Trend {
  overview: string;
  threads: TrendThread[];
  built_on: { text: string; days: string[] }[];
  /** A trend told before its items had a day and a thread holds bare lines. */
  finished: (string | TrendFinished)[];
  /** `since`: the day it was first open, or null when that day is not in the window. `thread`: the place of its thread, if any. */
  still_open: { text: string; since: string | null; thread?: number | null }[];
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
  /** The kept files the server could not read (the told week's, or stories of these days), by path; not there when it read them all. */
  unreadable?: { trend: string | null; stories: string[] };
}
