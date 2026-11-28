# Quorum — Claude Code Instructions

Deterministic Python tooling: `quorum spend` (token/$ readout from Claude Code
transcripts), the vault index (`quorum q`, `links`, `mentions`, `repos`, `index`)
and the per-repo index (`quorum repo q`, `sym`, `repo index`), plus `quorum
radio <project>` (one project's today on air, told from the day's stories:
one call writes one spoken script, code gives each section its bound voice, an
MP3), `quorum story <project>` (today's work on a project, told from its Claude
Code sessions) and Radio Studio (`quorum web start`: a React app over a stdlib
API on 127.0.0.1).
What each command does is in `README.md`; the source is the truth.

> Project status, roadmap and decisions live in the maintainer's private design
> vault, not in this repo. The C++ daemon, its web app and the agent/knower model
> were retired on 2026-10-16 — don't reintroduce them. Radio Studio (`radio-web/` +
> `scripts/radio_web.py`) is the one web front, ruled separately: no daemon, no
> agents, owner-started.

## Rules

- **Python standard library only.** No pip dependencies, no build step, no
  compiled code. `sqlite3` with FTS5 is the storage. The non-Python pieces are
  `radio-voice/` (its own Node package; `kokoro-js` pinned exactly) and
  `radio-web/` (Radio Studio's React app; every dependency pinned exactly, built
  by `quorum web start`, served by the stdlib `scripts/radio_web.py`).
- **Zero model calls, except `quorum radio`, `quorum story --refresh`, `quorum trend --tell` (Trend's Tell
  the week: one call, cached by its input's sha256), `quorum overnight` and a term's
  Simple / More detail in Radio Studio** (one short call, cached by its passage; a term's lookup is $0).
  Every other command is deterministic and costs $0. Radio and Story call the Anthropic Messages
  API through `scripts/model_api.py` (stdlib `urllib`) on Quorum's own key,
  `~/.config/quorum/anthropic.key` (0600), with a fixed $20/month cap enforced before a request
  leaves; never `claude -p` (overnight keeps the `claude` CLI: it is an agent session with tools).
  Never print or log the key. The core (`quorum_cli.py`, `vault_index.py`, `repo_index.py`,
  `spend_readout.py`, `lint.py`) never imports `radio.py`, `story.py`, `trend.py`, `model_api.py` or anything
  audio: the CLI runs them as subprocesses. Tests use a temp `QUORUM_CONFIG_DIR` and a fake
  transport (or `QUORUM_MODEL_FAKE=1`), fake TTS and overnight's fake runner — never a real model
  call in a test.
- **Overnight is started by the owner, never scheduled.** `quorum overnight <project>` starts ONE
  `claude -p` session from the vault's cwd that runs the vault's overnight run prompt note (named
  by `06_Metadata/quorum-projects.json` → `overnight.run_prompt`, one `## Project: <id>` appendix
  per project); the note is the spec, the verb only starts it. One night per project per KST day;
  hosts, deployments and repo working trees are denied at the tool level (`DENIED`) as well as by
  the note's walls, every Bash command runs sandboxed (`sandbox_settings`: writes to the vault, the
  scratch and the repos' `.quorum/` only, no socket but HTTP(S)), `Write` / `Edit` are scoped to the
  vault and the scratch, and the session never loads the host's `local` settings (their allows would
  outrank `ALLOWED`). Never loosen the sandbox to get past a refusal: name the path and widen it. Never add a timer, a login item or a "run when idle" to it.
- **Read-only toward what it reads.** `spend` reads transcripts; the indexes read
  markdown and git. The only files written are `<vault>/.quorum/index.db`,
  `<repo>/.quorum/index.db` and, if missing, `<repo>/.quorum/.gitignore` (`*`);
  `quorum radio` also writes episodes to the per-host store `.quorum/radio/`
  and appends new ids to `radio/voices.lock`; `quorum story` writes its per-session, per-day state to
  `.quorum/radio/stories/<YYYY-MM-DD>/` (kept 14 days by that day; unkept recaps go after 7), the Terms list
  `.quorum/radio/terms/<project>.json` (no sweep: a term stays until removed); `quorum trend --tell` writes
  the project's last told trend `.quorum/radio/trends/<project>.json`; `scripts/model_api.py` writes only
  `~/.config/quorum/` (the key, `agent.json`, the spend ledger); `quorum overnight` writes only its per-host
  record `.quorum/overnight/` and the night's scratch inside it, removed after a done night
  (the vault session it starts writes `00_Inbox/` and
  one `Action Queue/` note in the vault and commits exactly those); Radio Studio writes the vault's
  `06_Metadata/quorum-projects.json` (+ the allowlist) and commits exactly those
  files, and the roles in `radio/roles/` (each save a commit).
- **Radio Studio binds 127.0.0.1 only** and refuses a foreign Host or Origin;
  it is started and stopped by the owner (`quorum web start|stop`), never a
  login item or a self-restarting service.
- **Roles are the owner's tuning surface.** `radio/roles/<id>.md` is edited from Radio
  Studio's Roles page (each save is a commit); keep them free of vault paths and private
  facts. A recap reads only `host.md`'s `## Recap` section, as the script's style guide.
- **Radio voices are bound for life.** `radio/cast.json` gives each specialty
  one Kokoro voice and one pan; never reassign a voice (the lock refuses it),
  never reuse a retired specialty's voice, never change the pinned weights.
- **A recap is one call (#137).** The day's stories go to ONE schema-constrained call that
  writes the whole script by section; the program, never the model, assigns each section's
  voice (`radio.SPEAKER`) and appends, verbatim, any decision of the owner's or open item the
  script left out. A recap's inputs are the stories only: no git log, no note diffs. Don't
  bring back the desk panel (questions per specialty, the Verifier's reads, the Operator's
  invite).
- **Walls.** A repo is indexed only if it is on the vault's allowlist or has its
  own `.quorum/`; repo content never leaves its repo.
- **Self-repairing index.** A query refreshes first (stat + re-parse what changed);
  never add a scheduler, daemon or watcher.
- **Tests first.** Each change gets a test that fails on the old code, then the
  fix. Tests are standalone `unittest` files: `scripts/<module>_test.py`, run by
  `make test`. Use real temp dirs, not mocks.
- `~/.local/bin/quorum` is a symlink to `scripts/quorum_cli.py`, so a change is
  live as soon as it is saved.

## Repo habits

Commits go straight to `main`; one-line messages; push only when the maintainer
asks.
