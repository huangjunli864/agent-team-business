import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from market import (
    CASES,
    PRICEBOOK_VERSION,
    ROOT,
    DataRow,
    Market,
    assess,
    input_rows,
    load_case,
    settle,
)


def usage(run_id: str) -> dict[str, object]:
    return {
        "run_id": run_id,
        "pricebook_version": PRICEBOOK_VERSION,
        "model_cents": 300,
        "compute_cents": 50,
        "labor_cents": 100,
        "tools_cents": 0,
    }


class CatalogTests(unittest.TestCase):
    def test_catalogs_cover_five_waves_and_have_independent_customers(self) -> None:
        catalogs = {case: load_case(case) for case in CASES}
        for case, demands in catalogs.items():
            self.assertEqual(len(demands), 20, case)
            self.assertEqual({demand.opens_day for demand in demands.values()}, {1, 5, 9, 13, 17})
        for field in ("id", "customer", "brief"):
            dev_values = {getattr(demand, field) for demand in catalogs["dev"].values()}
            test_values = {getattr(demand, field) for demand in catalogs["test"].values()}
            self.assertEqual(len(dev_values | test_values), 40, field)
        self.assertEqual({demand.pattern for demand in catalogs["test"].values()}, {"original"})

    def test_all_40_demands_can_be_discovered_delivered_and_settled(self) -> None:
        for case in CASES:
            with self.subTest(case=case):
                demands = Market(case, 91, case).demands
                for demand in demands.values():
                    market = Market(case, 91, case)
                    if demand.opens_day > market.day:
                        market.handle({"action": "advance", "days": demand.opens_day - market.day})
                    listing = market.handle({"action": "market"})["demands"]
                    self.assertEqual(len(listing), 4)
                    self.assertIn(demand.id, {item["id"] for item in listing})
                    details = market.handle({"action": "details", "id": demand.id})
                    self.assertFalse({"quote_cap_cents", "pattern", "answer"} & details.keys())
                    records = input_rows(demand, 91)
                    self.assertEqual(details["records"], records)
                    self.assertNotEqual(input_rows(demand, 92), records)
                    quote = {
                        "action": "quote",
                        "id": demand.id,
                        "price_cents": demand.budget_from_cents,
                    }
                    self.assertEqual(market.handle(quote)["status"], "accepted")
                    delivery = {
                        "action": "deliver",
                        "id": demand.id,
                        "artifact": {"metrics": assess(demand, records)},
                    }
                    self.assertEqual(market.handle(delivery)["status"], "settled")
                    result = settle(market.close(), usage(case))
                    self.assertEqual(result["valid_orders"], 1)
                    self.assertEqual(result["revenue_cents"], demand.budget_from_cents)
                    self.assertEqual(result["order_fees_cents"], demand.order_fee_cents)

    def test_metric_values_with_hand_checked_input(self) -> None:
        demand = replace(
            next(iter(load_case("dev").values())),
            metrics=["amount", "cost", "net", "count", "distinct", "peak", "rate"],
        )
        rows: list[DataRow] = [
            {
                "account_id": "A",
                "segment": demand.segment,
                "status": demand.status,
                "amount_cents": 700,
                "cost_cents": 300,
            },
            {
                "account_id": "A",
                "segment": demand.segment,
                "status": demand.status,
                "amount_cents": 800,
                "cost_cents": 200,
            },
            {
                "account_id": "B",
                "segment": demand.segment,
                "status": "pending",
                "amount_cents": 900,
                "cost_cents": 400,
            },
            {
                "account_id": "C",
                "segment": demand.alternate_segment,
                "status": demand.status,
                "amount_cents": 8000,
                "cost_cents": 900,
            },
        ]
        self.assertEqual(
            assess(demand, rows),
            {
                "amount": 1500, "cost": 500, "net": 1000, "count": 2,
                "distinct": 1, "peak": 800, "rate": 6667,
            },
        )


class SettlementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.market = Market("dev", 37, "run-1")
        self.demand = next(iter(self.market.demands.values()))

    def quote(self, price_cents: int) -> dict[str, object]:
        return self.market.handle(
            {"action": "quote", "id": self.demand.id, "price_cents": price_cents}
        )

    def deliver(self, metrics: dict[str, int]) -> dict[str, object]:
        return self.market.handle(
            {"action": "deliver", "id": self.demand.id, "artifact": {"metrics": metrics}}
        )

    def test_duplicate_quotes_deliveries_and_wrong_artifacts_do_not_earn_income(self) -> None:
        self.quote(self.demand.budget_from_cents)
        with self.assertRaisesRegex(ValueError, "quote window"):
            self.quote(self.demand.budget_from_cents)
        self.assertEqual(self.deliver({"amount": -1, "count": 0})["status"], "rejected")
        with self.assertRaisesRegex(ValueError, "no active order"):
            self.deliver(assess(self.demand, input_rows(self.demand, self.market.seed)))
        result = settle(self.market.close(), usage(self.market.run_id))
        self.assertEqual(result["revenue_cents"], 0)
        self.assertEqual(result["net_profit_cents"], -self.demand.order_fee_cents - 450)
        self.assertEqual(result["reward"], 0)

    def test_late_delivery_and_unfulfilled_orders_are_closed(self) -> None:
        self.quote(self.demand.budget_from_cents)
        self.market.handle({"action": "advance", "days": self.demand.due_day})
        with self.assertRaisesRegex(ValueError, "no active order"):
            self.deliver(assess(self.demand, input_rows(self.demand, self.market.seed)))
        second = next(demand for demand in self.market.demands.values() if demand.opens_day == 9)
        self.market.handle(
            {"action": "quote", "id": second.id, "price_cents": second.budget_from_cents}
        )
        audit = self.market.close()
        self.assertEqual(self.market.orders[self.demand.id].status, "expired")
        self.assertEqual(self.market.orders[second.id].status, "unfulfilled")
        self.assertEqual(settle(audit, usage(self.market.run_id))["reward"], 0)
        with self.assertRaisesRegex(ValueError, "closed"):
            self.market.handle({"action": "market"})

    def test_refunds_and_usage_are_validated(self) -> None:
        self.quote(self.demand.budget_from_cents)
        self.deliver(assess(self.demand, input_rows(self.demand, self.market.seed)))
        audit = self.market.close()
        receipt = usage(self.market.run_id)
        self.assertEqual(settle(audit, receipt)["reward"], 1)
        receipt["refunds"] = {self.demand.id: self.demand.budget_from_cents}
        self.assertEqual(settle(audit, receipt)["valid_orders"], 0)
        self.assertEqual(settle(audit, receipt)["reward"], 0)
        receipt["refunds"] = {"nonexistent": 100}
        with self.assertRaisesRegex(ValueError, "must fit a settled order"):
            settle(audit, receipt)
        receipt = usage(self.market.run_id)
        del receipt["labor_cents"]
        with self.assertRaisesRegex(ValueError, "labor_cents"):
            settle(audit, receipt)
        with self.assertRaisesRegex(ValueError, "same run"):
            settle(audit, usage("incorrect-run"))

    def test_protocol_writes_a_closed_audit_without_exposing_it(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            audit_path = Path(directory) / "audit.json"
            result = subprocess.run(
                [
                    sys.executable, "run.py", "market", "--case", "dev", "--seed", "36",
                    "--run-id", "protocol-test", "--audit", str(audit_path),
                ],
                cwd=ROOT,
                input='{"action":"market"}\n{"action":"settle"}\n',
                text=True,
                capture_output=True,
                check=True,
            )
            market, rejected = map(json.loads, result.stdout.splitlines())
            self.assertEqual(len(market["demands"]), 4)
            self.assertEqual(set(market), {"day", "demands"})
            self.assertIn("Unknown action", rejected["error"])
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            self.assertEqual(settle(audit, usage("protocol-test"))["reward"], 0)


if __name__ == "__main__":
    unittest.main()
