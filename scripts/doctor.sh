#!/bin/bash
# Read-only setup check for the Python-only Quorum. Exit 1 on any failure.
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
fail=0
ok()  { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=1; }
warn() { echo "  warn  $*"; }

v=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null) \
    && ok "python3 $v" || bad "python3 not found"
python3 -c 'import sqlite3; c=sqlite3.connect(":memory:"); c.execute("create virtual table t using fts5(x)")' 2>/dev/null \
    && ok "sqlite3 FTS5" || bad "python3 sqlite3 lacks FTS5"
q=$(command -v quorum)
[ -n "$q" ] && [ "$(readlink "$q")" = "$REPO_ROOT/scripts/quorum_cli.py" ] \
    && ok "quorum on PATH -> scripts/quorum_cli.py" || bad "quorum not linked (run make install)"
for s in sui-dev-skills move-code-quality cpp-code-quality; do
    [ "$(readlink "$HOME/.claude/skills/$s")" = "$REPO_ROOT/templates/skills/$s" ] \
        && ok "skill $s linked" || bad "skill $s not linked (run make install)"
done
for l in "$HOME/.claude/skills/quorum-roles" "$HOME/.claude/agents/supervisor.md"; do
    [ -L "$l" ] && bad "retired link still present: $l (run make install)"
done
# Story, Trend and Terms call the Anthropic API on Quorum's own key (#131); the key file is checked, never printed.
cfg="${QUORUM_CONFIG_DIR:-$HOME/.config/quorum}"
if [ -s "$cfg/anthropic.key" ]; then
    m=$(stat -f %Lp "$cfg/anthropic.key" 2>/dev/null || stat -c %a "$cfg/anthropic.key" 2>/dev/null)
    d=$(stat -f %Lp "$cfg" 2>/dev/null || stat -c %a "$cfg" 2>/dev/null)
    [ "$m" = 600 ] || [ "$m" = 400 ] && [ "$d" = 700 ] && ok "anthropic key on file ($cfg, 0$m in a 0$d folder)" \
        || bad "anthropic key at $cfg/anthropic.key is mode 0$m in a 0$d folder: chmod 600 it, 700 the folder"
    # What stopped the last call and still stands (a refused key, the cap, a spend ledger that cannot be read): from the files, no request sent.
    stop=$(QUORUM_CONFIG_DIR="$cfg" python3 -c "import sys; sys.path.insert(0, '$REPO_ROOT/scripts'); import model_api; print(model_api.stop_line() or '')" 2>/dev/null)
    [ -n "$stop" ] && warn "$stop"
else
    warn "no anthropic key at $cfg/anthropic.key: paste one on Agent (Radio Studio); Story, Trend and Terms need it, or --fake"
fi
command -v claude >/dev/null && ok "claude on PATH (overnight)" || warn "claude not on PATH: overnight will not start"
# Overnight: every Bash command of the night runs sandboxed, and the night will not start without it.
if [ "$(uname -s)" = Linux ]; then
    command -v bwrap >/dev/null && command -v socat >/dev/null && ok "overnight sandbox (bubblewrap + socat)" \
        || warn "bubblewrap or socat missing: overnight will not start (sudo apt install bubblewrap socat)"
else
    command -v sandbox-exec >/dev/null && ok "overnight sandbox (sandbox-exec)" || warn "sandbox-exec missing: overnight will not start"
fi
# Radio Studio's projects live in the vault (QR-24); its app is optional (warn only).
vault="${QUORUM_VAULT:-$HOME/nonvis/second-brain}"
python3 -c "import sys; sys.path.insert(0, '$REPO_ROOT/scripts'); import radio_projects; radio_projects.load('$vault')" 2>/dev/null \
    && ok "radio projects file in the vault (06_Metadata/quorum-projects.json)" \
    || bad "radio projects file missing or unreadable: $vault/06_Metadata/quorum-projects.json"
command -v npm >/dev/null && [ -d "$REPO_ROOT/radio-web/node_modules" ] \
    && ok "radio-web installed" || warn "radio-web not installed: quorum web start installs and builds it"
[ -f "$REPO_ROOT/radio-web/dist/index.html" ] && ok "radio-web built" || warn "radio-web not built: quorum web start builds it"
[ $fail = 0 ] && echo "0 failed" || echo "FAILED"
exit $fail
