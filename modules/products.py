import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from modules.errors import QuantityError, SheetsDataError, UnsupportedQueryError


PRODUCT_QUANTITY_PATTERN = re.compile(r"^(.*?)\s*[xх]\s*(\d+)\s*$", re.IGNORECASE)
PRODUCT_CODE_BODY_PATTERN = re.compile(r"^([a-z]+)(\d+)(m?)(tl)?$")

PRODUCT_PREFIX_ALIASES = {
    "del": {"del", "deluxe"},
    "ex": {"ex", "extra"},
    "ess": {"ess", "essential"},
    "ea": {"ea"},
}

PRODUCT_ALLOWED_DURATIONS = {
    "del": {1, 3, 12},
    "ex": {1, 3, 12},
    "ess": {1, 3, 12},
    "ea": {1, 12},
}

@dataclass(frozen=True)
class ProductCommand:
    code: str
    quantity: int = 1
    display_name: str | None = None


@dataclass(frozen=True)
class ProductDefinition:
    code: str
    unit_price: Decimal
    title: str
    rub_price: Decimal | None = None
    enabled: bool = True


class ProductCatalog:
    async def get_product(self, code: str) -> Optional[ProductDefinition]:
        raise NotImplementedError


def normalize_product_code(code: str) -> str:
    normalized = code.strip().lower().replace("м", "m")
    return re.sub(r"[\s_-]+", "", normalized)


def resolve_product_code_alias(raw_code: str) -> Optional[str]:
    normalized = normalize_product_code(raw_code)
    match = PRODUCT_CODE_BODY_PATTERN.fullmatch(normalized)
    if not match:
        return None

    raw_prefix, raw_duration, month_suffix, region_suffix = match.groups()
    duration = int(raw_duration)
    if month_suffix not in ("", "m"):
        return None

    canonical_prefix = None
    for prefix, aliases in PRODUCT_PREFIX_ALIASES.items():
        if raw_prefix in aliases:
            canonical_prefix = prefix
            break

    if canonical_prefix is None:
        return None

    if duration not in PRODUCT_ALLOWED_DURATIONS[canonical_prefix]:
        return None

    # Суффикс tl в товарном коде означает отдельный турецкий прайс, а не валютный запрос.
    return f"{canonical_prefix}{duration}{region_suffix or ''}"


def split_product_query(text: str) -> tuple[str, int]:
    normalized = text.strip()
    match = PRODUCT_QUANTITY_PATTERN.fullmatch(normalized)
    if not match:
        return normalized, 1

    quantity = int(match.group(2))
    if quantity <= 0:
        raise QuantityError("Некорректное количество")

    return match.group(1).strip(), quantity


def parse_product_command(
    text: str,
    forced_region: str | None = None,
) -> Optional[ProductCommand]:
    display_name = text.strip()
    direct_code = _apply_region_context(resolve_product_code_alias(text), forced_region)
    if direct_code is not None:
        return ProductCommand(code=direct_code, quantity=1, display_name=display_name)

    raw_code, quantity = split_product_query(text)
    canonical_code = _apply_region_context(resolve_product_code_alias(raw_code), forced_region)
    if canonical_code is None:
        return None

    return ProductCommand(
        code=canonical_code,
        quantity=quantity,
        display_name=raw_code,
    )


def get_products_from_sheets(rows: list[list[str]]) -> dict[str, ProductDefinition]:
    products: dict[str, ProductDefinition] = {}

    # Здесь бот читает данные из Google Sheets: в rows лежат строки листа bot_products.
    for row_index, row in enumerate(rows, start=2):
        if not any(cell.strip() for cell in row):
            continue

        raw_code = row[0].strip() if len(row) > 0 else ""
        try:
            price_value = row[1].strip() if len(row) > 1 else ""
            if len(row) > 4:
                rub_price_value = row[2].strip()
                title = row[3].strip() if len(row) > 3 else ""
                enabled_value = row[4].strip() if len(row) > 4 else ""
            else:
                rub_price_value = ""
                title = row[2].strip() if len(row) > 2 else ""
                enabled_value = row[3].strip() if len(row) > 3 else ""

            if not raw_code:
                raise SheetsDataError("Некорректный товар")

            canonical_code = resolve_product_code_alias(raw_code)
            if canonical_code is None:
                raise SheetsDataError("Некорректный товар")

            unit_price = _parse_product_price(price_value)
            rub_price = _parse_optional_product_price(rub_price_value)
            enabled = _parse_enabled_flag(enabled_value)
            product_title = title or canonical_code.upper()

            if canonical_code in products:
                raise SheetsDataError("Некорректный товар")

            products[canonical_code] = ProductDefinition(
                code=canonical_code,
                unit_price=unit_price,
                rub_price=rub_price,
                title=product_title,
                enabled=enabled,
            )
        except SheetsDataError as exc:
            code_hint = raw_code or "<empty>"
            raise SheetsDataError(
                f"bot_products строка {row_index} ({code_hint}): {exc}"
            ) from exc

    return products


def _apply_region_context(code: Optional[str], forced_region: str | None) -> Optional[str]:
    if code is None or forced_region is None:
        return code

    if forced_region == "TL":
        return code if code.endswith("tl") else f"{code}tl"

    if forced_region == "UA":
        if code.endswith("tl"):
            raise UnsupportedQueryError("Некорректный регион в запросе")
        return code

    return code


def _parse_product_price(value: str) -> Decimal:
    normalized = re.sub(r"\s+", "", value).replace(",", ".").strip()
    if not normalized:
        raise SheetsDataError("Цена товара отсутствует")

    try:
        unit_price = Decimal(normalized)
    except Exception as exc:
        raise SheetsDataError("Некорректная цена товара") from exc

    if unit_price <= 0:
        raise SheetsDataError("Некорректная цена товара")

    return unit_price


def _parse_optional_product_price(value: str) -> Decimal | None:
    normalized = re.sub(r"\s+", "", value).replace(",", ".").strip()
    if not normalized:
        return None

    try:
        unit_price = Decimal(normalized)
    except Exception as exc:
        raise SheetsDataError("Некорректная цена товара") from exc

    if unit_price <= 0:
        raise SheetsDataError("Некорректная цена товара")

    return unit_price


def _parse_enabled_flag(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in ("", "1", "true", "yes", "y", "on"):
        return True
    if normalized in ("0", "false", "no", "n", "off"):
        return False
    raise SheetsDataError("Некорректный флаг enabled")
