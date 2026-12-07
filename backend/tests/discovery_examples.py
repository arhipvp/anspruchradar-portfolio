"""Isolated synthetic discovery and transfer examples, never real eligibility rules."""

import copy

from check_examples import definition as case_definition
from check_examples import question, text


def semantic(company_id, key):
    return {
        "key": key,
        "version": 1,
        "scope": {"company_ids": [str(company_id)], "product_ids": [], "legal_entity_ids": []},
    }


def selected(category, company):
    return {
        "services": [str(category)],
        "companies": [str(company)],
        "has_contract": True,
        "product": "alpha",
        "benefits": ["account"],
        "since": "2024-01-01",
    }


def definition(category, company, other_company=None, extras=0):
    service, brand = str(category), str(company)
    selectors = [
        question(
            "services",
            "services",
            "Welche Testdienste nutzen Sie?",
            "Which test services do you use?",
            "companies",
        ),
        question(
            "companies",
            "companies",
            "Welche Testunternehmen möchten Sie prüfen?",
            "Which test companies would you like to explore?",
            "company_gate",
        ),
    ]
    case = case_definition()
    source = {node["id"]: node for node in case["nodes"] if node["type"] == "question"}
    nodes = selectors + [
        {
            "id": "company_gate",
            "type": "condition",
            "condition": {"op": "contains", "question": "companies", "value": brand},
            "explanation": text(
                "Nur der gewählte Testkontext wird befragt.",
                "Only the selected test context is questioned.",
            ),
            "on_true": "has_contract",
            "on_false": "done",
            "on_unknown": "has_contract",
        },
        {
            **copy.deepcopy(source["contract"]),
            "id": "has_contract",
            "next": "contract_gate",
            "semantic": semantic(brand, "synthetic_contract"),
        },
        {
            "id": "contract_gate",
            "type": "condition",
            "condition": {"op": "eq", "question": "has_contract", "value": True},
            "explanation": text(
                "Testvertrag als allgemeine Vorauswahl.", "Test contract as a broad preselection."
            ),
            "on_true": "product",
            "on_false": "done",
            "on_unknown": "done",
        },
        {
            **copy.deepcopy(source["product"]),
            "next": "benefits",
            "semantic": semantic(brand, "synthetic_product"),
        },
        {
            **copy.deepcopy(source["services"]),
            "id": "benefits",
            "next": "since",
            "semantic": semantic(brand, "synthetic_benefits"),
        },
        {
            **copy.deepcopy(source["since"]),
            "next": "extra_0" if extras else "done",
            "semantic": semantic(brand, "synthetic_since"),
        },
    ]
    for index in range(extras):
        nodes.append(
            question(
                f"extra_{index}",
                "bool",
                f"Synthetische Zusatzfrage {index + 1}?",
                f"Synthetic extra question {index + 1}?",
                f"extra_{index + 1}" if index + 1 < extras else "done",
                semantic=semantic(brand, f"extra_{index}"),
            )
        )
    nodes.append({"id": "done", "type": "candidates"})
    positive = selected(category, company)
    positive.update({f"extra_{index}": True for index in range(extras)})
    all_visited = ["services", "companies", "has_contract", "product", "benefits", "since"] + [
        f"extra_{index}" for index in range(extras)
    ]
    tests = [
        {"answers": positive, "visited_question_ids": all_visited},
        {
            "answers": {"services": [service], "companies": [brand], "has_contract": False},
            "visited_question_ids": all_visited[:3],
        },
        {
            "answers": {"services": None, "companies": None, "has_contract": None},
            "visited_question_ids": all_visited[:3],
        },
        {
            "answers": {
                "services": [service],
                "companies": [str(other_company or "00000000-0000-4000-8000-000000000099")],
            },
            "visited_question_ids": all_visited[:2],
        },
    ]
    return {
        "schema_version": 1,
        "start": "services",
        "services": [
            {"id": service, "label": text("Synthetische Bankdienste", "Synthetic banking services")}
        ],
        "nodes": nodes,
        "tests": tests,
    }


def interactive(company):
    value = case_definition()
    metadata = {
        "contract": "synthetic_contract",
        "product": "synthetic_product",
        "services": "synthetic_benefits",
        "since": "synthetic_since",
    }
    for node in value["nodes"]:
        if node["type"] == "question" and node["id"] in metadata:
            node["semantic"] = semantic(company, metadata[node["id"]])
    return value


def profile(category, company, *, transfer=True):
    return {
        "schema_version": 1,
        "service_ids": [str(category)],
        "company_ids": [str(company)],
        "product_ids": [],
        "legal_entity_ids": [],
        "questions": {
            "has_contract": 1,
            **({"product": 1, "benefits": 1, "since": 1} if transfer else {}),
        },
        "criteria": [
            {
                "condition": {"op": "eq", "question": "has_contract", "value": True},
                "explanation": text(
                    "Nur ein synthetischer Vorauswahlgrund. "
                    "Der konkrete Vertrag bleibt getrennt zu prüfen.",
                    "A synthetic preselection reason only. "
                    "The specific contract still needs its own check.",
                ),
                "source_indexes": [0],
            }
        ],
        "prefill": [
            {"from_question": a, "to_question": b}
            for a, b in (
                ("has_contract", "contract"),
                ("product", "product"),
                ("benefits", "services"),
                ("since", "since"),
            )
        ]
        if transfer
        else [],
        "tests": [{"answers": {"has_contract": raw}, "match": raw} for raw in (True, False, None)],
    }
