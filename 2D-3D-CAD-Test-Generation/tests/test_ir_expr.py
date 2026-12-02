"""Feature IR v2, Task 1: plan expressions."""
import pytest

from pipeline.ir.expr import ExprError, dim_ids, evaluate, literals, parse, ungrounded_literals

DIMS = {"D001": 10.5, "D002": 9.002, "D003": 1.062, "D010": 0.0}


@pytest.mark.parametrize("src, value, ids", [
    ("D001", 10.5, {"D001"}),
    ("D001 / 2", 5.25, {"D001"}),
    ("(D001 - D002) / 2", (10.5 - 9.002) / 2, {"D001", "D002"}),
    ("-D003 / 2", -0.531, {"D003"}),
    ("0", 0.0, set()),
    (2, 2.0, set()),
    ("360 / 3", 120.0, set()),
    ("D001 * 0.5 + D003", 6.312, {"D001", "D003"}),
])
def test_evaluates_and_captures_dim_ids(src, value, ids):
    r = evaluate(src, DIMS)
    assert r.value == pytest.approx(value)
    assert r.dim_ids == frozenset(ids)
    assert dim_ids(src) == frozenset(ids)


@pytest.mark.parametrize("bad", [
    "", "__import__('os')", "D001 ** 2", "abs(D001)", "x + 1", "D1", "D001.real",
    "D001 if D002 else 0", "[D001]", "D001 // 2", "D001 % 2", "'5'", "True", "D001; D002",
])
def test_rejects_anything_outside_the_grammar(bad):
    with pytest.raises(ExprError):
        parse(bad)


def test_unknown_dimension_id():
    with pytest.raises(ExprError, match="unknown dimension id D999"):
        evaluate("D999 + 1", DIMS)


def test_division_by_zero():
    with pytest.raises(ExprError, match="division by zero"):
        evaluate("D001 / D010", DIMS)


def test_literals_and_grounding_rule():
    assert literals("D001 / 2 + 0.06") == {2.0, 0.06}
    assert ungrounded_literals("D001 / 2") == frozenset()
    assert ungrounded_literals("D001 / 2 + 0.06") == {0.06}
    assert ungrounded_literals("-1 * D003") == frozenset()
    # 1 and 2 are free only as scale factors; added/subtracted they are invented lengths
    assert ungrounded_literals("D002 / 2 - 1") == {1.0}
    assert ungrounded_literals("(D001 - D002) / 2 + 2") == {2.0}
    assert ungrounded_literals("1") == {1.0} and ungrounded_literals("0") == frozenset()
    assert ungrounded_literals("2 * D010 - 0") == frozenset()


# --- sin / cos / tan (degrees) and sqrt (2026-11-24: GPT-6.2 Astra typed out tan(15 deg)) --- #
def test_trig_of_a_printed_angle_is_traceable_and_needs_no_justification():
    from pipeline.ir.expr import dim_ids, evaluate, ungrounded_literals
    import math
    r = evaluate("D040 * tan(D013) + D038 * cos(D013 / 2)", {"D040": 2.0, "D013": 15.0, "D038": 1.0})
    assert r.value == pytest.approx(2 * math.tan(math.radians(15)) + math.cos(math.radians(7.5)))
    assert r.dim_ids == {"D040", "D013", "D038"}
    assert dim_ids("sqrt(D001) * sin(D002)") == {"D001", "D002"}      # function names are not D-IDs
    assert ungrounded_literals("D040 * tan(D013)") == frozenset()
    assert ungrounded_literals("D040 * 0.267949192431") == {0.267949192431}


@pytest.mark.parametrize("bad", ["exp(D001)", "tan(D001, 2)", "tan(x=D001)", "__import__('os')",
                                 "math.tan(D001)", "D001.real"])
def test_only_the_listed_functions_are_allowed(bad):
    from pipeline.ir.expr import ExprError, parse
    with pytest.raises(ExprError):
        parse(bad)


def test_domain_errors_are_expression_errors():
    from pipeline.ir.expr import ExprError, evaluate
    with pytest.raises(ExprError, match="sqrt"):
        evaluate("sqrt(0 - D001)", {"D001": 4.0})
