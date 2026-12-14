import json
import tempfile
import unittest
from pathlib import Path

from baseline_meter import Meter, Usage, parse_usage


class MeterTests(unittest.TestCase):
    def test_usage_separates_cache_from_total_input(self) -> None:
        response = {
            "usage": {
                "prompt_tokens": 150,
                "completion_tokens": 8,
                "prompt_tokens_details": {"cached_tokens": 100},
            },
        }
        self.assertEqual(parse_usage(response), Usage(150, 8, 100))
        response["usage"]["prompt_tokens_details"]["cached_tokens"] = 151
        with self.assertRaisesRegex(ValueError, "exceeds"):
            parse_usage(response)

    def test_no_result_if_a_provider_request_has_no_usage(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            meter = Meter(
                Path(directory), "provider/model", "model", "https://example.invalid/v1", ""
            )
            meter.calls_started = 2
            meter.usage = [("leader", Usage(500, 200, None))]
            with self.assertRaisesRegex(ValueError, "every provider request"):
                meter.complete("test-run", "harbor-trial", "team")
            self.assertFalse((Path(directory) / "trusted-usage.json").exists())

    def test_receipt_prices_both_roles_and_records_rate_card(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            meter = Meter(path, "provider/model", "model", "https://example.invalid/v1", "")
            meter.calls_started = 2
            meter.usage = [("leader", Usage(2000, 500, None)), ("analyst", Usage(500, 400, 100))]
            receipt = meter.complete("test-run", "harbor-trial", "team")
            self.assertEqual(receipt["input_tokens"], 2500)
            self.assertEqual(receipt["output_tokens"], 900)
            self.assertEqual(receipt["model_cents"], 2)
            self.assertEqual(receipt["requests_by_role"], {"leader": 1, "analyst": 1})
            saved = json.loads((path / "trusted-usage.json").read_text(encoding="utf-8"))
            self.assertEqual(saved, receipt)
            self.assertTrue((path / "pilot-measurement.json").is_file())


if __name__ == "__main__":
    unittest.main()
