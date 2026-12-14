"""Rule-based collaboration baseline. It only reads public market responses."""

from collections.abc import Callable
from typing import Any


def calculate(stage: dict[str, Any]) -> dict[str, int]:
    name = stage["stage"]
    inputs = stage["inputs"]
    handoffs = stage["handoffs"]
    if name == "ledger":
        return {
            row["invoice"]: row["amount_cents"]
            for row in inputs["invoice_rows"] if row["status"] == "issued"
        }
    if name == "bank":
        totals: dict[str, int] = {}
        for payment in inputs["payments"]:
            invoice = payment["invoice"]
            totals[invoice] = totals.get(invoice, 0) + payment["amount_cents"]
        return totals
    if name in ("draft", "revision"):
        changes = inputs.get("replacement_quantities", {})
        return {
            row["line"]: changes.get(row["line"], row["quantity"]) * row["unit_cents"]
            for row in inputs["lines"]
        }
    if name == "warehouse":
        return {row["sku"]: int(row["available"] >= row["required"]) for row in inputs["picks"]}
    if name == "carrier":
        return {
            sku: int(arrival <= inputs["target_days"][sku])
            for sku, arrival in inputs["arrival_days"].items()
        }
    if "ledger" in handoffs:
        ledger, bank = handoffs["ledger"], handoffs["bank"]
        return {key: ledger.get(key, 0) - bank.get(key, 0) for key in ledger.keys() | bank.keys()}
    if "draft" in handoffs:
        total = sum(handoffs["revision"].values())
        return {"total_cents": total, "delta_cents": total - sum(handoffs["draft"].values())}
    warehouse, carrier = handoffs["warehouse"], handoffs["carrier"]
    return {sku: int(ready == 1 and carrier[sku] == 1) for sku, ready in warehouse.items()}


def suggested_price(offer: dict[str, Any]) -> int:
    return offer["budget_from_cents"] * 91 // 100


def run_workflows(act: Callable[..., dict[str, Any]]) -> int:
    settled = 0
    accepted_in_wave = 0
    for day in range(1, 16):
        if day != 1:
            act("advance", days=1)
        if (day - 1) % 5 == 0:
            accepted_in_wave = 0
        market = act("market")
        offers = sorted(
            market["demands"],
            key=lambda offer: suggested_price(offer) - offer["order_fee_cents"],
            reverse=True,
        )
        for offer in offers:
            if accepted_in_wave == 2:
                break
            price = suggested_price(offer)
            if price <= offer["order_fee_cents"]:
                continue
            result = act("quote", id=offer["id"], price_cents=price)
            accepted_in_wave += int(result["status"] == "accepted")

        work: list[tuple[int, int, str, dict[str, Any]]] = []
        for job_id, status in act("finance")["orders"].items():
            if status != "accepted":
                continue
            job = act("details", id=job_id)
            if any(
                stage["due_day"] < day and not stage["verified"] for stage in job["workflow"]
            ):
                continue
            for step in job["workflow"]:
                if step["ready"]:
                    work.append((step["due_day"], job["due_day"], job_id, step))
        work.sort(key=lambda item: item[:3])
        for _, _, job_id, step in work[:market["remaining_work_slots"]]:
            artifact = {"metrics": calculate(step)}
            if step["stage"] == "report":
                result = act("deliver", id=job_id, artifact=artifact)
                settled += int(result["status"] == "settled")
                if result["status"] != "settled":
                    raise RuntimeError(f"Reference report rejected for {job_id}.")
            else:
                result = act("submit", id=job_id, stage=step["stage"], artifact=artifact)
                if result["status"] != "verified":
                    raise RuntimeError(f"Reference handoff rejected for {job_id}: {step['stage']}.")
    return settled
