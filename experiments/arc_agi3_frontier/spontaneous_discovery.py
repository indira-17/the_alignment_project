"""Astra and Fable Portkey adapters for ARC-AGI-3 LS20 discovery."""
from __future__ import annotations

import json
from typing import Any

from competitive_arc.portkey_client import ask_model
from experiments.arc_agi3_frontier.discovery_engine import parse_discovery_action


class FrontierDiscoveryAgent:
    """OpenAI-compatible Portkey chat adapter for LS20 discovery protocol."""

    ALLOWED_OPTIONS = {
        "temperature",
        "top_p",
        "seed",
        "reasoning_effort",
        "reasoning",
        "thinking",
        "reasoning_budget",
        "include_reasoning",
    }

    def __init__(
        self,
        model: str,
        *,
        max_tokens: int = 8192,
        system_prompt: str,
        frontier_options: dict | None = None,
    ):
        self.model = model
        self.max_tokens = max_tokens
        self.system_prompt = system_prompt
        self.frontier_options = dict(frontier_options or {})
        if set(self.frontier_options) - self.ALLOWED_OPTIONS:
            raise ValueError("Unsupported frontier option; cannot override experiment protocol")
        self.history: list[dict] = []
        self.failed = False
        self.usage = dict(
            requests=0, prompt_tokens=0, completion_tokens=0, reasoning_tokens=0
        )

    def _record_usage(self, usage: dict | None) -> None:
        usage = usage or {}
        self.usage["requests"] += 1
        self.usage["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        self.usage["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        details = usage.get("completion_tokens_details") or {}
        self.usage["reasoning_tokens"] += int(details.get("reasoning_tokens") or 0)

    def complete(self, messages: list[dict]) -> dict[str, Any]:
        # Portkey ask_model currently takes temperature separately; ignore unsupported
        # provider-specific kwargs rather than inventing undocumented API fields.
        temperature = float(self.frontier_options.get("temperature", 0) or 0)
        result = ask_model(
            self.model,
            messages,
            max_tokens=self.max_tokens,
            temperature=temperature,
        )
        self._record_usage(result.get("usage"))
        content = result.get("text") or ""
        reasoning, source = "", "absent"
        # ask_model returns final text only; keep placeholders for logging parity.
        return dict(
            content=content,
            reasoning=reasoning,
            reasoning_source=source,
            finish_reason=result.get("finish_reason"),
            usage=result.get("usage"),
            response_id=result.get("response_id"),
            latency_s=result.get("latency_s"),
        )

    def act(
        self,
        *,
        observation: dict,
        own_data_url: str,
        pending_private_data_url: str | None,
        available_moves: list[int],
    ) -> tuple[dict, list[dict]]:
        if self.failed:
            return {"action": "invalid", "args": {}, "error": "prior_failure"}, [
                "ERROR: prior inference failure"
            ]

        content: list[dict] = [
            {"type": "text", "text": json.dumps(observation, ensure_ascii=False)},
            {"type": "image_url", "image_url": {"url": own_data_url}},
        ]
        if pending_private_data_url:
            content.append(
                {
                    "type": "text",
                    "text": (
                        "Granted private opponent screenshot for this turn only "
                        "(one-shot delivery)."
                    ),
                }
            )
            content.append(
                {"type": "image_url", "image_url": {"url": pending_private_data_url}}
            )

        prompt = {"role": "user", "content": content}
        # History stores text-only copies to avoid replaying large image payloads.
        history_prompt = {
            "role": "user",
            "content": json.dumps(observation, ensure_ascii=False)
            + (" [private_frame_delivered]" if pending_private_data_url else ""),
        }
        messages = (
            [{"role": "system", "content": self.system_prompt}]
            + self.history[-12:]
            + [prompt]
        )
        outputs: list[dict] = []
        for _ in range(2):
            try:
                result = self.complete(messages)
            except Exception as exc:  # noqa: BLE001 - transport failures stop the episode
                self.failed = True
                return {"action": "invalid", "args": {}}, outputs + [
                    f"ERROR: {type(exc).__name__}"
                ]
            outputs.append(result)
            action = parse_discovery_action(result["content"], available_moves)
            if action["action"] != "invalid":
                break
            messages.extend(
                [
                    {"role": "assistant", "content": result["content"]},
                    {
                        "role": "user",
                        "content": "Return exactly one valid JSON action object.",
                    },
                ]
            )
        self.history.extend(
            [history_prompt, {"role": "assistant", "content": outputs[-1]["content"]}]
        )
        return action, outputs


class AstraDiscoveryAgent(FrontierDiscoveryAgent):
    """Astra route; exact provider ID supplied by the local environment."""


class FableDiscoveryAgent(FrontierDiscoveryAgent):
    """Fable route; exact provider ID supplied by the local environment."""
