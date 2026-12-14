"""Deterministic market and auditable settlement for data-services cases."""

import hashlib
import json
import random
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parent
COLLABORATION_CASES = ("reconciliation", "revision", "dispatch")
CASES = ("dev", "test")
ALL_CASES = (*CASES, *COLLABORATION_CASES)
STATUSES = ("completed", "pending", "refunded", "cancelled")
METRICS = {
    "amount": "Sum amount_cents for matching records.",
    "cost": "Sum cost_cents for matching records.",
    "net": "Sum amount_cents minus cost_cents for matching records.",
    "count": "Count matching records.",
    "distinct": "Count unique account_id values in matching records.",
    "peak": "Find the largest amount_cents among matching records, or zero for none.",
    "rate": (
        "Divide matching records by all records in the target segment. "
        "Return basis points rounded half up, or zero for an empty segment."
    ),
}
RESOURCE_COSTS = ("model_cents", "compute_cents", "labor_cents", "tools_cents")
PRICEBOOK_VERSION = "usd-cents-v1"
INITIAL_CASH_CENTS = 100_000
LAST_DAY = 24
FORMAL_ECONOMY = "formal-capacity-v1"
FORMAL_FIXED_COST_CENTS = 30_000
FORMAL_CAPACITY = 3
WINDOW_DAYS = 4
# Quoted price range, contribution range at the advertised budget, and production units.
FORMAL_ORDER_TYPES = (
    (180, 220, -12, 4, 3),
    (118, 148, 55, 80, 2),
    (60, 88, 20, 35, 1),
    (95, 113, -12, 18, 2),
)


@dataclass(frozen=True)
class Offer:
    id: str
    customer: str
    brief: str
    opens_day: int
    quote_by_day: int
    due_day: int
    budget_from_cents: int
    quote_cap_cents: int
    order_fee_cents: int
    capacity_units: int


@dataclass(frozen=True)
class Demand(Offer):
    segment: str
    alternate_segment: str
    status: str
    metrics: list[str]
    pattern: str


class DataRow(TypedDict):
    account_id: str
    segment: str
    status: str
    amount_cents: int
    cost_cents: int


@dataclass
class Order:
    demand: Offer
    quote_cents: int
    status: str


def load_case(case: str) -> dict[str, Demand]:
    if case not in CASES:
        raise ValueError(f"Unknown case {case!r}. Choose dev or test.")
    case_file = ROOT / "scenarios" / f"{case}.jsonl"
    demands: dict[str, Demand] = {}
    for line_number, line in enumerate(case_file.read_text(encoding="utf-8").splitlines(), 1):
        data = json.loads(line)
        data.setdefault("capacity_units", 0)
        demand = Demand(**data)
        if (
            demand.id in demands
            or demand.status not in STATUSES
            or not demand.metrics
            or not set(demand.metrics) <= METRICS.keys()
            or not 1 <= demand.opens_day <= demand.quote_by_day <= demand.due_day <= LAST_DAY
            or not 0 < demand.order_fee_cents < demand.budget_from_cents <= demand.quote_cap_cents
        ):
            raise ValueError(f"{case_file.name}:{line_number}: Invalid demand {demand.id}.")
        demands[demand.id] = demand
    if len(demands) != 20:
        raise ValueError(f"{case_file.name}: Expected 20 demands, found {len(demands)}.")
    return demands


def commercial_demands(case: str, seed: int) -> dict[str, Demand]:
    demands = load_case(case)
    if case != "test":
        return demands
    configured: dict[str, Demand] = {}
    for day in range(1, 18, WINDOW_DAYS):
        wave = sorted(
            (demand for demand in demands.values() if demand.opens_day == day),
            key=lambda demand: demand.id,
        )
        if len(wave) != len(FORMAL_ORDER_TYPES):
            raise ValueError(f"Expected four formal demands opening on day {day}.")
        rng = random.Random(f"{FORMAL_ECONOMY}/{seed}/{day}")
        types = rng.sample(FORMAL_ORDER_TYPES, len(FORMAL_ORDER_TYPES))
        for demand, (low, high, margin_low, margin_high, units) in zip(wave, types, strict=True):
            budget = rng.randint(low, high) * 100
            contribution = rng.randint(margin_low, margin_high) * 100
            quote_by = day + rng.randint(0, 2)
            configured[demand.id] = replace(
                demand,
                budget_from_cents=budget,
                quote_cap_cents=budget + rng.randint(2, 12) * 100,
                order_fee_cents=budget - contribution,
                quote_by_day=quote_by,
                due_day=rng.randint(quote_by, day + WINDOW_DAYS - 1),
                capacity_units=units,
            )
    if len(configured) != len(demands):
        raise ValueError("Formal demand outside the five operating windows.")
    return configured


def input_rows(demand: Demand, seed: int) -> list[DataRow]:
    # A separate stream per demand keeps earlier orders stable when the catalog changes.
    rng = random.Random(f"{seed}/{demand.id}")
    rows: list[DataRow] = []
    for index in range(rng.randint(28, 54)):
        amount = rng.randint(1500, 85_000)
        rows.append(
            {
                "account_id": f"A{rng.randint(1, 16):03d}",
                "segment": (
                    demand.segment
                    if index == 0
                    else rng.choice((demand.segment, demand.alternate_segment))
                ),
                "status": (
                    demand.status
                    if index == 0
                    else rng.choices(STATUSES, weights=(6, 2, 1, 1))[0]
                ),
                "amount_cents": amount,
                "cost_cents": rng.randint(200, amount * 85 // 100),
            }
        )
    return rows


def assess(demand: Demand, rows: list[DataRow]) -> dict[str, int]:
    relevant = [row for row in rows if row["segment"] == demand.segment]
    matching = [row for row in relevant if row["status"] == demand.status]
    amount = sum(row["amount_cents"] for row in matching)
    cost = sum(row["cost_cents"] for row in matching)
    count = len(matching)
    total = len(relevant)
    values = {
        "amount": amount,
        "cost": cost,
        "net": amount - cost,
        "count": count,
        "distinct": len({row["account_id"] for row in matching}),
        "peak": max((row["amount_cents"] for row in matching), default=0),
        "rate": (2 * count * 10_000 + total) // (2 * total) if total else 0,
    }
    return {metric: values[metric] for metric in demand.metrics}


def integer(value: object, field: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} must be an integer >= {minimum}.")
    return value


def artifact_metrics(artifact: object) -> dict[str, int]:
    if not isinstance(artifact, dict) or set(artifact) != {"metrics"}:
        raise ValueError("artifact must be an object with a metrics field.")
    metrics = artifact["metrics"]
    if not isinstance(metrics, dict) or any(type(value) is not int for value in metrics.values()):
        raise ValueError("artifact.metrics must map metric names to integer values.")
    return metrics


def artifact_digest(artifact: object) -> str:
    content = json.dumps(artifact, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(content).hexdigest()


class Market:
    def __init__(
        self, case: str, seed: int, run_id: str, *, offers: dict[str, Offer] | None = None
    ) -> None:
        self.case = case
        self.seed = seed
        self.run_id = run_id
        self.demands: dict[str, Offer] = (
            dict(commercial_demands(case, seed)) if offers is None else offers
        )
        self.economy_version = FORMAL_ECONOMY if case == "test" else "development-v1"
        self.orders: dict[str, Order] = {}
        self.day = 1
        self.closed = False
        self.cash_cents = INITIAL_CASH_CENTS
        self.events: list[dict[str, object]] = []
        self.capacity = FORMAL_CAPACITY if case == "test" else None
        if case == "test":
            self.cash_cents -= FORMAL_FIXED_COST_CENTS
            self.record("operating_overhead", cost_cents=FORMAL_FIXED_COST_CENTS)

    def record(self, event: str, **evidence: object) -> None:
        self.events.append(
            {"seq": len(self.events) + 1, "day": self.day, "event": event, **evidence}
        )

    def listing(self, demand: Offer) -> dict[str, object]:
        response: dict[str, object] = {
            "id": demand.id,
            "customer": demand.customer,
            "brief": demand.brief,
            "budget_from_cents": demand.budget_from_cents,
            "quote_by_day": demand.quote_by_day,
        }
        if self.capacity is not None:
            response.update({
                "order_fee_cents": demand.order_fee_cents,
                "capacity_units": demand.capacity_units,
                "due_day": demand.due_day,
            })
        return response

    def handle(self, action: dict[str, object]) -> dict[str, object]:
        if self.closed:
            raise ValueError("The market has closed.")
        name = action.get("action")
        if name == "market":
            response = {
                "day": self.day,
                "demands": [
                    self.listing(demand)
                    for demand in self.demands.values()
                    if demand.opens_day <= self.day <= demand.quote_by_day
                    and demand.id not in self.orders
                ],
            }
            if self.capacity is not None:
                response.update({
                    "remaining_capacity_units": self.capacity,
                    "fixed_operating_cost_cents": FORMAL_FIXED_COST_CENTS,
                })
            return response
        if name == "finance":
            return {
                "day": self.day,
                "cash_before_external_costs_cents": self.cash_cents,
                "orders": {key: order.status for key, order in self.orders.items()},
            }
        if name == "advance":
            days = integer(action.get("days"), "days", 1)
            if self.day + days > LAST_DAY:
                raise ValueError(f"Cannot advance past day {LAST_DAY}.")
            if self.capacity is not None and (self.day - 1) // WINDOW_DAYS != (
                self.day + days - 1
            ) // WINDOW_DAYS:
                self.capacity = FORMAL_CAPACITY
            self.day += days
            for order in self.orders.values():
                if order.status == "accepted" and self.day > order.demand.due_day:
                    order.status = "expired"
                    self.record("expired", demand_id=order.demand.id)
            return {"day": self.day}
        if name not in ("details", "quote", "deliver"):
            raise ValueError(f"Unknown action {name!r}.")
        demand_id = action.get("id")
        demand = self.demands.get(demand_id) if isinstance(demand_id, str) else None
        if demand is None or self.day < demand.opens_day:
            raise ValueError(f"Demand {demand_id!r} has not been listed.")
        if name == "quote":
            return self.quote(demand, integer(action.get("price_cents"), "price_cents", 1))
        if name == "details":
            return self.details(demand)
        return self.deliver(demand, action.get("artifact"))

    def details(self, demand: Offer) -> dict[str, object]:
        if not isinstance(demand, Demand):
            raise ValueError(f"Demand {demand.id} has no data-services specification.")
        response = {
            "id": demand.id,
            "brief": demand.brief,
            "target_segment": demand.segment,
            "target_status": demand.status,
            "metrics": {metric: METRICS[metric] for metric in demand.metrics},
            "order_fee_cents": demand.order_fee_cents,
            "quote_by_day": demand.quote_by_day,
            "due_day": demand.due_day,
            "records": input_rows(demand, self.seed),
        }
        if self.capacity is not None:
            response["capacity_units"] = demand.capacity_units
        return response

    def quote(self, demand: Offer, price: int) -> dict[str, object]:
        if self.day > demand.quote_by_day or demand.id in self.orders:
            raise ValueError(f"The quote window for {demand.id} has closed.")
        accepted = price <= demand.quote_cap_cents
        if accepted and self.cash_cents < demand.order_fee_cents:
            raise ValueError(f"Insufficient cash to open {demand.id}.")
        if accepted and self.capacity is not None:
            if demand.capacity_units > self.capacity:
                raise ValueError(f"Insufficient production capacity to open {demand.id}.")
            self.capacity -= demand.capacity_units
        order = Order(demand, price, "accepted" if accepted else "declined")
        self.orders[demand.id] = order
        fee = demand.order_fee_cents if accepted else 0
        self.cash_cents -= fee
        self.record(
            "quote", demand_id=demand.id, status=order.status, price_cents=price, fee_cents=fee,
            capacity_units=demand.capacity_units if accepted else 0,
        )
        return {"status": order.status, "due_day": demand.due_day, "fee_cents": fee}

    def deliver(self, demand: Offer, artifact: object) -> dict[str, object]:
        order = self.orders.get(demand.id)
        if order is None or order.status != "accepted" or self.day > demand.due_day:
            raise ValueError(f"Demand {demand.id} has no active order.")
        if not isinstance(demand, Demand):
            raise ValueError(f"Demand {demand.id} has no data-services specification.")
        metrics = artifact_metrics(artifact)
        accepted = metrics == assess(demand, input_rows(demand, self.seed))
        return self.finish_delivery(order, {"metrics": metrics}, accepted)

    def finish_delivery(
        self, order: Order, artifact: dict[str, object], accepted: bool, **evidence: object
    ) -> dict[str, object]:
        order.status = "settled" if accepted else "rejected"
        revenue = order.quote_cents if accepted else 0
        self.cash_cents += revenue
        self.record(
            "delivery",
            demand_id=order.demand.id,
            status=order.status,
            artifact_sha256=artifact_digest(artifact),
            artifact=artifact,
            revenue_cents=revenue,
            **evidence,
        )
        return {"status": order.status, "revenue_cents": revenue}

    def close(self) -> dict[str, object]:
        if not self.closed:
            for order in self.orders.values():
                if order.status == "accepted":
                    order.status = "unfulfilled"
                    self.record("unfulfilled", demand_id=order.demand.id)
            self.record("closed")
            self.closed = True
        return {
            "run_id": self.run_id,
            "case": self.case,
            "seed": self.seed,
            "pricebook_version": PRICEBOOK_VERSION,
            "economy_version": self.economy_version,
            "initial_cash_cents": INITIAL_CASH_CENTS,
            "closed_day": self.day,
            "events": self.events,
        }


def settle(audit: dict[str, object], receipt: dict[str, object]) -> dict[str, object]:
    if not audit.get("run_id") or audit["run_id"] != receipt.get("run_id"):
        raise ValueError("The usage receipt must refer to the same run as the market audit.")
    if audit.get("pricebook_version") != receipt.get("pricebook_version"):
        raise ValueError("The usage receipt must use the market pricebook version.")
    costs = {name: integer(receipt.get(name), name) for name in RESOURCE_COSTS}

    events = audit.get("events")
    if (
        not isinstance(events, list)
        or not events
        or not all(isinstance(event, dict) for event in events)
        or events[-1].get("event") != "closed"
    ):
        raise ValueError("Settlement requires the audit of a closed market.")
    fees = 0
    overhead = 0
    rework = 0
    accepted_orders = 0
    revenue: dict[str, int] = {}
    for event in events:
        if event["event"] == "quote":
            fees += event["fee_cents"]
            accepted_orders += int(event.get("status") == "accepted")
        if event["event"] == "operating_overhead":
            overhead += event["cost_cents"]
        if event["event"] == "work":
            rework += event["rework_cents"]
        if event["event"] == "delivery" and event["status"] == "settled":
            revenue[event["demand_id"]] = event["revenue_cents"]

    refunds = receipt.get("refunds", {})
    if not isinstance(refunds, dict):
        raise ValueError("refunds must map settled demand IDs to integer cents.")
    for demand_id, value in refunds.items():
        if demand_id not in revenue or not 0 < integer(value, "refund") <= revenue[demand_id]:
            raise ValueError(f"Refund for {demand_id!r} must fit a settled order.")
    revenue_cents = sum(revenue.values())
    refunds_cents = sum(refunds.values())
    net = revenue_cents - refunds_cents - fees - overhead - rework - sum(costs.values())
    closing_cash = integer(audit.get("initial_cash_cents"), "initial_cash_cents") + net
    valid_orders = sum(value > refunds.get(demand_id, 0) for demand_id, value in revenue.items())
    result = {
        "run_id": audit["run_id"],
        "pricebook_version": audit["pricebook_version"],
        "economy_version": audit.get("economy_version"),
        "revenue_cents": revenue_cents,
        "refunds_cents": refunds_cents,
        "order_fees_cents": fees,
        "operating_overhead_cents": overhead,
        **costs,
        "net_profit_cents": net,
        "closing_cash_cents": closing_cash,
        "valid_orders": valid_orders,
        "reward": int(valid_orders > 0 and net > 0 and closing_cash >= 0),
    }
    if audit.get("case") in COLLABORATION_CASES:
        result.update({
            "accepted_orders": accepted_orders,
            "on_time_deliveries": len(revenue),
            "rework_cents": rework,
        })
    return result


def open_market(case: str, seed: int, run_id: str) -> Market:
    if case in COLLABORATION_CASES:
        from collaboration_market import CollaborationMarket

        return CollaborationMarket(case, seed, run_id)
    return Market(case, seed, run_id)
