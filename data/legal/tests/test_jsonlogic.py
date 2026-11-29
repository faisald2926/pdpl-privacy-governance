import pytest

from jsonlogic import JsonLogicError, evaluate, validate, var_paths

U = None  # unknown


@pytest.mark.parametrize("a,b,and_,or_", [
    (True, True, True, True), (True, False, False, True), (True, U, U, True),
    (False, U, False, U), (U, U, U, U), (False, False, False, False),
])
def test_kleene_truth_tables(a, b, and_, or_):
    data = {"a": a, "b": b}
    assert evaluate({"and": [{"var": "a"}, {"var": "b"}]}, data) is and_
    assert evaluate({"or": [{"var": "a"}, {"var": "b"}]}, data) is or_


def test_unknown_propagates_through_comparisons_and_not():
    assert evaluate({"==": [{"var": "x"}, 1]}, {}) is None
    assert evaluate({"!": {"var": "x"}}, {}) is None
    assert evaluate({"in": ["a", {"var": "x"}]}, {}) is None
    assert evaluate({"in": [{"var": "x"}, ["a"]]}, {"x": "a"}) is True


def test_empty_list_is_falsy_and_missing_is_definite():
    assert evaluate({"!": {"var": "l"}}, {"l": []}) is True
    assert evaluate({"missing": ["a", "b"]}, {"a": 1}) == ["b"]
    assert evaluate({"!": {"missing": ["a"]}}, {"a": 1}) is True


def test_nested_paths_and_literals():
    assert evaluate({"var": "derived.flag"}, {"derived": {"flag": True}}) is True
    assert evaluate(True, {}) is True


def test_disallowed_operator_is_rejected():
    with pytest.raises(JsonLogicError):
        evaluate({"if": [True, 1, 2]}, {})
    assert validate({"if": [True, 1, 2]})


def test_var_paths_collects_var_and_missing():
    logic = {"and": [{"var": "a.b"}, {"!": {"missing": ["c", "d"]}}, {"in": ["x", {"var": "e"}]}]}
    assert var_paths(logic) == {"a.b", "c", "d", "e"}
