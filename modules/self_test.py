import asyncio
import os
from typing import Optional

from aiogram import Bot

from modules.calculator import (
    build_inline_result,
    build_product_inline_result,
    calculate,
    calculate_product_total,
    find_uah_rate_for_amount,
    format_decimal,
)
from modules.fixed_items import get_default_fixed_item_definitions, get_fixed_items_from_sheets
from modules.config import build_webhook_url, load_settings
from modules.logging_setup import configure_logging
from modules.products import get_products_from_sheets
from modules.rates import (
    get_sheet_ranges,
    get_rub_rate_from_sheets,
    get_sheets_service,
    get_try_rate_from_sheets,
    get_uah_rates_from_sheets,
)


def print_self_test_result(name: str, success: bool, details: str) -> None:
    status = "OK" if success else "FAIL"
    print(f"[{status}] {name}: {details}")


async def run_self_test() -> int:
    print("Running self-test...\n")

    try:
        settings = load_settings()
        configure_logging(settings.log_level, settings.log_file)
        print_self_test_result(".env", True, "Configuration loaded successfully")
        if settings.run_mode == "webhook":
            webhook_url = build_webhook_url(settings.webhook_base_url or "", settings.webhook_path)
            print_self_test_result(
                "Run mode",
                True,
                (
                    f"webhook -> {webhook_url} "
                    f"(listen {settings.webhook_host}:{settings.webhook_port})"
                ),
            )
        else:
            print_self_test_result("Run mode", True, "polling")
    except Exception as exc:
        print_self_test_result(".env", False, str(exc))
        print("\nSelf-test failed")
        return 1

    has_errors = False
    credentials_exists = os.path.isfile(settings.google_credentials_file)
    if credentials_exists:
        print_self_test_result(
            "Credentials file",
            True,
            settings.google_credentials_file,
        )
    else:
        has_errors = True
        print_self_test_result(
            "Credentials file",
            False,
            f"File not found: {settings.google_credentials_file}",
        )

    bot: Optional[Bot] = None
    try:
        bot = Bot(token=settings.bot_token)
        me = await bot.get_me()
        username = f"@{me.username}" if me.username else me.full_name
        print_self_test_result("Telegram bot", True, f"{username} (id={me.id})")
    except Exception as exc:
        has_errors = True
        print_self_test_result("Telegram bot", False, f"{type(exc).__name__}: {exc}")
    finally:
        if bot is not None:
            await bot.session.close()

    if credentials_exists:
        try:
            service = get_sheets_service(settings.google_credentials_file)
            requested_ranges = [settings.uah_rates_range, settings.try_rate_range]
            if settings.rub_rate_range:
                requested_ranges.append(settings.rub_rate_range)
            if settings.uah_rub_rates_range:
                requested_ranges.append(settings.uah_rub_rates_range)
            if settings.try_rub_rate_range:
                requested_ranges.append(settings.try_rub_rate_range)
            if settings.products_range:
                requested_ranges.append(settings.products_range)
            if settings.fixed_items_range:
                requested_ranges.append(settings.fixed_items_range)
            rows_by_range = await asyncio.to_thread(
                get_sheet_ranges,
                service,
                settings.spreadsheet_id,
                requested_ranges,
            )
            uah_rates = get_uah_rates_from_sheets(rows_by_range[settings.uah_rates_range])
            try_rate = get_try_rate_from_sheets(rows_by_range[settings.try_rate_range])
            rub_rate = None
            if settings.rub_rate_range:
                rub_rate = get_rub_rate_from_sheets(rows_by_range[settings.rub_rate_range])
            uah_rub_rates = []
            if settings.uah_rub_rates_range:
                uah_rub_rates = get_uah_rates_from_sheets(rows_by_range[settings.uah_rub_rates_range])
            try_rub_rate = None
            if settings.try_rub_rate_range:
                try_rub_rate = get_try_rate_from_sheets(rows_by_range[settings.try_rub_rate_range])
            products = {}
            if settings.products_range:
                products = get_products_from_sheets(rows_by_range[settings.products_range])
            fixed_items = get_default_fixed_item_definitions()
            if settings.fixed_items_range:
                fixed_items = get_fixed_items_from_sheets(rows_by_range[settings.fixed_items_range])
            print_self_test_result(
                "Google Sheets",
                True,
                (
                    f"Loaded {len(uah_rates)} UAH ranges, TRY rate {format_decimal(try_rate)}, "
                    f"RUB rate {format_decimal(rub_rate) if rub_rate is not None else 'off'}, "
                    f"UAH->RUB ranges {len(uah_rub_rates)}, TRY->RUB "
                    f"{format_decimal(try_rub_rate) if try_rub_rate is not None else 'off'} "
                    f"and {len(products)} products, {len(fixed_items)} fixed items"
                ),
            )

            sample_amount = uah_rates[0].min_amount
            sample_rate = find_uah_rate_for_amount(sample_amount, uah_rates)
            sample_result = calculate(sample_amount, sample_rate, settings.decimal_places)
            sample_message = build_inline_result(
                sample_result,
                sample_amount,
                sample_rate,
                settings.decimal_places,
            )
            print_self_test_result("Sample calculation", True, sample_message)

            if products:
                sample_product = next(iter(products.values()))
                sample_product_result = calculate_product_total(
                    sample_product.unit_price,
                    2,
                    settings.decimal_places,
                )
                sample_product_message = build_product_inline_result(
                    sample_product.title,
                    sample_product.unit_price,
                    sample_product_result,
                    settings.decimal_places,
                    quantity=2,
                )
                print_self_test_result("Sample product", True, sample_product_message)

            if fixed_items:
                sample_fixed_item = next(iter(fixed_items.values()))
                sample_fixed_item_result = calculate_product_total(
                    sample_fixed_item.unit_price,
                    2,
                    settings.decimal_places,
                )
                sample_fixed_item_message = build_product_inline_result(
                    sample_fixed_item.title,
                    sample_fixed_item.unit_price,
                    sample_fixed_item_result,
                    settings.decimal_places,
                    quantity=2,
                )
                print_self_test_result("Sample fixed item", True, sample_fixed_item_message)
        except Exception as exc:
            has_errors = True
            print_self_test_result("Google Sheets", False, f"{type(exc).__name__}: {exc}")
    else:
        has_errors = True
        print_self_test_result(
            "Google Sheets",
            False,
            "Skipped because credentials file is missing",
        )

    if has_errors:
        print("\nSelf-test failed")
        return 1

    print("\nSelf-test passed")
    return 0
