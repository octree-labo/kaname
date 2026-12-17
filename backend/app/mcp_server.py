"""MCP（Model Context Protocol）サーバー。

Claude などの AI エージェントから kaname の受注・マスタ・在庫を調べ、
注文文から受注伝票の下書きを作れるようにする。

- 入口は Streamable HTTP の `/api/mcp/`（本番の nginx は /api/ をバックエンドへ通すため、設定の追加は不要）。
- 認証は `Authorization: Bearer <MCP_API_TOKEN>`。`.env` の MCP_API_TOKEN が空なら MCP は使えない（503）。
- ツールは読み取りと下書きだけ。**DB には書き込まない**（受注の登録は人が画面で確認して行う）。
- 取引先は住所・電話・メールなどの連絡先を返さない（コード・名前・区分だけ）。
- 注文文の取り込みは PLaMo を呼ぶため、画面からの取り込みと同じ回数の上限を受ける。
"""
from __future__ import annotations

import hmac
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import date
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from sqlalchemy.orm import Session
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from . import crud, schemas
from .config import settings
from .database import SessionLocal
from .order_import import MAX_TEXT_LENGTH, import_order_text
from .plamo import JsonChatClient, PlamoClient, PlamoError, PlamoNotConfigured
from .routers.ai import limiter

MAX_LIMIT = 100
READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


# テストで差し替えられるようにしておく
def _open_session() -> Session:
    return SessionLocal()


def _plamo_client() -> JsonChatClient:
    return PlamoClient()


@contextmanager
def _db() -> Iterator[Session]:
    db = _open_session()
    try:
        yield db
    finally:
        db.close()


def _limit(value: int) -> int:
    return max(1, min(int(value), MAX_LIMIT))


def _dump(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json", by_alias=True)


def _parse_date(value: str | None, field: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError(f"{field} は YYYY-MM-DD の形で指定してください（例: 2026-12-17）")


mcp = MCPServer(
    name="kaname",
    title="kaname 販売管理",
    instructions=(
        "kaname は見積〜支払の伝票がつながる販売管理システムです。"
        "このサーバーでは受注・取引先・商品・在庫を調べ、注文文から受注伝票の下書きを作れます。"
        "データの登録・変更はできません。下書きは利用者に見せ、登録は kaname の画面で人が行うよう案内してください。"
        "金額・数量は文字列の10進数で返ります。"
    ),
    version="0.1.0",
)


@mcp.tool(title="取引先を探す", annotations=READ_ONLY)
def search_partners(keyword: str = "", partner_type: str = "", limit: int = 20) -> dict[str, Any]:
    """取引先（得意先・仕入先）をコードや名前の一部で探す。

    partner_type は customer（得意先）/ supplier（仕入先）/ both（両方）のどれか。空なら全部。
    連絡先（住所・電話・メール）は返さない。
    """
    if partner_type and partner_type not in ("customer", "supplier", "both"):
        raise ToolError("partner_type は customer / supplier / both のどれかを指定してください")
    with _db() as db:
        partners = crud.list_partners(
            db, partner_type=partner_type or None, keyword=keyword or None, limit=_limit(limit), offset=0
        )
        items = []
        for p in partners:
            detail = p.current_detail
            items.append(
                {
                    "id": p.id,
                    "partnerCode": p.partner_code,
                    "name": detail.name if detail else None,
                    "nameKana": detail.name_kana if detail else None,
                    "partnerType": p.partner_type.value,
                    "isActive": p.is_active,
                }
            )
    return {"count": len(items), "partners": items}


@mcp.tool(title="商品を探す", annotations=READ_ONLY)
def search_products(keyword: str = "", limit: int = 20) -> dict[str, Any]:
    """商品を商品コードや品名の一部で探す。単位（個・箱など）も返す。"""
    with _db() as db:
        rows = crud.list_products(db, keyword=keyword or None, limit=_limit(limit), offset=0)
        items = [_dump(schemas.ProductOut.model_validate(r)) for r in rows]
    return {"count": len(items), "products": items}


@mcp.tool(title="受注を探す", annotations=READ_ONLY)
def search_orders(
    keyword: str = "",
    partner_id: int | None = None,
    date_from: str = "",
    date_to: str = "",
    status: str = "",
    limit: int = 20,
) -> dict[str, Any]:
    """受注伝票を探す。新しい順。

    keyword は受注番号・得意先名など。date_from / date_to は受注日（YYYY-MM-DD）。
    status は draft（下書き）/ confirmed（確定）/ cancelled（取消）のどれか。空なら全部。
    明細まで見るときは get_order を使う。
    """
    if status and status not in ("draft", "confirmed", "cancelled"):
        raise ToolError("status は draft / confirmed / cancelled のどれかを指定してください")
    d_from = _parse_date(date_from, "date_from")
    d_to = _parse_date(date_to, "date_to")
    with _db() as db:
        rows = crud.order_crud.list(
            db, partner_id=partner_id, keyword=keyword or None, date_from=d_from, date_to=d_to,
            status=status or None, limit=_limit(limit), offset=0,
        )
        items = [_dump(schemas.OrderOut.model_validate(r)) for r in rows]
    return {"count": len(items), "orders": items}


@mcp.tool(title="受注の明細を見る", annotations=READ_ONLY)
def get_order(order_id: int) -> dict[str, Any]:
    """受注伝票1件の明細を、発注・売上への引き継ぎ残（まだ発注・出荷していない数量）とあわせて返す。"""
    with _db() as db:
        order = crud.order_crud.get(db, order_id)
        if order is None:
            raise ToolError(f"受注（id={order_id}）が見つかりません")
        header = _dump(schemas.OrderOut.model_validate(order))
        lines = [
            _dump(schemas.OrderLineWithRemainingOut.model_validate(line))
            for line in crud.order_lines_with_remaining(db, order_id)
        ]
    return {**header, "lines": lines}


@mcp.tool(title="在庫の見込みを見る", annotations=READ_ONLY)
def check_inventory(keyword: str = "", limit: int = 20) -> dict[str, Any]:
    """商品ごとの在庫の見込みを返す。

    available（使える見込み）= onHand（在庫）− allocated（引当済み）+ incoming（入荷予定）。
    keyword は商品コードや品名の一部。
    """
    with _db() as db:
        rows = crud.inventory_availability(db, keyword=keyword or None)
        items = [_dump(schemas.InventoryAvailabilityOut.model_validate(r)) for r in rows[: _limit(limit)]]
    return {"count": len(items), "items": items}


@mcp.tool(
    title="注文文から受注の下書きを作る（PLaMo）",
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=True),
)
def draft_order_from_text(text: str, order_date: str = "") -> dict[str, Any]:
    """取引先からのメール・FAXの文字起こし・電話メモなどの注文文から、受注伝票の下書きを作る。

    国産LLM の PLaMo が得意先・品名・数量・希望納期を読み取り、kaname がマスタと照らしてコードと単価を決める。
    **登録はしない**。needsReview が true の明細や warnings は、人に確認してもらうこと。
    order_date は「来週の火曜」などを日付に直すときの基準日（YYYY-MM-DD）。空なら今日。
    デモ環境の PLaMo は Free プランで入力が学習に使われるため、実在のお客さまの情報は入れないこと。
    """
    body = (text or "").strip()
    if not body:
        raise ToolError("注文文を入れてください")
    if len(body) > MAX_TEXT_LENGTH:
        raise ToolError(f"注文文は{MAX_TEXT_LENGTH}文字以内にしてください")
    base = _parse_date(order_date, "order_date") or date.today()

    client = _plamo_client()
    if isinstance(client, PlamoClient) and not settings.plamo_api_key:
        raise ToolError("AI機能は設定されていません")
    reason = limiter.check("mcp")
    if reason:
        raise ToolError(reason)
    try:
        with _db() as db:
            draft = import_order_text(db, client, body, base)
    except PlamoNotConfigured:
        raise ToolError("AI機能は設定されていません")
    except PlamoError as e:
        raise ToolError(f"PLaMo の呼び出しに失敗しました: {e}")
    return _dump(draft)


# ------------------------------------------------------------
# HTTP（Streamable HTTP）と認証
# ------------------------------------------------------------
class BearerTokenMiddleware:
    """`Authorization: Bearer <MCP_API_TOKEN>` を確かめる。トークンが未設定なら MCP を止める。"""

    def __init__(self, app: ASGIApp, token_getter=lambda: settings.mcp_api_token) -> None:
        self.app = app
        self.token_getter = token_getter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        expected = self.token_getter() or ""
        if not expected:
            await JSONResponse({"detail": "MCP は設定されていません"}, status_code=503)(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        auth = headers.get("authorization", "")
        scheme, _, given = auth.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), expected.encode()):
            await JSONResponse(
                {"detail": "authentication required"},
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="kaname-mcp"'},
            )(scope, receive, send)
            return
        await self.app(scope, receive, send)


def build_http_app() -> ASGIApp:
    """MCP の Streamable HTTP アプリ。stateless なので gunicorn の複数ワーカーでも動く。"""
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=settings.mcp_allowed_hosts,
        allowed_origins=settings.mcp_allowed_origins,
    )
    starlette_app = mcp.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
    return BearerTokenMiddleware(starlette_app)


class McpEndpoint:
    """FastAPI に mount する入口。中身のアプリはアプリの起動（lifespan）ごとに作り直す。

    MCP の session manager は一度しか run() できないため、起動のたびに新しく作る
    （テストで TestClient を何度も立ち上げても動くように）。
    """

    def __init__(self) -> None:
        self._app: ASGIApp | None = None

    @asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        self._app = build_http_app()
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            self._app = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._app is None:
            await JSONResponse({"detail": "MCP は起動していません"}, status_code=503)(scope, receive, send)
            return
        await self._app(scope, receive, send)


endpoint = McpEndpoint()
