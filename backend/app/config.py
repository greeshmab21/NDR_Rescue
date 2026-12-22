"""Settings from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

try:  # read a local .env if present; real environment variables win
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", "sqlite:///./ndr.db"))
    tms_base_url: str = field(default_factory=lambda: os.getenv("TMS_BASE_URL", "https://d2fx6o52qv8n2b.cloudfront.net"))
    tms_api_key: str | None = field(default_factory=lambda: os.getenv("TMS_API_KEY"))
    eval_hooks_enabled: bool = field(default_factory=lambda: _bool("EVAL_HOOKS_ENABLED"))
    worker_enabled: bool = field(default_factory=lambda: _bool("WORKER_ENABLED", True))
    poll_interval_s: int = field(default_factory=lambda: int(os.getenv("POLL_INTERVAL_S", "60")))
    worker_max_sleep_s: float = field(default_factory=lambda: float(os.getenv("WORKER_MAX_SLEEP_S", "1800")))
    poll_pages_per_tick: int = field(default_factory=lambda: int(os.getenv("POLL_PAGES_PER_TICK", "5")))
    autostart_limit: int = field(default_factory=lambda: int(os.getenv("AUTOSTART_LIMIT", "300")))
    reminder_after_min: float = field(default_factory=lambda: float(os.getenv("REMINDER_AFTER_MIN", "30")))
    handoff_after_min: float = field(default_factory=lambda: float(os.getenv("HANDOFF_AFTER_MIN", "30")))
    tms_rpm: int = field(default_factory=lambda: int(os.getenv("TMS_RPM", "25")))
    request_budget_s: float = field(default_factory=lambda: float(os.getenv("TMS_REQUEST_BUDGET_S", "60")))
    ops_contact: str = field(default_factory=lambda: os.getenv("OPS_CONTACT", "1800-123-4567"))
    console_token: str | None = field(default_factory=lambda: os.getenv("CONSOLE_TOKEN"))
    public_base_url: str = field(default_factory=lambda: os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL", ""))
    # Ping our own public URL so a free host doesn't put the app to sleep. 0 turns it off.
    self_ping_interval_s: float = field(default_factory=lambda: float(os.getenv("SELF_PING_INTERVAL_S", "600")))
    # Price used to report what the LLM *would* cost on a paid tier (INR per 1M tokens).
    llm_inr_per_m_input: float = field(default_factory=lambda: float(os.getenv("LLM_INR_PER_M_INPUT", "8.5")))
    llm_inr_per_m_output: float = field(default_factory=lambda: float(os.getenv("LLM_INR_PER_M_OUTPUT", "34")))
    infra_inr_per_month: float = field(default_factory=lambda: float(os.getenv("INFRA_INR_PER_MONTH", "0")))


settings = Settings()
