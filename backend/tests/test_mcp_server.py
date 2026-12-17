"""MCP サーバー（app/mcp_server.py）のテスト。

DB と PLaMo は使わない。crud の関数と取り込み処理を差し替えて、ツールの入出力と認証を確かめる。
実行: cd backend && pytest
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client

from app import mcp_server, schemas
from app.config import settings
from app.models import DocumentStatus, PartnerType

TOKEN = "test-token-123"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class FakeSession:
    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def no_db(monkeypatch):
    monkeypatch.setattr(mcp_server, "_open_session", lambda: FakeSession())


def call(name: str, args: dict | None = None):
    async def run():
        async with Client(mcp_server.mcp) as client:
            return await client.call_tool(name, args or {})

    return anyio.run(run)


def list_tool_names() -> list[str]:
    async def run():
        async with Client(mcp_server.mcp) as client:
            return [t.name for t in (await client.list_tools()).tools]

    return anyio.run(run)


def error_text(result) -> str:
    assert result.is_error
    return " ".join(getattr(c, "text", "") for c in result.content)


# ------------------------------------------------------------
# ツール
# ------------------------------------------------------------
def test_tools_are_listed():
    assert set(list_tool_names()) == {
        "search_partners",
        "search_products",
        "search_orders",
        "get_order",
        "check_inventory",
        "draft_order_from_text",
    }


def test_search_partners_hides_contact_details(monkeypatch):
    detail = SimpleNamespace(name="株式会社松山商事", name_kana="マツヤマショウジ", phone="089-000-0000", email="a@example.com")
    partner = SimpleNamespace(
        id=1, partner_code="C001", partner_type=PartnerType.customer, is_active=True, current_detail=detail
    )
    seen = {}

    def fake_list_partners(db, *, partner_type, keyword, limit, offset):
        seen.update(partner_type=partner_type, keyword=keyword, limit=limit)
        return [partner]

    monkeypatch.setattr(mcp_server.crud, "list_partners", fake_list_partners)
    result = call("search_partners", {"keyword": "松山", "limit": 1000})

    assert not result.is_error
    data = result.structured_content
    assert data["partners"] == [
        {
            "id": 1,
            "partnerCode": "C001",
            "name": "株式会社松山商事",
            "nameKana": "マツヤマショウジ",
            "partnerType": "customer",
            "isActive": True,
        }
    ]
    assert seen == {"partner_type": None, "keyword": "松山", "limit": mcp_server.MAX_LIMIT}
    assert "089-000-0000" not in str(data) and "a@example.com" not in str(data)


def test_search_partners_rejects_unknown_type():
    assert "partner_type" in error_text(call("search_partners", {"partner_type": "vip"}))


def test_search_orders_passes_filters(monkeypatch):
    order = SimpleNamespace(
        id=5, order_no="SO-0005", partner_id=1, partner_code="C001", partner_name="株式会社松山商事",
        order_date=date(2026, 12, 10), status=DocumentStatus.confirmed,
    )
    seen = {}

    def fake_list(db, **kwargs):
        seen.update(kwargs)
        return [order]

    monkeypatch.setattr(mcp_server.crud.order_crud, "list", fake_list)
    result = call("search_orders", {"date_from": "2026-12-01", "status": "confirmed"})

    assert result.structured_content["orders"][0]["orderNo"] == "SO-0005"
    assert result.structured_content["orders"][0]["orderDate"] == "2026-12-10"
    assert seen["date_from"] == date(2026, 12, 1)
    assert seen["date_to"] is None
    assert seen["status"] == "confirmed"
    assert seen["keyword"] is None


def test_search_orders_rejects_bad_date():
    assert "YYYY-MM-DD" in error_text(call("search_orders", {"date_from": "12/1"}))


def test_get_order_returns_lines_with_remaining(monkeypatch):
    order = SimpleNamespace(
        id=5, order_no="SO-0005", partner_id=1, partner_code="C001", partner_name="株式会社松山商事",
        order_date=date(2026, 12, 10), status=DocumentStatus.confirmed,
    )
    line = {
        "id": 51, "order_id": 5, "line_no": 1, "product_id": 10, "product_code": "P100",
        "product_name": "みかんジュース 1L", "quantity": Decimal("12"), "unit_price": Decimal("300"),
        "amount": Decimal("3600"), "rounding_type": "round", "quotation_line_id": None,
        "purchase_ordered_qty": Decimal("0"), "remaining_qty_for_purchase": Decimal("12"),
        "sold_qty": Decimal("4"), "remaining_qty_for_sales": Decimal("8"),
    }
    monkeypatch.setattr(mcp_server.crud.order_crud, "get", lambda db, order_id: order if order_id == 5 else None)
    monkeypatch.setattr(mcp_server.crud, "order_lines_with_remaining", lambda db, order_id: [line])

    data = call("get_order", {"order_id": 5}).structured_content
    assert data["orderNo"] == "SO-0005"
    assert data["lines"][0]["remainingQtyForSales"] == "8"

    assert "見つかりません" in error_text(call("get_order", {"order_id": 999}))


def test_check_inventory_limits_rows(monkeypatch):
    rows = [
        {"product_id": i, "product_code": f"P{i}", "product_name": f"商品{i}", "unit": "個",
         "on_hand": Decimal("10"), "allocated": Decimal("3"), "incoming": Decimal("5"), "available": Decimal("12")}
        for i in range(5)
    ]
    monkeypatch.setattr(mcp_server.crud, "inventory_availability", lambda db, keyword=None: rows)
    data = call("check_inventory", {"limit": 2}).structured_content
    assert data["count"] == 2
    assert data["items"][0]["available"] == "12"


class FakeClient:
    """PLaMo の代わり（呼ばれないことを確かめる用途にも使う）。"""

    def chat_json(self, messages, schema):  # pragma: no cover - import_order_text を差し替えるため呼ばれない
        raise AssertionError("not expected")


def test_draft_order_from_text_returns_draft(monkeypatch):
    draft = schemas.OrderImportOut(
        partner_id=1, partner_code="C001", partner_name="株式会社松山商事", customer_text="松山商事",
        delivery_date=date(2026, 12, 22),
        lines=[schemas.OrderImportLineOut(item_text="みかんジュース", product_id=10, quantity=Decimal("12"))],
    )
    seen = {}

    def fake_import(db, client, text, base_date):
        seen.update(text=text, base_date=base_date)
        return draft

    monkeypatch.setattr(mcp_server, "_plamo_client", lambda: FakeClient())
    monkeypatch.setattr(mcp_server, "import_order_text", fake_import)
    monkeypatch.setattr(mcp_server.limiter, "check", lambda key: None)

    result = call("draft_order_from_text", {"text": "  松山商事です。みかんジュース12本お願いします  ", "order_date": "2026-12-17"})
    assert not result.is_error
    assert result.structured_content["partnerCode"] == "C001"
    assert result.structured_content["deliveryDate"] == "2026-12-22"
    assert seen == {"text": "松山商事です。みかんジュース12本お願いします", "base_date": date(2026, 12, 17)}


def test_draft_order_from_text_checks_input_and_limit(monkeypatch):
    monkeypatch.setattr(mcp_server, "_plamo_client", lambda: FakeClient())
    assert "注文文" in error_text(call("draft_order_from_text", {"text": "   "}))
    long_text = "あ" * (mcp_server.MAX_TEXT_LENGTH + 1)
    assert "文字以内" in error_text(call("draft_order_from_text", {"text": long_text}))

    monkeypatch.setattr(mcp_server.limiter, "check", lambda key: "上限です")
    assert "上限です" in error_text(call("draft_order_from_text", {"text": "みかん 1箱"}))


def test_draft_order_from_text_without_plamo_key(monkeypatch):
    monkeypatch.setattr(settings, "plamo_api_key", "")
    assert "設定されていません" in error_text(call("draft_order_from_text", {"text": "みかん 1箱"}))


# ------------------------------------------------------------
# HTTP と認証（/api/mcp/）
# ------------------------------------------------------------
@pytest.fixture
def http(monkeypatch):
    from app.main import app

    monkeypatch.setattr(settings, "mcp_api_token", TOKEN)
    with TestClient(app, base_url="http://localhost:8000") as client:
        yield client


def rpc(method: str, params: dict | None = None, id_: int = 1) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}


INIT = rpc(
    "initialize",
    {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "pytest", "version": "0"}},
)


def test_http_requires_token(http):
    assert http.post("/api/mcp/", json=INIT, headers=MCP_HEADERS).status_code == 401
    bad = {**MCP_HEADERS, "Authorization": "Bearer wrong"}
    assert http.post("/api/mcp/", json=INIT, headers=bad).status_code == 401


def test_http_disabled_without_token(http, monkeypatch):
    monkeypatch.setattr(settings, "mcp_api_token", "")
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {TOKEN}"}
    assert http.post("/api/mcp/", json=INIT, headers=headers).status_code == 503


def test_http_initialize_and_list_tools(http):
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {TOKEN}"}
    res = http.post("/api/mcp/", json=INIT, headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["result"]["serverInfo"]["name"] == "kaname"

    headers["MCP-Protocol-Version"] = res.json()["result"]["protocolVersion"]
    res = http.post("/api/mcp/", json=rpc("tools/list", id_=2), headers=headers)
    assert res.status_code == 200, res.text
    names = {t["name"] for t in res.json()["result"]["tools"]}
    assert "draft_order_from_text" in names


def test_http_rejects_unknown_host(http):
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {TOKEN}", "Host": "evil.example.com"}
    assert http.post("/api/mcp/", json=INIT, headers=headers).status_code in (400, 421)
