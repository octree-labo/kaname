# kaname — 基幹業務システム

全業務をカバーする統合基幹業務システム（ERP）。第1フェーズとして、共通マスタ／顧客管理／販売管理チェーン（見積〜支払）／在庫引当を実装している。

## サービスURL

本サービスは **https://kaname.ajesta.work/** で提供されている（Google OAuth認証、許可アカウントのみ利用可）。

紹介用 LP は **https://kaname.ajesta.work/lp** （ログインなしで誰でも見られる）。元は `frontend/public/lp/index.html` の静的 HTML で、`next.config.ts` の rewrites で `/lp` に割り当て、`proxy.ts` の matcher で認証・ゲストセッションの対象から外している。

機能一覧の全体像は [`基幹業務システム機能一覧.md`](./基幹業務システム機能一覧.md) を参照。

## 技術スタック

| レイヤー | 技術 |
|---|---|
| フロントエンド | Next.js（App Router, TypeScript） |
| バックエンド | Python（FastAPI + SQLAlchemy） |
| データベース | PostgreSQL |
| API | REST / OpenAPI |
| 認証 | Google OAuth（許可メールアドレスのみ） |

## ディレクトリ構成

```
db/       DB設計（schema.sql, ER図・設計方針）
api/      OpenAPI仕様の骨子
backend/  FastAPI アプリケーション
frontend/ Next.js アプリケーション
```

各ディレクトリの詳細:

- **`db/schema.sql`** — PostgreSQL DDL（テーブル・ビュー・ENUM一式）。テーブル定義の正本。
- **`db/db_design.md`** — ER図と設計方針（取引先マスタの時系列管理、伝票チェーンの残数管理ロジック等）
- **`api/openapi.yaml`** — 設計時点のAPI骨子（実際のAPIは起動中のバックエンドが `/openapi.json` として自動生成する方が最新）
- **`backend/app/`** — `models.py`（ORM）, `schemas.py`（Pydantic）, `routers/`（エンドポイント）, `security.py`（Google OAuth・セッション認証）
- **`frontend/app/`** — 画面（App Router）。`(app)/` 配下が認証必須のダッシュボード、`login/` がログイン画面

## 業務フローの要点

見積 → 受注 → 発注 → 仕入 → 売上 → 入金 / 支払 の各伝票は、上位明細への任意リンクと残数管理で連携している（例: 見積10個のうち7個を受注確定すると見積残3を自動算出）。詳細は `db/db_design.md` を参照。

## 注文文からの受注取り込み（AI / PLaMo）

受注の新規作成画面の「注文文から取り込む（AI）」に、取引先からのメール・FAXの文字起こし・電話メモを貼り付けると、Preferred Networks の国産LLM **PLaMo** が得意先・商品・数量・希望納期を読み取り、入力欄に下書きを流し込む。

- API: `POST /api/orders/import-text`（`backend/app/routers/ai.py`、処理本体は `backend/app/order_import.py`）。DB には書き込まない。
- PLaMo には注文文だけを渡し、会社名・品名（型番を含む）・数量・単位・納期・連絡事項を JSON Schema（Structured Outputs）で決まった形の JSON で抜き出させる。得意先・商品マスタは渡さない（コードを選ばせると、実在する別のコードを返すことがあったため）。
- 抜き出した会社名・品名は kaname 側でマスタと照らしてコードを決める。名前がはっきり一致し、紛らわしい候補が無ければそのまま入れ、そうでなければ「要確認」を付ける。AI が型番を落としたときは注文文の全体から補う。
- 希望納期を AI が読み落としたら、注文文の「12/15」「来週の火曜」などから求める。
- 単価は販売単価マスタ（得意先別 → 共通の順）から引く。無ければ注文文に書かれた単価。
- 単位の違い（注文は「箱」、商品は「個」など）、特定できない商品（「いつもの」など）、読めない数量は「要確認」として画面に黄色で出す。**登録は人が確認して「作成」を押したときだけ**。
- 希望納期と連絡事項は、受注伝票に欄がないため画面に表示するだけ。
- ログインした利用者だけが使える（ゲストは不可。画面のボタンも押せない）。外部APIの費用と乱用を抑えるため、利用者ごとに10分あたり10回、全体で1日300回まで（`.env` で変更可）。
- `.env` の `PLAMO_API_KEY` が空なら使えない（画面に「AI機能は設定されていません」と出る）。キーは https://plamo.preferredai.jp/api で発行する。
- **Free プランは入出力がモデルの学習に使われる。** デモは架空のデータで行い、実際のお客さまのデータを扱うときは Standard 以上のプランにすること。
- テスト: `cd backend && pip install -r requirements-dev.txt && pytest`（PLaMo と DB を使わずに動く）

## MCP サーバー（AI エージェント向け）

Claude などの AI エージェントから kaname を使えるようにする MCP（Model Context Protocol）サーバー。バックエンドの中に組み込んでいる（`backend/app/mcp_server.py`）。

- 入口: `https://kaname.ajesta.work/api/mcp/`（Streamable HTTP、stateless）。nginx は `/api/` をバックエンドへ通しているので、設定の追加は不要。
- 認証: `Authorization: Bearer <MCP_API_TOKEN>`。`.env` の `MCP_API_TOKEN` が空なら MCP は使えない（503）。セッションCookie・Google ログインは使わない。
- **DB には書き込まない。** 読み取りと下書きだけ。受注の登録は人が画面で確認して行う。

| ツール | 内容 |
|---|---|
| `search_partners` | 取引先をコード・名前で探す（連絡先は返さない） |
| `search_products` | 商品をコード・品名で探す |
| `search_orders` | 受注を受注番号・得意先・受注日・状態で探す |
| `get_order` | 受注1件の明細と、発注・売上への引き継ぎ残 |
| `check_inventory` | 商品ごとの在庫・引当・入荷予定・使える見込み |
| `draft_order_from_text` | 注文文から受注伝票の下書きを作る（PLaMo。画面の取り込みと同じ回数の上限） |

Claude Code からつなぐ例:

```bash
claude mcp add --transport http kaname https://kaname.ajesta.work/api/mcp/ \
  --header "Authorization: Bearer <MCP_API_TOKEN>"
```

テスト: `cd backend && pytest tests/test_mcp_server.py`（DB と PLaMo を使わずに動く）

## セットアップ（ローカル開発）

前提: PostgreSQL 15+, Python 3.12+, Node.js 22+

### 1. データベース

```bash
sudo -u postgres psql -c "CREATE USER kaname WITH PASSWORD 'kaname';"
sudo -u postgres psql -c "CREATE DATABASE kaname OWNER kaname;"
```

### 2. バックエンド

```bash
cd backend
python3 -m venv venv
./venv/bin/pip install -r requirements.txt

cp .env.example .env
# .env を編集: GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET 等を設定

./venv/bin/python scripts/init_db.py   # schema.sql を適用
./venv/bin/uvicorn app.main:app --reload --port 8000
```

### 3. フロントエンド

```bash
cd frontend
npm install

cp .env.local.example .env.local
# NEXT_PUBLIC_API_BASE_URL をバックエンドのURLに合わせて編集

npm run dev
```

### DB の変更（マイグレーション）

テーブルやビューの定義を変えたときは、`db/schema.sql` を直したうえで、既存の DB に流す SQL を `db/migrations/` に置く（日付から始まるファイル名、何度流しても同じ結果になる書き方にする）。

```bash
psql "$DATABASE_URL_WITHOUT_DRIVER" -f db/migrations/20261128_remaining_exclude_cancelled.sql
psql "$DATABASE_URL_WITHOUT_DRIVER" -f db/migrations/20261128b_inventory_movements.sql
```

### 動作確認スクリプト

伝票チェーン・残数・引当の動きを確かめるスクリプト。**名前が `_test` で終わる空の DB でだけ動く**（データを作るため）。

```bash
createdb kaname_test
DATABASE_URL=postgresql+psycopg://kaname:...@localhost:5432/kaname_test ./venv/bin/python scripts/init_db.py
DATABASE_URL=postgresql+psycopg://kaname:...@localhost:5432/kaname_test ./venv/bin/python tests/check_document_chain.py
```

### サンプルデータ

各テーブル100件規模のデモデータを投入する場合:

```bash
cd backend
./venv/bin/pip install -r requirements-dev.txt
source .env && ./venv/bin/python scripts/seed_demo_data.py
```

見積残・受注残などの消込ロジックを踏まえた、リンク付き/直接入力混在のデータが生成される。

## 認証・権限

Google OAuthでログインする。ユーザーは「オーナー」「利用者」の2権限を持つ。

- **オーナー**: `OWNER_EMAILS`（`.env`、カンマ区切り）に列挙されたメールアドレスで、初回ログイン時に自動登録される。オーナーメニュー（`/owner`）でアカウント申請の承認・却下ができる。
- **利用者**: ログイン画面の「🆕 アカウント申請」から申請し、オーナーが承認するまではログインできない（`users.status = pending`）。承認されると `member` としてログイン可能になる。

認証の実体はバックエンドのセッションCookieが担い、フロントエンドの `proxy.ts` はUX目的の簡易リダイレクトのみ行う（実際の認可判定は常にバックエンドAPIが行う）。

## 本番構成

`kaname.ajesta.work` は nginx リバースプロキシ配下で以下の2つの systemd サービスとして稼働している（フロント/バックエンドを同一オリジンにまとめ、`/api/` `/auth/` のみバックエンドへプロキシ）。

- `kaname-backend.service` — gunicorn + uvicorn worker（`127.0.0.1:8010`）
- `kaname-frontend.service` — Next.js本番サーバー（`127.0.0.1:3001`）

SSL証明書はCertbotで発行・自動更新。
