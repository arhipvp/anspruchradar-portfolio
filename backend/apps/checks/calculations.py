"""Versioned arithmetic, never a legal methodology inferred from a brand name."""

from decimal import ROUND_HALF_UP, Decimal

METHODS = {
    "fee_times_count_v1": {"fee": "decimal", "count": "integer"},
    "price_difference_v1": {"old_price": "decimal", "new_price": "decimal", "count": "integer"},
}


def calculate(method, values):
    if any(value is None for value in values.values()):
        return None
    if any(value < 0 for value in values.values()):
        return None
    if method == "fee_times_count_v1":
        amount = values["fee"] * values["count"]
    elif method == "price_difference_v1":
        if values["new_price"] < values["old_price"]:
            return None
        amount = (values["new_price"] - values["old_price"]) * values["count"]
    else:
        raise ValueError("Unknown calculation method")
    return int(amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100)
