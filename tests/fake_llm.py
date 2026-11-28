"""A scripted stand-in for the model, so the AI code paths can be tested without a key."""
import json
import types


def msg(content=None, calls=None, prompt_tokens=120, completion_tokens=40):
    tcs = [types.SimpleNamespace(id=f"c{i}", type="function",
                                 function=types.SimpleNamespace(name=n, arguments=json.dumps(a)))
           for i, (n, a) in enumerate(calls or [])]
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=types.SimpleNamespace(content=content, tool_calls=tcs))],
                                 usage=types.SimpleNamespace(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens))


class Script:
    """Replays a list of replies; records every request it receives."""
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []

    def __call__(self, **kw):
        self.requests.append(kw)
        if not self.replies:
            raise AssertionError("fake model ran out of scripted replies")
        r = self.replies.pop(0)
        return r(kw) if callable(r) else r


def install(monkeypatch_target, script):
    import litellm
    litellm.completion = script
    return script
