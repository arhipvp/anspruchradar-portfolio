"""Replay the full selected branch; membership is an editorial preselection only."""

from .discovery_definition import SELECTORS, selector
from .engine import truth
from .values import AnswerError, value_for


def traverse(definition, answers, domains):
    nodes = {node["id"]: node for node in definition["nodes"]}
    questions = {
        key: selector(node, domains[key]) if key in SELECTORS else node
        for key, node in nodes.items()
        if node["type"] == "question"
    }
    if not isinstance(answers, dict) or len(answers) > 50 or set(answers) - set(questions):
        raise AnswerError(None)
    canonical, visited, reached, edges = {}, [], set(), set()
    current = definition["start"]
    for _ in range(128):
        node = nodes[current]
        reached.add(current)
        if node["type"] == "question":
            visited.append(current)
            if current not in answers:
                return {
                    "question": node,
                    "canonical_answers": canonical,
                    "visited_question_ids": visited,
                    "reached": reached,
                    "edges": edges,
                }
            raw = answers[current]
            if current in SELECTORS and raw is not None:
                if (
                    not isinstance(raw, list)
                    or any(not isinstance(key, str) or key not in domains[current] for key in raw)
                    or len(set(raw)) != len(raw)
                ):
                    raise AnswerError(current)
            value = value_for(questions[current], raw)
            canonical[current] = (
                str(value)
                if value is not None and node["answer_type"] in {"decimal", "date"}
                else value
            )
            # An explicit empty selection is not unknown and has no candidate branch.
            if current in SELECTORS and value == []:
                break
            current = node["next"]
        elif node["type"] == "condition":
            state = truth(node["condition"], canonical, questions)
            branch = "unknown" if state is None else "true" if state else "false"
            edges.add((current, branch))
            current = node["on_" + branch]
        else:
            break
    else:
        raise ValueError("Traversal bound exceeded")
    return {
        "question": None,
        "canonical_answers": canonical,
        "visited_question_ids": visited,
        "reached": reached,
        "edges": edges,
    }
