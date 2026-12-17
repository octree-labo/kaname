"""注文文からの受注取り込み（PLaMo）のテスト。

PLaMo API と DB は使わない。PLaMo の応答とマスタを手で用意して、突き合わせの動きを確かめる。
実行: cd backend && pytest
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import order_import, schemas
from app.order_import import Candidate, build_draft, normalize_company, resolve
from app.plamo import PlamoClient, PlamoError, PlamoNotConfigured
from app.routers import ai
from app.security import SessionUser, get_current_user
from app.database import get_db

PARTNERS = [
    Candidate(id=1, code="C001", name="株式会社松山商事"),
    Candidate(id=2, code="C002", name="有限会社道後フーズ"),
    Candidate(id=3, code="C003", name="今治タオル販売株式会社"),
]
PRODUCTS = [
    Candidate(id=10, code="P100", name="みかんジュース 1L", unit="本"),
    Candidate(id=11, code="P101", name="みかんゼリー 6個入", unit="箱"),
    Candidate(id=12, code="P200", name="今治タオル フェイス 白", unit="枚"),
]
BASE = date(2026, 12, 9)


def no_price(partner_id, product_id, as_of):
    return None


# ------------------------------------------------------------
# 文字の正規化と近さ
# ------------------------------------------------------------
def test_normalize_company_ignores_legal_suffix_and_width():
    assert normalize_company("㈱松山商事 御中") == normalize_company("株式会社　松山商事")
    assert normalize_company("（有）道後フーズ様") == "道後フーズ"


def test_resolve_exact_company_name():
    found, how, notes = resolve("㈱松山商事", PARTNERS, 0.6, company=True)
    assert found is not None and found.code == "C001"
    assert how == "exact" and notes == []


def test_resolve_returns_none_below_threshold():
    found, how, _ = resolve("まったく別の会社", PARTNERS, 0.6, company=True)
    assert found is None and how is None


def test_resolve_partial_name_is_fuzzy():
    found, how, notes = resolve("みかんゼリー", PRODUCTS, 0.5)
    assert found is not None and found.code == "P101"
    assert how == "fuzzy" and "名前の近さで選びました" in notes


# ------------------------------------------------------------
# PLaMo の応答とマスタの突き合わせ
# ------------------------------------------------------------
def test_build_draft_matches_names_and_uses_price_master():
    raw = {
        "customer_text": "松山商事",
        "delivery_date": "2026-12-15",
        "delivery_text": "来週火曜まで",
        "remarks": "午前中着希望",
        "lines": [
            {"item_text": "みかんジュース1L", "quantity": 24, "unit_text": "本",
             "unit_price": None, "uncertain": False},
        ],
    }

    def price(partner_id, product_id, as_of):
        assert (partner_id, product_id, as_of) == (1, 10, BASE)
        return Decimal("180")

    draft = build_draft(raw, PARTNERS, PRODUCTS, price, BASE)
    assert draft.partner_id == 1 and draft.partner_matched_by == "exact"
    assert draft.delivery_date == date(2026, 12, 15)
    assert draft.remarks == "午前中着希望"
    line = draft.lines[0]
    assert line.product_id == 10 and line.matched_by == "exact"
    assert line.quantity == Decimal("24")
    assert line.unit_price == Decimal("180") and line.price_source == "price_master"
    assert line.needs_review is False
    assert draft.warnings == []


def test_build_draft_flags_partial_names_for_review():
    raw = {
        "customer_text": "㈱松山商事",
        "delivery_date": None,
        "delivery_text": None,
        "remarks": None,
        "lines": [
            {"item_text": "みかんゼリー", "quantity": 3, "unit_text": "箱",
             "unit_price": 1200, "uncertain": False},
        ],
    }
    draft = build_draft(raw, PARTNERS, PRODUCTS, no_price, BASE)
    assert draft.partner_id == 1 and draft.partner_matched_by == "exact"
    assert draft.warnings == []
    line = draft.lines[0]
    assert line.product_id == 11 and line.matched_by == "fuzzy"
    assert line.needs_review is True
    # 単価マスタに無いので注文文の単価を使う
    assert line.unit_price == Decimal("1200") and line.price_source == "order_text"


def test_build_draft_flags_unknown_item_unit_mismatch_and_missing_quantity():
    raw = {
        "customer_text": None,
        "delivery_date": "来週",  # 日付として読めない
        "delivery_text": "来週",
        "remarks": None,
        "lines": [
            {"item_text": "いつもの", "quantity": 2, "unit_text": "ケース",
             "unit_price": None, "uncertain": True},
            {"item_text": "みかんジュース", "quantity": 2, "unit_text": "ケース",
             "unit_price": None, "uncertain": False},
            {"item_text": "今治タオル", "quantity": None, "unit_text": None,
             "unit_price": None, "uncertain": False},
        ],
    }
    draft = build_draft(raw, PARTNERS, PRODUCTS, no_price, BASE)
    assert draft.partner_id is None
    assert any("得意先を特定できませんでした" in w for w in draft.warnings)
    assert draft.delivery_date is None and draft.delivery_text == "来週"

    unknown, unit_mismatch, no_qty = draft.lines
    assert unknown.product_id is None and unknown.needs_review
    assert "商品を特定できませんでした" in unknown.notes
    assert unit_mismatch.product_id == 10 and unit_mismatch.needs_review
    assert any("単位" in n for n in unit_mismatch.notes)
    assert no_qty.quantity is None and no_qty.needs_review


def test_build_draft_ignores_broken_values():
    raw = {"lines": ["壊れた行", {"item_text": "みかんジュース", "quantity": -5, "unit_text": None,
                                "unit_price": "abc", "uncertain": False}]}
    draft = build_draft(raw, PARTNERS, PRODUCTS, no_price, BASE)
    assert len(draft.lines) == 1
    assert draft.lines[0].quantity is None  # マイナスは受け付けない
    assert draft.lines[0].unit_price is None


def test_build_draft_warns_when_no_lines():
    draft = build_draft({"lines": []}, PARTNERS, PRODUCTS, no_price, BASE)
    assert any("明細を読み取れませんでした" in w for w in draft.warnings)


def test_user_prompt_contains_base_date_and_text():
    prompt = order_import.build_user_prompt("注文です", BASE)
    assert "2026-12-09（水曜日）" in prompt
    assert "<<<\n注文です\n>>>" in prompt


# ------------------------------------------------------------
# PLaMo クライアント
# ------------------------------------------------------------
def test_plamo_client_requires_api_key():
    with pytest.raises(PlamoNotConfigured):
        PlamoClient(api_key="").chat_json([], {}, "x")


def test_plamo_client_sends_json_schema_and_parses_content(monkeypatch):
    sent = {}

    def fake_post(url, headers, json, timeout):  # noqa: A002 - httpx と同じ引数名
        sent.update(url=url, headers=headers, body=json)
        content = '{"lines": []}'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    client = PlamoClient(api_key="test-key", base_url="https://example.test/v1", model="plamo-test")
    data = client.chat_json([{"role": "user", "content": "hi"}], {"type": "object"}, "order_draft")
    assert data == {"lines": []}
    assert sent["url"] == "https://example.test/v1/chat/completions"
    assert sent["headers"]["Authorization"] == "Bearer test-key"
    assert sent["body"]["model"] == "plamo-test"
    assert sent["body"]["response_format"]["type"] == "json_schema"
    assert sent["body"]["response_format"]["json_schema"]["name"] == "order_draft"


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, text="error"),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {"content": "JSONではない"}}]}),
        httpx.Response(200, json={"choices": [{"message": {"content": "[1, 2]"}}]}),
    ],
)
def test_plamo_client_raises_on_bad_response(monkeypatch, response):
    monkeypatch.setattr(httpx, "post", lambda *a, **k: response)
    with pytest.raises(PlamoError):
        PlamoClient(api_key="k").chat_json([], {}, "x")


# ------------------------------------------------------------
# 回数制限
# ------------------------------------------------------------
def test_rate_limiter_per_key_window_and_daily_limit():
    lim = ai.RateLimiter(per_window=2, window_seconds=60, daily_limit=3)
    day = date(2026, 12, 9)
    assert lim.check("a", now=0, today=day) is None
    assert lim.check("a", now=1, today=day) is None
    assert lim.check("a", now=2, today=day) is not None  # 同じ人の3回目は止める
    assert lim.check("a", now=70, today=day) is None  # 時間が経てば戻る
    assert lim.check("b", now=71, today=day) is not None  # 全体の1日の上限（3回）
    assert lim.check("b", now=72, today=date(2026, 12, 10)) is None  # 日付が変われば戻る


# ------------------------------------------------------------
# エンドポイント
# ------------------------------------------------------------
class FakeClient:
    def chat_json(self, messages, schema, schema_name):
        return {}


@pytest.fixture()
def api_client(monkeypatch):
    app = FastAPI()
    app.include_router(ai.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: SessionUser(
        id=1, email="user@example.test", name="利用者", role="member"
    )
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[ai.get_plamo_client] = lambda: FakeClient()
    monkeypatch.setattr(ai, "limiter", ai.RateLimiter(per_window=100, window_seconds=60, daily_limit=100))
    return TestClient(app)


def test_endpoint_rejects_guest():
    """ゲスト（ログインしていない）は使えない。"""
    from starlette.middleware.sessions import SessionMiddleware

    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test")
    app.include_router(ai.router, prefix="/api")
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[ai.get_plamo_client] = lambda: FakeClient()
    res = TestClient(app).post("/api/orders/import-text", json={"text": "みかんジュース 10本"})
    assert res.status_code == 401


def test_endpoint_returns_draft(api_client, monkeypatch):
    def fake_import(db, client, text, base_date):
        assert text == "みかんジュース 10本"
        assert base_date == date(2026, 12, 9)
        return schemas.OrderImportOut(lines=[schemas.OrderImportLineOut(item_text="みかんジュース", quantity=10)])

    monkeypatch.setattr(ai, "import_order_text", fake_import)
    res = api_client.post("/api/orders/import-text", json={"text": "  みかんジュース 10本 ", "orderDate": "2026-12-09"})
    assert res.status_code == 200
    body = res.json()
    assert body["lines"][0]["itemText"] == "みかんジュース"
    assert body["lines"][0]["needsReview"] is False


def test_endpoint_rejects_empty_and_too_long_text(api_client):
    assert api_client.post("/api/orders/import-text", json={"text": "   "}).status_code == 400
    too_long = "あ" * (order_import.MAX_TEXT_LENGTH + 1)
    assert api_client.post("/api/orders/import-text", json={"text": too_long}).status_code == 400


def test_endpoint_returns_429_over_limit(api_client, monkeypatch):
    monkeypatch.setattr(ai, "limiter", ai.RateLimiter(per_window=1, window_seconds=600, daily_limit=100))
    monkeypatch.setattr(ai, "import_order_text", lambda *a: schemas.OrderImportOut(lines=[]))
    assert api_client.post("/api/orders/import-text", json={"text": "注文"}).status_code == 200
    res = api_client.post("/api/orders/import-text", json={"text": "注文"})
    assert res.status_code == 429


def test_endpoint_maps_plamo_errors(api_client, monkeypatch):
    def boom(*a):
        raise PlamoError("PLaMo API がエラーを返しました（500）")

    monkeypatch.setattr(ai, "import_order_text", boom)
    assert api_client.post("/api/orders/import-text", json={"text": "注文"}).status_code == 502

    def not_configured(*a):
        raise PlamoNotConfigured("no key")

    monkeypatch.setattr(ai, "import_order_text", not_configured)
    assert api_client.post("/api/orders/import-text", json={"text": "注文"}).status_code == 503


def test_import_order_text_sends_only_text_and_matches_locally(monkeypatch):
    captured = {}

    class Recorder:
        def chat_json(self, messages, schema, schema_name):
            captured["messages"] = messages
            captured["schema_name"] = schema_name
            return {"customer_text": "松山商事",
                    "lines": [{"item_text": "ゼリー", "quantity": 1, "unit_text": "箱",
                               "unit_price": None, "uncertain": False}]}

    monkeypatch.setattr(order_import, "load_partner_candidates", lambda db: PARTNERS)
    monkeypatch.setattr(order_import, "load_product_candidates", lambda db: PRODUCTS)
    monkeypatch.setattr(order_import, "lookup_sales_price", lambda db, pid, prod, d: Decimal("980"))
    draft = order_import.import_order_text(None, Recorder(), "ゼリー1箱", BASE)
    assert captured["schema_name"] == "order_draft"
    # マスタ（得意先・商品）は PLaMo に送らない
    assert "道後フーズ" not in captured["messages"][1]["content"]
    assert "product_code" not in json.dumps(order_import.RESPONSE_SCHEMA)
    assert json.dumps(order_import.RESPONSE_SCHEMA)  # スキーマが JSON にできること
    assert draft.partner_id == 1 and draft.lines[0].unit_price == Decimal("980")


# ------------------------------------------------------------
# 本物の PLaMo で起きた読み取り（2026-12-09 に本番で確認）
# ------------------------------------------------------------
REAL_PARTNERS = [
    Candidate(id=74, code="P0074", name="有限会社吉田保険"),
    Candidate(id=81, code="P0081", name="有限会社岡田食品"),
]
REAL_PRODUCTS = [
    Candidate(id=53, code="PR0053", name="コピー用紙 E884", unit="箱"),
    Candidate(id=60, code="PR0060", name="はさみ B813", unit="個"),
    Candidate(id=61, code="PR0061", name="はさみ C120", unit="個"),
    Candidate(id=77, code="PR0077", name="ファイルボックス A100", unit="個"),
    Candidate(id=78, code="PR0078", name="ファイルボックス D576", unit="個"),
]
REAL_TEXT = (
    "お世話になっております。\n(有)岡田食品の伊藤 千代です。\n\n下記の通り注文いたします。\n"
    "・ファイルボックス（D576）　9個\n・はさみ B813を2個\n\n"
    "納期は来週の火曜（12/15）までにお願いできますでしょうか。\n納品は午前中だと助かります。\n"
)
REAL_RAW = {
    # 会社名の欄に文章を丸ごと入れた
    "customer_text": "(有)岡田食品の伊藤 千代です。下記の通り注文いたします。",
    "delivery_date": None,
    "delivery_text": "午前中",
    "remarks": None,
    "lines": [
        {"item_text": "ファイルボックス", "quantity": 9, "unit_text": "個",
         "unit_price": None, "uncertain": False},
        # 型番を落とした
        {"item_text": "はさみ", "quantity": 2, "unit_text": "個",
         "unit_price": None, "uncertain": False},
    ],
}


def test_build_draft_completes_dropped_names_from_order_text():
    draft = build_draft(REAL_RAW, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text=REAL_TEXT)
    # 会社名は文章の中にそのまま書かれているので、はっきり一致
    assert draft.partner_id == 81 and draft.partner_matched_by == "exact"
    assert draft.warnings == []

    box, scissors = draft.lines
    # AI が型番を落としても、注文文に「D576」「B813」があるので一つに決まる
    assert box.product_id == 78 and box.matched_by == "exact" and box.needs_review is False
    assert scissors.product_id == 60 and scissors.matched_by == "exact" and scissors.needs_review is False


def test_build_draft_does_not_confuse_sibling_lines():
    text = "はさみ B813を2個、はさみ C120を3個"
    raw = {"customer_text": None, "lines": [
        {"item_text": "はさみ B813", "quantity": 2, "unit_text": "個", "unit_price": None, "uncertain": False},
        {"item_text": "はさみ C120", "quantity": 3, "unit_text": "個", "unit_price": None, "uncertain": False},
    ]}
    draft = build_draft(raw, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text=text)
    assert [(l.product_id, l.matched_by) for l in draft.lines] == [(60, "exact"), (61, "exact")]


def test_build_draft_reads_delivery_date_from_text_when_ai_misses_it():
    draft = build_draft(REAL_RAW, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text=REAL_TEXT)
    assert draft.delivery_date == date(2026, 12, 15)


def test_build_draft_prefers_explicit_date_over_ai_date():
    raw = dict(REAL_RAW, delivery_date="2026-12-16", delivery_text="来週の火曜（12/15）まで")
    draft = build_draft(raw, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text=REAL_TEXT)
    assert draft.delivery_date == date(2026, 12, 15)
    assert any("2026-12-15" in w for w in draft.warnings)


def test_build_draft_leaves_unknown_product_blank():
    raw = dict(REAL_RAW, lines=[{"item_text": "ホチキス", "quantity": 1,
                                 "unit_text": "個", "unit_price": None, "uncertain": False}])
    draft = build_draft(raw, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text="ホチキス1個")
    line = draft.lines[0]
    assert line.product_id is None and line.needs_review is True


def test_build_draft_flags_ambiguous_names():
    raw = dict(REAL_RAW, lines=[{"item_text": "はさみ", "quantity": 1,
                                 "unit_text": "個", "unit_price": None, "uncertain": False}])
    draft = build_draft(raw, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text="はさみを1個")
    line = draft.lines[0]
    assert line.product_id in (60, 61) and line.matched_by == "fuzzy" and line.needs_review is True
    assert any("複数" in n for n in line.notes)


@pytest.mark.parametrize(
    "text, explicit, relative",
    [
        ("来週の火曜（12/15）まで", [date(2026, 12, 15)], [date(2026, 12, 15)]),
        ("1月10日着でお願いします", [date(2027, 1, 10)], []),
        ("2026/12/20 納品", [date(2026, 12, 20)], []),
        ("再来週の月曜", [], [date(2026, 12, 21)]),
        ("明日までに", [], [date(2026, 12, 10)]),
        ("品番 D576 を 9個", [], []),
    ],
)
def test_find_dates(text, explicit, relative):
    assert order_import.find_dates(text, BASE) == (explicit, relative)


def test_build_draft_drops_remarks_not_in_order_text():
    text = "岡田食品 御中\nはさみ B813 5個\n12月18日着でお願いします。"
    raw = {"customer_text": "岡田食品", "remarks": "午前中", "lines": [
        {"item_text": "はさみ B813", "quantity": 5, "unit_text": "個", "unit_price": None, "uncertain": False}]}
    assert build_draft(raw, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text=text).remarks is None

    raw["remarks"] = "納品は午前中希望"
    text2 = text + "\n納品は午前中だと助かります。"
    assert build_draft(raw, REAL_PARTNERS, REAL_PRODUCTS, no_price, BASE, source_text=text2).remarks == "納品は午前中希望"


def test_relative_delivery_date_overrides_wrong_ai_date():
    """AI が「来週の火曜」を取り違えても、基準日から求めた日付を使う（2026-12-17 の本番で見つかった）。"""
    thursday = date(2026, 12, 17)
    d, note = order_import.resolve_delivery_date("2027-01-02", "来週の火曜", "来週の火曜までにお願いします。", thursday)
    assert d == date(2026, 12, 22)
    assert note and "2026-12-22" in note and "2027-01-02" in note

    # AI と手元の計算が同じなら注意書きは付けない
    assert order_import.resolve_delivery_date("2026-12-22", "来週の火曜", None, thursday) == (date(2026, 12, 22), None)
    # 明日・明後日も同じ
    assert order_import.resolve_delivery_date("2026-12-25", "明日", None, thursday)[0] == date(2026, 12, 18)
    # はっきりした日付が書かれていればそちらを優先する
    assert order_import.resolve_delivery_date(None, "来週の火曜（12/23）まで", None, thursday)[0] == date(2026, 12, 23)
