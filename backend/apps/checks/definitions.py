"""Version 1 editorial schema and graph validation, shared by preview and publication."""

import json
from datetime import date
from decimal import Decimal
from uuid import UUID

from .calculations import METHODS
from .engine import evaluate
from .values import DAY, DECIMAL, ID, AnswerError, DefinitionError, value_for

OUTCOMES = {"preliminary_match", "not_match", "insufficient_data"}
TYPES = {"bool", "enum", "list", "date", "integer", "decimal"}


def require(condition, message):
    if not condition:
        raise DefinitionError(message)


def fields(value, required, optional=()):
    require(isinstance(value, dict), "Expected an object.")
    require(set(required) <= set(value), "Required fields are missing.")
    require(set(value) <= set(required) | set(optional), "Unknown definition fields.")


def identifier(value):
    require(isinstance(value, str) and ID.fullmatch(value), "Invalid stable ID.")


def translated(value):
    fields(value, {"de", "en"})
    require(
        all(
            isinstance(text, str) and text.strip() and len(text) <= 2000 for text in value.values()
        ),
        "Complete bounded DE/EN text.",
    )


def references(value, sources):
    require(isinstance(value, list) and 1 <= len(value) <= 20, "Supply read source references.")
    require(
        all(type(index) is int and 0 <= index < len(sources) for index in value),
        "Invalid source index.",
    )
    require(len(set(value)) == len(value), "Duplicate source reference.")
    for index in value:
        source = sources[index]
        access = source["access"] if isinstance(source, dict) else source.access
        require(access == "read", "Rules and methods require read evidence.")


def validate_question(node):
    fields(
        node,
        {"id", "type", "answer_type", "label", "help", "next"},
        {"options", "min", "max", "scale", "semantic"},
    )
    if "semantic" in node:
        validate_semantic(node["semantic"])
    translated(node["label"])
    translated(node["help"])
    kind = node["answer_type"]
    require(isinstance(kind, str) and kind in TYPES, "Unknown question type.")
    if kind in {"enum", "list"}:
        options = node.get("options")
        require(isinstance(options, list) and 1 <= len(options) <= 30, "Supply bounded choices.")
        for option in options:
            fields(option, {"value", "label"})
            identifier(option["value"])
            translated(option["label"])
        require(
            len({option["value"] for option in options}) == len(options), "Duplicate choice ID."
        )
    else:
        require("options" not in node, "Choices do not belong to this type.")
    if kind in {"integer", "decimal", "date"}:
        require("min" in node and "max" in node, "Numeric and date bounds are required.")
        low, high = node["min"], node["max"]
        if kind == "integer":
            require(
                type(low) is int and type(high) is int and -(10**9) <= low <= high <= 10**9,
                "Invalid integer bounds.",
            )
        elif kind == "decimal":
            require(
                all(isinstance(v, str) and DECIMAL.fullmatch(v) for v in (low, high)),
                "Invalid decimal bounds.",
            )
            require(Decimal(low) <= Decimal(high), "Inverted bounds.")
            require(
                type(node.get("scale")) is int and 0 <= node["scale"] <= 4,
                "Decimal scale must be 0–4.",
            )
        else:
            require(
                all(isinstance(v, str) and DAY.fullmatch(v) for v in (low, high)),
                "Invalid date bounds.",
            )
            try:
                require(
                    date.fromisoformat(low) <= date.fromisoformat(high), "Inverted date bounds."
                )
            except ValueError as error:
                raise DefinitionError("Invalid calendar date.") from error
        try:
            value_for(node, low)
            value_for(node, high)
        except AnswerError as error:
            raise DefinitionError("Bounds do not match the question type.") from error
    else:
        require(not {"min", "max", "scale"} & set(node), "Unexpected bounds.")
    if kind != "decimal":
        require("scale" not in node, "Scale belongs only to decimals.")


def uuid_list(value, *, empty=True):
    require(isinstance(value, list) and len(value) <= 50, "Supply bounded UUID references.")
    require(empty or bool(value), "At least one UUID is required.")
    require(all(isinstance(key, str) for key in value), "UUID references must be strings.")
    try:
        require(all(str(UUID(key)) == key for key in value), "Use canonical UUID references.")
    except (ValueError, TypeError, AttributeError) as error:
        raise DefinitionError("Invalid UUID reference.") from error
    require(len(set(value)) == len(value), "Duplicate UUID reference.")


def validate_semantic(value):
    fields(value, {"key", "version", "scope"})
    identifier(value["key"])
    require(
        type(value["version"]) is int and 1 <= value["version"] <= 10000,
        "Invalid semantic version.",
    )
    fields(value["scope"], {"company_ids", "product_ids", "legal_entity_ids"})
    for refs in value["scope"].values():
        uuid_list(refs)


def expression_references(expression, questions, depth=1, budget=None):
    budget = [0] if budget is None else budget
    budget[0] += 1
    require(depth <= 8 and budget[0] <= 256, "Expression bound exceeded.")
    require(isinstance(expression, dict), "Expected a condition object.")
    op = expression.get("op")
    require(isinstance(op, str), "Condition operator required.")
    if op in {"all", "any"}:
        fields(expression, {"op", "args"})
        require(
            isinstance(expression["args"], list) and 1 <= len(expression["args"]) <= 16,
            "Supply bounded condition arguments.",
        )
        result = set()
        for child in expression["args"]:
            result |= expression_references(child, questions, depth + 1, budget)
        return result
    if op == "not":
        fields(expression, {"op", "arg"})
        return expression_references(expression["arg"], questions, depth + 1, budget)
    require(op in {"eq", "lt", "lte", "gt", "gte", "in", "contains"}, "Unknown condition operator.")
    fields(expression, {"op", "question", "value"})
    qid = expression["question"]
    identifier(qid)
    require(qid in questions, "Unknown question reference.")
    question, raw = questions[qid], expression["value"]
    require(raw is not None, "Use the explicit unknown branch, not a null comparison.")
    if op in {"lt", "lte", "gt", "gte"}:
        require(
            question["answer_type"] in {"integer", "decimal", "date"},
            "Ordering requires a numeric or date question.",
        )
    try:
        if op == "contains":
            require(question["answer_type"] == "list", "Contains requires a list.")
            value_for({**question, "answer_type": "enum"}, raw)
        elif op == "in":
            require(
                question["answer_type"] != "list" and isinstance(raw, list) and 1 <= len(raw) <= 30,
                "Invalid membership condition.",
            )
            for item in raw:
                require(item is not None, "Null constants are not allowed.")
                value_for(question, item)
        else:
            value_for(question, raw)
    except AnswerError as error:
        raise DefinitionError("Condition constant does not match its question.") from error
    return {qid}


def children(node):
    if node["type"] == "question":
        return [node["next"]]
    if node["type"] == "condition":
        return [node["on_" + branch] for branch in ("true", "false", "unknown")]
    return []


def flow(root, nodes, initial=None):
    order, visiting, reached = [], set(), set()

    def visit(key):
        identifier(key)
        require(key in nodes, "Unknown transition target.")
        require(key not in visiting, "Cycles are not allowed.")
        if key in reached:
            return
        visiting.add(key)
        for target in children(nodes[key]):
            visit(target)
        visiting.remove(key)
        reached.add(key)
        order.append(key)

    visit(root)
    parents = {key: [] for key in reached}
    for key in reached:
        for target in children(nodes[key]):
            parents[target].append(key)
    dominators = {}
    for key in reversed(order):
        incoming = parents[key]
        before = (
            set.intersection(*(dominators[parent] for parent in incoming))
            if incoming
            else set(initial or ())
        )
        dominators[key] = before | ({key} if nodes[key]["type"] == "question" else set())
    return reached, dominators


def validate_definition(value, sources, *, published=False, run_tests=True):
    try:
        editorial = (
            {k: v for k, v in value.items() if k != "source_ids"}
            if published and isinstance(value, dict)
            else value
        )
        size = len(json.dumps(editorial, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (ValueError, TypeError, RecursionError) as error:
        raise DefinitionError("Invalid JSON definition.") from error
    require(size <= 65536, "Definition exceeds 64 KiB.")
    fields(
        value,
        {"schema_version", "start", "nodes", "tests"},
        {"estimate", "source_ids"} if published else {"estimate"},
    )
    require(
        type(value["schema_version"]) is int and value["schema_version"] == 1,
        "Unsupported schema version.",
    )
    raw_nodes = value["nodes"]
    require(isinstance(raw_nodes, list) and 1 <= len(raw_nodes) <= 128, "Supply at most 128 nodes.")
    nodes, questions, used = {}, {}, {}
    for node in raw_nodes:
        require(isinstance(node, dict), "Expected a node object.")
        identifier(node.get("id"))
        require(node["id"] not in nodes, "Duplicate node ID.")
        nodes[node["id"]] = node
        if node.get("type") == "question":
            validate_question(node)
            questions[node["id"]] = node
        elif node.get("type") == "condition":
            fields(
                node,
                {
                    "id",
                    "type",
                    "condition",
                    "explanation",
                    "source_indexes",
                    "on_true",
                    "on_false",
                    "on_unknown",
                },
            )
        elif node.get("type") == "result":
            fields(node, {"id", "type", "outcome", "explanation", "source_indexes"})
            require(
                isinstance(node["outcome"], str) and node["outcome"] in OUTCOMES, "Unknown outcome."
            )
        elif node.get("type") == "estimate":
            fields(node, {"id", "type", "supported", "explanation", "source_indexes"})
            require(type(node["supported"]) is bool, "Explicit method applicability required.")
        else:
            raise DefinitionError("Unknown node type.")
        if node["type"] != "question":
            translated(node["explanation"])
            references(node["source_indexes"], sources)
    require(1 <= len(questions) <= 50, "Supply at most 50 questions.")
    for key, node in nodes.items():
        if node["type"] == "condition":
            used[key] = expression_references(node["condition"], questions)
    check_reached, check_dom = flow(value["start"], nodes)
    results = [nodes[key] for key in check_reached if not children(nodes[key])]
    require(
        all(node["type"] == "result" for node in results),
        "Check paths must end in explained results.",
    )
    require({node["outcome"] for node in results} == OUTCOMES, "All three outcomes are required.")
    reached, dom = set(check_reached), dict(check_dom)
    estimate = value.get("estimate")
    if estimate is not None:
        fields(
            estimate,
            {"start", "method", "inputs", "label", "period", "assumptions", "source_indexes"},
        )
        method = estimate["method"]
        require(isinstance(method, str) and method in METHODS, "Unknown method version.")
        for text in ("label", "period", "assumptions"):
            translated(estimate[text])
        references(estimate["source_indexes"], sources)
        fields(estimate["inputs"], set(METHODS[method]))
        for name, qid in estimate["inputs"].items():
            identifier(qid)
            require(
                qid in questions and questions[qid]["answer_type"] == METHODS[method][name],
                "Method input type mismatch.",
            )
            q = questions[qid]
            require(
                Decimal(str(q["min"])) >= 0
                and Decimal(str(q["max"])) <= (1200 if name == "count" else 1000000),
                "Method input bounds exceeded.",
            )
        initial = set.intersection(
            *(check_dom[node["id"]] for node in results if node["outcome"] == "preliminary_match")
        )
        calc_reached, calc_dom = flow(estimate["start"], nodes, initial)
        require(not check_reached & calc_reached, "Check and estimate flows must be separate.")
        for key in calc_reached:
            if not children(nodes[key]):
                require(
                    nodes[key]["type"] == "estimate", "Estimate flow needs an estimate terminal."
                )
                if nodes[key]["supported"]:
                    require(
                        set(estimate["inputs"].values()) <= calc_dom[key],
                        "Every method input must have been asked.",
                    )
        reached |= calc_reached
        dom.update(calc_dom)
    require(reached == set(nodes), "Unreachable nodes are not allowed.")
    for key, refs in used.items():
        require(
            refs <= dom[key], "Conditions may reference only already asked questions on every path."
        )
    if published:
        ids = value.get("source_ids")
        require(
            isinstance(ids, list)
            and all(isinstance(key, str) for key in ids)
            and len(ids) == len(sources)
            and len(set(ids)) == len(ids),
            "Invalid source snapshot mapping.",
        )
        try:
            for key in ids:
                UUID(key)
        except (ValueError, TypeError, AttributeError) as error:
            raise DefinitionError("Invalid source snapshot ID.") from error
    vectors = value["tests"]
    require(
        isinstance(vectors, list) and 3 <= len(vectors) <= 256, "Supply bounded golden scenarios."
    )
    if run_tests:
        tested_nodes, tested_edges, outcomes, estimates = set(), set(), set(), []
        for vector in vectors:
            fields(vector, {"mode", "answers", "outcome", "estimate_minor"})
            require(
                isinstance(vector["mode"], str) and vector["mode"] in {"check", "estimate"},
                "Invalid golden scenario mode.",
            )
            require(
                type(vector["estimate_minor"]) is int or vector["estimate_minor"] is None,
                "Expected integer cents or null.",
            )
            try:
                result = evaluate(value, vector["answers"], vector["mode"])
            except (AnswerError, ValueError) as error:
                raise DefinitionError("Invalid golden scenario.") from error
            require(
                result["question"] is None
                and result["outcome"] == vector["outcome"]
                and result["estimate_minor"] == vector["estimate_minor"],
                "Golden scenario mismatch.",
            )
            tested_nodes |= result["reached"]
            tested_edges |= result["edges"]
            outcomes.add(result["outcome"])
            if vector["mode"] == "estimate" and result["outcome"] == "preliminary_match":
                estimates.append(result["estimate_minor"])
        expected_edges = {(key, branch) for key in used for branch in ("true", "false", "unknown")}
        require(
            tested_nodes == reached and tested_edges == expected_edges and outcomes == OUTCOMES,
            "Golden scenarios must cover every node and condition branch.",
        )
        if estimate:
            require(
                any(amount is not None for amount in estimates) and None in estimates,
                "Test estimates both with and without an amount.",
            )
    return value
