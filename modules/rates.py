import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import List, Optional

from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from modules.config import Settings
from modules.errors import SheetsDataError
from modules.fixed_items import (
    FixedItemDefinition,
    get_default_fixed_item_definitions,
    get_fixed_items_from_sheets,
)
from modules.products import ProductDefinition, get_products_from_sheets


logger = logging.getLogger(__name__)


@dataclass
class UahRateRange:
    min_amount: Decimal
    max_amount: Optional[Decimal]
    rate: Decimal


@dataclass
class RatesSnapshot:
    uah_rates: List[UahRateRange]
    try_rate: Decimal
    loaded_at: float
    rub_rate: Optional[Decimal] = None
    uah_rub_rates: List[UahRateRange] = field(default_factory=list)
    try_rub_rate: Optional[Decimal] = None
    products: dict[str, ProductDefinition] = field(default_factory=dict)
    fixed_items: dict[str, FixedItemDefinition] = field(default_factory=get_default_fixed_item_definitions)


class RatesProvider:
    def __init__(self, service, settings: Settings, cache_ttl_seconds: int):
        self._service = service
        self._settings = settings
        self._cache_ttl_seconds = cache_ttl_seconds
        self._snapshot: Optional[RatesSnapshot] = None
        self._lock = asyncio.Lock()

    async def get_uah_rates(self) -> List[UahRateRange]:
        return (await self.refresh_now()).uah_rates

    async def get_try_rate(self) -> Decimal:
        return (await self.refresh_now()).try_rate

    async def get_rub_rate(self) -> Decimal:
        snapshot = await self.refresh_now()
        if snapshot.rub_rate is None:
            raise SheetsDataError("Не удалось получить курс")
        return snapshot.rub_rate

    async def get_uah_rub_rates(self) -> List[UahRateRange]:
        snapshot = await self.refresh_now()
        if not snapshot.uah_rub_rates:
            raise SheetsDataError("Не удалось получить курс")
        return snapshot.uah_rub_rates

    async def get_try_rub_rate(self) -> Decimal:
        snapshot = await self.refresh_now()
        if snapshot.try_rub_rate is None:
            raise SheetsDataError("Не удалось получить курс")
        return snapshot.try_rub_rate

    async def get_product(self, code: str) -> Optional[ProductDefinition]:
        return (await self.refresh_now()).products.get(code)

    async def get_fixed_item(self, code: str) -> Optional[FixedItemDefinition]:
        return (await self.refresh_now()).fixed_items.get(code)

    async def warmup(self) -> RatesSnapshot:
        return await self.refresh_now(force=True)

    async def refresh_now(self, force: bool = False) -> RatesSnapshot:
        if not force and self._snapshot and not self._is_expired(self._snapshot):
            return self._snapshot

        async with self._lock:
            if not force and self._snapshot and not self._is_expired(self._snapshot):
                return self._snapshot

            started_at = time.perf_counter()
            try:
                snapshot = await asyncio.to_thread(self._load_snapshot_from_sheets)
            except Exception:
                if self._snapshot is not None:
                    logger.warning(
                        "rates_refresh_fallback force=%s reason=refresh_failed",
                        force,
                    )
                    return self._snapshot
                raise

            self._snapshot = snapshot
            duration_ms = round((time.perf_counter() - started_at) * 1000, 2)
            logger.info(
                "rates_refresh_ok force=%s uah_ranges=%s try_rate=%s rub_rate=%s uah_rub_ranges=%s try_rub_rate=%s products=%s fixed_items=%s duration_ms=%s",
                force,
                len(snapshot.uah_rates),
                snapshot.try_rate,
                snapshot.rub_rate,
                len(snapshot.uah_rub_rates),
                snapshot.try_rub_rate,
                len(snapshot.products),
                len(snapshot.fixed_items),
                duration_ms,
            )
            return snapshot

    def _is_expired(self, snapshot: RatesSnapshot) -> bool:
        return time.monotonic() - snapshot.loaded_at >= self._cache_ttl_seconds

    def _load_snapshot_from_sheets(self) -> RatesSnapshot:
        requested_ranges = [self._settings.uah_rates_range, self._settings.try_rate_range]
        if self._settings.rub_rate_range:
            requested_ranges.append(self._settings.rub_rate_range)
        if self._settings.uah_rub_rates_range:
            requested_ranges.append(self._settings.uah_rub_rates_range)
        if self._settings.try_rub_rate_range:
            requested_ranges.append(self._settings.try_rub_rate_range)
        if self._settings.products_range:
            requested_ranges.append(self._settings.products_range)
        if self._settings.fixed_items_range:
            requested_ranges.append(self._settings.fixed_items_range)

        rows_by_range = get_sheet_ranges(
            self._service,
            self._settings.spreadsheet_id,
            requested_ranges,
        )
        uah_rates = get_uah_rates_from_sheets(rows_by_range[self._settings.uah_rates_range])
        try_rate = get_try_rate_from_sheets(rows_by_range[self._settings.try_rate_range])
        rub_rate = None
        if self._settings.rub_rate_range:
            rub_rate = get_rub_rate_from_sheets(rows_by_range[self._settings.rub_rate_range])
        uah_rub_rates: List[UahRateRange] = []
        if self._settings.uah_rub_rates_range:
            uah_rub_rates = get_uah_rates_from_sheets(
                rows_by_range[self._settings.uah_rub_rates_range]
            )
        try_rub_rate = None
        if self._settings.try_rub_rate_range:
            try_rub_rate = get_try_rate_from_sheets(
                rows_by_range[self._settings.try_rub_rate_range]
            )
        products = {}
        if self._settings.products_range:
            products = get_products_from_sheets(rows_by_range[self._settings.products_range])
        fixed_items = get_default_fixed_item_definitions()
        if self._settings.fixed_items_range:
            fixed_items = get_fixed_items_from_sheets(rows_by_range[self._settings.fixed_items_range])

        return RatesSnapshot(
            uah_rates=uah_rates,
            try_rate=try_rate,
            rub_rate=rub_rate,
            uah_rub_rates=uah_rub_rates,
            try_rub_rate=try_rub_rate,
            loaded_at=time.monotonic(),
            products=products,
            fixed_items=fixed_items,
        )


def get_background_refresh_interval(cache_ttl_seconds: int) -> int:
    return max(1, cache_ttl_seconds // 2)


async def run_rates_auto_refresh(
    rates_provider: RatesProvider,
    refresh_interval_seconds: int,
    stop_event: asyncio.Event,
) -> None:
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=refresh_interval_seconds)
            break
        except asyncio.TimeoutError:
            pass

        try:
            await rates_provider.refresh_now(force=True)
        except Exception:
            logger.exception("rates_refresh_background_failed")


def get_sheets_service(credentials_file: str):
    scopes = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
    credentials = Credentials.from_service_account_file(credentials_file, scopes=scopes)
    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def get_sheet_ranges(service, spreadsheet_id: str, ranges: List[str]) -> dict[str, list[list[str]]]:
    try:
        response = (
            service.spreadsheets()
            .values()
            .batchGet(spreadsheetId=spreadsheet_id, ranges=ranges)
            .execute()
        )
    except FileNotFoundError as exc:
        logger.exception("Google credentials file not found")
        raise SheetsDataError("Не удалось получить курс") from exc
    except HttpError as exc:
        logger.exception("Google Sheets API request failed")
        raise SheetsDataError("Не удалось получить курс") from exc
    except OSError as exc:
        logger.exception("Failed to initialize Google Sheets client")
        raise SheetsDataError("Не удалось получить курс") from exc

    value_ranges = response.get("valueRanges", [])
    rows_by_range = {sheet_range: [] for sheet_range in ranges}
    for requested_range, value_range in zip(ranges, value_ranges):
        rows_by_range[requested_range] = value_range.get("values", [])

    return rows_by_range


def _parse_decimal(value: str, error_message: str) -> Decimal:
    normalized = re.sub(r"\s+", "", value).replace(",", ".").strip()
    if not normalized:
        raise SheetsDataError(error_message)

    try:
        return Decimal(normalized)
    except InvalidOperation as exc:
        raise SheetsDataError(error_message) from exc


def get_uah_rates_from_sheets(rows: List[List[str]]) -> List[UahRateRange]:
    """Reads UAH amount ranges and rates from Google Sheets."""
    # Здесь бот читает данные из Google Sheets: в rows лежат строки листа bot_uah_rates.
    rates: List[UahRateRange] = []

    for row in rows:
        min_value = row[0].strip() if len(row) > 0 else ""
        max_value = row[1].strip() if len(row) > 1 else ""
        rate_value = row[2].strip() if len(row) > 2 else ""

        min_amount = _parse_decimal(min_value, "Некорректный курс")
        max_amount = _parse_decimal(max_value, "Некорректный курс") if max_value else None
        rate = _parse_decimal(rate_value, "Некорректный курс")

        if rate == 0:
            raise SheetsDataError("Деление на ноль")

        rates.append(UahRateRange(min_amount=min_amount, max_amount=max_amount, rate=rate))

    if not rates:
        logger.error("UAH rates sheet validation failed: no rows found")
        raise SheetsDataError("Не удалось получить курс")

    validate_uah_rates(rates)
    return rates


def get_try_rate_from_sheets(rows: List[List[str]]) -> Decimal:
    """Reads the TRY rate from Google Sheets."""
    # Здесь бот читает данные из Google Sheets: в rows лежат строки листа bot_try_rate.
    if not rows:
        logger.error("TRY rate sheet validation failed: no rows found")
        raise SheetsDataError("Не удалось получить курс")

    found_try_rates: List[Decimal] = []
    for row in rows:
        currency = row[0].strip().upper() if len(row) > 0 else ""
        rate_value = row[1].strip() if len(row) > 1 else ""

        if currency != "TRY":
            continue
        if not rate_value:
            logger.error("TRY rate sheet validation failed: TRY row has empty rate")
            raise SheetsDataError("Курс отсутствует")

        rate = _parse_decimal(rate_value, "Некорректный курс")
        if rate == 0:
            logger.error("TRY rate sheet validation failed: TRY rate is zero")
            raise SheetsDataError("Деление на ноль")
        found_try_rates.append(rate)

    if not found_try_rates:
        logger.error("TRY rate sheet validation failed: TRY row not found")
        raise SheetsDataError("Не удалось получить курс")

    if len(found_try_rates) > 1:
        logger.error("TRY rate sheet validation failed: multiple TRY rows found")
        raise SheetsDataError("Некорректный курс")

    return found_try_rates[0]


def get_rub_rate_from_sheets(rows: List[List[str]]) -> Decimal:
    """Reads the RUB rate from Google Sheets."""
    if not rows:
        logger.error("RUB rate sheet validation failed: no rows found")
        raise SheetsDataError("Не удалось получить курс")

    found_rub_rates: List[Decimal] = []
    for row in rows:
        currency = row[0].strip().upper() if len(row) > 0 else ""
        rate_value = row[1].strip() if len(row) > 1 else ""

        if currency != "RUB":
            continue
        if not rate_value:
            logger.error("RUB rate sheet validation failed: RUB row has empty rate")
            raise SheetsDataError("Курс отсутствует")

        rate = _parse_decimal(rate_value, "Некорректный курс")
        if rate == 0:
            logger.error("RUB rate sheet validation failed: RUB rate is zero")
            raise SheetsDataError("Деление на ноль")
        found_rub_rates.append(rate)

    if not found_rub_rates:
        logger.error("RUB rate sheet validation failed: RUB row not found")
        raise SheetsDataError("Не удалось получить курс")

    if len(found_rub_rates) > 1:
        logger.error("RUB rate sheet validation failed: multiple RUB rows found")
        raise SheetsDataError("Некорректный курс")

    return found_rub_rates[0]


def validate_uah_rates(rates: List[UahRateRange]) -> None:
    open_ended_count = 0
    previous_rate: Optional[UahRateRange] = None

    for current_rate in rates:
        if current_rate.rate <= 0:
            logger.error("UAH rates sheet validation failed: non-positive rate detected")
            raise SheetsDataError("Некорректный курс")

        if current_rate.max_amount is not None and current_rate.min_amount > current_rate.max_amount:
            logger.error(
                "UAH rates sheet validation failed: min_amount > max_amount for range %s-%s",
                current_rate.min_amount,
                current_rate.max_amount,
            )
            raise SheetsDataError("Некорректный курс")

        if current_rate.max_amount is None:
            open_ended_count += 1

        if previous_rate is not None:
            if previous_rate.max_amount is None:
                logger.error("UAH rates sheet validation failed: open-ended range is not the last row")
                raise SheetsDataError("Некорректный курс")

            if current_rate.min_amount <= previous_rate.max_amount:
                logger.error(
                    "UAH rates sheet validation failed: overlapping ranges %s-%s and %s-%s",
                    previous_rate.min_amount,
                    previous_rate.max_amount,
                    current_rate.min_amount,
                    current_rate.max_amount,
                )
                raise SheetsDataError("Некорректный курс")

        previous_rate = current_rate

    if open_ended_count > 1:
        logger.error("UAH rates sheet validation failed: more than one open-ended range found")
        raise SheetsDataError("Некорректный курс")
