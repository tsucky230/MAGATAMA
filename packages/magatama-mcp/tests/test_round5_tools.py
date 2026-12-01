"""利用の地図の引数の形(`--args` / `include_args`)と、呼び出し元の道具(`callers` / `trace_callers`)の入口のテスト。

契約: magatama_core の external_usage_usecase.py「契約 第5版」と trace_callers_usecase.py。設計は tasks/plan.md。
- CLI: ``magatama usage PATH --json --args``(指定したときだけ uses に args などがある)
- CLI: ``magatama callers PATH --file F --function NAME [--line N] [--depth N] [--json]``。
  結果の status に関わらず終了コード 0、入力の誤り(空の file・function)は 2
- MCP(MagatamaMcpServer と FastMCP): ``analyze_external_usage(..., include_args=False)``、
  ``trace_callers(path, file, function, line=None, depth=3)`` → ``{"success": True, **結果}``、入力の誤りは
  ``{"success": False, "errors": [...]}``
- ツールの数: MagatamaMcpServer 16、FastMCP 42(trace_callers を1つ足す)
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner

from magatama_mcp.cli.main import cli
from magatama_mcp.server import MagatamaMcpServer
from magatama_mcp.server.protocol import create_mcp_server

LIB = "def render(x):\n    return x\n"
APP = "def handle():\n    render(1)\n"


@pytest.fixture
def usage_root(tmp_path: Path) -> Path:
    root = tmp_path / "pkg"
    root.mkdir()
    (root / "a.js").write_text(
        'const _ = require("lodash");\n_.template(src, { imports });\n', encoding="utf-8"
    )
    return root


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    (root / "src").mkdir(parents=True)
    (root / ".comp").mkdir()
    files = {1: ("src/lib.py", LIB), 2: ("src/app.py", APP)}
    for path, text in files.values():
        (root / path).write_bytes(text.encode("utf-8"))
    conn = sqlite3.connect(root / ".comp" / "index.db")
    conn.executescript(
        """
        CREATE TABLE files (id INTEGER PRIMARY KEY, path TEXT NOT NULL, hash TEXT NOT NULL,
            language TEXT NOT NULL, last_indexed INTEGER NOT NULL DEFAULT 0, char_count INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE nodes (id INTEGER PRIMARY KEY, file_id INTEGER NOT NULL, name TEXT NOT NULL, kind TEXT NOT NULL,
            line INTEGER NOT NULL, col INTEGER NOT NULL, scope TEXT, is_exported INTEGER DEFAULT 0, signature TEXT);
        CREATE TABLE edges (from_id INTEGER NOT NULL, to_id INTEGER NOT NULL, kind TEXT NOT NULL);
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
        INSERT INTO metadata VALUES ('schema_version', '1');
        INSERT INTO nodes VALUES (1, 1, 'render', 'function', 1, 1, NULL, 0, NULL);
        INSERT INTO nodes VALUES (2, 2, 'handle', 'function', 1, 1, NULL, 0, NULL);
        INSERT INTO edges VALUES (2, 1, 'function_call');
        """
    )
    for fid, (path, text) in files.items():
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT INTO files (id, path, hash, language) VALUES (?, ?, ?, 'python')",
            (fid, path, digest),
        )
    conn.commit()
    conn.close()
    return root


EXPECTED_ARGS = [
    {"position": 0, "keyword": None, "type": "identifier", "name": "src"},
    {
        "position": 1,
        "keyword": None,
        "type": "object_literal",
        "keys": [{"name": "imports", "computed": False, "value_type": "identifier"}],
        "has_spread": False,
    },
]


def template_use(data: dict) -> dict:
    return next(u for u in data["uses"] if u["name"] == "lodash.template")


# ---------------------------------------------------------------- CLI


def test_cli_usage_args_flag(usage_root: Path) -> None:
    result = CliRunner().invoke(cli, ["usage", str(usage_root), "--json", "--args"])
    assert result.exit_code == 0, result.output
    use = template_use(json.loads(result.stdout))
    assert (use["args"], use["arg_count"], use["has_spread_arg"], use["enclosing_line"]) == (
        EXPECTED_ARGS,
        2,
        False,
        None,
    )


def test_cli_usage_without_args_flag_has_no_new_keys(usage_root: Path) -> None:
    result = CliRunner().invoke(cli, ["usage", str(usage_root), "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert "args" not in template_use(data)
    assert data["contract_version"] == 6
    assert data["capabilities"] == ["binding_escapes"]


def test_cli_help_lists_new_options() -> None:
    assert "--args" in CliRunner().invoke(cli, ["usage", "--help"]).stdout
    help_text = CliRunner().invoke(cli, ["callers", "--help"]).stdout
    for option in ("--file", "--function", "--line", "--depth", "--json"):
        assert option in help_text


def test_cli_callers_found(ws: Path) -> None:
    args = [
        "callers",
        str(ws),
        "--file",
        "src/lib.py",
        "--function",
        "render",
        "--line",
        "1",
        "--json",
    ]
    result = CliRunner().invoke(cli, args)
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["status"] == "found"
    assert [n["name"] for n in data["nodes"]] == ["handle"]


def test_cli_callers_unresolved_still_exits_zero(ws: Path) -> None:
    result = CliRunner().invoke(
        cli, ["callers", str(ws), "--file", "src/lib.py", "--function", "nope", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["reason"] == "not_found"


def test_cli_callers_unknown_still_exits_zero(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        cli, ["callers", str(tmp_path), "--file", "a.py", "--function", "f", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["reason"] == "index_not_found"


def test_cli_callers_empty_function_exits_two(ws: Path) -> None:
    result = CliRunner().invoke(
        cli, ["callers", str(ws), "--file", "src/lib.py", "--function", " ", "--json"]
    )
    assert result.exit_code == 2
    assert "No such command" not in result.output  # コマンドがないことによる 2 と区別する
    assert "Error:" in result.output
    assert result.stdout == ""  # 標準出力に JSON を出さない


def test_cli_callers_text_output_shows_status(ws: Path) -> None:
    result = CliRunner().invoke(
        cli, ["callers", str(ws), "--file", "src/lib.py", "--function", "render"]
    )
    assert result.exit_code == 0, result.output
    assert "found" in result.stdout


# ---------------------------------------------------------------- MCP


@pytest.mark.asyncio
async def test_legacy_server(usage_root: Path, ws: Path) -> None:
    server = MagatamaMcpServer(name="t")
    assert len(server.list_tools()) == 16
    result = await server.call_tool(
        "analyze_external_usage", {"path": str(usage_root), "include_args": True}
    )
    assert template_use(result)["args"] == EXPECTED_ARGS
    assert result["contract_version"] == 6
    assert result["capabilities"] == ["binding_escapes"]
    traced = await server.call_tool(
        "trace_callers", {"path": str(ws), "file": "src/lib.py", "function": "render", "line": 1}
    )
    assert (traced["success"], traced["status"]) == (True, "found")
    bad = await server.call_tool(
        "trace_callers", {"path": str(ws), "file": "src/lib.py", "function": ""}
    )
    assert bad["success"] is False
    assert bad["errors"]


@pytest.mark.asyncio
async def test_fastmcp(usage_root: Path, ws: Path) -> None:
    mcp = create_mcp_server()
    assert len(mcp._tool_manager._tools) == 42
    result = (
        await mcp.call_tool(
            "analyze_external_usage", {"path": str(usage_root), "include_args": True}
        )
    ).structured_content
    assert template_use(result)["args"] == EXPECTED_ARGS
    plain = (
        await mcp.call_tool("analyze_external_usage", {"path": str(usage_root)})
    ).structured_content
    assert "args" not in template_use(plain)
    assert plain["contract_version"] == 6
    assert plain["capabilities"] == ["binding_escapes"]
    traced = (
        await mcp.call_tool(
            "trace_callers",
            {"path": str(ws), "file": "src/lib.py", "function": "render", "depth": 2},
        )
    ).structured_content
    assert (traced["success"], traced["status"], traced["depth_analyzed"]) == (True, "found", 2)
    bad = (
        await mcp.call_tool("trace_callers", {"path": str(ws), "file": "", "function": "render"})
    ).structured_content
    assert bad["success"] is False
