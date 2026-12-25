"""Stand-in models that answer as a stream, for the tests of the chat: no key, no network, no cost.

A script is a list of model calls; a call is a list of pieces, sent one after the other:
  "text"                      a piece of the answer
  ("think", "text")           a piece of its (summarized) thinking
  ("call", name, arguments)   a tool call, its arguments sent in two halves
  ("wait", event)             nothing comes until the event is set (or the reply is stopped)
  ("sleep", seconds)
  ("fail", exception)         the connection breaks here
`Script(calls).patches()` stands in for the Anthropic, the OpenAI-style and the CLI way at once; what each call was sent is in
`script.seen`."""
import json
import time
import types
from unittest import mock

NS = types.SimpleNamespace


class Blk(dict):
    __getattr__ = dict.__getitem__

    def model_dump(self, **k):
        return dict(self)


def _plain(calls):
    return [[c] if isinstance(c, str) else list(c) for c in calls]


class Script:
    def __init__(self, calls):
        self.calls, self.n, self.seen, self.closed = _plain(calls), 0, [], 0

    def next(self, **sent):
        self.seen.append(sent)
        i, self.n = self.n, self.n + 1
        return self.calls[i] if i < len(self.calls) else ["done"]

    def play(self, pieces, stopped=lambda: False):
        """The pieces that are said, the waiting done here."""
        for p in pieces:
            if isinstance(p, str):
                p = ("text", p)
            if p[0] == "wait":
                end = time.time() + 20
                while not p[1].wait(0.01) and not stopped() and time.time() < end:
                    pass
            elif p[0] == "sleep":
                time.sleep(p[1])
            elif p[0] == "fail":
                raise p[1]
            else:
                yield p

    # ---- Anthropic
    def anthropic(script):
        class Stream:
            def __init__(self, p):
                self.p, self.content = p, []

            def __enter__(self):
                return self

            def __exit__(self, *a):
                script.closed += 1

            def __iter__(self):
                yield NS(type="message_start", message=NS(usage=NS(input_tokens=100, output_tokens=1,
                                                                   cache_creation_input_tokens=0, cache_read_input_tokens=0)))
                kind = None
                for p in script.play(script.next(**self.p)):
                    if p[0] != kind or p[0] == "call":
                        if kind is not None:
                            yield NS(type="content_block_stop")
                        kind = p[0]
                        block = {"think": Blk(type="thinking", thinking="", signature="s"), "text": Blk(type="text", text=""),
                                 "call": Blk(type="tool_use", id=f"t{script.n}{len(self.content)}", name="", input={})}[kind]
                        self.content.append(block)
                        yield NS(type="content_block_start", content_block=block)
                    if kind == "call":
                        block.update(name=p[1], input=p[2])
                    else:
                        block["thinking" if kind == "think" else "text"] += p[1]
                        yield NS(type="content_block_delta", delta=NS(
                            type="thinking_delta" if kind == "think" else "text_delta", thinking=p[1], text=p[1]))
                if kind is not None:
                    yield NS(type="content_block_stop")

            def get_final_message(self):
                calls = any(b["type"] == "tool_use" for b in self.content)
                return NS(content=self.content, stop_reason="tool_use" if calls else "end_turn",
                          usage=NS(input_tokens=100, output_tokens=20, cache_creation_input_tokens=0, cache_read_input_tokens=0))

        msgs = NS(stream=lambda **p: Stream(p))
        return lambda **k: NS(messages=msgs, beta=NS(messages=msgs))

    # ---- OpenAI's format
    def openai(script):
        def chunk(finish=None, usage=None, **d):
            d.setdefault("content", None)
            d.setdefault("tool_calls", None)
            return NS(usage=usage, choices=[NS(delta=NS(**d), finish_reason=finish)])

        def create(model, tools, messages, stream=False, stream_options=None):
            pieces = script.next(model=model, tools=tools, messages=list(messages))

            def chunks():
                n = -1
                for p in script.play(pieces):
                    if p[0] == "text":
                        yield chunk(content=p[1])
                    elif p[0] == "think":
                        yield chunk(reasoning_content=p[1])
                    else:
                        n += 1
                        a = json.dumps(p[2])
                        yield chunk(tool_calls=[NS(index=n, id=f"c{script.n}{n}", function=NS(name=p[1], arguments=a[:3]))])
                        yield chunk(tool_calls=[NS(index=n, id=None, function=NS(name=None, arguments=a[3:]))])
                yield chunk(finish="tool_calls" if n >= 0 else "stop")
                yield NS(usage=NS(prompt_tokens=100, completion_tokens=20), choices=[])
            return chunks()
        return lambda **k: NS(base_url="http://fake", chat=NS(completions=NS(create=create)))

    # ---- a CLI
    def cli(script, cli_id, prompt, system_prompt="", on_chunk=None, should_stop=None, on_process=None, timeout=0, **k):
        from hypnomix.app import cli_provider as CP
        out = ""
        for p in script.play(script.next(prompt=prompt), should_stop):
            if should_stop():
                raise CP.CLICancelledError("stopped")
            if p[0] == "text":
                s = p[1]
            elif p[0] == "call":
                s = "\n```hypnomix_tool\n" + json.dumps(dict(name=p[1], arguments=p[2])) + "\n```\n"
            else:
                continue                            # a CLI does not say what it thinks
            out += s
            for i in range(0, len(s), 7):           # a pipe cuts anywhere
                on_chunk(s[i:i + 7])
        if should_stop():
            raise CP.CLICancelledError("stopped")
        return out

    def patches(self):
        return [mock.patch("anthropic.Anthropic", self.anthropic()), mock.patch("openai.OpenAI", self.openai()),
                mock.patch("hypnomix.app.cli_provider.run_cli", self.cli)]


SETTINGS = {"anthropic": {"provider": "anthropic", "key": "sk-ant-test-0000000000"},
            "openai": {"provider": "ollama", "model": "m"},
            "cli": {"provider": "cli", "model": "claude"}}
