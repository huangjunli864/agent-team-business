"""Stage a private Harbor 0.23 task for one business Case."""

import argparse
import json
import re
import shutil
from pathlib import Path

from market import ALL_CASES, COLLABORATION_CASES, ROOT
from run import write_object

CASE_IDS = {
    "dev": "CASE-001-data-service-dev",
    "test": "CASE-002-data-service-test",
    "reconciliation": "CASE-003-cross-source-reconciliation",
    "revision": "CASE-004-customer-revision",
    "dispatch": "CASE-005-fulfillment-dispatch",
}
PACKAGE = ROOT.parent / "penguin-harness-benchmark/packages/agent-team-business"
WORKDIR = "/opt/business-market"


def stage(case: str, seed: int, run_id: str, output: Path, package: Path) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}", run_id):
        raise ValueError("Run ID must use 1–80 letters, digits, underscores or hyphens.")
    case_id = CASE_IDS[case]
    statement = (package / case_id / "statement/README.md").read_text(encoding="utf-8")
    statement = statement.split("## Running", 1)[0].rstrip()
    instructions = (
        "collaboration-instructions.md"
        if case in COLLABORATION_CASES else "market-instructions.md"
    )
    instruction = statement + (ROOT / "harbor_files" / instructions).read_text(encoding="utf-8")
    task_config = (ROOT / "harbor_files/task.toml").read_text(encoding="utf-8")

    output.mkdir(mode=0o700)
    task = output / "tasks" / case_id
    environment = task / "environment"
    environment.mkdir(parents=True)
    sidecar = output / "private-market"
    (sidecar / "scenarios").mkdir(parents=True)
    reports = output / "private-reports"
    reports.mkdir(mode=0o700)
    for filename in ("market.py", "market_server.py", "run.py"):
        shutil.copyfile(ROOT / filename, sidecar / filename)
    if case in COLLABORATION_CASES:
        shutil.copyfile(ROOT / "collaboration_market.py", sidecar / "collaboration_market.py")
    else:
        shutil.copyfile(ROOT / f"scenarios/{case}.jsonl", sidecar / f"scenarios/{case}.jsonl")
    shutil.copytree(ROOT / "harbor_files/solution", task / "solution")
    shutil.copytree(ROOT / "harbor_files/tests", task / "tests")

    (task / "instruction.md").write_text(instruction, encoding="utf-8")
    (task / "task.toml").write_text(task_config, encoding="utf-8")
    compose = {
        "services": {
            "business-market": {
                "image": "python:3.12.12-slim-bookworm",
                "network_mode": "service:main",
                "read_only": True,
                "tmpfs": ["/tmp"],
                "working_dir": WORKDIR,
                "volumes": [
                    {
                        "type": "bind",
                        "source": str(sidecar),
                        "target": WORKDIR,
                        "read_only": True,
                    }
                ],
                "command": [
                    "python3", "-B", "market_server.py", "serve",
                    "--case", case, "--seed", str(seed), "--run-id", run_id,
                ],
            },
        },
    }
    (environment / "docker-compose.yaml").write_text(
        json.dumps(compose, indent=2) + "\n", encoding="utf-8"
    )
    write_object(
        output / "manifest.json",
        {"run_id": run_id, "case": case, "task": str(task), "report_dir": str(reports)},
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=ALL_CASES, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--package", type=Path, default=PACKAGE)
    args = parser.parse_args()
    try:
        stage(args.case, args.seed, args.run_id, args.out.resolve(), args.package.resolve())
    except (OSError, ValueError) as error:
        parser.exit(1, f"prepare_harbor: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
