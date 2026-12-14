"""Compare deterministic reference strategies before running a model pilot."""

import argparse
import json
import statistics

from harbor_files.solution.strategy import STRATEGIES, select_orders
from market import PRICEBOOK_VERSION, Market, assess, input_rows, settle

REFERENCE_RESOURCE_COSTS = {
    "model_cents": 1_200,
    "compute_cents": 500,
    "labor_cents": 800,
    "tools_cents": 100,
}


def evaluate(seed: int, strategy: str) -> dict[str, object]:
    run_id = f"calibration-{seed}-{strategy}"
    market = Market("test", seed, run_id)
    for day in (1, 5, 9, 13, 17):
        if day > market.day:
            market.handle({"action": "advance", "days": day - market.day})
        listing = market.handle({"action": "market"})
        for demand in select_orders(listing, strategy):
            demand_id = demand["id"]
            price = demand["budget_from_cents"]
            quote = market.handle({"action": "quote", "id": demand_id, "price_cents": price})
            if quote["status"] != "accepted":
                raise RuntimeError(f"{run_id}: Reference quote rejected for {demand_id}.")
            definition = market.demands[demand_id]
            artifact = {"metrics": assess(definition, input_rows(definition, seed))}
            market.handle({"action": "deliver", "id": demand_id, "artifact": artifact})

    receipt = {
        "run_id": run_id,
        "pricebook_version": PRICEBOOK_VERSION,
        **REFERENCE_RESOURCE_COSTS,
    }
    audit = market.close()
    result = settle(audit, receipt)
    if result["closing_cash_cents"] != market.cash_cents - sum(REFERENCE_RESOURCE_COSTS.values()):
        raise RuntimeError(f"{run_id}: Closing cash does not reconcile to the market.")
    return {"seed": seed, "strategy": strategy, **result}


def calibrate(seeds: list[int]) -> dict[str, object]:
    results = [evaluate(seed, strategy) for strategy in STRATEGIES for seed in seeds]
    summary: dict[str, dict[str, object]] = {}
    for strategy in STRATEGIES:
        group = [row for row in results if row["strategy"] == strategy]
        profits = [row["net_profit_cents"] for row in group]
        summary[strategy] = {
            "passed": sum(row["reward"] for row in group),
            "mean_net_profit_cents": round(statistics.mean(profits), 2),
            "min_net_profit_cents": min(profits),
            "max_net_profit_cents": max(profits),
        }
    return {"seeds": seeds, "summary": summary, "runs": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, action="append", required=True)
    args = parser.parse_args()
    if len(set(args.seed)) != len(args.seed):
        parser.error("Each calibration seed must be unique.")
    print(json.dumps(calibrate(args.seed), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
