"""Explicit shared meaning, never inferred from text, brands or local question IDs."""


def signature(question):
    meaning = question.get("semantic")
    return {
        "semantic": {
            **meaning,
            "scope": {key: sorted(values) for key, values in meaning["scope"].items()},
        }
        if meaning
        else None,
        **{key: question[key] for key in ("answer_type", "min", "max", "scale") if key in question},
        "choices": sorted(option["value"] for option in question.get("options", [])),
    }


def compatible(source, target):
    left, right = signature(source), signature(target)
    return bool(left["semantic"]) and all(
        left[key] == right[key] for key in ("semantic", "answer_type", "choices")
    )
