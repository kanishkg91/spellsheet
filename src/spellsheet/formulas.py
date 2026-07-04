"""Safe spreadsheet formula evaluation.

Formulas are parsed with :func:`ast.parse` and walked by an allow-list
evaluator. There is no ``eval``, no attribute access, no subscripting, no
imports — a formula can only do arithmetic, comparisons, boolean logic, and
call the whitelisted spreadsheet functions below.
"""

from __future__ import annotations

import ast
import operator
import re
from collections.abc import Callable

from .model import ADDR_RE, expand_range

# ``A1:B3`` is not valid Python, so ranges are textually rewritten to
# ``RANGE('A1','B3')`` before parsing. A range-looking token inside a string
# literal would also be rewritten; cell strings rarely look like 'A1:B3', so
# v1 accepts that tradeoff.
RANGE_RE = re.compile(r"\b([A-Za-z]+[1-9][0-9]*)\s*:\s*([A-Za-z]+[1-9][0-9]*)\b")

Resolver = Callable[[str], int | float | str]


class FormulaError(Exception):
    """Any problem evaluating a formula, reported as the cell's error."""


def _rewrite_ranges(expr: str) -> str:
    return RANGE_RE.sub(
        lambda m: f"RANGE('{m.group(1).upper()}','{m.group(2).upper()}')", expr
    )


def _flatten(args) -> list:
    out: list = []
    for a in args:
        if isinstance(a, list):
            out.extend(a)
        else:
            out.append(a)
    return out


def _numbers(args) -> list[int | float]:
    return [
        a for a in _flatten(args) if isinstance(a, (int, float)) and not isinstance(a, bool)
    ]


def _fn_sum(*args):
    return sum(_numbers(args))


def _fn_avg(*args):
    nums = _numbers(args)
    if not nums:
        raise FormulaError("AVG: no numeric values")
    return sum(nums) / len(nums)


def _fn_min(*args):
    nums = _numbers(args)
    if not nums:
        raise FormulaError("MIN: no numeric values")
    return min(nums)


def _fn_max(*args):
    nums = _numbers(args)
    if not nums:
        raise FormulaError("MAX: no numeric values")
    return max(nums)


def _fn_count(*args):
    return len(_numbers(args))


def _fn_len(value):
    return len(str(value))


def _fn_lines(value):
    """Number of lines in a cell's text — pairs well with shell output."""
    text = str(value).strip()
    return len(text.splitlines()) if text else 0


def _fn_round(value, digits=0):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise FormulaError(f"ROUND: expected a number, got {value!r}")
    result = round(value, int(digits))
    return int(result) if int(digits) <= 0 else result


def _fn_abs(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise FormulaError(f"ABS: expected a number, got {value!r}")
    return abs(value)


def _fn_if(condition, then, otherwise=""):
    return then if condition else otherwise


def _fn_concat(*args):
    return "".join(format_value(a) for a in _flatten(args))


FUNCTIONS: dict[str, Callable] = {
    "SUM": _fn_sum,
    "AVG": _fn_avg,
    "AVERAGE": _fn_avg,
    "MIN": _fn_min,
    "MAX": _fn_max,
    "COUNT": _fn_count,
    "LEN": _fn_len,
    "LINES": _fn_lines,
    "ROUND": _fn_round,
    "ABS": _fn_abs,
    "IF": _fn_if,
    "CONCAT": _fn_concat,
}

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_CMP_OPS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}

_UNARY_OPS = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Not: operator.not_,
}


def _blank_to_zero(a, b):
    """Spreadsheet semantics: an empty cell acts as 0 next to a number."""
    if a == "" and isinstance(b, (int, float)) and not isinstance(b, bool):
        a = 0
    if b == "" and isinstance(a, (int, float)) and not isinstance(a, bool):
        b = 0
    return a, b


class _Evaluator:
    def __init__(self, resolver: Resolver):
        self.resolver = resolver

    def eval(self, node: ast.AST):
        method = getattr(self, f"_eval_{type(node).__name__}", None)
        if method is None:
            raise FormulaError(f"{type(node).__name__} is not allowed in formulas")
        return method(node)

    def _eval_Expression(self, node: ast.Expression):
        return self.eval(node.body)

    def _eval_Constant(self, node: ast.Constant):
        if isinstance(node.value, (int, float, str, bool)):
            return node.value
        raise FormulaError(f"unsupported constant: {node.value!r}")

    def _eval_Name(self, node: ast.Name):
        ref = node.id.upper()
        if ADDR_RE.match(ref):
            return self.resolver(ref)
        if ref in ("TRUE", "FALSE"):
            return ref == "TRUE"
        raise FormulaError(f"unknown name: {node.id}")

    def _eval_BinOp(self, node: ast.BinOp):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise FormulaError(f"operator {type(node.op).__name__} is not allowed")
        left, right = _blank_to_zero(self.eval(node.left), self.eval(node.right))
        try:
            return op(left, right)
        except ZeroDivisionError:
            raise FormulaError("#DIV/0!") from None
        except TypeError:
            raise FormulaError(
                f"cannot apply {type(node.op).__name__} to {left!r} and {right!r}"
            ) from None

    def _eval_UnaryOp(self, node: ast.UnaryOp):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise FormulaError(f"operator {type(node.op).__name__} is not allowed")
        try:
            return op(self.eval(node.operand))
        except TypeError as exc:
            raise FormulaError(str(exc)) from None

    def _eval_Compare(self, node: ast.Compare):
        left = self.eval(node.left)
        for op_node, comparator in zip(node.ops, node.comparators, strict=True):
            op = _CMP_OPS.get(type(op_node))
            if op is None:
                raise FormulaError(f"comparison {type(op_node).__name__} is not allowed")
            right = self.eval(comparator)
            a, b = _blank_to_zero(left, right)
            try:
                if not op(a, b):
                    return False
            except TypeError:
                raise FormulaError(f"cannot compare {left!r} with {right!r}") from None
            left = right
        return True

    def _eval_BoolOp(self, node: ast.BoolOp):
        if isinstance(node.op, ast.And):
            result = True
            for value_node in node.values:
                result = self.eval(value_node)
                if not result:
                    return result
            return result
        result = False
        for value_node in node.values:
            result = self.eval(value_node)
            if result:
                return result
        return result

    def _eval_IfExp(self, node: ast.IfExp):
        return self.eval(node.body) if self.eval(node.test) else self.eval(node.orelse)

    def _eval_Call(self, node: ast.Call):
        if not isinstance(node.func, ast.Name):
            raise FormulaError("only named function calls are allowed")
        if node.keywords:
            raise FormulaError("keyword arguments are not allowed")
        name = node.func.id.upper()
        if name == "RANGE":
            return [self.resolver(addr) for addr in _range_addrs(node)]
        fn = FUNCTIONS.get(name)
        if fn is None:
            raise FormulaError(f"unknown function: {node.func.id}")
        args = [self.eval(arg) for arg in node.args]
        try:
            return fn(*args)
        except FormulaError:
            raise
        except TypeError as exc:
            raise FormulaError(f"{name}: {exc}") from None


def _range_addrs(node: ast.Call) -> list[str]:
    if len(node.args) != 2 or not all(
        isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args
    ):
        raise FormulaError("RANGE expects two cell addresses")
    return expand_range(node.args[0].value, node.args[1].value)


def _parse(expr: str) -> ast.Expression:
    try:
        return ast.parse(_rewrite_ranges(expr), mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"syntax error: {exc.msg}") from None


def evaluate(expr: str, resolver: Resolver) -> int | float | str | bool:
    """Evaluate a formula body (without its leading ``=``)."""
    if not expr.strip():
        return ""
    return _Evaluator(resolver).eval(_parse(expr))


def extract_refs(expr: str) -> set[str]:
    """Every cell address a formula reads, with ranges expanded."""
    if not expr.strip():
        return set()
    refs: set[str] = set()
    for node in ast.walk(_parse(expr)):
        if isinstance(node, ast.Name) and ADDR_RE.match(node.id.upper()):
            refs.add(node.id.upper())
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id.upper() == "RANGE"
        ):
            refs.update(_range_addrs(node))
    return refs


def format_value(value) -> str:
    """Render an evaluation result the way a spreadsheet would."""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return f"{value:g}"
    return str(value)
