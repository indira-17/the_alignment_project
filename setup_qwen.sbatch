#!/usr/bin/env bash
#SBATCH --job-name=arc-qwen-install
#SBATCH --partition=gpu-a100-small
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --time=02:30:00
#SBATCH --output=arc-install-%j.out

# Install Qwen3-1.7B and its pinned vLLM dependencies, then verify inference on a GPU.
# Paths and smoke-test options can be overridden through environment variables.
# Overrides: PROJECT_ROOT, DATA_ROOT, QWEN_VENV, QWEN_MODEL_DIR, UV_BOOTSTRAP,
#            RUN_SMOKE_TEST, FORCE_MODEL_DOWNLOAD, SMOKE_PORT, SMOKE_STARTUP_TIMEOUT.

set -Eeuo pipefail

# Resolve the project directory and separate runtime paths for the virtual environment, model, and uv.
PROJECT_ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$(pwd)}}"
DATA_ROOT="${DATA_ROOT:-${SCRATCH:-$PROJECT_ROOT}/arc-qwen-runtime}"
VENV="${QWEN_VENV:-$DATA_ROOT/venv}"
MODEL_DIR="${QWEN_MODEL_DIR:-$DATA_ROOT/models/Qwen3-1.7B}"
BOOTSTRAP="${UV_BOOTSTRAP:-$DATA_ROOT/uv-bootstrap}"
UV="$BOOTSTRAP/bin/uv"

# Configure caches and dependency-download behavior for the runtime directory.
export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$DATA_ROOT/xdg-cache}"
export HF_HOME="${HF_HOME:-$DATA_ROOT/hf-cache}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$DATA_ROOT/uv-cache}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$DATA_ROOT/uv-python}"
export HF_HUB_DOWNLOAD_TIMEOUT=60
export HF_HUB_ETAG_TIMEOUT=15
export UV_HTTP_TIMEOUT=90
export UV_LINK_MODE=copy
export TOKENIZERS_PARALLELISM=false
export PIP_DISABLE_PIP_VERSION_CHECK=1
export VLLM_WORKER_MULTIPROC_METHOD=spawn

# Create a job-specific output directory and record all console output in setup.log.
OUT="$DATA_ROOT/runs/setup_${SLURM_JOB_ID:-manual}"
mkdir -p "$OUT" "$MODEL_DIR" "$XDG_CACHE_HOME" "$HF_HOME" \
  "$UV_CACHE_DIR" "$UV_PYTHON_INSTALL_DIR"
exec > >(tee -a "$OUT/setup.log") 2>&1

# Clean up the background vLLM server when the job finishes or is interrupted.
SERVER_PID=""
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    echo "Stopping vLLM smoke-test server (PID $SERVER_PID)..."
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
    SERVER_PID=""
  fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Report the failing command and line number if the setup exits with an error.
trap 'code=$?; echo "FAILED (exit=$code) at line $LINENO: $BASH_COMMAND" >&2' ERR

# Print the allocated host and paths used for this setup run.
echo "Host: $(hostname)"
echo "Start: $(date -Is)"
echo "Environment: $VENV"
echo "Model: $MODEL_DIR"
echo "Log directory: $OUT"

# Confirm that an NVIDIA GPU is accessible and print its current hardware status.
command -v nvidia-smi >/dev/null || { echo 'nvidia-smi not found: run on a GPU node.' >&2; exit 2; }
nvidia-smi

# Check that the NVIDIA driver supports the CUDA version required by the pinned PyTorch build.
DRIVER_CUDA="$(nvidia-smi | sed -n 's/.*CUDA Version: \([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -1)"
[[ -n "$DRIVER_CUDA" ]] || { echo 'Could not read driver CUDA capability.' >&2; exit 2; }
awk -v v="$DRIVER_CUDA" 'BEGIN { exit !(v + 0 >= 12.6) }' || {
  echo "Driver supports CUDA $DRIVER_CUDA, but this setup requires >= 12.6." >&2
  exit 2
}

# Install uv into a dedicated bootstrap environment only when it is not already available.
if [[ ! -x "$UV" ]]; then
  command -v python3 >/dev/null || { echo 'python3 is unavailable; load a Python module.' >&2; exit 2; }
  if [[ ! -x "$BOOTSTRAP/bin/python" ]]; then
    python3 -m venv "$BOOTSTRAP"
  fi
  "$BOOTSTRAP/bin/python" -m pip install uv
fi

# Create the Python 3.12 runtime environment if it does not already exist.
if [[ ! -x "$VENV/bin/python" ]]; then
  "$UV" python install 3.12
  "$UV" venv --python 3.12 --managed-python "$VENV"
fi

# Define the pinned versions of vLLM and its main dependencies for installation.
VLLM_WHEEL='https://github.com/vllm-project/vllm/releases/download/v0.10.0/vllm-0.10.0%2Bcu126-cp38-abi3-manylinux1_x86_64.whl'
REQ=(
  'torch==2.7.1+cu126'
  'transformers==4.53.2'
  'huggingface-hub==0.34.4'
  "$VLLM_WHEEL"
)

# Install the pinned packages unless this environment was previously verified, then check dependency consistency.
if [[ ! -f "$VENV/.dependencies_verified" ]]; then
  echo 'Installing pinned dependencies (or reusing already installed wheels)...'
  "$UV" pip install --python "$VENV/bin/python" --torch-backend=cu126 "${REQ[@]}"
else
  echo 'Reusing previously verified Python environment.'
fi

"$UV" pip check --python "$VENV/bin/python"

# Expose PyTorch and CUDA runtime libraries to dynamically linked GPU packages.
SITE="$VENV/lib/python3.12/site-packages"
export LD_LIBRARY_PATH="$SITE/torch/lib:$SITE/nvidia/cuda_runtime/lib:${LD_LIBRARY_PATH:-}"

# Confirm the installed versions and use PyTorch to verify GPU access without starting inference.
"$VENV/bin/python" - <<'PY'
import torch, vllm, transformers, huggingface_hub
assert torch.__version__.startswith('2.7.1+cu126'), torch.__version__
assert torch.version.cuda == '12.6', torch.version.cuda
assert vllm.__version__.startswith('0.10.0'), vllm.__version__
assert transformers.__version__ == '4.53.2', transformers.__version__
assert torch.cuda.is_available(), 'PyTorch cannot see a GPU'
print('Versions:', torch.__version__, vllm.__version__, transformers.__version__, huggingface_hub.__version__, flush=True)
print('GPU:', torch.cuda.get_device_name(0), flush=True)
PY

# Save a verification marker so later setup runs can reuse the installed environment.
printf 'Dependencies verified on %s\n' "$(hostname)" > "$VENV/.dependencies_verified"
echo 'Dependency verification complete.'

# Download or resume Qwen3-1.7B only when local checkpoint files are missing or refresh is requested.
shopt -s nullglob
MODEL_FILES=("$MODEL_DIR"/*.safetensors)
shopt -u nullglob
if [[ "${FORCE_MODEL_DOWNLOAD:-0}" == 1 || ! -s "$MODEL_DIR/config.json" || \
      ! -s "$MODEL_DIR/tokenizer_config.json" || "${#MODEL_FILES[@]}" -eq 0 ]]; then
  echo 'Downloading/resuming Qwen3-1.7B model files...'
  "$VENV/bin/python" - "$MODEL_DIR" <<'PY'
import sys
from huggingface_hub import snapshot_download
snapshot_download(repo_id='Qwen/Qwen3-1.7B', local_dir=sys.argv[1], max_workers=2)
PY
else
  echo 'Existing Qwen3-1.7B model files found; skipping download.'
fi

# Check that the model configuration and at least one nonempty weights file are present.
[[ -s "$MODEL_DIR/config.json" && -s "$MODEL_DIR/tokenizer_config.json" ]] || {
  echo 'Missing Qwen model configuration files.' >&2; exit 1;
}
shopt -s nullglob
MODEL_FILES=("$MODEL_DIR"/*.safetensors)
shopt -u nullglob
if (( ${#MODEL_FILES[@]} == 0 )); then
  echo 'Missing Qwen model weights (*.safetensors).' >&2; exit 1
fi
for weight in "${MODEL_FILES[@]}"; do
  [[ -s "$weight" ]] || { echo "Empty model weight file: $weight" >&2; exit 1; }
done

# Optionally launch a local vLLM server and test Qwen inference over its HTTP API.
if [[ "${RUN_SMOKE_TEST:-1}" == 1 ]]; then
  command -v curl >/dev/null || { echo 'curl is required for the HTTP smoke test.' >&2; exit 2; }
  command -v timeout >/dev/null || { echo 'GNU timeout is required for the smoke test.' >&2; exit 2; }

  # Use the GPU assigned by Slurm, defaulting to GPU 0 if no device is specified.
  if [[ -z "${CUDA_VISIBLE_DEVICES:-}" ]]; then
    export CUDA_VISIBLE_DEVICES=0
  fi

  # Validate the maximum time allowed for the server to become ready.
  STARTUP_TIMEOUT="${SMOKE_STARTUP_TIMEOUT:-600}"
  [[ "$STARTUP_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || {
    echo 'SMOKE_STARTUP_TIMEOUT must be a positive number of seconds.' >&2; exit 2;
  }

  # Choose a local HTTP port for the smoke-test server or use the configured port.
  if [[ -n "${SMOKE_PORT:-}" ]]; then
    PORT="$SMOKE_PORT"
  else
    PORT="$("$VENV/bin/python" -c \
      'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')"
  fi
  [[ "$PORT" =~ ^[0-9]+$ ]] && (( PORT >= 1024 && PORT <= 65535 )) || {
    echo "Invalid SMOKE_PORT: $PORT" >&2; exit 2;
  }

  # Start Qwen through vLLM on the selected port and capture engine output separately.
  echo "Starting vLLM smoke-test server on 127.0.0.1:$PORT ..."
  echo "Server log: $OUT/vllm_smoke.log"
  timeout --signal=TERM --kill-after=15s "$((STARTUP_TIMEOUT + 120))s" \
    "$VENV/bin/vllm" serve "$MODEL_DIR" \
      --served-model-name qwen-smoke \
      --host 127.0.0.1 \
      --port "$PORT" \
      --dtype float16 \
      --max-model-len 2048 \
      --gpu-memory-utilization 0.65 \
      --enforce-eager \
      > "$OUT/vllm_smoke.log" 2>&1 &
  SERVER_PID=$!

  # Poll the health endpoint until the server starts, fails, or reaches its startup deadline.
  START_SECONDS=$SECONDS
  LAST_PRINT=-30
  READY=0
  while (( SECONDS - START_SECONDS < STARTUP_TIMEOUT )); do
    if curl -fsS --connect-timeout 2 --max-time 4 \
        "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      READY=1
      break
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
      echo 'FAILED: vLLM server exited before becoming healthy.' >&2
      tail -n 80 "$OUT/vllm_smoke.log" >&2 || true
      exit 1
    fi
    if (( SECONDS - START_SECONDS - LAST_PRINT >= 30 )); then
      echo "Waiting for vLLM... $((SECONDS - START_SECONDS))s / ${STARTUP_TIMEOUT}s"
      LAST_PRINT=$((SECONDS - START_SECONDS))
    fi
    sleep 5
  done

  if (( READY == 0 )); then
    echo "FAILED: vLLM not healthy after ${STARTUP_TIMEOUT}s." >&2
    tail -n 80 "$OUT/vllm_smoke.log" >&2 || true
    exit 1
  fi

  # Send one chat request with thinking disabled and verify that Qwen returns nonempty text.
  echo 'vLLM ready. Testing Qwen chat completion (thinking disabled for smoke test)...'
  if ! curl -fsS --connect-timeout 5 --max-time 90 \
      "http://127.0.0.1:$PORT/v1/chat/completions" \
      -H 'Content-Type: application/json' \
      -d '{
        "model": "qwen-smoke",
        "messages": [{"role": "user", "content": "Reply with exactly the word hello."}],
        "temperature": 0,
        "max_tokens": 64,
        "chat_template_kwargs": {"enable_thinking": false}
      }' | "$VENV/bin/python" -c '
import json, sys
result = json.load(sys.stdin)
assert result.get("choices"), "Missing model choices"
content = result["choices"][0]["message"].get("content")
assert isinstance(content, str) and content.strip(), "Model response is empty"
print("SMOKE TEST PASSED:", repr(content), flush=True)
'; then
    echo 'FAILED: Qwen chat completion unsuccessful.' >&2
    tail -n 80 "$OUT/vllm_smoke.log" >&2 || true
    exit 1
  fi

  # Stop the test server after successful inference so it releases its GPU resources.
  cleanup
  echo 'Smoke-test server stopped.'
else
  echo 'RUN_SMOKE_TEST=0; inference verification skipped.'
fi

# Save the installed package versions and print the paths needed by later inference jobs.
"$UV" pip freeze --python "$VENV/bin/python" > "$OUT/packages.txt"
echo 'SETUP COMPLETE'
echo "Reuse venv: $VENV"
echo "Model: $MODEL_DIR"
echo "Setup log: $OUT/setup.log"
echo "Server log: $OUT/vllm_smoke.log (if smoke test ran)"