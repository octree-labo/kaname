"""PLaMo API（Preferred Networks の国産LLM）を呼び出す薄いクライアント。

PLaMo API は OpenAI 互換の Chat Completions を提供しており、
response_format に JSON Schema を渡すと、その形に沿った JSON を返す（Structured Outputs）。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Protocol

import httpx

from .config import settings

logger = logging.getLogger(__name__)


class PlamoNotConfigured(RuntimeError):
    """APIキーが設定されていない。"""


class PlamoError(RuntimeError):
    """PLaMo API の呼び出しに失敗した、または応答を読めなかった。"""


class JsonChatClient(Protocol):
    def chat_json(self, messages: list[dict[str, str]], schema: dict[str, Any], schema_name: str) -> dict[str, Any]:
        ...


class PlamoClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else settings.plamo_api_key
        self.base_url = (base_url or settings.plamo_base_url).rstrip("/")
        self.model = model or settings.plamo_model
        self.timeout = timeout or settings.plamo_timeout_seconds

    def chat_json(self, messages: list[dict[str, str]], schema: dict[str, Any], schema_name: str) -> dict[str, Any]:
        if not self.api_key:
            raise PlamoNotConfigured("PLAMO_API_KEY is not set")

        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            # 入力トークン数 + max_tokens がコンテキスト長を超えるとエラーになるため明示する
            "max_tokens": 4096,
            "reasoning_effort": "none",
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema},
            },
        }
        try:
            resp = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json=body,
                timeout=self.timeout,
            )
        except httpx.HTTPError as e:
            logger.warning("PLaMo API request failed: %s", type(e).__name__)
            raise PlamoError("PLaMo API に接続できませんでした") from e

        if resp.status_code != 200:
            # 応答本文には入力の一部が含まれることがあるため、ログには状態コードだけ残す
            logger.warning("PLaMo API returned status %s", resp.status_code)
            raise PlamoError(f"PLaMo API がエラーを返しました（{resp.status_code}）")

        try:
            content = resp.json()["choices"][0]["message"]["content"]
            data = json.loads(content)
        except (KeyError, IndexError, TypeError, ValueError) as e:
            logger.warning("PLaMo API response could not be parsed")
            raise PlamoError("PLaMo API の応答を読み取れませんでした") from e
        if not isinstance(data, dict):
            raise PlamoError("PLaMo API の応答が想定した形ではありません")
        return data
