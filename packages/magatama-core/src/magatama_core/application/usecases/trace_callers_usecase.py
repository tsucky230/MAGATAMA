"""関数を1つに特定し、comP の索引で呼び出し元をたどる(契約 2026-11-28。設計は tasks/plan.md)。

KAGAMI が、外部パッケージの利用の箇所(利用の地図の uses の file・enclosing・enclosing_line)から、
製品の入口までの呼び出しの経路を調べるための道具。comP の索引(``.comp/index.db``)を読み取り専用で開き、
対象のファイルは SHA-256 を計算するために読むだけ。どこにも書き込まない。

comP の索引について(comP の daemon/src/indexer の parser.rs・dependency.rs で確認):
- nodes の name は素の名前、scope は1段上のシンボルの名前(メソッドならクラス、入れ子の関数なら外側の関数)、
  line は定義の構文ノードの開始行(1始まり)
- JS/TS でノードになるのは function_declaration・class_declaration・method_definition(TS は interface・type も)だけ。
  ``const f = () => {}`` などはノードにならない
- 呼び出しの辺(edges の kind ``function_call``)は名前で引く近似。曖昧な名前の呼び出しは辺にならない。
  呼び出しの行は持たない
- files.hash はファイルのバイト列の SHA-256(16進の小文字)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STATUSES = ("found", "no_indexed_callers", "unresolved", "unknown")

# unresolved / unknown の理由
UNRESOLVED_REASONS = ("not_found", "ambiguous", "unsupported_name", "class_body")
UNKNOWN_REASONS = (
    "index_not_found",
    "index_unreadable",
    "unsupported_index_version",
    "file_not_indexed",
    "file_unreadable",
    "stale_index",
    "broken_edges",
)

# found・no_indexed_callers のとき必ず付ける固定の文
LIMITATIONS = (
    "comP call edges are resolved by name; calls with ambiguous names are not recorded, "
    "so missing callers do not prove the function is unreachable.",
    "comP attributes a call to the nearest preceding declaration; anonymous and arrow "
    "functions are not nodes.",
    "Node lines are definition lines; comP does not store call-site lines.",
    "A caller of kind class makes the call in its class body, which runs when the class "
    "is defined (at import time), not when the class is called.",
)

# 呼び出し元として特定の対象にする comP のノードの kind
TARGET_KINDS = ("function", "method", "class")


@dataclass
class TraceCallersResult:
    """trace_callers の結果。``to_dict()`` が CLI・MCP の出力の形。

    - status: STATUSES のどれか
        - found: 起点を1つに特定でき、function_call の呼び出し元が1件以上ある
        - no_indexed_callers: 起点を1つに特定でき、索引は対応する版で読め、起点のファイルは索引と同じ内容で、
          起点に入る function_call の辺が0本(索引に記録された呼び出し元がない。comP は曖昧な名前の呼び出しを
          辺にしないので、呼ばれていないことの証明ではない。「経路がない」と断定する status は持たない)
        - unresolved: 起点を1つに特定できない(reason は UNRESOLVED_REASONS)
        - unknown: 調べられない(reason は UNKNOWN_REASONS)
    - reason: unresolved・unknown のとき理由の語。found・no_indexed_callers では None
    - start: 起点のノード(下の node の形。depth・stale は含めない)。unresolved・index 系の unknown では None
    - candidates: unresolved のとき、同じファイルで名前が一致したノード(下の node の形から depth・stale を除く)を
      行の昇順で。not_found で名前の一致もなければ空。ほかの status では空
    - nodes: 起点を除く、たどった呼び出し元のノード。各 ``{id, name, scope, file, line, kind, is_exported, depth, stale}``
        - id: ``"n<comP の nodes.id>"``。line: comP の定義行。kind: comP の kind の文字列そのまま
        - is_exported: comP が真なら True、それ以外は None(Python は comP が設定せず、JS は CommonJS の公開を見ないため、
          偽を「公開されていない」として出さない)
        - depth: 起点から最初に届いた段(1始まり)
        - stale: そのノードのファイルの今の内容の SHA-256 が索引と違えば True、同じなら False、読めなければ None
      並び順は (depth, file, line, name, id)
    - edges: function_call の辺 ``{from, to, relation}``(from が呼び出し元)のうち、to が起点か depth_analyzed より浅い段の
      ノードで、from が起点か nodes にあるものすべて(循環して起点や既出のノードに戻る辺も含む。自分への辺は含めない)。
      relation は ``"function_call"``。並び順は (from, to) の文字列の昇順。同じ組は1本
    - truncated: depth の上限の段のノードに、起点でも nodes にもない呼び出し元(function_call の辺の from)があれば True
    - depth_analyzed: 1〜10 に丸めた depth
    - limitations: found・no_indexed_callers のとき LIMITATIONS をそのまま。ほかの status では空
    - warnings: 続けられたが知らせること(comP の版が書かれていない、呼び出し元のファイルが古い・読めない、など)
    - errors: unknown・unresolved の説明(人が読む文)
    """

    status: str
    reason: str | None = None
    start: dict[str, Any] | None = None
    candidates: list[dict[str, Any]] = field(default_factory=list)
    nodes: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    truncated: bool = False
    depth_analyzed: int = 3
    limitations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    db_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """キーはフィールド名そのまま(status, reason, start, candidates, nodes, edges, truncated,
        depth_analyzed, limitations, warnings, errors, db_path)。"""
        raise NotImplementedError


class TraceCallersUseCase:
    """関数を起点に、comP の索引で呼び出し元をたどる。"""

    def execute(
        self,
        path: str | Path,
        file: str,
        function: str,
        line: int | None = None,
        depth: int = 3,
    ) -> TraceCallersResult:
        """起点を特定し、呼び出し元を depth 段までたどる。

        Args:
            path: comP の作業フォルダ(``.comp/index.db`` を含む)、``.comp`` フォルダ、または index.db そのもの。
                作業フォルダは、db が ``.comp`` の中なら ``.comp`` の親、そうでなければ db のあるフォルダ
            file: 作業フォルダからの相対パス(``/`` でも ``\\`` でも)。comP の files.path と、区切りをそろえて
                完全一致で引く(Windows では大文字小文字を区別しない。接尾辞での一致はしない)
            function: 利用の地図の enclosing と同じ書き方の名前、または ``Scope.name``(scope で絞る)。
                ``.`` を2つ以上含む名前と、``.`` の前後が空の名前(``View.``・``.render``)は unresolved / unsupported_name
            line: 起点の定義行(利用の地図の enclosing_line)。与えたら行の完全一致でも絞る
            depth: たどる段の数。1〜10 に丸める

        判定の順(最初に当たったもので返す):
            1. file・function が空(空白だけを含む)なら ValueError
            2. index.db が見つからない → unknown / index_not_found。開けない・必要な表がない → unknown / index_unreadable
            3. metadata の schema_version が対応外(comp_schema.SUPPORTED_COMP_SCHEMA_VERSIONS にない)→
               unknown / unsupported_index_version。schema_version がない場合は warnings に書いて続ける
            4. file が索引にない → unknown / file_not_indexed
            5. 起点のファイルが読めない → unknown / file_unreadable。内容の SHA-256 が files.hash と違う → unknown / stale_index
            6. function の名前の形が対応外 → unresolved / unsupported_name
            7. 候補 = そのファイルのノードで、kind が TARGET_KINDS、name が一致(``Scope.name`` なら scope も一致)、
               line を与えたら line も一致するもの。0件 → unresolved / not_found、2件以上 → unresolved / ambiguous。
               1件で kind が class → unresolved / class_body(クラス本体の利用はクラスの定義時、つまり読み込み時に動くので、
               クラスの呼び出し元をたどると経路を誤る。candidates にそのクラスを入れる)
            8. 起点から function_call の辺を逆向き(呼び出し先 → 呼び出し元)に depth 段まで幅優先でたどる。
               自分への辺は無視する。辺の片方の端が nodes 表にない(切れた辺)が、たどったノードに入る辺にあれば、
               warnings に書く。呼び出し元が1件以上なら found、0件なら no_indexed_callers。ただし切れた辺があって
               呼び出し元が0件なら unknown / broken_edges(「ない」と言えないため)
        ファイル直下の利用(enclosing が null)は起点にできない。呼び出し側で扱う(空の名前は上の1で ValueError)。

        例外: ValueError(上の1)のほかは投げない(sqlite の失敗は unknown / index_unreadable)。
        """
        raise NotImplementedError
