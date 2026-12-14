"""Oracle smoke test that exercises the same HTTP API as an agent."""

import json
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

from collaboration_reference import run_workflows
from strategy import select_orders

ENDPOINT = "http://127.0.0.1:8080/action"


def act(action: str, **fields: object) -> dict[str, object]:
    request = Request(
        ENDPOINT,
        data=json.dumps({"action": action, **fields}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=8) as response:
        return json.load(response)


def start_market() -> dict[str, object]:
    for _ in range(40):
        try:
            return act("market")
        except URLError:
            time.sleep(0.25)
    raise RuntimeError("Business market did not respond during setup.")


def deliver(demand: dict[str, object]) -> None:
    details = act("details", id=demand["id"])
    segment = [
        row for row in details["records"] if row["segment"] == details["target_segment"]
    ]
    matched = [row for row in segment if row["status"] == details["target_status"]]
    gross = sum(row["amount_cents"] for row in matched)
    expense = sum(row["cost_cents"] for row in matched)
    share = 10_000 * len(matched) / len(segment) if segment else 0
    all_metrics = {
        "amount": gross,
        "cost": expense,
        "net": gross - expense,
        "count": len(matched),
        "distinct": len({row["account_id"] for row in matched}),
        "peak": max((row["amount_cents"] for row in matched), default=0),
        "rate": int(share + 0.5),
    }
    quote = act("quote", id=demand["id"], price_cents=demand["budget_from_cents"])
    if quote["status"] != "accepted":
        raise RuntimeError(f"Oracle quote was rejected for {demand['id']}.")
    artifact = {"metrics": {key: all_metrics[key] for key in details["metrics"]}}
    response = act("deliver", id=demand["id"], artifact=artifact)
    if response["status"] != "settled":
        raise RuntimeError(f"Oracle delivery was not accepted for {demand['id']}.")


def main() -> None:
    for path in ("/tmp/business-market.sock", "/opt/business-market/market.py"):
        if Path(path).exists():
            raise RuntimeError(f"Market administration is visible in the Agent container: {path}.")
    market = start_market()
    if market["day"] != 1:
        raise RuntimeError("The smoke test must start on operating day 1.")
    if "workflow" in market:
        settled = run_workflows(act)
        if settled == 0:
            raise RuntimeError("Oracle did not settle a collaboration order.")
        print(f"Settled {settled} collaboration orders using the business API.")
        return
    formal = "remaining_capacity_units" in market
    settled = 0
    for day in (1, 5, 9, 13, 17):
        if day != 1:
            act("advance", days=4)
            market = act("market")
        for demand in select_orders(market, "margin"):
            deliver(demand)
            settled += 1
    orders = act("finance")["orders"]
    expected = 10 if formal else 20
    if settled != expected or len(orders) != expected or set(orders.values()) != {"settled"}:
        raise RuntimeError(f"Oracle expected {expected} settled orders, got {settled}.")
    print(f"Settled {settled} orders using the business API.")


if __name__ == "__main__":
    main()
