import os
from dataclasses import dataclass

from dotenv import load_dotenv


DEFAULT_RATES_CACHE_TTL_SECONDS = 10
DEFAULT_MAX_BASKET_ITEMS = 10
DEFAULT_BASKET_COMPACT_THRESHOLD = 4
DEFAULT_LOG_LEVEL = "INFO"
DEFAULT_RUN_MODE = "polling"
DEFAULT_WEBHOOK_PATH = "/webhook"
DEFAULT_WEBHOOK_HOST = "0.0.0.0"
DEFAULT_WEBHOOK_PORT = 8080
ALLOWED_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
ALLOWED_RUN_MODES = {"polling", "webhook"}


@dataclass
class Settings:
    bot_token: str
    run_mode: str
    spreadsheet_id: str
    uah_rates_range: str
    try_rate_range: str
    rub_rate_range: str | None
    uah_rub_rates_range: str | None
    try_rub_rate_range: str | None
    products_range: str | None
    fixed_items_range: str | None
    decimal_places: int
    rate_cache_ttl_seconds: int
    max_basket_items: int
    basket_compact_threshold: int
    log_level: str
    log_file: str | None
    google_credentials_file: str
    webhook_base_url: str | None
    webhook_path: str
    webhook_host: str
    webhook_port: int
    webhook_secret_token: str | None


def normalize_webhook_path(value: str) -> str:
    normalized = value.strip() or DEFAULT_WEBHOOK_PATH
    if not normalized.startswith("/"):
        normalized = f"/{normalized}"
    return normalized


def build_webhook_url(base_url: str, path: str) -> str:
    return f"{base_url.rstrip('/')}{normalize_webhook_path(path)}"


def load_settings() -> Settings:
    # Локальный `.env` должен иметь приоритет, чтобы после смены бота
    # приложение не продолжало брать старый BOT_TOKEN из shell environment.
    load_dotenv(override=True)

    bot_token = os.getenv("BOT_TOKEN", "").strip()
    run_mode = os.getenv("RUN_MODE", DEFAULT_RUN_MODE).strip().lower()
    spreadsheet_id = os.getenv("SPREADSHEET_ID", "").strip()
    uah_rates_range = os.getenv("UAH_RATES_RANGE", "").strip()
    try_rate_range = os.getenv("TRY_RATE_RANGE", "").strip()
    rub_rate_range = os.getenv("RUB_RATE_RANGE", "").strip() or None
    uah_rub_rates_range = os.getenv("UAH_RUB_RATES_RANGE", "").strip() or None
    try_rub_rate_range = os.getenv("TRY_RUB_RATE_RANGE", "").strip() or None
    products_range = os.getenv("PRODUCTS_RANGE", "").strip() or None
    fixed_items_range = os.getenv("FIXED_ITEMS_RANGE", "").strip() or None
    decimal_places_raw = os.getenv("DECIMAL_PLACES", "2").strip()
    rate_cache_ttl_raw = os.getenv(
        "RATES_CACHE_TTL_SECONDS",
        str(DEFAULT_RATES_CACHE_TTL_SECONDS),
    ).strip()
    max_basket_items_raw = os.getenv(
        "MAX_BASKET_ITEMS",
        str(DEFAULT_MAX_BASKET_ITEMS),
    ).strip()
    basket_compact_threshold_raw = os.getenv(
        "BASKET_COMPACT_THRESHOLD",
        str(DEFAULT_BASKET_COMPACT_THRESHOLD),
    ).strip()
    log_level = os.getenv("LOG_LEVEL", DEFAULT_LOG_LEVEL).strip().upper()
    log_file = os.getenv("LOG_FILE", "").strip() or None
    google_credentials_file = os.getenv("GOOGLE_CREDENTIALS_FILE", "").strip()
    webhook_base_url = os.getenv("WEBHOOK_BASE_URL", "").strip() or None
    webhook_path = normalize_webhook_path(
        os.getenv("WEBHOOK_PATH", DEFAULT_WEBHOOK_PATH)
    )
    webhook_host = os.getenv("WEBHOOK_HOST", DEFAULT_WEBHOOK_HOST).strip() or DEFAULT_WEBHOOK_HOST
    webhook_port_raw = os.getenv("WEBHOOK_PORT", str(DEFAULT_WEBHOOK_PORT)).strip()
    webhook_secret_token = os.getenv("WEBHOOK_SECRET_TOKEN", "").strip() or None

    missing = [
        name
        for name, value in (
            ("BOT_TOKEN", bot_token),
            ("SPREADSHEET_ID", spreadsheet_id),
            ("UAH_RATES_RANGE", uah_rates_range),
            ("TRY_RATE_RANGE", try_rate_range),
            ("GOOGLE_CREDENTIALS_FILE", google_credentials_file),
        )
        if not value
    ]
    if missing:
        raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}")

    try:
        decimal_places = int(decimal_places_raw)
    except ValueError as exc:
        raise RuntimeError("DECIMAL_PLACES must be an integer") from exc

    try:
        rate_cache_ttl_seconds = int(rate_cache_ttl_raw)
    except ValueError as exc:
        raise RuntimeError("RATES_CACHE_TTL_SECONDS must be an integer") from exc

    try:
        max_basket_items = int(max_basket_items_raw)
    except ValueError as exc:
        raise RuntimeError("MAX_BASKET_ITEMS must be an integer") from exc

    try:
        basket_compact_threshold = int(basket_compact_threshold_raw)
    except ValueError as exc:
        raise RuntimeError("BASKET_COMPACT_THRESHOLD must be an integer") from exc

    try:
        webhook_port = int(webhook_port_raw)
    except ValueError as exc:
        raise RuntimeError("WEBHOOK_PORT must be an integer") from exc

    if rate_cache_ttl_seconds <= 0:
        raise RuntimeError("RATES_CACHE_TTL_SECONDS must be greater than 0")

    if max_basket_items <= 0:
        raise RuntimeError("MAX_BASKET_ITEMS must be greater than 0")

    if basket_compact_threshold <= 0:
        raise RuntimeError("BASKET_COMPACT_THRESHOLD must be greater than 0")

    if log_level not in ALLOWED_LOG_LEVELS:
        raise RuntimeError(
            f"LOG_LEVEL must be one of: {', '.join(sorted(ALLOWED_LOG_LEVELS))}"
        )

    if run_mode not in ALLOWED_RUN_MODES:
        raise RuntimeError(
            f"RUN_MODE must be one of: {', '.join(sorted(ALLOWED_RUN_MODES))}"
        )

    if webhook_port <= 0:
        raise RuntimeError("WEBHOOK_PORT must be greater than 0")

    if run_mode == "webhook":
        if not webhook_base_url:
            raise RuntimeError("WEBHOOK_BASE_URL is required when RUN_MODE=webhook")
        if not webhook_base_url.startswith(("http://", "https://")):
            raise RuntimeError("WEBHOOK_BASE_URL must start with http:// or https://")

    return Settings(
        bot_token=bot_token,
        run_mode=run_mode,
        spreadsheet_id=spreadsheet_id,
        uah_rates_range=uah_rates_range,
        try_rate_range=try_rate_range,
        rub_rate_range=rub_rate_range,
        uah_rub_rates_range=uah_rub_rates_range,
        try_rub_rate_range=try_rub_rate_range,
        products_range=products_range,
        fixed_items_range=fixed_items_range,
        decimal_places=decimal_places,
        rate_cache_ttl_seconds=rate_cache_ttl_seconds,
        max_basket_items=max_basket_items,
        basket_compact_threshold=basket_compact_threshold,
        log_level=log_level,
        log_file=log_file,
        google_credentials_file=google_credentials_file,
        webhook_base_url=webhook_base_url,
        webhook_path=webhook_path,
        webhook_host=webhook_host,
        webhook_port=webhook_port,
        webhook_secret_token=webhook_secret_token,
    )
