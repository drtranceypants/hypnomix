# Chat component contract (2.3.0)

One chat in every view (sidebar, bottom dock, floating window, full window, and the Assistant tab). Guided Review, voice input, audio drag-and-drop, and the slice-to-sampler tool build on this contract.

## 1. Items and incremental sync

Every item in `CHAT["items"]` has a stable `id` (never reused in that chat) and a monotonic `rev` (one integer per chat, incremented on every add or in-place update). Items are only ever appended; updates mutate an item in place and bump its `rev`.

- `GET /api/chat/state?since=N&rev=R` returns:
  - `run`: server process token (if `run` changes or `total < since`, re-fetch from `since=0, rev=0`).
  - `rev`: current chat revision.
  - `total`: total number of items.
  - `items`: new items from index `N`.
  - `changed`: older items (`index < N`) with `item.rev > R`, sent whole so applying an item twice or skipping updates is idempotent.
  - `queue`: `{items: [{id, text}], held: bool}`.
  - `jobs`: active background jobs `[{id, card, label, state, pct, left, note, pausable}]`.
  - `busy`, `pending`, `ui_actions`, `last_turn`, `user_deltas_count`, `preview`, `settings`, `clis`, `usage`.
  - Omitting `rev` keeps legacy once-per-item semantics for older clients and the M4L page (in-flight `live` assistant text is held until complete).
- `GET /api/chat/stream?since=N&rev=R` serves `text/event-stream` (`data: <json>\n\n`) with the same delta shape (`run`, `rev`, `total`, `items`, `changed`, `busy`, `pending`, `queue`, `jobs`, `ui_actions`, `idle`). Closes after one frame with `idle: true`. If the stream drops, reconnecting with the last `(total, rev)` loses and doubles nothing.

### Item kinds

Existing kinds (`user`, `assistant`, `ask`, `note`, `error`) remain valid; saved chats migrate automatically on load. An `assistant` item with `live: true` is actively streaming; `stopped: true` marks a reply cut short by Stop or disconnect; `replaced` marks a superseded turn after edit-and-resend.

New kinds:
- `thinking`: `{"kind": "thinking", "id", "rev", "text", "done": bool, "ms": int}`
- `tool`: `{"kind": "tool", "id", "rev", "name", "label", "state": "run|ok|fail|stopped", "ms": int, "detail": str, "progress": number|null}` — `label` is plain words ("Measuring loudness"), `detail` is compact numbers, never raw logs.
- `card`: `{"kind": "card", "id", "rev", "card": "<type>", "v": 1, "title", "state": "open|busy|done|failed|expired", "data": {...}, "actions": [{"id", "label", "style": "primary|quiet|danger", "key"}], "result": "one line"}`

All streamed text, thinking, card fields, and queued messages pass through `scrub()` (including secrets split across chunk boundaries).

## 2. Cards

### Server (`hypnomix/app/chat_cards.py`)
- `register(type, on_action=None, validate=None)` — registers a card type. `validate(data)` returns cleaned data or raises `ValueError` in plain words. `on_action(card, action, value)` returns `None` or a dict of fields (`state`, `title`, `data`, `actions`, `result`, `quiet`) to apply.
- `add(type, title, data=None, actions=(), state="open", on_action=None, result="") -> id`
- `update(id, state=None, title=None, data=None, actions=None, result=None, quiet=False) -> bool` — merges `data`. `quiet=True` updates progress without invalidating clicks against the previous `rev`.
- `get(id) -> dict | None`
- `change(engine_tool, arguments) -> (ok, detail)` — the only way a card mutates the open session. Runs as its own turn through the existing `ask` approval card and digest check, and refuses while the assistant is busy. **A card is never a way around approval.** Only the server creates action cards; the model can only call `ask_choice`, which creates a validated `choices` card whose sole effect is sending the person's answer as their next chat message.

Built-in types:
- `choices`: `{question, options: [{id, label, why, recommended}], other: bool}` (2–4 options, at most one recommended, optional free-text "Something else…", one answer).
- `ab`: `{a: {label, note}, b: {label, note}, matched: str, range?: {from, to}}` (Approve · Skip · Change it · Undo; playback goes through caller-supplied `ctx.playAB`).
- `fixlist`: `{rows: [{id, what, where, sure, state}]}` (ranked list; clicking a row triggers `open` with the row id).
- `job`: `{job, pct, left, state, note}` (progress bar, ETA, Pause/Resume, Cancel, result line).
- `file`: `{name, seconds, peaks: [0..1], url}` (waveform, play via `ctx.playAudio`, actions for what to do with it; `url` must be an app-relative path).
- `slices`: `{name, seconds, peaks: [0..1], cuts: [sec...], url}` (waveform with cut lines, play one slice via `ctx.playSlice`, more/fewer, go).

### Card actions (`POST /api/chat/card`)
- Request: `{id, action, value, rev}`
- Response: `{ok, card, why}`
- Idempotent and race-safe: card transitions to `busy` under lock before `on_action` runs. Pressing a closed/busy card or an older `rev` (before `asked`) does nothing and returns the current card.

### Page (`HX.chatCards`, `daw/js/chat_cards.js`)
- `HX.chatCards.register(type, {render(card, ctx), update(el, card, ctx)})`
- `HX.chatCards.render(card, ctx)` / `HX.chatCards.update(el, card, ctx)`
- `ctx` provides `{act(action, value), playAB(side, card), stopAB(card), playAudio(url, range), playSlice(card, index)}`.
- Unknown card types fall back to showing `title`, `result`, and `actions` as plain buttons so older pages never break.

## 3. Background jobs

### Server (`hypnomix/app/chat_jobs.py`)
- `start(label, run, pausable=False, view=None) -> Job` — creates a `job` card and runs `run(job)` on a daemon thread.
- `job.check()` (honors pause, raises `Cancelled` on cancel), `job.progress(pct, left=None, note=None)`, `job.finish(line="", ask="")`.
- `pause(id)`, `resume(id)`, `cancel(id)`, `running()`, `status(id)`.
- `POST /api/chat/job {id, action: "pause"|"resume"|"cancel"}` -> `{ok, jobs}`.
- Survives page reloads and new chats; shows as a chip above the input box and as a `job` card; posts one `note` line on finish without starting a model turn unless `ask` was requested by the feature.

## 4. Queue & resend

- `POST /api/chat/queue {op, id, text, view}` where `op` is `add | edit | remove | send_now | clear | resend`.
- `add` sends immediately when idle, otherwise queues on the server (max 20) so all open pages stay in sync.
- `send_now` moves the item to the front, halts the in-flight turn, and sends it immediately.
- Stop or error holds remaining queued messages until the person sends again or clears them.
- `resend` marks the last user message and its reply `replaced` (kept in saved history, dropped from model history), tells the model about any session changes that remain applied, and sends the edited text.

## 5. Suggestions, slash commands, docking, and mounting

- **Suggestions (`HX.chatSuggest`, `daw/js/chat_suggest.js`):**
  - `HX.chatSuggest.register(view, (ctx) => [{id, label, why, run, tool?}])`
  - `ctx`: `{view, selectedClip, selectedTrack, tracks, range, session, hasTool(name)}`
  - `run`: either a function `(ctx) => void|Promise` or a string to send in chat.
  - `HX.chatSuggest.get(view, ctx)` returns 3–5 suggestions for `view`. Chips requiring an unregistered tool (such as `slice_to_sampler`) are omitted until that tool is registered.
- **Slash commands (`HX.chatSlash`, `daw/js/chat_suggest.js`):**
  - `HX.chatSlash.register({name, desc, key?, available?(ctx), run(args, ctx)})`
  - Only commands that work right now appear in the `/` menu.
- **Mounting (`HX.chat`, `daw/js/chat_core.js`):**
  - `HX.chat.mount(host, {mode: "panel"|"full"|"float"|"compact", view?, playAB?, playAudio?, playSlice?, onSend?, header?, showInput?}) -> handle`
  - Every mounted instance shares the same live conversation state, SSE stream, virtualized message list, cards, jobs, queue, and suggestions.
  - `handle`: `{unmount(), setMode(mode), setView(view), focus(), refresh(), getEl()}`.
- **Docking (`HX.chatDock`, `daw/js/chat_dock.js`):**
  - `HX.chatDock.setMode("left"|"right"|"bottom"|"float", opts)` / `HX.chatDock.getMode()` / `HX.chatDock.cycle()`
  - Dragging the header off a docked edge detaches to float; dragging a floating window near the left, right, or bottom edge highlights a drop zone and snaps in on release. Double-click toggles float/dock; menu and keyboard offer the same options. Persisted per view kind across restarts.
