import tempfile
import unittest
from pathlib import Path

from market import RESOURCE_COSTS, Market, assess, input_rows
from prepare_harbor import CASE_IDS, PACKAGE, stage
from settle_harbor import settle_trial


class HarborSettlementTests(unittest.TestCase):
    def setUp(self) -> None:
        market = Market("dev", 7, "business-run")
        demand = next(iter(market.demands.values()))
        market.handle({"action": "quote", "id": demand.id, "price_cents": 10_000})
        market.handle({
            "action": "deliver",
            "id": demand.id,
            "artifact": {"metrics": assess(demand, input_rows(demand, market.seed))},
        })
        self.audit = {**market.close(), "harbor_trial": "trial", "verification_mode": "audit"}
        self.trial: dict[str, object] = {
            "trial_name": "trial",
            "agent_info": {"name": "penguin"},
            "agent_execution": {"started_at": "recorded"},
            "finished_at": "recorded",
            "agent_result": {
                "cost_usd": 1.25, "metadata": {"cost_complete": False, "requests": 7},
            },
        }
        self.receipt: dict[str, object] = {
            "run_id": "business-run",
            "harbor_trial": "trial",
            "pricebook_version": self.audit["pricebook_version"],
            "model_cents": 800,
            "compute_cents": 100,
            "labor_cents": 0,
            "tools_cents": 200,
            "evidence": {key: f"private-meter/{key}" for key in RESOURCE_COSTS},
        }

    def test_profit_uses_trusted_costs(self) -> None:
        result = settle_trial(self.trial, self.audit, self.receipt)
        self.assertEqual(result["net_profit_cents"], 7_400)
        self.assertEqual(result["reward"], 1)
        self.assertEqual(result["adapter_diagnostics"]["reported_model_cost_usd"], 1.25)

    def test_requires_evidence_for_each_cost_and_trial_binding(self) -> None:
        mismatched = {**self.receipt, "harbor_trial": "other"}
        with self.assertRaisesRegex(ValueError, "must match"):
            settle_trial(self.trial, self.audit, mismatched)
        without_labor_evidence = {"model_cents": "external"}
        with self.assertRaisesRegex(ValueError, "missing evidence"):
            settle_trial(
                self.trial, self.audit, {**self.receipt, "evidence": without_labor_evidence}
            )

    def test_reference_results_cannot_be_scored_as_formal(self) -> None:
        self.audit["verification_mode"] = "reference"
        with self.assertRaisesRegex(ValueError, "model trial"):
            settle_trial(self.trial, self.audit, self.receipt)


class StageTests(unittest.TestCase):
    def test_generates_agent_task_without_private_market_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "trial"
            stage("test", 91827, "trial", output, PACKAGE)
            task = output / "tasks" / CASE_IDS["test"]
            self.assertTrue((task / "tests/test.sh").is_file())
            self.assertTrue((task / "solution/solve.sh").is_file())
            instruction = (task / "instruction.md").read_text(encoding="utf-8")
            self.assertIn("http://127.0.0.1:8080/action", instruction)
            self.assertNotIn("91827", instruction)
            self.assertFalse(list(task.rglob("*.jsonl")))
            self.assertTrue((output / "private-market/scenarios/test.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
