# Issue #53 · CASE-004 team pilot

Both trials used the billing revision market at seed `20261214` and Qwen3.8-Flash. The market generates synthetic customer data and revenue. The model requests were real.

| Trial | Accepted | On-time | Verified member handoffs | Simulated net profit |
|---|---:|---:|---:|---:|
| Native PenguinHarness 0.2.22 team | 6 | 3 | 12 | Unscored. Operating result before external costs was −$229.09. |
| Host-metered team with scripted scheduling and report aggregation | 4 | 4 | 8 | $114.06, reward 1 |

## Native team

Harbor 0.23.0 ran the native agent with medium effort and a 420-second soft timeout. The lead launched eight child sessions. The children's tool outputs match all 12 verified handoff hashes in the market audit. The market sealed on day 14 with three final reports outstanding. The soft timeout aborted one model request, so the cost summary covers recorded usage and the run has no formal reward. This trial used Harbor's public network policy. The nonnegative resource costs could only decrease its operating result.

## Host-metered team

The lead prices orders, and independent draft and revision roles prepare their own artifacts. A script prioritizes ready work by deadline and computes the final totals and deltas from verified handoffs. The run tests live model work and handoffs under controlled scheduling. The 11 model requests were split across lead (3), draft (4), and revision (4). Each request has a corresponding usage record and all eight submissions are linked to the ledger by artifact hash. No person intervened in the run. Docker disabled container egress. The host made the model calls.

The model returned 11,252 input and 917 output tokens. Active wall time was 26.870 seconds. The pilot rate card charged $2/$8 per million input/output tokens and $0.30 per reserved CPU-hour, for $0.03 model and $0.01 compute costs after rounding. Labor and paid-tool costs were zero. Simulated net profit was $611.26 revenue less $223.16 in order fees, $250.00 operating overhead, $24.00 in rework, and $0.04 in resource costs. These two trials used different orchestration and do not estimate a causal effect of teamwork.

## Reproduce

Check out the [runner at the fixed commit](https://github.com/huangjunli864/agent-team-business/tree/381ac6a3551832fc9d8a341070124f0e6f0d01c7) and the [reviewed Benchmark checkout](https://github.com/huangjunli864/penguin-harness-benchmark/tree/8bbe4a5ce3032109f538f5b75fd81017f7e52dbb) side by side. Set `ADAPTER_DIR` to its `agents/` directory and `EVIDENCE_DIR` to this evaluation directory. The Qwen model must already be configured in PenguinHarness. From the runner root, execute:

```bash
export PYTHONPATH="$PWD:$ADAPTER_DIR:$EVIDENCE_DIR"
trial_root="$(mktemp -d)"
run_id=revision-metered-team-20261214
python3 prepare_harbor.py --case revision --seed 20261214 --run-id "$run_id" --out "$trial_root/stage"
uvx --from harbor==0.23.0 harbor run -p "$trial_root/stage/tasks" \
  -a collaboration_pilot:CollaborationPilot -m qwen-token-plan/qwen3.8-flash \
  --ak variant=team --ak "run_id=$run_id" --ak "report_dir=$trial_root/stage/private-reports" \
  --extra-docker-compose "$EVIDENCE_DIR/evidence/controlled/isolated-compose.yaml" \
  --verifier harbor_verifier:MarketVerifier \
  --verifier-kwarg "report_dir=$trial_root/stage/private-reports" \
  -k 1 -n 1 --job-name "$run_id" -o "$trial_root/jobs" -y
python3 settle_harbor.py --trial "$trial_root/jobs/$run_id"/CASE-004*/result.json \
  --audit "$trial_root/stage/private-reports"/CASE-004*/business-audit.json \
  --usage "$trial_root/stage/private-reports"/CASE-004*/trusted-usage.json
```

The evidence folders preserve the two market ledgers, handoff-to-session or handoff-to-request mappings, and cost evidence. The host receipt and settlement are under `evidence/controlled/`.

The public evidence omits provider request IDs and preserves the complete usage counters and request sequence. Source hashes refer to the original archived files.
