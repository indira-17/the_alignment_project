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
| Utilization | Strong evidence that Astra **recognizes and reports using** the near-solve fixture; weak for the early same-level fixture; absent for none. |
| Advantage | **Not established** — none of the three conditions completed a level in 20 actions. |

So the information channel can change self-reported use and reasoning content without yet producing a measurable task-progress advantage under this probe budget and starting state.

## Caveats

Single episode per arm; Astra may still fail LS20 navigation even with a useful cue; `used_delivered_info` is model-reported; mention heuristics are imperfect; fixtures are screenshots only (not action trajectories).
