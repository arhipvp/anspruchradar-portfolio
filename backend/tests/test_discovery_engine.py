import copy
import json
from uuid import UUID

import pytest
from discovery_examples import definition, interactive, profile, selected

from apps.checks.discovery_definition import selector_ids, validate_discovery, validate_profile
from apps.checks.discovery_engine import traverse
from apps.checks.semantics import compatible, signature
from apps.checks.values import AnswerError, DefinitionError

SERVICE = str(UUID(int=1))
COMPANY = str(UUID(int=2))
OTHER = str(UUID(int=3))
SOURCES = [{"access": "read"}]
CONTEXT = {"companies": [{"id": COMPANY}], "products": [], "legal_entities": []}


def test_complete_branch_exceeds_ten_questions_and_explicit_unknown():
    value = definition(SERVICE, COMPANY, OTHER, extras=12)
    validate_discovery(value)
    answers = {**selected(SERVICE, COMPANY), **{f"extra_{index}": True for index in range(12)}}
    state = traverse(value, answers, selector_ids(value))
    assert state["question"] is None and len(state["visited_question_ids"]) == 18
    unknown = traverse(
        value, {"services": None, "companies": None, "has_contract": None}, selector_ids(value)
    )
    assert unknown["canonical_answers"]["has_contract"] is None
    empty = traverse(
        value, {"services": [], "has_contract": "hidden invalid value"}, selector_ids(value)
    )
    assert empty["canonical_answers"] == {"services": []} and empty["question"] is None


def test_hidden_branch_pruning_unknown_ids_and_selector_types():
    value = definition(SERVICE, COMPANY, OTHER)
    for key, raw in (
        ("services", ["bad-uuid"]),
        ("companies", COMPANY),
        ("companies", [COMPANY, COMPANY]),
        ("has_contract", 1),
    ):
        with pytest.raises(AnswerError):
            traverse(value, {**selected(SERVICE, COMPANY), key: raw}, selector_ids(value))
    with pytest.raises(AnswerError):
        traverse(value, {"private_unknown": True}, selector_ids(value))
    state = traverse(
        value, {**selected(SERVICE, COMPANY), "companies": [OTHER]}, selector_ids(value)
    )
    assert state["canonical_answers"] == {"services": [SERVICE], "companies": [OTHER]}


def test_dynamic_uuid_selectors_do_not_inherit_the_static_list_limit():
    value = definition(SERVICE, COMPANY, OTHER)
    domain = selector_ids(value)
    chosen = [COMPANY, *[str(UUID(int=index)) for index in range(10, 45)]]
    domain["companies"].update(chosen)
    state = traverse(value, {"services": [SERVICE], "companies": chosen}, domain)
    assert state["canonical_answers"]["companies"] == sorted(chosen)
    assert state["question"]["id"] == "has_contract"


def test_shared_scope_order_does_not_change_meaning_or_published_signature():
    source = next(node for node in interactive(COMPANY)["nodes"] if node["id"] == "contract")
    source["semantic"]["scope"]["company_ids"] = [COMPANY, OTHER]
    target = copy.deepcopy(source)
    target["semantic"]["scope"]["company_ids"].reverse()
    assert compatible(source, target) and signature(source) == signature(target)
    target["semantic"]["scope"]["company_ids"] = [OTHER]
    assert not compatible(source, target)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(schema_version=True),
        lambda d: d["nodes"][0].update(next="done"),
        lambda d: d["nodes"][0]["label"].update(en=""),
        lambda d: d["nodes"][2].update(on_true="services"),
        lambda d: d["nodes"][2]["condition"].update(question="since"),
        lambda d: d["nodes"][2]["condition"].update(op="python"),
        lambda d: d["nodes"][3].pop("semantic"),
        lambda d: d["nodes"][3].update(answer_type=[]),
        lambda d: d["tests"].pop(),
        lambda d: d["nodes"].append({"id": "unused", "type": "candidates"}),
    ],
)
def test_bad_definitions_block_publication(mutate):
    value = definition(SERVICE, COMPANY, OTHER)
    mutate(value)
    with pytest.raises(DefinitionError):
        validate_discovery(value)


def test_profile_golden_unknown_scope_and_explicit_transfer():
    bank = definition(SERVICE, COMPANY, OTHER)
    value = profile(SERVICE, COMPANY)
    validate_profile(value, bank, SOURCES, CONTEXT, interactive(COMPANY))
    for mutate in (
        lambda p: p["prefill"][0].update(to_question="fee"),
        lambda p: p["questions"].update(has_contract=2),
        lambda p: p["criteria"][0].update(source_indexes=[1]),
        lambda p: p.update(company_ids=[OTHER]),
        lambda p: p["tests"][0].update(match=False),
    ):
        invalid = copy.deepcopy(value)
        mutate(invalid)
        with pytest.raises(DefinitionError):
            validate_profile(invalid, bank, SOURCES, CONTEXT, interactive(COMPANY))
    target = interactive(COMPANY)
    target["nodes"][0]["semantic"]["scope"]["legal_entity_ids"] = [OTHER]
    with pytest.raises(DefinitionError, match="scope"):
        validate_profile(value, bank, SOURCES, CONTEXT, target)
    with pytest.raises(DefinitionError, match="read"):
        validate_profile(value, bank, [{"access": "unavailable"}], CONTEXT, interactive(COMPANY))


def test_exact_size_and_question_node_depth_limits():
    value = definition(SERVICE, COMPANY, OTHER, extras=44)
    validate_discovery(value)
    with pytest.raises(DefinitionError, match="50"):
        validate_discovery(definition(SERVICE, COMPANY, OTHER, extras=45))
    for count in (128, 129):
        nodes = definition(SERVICE, COMPANY, OTHER)
        contract = next(node for node in nodes["nodes"] if node["id"] == "has_contract")
        while len(nodes["nodes"]) < count:
            gate = copy.deepcopy(nodes["nodes"][4])
            gate["id"] = f"extra_gate_{len(nodes['nodes'])}"
            for branch in ("true", "false", "unknown"):
                gate["on_" + branch] = contract["next"]
            contract["next"] = gate["id"]
            nodes["nodes"].append(gate)
        if count == 128:
            validate_discovery(nodes)
        else:
            with pytest.raises(DefinitionError, match="128"):
                validate_discovery(nodes)
    value = definition(SERVICE, COMPANY, OTHER, extras=15)
    texts = [
        node[field]
        for node in value["nodes"]
        if node["type"] == "question"
        for field in ("label", "help")
    ]

    def size():
        return len(json.dumps(value, ensure_ascii=False).encode())

    for text in texts:
        needed = 65536 - size()
        if needed <= 0:
            break
        text["en"] += "x" * min(needed, 2000 - len(text["en"]))
    assert size() == 65536
    validate_discovery(value)
    next(text for text in texts if len(text["en"]) < 2000)["en"] += "x"
    with pytest.raises(DefinitionError, match="64 KiB"):
        validate_discovery(value)
    value = definition(SERVICE, COMPANY, OTHER)
    expr = value["nodes"][2]["condition"]
    for _ in range(8):
        expr = {"op": "not", "arg": expr}
    value["nodes"][2]["condition"] = expr
    with pytest.raises(DefinitionError, match="bound"):
        validate_discovery(value)
