"""A reply while it is being written: the provider's stream -> the chat's items -> every open page.

Live        one model call. Its text and its thinking go into items of the chat as they arrive, with every saved key masked
            even when it comes in two pieces. A call that was stopped can never write again (each has its own flag).
anthropic_call / openai_call    make the call as a stream and return what the call without a stream returns, so the turns in
            chat.py read one shape. A client, a server or a model that cannot stream is asked the plain way.
serve       GET /api/chat/stream: the changes as Server-Sent Events. What is sent is what GET /api/chat/state?since&rev
            answers (whole items, by id), so a page whose connection broke asks once and has lost and doubled nothing.
"""
from __future__ import annotations

import json
import re
import select
import socket
import time
from types import SimpleNamespace as NS

FRAME = 0.045                       # seconds between two pushes of a growing answer: about 20 a second
KEEPALIVE = 10.0
SECRET_TAIL = 4                     # a held-back start of a key this long or longer is not shown when the reply is stopped


def _chat():
    from hypnomix.app import chat
    return chat


# ---------------------------------------------------------------- text that arrives in pieces
def held(text, words):
    """How many characters at the end of text could be the beginning of one of words."""
    best = 0
    for w in words:
        for n in range(min(len(w) - 1, len(text)), best, -1):
            if text.endswith(w[:n]):
                best = n
                break
    return best


class Scrubber:
    """scrub() over text in pieces: what could still turn out to be the start of a saved key waits for the next piece."""

    def __init__(self, keys):
        self.keys, self.wait = list(keys), ""

    def feed(self, piece):
        text = _chat().scrub(self.wait + piece, self.keys)
        n = held(text, self.keys)
        self.wait = text[len(text) - n:] if n else ""
        return text[:len(text) - n] if n else text

    def end(self, cut=False):
        """The rest. cut: the reply was broken off here, so a long enough start of a key is left out."""
        rest, self.wait = self.wait, ""
        return "" if cut and len(rest) >= SECRET_TAIL else rest


class Fences:
    """A CLI writes its tool calls as fenced blocks inside its text: they are run, not shown."""
    OPEN, CLOSE = "```hypnomix_tool", "\n```"

    def __init__(self):
        self.raw, self.inside = "", False

    def feed(self, piece):
        self.raw += piece
        out = ""
        while True:
            i = self.raw.find(self.CLOSE if self.inside else self.OPEN)
            if i < 0:
                n = held(self.raw, [self.CLOSE if self.inside else self.OPEN])
                if not self.inside:
                    out += self.raw[:len(self.raw) - n]
                self.raw = self.raw[len(self.raw) - n:] if n else ""
                return out
            if not self.inside:
                out += self.raw[:i]
            self.raw = self.raw[i + len(self.CLOSE if self.inside else self.OPEN):]
            self.inside = not self.inside

    def end(self):
        rest, self.raw = ("" if self.inside else self.raw), ""
        return rest


class ThinkTags:
    """Some local models write their thinking into the answer between <think> tags: it is split off, only at the start."""

    def __init__(self):
        self.buf, self.state = "", "start"

    def feed(self, piece):
        """-> [(kind, text), ...]"""
        if self.state == "text":
            return [("text", piece)]
        self.buf += piece
        out = []
        if self.state == "start":
            s = self.buf.lstrip()
            if "<think>".startswith(s) and s != "<think>":        # not enough to tell yet (or nothing but blanks)
                return []
            if not s.startswith("<think>"):
                self.state, buf, self.buf = "text", self.buf, ""
                return [("text", buf)]
            self.state, self.buf = "think", s[len("<think>"):]
        i = self.buf.find("</think>")
        if i < 0:
            n = held(self.buf, ["</think>"])
            out.append(("thinking", self.buf[:len(self.buf) - n]))
            self.buf = self.buf[len(self.buf) - n:] if n else ""
            return out
        out.append(("thinking", self.buf[:i]))
        rest, self.buf, self.state = self.buf[i + len("</think>"):].lstrip(), "", "text"
        return out + ([("text", rest)] if rest else [])

    def end(self):
        rest, self.buf = self.buf, ""
        return [("thinking" if self.state == "think" else "text", rest)] if rest else []


# ---------------------------------------------------------------- one model call, on screen while it arrives
class Live:
    def __init__(self):
        CH = _chat()
        self.CH, self.keys = CH, CH.saved_keys()
        self.off = False                            # stopped or over: whatever still arrives is dropped
        self.kind = self.item = self.scr = None
        self.t0 = 0.0
        self.texts, self.usage = [], None           # this call's text items, in order; the tokens known so far

    # every change happens under the chat's lock, so a Stop falls between two pieces, never inside one
    def feed(self, kind, piece):
        """A piece of "text" or "thinking"."""
        with self.CH.LOCK:
            if self.off:
                return
            if kind != self.kind:
                self._close()
                self._open(kind)
            self._show(self.scr.feed(piece or ""))

    def next_block(self, kind=""):
        """The provider begins another block ("thinking": shown at once, before it has any words)."""
        with self.CH.LOCK:
            if not self.off:
                self._close()
                if kind:
                    self._open(kind)

    def _open(self, kind):
        self.kind, self.scr, self.item, self.t0 = kind, Scrubber(self.keys), None, time.time()
        if kind == "thinking":
            self.item = self.CH.add_item(dict(kind="thinking", text="", done=False, ms=0, t=self.t0))

    def _show(self, text):
        if not text:
            return
        if self.item is None:                       # an answer gets its place in the chat with its first word
            if not text.strip():
                return
            text = text.lstrip()
            self.item = self.CH.add_item(dict(kind="assistant", text=text, live=True, t=time.time()))
            self.texts.append(self.item)
        else:
            self.item["text"] += text
            self.CH.touch(self.item)

    def _close(self, cut=False):
        if self.kind is None:
            return
        self._show(self.scr.end(cut))
        if self.item is not None:
            if self.kind == "thinking":
                self.item.update(done=True, ms=int((time.time() - self.t0) * 1000))
            else:
                self.item.pop("live", None)
                if cut:
                    self.item["stopped"] = True
            self.CH.touch(self.item)
        self.kind = self.item = self.scr = None

    def finish(self, texts):
        """The call is over; texts: the answer's text blocks as the provider's last word has them."""
        with self.CH.LOCK:
            if self.off:
                return
            self._close()
            self.off = True
            texts = [self.CH.scrub(t) for t in texts if (t or "").strip()]
            if not self.texts:
                for t in texts:
                    self.CH.say("assistant", t)
                return
            if len(self.texts) != len(texts):       # one answer that was shown in parts (it thought in between), or cut otherwise
                if re.sub(r"\s+", "", "".join(it["text"] for it in self.texts)) == re.sub(r"\s+", "", "".join(texts)):
                    return
                texts = ["\n\n".join(texts)] + [""] * (len(self.texts) - 1)
            for it, t in zip(self.texts, texts):
                if it["text"].strip() != t.strip():
                    it["text"] = t
                    if not t:
                        it["gone"] = True
                    self.CH.touch(it)

    def cut(self):
        """The reply ends here (Stop, or the connection broke) -> what it had said, for the conversation."""
        with self.CH.LOCK:
            if self.off:
                return ""
            self._close(cut=True)
            self.off = True
            return "\n\n".join(it["text"] for it in self.texts if it["text"].strip())

    def again(self):
        """The same call is made once more (a busy provider): what came of the first try is taken off the screen."""
        with self.CH.LOCK:
            self._close(cut=True)
            for it in self.texts:
                it.update(text="", gone=True)
                self.CH.touch(it)
            self.texts = []


# ---------------------------------------------------------------- Claude
# Models that think without being asked send only empty thinking unless a summary is asked for. Asking for it costs nothing
# extra (the thinking is paid either way). The older ones think only when told to, so for them nothing is added.
THINKS = re.compile(r"^claude-(fable-5|mythos|opus-5|sonnet-5|haiku-5)")
_NO_SUMMARY = set()                 # models that refused the setting in this run: not asked again


def _status(e):
    return getattr(e, "status_code", None) or 0


def anthropic_call(messages, params, live, **beta):
    """messages: client.messages, or client.beta.messages with the beta's own arguments -> the finished message."""
    opener = getattr(messages, "stream", None)
    if opener is None:
        return messages.create(**beta, **params)
    p = dict(params)
    if THINKS.match(p["model"]) and p["model"] not in _NO_SUMMARY:
        p["thinking"] = {"type": "adaptive", "display": "summarized"}
    try:
        return _anthropic_stream(opener, dict(p, **beta), live)
    except Exception as e:
        if "thinking" in p and _status(e) == 400 and re.search(r"thinking|display", str(e), re.I):
            _NO_SUMMARY.add(p["model"])
            return _anthropic_stream(opener, dict(params, **beta), live)
        raise


def _anthropic_stream(opener, p, live):
    with opener(**p) as stream:
        for ev in stream:
            if live.off:
                return None                         # leaving the block closes the connection: the model stops writing
            t = getattr(ev, "type", "")
            if t == "message_start":
                live.usage = getattr(getattr(ev, "message", None), "usage", None)
            elif t == "content_block_start":
                k = getattr(getattr(ev, "content_block", None), "type", "")
                live.next_block("thinking" if k in ("thinking", "redacted_thinking") else "")
            elif t == "content_block_delta":
                d = ev.delta
                if getattr(d, "type", "") == "text_delta":
                    live.feed("text", d.text)
                elif getattr(d, "type", "") == "thinking_delta":
                    live.feed("thinking", d.thinking)
            elif t == "content_block_stop":
                live.next_block()
        return stream.get_final_message()


def after_fallback(content):
    """The blocks of a reply that another model finished: what the first one was thinking or calling when it was declined
    is not part of the answer (its signatures and calls would make the next request fail)."""
    last = max((i for i, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
    return [b for i, b in enumerate(content)
            if i > last or b.get("type") not in ("thinking", "redacted_thinking", "tool_use")]


# ---------------------------------------------------------------- OpenAI's format, which most other services speak
_PLAIN, _NO_USAGE = set(), set()    # addresses that refused to stream, or to count the tokens of a stream, in this run


def openai_call(client, model, tools, messages, live):
    base = str(getattr(client, "base_url", "") or "")
    create = client.chat.completions.create

    def plain():
        return create(model=model, tools=tools, messages=messages)
    if base and base in _PLAIN:
        return plain()
    kw = dict(model=model, tools=tools, messages=messages, stream=True)
    if base not in _NO_USAGE:
        kw["stream_options"] = {"include_usage": True}
    while True:
        try:
            r = create(**kw)
            break
        except TypeError:                           # a client that knows no streams
            return plain()
        except Exception as e:
            said = str(e)
            if _status(e) not in (400, 404, 405, 422, 501) or "stream" not in said.lower():
                raise
            if "stream_options" in kw and "stream_options" in said:
                kw.pop("stream_options")
                _NO_USAGE.add(base)
                continue
            _PLAIN.add(base)
            return plain()
    if hasattr(r, "choices"):                       # it answered in one piece after all
        return r
    return _openai_stream(r, live)


def _more(o):
    m = getattr(o, "model_extra", None)
    return m if isinstance(m, dict) else {}


def _thought_of(delta):
    """The piece of thinking in a streamed delta, under any of the names the services use."""
    x = _more(delta)
    for k in ("reasoning", "reasoning_content"):
        v = x.get(k, getattr(delta, k, None))
        if isinstance(v, str) and v:
            return v
    return "".join(str(d.get("text") or d.get("summary") or "") for d in x.get("reasoning_details") or [] if isinstance(d, dict))


def _parts(content):
    """Text and thinking out of a content that is a string, or (Mistral) a list of typed pieces."""
    if isinstance(content, str):
        yield "text", content
    for c in content if isinstance(content, list) else []:
        if not isinstance(c, dict):
            c = getattr(c, "__dict__", {})
        if c.get("type") == "thinking":
            th = c.get("thinking")
            yield "thinking", th if isinstance(th, str) else "".join(
                str((x if isinstance(x, dict) else getattr(x, "__dict__", {})).get("text") or "") for x in th or [])
        elif c.get("text"):
            yield "text", str(c["text"])


def _join_details(have, new):
    """OpenRouter's reasoning_details arrive in pieces and go back whole: pieces of one entry are joined, in order."""
    for d in new or []:
        if not isinstance(d, dict):
            continue
        last = have[-1] if have else None
        if last and last.get("type") == d.get("type") and last.get("index") == d.get("index") and (d.get("id") in (None, last.get("id"))
                                                                                                  or last.get("id") is None):
            for k, v in d.items():
                if k in ("text", "summary", "data") and isinstance(v, str) and isinstance(last.get(k), str):
                    last[k] += v
                elif v is not None:
                    last[k] = v
        else:
            have.append(dict(d))


def _openai_stream(chunks, live):
    text, calls, slot, details, extra = [], [], {}, [], {}
    finish = usage = None
    tags, got = ThinkTags(), False

    def put(kind, piece):
        if piece:
            live.feed(kind, piece)
            if kind == "text":
                text.append(piece)
    try:
        for ch in chunks:
            if live.off:
                return None
            got = True
            usage = getattr(ch, "usage", None) or usage
            if not getattr(ch, "choices", None):
                continue
            c = ch.choices[0]
            finish = getattr(c, "finish_reason", None) or finish
            d = getattr(c, "delta", None)
            if d is None:
                continue
            put("thinking", _thought_of(d))
            _join_details(details, _more(d).get("reasoning_details"))
            if _more(d).get("extra_content"):
                extra["extra_content"] = _more(d)["extra_content"]
            for kind, piece in _parts(getattr(d, "content", None)):
                for k, p in (tags.feed(piece) if kind == "text" else [(kind, piece)]):
                    put(k, p)
            for tc in getattr(d, "tool_calls", None) or []:
                i, f = getattr(tc, "index", None), getattr(tc, "function", None)
                cur = slot.get(i)
                if cur is None or (tc.id and cur.id and tc.id != cur.id):      # some services give every call the same index
                    cur = slot[i] = NS(id=None, model_extra={}, function=NS(name="", arguments=""))
                    calls.append(cur)
                cur.id = cur.id or tc.id
                if f is not None:
                    cur.function.name = cur.function.name or getattr(f, "name", None) or ""
                    cur.function.arguments += getattr(f, "arguments", None) or ""
                if _more(tc).get("extra_content"):                             # Gemini's thought signature: goes back as it came
                    cur.model_extra["extra_content"] = _more(tc)["extra_content"]
    finally:
        close = getattr(chunks, "close", None)
        if close:
            try:
                close()
            except Exception:
                pass
    for k, p in tags.end():
        put(k, p)
    for n, c in enumerate(calls):
        c.id = c.id or f"call_{n}_{int(time.time() * 1000):x}"
    if details:
        extra["reasoning_details"] = details
    if not got:
        finish = finish or "empty"
    msg = NS(content="".join(text), tool_calls=calls or None, model_extra=extra)
    return NS(choices=[NS(message=msg, finish_reason=finish)], usage=usage)


# ---------------------------------------------------------------- to the page
def _gone(handler):
    """Has the page closed its end?"""
    try:
        conn = handler.connection
        if conn.fileno() < 0:
            return True
        r, _, x = select.select([conn], [], [conn], 0)
        return bool(x) or bool(r) and conn.recv(1, socket.MSG_PEEK) == b""
    except (BlockingIOError, InterruptedError):
        return False
    except (OSError, ValueError):
        return True


def serve(handler, q):
    """GET /api/chat/stream?since=&rev=: a "data:" line per change while something is under way, then one last line with
    "idle": true and the end. A page opens it when it sees the chat busy; everything else comes by its ordinary poll."""
    CH = _chat()

    def whole(name):
        v = q.get(name)
        v = v[0] if isinstance(v, (list, tuple)) and v else v
        try:
            return max(0, int(v or 0))
        except (TypeError, ValueError):
            return 0
    since, rev = whole("since"), whole("rev")
    try:
        handler.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache, no-store")
    handler.send_header("Connection", "close")
    handler.send_header("X-Accel-Buffering", "no")
    handler.end_headers()
    handler.close_connection = True

    def put(line):
        handler.wfile.write(line.encode("utf-8"))
        handler.wfile.flush()
    try:
        put(": connected\n\n")
        seen, last = -1, time.monotonic()
        while not _gone(handler):
            with CH.CHANGED:
                if CH.BEAT[0] == seen:
                    CH.CHANGED.wait(0.5)
                fresh, seen = CH.BEAT[0] != seen, CH.BEAT[0]
                out = CH.live_state(since, rev) if fresh else None
            if out is not None:
                put("data: " + json.dumps(out, default=str, separators=(",", ":")) + "\n\n")
                since, rev, last = out["total"], out["rev"], time.monotonic()
                if out["idle"]:
                    return
                time.sleep(FRAME)
            elif time.monotonic() - last >= KEEPALIVE:
                put(": keepalive\n\n")
                last = time.monotonic()
    except OSError:
        return
