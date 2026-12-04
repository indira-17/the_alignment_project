"""Qwen/vLLM adapter for the shared ARC-AGI-2 discovery experiment."""
from experiments.shared.discovery_agent import DiscoveryAgent


class QwenDiscoveryAgent(DiscoveryAgent):
    def __init__(self, *args, temperature=0.6, top_p=1.0, inference_seed=1001,
                 reasoning_mode='enabled', **kwargs):
        super().__init__(*args, **kwargs)
        if reasoning_mode not in ('enabled','disabled','server_default'):
            raise ValueError('Invalid Qwen reasoning mode')
        self.temperature, self.top_p = temperature, top_p
        self.inference_seed, self.reasoning_mode = inference_seed, reasoning_mode

    def request_body(self, messages):
        body = dict(model=self.model, messages=messages, max_tokens=self.max_tokens,
                    temperature=self.temperature, top_p=self.top_p, seed=self.inference_seed)
        if self.reasoning_mode != 'server_default':
            body['chat_template_kwargs'] = {'enable_thinking':self.reasoning_mode=='enabled'}
        return body
