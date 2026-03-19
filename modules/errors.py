UNKNOWN_QUERY_ERROR_MESSAGE = "Не понял запрос, нажми help"


class BotError(Exception):
    """Base exception for user-friendly bot errors."""


class AmountNotFoundError(BotError):
    """Raised when the input does not contain a valid amount."""


class CurrencyDetectionError(BotError):
    """Raised when the input currency cannot be determined."""


class SheetsDataError(BotError):
    """Raised when rates cannot be loaded or validated."""


class ExpressionError(BotError):
    """Raised when a mathematical expression cannot be parsed or evaluated."""


class QuantityError(BotError):
    """Raised when the quantity suffix cannot be parsed or validated."""


class ProductNotFoundError(BotError):
    """Raised when a requested product is missing or disabled."""


class UnsupportedQueryError(BotError):
    """Raised when the query matches a future feature that is not implemented yet."""


class BasketRegionError(BotError):
    """Raised when basket items from different regions are mixed together."""


class BasketLimitError(BotError):
    """Raised when a basket contains too many elements."""
