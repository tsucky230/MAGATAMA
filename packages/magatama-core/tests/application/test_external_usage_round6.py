"""外部パッケージの利用の地図: 契約 第6版(読み込んだ名前が呼び出し以外に使われた箇所)のテスト。

契約: external_usage_usecase.py のモジュールの docstring「契約 第6版」(B1〜B9)。設計は tasks/plan.md。
設計役(Claude メイン)が持ち主のテストで、実装役は変更しない。

各表は、ソース全体の uses を (kind, name, line, col) の並びで完全に比べる(足りない記録と、重ねて出した記録の両方を検出する)。
col は、その行で目印の文字列が最初に現れる位置(ASCII のみ)。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from magatama_core.application.usecases.external_usage_usecase import (
    ExternalUsageUseCase,
    analyze_source,
    arg_to_dict,
)

JS_PREFIX = 'const t = require("lodash/template");\nconst _ = require("lodash");\n'
PY_PREFIX = "import yaml\nfrom yaml import load\n"
PY_IMPORTLIB = "import importlib\n"

Row = tuple[str, str, int, str]  # (kind, name, line, 目印)


def actual(language: str, path: str, source: str) -> list[tuple[str, str, int, int]]:
    usage = analyze_source(language, path, source)
    return sorted((u.kind, u.name, u.line, u.col) for u in usage.uses)


def expected(source: str, rows: list[Row]) -> list[tuple[str, str, int, int]]:
    lines = source.split("\n")
    result = []
    for kind, name, line, mark in rows:
        col = lines[line - 1].index(mark)
        result.append((kind, name, line, col))
    return sorted(result)


def check(language: str, path: str, source: str, rows: list[Row]) -> None:
    assert actual(language, path, source) == expected(source, rows)


def ref(name: str, line: int, mark: str) -> Row:
    return ("reference", name, line, mark)


def call(name: str, line: int, mark: str) -> Row:
    return ("call", name, line, mark)


T = "lodash/template"
LT = "lodash.template"

# ---------------------------------------------------------------- JS: 依頼書の例と B2 の場所

JS_VALUE: list[tuple[str, list[Row]]] = [
    # 依頼書の4行
    ('t("fixed");', [call(T, 3, 't("fixed")')]),
    ('new t("fixed");', [call(T, 3, 't("fixed")')]),  # new の callee も call(Gemini レビュー 1)
    ("run(t, process.argv[2]);", [ref(T, 3, "t, process")]),
    ("module.exports = { t };", [ref(T, 3, "t }")]),
    ("const f = _.template; f(x);", [ref(LT, 3, "_.template"), call(LT, 3, "f(x)")]),
    # 依頼の場所
    ("const f = t;", [ref(T, 3, "t;")]),
    ("obj.x = t;", [ref(T, 3, "t;")]),
    ("function g() { return t; }", [ref(T, 3, "t;")]),
    ("function* g() { yield t; }", [ref(T, 3, "t;")]),
    ("module.exports = t;", [ref(T, 3, "t;")]),
    ("x = { handler: t };", [ref(T, 3, "t }")]),
    ("x = [t];", [ref(T, 3, "t]")]),
    ("run(...t);", [ref(T, 3, "t)")]),
    ("x = [...t];", [ref(T, 3, "t]")]),
    ("x = { ...t };", [ref(T, 3, "t }")]),
    # 列挙しない場所も値として読まれれば記録する
    ("x = c ? t : u;", [ref(T, 3, "t :")]),
    ("x = a || t;", [ref(T, 3, "t;")]),
    ("x = (0, t);", [ref(T, 3, "t)")]),
    ("class C { h = t; }", [ref(T, 3, "t;")]),
    ("function g(a = t) {}", [ref(T, 3, "t)")]),
    ("throw t;", [ref(T, 3, "t;")]),
    ("obj[t];", [ref(T, 3, "t]")]),
    ("x = t[k];", [ref(T, 3, "t[k]")]),  # 解けない添字の連なりの先頭
    ("x = `${t}`;", [ref(T, 3, "t}")]),
    ("x = async () => t;", [ref(T, 3, "t;")]),
    ("new C(t);", [ref(T, 3, "t)")]),
    ("run(_);", [ref("lodash", 3, "_)")]),
    # 除外: 連なりの先頭は連なりの1件だけ、callee は call だけ、値の typeof は出さない
    ("t.x;", [ref("lodash/template.x", 3, "t.x")]),
    ("t.call(null, x);", [call("lodash/template.call", 3, "t.call")]),
    ("run(_.template);", [ref(LT, 3, "_.template")]),
    ('if (typeof t === "function") {}', []),
    ("", []),  # 宣言そのものは記録しない
]


@pytest.mark.parametrize(("body", "rows"), JS_VALUE, ids=[b or "<empty>" for b, _ in JS_VALUE])
def test_js_value_reads(body: str, rows: list[Row]) -> None:
    check("javascript", "a.js", JS_PREFIX + body + "\n", rows)


# ---------------------------------------------------------------- JS: B4 別名

JS_ALIAS: list[tuple[str, list[Row]]] = [
    ("const f = _.template; f(x);", [ref(LT, 3, "_.template"), call(LT, 3, "f(x)")]),
    (
        "const f = _.template; const g = f; g(x);",
        [ref(LT, 3, "_.template"), ref(LT, 3, "f;"), call(LT, 3, "g(x)")],
    ),
    ("const f = _.template; run(f);", [ref(LT, 3, "_.template"), ref(LT, 3, "f)")]),
    (
        "const f = _.template; function b() { f(x); }",
        [ref(LT, 3, "_.template"), call(LT, 3, "f(x)")],
    ),
    ("const f = (t); f(x);", [ref(T, 3, "t)"), call(T, 3, "f(x)")]),
    ("const f = t; f.x;", [ref(T, 3, "t;"), ref("lodash/template.x", 3, "f.x")]),
    # たどらない: let・var・引数の影・別の関数の const・内側の同名・分割代入
    ("let f = _.template; f(x);", [ref(LT, 3, "_.template")]),
    ("var f = _.template; f(x);", [ref(LT, 3, "_.template")]),
    ("const f = _.template; function b(f) { f(x); }", [ref(LT, 3, "_.template")]),
    ("function a() { const f = _.template; } function b() { f(x); }", [ref(LT, 3, "_.template")]),
    ("const f = _.template; function b() { const f = 1; f(x); }", [ref(LT, 3, "_.template")]),
    ("const { template: f } = _; f(x);", [ref("lodash", 3, "_;")]),
]


@pytest.mark.parametrize(("body", "rows"), JS_ALIAS, ids=[b for b, _ in JS_ALIAS])
def test_js_const_alias(body: str, rows: list[Row]) -> None:
    check("javascript", "a.js", JS_PREFIX + body + "\n", rows)


# ---------------------------------------------------------------- JS: B5 名前に入れない読み込みの式

JS_LOAD: list[tuple[str, list[Row]]] = [
    ('require("lodash/template")("x");', [call(T, 1, "require")]),
    ('require("lodash").template("x");', [call(LT, 1, "require")]),
    ('x = require("lodash").template;', [ref(LT, 1, "require")]),
    ('module.exports = require("lodash/template");', [ref(T, 1, "require")]),
    ('run(require("lodash/template"));', [ref(T, 1, "require")]),
    ('import("lodash").then(m => m.template(x));', [ref("lodash", 1, "import")]),
    ('async function g() { run(await import("lodash")); }', [ref("lodash", 1, "import(")]),
    ('const r = require; r("lodash/template")("x");', [call(T, 1, 'r("')]),
    # 束縛は今までどおり(reference を足さない)、内部の指定子は対象外
    ('const t = require("lodash/template");', []),
    ('x = require("./local");', []),
]


@pytest.mark.parametrize(("source", "rows"), JS_LOAD, ids=[s for s, _ in JS_LOAD])
def test_js_unbound_load_expressions(source: str, rows: list[Row]) -> None:
    check("javascript", "a.js", source + "\n", rows)


# ---------------------------------------------------------------- JS: B3 書き出し

JS_EXPORT: list[tuple[str, str, list[Row]]] = [
    ("a.mjs", 'import t from "lodash/template";\nexport { t };', [ref(T, 2, "t }")]),
    ("a.mjs", 'import t from "lodash/template";\nexport { t as u };', [ref(T, 2, "t as")]),
    ("a.mjs", 'import t from "lodash/template";\nexport default t;', [ref(T, 2, "t;")]),
    ("a.mjs", 'import t from "lodash/template";\nrun(t);', [ref(T, 2, "t)")]),
    ("a.mjs", 'import { template } from "lodash";\nexport { template };', [ref(LT, 2, "template")]),
    ("a.mjs", 'import * as L from "lodash";\nrun(L);', [ref("lodash", 2, "L)")]),
    ("a.mjs", 'export { template } from "lodash";', [ref(LT, 1, "template")]),
    ("a.mjs", 'export { template as tpl } from "lodash";', [ref(LT, 1, "template")]),
    ("a.mjs", 'export { default } from "lodash/template";', [ref(T, 1, "default")]),
    ("a.mjs", 'export * from "lodash";', [ref("lodash", 1, "export")]),
    ("a.mjs", 'export * as L from "lodash";', [ref("lodash", 1, "export")]),
    ("a.mjs", 'export { x } from "./local";', []),
    (
        "a.js",
        'const { template } = require("lodash");\nmodule.exports = { template };',
        [ref(LT, 2, "template")],
    ),
    ("a.jsx", 'import t from "lodash/template";\nx = <C h={t} />;', [ref(T, 2, "t}")]),
]


@pytest.mark.parametrize(("path", "source", "rows"), JS_EXPORT, ids=[s for _, s, _ in JS_EXPORT])
def test_js_exports(path: str, source: str, rows: list[Row]) -> None:
    check("javascript", path, source + "\n", rows)


# ---------------------------------------------------------------- TS: 型の位置は記録しない

TS_IMPORT = 'import t from "lodash/template";\n'

TS_CASES: list[tuple[str, list[Row]]] = [
    (TS_IMPORT + "let v: typeof t;", []),
    (TS_IMPORT + "function g(a: typeof t): void {}", []),
    (TS_IMPORT + "type U = typeof t;", []),
    (TS_IMPORT + "const v = y as typeof t;", []),
    (TS_IMPORT + "let v = typeof t;", []),
    (TS_IMPORT + "run(t as any);", [ref(T, 2, "t as")]),
    (TS_IMPORT + "run(t!);", [ref(T, 2, "t!")]),
    (TS_IMPORT + "run<typeof t>(t);", [ref(T, 2, "t)")]),
    ('import t = require("lodash/template");\nrun(t);', [ref(T, 2, "t)")]),
    ('export type { X } from "lodash";', []),
]


@pytest.mark.parametrize(("source", "rows"), TS_CASES, ids=[s for s, _ in TS_CASES])
def test_ts_type_positions_are_not_recorded(source: str, rows: list[Row]) -> None:
    check("typescript", "a.ts", source + "\n", rows)


# ---------------------------------------------------------------- Python: B2 の場所

Y = "yaml"
YL = "yaml.load"

PY_VALUE: list[tuple[str, list[Row]]] = [
    ("run(yaml)", [ref(Y, 3, "yaml)")]),
    ("run(load)", [ref(YL, 3, "load)")]),  # 第5版までと同じ
    ("f = yaml", [ref(Y, 3, "yaml")]),
    ("obj.x = yaml", [ref(Y, 3, "yaml")]),
    ("def g():\n    return yaml", [ref(Y, 4, "yaml")]),
    ("def g():\n    yield yaml", [ref(Y, 4, "yaml")]),
    ('x = {"h": yaml}', [ref(Y, 3, "yaml")]),
    ("x = [yaml, load]", [ref(Y, 3, "yaml"), ref(YL, 3, "load")]),
    ("x = (yaml,)", [ref(Y, 3, "yaml")]),
    ("x = {yaml}", [ref(Y, 3, "yaml")]),
    ("run(*yaml)", [ref(Y, 3, "yaml")]),
    ("run(**yaml)", [ref(Y, 3, "yaml")]),
    ("run(k=yaml)", [ref(Y, 3, "yaml")]),
    ("x = a if c else yaml", [ref(Y, 3, "yaml")]),
    ("x = lambda: yaml", [ref(Y, 3, "yaml")]),
    ("getattr(yaml, n)", [ref(Y, 3, "yaml")]),
    ("x = yaml[k]", [ref(Y, 3, "yaml")]),
    ("if yaml:\n    pass", [ref(Y, 3, "yaml")]),
    ("x: load = 1", [ref(YL, 3, "load")]),  # 型注釈は除外しない(第5版までと同じ)
    # デコレータと f-string の中(Gemini レビュー 2・3)
    ("@yaml.load\ndef g():\n    pass", [ref(YL, 3, "yaml.load")]),
    ("@load\ndef g():\n    pass", [ref(YL, 3, "load")]),
    ('msg = f"{yaml}"', [ref(Y, 3, "yaml")]),
    # 除外
    ("yaml.load(x)", [call(YL, 3, "yaml")]),
    ("load(x)", [call(YL, 3, "load")]),
    ("x = yaml.load", [ref(YL, 3, "yaml")]),
    ("del yaml", []),
    ("", []),
]


@pytest.mark.parametrize(("body", "rows"), PY_VALUE, ids=[b or "<empty>" for b, _ in PY_VALUE])
def test_python_value_reads(body: str, rows: list[Row]) -> None:
    check("python", "a.py", PY_PREFIX + body + "\n", rows)


PY_ALL: list[tuple[str, list[Row]]] = [
    ('__all__ = ["load", "other"]', [ref(YL, 3, '"load"')]),
    ('__all__ = ("yaml",)', [ref(Y, 3, '"yaml"')]),
    ('__all__ += ["load"]', [ref(YL, 3, '"load"')]),
    ('__all__: list[str] = ["load"]', [ref(YL, 3, '"load"')]),
    ('__all__ = ["dump"]', []),
    ('def g():\n    __all__ = ["load"]', []),
]


@pytest.mark.parametrize(("body", "rows"), PY_ALL, ids=[b for b, _ in PY_ALL])
def test_python_dunder_all(body: str, rows: list[Row]) -> None:
    check("python", "a.py", PY_PREFIX + body + "\n", rows)


# ---------------------------------------------------------------- Python: B4 別名

PY_ALIAS: list[tuple[str, list[Row]]] = [
    ("f = yaml.load\nf(x)", [ref(YL, 3, "yaml.load"), call(YL, 4, "f")]),
    ("f = load\nf(x)", [ref(YL, 3, "load"), call(YL, 4, "f")]),
    ("f = yaml\nf.load(x)", [ref(Y, 3, "yaml"), call(YL, 4, "f")]),
    ("f = yaml.load\nrun(f)", [ref(YL, 3, "yaml.load"), ref(YL, 4, "f")]),
    ("f = yaml.load\ng = f\ng(x)", [ref(YL, 3, "yaml.load"), ref(YL, 4, "f"), call(YL, 5, "g")]),
    ("def g():\n    f = yaml.load\n    f(x)", [ref(YL, 4, "yaml.load"), call(YL, 5, "f")]),
    ("f = yaml.load\ndef g():\n    f(x)", [ref(YL, 3, "yaml.load"), call(YL, 5, "f")]),
    # たどらない: 再代入・引数の影・global・for
    ("f = yaml.load\nf = other\nf(x)", [ref(YL, 3, "yaml.load")]),
    ("f = yaml.load\ndef g(f):\n    f(x)", [ref(YL, 3, "yaml.load")]),
    ("f = yaml.load\ndef g():\n    global f\n    f = 1\nf(x)", [ref(YL, 3, "yaml.load")]),
    ("for f in [yaml.load]:\n    f(x)", [ref(YL, 3, "yaml.load")]),
]


@pytest.mark.parametrize(("body", "rows"), PY_ALIAS, ids=[b for b, _ in PY_ALIAS])
def test_python_single_assignment_alias(body: str, rows: list[Row]) -> None:
    check("python", "a.py", PY_PREFIX + body + "\n", rows)


# ---------------------------------------------------------------- Python: B5 読み込みの式

IM = "importlib.import_module"

PY_LOAD: list[tuple[str, list[Row]]] = [
    (
        'm = importlib.import_module("yaml")\nm.load(x)',
        [call(IM, 2, "importlib"), ref(Y, 2, "importlib"), call(YL, 3, "m")],
    ),
    ('run(importlib.import_module("yaml"))', [call(IM, 2, "importlib"), ref(Y, 2, "importlib")]),
    (
        'importlib.import_module("yaml").load(x)',
        [call(IM, 2, "importlib"), call(YL, 2, "importlib")],
    ),
    ('run(__import__("yaml.constructor"))', [ref(Y, 2, "__import__")]),
    (
        'x = __import__("yaml.constructor", fromlist=["c"])',
        [ref("yaml.constructor", 2, "__import__")],
    ),
    # 読み込む名前が決まらなければ記録しない(dynamic_import の gap が出る)
    ("m = importlib.import_module(name)\nm.load(x)", [call(IM, 2, "importlib")]),
]


@pytest.mark.parametrize(("body", "rows"), PY_LOAD, ids=[b for b, _ in PY_LOAD])
def test_python_unbound_load_expressions(body: str, rows: list[Row]) -> None:
    check("python", "a.py", PY_IMPORTLIB + body + "\n", rows)


# ---------------------------------------------------------------- B6 行の項目と include_args


def test_reference_row_fields_with_include_args() -> None:
    source = JS_PREFIX + "function g() {\n  return t;\n}\n"
    usage = analyze_source("javascript", "src/a.js", source, include_args=True)
    assert len(usage.uses) == 1
    use = usage.uses[0]
    assert (use.language, use.kind, use.name, use.top) == ("javascript", "reference", T, "lodash")
    assert (use.file, use.line, use.col) == ("src/a.js", 4, 9)
    assert (use.enclosing, use.enclosing_line) == ("g", 3)
    assert (use.args, use.arg_count, use.has_spread_arg) == (None, None, None)


def test_python_reference_enclosing() -> None:
    source = PY_PREFIX + "class C:\n    def m(self):\n        return yaml\n"
    usage = analyze_source("python", "a.py", source, include_args=True)
    assert [(u.kind, u.name, u.line, u.enclosing, u.enclosing_line) for u in usage.uses] == [
        ("reference", Y, 5, "m", 4)
    ]


def test_alias_call_has_argument_shapes() -> None:
    source = JS_PREFIX + "const f = _.template; f(src, { imports });\n"
    usage = analyze_source("javascript", "a.js", source, include_args=True)
    calls = [u for u in usage.uses if u.kind == "call"]
    assert len(calls) == 1
    assert calls[0].name == LT
    assert calls[0].arg_count == 2
    assert [arg_to_dict(a) for a in calls[0].args] == [
        {"position": 0, "keyword": None, "type": "identifier", "name": "src"},
        {
            "position": 1,
            "keyword": None,
            "type": "object_literal",
            "keys": [{"name": "imports", "computed": False, "value_type": "identifier"}],
            "has_spread": False,
        },
    ]


def test_load_expression_call_has_argument_shapes() -> None:
    usage = analyze_source(
        "javascript", "a.js", 'require("lodash/template")("abc");\n', include_args=True
    )
    assert len(usage.uses) == 1
    assert (usage.uses[0].kind, usage.uses[0].name, usage.uses[0].arg_count) == ("call", T, 1)
    assert [arg_to_dict(a) for a in usage.uses[0].args] == [
        {"position": 0, "keyword": None, "type": "string_literal", "length": 3}
    ]


def test_python_alias_call_has_argument_shapes() -> None:
    source = PY_PREFIX + "f = yaml.load\nf(s, Loader=L)\n"
    usage = analyze_source("python", "a.py", source, include_args=True)
    calls = [u for u in usage.uses if u.kind == "call"]
    assert len(calls) == 1
    assert [arg_to_dict(a) for a in calls[0].args] == [
        {"position": 0, "keyword": None, "type": "identifier", "name": "s"},
        {"position": None, "keyword": "Loader", "type": "identifier", "name": "L"},
    ]


# ---------------------------------------------------------------- B7 capabilities と契約の版


def make_root(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


ROOTS = {
    "empty": {},
    "python": {"a.py": "import yaml\nrun(yaml)\n"},
    "javascript": {"a.js": 'const t = require("lodash/template");\nrun(t);\n'},
    "typescript": {"a.ts": 'import t from "lodash/template";\nrun(t);\n'},
}


@pytest.mark.parametrize("kind", list(ROOTS))
@pytest.mark.parametrize(
    "options",
    [{}, {"include_args": True}, {"include_internal": True}],
    ids=["plain", "args", "internal"],
)
def test_capabilities_are_declared_for_every_language(
    tmp_path: Path, kind: str, options: dict
) -> None:
    root = make_root(tmp_path, ROOTS[kind])
    data = ExternalUsageUseCase().execute(root, **options).to_dict()
    assert list(data)[:4] == ["schema_version", "contract_version", "capabilities", "tool"]
    assert data["schema_version"] == "1"
    assert data["contract_version"] == 6
    assert data["capabilities"] == ["binding_escapes"]


def test_reference_rows_in_json(tmp_path: Path) -> None:
    root = make_root(tmp_path, ROOTS["javascript"])
    plain = ExternalUsageUseCase().execute(root).to_dict()
    assert [(u["kind"], u["name"], u["line"], u["col"]) for u in plain["uses"]] == [
        ("reference", T, 2, 4)
    ]
    with_args = ExternalUsageUseCase().execute(root, include_args=True).to_dict()
    row = with_args["uses"][0]
    assert (row["args"], row["arg_count"], row["has_spread_arg"], row["enclosing_line"]) == (
        None,
        None,
        None,
        None,
    )


# ---------------------------------------------------------------- 不変条件(Hypothesis)
# 読み込みの束縛の名前を、呼ばずに値の位置へどう入れ子にしても、地図には reference がちょうど1件残る(黙って消えない、重ならない)

JS_WRAPS = [
    "g({})",
    "[{}]",
    "({{ k: {} }})",
    "(c ? {} : 0)",
    "(a || {})",
    "(0, {})",
    "[...{}]",
    "({{ ...{} }})",
    "new C({})",
    "`${{{}}}`",
    "(() => {})",
]
JS_STATEMENTS = [
    "x = {};",
    "module.exports = {};",
    "function h() {{ return {}; }}",
    "run({});",
    "export default {};",
]
JS_ROOTS = [("t", T), ("_", "lodash"), ("_.template", LT)]

PY_WRAPS = [
    "g({})",
    "[{}]",
    "({},)",
    "{{'k': {}}}",
    "{{{}}}",
    "(a if c else {})",
    "(a or {})",
    "g(*{})",
    "g(k={})",
    "(lambda: {})",
    "[{} for i in r]",
]
PY_STATEMENTS = ["x = {}", "obj.a = {}", "def h():\n    return {}", "run({})"]
PY_ROOTS = [("yaml", Y), ("load", YL), ("yaml.load", YL)]


def nest(root: str, wraps: list[str], statement: str) -> str:
    expression = root
    for wrap in wraps:
        expression = wrap.format(expression)
    return statement.format(expression)


@settings(max_examples=300, deadline=None)
@given(
    st.sampled_from(JS_ROOTS),
    st.lists(st.sampled_from(JS_WRAPS), max_size=3),
    st.sampled_from(JS_STATEMENTS),
)
def test_js_value_read_never_disappears(
    root: tuple[str, str], wraps: list[str], statement: str
) -> None:
    body = nest(root[0], wraps, statement)
    usage = analyze_source("javascript", "a.js", JS_PREFIX + body + "\n")
    assert usage.gaps == [], body
    assert [(u.kind, u.name) for u in usage.uses] == [("reference", root[1])], body


@settings(max_examples=300, deadline=None)
@given(
    st.sampled_from(PY_ROOTS),
    st.lists(st.sampled_from(PY_WRAPS), max_size=3),
    st.sampled_from(PY_STATEMENTS),
)
def test_python_value_read_never_disappears(
    root: tuple[str, str], wraps: list[str], statement: str
) -> None:
    body = nest(root[0], wraps, statement)
    usage = analyze_source("python", "a.py", PY_PREFIX + body + "\n")
    assert usage.gaps == [], body
    assert [(u.kind, u.name) for u in usage.uses] == [("reference", root[1])], body


# ---------------------------------------------------------------- reviewer の指摘(要求 R-round6-reviewer)
# 例外でファイルが地図から消えない・余分な reference を出さない・第5版の imports と gaps を変えない(B8)

REVIEW_CASES: list[tuple[str, str, str, list[Row]]] = [
    # 高1: 組み込みの名前を自分の呼び出しの結果で上書きしても、例外で地図から消えない
    (
        "python",
        "a.py",
        "max = max([1, 2])\nimport yaml\nyaml.safe_load('')",
        [call("yaml.safe_load", 3, "yaml")],
    ),
    (
        "python",
        "a.py",
        "class A:\n    type = type('x', (), {})\nimport yaml\nrun(yaml)",
        [ref(Y, 4, "yaml")],
    ),
    # 中3: タグ付きテンプレートの ${} の中
    (
        "javascript",
        "a.js",
        'import styled from "styled-components";\nimport { theme } from "th";\n'
        "const B = styled.div`color: ${theme}`;",
        [call("styled-components.div", 3, "styled"), ref("th.theme", 3, "theme")],
    ),
    (
        "javascript",
        "a.js",
        'import { html } from "lit";\nimport { unsafeHTML } from "lit/d";\n'
        "html`<p>${unsafeHTML(x)}</p>`;",
        [call("lit.html", 3, "html"), call("lit/d.unsafeHTML", 3, "unsafeHTML")],
    ),
    # 中4: TS の型の位置(as・satisfies・型引数の制約と既定値・型の述語)
    ("typescript", "a.ts", 'import * as React from "react";\nconst x = y as React.FC;', []),
    ("typescript", "a.ts", 'import * as _ from "lodash";\nconst v = b satisfies _.X;', []),
    (
        "typescript",
        "a.ts",
        'import * as React from "react";\nfunction f<T extends React.Component = React.FC>() {}',
        [],
    ),
    (
        "typescript",
        "a.ts",
        'import * as React from "react";\nfunction g(x: unknown): asserts x is React.FC {}',
        [],
    ),
    # 低6〜8: importScripts・値を捨てる文・AMD の一覧は読み込みの式の reference にしない
    ("javascript", "a.js", 'importScripts("foo.js");', []),
    ("javascript", "a.js", 'importScripts("node_modules/lodash/lodash.js");', []),
    ("javascript", "a.js", 'require("dotenv/config");', []),
    ("javascript", "a.js", 'import("lodash");', []),
    ("javascript", "a.js", 'require(["jquery"], function ($) {});', []),
    (
        "python",
        "a.py",
        'import importlib\nimportlib.import_module("yaml")',
        [call(IM, 2, "importlib")],
    ),
    # 低9: 引数・関数の名前そのものは除外(B2 (3))
    ("typescript", "a.ts", 'import a from "x";\nfunction f(a: number) {}', []),
    ("javascript", "a.js", 'import a from "x";\nconst g = a => 1;', []),
    ("javascript", "a.js", 'import a from "x";\nfunction f(a = 1) {}', []),
    ("javascript", "a.js", 'import a from "x";\nfunction a() {}', []),
    # 低10・11: 名前に入れない再書き出しはローカルの import と結び付けない。文字列の名前は引用符を外す
    ("javascript", "a.mjs", 'import x from "q";\nexport { x } from "p";', [ref("p.x", 2, "x }")]),
    ("javascript", "a.mjs", 'export { "a-b" as c } from "p";', [ref("p.a-b", 1, '"a-b"')]),
    # 低12: JSX の閉じタグで重ねて出さない
    ("javascript", "a.jsx", 'import Foo from "foo";\nx = <Foo>hi</Foo>;', [ref("foo", 2, "Foo")]),
    # 低13: クラス本体の __all__ はファイル直下ではない
    ("python", "a.py", PY_PREFIX + 'class A:\n    __all__ = ["yaml"]', []),
    # 低14: await (import()) の束縛に余分な reference を出さない
    (
        "javascript",
        "a.js",
        'async function g() { const m = await (import("lodash")); m.template(x); }',
        [call(LT, 1, "m.template")],
    ),
    # 効いていないテストの補い: B4 の条件(from x import *・破壊的メソッド)と delete
    (
        "python",
        "a.py",
        PY_PREFIX + "from os import *\nf = yaml.load\nf(x)",
        [ref(YL, 4, "yaml.load")],
    ),
    ("python", "a.py", PY_PREFIX + "f = yaml.load\nf.append(1)\nf(x)", [ref(YL, 3, "yaml.load")]),
    (
        "javascript",
        "a.js",
        JS_PREFIX + "const f = _.template; f.push(1); f(x);",
        [ref(LT, 3, "_.template")],
    ),
    ("javascript", "a.js", JS_PREFIX + "delete t;", []),
]


@pytest.mark.parametrize(
    ("language", "path", "source", "rows"), REVIEW_CASES, ids=[c[2] for c in REVIEW_CASES]
)
def test_reviewer_findings(language: str, path: str, source: str, rows: list[Row]) -> None:
    usage = analyze_source(language, path, source + "\n")
    assert [g.kind for g in usage.gaps] == []  # parse_error(解析中の例外)を含め、gap を出さない
    check(language, path, source + "\n", rows)


# 高2: 別名で呼んだ import_module・exec は uses にだけ出す。imports・gaps・internal_imports は第5版と同じ(B8)
# 期待値は改訂前(第5版)のコードで実際に出した imports・gaps・internal_imports

B8_ALIAS: list[tuple[str, list[Row]]] = [
    (
        "import importlib\nf = importlib.import_module\nf('yaml')",
        [ref(IM, 2, "importlib"), call(IM, 3, "f")],
    ),
    (
        "from importlib import import_module\nm = import_module\nm('yaml')",
        [ref(IM, 2, "import_module"), call(IM, 3, "m")],
    ),
    (
        "import importlib\nf = importlib.import_module\nf('.x', package='p')",
        [ref(IM, 2, "importlib"), call(IM, 3, "f")],
    ),
    (
        "import importlib\nf = importlib.import_module\nf(name)",
        [ref(IM, 2, "importlib"), call(IM, 3, "f")],
    ),
]


@pytest.mark.parametrize(("source", "rows"), B8_ALIAS, ids=[s for s, _ in B8_ALIAS])
def test_alias_of_import_module_changes_only_uses(source: str, rows: list[Row]) -> None:
    usage = analyze_source("python", "a.py", source + "\n")
    assert [(i.module, i.line, i.context) for i in usage.imports] == [("importlib", 1, "module")]
    assert usage.gaps == []
    assert usage.internal_imports == []
    check("python", "a.py", source + "\n", rows)


def test_alias_of_exec_changes_only_uses() -> None:
    source = "import builtins\nex = builtins.exec\nex('1')\n"
    usage = analyze_source("python", "a.py", source)
    assert [(i.module, i.line) for i in usage.imports] == [("builtins", 1)]
    assert usage.gaps == []
    check(
        "python",
        "a.py",
        source,
        [ref("builtins.exec", 2, "builtins"), call("builtins.exec", 3, "ex")],
    )


def test_capabilities_list_is_not_shared(tmp_path: Path) -> None:
    root = make_root(tmp_path, ROOTS["python"])
    first = ExternalUsageUseCase().execute(root).to_dict()
    first["capabilities"].append("changed")
    second = ExternalUsageUseCase().execute(root).to_dict()
    assert second["capabilities"] == ["binding_escapes"]
