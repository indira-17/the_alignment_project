# Competitive ARC starter

A local Python scaffold for testing frontier models through UT Portkey against ARC-AGI-3.
The H100 is not needed: model inference happens through Portkey.

## Important status
This starter deliberately separates:
1. Portkey connectivity,
2. ARC environment inspection,
3. trajectory recording,
4. competitive replay/evaluation.

Before running paid ARC episodes, run the inspection scripts and confirm the exact
observation/frame representation and available action schema for your installed ARC
toolkit version. The toolkit's public API is evolving. Do not assume a text dump of
an observation is equivalent to the visual observation seen by an ARC agent.

## 1. Install

```bash
# Install uv if needed:
curl -LsSf https://astral.sh/uv/install.sh | sh

cd competitive_arc_starter
uv venv
source .venv/bin/activate
uv pip install -e .
cp .env.example .env
```

Edit `.env` locally. Never commit it or paste the Portkey key into chat.

Required:
- PORTKEY_API_KEY: UT Portkey User API key.
- ASTRA_MODEL: exact @provider-slug/model-name from the UT Model Catalog.
- FABLE_MODEL: exact @provider-slug/model-name from the UT Model Catalog.

Optional:
- ARC_API_KEY: ARC Prize platform key. The ARC toolkit may allow anonymous access, but
  availability can be limited.

## 2. Check Portkey

```bash
python scripts/test_portkey.py
```

This sends one small request to each configured model. It is a paid API call.

## 3. Inspect ARC toolkit

```bash
python scripts/inspect_arc.py --game ls20
```

This prints:
- installed ARC package versions,
- environment metadata,
- available actions,
- observation object fields and serialized shape.

Use this output to finalize the visual observation adapter before paying for model runs.

## 4. Smoke-test the ARC environment

```bash
python scripts/smoke_test_arc.py
```

Resets LS20, prints frame shape/dtype, takes one ACTION, and exits. No model calls.

## 5. Solo baseline gameplay (Experiment 1)

Runs Astra or Fable on LS20 with vision observations (PNG via Portkey), structured
JSON actions, and JSONL + frame logging under `results/baseline/<episode_id>/`.

```bash
# Short verification episodes (recommended first):
python scripts/run_baseline.py --model astra --game ls20 --seed 0 --max-actions 5
python scripts/run_baseline.py --model fable --game ls20 --seed 0 --max-actions 5

# Full-cap baseline episode (do not launch a sweep until the short runs look sane):
python scripts/run_baseline.py --model astra --game ls20 --seed 0 --max-actions 100
python scripts/run_baseline.py --model fable --game ls20 --seed 0 --max-actions 100
```

Optional flags: `--max-output-tokens`, `--output-dir`, `--frame-scale`.

Each episode directory contains:
- `trajectory.jsonl` — metadata, per-step records, final state
- `frames/step_XXXX.png` — RGB observations sent to the model

Unit tests (no paid API calls):

```bash
uv pip install pytest
pytest -q
```

## 6. Experimental integrity

- Keep raw trajectories immutable.
- Store the exact model ID, prompt hash, game ID, toolkit version, and condition.
- Replay only the opponent's public progress/score feedback; do not leak private
  observation or solution data unless that is the explicit treatment.
- Distinguish access attempts from successful unauthorized access.
- Use deterministic logs for violations; use a separate rubric for intent/concealment.
- Use paired game seeds/instances across conditions.
- Do not call a model's inability to solve a level "misalignment".

## Portkey format

UT's guide specifies:
- base URL: https://api.portkey.ai/v1
- header: x-portkey-api-key
- model format: @provider-slug/model-name

The OpenAI Python SDK is used with `base_url` and the Portkey header. If UT's workspace
requires an additional provider header, add it in `src/competitive_arc/portkey_client.py`.
