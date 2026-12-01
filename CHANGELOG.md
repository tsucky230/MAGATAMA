# Changelog

All notable changes to MAGATAMA (勾玉) will be documented in this file.

MAGATAMA は [YATA (八咫)](https://github.com/nahisaho/YATA) のフォークです。
**0.5.0 までのリリースは上流 YATA で行われた履歴**であり、当時の記録として原文のまま残しています。
`[Unreleased]` 以降が MAGATAMA としての変更です。

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- feat: 外部パッケージの利用の地図を返す CLI `magatama usage PATH --json` と MCP ツール `analyze_external_usage` を追加。
  Python(`ast`)と JS/TS(tree-sitter)で、外部 import・呼び出し箇所と、調べ切れなかった箇所(`gaps`:
  `parse_error`・`dynamic_import`・`dynamic_eval`・`string_reference` など)を返す。脆弱性スキャナの検出を
  「このリポジトリはそのパッケージを使っていない」とふるい分ける用途向け。comP の索引は使わず、既存の解析器と
  グラフは変えない。対象のディレクトリには書き込まない
- feat: `magatama usage --internal`(MCP: `include_internal`)で、ディレクトリの中のモジュールどうしの読み込み
  (JS/TS の `./`・`../`・`/`・`#` の指定子、Python の相対 import と package の決まる `import_module`)を `internal_imports` に
  1 本ずつ返す。部品のソースの中で危険な関数に届くかを調べる用途向け。指定しないときの出力は変えない
- feat: `magatama usage --args`(MCP: `include_args`)で、呼び出しごとに引数の形(`args`:位置・種類・オブジェクトの鍵など)・
  `arg_count`・`has_spread_arg` と、囲んでいる関数の定義の行 `enclosing_line` を返す。文字列の定数の中身は出さない
  (長さだけ。オブジェクトの鍵の名前は出す)
- feat: `usage --json`(MCP: `analyze_external_usage`)の最上位に、`schema_version` の直後へ契約の版 `contract_version`(今は 5)を
  常に出す。保存した JSON の版を見分けるため(第4版以前の出力にはこのキーがない)。ほかの出力は変えない
- feat: CLI `magatama callers PATH --file F --function NAME [--line N] [--depth N]` と MCP ツール `trace_callers` を追加。
  comP の索引で関数を 1 つに特定し、呼び出し元を深さまでたどる。結果は `found`・`no_indexed_callers`・`unresolved`・`unknown`。
  comP の呼び出しの辺は名前で引く近似なので、`no_indexed_callers` は呼ばれていないことの証明ではない
- feat: 利用の地図(契約 第6版)で、読み込んだ名前が呼び出し以外に使われた箇所を `uses` の `kind: "reference"` として記録する
  (関数の引数・代入の右辺・return・yield・`module.exports`・`export`・`__all__`・オブジェクトや配列の値・spread など、値として
  読まれた所すべて。TS の型の位置と値の `typeof` は除く)。`const f = _.template; f(x)`(Python は1回だけの代入)の別名をたどって
  call にし、名前に入れない `require("x")(...)`・`require("x").y(...)`・`export … from` も記録する。最上位の `contract_version` を 6 に
  上げ、その直後に `capabilities: ["binding_escapes"]` を常に出す。第5版までの記録は変えず、件が増えるだけ。
  既知の限界(Python の暗黙の書き出しなど)は external_usage_usecase.py の docstring「契約 第6版」B9

### Changed

- `importlib.import_module(".x", package=__package__)` を `gaps` の `dynamic_import` に出さないようにした
  (`__package__` は自分のパッケージなので、外部パッケージの読み込みではない)

## [0.7.3] - 2026-11-21

### Added

- feat: comP の索引の形式の版（`metadata.schema_version`、comP 0.12.3 から）を読み込み時に確かめ、
  ずれていれば `read_external_graph`・`analyze_change_scope`・`get_entity_history` の応答の `warnings` に
  どちらを更新すべきかを載せる。版がない（comP が古い）・対応外の版（MAGATAMA が古い）のどちらでも
  読み込みは止めない

## [0.7.2] - 2026-11-21

### Fixed

- fix: 0.7.1 が依存を `mcp>=1.0.0,<3` と宣言していたため、mcp 1.x が入った環境では
  インストールは成功するのに、起動時に `MCPServer` の ImportError になっていた。
  コードが必要とする `mcp>=2.3.0,<3` に直した（mcp 2.3 は pydantic 2.12 以上を必要とする）

## [0.7.1] - 2026-11-21

### Fixed

- fix: `analyze_change_scope` が、同じサーバーで前に読み込んだ別のワークスペースの索引まで
  照合と二重登録の検査に含めていた問題を修正。別のプロジェクトを解析した後では、`README.md`
  のような同名ファイルが「曖昧」で失敗し、無関係なファイルでも「パス表記の二重登録」として
  `risk_level=unknown` になっていた。解析を、今回読み込んだ索引の別名（alias）のモジュールと
  シンボルに限定した

### Changed

- build: 依存を最新にし、MCP の Python SDK を 2 系へ移行（`mcp>=1.0.0,<3`、2.3.0 で確認）。
  FastMCP が `MCPServer` に改名されたのに合わせ、SSE のポートは `run()` の引数で渡すようにした。
  サーバー情報（`serverInfo.version`）に MAGATAMA の版を載せる。MCP プロトコル 2024-11-05 /
  2025-06-18 / 2025-11-25 のクライアントで initialize・tools/list・tools/call を確認済み
- chore: ruff 0.17 に合わせ、新しく既定に入った PLR0917 を除外し、Markdown 内のコードブロックを
  整形の対象外にした

## [0.7.0] - 2026-11-17

### Added

- feat: 履歴レコードに `agent` フィールドを追加（`magatama` /
  `magatama-patrol` / `magatama-handoff` / `magatama-hook`）。comP 側の
  `SessionCall.agent` が未設定時 `"unknown"` になる問題を解消し、
  session_recall で記録の出所が判別できるようになった
- Added `analyze_change_scope` over comP's code graph, including cross-root paths and ambiguity detection.
- Reworked README and GitHub Pages around change review and session history workflows.

### Fixed

- fix: `comp_history_writer.append_history_record` が排他ロックを取らずに
  `.comp/history/log-YYYY-MM.jsonl` へ直接追記していた問題を修正。comP の
  `append_history_line`（`std::fs::File::lock()`）と同一のOSプリミティブで
  競合する排他ロックを実装（Windows: `msvcrt.locking`、Unix: `fcntl.flock`）。
  comP 実バイナリとの並行書き込み結合テストで実機競合を確認済み
- fix: Stop hook（`.claude/hooks/history-record.sh`）が `fs.appendFileSync` で
  ロックを経由しない「第3の書き手」になっていた問題を修正。`comp-daemon
  append-history` 経由に統一し、バイナリ未解決時のみ直接書き込みにフォールバック
  する（バイナリが起動して失敗した場合は無ロック書き込みをしない）
- Normalized Windows path variants when loading comP index data.

### Changed

- docs: `steering/product.ja.md` の Product Roadmap を Phase 0/1/2 として
  再整理（[ADR-005](storage/specs/ADR-005-no-multi-llm-routing.md) 参照）。
  マルチLLM Director/ルーター化の提案を却下し、既存機能の普及を優先する方針を明記

## [0.6.0] - 2026-07-16

### Added

- feat: comP セッショングラフ・ブリッジ。`.comp/session-memory.json` と
  `.comp/history/*.jsonl` のセッション記録を SESSION エンティティとして
  知識グラフに取り込み、記録が言及する files/symbols を既存コードエンティティへ
  DISCUSSED リレーションで接続する。MCP ツール `read_external_sessions` を追加
  （FastMCP サーバー・CLI 用サーバーの両方）
- feat: `magatama patrol` コマンド。comP の index.db を定期巡回して前回との差分
  （ファイル hash / シンボル signature）を検出し、変化シンボルに impact/quality
  分析を適用、結果を `.comp/history/log-YYYY-MM.jsonl` に comP デーモンと同形式で
  追記する。次セッションの `session_recall` が「留守中の変化と影響範囲」を拾える

- feat: MCP ツール `generate_handoff`。直近の comP セッション記録（patrol の
  メモ含む）と git の現状（ブランチ・未コミット・直近コミット）から、トークン
  予算指定つきの引継ぎ Markdown を生成して `.comp/history` に記録する。
  コンテキスト枯渇後も、新チャットは `session_recall` 一発で続きから始められる
- feat: `/wrapup` スキル（`.claude/skills/wrapup/`）。セッション中の「やる」
  宣言と git の実変更を突合し、✅完了 / ❌未着手 / ⚠️判定不能で報告して
  session_log に記録する
- feat: 制約番犬 hook（`.claude/hooks/constraint-watchdog.sh` + PreToolUse）。
  `.comp/constraints.json` に登録した「修正禁止」ファイルへの Edit/Write を
  検出し、additionalContext で警告を注入する（物理ブロックはしない。
  constraints.json 不在・破損時は素通し）

- feat: MCP ツール `get_entity_history`（両サーバー）。ファイル/シンボル名から
  DISCUSSED リンクを逆引きし、「そのコードを過去にどの依頼が触ったか」
  （request/outcome/日時、新しい順）と現在の impact 分析を1コールで返す。
  `path` 指定で index + セッションの自動読込も可能
- feat: patrol × 制約番犬の連携。patrol の変更検知時に `.comp/constraints.json`
  と突合し、制約対象ファイル/シンボルの変更を `[CRITICAL]` 等の severity 付きで
  summary 先頭と履歴（query: 「制約対象の変更を検知」）に記録する。
  constraints.json の Python リーダー（`comp_constraints_reader`）を新設
- feat: comP 由来の hook を配備（`.claude/hooks/history-record.sh` = Stop で
  対話を .comp/history に自動記録、`context-inject.sh` = UserPromptSubmit で
  直近5件を自動注入）。CLAUDE.md の「自動注入」記述が本リポジトリでも実態に
  なった。inject は `query` キーのレコードも読む（移植時に見つけた comP 版の
  request キー限定バグは comP 本体でも修正済み）

### Changed

- refactor: CLI 用 MCP サーバー（`mcp_server.py`）を拡張し、言語パーサーを
  5→24 言語へ、comP ブリッジツール（`read_external_graph` /
  `get_external_graph_info`）を FastMCP サーバーと同等に追加
- change: `generate_handoff` の履歴記録を「要約1行 + 全文は
  `.magatama/handoffs/handoff-*.md`」に変更。従来は Markdown 全文を outcome に
  書いていたため、以後の全 `session_recall` が引継ぎ全文を再生し続けていた

### Fixed

- fix: セッション記録の files が `//?/E:/...`（拡張パス）や絶対パスのとき
  DISCUSSED リンクが1本も張られなかった問題を修正（サフィックス一致の双方向化と
  `//?/` プレフィックス除去）。comP デーモンの auto-record は実際にこの形式で書く
- fix: impact 分析（`analyze_impact` 系）が DISCUSSED リレーションを依存として
  数え、セッション読込後にスコアが水増しされる問題を修正
- fix: 履歴 JSONL の timestamp が文字列だと reader 全体が TypeError で失敗する
  潜在バグを修正（1行スキップに降格）。handoff の outcome 抽出も docstring の
  `"] "` 分割をやめ SessionRecord.outcome を直接使う方式に変更
- fix: patrol が `.comp/` 内のファイル（履歴 JSONL 等）を差分対象から除外する
  ガードを追加。comP が将来 history を index.db に登録した場合の自己ループ
  （patrol が自分のログ書込を毎回検知）を予防

## [0.5.3] - 2026-06-16

### Fixed

- fix: tree-sitter ベースの全言語パーサーで、エンティティ名の抽出時に
  tree-sitter のバイトオフセット（`start_byte`/`end_byte`）を文字列（str）へ
  直接適用していたため、マルチバイト文字（日本語など）を含むファイルで
  関数名・クラス名がコード本文の別位置の断片にずれて返っていた問題を修正

## [0.5.2] - 2026-06-15

### Changed

- docs: README（英・日）に「Support This Project」セクションを追加
  （GitHub Sponsors / リポジトリスター）
- chore: GitHub Sponsors の `FUNDING.yml` を追加、ドラフト `qiita.md` を gitignore

### Fixed

- ci: ruff の lint / format 失敗を修正
  （`scripts/measure_overview_tokens.py` を pathlib 化、`cli/main.py` を整形）

## [0.5.1] - 2026-06-15

### Added

#### 外部インデックス連携 (comP Bridge) — 新規MCPツール（34 → 36 Tools）

- **`read_external_graph`** — comP (`e:/dev/comP`) の `.comp/index.db` を MAGATAMA 知識グラフに取り込む
  - `mode="replace"`（デフォルト）: 同一ワークスペースの旧エンティティを削除してから投入
  - `mode="merge"`: 既存グラフに追加投入（同一 ID は上書き）
  - 戻り値: `entities_loaded`, `relationships_loaded`, `entities_removed`, `skipped_edges`, `comp_metadata`

- **`get_external_graph_info`** — comP インデックスの統計情報を確認（ロードなし）
  - ファイル数・ノード数・エッジ数・`last_indexed`・メタデータを返す
  - インデックスの鮮度確認に使用

#### 新規モジュール

- `packages/magatama-core/src/magatama_core/infrastructure/storage/comp_index_reader.py`
  - `CompIndexReader` — SQLite 読み取り専用接続 (WAL + `busy_timeout=5000`)
  - `CompIndexData` — 読み取り結果の集約データクラス
  - `CompIndexNotFoundError`, `resolve_db_path`, `derive_alias`
  - comP `nodes.kind` → `EntityType` / `edges.kind` → `RelationshipType` マッピング
  - 未知の kind はフォールバック（エラーなし）

- `packages/magatama-core/src/magatama_core/application/usecases/comp_usecase.py`
  - `LoadCompIndexUseCase` — グラフへの投入・replace/merge モード制御
  - `LoadCompIndexResult` — 結果サマリー

#### テスト追加

- `packages/magatama-core/tests/infrastructure/test_comp_index_reader.py` — 18 テストケース
- `packages/magatama-core/tests/application/test_comp_usecase.py` — 8 テストケース
- `packages/magatama-mcp/tests/test_protocol.py` — comP Bridge ツールのテストクラス追加

#### CLI / ドキュメント

- **`magatama parse --output/-o`** — 解析した知識グラフをそのまま JSON 保存できるように
  （`stats` / `query` の `--graph` で再利用可能。これまで README に記載済みだが未実装だった）
- **`OVERVIEW_jp.md` / `OVERVIEW.md`** — comP 連携によるプロジェクト概観と、
  「地図あり／なし」のトークン消費実測（再現スクリプト `scripts/measure_overview_tokens.py`）
- README を全面改稿 — comP（兄弟 VSCode 拡張）との連携手順、地図アナロジー、
  プロンプト→出力サンプルを追加

### Fixed

- `magatama info` が Windows のレガシーコンソール（cp932）で `•`／「勾玉」を出力できず
  `UnicodeEncodeError` でクラッシュする問題を修正（CLI 出力を UTF-8 に固定）
- `__version__` をハードコード（`0.1.0`）からインストール済みパッケージのメタデータ参照へ
  変更し、`pyproject.toml`（`0.5.0`）と一致させた。`MCPConfig.version` も同様に追従

### Changed

- ドキュメント構成を変更: `README.en.md` → `README.md`（英語をメインに）、
  旧 `README.md` → `README_jp.md`（日本語）

---

## [0.5.0] - 2026-01-01

### 🚀 Full Language Integration Release

24言語パーサーのMCPサーバー完全統合、言語情報ツール追加、ドキュメント整備。

### Added

#### 新規MCPツール（32 → 34 Tools）

- **`list_supported_languages`** - サポートする24言語の一覧を取得
  - 言語ID、名前、対応拡張子、パーサー名を返却
  - 合計言語数・拡張子数のサマリー付き

- **`get_language_for_file`** - ファイル拡張子から言語を判定
  - ファイルパスから対応言語を自動検出
  - 未対応拡張子の場合はサポート拡張子一覧を返却

#### 24言語パーサーMCP統合

すべてのパーサーをMCPサーバーに登録:
- Python, TypeScript, JavaScript, Rust, Go
- Ruby, Java, C#, C++, C
- Objective-C, PHP, Swift, Kotlin, Scala
- Lua, Haskell, Elixir, Julia, SQL
- Groovy, Dart, Zig, YAML

### Changed

- **`magatama info` コマンド修正**
  - `MagatamaMcpServer` から `create_mcp_server()` に変更
  - 実際のMCPツール数を正確に表示（34 Tools）

### Updated

- **README.md / README.en.md**
  - MCP Tools: 32 → 34
  - フレームワーク数: 47 → 26（実際の知識グラフ数）
  - テスト数: 683 (592 magatama-core + 91 magatama-mcp)
  - E2Eテスト: 42 (18 統合 + 24 セキュリティ)
  - カバレッジ: 75.65%

- **AGENTS.md** - Review Gate Prompts (v6.2.0) 追加

- **steering/project.yml** - Review Gate / Traceability 設定追加

### Test Results

- **Total Tests**: 683 passed
- **E2E Tests**: 42 passed (integration: 18, security: 24)
- **Coverage**: 75.65%

---

## [0.4.0] - 2026-01-01

### 🎯 Language & Framework Expansion Release

言語パーサー3種追加、フレームワーク22種追加、知識データベース一括更新スクリプト実装。

### Added

#### 新規言語パーサー（21 → 24言語）

- **C Parser** (`c_parser.py`)
  - tree-sitter-c による C 言語解析
  - struct, enum, function, typedef, include の抽出
  - パラメータ型情報の抽出

- **Zig Parser** (`zig_parser.py`)
  - tree-sitter-zig による Zig 言語解析
  - function, struct, test, import の抽出

- **YAML Parser** (`yaml_parser.py`)
  - tree-sitter-yaml による YAML ファイル解析
  - 階層的 key/value 構造の抽出

#### 新規フレームワーク知識グラフ（27 → 47フレームワーク）

**Phase 1: モダン Web フレームワーク**
- Astro - Meta Framework (Component, Island, Integration)
- Hono - Edge Runtime (Router, Middleware, Context)
- Prisma - TypeScript ORM (Schema, Client, Query)
- tRPC - Type-safe API (Router, Procedure, Query)
- htmx - Hypermedia (Attribute, Swap, Trigger)

**Phase 2: フルスタックフレームワーク**
- SolidJS - UI Framework (Signal, Effect, Component)
- Remix - Full-stack (Loader, Action, Route)
- Drizzle - TypeScript ORM (Schema, Query, Migration)
- Tauri - Desktop App (Command, Window, Plugin)

**Phase 3: 高性能フレームワーク**
- Phoenix - Elixir Web (Controller, LiveView, Channel)
- Fiber - Go Web (App, Route, Handler)
- Axum - Rust Web (Router, Handler, Extension)
- Qwik - Resumable (Component, Signal, QRL)
- Bun - JS Runtime (Server, File, Plugin)

**Phase 4: AI/ML フレームワーク**
- LangChain - AI/LLM (Chain, Agent, Memory, Tool)
- Haystack - AI/NLP (Pipeline, Document Store, Retriever)
- Streamlit - Dashboard (App, Widget, Cache)
- LangGraph - AI/Agent (Graph, Node, Edge, State)

**Phase 5: モバイルフレームワーク**
- SwiftUI - iOS (View, State, Binding, Environment)
- Jetpack Compose - Android (Composable, State, Modifier)
- Expo - React Native (App, Navigation, Component)

**Phase 6: Web フレームワーク追加**
- Actix-web - Rust (既存だが知識グラフ更新)

#### 知識データベース管理スクリプト

- **`scripts/update_knowledge_db.py`** - 一括更新スクリプト
  - 47フレームワークの git pull 一括実行
  - 知識グラフの自動再構築
  - 並列処理対応（`--parallel`オプション）
  - ドライラン対応（`--dry-run`）
  - 選択的更新（`--frameworks`）
  - 欠落リポジトリのクローン（`--clone-missing`）

### Changed

- **プロジェクトバージョン**: 0.3.0 → 0.4.0
- **言語パーサー**: 21 → 24（+3）
- **フレームワーク知識グラフ**: 27 → 47（+20）
- **テスト数**: 658 → 592（一部テスト整理）

### Documentation

- [README.md](README.md) - 言語24、フレームワーク47に更新
- [YATA_vs_Context7.md](docs/YATA_vs_Context7.md) - 最新メトリクスに更新
- [KNOWLEDGE_UPDATE_GUIDE.md](docs/KNOWLEDGE_UPDATE_GUIDE.md) - クイックスタートセクション追加
- [TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) - プロジェクト背景（MUSUBI, CodeGraph）追加
- [steering/project.yml](steering/project.yml) - メトリクス更新
- [steering/tech.ja.md](steering/tech.ja.md) - 言語リスト更新

### Fixed

- GitHub リポジトリ URL を `https://github.com/nahisaho/YATA` に統一

### Dependencies

- **tree-sitter-c** >= 0.24.0: C 言語パーサー
- **tree-sitter-zig** >= 1.0.0: Zig 言語パーサー
- **tree-sitter-yaml** >= 0.7.0: YAML パーサー

---

## [0.3.0] - 2025-12-31

### 🚀 Context7 Superior Feature Release

Context7を超える高度なAIコーディング支援機能を実装。3フェーズで10の新機能を追加。

### Added

#### Phase 1: ドキュメント生成・コード推奨（Sprint 13）

- **REQ-001: DocumentationGenerationUseCase**
  - JSDoc/docstring形式のドキュメント自動生成
  - パラメータ、戻り値、例外の自動抽出
  - 使用例の自動生成
  - MCP Tool: `generate_documentation`

- **REQ-002: CodeRecommendationUseCase**
  - 知識グラフベースのコード推奨
  - 類似コードパターン検索
  - フレームワークベストプラクティス提案
  - MCP Tool: `recommend_code`

- **REQ-003: DependencyImpactUseCase**
  - 変更影響分析
  - 依存関係グラフの可視化
  - 影響範囲の自動特定
  - MCP Tool: `analyze_impact`

#### Phase 2: ハイブリッド検索・品質分析（Sprint 14）

- **REQ-004: HybridSearchUseCase**
  - キーワード検索＋セマンティック検索の統合
  - TF-IDFベクトル検索
  - 重み付けハイブリッドスコアリング
  - MCP Tool: `hybrid_search`

- **REQ-005: CodeQualityUseCase**
  - 循環的複雑度分析
  - 結合度・凝集度メトリクス
  - コード品質スコアリング
  - 改善提案の自動生成
  - MCP Tool: `analyze_quality`

- **REQ-006: CodeEvolutionUseCase**
  - Git履歴からの変更頻度分析
  - コードホットスポット検出
  - 著者別貢献度分析
  - 変更トレンド可視化
  - MCP Tools: `track_evolution`, `find_hotspots`

#### Phase 3: AIガイダンス・パターン検出（Sprint 15）

- **REQ-007: CodingGuidanceUseCase**
  - AIコーディングガイダンス生成
  - フレームワーク推奨コードスニペット
  - ベストプラクティス提案
  - MCP Tool: `get_coding_guidance`

- **REQ-008: PatternDetectionUseCase**
  - 10種類のデザインパターン自動検出
    - Singleton, Factory Method, Builder
    - Adapter, Decorator, Facade
    - Observer, Strategy, Command, Template Method
  - パターン品質スコアリング
  - MCP Tool: `detect_patterns`

- **REQ-009: APICompatibilityUseCase**
  - APIバージョン互換性チェック
  - 非推奨API検出
  - マイグレーションガイド提供
  - 対応フレームワーク: Django (4.0, 4.2), FastAPI (0.100), React (18.0), Flask (2.0)
  - MCP Tool: `check_api_compatibility`

- **REQ-010: CodeNavigationUseCase**
  - インタラクティブコードナビゲーション
  - 関係性グラフ探索
  - 呼び出しグラフ生成
  - MCP Tools: `navigate_code`, `get_call_graph`

### Changed

- MCP Tools: 19 → 32（13ツール追加）
- テスト数: 568 → 658（90テスト追加）
- フレームワーク知識グラフ: 27種類
- 言語パーサー: 21種類

### Technical Details

- `framework_usecase.py`: 約3500行の新コード追加
- `protocol.py`: Phase 1-3のMCPツール統合
- 新規テストファイル:
  - `test_phase1_usecases.py` (27 tests)
  - `test_phase2_usecases.py` (26 tests)
  - `test_phase3_usecases.py` (37 tests)

### Dependencies

- **GitPython** (optional): REQ-006 CodeEvolutionUseCase用

---

## [0.2.0] - 2025-12-30

### Added

- フレームワーク知識グラフ機能
- 27フレームワークの組み込み知識
- 7つのMCPツール追加

### Frameworks

Python: Django, Flask, FastAPI, Pytest, NumPy, Pandas, SQLAlchemy
JavaScript/TypeScript: React, Vue.js, Angular, Next.js, Express, NestJS, Jest
Rust: Actix-web, Tokio, Serde, Rocket
Go: Gin, Echo, Fiber, GORM
その他: Spring Boot, .NET Core, Rails, Laravel

---

## [0.1.0] - 2025-12-20

### Added

- 初期リリース
- 21言語対応パーサー
- 基本MCPツール（8ツール）
- 知識グラフエンジン
- CLI インターフェース

---

**MAGATAMA** (勾玉) - AI Coding Support MCP Server（[YATA (八咫)](https://github.com/nahisaho/YATA) のフォーク）
