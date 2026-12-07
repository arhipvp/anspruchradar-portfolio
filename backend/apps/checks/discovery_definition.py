"""Bounded discovery graphs and the editorial opt-in profile of one case."""

import json

from .definitions import (
    expression_references,
    fields,
    flow,
    identifier,
    references,
    require,
    translated,
    uuid_list,
    validate_question,
)
from .engine import truth
from .semantics import compatible, signature
from .values import AnswerError, DefinitionError, value_for

SELECTORS = {"services", "companies"}


def bounded(value):
    try:
        size = len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    except (TypeError, ValueError, RecursionError) as error:
        raise DefinitionError("Invalid bounded JSON definition.") from error
    require(size <= 65536, "Definition exceeds 64 KiB.")


def selector(node, values):
    return {
        **node,
        "answer_type": "list",
        "options": [{"value": key} for key in values],
        "_dynamic_selector": True,
    }


def selector_ids(value):
    """Constants and golden examples are validated UUIDs, never arbitrary option strings."""
    result = {key: set() for key in SELECTORS}

    def collect(expression):
        if isinstance(expression, dict):
            if isinstance(expression.get("question"), str) and expression["question"] in SELECTORS:
                raw = expression.get("value")
                values = raw if isinstance(raw, list) else [raw]
                uuid_list(values)
                result[expression["question"]].update(values)
            for child in expression.values():
                collect(child)
        elif isinstance(expression, list):
            for child in expression:
                collect(child)

    for node in value["nodes"]:
        if node["type"] == "condition":
            collect(node["condition"])
    for vector in value["tests"]:
        fields(vector, {"answers", "visited_question_ids"})
        require(isinstance(vector["answers"], dict), "Golden answers must be an object.")
        for key in SELECTORS:
            raw = vector["answers"].get(key)
            if raw is not None:
                uuid_list(raw)
                result[key].update(raw)
    return result


def validate_discovery(value, *, run_tests=True):
    bounded(value)
    fields(value, {"schema_version", "start", "services", "nodes", "tests"})
    require(
        type(value["schema_version"]) is int and value["schema_version"] == 1,
        "Unsupported discovery schema.",
    )
    require(
        isinstance(value["services"], list) and 1 <= len(value["services"]) <= 50,
        "Supply bounded services.",
    )
    services = []
    for service in value["services"]:
        fields(service, {"id", "label"})
        uuid_list([service["id"]])
        translated(service["label"])
        services.append(service["id"])
    require(len(set(services)) == len(services), "Duplicate service.")
    raw = value["nodes"]
    require(isinstance(raw, list) and 3 <= len(raw) <= 128, "Supply at most 128 nodes.")
    nodes, questions, used = {}, {}, {}
    for node in raw:
        require(isinstance(node, dict), "Expected a node.")
        identifier(node.get("id"))
        require(node["id"] not in nodes, "Duplicate node ID.")
        nodes[node["id"]] = node
        if node.get("type") == "question":
            require(isinstance(node.get("answer_type"), str), "Question type required.")
            if node.get("answer_type") in SELECTORS:
                fields(node, {"id", "type", "answer_type", "label", "help", "next"})
                require(node["id"] == node["answer_type"], "Selectors have stable reserved IDs.")
                translated(node["label"])
                translated(node["help"])
            else:
                require(
                    "semantic" in node, "Every shared question requires explicit meaning and scope."
                )
                validate_question(node)
            questions[node["id"]] = node
        elif node.get("type") == "condition":
            fields(
                node,
                {"id", "type", "condition", "explanation", "on_true", "on_false", "on_unknown"},
            )
            translated(node["explanation"])
        elif node.get("type") == "candidates":
            fields(node, {"id", "type"})
        else:
            raise DefinitionError("Unknown discovery node type.")
    require(2 <= len(questions) <= 50, "Supply at most 50 questions including selectors.")
    require(
        SELECTORS <= set(questions)
        and value["start"] == "services"
        and questions["services"]["next"] == "companies",
        "Start with services, then companies.",
    )
    require(all(questions[key]["answer_type"] == key for key in SELECTORS), "Invalid selector.")
    require(
        isinstance(value["tests"], list) and 3 <= len(value["tests"]) <= 256,
        "Supply bounded golden scenarios.",
    )
    ids = selector_ids(value)
    adapted = {
        key: selector(node, ids[key]) if key in SELECTORS else node
        for key, node in questions.items()
    }
    for key, node in nodes.items():
        if node["type"] == "condition":
            used[key] = expression_references(node["condition"], adapted)
    reached, dominators = flow(value["start"], nodes)
    require(reached == set(nodes), "Unreachable nodes are not allowed.")
    require(
        all(refs <= dominators[key] for key, refs in used.items()),
        "Conditions must reference previously asked questions.",
    )
    if run_tests:
        from .discovery_engine import traverse

        tested, edges = set(), set()
        for vector in value["tests"]:
            try:
                state = traverse(value, vector["answers"], ids)
            except (AnswerError, ValueError) as error:
                raise DefinitionError("Invalid golden answers.") from error
            require(
                state["question"] is None
                and state["visited_question_ids"] == vector["visited_question_ids"],
                "Golden path mismatch.",
            )
            tested |= state["reached"]
            edges |= state["edges"]
        require(
            tested == reached
            and edges == {(key, branch) for key in used for branch in ("true", "false", "unknown")},
            "Golden scenarios must cover every node and condition branch.",
        )
    return value


def scalar_questions(definition):
    return {
        node["id"]: node
        for node in definition["nodes"]
        if node["type"] == "question" and node["id"] not in SELECTORS
    }


def criteria_state(profile, answers, questions):
    states = [truth(rule["condition"], answers, questions) for rule in profile["criteria"]]
    return False if False in states else None if None in states else True


def validate_profile(
    value, definition, sources, context, check_definition, *, published=False, run_tests=True
):
    if value == {}:
        return value
    bounded(
        {key: item for key, item in value.items() if key not in {"question_specs", "source_ids"}}
        if published and isinstance(value, dict)
        else value
    )
    fields(
        value,
        {
            "schema_version",
            "service_ids",
            "company_ids",
            "product_ids",
            "legal_entity_ids",
            "questions",
            "criteria",
            "prefill",
            "tests",
        },
        {"question_specs", "source_ids"} if published else (),
    )
    require(
        type(value["schema_version"]) is int and value["schema_version"] == 1,
        "Unsupported profile schema.",
    )
    require(bool(definition), "Publish a discovery definition first.")
    questions = scalar_questions(definition)
    uuid_list(value["service_ids"], empty=False)
    require(
        set(value["service_ids"]) <= {item["id"] for item in definition["services"]},
        "Unknown profile service.",
    )
    for name, key in (
        ("companies", "company_ids"),
        ("products", "product_ids"),
        ("legal_entities", "legal_entity_ids"),
    ):
        uuid_list(value[key], empty=key != "company_ids")
        require(
            set(value[key]) <= {str(item["id"]) for item in context[name]},
            "Profile scope must belong to the publication.",
        )
    require(
        all(
            str(item["company_id"]) in value["company_ids"]
            for item in context["products"]
            if str(item["id"]) in value["product_ids"]
        ),
        "Product belongs to a different scoped company.",
    )
    require(
        isinstance(value["questions"], dict) and len(value["questions"]) <= 48,
        "Invalid question bindings.",
    )
    for key, version in value["questions"].items():
        require(
            key in questions
            and type(version) is int
            and version == questions[key]["semantic"]["version"],
            "Shared question version changed.",
        )
    require(
        isinstance(value["criteria"], list) and 1 <= len(value["criteria"]) <= 30,
        "Supply bounded explained criteria.",
    )
    used = set()
    for rule in value["criteria"]:
        fields(rule, {"condition", "explanation", "source_indexes"})
        translated(rule["explanation"])
        references(rule["source_indexes"], sources)
        used |= expression_references(rule["condition"], questions)
    require(
        isinstance(value["prefill"], list) and len(value["prefill"]) <= 48,
        "Invalid transfer mappings.",
    )
    targets = {n["id"]: n for n in check_definition.get("nodes", []) if n["type"] == "question"}
    mapped = set()
    for mapping in value["prefill"]:
        fields(mapping, {"from_question", "to_question"})
        source, target = mapping["from_question"], mapping["to_question"]
        require(
            isinstance(source, str)
            and source in questions
            and isinstance(target, str)
            and target in targets,
            "Unknown transfer question.",
        )
        require(
            target not in mapped and compatible(questions[source], targets[target]),
            "Transfer meaning, scope or type differs.",
        )
        mapped.add(target)
        used.add(source)
    require(used == set(value["questions"]), "Bind every used question and no unused questions.")
    for key in used:
        scope = questions[key]["semantic"]["scope"]
        require(
            all(set(scope[name]) <= set(value[name]) for name in scope),
            "A question belongs to a different scoped contract or product.",
        )
    if published:
        require(
            value.get("question_specs") == {key: signature(questions[key]) for key in used},
            "An active profile's question meaning or domain changed.",
        )
        uuid_list(value.get("source_ids"), empty=False)
        require(len(value["source_ids"]) == len(sources), "Invalid profile evidence mapping.")
    require(
        isinstance(value["tests"], list) and 3 <= len(value["tests"]) <= 256,
        "Supply profile golden scenarios.",
    )
    if not run_tests:
        return value
    states = set()
    for vector in value["tests"]:
        fields(vector, {"answers", "match"})
        require(
            vector["match"] is None or type(vector["match"]) is bool,
            "Invalid expected candidate state.",
        )
        require(
            isinstance(vector["answers"], dict) and set(vector["answers"]) <= used,
            "Unknown golden question.",
        )
        try:
            canonical = {
                key: value_for(questions[key], raw) for key, raw in vector["answers"].items()
            }
            state = criteria_state(value, canonical, questions)
        except AnswerError as error:
            raise DefinitionError("Invalid profile golden answer.") from error
        require(state is vector["match"], "Profile golden scenario mismatch.")
        states.add(state)
    require(
        states == {True, False, None}, "Profile scenarios must cover match, exclusion and unknown."
    )
    return value
