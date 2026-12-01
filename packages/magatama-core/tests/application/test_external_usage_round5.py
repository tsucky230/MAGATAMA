"""外部パッケージの利用の地図: 契約 第5版(呼び出しの引数の形と enclosing_line)のテスト。

契約: external_usage_usecase.py のモジュールの docstring「契約 第5版」と ArgShape・KeyShape・arg_to_dict の docstring。
設計は tasks/plan.md。設計役(Claude メイン)が持ち主のテストで、実装役は変更しない。
"""

from __future__ import annotations

import json
import string
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from magatama_core.application.usecases.external_usage_usecase import (
    ExternalUsageUseCase,
    analyze_source,
    arg_to_dict,
)

JS_PREFIX = 'const _ = require("lodash");\n'
PY_PREFIX = "import yaml\n"


def call_uses(language: str, source: str, path: str) -> list:
    usage = analyze_source(language, path, source, include_args=True)
    return [u for u in usage.uses if u.kind == "call"]


def only_call(language: str, source: str, path: str):
    calls = call_uses(language, source, path)
    assert len(calls) == 1, [(u.name, u.line) for u in calls]
    return calls[0]


def js_args(arguments: str, language: str = "javascript", path: str = "a.js") -> list[dict]:
    use = only_call(language, f"{JS_PREFIX}_.f({arguments});\n", path)
    assert use.name == "lodash.f"
    return [arg_to_dict(a) for a in use.args]


def py_args(arguments: str) -> list[dict]:
    use = only_call("python", f"{PY_PREFIX}yaml.f({arguments})\n", "a.py")
    assert use.name == "yaml.f"
    return [arg_to_dict(a) for a in use.args]


def arg(type_: str, position: int | None = 0, keyword: str | None = None, **extra) -> dict:
    return {"position": position, "keyword": keyword, "type": type_, **extra}


def key(name: str | None, value_type: str, computed: bool = False) -> dict:
    return {"name": name, "computed": computed, "value_type": value_type}


# ---------------------------------------------------------------- JS/TS の引数1つの分類

JS_SINGLE = [
    ('"abc"', arg("string_literal", length=3)),
    ("'abc'", arg("string_literal", length=3)),
    (
        '"a\\nb"',
        arg("string_literal", length=4),
    ),  # エスケープは展開しない(引用符の間のソースの文字数)
    ('""', arg("string_literal", length=0)),
    ("`x`", arg("template_literal", has_substitutions=False)),
    ("`x${y}`", arg("template_literal", has_substitutions=True)),
    ("42", arg("number_literal")),
    ("1.5e3", arg("number_literal")),
    ("true", arg("boolean_literal")),
    ("false", arg("boolean_literal")),
    ("null", arg("null_literal")),
    ("undefined", arg("identifier", name="undefined")),
    ("opts", arg("identifier", name="opts")),
    ("(opts)", arg("identifier", name="opts")),  # 括弧は外す
    ('( /*c*/ "abc")', arg("string_literal", length=3)),  # 括弧の中のコメントは飛ばす
    ("/*c*/ opts", arg("identifier", name="opts")),
    ("process.argv", arg("member", name="process.argv")),
    ("a.b.c", arg("member", name="a.b.c")),
    ("a[0]", arg("member", name=None)),
    ('a["k"]', arg("member", name=None)),
    ("a?.b", arg("member", name=None)),
    ("g().x", arg("member", name=None)),
    ("g()", arg("call")),
    ("new X()", arg("call")),
    ("[1, 2]", arg("array_literal")),
    ("() => 1", arg("function")),
    ("function () {}", arg("function")),
    ("async function* gen() {}", arg("function")),
    ("...xs", arg("spread")),
    ("a + b", arg("other")),
    ("c ? 1 : 2", arg("other")),
    ("this", arg("other")),
    ("/re/g", arg("other")),
    ("class {}", arg("other")),
    ("{}", arg("object_literal", keys=[], has_spread=False)),
    (
        '{ [k]() {}, ["s"]: 1 }',
        arg(
            "object_literal",
            keys=[key(None, "function", computed=True), key(None, "number_literal", computed=True)],
            has_spread=False,
        ),
    ),
    ("{ imports }", arg("object_literal", keys=[key("imports", "identifier")], has_spread=False)),
    (
        '{ "a-b": 1, [k]: "s", 7: x, m() {}, get g() { return 1; }, v: () => 0, ...rest }',
        arg(
            "object_literal",
            keys=[
                key("a-b", "number_literal"),
                key(None, "string_literal", computed=True),
                key("7", "identifier"),
                key("m", "function"),
                key("g", "function"),
                key("v", "function"),
            ],
            has_spread=True,
        ),
    ),
]


@pytest.mark.parametrize("arguments, expected", JS_SINGLE)
def test_js_single_argument_shape(arguments: str, expected: dict) -> None:
    assert js_args(arguments) == [expected]


@pytest.mark.parametrize(
    "arguments, expected",
    [
        ("x as any", arg("identifier", name="x")),
        ("x!", arg("identifier", name="x")),
        ("opts satisfies O", arg("identifier", name="opts")),
        ("(<any>x)", arg("identifier", name="x")),
        ("cfg.options as Options", arg("member", name="cfg.options")),
    ],
)
def test_ts_wrappers_are_removed_before_classifying(arguments: str, expected: dict) -> None:
    assert js_args(arguments, language="typescript", path="a.ts") == [expected]


def test_js_arg_count_and_spread_flag() -> None:
    use = only_call("javascript", f"{JS_PREFIX}_.f(a, ...b, 1);\n", "a.js")
    assert (use.arg_count, use.has_spread_arg) == (3, True)
    assert [a.position for a in use.args] == [0, 1, 2]
    use = only_call("javascript", f"{JS_PREFIX}_.f(a, 1);\n", "a.js")
    assert (use.arg_count, use.has_spread_arg) == (2, False)


def test_js_call_without_arguments() -> None:
    use = only_call("javascript", f"{JS_PREFIX}_.f();\n", "a.js")
    assert (use.args, use.arg_count, use.has_spread_arg) == ((), 0, False)


def test_js_new_without_parentheses_has_no_arguments() -> None:
    use = only_call("javascript", f"{JS_PREFIX}new _.X;\n", "a.js")
    assert (use.args, use.arg_count, use.has_spread_arg) == ((), 0, False)


def test_js_tagged_template_is_one_template_argument() -> None:
    use = only_call("javascript", f"{JS_PREFIX}_.f`x${{y}}`;\n", "a.js")
    assert [arg_to_dict(a) for a in use.args] == [arg("template_literal", has_substitutions=True)]
    assert (use.arg_count, use.has_spread_arg) == (1, False)


def test_request_example_require_lodash_template() -> None:
    source = 'const t = require("lodash/template");\nt("Hello <%= name %>")({ name });\n'
    calls = call_uses("javascript", source, "a.js")
    assert [(u.name, u.line) for u in calls] == [
        ("lodash/template", 2)
    ]  # 2つ目の呼び出しは追わない
    assert [arg_to_dict(a) for a in calls[0].args] == [arg("string_literal", length=17)]
    assert (calls[0].arg_count, calls[0].has_spread_arg) == (1, False)


def test_request_example_lodash_template_with_imports_option() -> None:
    assert js_args("src, { imports }") == [
        arg("identifier", name="src"),
        arg("object_literal", 1, keys=[key("imports", "identifier")], has_spread=False),
    ]


def test_js_reference_has_no_argument_fields() -> None:
    usage = analyze_source(
        "javascript", "a.js", f"{JS_PREFIX}const f = _.template;\n", include_args=True
    )
    refs = [u for u in usage.uses if u.kind == "reference"]
    assert [u.name for u in refs] == ["lodash.template"]
    assert (refs[0].args, refs[0].arg_count, refs[0].has_spread_arg) == (None, None, None)


# ---------------------------------------------------------------- Python の引数の分類

PY_SINGLE = [
    ('"abc"', arg("string_literal", length=3)),
    ('"a\\nb"', arg("string_literal", length=3)),  # Python は値の len
    ("''", arg("string_literal", length=0)),
    ('b"x"', arg("other")),
    ('f"x"', arg("template_literal", has_substitutions=False)),
    ('f"x{y}"', arg("template_literal", has_substitutions=True)),
    ("1", arg("number_literal")),
    ("1.5", arg("number_literal")),
    ("2j", arg("number_literal")),
    ("True", arg("boolean_literal")),
    ("False", arg("boolean_literal")),
    ("None", arg("null_literal")),
    ("opts", arg("identifier", name="opts")),
    ("os.environ", arg("member", name="os.environ")),
    ("a[0]", arg("member", name=None)),
    ("g().x", arg("member", name=None)),
    ("g()", arg("call")),
    ("dict(a=1)", arg("call")),
    ("[1]", arg("array_literal")),
    ("(1, 2)", arg("array_literal")),
    ("{1}", arg("array_literal")),
    ("lambda: 1", arg("function")),
    ("*xs", arg("spread")),
    ("x + 1", arg("other")),
    ("[i for i in x]", arg("other")),
    ("...", arg("other")),
    ("{}", arg("object_literal", keys=[], has_spread=False)),
    (
        '{"loader": L, k: 1, 2: "s", **extra}',
        arg(
            "object_literal",
            keys=[
                key("loader", "identifier"),
                key(None, "number_literal", computed=True),
                key(None, "string_literal", computed=True),
            ],
            has_spread=True,
        ),
    ),
]


@pytest.mark.parametrize("arguments, expected", PY_SINGLE)
def test_python_single_argument_shape(arguments: str, expected: dict) -> None:
    assert py_args(arguments) == [expected]


def test_python_keyword_arguments_follow_positional_ones() -> None:
    use = only_call(
        "python", f"{PY_PREFIX}yaml.load(s, *rest, Loader=yaml.SafeLoader, **kw)\n", "a.py"
    )
    assert [arg_to_dict(a) for a in use.args] == [
        arg("identifier", 0, name="s"),
        arg("spread", 1),
        arg("member", None, "Loader", name="yaml.SafeLoader"),
        arg("spread", None, None),
    ]
    assert (use.arg_count, use.has_spread_arg) == (4, True)


def test_python_keyword_written_before_starred_keeps_positional_first() -> None:
    use = only_call("python", f"{PY_PREFIX}yaml.f(a, k=1, *b)\n", "a.py")
    assert [(a.position, a.keyword, a.type) for a in use.args] == [
        (0, None, "identifier"),
        (1, None, "spread"),
        (None, "k", "number_literal"),
    ]


def test_python_call_without_arguments() -> None:
    use = only_call("python", f"{PY_PREFIX}yaml.f()\n", "a.py")
    assert (use.args, use.arg_count, use.has_spread_arg) == ((), 0, False)


def test_python_reference_has_no_argument_fields() -> None:
    usage = analyze_source("python", "a.py", f"{PY_PREFIX}f = yaml.load\n", include_args=True)
    refs = [u for u in usage.uses if u.kind == "reference"]
    assert [u.name for u in refs] == ["yaml.load"]
    assert (refs[0].args, refs[0].arg_count, refs[0].has_spread_arg) == (None, None, None)


# ---------------------------------------------------------------- enclosing_line


def test_python_enclosing_line() -> None:
    source = (
        "import yaml\n"  # 1
        "class C:\n"  # 2
        "    @staticmethod\n"  # 3
        "    def m(s):\n"  # 4
        "        return yaml.load(s)\n"  # 5
        "    X = yaml.dump(1)\n"  # 6
        "async def g():\n"  # 7
        "    h = lambda s: yaml.load(s)\n"  # 8
        "    return h\n"  # 9
        'yaml.load("x")\n'  # 10
    )
    usage = analyze_source("python", "a.py", source, include_args=True)
    assert sorted((u.line, u.enclosing, u.enclosing_line) for u in usage.uses) == [
        (5, "m", 4),
        (6, "C", 2),
        (8, "g", 7),
        (10, None, None),
    ]


def test_js_enclosing_line() -> None:
    source = (
        'const _ = require("lodash");\n'  # 1
        "function f() {\n"  # 2
        '  return _.a("x");\n'  # 3
        "}\n"  # 4
        "class K {\n"  # 5
        "  m() { return _.b(); }\n"  # 6
        "  static p = _.c();\n"  # 7
        "}\n"  # 8
        "const arrow = () => _.d();\n"  # 9
        "[1].map(function () { return _.e(); });\n"  # 10
        "export function g() {\n"  # 11
        "  [2].map(() => _.h());\n"  # 12
        "}\n"  # 13
    )
    usage = analyze_source("javascript", "a.js", source, include_args=True)
    assert sorted((u.line, u.enclosing, u.enclosing_line) for u in usage.uses) == [
        (3, "f", 2),
        (6, "m", 6),
        (7, "K", 5),
        (9, "arrow", 9),
        (10, None, None),
        (12, "g", 11),
    ]


# ---------------------------------------------------------------- 互換性(include_args なしは第4版と同じ)

SAMPLES = {
    "a.py": (
        "import yaml\nfrom jinja2 import Template\n"
        "def load(s):\n    return yaml.load(s, Loader=yaml.SafeLoader)\n"
        'Template("{{ x }}").render(x=1)\nref = yaml.dump\n'
    ),
    "b.js": (
        'const _ = require("lodash");\nconst t = require("lodash/template");\n'
        'function r(src) { return _.template(src, { imports: {} }); }\nt("x")({});\nconst k = _.keys;\n'
    ),
    "c.ts": 'import axios from "axios";\nexport async function get(u: string) { return axios.get(u as string); }\n',
}

OLD_USE_KEYS = ["language", "kind", "name", "top", "file", "line", "col", "enclosing"]
NEW_USE_KEYS = [*OLD_USE_KEYS, "enclosing_line", "arg_count", "has_spread_arg", "args"]


@pytest.fixture
def sample_root(tmp_path: Path) -> Path:
    for name, text in SAMPLES.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_without_include_args_the_output_has_no_new_keys(sample_root: Path) -> None:
    data = ExternalUsageUseCase().execute(sample_root).to_dict()
    assert data["uses"], "見本に uses がない"
    assert all(list(u) == OLD_USE_KEYS for u in data["uses"])
    assert data["schema_version"] == "1"


@pytest.mark.parametrize("options", [{}, {"include_args": True}, {"include_internal": True}])
def test_contract_version_is_always_right_after_schema_version(
    sample_root: Path, options: dict
) -> None:
    # 保存した JSON から版を見分けるため、オプションに関係なく常に出す(第4版以前の出力にはこのキーがない)
    data = ExternalUsageUseCase().execute(sample_root, **options).to_dict()
    # 契約 第6版で contract_version の直後に capabilities を足し、版を 6 に上げた(要求 R-round6)
    assert list(data)[:4] == ["schema_version", "contract_version", "capabilities", "tool"]
    assert data["contract_version"] == 6
    assert type(data["contract_version"]) is int


def test_include_args_only_adds_keys_and_changes_nothing_else(sample_root: Path) -> None:
    plain = ExternalUsageUseCase().execute(sample_root).to_dict()
    rich = ExternalUsageUseCase().execute(sample_root, include_args=True).to_dict()
    assert all(list(u) == NEW_USE_KEYS for u in rich["uses"])
    stripped = [{k: u[k] for k in OLD_USE_KEYS} for u in rich["uses"]]
    assert stripped == plain["uses"]
    for name in ("imports", "gaps", "files_scanned", "excluded_dirs", "schema_version", "root"):
        assert rich[name] == plain[name]
    assert "internal_imports" not in rich


def test_include_args_works_with_include_internal(sample_root: Path) -> None:
    data = (
        ExternalUsageUseCase()
        .execute(sample_root, include_args=True, include_internal=True)
        .to_dict()
    )
    assert "internal_imports" in data
    assert all(list(u) == NEW_USE_KEYS for u in data["uses"])


def test_include_args_json_for_lodash_template_option(sample_root: Path) -> None:
    data = ExternalUsageUseCase().execute(sample_root, include_args=True).to_dict()
    row = next(u for u in data["uses"] if u["name"] == "lodash.template")
    assert row["file"] == "b.js"
    assert (row["enclosing"], row["enclosing_line"], row["arg_count"], row["has_spread_arg"]) == (
        "r",
        3,
        2,
        False,
    )
    assert row["args"] == [
        arg("identifier", name="src"),
        arg("object_literal", 1, keys=[key("imports", "object_literal")], has_spread=False),
    ]
    ref = next(u for u in data["uses"] if u["name"] == "lodash.keys")
    assert (ref["kind"], ref["args"], ref["arg_count"], ref["has_spread_arg"]) == (
        "reference",
        None,
        None,
        None,
    )


# ---------------------------------------------------------------- 文字列の定数の中身を出さない

SECRET = "Sup3rSecretValue9"


@pytest.mark.parametrize(
    "language, path, source",
    [
        (
            "python",
            "a.py",
            f'import yaml\nyaml.load("{SECRET}", key={{"k": "{SECRET}"}}, *["{SECRET}"])\n',
        ),
        ("python", "a.py", f'import yaml\nyaml.load(f"{SECRET}{{x}}", "pre{SECRET}")\n'),
        (
            "javascript",
            "a.js",
            f'const _ = require("lodash");\n_.template("{SECRET}", {{ a: "{SECRET}", [`{SECRET}`]: 1 }}, `{SECRET}${{x}}`);\n',
        ),
        (
            "typescript",
            "a.ts",
            f'import * as _ from "lodash";\n_.template("{SECRET}" as string);\n',
        ),
    ],
)
def test_string_literal_contents_never_appear_in_output(
    language: str, path: str, source: str
) -> None:
    usage = analyze_source(language, path, source, include_args=True)
    calls = [u for u in usage.uses if u.kind == "call"]
    assert calls and all(u.args for u in calls)
    dumped = json.dumps([[arg_to_dict(a) for a in u.args] for u in calls], ensure_ascii=False)
    assert SECRET not in dumped


def test_object_key_names_are_the_only_exception() -> None:
    # 契約: 計算されない鍵の名前は、引き金の条件(設定の鍵)を答えるために出す。値の文字列は出さない
    js = js_args(f'{{ "{SECRET}": 1, k: "{SECRET}v" }}')
    assert [k["name"] for k in js[0]["keys"]] == [SECRET, "k"]
    assert f"{SECRET}v" not in json.dumps(js)
    py = py_args(f'{{"{SECRET}": 1, "k": "{SECRET}v"}}')
    assert [k["name"] for k in py[0]["keys"]] == [SECRET, "k"]
    assert f"{SECRET}v" not in json.dumps(py)


_SAFE_TEXT = st.text(alphabet=string.ascii_letters + string.digits, min_size=12, max_size=40)


@settings(max_examples=60, deadline=None)
@given(secret=_SAFE_TEXT)
def test_property_python_string_contents_are_not_recorded(secret: str) -> None:
    source = f"import yaml\nyaml.load({secret!r}, {{'k': {secret!r}}}, x={secret!r})\n"
    use = only_call("python", source, "a.py")
    assert secret not in json.dumps([arg_to_dict(a) for a in use.args])
    assert use.args[0].length == len(secret)


@settings(max_examples=60, deadline=None)
@given(secret=_SAFE_TEXT)
def test_property_js_string_contents_are_not_recorded(secret: str) -> None:
    source = (
        f'const _ = require("lodash");\n_.template("{secret}", {{ k: "{secret}" }}, `{secret}`);\n'
    )
    use = only_call("javascript", source, "a.js")
    assert secret not in json.dumps([arg_to_dict(a) for a in use.args])
    assert use.args[0].length == len(secret)
