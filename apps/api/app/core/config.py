from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_name: str = "Jlmlh Agent"
    debug: bool = False
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://localhost",
            # Widget dev server — Vite 默认端口(见 apps/widget/package.json 的 dev 脚本)
            "http://localhost:5174",
            # 静态 demo 页(nginx 跟 widget bundle 一起托管),嵌入端能跨域调 /api/v1/widget/*
            "http://localhost:8081",
        ]
    )

    # Database
    database_url: str = "postgresql+asyncpg://app:app@localhost:5432/app"
    redis_url: str = "redis://localhost:6379/0"

    # Auth
    jwt_secret: str = "dev-secret-change-me-in-production-please-32chars"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7

    # LLM 接入方
    openai_api_key: str = ""
    openai_default_model: str = "gpt-4o-mini"
    # Anthropic —— 也可指向兼容 Anthropic 协议的第三方代理(如 MiniMax)
    anthropic_api_key: str = ""
    anthropic_base_url: str = "https://api.anthropic.com"
    anthropic_default_model: str = "claude-3-5-sonnet-20241022"

    # 外部知识库 API(RAG)。设 KB_API_URL 启用 search_knowledge_base 工具。
    # 端点收 {"query": str, "top_k": int},返 {"results": [{"content": str}, ...]} 或类似结构 —— 工具层会归一化。
    kb_api_url: str = ""
    kb_api_key: str = ""

    # 默认管理员账号(on-startup seed)。仅当 users 表为空 + 两个变量都配置时,
    # 启动时会创建一个 is_admin=True 的账号。密码至少 8 位。
    # 如果已经有任意用户(包括之前 SQL 手工插入的),不会覆盖、不会重复创建。
    admin_email: str = ""
    admin_password: str = ""

    # 限流(P0-1)。dev/CI 置 RATE_LIMIT_ENABLED=false 全局关掉。
    # 默认值面向"真人用户"速率:一个用户一小时发 ~60 条不会触发,
    # 单个 widget token 嵌在访问量大的页面上,一小时可扛 ~600 条再限流。
    rate_limit_enabled: bool = True
    # 按身份分桶 —— 这是"真实"面向用户的硬上限
    rate_limit_chat_per_user_per_hour: int = 60
    rate_limit_chat_per_visitor_per_hour: int = 60
    rate_limit_chat_per_widget_token_per_hour: int = 600
    # 按 IP 兜底 —— 偏宽松(办公室共享 NAT 的人共用一个 IP,得留余量)
    rate_limit_chat_per_ip_per_hour: int = 120

    @property
    def enabled_providers(self) -> list[str]:
        out = []
        if self.openai_api_key: out.append("openai")
        if self.anthropic_api_key: out.append("anthropic")
        return out


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
