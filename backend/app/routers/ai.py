"""AI（PLaMo）を使う機能。

注文文の取り込みは下書きを返すだけで、DB には書き込まない。
外部APIの費用と乱用を抑えるため、ログインした利用者だけが使える（ゲストは不可）。回数にも上限を設ける。
"""
from __future__ import annotations

import threading
import time
from collections import deque
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .. import schemas
from ..config import settings
from ..database import get_db
from ..order_import import MAX_TEXT_LENGTH, import_order_text
from ..plamo import JsonChatClient, PlamoClient, PlamoError, PlamoNotConfigured
from ..security import SessionUser, get_current_user

router = APIRouter(dependencies=[Depends(get_current_user)])


class RateLimiter:
    """プロセス内の簡易な回数制限（利用者ごとの一定時間あたり＋全体の1日あたり）。"""

    def __init__(self, per_window: int, window_seconds: int, daily_limit: int) -> None:
        self.per_window = per_window
        self.window_seconds = window_seconds
        self.daily_limit = daily_limit
        self._hits: dict[str, deque[float]] = {}
        self._day: date | None = None
        self._day_count = 0
        self._lock = threading.Lock()

    def check(self, key: str, now: float | None = None, today: date | None = None) -> str | None:
        """上限内なら None を返して1回数える。上限を超えていれば理由を返す。"""
        now = time.monotonic() if now is None else now
        today = today or date.today()
        with self._lock:
            if self._day != today:
                self._day, self._day_count = today, 0
            if self._day_count >= self.daily_limit:
                return "本日の取り込み回数の上限に達しました。明日もう一度お試しください。"
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > self.window_seconds:
                hits.popleft()
            if len(hits) >= self.per_window:
                minutes = max(1, self.window_seconds // 60)
                return f"取り込みは{minutes}分あたり{self.per_window}回までです。少し待ってからお試しください。"
            hits.append(now)
            self._day_count += 1
            return None


limiter = RateLimiter(
    settings.ai_import_limit_per_window, settings.ai_import_window_seconds, settings.ai_import_daily_limit
)


def get_plamo_client() -> JsonChatClient:
    return PlamoClient()


def _limit_key(request: Request, viewer: SessionUser) -> str:
    if viewer.email:
        return f"user:{viewer.email}"
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")
    return f"guest:{ip}"


@router.post(
    "/orders/import-text",
    response_model=schemas.OrderImportOut,
    tags=["受注", "AI"],
    summary="注文文から受注伝票の下書きを作る（PLaMo）",
    responses={
        400: {"description": "注文文が空、または長すぎる"},
        429: {"description": "回数の上限を超えた"},
        502: {"description": "PLaMo API の呼び出しに失敗した"},
        503: {"description": "PLaMo API が設定されていない"},
    },
)
def import_order_from_text(
    payload: schemas.OrderImportIn,
    request: Request,
    viewer: SessionUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    client: JsonChatClient = Depends(get_plamo_client),
):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="注文文を入力してください")
    if len(text) > MAX_TEXT_LENGTH:
        raise HTTPException(status_code=400, detail=f"注文文は{MAX_TEXT_LENGTH}文字以内にしてください")
    if not settings.plamo_api_key and isinstance(client, PlamoClient):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI機能は設定されていません")

    reason = limiter.check(_limit_key(request, viewer))
    if reason:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=reason)

    try:
        return import_order_text(db, client, text, payload.order_date or date.today())
    except PlamoNotConfigured:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="AI機能は設定されていません")
    except PlamoError as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
