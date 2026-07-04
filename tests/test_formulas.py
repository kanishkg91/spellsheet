import pytest

from spellsheet.formulas import FormulaError, evaluate, extract_refs, format_value

VALUES = {
    "A1": 10,
    "A2": 20,
    "A3": 30,
    "B1": "hello",
    "B2": "3",
    "C1": 2.5,
}


def resolver(addr):
    return VALUES.get(addr, "")


def ev(expr):
    return evaluate(expr, resolver)


def test_arithmetic():
    assert ev("1 + 2 * 3") == 7
    assert ev("(1 + 2) * 3") == 9
    assert ev("2 ** 10") == 1024
    assert ev("7 // 2") == 3
    assert ev("7 % 3") == 1
    assert ev("-A1") == -10


def test_cell_refs_and_case_insensitivity():
    assert ev("A1 + A2") == 30
    assert ev("a1 * 2") == 20


def test_missing_ref_is_empty_string():
    assert ev("Z99") == ""


def test_blank_acts_as_zero_next_to_numbers():
    assert ev("Z99 + 5") == 5
    assert ev("5 - Z99") == 5
    assert ev("Z99 < 1") is True
    assert ev("'a' + Z99 * 0 * 0 if False else 'ok'") == "ok"


def test_ranges():
    assert ev("SUM(A1:A3)") == 60
    assert ev("AVG(A1:A3)") == 20
    assert ev("MIN(A1:A3)") == 10
    assert ev("MAX(A1:A3)") == 30
    assert ev("COUNT(A1:A3)") == 3
    assert ev("sum(a1:a3)") == 60  # lowercase everything


def test_range_skips_non_numeric():
    # A1=10 and A2=20 count; "hello" and the *string* "3" are skipped
    # (in a real sheet, Sheet.value_of coerces "3" to a number first)
    assert ev("SUM(A1:B2)") == 30


def test_mixed_args():
    assert ev("SUM(A1, A2, 5)") == 35


def test_string_functions():
    assert ev("LEN(B1)") == 5
    assert ev("CONCAT(B1, '!', A1)") == "hello!10"
    assert ev("LINES('a\\nb\\nc')") == 3
    assert ev("LINES('')") == 0


def test_round_and_abs():
    assert ev("ROUND(2.567, 2)") == 2.57
    assert ev("ROUND(2.5)") == 2
    assert isinstance(ev("ROUND(2.7)"), int)
    assert ev("ABS(-4)") == 4


def test_if():
    assert ev("IF(A1 > 5, 'big', 'small')") == "big"
    assert ev("IF(A1 > 50, 'big', 'small')") == "small"
    assert ev("IF(A1 > 50, 'big')") == ""


def test_comparisons_and_bool():
    assert ev("A1 < A2") is True
    assert ev("A1 == 10 and A2 == 20") is True
    assert ev("A1 > 100 or A2 > 5") is True
    assert ev("not (A1 > 100)") is True
    assert ev("1 < 2 < 3") is True
    assert ev("TRUE") is True and ev("false") is False


def test_conditional_expression():
    assert ev("'yes' if A1 == 10 else 'no'") == "yes"


def test_division_by_zero():
    with pytest.raises(FormulaError, match="DIV/0"):
        ev("1 / 0")


def test_unknown_name_and_function():
    with pytest.raises(FormulaError, match="unknown name"):
        ev("bogus + 1")
    with pytest.raises(FormulaError, match="unknown function"):
        ev("EXPLODE(1)")


def test_syntax_error():
    with pytest.raises(FormulaError, match="syntax"):
        ev("1 +")


@pytest.mark.parametrize(
    "attack",
    [
        "__import__('os').system('echo pwned')",
        "(1).__class__",
        "[1,2][0]",
        "{'a': 1}",
        "(lambda: 1)()",
        "A1.__doc__",
        "open('x')",
        "exec('1')",
    ],
)
def test_hostile_formulas_are_rejected(attack):
    with pytest.raises(FormulaError):
        ev(attack)


def test_extract_refs():
    assert extract_refs("A1 + B2 * 2") == {"A1", "B2"}
    assert extract_refs("SUM(A1:A3)") == {"A1", "A2", "A3"}
    assert extract_refs("IF(a1 > 0, b1, 1)") == {"A1", "B1"}
    assert extract_refs("1 + 2") == set()


def test_format_value():
    assert format_value(True) == "TRUE"
    assert format_value(False) == "FALSE"
    assert format_value(2.0) == "2"
    assert format_value(2.5) == "2.5"
    assert format_value("x") == "x"
    assert format_value(7) == "7"
