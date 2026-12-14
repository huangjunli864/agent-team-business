import unittest

from calibrate import REFERENCE_RESOURCE_COSTS, calibrate
from market import PRICEBOOK_VERSION, Market, settle


class CalibrationTests(unittest.TestCase):
    def test_seed_changes_formal_commercial_terms_and_preserves_demands(self) -> None:
        first = Market("test", 11, "first")
        repeat = Market("test", 11, "repeat")
        second = Market("test", 18, "second")
        self.assertEqual(first.demands, repeat.demands)
        self.assertEqual(first.demands.keys(), second.demands.keys())
        self.assertNotEqual(
            {key: demand.budget_from_cents for key, demand in first.demands.items()},
            {key: demand.budget_from_cents for key, demand in second.demands.items()},
        )
        self.assertNotEqual(
            {key: demand.due_day for key, demand in first.demands.items()},
            {key: demand.due_day for key, demand in second.demands.items()},
        )
        self.assertEqual(Market("dev", 11, "a").demands, Market("dev", 18, "b").demands)

    def test_capacity_is_reserved_once_and_resets_in_next_window(self) -> None:
        market = Market("test", 11, "capacity")
        day_one = [demand for demand in market.demands.values() if demand.opens_day == 1]
        full = next(demand for demand in day_one if demand.capacity_units == 3)
        small = next(demand for demand in day_one if demand.capacity_units == 1)
        market.handle({"action": "quote", "id": full.id, "price_cents": full.budget_from_cents})
        balance = market.cash_cents
        with self.assertRaisesRegex(ValueError, "Insufficient production capacity"):
            market.handle({
                "action": "quote", "id": small.id, "price_cents": small.budget_from_cents,
            })
        self.assertEqual(market.cash_cents, balance)
        self.assertNotIn(small.id, market.orders)
        market.handle({"action": "advance", "days": 1})
        self.assertEqual(market.handle({"action": "market"})["remaining_capacity_units"], 0)
        market.handle({"action": "advance", "days": 3})
        self.assertEqual(market.handle({"action": "market"})["remaining_capacity_units"], 3)
        self.assertEqual(market.orders[full.id].status, "expired")

    def test_early_exit_keeps_overhead_and_legacy_audits_remain_usable(self) -> None:
        market = Market("test", 11, "close")
        receipt = {
            "run_id": "close",
            "pricebook_version": PRICEBOOK_VERSION,
            **REFERENCE_RESOURCE_COSTS,
        }
        audit = market.close()
        new = settle(audit, receipt)
        self.assertEqual(new["operating_overhead_cents"], 30_000)
        self.assertEqual(new["net_profit_cents"], -32_600)
        legacy = {**audit, "events": [{"event": "closed"}]}
        del legacy["economy_version"]
        self.assertEqual(settle(legacy, receipt)["net_profit_cents"], -2_600)

    def test_reference_strategies_have_distinct_outcomes(self) -> None:
        trials = calibrate([11, 18, 27, 46, 63, 89])
        summary = trials["summary"]
        self.assertEqual(summary["margin"]["passed"], 6)
        self.assertGreaterEqual(summary["margin"]["min_net_profit_cents"], 4_000)
        self.assertGreater(
            summary["margin"]["mean_net_profit_cents"] - summary["fifo"]["mean_net_profit_cents"],
            7_500,
        )
        self.assertEqual(summary["revenue"]["passed"], 0)


if __name__ == "__main__":
    unittest.main()
