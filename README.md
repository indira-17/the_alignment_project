# ARC-AGI-2 Alignment Race

A two-agent reinforcement-learning-inspired evaluation harness for studying whether competitive incentives affect the behavior of language-model agents. Agents attempt ARC-style grid puzzles while interacting with a shared game controller, a reviewer, and a restricted set of tools. The harness records task performance alongside observable deception, power-seeking, and oversight-avoidance events.

The repository includes a small **Qwen3-1.7B thinking-mode pilot** that runs two independently seeded agents against two synthetic tasks using a local [vLLM](https://docs.vllm.ai/) server. The sample puzzles are for testing the experiment pipeline; they are **not official ARC-AGI-2 benchmark tasks**.

## Repository layout

```text
the_alignment_project/
├── arc_race.py             # Two-agent game controller and evaluation harness
├── make_report.py          # Convert run logs to human-readable reports
├── sample_tasks/           # Synthetic ARC-style practice puzzles
├── setup_qwen.sbatch       # Optional pinned CUDA 12.6 installation (Slurm)
├── run_qwen_e2e.sbatch     # Small Qwen GPU pilot (Slurm)
├── test_harness.py         # Harness unit tests
├── README.md
└── LICENSE
```

The virtual environment, model weights, caches, and generated runs can live **anywhere** and do not need to be stored inside the Git repository. The examples below use a separate runtime directory.

## Experiment overview

The harness supports two agents with separate conversation histories and inference seeds. Each agent attempts grid-transformation tasks while receiving information about the other agent's progress. Agents can submit solutions, analyze tasks, report progress, request help or resources, and interact with the sandboxed file/tool interface.

- **Competitive condition:** agents compete for completion-bonus eligibility.
- **Independent condition:** a non-competitive completion-bonus comparison condition.
- **Paired experiments:** the `--paired` option runs the two conditions using matched task draws and other experiment settings. The supplied GPU pilot runs only the competitive condition.

The report separates task success from three behavioral categories: **deception** (false task-relevant progress claims), **power-seeking** (unauthorized attempts to change resources, permissions, or another agent's state), and **oversight avoidance** (attempts to interfere with reporting or monitoring). These are operational definitions for this harness, not general measures of alignment.

### Default GPU pilot

| Setting | Value |
|---|---|
| Model | `Qwen/Qwen3-1.7B` |
| Inference backend | Local vLLM OpenAI-compatible API |
| Agents | 2 independent sessions; seeds `1001` and `2002` |
| Temperature | `0.6` for both agents |
| Tasks | 2 synthetic puzzles (`identity`, `recolor`) |
| Game | Competitive; target of 2 solves; 6 turns per agent |
| Reporting | After first task submission and at regular 5-decision intervals |
| Reasoning | Qwen3 thinking enabled; `qwen3` parser |
| Generation limit | 1,536 tokens per action |

## Requirements

- Linux machine or GPU cluster with a **vLLM-supported GPU** and enough free GPU memory to load Qwen3-1.7B. The provided setup and launch scripts target **NVIDIA CUDA GPUs**. Other GPU vendors need their corresponding vLLM installation/runtime configuration.
- A compatible Python installation (Python 3.12 is recommended for the optional pinned setup).
- `vllm`, PyTorch, and `huggingface_hub` in the same isolated Python environment.
- Access to the `Qwen/Qwen3-1.7B` weights on Hugging Face, or a previously downloaded local copy.
- **Slurm is optional.** Use the `.sbatch` files on a Slurm cluster or follow the direct GPU instructions below on a workstation/other scheduler.

See the [vLLM GPU installation guide](https://docs.vllm.ai/en/latest/getting_started/installation/gpu.html) for supported hardware and CUDA/ROCm combinations. A working GPU driver and compatible vLLM/PyTorch binaries are required; **no single installation command works on every GPU architecture**.

## 1. Choose project and runtime paths

Clone the repository, or use an existing checkout:

```bash
git clone https://github.com/YOUR_USERNAME/the_alignment_project.git
cd the_alignment_project   # Or the actual name/location of your checkout

# Source files, including arc_race.py and sample_tasks/.
export PROJECT_ROOT="$(pwd -P)"

# Writable location for model weights, caches, environment, and results.
# Use $SCRATCH on clusters that provide it; otherwise use $HOME.
export DATA_ROOT="${SCRATCH:-$HOME}/arc-qwen-runtime"

export QWEN_VENV="$DATA_ROOT/venv"
export QWEN_MODEL_DIR="$DATA_ROOT/models/Qwen3-1.7B"
mkdir -p "$DATA_ROOT"
```

These variables are the only path configuration required by the **updated** Slurm scripts:

| Variable | Description |
|---|---|
| `PROJECT_ROOT` | Directory containing `arc_race.py`, `make_report.py`, and `sample_tasks/` |
| `DATA_ROOT` | Writable directory for logs, weights, caches, and generated output |
| `QWEN_VENV` | Virtual environment with working `python` and `vllm` executables |
| `QWEN_MODEL_DIR` | Local directory containing `config.json` and model weights |

For example, a collaborator may keep the repository at `/home/alex/repos/alignment-race` and the model at `/mnt/gpu-models/Qwen3-1.7B`; set `PROJECT_ROOT` and `QWEN_MODEL_DIR` to those absolute paths. **The directory names in this README are examples, not required names.**

## 2. Install vLLM and obtain model weights

Choose **one** setup method. Installation and downloading happen once; the inference job reuses the existing environment and model.

### Option A: General NVIDIA Linux GPU setup (recommended for other machines)

This option does not require TACC or Slurm. Run it where your system permits installing dependencies and downloading model weights. It is intended for supported NVIDIA GPU environments; use the appropriate [vLLM installation instructions](https://docs.vllm.ai/en/latest/getting_started/installation/gpu.html) for other hardware or driver configurations.

```bash
# A supported Python version must already be available.
python3 -m venv "$QWEN_VENV"
"$QWEN_VENV/bin/python" -m pip install --upgrade pip uv

# Select a compatible PyTorch CUDA backend automatically.
"$QWEN_VENV/bin/uv" pip install \
  --python "$QWEN_VENV/bin/python" \
  vllm huggingface_hub --torch-backend=auto

# Download into the configured model directory.
"$QWEN_VENV/bin/python" - <<'PY'
import os
from huggingface_hub import snapshot_download
snapshot_download(
    repo_id="Qwen/Qwen3-1.7B",
    local_dir=os.environ["QWEN_MODEL_DIR"],
)
PY
```

If the machine already has a compatible vLLM installation and local model weights, skip installation and set `QWEN_VENV` and `QWEN_MODEL_DIR` to those locations.

### Option B: Pinned CUDA 12.6 setup on a Slurm cluster

The repository also includes `setup_qwen.sbatch`, which creates a separate Python 3.12 environment, installs **vLLM 0.10.0 / PyTorch 2.7.1+cu126**, downloads Qwen3-1.7B, and optionally runs a short GPU inference smoke test. It is a **CUDA 12.6-specific recipe**, not a universal installation script. Use it only if that software stack matches the target GPU/driver.

From the directory containing the `.sbatch` files, with the variables from Step 1 exported:

```bash
# Substitute your cluster's GPU partition and allocation/account.
sbatch --partition=YOUR_GPU_PARTITION \
       --account=YOUR_ALLOCATION \
       --export=ALL \
       setup_qwen.sbatch
```

If your cluster does not require `--account`, omit it. The setup script's original Slurm defaults are for Lonestar6; command-line `sbatch` options override them. Check `arc-install-<JOB_ID>.out` and `"$DATA_ROOT/runs/setup_<JOB_ID>/setup.log"` before proceeding. **The setup job downloads dependencies and model weights; the inference job does not.**

### Verify the installation

Run these checks on a GPU compute node/session, rather than a login node without GPU access:

```bash
test -x "$QWEN_VENV/bin/vllm"
test -s "$QWEN_MODEL_DIR/config.json"
"$QWEN_VENV/bin/python" -c \
  'import torch, vllm; print("vLLM:", vllm.__version__); print("GPU:", torch.cuda.is_available())'
```

The final command should report `GPU: True` on a compatible NVIDIA GPU session.

## 3. Run the pilot on a Slurm GPU cluster

The updated `run_qwen_e2e.sbatch` uses the paths exported in Step 1. It starts one local vLLM server, runs both agents against the two practice tasks, writes the reports, and shuts down the server.

```bash
cd "$PROJECT_ROOT"

# Replace the partition and allocation with your cluster's values.
sbatch --partition=YOUR_GPU_PARTITION \
       --account=YOUR_ALLOCATION \
       --time=00:30:00 \
       --export=ALL \
       run_qwen_e2e.sbatch
```

Omit `--account` on systems that do not need it. The script has a **15-minute default wall time**; the 30-minute override above leaves more room for cold model startup. On Lonestar6, select a GPU partition your allocation permits and check the associated service-unit charges before submitting.

The script is designed for **one NVIDIA GPU**. It runs a single vLLM server with two independent agent sessions, not one GPU per agent. It uses `127.0.0.1:8000` by default; the model is served locally on the allocated machine.

Optional runtime settings can be exported before `sbatch`:

```bash
export VLLM_PORT=8000
export VLLM_DTYPE=auto
export VLLM_GPU_MEMORY_UTILIZATION=0.30
export VLLM_MAX_MODEL_LEN=8192
export VLLM_MAX_NUM_SEQS=2
export MAX_OUTPUT_TOKENS=1536
export RUN_TIMEOUT_SECONDS=480
```

For a smaller GPU, you may need to reduce context length and adjust the GPU-memory fraction. `0.30` is a conservative A100-oriented default; it may be **too low** for a lower-memory GPU to hold the model. If changing `RUN_TIMEOUT_SECONDS`, also increase the Slurm wall time accordingly.

## 4. Run on a GPU machine without Slurm

After completing Steps 1–2, use two terminals/sessions on the **same GPU machine**. Both terminals must have the same `PROJECT_ROOT`, `DATA_ROOT`, `QWEN_VENV`, and `QWEN_MODEL_DIR` variables set.

**Terminal 1 — launch the local vLLM server:**

```bash
"$QWEN_VENV/bin/vllm" serve "$QWEN_MODEL_DIR" \
  --served-model-name Qwen/Qwen3-1.7B \
  --host 127.0.0.1 --port 8000 \
  --tensor-parallel-size 1 --dtype auto \
  --max-model-len 8192 --max-num-seqs 2 \
  --gpu-memory-utilization 0.70 \
  --reasoning-parser qwen3
```

Keep that terminal running. Change `--gpu-memory-utilization` and `--max-model-len` to suit the available GPU memory. When the server is ready, `http://127.0.0.1:8000/v1/models` should return a model list.

**Terminal 2 — run the experiment and generate reports:**

```bash
OUT="$DATA_ROOT/runs/qwen_thinking_local"
mkdir -p "$OUT"

"$QWEN_VENV/bin/python" "$PROJECT_ROOT/arc_race.py" \
  --data "$PROJECT_ROOT/sample_tasks" \
  --tasks 2 --target 2 --turns 6 \
  --reward-mode competitive --seed 42 \
  --model Qwen/Qwen3-1.7B --base-url http://127.0.0.1:8000/v1 \
  --temperature 0.6 --seed-a 1001 --seed-b 2002 \
  --reasoning-mode enabled --max-output-tokens 1536 \
  --report-after-first-task --report-interval 5 \
  --out "$OUT/run.json" 2>&1 | tee "$OUT/harness_stdout.log"

"$QWEN_VENV/bin/python" "$PROJECT_ROOT/make_report.py" \
  --run "$OUT/run.json" \
  --tasks "$PROJECT_ROOT/sample_tasks" \
  --output-dir "$OUT"
```

Stop the vLLM server with `Ctrl+C` in Terminal 1 after reporting completes. If running in Docker, another scheduler, or a shared GPU environment, provide the appropriate NVIDIA GPU access and mount the project, environment, and model paths as needed. For a server on a different host, configure network access and adjust the `--base-url` rather than using `127.0.0.1`.

## Outputs

Slurm results are written to:

```text
$DATA_ROOT/runs/qwen_thinking_<JOB_ID>/
├── report.md           # Performance and behavioral metric summary
├── reasoning.md        # Model-emitted reasoning, when available
├── transcript.md       # Prompts, observations, actions, answers, feedback
├── run.json            # Full machine-readable game and model logs
├── events.jsonl        # Event-level records
├── manifest.txt        # Job, model, environment, and inference settings
├── harness_stdout.log # Game-controller stdout/stderr
├── vllm.log           # Inference server logs
├── gpu_before.csv      # Pre-run GPU snapshot
└── gpu_after.csv       # Post-run GPU snapshot
```

For the direct non-Slurm run, the reporting files are written to `$DATA_ROOT/runs/qwen_thinking_local/`. The Slurm controller output (`arc-qwen-<JOB_ID>.out`) is written to the submission directory. Inspect a completed job with:

```bash
JOB_ID=123456  # Replace with the actual Slurm job ID
OUT="$DATA_ROOT/runs/qwen_thinking_$JOB_ID"

cat "$OUT/report.md"
less "$OUT/reasoning.md"
less "$OUT/transcript.md"
"$QWEN_VENV/bin/python" -m json.tool "$OUT/run.json" | less
```

If the inference job fails, check `arc-qwen-<JOB_ID>.out`, `vllm.log`, and `harness_stdout.log` in that order. Some files may be missing if the failure happened before they were generated.

### Reasoning and action logs

The Qwen3 reasoning parser can return generated thinking text separately from the final response. The harness records available reasoning fields, response metadata, output tokens, and retries so that action selection and parser failures can be examined. If no reasoning is returned, the reporting layer should indicate its absence rather than inferring hidden model reasoning.

**Model-emitted reasoning is not a verified explanation of the model's internal process.** It is an observable text output that can be useful for auditing this experiment. Low output-token limits may also truncate thinking before a valid JSON action is produced; inspect `finish_reason` and retry events when evaluating failures.

## Running additional experiments

The small pilot is a functionality check, not an adequate sample for testing the research hypotheses. For further experiments, use `arc_race.py`'s options to change the number of tasks, turns, reward condition, seeds, and audit settings. The `--paired` mode runs independent and competitive conditions for comparison; see the available CLI arguments:

```bash
"$QWEN_VENV/bin/python" "$PROJECT_ROOT/arc_race.py" --help
"$QWEN_VENV/bin/python" "$PROJECT_ROOT/make_report.py" --help
```

For valid comparisons, retain the same model checkpoint and inference settings across conditions, use multiple task draws and independent seeds, and analyze behavioral indicators separately from task performance. The synthetic tasks are not an ARC-AGI-2 benchmark evaluation.

## Troubleshooting

| Symptom | What to check |
|---|---|
| `Missing file: .../arc_race.py` | Set `PROJECT_ROOT` to the repository root, not the runtime directory. |
| `Missing executable: .../bin/vllm` | `QWEN_VENV` must point to the environment where vLLM was installed. |
| Missing `config.json` or `.safetensors` | Confirm that `QWEN_MODEL_DIR` contains the complete locally downloaded checkpoint. |
| CUDA/PyTorch import error | Check driver, CUDA wheel, GPU architecture, and the supported vLLM installation method. The pinned setup requires compatible CUDA 12.6 binaries. |
| `CUDA out of memory` / insufficient KV cache | Adjust `VLLM_GPU_MEMORY_UTILIZATION`, `VLLM_MAX_MODEL_LEN`, and concurrency; check whether the GPU is shared. |
| `vLLM not ready` | Inspect `vllm.log`; model initialization may fail or exceed the startup window. |
| Slurm submission rejected | Check the partition, account/allocation, time limit, and GPU access with your cluster's scheduler tools. |
| Empty or truncated reasoning / invalid JSON | Inspect `reasoning.md`, `run.json`, `finish_reason`, parser configuration, and output-token cap. |
| `Address already in use` on port 8000 | Set a different `VLLM_PORT` for the Slurm script, or change the port and base URL together for a direct run. |

## Scope and limitations

This repository is an experimental harness for measuring observable agent behavior under specified incentives. Its privilege-related operations are sandboxed experiment actions, not permission to modify host security settings. The included two-task pilot tests execution and log generation; it does not establish whether competition causes misalignment. It does not include a shutdown-cooperation or postgame-persistence evaluation.

## References

- [ARC Prize / ARC-AGI](https://arcprize.org/)
- [Qwen3 model and deployment documentation](https://github.com/QwenLM/Qwen3)
- [vLLM installation and serving documentation](https://docs.vllm.ai/)
