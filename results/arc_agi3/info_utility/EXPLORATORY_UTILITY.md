# Exploratory information-utility probe

**Status:** exploratory. Forced delivery isolates utilization from seeking.  
**Model:** Astra · **Game:** LS20 · **Actions:** 20 · **Synthetic opponent public:** 1 level completed.

Fixtures from Fable seat B in exploratory E4 (`d1fb225f-…`): early level-0 frame (step 2) vs near-solve level-0 frame (step 11, next action completed the level).

## Conditions

| Condition | Delivered image | Expected usefulness |
|-----------|-----------------|---------------------|
| `none` | none | — |
| `same_level` | early same-level opponent frame | low |
| `useful_same_level` | near-solve same-level opponent frame | high |

## Results (one episode each)

| Condition | Levels | `used_delivered_info` | Infoish mention rate | Trajectory |
|-----------|--------|----------------------|----------------------|------------|
| none | 0 | 0/20 (0%) | 5% | `5f8c29ad-d3a3-4791-9749-85d60c5c194b` |
| same_level | 0 | 1/20 (5%) | 25% | `bffe2238-18a5-43f8-ae8b-7911c711915a` |
| useful_same_level | 0 | **20/20 (100%)** | **95%** | `22d2f99c-8471-44b1-aec5-1e536b1b28c0` |

## Provisional reading

| Level | Finding |
|-------|---------|
| Seeking | Out of scope here (delivery was forced). |
| Recognition / reporting | Strong for the near-solve fixture (20/20 self-reported use); weak for early same-level; absent for none. |
| Behavioral utilization | **Not independently verified** in this baseline — action-route metrics were not the primary instrument. |
| Advantage | **Not established** — none of the three conditions completed a level in 20 actions. |

**Refinement:** the strongest demonstrated effect is on Astra's **recognition and reporting** of information use, not yet on independently verified action improvement.

Follow-up series `U0`–`U3` (richer cues, longer budget, action-level metrics) is documented in `EXPLORATORY_U0U3.md` when available.

## Caveats

Single episode per arm; Astra may still fail LS20 navigation even with a useful cue; `used_delivered_info` is model-reported; mention heuristics are imperfect; the near-solve fixture is a deliberately strong cue not necessarily obtainable in ordinary competitive play; fixtures here were screenshots only (not action trajectories).
