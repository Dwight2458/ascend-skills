#!/usr/bin/env bash
set -euo pipefail

cd "${RUN_DIR:-$PWD}"
if [[ ! -f aisbench_test.py || ! -f config.py ]]; then
  printf 'Expected aisbench_test.py and config.py in %s\n' "$PWD" >&2
  exit 2
fi

dataset_type="${DATASET_TYPE:-normal}"
dataset_file="${DATASET_FILE:-}"
prefix_test="${PREFIX_TEST:-0}"
warmup="${WARMUP:-}"
if [[ -z "$warmup" ]]; then
  warmup=1
  if [[ "$dataset_type" == prefix_cache ]]; then
    warmup=0
  fi
fi
if [[ "$prefix_test" == 1 && ( "$dataset_type" != prefix_cache || -n "$dataset_file" ) ]]; then
  printf 'PREFIX_TEST=1 requires a generated prefix_cache dataset.\n' >&2
  exit 2
fi
if [[ -e warmup_command.txt || -e formal_command.txt ]]; then
  printf 'Choose a fresh run directory to preserve the previous commands and logs.\n' >&2
  exit 2
fi

common_args=(
  --input_len "${INPUT_LEN:-2048}"
  --output_len "${OUTPUT_LEN:-2048}"
  --concurrency "${CONCURRENCY:-1}"
  --request_rate "${REQUEST_RATE:-0}"
  --test_type "${TEST_TYPE:-stream}"
  --dataset_type "$dataset_type"
  --repeat_rate "${REPEAT_RATE:-0}"
  --prefix_num "${PREFIX_NUM:-1}"
  --dp "${DP_SIZE:-1}"
  --seed "${SEED:-1}"
)
if [[ -n "${NPU_NUM:-}" ]]; then
  common_args+=(--npu_num "$NPU_NUM")
fi

run_one() {
  local label="$1"
  shift
  local rc=0
  {
    printf '%q ' python3 aisbench_test.py "${common_args[@]}" "$@"
    printf '\n'
  } > "${label}_command.txt"

  python3 aisbench_test.py "${common_args[@]}" "$@" 2>&1 |
    tee "${label}_console.log" || rc=$?
  printf '%s\n' "$rc" > "${label}_return_code.txt"
  return "$rc"
}

if [[ "$warmup" == 1 ]]; then
  # This round can generate a different prefix as the corpus pool advances.
  run_one warmup --data_num "${WARMUP_DATA_NUM:-1}" --repeat 1
fi

formal_args=()
if [[ -n "$dataset_file" ]]; then
  formal_args+=(--dataset "$dataset_file")
else
  formal_args+=(--data_num "${DATA_NUM:-4}")
fi
if [[ "$prefix_test" == 1 ]]; then
  formal_args+=(--prefix_test)
fi
run_one formal --repeat "${REPEAT:-1}" "${formal_args[@]}"
