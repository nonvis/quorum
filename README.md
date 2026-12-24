# Quorum

Deterministic, local tooling around a Claude Code workspace. Python standard
library only; no build step. Two verbs call a model: `quorum radio` and
`quorum overnight` (below); everything else is $0. Radio Studio (`quorum web start`) is the one web front: a
React app over a stdlib API on 127.0.0.1.

Quorum began as a C++ daemon that orchestrated Claude Code agents with a web
dashboard. The daemon, that web app and the agent model were retired on
2026-10-16; git history keeps them. Radio Studio is not a return of either: it
has no daemon and no agents, and the owner starts and stops it.

## Commands

```
quorum spend [--project <path|name>] [--since <ISO8601>] [--until <ISO8601>]
             [--session <id|prefix>] [--json | --line]
quorum q <terms…> [--limit N] [--source vault|memory] [--json]
quorum links <note> [--json]
quorum mentions <repo|~/path|file|sha> [--json]
quorum repos [--json]
quorum index [--stats] [--rebuild]
quorum repo q <terms…> [--repo <name> | --all] [--limit N] [--json]
quorum sym <name> [--repo <name> | --all] [--json]
quorum where <name> [--repo <name> | --all] [--limit N] [--json]
quorum affected [<file>…] [--stdin] [--base <ref>] [--repo <name>] [--quiet | --json]
quorum repo index [--repo <name> | --all] [--rebuild]
quorum lint [--fix-safe] [--json] [--show N]
quorum curate [--days N] [--show N] [--json]
quorum hook                      # Claude Code UserPromptSubmit hook (stdin JSON)
quorum hook on|off|status
quorum hook --report [--since <ISO8601>] [--json]
quorum hook --replay [--sessions N] [--show N] [--json]
quorum radio <project> [--fake] [--no-voice] [--events]
quorum radio inputs <project>
quorum story                     # no project: days with a story per project, the month's spend ($0)
quorum story <project> [--refresh] [--session <id>] [--fake] [--json]
quorum terms lookup <project> <term> [--json] | list <project> [--json] | add|remove <project> <term>
quorum trend <project> [--tell] [--fake] [--json]
quorum web start [--fake] [--port N] [--no-open] | stop | status | logs [-f] | dev [--fake] | build
quorum overnight <project> [--dry-run] [--events] | overnight list | overnight score [project]
quorum version
```

- **`spend`** reads token use from Claude Code's transcript JSONLs and prices it
  at list rates (an estimate, labelled `EST`). `--session <id>` scopes the read to
  one main transcript plus its own subagents; its window runs from the session's
  first record to its last. `--line` prints the one-line `spend:` close record.
  `--project` takes a directory, or a name looked up under `~/projects` and
  `~/nonvis` (the first holding a `.quorum/`); the default is the current
  directory.
- **`q`** is ranked full-text search (SQLite FTS5) over the vault's notes and its
  Claude Code memory files. Any term matches, as a prefix; results rank by how
  many terms a note covers, live notes before archived ones, then bm25 (title ·
  summary · tags · body weighted 10 · 5 · 3 · 1).
- **`links`** lists a note's outgoing `[[wikilinks]]` (resolved by file name, or
  dangling), its backlinks, and what it mentions outside the vault. A name several
  notes share resolves as Obsidian does: a folder written in the link
  (`[[Folder/02 - Decisions]]`), then the linker's own source (vault or memory),
  then the note nearest the linker — most leading folders shared, then its own
  folder before a subfolder; a backlink is a link that resolves to this note, not
  any link spelling its name.
- **`mentions`** lists the notes that name a repo (by name or `~/` path), a file
  (`scripts/lint.py`, `lint.py`, or a full `~/nonvis/…` path) or a commit (any
  unambiguous prefix; the repo holding it is named). Mentions are `~/nonvis/…` and
  `~/projects/…` paths, backticked repo-relative files, backticked commit hashes,
  and `PR #n` (a bare `#n` is not kept).
- **`repos`** lists every repo the notes name, resolved by git once per root:
  `repo` (worktrees folded into their main checkout; a parent dir holding a repo
  one level down is followed), `not-git`, or `absent` on this host — with origin's
  URL and whether it is on the allowlist, the vault's tracked
  `06_Metadata/quorum-repos.txt` (one repo name per line).
- **`index`** refreshes the index; every read already refreshes first. Memory
  files under `memory/archive/` rank after live ones, like `Archive/` notes.
- **`repo q`** searches a repo's own index at `<repo>/.quorum/index.db`: its
  markdown, its commit messages (subject and body) and its symbol names. **`sym`**
  says where a symbol is defined (case-insensitive prefix; Python, Rust, TS/JS,
  Move, C/C++, Go, shell). **`where`** lists every place an identifier occurs in
  the code, one `path:line` per hit with the line's text: `def`, `import`, `ref`,
  then `text` (inside a comment or a string literal). It matches exact case, or
  case-insensitively when nothing does; a qualified name (`a::b`, `A.b`) looks up
  its last part. A scanner per language tells code from comments and strings
  (nested TS templates, regex literals, Rust/C++ raw strings, Rust lifetimes,
  shell heredocs and double quotes); template and f-string interpolations are
  code. A language's own reserved words (Move's `key`, Go's `map`, Rust's `type`)
  and one-letter names are not stored in that language's files, and `where` says
  so when you ask for one. In comments/strings only identifier-shaped words
  (snake_case, camelCase, with a digit) are stored — a plain word like `place` in
  a comment is `repo q`'s job. The first 200 hits print in full and the rest
  collapse to a count per file (`--limit N`, `0` = all; `--json` is uncapped). A
  `*` after `path:line` marks a file with uncommitted edits (lines are HEAD's).
  Matching is by name: a method declared inside a TS class or a C++ class body is
  a `ref`, not a `def`, and two unrelated symbols sharing a name list together.
  **`affected`** lists the test files a change reaches: it walks importers back
  from the changed files (Python `import`/`from`, absolute from the importer's
  ancestor dirs or relative; TS/JS relative imports with `.js`→`.ts`, and
  workspace packages by `package.json` name and `exports`, nearest copy first;
  C/C++ `#include "…"`; shell `source`/`.`) and stops at a test (test_x.py,
  x_test.go, x.test.ts, x.spec.tsx, anything under tests/, test/, __tests__/,
  e2e/). Rust and Move go by package: a change inside a Cargo.toml / Move.toml
  package reaches it and every package depending on it by `path =` / `local =`,
  and the tests inside them. Each hit names the changed file it comes from and the
  hops. The default change set is the uncommitted edits plus untracked files;
  `--base <ref>` adds the branch since its merge-base. Files given as arguments
  are relative to the current dir inside the repo and to the repo root from outside
  it (`--repo <name>` is then required); a path outside the repo is refused, never
  counted as reaching no test; `--stdin` lines are repo-relative, as `git
  diff --name-only` prints them; `--quiet` prints test paths only (pipe it to the
  runner). Not seen: a test that runs code as a subprocess or reads a file by a
  path string, and aliases the resolver does not know (tsconfig `paths`,
  PYTHONPATH), and an import added in an uncommitted edit (the graph is HEAD's).
  An `exports` target under an untracked `dist/` falls back to the same path
  under `src/`. Each changed file is walked on its own, so one that reaches a
  test only through another changed file still counts; a changed file no test
  reaches is listed.
  **`repo index`** builds or refreshes repo indexes (`--rebuild` also compacts the db).
  The default target is the repo you are in; outside one, every allowlisted repo
  (`--all`); `--repo <name>` picks one. The vault counts as outside: its `.quorum/`
  holds the vault index, not an opt-in. A repo is indexed only if it is on the
  vault's allowlist or has opted in with its own `.quorum/` directory — so inside
  an opted-in repo these work with no vault at all. The index covers the
  committed tree at HEAD (not uncommitted edits); a refresh re-reads only the
  blobs `git ls-tree` shows changed and the commits after the indexed head, and
  re-reads the history whole after a rewrite. Vendored dirs (`third_party/`,
  `vendor/`, `node_modules/`, `dist/`, `build/`) are listed, not parsed.
  `.quorum/.gitignore` (`*`) keeps the repo clean. The index is keyed by its schema
  and a hash of the indexer's own source (`repo_index.py`, `repo_deps.py`), so after
  an update every checkout rebuilds on its next read — no `--rebuild` by hand.
- **`lint`** is a hygiene report (see `scripts/lint.py`): dangling wikilinks,
  ambiguous ones (a bare name shared by notes equally near the linker — write the
  folder), orphan notes (no link resolves to them), live notes without `summary:`, notes naming repo files that are
  gone, memory files missing from (or index rows pointing past) the MEMORY
  indexes, repo docs that point into the vault, repo docs naming files that are
  gone, notes whose `locked_in: <repo>/<path>` doc is missing, and frontmatter
  strict YAML rejects (a plain value holding `: `; a quoted value with text after
  its closing quote, or none). `--fix-safe` rewrites only links whose target
  matches exactly one note after normalising case, dashes and spaces, and quotes
  values an unquoted `: ` breaks. A repo's `docs/` holds what is locked and must read
  without the vault; the vault links to it (`locked_in:`), never the reverse.
- **`q`** also searches the allowlisted repos' `docs/` and root guides, listed
  after the vault hits (`--vault-only` skips them).
- **`curate`** lists the memory files no session (or subagent) Read, Edited or
  Wrote in the last N days (30), with the bytes of the `MEMORY*.md` rows that name
  them, and the total of rows naming only untouched files — in `MEMORY.md` (loaded
  by every session) and in the second-level indexes (loaded when read). Untouched
  is not stale: a memory can do its job through its one-line row. It moves
  nothing; the owner decides. The window is bounded by the transcripts on the
  host (Claude Code keeps about 30 days).
- **`hook`** is a Claude Code `UserPromptSubmit` hook. It reads the hook JSON on
  stdin and prints up to five note paths + summaries as `additionalContext`, only
  for what the operator's own words name (pasted text and harness messages do not
  count): a note as `Folder/NN` (`Notes/12`; a folder of several words also
  answers to its initials, `Daily Logs/3` as `DL/3`), and an active project from the
  vault's `06_Metadata/quorum-projects.json`, named as a whole word in the
  prompt's first 10 words (later is a passing mention) by its id, name or a
  folder's last part (folder `Partners/Acme` answers to `acme`), which brings that
  project's memory index (`MEMORY_<NAME>.md`) and its briefing notes. A note
  already injected in the session (per `hook.log`) is not repeated. Topic words
  alone inject nothing: on 530 real prompts, 2 % of word-matched notes were then
  read. It never blocks a prompt: any error exits 0 silently; `QUORUM_HOOK=off`
  disables it. Each call appends one line to `<vault>/.quorum/hook.log` (session,
  anchor count, hit paths — never the prompt). Install, in a project's
  `.claude/settings.json`: `"command": "quorum hook 2>/dev/null || true"`.
- **`hook off` / `on` / `status`** turn the hook off or on for every session in the
  vault (a flag file, `<vault>/.quorum/hook-off`); `QUORUM_HOOK=off claude` does
  it for one shell's sessions. While off, the hook injects nothing but still logs
  the call with `"mode":"off"`, so the report can compare.
- **`hook --report`** reads that log and the sessions' transcripts: prompts seen,
  injections, how many injected notes the session then Read, how many sessions
  ran a `quorum` lookup themselves, and per mode (on / off) the sessions, prompts
  and measured main-session context per turn — an A/B of the hook's cost.
  `--since <ISO8601>` (UTC) drops the log lines and lookups before it: the
  readout of a hook changed at that time.
- **`hook --replay`** puts the newest vault sessions' prompts (default 40) through
  today's matcher and scores each hit against the notes that turn (and its
  subagents) then Read; a note first committed after the prompt counts for
  neither side. It prints fired / useful prompts, precision and coverage;
  `--show N` lists the last N fired prompts with each hit marked.

## Radio

`quorum radio <project>` is a short spoken recap of **one project's today** for
its owner, run by hand (some projects get no work on a given day). The listener
is the owner, so there is no screen or trust gate. It is told from the day's
**stories** (`quorum story`, below), never from git logs or note diffs.

- **The projects file** lives in the vault, `06_Metadata/quorum-projects.json`
  (so it syncs between hosts and the repo holds no vault paths). It maps each
  project to its briefing note(s), its vault folder(s), its concept note and its
  repos, plus `active` (an inactive project is refused and hidden, nothing
  deleted). Repos are found by name under `~/nonvis` or `~/projects`, whatever
  the index allowlist says; a project may list none. Radio Studio adds, edits and
  (de)activates projects: each path is checked, a repo must be one of the owner's
  own `github.com/nonvis` repos (from its remote URL) and joins the index
  allowlist, and each save commits exactly the files it wrote, by pathspec, then
  pushes (a failed push is reported).
- **Today only**: KST midnight → now. A range, a date, `--since` or `--until` is
  refused ("Today only"). When no Claude Code session touched the project today
  it refuses at $0: `nothing on <project> today`.
- **Stories first.** A recap checks the project's sessions (incremental and
  cheap: only what was written since the last check is sent; a story is made
  where there is none), then reads the stories as they stand.
- **One script, one call (#137).** After the stories, ONE structured-output
  call (the Agent tab's model, effort `medium`) turns all of today's stories for
  the project into the spoken script, in a fixed order: the **open** (the day's
  shape) → the day's **thread** in a few sentences (with several sessions, the
  main thread first) → **every decision of the owner's**, in his own words where
  a quote exists, each with what it led to → **Claude's own calls**, briefly →
  **what came out**, grouped (notes, commits and pushes, servers; no source
  code, no file-by-file list) → **what is waiting on the owner** (the open items)
  → a one-line **sign-off**. Plain spoken English; no hand-overs, no questions
  to other voices, no talk about the show, no doubt raised; about 2–4 minutes
  for one session, longer only as a multi-session day needs. Each line comes
  back as `{section, text, refs}`, `refs` being the ids of the decisions (`D`),
  outputs (`O`) and open items (`W`) it covers.
- **The program, not the model,** keeps the shape: the sections in their order,
  one open line and one sign-off (its own when the model gave none), the day's
  thread from the stories' big pictures when the model gave none, ids never read
  aloud, and a sentence that hands over ("let's hear from"), addresses a voice
  or says something is not proven dropped before air. **Coverage is code's:**
  any decision of the owner's that no decision line cites, and any open item no
  waiting line cites, gets its own line in its section, read verbatim (the
  decision with his quote; "Still open: …"); `script.md` marks those lines.
- **`radio/cast.json`** (tracked) is the cast, the same for every project. Each
  section has its voice, assigned by code: the open and the sign-off → **Host**,
  the thread → **Chronicler**, the owner's decisions and Claude's calls →
  **Architect**, what came out → **Builder**, what is waiting → **Operator**. The
  Verifier, Product, the Historian and the Cartographer have no section and sit
  out (they keep their voices). Each voice is bound to **one Kokoro voice and
  one stereo position for its lifetime**; `radio/voices.lock` records every voice
  ever held, and the loader refuses a duplicate voice, a voice outside Kokoro's
  English presets, a changed voice for a locked id, and a retired id's voice for
  a new one. Only an owner override changes a voice: an entry in the lock's
  `overrides` naming the id, the voice it replaces and the ruling that made it
  (`QR-n`); the replaced voice stays reserved. A cast edit without one fails.
- **The model** is the Anthropic Messages API on Quorum's own key (below);
  `--fake` uses model_api's fake with a deterministic script of every section
  ($0, no key read). If the call fails nothing is kept. The episode's spend
  line is `recap 1 call $x + story checks n call(s) $y`, from each reply's
  `usage` at list rates.
- **The store.** Every episode goes to the per-host store
  `.quorum/radio/<id>/` in this checkout (`QUORUM_RADIO_STORE` overrides; never
  tracked): `meta.json`, `script.json` (the lines — each with its section as
  `kind`, its speaker, its `refs` and their `sources` — and the audio timings),
  `script.md` (the export: the window, the voices by section, the script by
  section with what each line covers, the program log, the call and the spend
  line) and `audio.mp3` (`--no-voice` skips it). The id is
  `YYYYMMDD-HHMMSS-<kind>-<project>` (KST). A new episode is unkept; an unkept
  one is deleted 7 days after it was made, swept whenever the store is listed (no
  timer). Keep makes it permanent; delete is immediate. Nothing goes to the
  vault: the script is exported by hand. `--events` prints one JSON object per
  line (`started`, `line`, `log`, `status`, `done` or `error`) for the web.
  Episodes made before #137 (the desk panel: questions, answers, the Verifier's
  verdicts, withdrawals) still play and display.
- **Roles.** A recap reads one role file: the host's, `radio/roles/host.md`, and
  only its `## Recap` section, appended to the call's instructions as the owner's
  style guide. The other role files describe their voices on the Roles page and
  are not read by a recap.
- **The tuning loop.** In Radio Studio, 👍 / 👎 (with a note) on a recap line is
  kept with the episode (`feedback.json`); the **Roles** page shows each role file
  beside the votes against it, and Save commits the file to this repo. A vote on
  any line of a one-call script lands on the host's page (the one role that
  shapes it); an older episode's votes stay with their speakers.
- **Timings.** Every `--events` line carries `t` (seconds since the start), and
  the episode's meta keeps its phase times (`stories`, `script`, `voice`, `total`).

Brainstorm (one question put to a room of specialties) was removed on
2026-11-28; git history keeps it. The desk panel (each specialty answering one
question from its own slice, the Verifier's evidence reads, the Operator's
invite and its joining on a break) was removed on 2026-11-28 (#137) for the one
script.

## Story

`quorum story <project>` tells an active project's today from its Claude Code
sessions, for an owner who wants the high-level view, not the code.

- **A session** is a main transcript `~/.claude/projects/*/<id>.jsonl` (not a
  subagent's) with a record today in it or in one of its subagents' files (a
  parent quiet since yesterday whose subagent still writes is today's, from that
  subagent's first record of the day), not run from `~/.cache/quorum`. It
  belongs to a project when its working directory is inside one of the
  project's repos (a worktree counts as its repo), or today it wrote a file
  (Write / Edit / NotebookEdit, or `git add`) under the project's repos or vault
  folders. A vault session that touched two projects shows under both: one story.
- **Its subagents' writes are its own.** A session's subagent transcripts
  (`<id>/subagents/*.jsonl`) are scanned, from a byte offset of their own and in
  the same per-file cache, for what they wrote: the paths (so a session whose
  subagent wrote under a project belongs to it, and those notes' added lines go
  into the check), their commits and pushes (listed under the parent, one item
  per commit, push repo or note). A subagent's prompts, replies and tool output
  are never sent; its report, in the parent's transcript, is. A session is live
  while it or one of its subagents was written to in the last 10 minutes, and a
  subagent's unread bytes count as the session's pending part.
- **Three parts**: the **big picture** (two or three plain sentences, and what it
  is doing now when it is live), the **decisions** (who decided: the owner,
  quoted verbatim from his prompt — a quote not found there is dropped — or
  Claude on its own) and **what came out**, found by code, not the model: notes
  in the vault the session wrote (that exist now), `git commit -m` subjects (with the sha
  read off the output), `git push`, servers started. The model writes a line
  for every note the session wrote: what the session changed in it (for a new
  note, what it is). Without one, only a note the session made (absent at the
  vault commit before its day began) is told by its summary; an edited note
  reads "Updated: <title>", never its older summary. Housekeeping notes — a
  title with "Note Map" or "Repo Catalog", or a summary starting
  "Auto-generated" — are neither sent nor listed. For other items the model
  writes a line only when the title would not say what it is.
- **Incremental.** Each check reads the session file from where the last check
  stopped and sends the story so far plus only the new part, condensed: the
  owner's prompts (system reminders, hook and command output dropped), Claude's
  replies, each tool as its name and short arguments, a tool's output as its first
  200 characters (a subagent's report up to 1,500). The second input is the notes in the
  vault the session wrote: title, summary and only the lines added since the last
  check (the first check diffs from the vault commit before the session's day
  began; later ones against the text kept at the last check), bounded per note
  and per check. No repo history, no source. Nothing new → no call, $0. A long
  first part is cut into chunks of about 40K tokens, one call each, in order. A
  file shorter than where the last check stopped, or another record there,
  rebuilds from today's start. One structured-output call per chunk (effort
  `low`); new decisions are appended, earlier ones never rewritten.
- **State** per session and KST day lives in the store,
  `.quorum/radio/stories/<YYYY-MM-DD>/<id>.json` (where it stopped, the story,
  the note snapshots, each check's cost, and the projects the session belonged to
  that day). A session's first check of a new day first **finishes its previous
  day**: one check, by the same rules (nothing new → no call), over exactly what
  was written after that day's last check and before its midnight (its
  subagents' records of that day too), told into that day's file; a git or
  server call made before midnight whose result lands within the hour after is
  told on the day of the call. Then the new day starts a new file at its first
  record. A full refresh also finishes yesterday's sessions that stopped before
  midnight. After that a past day is never written again. Stories are kept **14 days by the day in their
  path** (`radio_store.STORY_KEEP_DAYS`; recaps keep their 7). A flat
  `stories/<id>.json` kept before this layout moves into its day's folder on first
  load, its projects worked out once by the rule above for that day.
  `--refresh` checks first; without it `quorum story <project>` is a $0 read.
- **The numbers.** `quorum story` with no project prints, for each active project, the days with
  a story among the 14 kept and the last one; the same over any project, with the days since the
  last story; and this month's spend against the cap. $0: it writes nothing and sweeps nothing. A
  story kept without its projects counts for any project only.
- **The page.** Radio Studio's Story draws a project's day on one screen from what the stories
  already store ($0, no call): a tile per active project with its 14 kept days and today's sessions,
  a band of counts, and one row per session with its lane on the day's time axis (above the line who
  decided, below it what came out). A click opens the session: right now and what is still open
  first, then every decision and output in the order it happened, commits folded into runs. A step
  back reads an earlier kept day from the store alone: read only, no transcript needed, no Refresh.
- **The headline and the route.** The same check also returns what the session is about in at most 8
  words, and its stages in order as at most 6 stops of at most 3 words, each done, now, todo or stuck.
  The program holds those limits whatever the model writes (a line it cuts does not end on a joining
  word), keeps one stop lit at most, and keeps what is stored when a check answers with neither. The row is titled by the headline and draws the route;
  a story told before this reads with neither and is titled by its big picture's first sentence.

## Trend

`quorum trend <project>` (Radio Studio's **Trend** tab) tells the last 7 days on a
project from the stories kept each day (`scripts/trend.py`):

- **The days ($0, code).** The 7 KST days, today included, oldest first; per day
  the sessions, the decisions (yours and Claude's), what came out (notes, commits,
  pushes, servers, each counted once a day), the big pictures and the open items.
  A day with no story kept is a gap and is said as one, never filled in.
- **Tell the week** is ONE call (the Agent's model, effort `medium`,
  schema-constrained) over the days' stories condensed — the big pictures, your
  decisions with your words, Claude's calls briefly, what came out as counts and
  note titles, the open items — bounded to ~40K tokens (note titles are trimmed
  first, then Claude's calls). It returns an overview, the threads across the
  days, what built on earlier decisions, what finished, what is still open (since
  which day) and where the work is heading; code drops any day outside the window.
  About a cent or two.
- **Kept** in `.quorum/radio/trends/<project>.json` under the sha256 of what was
  sent: a press with nothing new returns it at $0; a new or changed story (or the
  window moving on) makes it stale until told again. Under the cap.

## Terms

A story's ids (P3, D17, QR-2, #12, Notes/34 …) are looked up **per project**, when
the owner asks (`scripts/terms.py`; Story's **Look up a term**, or `quorum terms
lookup <project> <term>`):

- **Lookup ($0, code).** The vault index's search, bounded to the project's vault
  folders, hands over the notes that use the term (a bounded scan of those folders
  when the index shows no definition). A definition site is found by its shape,
  strongest first: a table row whose first cell starts with the bold term
  (`| **P3 · The first walk** |`), a note title that starts with it
  (`P3 Design — …`), a heading that starts with it (`## D17 · …`), a bold
  `**term**` then `—`, `:` or `·`, and last a row whose first cell is the bare id
  (`| C4 | … |`); ties go to the newest note. The name is the text after the term
  there. The answer is the name, the note, section and line, the passage itself
  (the row, the heading's section, the title note's summary) and the newest notes
  that use it; not defined → the notes that use it most. A folder ref (`Notes/34`)
  is that note. An id matches as a whole token, by case (P3 is not p3, nor inside
  P30 or MP3).
- **The list** is state the owner made: `.quorum/radio/terms/<project>.json`
  (add re-runs the lookup; remove drops the term and its explanation; no sweep).
  Story marks each listed term wherever the project's stories use it; a click
  opens its card.
- **Simple / More detail** is ONE call (effort `low`, schema `{simple, detailed,
  related}`) over the passage and the three newest uses, kept in the term's entry
  under the sha256 of what it read: remade only when that changes. Under the cap.

## The model and the key

`scripts/model_api.py` (stdlib, `urllib`) is Radio and Story's one door to a model:
the Anthropic Messages API on **Quorum's own key**, `~/.config/quorum/anthropic.key`
(0600 in a 0700 folder; `QUORUM_CONFIG_DIR` overrides), never another app's. The
key is never returned, logged or printed; Radio Studio shows its last 4. Calls
send no sampling knobs, ask for JSON by schema where the code parses it, and on
Sonnet 5.5, Opus 5.5 and Fable models enable the server-side refusal fallback; a
final refusal is an error. Retries: 429 / 5xx / 529, twice, honouring
`retry-after`. **The cap** is a fixed $40 a month (#141), a hard stop before a
request leaves: the month's spend plus the request's worst case (its bytes counted as
input tokens, `max_tokens` as output, at list rates) must fit, or nothing is
sent. Actual costs from each reply's `usage` go to
`~/.config/quorum/anthropic-spend.json`. Rates come from `spend_readout`'s table
(one rate table in the repo). `quorum overnight` is different: an agent session
with tools, it keeps the `claude` CLI.

The stdlib core never imports radio, story, terms, trend or the model door: the CLI runs
them as subprocesses, and the TTS lives in the sidecar.

## Radio Studio

`quorum web start` builds the app when its sources changed (`npm ci` when the
lockfile did), starts `scripts/radio_web.py` detached on
`http://127.0.0.1:4747` (pid + log in `.quorum/web/`) and opens the browser;
`quorum web stop` stops it; `status`, `logs [-f]`; `quorum web dev` runs Vite
with hot reload on 5173 in front of the API. `--fake` runs the fake model and
voice. It is never a login item and never restarts itself.

- **The API** (`scripts/radio_web.py`, stdlib) serves the built app and
  `/api/…`: episodes (list, script, `script.md` export, audio with HTTP Range,
  keep, delete, feedback), stories (`GET /api/stories?project=`, a $0 read, with `&day=` an
  earlier kept day from the store alone; `GET /api/stories/overview`, each active project's 14 kept
  days and today's sessions, $0; `POST /api/stories/refresh` runs `story.py refresh … --events`), recaps
  (`POST /api/generate` runs `radio.py … --events`; one job at a time across
  both, relayed over SSE; cancel deletes a partial episode), the agent (`GET /
  PUT /api/agent`, `POST /api/agent/check` lists the key's models with no
  tokens, `DELETE /api/agent/key`; the key is never returned), projects (list,
  check, add, edit, (de)activate), roles and terms (`GET /api/terms?project=`,
  `POST /api/terms/lookup` ($0, adds nothing), `POST /api/terms` (add),
  `POST /api/terms/explain` (one short call, synchronous; 402 at the cap),
  `DELETE /api/terms/<project>/<term>`) and the trend (`GET /api/trend?project=`,
  $0; `POST /api/trend` tells the week, synchronous, $0 when nothing changed, 402
  at the cap). It binds 127.0.0.1 only and refuses
  a foreign `Host` or `Origin` (the Vite dev origin is allowed).
- **The app** (`radio-web/`, Vite + React + TypeScript, Tailwind, Radix
  primitives, TanStack Query; exact pins, `package-lock.json` tracked,
  `node_modules/` and `dist/` not): **Listen**, **Story**, **Trend**, **Recap**,
  **Projects**, **Roles** and **Agent**. One player plays across views (space,
  ←/→). `npm test` runs its unit tests.

The vault defaults to `~/nonvis/second-brain` (`QUORUM_VAULT` overrides); its
memory directory is Claude Code's for that path (`QUORUM_MEMORY` overrides). The
index lives at `<vault>/.quorum/index.db` and is never tracked. Each refresh stats
every markdown file and re-reads only those whose mtime or size changed, so the
index can't be stale when it is read and nothing has to be scheduled.

## Overnight

One night of vault work for one project, started by the owner on the evening of a
day spent on it (`scripts/overnight.py`; `quorum overnight <project>`).

- **The night is a note in the vault**, the overnight run prompt, named by the projects
  file (`06_Metadata/quorum-projects.json` → `overnight.run_prompt`): walls, lanes,
  the morning report's shape, and one `## Project: <id>` appendix per project with
  that project's own walls and gap sources. A project without an appendix has no
  night (`quorum overnight` refuses and names the heading to write).
- **The verb only starts it:** ONE `claude -p` session (Opus, `--session-id` chosen
  here) run from the vault's own cwd, so the vault's CLAUDE.md, hooks, allow rules
  and memory apply exactly as in a session opened by hand. The prompt names the
  note, the appendix, the start time, the session id and the night's scratch — nothing
  else. Tools the night may use are allowed up front (read, search, write, commit by
  pathspec, `quorum` lookups, the web, subagents, `git -C <path> …` read verbs by the
  exact path of the vault and the project's repos); hosts, deployments, cloud CLIs and repo
  working-tree moves are denied at the tool level (`DENIED`) on top of the note's
  walls. `Write` / `Edit` reach the vault and the night's scratch only, by path.
  Every Bash command runs in Claude Code's sandbox (`--settings`, `sandbox_settings`:
  bubblewrap + socat on Linux, Seatbelt on macOS): it writes only to the vault, the
  scratch and each allowlisted repo's `.quorum/`, `/tmp` is read-only (`$TMPDIR` works),
  HTTP(S) goes out through the sandbox's proxy to any domain, and no other socket
  opens, so a `python3` script cannot `ssh`. `git push` / `git pull` run outside it.
  Without the sandbox the night does not start (`make doctor` checks it). Settings load from `project` only: neither a host's `.claude/settings.local.json`
  nor the user's `~/.claude/settings.json` allows reach the night, so `ALLOWED` is the
  whole list; the effort is passed as `--effort xhigh`. `--max-budget-usd 60`,
  killed after 3 h.
- **What it writes:** the session writes drafts to `00_Inbox/` and one morning
  report to `Action Queue/` and commits exactly those. The verb keeps a per-host
  record in `.quorum/overnight/<project>/<YYYY-MM-DD>.json` (session id, start/end,
  status, cost, the drafts and report it saw written, the spend line), and makes the
  night's scratch beside it (`<YYYY-MM-DD>-scratch/`, the session's one `--add-dir`:
  walls.md and a subdir per lane), removed after a done night and kept after a failed
  one for the rerun. One night
  per project per KST day: a done night refuses a second run; a failed or timed-out
  one may be rerun. `--dry-run` prints the command and the prompt and starts nothing.
- **The morning** is a session the owner opens ("check the morning report"): it
  applies the Keep / Discard ticks and appends one row per draft to the vault's
  overnight ledger note (`overnight.ledger`). **`quorum overnight score [project]`**
  reads that ledger ($0): kept ÷ drafted per project and lane, and under it the cited
  score. For the kept notes of nights at least 7 days old (KST), per project: how many a
  note links to (`cited`), and how many a note other than the project's briefing,
  `NN - Roadmap*` and `NN - Decision*` does (`beyond`: the morning step writes those
  links itself). The backlinks are the vault index's, as `quorum links` prints them; a
  note in the same `Research/` folder, `Action Queue/`, `00_Inbox/`, the run prompt, the
  ledger and a Note Map never count. An uncited note is listed by name, and a Landed
  number with no file under the project's `Research/` is listed as `missing`.
- **Nothing schedules it.** No timer, login item or idle trigger; a mention of the
  note, an injected copy or a briefing row naming it is never a start — the note's
  own first line says so.
- **A second host** needs only `git pull` here (the verb; `make doctor` says
  "claude on PATH (radio, overnight)") and a pull of the vault (the note,
  the projects file's `overnight` key, the allow rules). The record
  `.quorum/overnight/` is per host, so `quorum overnight list` shows that host's
  nights only; run a project's night on one host per evening. Claude Code's
  memory directory is per host too — the owner's memory rows about the overnight
  live outside this repo and are copied by hand.

## Setup

```bash
make install   # ~/.local/bin/quorum -> scripts/quorum_cli.py, plus three skills into ~/.claude/skills
make doctor    # read-only check
make test      # every scripts/*_test.py
```

The three skills linked into `~/.claude/skills` (`sui-dev-skills`,
`move-code-quality`, `cpp-code-quality`) live under `templates/skills/`.

## Layout

```
scripts/quorum_cli.py      the `quorum` command
scripts/spend_readout.py   spend (and its tests)
scripts/vault_index.py     the vault index (and its tests)
scripts/repo_index.py      the per-repo index (and its tests)
scripts/lint.py            quorum lint (and its tests)
scripts/curate.py          quorum curate (and its tests)
scripts/radio.py           quorum radio: today's inputs from the stories, the one-call script, its voices and coverage, the export, the voice job (and its tests)
scripts/story.py           quorum story: today's sessions of a project, incremental checks, the story (and its tests)
scripts/terms.py           quorum terms: a project's ids looked up in its own notes, the list, the cached explain (and its tests)
scripts/trend.py           quorum trend: a project's last 7 days from the kept stories, the one cached call (and its tests)
scripts/model_api.py       the Anthropic Messages API on Quorum's own key: the cap, the ledger, the fake (and its tests)
scripts/radio_store.py     the per-host episode store (and its tests)
scripts/radio_projects.py  the vault's projects file: load, check, add, edit, (de)activate (and its tests)
scripts/radio_web.py       Radio Studio's API (and its tests); scripts/web_ctl.py = quorum web
radio/cast.json            the cast: each voice's bound Kokoro voice + pan and what it reads on air; radio/voices.lock
radio/roles/<id>.md        each specialty's tuned role; a recap reads only host.md's ## Recap (its style guide)
radio-voice/               the Node voice sidecar (Kokoro + ffmpeg)
radio-web/                 Radio Studio, the React app
scripts/install.sh, doctor.sh
templates/skills/          the three linked skills
```
