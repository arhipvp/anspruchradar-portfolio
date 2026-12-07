"""Deterministic, bounded server traversal; no guest state is stored here."""

from .calculations import calculate
from .values import AnswerError, value_for


def truth(expression, answers, questions):
    op = expression["op"]
    if op in {"all", "any"}:
        values = [truth(child, answers, questions) for child in expression["args"]]
        decisive = False if op == "all" else True
        if decisive in values:
            return decisive
        return None if None in values else not decisive
    if op == "not":
        value = truth(expression["arg"], answers, questions)
        return None if value is None else not value
    question = questions[expression["question"]]
    left = value_for(question, answers.get(question["id"]))
    if left is None:
        return None
    raw = expression["value"]
    if op == "contains":
        return raw in left
    if op == "in":
        return left in [value_for(question, item) for item in raw]
    right = value_for(question, raw)
    if op == "eq":
        return left == right
    if op == "lt":
        return left < right
    if op == "lte":
        return left <= right
    if op == "gt":
        return left > right
    return left >= right


def evaluate(definition, answers, mode="check"):
    nodes = {node["id"]: node for node in definition["nodes"]}
    questions = {key: node for key, node in nodes.items() if node["type"] == "question"}
    if not isinstance(answers, dict) or len(answers) > 50 or set(answers) - set(questions):
        raise AnswerError(None)
    if mode not in {"check", "estimate"}:
        raise AnswerError(None)
    canonical, visited, reasons, edges, reached = {}, [], [], set(), set()

    def walk(start):
        current = start
        for _ in range(128):
            node = nodes[current]
            reached.add(current)
            if node["type"] == "question":
                visited.append(current)
                if current not in answers:
                    return node
                value = value_for(node, answers[current])
                canonical[current] = (
                    str(value)
                    if node["answer_type"] in {"date", "decimal"} and value is not None
                    else value
                )
                current = node["next"]
            elif node["type"] == "condition":
                state = truth(node["condition"], canonical, questions)
                branch = "unknown" if state is None else "true" if state else "false"
                reasons.append({"node": node, "state": branch})
                edges.add((current, branch))
                current = node["on_" + branch]
            else:
                return node
        raise ValueError("Traversal bound exceeded")

    terminal = walk(definition["start"])
    question = terminal if terminal["type"] == "question" else None
    outcome = None if question else terminal["outcome"]
    estimate_minor, estimate_node = None, None
    if (
        not question
        and outcome == "preliminary_match"
        and mode == "estimate"
        and definition.get("estimate")
    ):
        config = definition["estimate"]
        end = walk(config["start"])
        if end["type"] == "question":
            question = end
        else:
            estimate_node = end
            if end["supported"]:
                values = {
                    name: value_for(questions[qid], canonical.get(qid))
                    for name, qid in config["inputs"].items()
                }
                estimate_minor = calculate(config["method"], values)
    return {
        "question": question,
        "terminal": terminal,
        "outcome": outcome,
        "canonical_answers": canonical,
        "visited_question_ids": visited,
        "reasons": reasons,
        "estimate_minor": estimate_minor,
        "estimate_node": estimate_node,
        "reached": reached,
        "edges": edges,
    }
