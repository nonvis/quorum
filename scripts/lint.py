#!/usr/bin/env python3
"""`quorum lint` — a deterministic hygiene report over the vault index and the
allowlisted repo indexes. It never rewrites a note except with --fix-safe, and
then only links whose intended target is unambiguous and frontmatter values an
unquoted ': ' breaks.

Checks (each a list in the JSON `checks` object):
  dangling_links       [[target]] matching no note or memory file
  ambiguous_links      live notes' bare [[name]] shared by notes equally near the
                       linker (write the folder: [[Folder/name|name]])
  orphans              live vault notes no other note links to (Archive/, Inbox,
                       Action Queue, 06_Metadata, "00 - …" folder roots, upper-case
                       vault-root files like CLAUDE.md and any folder's README.md skipped)
  no_summary           live vault notes without a `summary:` (the Note Map is
                       generated from it)
  dead_mentions        ~/… paths in live notes naming a file that is not at HEAD of
                       an allowlisted repo (a path the repo ignores, or on a line
                       saying the file is retired, removed or absent, is skipped)
  memory_unindexed     memory files no MEMORY*.md links to
  memory_index_broken  MEMORY*.md rows linking to a missing file
  docs_vault_refs      repo markdown (any tracked, non-vendored .md) that points
                       into the vault (the vault links to docs, never back); paths
                       on the vault's 06_Metadata/quorum-lint-frozen.txt are skipped;
                       a sample vault the repo tracks (a folder with its own 0N_
                       folders) links inside itself, and `Folder/NN` naming a note
                       the repo tracks under the same top folder is the repo's own
  docs_dead_refs       repo markdown naming a repo file that is not at HEAD
  frontmatter_unquoted_colon  vault notes whose frontmatter has an unquoted value
                       holding ": " (strict YAML, and Obsidian, reject the whole block)
  frontmatter_bad_quote  vault notes whose frontmatter has a quoted value with text
                       after its closing quote, or no closing quote on its line
  locked_docs_missing  notes whose `locked_in: <repo>/<path>` frontmatter names a
                       doc that is not at HEAD

A file counts as present if it is at HEAD or on disk (a gitignored .env is real); a
vault mention also when its repo ignores it (a key, an .env or state lives on the host
that runs the repo, so a host without it can't call the note wrong).
Memory links resolve by a file's `name:` slug as well as its file name.
Archived sources (Archive/, memory/archive/) are not linted for dangling links or
dead mentions, and memory files not for dangling links — memory's own rule is
that an unwritten [[name]] marks one worth writing. A link resolves with dashes and underscores interchangeable.
"""
import os
import re
from pathlib import Path

import repo_index
import vault_index

SKIP_ORPHAN = ("Archive/", "04_Archive/", "00_Inbox/", "Action Queue/", "06_Metadata/",
               "05_Attachments/")
# A link with another extension (a run's .txt / .log evidence) resolves when a vault
# file has that name.
FILE_EXT = re.compile(r"\.[A-Za-z0-9]{1,5}$")
NON_MD = re.compile(r"\.(png|jpe?g|gif|svg|pdf|canvas|base|webp|mp4|mov|csv|xlsx?|pptx?|docx?)$",
                    re.I)
# Checked on prose (code fences and inline code removed): wikilinks that are not
# C++-attribute-shaped, the vault's name, its top-level folders, note-ish phrases.
# Obsidian forbids `"` in a note name, so `[["…` opens a JSON array, never a link.
VAULT_PROSE = re.compile(r"\[\[(?!\"|[a-z_]+(?:\([^)]*\))?\]\])[^\]\n]+\]\]|second-brain|"
                         r"\b0[1-6]_(?:Projects|Areas|Resources|Archive|Attachments|Metadata)/|"
                         r"\bvault notes?\b", re.I)
# Checked with inline code kept (cites are often backticked): shorthand note cites
# and private paths outside any repo.
VAULT_CITE = re.compile(r"MVP \(Sui\)/\d|\bOps/\d{2,3}\b|\bRaft/0\d|\bPitch/(?:\d|Broker/|Archive/)|"
                        r"Perf Lab Results/|Action Queue/\d|~/Claude/|\bvault `|"
                        r"\b(?:MVP|QA|Permafrost|Sidebar|Loqua|Meridian|Crucible|Quorum|AQ|DTK|PB|Broker|"
                        r"Leadsman|Operations|Pitch|A Day With)/\d+\b|"
                        r"\bvault [A-Z][\w ]*/")
# "vault `samples/x`" naming a path the repo tracks = the product's own vault.
VAULT_CODE = re.compile(r"\bvault `([^`\n]+)`")
# A tracked folder that holds its own PARA folders is a sample vault the product ships.
PARA = re.compile(r"\b0[1-6]_(?:Projects|Areas|Resources|Archive|Attachments|Metadata)/")
SAMPLE_VAULT = re.compile(r"^(.+?)/0[1-6]_(?:Projects|Areas|Resources|Archive|Attachments|Metadata)/")
# The folder and number a shorthand cite names (`Ops/02`, `Action Queue/10`).
CITE_NOTE = re.compile(r"([A-Za-z][\w ()]*?)/(\d+)")
NOTE_NN = re.compile(r"^(\d+) - ")
MD_LINK = re.compile(r"\]\(([^)#\s:]+\.md)(?:#[^)]*)?\)")
PLACEHOLDER = re.compile(r"YYYY|<[^>]*>|\bpath/to\b|\bpath/file\b|\.\.\.")
FENCE = re.compile(r"```.*?```", re.S)
INLINE = re.compile(r"`[^`\n]*`")
WIKI = re.compile(r"\[\[([^\]|#\n]+)(?:[#|][^\]\n]*)?\]\]")
NOT_A_FILE_LINE = re.compile(r"\b(?:retired|deleted|removed|superseded|renamed|generated|"
                             r"gitignored|git-ignored|absent)\b", re.I)
OUTPUT_EXT = (".json", ".jsonl", ".log", ".csv")
FM_LINE = re.compile(r"^([A-Za-z_][\w-]*):[ \t]+(\S.*)$")
MEM_LINK = re.compile(r"\]\(([^)\s]+\.md)\)")


def _present(files, root, f):
    """At HEAD, as a suffix of a tracked path, on disk, or as an .example/.template twin."""
    if f in files or any(x.endswith("/" + f) for x in files) or (root / f).exists():
        return True
    stem, ext = os.path.splitext(f)
    return any(t in files for t in (f + ".example", f + ".template", stem + ".template" + ext,
                                    stem + ".example" + ext))


def _ignored(repo, rel):
    """The repo's .gitignore covers rel: a key, an .env or state file that lives on
    the host running the repo, never at HEAD."""
    return repo_index.git(repo, "check-ignore", "-q", "--", rel) is not None


def _note_lines(idx, note, value):
    """The lines of a vault or memory note that name value."""
    src, rel = note.split(":", 1)
    root = idx.vault if src == "vault" else idx.memory
    try:
        text = (Path(root) / rel).read_text(errors="replace")
    except (OSError, TypeError):
        return []
    return [x for x in text.split("\n") if value in x]


def _is_note(path):
    """Upper-case files at the vault root (README, CLAUDE.md, CHANGELOG) are the vault
    repo's own files, and a folder's README.md is its guide: neither is a note."""
    rel = path.split(":", 1)[1]
    if rel.rsplit("/", 1)[-1] == "README.md":
        return False
    return "/" in rel or not re.fullmatch(r"[A-Z][A-Z0-9_-]*\.md", rel)


def norm(name):
    s = name.lower().replace("—", "-").replace("–", "-")
    return re.sub(r"[\s\-]+", " ", s).strip()


FROZEN = "06_Metadata/quorum-lint-frozen.txt"


def frozen_docs(vault):
    """{(repo, path)} from the vault's frozen list: one `<repo>/<path>` per line, `#`
    comments. Records that must not change after they are written (a pre-registration
    that cited the vault before the docs rule) — listed by exact path, never a folder,
    so a new record is still caught while it is a draft."""
    p = Path(vault) / FROZEN
    if not p.is_file():
        return set()
    out = set()
    for line in p.read_text(errors="replace").splitlines():
        line = line.split("#", 1)[0].strip()
        if "/" in line:
            out.add(tuple(line.split("/", 1)))
    return out


def _vault_files(vault):
    """Lower-cased names of every file in the vault outside dot-dirs."""
    names = set()
    for _, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        names.update(f.lower() for f in files)
    return names


def allowed_repos(idx):
    return {r["name"]: Path(os.path.expanduser(r["path"])) for r in idx.repos() if r["allowed"]}


def _names(db):
    """lowercased link name -> [paths]: every doc's file stem, plus a memory
    file's `name:` slug (memory links are written as slugs)."""
    out = {}
    for r in db.execute("SELECT stem, title, source, path FROM docs"):
        names = {r["stem"].lower()}
        if r["source"] == "memory" and r["title"]:
            names.add(r["title"].lower())
        for n in list(names):
            names.add(n.replace("_", "-"))
            names.add(n.replace("-", "_"))
        for n in names:
            out.setdefault(n, []).append(r["path"])
    return out


def run(idx, fix_safe=False):
    """-> {"checks": {...}, "counts": {...}, "fixed": n}. idx is a refreshed
    vault_index.Index."""
    db = idx.db
    stems = _names(db)
    fixed = 0
    if fix_safe:
        fixed = _fix_safe(idx, stems)
        if fixed:
            idx.refresh()
            stems = _names(db)
    checks = {}

    dangling, vault_files = [], None
    for r in db.execute("SELECT DISTINCT d.path, l.target FROM links l JOIN docs d ON d.id = l.src"
                        " ORDER BY d.path, l.target"):
        t = r["target"]
        if (vault_index.is_archived(r["path"]) or r["path"].startswith("memory:")
                or "06_Metadata/Templates/" in r["path"] or "05_Attachments/" in r["path"]):
            continue  # a template's placeholder links are meant to dangle; attachments are frozen copies
        if t.lower() in stems or NON_MD.search(t):
            continue
        if FILE_EXT.search(t):
            if vault_files is None:
                vault_files = _vault_files(idx.vault)
            if t.rsplit("/", 1)[-1].lower() in vault_files:
                continue
        dangling.append({"note": r["path"], "target": t})
    checks["dangling_links"] = dangling

    # A name several notes share links only the one the link resolves to.
    linked, ambiguous = set(), set()
    for src, target, path, amb in idx.resolved_links():
        if path and path != src:
            linked.add(path)
        if (amb and src.startswith("vault:") and not vault_index.is_archived(src)
                and "06_Metadata/Templates/" not in src):
            ambiguous.add((src, target))
    checks["ambiguous_links"] = [{"note": n, "target": t} for n, t in sorted(ambiguous)]
    checks["orphans"] = sorted(
        r["path"] for r in db.execute("SELECT path, stem FROM docs WHERE source='vault'")
        if r["path"] not in linked and not r["stem"].startswith("00 - ")
        and not any(x in r["path"] for x in SKIP_ORPHAN) and _is_note(r["path"]))
    checks["no_summary"] = sorted(
        r["path"] for r in db.execute("SELECT path FROM docs WHERE source='vault' AND summary=''")
        if not any(x in r["path"] for x in SKIP_ORPHAN) and not vault_index.is_archived(r["path"])
        and _is_note(r["path"]))

    repos = allowed_repos(idx)
    rindex = {}
    # Repos the vault names but does not index: a ref on a line naming one may be
    # that repo's file, which can't be looked up, so it is not reported dead.
    outside = sorted({r["name"] for r in idx.repos()} - set(repos))
    names_outside = (re.compile(r"(?<![\w./-])(?:%s)(?![\w/-])" % "|".join(map(re.escape, outside)))
                     if outside else None)

    def files_of(name):
        if name not in rindex:
            ri = repo_index.RepoIndex(repos[name])
            ri.refresh()
            rindex[name] = (ri, {r[0] for r in ri.db.execute("SELECT path FROM files")})
        return rindex[name][1]

    def at_head(name, rel):
        rel = rel[2:] if rel.startswith("./") else rel
        files = files_of(name)
        return (rel in files or any(f.startswith(rel.rstrip("/") + "/") for f in files)
                or (repos[name] / rel).exists())

    dead = []
    for m in db.execute("SELECT d.path note, m.root, m.value FROM mentions m JOIN docs d"
                        " ON d.id = m.src WHERE m.kind='path' ORDER BY d.path"):
        if (not m["value"] or "." not in m["value"].rsplit("/", 1)[-1]
                or m["value"].endswith((".insteadOf", ".pushInsteadOf"))   # git's url.<base>.insteadOf key
                or vault_index.is_archived(m["note"])):
            continue
        row = idx._repo_of(m["root"], m["value"])
        if row is None or row["status"] != "repo":
            continue
        name = os.path.basename(row["canonical"])
        if name not in repos:
            continue
        rel = m["value"] if row["root"] == m["root"] else m["value"].split("/", 1)[-1]
        if at_head(name, rel) or _ignored(repos[name], rel):
            continue
        lines = _note_lines(idx, m["note"], m["value"])
        if lines and all(NOT_A_FILE_LINE.search(x) for x in lines):
            continue
        dead.append({"note": m["note"], "path": "%s/%s" % (m["root"], m["value"])})
    checks["dead_mentions"] = dead

    unindexed, broken = [], []
    mem = idx.memory
    if mem and mem.is_dir():
        referenced = set()
        for ix in sorted(mem.glob("MEMORY*.md")):
            for target in MEM_LINK.findall(ix.read_text(errors="replace")):
                referenced.add(target)
                if not (mem / target).exists():
                    broken.append({"index": ix.name, "file": target})
            # an index row may carry a [[name]] link inline; it resolves by
            # file stem or `name:` slug
            for w in WIKI.findall(ix.read_text(errors="replace")):
                for p in stems.get(w.strip().lower(), []):
                    if p.startswith("memory:"):
                        referenced.add(p.split(":", 1)[1])
        unindexed = sorted(f.name for f in mem.glob("*.md")
                           if not f.name.startswith("MEMORY") and f.name not in referenced)
    checks["memory_unindexed"] = unindexed
    checks["memory_index_broken"] = broken

    vault_refs, doc_dead = [], []
    frozen = frozen_docs(idx.vault)
    for name in sorted(repos):
        files_of(name)
        ri = rindex[name][0]
        # A wikilink naming a markdown file in this repo (a sample vault, say)
        # stays inside the repo.
        own = {os.path.splitext(os.path.basename(f))[0].lower()
               for f in rindex[name][1] if f.endswith(".md")}

        def in_repo(m):
            return "" if m.group(1).strip().lower() in own else m.group(0)

        def repo_path(m):
            p = m.group(1).strip().rstrip("/")
            return "" if any(f == p or f.startswith(p + "/") for f in rindex[name][1]) else m.group(0)
        samples = {m.group(1) for m in map(SAMPLE_VAULT.match, rindex[name][1]) if m}
        # (top folder, "Folder/NN") for every tracked note `…/Folder/NN - *.md`;
        # top "" = the whole repo, for a doc at the root.
        notes = set()
        for f in rindex[name][1]:
            parts = f.split("/")
            if f.endswith(".md") and len(parts) > 1 and NOTE_NN.match(parts[-1]):
                key = "%s/%s" % (parts[-2], NOTE_NN.match(parts[-1]).group(1))
                notes.update({("", key), (parts[0], key)})

        def foreign_cite(text, top):
            for m in VAULT_CITE.finditer(text):
                c = CITE_NOTE.match(text, m.start())
                if not (c and (top, "%s/%s" % (c.group(1), c.group(2))) in notes):
                    return True
            return False
        # Every tracked, non-vendored markdown file — not only docs/ and the root
        # guides: a nested README or a TASKS.md pointing into the vault breaks
        # the same rule.
        for r in ri.db.execute("SELECT path, body FROM docs ORDER BY path"):
            nofence = FENCE.sub("", r["body"])
            prose = WIKI.sub(in_repo, INLINE.sub("", nofence))
            if any(r["path"].startswith(s + "/") for s in samples):
                prose = PARA.sub("", WIKI.sub("", prose))
            top = r["path"].split("/", 1)[0] if "/" in r["path"] else ""
            if ((name, r["path"]) not in frozen
                    and (VAULT_PROSE.search(prose)
                         or foreign_cite(VAULT_CODE.sub(repo_path, nofence), top))):
                vault_refs.append({"repo": name, "doc": r["path"]})
            files = rindex[name][1]
            tops = {x.split("/", 1)[0] for x in files if "/" in x}
            seen = set()
            for line in nofence.split("\n"):
                if NOT_A_FILE_LINE.search(line):
                    continue
                refs = [(f, False) for f in vault_index.M_FILE.findall(line)]
                refs += [(f, True) for f in MD_LINK.findall(line)]
                for f, is_link in refs:
                    if (f, is_link) in seen or PLACEHOLDER.search(f):
                        continue
                    seen.add((f, is_link))
                    if is_link or f.startswith("../"):
                        # a markdown link (or ../ path) is relative to the doc
                        f = os.path.normpath(os.path.join(os.path.dirname(r["path"]), f))
                    f = f[2:] if f.startswith("./") else f
                    if f.endswith(OUTPUT_EXT) or f.startswith(".."):
                        continue
                    first = f.split("/", 1)[0]
                    if first in repos and first != name and "/" in f:
                        if _present(files_of(first), repos[first], f.split("/", 1)[1]):
                            continue
                    elif not is_link and ("/" not in f or first not in tops):
                        continue  # a bare name or a path outside this repo's tree
                    if not (_present(files, repos[name], f)
                            or any(_present(files_of(o), repos[o], f) for o in repos if o != name)
                            or (names_outside and names_outside.search(line))):
                        doc_dead.append({"repo": name, "doc": r["path"], "file": f})
    checks["docs_vault_refs"] = vault_refs
    checks["docs_dead_refs"] = doc_dead

    colon, quote = [], []
    for r in db.execute("SELECT path FROM docs WHERE source='vault' ORDER BY path"):
        if vault_index.is_archived(r["path"]):
            continue
        try:
            head = (idx.vault / r["path"].split(":", 1)[1]).read_text(errors="replace")
        except OSError:
            continue
        if not head.startswith("---\n"):
            continue
        for line in head[4:].split("\n"):
            if line.strip() == "---":
                break
            if _unquoted_colon(line):
                colon.append({"note": r["path"], "key": FM_LINE.match(line).group(1)})
            if _bad_quote(line):
                quote.append({"note": r["path"], "key": FM_LINE.match(line).group(1)})
    checks["frontmatter_unquoted_colon"] = colon
    checks["frontmatter_bad_quote"] = quote

    locked = []
    for r in db.execute("SELECT path FROM docs WHERE source='vault'"):
        full = idx.vault / r["path"].split(":", 1)[1]
        try:
            head = full.read_text(errors="replace")[:3000]
        except OSError:
            continue
        if "\nlocked_in:" not in head:
            continue
        target = vault_index.parse(head)[0].get("locked_in", "")
        if "/" not in target:
            continue
        name, rel = target.split("/", 1)
        if name not in repos or not at_head(name, rel):
            locked.append({"note": r["path"], "doc": target})
    checks["locked_docs_missing"] = sorted(locked, key=lambda x: x["note"])

    for ri, _ in rindex.values():
        ri.close()
    return {"checks": checks, "counts": {k: len(v) for k, v in checks.items()}, "fixed": fixed}


def _unquoted_colon(line):
    m = FM_LINE.match(line)
    if not m or m.group(2)[0] in "\"'[{|>":
        return False
    value = re.split(r"(?<=\s)#", m.group(2), maxsplit=1)[0]  # " #" starts a YAML comment
    return ": " in value


def _bad_quote(line):
    """A quoted value with text after its closing quote (`"a.""`, `"a" b`) or none on its line."""
    m = FM_LINE.match(line)
    if not m or m.group(2)[0] not in "\"'":
        return False
    v, q = m.group(2), m.group(2)[0]
    i = 1
    while i < len(v):
        if q == '"' and v[i] == "\\":
            i += 2
        elif v[i] == q and q == "'" and v[i + 1:i + 2] == "'":  # '' is a quote inside '…'
            i += 2
        elif v[i] == q:
            return not re.match(r"\s*(\s#.*)?$", v[i + 1:])
        else:
            i += 1
    return True


def _quote_frontmatter(text):
    """Double-quote every frontmatter value holding an unquoted ': '. -> (text, n)."""
    if not text.startswith("---\n"):
        return text, 0
    lines = text.split("\n")
    n = 0
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            break
        if _unquoted_colon(lines[i]):
            k, v = FM_LINE.match(lines[i]).groups()
            lines[i] = '%s: "%s"' % (k, v.replace("\\", "\\\\").replace('"', '\\"'))
            n += 1
    return "\n".join(lines), n


def _fix_safe(idx, stems):
    """Rewrite [[target]] when target matches no note but exactly one note after
    normalising case, dashes and spaces. Returns the number of links rewritten."""
    by_norm = {}
    for low, paths in stems.items():
        for p in paths:
            by_norm.setdefault(norm(low), set()).add(Path(p.split(":", 1)[1]).stem)
    plan = {}
    for r in idx.db.execute("SELECT DISTINCT d.path, l.target FROM links l JOIN docs d"
                            " ON d.id = l.src"):
        t = r["target"]
        if t.lower() in stems:
            continue
        cands = by_norm.get(norm(t), set())
        if len(cands) == 1:
            plan.setdefault(r["path"], {})[t] = next(iter(cands))
    n = 0
    for r in idx.db.execute("SELECT path FROM docs WHERE source='vault'"):
        if vault_index.is_archived(r["path"]):
            continue
        full = idx.vault / r["path"].split(":", 1)[1]
        try:
            text, k = _quote_frontmatter(full.read_text(encoding="utf-8"))
        except OSError:
            continue
        if k:
            full.write_text(text, encoding="utf-8")
            n += k
    for path, repl in plan.items():
        src, rel = path.split(":", 1)
        full = (idx.vault if src == "vault" else idx.memory) / rel
        text = full.read_text(encoding="utf-8")
        for old, new in repl.items():
            pat = re.compile(r"(\[\[)" + re.escape(old) + r"(?=[\]|#\\])")
            text, k = pat.subn(lambda m: m.group(1) + new, text)
            n += k
        full.write_text(text, encoding="utf-8")
    return n
