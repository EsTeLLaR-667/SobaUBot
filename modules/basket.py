from dataclasses import replace

from modules.errors import BasketLimitError, BasketRegionError
from modules.query_models import BasketItemQuery, CurrencyAmountQuery, FixedItemQuery, ProductQuery


def detect_basket_region(items: tuple[BasketItemQuery, ...]) -> str:
    regions = {region for item in items if (region := get_item_region(item)) != "GLOBAL"}
    if len(regions) <= 1:
        return next(iter(regions), "UA")

    raise BasketRegionError("Нельзя смешивать UA, TR и RUB в одной корзине")


def collapse_basket_items(items: tuple[BasketItemQuery, ...]) -> tuple[BasketItemQuery, ...]:
    collapsed_items: dict[tuple[str, str, str], BasketItemQuery] = {}

    for item in items:
        item_key = build_basket_item_key(item)
        existing_item = collapsed_items.get(item_key)
        if existing_item is None:
            collapsed_items[item_key] = item
            continue

        collapsed_items[item_key] = replace(
            existing_item,
            quantity=existing_item.quantity + item.quantity,
        )

    return tuple(collapsed_items.values())


def validate_basket_size(items: tuple[BasketItemQuery, ...], max_basket_items: int) -> None:
    if len(items) > max_basket_items:
        raise BasketLimitError(
            f"Слишком много элементов в корзине. Максимум: {max_basket_items}"
        )


def get_item_region(item: BasketItemQuery) -> str:
    if isinstance(item, FixedItemQuery):
        return "GLOBAL"

    if isinstance(item, ProductQuery):
        if item.context.region is not None:
            return item.context.region
        return "TR" if item.code.endswith("tl") else "UA"

    if isinstance(item, CurrencyAmountQuery):
        if item.context.region is not None:
            return item.context.region
        if item.currency_type == "TRY":
            return "TR"
        if item.currency_type == "RUB":
            return "RUB"
        return "UA"

    raise TypeError(f"Unsupported basket item type: {type(item)!r}")


def build_basket_item_key(item: BasketItemQuery) -> tuple[str, str, str]:
    result_currency = getattr(item, "context", None).result_currency if getattr(item, "context", None) else "USDT"

    if isinstance(item, FixedItemQuery):
        return ("fixed", item.code, f"{get_item_region(item)}:{result_currency}")

    if isinstance(item, ProductQuery):
        return ("product", item.code, f"{get_item_region(item)}:{result_currency}")

    if isinstance(item, CurrencyAmountQuery):
        return (
            "currency",
            f"{item.currency_type}:{item.amount}",
            f"{get_item_region(item)}:{result_currency}",
        )

    raise TypeError(f"Unsupported basket item type: {type(item)!r}")
