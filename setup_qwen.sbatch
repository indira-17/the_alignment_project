#!/bin/bash
#SBATCH --job-name=arc-qwen-install
#SBATCH --partition=gpu-a100-dev
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --time=02:00:00
#SBATCH --output=arc-install-%j.out

# Optional pinned CUDA 12.6 setup for compatible NVIDIA GPUs.
# Uses its own isolated venv; does not modify the project Python environment.
# For other CUDA/driver setups, install vLLM following official documentation.
set -Eeuo pipefail

PROJECT_ROOT="${PROJECT_ROOT:-${SLURM_SUBMIT_DIR:-$(pwd)}}"
DATA_ROOT="${DATA_ROOT:-${SCRATCH:-$PROJECT_ROOT}/arc-qwen-runtime}"
VENV="${QWEN_VENV:-$DATA_ROOT/venv}"
MODEL_DIR="${QWEN_MODEL_DIR:-$DATA_ROOT/models/Qwen3-1.7B}"
BOOTSTRAP="${UV_BOOTSTRAP:-$DATA_ROOT/uv-bootstrap}"
UV="$BOOTSTRAP/bin/uv"

export XDG_CACHE_HOME="${XDG_CACHE_HOME:-$DATA_ROOT/xdg-cache}"
mkdir -p "$XDG_CACHE_HOME"

export HF_HOME="${HF_HOME:-$DATA_ROOT/hf-cache}"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$DATA_ROOT/uv-cache}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$DATA_ROOT/uv-python}"
export HF_HUB_DOWNLOAD_TIMEOUT=60
export HF_HUB_ETAG_TIMEOUT=15
export UV_HTTP_TIMEOUT=90
export TOKENIZERS_PARALLELISM=false
export PIP_DISABLE_PIP_VERSION_CHECK=1
export VLLM_WORKER_MULTIPROC_METHOD=spawn

OUT="$DATA_ROOT/runs/setup_${SLURM_JOB_ID:-manual}"
mkdir -p "$OUT" "$MODEL_DIR" "$HF_HOME" "$UV_CACHE_DIR" "$UV_PYTHON_INSTALL_DIR"
exec > >(tee -a "$OUT/setup.log") 2>&1
trap 'echo "FAILED at line $LINENO: $BASH_COMMAND" >&2' ERR

echo "Host: $(hostname)"
echo "Environment: $VENV"
echo "Model: $MODEL_DIR"
nvidia-smi

# Driver must support CUDA 12.6 or above. nvidia-smi prints max driver-supported CUDA.
DRIVER_CUDA=$(nvidia-smi | sed -n 's/.*CUDA Version: \([0-9][0-9]*\.[0-9][0-9]*\).*/\1/p' | head -1)
[[ -n "$DRIVER_CUDA" ]] || { echo 'Cannot determine CUDA driver capability.' >&2; exit 2; }
if ! awk -v v="$DRIVER_CUDA" 'BEGIN { exit !(v + 0 >= 12.6) }'; then
  echo "Driver advertises CUDA $DRIVER_CUDA: need >=12.6. No packages installed." >&2
  exit 2
fi

# Bootstrap uv without touching the existing .venv.
if [[ ! -x "$UV" ]]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo 'python3 is not available. Load a Python module before submitting.' >&2
    exit 2
  fi
  if [[ ! -x "$BOOTSTRAP/bin/python" ]]; then python3 -m venv "$BOOTSTRAP"; fi
  "$BOOTSTRAP/bin/python" -m pip install uv
fi
"$UV" python install 3.12
if [[ ! -x "$VENV/bin/python" ]]; then
  "$UV" venv --python 3.12 --managed-python "$VENV"
fi

# Published CUDA 12.6 vLLM release; v0.10.0 is built with torch 2.7.1.
VLLM_WHEEL='https://github.com/vllm-project/vllm/releases/download/v0.10.0/vllm-0.10.0%2Bcu126-cp38-abi3-manylinux1_x86_64.whl'

# Keep matching, pinned versions. Dry-run before installing.
REQ=(
  'torch==2.7.1+cu126'
  'transformers==4.53.2'
  'huggingface-hub==0.34.4'
  "$VLLM_WHEEL"
)
if [[ ! -f "$VENV/.dependencies_verified" ]]; then
  "$UV" pip install --dry-run --python "$VENV/bin/python" --torch-backend=cu126 "${REQ[@]}"
  "$UV" pip install --python "$VENV/bin/python" --torch-backend=cu126 "${REQ[@]}"
else
  echo 'Existing dependency verification marker found; checking it again.'
fi

"$UV" pip check --python "$VENV/bin/python"

# Resolve PyTorch's libraries from the venv, without adding unrelated CUDA 13 paths.
SITE="$VENV/lib/python3.12/site-packages"
export LD_LIBRARY_PATH="$SITE/torch/lib:$SITE/nvidia/cuda_runtime/lib:${LD_LIBRARY_PATH:-}"

"$VENV/bin/python" - <<'PY'
import torch, vllm, transformers, huggingface_hub
assert torch.__version__.startswith('2.7.1+cu126'), torch.__version__
assert torch.version.cuda == '12.6', torch.version.cuda
assert vllm.__version__.startswith('0.10.0'), vllm.__version__
assert transformers.__version__ == '4.53.2', transformers.__version__
assert torch.cuda.is_available(), 'PyTorch cannot access the GPU'
print('Versions:', torch.__version__, vllm.__version__, transformers.__version__, huggingface_hub.__version__)
print('GPU:', torch.cuda.get_device_name(0))
PY

timeout 60s "$VENV/bin/vllm" --version
printf 'Dependencies verified on %s\n' "$(hostname)" > "$VENV/.dependencies_verified"

# Calling snapshot_download on every setup run also resumes partial downloads.
"$VENV/bin/python" - "$MODEL_DIR" <<'PY'
import sys
from huggingface_hub import snapshot_download
snapshot_download(repo_id='Qwen/Qwen3-1.7B', local_dir=sys.argv[1], max_workers=2)
PY
[[ -s "$MODEL_DIR/config.json" && -s "$MODEL_DIR/tokenizer_config.json" ]] || {
  echo 'Missing model config files' >&2; exit 1;
}
compgen -G "$MODEL_DIR/*.safetensors" >/dev/null || {
  echo 'Missing model safetensors' >&2; exit 1;
}

# Tiny inference smoke test. Validates actual runtime, not just imports.
# To omit, submit with: sbatch --export=ALL,RUN_SMOKE_TEST=0 this_script.sbatch
if [[ "${RUN_SMOKE_TEST:-1}" == 1 ]]; then
  export CUDA_VISIBLE_DEVICES="${CUDA_VISIBLE_DEVICES:-0}"
  "$VENV/bin/python" - "$MODEL_DIR" <<'PY'
import sys
from vllm import LLM, SamplingParams
llm = LLM(model=sys.argv[1], tensor_parallel_size=1, dtype='float16',
          max_model_len=2048, gpu_memory_utilization=0.65, enforce_eager=True)
results = llm.generate(['Say hello.'], SamplingParams(temperature=0, max_tokens=8))
assert results and results[0].outputs, 'No response from vLLM'
print('SMOKE TEST PASSED:', repr(results[0].outputs[0].text))
PY
fi

"$UV" pip freeze --python "$VENV/bin/python" > "$OUT/packages.txt"
echo 'SETUP COMPLETE'
echo "Reuse this exact venv in inference jobs: $VENV"
echo "Model directory: $MODEL_DIR"
echo "Log: $OUT/setup.log"