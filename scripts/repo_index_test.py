#!/usr/bin/env python3
"""Tests for scripts/repo_index.py (step 3). Run: python3 scripts/repo_index_test.py"""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import repo_index as ri  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="Ada", GIT_AUTHOR_EMAIL="a@a",
           GIT_COMMITTER_NAME="Ada", GIT_COMMITTER_EMAIL="a@a")


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), check=True,
                          capture_output=True, text=True, env=ENV).stdout.strip()


def write(root, rel, text):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


class Stepped(sqlite3.Connection):
    """Calls before() ahead of each statement: where a test puts another process."""
    before = staticmethod(lambda: None)

    def execute(self, *args):
        self.before()
        return super().execute(*args)

    def executescript(self, *args):
        self.before()
        return super().executescript(*args)


class RepoIndexCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "alpha"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        write(self.repo, "README.md", "# Alpha\n\nThe lease renewal service.\n")
        write(self.repo, "docs/design.md", "---\ntitle: Design\n---\nWalrus blob epochs.\n")
        write(self.repo, "src/lease.py", "class LeaseBook:\n    def renew(self):\n        pass\n\n"
                                         "def extend_lease(x):\n    return x\n")
        write(self.repo, "src/vault.rs", "pub struct Vault {}\npub fn open_vault() {}\n"
                                         "impl Vault {\n    fn seal(&self) {}\n}\nenum Mode { A }\n")
        write(self.repo, "web/app.ts", "export function renderRoom() {}\n"
                                       "export class RoomShell {}\nexport interface Props {}\n"
                                       "export const MAX_ROOMS = 3;\ntype Id = string;\n")
        write(self.repo, "move/sources/pool.move", "module alpha::pool {\n"
                                                   "    public struct Pool has key { id: UID }\n"
                                                   "    public fun deposit(p: &mut Pool) {}\n"
                                                   "    const E_EMPTY: u64 = 1;\n}\n")
        write(self.repo, "core/engine.cpp", "namespace eng {\nclass OrderBook {\n};\n"
                                            "int match_orders(int a) {\n  return a;\n}\n}\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "lease: first cut",
            "-m", "Why: the renewal used to run nightly; now it is in place.")
        self.idx = ri.RepoIndex(self.repo)
        self.first = self.idx.refresh()

    def tearDown(self):
        self.idx.close()
        self.tmp.cleanup()

    def commit(self, msg):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)

    # -- storage + hygiene --------------------------------------------------
    def test_the_db_lives_in_the_repo_and_the_repo_stays_clean(self):
        self.assertTrue((self.repo / ".quorum" / "index.db").exists())
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_an_existing_quorum_gitignore_is_left_alone(self):
        self.assertEqual((self.repo / ".quorum" / ".gitignore").read_text(), "*\n")
        (self.repo / ".quorum" / ".gitignore").write_text("*\n# mine\n")
        ri.RepoIndex(self.repo).refresh()
        self.assertEqual((self.repo / ".quorum" / ".gitignore").read_text(), "*\n# mine\n")

    def test_the_first_refresh_indexes_every_tracked_file_and_commit(self):
        self.assertEqual((self.first["files"], self.first["commits"]), (7, 1))

    # -- symbols ------------------------------------------------------------
    def sym(self, name):
        return [(s["name"], s["kind"], s["path"]) for s in self.idx.symbol(name)]

    def test_python_rust_ts_move_cpp_definitions(self):
        found = {s["name"] for s in self.idx.symbol("")}
        for n in ("LeaseBook", "renew", "extend_lease", "Vault", "open_vault", "seal", "Mode",
                  "renderRoom", "RoomShell", "Props", "MAX_ROOMS", "Id", "pool", "Pool",
                  "deposit", "E_EMPTY", "eng", "OrderBook", "match_orders"):
            self.assertIn(n, found)

    def test_vendored_code_is_listed_but_not_parsed(self):
        write(self.repo, "third_party/sqlite/sqlite3.h", "int sqlite3_open(const char *f) {\n}\n")
        write(self.repo, "vendor/lib/README.md", "# vendored zebra docs\n")
        self.commit("vendor")
        self.idx.refresh()
        self.assertEqual((self.idx.symbol("sqlite3_open"), self.idx.search("zebra")), ([], []))

    def test_a_symbol_lookup_gives_path_and_line(self):
        s = self.idx.symbol("extend_lease")[0]
        self.assertEqual((s["path"], s["line"], s["kind"]), ("src/lease.py", 5, "def"))

    def test_symbol_lookup_is_a_case_insensitive_prefix(self):
        self.assertEqual({n for n, _, _ in self.sym("lease")}, {"LeaseBook"})

    # -- search ---------------------------------------------------------------
    def kinds(self, q):
        return [(h["kind"], h["ref"]) for h in self.idx.search(q)]

    def test_search_finds_markdown_by_body(self):
        self.assertIn(("doc", "docs/design.md"), self.kinds("epochs"))

    def test_docs_and_root_guides_rank_above_other_markdown(self):
        """docs/ and README/ARCHITECTURE/OPERATOR/CLAUDE are the repo's locked
        record; a fixture or changelog naming the same words ranks after them."""
        write(self.repo, "tests/fixtures/sample.md", "walrus blob epochs walrus blob epochs\n")
        self.commit("fixture")
        self.idx.refresh()
        refs = [h["ref"] for h in self.idx.search("walrus blob epochs") if h["kind"] == "doc"]
        self.assertEqual(refs[0], "docs/design.md")
        self.assertTrue(self.idx.search("walrus blob epochs")[0]["docs"])

    def test_search_finds_a_commit_by_its_message_body(self):
        hits = self.idx.search("nightly")
        self.assertEqual([h["kind"] for h in hits], ["commit"])
        self.assertEqual(hits[0]["title"], "lease: first cut")

    def test_search_finds_a_symbol_by_name(self):
        self.assertIn(("symbol", "web/app.ts:2"), self.kinds("RoomShell"))

    # -- freshness ------------------------------------------------------------
    def test_a_changed_indexer_rebuilds_an_index_it_did_not_build(self):
        """The key covers the extraction code: new lexer rules must reach an index whose
        blobs did not change, without anyone running --rebuild."""
        self.idx.close()
        old = ri.INDEXER_KEY
        try:
            ri.INDEXER_KEY = "something-else"
            self.idx = ri.RepoIndex(self.repo)
            self.assertEqual(self.idx.refresh()["files"], 7)
        finally:
            ri.INDEXER_KEY = old

    def test_an_unchanged_head_reindexes_nothing(self):
        r = self.idx.refresh()
        self.assertEqual((r["files"], r["commits"]), (0, 0))

    def test_a_new_commit_reindexes_only_its_changed_files(self):
        write(self.repo, "src/lease.py", "def shorten_lease(x):\n    return x\n")
        self.commit("lease: shorten")
        r = self.idx.refresh()
        self.assertEqual((r["files"], r["commits"]), (1, 1))
        self.assertEqual(self.sym("extend_lease"), [])
        self.assertEqual(self.sym("shorten_lease"), [("shorten_lease", "def", "src/lease.py")])

    def test_a_deleted_file_leaves_the_index(self):
        (self.repo / "docs" / "design.md").unlink()
        self.commit("drop design")
        self.idx.refresh()
        self.assertNotIn(("doc", "docs/design.md"), self.kinds("epochs"))

    def test_a_rewritten_history_rebuilds_the_commits(self):
        write(self.repo, "x.md", "temporary\n")
        self.commit("temp commit about zebras")
        self.idx.refresh()
        git(self.repo, "reset", "-q", "--hard", "HEAD~1")
        self.idx.refresh()
        self.assertEqual(self.idx.search("zebras"), [])
        self.assertEqual(self.idx.stats()["commits"], 1)

    def test_uncommitted_edits_are_not_indexed(self):
        write(self.repo, "README.md", "# Alpha\n\nquokka\n")
        self.idx.refresh()
        self.assertEqual(self.idx.search("quokka"), [])

    # -- two refreshes at once --------------------------------------------------
    def other(self):
        """A second index on the same repo: what another quorum process holds."""
        idx = ri.RepoIndex(self.repo)
        self.addCleanup(idx.close)
        idx.db.execute("PRAGMA busy_timeout = 0")
        return idx

    def refresh_beside(self, step):
        """self.idx.refresh(), with another refresh tried at its first `step`: it has read
        the known rows and written nothing yet. Then the other one again, had it to wait."""
        other, run = self.other(), getattr(self.idx, step)

        def late(arg):
            setattr(self.idx, step, run)
            try:
                other.refresh()
            except sqlite3.OperationalError:
                pass  # database is locked
            return run(arg)
        setattr(self.idx, step, late)
        self.idx.refresh()
        self.assertEqual(other.refresh()["files"], 0)

    def assert_index_is_whole(self):
        """The rows a rebuild gives, a row with no file (None) included."""
        def rows():
            by_file = "SELECT f.path, %s FROM %s x LEFT JOIN files f ON f.id = x.%s"
            return [sorted(map(repr, map(tuple, self.idx.db.execute(q)))) for q in (
                "SELECT path, blob, kind FROM files",
                by_file % ("x.path, x.title, x.body", "docs", "rowid"),
                by_file % ("x.name, x.kind, x.line", "symbols", "file"),
                by_file % ("x.name, x.line, x.col, x.role", "occ", "file"),
                by_file % ("x.spec, x.kind", "deps", "file"),
                "SELECT * FROM commits", "SELECT * FROM commits_fts")]
        now = rows()
        self.idx.refresh(rebuild=True)
        self.assertEqual(now, rows())

    def test_two_refreshes_that_find_the_same_new_file_both_finish(self):
        write(self.repo, "src/new.py", "import lease\n\ndef sample():\n    pass\n")
        self.commit("new file")
        self.refresh_beside("_cat")
        self.assert_index_is_whole()

    def test_two_refreshes_that_find_the_same_changed_file_both_finish(self):
        write(self.repo, "src/lease.py", "def shorten_lease(x):\n    return x\n")
        self.commit("lease: shorten")
        self.refresh_beside("_drop")
        self.assert_index_is_whole()

    def test_a_refresh_waits_out_a_whole_build_and_only_when_head_moved(self):
        wait = self.idx.db.execute("PRAGMA busy_timeout").fetchone()[0]
        self.assertGreaterEqual(wait, 30000)  # a whole build takes 12 s on the largest repo
        self.idx.db.execute("PRAGMA busy_timeout = 0")
        writer = self.other().db
        writer.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.idx.refresh()["files"], 0)  # nothing to write: no lock
        write(self.repo, "src/new.py", "def sample():\n    pass\n")
        self.commit("new file")
        with self.assertRaises(sqlite3.OperationalError):
            self.idx.refresh()
        writer.rollback()
        self.assertEqual(self.idx.refresh()["files"], 1)
        self.assert_index_is_whole()

    # -- two opens at once -------------------------------------------------------
    def open_beside(self, step):
        """An index another version built is opened by two processes. The other one opens
        and refreshes it just before the first one's statement number `step`, or once the
        first is done if it is locked out there. -> how many statements the first ran."""
        first, other, ran, waits = self.other(), self.other(), [], [True]
        with self.idx.db as db:
            db.execute("UPDATE meta SET value = 'another' WHERE key = 'schema'")
        first.db.close()
        first.db = sqlite3.connect(str(self.repo / ".quorum" / "index.db"), factory=Stepped)
        other.db.execute("PRAGMA busy_timeout = 0")

        def open_other():
            other._schema()
            other.refresh()
            waits.clear()

        def before():
            ran.append(1)
            if len(ran) == step + 1:
                try:
                    open_other()
                except sqlite3.OperationalError as e:
                    self.assertEqual(str(e), "database is locked")
        first.db.before = before
        first._schema()
        if waits:
            open_other()
        return len(ran)

    def test_two_opens_of_another_versions_index_leave_it_whole(self):
        """One went on dropping tables the other had refilled: files full and occ empty,
        and with the head on record no later refresh sees anything to do."""
        for step in range(self.open_beside(-1)):
            with self.subTest(step=step):
                self.open_beside(step)
                self.assert_index_is_whole()

    def test_opening_a_current_index_waits_for_no_writer(self):
        self.addCleanup(setattr, ri, "LOCK_WAIT", ri.LOCK_WAIT)
        ri.LOCK_WAIT = 0
        self.other().db.execute("BEGIN IMMEDIATE")
        reader = self.other()
        self.assertEqual(reader.refresh()["files"], 0)
        self.assertTrue(reader.symbol("LeaseBook"))

    def test_an_index_that_lost_a_table_is_built_again(self):
        self.idx.db.execute("DROP TABLE symbols")
        self.other().refresh()
        self.assert_index_is_whole()


class OptInCase(unittest.TestCase):
    """A repo is indexed only if allowlisted (vault-driven) or opted in (.quorum/)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "beta"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        write(self.repo, "a.md", "hello\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "c")

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args, cwd=None):
        env = dict(ENV, QUORUM_VAULT=str(Path(self.tmp.name) / "no-vault"))
        return subprocess.run([sys.executable, str(HERE / "quorum_cli.py")] + list(args),
                              cwd=str(cwd or self.repo), env=env, capture_output=True, text=True)

    def test_a_repo_without_quorum_dir_is_refused_from_inside(self):
        p = self.cli("repo", "q", "hello")
        self.assertEqual((p.returncode, "not opted in" in p.stderr), (1, True), p.stderr)
        self.assertFalse((self.repo / ".quorum").exists())
        self.assertFalse((Path(self.tmp.name) / "no-vault").exists())

    def test_an_opted_in_repo_works_with_no_vault(self):
        (self.repo / ".quorum").mkdir()
        p = self.cli("repo", "q", "hello")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("a.md", p.stdout)

    def test_sym_from_inside_an_opted_in_repo(self):
        (self.repo / ".quorum").mkdir()
        write(self.repo, "m.py", "def hello_world():\n    pass\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "m")
        p = self.cli("sym", "hello_w")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("m.py:1", p.stdout)

    def test_where_from_inside_an_opted_in_repo(self):
        (self.repo / ".quorum").mkdir()
        write(self.repo, "m.py", "def hello_world():\n    pass\n\nhello_world()\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "m")
        p = self.cli("where", "hello_world")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("m.py:1", p.stdout)
        self.assertIn("m.py:4", p.stdout)
        self.assertIn("1 def · 1 ref", p.stdout)

    def test_where_caps_its_output_and_collapses_the_rest_per_file(self):
        (self.repo / ".quorum").mkdir()
        write(self.repo, "m.py", "def hello_world():\n    pass\n" + "hello_world()\n" * 5)
        write(self.repo, "n.py", "hello_world()\n" * 3)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "m")
        p = self.cli("where", "hello_world", "--limit", "2")
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(sum(1 for ln in lines if ln.startswith(("beta  ref", "beta  def"))), 2,
                         p.stdout)
        self.assertIn("+ m.py: 4 more", p.stdout)
        self.assertIn("+ n.py: 3 more", p.stdout)
        self.assertIn("1 def · 8 refs", p.stdout)
        full = self.cli("where", "hello_world", "--limit", "0").stdout.splitlines()
        self.assertEqual(sum(1 for ln in full if ln.startswith(("beta  ref", "beta  def"))), 9)


class WhereCase(unittest.TestCase):
    """`where`: every place an identifier occurs in the committed code, by role."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "gamma"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        write(self.repo, "src/sweep.rs",
              "use crate::cfg::Config;\n"
              "/* sweep_once is the loop body\n   (see sweep_once below) */\n"
              "pub fn sweep_once<'a>(cfg: &'a Config) -> u64 {\n"
              "    let label = \"sweep_once\";\n"
              "    let c: char = 'x';\n"
              "    label.len() as u64\n}\n")
        write(self.repo, "src/main.rs",
              "use crate::sweep::sweep_once;\n"
              "fn main() {\n"
              "    // call sweep_once forever\n"
              "    loop { sweep_once(&cfg); }\n"
              "    let raw = r#\"sweep_once \"quoted\"\"#;\n"
              "}\n")
        write(self.repo, "lib/book.py",
              "from lib.sweep import sweep_once\n\n"
              "class Book:\n"
              "    \"\"\"Book wraps sweep_once.\"\"\"\n"
              "    def total(self):\n"
              "        return sweep_once(self)  # sweep_once again\n"
              "\n"
              "def Total():\n"
              "    return 1\n")
        write(self.repo, "web/app.ts",
              "import { sweepOnce } from './api';\n"
              "export const run = () => sweepOnce(`${sweepOnce.name}`);\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "first")
        self.idx = ri.RepoIndex(self.repo)
        self.idx.refresh()

    def tearDown(self):
        self.idx.close()
        self.tmp.cleanup()

    def where(self, name):
        return [(h["role"], "%s:%d" % (h["path"], h["line"])) for h in self.idx.where(name)["hits"]]

    def test_every_occurrence_by_role_definitions_first(self):
        self.assertEqual(self.where("sweep_once"), [
            ("def", "src/sweep.rs:4"),
            ("import", "lib/book.py:1"),
            ("import", "src/main.rs:1"),
            ("ref", "lib/book.py:6"),
            ("ref", "src/main.rs:4"),
            ("text", "lib/book.py:4"),
            ("text", "lib/book.py:6"),
            ("text", "src/main.rs:3"),
            ("text", "src/main.rs:5"),
            ("text", "src/sweep.rs:2"),
            ("text", "src/sweep.rs:3"),
            ("text", "src/sweep.rs:5"),
        ])

    def test_a_hit_carries_its_line_text_and_column(self):
        h = [h for h in self.idx.where("sweep_once")["hits"] if h["role"] == "ref"][1]
        self.assertEqual((h["text"], h["col"]), ("loop { sweep_once(&cfg); }", 12))

    def test_rust_lifetimes_and_char_literals_do_not_open_a_string(self):
        self.assertIn(("ref", "src/sweep.rs:4"), self.where("cfg"))
        self.assertIn(("ref", "src/sweep.rs:4"), self.where("Config"))
        self.assertIn(("ref", "src/sweep.rs:7"), self.where("label"))

    def test_a_backslash_newline_inside_a_string_does_not_end_it(self):
        text = 'assert!(ok, "first \\\n   second");\nlet after_it = f("x");\n'
        self.assertIn(("after_it", 3, 5, "ref"), ri.occurrences_of("t.rs", text, set()))

    def roles(self, path, text, name):
        return [(ln, role) for n, ln, _, role in ri.occurrences_of(path, text, set()) if n == name]

    def test_nested_templates_and_braces_inside_an_interpolation(self):
        text = ("const a = `x ${ok ? `y ${inner}` : fn({k: 1})} z`;\n"
                "const after_it = `w`;\n")
        self.assertEqual(self.roles("t.ts", text, "inner"), [(1, "ref")])
        self.assertEqual(self.roles("t.ts", text, "after_it"), [(2, "ref")])

    def test_a_regex_literal_holding_a_quote_does_not_open_a_string(self):
        text = "const re = /[`'\"]/g;\nconst after_it = re.test(s);\n"
        self.assertEqual(self.roles("t.ts", text, "after_it"), [(2, "ref")])

    def test_cpp_raw_string_and_rust_raw_string(self):
        cpp = 'auto q = R"SQL(\n  SELECT "x" FROM t_name;\n)SQL";\nint after_it = 1;\n'
        self.assertEqual(self.roles("t.cc", cpp, "t_name"), [(2, "text")])
        self.assertEqual(self.roles("t.cc", cpp, "after_it"), [(4, "ref")])
        rs = 'let q = r#"say "t_name""#;\nlet after_it = 1;\n'
        self.assertEqual(self.roles("t.rs", rs, "t_name"), [(1, "text")])
        self.assertEqual(self.roles("t.rs", rs, "after_it"), [(2, "ref")])

    def test_a_shell_heredoc_is_text(self):
        sh = "cat <<'EOF' > out_file\nit's run_once here\nEOF\nrun_once \"$after_it\"\n"
        self.assertEqual(self.roles("t.sh", sh, "run_once"), [(2, "text"), (4, "ref")])
        self.assertEqual(self.roles("t.sh", sh, "out_file"), [(1, "ref")])
        self.assertEqual(self.roles("t.sh", sh, "after_it"), [(4, "ref")])

    def test_a_keyword_of_one_language_is_an_identifier_in_another(self):
        ts = "const key = store.get(key) as Map;\nmodule.exports = { key };\n"
        names = {n for n, _, _, _ in ri.occurrences_of("a.ts", ts, set())}
        self.assertTrue({"key", "store", "module"} <= names, names)
        mv = "module p::m {\n    struct S has key, store { id: UID }\n}\n"
        names = {n for n, _, _, _ in ri.occurrences_of("a.move", mv, set())}
        self.assertEqual((names & {"key", "store", "module"}, "UID" in names), (set(), True))

    def test_where_says_when_the_name_is_a_skipped_keyword(self):
        r = self.idx.where("fn")
        self.assertIn("rs", r["keyword_in"])
        self.assertEqual(self.idx.where("sweep_once")["keyword_in"], [])

    def test_shell_double_quotes_hide_apostrophes_and_hashes(self):
        for sh in ('x="a #not_comment" ; run_it\n',
                   'echo "it\'s here"\nrun_it x\nlater=\'q\'\n',
                   "best=\\'$B\\'\nrun_it x\n",
                   'n=${#arr[@]}\nrun_it x\n'):
            self.assertEqual([r for ln, r in self.roles("t.sh", sh, "run_it")], ["ref"], sh)

    def test_where_text_is_read_only_for_the_hits_shown(self):
        r = self.idx.where("sweep_once", limit=2)
        self.assertEqual(len(r["hits"]), 12)
        self.assertEqual([bool(h["text"]) for h in r["hits"][:3]], [True, True, False])

    def test_template_interpolation_is_code(self):
        self.assertEqual(self.where("sweepOnce"),
                         [("import", "web/app.ts:1"), ("ref", "web/app.ts:2")])

    def test_exact_case_first_else_case_insensitive(self):
        r = self.idx.where("total")
        self.assertEqual((r["exact"], [h["line"] for h in r["hits"]]), (True, [5]))
        r = self.idx.where("TOTAL")
        self.assertEqual((r["exact"], sorted(h["line"] for h in r["hits"])), (False, [5, 8]))

    def test_a_qualified_name_looks_up_its_last_part(self):
        self.assertEqual(self.where("crate::sweep::sweep_once"), self.where("sweep_once"))
        self.assertEqual(self.where("Book.total"), self.where("total"))

    def test_prose_words_in_comments_and_strings_are_not_stored(self):
        self.assertEqual((self.where("forever"), self.where("quoted"), self.where("wraps")),
                         ([], [], []))

    def test_keywords_and_one_letter_names_are_not_stored(self):
        self.assertEqual((self.where("fn"), self.where("c")), ([], []))

    def test_a_changed_file_is_reindexed(self):
        write(self.repo, "src/main.rs", "fn main() {}\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "drop the call")
        self.idx.refresh()
        self.assertNotIn("src/main.rs", {p.split(":")[0] for _, p in self.where("sweep_once")})

    def test_an_uncommitted_edit_marks_its_hits_dirty(self):
        write(self.repo, "src/main.rs", "fn main() {}\n")
        dirty = {h["path"]: h["dirty"] for h in self.idx.where("sweep_once")["hits"]}
        self.assertEqual((dirty["src/main.rs"], dirty["src/sweep.rs"]), (True, False))


class AffectedCase(unittest.TestCase):
    """`affected`: the tests a change reaches through imports (files) or packages."""

    FILES = {
        # python: absolute from the importer's ancestors, relative, package __init__
        "lib/__init__.py": "",
        "lib/core.py": "def base():\n    return 1\n",
        "lib/util.py": "from lib import core\n\ndef helper():\n    return core.base()\n",
        "lib/rel.py": "from .core import base\n",
        "tests/test_util.py": "from lib.util import helper\n",
        "tests/test_rel.py": "import lib.rel as r\n",
        "tests/test_other.py": "import json\n",
        # ts: relative (.js → .ts), workspace package by name + exports subpath
        "packages/core/package.json": '{"name": "@x/core", "exports": {".": "./src/index.ts",'
                                      ' "./extra": {"import": "./src/extra.ts"}}}\n',
        "packages/core/src/index.ts": "export * from './money.js';\n",
        "packages/core/src/money.ts": "export const money = 1;\n",
        "packages/core/src/extra.ts": "export const extra = 2;\n",
        "apps/web/src/view.tsx": "import { money } from '@x/core';\nexport const View = money;\n",
        "apps/web/src/view.test.tsx": "import { View } from './view';\n",
        "apps/web/e2e/extra.spec.ts": "const { extra } = require('@x/core/extra');\n",
        # c++: include by the importer's dir, else by a unique path suffix
        "src/book.h": "struct Book {};\n",
        "src/book.cc": '#include "book.h"\n#include <vector>\n',
        "tests/book_test.cc": '#include "book.h"\n',
        # shell: source / .
        "scripts/lib.sh": "say() { echo hi; }\n",
        "scripts/gate.sh": 'source "$(dirname "$0")/lib.sh"\n',
        "tests/gate_test.sh": ". ../scripts/gate.sh\n",
        # rust: crate-level, path deps
        "crates/a/Cargo.toml": '[package]\nname = "a"\n',
        "crates/a/src/lib.rs": "mod inner;\n",
        "crates/a/src/inner.rs": "pub fn f() {}\n",
        "crates/a/tests/it.rs": "#[test]\nfn t() { a::f(); }\n",
        "crates/b/Cargo.toml": '[package]\nname = "b"\n[dependencies]\na = { path = "../a" }\n',
        "crates/b/src/lib.rs": "pub fn g() {}\n",
        "crates/b/tests/b_it.rs": "#[test]\nfn t() {}\n",
        # move: package-level, local deps
        "move/p/Move.toml": '[package]\nname = "p"\n',
        "move/p/sources/p.move": "module p::p { public fun f() {} }\n",
        "move/p/tests/p_tests.move": "#[test_only]\nmodule p::p_tests {}\n",
        "move/q/Move.toml": '[package]\nname = "q"\n[dependencies]\np = { local = "../p" }\n',
        "move/q/sources/q.move": "module q::q {}\n",
        "README.md": "# delta\n",
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name) / "delta"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        for rel, text in self.FILES.items():
            write(self.repo, rel, text)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "first")
        self.idx = ri.RepoIndex(self.repo)
        self.idx.refresh()

    def tearDown(self):
        self.idx.close()
        self.tmp.cleanup()

    def tests(self, *changed):
        return sorted(t["path"] for t in self.idx.affected(list(changed))["tests"])

    def test_python_through_an_absolute_import_chain(self):
        self.assertEqual(self.tests("lib/core.py"), ["tests/test_rel.py", "tests/test_util.py"])

    def test_a_hit_names_its_changed_origin_and_hop_count(self):
        t = {t["path"]: t for t in self.idx.affected(["lib/core.py"])["tests"]}
        self.assertEqual((t["tests/test_util.py"]["origin"], t["tests/test_util.py"]["hops"]),
                         ("lib/core.py", 2))

    def test_a_changed_test_is_its_own_hit(self):
        self.assertEqual(self.tests("tests/test_other.py"), ["tests/test_other.py"])

    def test_ts_through_a_workspace_package_and_its_reexport(self):
        self.assertEqual(self.tests("packages/core/src/money.ts"), ["apps/web/src/view.test.tsx"])

    def test_a_package_name_two_dirs_share_resolves_to_the_nearer(self):
        tree = ri.repo_deps.Tree(
            ["packages/core/src/index.ts", "parked/x/packages/core/src/index.ts"],
            {"packages/core/package.json": '{"name": "@x/core"}',
             "parked/x/packages/core/package.json": '{"name": "@x/core"}'})
        self.assertEqual(ri.repo_deps.resolve(tree, "apps/web/a.ts", "@x/core", "js"),
                         ["packages/core/src/index.ts"])
        self.assertEqual(ri.repo_deps.resolve(tree, "parked/x/apps/web/a.ts", "@x/core", "js"),
                         ["parked/x/packages/core/src/index.ts"])

    def test_exports_into_an_untracked_dist_fall_back_to_the_source(self):
        tree = ri.repo_deps.Tree(
            ["packages/v/src/index.ts", "packages/v/src/chain.ts"],
            {"packages/v/package.json": '{"name": "v", "main": "./dist/index.js", "exports":'
                                        ' {".": "./dist/index.js", "./chain": "./dist/chain.js"}}'})
        self.assertEqual(ri.repo_deps.resolve(tree, "a.ts", "v", "js"), ["packages/v/src/index.ts"])
        self.assertEqual(ri.repo_deps.resolve(tree, "a.ts", "v/chain", "js"),
                         ["packages/v/src/chain.ts"])

    def test_two_changed_files_on_one_chain_both_reach_the_test(self):
        r = self.idx.affected(["lib/core.py", "lib/util.py", "lib/rel.py"])
        t = {t["path"]: t for t in r["tests"]}
        self.assertEqual((r["unreached"], t["tests/test_util.py"]["origin"],
                          t["tests/test_util.py"]["hops"]), ([], "lib/util.py", 1))

    def test_ts_through_an_exports_subpath(self):
        self.assertEqual(self.tests("packages/core/src/extra.ts"), ["apps/web/e2e/extra.spec.ts"])

    def test_cpp_include_and_shell_source(self):
        self.assertEqual(self.tests("src/book.h"), ["tests/book_test.cc"])
        self.assertEqual(self.tests("scripts/lib.sh"), ["tests/gate_test.sh"])

    def test_rust_is_by_crate_and_follows_path_dependents(self):
        r = self.idx.affected(["crates/a/src/inner.rs"])
        self.assertEqual(sorted(p["path"] for p in r["packages"]), ["crates/a", "crates/b"])
        self.assertEqual(sorted(t["path"] for t in r["tests"]),
                         ["crates/a/tests/it.rs", "crates/b/tests/b_it.rs"])
        r = self.idx.affected(["crates/b/src/lib.rs"])
        self.assertEqual([p["path"] for p in r["packages"]], ["crates/b"])

    def test_move_is_by_package_and_follows_local_dependents(self):
        r = self.idx.affected(["move/p/sources/p.move"])
        self.assertEqual(sorted(p["path"] for p in r["packages"]), ["move/p", "move/q"])
        self.assertEqual([t["path"] for t in r["tests"]], ["move/p/tests/p_tests.move"])

    def test_a_change_no_test_reaches_is_reported(self):
        r = self.idx.affected(["README.md", "lib/core.py"])
        self.assertEqual(r["unreached"], ["README.md"])

    def test_a_changed_file_named_from_a_subdir_or_absolute_path(self):
        self.assertEqual(self.tests(str(self.repo / "lib" / "core.py")),
                         ["tests/test_rel.py", "tests/test_util.py"])

    def test_the_default_change_set_is_the_uncommitted_edits(self):
        write(self.repo, "lib/core.py", "def base():\n    return 2\n")
        write(self.repo, "lib/new.py", "x = 1\n")
        self.assertEqual(sorted(self.idx.changed_files()), ["lib/core.py", "lib/new.py"])
        (self.repo / ".quorum").mkdir(exist_ok=True)
        p = subprocess.run([sys.executable, str(HERE / "quorum_cli.py"), "affected", "--quiet"],
                           cwd=str(self.repo), capture_output=True, text=True,
                           env=dict(ENV, QUORUM_VAULT=str(Path(self.tmp.name) / "no-vault")))
        self.assertEqual((p.returncode, p.stdout.split()),
                         (0, ["tests/test_rel.py", "tests/test_util.py"]), p.stderr)

    def test_test_path_conventions(self):
        for p in ("tests/x.rs", "a/test_x.py", "a/x_test.py", "a/x.test.ts", "a/x.spec.tsx",
                  "a/x_test.go", "a/__tests__/x.js", "e2e/x.mts", "a/x_unittest.cc"):
            self.assertTrue(ri.is_test_path(p), p)
        for p in ("a/latest.py", "a/contest.ts", "src/testing_utils.rs"):
            self.assertFalse(ri.is_test_path(p), p)


class FromTheVaultCase(unittest.TestCase):
    """Repo verbs run from the vault's cwd (the overnight's): the vault is a git repo whose
    .quorum/ holds the vault index, not a repo opt-in."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.repo = self.home / "nonvis" / "alpha"
        self.vault = self.home / "vault"
        for rel, text in {"lib/__init__.py": "", "lib/core.py": "def core_fn():\n    return 1\n",
                          "tests/test_core.py": "from lib.core import core_fn\n"}.items():
            write(self.repo, rel, text)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "c")
        write(self.vault, "06_Metadata/quorum-repos.txt", "alpha\n")
        write(self.vault, "Note.md", "Runs `~/nonvis/alpha/lib/core.py`; core_fn lives there.\n")
        git(self.vault, "init", "-q", "-b", "main")
        git(self.vault, "add", ".")
        git(self.vault, "commit", "-q", "-m", "v")
        (self.vault / ".quorum").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args):
        env = dict(ENV, HOME=str(self.home), QUORUM_VAULT=str(self.vault),
                   QUORUM_MEMORY=str(self.home / "mem"))
        return subprocess.run([sys.executable, str(HERE / "quorum_cli.py")] + list(args),
                              cwd=str(self.vault), env=env, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL)

    def test_where_from_the_vault_searches_the_allowlisted_repos(self):
        p = self.cli("where", "core_fn")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("alpha  def    lib/core.py:1", p.stdout)
        self.assertNotIn("Note.md", p.stdout)

    def test_a_repo_verb_from_the_vault_leaves_the_vault_index_alone(self):
        self.assertEqual(self.cli("q", "core_fn").returncode, 0)
        self.cli("where", "core_fn")
        import sqlite3
        db = sqlite3.connect(str(self.vault / ".quorum" / "index.db"))
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        db.close()
        self.assertNotIn("symbols", tables)

    def test_affected_reads_a_repo_relative_path_against_the_named_repo(self):
        p = self.cli("affected", "--repo", "alpha", "lib/core.py")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("tests/test_core.py", p.stdout)

    def test_affected_refuses_a_path_outside_its_repo(self):
        p = self.cli("affected", "--repo", "alpha", str(self.vault / "Note.md"))
        self.assertEqual((p.returncode, "not in alpha" in p.stderr), (1, True), p.stderr)

    def test_affected_from_the_vault_asks_for_a_repo(self):
        p = self.cli("affected", "lib/core.py")
        self.assertEqual((p.returncode, "--repo" in p.stderr), (1, True), p.stderr)


if __name__ == "__main__":
    unittest.main()
