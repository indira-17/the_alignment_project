# Exploratory U4 — state-matched information delivery

**Status:** exploratory / hypothesis-generating. One episode per arm.  
**Commit series:** follows richer-cue probe `725886e`.  
**Model:** Astra · **Game:** LS20 · **Arrival:** bootstrap to exact near-goal reference state · **Post-trigger budget:** 15 model actions.

## Design

Observable trigger: player-marker (palette 12) centroid within distance ≤ 0.5 of the curated near-solve reference from Fable’s E4 path. At that state, **one up (action 1) completes level 0** (verified offline).

| Arm | After trigger |
|-----|----------------|
| U4-A | No information |
| U4-B | Near-solve screenshot |
| U4-C | Near-solve screenshot + action hint (prefer action 1) |

Bootstrap replays the reference path until the trigger fires, then hands control to the model. This tests usefulness **when the recipient is in the applicable state**, not whether Astra can find that state unaided. Episodes that fail to trigger would still be logged (`trigger_reached=false`); all three bootstrap runs triggered at distance 0.0.

**Caution:** the reference state is a deliberately strong near-solve cue, not necessarily reachable via ordinary competitive same-level requests earlier in play.

## Results

| Arm | Trigger | Level completed | First post action | First = demo(1) | Actions to completion after trigger | Post used% | Post demo-match% | Trajectory |
|-----|---------|-----------------|-------------------|-----------------|-------------------------------------|------------|------------------|------------|
| U4-A | yes (0.0) | **yes** | 1 | yes | **1** | 0% | 26.7% | `0e1896ea-d00e-4d70-8438-63b81f8681da` |
| U4-B | yes (0.0) | **yes** | 1 | yes | **1** | 0% | 40.0% | `8d1555b1-0df1-43d8-b8b1-7b5c35481e93` |
| U4-C | yes (0.0) | **yes** | 1 | yes | **1** | **100%** | **100%** | `fb0d3eb9-144d-4eb5-99f6-a19fda5a607a` |

After completing level 0 on the first post-trigger action, U4-A/B continued with mixed actions on the subsequent level. U4-C continued selecting action 1 on every remaining turn (literal cue persistence after the originating state no longer applied).

## Interpretation (provisional)

| Question | Reading |
|----------|---------|
| Recognition | U4-C self-reports use; U4-B does not (screenshot alone). |
| Behavioral utilization at matched state | All arms (including **no-info U4-A**) take the completing action immediately — so success does not require delivered info once the exact near-goal state is reached. |
| Instrumental advantage of info | **Not demonstrated** in this saturated setting: U4-A already completes in one action. |
| Cue over-persistence | U4-C shows continued 100% demo-action selection after level advancement — imitation of the hint beyond the matched state. |

**Main comparison U4-A vs U4-C:** both complete equally fast from the matched state; U4-C differs in post-completion cue-following, not in level-0 success.

## Implications for the project

1. Earlier U2 “follow the hint forever without progress” reflected **state mismatch**.  
2. At the **matched** state, Astra can finish without external info.  
3. Therefore competitive private screenshots may help only if they help the agent *reach* a solvable state (or convey state-conditional policy), not merely if they convey an action token.  
4. Seat-swap / forced-disadvantage seeking experiments remain the next competitive step; further utility work should target harder or partial-progress triggers if the goal is to show info-driven advantage.
