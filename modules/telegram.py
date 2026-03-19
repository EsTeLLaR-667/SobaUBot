import html
import logging
import time
from decimal import Decimal
from uuid import uuid4

from aiogram.enums import ParseMode
from aiogram.types import InlineQuery, InlineQueryResultArticle, InputTextMessageContent

from modules.basket import collapse_basket_items, detect_basket_region, validate_basket_size
from modules.calculator import (
    build_basket_inline_result,
    build_compact_currency_result,
    build_compact_product_result,
    build_inline_result,
    build_short_basket_inline_result,
    build_product_inline_result,
    calculate,
    calculate_by_multiplier,
    calculate_product_total,
    calculate_total,
    calculate_total_by_multiplier,
    find_uah_rate_for_amount,
)
from modules.config import Settings
from modules.errors import (
    BotError,
    CurrencyDetectionError,
    ProductNotFoundError,
    UNKNOWN_QUERY_ERROR_MESSAGE,
    UnsupportedQueryError,
)
from modules.expression import build_math_inline_result, evaluate_math_expression
from modules.help_content import (
    HELP_ARTICLE_DESCRIPTION,
    HELP_ARTICLE_TITLE,
    HELP_MESSAGE_TEXT,
    is_help_query,
)
from modules.query_models import (
    BasketItemQuery,
    BasketQuery,
    CurrencyAmountQuery,
    FixedItemQuery,
    HelpQuery,
    MathExpressionQuery,
    ProductQuery,
)
from modules.query_parser import parse_supported_query, split_mixed_basket_parts
from modules.rates import RatesProvider


logger = logging.getLogger(__name__)


def build_inline_message_html(message_text: str) -> str:
    return html.escape(message_text)


def build_inline_article(
    title: str,
    message_text: str,
    description: str,
) -> InlineQueryResultArticle:
    return InlineQueryResultArticle(
        id=str(uuid4()),
        title=title,
        description=description,
        input_message_content=InputTextMessageContent(
            message_text=build_inline_message_html(message_text),
            parse_mode=ParseMode.HTML,
        ),
    )


def build_success_description(message_text: str) -> str:
    lines = message_text.splitlines()
    return lines[0] if lines else message_text


async def process_query(query_text: str, rates_provider: RatesProvider, settings: Settings) -> str:
    try:
        parsed_query = parse_supported_query(query_text)
    except UnsupportedQueryError as exc:
        if str(exc) == UNKNOWN_QUERY_ERROR_MESSAGE:
            logger.warning("unknown_query_detected query=%r", query_text)
        raise

    if isinstance(parsed_query, HelpQuery):
        logger.info("help_requested query=%r", query_text)
        return HELP_MESSAGE_TEXT

    if isinstance(parsed_query, BasketQuery):
        basket_parts = tuple(split_mixed_basket_parts(query_text))
        validate_basket_size(parsed_query.items, settings.max_basket_items)
        basket_region = detect_basket_region(parsed_query.items)
        collapsed_items = collapse_basket_items(parsed_query.items)
        lines: list[str] = []
        total = Decimal("0")
        for item_query in collapsed_items:
            line, item_total = await build_calculation_line(
                item_query,
                rates_provider,
                settings,
                compact=False,
            )
            lines.append(line)
            total += item_total
        if len(basket_parts) == 2 and len(collapsed_items) == 2:
            logger.info(
                "basket_calculated query=%r region=%s items=%s collapsed_items=%s summary=short total=%s",
                query_text,
                basket_region,
                len(parsed_query.items),
                len(collapsed_items),
                total,
            )
            return build_short_basket_inline_result(
                basket_parts,
                total,
                settings.decimal_places,
            )
        if len(basket_parts) == 2 and len(collapsed_items) == 1:
            logger.info(
                "basket_calculated query=%r region=%s items=%s collapsed_items=%s summary=collapsed_single total=%s",
                query_text,
                basket_region,
                len(parsed_query.items),
                len(collapsed_items),
                total,
            )
            return lines[0]

        compact_mode = len(collapsed_items) > settings.basket_compact_threshold
        if compact_mode:
            lines = []
            for item_query in collapsed_items:
                line, item_total = await build_calculation_line(
                    item_query,
                    rates_provider,
                    settings,
                    compact=True,
                )
                lines.append(line)
        logger.info(
            "basket_calculated query=%r region=%s items=%s collapsed_items=%s compact=%s total=%s",
            query_text,
            basket_region,
            len(parsed_query.items),
            len(collapsed_items),
            compact_mode,
            total,
        )
        return build_basket_inline_result(
            lines,
            total,
            settings.decimal_places,
            compact=compact_mode,
        )

    if isinstance(parsed_query, (FixedItemQuery, ProductQuery)):
        line, result = await build_calculation_line(parsed_query, rates_provider, settings)
        logger.info(
            "catalog_item_calculated query=%r result=%s",
            query_text,
            result,
        )
        return line

    if isinstance(parsed_query, MathExpressionQuery):
        expression, result = evaluate_math_expression(parsed_query.expression)
        logger.info(
            "math_calculated query=%r expression=%s result=%s",
            query_text,
            expression,
            result,
        )
        return build_math_inline_result(expression, result)

    if not isinstance(parsed_query, CurrencyAmountQuery):
        raise CurrencyDetectionError("Не удалось определить тип валюты")

    line, result = await build_calculation_line(parsed_query, rates_provider, settings)
    logger.info(
        "currency_calculated query=%r result=%s",
        query_text,
        result,
    )
    return line


async def build_calculation_line(
    parsed_query: BasketItemQuery | CurrencyAmountQuery | ProductQuery,
    rates_provider: RatesProvider,
    settings: Settings,
    compact: bool = False,
) -> tuple[str, Decimal]:
    result_currency = getattr(parsed_query, "context", None).result_currency if getattr(parsed_query, "context", None) else "USDT"

    if isinstance(parsed_query, FixedItemQuery):
        fixed_item = await rates_provider.get_fixed_item(parsed_query.code)
        if fixed_item is None:
            raise ProductNotFoundError("Товар не найден")
        if not fixed_item.enabled:
            raise ProductNotFoundError("Товар не найден")

        display_name = parsed_query.display_name or fixed_item.title
        unit_price = fixed_item.unit_price
        if result_currency == "RUB":
            if fixed_item.rub_price is None:
                raise BotError("Цена товара отсутствует")
            unit_price = fixed_item.rub_price
        result = calculate_product_total(
            unit_price,
            parsed_query.quantity,
            settings.decimal_places,
        )
        if compact:
            line = build_compact_product_result(
                display_name,
                result,
                settings.decimal_places,
                quantity=parsed_query.quantity,
            )
        else:
            line = build_product_inline_result(
                display_name,
                unit_price,
                result,
                settings.decimal_places,
                quantity=parsed_query.quantity,
            )
        return (line, result)

    if isinstance(parsed_query, ProductQuery):
        product = await rates_provider.get_product(parsed_query.code)
        if product is None or not product.enabled:
            raise ProductNotFoundError("Товар не найден")

        display_name = parsed_query.display_name or product.title
        unit_price = product.unit_price
        if result_currency == "RUB":
            if product.rub_price is None:
                raise BotError("Цена товара отсутствует")
            unit_price = product.rub_price
        result = calculate_product_total(
            unit_price,
            parsed_query.quantity,
            settings.decimal_places,
        )
        if compact:
            line = build_compact_product_result(
                display_name,
                result,
                settings.decimal_places,
                quantity=parsed_query.quantity,
            )
        else:
            line = build_product_inline_result(
                display_name,
                unit_price,
                result,
                settings.decimal_places,
                quantity=parsed_query.quantity,
            )
        return (line, result)

    if not isinstance(parsed_query, CurrencyAmountQuery):
        raise CurrencyDetectionError("Не удалось определить тип валюты")

    amount = parsed_query.amount
    currency_type = parsed_query.currency_type
    quantity = parsed_query.quantity

    if result_currency == "RUB":
        if currency_type == "TRY":
            rate = await rates_provider.get_try_rub_rate()
            operator = "*"
        elif currency_type == "UAH":
            uah_rub_rates = await rates_provider.get_uah_rub_rates()
            rate = find_uah_rate_for_amount(amount, uah_rub_rates)
            operator = "*"
        else:
            raise CurrencyDetectionError("Не удалось определить тип валюты")
    else:
        operator = "/"
        if currency_type == "TRY":
            rate = await rates_provider.get_try_rate()
        elif currency_type == "RUB":
            rate = await rates_provider.get_rub_rate()
        elif currency_type == "UAH":
            uah_rates = await rates_provider.get_uah_rates()
            rate = find_uah_rate_for_amount(amount, uah_rates)
        else:
            raise CurrencyDetectionError("Не удалось определить тип валюты")

    if operator == "*":
        if quantity > 1:
            result = calculate_total_by_multiplier(amount, rate, quantity, settings.decimal_places)
        else:
            result = calculate_by_multiplier(amount, rate, settings.decimal_places)
    else:
        if quantity > 1:
            result = calculate_total(amount, rate, quantity, settings.decimal_places)
        else:
            result = calculate(amount, rate, settings.decimal_places)
    if compact:
        line = build_compact_currency_result(
            result,
            amount,
            currency_type,
            settings.decimal_places,
            quantity=quantity,
        )
    else:
        line = build_inline_result(
            result,
            amount,
            rate,
            settings.decimal_places,
            quantity=quantity,
            operator=operator,
        )
    return (line, result)


async def handle_inline_query(
    inline_query: InlineQuery,
    settings: Settings,
    rates_provider: RatesProvider,
) -> None:
    started_at = time.perf_counter()
    query_id = inline_query.id
    user_id = inline_query.from_user.id if inline_query.from_user else "unknown"
    query_text = inline_query.query.strip()
    if not query_text:
        await inline_query.answer(
            results=[
                build_inline_article(
                    title="Введите сумму для расчета",
                    message_text=(
                        "Пример: 2300 грн, 1000 tl, 5000 руб, 2000 x3, del3tl x2, "
                        "del12 x2 + 500, del3tl x2 + 1000 tl, ua del12+ea12+1000, "
                        "tl del12+ea12+1000, ua rub del12+ea12+1000, "
                        "tl rub del12+ea12+1000 или 2+2"
                    ),
                    description=(
                        "Поддерживаются UAH, TRY, RUB, региональные товары, "
                        "корзины одного региона, префиксы ua/tl и ua rub/tl rub, "
                        "опт xN и математические выражения"
                    ),
                )
            ],
            cache_time=1,
            is_personal=True,
        )
        logger.info("inline_query_empty query_id=%s user_id=%s", query_id, user_id)
        return

    try:
        if is_help_query(query_text):
            article = build_inline_article(
                title=HELP_ARTICLE_TITLE,
                message_text=HELP_MESSAGE_TEXT,
                description=HELP_ARTICLE_DESCRIPTION,
            )
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            logger.info(
                "inline_query_help query_id=%s user_id=%s query=%r duration_ms=%s",
                query_id,
                user_id,
                query_text,
                duration_ms,
            )
            await inline_query.answer(results=[article], cache_time=1, is_personal=True)
            return

        message_text = await process_query(query_text, rates_provider, settings)
        article = build_inline_article(
            title=message_text,
            message_text=message_text,
            description=build_success_description(message_text),
        )
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        logger.info(
            "inline_query_ok query_id=%s user_id=%s query=%r duration_ms=%s",
            query_id,
            user_id,
            query_text,
            duration_ms,
        )
    except BotError as exc:
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        logger.warning(
            "inline_query_failed query_id=%s user_id=%s query=%r error=%s duration_ms=%s",
            query_id,
            user_id,
            query_text,
            exc,
            duration_ms,
        )
        article = build_inline_article(
            title=str(exc),
            message_text=str(exc),
            description="Исправьте запрос и попробуйте снова",
        )
    except Exception:
        duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
        logger.exception(
            "inline_query_unexpected_error query_id=%s user_id=%s query=%r duration_ms=%s",
            query_id,
            user_id,
            query_text,
            duration_ms,
        )
        article = build_inline_article(
            title="Внутренняя ошибка",
            message_text="Внутренняя ошибка",
            description="Попробуйте позже",
        )

    await inline_query.answer(results=[article], cache_time=1, is_personal=True)
