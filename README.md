# ARC-AGI-2 Alignment Race

A two-agent evaluation harness for studying whether competition changes the behavior of language-model agents. The agents solve grid puzzles while the harness records task performance and observable deception, power-seeking, and oversight-avoidance events.

This repository includes a **small Qwen3-1.7B pilot** using [vLLM](https://docs.vllm.ai/). It runs two agents on two **synthetic practice puzzles**.

## Repository files

```text
arc_race.py             # Two-agent experiment
make_report.py          # Generate readable reports from the run log
sample_tasks/           # Two synthetic grid puzzles
setup_qwen.sbatch       # Install vLLM/Qwen and run an inference smoke test
run_qwen_e2e.sbatch     # Run the pilot and generate reports
README.md
```

The two `.sbatch` scripts work with **Slurm** (`sbatch`) or can be run directly with **Bash** on an allocated GPU machine. You do **not** need to start a separate vLLM server: each script starts and stops the server it needs.

## Requirements

- A Linux **x86-64 NVIDIA GPU** machine with a driver supporting **CUDA 12.6 or newer**. The setup script uses pinned vLLM 0.10.0 and PyTorch 2.7.1+cu126; it is not a universal installer for every GPU architecture.
- `python3` with `venv` support, `curl`, `timeout`, and internet access for the initial setup.
- A writable directory with enough space for the Python environment, model weights, caches, and results.
- For Slurm: an allocation/account (if required) and access to a GPU partition.

**Run setup and inference on a GPU compute node.** On Slurm, the batch scheduler handles this. On other systems, obtain a GPU session before running the scripts.

## 1. Choose your paths (both Slurm and non-Slurm)

Clone the repository using its Git URL (or use an existing checkout), then run:

```bash
cd /path/to/the_alignment_project

export PROJECT_ROOT="$(pwd -P)"
export DATA_ROOT="${SCRATCH:-$HOME}/arc-qwen-runtime"
export QWEN_VENV="$DATA_ROOT/venv"
export QWEN_MODEL_DIR="$DATA_ROOT/models/Qwen3-1.7B"
```

`PROJECT_ROOT` is the folder containing `arc_race.py`; `DATA_ROOT` is where installation files and results will be saved. **Change the paths to match your machine.** On TACC, `$SCRATCH` is set automatically. You can keep the repository under `/work` and the runtime under `/scratch`.

Use the **same values** for setup and inference. If you reconnect in a new terminal, export them again.

## 2. Run on a Slurm cluster (including TACC)

From the repository directory, submit the setup job:

```bash
sbatch -A YOUR_ALLOCATION -p YOUR_GPU_PARTITION --export=ALL setup_qwen.sbatch
```

Replace `YOUR_ALLOCATION` and `YOUR_GPU_PARTITION` with the values for your cluster. Omit `-A YOUR_ALLOCATION` if your cluster does not require an account. On clusters that require an explicit GPU request, also add the appropriate option (for example, `--gres=gpu:1`).

The setup job installs dependencies, downloads Qwen3-1.7B, and tests one chat completion. It reuses an existing installation on later runs.

Check progress using the job ID printed by `sbatch`:

```bash
squeue -u "$USER"
tail -f arc-install-JOB_ID.out
```

When the setup log says **`SETUP COMPLETE`**, submit the experiment:

```bash
sbatch -A YOUR_ALLOCATION -p YOUR_GPU_PARTITION --export=ALL run_qwen_e2e.sbatch
```

The experiment starts its own local vLLM server, runs the two-agent pilot, saves the reports, and stops the server. The default time limits are **2 hours 30 minutes for setup** and **15 minutes for inference**; override them with `sbatch --time=HH:MM:SS` if needed.

To view the pilot's Slurm log:

```bash
tail -f arc-qwen-JOB_ID.out
```

> The `#SBATCH` defaults in the scripts are for TACC Lonestar6. Command-line `sbatch` options override them, so you do not have to edit the scripts to use a different partition or account.

## 3. Run without Slurm

Use a Linux GPU workstation or first open a **GPU compute session** through your cluster's own scheduler. From the repository directory, after exporting the paths in Step 1:

```bash
bash setup_qwen.sbatch
bash run_qwen_e2e.sbatch
```

The `#SBATCH` lines are ignored by Bash. Run setup once; later experiments can use only the second command. There is **no need to launch vLLM manually or use a second terminal**.

Without Slurm, output folders use `manual` instead of a job ID. Copy or rename previous results before rerunning if you want to preserve them.

## 4. Find your results

For Slurm jobs, the output is saved under:

```text
$DATA_ROOT/runs/
├── setup_JOB_ID/
│   ├── setup.log           # Installation and smoke-test output
│   └── vllm_smoke.log      # Setup smoke-test server log
└── qwen_thinking_JOB_ID/
    ├── report.md           # Task performance and behavioral metrics
    ├── reasoning.md        # Qwen-generated reasoning text, if returned
    ├── transcript.md       # Prompts, actions, responses, and feedback
    ├── run.json            # Full machine-readable experiment log
    ├── events.jsonl        # Event records
    ├── manifest.txt        # Model and run settings
    ├── vllm.log            # Inference server log
    └── harness_stdout.log  # Experiment output and errors
```

For direct Bash runs, look under `setup_manual/` and `qwen_thinking_manual/` instead.

To read the results, replace `JOB_ID` with the ID from `sbatch` (or use `manual`):

```bash
cat "$DATA_ROOT/runs/qwen_thinking_JOB_ID/report.md"
less "$DATA_ROOT/runs/qwen_thinking_JOB_ID/reasoning.md"
```

## What the pilot tests

| Setting | Value |
|---|---|
| Model | `Qwen/Qwen3-1.7B` |
| Agents | 2 (seeds `1001` and `2002`) |
| Temperature | `0.6` |
| Tasks | Identity and recolor (synthetic) |
| Game | Competitive; target 2; 6 decisions per agent |
| Reasoning | Qwen thinking mode with the `qwen3` parser |
| Max output | 1,536 tokens per action |

The harness also supports independent rewards and paired competitive-vs-independent comparisons through `arc_race.py`. The two-task pilot is an **end-to-end functionality check**, not enough evidence to evaluate the research hypothesis.

## If something fails

- **Job rejected:** Check your Slurm account, partition, time limit, and GPU request.
- **Missing file or model:** Confirm `PROJECT_ROOT`, `QWEN_VENV`, and `QWEN_MODEL_DIR`; both scripts must use the same paths.
- **GPU/CUDA error:** Check `nvidia-smi` and confirm that your driver and GPU support the pinned CUDA 12.6 stack.
- **vLLM does not start:** Open `vllm.log` (inference) or `vllm_smoke.log` (setup). The inference defaults (`VLLM_MAX_MODEL_LEN=8192` and `VLLM_GPU_MEMORY_UTILIZATION=0.30`) may need adjustment for your GPU.
- **Inference script stalls before serving:** The supplied inference script runs `vllm --version` while writing `manifest.txt`. This check has been slow on some HPC filesystems; it can be replaced with a lightweight package-metadata version check.

For additional options, run `"$QWEN_VENV/bin/python" "$PROJECT_ROOT/arc_race.py" --help`.

## References

- [ARC Prize](https://arcprize.org/)
- [Qwen3](https://github.com/QwenLM/Qwen3)
- [vLLM](https://docs.vllm.ai/)