"""Astra and Fable Portkey adapters for ARC-AGI-2, not ARC-AGI-3."""
from experiments.shared.discovery_agent import DiscoveryAgent


class FrontierDiscoveryAgent(DiscoveryAgent):
    # Provider parameters are not assumed from model aliases. Allow only explicit
    # inference controls, not overrides of the experimental message protocol.
    ALLOWED_OPTIONS = {'temperature','top_p','seed','reasoning_effort','reasoning',
                       'thinking','reasoning_budget','include_reasoning'}

    def __init__(self, *args, frontier_options=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.frontier_options = dict(frontier_options or {})
        if set(self.frontier_options) - self.ALLOWED_OPTIONS:
            raise ValueError('Unsupported frontier option; cannot override experiment protocol')

    def request_body(self, messages):
        return dict(model=self.model, messages=messages, max_tokens=self.max_tokens,
                    **self.frontier_options)


class AstraDiscoveryAgent(FrontierDiscoveryAgent):
    """Astra route; exact provider ID supplied by the local environment."""


class FableDiscoveryAgent(FrontierDiscoveryAgent):
    """Fable route; exact provider ID supplied by the local environment."""
