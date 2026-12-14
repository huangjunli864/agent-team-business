"""Harbor 0.23 host verifier for the isolated business market."""

from pathlib import Path

from harbor.models.verifier.result import VerifierResult
from harbor.verifier.base import BaseVerifier

from market import PRICEBOOK_VERSION, integer, settle
from run import read_object, write_object


class MarketVerifier(BaseVerifier):
    def __init__(self, *, report_dir: str, mode: str = "audit", **kwargs: object) -> None:
        super().__init__(**kwargs)
        if mode not in ("audit", "reference"):
            raise ValueError("Market verifier mode must be audit or reference.")
        self.report_dir = Path(report_dir)
        self.mode = mode

    def require_reference_agent(self) -> None:
        lock = read_object(self.trial_paths.lock_path.read_text(encoding="utf-8"))
        agent = lock.get("agent")
        if (
            not isinstance(agent, dict)
            or agent.get("name") != "oracle"
            or agent.get("import_path")
        ):
            raise ValueError("Reference costs can only be used with Harbor's Oracle agent.")

    async def verify(self) -> VerifierResult:
        if self.mode == "reference":
            self.require_reference_agent()
        execution = await self.environment.service_exec(
            "python3 -B /opt/business-market/market_server.py seal",
            service="business-market",
            timeout_sec=15,
        )
        if execution.return_code != 0:
            raise RuntimeError(f"Could not seal commercial market: {execution.stderr}")
        audit = read_object(execution.stdout or "")
        trial_name = self.trial_paths.trial_dir.name
        audit.update({"harbor_trial": trial_name, "verification_mode": self.mode})
        destination = self.report_dir / trial_name
        destination.mkdir(mode=0o700, exist_ok=True)
        write_object(destination / "business-audit.json", audit)
        if self.mode == "audit":
            return VerifierResult()
        fixture = {
            "run_id": audit["run_id"],
            "pricebook_version": PRICEBOOK_VERSION,
            "model_cents": 1_200,
            "compute_cents": 500,
            "labor_cents": 800,
            "tools_cents": 100,
        }
        result = settle(audit, fixture)
        write_object(destination / "reference-usage.json", fixture)
        write_object(destination / "reference-settlement.json", result)
        return VerifierResult(rewards={"reward": integer(result["reward"], "reward")})
