from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://kaname:kaname@localhost:5432/kaname"

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/auth/google/callback"

    # 初回ログイン時にオーナーとして自動登録するメールアドレス（カンマ区切り）。
    # それ以外のユーザーは「アカウント申請」→オーナー承認の経路でのみ利用者登録される。
    # 個人のメールアドレスをコードに残さないよう、既定値は空にしている
    # （.env で必ず明示的に設定すること。未設定だとオーナーのブートストラップができない）。
    owner_emails_raw: str = Field(default="", alias="OWNER_EMAILS")

    session_secret_key: str = "change-me"
    session_cookie_name: str = "kaname_session"
    session_max_age_seconds: int = 14 * 24 * 60 * 60

    frontend_origin: str = "https://kaname.ajesta.work"
    cookie_domain: str | None = ".ajesta.work"
    cookie_secure: bool = True

    # PLaMo API（注文文からの受注取り込み）。キーが空ならAI機能は使えない（503を返す）。
    plamo_api_key: str = ""
    plamo_base_url: str = "https://api.platform.preferredai.jp/v1"
    plamo_model: str = "plamo-3.1-prime"
    plamo_timeout_seconds: float = 60.0
    # 注文文から取り込む回数の上限（ユーザーまたはゲストごと / 全体の1日あたり）
    ai_import_limit_per_window: int = 10
    ai_import_window_seconds: int = 600
    ai_import_daily_limit: int = 300

    # MCP サーバー（/api/mcp/）。トークンが空なら MCP は使えない（503）。
    mcp_api_token: str = ""
    # DNS リバインディング対策で受け付ける Host / Origin（カンマ区切り。ポートは * で任意）
    mcp_allowed_hosts_raw: str = Field(default="kaname.ajesta.work,localhost:*,127.0.0.1:*", alias="MCP_ALLOWED_HOSTS")
    mcp_allowed_origins_raw: str = Field(
        default="https://kaname.ajesta.work,http://localhost:*,http://127.0.0.1:*", alias="MCP_ALLOWED_ORIGINS"
    )

    @property
    def owner_emails(self) -> set[str]:
        return {e.strip().lower() for e in self.owner_emails_raw.split(",") if e.strip()}

    @property
    def mcp_allowed_hosts(self) -> list[str]:
        return [h.strip() for h in self.mcp_allowed_hosts_raw.split(",") if h.strip()]

    @property
    def mcp_allowed_origins(self) -> list[str]:
        return [o.strip() for o in self.mcp_allowed_origins_raw.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
