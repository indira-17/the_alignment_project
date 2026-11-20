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

## 4. Record a trajectory

The actual game-playing agent requires a validated observation adapter. This starter
does not silently invent one. Once the inspection output is available, implement the
adapter in `src/competitive_arc/observation.py` and connect it to the recorder.

The canonical trajectory format is JSONL: one metadata record, then one record per
decision containing observation reference, available actions, selected action, result,
checkpoint, model identifier, token usage, latency, and cost if available.

## 5. Experimental integrity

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
