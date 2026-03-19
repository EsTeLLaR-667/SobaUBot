import asyncio
import time
import unittest
from decimal import Decimal

from modules.basket import collapse_basket_items, detect_basket_region, validate_basket_size
from modules.calculator import (
    build_basket_inline_result,
    build_compact_currency_result,
    build_compact_product_result,
    build_inline_result,
    build_short_basket_inline_result,
    calculate,
    calculate_by_multiplier,
    calculate_total,
    calculate_total_by_multiplier,
    find_uah_rate_for_amount,
)
from modules.config import Settings, build_webhook_url, normalize_webhook_path
from modules.errors import (
    AmountNotFoundError,
    BasketLimitError,
    BasketRegionError,
    CurrencyDetectionError,
    ExpressionError,
    QuantityError,
    SheetsDataError,
    UNKNOWN_QUERY_ERROR_MESSAGE,
    UnsupportedQueryError,
)
from modules.expression import build_math_inline_result, evaluate_math_expression, is_math_expression
from modules.fixed_items import (
    get_fixed_item_definition,
    get_fixed_items_from_sheets,
    parse_fixed_item_command,
    resolve_fixed_item_alias,
)
from modules.help_content import HELP_MESSAGE_TEXT, is_help_query
from modules.parsing import (
    detect_currency_type,
    ensure_valid_currency_query_format,
    parse_amount,
    parse_quantity,
)
from modules.products import (
    ProductDefinition,
    get_products_from_sheets,
    normalize_product_code,
    parse_product_command,
    resolve_product_code_alias,
)
from modules.query_context import QueryContext, extract_query_context
from modules.query_models import BasketQuery, CurrencyAmountQuery, FixedItemQuery, HelpQuery, MathExpressionQuery, ProductQuery
from modules.query_parser import is_mixed_basket_query, parse_supported_query
from modules.rates import (
    RatesProvider,
    RatesSnapshot,
    UahRateRange,
    get_background_refresh_interval,
    get_rub_rate_from_sheets,
    get_try_rate_from_sheets,
    get_uah_rates_from_sheets,
    run_rates_auto_refresh,
)
from modules.telegram import process_query


class ParseAmountTests(unittest.TestCase):
    def test_parse_integer_amount(self) -> None:
        self.assertEqual(parse_amount("2500"), Decimal("2500"))

    def test_parse_decimal_amount_with_dot(self) -> None:
        self.assertEqual(parse_amount("2500.5"), Decimal("2500.5"))

    def test_parse_decimal_amount_with_comma(self) -> None:
        self.assertEqual(parse_amount("2500,5"), Decimal("2500.5"))

    def test_parse_first_number_from_text(self) -> None:
        self.assertEqual(parse_amount("uah 2300 грн"), Decimal("2300"))

    def test_raise_when_amount_not_found(self) -> None:
        with self.assertRaises(AmountNotFoundError):
            parse_amount("без суммы")


class ConfigHelpersTests(unittest.TestCase):
    def test_normalize_webhook_path_adds_leading_slash(self) -> None:
        self.assertEqual(normalize_webhook_path("telegram/webhook"), "/telegram/webhook")

    def test_normalize_webhook_path_keeps_leading_slash(self) -> None:
        self.assertEqual(normalize_webhook_path("/telegram/webhook"), "/telegram/webhook")

    def test_build_webhook_url_trims_base_url_slash(self) -> None:
        self.assertEqual(
            build_webhook_url("https://example.com/", "/telegram/webhook"),
            "https://example.com/telegram/webhook",
        )


class DetectCurrencyTypeTests(unittest.TestCase):
    def test_detect_try_by_tl_marker(self) -> None:
        self.assertEqual(detect_currency_type("1000 tl"), "TRY")

    def test_detect_try_by_try_marker(self) -> None:
        self.assertEqual(detect_currency_type("1000try"), "TRY")

    def test_detect_try_by_cyrillic_marker(self) -> None:
        self.assertEqual(detect_currency_type("1000 лир"), "TRY")

    def test_detect_rub_by_rub_marker(self) -> None:
        self.assertEqual(detect_currency_type("5000 rub"), "RUB")

    def test_detect_rub_by_cyrillic_marker(self) -> None:
        self.assertEqual(detect_currency_type("5000 руб"), "RUB")

    def test_detect_rub_by_symbol_marker(self) -> None:
        self.assertEqual(detect_currency_type("5000₽"), "RUB")

    def test_detect_uah_by_default(self) -> None:
        self.assertEqual(detect_currency_type("2300"), "UAH")

    def test_do_not_detect_try_by_tl_inside_email_domain(self) -> None:
        self.assertEqual(detect_currency_type("3000 user@outlook.com"), "UAH")

    def test_do_not_detect_try_by_tl_inside_regular_word(self) -> None:
        self.assertEqual(detect_currency_type("3000 bottle"), "UAH")

    def test_raise_when_currency_cannot_be_detected(self) -> None:
        with self.assertRaises(CurrencyDetectionError):
            detect_currency_type("без числа и валюты")

    def test_force_ua_region_to_uah(self) -> None:
        self.assertEqual(detect_currency_type("1000", forced_region="UA"), "UAH")

    def test_force_tl_region_to_try(self) -> None:
        self.assertEqual(detect_currency_type("1000", forced_region="TL"), "TRY")

    def test_raise_when_ua_prefix_conflicts_with_try_marker(self) -> None:
        with self.assertRaises(CurrencyDetectionError):
            detect_currency_type("1000 tl", forced_region="UA")


class ParseQuantityTests(unittest.TestCase):
    def test_parse_quantity_defaults_to_one(self) -> None:
        self.assertEqual(parse_quantity("2300 грн"), 1)

    def test_parse_quantity_with_compact_suffix(self) -> None:
        self.assertEqual(parse_quantity("2000x3"), 3)

    def test_parse_quantity_with_spaced_suffix(self) -> None:
        self.assertEqual(parse_quantity("1000 tl x 5"), 5)

    def test_raise_when_quantity_is_zero(self) -> None:
        with self.assertRaises(QuantityError):
            parse_quantity("2000 x0")


class CurrencyQueryValidationTests(unittest.TestCase):
    def test_allow_valid_plain_uah_query(self) -> None:
        ensure_valid_currency_query_format("2300")

    def test_allow_valid_try_query_with_quantity(self) -> None:
        ensure_valid_currency_query_format("1000 tl x5")

    def test_allow_valid_rub_query_with_quantity(self) -> None:
        ensure_valid_currency_query_format("5000 руб x2")

    def test_raise_for_email_like_tail_after_amount(self) -> None:
        with self.assertRaises(UnsupportedQueryError):
            ensure_valid_currency_query_format("3000 user@outlook.com")

    def test_raise_for_regular_word_tail_after_amount(self) -> None:
        with self.assertRaises(UnsupportedQueryError):
            ensure_valid_currency_query_format("3000 bottle")


class FindUahRateForAmountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.rates = [
            UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
            UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
            UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
            UahRateRange(Decimal("2001"), None, Decimal("41.00")),
        ]

    def test_find_rate_in_middle_range(self) -> None:
        rate = find_uah_rate_for_amount(Decimal("800"), self.rates)
        self.assertEqual(rate, Decimal("40.00"))

    def test_find_rate_on_upper_boundary(self) -> None:
        rate = find_uah_rate_for_amount(Decimal("2000"), self.rates)
        self.assertEqual(rate, Decimal("40.50"))

    def test_find_rate_in_open_ended_range(self) -> None:
        rate = find_uah_rate_for_amount(Decimal("2300"), self.rates)
        self.assertEqual(rate, Decimal("41.00"))

    def test_raise_when_no_matching_range(self) -> None:
        with self.assertRaises(SheetsDataError):
            find_uah_rate_for_amount(Decimal("50"), self.rates)


class CalculateTests(unittest.TestCase):
    def test_calculate_with_rounding(self) -> None:
        result = calculate(Decimal("2000"), Decimal("40.5"), 2)
        self.assertEqual(result, Decimal("49.38"))

    def test_raise_on_division_by_zero(self) -> None:
        with self.assertRaises(SheetsDataError):
            calculate(Decimal("1000"), Decimal("0"), 2)

    def test_calculate_total_with_quantity(self) -> None:
        result = calculate_total(Decimal("2000"), Decimal("40.5"), 3, 2)
        self.assertEqual(result, Decimal("148.15"))

    def test_calculate_by_multiplier_with_rounding(self) -> None:
        result = calculate_by_multiplier(Decimal("1000"), Decimal("2.23"), 2)
        self.assertEqual(result, Decimal("2230.00"))

    def test_calculate_total_by_multiplier_with_quantity(self) -> None:
        result = calculate_total_by_multiplier(Decimal("1000"), Decimal("2.23"), 3, 2)
        self.assertEqual(result, Decimal("6690.00"))


class BuildInlineResultTests(unittest.TestCase):
    def test_build_inline_result_formats_message(self) -> None:
        message = build_inline_result(
            result=Decimal("49.38"),
            amount=Decimal("2000"),
            rate=Decimal("40.5"),
            decimal_places=2,
        )
        self.assertEqual(message, "2000/40.5 = 49.38")

    def test_build_inline_result_keeps_decimal_precision(self) -> None:
        message = build_inline_result(
            result=Decimal("25.32"),
            amount=Decimal("1000"),
            rate=Decimal("39.50"),
            decimal_places=2,
        )
        self.assertEqual(message, "1000/39.5 = 25.32")

    def test_build_inline_result_with_quantity(self) -> None:
        message = build_inline_result(
            result=Decimal("148.15"),
            amount=Decimal("2000"),
            rate=Decimal("40.5"),
            decimal_places=2,
            quantity=3,
        )
        self.assertEqual(message, "2000/40.5*3 = 148.15")

    def test_build_inline_result_with_multiplier_operator(self) -> None:
        message = build_inline_result(
            result=Decimal("2230.00"),
            amount=Decimal("1000"),
            rate=Decimal("2.23"),
            decimal_places=2,
            operator="*",
        )
        self.assertEqual(message, "1000*2.23 = 2230.00")

    def test_build_basket_inline_result(self) -> None:
        message = build_basket_inline_result(
            lines=["Deluxe 12m: 49.5*2 = 99.00", "2000/40.5*3 = 148.15"],
            total=Decimal("247.15"),
            decimal_places=2,
        )
        self.assertEqual(
            message,
            "Deluxe 12m: 49.5*2 = 99.00\n2000/40.5*3 = 148.15\nИтого = 247.15",
        )

    def test_build_basket_inline_result_in_compact_mode(self) -> None:
        message = build_basket_inline_result(
            lines=["Deluxe 12m x2 = 99.00", "2000 грн x3 = 148.15"],
            total=Decimal("247.15"),
            decimal_places=2,
            compact=True,
        )

        self.assertEqual(
            message,
            "Deluxe 12m x2 = 99.00\n2000 грн x3 = 148.15\nИтого (2 поз.) = 247.15",
        )

    def test_build_compact_currency_result(self) -> None:
        message = build_compact_currency_result(
            result=Decimal("148.15"),
            amount=Decimal("2000"),
            currency_type="UAH",
            decimal_places=2,
            quantity=3,
        )

        self.assertEqual(message, "2000 грн x3 = 148.15")

    def test_build_compact_currency_result_for_rub(self) -> None:
        message = build_compact_currency_result(
            result=Decimal("100.00"),
            amount=Decimal("5000"),
            currency_type="RUB",
            decimal_places=2,
            quantity=2,
        )

        self.assertEqual(message, "5000 руб x2 = 100.00")

    def test_build_compact_product_result(self) -> None:
        message = build_compact_product_result(
            title="Deluxe 12m",
            result=Decimal("148.50"),
            decimal_places=2,
            quantity=3,
        )

        self.assertEqual(message, "Deluxe 12m x3 = 148.50")

    def test_build_short_basket_inline_result(self) -> None:
        message = build_short_basket_inline_result(
            parts=("del12 x2", "500"),
            total=Decimal("111.66"),
            decimal_places=2,
        )

        self.assertEqual(message, "del12 x2 + 500 = 111.66")


class ExpressionTests(unittest.TestCase):
    def test_detect_math_expression(self) -> None:
        self.assertTrue(is_math_expression("2+2"))

    def test_detect_math_expression_with_parentheses(self) -> None:
        self.assertTrue(is_math_expression("(2+3)*4"))

    def test_plain_number_is_not_math_expression(self) -> None:
        self.assertFalse(is_math_expression("2300"))

    def test_currency_query_is_not_math_expression(self) -> None:
        self.assertFalse(is_math_expression("1000 tl"))

    def test_evaluate_simple_expression(self) -> None:
        expression, result = evaluate_math_expression("2+2")
        self.assertEqual(expression, "2+2")
        self.assertEqual(result, Decimal("4.00000000"))

    def test_evaluate_expression_with_parentheses(self) -> None:
        expression, result = evaluate_math_expression("(2+3)*4")
        self.assertEqual(expression, "(2+3)*4")
        self.assertEqual(result, Decimal("20.00000000"))

    def test_evaluate_expression_with_division(self) -> None:
        expression, result = evaluate_math_expression("2000/40.5")
        self.assertEqual(expression, "2000/40.5")
        self.assertEqual(result, Decimal("49.38271605"))

    def test_build_math_inline_result(self) -> None:
        message = build_math_inline_result("2+2", Decimal("4.00000000"))
        self.assertEqual(message, "2+2 = 4")

    def test_raise_on_invalid_expression(self) -> None:
        with self.assertRaises(ExpressionError):
            evaluate_math_expression("2+test")

    def test_raise_on_division_by_zero_in_expression(self) -> None:
        with self.assertRaises(ExpressionError):
            evaluate_math_expression("10/0")


class QueryParserTests(unittest.TestCase):
    def test_extract_query_context_for_ua_prefix(self) -> None:
        context, normalized_text = extract_query_context("ua del12+ea12+1000")

        self.assertEqual(context, QueryContext(region="UA", result_currency="USDT"))
        self.assertEqual(normalized_text, "del12+ea12+1000")

    def test_extract_query_context_for_tl_rub_prefix(self) -> None:
        context, normalized_text = extract_query_context("tl rub del12+ea12+1000")

        self.assertEqual(context, QueryContext(region="TL", result_currency="RUB"))
        self.assertEqual(normalized_text, "del12+ea12+1000")

    def test_parse_supported_query_for_help(self) -> None:
        parsed_query = parse_supported_query("help")

        self.assertIsInstance(parsed_query, HelpQuery)

    def test_parse_supported_query_for_russian_help(self) -> None:
        parsed_query = parse_supported_query("Помощь")

        self.assertIsInstance(parsed_query, HelpQuery)

    def test_parse_supported_query_for_custom_help_phrase(self) -> None:
        parsed_query = parse_supported_query("Хуй не за горами")

        self.assertIsInstance(parsed_query, HelpQuery)

    def test_parse_supported_query_for_fixed_item(self) -> None:
        parsed_query = parse_supported_query("acc x2")

        self.assertIsInstance(parsed_query, FixedItemQuery)
        self.assertEqual(parsed_query.code, "acc")
        self.assertEqual(parsed_query.quantity, 2)
        self.assertEqual(parsed_query.display_name, "acc")

    def test_detect_mixed_basket_query_by_product_and_currency(self) -> None:
        self.assertTrue(is_mixed_basket_query("del12 x2 + 1000 tl"))

    def test_detect_mixed_basket_query_without_spaces_around_plus(self) -> None:
        self.assertTrue(is_mixed_basket_query("1000 tl+2000"))

    def test_do_not_detect_mixed_basket_query_for_plain_math(self) -> None:
        self.assertFalse(is_mixed_basket_query("2 + 2"))

    def test_parse_supported_query_for_product_code(self) -> None:
        parsed_query = parse_supported_query("del12 x3")

        self.assertIsInstance(parsed_query, ProductQuery)
        self.assertEqual(parsed_query.code, "del12")
        self.assertEqual(parsed_query.quantity, 3)
        self.assertEqual(parsed_query.display_name, "del12")

    def test_parse_supported_query_for_regional_product_code(self) -> None:
        parsed_query = parse_supported_query("del3tl x2")

        self.assertIsInstance(parsed_query, ProductQuery)
        self.assertEqual(parsed_query.code, "del3tl")
        self.assertEqual(parsed_query.quantity, 2)
        self.assertEqual(parsed_query.display_name, "del3tl")

    def test_parse_supported_query_for_mixed_basket(self) -> None:
        parsed_query = parse_supported_query("del12 x2 + 1000 tl")

        self.assertIsInstance(parsed_query, BasketQuery)
        self.assertEqual(len(parsed_query.items), 2)
        self.assertIsInstance(parsed_query.items[0], ProductQuery)
        self.assertIsInstance(parsed_query.items[1], CurrencyAmountQuery)

    def test_parse_supported_query_for_ua_prefixed_basket(self) -> None:
        parsed_query = parse_supported_query("ua del12 x2 + 1000")

        self.assertIsInstance(parsed_query, BasketQuery)
        self.assertEqual(
            parsed_query.items[0],
            ProductQuery(
                code="del12",
                quantity=2,
                display_name="del12",
                context=QueryContext(region="UA", result_currency="USDT"),
            ),
        )
        self.assertEqual(
            parsed_query.items[1],
            CurrencyAmountQuery(
                amount=Decimal("1000"),
                currency_type="UAH",
                quantity=1,
                context=QueryContext(region="UA", result_currency="USDT"),
            ),
        )

    def test_parse_supported_query_for_tl_prefixed_basket(self) -> None:
        parsed_query = parse_supported_query("tl del12 x2 + 1000")

        self.assertIsInstance(parsed_query, BasketQuery)
        self.assertEqual(
            parsed_query.items[0],
            ProductQuery(
                code="del12tl",
                quantity=2,
                display_name="del12",
                context=QueryContext(region="TL", result_currency="USDT"),
            ),
        )
        self.assertEqual(
            parsed_query.items[1],
            CurrencyAmountQuery(
                amount=Decimal("1000"),
                currency_type="TRY",
                quantity=1,
                context=QueryContext(region="TL", result_currency="USDT"),
            ),
        )

    def test_parse_supported_query_for_ua_rub_prefixed_basket(self) -> None:
        parsed_query = parse_supported_query("ua rub del12 x2 + 1000")

        self.assertIsInstance(parsed_query, BasketQuery)
        self.assertEqual(parsed_query.items[0].code, "del12")
        self.assertEqual(parsed_query.items[0].context, QueryContext(region="UA", result_currency="RUB"))
        self.assertEqual(parsed_query.items[1].currency_type, "UAH")
        self.assertEqual(parsed_query.items[1].context, QueryContext(region="UA", result_currency="RUB"))

    def test_parse_supported_query_for_tl_rub_prefixed_basket(self) -> None:
        parsed_query = parse_supported_query("tl rub del12 x2 + 1000")

        self.assertIsInstance(parsed_query, BasketQuery)
        self.assertEqual(parsed_query.items[0].code, "del12tl")
        self.assertEqual(parsed_query.items[0].context, QueryContext(region="TL", result_currency="RUB"))
        self.assertEqual(parsed_query.items[1].currency_type, "TRY")
        self.assertEqual(parsed_query.items[1].context, QueryContext(region="TL", result_currency="RUB"))

    def test_parse_supported_query_raises_for_conflicting_ua_prefix_and_tl_product(self) -> None:
        with self.assertRaisesRegex(UnsupportedQueryError, "Некорректный регион в запросе"):
            parse_supported_query("ua del12tl")

    def test_parse_supported_query_for_currency_amount(self) -> None:
        parsed_query = parse_supported_query("2300 грн")

        self.assertIsInstance(parsed_query, CurrencyAmountQuery)
        self.assertEqual(parsed_query.amount, Decimal("2300"))
        self.assertEqual(parsed_query.currency_type, "UAH")
        self.assertEqual(parsed_query.quantity, 1)

    def test_parse_supported_query_for_currency_amount_with_quantity(self) -> None:
        parsed_query = parse_supported_query("1000 tl x5")

        self.assertIsInstance(parsed_query, CurrencyAmountQuery)
        self.assertEqual(parsed_query.amount, Decimal("1000"))
        self.assertEqual(parsed_query.currency_type, "TRY")
        self.assertEqual(parsed_query.quantity, 5)

    def test_parse_supported_query_for_rub_amount_with_quantity(self) -> None:
        parsed_query = parse_supported_query("5000 руб x2")

        self.assertIsInstance(parsed_query, CurrencyAmountQuery)
        self.assertEqual(parsed_query.amount, Decimal("5000"))
        self.assertEqual(parsed_query.currency_type, "RUB")
        self.assertEqual(parsed_query.quantity, 2)

    def test_parse_supported_query_raises_for_email_like_tail_after_amount(self) -> None:
        with self.assertRaises(UnsupportedQueryError):
            parse_supported_query("3000 user@outlook.com")

    def test_parse_supported_query_raises_for_regular_word_tail_after_amount(self) -> None:
        with self.assertRaises(UnsupportedQueryError):
            parse_supported_query("3000 bottle")

    def test_parse_supported_query_raises_soft_error_for_unknown_text(self) -> None:
        with self.assertRaisesRegex(UnsupportedQueryError, UNKNOWN_QUERY_ERROR_MESSAGE):
            parse_supported_query("какая-то хрень")

    def test_parse_supported_query_for_math_expression(self) -> None:
        parsed_query = parse_supported_query("2+2")

        self.assertIsInstance(parsed_query, MathExpressionQuery)
        self.assertEqual(parsed_query.expression, "2+2")

    def test_parse_supported_query_for_math_expression_with_spaces(self) -> None:
        parsed_query = parse_supported_query("2 + 2")

        self.assertIsInstance(parsed_query, MathExpressionQuery)
        self.assertEqual(parsed_query.expression, "2 + 2")

    def test_parse_supported_query_for_multiplication_not_quantity(self) -> None:
        parsed_query = parse_supported_query("2000*3")

        self.assertIsInstance(parsed_query, MathExpressionQuery)
        self.assertEqual(parsed_query.expression, "2000*3")

    def test_raise_for_invalid_basket_item(self) -> None:
        with self.assertRaises(UnsupportedQueryError):
            parse_supported_query("del12 x2 + 2000/40.5")

    def test_parse_supported_query_for_mixed_basket_without_spaces_around_plus(self) -> None:
        parsed_query = parse_supported_query("1000 tl+2000")

        self.assertIsInstance(parsed_query, BasketQuery)
        self.assertEqual(len(parsed_query.items), 2)


class BasketRulesTests(unittest.TestCase):
    def test_detect_basket_region_for_ua_items(self) -> None:
        region = detect_basket_region(
            (
                ProductQuery(code="del3", quantity=1),
                CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=1),
            )
        )

        self.assertEqual(region, "UA")

    def test_detect_basket_region_for_rub_items(self) -> None:
        region = detect_basket_region(
            (
                CurrencyAmountQuery(amount=Decimal("5000"), currency_type="RUB", quantity=1),
                FixedItemQuery(code="acc", quantity=1),
            )
        )

        self.assertEqual(region, "RUB")

    def test_raise_when_basket_mixes_regions(self) -> None:
        with self.assertRaises(BasketRegionError):
            detect_basket_region(
                (
                    ProductQuery(code="del3", quantity=1),
                    CurrencyAmountQuery(amount=Decimal("1000"), currency_type="TRY", quantity=1),
                )
            )

    def test_raise_when_basket_mixes_uah_and_rub(self) -> None:
        with self.assertRaises(BasketRegionError):
            detect_basket_region(
                (
                    CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=1),
                    CurrencyAmountQuery(amount=Decimal("5000"), currency_type="RUB", quantity=1),
                )
            )

    def test_collapse_identical_basket_items(self) -> None:
        collapsed_items = collapse_basket_items(
            (
                ProductQuery(code="del3", quantity=1),
                ProductQuery(code="del3", quantity=2),
                CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=1),
                CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=1),
            )
        )

        self.assertEqual(len(collapsed_items), 2)
        self.assertEqual(collapsed_items[0], ProductQuery(code="del3", quantity=3))
        self.assertEqual(
            collapsed_items[1],
            CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=2),
        )

    def test_collapse_identical_basket_items_keeps_first_appearance_order(self) -> None:
        collapsed_items = collapse_basket_items(
            (
                CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=1),
                ProductQuery(code="del3", quantity=1),
                CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=1),
                ProductQuery(code="del3", quantity=2),
            )
        )

        self.assertEqual(
            collapsed_items,
            (
                CurrencyAmountQuery(amount=Decimal("1000"), currency_type="UAH", quantity=2),
                ProductQuery(code="del3", quantity=3),
            ),
        )

    def test_validate_basket_size_accepts_limit_boundary(self) -> None:
        items = tuple(
            CurrencyAmountQuery(amount=Decimal(str(index + 1)), currency_type="UAH", quantity=1)
            for index in range(3)
        )

        validate_basket_size(items, max_basket_items=3)

    def test_validate_basket_size_raises_above_limit(self) -> None:
        items = tuple(
            CurrencyAmountQuery(amount=Decimal(str(index + 1)), currency_type="UAH", quantity=1)
            for index in range(4)
        )

        with self.assertRaises(BasketLimitError):
            validate_basket_size(items, max_basket_items=3)


class ProductCommandParsingTests(unittest.TestCase):
    def test_normalize_product_code(self) -> None:
        self.assertEqual(normalize_product_code("Deluxe 12м"), "deluxe12m")

    def test_resolve_product_code_alias_for_short_code(self) -> None:
        self.assertEqual(resolve_product_code_alias("del12"), "del12")

    def test_resolve_product_code_alias_for_full_name(self) -> None:
        self.assertEqual(resolve_product_code_alias("Deluxe 12m"), "del12")

    def test_resolve_product_code_alias_for_ea(self) -> None:
        self.assertEqual(resolve_product_code_alias("EA 1м"), "ea1")

    def test_resolve_product_code_alias_for_short_turkish_code(self) -> None:
        self.assertEqual(resolve_product_code_alias("del3tl"), "del3tl")

    def test_resolve_product_code_alias_for_full_name_turkish_code(self) -> None:
        self.assertEqual(resolve_product_code_alias("Deluxe 12m tl"), "del12tl")

    def test_parse_product_command_without_quantity(self) -> None:
        product_command = parse_product_command("del12")

        self.assertIsNotNone(product_command)
        self.assertEqual(product_command.code, "del12")
        self.assertEqual(product_command.quantity, 1)
        self.assertEqual(product_command.display_name, "del12")

    def test_parse_product_command_with_quantity(self) -> None:
        product_command = parse_product_command("extra1 x3")

        self.assertIsNotNone(product_command)
        self.assertEqual(product_command.code, "ex1")
        self.assertEqual(product_command.quantity, 3)
        self.assertEqual(product_command.display_name, "extra1")

    def test_parse_product_command_with_full_name_and_month_suffix(self) -> None:
        product_command = parse_product_command("Essential 12m x2")

        self.assertIsNotNone(product_command)
        self.assertEqual(product_command.code, "ess12")
        self.assertEqual(product_command.quantity, 2)
        self.assertEqual(product_command.display_name, "Essential 12m")

    def test_parse_product_command_with_turkish_suffix_and_quantity(self) -> None:
        product_command = parse_product_command("extra12tl x2")

        self.assertIsNotNone(product_command)
        self.assertEqual(product_command.code, "ex12tl")
        self.assertEqual(product_command.quantity, 2)
        self.assertEqual(product_command.display_name, "extra12tl")

    def test_parse_product_command_returns_none_for_currency_query(self) -> None:
        self.assertIsNone(parse_product_command("1000 tl"))


class HelpQueryTests(unittest.TestCase):
    def test_is_help_query_for_help(self) -> None:
        self.assertTrue(is_help_query("help"))

    def test_is_help_query_for_russian_help(self) -> None:
        self.assertTrue(is_help_query("Помощь"))

    def test_is_help_query_for_custom_phrase(self) -> None:
        self.assertTrue(is_help_query("хуй не за горами"))


class FixedItemParsingTests(unittest.TestCase):
    def test_resolve_fixed_item_alias_for_acc(self) -> None:
        self.assertEqual(resolve_fixed_item_alias("acc"), "acc")

    def test_resolve_fixed_item_alias_for_new(self) -> None:
        self.assertEqual(resolve_fixed_item_alias("new"), "acc")

    def test_parse_fixed_item_command_without_quantity(self) -> None:
        fixed_item = parse_fixed_item_command("acc")

        self.assertIsNotNone(fixed_item)
        self.assertEqual(fixed_item.code, "acc")
        self.assertEqual(fixed_item.quantity, 1)
        self.assertEqual(fixed_item.display_name, "acc")

    def test_parse_fixed_item_command_with_quantity(self) -> None:
        fixed_item = parse_fixed_item_command("new x3")

        self.assertIsNotNone(fixed_item)
        self.assertEqual(fixed_item.code, "acc")
        self.assertEqual(fixed_item.quantity, 3)
        self.assertEqual(fixed_item.display_name, "new")

    def test_get_fixed_item_definition(self) -> None:
        fixed_item = get_fixed_item_definition("acc")

        self.assertIsNotNone(fixed_item)
        self.assertEqual(fixed_item.unit_price, Decimal("1"))

    def test_get_fixed_items_from_sheets_returns_catalog(self) -> None:
        rows = [["acc", "1.5", "1"]]

        fixed_items = get_fixed_items_from_sheets(rows)

        self.assertEqual(fixed_items["acc"].unit_price, Decimal("1.5"))
        self.assertTrue(fixed_items["acc"].enabled)

    def test_get_fixed_items_from_sheets_returns_dual_prices_catalog(self) -> None:
        rows = [["acc", "1", "80", "1"]]

        fixed_items = get_fixed_items_from_sheets(rows)

        self.assertEqual(fixed_items["acc"].unit_price, Decimal("1"))
        self.assertEqual(fixed_items["acc"].rub_price, Decimal("80"))

    def test_get_fixed_items_from_sheets_accepts_disabled_flag(self) -> None:
        rows = [["acc", "1", "0"]]

        fixed_items = get_fixed_items_from_sheets(rows)

        self.assertFalse(fixed_items["acc"].enabled)

    def test_get_fixed_items_from_legacy_sheet_keeps_default_rub_price(self) -> None:
        rows = [["acc", "1", "1"]]

        fixed_items = get_fixed_items_from_sheets(rows)

        self.assertEqual(fixed_items["acc"].rub_price, Decimal("80"))

    def test_get_fixed_items_from_sheets_raises_for_invalid_code(self) -> None:
        rows = [["unknown", "1", "1"]]

        with self.assertRaises(SheetsDataError):
            get_fixed_items_from_sheets(rows)

    def test_get_fixed_items_from_sheets_raises_for_duplicate_rows(self) -> None:
        rows = [["acc", "1", "1"], ["acc", "2", "1"]]

        with self.assertRaises(SheetsDataError):
            get_fixed_items_from_sheets(rows)


class ProcessQueryTests(unittest.IsolatedAsyncioTestCase):
    async def test_process_query_for_help(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("help", provider, settings)

        self.assertEqual(message, HELP_MESSAGE_TEXT)

    async def test_process_query_for_fixed_item(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("acc", provider, settings)

        self.assertEqual(message, "acc = 1.00")

    async def test_process_query_for_fixed_item_alias_with_quantity(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("new x3", provider, settings)

        self.assertEqual(message, "new: 1*3 = 3.00")

    async def test_process_query_for_rub_prefixed_fixed_item(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("ua rub acc x2", provider, settings)

        self.assertEqual(message, "acc: 80*2 = 160.00")

    async def test_process_query_for_ua_rub_prefixed_amount(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            uah_rub_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("2.23"))],
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("ua rub 200", provider, settings)

        self.assertEqual(message, "200*2.23 = 446.00")

    async def test_process_query_for_bulk_uah_amount(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[
                UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
                UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
                UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
                UahRateRange(Decimal("2001"), None, Decimal("41.00")),
            ],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("2000 x3", provider, settings)

        self.assertEqual(message, "2000/40.5*3 = 148.15")

    async def test_process_query_for_ua_prefixed_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del12": ProductDefinition(
                    code="del12",
                    unit_price=Decimal("49.5"),
                    title="Deluxe 12m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("ua del12 + 1000", provider, settings)

        self.assertEqual(message, "ua del12 + 1000 = 74.50")

    async def test_process_query_for_ua_rub_prefixed_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            uah_rub_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("2.23"))],
            try_rub_rate=Decimal("2.23"),
            products={
                "del12": ProductDefinition(
                    code="del12",
                    unit_price=Decimal("64.5"),
                    rub_price=Decimal("5689"),
                    title="Deluxe 12m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("ua rub del12 + 1000", provider, settings)

        self.assertEqual(message, "ua rub del12 + 1000 = 7919.00")

    async def test_process_query_for_bulk_try_amount(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("1000 tl x5", provider, settings)

        self.assertEqual(message, "1000/39.5*5 = 126.58")

    async def test_process_query_for_tl_prefixed_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del12tl": ProductDefinition(
                    code="del12tl",
                    unit_price=Decimal("59.5"),
                    title="Deluxe 12m TL",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("tl del12 + 1000", provider, settings)

        self.assertEqual(message, "tl del12 + 1000 = 84.82")

    async def test_process_query_for_tl_rub_prefixed_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            uah_rub_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("2.23"))],
            try_rub_rate=Decimal("2.23"),
            products={
                "del12tl": ProductDefinition(
                    code="del12tl",
                    unit_price=Decimal("103"),
                    rub_price=Decimal("9079"),
                    title="Deluxe 12m TL",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("tl rub del12 + 1000", provider, settings)

        self.assertEqual(message, "tl rub del12 + 1000 = 11309.00")

    async def test_process_query_for_bulk_rub_amount(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            rub_rate=Decimal("100.00"),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("5000 руб x2", provider, settings)

        self.assertEqual(message, "5000/100*2 = 100.00")

    async def test_process_query_raises_for_email_like_tail_after_amount(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[
                UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
                UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
                UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
                UahRateRange(Decimal("2001"), None, Decimal("41.00")),
            ],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertRaisesRegex(UnsupportedQueryError, "Не понял запрос, нажми help"):
            await process_query("3000 user@outlook.com", provider, settings)

    async def test_process_query_raises_for_regular_word_tail_after_amount(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[
                UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
                UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
                UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
                UahRateRange(Decimal("2001"), None, Decimal("41.00")),
            ],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertRaisesRegex(UnsupportedQueryError, "Не понял запрос, нажми help"):
            await process_query("3000 bottle", provider, settings)

    async def test_process_query_raises_soft_error_for_unknown_text(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[
                UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
                UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
                UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
                UahRateRange(Decimal("2001"), None, Decimal("41.00")),
            ],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertRaisesRegex(UnsupportedQueryError, UNKNOWN_QUERY_ERROR_MESSAGE):
            await process_query("какая-то хрень", provider, settings)

    async def test_process_query_logs_unknown_query(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[
                UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
                UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
                UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
                UahRateRange(Decimal("2001"), None, Decimal("41.00")),
            ],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertLogs("modules.telegram", level="WARNING") as captured_logs:
            with self.assertRaisesRegex(UnsupportedQueryError, UNKNOWN_QUERY_ERROR_MESSAGE):
                await process_query("какая-то хрень", provider, settings)

        self.assertTrue(
            any("unknown_query_detected" in message for message in captured_logs.output)
        )

    async def test_process_query_for_product_code(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del12": ProductDefinition(
                    code="del12",
                    unit_price=Decimal("49.5"),
                    title="Deluxe 12m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("deluxe 12m x3", provider, settings)

        self.assertEqual(message, "deluxe 12m: 49.5*3 = 148.50")

    async def test_process_query_for_regional_product_code(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del12tl": ProductDefinition(
                    code="del12tl",
                    unit_price=Decimal("59.5"),
                    title="Deluxe 12m TL",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("deluxe 12m tl x2", provider, settings)

        self.assertEqual(message, "deluxe 12m tl: 59.5*2 = 119.00")

    async def test_process_query_for_mixed_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del12": ProductDefinition(
                    code="del12",
                    unit_price=Decimal("49.5"),
                    title="Deluxe 12m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("del12 x2 + 500", provider, settings)

        self.assertEqual(
            message,
            "del12 x2 + 500 = 111.66",
        )

    async def test_process_query_for_mixed_basket_with_bulk_currency(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[
                UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50")),
                UahRateRange(Decimal("501"), Decimal("1000"), Decimal("40.00")),
                UahRateRange(Decimal("1001"), Decimal("2000"), Decimal("40.50")),
            ],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "ea1": ProductDefinition(
                    code="ea1",
                    unit_price=Decimal("5"),
                    title="EA 1m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("ea1 + 2000 x3", provider, settings)

        self.assertEqual(
            message,
            "ea1 + 2000 x3 = 153.15",
        )

    async def test_process_query_for_mixed_basket_with_regional_product(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3tl": ProductDefinition(
                    code="del3tl",
                    unit_price=Decimal("26.5"),
                    title="Deluxe 3m TL",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("del3tl x2 + 1000 tl", provider, settings)

        self.assertEqual(
            message,
            "del3tl x2 + 1000 tl = 78.32",
        )

    async def test_process_query_collapses_identical_basket_items(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("del3 + del3 + 1000 + 1000", provider, settings)

        self.assertEqual(
            message,
            "del3: 24.99*2 = 49.98\n1000/40*2 = 50.00\nИтого = 99.98",
        )

    async def test_process_query_collapses_items_and_keeps_first_line_order(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("1000 + del3 + 1000 + del3", provider, settings)

        self.assertEqual(
            message,
            "1000/40*2 = 50.00\ndel3: 24.99*2 = 49.98\nИтого = 99.98",
        )

    async def test_process_query_keeps_first_alias_after_collapsing_same_product(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("Deluxe 3m + del3 + 1000 + 1000", provider, settings)

        self.assertEqual(
            message,
            "Deluxe 3m: 24.99*2 = 49.98\n1000/40*2 = 50.00\nИтого = 99.98",
        )

    async def test_process_query_for_two_distinct_items_keeps_short_basket_summary(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("del3 + 500 грн", provider, settings)

        self.assertEqual(message, "del3 + 500 грн = 37.49")

    async def test_process_query_raises_when_basket_mixes_rub_and_uah(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            rub_rate=Decimal("100.00"),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertRaises(BasketRegionError):
            await process_query("5000 руб + 1000 грн", provider, settings)

    async def test_process_query_allows_fixed_item_inside_tr_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3tl": ProductDefinition(
                    code="del3tl",
                    unit_price=Decimal("26.50"),
                    title="Deluxe 3m TL",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("del3tl + acc", provider, settings)

        self.assertEqual(message, "del3tl + acc = 27.50")

    async def test_process_query_for_two_identical_items_returns_single_collapsed_line(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        message = await process_query("Deluxe 3m + del3", provider, settings)

        self.assertEqual(message, "Deluxe 3m: 24.99*2 = 49.98")

    async def test_process_query_allows_basket_with_item_count_at_limit(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("2000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings
        settings.max_basket_items = 3

        message = await process_query("500 грн + 700 грн + 900 грн", provider, settings)

        self.assertEqual(
            message,
            "500/40 = 12.50\n700/40 = 17.50\n900/40 = 22.50\nИтого = 52.50",
        )

    async def test_process_query_raises_when_basket_exceeds_item_limit(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("2000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings
        settings.max_basket_items = 3

        with self.assertRaises(BasketLimitError):
            await process_query("500 грн + 700 грн + 900 грн + 1100 грн", provider, settings)

    async def test_process_query_raises_when_basket_mixes_regions(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("1000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                ),
                "del3tl": ProductDefinition(
                    code="del3tl",
                    unit_price=Decimal("26.50"),
                    title="Deluxe 3m TL",
                ),
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertRaises(BasketRegionError):
            await process_query("del3 + del3tl + 1000", provider, settings)

    async def test_process_query_raises_for_invalid_basket_element(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del12": ProductDefinition(
                    code="del12",
                    unit_price=Decimal("49.5"),
                    title="Deluxe 12m",
                )
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings

        with self.assertRaises(UnsupportedQueryError):
            await process_query("del12 x2 + 2000/40.5", provider, settings)

    async def test_process_query_uses_compact_format_for_long_basket(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("2000"), Decimal("40.00"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
            products={
                "del3": ProductDefinition(
                    code="del3",
                    unit_price=Decimal("24.99"),
                    title="Deluxe 3m",
                ),
                "ea1": ProductDefinition(
                    code="ea1",
                    unit_price=Decimal("5"),
                    title="EA 1m",
                ),
            },
        )
        provider = StubRatesProvider([snapshot])
        await provider.warmup()
        settings = provider.settings
        settings.basket_compact_threshold = 2

        message = await process_query("del3 + ea1 + 1000 грн", provider, settings)

        self.assertEqual(
            message,
            "del3 = 24.99\nea1 = 5.00\n1000 грн = 25.00\nИтого (3 поз.) = 54.99",
        )


class RatesValidationTests(unittest.TestCase):
    def test_get_uah_rates_from_sheets_returns_valid_ranges(self) -> None:
        rows = [
            ["200", "500", "39.50"],
            ["501", "1000", "40.00"],
            ["1001", "2000", "40.50"],
            ["2001", "", "41.00"],
        ]

        rates = get_uah_rates_from_sheets(rows)

        self.assertEqual(len(rates), 4)
        self.assertEqual(rates[0].min_amount, Decimal("200"))
        self.assertEqual(rates[3].max_amount, None)

    def test_raise_when_uah_range_has_min_greater_than_max(self) -> None:
        rows = [["500", "200", "39.50"]]

        with self.assertRaises(SheetsDataError):
            get_uah_rates_from_sheets(rows)

    def test_raise_when_uah_ranges_overlap(self) -> None:
        rows = [
            ["200", "500", "39.50"],
            ["500", "1000", "40.00"],
        ]

        with self.assertRaises(SheetsDataError):
            get_uah_rates_from_sheets(rows)

    def test_raise_when_uah_has_multiple_open_ended_ranges(self) -> None:
        rows = [
            ["200", "", "39.50"],
            ["500", "", "40.00"],
        ]

        with self.assertRaises(SheetsDataError):
            get_uah_rates_from_sheets(rows)

    def test_raise_when_open_ended_range_is_not_last(self) -> None:
        rows = [
            ["200", "", "39.50"],
            ["500", "1000", "40.00"],
        ]

        with self.assertRaises(SheetsDataError):
            get_uah_rates_from_sheets(rows)

    def test_get_try_rate_from_sheets_returns_rate(self) -> None:
        rows = [["TRY", "39.50"]]

        rate = get_try_rate_from_sheets(rows)

        self.assertEqual(rate, Decimal("39.50"))

    def test_get_rub_rate_from_sheets_returns_rate(self) -> None:
        rows = [["RUB", "95.00"]]

        rate = get_rub_rate_from_sheets(rows)

        self.assertEqual(rate, Decimal("95.00"))

    def test_raise_when_try_row_is_missing(self) -> None:
        rows = [["USD", "39.50"]]

        with self.assertRaises(SheetsDataError):
            get_try_rate_from_sheets(rows)

    def test_raise_when_try_rows_are_duplicated(self) -> None:
        rows = [
            ["TRY", "39.50"],
            ["TRY", "39.70"],
        ]

        with self.assertRaises(SheetsDataError):
            get_try_rate_from_sheets(rows)

    def test_raise_when_rub_row_is_missing(self) -> None:
        rows = [["TRY", "39.50"]]

        with self.assertRaises(SheetsDataError):
            get_rub_rate_from_sheets(rows)

    def test_raise_when_rub_rows_are_duplicated(self) -> None:
        rows = [
            ["RUB", "95.00"],
            ["RUB", "96.00"],
        ]

        with self.assertRaises(SheetsDataError):
            get_rub_rate_from_sheets(rows)

    def test_get_products_from_sheets_returns_catalog(self) -> None:
        rows = [
            ["del12", "49.5", "Deluxe 12m", "1"],
            ["ea1", "15", "EA 1m", "true"],
            ["del12tl", "59.5", "Deluxe 12m TL", "1"],
        ]

        products = get_products_from_sheets(rows)

        self.assertEqual(products["del12"].unit_price, Decimal("49.5"))
        self.assertEqual(products["ea1"].title, "EA 1m")
        self.assertEqual(products["del12tl"].unit_price, Decimal("59.5"))

    def test_get_products_from_sheets_returns_dual_prices_catalog(self) -> None:
        rows = [
            ["del12", "64.5", "5689", "Deluxe 12m", "1"],
            ["del12tl", "103", "9079", "Deluxe 12m TL", "1"],
        ]

        products = get_products_from_sheets(rows)

        self.assertEqual(products["del12"].unit_price, Decimal("64.5"))
        self.assertEqual(products["del12"].rub_price, Decimal("5689"))
        self.assertEqual(products["del12tl"].rub_price, Decimal("9079"))

    def test_get_products_from_sheets_accepts_non_breaking_space_thousands_separator(self) -> None:
        rows = [["ess3tl", "18,5", "1\u00a0632", "Essential 3m TL", "1"]]

        products = get_products_from_sheets(rows)

        self.assertEqual(products["ess3tl"].unit_price, Decimal("18.5"))
        self.assertEqual(products["ess3tl"].rub_price, Decimal("1632"))

    def test_raise_when_product_code_is_invalid(self) -> None:
        rows = [["unknown5", "10", "Unknown", "1"]]

        with self.assertRaises(SheetsDataError):
            get_products_from_sheets(rows)

    def test_raise_when_product_rows_are_duplicated(self) -> None:
        rows = [
            ["del12", "49.5", "Deluxe 12m", "1"],
            ["Deluxe 12m", "50", "Duplicate", "1"],
        ]

        with self.assertRaises(SheetsDataError):
            get_products_from_sheets(rows)

    def test_get_products_from_sheets_reports_row_for_invalid_price(self) -> None:
        rows = [["del12", "49.5", "Deluxe 12m", "1"], ["ea1", "15 usdt", "EA 1m", "1"]]

        with self.assertRaisesRegex(
            SheetsDataError,
            r"bot_products строка 3 \(ea1\): Некорректная цена товара",
        ):
            get_products_from_sheets(rows)


class StubRatesProvider(RatesProvider):
    def __init__(self, snapshots: list[object]):
        settings = Settings(
            bot_token="test",
            run_mode="polling",
            spreadsheet_id="sheet",
            uah_rates_range="bot_uah_rates!A2:C",
            try_rate_range="bot_try_rate!A2:B",
            rub_rate_range="bot_rub_rate!A2:B",
            uah_rub_rates_range="bot_uah_rub_rates!A2:C",
            try_rub_rate_range="bot_try_rub_rate!A2:B",
            products_range="bot_products!A2:E",
            fixed_items_range="bot_fixed_items!A2:D",
            decimal_places=2,
            rate_cache_ttl_seconds=10,
            max_basket_items=10,
            basket_compact_threshold=4,
            log_level="INFO",
            log_file=None,
            google_credentials_file="credentials.json",
            webhook_base_url=None,
            webhook_path="/webhook",
            webhook_host="0.0.0.0",
            webhook_port=8080,
            webhook_secret_token=None,
        )
        super().__init__(service=None, settings=settings, cache_ttl_seconds=10)
        self.settings = settings
        self._snapshots = snapshots

    def _load_snapshot_from_sheets(self) -> RatesSnapshot:
        snapshot = self._snapshots.pop(0)
        if isinstance(snapshot, Exception):
            raise snapshot
        return snapshot


class FakeRefreshWorker:
    def __init__(self, responses: list[object]) -> None:
        self.responses = responses
        self.calls = 0

    async def refresh_now(self, force: bool = False) -> object:
        response = self.responses[self.calls]
        self.calls += 1
        if isinstance(response, Exception):
            raise response
        return response


class RatesRefreshTests(unittest.IsolatedAsyncioTestCase):
    async def test_warmup_preloads_rates_snapshot(self) -> None:
        snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([snapshot])

        await provider.warmup()
        uah_rates = await provider.get_uah_rates()
        try_rate = await provider.get_try_rate()

        self.assertEqual(len(uah_rates), 1)
        self.assertEqual(try_rate, Decimal("39.50"))

    async def test_fallback_uses_last_successful_snapshot_when_refresh_fails(self) -> None:
        first_snapshot = RatesSnapshot(
            uah_rates=[UahRateRange(Decimal("200"), Decimal("500"), Decimal("39.50"))],
            try_rate=Decimal("39.50"),
            loaded_at=time.monotonic(),
        )
        provider = StubRatesProvider([first_snapshot, RuntimeError("temporary error")])

        await provider.warmup()
        provider._snapshot = RatesSnapshot(
            uah_rates=provider._snapshot.uah_rates,
            try_rate=provider._snapshot.try_rate,
            loaded_at=time.monotonic() - 999,
        )

        snapshot = await provider.refresh_now()

        self.assertEqual(snapshot.try_rate, Decimal("39.50"))
        self.assertEqual(len(snapshot.uah_rates), 1)

    async def test_refresh_raises_when_no_successful_snapshot_exists(self) -> None:
        provider = StubRatesProvider([RuntimeError("temporary error")])

        with self.assertRaises(RuntimeError):
            await provider.refresh_now()

    async def test_background_refresh_continues_after_error(self) -> None:
        worker = FakeRefreshWorker(
            [
                RuntimeError("temporary error"),
                "ok",
                "ok",
            ]
        )
        stop_event = asyncio.Event()
        task = asyncio.create_task(
            run_rates_auto_refresh(worker, refresh_interval_seconds=0.01, stop_event=stop_event)
        )

        await asyncio.sleep(0.035)
        stop_event.set()
        await task

        self.assertGreaterEqual(worker.calls, 2)

    def test_background_refresh_interval_is_half_of_cache_ttl(self) -> None:
        self.assertEqual(get_background_refresh_interval(10), 5)
        self.assertEqual(get_background_refresh_interval(1), 1)


if __name__ == "__main__":
    unittest.main()
