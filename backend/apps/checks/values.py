"""Strict scalar values. Missing answers and explicit unknown are different states."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

ID = re.compile(r"[a-z][a-z0-9_]{0,47}\Z")
DECIMAL = re.compile(r"-?(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,4})?\Z")
DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")


class DefinitionError(ValueError):
    pass


class AnswerError(ValueError):
    def __init__(self, question_id):
        self.question_id = question_id
        super().__init__("Invalid answer")


def value_for(question, value):
    if value is None:
        return None
    kind = question["answer_type"]
    try:
        if kind == "bool":
            if type(value) is not bool:
                raise ValueError
            return value
        if kind in {"enum", "list"}:
            options = {option["value"] for option in question["options"]}
            if kind == "enum":
                if not isinstance(value, str) or value not in options:
                    raise ValueError
            else:
                if not isinstance(value, list) or (
                    len(value) > 30 and not question.get("_dynamic_selector")
                ):
                    raise ValueError
                if any(not isinstance(item, str) or item not in options for item in value):
                    raise ValueError
                if len(set(value)) != len(value):
                    raise ValueError
                value = sorted(value)
            return value
        if kind == "integer":
            if type(value) is not int:
                raise ValueError
            result, low, high = value, question["min"], question["max"]
        elif kind == "decimal":
            if not isinstance(value, str) or not DECIMAL.fullmatch(value):
                raise ValueError
            result, low, high = Decimal(value), Decimal(question["min"]), Decimal(question["max"])
            if -result.as_tuple().exponent > question["scale"]:
                raise ValueError
        else:
            if not isinstance(value, str) or not DAY.fullmatch(value):
                raise ValueError
            result, low, high = (
                date.fromisoformat(value),
                date.fromisoformat(question["min"]),
                date.fromisoformat(question["max"]),
            )
        if not low <= result <= high:
            raise ValueError
        return result
    except (ValueError, TypeError, InvalidOperation, OverflowError) as error:
        raise AnswerError(question["id"]) from error
