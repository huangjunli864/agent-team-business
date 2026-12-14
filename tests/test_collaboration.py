import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any

from harbor_files.solution.collaboration_reference import calculate, run_workflows
from market import COLLABORATION_CASES, PRICEBOOK_VERSION, RESOURCE_COSTS, open_market, settle
from prepare_harbor import CASE_IDS, PACKAGE, stage


class CollaborationTests(unittest.TestCase):
    def test_reconciliation_requires_two_verified_handoffs_from_earlier_days(self) -> None:
        market = open_market("reconciliation", 17, "reconciliation")
        job_id = "reconciliation-1-1"

        def act(action: str, **fields: object) -> dict[str, Any]:
            return market.handle({"action": action, "id": job_id, **fields})

        self.assertTrue(all("inputs" not in step for step in act("details")["workflow"]))
        act("quote", price_cents=1)
        hashes = {}
        for step in act("details")["workflow"][:2]:
            response = act("submit", stage=step["stage"], artifact={"metrics": calculate(step)})
            self.assertEqual(response["status"], "verified")
            hashes[step["stage"]] = response["artifact_sha256"]
        with self.assertRaisesRegex(ValueError, "report is not ready"):
            act("deliver", artifact={"metrics": {}})
        act("advance", days=1)
        report = act("details")["workflow"][-1]
        self.assertEqual(set(report["handoffs"]), {"ledger", "bank"})
        self.assertEqual(
            act("deliver", artifact={"metrics": calculate(report)}),
            {"status": "settled", "revenue_cents": 1},
        )
        delivery = market.close()["events"][-2]
        self.assertEqual(delivery["input_artifact_sha256"], hashes)

    def test_revision_release_and_retry_costs_reconcile_to_cash(self) -> None:
        market = open_market("revision", 17, "revision")
        job_id = "revision-1-1"

        def act(action: str, **fields: object) -> dict[str, Any]:
            return market.handle({"action": action, "id": job_id, **fields})

        act("quote", price_cents=1)
        draft = act("details")["workflow"][0]
        act("submit", stage="draft", artifact={"metrics": calculate(draft)})
        act("advance", days=1)
        self.assertNotIn("inputs", act("details")["workflow"][1])
        with self.assertRaisesRegex(ValueError, "revision is not ready"):
            act("submit", stage="revision", artifact={"metrics": {}})
        act("advance", days=1)
        revision = act("details")["workflow"][1]
        self.assertIn("replacement_quantities", revision["inputs"])
        self.assertEqual(
            act("submit", stage="revision", artifact={"metrics": {}})["status"], "incorrect"
        )
        corrected = {"metrics": calculate(revision)}
        accepted = act("submit", stage="revision", artifact=corrected)
        self.assertEqual(accepted["status"], "verified")
        self.assertEqual(act("submit", stage="revision", artifact=corrected), accepted)
        act("advance", days=1)
        report = act("details")["workflow"][-1]
        act("deliver", artifact={"metrics": calculate(report)})
        result = settle(market.close(), {
            **dict.fromkeys(RESOURCE_COSTS, 0),
            "run_id": market.run_id, "pricebook_version": PRICEBOOK_VERSION,
        })
        self.assertEqual(result["rework_cents"], 1_200)
        self.assertEqual(result["accepted_orders"], 1)
        self.assertEqual(result["on_time_deliveries"], 1)
        self.assertEqual(result["closing_cash_cents"], market.cash_cents)

    def test_dispatch_shares_daily_slots_across_orders_and_enforces_deadlines(self) -> None:
        market = open_market("dispatch", 17, "dispatch")
        openings = market.handle({"action": "market"})["demands"]
        self.assertEqual(len(openings), 2)
        self.assertEqual(len(market.demands), 9)
        for offer in openings:
            job_id = offer["id"]
            market.handle({"action": "quote", "id": job_id, "price_cents": 1})
            warehouse = market.handle({"action": "details", "id": job_id})["workflow"][0]
            market.handle({
                "action": "submit", "id": job_id, "stage": "warehouse",
                "artifact": {"metrics": calculate(warehouse)},
            })
        job_id = openings[0]["id"]
        carrier = market.handle({"action": "details", "id": job_id})["workflow"][1]
        with self.assertRaisesRegex(ValueError, "No work slots"):
            market.handle({
                "action": "submit", "id": job_id, "stage": "carrier",
                "artifact": {"metrics": calculate(carrier)},
            })
        market.handle({"action": "advance", "days": 1})
        snapshot = market.handle({"action": "market"})
        self.assertEqual(snapshot["remaining_work_slots"], 2)
        self.assertEqual([row["id"] for row in snapshot["demands"]], ["dispatch-1-3"])
        market.handle({"action": "advance", "days": 3})
        self.assertEqual(set(market.handle({"action": "finance"})["orders"].values()), {"expired"})

    def test_all_collaboration_cases_stage_and_settle_with_public_reference(self) -> None:
        for case in COLLABORATION_CASES:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                market = open_market(case, 17, "reference")
                self.assertEqual(market.demands, open_market(case, 17, "replay").demands)
                self.assertNotEqual(market.demands, open_market(case, 18, "new").demands)

                def act(action: str, **fields: object) -> dict[str, Any]:
                    return market.handle({"action": action, **fields})

                delivered = run_workflows(act)
                audit = market.close()
                result = settle(audit, {
                    "run_id": market.run_id, "pricebook_version": PRICEBOOK_VERSION,
                    "model_cents": 1_200, "compute_cents": 500,
                    "labor_cents": 800, "tools_cents": 100,
                })
                self.assertGreaterEqual(delivered, 4)
                self.assertEqual(result["on_time_deliveries"], delivered)
                self.assertEqual(result["reward"], 1)
                daily_usage = Counter(
                    event["day"] for event in audit["events"]
                    if event["event"] in ("work", "delivery")
                )
                self.assertEqual(max(daily_usage.values()), 2)
                output = Path(directory) / "trial"
                stage(case, 71824, "reference", output, PACKAGE)
                task = output / "tasks" / CASE_IDS[case]
                instruction = (task / "instruction.md").read_text()
                self.assertIn('"action":"submit"', instruction)
                self.assertNotIn("71824", instruction)
                self.assertTrue((output / "private-market/collaboration_market.py").is_file())
                self.assertFalse(list(task.rglob("collaboration_market.py")))
