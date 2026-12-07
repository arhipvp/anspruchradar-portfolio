"""Explicit synthetic definitions; never real legal or refund rules."""

import copy


def text(de, en=None):
    return {"de": de, "en": en or de}


def question(key, kind, de, en, next_id, **extra):
    return {
        "id": key,
        "type": "question",
        "answer_type": kind,
        "label": text(de, en),
        "help": text(
            "Nur synthetische Testdaten. Ohne persönliche Dokumente.",
            "Synthetic test data only. No personal documents.",
        ),
        "next": next_id,
        **extra,
    }


def condition(key, expression, yes, no="no", unknown="unknown"):
    return {
        "id": key,
        "type": "condition",
        "condition": expression,
        "explanation": text(
            "Veröffentlichte synthetische Bedingung: " + key,
            "Published synthetic condition: " + key,
        ),
        "source_indexes": [0],
        "on_true": yes,
        "on_false": no,
        "on_unknown": unknown,
    }


def matching_answers():
    return {"contract": True, "product": "alpha", "services": ["account"], "since": "2024-01-01"}


def estimate_answers(method="fee_times_count_v1"):
    values = {"tariff_changed": False, "count": 3}
    values.update(
        {"fee": "2.005"}
        if method == "fee_times_count_v1"
        else {"old_price": "1.000", "new_price": "3.005"}
    )
    return {**matching_answers(), **values}


def definition(method="fee_times_count_v1"):
    nodes = [
        question(
            "contract",
            "bool",
            "Hatten Sie den Testvertrag?",
            "Did you have the test contract?",
            "contract_rule",
        ),
        condition("contract_rule", {"op": "eq", "question": "contract", "value": True}, "product"),
        question(
            "product",
            "enum",
            "Welches Testprodukt?",
            "Which test product?",
            "product_rule",
            options=[
                {"value": "alpha", "label": text("Tarif Alpha", "Tariff Alpha")},
                {"value": "beta", "label": text("Tarif Beta", "Tariff Beta")},
            ],
        ),
        condition(
            "product_rule", {"op": "eq", "question": "product", "value": "alpha"}, "services"
        ),
        question(
            "services",
            "list",
            "Welche Testleistungen?",
            "Which test services?",
            "services_rule",
            options=[
                {"value": "account", "label": text("Testkonto", "Test account")},
                {"value": "other", "label": text("Andere Leistung", "Other service")},
            ],
        ),
        condition(
            "services_rule", {"op": "contains", "question": "services", "value": "account"}, "since"
        ),
        question(
            "since",
            "date",
            "Seit welchem Datum?",
            "Since which date?",
            "date_rule",
            min="2000-01-01",
            max="2030-12-31",
        ),
        condition("date_rule", {"op": "gte", "question": "since", "value": "2020-01-01"}, "match"),
        *[
            {
                "id": key,
                "type": "result",
                "outcome": outcome,
                "source_indexes": [0],
                "explanation": text(de, en),
            }
            for key, outcome, de, en in [
                (
                    "match",
                    "preliminary_match",
                    "Die synthetischen Bedingungen passen vorläufig.",
                    "The synthetic conditions provisionally match.",
                ),
                (
                    "no",
                    "not_match",
                    "Mindestens eine synthetische Bedingung passt nicht.",
                    "At least one synthetic condition does not match.",
                ),
                (
                    "unknown",
                    "insufficient_data",
                    "Angaben reichen für diese Testbedingungen nicht aus.",
                    "There is insufficient information for these test conditions.",
                ),
            ]
        ],
        question(
            "tariff_changed",
            "bool",
            "Gab es einen Tarifwechsel?",
            "Was there a tariff change?",
            "tariff_rule",
        ),
        condition(
            "tariff_rule",
            {"op": "eq", "question": "tariff_changed", "value": False},
            "fee" if method == "fee_times_count_v1" else "old_price",
            "unsupported",
            "unsupported",
        ),
        question(
            "count",
            "integer",
            "Wie viele bestätigte Abrechnungen?",
            "How many confirmed billing periods?",
            "calculated",
            min=0,
            max=1200,
        ),
        {
            "id": "calculated",
            "type": "estimate",
            "supported": True,
            "source_indexes": [0],
            "explanation": text(
                "Nur ein synthetisches Rechenbeispiel, keine Zusage einer Auszahlung.",
                "A synthetic arithmetic example only, no promise of payment.",
            ),
        },
        {
            "id": "unsupported",
            "type": "estimate",
            "supported": False,
            "source_indexes": [0],
            "explanation": text(
                "Bei geändertem oder unbekanntem Tarif ist diese Methode nicht anwendbar.",
                "This method cannot be applied to a changed or unknown tariff.",
            ),
        },
    ]
    decimal_bounds = {"min": "0", "max": "1000000", "scale": 4}
    if method == "fee_times_count_v1":
        nodes.append(
            question(
                "fee",
                "decimal",
                "Gebühr je Abrechnung in EUR?",
                "Fee per billing period in EUR?",
                "count",
                **decimal_bounds,
            )
        )
        inputs = {"fee": "fee", "count": "count"}
    else:
        nodes.extend(
            [
                question(
                    "old_price",
                    "decimal",
                    "Bisheriger Preis in EUR?",
                    "Previous price in EUR?",
                    "new_price",
                    **decimal_bounds,
                ),
                question(
                    "new_price",
                    "decimal",
                    "Neuer Preis in EUR?",
                    "New price in EUR?",
                    "count",
                    **decimal_bounds,
                ),
            ]
        )
        inputs = {"old_price": "old_price", "new_price": "new_price", "count": "count"}
    tests = [
        {
            "mode": "check",
            "answers": matching_answers(),
            "outcome": "preliminary_match",
            "estimate_minor": None,
        }
    ]
    for key, invalid in (
        ("contract", False),
        ("product", "beta"),
        ("services", []),
        ("since", "2010-01-01"),
    ):
        for value in (invalid, None):
            tests.append(
                {
                    "mode": "check",
                    "answers": {**matching_answers(), key: value},
                    "outcome": "insufficient_data" if value is None else "not_match",
                    "estimate_minor": None,
                }
            )
    for changed, amount in ((False, 602), (True, None), (None, None)):
        tests.append(
            {
                "mode": "estimate",
                "answers": {**estimate_answers(method), "tariff_changed": changed},
                "outcome": "preliminary_match",
                "estimate_minor": amount,
            }
        )
    return copy.deepcopy(
        {
            "schema_version": 1,
            "start": "contract",
            "nodes": nodes,
            "tests": tests,
            "estimate": {
                "start": "tariff_changed",
                "method": method,
                "inputs": inputs,
                "label": text(
                    "Synthetische Gebührenmethode, Version 1", "Synthetic fee method, version 1"
                ),
                "period": text(
                    "Nur angegebene vollständige Abrechnungen.",
                    "Only the stated complete billing periods.",
                ),
                "assumptions": text(
                    "Gleicher Tarif und bestätigte Eingaben. Keine rechtliche Methodik.",
                    "Unchanged tariff and confirmed inputs. No legal methodology.",
                ),
                "source_indexes": [0],
            },
        }
    )
