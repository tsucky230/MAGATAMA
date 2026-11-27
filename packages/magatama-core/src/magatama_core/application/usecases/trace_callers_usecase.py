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
- files.hash はファイルのバイト列の SHA-256(16進の小文字)。files.last_indexed は最後に索引した時刻(整数)
- ファイルを索引し直すと、そのファイルのノードに入る辺は、ほかのファイルから入るものも含めて消える。ほかのファイルの
  辺は、そのファイルが索引し直されるまで戻らない(comP の graph/mod.rs の clear_file_symbols に、受け入れた割り切りと
  して明記されている)。だから「起点のファイルが新しい」は「入る辺が揃っている」を意味しない
- インスタンスの生成(``Benchmark()``・``new K()``)の辺は、``__init__``・``constructor`` ではなくクラスのノードに入る

契約の改訂(2026-11-28、reviewer の指摘): 辺が消えている可能性(possibly_missing_edges)、コンストラクタの起点、
line・depth の型の検査、判定の順、not_found の candidates を、下の docstring に足した。
"""

from __future__ import annotations

import hashlib
import re
import sqlite3
import urllib.parse
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from magatama_core.application.usecases.change_scope_usecase import normalize_comp_path
from magatama_core.infrastructure.storage.comp_index_reader import (
    CompIndexNotFoundError,
    resolve_db_path,
)
from magatama_core.infrastructure.storage.comp_schema import SUPPORTED_COMP_SCHEMA_VERSIONS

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
    "possibly_missing_edges",
)

# comP が呼び出しの辺を作る言語(files.language の値)。possibly_missing の判定で見るファイル
CODE_LANGUAGES = ("python", "javascript", "js", "jsx", "typescript", "tsx", "rust", "go")

# 起点がこれらの名前で、scope が同じファイルのクラスなら、そのクラスに入る辺(インスタンスの生成)も起点に入る辺とみなす
CONSTRUCTOR_NAMES = ("__init__", "__new__", "constructor")

# found・no_indexed_callers のとき必ず付ける固定の文
LIMITATIONS = (
    "comP call edges are resolved by name; calls with ambiguous names are not recorded, "
    "so missing callers do not prove the function is unreachable.",
    "comP attributes a call to the nearest preceding declaration; anonymous and arrow "
    "functions are not nodes.",
    "Node lines are definition lines; comP does not store call-site lines.",
    "A caller of kind class makes the call in its class body, which runs when the class "
    "is defined (at import time), not when the class is called.",
    "comP drops edges into a file when it re-indexes that file, until the calling files are "
    "re-indexed; a full re-index of comP restores them.",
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
    - candidates: unresolved のとき、行の昇順で(下の node の形から depth・stale を除く)。not_found では、同じファイルで
      kind が TARGET_KINDS、name が一致するノードすべて(scope と line では絞らない。なければ空)。ambiguous では絞った後の
      2件以上。class_body ではそのクラス1件。unsupported_name では空。ほかの status では空
    - constructor_of: 起点がコンストラクタ(execute の手順8')なら、そのクラスのノード(start と同じ形)。ほかは None
    - possibly_missing: 辺が消えている可能性のあるファイル(execute の手順9)の files.path の昇順の一覧。なければ空
    - nodes: 起点を除く、たどった呼び出し元のノード。各 ``{id, name, scope, file, line, kind, is_exported, depth, stale}``
        - id: ``"n<comP の nodes.id>"``。line: comP の定義行。kind: comP の kind の文字列そのまま
        - is_exported: comP が真なら True、それ以外は None(Python は comP が設定せず、JS は CommonJS の公開を見ないため、
          偽を「公開されていない」として出さない)
        - depth: 起点から最初に届いた段(1始まり)
        - stale: そのノードのファイルの今の内容の SHA-256 が索引と違えば True、同じなら False、読めなければ None
      並び順は (depth, file, line, name, id)
    - edges: function_call の辺 ``{from, to, relation}``(from が呼び出し元)のうち、to が起点(constructor_of のクラスを含む)か depth_analyzed より浅い段の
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
    constructor_of: dict[str, Any] | None = None
    possibly_missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """キーはフィールド名そのまま(status, reason, start, candidates, nodes, edges, truncated,
        depth_analyzed, limitations, warnings, errors, db_path, constructor_of, possibly_missing)。"""
        return asdict(self)


def _file_sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _public_node(row: Any, file_path: str) -> dict[str, Any]:
    nid, name, kind, line, scope, exported = row[:6]
    return {
        "id": f"n{nid}",
        "name": name,
        "scope": scope,
        "file": file_path,
        "line": line,
        "kind": kind,
        "is_exported": True if exported else None,
    }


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
            1. file・function が空(空白だけを含む)、line が None でも int でもない、depth が int でない
               (bool は int とみなさない。"3" のような文字列も誤り)なら ValueError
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
            8'. 起点の name が CONSTRUCTOR_NAMES のどれかで、scope と同じ名前の class のノードが同じファイルにちょうど
               1つあれば、そのクラスを constructor_of にし、クラスに入る function_call の辺も起点に入る辺とみなす
               (インスタンスの生成。クラスに入る辺の from は depth 1 の呼び出し元になる)
            9. 辺が消えている可能性: 入る辺を読んだノード(起点、constructor_of、depth_analyzed より浅い段のノード)ごとに、
               そのノードのファイルを F として、次をすべて満たすファイル G を possibly_missing に入れる:
               G ≠ F、G の files.language が CODE_LANGUAGES のどれか、G の last_indexed が F の last_indexed より小さい、
               G のどのノードから F のどのノードへも function_call の辺がない(1本でもあれば G は F の索引し直しの後に
               辺を作り直している)、G の今の内容がそのノードの名前(constructor_of ならクラスの名前)を語として含む
               (前後が英数字・``_``・``$`` でない)。G が読めなければ含むとみなす。
               possibly_missing が空でないとき: 8 の結果が no_indexed_callers なら unknown / possibly_missing_edges、
               found なら found のまま warnings に書く
        ファイル直下の利用(enclosing が null)は起点にできない。呼び出し側で扱う(空の名前は上の1で ValueError)。

        例外: ValueError(上の1)のほかは投げない(sqlite の失敗は unknown / index_unreadable)。
        """
        if not file.strip() or not function.strip():
            raise ValueError("file and function must not be empty")
        if line is not None and (not isinstance(line, int) or isinstance(line, bool)):
            raise ValueError("line must be an int or None")
        if not isinstance(depth, int) or isinstance(depth, bool):
            raise ValueError("depth must be an int")
        depth_analyzed = max(1, min(10, depth))
        result = TraceCallersResult(status="unknown", depth_analyzed=depth_analyzed)

        def fail(status: str, reason: str, message: str) -> TraceCallersResult:
            result.status = status
            result.reason = reason
            result.errors.append(message)
            return result

        try:
            db_path = resolve_db_path(path)
        except CompIndexNotFoundError as exc:
            return fail("unknown", "index_not_found", str(exc))
        result.db_path = str(db_path)
        uri = f"file:{urllib.parse.quote(db_path.as_posix())}?mode=ro"
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(uri, uri=True)
            conn.execute("PRAGMA busy_timeout=5000")
            return self._trace(
                conn, db_path, file, function.strip(), line, depth_analyzed, result, fail
            )
        except sqlite3.Error as exc:
            result.start = None
            result.candidates = []
            result.nodes = []
            result.edges = []
            result.truncated = False
            result.limitations = []
            return fail("unknown", "index_unreadable", f"comP index could not be read: {exc}")
        finally:
            if conn is not None:
                conn.close()

    def _trace(
        self,
        conn: sqlite3.Connection,
        db_path: Path,
        file: str,
        function: str,
        line: int | None,
        depth: int,
        result: TraceCallersResult,
        fail: Any,
    ) -> TraceCallersResult:
        metadata: dict[str, str] = {}
        try:
            metadata = dict(conn.execute("SELECT key, value FROM metadata").fetchall())
        except sqlite3.OperationalError:
            pass
        version = metadata.get("schema_version")
        if version is None:
            result.warnings.append(
                "comP index has no schema_version (comP older than 0.12.3); continuing."
            )
        elif version not in SUPPORTED_COMP_SCHEMA_VERSIONS:
            return fail(
                "unknown",
                "unsupported_index_version",
                f"comP index format {version!r} is not supported by this MAGATAMA.",
            )
        file_rows = conn.execute(
            "SELECT id, path, hash, language, last_indexed FROM files"
        ).fetchall()

        parent = db_path.parent
        root = parent.parent if parent.name == ".comp" else parent
        wanted = normalize_comp_path(file)
        start_file = next((r for r in file_rows if normalize_comp_path(r[1]) == wanted), None)
        if start_file is None:
            return fail("unknown", "file_not_indexed", f"{file!r} is not in the comP index.")
        start_fid, start_path, start_hash = start_file[:3]
        digest = _file_sha256(root / start_path)
        if digest is None:
            return fail("unknown", "file_unreadable", f"{start_path!r} could not be read.")
        if digest != str(start_hash).lower():
            return fail("unknown", "stale_index", f"{start_path!r} changed since it was indexed.")

        parts = function.split(".")
        if len(parts) > 2 or any(not p for p in parts):
            return fail("unresolved", "unsupported_name", f"Unsupported name form: {function!r}")
        scope_wanted, name = (parts[0], parts[1]) if len(parts) == 2 else (None, parts[0])

        placeholders = ",".join("?" * len(TARGET_KINDS))
        rows = conn.execute(
            "SELECT id, name, kind, line, scope, is_exported FROM nodes "
            f"WHERE file_id = ? AND name = ? AND kind IN ({placeholders}) ORDER BY line, id",
            (start_fid, name, *TARGET_KINDS),
        ).fetchall()
        all_rows = rows
        if scope_wanted is not None:
            rows = [r for r in rows if r[4] == scope_wanted]
        matched = [r for r in rows if line is None or r[3] == line]
        if len(matched) != 1:
            result.candidates = [_public_node(r, start_path) for r in (matched or all_rows)]
            if not matched:
                return fail(
                    "unresolved", "not_found", f"No function {function!r} found in {start_path!r}."
                )
            return fail(
                "unresolved",
                "ambiguous",
                f"{function!r} matches {len(matched)} nodes in {start_path!r}; pass line.",
            )
        start_row = matched[0]
        if start_row[2] == "class":
            result.candidates = [_public_node(start_row, start_path)]
            return fail(
                "unresolved",
                "class_body",
                f"{function!r} is a class; uses in a class body run at definition time, "
                "so its callers cannot be traced.",
            )
        result.start = _public_node(start_row, start_path)
        start_id = int(start_row[0])

        # 8': コンストラクタは、クラスに入る辺(インスタンスの生成)も起点に入る辺とみなす
        roots = [start_id]
        possible_nodes: list[tuple[str, int]] = [(start_row[1], int(start_fid))]
        if start_row[1] in CONSTRUCTOR_NAMES and start_row[4]:
            classes = conn.execute(
                "SELECT id, name, kind, line, scope, is_exported FROM nodes "
                "WHERE file_id = ? AND name = ? AND kind = 'class'",
                (start_fid, start_row[4]),
            ).fetchall()
            if len(classes) == 1:
                result.constructor_of = _public_node(classes[0], start_path)
                roots.append(int(classes[0][0]))
                possible_nodes.append((classes[0][1], int(start_fid)))

        paths = {int(r[0]): (r[1], str(r[2]).lower()) for r in file_rows}
        node_info: dict[int, dict[str, Any]] = {}
        visited = set(roots)
        frontier = list(roots)
        broken = False
        truncated = False
        for level in range(1, depth + 1):
            found: set[int] = set()
            for target in frontier:
                sources = conn.execute(
                    "SELECT DISTINCT from_id FROM edges WHERE to_id = ? AND kind = 'function_call'",
                    (target,),
                ).fetchall()
                for (src,) in sources:
                    if src == target:
                        continue
                    row = conn.execute(
                        "SELECT id, name, kind, line, scope, is_exported, file_id "
                        "FROM nodes WHERE id = ?",
                        (src,),
                    ).fetchone()
                    if row is None:
                        if not broken:
                            result.warnings.append(
                                "Some function_call edges point to nodes missing from the index."
                            )
                        broken = True
                        continue
                    if src in visited:
                        continue
                    found.add(src)
                    fid = int(row[6])
                    info = _public_node(row, paths.get(fid, ("<unknown>", ""))[0])
                    info["depth"] = level
                    info["_fid"] = fid
                    node_info[src] = info
                    if level < depth:
                        possible_nodes.append((row[1], fid))
            visited |= found
            frontier = sorted(found)
            if not frontier:
                break
        else:
            # depth の上限の段のノードに、まだ nodes にない呼び出し元があるか
            for target in frontier:
                for (src,) in conn.execute(
                    "SELECT DISTINCT from_id FROM edges WHERE to_id = ? AND kind = 'function_call'",
                    (target,),
                ):
                    if src != target and src not in visited:
                        truncated = True

        if not node_info and broken:
            return fail(
                "unknown",
                "broken_edges",
                "Edges into the start reference nodes missing from the index; "
                "callers cannot be ruled out.",
            )

        stale_cache: dict[int, bool | None] = {}
        for info in node_info.values():
            fid = info.pop("_fid")
            if fid not in stale_cache:
                known = paths.get(fid)
                found_hash = _file_sha256(root / known[0]) if known else None
                stale_cache[fid] = None if found_hash is None else found_hash != known[1]
                if stale_cache[fid] is None:
                    result.warnings.append(
                        f"{info['file']!r} could not be read; staleness unknown."
                    )
                elif stale_cache[fid]:
                    result.warnings.append(f"{info['file']!r} changed since it was indexed.")
            info["stale"] = stale_cache[fid]

        result.nodes = sorted(
            node_info.values(),
            key=lambda n: (n["depth"], n["file"], n["line"], n["name"], int(n["id"][1:])),
        )
        depth_of = {**dict.fromkeys(roots, 0), **{nid: n["depth"] for nid, n in node_info.items()}}
        edge_set: set[tuple[str, str]] = set()
        for to_id, d in depth_of.items():
            if d >= depth:
                continue
            for (src,) in conn.execute(
                "SELECT DISTINCT from_id FROM edges WHERE to_id = ? AND kind = 'function_call'",
                (to_id,),
            ):
                if src != to_id and src in depth_of:
                    edge_set.add((f"n{src}", f"n{to_id}"))
        result.edges = [
            {"from": a, "to": b, "relation": "function_call"} for a, b in sorted(edge_set)
        ]
        result.truncated = truncated
        result.limitations = list(LIMITATIONS)

        # 9: 索引し直しで消えた辺の可能性
        suspects = self._possibly_missing(conn, root, file_rows, possible_nodes)
        result.possibly_missing = suspects
        if not result.nodes:
            if suspects:
                result.limitations = []
                return fail(
                    "unknown",
                    "possibly_missing_edges",
                    "Edges into the start may have been dropped when its file was re-indexed; "
                    f"files that may call it: {', '.join(suspects)}.",
                )
            result.status = "no_indexed_callers"
            return result
        if suspects:
            result.warnings.append(
                "Edges may be missing (file re-indexed after these files): " + ", ".join(suspects)
            )
        result.status = "found"
        return result

    @staticmethod
    def _possibly_missing(
        conn: sqlite3.Connection,
        root: Path,
        file_rows: list[Any],
        targets: list[tuple[str, int]],
    ) -> list[str]:
        by_id = {int(r[0]): r for r in file_rows}
        contents: dict[int, str | None] = {}
        has_edge: dict[tuple[int, int], bool] = {}
        suspects: set[str] = set()

        def content(fid: int) -> str | None:
            if fid not in contents:
                try:
                    data = (root / by_id[fid][1]).read_bytes()
                    contents[fid] = data.decode("utf-8", errors="replace")
                except OSError:
                    contents[fid] = None
            return contents[fid]

        def edge_between(g: int, f: int) -> bool:
            if (g, f) not in has_edge:
                has_edge[(g, f)] = (
                    conn.execute(
                        "SELECT 1 FROM edges e JOIN nodes a ON a.id = e.from_id "
                        "JOIN nodes b ON b.id = e.to_id "
                        "WHERE e.kind = 'function_call' AND a.file_id = ? AND b.file_id = ? "
                        "LIMIT 1",
                        (g, f),
                    ).fetchone()
                    is not None
                )
            return has_edge[(g, f)]

        for name, fid in targets:
            owner = by_id.get(fid)
            if owner is None:
                continue
            pattern = re.compile(r"(?<![A-Za-z0-9_$])" + re.escape(name) + r"(?![A-Za-z0-9_$])")
            for gid, row in by_id.items():
                if gid == fid or row[1] in suspects:
                    continue
                if row[3] not in CODE_LANGUAGES or not (row[4] < owner[4]):
                    continue
                if edge_between(gid, fid):
                    continue
                text = content(gid)
                if text is None or pattern.search(text):
                    suspects.add(row[1])
        return sorted(suspects)
