"""Host-only metering for the OpenAI Chat pilot baseline."""

import json
import os
import time
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from market import PRICEBOOK_VERSION, integer
from run import read_object, write_object

RATE_ID = "pilot-usd-v1"
INPUT_CENTS_PER_MILLION = 200
OUTPUT_CENTS_PER_MILLION = 800
CPU_CENTS_PER_HOUR = 30
RESERVED_CPUS = 2
MAX_CALLS = 20
MAX_OUTPUT_TOKENS = 640
MAX_REQUEST_BYTES = 160_000


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cached_tokens: int | None


def parse_usage(response: dict[str, object]) -> Usage:
    usage = response.get("usage")
    if not isinstance(usage, dict):
        raise ValueError("The provider did not return a usage record.")
    prompt = integer(usage.get("prompt_tokens"), "usage.prompt_tokens", 1)
    completion = integer(usage.get("completion_tokens"), "usage.completion_tokens")
    details = usage.get("prompt_tokens_details")
    cached = details.get("cached_tokens") if isinstance(details, dict) else None
    if cached is None:
        cached = usage.get("prompt_cache_hit_tokens")
    if cached is not None:
        cached = integer(cached, "usage.cached_tokens")
        if cached > prompt:
            raise ValueError("Provider cached-token count exceeds total input tokens.")
    return Usage(prompt, completion, cached)


def round_cents(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_CEILING))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


class Meter:
    def __init__(
        self, directory: Path, model_ref: str, model_id: str, base_url: str, key: str
    ) -> None:
        endpoint = urlsplit(base_url)
        if (
            endpoint.scheme != "https" or not endpoint.hostname or endpoint.username
            or endpoint.password or endpoint.query or endpoint.fragment
        ):
            raise ValueError("The pilot model base URL must be an HTTPS origin or path.")
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self.model_ref = model_ref
        self.model_id = model_id
        self.key = key
        self.directory = directory
        self.usage: list[tuple[str, Usage]] = []
        self.opened = time.monotonic()
        self.journal = directory / "provider-usage.jsonl"
        self.calls_started = 0
        self.opener = build_opener(NoRedirect())

    def _event(self, **event: object) -> None:
        # An unpaired started event makes interrupted or unpriced provider calls visible.
        with self.journal.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False) + "\n")
            file.flush()
            os.fsync(file.fileno())

    def request(self, role: str, messages: list[dict[str, str]]) -> str:
        payload = json.dumps({
            "model": self.model_id,
            "messages": messages,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "temperature": 0,
            "stream": False,
            "enable_thinking": False,
            "response_format": {"type": "json_object"},
        }).encode()
        if self.calls_started >= MAX_CALLS or len(payload) > MAX_REQUEST_BYTES:
            raise ValueError("The pilot request exceeds the predeclared model budget.")
        self.calls_started += 1
        call = self.calls_started
        self._event(event="started", call=call, role=role, model=self.model_ref)
        request = Request(
            self.endpoint,
            data=payload,
            headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with self.opener.open(request, timeout=30) as response:
                result = read_object(response.read(1_000_000).decode())
                request_id = response.headers.get("x-request-id")
        except HTTPError as error:
            raise RuntimeError(f"Pilot model returned HTTP {error.code}.") from None
        except URLError:
            raise RuntimeError("The pilot model endpoint is unreachable.") from None
        usage = parse_usage(result)
        self.usage.append((role, usage))
        self._event(
            event="metered", call=call, role=role, model=self.model_ref,
            provider_request_id=request_id, **asdict(usage),
        )
        choices = result.get("choices")
        if isinstance(choices, list) and choices and isinstance(choices[0], dict):
            message = choices[0].get("message")
            if isinstance(message, dict) and isinstance(message.get("content"), str):
                return message["content"]
        return ""

    def complete(self, run_id: str, trial: str, variant: str) -> dict[str, object]:
        if not self.usage or len(self.usage) != self.calls_started:
            raise ValueError("The pilot cannot settle without usage for every provider request.")
        elapsed_ms = int((time.monotonic() - self.opened) * 1000)
        input_tokens = sum(usage.input_tokens for _, usage in self.usage)
        output_tokens = sum(usage.output_tokens for _, usage in self.usage)
        model_cost = Decimal(
            input_tokens * INPUT_CENTS_PER_MILLION + output_tokens * OUTPUT_CENTS_PER_MILLION
        ) / 1_000_000
        compute_cost = Decimal(elapsed_ms * RESERVED_CPUS * CPU_CENTS_PER_HOUR) / 3_600_000
        roles = dict(Counter(role for role, _ in self.usage))
        measurement = {
            "elapsed_ms": elapsed_ms,
            "reserved_cpus": RESERVED_CPUS,
            "cpu_cents_per_hour": CPU_CENTS_PER_HOUR,
            "input_cents_per_million": INPUT_CENTS_PER_MILLION,
            "output_cents_per_million": OUTPUT_CENTS_PER_MILLION,
            "human_interventions": 0,
            "paid_tool_calls": 0,
            "model_call_limit": MAX_CALLS,
            "model_output_limit_per_call": MAX_OUTPUT_TOKENS,
        }
        write_object(self.directory / "pilot-measurement.json", measurement)
        receipt = {
            "run_id": run_id,
            "harbor_trial": trial,
            "pricebook_version": PRICEBOOK_VERSION,
            "rates": RATE_ID,
            "variant": variant,
            "model": self.model_ref,
            "model_cents": round_cents(model_cost),
            "compute_cents": round_cents(compute_cost),
            "labor_cents": 0,
            "tools_cents": 0,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "requests_by_role": roles,
            "evidence": {
                "model_cents": self.journal.name,
                "compute_cents": "pilot-measurement.json",
                "labor_cents": "pilot-measurement.json",
                "tools_cents": "pilot-measurement.json",
            },
        }
        write_object(self.directory / "trusted-usage.json", receipt)
        return receipt
