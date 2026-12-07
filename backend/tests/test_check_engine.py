import copy
import json
from decimal import Decimal

import pytest
from check_examples import definition, estimate_answers, matching_answers

from apps.checks.calculations import calculate
from apps.checks.definitions import validate_definition
from apps.checks.engine import evaluate, truth
from apps.checks.values import AnswerError, DefinitionError

SOURCES = [{"access": "read"}]


@pytest.mark.parametrize("method", ["fee_times_count_v1", "price_difference_v1"])
def test_golden_definitions_every_node_branch_and_method(method):
    value = definition(method)
    assert validate_definition(value, SOURCES) == value
    result = evaluate(value, estimate_answers(method), "estimate")
    assert result["estimate_minor"] == 602
    assert result["outcome"] == "preliminary_match"


def test_missing_unknown_false_and_pruned_changed_branch():
    value = definition()
    assert evaluate(value, {})["question"]["id"] == "contract"
    result = evaluate(value, {"contract": None, "fee": "not even a valid hidden value"})
    assert result["outcome"] == "insufficient_data"
    assert result["canonical_answers"] == {"contract": None}
    result = evaluate(value, {**estimate_answers(), "contract": False}, "estimate")
    assert result["outcome"] == "not_match" and result["estimate_minor"] is None
    assert result["canonical_answers"] == {"contract": False}
    with pytest.raises(AnswerError):
        evaluate(value, {"private_unknown_key": "not accepted"})


@pytest.mark.parametrize(
    "qid,bad",
    [
        ("contract", 1),
        ("contract", "true"),
        ("product", "unknown-choice"),
        ("services", ["account", "account"]),
        ("services", "account"),
        ("since", "2024-02-30"),
        ("since", "20240101"),
        ("since", "1900-01-01"),
        ("fee", 2.5),
        ("fee", "NaN"),
        ("fee", "2,5"),
        ("fee", "0.00001"),
        ("fee", "1000001"),
        ("count", True),
        ("count", 1.5),
        ("count", "3"),
        ("count", -1),
    ],
)
def test_strict_types_and_bounds(qid, bad):
    with pytest.raises(AnswerError) as error:
        evaluate(definition(), {**estimate_answers(), qid: bad}, "estimate")
    assert error.value.question_id == qid


def test_three_valued_nested_operators_and_dates():
    value = definition()
    questions = {n["id"]: n for n in value["nodes"] if n["type"] == "question"}
    known = {"op": "eq", "question": "contract", "value": True}
    unknown = {"op": "eq", "question": "product", "value": "alpha"}
    assert truth({"op": "all", "args": [known, unknown]}, {"contract": False}, questions) is False
    assert truth({"op": "all", "args": [known, unknown]}, {"contract": True}, questions) is None
    assert truth({"op": "any", "args": [known, unknown]}, {"contract": True}, questions) is True
    assert truth({"op": "not", "arg": unknown}, {}, questions) is None
    assert (
        truth(
            {"op": "in", "question": "product", "value": ["alpha", "beta"]},
            {"product": "alpha"},
            questions,
        )
        is True
    )
    for op, expected in (("lt", False), ("lte", True), ("gt", False), ("gte", True)):
        assert (
            truth(
                {"op": op, "question": "since", "value": "2024-01-01"},
                matching_answers(),
                questions,
            )
            is expected
        )


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d.update(schema_version=True),
        lambda d: d.update(unexpected="private"),
        lambda d: d["nodes"][0].update(next="missing"),
        lambda d: d["nodes"][0].update(next="contract"),
        lambda d: d["nodes"][0]["label"].update(en=""),
        lambda d: d["nodes"][1]["condition"].update(op="eval"),
        lambda d: d["nodes"][1]["condition"].update(question="since"),
        lambda d: d["nodes"][1]["condition"].update(value="not a boolean"),
        lambda d: d["nodes"][1].update(source_indexes=[1]),
        lambda d: d["nodes"].append(copy.deepcopy(d["nodes"][0])),
        lambda d: d["nodes"].append({**d["nodes"][0], "id": "unreachable"}),
        lambda d: d["estimate"].update(method="arbitrary_python"),
        lambda d: d["estimate"]["inputs"].update(count="contract"),
        lambda d: d["estimate"].update(start="calculated"),
        lambda d: d["tests"].pop(),
        lambda d: d["tests"][0].update(outcome="not_match"),
        lambda d: d["tests"][0].update(mode={"bad": "shape"}),
        lambda d: d["tests"][-3].update(estimate_minor=603),
        lambda d: d["nodes"][0]["help"].update(en="x" * 65536),
    ],
)
def test_invalid_publication_definitions_are_rejected(change):
    value = definition()
    change(value)
    with pytest.raises(DefinitionError):
        validate_definition(value, SOURCES)


def test_depth_and_unread_sources_are_rejected():
    value = definition()
    expr = value["nodes"][1]["condition"]
    for _ in range(8):
        expr = {"op": "not", "arg": expr}
    value["nodes"][1]["condition"] = expr
    with pytest.raises(DefinitionError, match="bound"):
        validate_definition(value, SOURCES)
    with pytest.raises(DefinitionError, match="read"):
        validate_definition(definition(), [{"access": "restricted"}])


@pytest.mark.parametrize(
    "method,values,expected",
    [
        ("fee_times_count_v1", {"fee": Decimal("0"), "count": 3}, 0),
        ("fee_times_count_v1", {"fee": Decimal("0.005"), "count": 1}, 1),
        ("fee_times_count_v1", {"fee": Decimal("0.005"), "count": 3}, 2),
        ("fee_times_count_v1", {"fee": Decimal("1"), "count": 0}, 0),
        ("fee_times_count_v1", {"fee": None, "count": 1}, None),
        (
            "price_difference_v1",
            {"old_price": Decimal("3"), "new_price": Decimal("2"), "count": 1},
            None,
        ),
        (
            "price_difference_v1",
            {"old_price": Decimal("1"), "new_price": Decimal("1"), "count": 3},
            0,
        ),
        (
            "price_difference_v1",
            {"old_price": Decimal("0"), "new_price": Decimal("1000000"), "count": 1200},
            120000000000,
        ),
    ],
)
def test_decimal_rounding_zero_limits_and_missing_method_inputs(method, values, expected):
    assert calculate(method, values) == expected


def bounded_definition(question_count, node_count=None):
    value = definition()
    questions = sum(node["type"] == "question" for node in value["nodes"])
    for number in range(question_count - questions):
        node = {
            **copy.deepcopy(value["nodes"][0]),
            "id": f"extra_q_{number}",
            "next": value["start"],
        }
        value["start"] = node["id"]
        value["nodes"].append(node)
        for vector in value["tests"]:
            vector["answers"][node["id"]] = True
    contract = value["nodes"][0]
    while node_count and len(value["nodes"]) < node_count:
        node = {**copy.deepcopy(value["nodes"][1]), "id": f"extra_c_{len(value['nodes'])}"}
        for branch in ("true", "false", "unknown"):
            node["on_" + branch] = contract["next"]
        contract["next"] = node["id"]
        value["nodes"].append(node)
    return value


def test_question_and_node_limits_accept_boundary_and_reject_one_more():
    value = bounded_definition(50, 128)
    validate_definition(value, SOURCES)
    assert len(evaluate(value, value["tests"][0]["answers"])["visited_question_ids"]) <= 50
    with pytest.raises(DefinitionError, match="128"):
        validate_definition(bounded_definition(50, 129), SOURCES)
    with pytest.raises(DefinitionError, match="50"):
        validate_definition(bounded_definition(51), SOURCES)


def test_utf8_definition_size_exactly_64_kib_and_one_byte_over():
    value = bounded_definition(50)

    def size():
        return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))

    texts = []
    for node in value["nodes"]:
        texts.extend(
            item for item in node.values() if isinstance(item, dict) and set(item) == {"de", "en"}
        )
    for text in texts:
        needed = 65536 - size()
        if needed <= 0:
            break
        text["en"] += "x" * min(needed, 2000 - len(text["en"]))
    assert size() == 65536
    validate_definition(value, SOURCES)
    next(text for text in texts if len(text["en"]) < 2000)["en"] += "x"
    with pytest.raises(DefinitionError, match="64 KiB"):
        validate_definition(value, SOURCES)
