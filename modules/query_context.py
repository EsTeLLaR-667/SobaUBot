from dataclasses import dataclass

from modules.errors import UnsupportedQueryError


SUPPORTED_REGION_PREFIXES = {
    "ua": "UA",
    "tl": "TL",
}


@dataclass(frozen=True)
class QueryContext:
    region: str | None = None
    result_currency: str = "USDT"


def extract_query_context(text: str) -> tuple[QueryContext, str]:
    normalized = text.strip()
    if not normalized:
        return QueryContext(), ""

    tokens = normalized.split()
    if not tokens:
        return QueryContext(), normalized

    region = SUPPORTED_REGION_PREFIXES.get(tokens[0].lower())
    if region is None:
        return QueryContext(), normalized

    consumed_tokens = 1
    result_currency = "USDT"
    if len(tokens) > 1 and tokens[1].lower() == "rub":
        result_currency = "RUB"
        consumed_tokens += 1

    remainder = " ".join(tokens[consumed_tokens:]).strip()
    if not remainder:
        raise UnsupportedQueryError("После префикса нужен запрос")

    return QueryContext(region=region, result_currency=result_currency), remainder
