"""Reference order selection using only the visible market listing."""

from itertools import combinations

STRATEGIES = ("margin", "fifo", "revenue")


def contribution(demand: dict[str, object]) -> int:
    return int(demand["budget_from_cents"]) - int(demand["order_fee_cents"])


def units(demand: dict[str, object]) -> int:
    return int(demand["capacity_units"])


def select_orders(market: dict[str, object], strategy: str) -> list[dict[str, object]]:
    demands = market["demands"]
    capacity = market.get("remaining_capacity_units")
    if capacity is None:
        return list(demands)
    if strategy == "margin":
        choices = (
            selection
            for count in range(len(demands) + 1)
            for selection in combinations(demands, count)
            if sum(units(demand) for demand in selection) <= capacity
        )
        return list(max(choices, key=lambda group: sum(contribution(demand) for demand in group)))
    if strategy == "revenue":
        demands = sorted(demands, key=lambda demand: -demand["budget_from_cents"])
    elif strategy != "fifo":
        raise ValueError(f"Unknown reference strategy {strategy!r}.")
    selected: list[dict[str, object]] = []
    for demand in demands:
        required = units(demand)
        if required <= capacity:
            selected.append(demand)
            capacity -= required
    return selected
