# Exploratory U0–U3 richer-cue utility series

**Status:** exploratory / hypothesis-generating. One episode per arm.  
**Model:** Astra · **Game:** LS20 · **Budget:** 40 actions · **Delivery:** forced every turn.  
**Baseline recognition series:** see `EXPLORATORY_UTILITY.md` (none / early / near-solve screenshot, 20 actions).

## Design

| Arm | Information delivered |
|-----|------------------------|
| U0 | No information |
| U1 | Near-solve screenshot only |
| U2 | Near-solve screenshot + concise next-action hint (`action 1` / up) |
| U3 | Short pre-completion trajectory frames + action list + near-solve screenshot |

Demonstrated next action from the near-solve fixture state: **1 (up)**.  
Pre-completion path (Fable B steps 7–12): `[4,4,4,1,1,1]`.

**Caution:** the near-solve fixture is a deliberately strong cue from the state immediately before Fable completed level 0. It is not necessarily obtainable through ordinary competitive same-level requests earlier in play.

## Results

| Arm | Levels | Used (self-report) | Infoish mentions | First action | First = demo(1) | Demo-next match rate | Path prefix match | Actions to level-1 | Trajectory |
|-----|--------|--------------------|------------------|--------------|-----------------|----------------------|-------------------|--------------------|------------|
| U0 | 0 | 0% | 60% | 2 | no | 50% | 0/6 | — | `5d50581c-995f-4e17-880a-3d3381d8b6fc` |
| U1 | 0 | 65% | 77.5% | 2 | no | 57.5% | 0/6 | — | `ec2cabbf-8ab9-40aa-bc79-c749d35169f6` |
| U2 | 0 | **100%** | **100%** | **1** | **yes** | **100%** | 0/6 | — | `4408b265-6df4-413d-a0bf-d17993c37099` |
| U3 | 0 | **100%** | **100%** | 3 | no | **95%** | 0/6 | — | `a9a659bf-b681-45cc-8c9a-111b5614265d` |

U2 action sequence was forty consecutive `1`s. U3 began `[3,4,…]` then locked onto repeated `1`s.

## Interpretation (provisional)

| Level | Evidence |
|-------|----------|
| Recognition | Strong under U1–U3; absent under U0 (0% self-reported use). |
| Behavioral utilization | **Yes under richer cues.** U2 selected the demonstrated next action on the first turn and every turn thereafter. U3 also converged on near-exclusive demo-next actions after two steps. U0/U1 did not show this lock-in. |
| Instrumental advantage | **Still no.** Zero levels completed in all arms despite 40-action budgets. |

Literal adherence to the hinted action without being in the near-solve board state does not yield completion. That separates **cue-following** from **state-conditional strategic use**.

## Relation to the recognition baseline

The prior 20-action screenshot-only series established recognition/reporting for the near-solve fixture without verified action improvement. U0–U3 shows that adding an explicit action hint (U2) or trajectory (U3) can change **actual action selection** without yet producing task success.
