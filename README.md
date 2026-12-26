# Quorum

Deterministic, local tooling around a Claude Code workspace. Python standard
library only; no build step. A model is called by `quorum story --refresh`,
`quorum trend --tell`, a term's explanation in Radio Studio and `quorum overnight`
(below); everything else is $0. Radio Studio (`quorum web start`) is the one web front: a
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
quorum story                     # no project: what stops a call, days with a story per project, the month's spend ($0)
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

## The projects and the store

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
- **The store** is per host, `.quorum/radio/` in this checkout
  (`QUORUM_RADIO_STORE` overrides; never tracked): `stories/`, `terms/` and
  `trends/` (below).

The spoken recap (`quorum radio`: one project's day written as a script and read
by a cast of voices, with its Listen, Recap and Roles tabs) was removed with #143,
as Brainstorm was with #132; git history keeps both.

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
  quoted verbatim from his prompt — a quote not found there is dropped, and the
  decision sits at the prompt its words came from — or Claude on its own; the model
  names the minute of the line each was taken on, and code gives it that record's time,
  or the time of the last record read when no record of the part has that minute; of several
  prompts with the same words, a "yes" said twice, it is the one at or before that minute) and
  **what came out**, found by code, not the model: notes
  in the vault the session wrote (that exist now: one that is gone at a later
  check leaves the list), `git commit -m` subjects (with the sha
  read off the output), `git push`, servers started. The model writes a line
  for every note the session wrote: what the session changed in it (for a new
  note, what it is). Without one, only a note the session made (absent at the
  vault commit before its day began, and made by its own Write or command, not by
  another session's) is told by its summary; an edited note
  reads "Updated: <title>", never its older summary. Housekeeping notes — a
  title with "Note Map" or "Repo Catalog", or a summary starting
  "Auto-generated" — are neither sent nor listed. For other items the model
  writes a line only when the title would not say what it is.
- **Incremental.** Each check reads the session file from where the last check
  stopped and sends the story so far plus only the new part, condensed:
  - the owner's **prompts**, up to 20,000 characters (system reminders, hook and
    command output dropped), also the ones he types while Claude is working and his
    answers when Claude asks him with the question tool, each marked as what it is.
    A compaction summary is Claude Code's text, not his: it is not sent;
  - **Claude's replies**, up to 1,500 characters, 8,000 when the reply ends its turn;
  - each **tool** as its name and short arguments and its output's first 200
    characters, the calls a REPL script makes included (the script itself is its
    description);
  - a **subagent's report** up to 1,500 characters, however it arrives: as the call's
    result, as a message or in a task notice. Another session's message is read the
    same way when it starts a turn, and not sent when it lands while Claude works.

  The second input is the notes in the vault the session wrote: title, summary and
  only the **lines the session itself added** since the last check, read from the
  patches of its own Writes and Edits (a line it changed is marked as changed, never
  with what it was). A note it changed only with a command has no patch: it is diffed
  (at first from the vault commit before the session's day began, later against the
  text kept at the last check) and the model is told that some of the lines may be
  another session's. Both are bounded per note and per check. The first words of
  a day go with one line saying when the session began, if that was before today, and with
  where it stood at the end of its last kept day that has words: its headline, big picture,
  what it was doing and its open items, at most 16 and about 2,000 characters in all. An item
  open then stays on the list until the new part closes it; that day's decisions are not sent
  and not told again. A check also names the notes that came out before and are gone from
  the vault (their paths only). No repo history, no source. The Agent tab names every one of
  these kinds to the owner (`SENT_LINE` in `scripts/radio_web.py`: with the transcript's
  kinds, the story so far, a note's title and summary, another session's message that starts
  a turn, where an earlier day's story stood, the gone notes' names and what the day's telling reads), and a test holds a
  session's lines, the day's lines and each kind to that sentence. Nothing new → no call, $0. A long
  first part is cut into chunks of about 68K tokens, one call each, in order. A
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
  record. A full refresh also finishes the sessions that stopped before midnight, yesterday's and
  those of the day whose telling stands in for today. After that a past day's stories are never
  written again. Stories are kept **14 days by the day in their
  path** (`radio_store.STORY_KEEP_DAYS`). A flat
  `stories/<id>.json` kept before this layout moves into its day's folder on first
  load, its projects worked out once by the rule above for that day. A kept file that cannot be read
  (cut short, not JSON) is said on the page and never written over: the next check that tells the
  session moves it to `<id>.json.unreadable` beside the new one; a finished day's stays where it is.
  `--refresh` checks first; without it `quorum story <project>` is a $0 read.
- **A day no check saw.** A session that worked on a day when nobody pressed Refresh is told that day at its next check,
  before today's part: each kept day after its latest kept story on which it has a record, or yesterday alone when it has
  none, oldest first, from that day's records only and into that day's file, with the projects it worked on that day and
  where it stood before. It is looked for once a day (a mark in the day's state), and a story of today that has words
  already is left as it is. A day with nothing to tell gets no call and no file, nor does one that was of no project. One that
  fails is said, does not hold today back, and is asked for again at the next check, with the days after it, on later days too,
  until it is told or past the days kept. At the third press whose answer could not be kept, it is given up: that error says so, no
  other call is made for it, what landed of it is kept, and the days after it go on. A press that got no answer is no try: no
  network, a time-out, a broken connection, 429, 529 or 5xx, and no key, a refused key or the cap. A full
  Refresh finds the sessions that stopped on such a day too, for the earlier days it finishes sessions of, and asks for the days
  still owed of any: from the transcripts written since, $0, and each read once for a day. What is known of the days that are over
  is in `.quorum/radio/stories/.days.json`: what a transcript holds of each, which are owed and how often they were tried. Such
  a day is then told in words again (*The morning after*, below).
- **The numbers.** `quorum story` with no project prints first, when something stops every call, one
  line that says what and what to do (no key, a refused key and since when, the cap, a spend ledger
  that cannot be read); then, for each active project, the days with
  a story among the 14 kept and the last one; the same over any project, with the days since the
  last story; and this month's spend against the cap. $0: it writes nothing and sweeps nothing. A
  story kept without its projects counts for any project only.
- **The project's day in words.** After its sessions' checks, a project's Refresh (the page's top one, or
  `quorum story <project> --refresh`) tells the day once: what is going on (at most 60 words), what waits on the
  owner (at most 5 items) and where the work can head next (at most 4), so he can decide where to go; Trend looks
  back, this looks forward. ONE call (the Agent's model, effort `low`, schema-constrained, up to 4,000 tokens) over the
  stories alone, at most about 4,000 tokens (5,000 with the rules): for each of today's sessions with words its headline, big picture, what
  it is doing, route, decisions and who took them, open items and the counts of what came out (one that has only its line
  from an earlier day is given as that), and the last telling kept before today, however many days back. A long day drops
  Claude's earlier decisions first, whole lines at a time, chosen by the stories' words alone: three sessions with sixteen open
  items each still send their routes and the owner's decisions. No transcript, no quote, no note text, nor whether a session is
  live (one gone quiet is no story that changed); the Agent tab's sentence names it.
  Every item names the lines it rests on (`S1.open.3`, `S2.now`): code drops one that names a line the input does not
  hold, as it drops a quote no prompt holds. Each item of the last telling is sent with the session it is from. One that today's
  stories do not close can be kept (`Y.waiting.2`): code gives it back as it was, in its list, with the lines it rested on then and
  the day it was first told, which the page shows (*since Fri 16 Oct*), after today's own items. Only one whose session has nothing
  told today, and whose lines (their words, wherever in the list they now are) are still in the latest kept story of that session,
  whichever project it went on for, is offered: what a session told today still has open is today's item, and what it closed since is
  gone. One that a telling of the same day has let go is not offered again that day. Today's item on the same open line takes the
  earlier one's place and keeps its first day, and so does one that says the same matter in other words and names the earlier one
  beside its line of today: a matter is one item, said once. An item that only asks for this project's day or week to be told is
  left out, here and in Trend's week: the telling is that.
- **The morning after.** Work done after a day's last telling is told at the day it belongs to, never as today's. A full Refresh
  first finishes the sessions that stopped before midnight, checks today's, then tells again (or for the first time) each earlier
  day of the days kept whose words are not the ones last told: one with a telling that read other words, or did not read a session
  that has some, whichever press changed them (a session's own Refresh, or one the cap stopped, tells no day); one with no telling
  that had a story told late (*A day no check saw*); one those checks finished a session of; and the latest day with
  stories and no telling after the one that stands in for today. Oldest first, one call each, then today, which goes on from
  them. That last one is a day only a session's own Refresh or another project's finished; one a press at most, never once today is
  told, and other days no one told stay as they are. A day that cannot be told is said and does not hold today's back; it is asked
  for again at later presses, while it stands in for today and else until three were answered, then only when a story of it changes. With no session today the page's Refresh is on
  when a story of the day it stands on changed since, a session of it was left with something no check has read, or a day was told by
  no one, and the page says which; one press finishes and tells that day, and the next is $0. To know that costs no call and little reading: the offset and
  the file's size for most sessions, and two records of a transcript that grew since with no later kept story. The page does not
  look for a session no check saw that day: with no session today and nothing else to tell its Refresh stays off, and
  `quorum story <project> --refresh` is what finds it.
- **One project at a time.** A session can work on several projects, for they share the vault, and its one story is in each
  one's day and week. So what is sent, for the day and for Trend's week, says which project it is (name, vault folders, repos) and
  names the other projects a session worked on, on that day or on its kept days before; what came out is counted for this
  project (a note under its folders; a commit, a push or a server in its repos, a server and an unnamed commit by where the
  session works) apart from the rest; and the rule is to leave out
  every line about another project, and to keep one whose project is not clear out of the lists.
- **The day's telling is kept** in `.quorum/radio/stories/<YYYY-MM-DD>/day/<project>.json`, so it goes with its day, with the
  earlier items it let go and the sha256 of the words it was given of each session: headline, big picture, what it is doing, route, decisions and open items
  (of a session with nothing told today, what its line gives). The day is told again exactly when a session's words are not the
  ones the newest kept telling that read it was given, or no telling has read it, which is when the page says that a story
  changed since, of a telling that stands in for today too: a story of today, or one of the day it tells. So how much came out, where else a session worked and whether it is
  live decide nothing: a commit alone, a session gone quiet or one that only reads a file is $0, and a day of earlier lines the
  last telling has read leaves it standing. No session with words → no call. One session's Refresh does not tell the
  day; the telling then says that a story changed since. A
  refused key or the cap stops it in a check's words, and a telling that fails leaves the kept one as it was; a session that
  could not be checked does not hold it back. A file that cannot be read, or is not in the shape a telling is kept in, is said, and set beside as `.unreadable` when the
  day is told again.
- **The page.** Radio Studio's Story draws a project's day at a glance from what the stories
  already store ($0, no call): a tile per active project with its 14 kept days and today's sessions,
  the day in words (each item names its session, and a click opens that row; until today is told, the last one kept, with its
  day), a band of counts, and one row per session with its lane on the day's time axis (above the line who
  decided, below it what came out). A click opens the session: right now and what is still open
  first, then every decision and output in the order it happened, commits folded into runs. A step
  back reads an earlier kept day, its telling with it, from the store alone: read only, no transcript needed, no Refresh.
- **A session that began before today keeps its line.** While today's story of it has no words (not checked yet, or
  tools alone since midnight), its row and the readout carry where it stood on the latest kept day that has them: the
  headline, the big picture and the open items, marked with that day, and the band counts what it left open. Read from
  the earlier day's file: no call, nothing written; gone once today's story has words of its own. An earlier kept day reads such
  a session the same way, as it stood on the day before it.
- **The headline and the route.** The same check also returns what the session is about in at most 8
  words, and its stages in order as at most 6 stops of at most 3 words, each done, now, todo or stuck.
  The program holds those limits whatever the model writes (a line it cuts does not end on a joining
  word), keeps one stop lit at most, and keeps what is stored when a check answers with neither. The row is titled by the headline and draws the route;
  a story told before this reads with neither and is titled by its big picture's first sentence.
  Each check's record also keeps three counts of the answer as the model wrote it, before that cut
  (`answered`: the headline's words, the route's stops, the longest stop's words). Nothing reads them
  yet: they say whether a route's early stages were dropped by the model or by the limit. A check
  that made no call records none.

## Trend

`quorum trend <project>` (Radio Studio's **Trend** tab) tells the last 7 days on a
project from the stories kept each day (`scripts/trend.py`):

- **The days ($0, code).** The 7 KST days, today included, oldest first; per day
  the sessions, the decisions (yours and Claude's), what came out (notes, commits,
  pushes, servers, each counted once a day), the big pictures and the open items.
  A day with no story kept is a gap and is said as one, never filled in.
- **Tell the week** is ONE call (the Agent's model, effort `medium`,
  schema-constrained) over the days' stories condensed — the big pictures, your
  decisions with your words, Claude's calls briefly, what came out as counts (this
  project's apart from the rest) and this project's note titles, the open items, a line from
  a session that also worked on other projects marked as shared — bounded to ~40K tokens (note titles are trimmed
  first, then Claude's calls). It returns an overview, the threads across the
  days, what built on earlier decisions, what finished (on which day), what is still
  open (since which day), each on its thread when it belongs to one, and where the work
  is heading; code drops any day outside the window and any thread that is not there.
  About a cent or two.
- **Kept** in `.quorum/radio/trends/<project>.json` under the sha256 of what was
  sent: a press with nothing new returns it at $0; a new or changed story (or the
  window moving on) makes it stale until told again. Under the cap. A told week that cannot be
  read, and how many of the days' stories cannot, is said above the week; telling it again moves the
  broken file to `<project>.json.unreadable`.
- **The page is the week in words over its picture.** What the week was and, smaller, where it is heading are read
  first, without a press; one longer than 130 or 50 words is cut there and `Read the rest` opens it in place. The
  picture under them is the evidence: seven day columns with each day's sessions, whose decisions and what came
  out (told or not, $0; a day opens on Story), and under them, once told, each thread as a lane over its days, what
  was built on an earlier decision as a dashed link, each open item from its day to today with its age, and what
  finished. A finished item that names its thread and its day is a tick on that lane, and an open one sits under its
  thread; in a trend told before they did, both keep their own lists. A week with more than one screen or 420 words
  keeps its words whole and the oldest open items of its longest lists, and folds the rest into a `+N more open` that
  opens them in place; one still too tall folds what was built on and what finished the same way.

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
  opens its card. A list that cannot be read is said in the dialog, and the next add moves it to
  `<project>.json.unreadable` beside the new one.
- **Simple / More detail** is ONE call (effort `low`, schema `{simple, detailed,
  related}`) over the passage and the three newest uses, kept in the term's entry
  under the sha256 of what it read: remade only when that changes. Under the cap.

## The model and the key

`scripts/model_api.py` (stdlib, `urllib`) is Radio Studio's one door to a model
(Story, Trend and Terms):
the Anthropic Messages API on **Quorum's own key**, `~/.config/quorum/anthropic.key`
(0600 in a 0700 folder; `QUORUM_CONFIG_DIR` overrides), never another app's. The
key is never returned, logged or printed; Radio Studio shows its last 4. Calls
send no sampling knobs, ask for JSON by schema where the code parses it, and on
Sonnet 5.6 and 5.5, Opus 5.6 and 5.5 and Fable models enable the server-side refusal fallback; a
final refusal is an error. A host with no model chosen on the Agent tab asks `claude-sonnet-5-6`.
A story check may answer in up to 6,000 tokens, the day's telling in up to 4,000 (a model's thinking counts toward the limit); an
answer cut at its limit, or one the API stops because it never fit the schema
(`schema_enforcement_failed`), is an error that says what it cost and is never read. Retries: 429 / 5xx / 529, twice, honouring
`retry-after`. **The cap** is a fixed $40 a month (#141), a hard stop before a
request leaves: the month's spend plus the request's worst case (its bytes counted as
input tokens, `max_tokens` as output, at list rates) must fit, or nothing is
sent. Actual costs from each reply's `usage` go to
`~/.config/quorum/anthropic-spend.json`; one that cannot be read whole is never taken for $0 nor
written over: no paid call leaves until it is repaired, and every tab and `quorum story` say so with
the least it still shows. **A call that fails** says what happened and the one thing to do. An answer cut
off, or of another shape than its schema, is an error: paid for, not kept, asked for again. A refused
key and a reached cap are remembered in `agent.json` until a call works, the key changes or the month
ends, so a page opened later says it; a refresh stops at the first of them. Rates come from `spend_readout`'s table
(one rate table in the repo). `quorum overnight` is different: an agent session
with tools, it keeps the `claude` CLI.

The stdlib core never imports story, terms, trend or the model door: the CLI runs
them as subprocesses.

## Radio Studio

`quorum web start` builds the app when its sources changed (`npm ci` when the
lockfile did), starts `scripts/radio_web.py` detached on
`http://127.0.0.1:4747` (pid + log in `.quorum/web/`) and opens the browser;
`quorum web stop` stops it; `status`, `logs [-f]`; `quorum web dev` runs Vite
with hot reload on 5173 in front of the API. `--fake` runs the fake
model. It is never a login item and never restarts itself.

- **The API** (`scripts/radio_web.py`, stdlib) serves the built app and
  `/api/…`: stories (`GET /api/stories?project=`, a $0 read, with `&day=` an
  earlier kept day from the store alone; `GET /api/stories/overview`, each active project's 14 kept
  days and today's sessions, $0; `POST /api/stories/refresh` runs
  `story.py refresh … --events` as a job: one at a time, relayed over SSE, cancellable), the agent (`GET /
  PUT /api/agent`, `POST /api/agent/check` lists the key's models with no
  tokens, `DELETE /api/agent/key`; the key is never returned), projects (list,
  check, add, edit, (de)activate), terms (`GET /api/terms?project=`,
  `POST /api/terms/lookup` ($0, adds nothing), `POST /api/terms` (add),
  `POST /api/terms/explain` (one short call, synchronous; 402 at the cap),
  `DELETE /api/terms/<project>/<term>`) and the trend (`GET /api/trend?project=`,
  $0; `POST /api/trend` tells the week, synchronous, $0 when nothing changed, 402
  at the cap). It binds 127.0.0.1 only and refuses
  a foreign `Host` or `Origin` (the Vite dev origin is allowed).
- **The app** (`radio-web/`, Vite + React + TypeScript, Tailwind, Radix
  primitives, TanStack Query; exact pins, `package-lock.json` tracked,
  `node_modules/` and `dist/` not): **Story**, **Trend**, **Projects** and
  **Agent**. It opens on Story, and so does an old link to a tab that was removed.
  `npm test` runs its unit tests.
- **When something fails**, one line over every tab says what stops the whole app and what to do: a refused
  key, the cap, a spend ledger that cannot be read (`stopped` in `GET /api/health`), or the studio's own
  server gone; the page comes back by itself when the server does.
- **The page walk** (`make web-walk`, after a change under `radio-web/src`; `make test` does not run it):
  `radio-web/walk.mjs` builds a SAMPLE day (`scripts/story_sample.py`: one project, seven told sessions,
  one begun the day before with no words today and one not told, one live, an earlier kept day, both days told in words) and the app into a scratch directory of its own, serves
  them with `radio_web.py --fake --dist <scratch>/dist` on a free port with the clock pinned, and drives
  headless Chrome at 1440×900 over its DevTools port (node 22 or later, no dependency), in light and
  in dark. It holds the bars the page was built to: the day at a glance (its telling, the band and at least the first six
  rows inside the window, nothing scrolled), at most 600 words before a click, the opened session's first boxes
  inside the window, the longest headline whole on the live row beside its news mark with no row taller
  than its lane makes it, one step back to an earlier day, with its own telling and no Refresh, the four tabs and a removed
  tab's link landing on Story, the Terms dialog, no console error, and his decisions' edge in his colour
  (a border takes the colour its own class asks for); and that the session begun the day before is titled by the
  headline it had, with its day, its open items in the band's count and, opened, all of it as it stood then. Two more hold
  the telling: every item whole and naming its session, each name's click opening that row in the window, an item kept from the
  day before saying since when, yesterday's
  with its day when today is not told (and a click on a session that is not on today's page opening it on its own day), a second
  press bringing an open row back, the telling there when the tiles' read fails, one
  line when neither is, nothing asked of a model; and the fullest telling that can be kept (60 words, nine items of 20) under the same
  two bars, each list folded on its own into a `+N more` that opens in place, and all that waits on the owner shown when
  nothing is next. A fifteenth has tellings two and three days back and none since, and today opens on the latest; a
  sixteenth, an earlier day on which a session only ran tools, titled by the line it had before it, in its row and in that
  day's telling; a seventeenth, five long items waiting and four next, at least two of what is next showing before a click.
  One of Story's seventeen checks takes a narrower
  window, 1152×900: from 1024 to 1279 px a row is two lines (its headline, news and time over its lane),
  and there every row shows its lane, its whole headline and its time, all one height, with no sideways
  scroll. Ten more hold Trend's
  page, on the week around that day (`story_sample.py` keeps three more days, leaves two gaps and has the week told by
  the scripted model: four threads, two built-on, three finished, seven still open): one screen with every title whole
  and every mark on its day, at most 420 words before a click, each thread opened inside the window, the week with no
  trend told and nothing asked of a model, the 1152 px window with no sideways scroll and the week's words whole, and a
  day's column opening Story on that day; a seventh, that a finished item's tick and an open item land on the day and the thread they name, and
  that the week kept without them still draws; an eighth, that the most a told week can hold is one screen too, with the
  week's words whole, no open item folded before a younger one and each `+N` opening the rest; a ninth, that with no key
  the press is off and one line says why, a week told or not; a tenth, that the week in words and where it is heading are
  read over the week without a press. Each check
  prints its own `OK` or `RED` line with its reading, and the media state where it read the page; the
  verdict line is `WALK GREEN` or `WALK RED`, and the exit code says the same. It reads no real store,
  no key and not `radio-web/dist`, and calls no model; the scratch goes when it ends, however it ends
  (`--keep` leaves it and says where, `--shots <dir>` saves a picture of each state; Vite keeps its own
  caches). A host that cannot walk gets one line and exit 0: no Chrome (`CHROME=<path>` names one; a path
  that does not exist is an error), node before 22, or `radio-web` not installed. A headline's width is
  the host's font's (the app bundles none), so the headline check names the font it measured.
- **The failing states** are the second half of `make web-walk` (`radio-web/walk-faults.mjs`, about a
  minute; it does not run when the first half is red): the same SAMPLE week with something broken, and one
  check for each state: no key, a refused key, the cap, a spend ledger cut short, a busy API, no answer in
  time, an answer that is not JSON, cut off or of another shape, no network, the server stopped during a
  check, a terms list, kept stories, the day's telling and the told week cut short, the day's telling alone meeting a refused key,
  the cap and a busy API, the morning after a day two sessions went on past its telling and one was never checked (one press finishes
  both, tells the third and tells that day again, a second asks for nothing), and a healthy control. Each holds what every
  tab says and that it says what to do, no endless spinner, no error of the page's own (Chrome's own lines
  for requests the check made fail are printed with their count), and that nothing told, a day and a week told before
  included, is lost or paid for twice. The
  fake is the real door there: `QUORUM_MODEL_FAKE_API=http://127.0.0.1:<port>`, read only under `--fake`
  and only with a `QUORUM_CONFIG_DIR` of its own, points the key, the cap, the ledger and the retries at an
  API the walk scripts. The verdict line is `FAULTS GREEN` or `FAULTS RED`.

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
  "claude on PATH (overnight)") and a pull of the vault (the note,
  the projects file's `overnight` key, the allow rules). The record
  `.quorum/overnight/` is per host, so `quorum overnight list` shows that host's
  nights only; run a project's night on one host per evening. Claude Code's
  memory directory is per host too — the owner's memory rows about the overnight
  live outside this repo and are copied by hand.

## Setup

```bash
make install   # ~/.local/bin/quorum -> scripts/quorum_cli.py, plus three skills into ~/.claude/skills
make doctor    # read-only check
make test      # every scripts/*_test.py, then the app's unit tests
make web-walk  # Story's and Trend's pages on a SAMPLE week, then the failing states, in headless Chrome: run it after a change under radio-web/src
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
scripts/story.py           quorum story: today's sessions of a project, incremental checks, the story (and its tests)
scripts/terms.py           quorum terms: a project's ids looked up in its own notes, the list, the cached explain (and its tests)
scripts/trend.py           quorum trend: a project's last 7 days from the kept stories, the one cached call (and its tests)
scripts/model_api.py       the Anthropic Messages API on Quorum's own key: the cap, the ledger, the fake (and its tests)
scripts/radio_common.py    what Story, Trend and Radio Studio's API share: the day in KST, the clock, the vault, the projects (and its tests)
scripts/radio_store.py     the per-host store: where it is, how long a day's stories stay, a file that cannot be read kept aside (and its tests)
scripts/radio_projects.py  the vault's projects file: load, check, add, edit, (de)activate (and its tests)
scripts/radio_web.py       Radio Studio's API (and its tests); scripts/web_ctl.py = quorum web
scripts/story_sample.py    the SAMPLE day and week the page walk renders: made-up sessions told by a scripted model (and its tests)
radio-web/                 Radio Studio, the React app; radio-web/walk.mjs, then walk-faults.mjs = make web-walk
scripts/install.sh, doctor.sh
templates/skills/          the three linked skills
```
