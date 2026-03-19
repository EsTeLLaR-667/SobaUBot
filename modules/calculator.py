from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

from modules.errors import SheetsDataError
from modules.rates import UahRateRange


def find_uah_rate_for_amount(amount: Decimal, rates: List[UahRateRange]) -> Decimal:
    """Finds the matching UAH rate based on the amount range."""
    # Здесь выбирается нужный курс: ищем диапазон, в который попала сумма в гривнах.
    for rate_range in rates:
        if amount < rate_range.min_amount:
            continue
        if rate_range.max_amount is None or amount <= rate_range.max_amount:
            return rate_range.rate

    raise SheetsDataError("Не найден подходящий диапазон курса")


def calculate(amount: Decimal, rate: Decimal, decimal_places: int) -> Decimal:
    """Calculates the USDT result from amount and rate."""
    if rate == 0:
        raise SheetsDataError("Деление на ноль")

    # Здесь считается результат: делим сумму на выбранный курс.
    result = amount / rate
    quantum = Decimal("1").scaleb(-decimal_places)
    return result.quantize(quantum, rounding=ROUND_HALF_UP)


def calculate_total(amount: Decimal, rate: Decimal, quantity: int, decimal_places: int) -> Decimal:
    """Calculates the total USDT result for multiple identical items."""
    if rate == 0:
        raise SheetsDataError("Деление на ноль")

    if quantity <= 0:
        raise SheetsDataError("Некорректное количество")

    # Здесь считается результат для опта: делим цену одной позиции на курс и умножаем на количество.
    total_result = (amount / rate) * Decimal(quantity)
    quantum = Decimal("1").scaleb(-decimal_places)
    return total_result.quantize(quantum, rounding=ROUND_HALF_UP)


def calculate_by_multiplier(amount: Decimal, rate: Decimal, decimal_places: int) -> Decimal:
    if rate == 0:
        raise SheetsDataError("Деление на ноль")

    result = amount * rate
    quantum = Decimal("1").scaleb(-decimal_places)
    return result.quantize(quantum, rounding=ROUND_HALF_UP)


def calculate_total_by_multiplier(
    amount: Decimal,
    rate: Decimal,
    quantity: int,
    decimal_places: int,
) -> Decimal:
    if rate == 0:
        raise SheetsDataError("Деление на ноль")

    if quantity <= 0:
        raise SheetsDataError("Некорректное количество")

    total_result = (amount * rate) * Decimal(quantity)
    quantum = Decimal("1").scaleb(-decimal_places)
    return total_result.quantize(quantum, rounding=ROUND_HALF_UP)


def calculate_product_total(unit_price: Decimal, quantity: int, decimal_places: int) -> Decimal:
    """Calculates the total static price for product commands."""
    if quantity <= 0:
        raise SheetsDataError("Некорректное количество")

    total_result = unit_price * Decimal(quantity)
    quantum = Decimal("1").scaleb(-decimal_places)
    return total_result.quantize(quantum, rounding=ROUND_HALF_UP)


def format_decimal(value: Decimal, decimal_places: Optional[int] = None) -> str:
    if decimal_places is None:
        normalized = value.normalize()
        text = format(normalized, "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return text or "0"

    return f"{value:.{decimal_places}f}"


def build_inline_result(
    result: Decimal,
    amount: Decimal,
    rate: Decimal,
    decimal_places: int,
    quantity: int = 1,
    operator: str = "/",
) -> str:
    """Builds the final inline response."""
    # Здесь формируется inline-ответ: строка с формулой и итогом.
    result_text = format_decimal(result, decimal_places)
    amount_text = format_decimal(amount)
    rate_text = format_decimal(rate)
    formula = f"{amount_text}{operator}{rate_text}"
    if quantity > 1:
        formula = f"{formula}*{quantity}"
    return f"{formula} = {result_text}"


def build_compact_currency_result(
    result: Decimal,
    amount: Decimal,
    currency_type: str,
    decimal_places: int,
    quantity: int = 1,
) -> str:
    result_text = format_decimal(result, decimal_places)
    amount_text = format_decimal(amount)
    if currency_type == "TRY":
        currency_label = "tl"
    elif currency_type == "RUB":
        currency_label = "руб"
    else:
        currency_label = "грн"
    formula = f"{amount_text} {currency_label}"
    if quantity > 1:
        formula = f"{formula} x{quantity}"
    return f"{formula} = {result_text}"


def build_product_inline_result(
    title: str,
    unit_price: Decimal,
    result: Decimal,
    decimal_places: int,
    quantity: int = 1,
) -> str:
    result_text = format_decimal(result, decimal_places)
    unit_price_text = format_decimal(unit_price)
    if quantity <= 1:
        return f"{title} = {result_text}"
    return f"{title}: {unit_price_text}*{quantity} = {result_text}"


def build_compact_product_result(
    title: str,
    result: Decimal,
    decimal_places: int,
    quantity: int = 1,
) -> str:
    result_text = format_decimal(result, decimal_places)
    if quantity <= 1:
        return f"{title} = {result_text}"
    return f"{title} x{quantity} = {result_text}"


def build_short_basket_inline_result(
    parts: tuple[str, ...],
    total: Decimal,
    decimal_places: int,
) -> str:
    total_text = format_decimal(total, decimal_places)
    normalized_parts = [part.strip() for part in parts if part.strip()]
    return f"{' + '.join(normalized_parts)} = {total_text}"


def build_basket_inline_result(
    lines: list[str],
    total: Decimal,
    decimal_places: int,
    compact: bool = False,
) -> str:
    total_text = format_decimal(total, decimal_places)
    footer = f"Итого = {total_text}"
    if compact:
        footer = f"Итого ({len(lines)} поз.) = {total_text}"
    return "\n".join([*lines, footer])
