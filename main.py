import argparse
import asyncio
import contextlib
import logging
import sys

MIN_PYTHON_VERSION = (3, 11)
if sys.version_info < MIN_PYTHON_VERSION:
    current_version = ".".join(map(str, sys.version_info[:3]))
    required_version = ".".join(map(str, MIN_PYTHON_VERSION))
    raise RuntimeError(f"Требуется Python {required_version}+. Текущая версия: {current_version}")

from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.types import InlineQuery
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from modules.config import build_webhook_url, load_settings
from modules.logging_setup import configure_logging
from modules.rates import (
    RatesProvider,
    get_background_refresh_interval,
    get_sheets_service,
    run_rates_auto_refresh,
)
from modules.self_test import run_self_test
from modules.telegram import handle_inline_query


logger = logging.getLogger(__name__)


def parse_cli_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Telegram inline calculator bot")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Check environment, Telegram bot access, and Google Sheets access",
    )
    return parser.parse_args()


def build_dispatcher(settings, rates_provider: RatesProvider) -> Dispatcher:
    dp = Dispatcher()

    @dp.inline_query(F.query)
    async def inline_query_handler(inline_query: InlineQuery) -> None:
        """Handles Telegram inline queries and returns calculation results."""
        await handle_inline_query(inline_query, settings, rates_provider)

    return dp


async def run_polling_mode(bot: Bot, dp: Dispatcher) -> int:
    logger.info("Deleting webhook before polling start")
    await bot.delete_webhook(drop_pending_updates=False)
    await dp.start_polling(bot)
    return 0


async def run_webhook_mode(bot: Bot, dp: Dispatcher, settings) -> int:
    if settings.webhook_base_url is None:
        raise RuntimeError("WEBHOOK_BASE_URL is required when RUN_MODE=webhook")

    webhook_url = build_webhook_url(settings.webhook_base_url, settings.webhook_path)
    app = web.Application()
    SimpleRequestHandler(
        dispatcher=dp,
        bot=bot,
        secret_token=settings.webhook_secret_token,
    ).register(app, path=settings.webhook_path)
    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, host=settings.webhook_host, port=settings.webhook_port)

    await bot.set_webhook(
        webhook_url,
        secret_token=settings.webhook_secret_token,
        allowed_updates=dp.resolve_used_update_types(),
    )
    await site.start()
    logger.info(
        "webhook_started url=%s host=%s port=%s path=%s secret_token=%s",
        webhook_url,
        settings.webhook_host,
        settings.webhook_port,
        settings.webhook_path,
        "on" if settings.webhook_secret_token else "off",
    )
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()

    return 0


async def main(cli_args: argparse.Namespace) -> int:
    configure_logging()

    if cli_args.self_test:
        return await run_self_test()

    settings = load_settings()
    configure_logging(settings.log_level, settings.log_file)
    service = get_sheets_service(settings.google_credentials_file)
    rates_provider = RatesProvider(
        service,
        settings,
        cache_ttl_seconds=settings.rate_cache_ttl_seconds,
    )
    logger.info("Warming up rates cache before bot start")
    await rates_provider.warmup()

    refresh_interval_seconds = get_background_refresh_interval(settings.rate_cache_ttl_seconds)
    refresh_stop_event = asyncio.Event()
    refresh_task = asyncio.create_task(
        run_rates_auto_refresh(
            rates_provider,
            refresh_interval_seconds=refresh_interval_seconds,
            stop_event=refresh_stop_event,
        ),
        name="rates-auto-refresh",
    )

    bot = Bot(token=settings.bot_token)
    dp = build_dispatcher(settings, rates_provider)

    logger.info(
        "bot_starting mode=%s cache_ttl_seconds=%s background_refresh_interval_seconds=%s max_basket_items=%s basket_compact_threshold=%s log_level=%s log_file=%s",
        settings.run_mode,
        settings.rate_cache_ttl_seconds,
        refresh_interval_seconds,
        settings.max_basket_items,
        settings.basket_compact_threshold,
        settings.log_level,
        settings.log_file or "-",
    )
    try:
        if settings.run_mode == "webhook":
            return await run_webhook_mode(bot, dp, settings)
        return await run_polling_mode(bot, dp)
    finally:
        refresh_stop_event.set()
        refresh_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await refresh_task
        await bot.session.close()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(parse_cli_args())))
