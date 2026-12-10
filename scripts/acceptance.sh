#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."

python_bin=${ACCEPTANCE_PYTHON:-python3}
port=${ACCEPTANCE_PORT:-18083}
restore_port=${ACCEPTANCE_RESTORE_PORT:-18084}
env_file=${ACCEPTANCE_ENV_FILE:-.env.mvp.example}
project="steelvision-acceptance-$(date +%s)-$$"
restored="${project}-restore"
origin="http://localhost:$port"
restore_origin="http://localhost:$restore_port"
evidence=${ACCEPTANCE_REPORT_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/steelvision-report.XXXXXX")}
scratch=$(mktemp -d "${TMPDIR:-/tmp}/steelvision-acceptance.XXXXXX")
mkdir -p "$evidence"

# Load credentials and fixture paths for the isolated stacks.
set -a
source "$env_file"
set +a

source_stack() {
    API_PORT="$port" PUBLIC_ORIGIN="$origin" docker compose -p "$project" --env-file "$env_file" "$@"
}
restored_stack() {
    API_PORT="$restore_port" PUBLIC_ORIGIN="$restore_origin" docker compose -p "$restored" --env-file "$env_file" "$@"
}
cleanup() {
    local status=$?
    if [[ "${ACCEPTANCE_KEEP_STACKS:-0}" == 0 ]]; then
        source_stack down --volumes
        restored_stack down --volumes
    fi
    rm -rf "$scratch"
    return "$status"
}
trap cleanup EXIT

source_stack up --build --wait --wait-timeout 120
provider=$(source_stack exec -T worker printenv ORT_EXECUTION_PROVIDER)
if [[ "${ACCEPTANCE_REQUIRE_ACCELERATOR:-0}" == 1 && "$provider" == CPUExecutionProvider ]]; then
    echo "The target acceptance run requires an accelerator provider" >&2
    exit 1
fi
printf '%s\n' "$provider" > "$evidence/onnx-provider.txt"

API_URL="$origin" "$python_bin" -m backend.tests.smoke_mvp
API_URL="$origin" "$python_bin" -m backend.tests.smoke_roles
# The fixture changes only the ONNX model_version metadata field.
alternate=$("$python_bin" -c 'import sys; from pathlib import Path; sys.stdout.buffer.write(Path(sys.argv[1]).read_bytes() + b"\x28\x02")' "$MODEL_FILE" |
    source_stack exec -T worker python -m backend.app.registry classifier --threshold 0.4)
"$python_bin" -m backend.tests.acceptance exercise --url "$origin" --state "$scratch/state.json" --alternate "$alternate" |
    tee "$evidence/automatic-cycle.json"

fault_check() {
    local service=$1 down_check=$2 up_check=$3 status=0
    source_stack stop "$service"
    "$python_bin" -m backend.tests.acceptance "$down_check" --url "$origin" --state "$scratch/state.json" \
        --alternate "$alternate" || status=$?
    source_stack start "$service"
    if [[ "$status" != 0 ]]; then
        return "$status"
    fi
    "$python_bin" -m backend.tests.acceptance "$up_check" --url "$origin" --state "$scratch/state.json"
}
fault_check worker queued recovered | tee "$evidence/worker-restart.txt"
fault_check mlflow mlflow_offline mlflow_recovered | tee "$evidence/mlflow-outage.txt"

# Keep the snapshot limited to complete real artifacts. Synthetic load data follows the restore check.
API_PORT="$port" PUBLIC_ORIGIN="$origin" "$python_bin" scripts/snapshot.py backup --project "$project" --env-file "$env_file" "$scratch/backup"
API_PORT="$restore_port" PUBLIC_ORIGIN="$restore_origin" "$python_bin" scripts/snapshot.py restore --project "$restored" --env-file "$env_file" "$scratch/backup" |
    tee "$evidence/restoration.txt"
"$python_bin" -m backend.tests.acceptance restored --url "$restore_origin" --state "$scratch/state.json"
restored_stack exec -T api python -c '
import hashlib, json, os, sys
import httpx
state = json.load(sys.stdin)
url = os.environ["MLFLOW_TRACKING_URI"] + "/api/2.0/mlflow/"
for run_id in state["mlflow_runs"]:
    run = httpx.get(url + "runs/get", params={"run_id": run_id}).raise_for_status().json()["run"]
    assert run["info"]["status"] == "FINISHED"
alias = httpx.get(url + "registered-models/alias", params={"name": "steelvision-classifier", "alias": "active"}).raise_for_status().json()
assert alias["model_version"]["source"].endswith(state["baseline_model"].split(":")[-1] + ".onnx")
relative = alias["model_version"]["source"].removeprefix("mlflow-artifacts:/")
artifact = httpx.get(os.environ["MLFLOW_TRACKING_URI"] + "/api/2.0/mlflow-artifacts/artifacts/" + relative).raise_for_status()
assert hashlib.sha256(artifact.content).hexdigest() == state["baseline_model"].split(":")[-1]
print("Restored MLflow tracking runs and active model alias verified")
' < "$scratch/state.json"

run_id=$("$python_bin" -c 'import json, sys; print(json.load(open(sys.argv[1]))["run_id"])' "$scratch/state.json")
batch="load-$project"
source_stack exec -T -e ACCEPTANCE_PROJECT="$project" api python -m backend.tests.acceptance_data "$run_id" "$batch"
"$python_bin" -m backend.tests.acceptance analytics --url "$origin" --state "$scratch/state.json" --batch "$batch" |
    tee "$evidence/analytics.json"
node frontend/acceptance/check.mjs "$origin" "$scratch/state.json" | tee "$evidence/browser.json"
printf 'Acceptance evidence: %s\n' "$evidence"
