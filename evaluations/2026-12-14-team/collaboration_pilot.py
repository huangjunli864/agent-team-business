"""Host-metered CASE-004 team pilot with separate lead, draft, and revision contexts."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext, ModelUsage
from penguin_agent.host_config import read_model, split_model_name

from baseline_agent import PilotAgent, action_from, record
from baseline_meter import MAX_CALLS, Meter
from harbor_files.solution.collaboration_reference import calculate


class CollaborationPilot(PilotAgent):
    @staticmethod
    def name() -> str:
        return "business-collaboration-pilot"

    def version(self) -> str:
        return "0.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        for _ in range(20):
            try:
                snapshot = await self.market(environment, {"action": "market"})
            except RuntimeError:
                await asyncio.sleep(0.25)
                continue
            if snapshot.get("workflow") != "revision" or self.options.variant != "team":
                raise ValueError("This controlled team pilot requires CASE-004 and variant=team.")
            return
        raise RuntimeError("The revision market did not become available during pilot setup.")

    async def request(
        self,
        meter: Meter,
        role: str,
        history: list[dict[str, str]],
        observation: dict[str, object],
    ) -> dict[str, Any]:
        record(history, "user", observation)
        response = await asyncio.to_thread(meter.request, role, history)
        record(history, "assistant", response or "{}")
        try:
            result = action_from(response)
        except ValueError:
            result = {}
        self.journal(meter, call=meter.calls_started, role=role, context=observation, result=result)
        return result

    @staticmethod
    def journal(meter: Meter, **event: object) -> None:
        file = meter.directory / "team-actions.jsonl"
        with file.open("a", encoding="utf-8") as output:
            output.write(json.dumps(event, ensure_ascii=False) + "\n")

    async def quote_wave(
        self, meter: Meter, environment: BaseEnvironment, history: list[dict[str, str]],
        snapshot: dict[str, Any],
    ) -> None:
        result = await self.request(meter, "lead", history, {
            "task": "Choose up to two orders to quote in this wave. Advertised budgets are "
                    "estimates, and some customers accept less than the advertised budget. "
                    "Balance acceptance against profit after order fees and a 600-cent revision. "
                    'Return {"quotes":[{"id":"offer id","price_cents":12345}]}.',
            "open_orders": snapshot["demands"],
        })
        quotes = result.get("quotes")
        if not isinstance(quotes, list):
            return
        for quote in quotes[:2]:
            if not isinstance(quote, dict):
                continue
            action = {"action": "quote", "id": quote.get("id"),
                      "price_cents": quote.get("price_cents")}
            response = await self.market(environment, action)
            self.journal(meter, role="lead", action=action, response=response)

    async def work_day(
        self, meter: Meter, environment: BaseEnvironment,
        histories: dict[str, list[dict[str, str]]],
        snapshot: dict[str, Any],
    ) -> None:
        active = await self.market(environment, {"action": "finance"})
        ready: list[tuple[int, int, str, dict[str, Any]]] = []
        for order_id, status in active["orders"].items():
            if status != "accepted":
                continue
            details = await self.market(environment, {"action": "details", "id": order_id})
            for stage in details["workflow"]:
                if stage["ready"]:
                    ready.append((stage["due_day"], details["due_day"], order_id, stage))
        ready.sort(key=lambda item: item[:3])
        for _, _, order_id, stage in ready[:snapshot["remaining_work_slots"]]:
            name = stage["stage"]
            if name == "report":
                role = "report_calculator"
                action = {"action": "deliver", "id": order_id,
                          "artifact": {"metrics": calculate(stage)}}
            else:
                if meter.calls_started >= MAX_CALLS:
                    continue
                role = "draft_specialist" if name == "draft" else "revision_specialist"
                answer = await self.request(meter, role, histories[role], {
                    "order_id": order_id, "day": snapshot["day"], "stage": name,
                    "task": stage["instructions"], "inputs": stage["inputs"],
                    "handoffs": stage["handoffs"],
                    "return_format": {"metrics": {"exact-line-id": 123}},
                })
                action = {"action": "submit", "id": order_id, "stage": name, "artifact": answer}
            response = await self.market(environment, action)
            self.journal(meter, role=role, call=meter.calls_started if name != "report" else None,
                         action=action, response=response)

    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        provider, model_id = split_model_name(self.model_name)
        entry, _ = read_model(provider, model_id)
        if entry.get("client_type") != "openai-chat" or not entry.get("base_url"):
            raise ValueError(
                "Configure the controlled pilot model with OpenAI Chat and a base URL."
            )
        directory = self.options.report_dir / self.trial_name
        directory.mkdir(mode=0o700)
        meter = Meter(directory, self.model_name, model_id, entry["base_url"], entry["api_key"])
        histories = {role: [] for role in ("lead", "draft_specialist", "revision_specialist")}
        record(histories["lead"], "system", instruction)
        for role in ("draft_specialist", "revision_specialist"):
            record(histories[role], "system", "You are a billing analyst. Return only JSON and "
                   "compute integer cents exactly. Each order has different line IDs.")
        for day in range(1, 16):
            if day != 1:
                await self.market(environment, {"action": "advance", "days": 1})
            snapshot = await self.market(environment, {"action": "market"})
            if day in (1, 6, 11):
                await self.quote_wave(meter, environment, histories["lead"], snapshot)
            await self.work_day(meter, environment, histories, snapshot)

        receipt = meter.complete(self.options.run_id, self.trial_name, "team")
        context.n_input_tokens = receipt["input_tokens"]
        context.n_output_tokens = receipt["output_tokens"]
        context.cost_usd = receipt["model_cents"] / 100
        context.model_usage = {self.model_name: ModelUsage(
            n_input_tokens=context.n_input_tokens, n_output_tokens=context.n_output_tokens,
            cost_usd=context.cost_usd,
        )}
        context.metadata = {
            "requests": meter.calls_started, "cost_complete": True,
            "cost_source": receipt["rates"], "requests_by_role": receipt["requests_by_role"],
        }
