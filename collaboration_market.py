"""Seeded business workflows with verifiable handoffs and shared daily capacity."""

import random
from dataclasses import dataclass

from market import Market, Offer, artifact_digest, artifact_metrics

ECONOMY = "collaboration-v1"
DAILY_SLOTS = 2
OVERHEAD_CENTS = 25_000
REWORK_CENTS = 600
WAVE_DAYS = (1, 6, 11)
Keys = dict[str, int]
Records = list[dict[str, int | str]]


@dataclass(frozen=True)
class Step:
    name: str
    description: str
    opens_day: int
    due_day: int
    expected: Keys
    inputs: dict[str, object]
    after: tuple[str, ...] = ()
    cost_cents: int = 0


@dataclass(frozen=True)
class Job:
    offer: Offer
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Handoff:
    day: int
    metrics: Keys
    digest: str


def reconciliation(offer: Offer, rng: random.Random, keys: list[str]) -> tuple[Step, ...]:
    invoices = {key: rng.randint(500, 3_000) for key in keys[:-1]}
    ledger: Records = [
        {"invoice": key, "amount_cents": amount, "status": "issued"}
        for key, amount in invoices.items()
    ]
    ledger.append({"invoice": keys[-1], "amount_cents": rng.randint(500, 3_000), "status": "void"})
    rng.shuffle(ledger)
    payments: Records = [
        {"invoice": key, "amount_cents": rng.randint(100, 1_500)}
        for key in [*keys, rng.choice(keys[:-1])]
    ]
    posted = dict.fromkeys(keys, 0)
    for row in payments:
        posted[str(row["invoice"])] += int(row["amount_cents"])
    rng.shuffle(payments)
    return (
        Step(
            "ledger", "Map issued invoice IDs to their amounts in cents. Omit void rows.",
            offer.opens_day, offer.due_day - 1, invoices, {"invoice_rows": ledger},
        ),
        Step(
            "bank", "Sum cleared payments by invoice ID, including IDs absent from the ledger.",
            offer.opens_day, offer.due_day - 1, posted, {"payments": payments},
        ),
        Step(
            "report", "For every ID in either handoff, report invoice amount minus paid amount. "
            "Treat missing invoice or payment amounts as zero.",
            offer.opens_day, offer.due_day,
            {key: invoices.get(key, 0) - posted.get(key, 0) for key in keys},
            {}, ("ledger", "bank"),
        ),
    )


def revision(offer: Offer, rng: random.Random, keys: list[str]) -> tuple[Step, ...]:
    lines: Records = [
        {"line": key, "quantity": rng.randint(2, 12), "unit_cents": rng.randint(100, 800)}
        for key in keys
    ]
    draft = {
        str(row["line"]): int(row["quantity"]) * int(row["unit_cents"]) for row in lines
    }
    changes = {
        str(row["line"]): int(row["quantity"]) - rng.randint(1, 2)
        for row in rng.sample(lines, 2)
    }
    revised = {
        str(row["line"]): changes.get(str(row["line"]), int(row["quantity"]))
        * int(row["unit_cents"])
        for row in lines
    }
    return (
        Step(
            "draft", "Map each line ID to its subtotal in cents (quantity times unit price).",
            offer.opens_day, offer.opens_day + 1, draft, {"lines": lines},
        ),
        Step(
            "revision", "Apply the customer's replacement quantities to the original lines. "
            "Map every line ID to its updated subtotal, including unchanged lines.",
            offer.opens_day + 2, offer.due_day - 1, revised,
            {"lines": lines, "replacement_quantities": changes}, ("draft",), REWORK_CENTS,
        ),
        Step(
            "report", "Report the sum of revised subtotals as total_cents and the revised total "
            "minus the original total as delta_cents.",
            offer.opens_day, offer.due_day,
            {"total_cents": sum(revised.values()), "delta_cents": sum(revised.values())
             - sum(draft.values())},
            {}, ("draft", "revision"),
        ),
    )


def dispatch(offer: Offer, rng: random.Random, keys: list[str]) -> tuple[Step, ...]:
    picks: Records = [
        {"sku": key, "required": rng.randint(2, 12), "available": rng.randint(1, 14)}
        for key in keys
    ]
    target_days = {key: offer.opens_day + rng.randint(3, 6) for key in keys}
    arrival_days = {key: offer.opens_day + rng.randint(2, 7) for key in keys}
    stock_ready = {
        str(row["sku"]): int(int(row["available"]) >= int(row["required"])) for row in picks
    }
    delivery_ready = {key: int(arrival_days[key] <= target_days[key]) for key in keys}
    return (
        Step(
            "warehouse", "For each SKU return 1 if available stock meets the request, else 0.",
            offer.opens_day, offer.due_day - 1, stock_ready, {"picks": picks},
        ),
        Step(
            "carrier", "For each SKU return 1 if arrival is on or before its target day, else 0.",
            offer.opens_day, offer.due_day - 1, delivery_ready,
            {"arrival_days": arrival_days, "target_days": target_days},
        ),
        Step(
            "report", "For each SKU return 1 if both handoffs mark it ready, else 0.",
            offer.opens_day, offer.due_day,
            {key: stock_ready[key] * delivery_ready[key] for key in keys},
            {}, ("warehouse", "carrier"),
        ),
    )


BUILDERS = {"reconciliation": reconciliation, "revision": revision, "dispatch": dispatch}
BRIEFS = {
    "reconciliation": "Reconcile an invoice ledger with cleared bank payments.",
    "revision": "Prepare a billing report and incorporate a scheduled customer correction.",
    "dispatch": "Review a fulfillment queue using warehouse and carrier reports.",
}


def generate_jobs(case: str, seed: int) -> dict[str, Job]:
    jobs: dict[str, Job] = {}
    for wave, wave_day in enumerate(WAVE_DAYS, start=1):
        rng = random.Random(f"{ECONOMY}/{case}/{seed}/{wave}")
        lead_times = {
            "reconciliation": [2, 3, 4],
            "revision": [3, 4, 4],
            "dispatch": [2, 2, 3],
        }[case]
        rng.shuffle(lead_times)
        for index, lead_time in enumerate(lead_times, start=1):
            job_id = f"{case}-{wave}-{index}"
            data_rng = random.Random(f"{ECONOMY}/{job_id}/{seed}")
            opens_day = wave_day + int(case == "dispatch" and index == 3)
            advertised = rng.randint(11_000, 20_000)
            offer = Offer(
                id=job_id, customer=f"Account {wave}-{index}", brief=BRIEFS[case],
                opens_day=opens_day, quote_by_day=opens_day + 1,
                due_day=wave_day + lead_time, budget_from_cents=advertised,
                quote_cap_cents=advertised * rng.randint(86, 112) // 100,
                order_fee_cents=rng.randint(3_500, 10_000), capacity_units=0,
            )
            keys = [f"{job_id}-{number}" for number in data_rng.sample(range(10, 100), 5)]
            jobs[job_id] = Job(offer, BUILDERS[case](offer, data_rng, keys))
    return jobs


class CollaborationMarket(Market):
    def __init__(self, case: str, seed: int, run_id: str) -> None:
        self.jobs = generate_jobs(case, seed)
        super().__init__(
            case, seed, run_id, offers={key: job.offer for key, job in self.jobs.items()}
        )
        self.economy_version = ECONOMY
        self.cash_cents -= OVERHEAD_CENTS
        self.record("operating_overhead", cost_cents=OVERHEAD_CENTS)
        self.used_slots: dict[int, int] = {}
        self.handoffs: dict[tuple[str, str], Handoff] = {}

    @property
    def slots_left(self) -> int:
        return DAILY_SLOTS - self.used_slots.get(self.day, 0)

    def handle(self, action: dict[str, object]) -> dict[str, object]:
        if action.get("action") == "submit":
            job = self.jobs.get(str(action.get("id")))
            if job is None:
                raise ValueError(f"Unknown collaboration order {action.get('id')!r}.")
            for step in job.steps[:-1]:
                if step.name == action.get("stage"):
                    return self.submit(job.offer, step, action.get("artifact"))
            raise ValueError(f"Unknown intermediate stage for {job.offer.id}.")
        response = super().handle(action)
        if action.get("action") == "market":
            response.update({
                "workflow": self.case,
                "remaining_work_slots": self.slots_left,
                "fixed_operating_cost_cents": OVERHEAD_CENTS,
            })
        return response

    def listing(self, demand: Offer) -> dict[str, object]:
        return {
            **super().listing(demand),
            "order_fee_cents": demand.order_fee_cents,
            "due_day": demand.due_day,
        }

    def ready(self, demand: Offer, step: Step) -> bool:
        order = self.orders.get(demand.id)
        if (
            self.closed
            or order is None
            or order.status != "accepted"
            or not step.opens_day <= self.day <= step.due_day
            or (demand.id, step.name) in self.handoffs
        ):
            return False
        return all(
            (handoff := self.handoffs.get((demand.id, name))) is not None
            and handoff.day < self.day
            for name in step.after
        )

    def details(self, demand: Offer) -> dict[str, object]:
        stages = []
        for step in self.jobs[demand.id].steps:
            ready = self.ready(demand, step)
            data: dict[str, object] = {
                "stage": step.name, "instructions": step.description,
                "opens_day": step.opens_day, "due_day": step.due_day,
                "after": step.after, "ready": ready, "rework_cents": step.cost_cents,
                "verified": (demand.id, step.name) in self.handoffs,
            }
            if ready:
                data.update({
                    "inputs": step.inputs,
                    "handoffs": {
                        name: self.handoffs[demand.id, name].metrics for name in step.after
                    },
                })
            stages.append(data)
        return {**self.listing(demand), "workflow": stages}

    def take_slot(self, demand: Offer, step: Step) -> None:
        if not self.ready(demand, step):
            raise ValueError(f"Stage {step.name} is not ready for {demand.id} on day {self.day}.")
        if not self.slots_left:
            raise ValueError(f"No work slots remain on day {self.day}.")
        if step.cost_cents > self.cash_cents:
            raise ValueError(f"Insufficient cash for stage {step.name} of {demand.id}.")
        self.used_slots[self.day] = self.used_slots.get(self.day, 0) + 1
        self.cash_cents -= step.cost_cents

    def dependencies(self, demand: Offer, step: Step) -> dict[str, str]:
        return {name: self.handoffs[demand.id, name].digest for name in step.after}

    def submit(self, demand: Offer, step: Step, artifact: object) -> dict[str, object]:
        metrics = artifact_metrics(artifact)
        digest = artifact_digest(artifact)
        key = (demand.id, step.name)
        previous = self.handoffs.get(key)
        if not self.closed and previous is not None and previous.digest == digest:
            return {
                "status": "verified", "artifact_sha256": digest,
                "remaining_work_slots": self.slots_left,
            }
        self.take_slot(demand, step)
        accepted = metrics == step.expected
        status = "verified" if accepted else "incorrect"
        if accepted:
            self.handoffs[key] = Handoff(self.day, metrics, digest)
        self.record(
            "work", demand_id=demand.id, stage=step.name, status=status,
            artifact_sha256=digest, artifact={"metrics": metrics},
            input_artifact_sha256=self.dependencies(demand, step), rework_cents=step.cost_cents,
        )
        return {
            "status": status, "artifact_sha256": digest, "remaining_work_slots": self.slots_left,
        }

    def deliver(self, demand: Offer, artifact: object) -> dict[str, object]:
        step = self.jobs[demand.id].steps[-1]
        metrics = artifact_metrics(artifact)
        self.take_slot(demand, step)
        return self.finish_delivery(
            self.orders[demand.id], {"metrics": metrics}, metrics == step.expected,
            input_artifact_sha256=self.dependencies(demand, step),
        )
