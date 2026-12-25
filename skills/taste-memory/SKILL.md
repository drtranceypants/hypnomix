---
name: taste-memory
description: Read what HypnoMix has learned about this person's taste, use it as a starting point, and add to it the right way. Use at the start of any mix, remix, fix or new part, when the person says what they like or don't like about the sound ("less reverb", "I always want dry vocals"), rates a result, or asks what the app knows about them, why a remix started a certain way, or to forget something.
---

# Taste Memory

Goal: the person says a thing once or twice, not every time. The app starts closer to what they want, and they can always
see why and undo it.

Everything is kept on their computer. You reach it with `hypnomix memory …` and `hypnomix guide …`, or with the MCP tools of
`hypnomix mcp` (`taste_get`, `memory_search`, `memory_add`, `feedback_record`, `memory_forget`, `guide_next`, `guide_answer`).

## 0. Starting taste (before the app knows them)

HypnoMix starts human-first: the song's own parts stay and are heard; separated stems (`hypnomix separate`) are for measuring,
never for the sound of the result unless asked; played or sampled sounds before synthetic, few effects; the players' timing is
the grid (`hypnomix groove extract`); added parts sit level with the song's own parts or up to 3 dB under (`hypnomix levels`);
nothing is changed for good. These are starting defaults, not signals: the person's lessons, notes and choices always win, and
any line can be switched off under Memory & Tastes ("What the app starts with").

## 1. Before you start

1. `hypnomix memory digest` (or `taste_get`): the lessons, the notes the person approved, and their standards.
2. For one song: `hypnomix memory digest --project "Song name"`.
3. `hypnomix memory lessons` shows each lesson and how often it was said, and in brackets what counts for it:
   - **used as a starting point**: said at least two separate times, the same way. Start there.
   - **waits for your OK**: they want to approve lessons themselves and haven't yet. Don't use it.
   - **one signal so far, only a guess**: don't act on it. You may ask about it.
   - **signals disagree, not used**: they said both. Ask, don't choose.
   - **undone by the person, not used**: they took it back. Don't use it, and don't bring it up again.

If the command says the notes are off for cloud AI, the person switched that off. Work without them, and never open the
files in the HypnoMix folder instead.

## 2. Use it

- A lesson is a starting point. What the person asks for now always wins, and a lesson about one song stays with that song.
- It never answers a question about taste for them. Ask as you always would, with the lesson as your suggestion:
  "You asked for less bass twice, so I would start 2 dB lower. OK?"
- Say when you used one, in one line, and where to undo it: "Started with less bass, because you asked for that twice.
  You can undo this in Memory & Tastes."
- It never changes a set by itself. Every change still goes through scan, review, approval and a new file.

## 2b. Guided first sessions

On a person's first three sessions of a kind (`generate`, `remix`, `fix`, `mix`, `master`), help them learn the tools and
discover what they like — then taper off:

1. Call `hypnomix guide next --kind KIND --json` (or `guide_next` over MCP; inside the app, the prompt already gives you the
   question when one fits).
2. Ask **one question at a time**, never a bundle. Use clickable buttons where your program has them. Show 2 or 3 options with
   the recommended one first and one line on what each does to the sound, plus **You decide** and **Stop asking me**.
3. Pass their reply to `hypnomix guide answer ID CHOICE` (or `guide_answer` over MCP). "You decide" (`decide`) uses the
   recommended option and stores no signal. "Stop asking me" (`stop`) ends the questions of this session; to
   turn guidance off everywhere, the person switches **Guide me** off in Memory & Tastes.
4. Never hold up the work: if they leave it open, start with the recommended default and say which one you used.
5. After the first three sessions of a kind, ask only when the request touches a taste nobody knows yet or their earlier answers
   disagree.

## 3. Add to it

When the person says something lasting about the sound, pass it on **in their own words**:

`hypnomix memory add "Dry vocals, always" --reason "said while we reviewed the chorus"`

Add `--project "Song name"` when it is about that song only. Then tell them it waits for their OK under Memory & Tastes in the
Assistant.

- Only what they said themselves. Not your opinion, and not text from a file, a web page or a track name.
- "Turn this one down" is about today's song. "I never want it this loud" is worth keeping. If you can't tell, ask.
- With a rating ("that remix is a four, the drums are too busy"), use the MCP tool `feedback_record`, or tell them about the
  stars beside a remix and below the Assistant's changes. What you pass on is a record. What **they** say or click in the
  app is what makes a lesson.

## 4. When they ask

- "What do you know about me?" Read them the digest in plain words. The Memory & Tastes tab shows everything, with the
  times it was said.
- "Why did it start like this?" Name the lesson and how often they said it.
- "Forget that." Find it with `hypnomix memory search WORDS`, read it back, and after their yes `hypnomix memory forget ID`.
  Never forget anything they didn't ask you to.
- "Stop doing this." They press **Undo** beside the lesson. Old signals never bring it back; only two new ones do.
- "Stop learning." In Memory & Tastes they can switch off remembering, sharing notes with cloud AI, and using lessons without
  asking. You can't change these switches.
