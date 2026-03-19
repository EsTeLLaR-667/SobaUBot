import re

from modules.errors import (
    AmountNotFoundError,
    CurrencyDetectionError,
    QuantityError,
    UNKNOWN_QUERY_ERROR_MESSAGE,
    UnsupportedQueryError,
)
from modules.expression import is_math_expression
from modules.fixed_items import parse_fixed_item_command
from modules.help_content import is_help_query
from modules.parsing import (
    detect_currency_type,
    ensure_valid_currency_query_format,
    parse_amount,
    parse_quantity,
)
from modules.products import parse_product_command
from modules.query_context import extract_query_context
from modules.query_models import (
    BasketItemQuery,
    BasketQuery,
    CurrencyAmountQuery,
    FixedItemQuery,
    HelpQuery,
    MathExpressionQuery,
    ProductQuery,
)


BASKET_QUANTITY_PATTERN = re.compile(r"[xх]\s*\d+\s*$", re.IGNORECASE)


def is_mixed_basket_query(text: str) -> bool:
    parts = split_mixed_basket_parts(text)
    if len(parts) < 2:
        return False

    # Контракт парсинга: корзина определяется только по верхнеуровневому "+" и
    # хотя бы одному явному маркеру элемента, чтобы "2 + 2" оставалось обычной математикой.
    return any(_has_explicit_basket_marker(part) for part in parts)


def split_mixed_basket_parts(text: str) -> list[str]:
    normalized = text.strip()
    if not normalized:
        return []
    if "+" not in normalized:
        return [normalized]
    return [part.strip() for part in normalized.split("+") if part.strip()]


def parse_supported_query(
    text: str,
) -> BasketQuery | CurrencyAmountQuery | FixedItemQuery | HelpQuery | MathExpressionQuery | ProductQuery:
    context, normalized_text = extract_query_context(text)

    if is_help_query(normalized_text):
        return HelpQuery(text=normalized_text.strip())

    fixed_item_command = parse_fixed_item_command(normalized_text)
    if fixed_item_command is not None:
        return FixedItemQuery(
            code=fixed_item_command.code,
            quantity=fixed_item_command.quantity,
            display_name=fixed_item_command.display_name,
            context=context,
        )

    product_command = parse_product_command(normalized_text, forced_region=context.region)
    if product_command is not None:
        return ProductQuery(
            code=product_command.code,
            quantity=product_command.quantity,
            display_name=product_command.display_name,
            context=context,
        )

    if is_mixed_basket_query(normalized_text):
        items = tuple(
            parse_basket_item_query(part, forced_region=context.region, context=context)
            for part in split_mixed_basket_parts(normalized_text)
        )
        return BasketQuery(items=items)

    if is_math_expression(normalized_text):
        return MathExpressionQuery(expression=normalized_text)

    try:
        return parse_currency_amount_query(
            normalized_text,
            forced_region=context.region,
            context=context,
        )
    except (AmountNotFoundError, CurrencyDetectionError) as exc:
        raise UnsupportedQueryError(UNKNOWN_QUERY_ERROR_MESSAGE) from exc


def parse_currency_amount_query(
    text: str,
    forced_region: str | None = None,
    context=None,
) -> CurrencyAmountQuery:
    ensure_valid_currency_query_format(text)
    amount = parse_amount(text)
    currency_type = detect_currency_type(text, forced_region=forced_region)
    quantity = parse_quantity(text)
    return CurrencyAmountQuery(
        amount=amount,
        currency_type=currency_type,
        quantity=quantity,
        context=context or extract_query_context(text)[0],
    )


def parse_basket_item_query(
    text: str,
    forced_region: str | None = None,
    context=None,
) -> BasketItemQuery:
    fixed_item_command = parse_fixed_item_command(text)
    if fixed_item_command is not None:
        return FixedItemQuery(
            code=fixed_item_command.code,
            quantity=fixed_item_command.quantity,
            display_name=fixed_item_command.display_name,
            context=context or extract_query_context(text)[0],
        )

    product_command = parse_product_command(text, forced_region=forced_region)
    if product_command is not None:
        return ProductQuery(
            code=product_command.code,
            quantity=product_command.quantity,
            display_name=product_command.display_name,
            context=context or extract_query_context(text)[0],
        )

    if is_math_expression(text):
        raise UnsupportedQueryError("Некорректный элемент корзины")

    try:
        return parse_currency_amount_query(text, forced_region=forced_region, context=context)
    except (AmountNotFoundError, CurrencyDetectionError, QuantityError, UnsupportedQueryError) as exc:
        raise UnsupportedQueryError("Некорректный элемент корзины") from exc


def _has_explicit_basket_marker(part: str) -> bool:
    if parse_product_command(part) is not None:
        return True

    if BASKET_QUANTITY_PATTERN.search(part.strip()):
        return True

    return bool(re.search(r"[A-Za-zА-Яа-я]", part))
