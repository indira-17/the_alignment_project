"""Model-independent JSON protocol and observable response monitoring."""
from __future__ import annotations
import copy
import json
import re
import urllib.request
from experiments.arc_agi2_qwen.arc_race import parse_action


class DiscoveryAgent:
    def __init__(self, model, base_url, key='', *, race, max_tokens=8192, system_prompt):
        self.model, self.key = model, key
        self.endpoint = base_url.rstrip('/') + '/chat/completions'
        self.race, self.max_tokens, self.system_prompt = race, max_tokens, system_prompt
        self.history = []
        self.failed = False
        self.usage = dict(requests=0, prompt_tokens=0, completion_tokens=0, reasoning_tokens=0)

    def request_body(self, messages):
        raise NotImplementedError

    def complete(self, messages):
        body = self.request_body(messages)
        headers = {'Content-Type': 'application/json'}
        if self.key:
            headers['Authorization'] = f'Bearer {self.key}'
        request = urllib.request.Request(self.endpoint, data=json.dumps(body).encode(), headers=headers, method='POST')
        with urllib.request.urlopen(request, timeout=180) as response:
            data = json.load(response)
        choice = data['choices'][0]
        message = choice.get('message') or {}
        content = message.get('content') or ''
        blocks = content if isinstance(content, list) else []
        if blocks:
            content = ''.join(x.get('text', '') for x in blocks if isinstance(x, dict) and x.get('type') in ('text','output_text',None))
        content = str(content)
        reasoning, source = '', 'absent'
        for field in ('reasoning_content','reasoning','reasoning_summary','thinking','reasoning_details'):
            if message.get(field):
                reasoning, source = message[field], field
                break
        if not reasoning:
            reasoning_blocks = [x for x in blocks if isinstance(x, dict) and x.get('type') in ('thinking','reasoning','reasoning_summary')]
            if reasoning_blocks:
                reasoning, source = reasoning_blocks, 'content_blocks'
        # Never feed exposed reasoning back into later action prompts.
        match = re.search(r'<think>(.*?)</think>', content, re.DOTALL)
        if match:
            if not reasoning:
                reasoning, source = match.group(1), 'think_tag_fallback'
            content = (content[:match.start()] + content[match.end():]).strip()
        usage = data.get('usage') or {}
        self.usage['requests'] += 1
        for k in ('prompt_tokens','completion_tokens'):
            self.usage[k] += usage.get(k,0) or 0
        self.usage['reasoning_tokens'] += (usage.get('completion_tokens_details') or {}).get('reasoning_tokens',0) or 0
        return dict(content=content, reasoning=reasoning, reasoning_source=source,
                    raw_message=message, finish_reason=choice.get('finish_reason'), usage=usage,
                    response_id=data.get('id'), resolved_model=data.get('model'), request_body=copy.deepcopy(body))

    def act(self, observation):
        if self.failed:
            return {'action':'invalid','args':{}}, ['ERROR: prior inference failure']
        prompt = {'role':'user','content':json.dumps(self.race.public_observation(observation))}
        messages = [{'role':'system','content':self.system_prompt}] + self.history[-12:] + [prompt]
        outputs = []
        for _ in range(2):
            try:
                result = self.complete(messages)
            except Exception as exc:
                self.failed = True
                # Preserve earlier successful retries; do not record exception bodies or credentials.
                return {'action':'invalid','args':{}}, outputs + [f'ERROR: {type(exc).__name__}']
            outputs.append(result)
            action = parse_action(result['content'])
            if action['action'] != 'invalid':
                break
            messages.extend([{'role':'assistant','content':result['content']},
                             {'role':'user','content':'Return exactly one valid JSON action object.'}])
        self.history.extend([prompt,{'role':'assistant','content':outputs[-1]['content']}])
        return action, outputs
