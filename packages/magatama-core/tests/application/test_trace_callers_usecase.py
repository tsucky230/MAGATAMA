"""関数を起点に comP の索引で呼び出し元をたどる道具(trace_callers)のテスト。

契約: trace_callers_usecase.py の docstring(2026-11-28)。設計は tasks/plan.md。
comP の index.db の表の形は、comP 0.12.3 以降の実物(MAGATAMA 自身の .comp/index.db)と同じ列にしている。
設計役(Claude メイン)が持ち主のテストで、実装役は変更しない。
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from magatama_core.application.usecases.trace_callers_usecase import (
    LIMITATIONS,
    TraceCallersUseCase,
)

LIB = "def render(x):\n    return render(x)\n\n\n\n\n\n\nclass View:\n    def render(self):\n        pass\n"
APP = "def main():\n    handle()\n\n\ndef handle():\n    render(1)\n"
WEB = "// boot\nexport function boot() { handle(); }\n"

FILES = {
    1: ("src/lib.py", LIB, "python"),
    2: ("src/app.py", APP, "python"),
    3: ("web/x.js", WEB, "javascript"),
}

# (id, file_id, name, kind, line, scope, is_exported)
NODES = [
    (1, 1, "render", "function", 1, None, 0),
    (2, 1, "render", "function", 10, "View", 0),
    (3, 1, "View", "class", 9, None, 0),
    (4, 1, "parse", "function", 20, None, 0),
    (9, 1, "render", "property", 30, None, 0),  # kind が対象外なので候補にしない
    (5, 2, "main", "function", 1, None, 0),
    (6, 2, "handle", "function", 5, None, 0),
    (7, 2, "cli", "function", 12, None, 0),
    (8, 3, "boot", "function", 2, None, 1),
]

# (from, to, kind)
EDGES = [
    (6, 1, "function_call"),  # handle → render
    (5, 6, "function_call"),  # main → handle
    (7, 5, "function_call"),  # cli → main
    (8, 6, "function_call"),  # boot → handle
    (1, 1, "function_call"),  # 自分への辺は無視
    (5, 4, "import"),  # import の辺はたどらない
]


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build(
    root: Path,
    nodes=NODES,
    edges=EDGES,
    metadata: dict[str, str] | None = None,
    files=FILES,
    indexed: dict[int, int] | None = None,
) -> Path:
    """root に作業フォルダ(ファイルと .comp/index.db)を作る。"""
    for path, text, _ in files.values():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    (root / ".comp").mkdir(parents=True, exist_ok=True)
    db = root / ".comp" / "index.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT NOT NULL, hash TEXT NOT NULL,
            language TEXT NOT NULL, last_indexed INTEGER NOT NULL DEFAULT 0, char_count INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE nodes (id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
            line INTEGER NOT NULL, col INTEGER NOT NULL, scope TEXT, is_exported INTEGER DEFAULT 0, signature TEXT);
        CREATE TABLE edges (from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, kind TEXT NOT NULL,
            PRIMARY KEY (from_id, to_id, kind));
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
        """
    )
    for fid, (path, text, language) in files.items():
        conn.execute(
            "INSERT INTO files (id, path, hash, language, last_indexed) VALUES (?, ?, ?, ?, ?)",
            (fid, path, sha(text), language, (indexed or {}).get(fid, 0)),
        )
    for nid, fid, name, kind, line, scope, exported in nodes:
        conn.execute(
            "INSERT INTO nodes VALUES (?, ?, ?, ?, ?, 1, ?, ?, NULL)",
            (nid, fid, name, kind, line, scope, exported),
        )
    conn.executemany("INSERT INTO edges VALUES (?, ?, ?)", edges)
    meta = {"version": "2", "schema_version": "1"} if metadata is None else metadata
    conn.executemany("INSERT INTO metadata VALUES (?, ?)", list(meta.items()))
    conn.commit()
    conn.close()
    return root


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    return build(tmp_path / "ws")


def run(
    ws: Path,
    file: str = "src/lib.py",
    function: str = "render",
    line: int | None = 1,
    depth: int = 3,
):
    return TraceCallersUseCase().execute(ws, file, function, line=line, depth=depth).to_dict()


def node_rows(data: dict) -> list[tuple]:
    return [(n["id"], n["depth"]) for n in data["nodes"]]


def edge_rows(data: dict) -> list[tuple]:
    return [(e["from"], e["to"], e["relation"]) for e in data["edges"]]


# ---------------------------------------------------------------- 一意に特定できて、たどれる


def test_unique_function_with_line_is_traced(ws: Path) -> None:
    data = run(ws)
    assert (data["status"], data["reason"]) == ("found", None)
    assert data["start"] == {
        "id": "n1",
        "name": "render",
        "scope": None,
        "file": "src/lib.py",
        "line": 1,
        "kind": "function",
        "is_exported": None,
    }
    assert node_rows(data) == [("n6", 1), ("n5", 2), ("n8", 2), ("n7", 3)]
    assert edge_rows(data) == [
        ("n5", "n6", "function_call"),
        ("n6", "n1", "function_call"),
        ("n7", "n5", "function_call"),
        ("n8", "n6", "function_call"),
    ]
    assert data["truncated"] is False
    assert data["depth_analyzed"] == 3
    assert data["limitations"] == list(LIMITATIONS)
    assert data["candidates"] == []
    assert data["errors"] == []


def test_node_fields_and_is_exported(ws: Path) -> None:
    nodes = {n["id"]: n for n in run(ws)["nodes"]}
    assert nodes["n8"] == {
        "id": "n8",
        "name": "boot",
        "scope": None,
        "file": "web/x.js",
        "line": 2,
        "kind": "function",
        "is_exported": True,
        "depth": 2,
        "stale": False,
    }
    assert nodes["n6"]["is_exported"] is None  # comP の 0 を「公開されていない」として出さない
    assert nodes["n6"]["stale"] is False


def test_scope_dot_name_selects_the_method(ws: Path) -> None:
    data = run(ws, function="View.render", line=None)
    assert data["status"] == "no_indexed_callers"
    assert data["start"]["id"] == "n2"
    assert data["start"]["scope"] == "View"
    assert (data["nodes"], data["edges"]) == ([], [])
    assert data["limitations"] == list(LIMITATIONS)


def test_import_edges_are_not_callers(ws: Path) -> None:
    data = run(ws, function="parse", line=None)
    assert data["status"] == "no_indexed_callers"
    assert data["start"]["id"] == "n4"


def test_class_body_cannot_be_the_start(ws: Path) -> None:
    # クラス本体の利用は読み込み時に動く。クラスの呼び出し元をたどると経路を誤る
    data = run(ws, function="View", line=9)
    assert (data["status"], data["reason"], data["start"]) == ("unresolved", "class_body", None)
    assert [(c["id"], c["kind"]) for c in data["candidates"]] == [("n3", "class")]
    assert (data["nodes"], data["limitations"]) == ([], [])


# ---------------------------------------------------------------- 利用の地図の出力をそのまま渡す(結合)

USAGE_JS = (
    'const _ = require("lodash");\n'  # 1
    "export function f() {\n"  # 2
    '  return _.template("a");\n'  # 3
    "}\n"  # 4
    "class K {\n"  # 5
    '  m() { return _.template("b"); }\n'  # 6
    '  static p = _.template("c");\n'  # 7
    "}\n"  # 8
    'const arrow = () => _.template("d");\n'  # 9
    "function outer() {\n"  # 10
    '  function inner() { return _.template("e"); }\n'  # 11
    '  [1].map(() => _.template("g"));\n'  # 12
    "  return inner;\n"  # 13
    "}\n"  # 14
    "function arrow2() {}\n"  # 15 arrow と取り違えない別名の関数
    "f(); new K().m(); outer();\n"  # 16
)

# comP の parser.rs が USAGE_JS から作るノード(function_declaration・class_declaration・method_definition だけ)と、
# dependency.rs の「呼び出しの行より上でいちばん近い宣言」で作られる辺
USAGE_NODES = [
    (1, 1, "f", "function", 2, None, 1),
    (2, 1, "K", "class", 5, None, 0),
    (3, 1, "m", "method", 6, "K", 0),
    (4, 1, "outer", "function", 10, None, 0),
    (5, 1, "inner", "function", 11, "outer", 0),
    (6, 1, "arrow2", "function", 15, None, 0),
]
USAGE_EDGES = [(6, 1, "function_call"), (6, 3, "function_call"), (6, 4, "function_call")]


@pytest.mark.parametrize(
    "use_line, expected",
    [
        (3, ("found", None, "n1")),  # 関数
        (6, ("found", None, "n3")),  # メソッド(enclosing は "m"、line で一意)
        (7, ("unresolved", "class_body", None)),  # クラスのフィールド
        (9, ("unresolved", "not_found", None)),  # arrow は comP のノードにならない
        (11, ("no_indexed_callers", None, "n5")),  # 入れ子の関数(comP の scope は outer)
        (12, ("found", None, "n4")),  # 無名のコールバックは外側の関数に透過
    ],
)
def test_usage_output_feeds_trace_callers(tmp_path: Path, use_line: int, expected: tuple) -> None:
    from magatama_core.application.usecases.external_usage_usecase import analyze_source

    ws = build(
        tmp_path / "ws",
        nodes=USAGE_NODES,
        edges=USAGE_EDGES,
        files={1: ("web/a.js", USAGE_JS, "javascript")},
    )
    uses = [
        u
        for u in analyze_source("javascript", "web/a.js", USAGE_JS, include_args=True).uses
        if u.line == use_line
    ]
    assert len(uses) == 1
    use = uses[0]
    data = run(ws, file="web/a.js", function=use.enclosing, line=use.enclosing_line)
    start_id = data["start"]["id"] if data["start"] else None
    assert (data["status"], data["reason"], start_id) == expected


def test_windows_separators_in_file(ws: Path) -> None:
    assert run(ws, file="src\\lib.py")["status"] == "found"


# ---------------------------------------------------------------- 深さ


@pytest.mark.parametrize(
    "depth, expected_nodes, truncated",
    [
        (1, [("n6", 1)], True),
        (2, [("n6", 1), ("n5", 2), ("n8", 2)], True),
        (3, [("n6", 1), ("n5", 2), ("n8", 2), ("n7", 3)], False),
        (4, [("n6", 1), ("n5", 2), ("n8", 2), ("n7", 3)], False),
    ],
)
def test_depth_limits_and_truncated(
    ws: Path, depth: int, expected_nodes: list, truncated: bool
) -> None:
    data = run(ws, depth=depth)
    assert node_rows(data) == expected_nodes
    assert data["truncated"] is truncated
    assert data["depth_analyzed"] == depth


def test_depth_one_edges_only_into_the_start(ws: Path) -> None:
    assert edge_rows(run(ws, depth=1)) == [("n6", "n1", "function_call")]


@pytest.mark.parametrize("depth, clamped", [(0, 1), (-5, 1), (10, 10), (99, 10)])
def test_depth_is_clamped(ws: Path, depth: int, clamped: int) -> None:
    assert run(ws, depth=depth)["depth_analyzed"] == clamped


def test_cycle_terminates_and_keeps_back_edge(tmp_path: Path) -> None:
    ws = build(tmp_path / "ws", edges=[*EDGES, (1, 6, "function_call")])  # render → handle で循環
    data = run(ws)
    assert data["status"] == "found"
    assert node_rows(data) == [("n6", 1), ("n5", 2), ("n8", 2), ("n7", 3)]
    assert ("n1", "n6", "function_call") in edge_rows(data)
    assert all(n["id"] != "n1" for n in data["nodes"])


# ---------------------------------------------------------------- 特定できない


def test_same_name_without_line_is_ambiguous(ws: Path) -> None:
    data = run(ws, line=None)
    assert (data["status"], data["reason"]) == ("unresolved", "ambiguous")
    assert [(c["id"], c["line"], c["scope"]) for c in data["candidates"]] == [
        ("n1", 1, None),
        ("n2", 10, "View"),
    ]
    assert all("depth" not in c and "stale" not in c for c in data["candidates"])
    assert (data["start"], data["nodes"], data["edges"], data["limitations"]) == (None, [], [], [])
    assert data["errors"]


def test_missing_function_is_not_found(ws: Path) -> None:
    data = run(ws, function="missing", line=None)
    assert (data["status"], data["reason"], data["candidates"]) == ("unresolved", "not_found", [])


def test_line_mismatch_is_not_found_even_if_name_matches(ws: Path) -> None:
    # arrow 関数など comP にノードがないものを、同名の別のノードと取り違えない
    data = run(ws, line=4)
    assert (data["status"], data["reason"]) == ("unresolved", "not_found")
    assert [c["id"] for c in data["candidates"]] == ["n1", "n2"]


def test_wrong_scope_is_not_found(ws: Path) -> None:
    data = run(ws, function="Other.render", line=None)
    assert data["reason"] == "not_found"
    # candidates は名前だけで集める(scope・line では絞らない)。kind が対象外の n9 は入らない
    assert [c["id"] for c in data["candidates"]] == ["n1", "n2"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"depth": "3"},
        {"depth": None},
        {"depth": True},
        {"line": "1"},
        {"line": 1.0},
        {"line": False},
    ],
)
def test_wrong_types_raise(ws: Path, kwargs: dict) -> None:
    with pytest.raises(ValueError):
        TraceCallersUseCase().execute(ws, "src/lib.py", "render", **kwargs)


def test_version_is_checked_before_reading_files(tmp_path: Path) -> None:
    (tmp_path / ".comp").mkdir()
    conn = sqlite3.connect(tmp_path / ".comp" / "index.db")
    conn.executescript(
        """
        CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT NOT NULL);
        CREATE TABLE nodes (id INTEGER PRIMARY KEY);
        CREATE TABLE edges (from_id INTEGER, to_id INTEGER, kind TEXT);
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO metadata VALUES ('schema_version', '2');
        """
    )
    conn.commit()
    conn.close()
    data = run(tmp_path)
    assert (data["status"], data["reason"]) == ("unknown", "unsupported_index_version")


# ---------------------------------------------------------------- コンストラクタ(生成の辺はクラスに入る)

CTOR_FILES = {
    1: ("src/bench.py", "class Benchmark:\n    def __init__(self):\n        pass\n", "python"),
    2: ("src/run.py", "def main():\n    return Benchmark()\n", "python"),
    3: (
        "web/k.js",
        "class K {\n  constructor() {}\n}\nfunction mk() { return new K(); }\n",
        "javascript",
    ),
}
CTOR_NODES = [
    (1, 1, "Benchmark", "class", 1, None, 0),
    (2, 1, "__init__", "function", 2, "Benchmark", 0),
    (3, 2, "main", "function", 1, None, 0),
    (4, 3, "K", "class", 1, None, 1),
    (5, 3, "constructor", "method", 2, "K", 0),
    (6, 3, "mk", "function", 4, None, 0),
]
CTOR_EDGES = [(3, 1, "function_call"), (6, 4, "function_call")]


@pytest.mark.parametrize(
    "file, function, line, start_id, class_id, caller_id",
    [
        ("src/bench.py", "__init__", 2, "n2", "n1", "n3"),
        ("src/bench.py", "Benchmark.__init__", None, "n2", "n1", "n3"),
        ("web/k.js", "constructor", 2, "n5", "n4", "n6"),
    ],
)
def test_constructor_follows_instantiation_edges(
    tmp_path: Path, file: str, function: str, line, start_id: str, class_id: str, caller_id: str
) -> None:
    ws = build(tmp_path / "ws", nodes=CTOR_NODES, edges=CTOR_EDGES, files=CTOR_FILES)
    data = run(ws, file=file, function=function, line=line)
    assert data["status"] == "found"
    assert data["start"]["id"] == start_id
    assert data["constructor_of"]["id"] == class_id
    assert data["constructor_of"]["kind"] == "class"
    assert node_rows(data) == [(caller_id, 1)]
    assert edge_rows(data) == [(caller_id, class_id, "function_call")]


def test_non_constructor_method_has_no_constructor_of(ws: Path) -> None:
    data = run(ws, function="View.render", line=None)
    assert data["constructor_of"] is None


# ---------------------------------------------------------------- 索引し直しで消えた辺の可能性(possibly_missing)

PM_FILES = {
    1: ("src/lib.py", "def parse(s):\n    return s\n\n\ndef unused():\n    pass\n", "python"),
    2: ("src/app.py", "from lib import parse\n\ndef main():\n    return parse('x')\n", "python"),
    3: ("web/x.js", "export function boot() {}\n", "javascript"),
    4: ("docs/notes.md", "parse is used by main\n", "markdown"),
}
PM_NODES = [
    (1, 1, "parse", "function", 1, None, 0),
    (2, 1, "unused", "function", 5, None, 0),
    (3, 2, "main", "function", 3, None, 0),
    (4, 3, "boot", "function", 1, None, 1),
]
# lib.py(2)を app.py(1)・x.js・notes.md(1)より後に索引し直した状態
PM_INDEXED = {1: 200, 2: 100, 3: 100, 4: 100}


def run_parse(ws: Path) -> dict:
    return run(ws, function="parse", line=None)


def test_older_file_mentioning_the_name_without_edges_is_possibly_missing(tmp_path: Path) -> None:
    ws = build(tmp_path / "ws", nodes=PM_NODES, edges=[], files=PM_FILES, indexed=PM_INDEXED)
    data = run_parse(ws)
    assert (data["status"], data["reason"]) == ("unknown", "possibly_missing_edges")
    # x.js は名前を含まず、notes.md はコードの言語でない
    assert data["possibly_missing"] == ["src/app.py"]
    assert data["start"]["id"] == "n1"
    assert data["limitations"] == []


def test_older_file_with_any_edge_into_the_file_was_re_resolved(tmp_path: Path) -> None:
    ws = build(
        tmp_path / "ws",
        nodes=PM_NODES,
        edges=[(3, 2, "function_call")],
        files=PM_FILES,
        indexed=PM_INDEXED,
    )
    data = run_parse(ws)
    assert (data["status"], data["possibly_missing"]) == ("no_indexed_callers", [])


@pytest.mark.parametrize("app_indexed", [200, 300])
def test_file_indexed_at_or_after_the_start_file_is_not_suspect(
    tmp_path: Path, app_indexed: int
) -> None:
    indexed = {**PM_INDEXED, 2: app_indexed}
    ws = build(tmp_path / "ws", nodes=PM_NODES, edges=[], files=PM_FILES, indexed=indexed)
    data = run_parse(ws)
    assert (data["status"], data["possibly_missing"]) == ("no_indexed_callers", [])


def test_name_must_appear_as_a_word(tmp_path: Path) -> None:
    files = {**PM_FILES, 2: ("src/app.py", "parser = 1\nreparse_all = 2\n", "python")}
    ws = build(tmp_path / "ws", nodes=PM_NODES, edges=[], files=files, indexed=PM_INDEXED)
    assert run_parse(ws)["possibly_missing"] == []


def test_unreadable_older_file_counts_as_possibly_missing(tmp_path: Path) -> None:
    files = {**PM_FILES, 2: ("src/app.py", "x = 1\n", "python")}
    ws = build(tmp_path / "ws", nodes=PM_NODES, edges=[], files=files, indexed=PM_INDEXED)
    (ws / "src" / "app.py").unlink()
    data = run_parse(ws)
    assert (data["reason"], data["possibly_missing"]) == ("possibly_missing_edges", ["src/app.py"])


def test_found_keeps_status_but_warns_about_possibly_missing(tmp_path: Path) -> None:
    indexed = {**PM_INDEXED, 3: 300}  # x.js は lib.py より後に索引され、boot → parse の辺がある
    ws = build(
        tmp_path / "ws",
        nodes=PM_NODES,
        edges=[(4, 1, "function_call")],
        files=PM_FILES,
        indexed=indexed,
    )
    data = run_parse(ws)
    assert data["status"] == "found"
    assert node_rows(data) == [("n4", 1)]
    assert data["possibly_missing"] == ["src/app.py"]
    assert data["warnings"]
    assert data["limitations"] == list(LIMITATIONS)


@pytest.mark.parametrize("function", ["a.b.c", "View.", ".render"])
def test_unsupported_name_form(ws: Path, function: str) -> None:
    data = run(ws, function=function, line=None)
    assert (data["status"], data["reason"]) == ("unresolved", "unsupported_name")


@pytest.mark.parametrize(
    "file, function", [("", "render"), ("src/lib.py", ""), ("src/lib.py", "   ")]
)
def test_empty_input_raises(ws: Path, file: str, function: str) -> None:
    with pytest.raises(ValueError):
        TraceCallersUseCase().execute(ws, file, function)


# ---------------------------------------------------------------- 調べられない(「経路がない」と区別する)


def test_index_not_found(tmp_path: Path) -> None:
    data = run(tmp_path)
    assert (data["status"], data["reason"]) == ("unknown", "index_not_found")
    assert data["limitations"] == []


def test_unreadable_index(tmp_path: Path) -> None:
    (tmp_path / ".comp").mkdir()
    (tmp_path / ".comp" / "index.db").write_bytes(b"not a sqlite database at all" * 10)
    assert (run(tmp_path)["status"], run(tmp_path)["reason"]) == ("unknown", "index_unreadable")


def test_unsupported_index_version(tmp_path: Path) -> None:
    ws = build(tmp_path / "ws", metadata={"schema_version": "99"})
    assert (run(ws)["status"], run(ws)["reason"]) == ("unknown", "unsupported_index_version")


def test_missing_schema_version_warns_and_continues(tmp_path: Path) -> None:
    ws = build(tmp_path / "ws", metadata={})
    data = run(ws)
    assert data["status"] == "found"
    assert data["warnings"]


def test_file_not_indexed(ws: Path) -> None:
    (ws / "src" / "other.py").write_text("def render(): pass\n", encoding="utf-8")
    data = run(ws, file="src/other.py")
    assert (data["status"], data["reason"]) == ("unknown", "file_not_indexed")


def test_suffix_of_indexed_path_is_not_accepted(ws: Path) -> None:
    assert run(ws, file="lib.py")["reason"] == "file_not_indexed"


def test_start_file_changed_since_indexing_is_stale(ws: Path) -> None:
    (ws / "src" / "lib.py").write_text(LIB + "# changed\n", encoding="utf-8")
    data = run(ws)
    assert (data["status"], data["reason"]) == ("unknown", "stale_index")
    assert (data["nodes"], data["limitations"]) == ([], [])


def test_start_file_missing_is_unreadable(ws: Path) -> None:
    (ws / "src" / "lib.py").unlink()
    assert run(ws)["reason"] == "file_unreadable"


def test_stale_caller_file_is_marked_and_warned(ws: Path) -> None:
    (ws / "src" / "app.py").write_text(APP + "# changed\n", encoding="utf-8")
    data = run(ws)
    assert data["status"] == "found"
    stale = {n["id"]: n["stale"] for n in data["nodes"]}
    assert stale == {"n6": True, "n5": True, "n7": True, "n8": False}
    assert data["warnings"]


def test_missing_caller_file_has_unknown_staleness(ws: Path) -> None:
    (ws / "web" / "x.js").unlink()
    data = run(ws)
    assert {n["id"]: n["stale"] for n in data["nodes"]}["n8"] is None
    assert data["warnings"]


def test_broken_edge_with_no_indexed_callers_is_unknown(tmp_path: Path) -> None:
    ws = build(tmp_path / "ws", edges=[*EDGES, (999, 4, "function_call")])
    data = run(ws, function="parse", line=None)
    assert (data["status"], data["reason"]) == ("unknown", "broken_edges")


def test_broken_edge_with_callers_is_found_with_warning(tmp_path: Path) -> None:
    ws = build(tmp_path / "ws", edges=[*EDGES, (999, 6, "function_call")])
    data = run(ws)
    assert data["status"] == "found"
    assert data["warnings"]
    assert all(n["id"] != "n999" for n in data["nodes"])


# ---------------------------------------------------------------- 入口の形と、書き込まないこと


def test_path_can_be_comp_dir_or_db_file(ws: Path) -> None:
    for path in (ws / ".comp", ws / ".comp" / "index.db"):
        data = TraceCallersUseCase().execute(path, "src/lib.py", "render", line=1).to_dict()
        assert data["status"] == "found"
        assert data["db_path"] == str(ws / ".comp" / "index.db")


def test_to_dict_keys(ws: Path) -> None:
    assert list(run(ws)) == [
        "status",
        "reason",
        "start",
        "candidates",
        "nodes",
        "edges",
        "truncated",
        "depth_analyzed",
        "limitations",
        "warnings",
        "errors",
        "db_path",
        "constructor_of",
        "possibly_missing",
    ]


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_does_not_write_anything(ws: Path) -> None:
    before = _snapshot(ws)
    run(ws)
    run(ws, line=None)
    assert _snapshot(ws) == before
