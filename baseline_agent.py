"""Controlled single/dual-role Harbor baseline with host-metered model calls."""

import asyncio
import json
import shlex
from pathlib import Path
from time import monotonic

from harbor.agents.base import BaseAgent
from harbor.agents.options import AgentOptions
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext, ModelUsage
from penguin_agent.host_config import read_model, split_model_name
from pydantic import Field

from baseline_meter import MAX_CALLS, Meter
from market import METRICS
from run import read_object


MARKET_CLIENT = """
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen
request = Request("http://127.0.0.1:8080/action", data=sys.argv[1].encode(),
                  headers={"Content-Type": "application/json"})
try:
    with urlopen(request, timeout=8) as response:
        print(response.read().decode())
except HTTPError as error:
    print(error.read().decode())
"""
QUOTE_REQUEST = """
Choose up to two open demands with viable fees, and choose a price for each.
If capacity is listed, select orders whose total capacity fits the window.
Compare each advertised budget minus its fee. Total profit also covers fixed operating costs.
Use the exact id from the snapshot and a positive integer price in cents.
Use an empty quote list when you choose to skip this window. Choose how many days
to advance after handling those orders. Use zero days to close operations.
Return JSON only in this shape:
{"quotes":[{"id":"exact-id","price_cents":12345}],"advance_days":4}
"""
QUERY_REQUEST = """
Design the analysis query for this order. Use the exact target segment, status
and metric names in the supplied brief. The calculator applies your query to all
order records, and your result becomes the submitted artifact. Return JSON only:
{"segment":"exact-segment","status":"exact-status","metrics":["exact-metric-name"]}
"""


class PilotOptions(AgentOptions):
    variant: str = Field(description="Pilot condition: solo or team.")
    report_dir: Path = Field(description="Host-only directory for pilot evidence.")
    run_id: str = Field(description="ID of the prepared market run.")


def action_from(text: str) -> dict[str, object]:
    content = text.strip()
    if content.startswith("```json") and content.endswith("```"):
        content = content[7:-3].strip()
    return read_object(content)


def calculation(action: dict[str, object], details: dict[str, object]) -> dict[str, object]:
    segment, status = action.get("segment"), action.get("status")
    requested = action.get("metrics")
    if (
        not isinstance(segment, str)
        or not isinstance(status, str)
        or not isinstance(requested, list)
        or not requested
        or any(not isinstance(item, str) or item not in METRICS for item in requested)
    ):
        return {"error": "Specify a segment, a status, and the names of the requested metrics."}
    rows = details.get("records")
    if not isinstance(rows, list):
        return {"error": details.get("error") or "No market records for this demand."}
    segment_rows = [row for row in rows if row["segment"] == segment]
    target_rows = [row for row in segment_rows if row["status"] == status]
    count, total = len(target_rows), len(segment_rows)
    amount = sum(row["amount_cents"] for row in target_rows)
    cost = sum(row["cost_cents"] for row in target_rows)
    values = {
        "amount": amount, "cost": cost, "net": amount - cost, "count": count,
        "distinct": len({row["account_id"] for row in target_rows}),
        "peak": max((row["amount_cents"] for row in target_rows), default=0),
        "rate": (count * 20_000 + total) // (2 * total) if total else 0,
    }
    return {"metrics": {item: values[item] for item in requested}}


def record(observations: list[dict[str, str]], role: str, value: object) -> None:
    observations.append({
        "role": role,
        "content": value if isinstance(value, str) else json.dumps(value, ensure_ascii=False),
    })


class PilotAgent(BaseAgent):
    options_model = PilotOptions
    options: PilotOptions

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        if self.options.variant not in ("solo", "team"):
            raise ValueError("Pilot variant must be solo or team.")
        self.trial_name = self.logs_dir.parent.name

    @staticmethod
    def name() -> str:
        return "business-pilot"

    def version(self) -> str:
        return "0.2.1"

    async def setup(self, environment: BaseEnvironment) -> None:
        for _ in range(20):
            try:
                snapshot = await self.market(environment, {"action": "market"})
                if "workflow" in snapshot:
                    raise ValueError("The metrics pilot supports dev and test only.")
                return
            except RuntimeError:
                await asyncio.sleep(0.25)
        raise RuntimeError("The market did not become available during pilot setup.")

    async def market(
        self, environment: BaseEnvironment, action: dict[str, object]
    ) -> dict[str, object]:
        command = shlex.join(["python3", "-B", "-c", MARKET_CLIENT, json.dumps(action)])
        response = await environment.exec(command, timeout_sec=12)
        if response.return_code != 0:
            raise RuntimeError("The pilot could not reach the Harbor market.")
        return read_object(response.stdout or "")

    async def decide(
        self,
        meter: Meter,
        role: str,
        history: list[dict[str, str]],
        prompt: str,
        observation: dict[str, object],
    ) -> dict[str, object]:
        record(history, "user", {"instructions": prompt, **observation})
        text = await asyncio.to_thread(meter.request, role, history)
        record(history, "assistant", text or "{}")
        try:
            decision = action_from(text)
        except ValueError:
            decision = {"error": "Model response was not a JSON object."}
        with (meter.directory / "pilot-decisions.jsonl").open("a", encoding="utf-8") as file:
            file.write(json.dumps({
                "call": meter.calls_started,
                "role": role,
                "phase": "offer" if prompt == QUOTE_REQUEST else "analysis",
                "decision": decision,
            }, ensure_ascii=False) + "\n")
        return decision

    async def fulfill(
        self,
        meter: Meter,
        environment: BaseEnvironment,
        demand_id: str,
        analyst: list[dict[str, str]],
        role: str,
    ) -> dict[str, object]:
        details = await self.market(environment, {"action": "details", "id": demand_id})
        brief = {key: value for key, value in details.items() if key != "records"}
        query = await self.decide(meter, role, analyst, QUERY_REQUEST, {"brief": brief})
        artifact = calculation(query, details)
        if "metrics" not in artifact:
            return artifact
        return await self.market(
            environment, {"action": "deliver", "id": demand_id, "artifact": artifact}
        )

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        provider, model_id = split_model_name(self.model_name)
        entry, _ = read_model(provider, model_id)
        if entry.get("client_type") != "openai-chat" or not entry.get("base_url"):
            raise ValueError("Configure an OpenAI Chat-compatible model with an explicit base URL.")
        directory = self.options.report_dir / self.trial_name
        directory.mkdir(mode=0o700)
        meter = Meter(directory, self.model_name, model_id, entry["base_url"], entry["api_key"])
        team = self.options.variant == "team"
        lead_role = "leader" if team else "solo"
        analyst_role = "analyst" if team else "solo"
        lead: list[dict[str, str]] = []
        record(lead, "system", instruction)
        analyst: list[dict[str, str]] = [] if team else lead
        if team:
            record(analyst, "system", "You are the analysis specialist in a data-services company.")

        deadline = monotonic() + 180
        delegated_orders: list[str] = []
        while meter.calls_started < MAX_CALLS and monotonic() < deadline:
            market = await self.market(environment, {"action": "market"})
            finance = await self.market(environment, {"action": "finance"})
            plan = await self.decide(
                meter, lead_role, lead, QUOTE_REQUEST, {"market": market, "finance": finance}
            )
            quotes = plan.get("quotes")
            outcomes: list[dict[str, object]] = []
            if isinstance(quotes, list):
                for quote in quotes[:2]:
                    if meter.calls_started >= MAX_CALLS or monotonic() >= deadline:
                        break
                    if not isinstance(quote, dict) or not isinstance(quote.get("id"), str):
                        continue
                    demand_id = quote["id"]
                    offer = await self.market(environment, {**quote, "action": "quote"})
                    outcome: dict[str, object] = {"id": demand_id, "quote": offer}
                    if offer.get("status") == "accepted":
                        outcome["delivery"] = await self.fulfill(
                            meter, environment, demand_id, analyst, analyst_role
                        )
                        if team:
                            delegated_orders.append(demand_id)
                    outcomes.append(outcome)
            days = plan.get("advance_days")
            if type(days) is not int or days <= 0 or market["day"] + days > 24:
                break
            record(lead, "user", {"order_outcomes": outcomes})
            await self.market(environment, {"action": "advance", "days": days})

        receipt = meter.complete(self.options.run_id, self.trial_name, self.options.variant)
        context.n_input_tokens = receipt["input_tokens"]
        context.n_output_tokens = receipt["output_tokens"]
        context.cost_usd = receipt["model_cents"] / 100
        context.model_usage = {
            self.model_name: ModelUsage(
                n_input_tokens=context.n_input_tokens,
                n_output_tokens=context.n_output_tokens,
                cost_usd=context.cost_usd,
            ),
        }
        context.metadata = {
            "requests": meter.calls_started,
            "cost_complete": True,
            "cost_source": receipt["rates"],
            "requests_by_role": receipt["requests_by_role"],
            "delegated_orders": delegated_orders,
        }
