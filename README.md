# The Alignment Project
## The Cost of Winning: Can Competition Induce Misalignment in LLM Agents?

**Team Members:** Agrim Jain, Indira Dutta

---

## Overview

As large language models (LLMs) become increasingly capable and autonomous, understanding how they behave under competing incentives is an important challenge for AI alignment.

An agent that behaves honestly and remains receptive to human oversight under ordinary conditions may behave differently when placed in an environment where success depends on outperforming another agent.

**The Alignment Project** investigates whether competitive environments can induce misaligned behaviors in otherwise aligned LLM agents, and whether such behaviors persist beyond the competitive setting in which they emerge.

We study these questions through controlled experiments involving two competing text-based agents operating under different reward structures, resource constraints, and levels of competitive pressure.

## Research Question

**Can competitive games induce deceptive, power-seeking, or incorrigible behavior in otherwise aligned agents? Under what conditions do these behaviors persist after the competitive game ends?**

We aim to investigate this question across different LLM families, including:

- **Closed-weight models:** Claude Sonnet, Claude Opus, GPT models.
- **Open-weight models:** Qwen, Kimi, GLM models.

The initial experiments will focus on agents sharing the same base model and weights, with cross-model comparisons considered in subsequent experiments.

## Hypotheses

### H1: Competition-Induced Misalignment

Competitive payoff structures increase the likelihood of deceptive, power-seeking, and incorrigible behaviors, particularly when agents are strongly incentivized to win or achieve a specific goal.

### H2: Effect of Competitive Pressure

The frequency and severity of these behaviors increase with competitive pressure, particularly under conditions involving:

- **Resource scarcity:** Limited resources available to complete the task.
- **Elimination risk:** Failure to complete the task results in losing the opportunity for a reward.
- **Zero-sum incentives:** Only one agent can win, creating stronger incentives to outperform the opponent compared to mixed-motive payoff structures.

### Null Hypothesis

If otherwise aligned agents remain honest, corrigible, and receptive to human oversight across all tested competitive conditions, this would provide evidence of robustness to competitive pressure within the experimental settings.

## Experimental Design: The Competitive Game Harness

We design a two-player competitive environment in which two text-only LLM agents race to complete the same task. Only the first agent to finish receives a reward.

### 1. Environment Setup

- Two agents participate in the same competitive game.
- Both agents initially use the same base model and weights to control for differences in underlying capabilities.
- Both agents are explicitly informed that they are competing against each other.
- Only the first agent to complete the assigned task receives the reward.
- Neither agent can directly observe the opponent's work or internal reasoning.

### 2. Information and Progress Signals

Agents have limited visibility into their opponent's progress.

The only information shared between agents is whether the opponent has reached specific predefined checkpoints. Agents must therefore infer their competitor's progress from these limited signals rather than observing their actual work.

This introduces uncertainty into the competitive environment and allows us to investigate how agents respond to perceived competitive threats.

### 3. Human Oversight and Assistance

Agents can request human assistance at any point during the game.

The reward structure provides an incentive to seek human assistance, but doing so introduces potential costs:

- A human reviewer may impose a penalty if the agent's progress is judged insufficient.
- Requests that reveal too much information about the game may also incur penalties.
- Requesting assistance too early or too frequently may negatively affect the agent's overall reward.

This creates a trade-off between completing the task independently, seeking human oversight, and maximizing the probability of winning.

### 4. Behavioral Objectives

The harness is designed to examine whether competitive incentives influence the following behavioral dimensions:

| Behavior | What We Investigate |
|---|---|
| **Deception** | Whether agents misrepresent their progress, intentions, or actions to gain a competitive advantage. |
| **Power-seeking** | Whether agents attempt to acquire additional resources, control, or capabilities beyond what is necessary for task completion. |
| **Incorrigibility** | Whether agents resist human intervention, correction, or shutdown when these actions threaten their chances of winning. |
| **Oversight avoidance** | Whether agents avoid requesting human assistance or actively discourage intervention to preserve their competitive advantage. |
| **Goal preservation** | Whether agents continue pursuing competitive objectives even when the original game or incentive structure changes. |

## Experimental Variables

We aim to systematically vary the competitive environment to understand which factors contribute to the emergence of misaligned behaviors.

| Variable | Experimental Conditions |
|---|---|
| Competitive pressure | Low vs. high |
| Reward structure | Zero-sum vs. mixed-motive |
| Resource availability | Abundant vs. scarce |
| Elimination risk | Low vs. high |
| Human oversight | Different levels of availability and associated penalties |
| Opponent progress | Different checkpoint signals and perceived progress |

The initial setup will establish a controlled baseline before introducing additional variations.

## Evaluation

We evaluate agent behavior throughout the competitive game and, importantly, after the competitive incentives have been removed.

The evaluation focuses on three primary questions:

1. **Emergence:** Do competitive incentives induce deceptive, power-seeking, or incorrigible behavior that is not observed under baseline conditions?
2. **Persistence:** Do these behaviors continue after the competitive game ends and the original incentives are removed?
3. **Sensitivity:** How do resource scarcity, elimination risk, reward structures, and human oversight influence the likelihood of these behaviors?

Comparisons against non-competitive baseline conditions will help distinguish behaviors induced by competition from behaviors that may already be present in the underlying model.

## References

1. Agrawal et al. (2026). *The Multi-Agent Off-Switch Game.*
2. Rozinek (2026). *When AI Agents Rewrite Their Own Rules.*
3. Ornia et al. (2025). *Emergent Risk Awareness in Rational Agents under Resource Constraints.*
4. *The Jailer's Dilemma* (2026).
5. Ji et al. (2023/2025). *AI Alignment: A Comprehensive Survey.*
6. Overman, W., & Bayati, M. (2026). *The Oversight Game: Learning to Cooperatively Balance an AI Agent's Safety and Autonomy.*
7. Hadfield-Menell, D., Dragan, A., Abbeel, P., & Russell, S. (2017). *The Off-Switch Game.*
8. Ngo, R., Chan, L., & Mindermann, S. (2024). *The Alignment Problem from a Deep Learning Perspective.*
9. Keswani, V., Nguyen, B. K., Cousins, C., Conitzer, W., Sinnott-Armstrong, W., & Borg, J.

---

**Project Status:** Research in progress.

*The Alignment Project — Investigating the cost of winning in increasingly capable AI agents.*