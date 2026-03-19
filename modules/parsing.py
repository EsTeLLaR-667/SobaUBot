import re
from decimal import Decimal, InvalidOperation

from modules.errors import (
    AmountNotFoundError,
    CurrencyDetectionError,
    QuantityError,
    UNKNOWN_QUERY_ERROR_MESSAGE,
    UnsupportedQueryError,
)


AMOUNT_PATTERN = re.compile(r"(\d+(?:[.,]\d+)?)")
QUANTITY_PATTERN = re.compile(r"[xх]\s*(\d+)\s*$", re.IGNORECASE)
TRY_MARKER_AFTER_AMOUNT_PATTERN = re.compile(
    r"^\s*(?:tl|try|лир(?:а|ы|у)?)\b",
    re.IGNORECASE,
)
UAH_MARKER_AFTER_AMOUNT_PATTERN = re.compile(
    r"^\s*(?:грн|uah)\b",
    re.IGNORECASE,
)
RUB_MARKER_AFTER_AMOUNT_PATTERN = re.compile(
    r"^\s*(?:₽|rub\b|руб(?:л(?:ь|я|ей)?)?\b)",
    re.IGNORECASE,
)
VALID_CURRENCY_QUERY_PATTERN = re.compile(
    r"""
    ^\s*
    \d+(?:[.,]\d+)?
    (?:\s*(?:грн|uah|tl|try|лир(?:а|ы|у)?|₽|rub|руб(?:л(?:ь|я|ей)?)?))?
    (?:\s*[xх]\s*\d+)?
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)


def parse_amount(text: str) -> Decimal:
    """Extracts the first numeric amount from the query text."""
    # Здесь парсится сумма: берем первое число из inline-запроса.
    match = AMOUNT_PATTERN.search(text)
    if not match:
        raise AmountNotFoundError("Не удалось определить сумму")

    raw_amount = match.group(1)
    try:
        return Decimal(raw_amount.replace(",", "."))
    except InvalidOperation as exc:
        raise AmountNotFoundError("Не удалось определить сумму") from exc


def detect_currency_type(text: str, forced_region: str | None = None) -> str:
    """Determines whether the amount should be treated as UAH, TRY or RUB."""
    normalized = text.lower()
    amount_match = AMOUNT_PATTERN.search(normalized)
    if not amount_match:
        raise CurrencyDetectionError("Не удалось определить тип валюты")

    explicit_currency_type = detect_explicit_currency_type(text)
    if forced_region == "UA":
        if explicit_currency_type in {"TRY", "RUB"}:
            raise CurrencyDetectionError("Некорректный регион в запросе")
        return "UAH"
    if forced_region == "TL":
        if explicit_currency_type in {"UAH", "RUB"}:
            raise CurrencyDetectionError("Некорректный регион в запросе")
        return "TRY"

    return explicit_currency_type or "UAH"


def parse_quantity(text: str) -> int:
    """Extracts optional quantity suffix like x3 or x 3."""
    match = QUANTITY_PATTERN.search(text.strip())
    if not match:
        return 1

    quantity = int(match.group(1))
    if quantity <= 0:
        raise QuantityError("Некорректное количество")

    return quantity


def ensure_valid_currency_query_format(text: str) -> None:
    normalized = text.strip()
    if VALID_CURRENCY_QUERY_PATTERN.fullmatch(normalized):
        return

    if AMOUNT_PATTERN.search(normalized):
        raise UnsupportedQueryError(UNKNOWN_QUERY_ERROR_MESSAGE)


def detect_explicit_currency_type(text: str) -> str | None:
    normalized = text.lower()
    amount_match = AMOUNT_PATTERN.search(normalized)
    if not amount_match:
        return None

    # Здесь определяется тип валюты: TRY считаем только по явному маркеру
    # сразу после суммы, чтобы не ловить `tl` внутри email, доменов и мусорного текста.
    tail_after_amount = normalized[amount_match.end():]
    if TRY_MARKER_AFTER_AMOUNT_PATTERN.match(tail_after_amount):
        return "TRY"
    if RUB_MARKER_AFTER_AMOUNT_PATTERN.match(tail_after_amount):
        return "RUB"
    if UAH_MARKER_AFTER_AMOUNT_PATTERN.match(tail_after_amount):
        return "UAH"

    return None
