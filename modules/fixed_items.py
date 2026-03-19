import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from modules.errors import QuantityError, SheetsDataError


FIXED_ITEM_QUANTITY_PATTERN = re.compile(r"^(.*?)\s*[xх]\s*(\d+)\s*$", re.IGNORECASE)

FIXED_ITEM_ALIASES = {
    "acc": "acc",
    "new": "acc",
}


@dataclass(frozen=True)
class FixedItemCommand:
    code: str
    quantity: int = 1
    display_name: str | None = None


@dataclass(frozen=True)
class FixedItemDefinition:
    code: str
    unit_price: Decimal
    title: str
    rub_price: Decimal | None = None
    enabled: bool = True


DEFAULT_FIXED_ITEM_DEFINITIONS = {
    "acc": FixedItemDefinition(
        code="acc",
        unit_price=Decimal("1"),
        title="acc",
        rub_price=Decimal("80"),
    ),
}

SUPPORTED_FIXED_ITEM_CODES = set(DEFAULT_FIXED_ITEM_DEFINITIONS)


def normalize_fixed_item_name(value: str) -> str:
    return " ".join(value.strip().lower().split())


def split_fixed_item_query(text: str) -> tuple[str, int]:
    normalized = text.strip()
    match = FIXED_ITEM_QUANTITY_PATTERN.fullmatch(normalized)
    if not match:
        return normalized, 1

    quantity = int(match.group(2))
    if quantity <= 0:
        raise QuantityError("Некорректное количество")

    return match.group(1).strip(), quantity


def resolve_fixed_item_alias(raw_name: str) -> Optional[str]:
    return FIXED_ITEM_ALIASES.get(normalize_fixed_item_name(raw_name))


def parse_fixed_item_command(text: str) -> Optional[FixedItemCommand]:
    direct_code = resolve_fixed_item_alias(text)
    display_name = text.strip()
    if direct_code is not None:
        return FixedItemCommand(code=direct_code, quantity=1, display_name=display_name)

    raw_name, quantity = split_fixed_item_query(text)
    canonical_code = resolve_fixed_item_alias(raw_name)
    if canonical_code is None:
        return None

    return FixedItemCommand(
        code=canonical_code,
        quantity=quantity,
        display_name=raw_name,
    )


def get_fixed_item_definition(code: str) -> Optional[FixedItemDefinition]:
    return DEFAULT_FIXED_ITEM_DEFINITIONS.get(code)


def get_default_fixed_item_definitions() -> dict[str, FixedItemDefinition]:
    return dict(DEFAULT_FIXED_ITEM_DEFINITIONS)


def get_fixed_items_from_sheets(rows: list[list[str]]) -> dict[str, FixedItemDefinition]:
    fixed_items: dict[str, FixedItemDefinition] = {}

    for row_index, row in enumerate(rows, start=2):
        if not any(cell.strip() for cell in row):
            continue

        raw_code = row[0].strip() if len(row) > 0 else ""
        try:
            price_value = row[1].strip() if len(row) > 1 else ""
            if len(row) > 3:
                rub_price_value = row[2].strip()
                enabled_value = row[3].strip() if len(row) > 3 else ""
            else:
                rub_price_value = ""
                enabled_value = row[2].strip() if len(row) > 2 else ""

            canonical_code = normalize_fixed_item_name(raw_code)
            if canonical_code not in SUPPORTED_FIXED_ITEM_CODES:
                raise SheetsDataError("Некорректная фиксированная доплата")

            unit_price = _parse_fixed_item_price(price_value)
            rub_price = _parse_optional_fixed_item_price(rub_price_value)
            enabled = _parse_enabled_flag(enabled_value)

            if canonical_code in fixed_items:
                raise SheetsDataError("Некорректная фиксированная доплата")

            template = DEFAULT_FIXED_ITEM_DEFINITIONS[canonical_code]
            fixed_items[canonical_code] = FixedItemDefinition(
                code=canonical_code,
                unit_price=unit_price,
                title=template.title,
                rub_price=rub_price if rub_price is not None else template.rub_price,
                enabled=enabled,
            )
        except SheetsDataError as exc:
            code_hint = raw_code or "<empty>"
            raise SheetsDataError(
                f"bot_fixed_items строка {row_index} ({code_hint}): {exc}"
            ) from exc

    if not fixed_items:
        raise SheetsDataError("Не удалось получить фиксированные доплаты")

    return fixed_items


def _parse_fixed_item_price(value: str) -> Decimal:
    normalized = re.sub(r"\s+", "", value).replace(",", ".").strip()
    if not normalized:
        raise SheetsDataError("Цена фиксированной доплаты отсутствует")

    try:
        unit_price = Decimal(normalized)
    except Exception as exc:
        raise SheetsDataError("Некорректная фиксированная доплата") from exc

    if unit_price <= 0:
        raise SheetsDataError("Некорректная фиксированная доплата")

    return unit_price


def _parse_optional_fixed_item_price(value: str) -> Decimal | None:
    normalized = re.sub(r"\s+", "", value).replace(",", ".").strip()
    if not normalized:
        return None

    try:
        unit_price = Decimal(normalized)
    except Exception as exc:
        raise SheetsDataError("Некорректная фиксированная доплата") from exc

    if unit_price <= 0:
        raise SheetsDataError("Некорректная фиксированная доплата")

    return unit_price


def _parse_enabled_flag(value: str) -> bool:
    normalized = value.strip().lower()
    if normalized in ("", "1", "true", "yes", "y", "on"):
        return True
    if normalized in ("0", "false", "no", "n", "off"):
        return False
    raise SheetsDataError("Некорректная фиксированная доплата")
