from dataclasses import dataclass
from decimal import Decimal
from typing import Union

from modules.query_context import QueryContext


@dataclass(frozen=True)
class CurrencyAmountQuery:
    amount: Decimal
    currency_type: str
    quantity: int = 1
    context: QueryContext = QueryContext()


@dataclass(frozen=True)
class MathExpressionQuery:
    expression: str


@dataclass(frozen=True)
class HelpQuery:
    text: str


@dataclass(frozen=True)
class FixedItemQuery:
    code: str
    quantity: int = 1
    display_name: str | None = None
    context: QueryContext = QueryContext()


@dataclass(frozen=True)
class ProductQuery:
    code: str
    quantity: int = 1
    display_name: str | None = None
    context: QueryContext = QueryContext()


BasketItemQuery = Union[CurrencyAmountQuery, FixedItemQuery, ProductQuery]


@dataclass(frozen=True)
class BasketQuery:
    items: tuple[BasketItemQuery, ...]
