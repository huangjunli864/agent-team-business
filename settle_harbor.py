"""Settle a Harbor model trial using a trusted external resource receipt."""

import argparse
import json
from pathlib import Path

from market import RESOURCE_COSTS, settle
from run import read_object


def settle_trial(
    trial: dict[str, object], audit: dict[str, object], receipt: dict[str, object]
) -> dict[str, object]:
    name = trial.get("trial_name")
    if not name or audit.get("harbor_trial") != name or receipt.get("harbor_trial") != name:
        raise ValueError("Harbor result, market audit and resource receipt must match the trial.")
    agent = trial.get("agent_info")
    if (
        not isinstance(agent, dict)
        or not agent.get("name")
        or agent["name"] == "oracle"
        or audit.get("verification_mode") != "audit"
    ):
        raise ValueError("A formal settlement requires a model trial in audit mode.")
    execution = trial.get("agent_execution")
    if not trial.get("finished_at") or not isinstance(execution, dict) or not execution.get(
        "started_at"
    ):
        raise ValueError("Harbor has no completed trial with an Agent execution.")
    failure = trial.get("exception_info")
    if failure and (
        not isinstance(failure, dict) or failure.get("exception_type") != "AgentTimeoutError"
    ):
        raise ValueError("Harbor recorded a trial exception. Review it before settlement.")
    evidence = receipt.get("evidence")
    if not isinstance(evidence, dict):
        raise ValueError("The external resource receipt must include evidence references.")
    for cost in RESOURCE_COSTS:
        value = evidence.get(cost)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"The external resource receipt is missing evidence for {cost}.")

    result = settle(audit, receipt)
    context = trial.get("agent_result")
    diagnostics: dict[str, object] = {}
    if isinstance(context, dict):
        diagnostics["reported_model_cost_usd"] = context.get("cost_usd")
        metadata = context.get("metadata")
        if isinstance(metadata, dict):
            if metadata.get("status") in ("config_failed", "server_failed"):
                raise ValueError("PenguinHarness did not start a valid Agent run.")
            if metadata.get("requests") == 0:
                raise ValueError("PenguinHarness recorded zero model requests.")
            for key in ("cost_complete", "n_sessions", "requests"):
                if key in metadata:
                    diagnostics[key] = metadata[key]
    return {
        **result,
        "harbor_trial": name,
        "case": audit.get("case"),
        "evidence": {key: evidence[key] for key in RESOURCE_COSTS},
        "adapter_diagnostics": diagnostics,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trial", type=Path, required=True, help="Harbor trial result.json.")
    parser.add_argument("--audit", type=Path, required=True, help="Host-only business audit.")
    parser.add_argument("--usage", type=Path, required=True, help="Trusted resource receipt.")
    args = parser.parse_args()
    try:
        trial, audit, receipt = (
            read_object(path.read_text(encoding="utf-8"))
            for path in (args.trial, args.audit, args.usage)
        )
        print(json.dumps(settle_trial(trial, audit, receipt), indent=2, ensure_ascii=False))
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(1, f"settle_harbor: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
