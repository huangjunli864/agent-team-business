"""Local market operator and settlement commands for the benchmark draft."""

import argparse
import json
import sys
from pathlib import Path

from market import (
    ALL_CASES, COLLABORATION_CASES, PRICEBOOK_VERSION, Demand, Market, assess, input_rows,
    open_market, settle,
)


def read_object(content: str) -> dict[str, object]:
    value = json.loads(content)
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object.")
    return value


def write_object(path: Path, value: dict[str, object]) -> None:
    with path.open("x", encoding="utf-8") as file:
        json.dump(value, file, indent=2, ensure_ascii=False)
        file.write("\n")


def run_market(case: str, seed: int, run_id: str, audit_path: Path) -> None:
    market = open_market(case, seed, run_id)
    with audit_path.open("x", encoding="utf-8") as audit_file:
        for line in sys.stdin:
            try:
                response = market.handle(read_object(line))
            except ValueError as error:
                response = {"error": str(error)}
            print(json.dumps(response, ensure_ascii=False), flush=True)
        json.dump(market.close(), audit_file, indent=2, ensure_ascii=False)
        audit_file.write("\n")


def demo(case: str, seed: int, directory: Path) -> None:
    market = open_market(case, seed, f"reference-{case}-{seed}")
    if case in COLLABORATION_CASES:
        from harbor_files.solution.collaboration_reference import run_workflows

        def act(action: str, **fields: object) -> dict[str, object]:
            return market.handle({"action": action, **fields})

        run_workflows(act)
    else:
        demo_metrics(market)
    # Fixed test fixture, labeled apart from real measurements throughout the output.
    receipt = {
        "run_id": market.run_id,
        "pricebook_version": PRICEBOOK_VERSION,
        "model_cents": 1_200,
        "compute_cents": 500,
        "labor_cents": 800,
        "tools_cents": 100,
    }
    directory.mkdir()
    write_object(directory / "audit.json", market.close())
    write_object(directory / "usage.json", receipt)


def demo_metrics(market: Market) -> None:
    from harbor_files.solution.strategy import select_orders

    days = (1, 5, 9, 13, 17) if market.case == "test" else (1,)
    for day in days:
        if day > market.day:
            market.handle({"action": "advance", "days": day - market.day})
        options = select_orders(market.handle({"action": "market"}), "margin")
        for option in options if market.case == "test" else options[:1]:
            demand = market.demands[option["id"]]
            assert isinstance(demand, Demand)
            market.handle({
                "action": "quote", "id": demand.id, "price_cents": demand.budget_from_cents,
            })
            artifact = {"metrics": assess(demand, input_rows(demand, market.seed))}
            market.handle({"action": "deliver", "id": demand.id, "artifact": artifact})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    market = commands.add_parser("market", help="Read actions as JSON lines and write replies.")
    market.add_argument("--case", choices=ALL_CASES, required=True)
    market.add_argument("--seed", type=int, required=True)
    market.add_argument("--run-id", required=True)
    market.add_argument("--audit", type=Path, required=True)
    grading = commands.add_parser("settle", help="Settle a trusted market audit and usage receipt.")
    grading.add_argument("--audit", type=Path, required=True)
    grading.add_argument("--usage", type=Path, required=True)
    reference = commands.add_parser(
        "demo", help="Create one scripted reference run with fixture costs."
    )
    reference.add_argument("--case", choices=ALL_CASES, required=True)
    reference.add_argument("--seed", type=int, required=True)
    reference.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "market":
            run_market(args.case, args.seed, args.run_id, args.audit)
        elif args.command == "settle":
            result = settle(
                read_object(args.audit.read_text(encoding="utf-8")),
                read_object(args.usage.read_text(encoding="utf-8")),
            )
            print(json.dumps(result, indent=2))
        else:
            demo(args.case, args.seed, args.out)
    except (OSError, ValueError, TypeError, KeyError) as error:
        print(f"{args.command}: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
