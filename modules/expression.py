import ast
import operator
import re
from decimal import Decimal, ROUND_HALF_UP

from modules.calculator import format_decimal
from modules.errors import ExpressionError


EXPRESSION_DECIMAL_PLACES = 8

_ALLOWED_BINARY_OPERATORS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

_ALLOWED_UNARY_OPERATORS = {
    ast.UAdd: lambda value: value,
    ast.USub: lambda value: -value,
}


def is_math_expression(text: str) -> bool:
    normalized = _normalize_expression(text)
    if not normalized:
        return False

    has_math_operator = any(operator_symbol in normalized for operator_symbol in "+-*/()")
    if not has_math_operator:
        return False

    return bool(re.fullmatch(r"[0-9+\-*/().]+", normalized))


def evaluate_math_expression(text: str) -> tuple[str, Decimal]:
    normalized = _normalize_expression(text)
    if not normalized or not re.fullmatch(r"[0-9+\-*/().]+", normalized):
        raise ExpressionError("Некорректное выражение")

    try:
        parsed = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError("Некорректное выражение") from exc

    result = _evaluate_ast_node(parsed.body)
    quantum = Decimal("1").scaleb(-EXPRESSION_DECIMAL_PLACES)
    rounded_result = result.quantize(quantum, rounding=ROUND_HALF_UP)
    return normalized, rounded_result


def build_math_inline_result(expression: str, result: Decimal) -> str:
    return f"{expression} = {format_decimal(result)}"


def _normalize_expression(text: str) -> str:
    return (
        text.replace(" ", "")
        .replace(",", ".")
        .replace("×", "*")
        .replace("÷", "/")
        .replace("−", "-")
    )


def _evaluate_ast_node(node: ast.AST) -> Decimal:
    if isinstance(node, ast.BinOp):
        left = _evaluate_ast_node(node.left)
        right = _evaluate_ast_node(node.right)
        operator_type = type(node.op)
        if operator_type not in _ALLOWED_BINARY_OPERATORS:
            raise ExpressionError("Некорректное выражение")
        if operator_type is ast.Div and right == 0:
            raise ExpressionError("Деление на ноль")
        return Decimal(str(_ALLOWED_BINARY_OPERATORS[operator_type](left, right)))

    if isinstance(node, ast.UnaryOp):
        operator_type = type(node.op)
        if operator_type not in _ALLOWED_UNARY_OPERATORS:
            raise ExpressionError("Некорректное выражение")
        return _ALLOWED_UNARY_OPERATORS[operator_type](_evaluate_ast_node(node.operand))

    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return Decimal(str(node.value))

    if isinstance(node, ast.Num):
        return Decimal(str(node.n))

    raise ExpressionError("Некорректное выражение")
