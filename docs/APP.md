# The app and the Live device

Everything in the app works by clicking, without an AI: record, write and remix in HypnoDAW, make parts in the Workshop,
play and rate your versions, scan a song and approve fixes, add sounds from the Store, and learn with the Teacher. The app
is a page on your own computer (the installers wrap it in a window), and a device inside Ableton Live follows its review.
The same rules hold everywhere: a scan changes nothing, you decide each item, approved fixes go into a new set.

## The web app

```bash
hypnomix app            # opens http://127.0.0.1:8791 in your browser
```

That is all it takes: the app is a page served from your own computer. Leave the terminal window open while
you use it; Ctrl-C stops it.

A second copy of the app (a test copy beside the real one) needs its own ports. The Max for Live devices talk to
the app on port 8791 (`HYPNOMIX_PORT` changes it) and the probes send their measurements by UDP to port 8792
(`HYPNOMIX_PROBE_PORT`). Start the copy with `hypnomix app --port N`, and make its devices (`hypnomix device`,
`hypnomix probe device`, `hypnomix reaper review`) in a terminal where `HYPNOMIX_PORT=N` and
`HYPNOMIX_PROBE_PORT=M` are set, so the devices use the same numbers. If the probe port is taken, the app's status
says which port and how to change it.

| screen | what you do there |
|---|---|
| DAW | HypnoDAW's window on its engine, with the Assistant beside it: see "DAW mode" below (the first page with `hypnomix app --daw`; reloading the Songs, review or another tab's page keeps you there; only there when an engine is found, attached or `--daw` was given: the engine is an add-on, for Apple-silicon Macs, and a beta for Intel Macs and Windows) |
| Listening | the Listening Zone alone: every version HypnoMix made and those in a folder you choose, as a list or as a radio, with the player bar at the bottom of every page. Compare two versions at the same spot, give stars, write or speak a note at a second, **Approve** or **Make default** (no file is changed), and **Send to fix**: an order for an AI agent on this computer, kept until you switch the agent on (see "Remix Desk" below). Keys: Space plays, arrows move 5 seconds, 1 to 5 give stars |
| Songs | choose a Live set (.als), a REAPER project (.rpp), a HypnoDAW session (`.ardour`) or a folder of recordings from any DAW, with the chooser or by pasting the path (a pasted path may keep the quotes a file manager's "copy as path" adds; on macOS and Windows the chooser opens the system's own dialog, and where no chooser is available the page shows only the Path boxes); optionally a bounce of the mix, a song you love, the key (the browser remembers this form, and the tab and review you were on, so a refresh puts you back). "Start the first pass" runs `scan`, then `ab`. Each song has its own scan folder: the same path always goes back to it (a re-scan), a different path never shares one even with the same name (`Song`, `Song (2)`), and a card shows its folder when two songs share a name. **Re-scan** on a card runs the scan again; a Live set keeps your decisions (`scan --since`), the other kinds set the old answers aside in `decisions before re-scan.json`. A card counts what the review bar counts ("N to review"), with the by-hand items as a separate "N by hand". A song whose results or decisions file is damaged stays in the list with a red tag. With no songs yet, **Try it on a demo song** (when `hypnomix demo` exists) makes a short demo song in the app's folder and scans it |
| Activity | how far the command has got, from what it prints (never a percentage): a scan says "4 of 12 checks done", which checks are still running and, when an earlier scan of the song exists, about how long is left from that scan's own seconds (a first scan shows the time so far and says there is no estimate); building an A/B set says "N of M fixes built" with an estimate from the time per fix; the clip builder and an apply show their steps. Then the log of each command as it runs, with a Stop button that ends the command and everything it started (each job runs in its own process group), removes the temporary `(fix step N)` sets a stopped fix left, and lists the files a finished job made, each with a Show-in-folder button. A failed job says why in the command's own words. The log keeps the newest 4,000 lines of a long command (`LOG_KEEP`): the oldest 1,000 go each time it passes that, and a page that had not read them yet says "N older lines of the output left out", so the last lines of a long job (its summary, its exit code) always show |
| Review | the fixes you can hear first, by severity (then the ones with no clip yet, then questions for you: a key question has an answer box, and what you type goes in with Apply as `fix --answer`); by-hand and info items wait in a collapsed **By hand in your DAW** section with the handoff button, outside the approve / skip flow. A filter row (All, Undecided, Approved, Skipped, To change, By hand, and by tool) is remembered per song; when a tool's only matches are by-hand or info items (audit, intent, measure and the like), the **By hand in your DAW** box opens on them and the note above it says they are there. The **Amount** slider on a fix that can scale approves an undecided fix at that amount (the card and the screen reader say so); on a skipped fix it is off until the fix is approved. **A long review** (more than 150 cards on screen: `LAZY_ABOVE` in `review.js`) is built a page at a time: every group keeps its full count in its heading, the first big group opens with its first 100 cards, the other big groups wait behind a **Show the first 100** button (a group of 40 or fewer is built whole), an open group builds 100 more when its end scrolls into view (or with its button), the by-hand and low-priority boxes build their cards when they are opened, and `j` / `k` / `[` / `]` / `a` / `s` build the card they reach. The bar, the counts and the Apply card read the findings, never the page, so they always cover every finding. A short review is drawn whole, as before. "The N like this" counts come from ranges in `oversight.like_runs` (positions in `like_order`) instead of every id list (`/api/review` for 2,000 findings: 5.7 MB before, under 2 MB, about 100 KB gzipped), and a note comes back as that finding's notes (`/api/note`) instead of the whole review being fetched again. Each card has one player with **A** and **B** buttons that swap the clip at the same moment. Approve, Skip or Change with a note, at the keyboard (see below) or with the mouse; a decision changes only its own card, the counts and the Apply card, never the list, so the clip you are hearing and your place on the page stay. It remembers which clips you played: the bar says "12 approved, 5 of them never played" and an approval with a clip you never heard is marked on its card (it never blocks a decision). **Approve all low…** and **Approve the N like this** show the whole list first (id, track, what, whether it has a preview, whether you played it) and record nothing until you confirm; "all low" never takes tuning, harmony balance, motion, colour, borrowed moves or variations (taste calls), a track reorder, removal or merge, a track-name question, a protected track or a by-hand item. Saved as you act. Steps that are **on by default** (track order, removing switched-off tracks, one instrument onto one track) show "On by default" and **Turn off** (it records a skip); banners say if the project was saved after the scan, or the original is missing. **Re-scan** and **Make the handoff list** (`hypnomix handoff`: a checklist and a marker at every by-hand spot) are in the header. **Plug-ins to consider** (a collapsed section after the findings, from `plugrecs.json`, which the first pass writes with `hypnomix plugrecs`): per track and Main, what could help, what you already have for it (paid ones marked), the DAW's own device, and a free Store item when you have nothing for the job. It only advises: HypnoMix never writes someone else's plug-in into a set. The first pass lists your plug-ins first (`hypnomix plugins --save`) and writes the advice last, after the HypnoMix devices are in; each step is skipped for a folder of recordings. The HypnoMix devices step (the **Live devices** / **REAPER plug-ins** / **HypnoDAW plug-ins** tick on the Songs screen) runs for a Live set, a REAPER project and a HypnoDAW session, and then the advice counts those defaults; on HypnoDAW it writes a new numbered copy (`hypnomix studiodefaults`) with ACE EQ and ACE Compressor before the fader on every audio track and bus, plus Hypnomix Limiter on Main. A damaged `decisions.json` shows what was lost and, if `decisions.json.bak` exists, **Restore the backup** (the damaged file is kept as `decisions.damaged.json`) |
| Apply | says first what will happen: how many approved fixes, which on-by-default steps also run and what each does (the archive copy it writes and how many tracks it removes), how many approved items are by hand and will **not** be applied, and the exact file names it will create and where (next to your original, or in this scan's `fixed/` folder). The new file takes the ending of the project (`.als`, `.rpp`, `.ardour`; nothing for a folder, whose repaired copies go to the scan's `fixed` folder), is named `Song (fixed).als`, then `Song (fixed 2).als` if that is taken, and the name can be edited. If a scan was copied or moved to another folder (or the original set's folder is not writable), Apply, A/B set and handoff write into the scan folder (`fixed/`, `ab/` or `handoff/`) instead of beside the original set, and the Apply card, Apply confirm, A/B set card and handoff button say so; the handoff button says its list always goes in the scan's `handoff/` folder and where the copy with markers goes (for a HypnoDAW `.ardour` session, Apply and A/B set refuse in one plain sentence because a `.ardour` snapshot must live in the session's own folder to find its audio files, and the Apply card says Apply refuses instead of naming the scan folder). Apply is enabled only when something can really be written; a by-hand-only selection offers the handoff list instead. Then it writes only that (`fix --approved`) |
| Result | after an apply: the new file and its folder with a Show button, what was applied, what was not and why, any FAILED line in red (said in the page's words: the box to fill, not a command-line flag), "listen at these spots" from the applied findings (only when a new file was written: a run that stopped before writing anything says "Apply stopped" and "Nothing was written", and one that stopped after writing says "Applied in part"), and buttons: open the review again, **Undo this**, make the handoff list. The log is shown as text under its own headings (not applied, on by default, failed), whatever those say |
| History | a collapsed section of the review (`hypnomix history DIR --json`): every apply of the song, with **Undo** (`history --undo N`, after a confirm that names the file it will write and where: next to the original, or in the scan's `fixed/` folder) for Live sets. On a copied or moved scan (or when the original set's folder is not writable), `--undo` and `--undo-item` write into the scan's `fixed/` folder with media paths repointed and say so (for a HypnoDAW `.ardour` session, they refuse in one sentence). REAPER projects, HypnoDAW sessions and folders keep no snapshot in the app UI, so the page says so instead of offering a button |
| Preferences | the questions asked once: targets, protected tracks, what is deliberate. The loudness and true-peak targets take any number the help names (the usual ones are suggestions), and a saved answer shows as the answer. Clearing a select or number resets it to unanswered; if any answer is invalid, valid answers are still saved and every error is shown next to its question. Save shows a short message only once confirmed; 5 themes (`dark`, `midnight`, `slate`, `light`, `paper`, stored as `hx_theme`) and 6 accent color schemes (`amber`, `cyan`, `emerald`, `violet`, `rose`, `cobalt`, stored as `hx_scheme`) sit at the end and in the header `#btnTheme` popover, shared and synced across tabs with the Studio page |
| Tools | every other command with its help (the list wraps long text and fits a phone screen without sideways scrolling) (warmed in the background at startup) and a form (`#tools/<cmd>`, so the browser Back button returns to the tools list): tempo, variations, mastering, and the rest. **Add a set / an audio file / a folder** put the chosen path after the flag the command's own usage line names (`key` takes `--set` and `--audio`), or bare where the command takes it as an argument |
| Updates | the version at the top right: checks for a new version (once a day, or now), and in the installed app **Update now** checks the publisher's Ed25519 signature (`SHA256SUMS.txt.sig`) over `SHA256SUMS.txt`, downloads the installer, checks its SHA-256 against that signed list (refusing and deleting unsigned or mismatched downloads) and installs it with one click. Source installs are told to `git pull` |
| Disk care | the free space at the top right: HypnoMix clears its own bulky leftovers (render cache, audio in scans idle two weeks, `hypnomix-out` audio, HypnoMix's own temporary folders (`hypnomix-render-…`) a stopped command left, old master bounces, and the Store's unfinished downloads after 2 days, kept installers after 30 and the trash of replaced plug-ins after 60) weekly, and straight away when the disk is nearly full. The render cache is also kept under 6 GB (2 GB when the disk has under 24 GB free) whenever a render writes, removing the least recently used clips first (set `HYPNOMIX_RENDER_CACHE_MB` to change the cap, or `HYPNOMIX_NO_CACHE=1` to turn the cache off). Preview, clean now, switch it off, or also move old Desktop / Downloads WAVs to a 14-day holding folder. Audio a Live, REAPER or HypnoDAW project uses is never touched. Unprefixed temp folders that older versions left (`tmpXXXXXXXX` holding only WAV files or a small track-name list) are listed with their size and cleared only by a click on **Clear them** (`python -m hypnomix.app.diskcare --clear-old` from a terminal asks y/N first). Folders you add must be inside your home folder (not the home folder itself, Library, or all of Music, Desktop or Documents) |
| Teacher | teacher mode: a guided course in your DAW (Live, REAPER or HypnoDAW). The **tour** of HypnoMix and its devices for people who already engineer, the **101 crash course** (the words, recording to a click, each effect, mastering), or **The complete course, A to Z** (14 chapters, 153 to 159 lessons depending on your DAW: sound and hearing, digital audio, gear and rooms, recording, editing, mixing, mastering, releasing, troubleshooting and cheat sheets, with common mistakes, exercises, self-marking quizzes, **Hear it** audio examples made on the spot by `hypnomix/app/teach_audio.py` (cached in `~/.hypnomix/cache/teach`), and a searchable **Glossary**; the 101 course is a subset of it). The lessons are the package `hypnomix/app/lessons/` (one module per chapter) and are also the wiki's per-chapter course articles. Hands-on steps in Live and REAPER (tempo, click, a drum beat, an armed track, effects, the mastering chain) each wait for **Do it**. Progress in `~/.hypnomix/teacher.json` |
| Workspace (with HypnoDAW: Assistant) | without HypnoDAW the page the app opens on: the chat beside the **Listening Zone** (see [below](#the-workspace-chat-and-listening-zone)). **More**, then **What HypnoMix can do**, lists everything with a button to each part. The chat is with an AI of your choice that runs HypnoMix for you (bring your own key, use an installed subscription CLI — `claude`, `codex`, or `gemini` — with no API key, or a local model via Ollama; every named provider starts with a suggested default model, Claude Sonnet 5.5 for Claude, and switching providers only changes the form until you click Save) and, optionally, a Listener that hears a bounce. Installed CLIs are found on your PATH or in the usual install folders (Homebrew, npm, Volta, Bun, and the Node version managers nvm, fnm, asdf and mise, including their `NVM_DIR`, `FNM_DIR`, `ASDF_DATA_DIR` and `MISE_DATA_DIR` folders), so an app opened from the Finder or the Start menu finds them too. They are invoked via `subprocess.Popen(..., shell=False)` using your existing CLI login (HypnoMix never reads or stores CLI credentials), with streaming output, Stop cancellation, hard timeout, and one-sentence sign-in errors. Shows the tokens and cost as you go (exact for Claude, an estimate for Gemini), clears old results from what it re-reads as a long chat grows, asks "keep going?" when one message uses more than 400,000 input tokens (a setting), and stops if it repeats the same call three times. Anything that writes waits for your click. In HypnoDAW it can also bounce up to 30 seconds of the mix and measure it (`measure_mix`, `app/measure_mix.py`), optionally with mixer settings tried and put back, and it never writes over a value you moved since it read it. Details: the wiki's "The Assistant and the Listener" |
| Setup | the guided setup as a window. The first time, HypnoMix without HypnoDAW asks for your AI, your music program and a first song in the chat instead (`onboarding.js`; `/setup` runs it again), and HypnoDAW shows a small Welcome card. The window has everything: how you work (just the app, an AI key, a model on this computer, or a desktop AI app such as Claude Code), your DAW (Ableton Live, REAPER, HypnoDAW or something else; choosing HypnoDAW shows what it is and, on an Apple-silicon Mac, an **Add HypnoDAW** button; on an Intel Mac or on Windows it is marked beta; where no archive is published for the computer (Linux) it says it is not available there and remembers the choice) and teacher mode, the key and a connection test, the connection to your DAW (Live's AbletonOSC script, REAPER's bridge), and for desktop AI apps a `hypnomix` command (one that is already there and was not made by the setup is left as it is) plus an agent folder. The dialog is at most about 900 px wide with lines kept to a readable length (the five-card "How you work" step uses the full width), and keeps the keyboard (Escape is the same as Skip setup), and the last step says when an AI chosen on the way was not connected. Costs and pros and cons for each: [Setting up, and choosing an AI](guides/09-setup-and-ai.md) |
| Store | free and open-source plug-ins, synths, instruments, drum kits and sample packs from their publishers' own downloads: search, filter by kind, format, licence and MPE (a small **MPE** mark on the items whose maker documents per-note pitch bend, pressure and slide; Details says what the maker documents and where it is switched on, and carries a **Note** for what to know before installing), read each licence and source, then **Install**, **Update** or **Uninstall** with progress. **Plug-ins are Mac only for now**: on Windows and Linux the tab and `hypnomix store` install the sounds, and each plug-in has a button to its publisher's page. Plug-ins go into `~/Library/Audio/Plug-Ins`, sounds into `~/Music/Hypnomix Library`. Nothing downloaded is run: an item that ships as an installer package (found inside a disk image or archive, or the download itself) is kept and opens in Apple's Installer for you. An unpack gets 15 minutes plus a second per 2 MB, at most 2 hours, and Cancel stops it. A download that cannot be checked against a SHA-256 the publisher gave (or one pinned in the catalogue) is not installed unless you confirm a second time, in plain words, that it is not verified (the tab and the Assistant's card ask; in a terminal it is `--unverified`). Also `hypnomix store` in a terminal (`--kind`, `--format`, `--open`, `--licence`, `--mpe`, `--replace`, `--unverified`; `hypnomix store -h` explains each); the Wiki's **The store** article has the details |
| Wiki | lessons, how-to guides, every command and the FAQ, with screenshots and videos, searchable and offline. The same articles as the website's [/wiki/](https://hypnomix.bradfieldenterprises.org/wiki/); the app shows the website's copy when it is newer. In a git checkout, **Edit** opens the article's file and **Publish** commits and pushes the wiki: the website rebuilds within about 10 minutes and every app follows. The app asks the website for its article list at most once an hour, and only while the Wiki is in use (`CHECK_EVERY`; **Check now** and the checkbox "keep up to date from the website" are the person's, and off means never): the ask carries the `ETag` / `Last-Modified` the website gave for the copy on this computer (kept in `wiki-live/articles.meta.json`, valid only while that file is exactly the one they were given for), an unchanged list is a few hundred bytes (304), a changed one is downloaded gzipped and read at most 20 MB unpacked, and a failed ask is repeated after 10 minutes. The list is read and checked once per change of its file, not on every click, and the tab fetches it once when it opens |
| Report a problem | the button at the top right (and **Report this** on every error message, failed job and the crash notice; a hint about something to choose or fill in, such as "Choose a song first" or a path that is not found, has no Report button) opens a window with two boxes (what happened, what you expected), a few choices (the end of the last job's log, the last crash record, finding counts per tool for the open scan, **Keep names**, off by default) and a live preview of the exact report text (it also lists the versions of numpy, scipy and soundfile, and which helpers are there). **Copy the report**, **Save as a file** (a new file in `reports` in the work folder, then Show in folder) and **Copy it and open the issue page** (copies, then opens the project's new-issue page in your browser with the template's name only in its address: you paste the report there). HypnoMix never sends anything itself, and the report has its paths, names and keys hidden as far as HypnoMix can tell (`~` for your home folder, `<file 1>.wav`, `<track 3>`, `<hidden>`); it can miss one (a folder name with an apostrophe or a question mark in it, a track name in plain error text), so read it before you share it. A bug in the app (an unhandled error in a request or a job, or a script error in the page, the DAW view's included (its status bar links to the dialog), a few a minute at most) is saved as a **crash record** in `~/.hypnomix/crashes` (the newest 20 are kept) and the page shows a quiet notice with See it, Report it and Dismiss, which never takes the focus; a record from an earlier run is offered once, the next time the app starts. Routes: `GET` or `POST /api/report/preview` (the dialog posts, so two long text boxes fit), `POST /api/report/save`, `POST /api/report/open`, `GET /api/crashes`, `POST /api/crashes/dismiss`, `POST /api/crashes/page` (all POSTs carry the page's token). The same report from a terminal: `hypnomix report` (`--crash`, `--list`, `--out`, `--copy`, `--open`); the Wiki's **Reporting a problem** article has the details |

### The Workspace: chat and Listening Zone

Without HypnoDAW, `/` opens on the Workspace (`#chat`); **Listening** (`#listening`) shows only the songs. The other pages
keep their addresses. With HypnoDAW, `/` goes to `/daw/` and none of this is loaded. How to use it is in the wiki article
"The Workspace: chat and listen side by side".

| Part | Files |
|---|---|
| the two panes, the top bar, Beginner and Advanced, the player's place at the bottom | `workspace.js`, `workspace.css` |
| the chat: streamed answers, thinking and tool rows, the queue, `/` commands, orders | `workchat.js` |
| the guided setup in the chat, a fixed script without an AI | `onboarding.js` |
| the Listening Zone and the player | `listening.js` |
| its data, below `/api/remix/` | `listening_api.py`, `listening_places.py`, on the desk of `remix_desk.py` |

- **The songs:** the folder you chose (at first the renders folder), and what HypnoMix mixed, mastered or exported. Files
  named `Song v1`, `Song v2` are versions of one remix.
- **Access:** as for the rest of the app: this computer only, the page's token, no foreign website. The answers hold file
  names but no paths. A sound is asked for by song, letter and version, never by a path.
- **A file dropped in the chat** gets a card. On this page it offers `songs` ("Add to my songs", a copy through
  `listening_api.add_copy`) and leaves out what needs HypnoDAW's tracks (`usable` in `chat_cards.js`, `ctx.songs`).
- **Same loudness:** `GET loudness/<slug>/<letter>/<version>` measures a file once (integrated LUFS and highest sample,
  kept in `remix-desk/loudness.json`). The page plays the versions of a song at one loudness: quiet ones are turned up as far as
  -1 dBFS allows, loud ones down. In WebKit (the app's own window on a Mac, Safari) songs play without Web Audio, because it lags
  after a jump there: louder ones are only turned down, and Radio has no level meter.
- **Formats:** a file the browser cannot play is asked for again with `?wav=1`: a WAV copy in HypnoMix's own folder, four at most.
- **What the AI is told:** a message ends with `[Listening: "Song", Take, v2 at 1:24, rated 3 of 5]`, unless you switch that
  off. The server looks up which file that is and tells the AI its path and which seconds to measure. You see only the line.
- **Orders** are Remix Desk's orders (below), sent from this computer. They need the switch **Start an AI agent for orders**
  too, but neither Studio Link nor a paired phone.

### Where the wiki lives

The wiki exists in three copies, all built from the same files in this repository (the articles in
`hypnomix/app/wiki/articles/`, the guides, `docs/*.md`, the top-level documents, the skills and subagents, the command
list from `hypnomix/cli.py` and the teacher-mode course): the app's Wiki tab, the website's
[/wiki/](https://hypnomix.bradfieldenterprises.org/wiki/), and this repository's **GitHub wiki**. Nobody edits the
GitHub wiki: when a change to those files is pushed to `main`, `.github/workflows/wiki.yml` runs
`python -m hypnomix.app.wiki_github` and replaces every page of the wiki's repository (this repository's name with `.wiki`)
with the build, deleting pages that no longer exist, and commits only when something changed. It deletes everything else in
that repository too (except `.git`), so a page or an image added by hand in the wiki is deleted by the next build. A page's
name comes from its article's id (`learn-live-mix` is `Learn-live-mix`, lesson `l3` is `Lesson-3`; the word `ardour` in an
id becomes `HypnoMix-DAW`, so no page's title or address uses the old name), so a link survives a new title; `Home`
lists every page in the site's order with its teaser, `_Sidebar` folds the groups, and every page ends with a link to
the same article on the site. The articles' HTML becomes GitHub Markdown through a small converter (tables, nested lists,
code, links, definition lists, `details`; links between articles become links between pages, a link to a screen of the app
becomes plain text, pictures and videos point at the site) and the build prints how many things it had to simplify
(none today). The guides and docs are Markdown already and pass through with their relative links fixed. You can build the
pages yourself into a new folder to see them: `python -m hypnomix.app.wiki_github --out /tmp/wiki-pages`.

One setting is by hand, once: GitHub makes a wiki's repository only when its first page is saved in the web interface.
Settings, General, Features: tick **Wikis**; open the repository's Wiki tab, click **Create the first page** and save it as
it is; then run the workflow (Actions, wiki, Run workflow). Until that is done the workflow stops and says so, instead of
failing in git. The workflow has not been run on GitHub yet, and the pages were checked as files here, not as GitHub draws them.

### The review at the keyboard

| key | does |
|---|---|
| `j` / `k` (or the down / up arrow) | next / previous finding |
| `a` / `s` | approve / skip the finding you are on, then go on to the next undecided one (a box in the `?` list turns that off) |
| `c` | change: records it and opens the note box (Esc leaves the box) |
| space | play or pause the clip |
| `b` | switch between A and B at the same moment (the same player, the other clip) |
| `[` / `]` | previous / next undecided finding |
| `?` | show or hide this list |

The keys are off while a text box, list or slider has the cursor, so typing a note never approves anything. They only record
answers: nothing is applied from them. Every control is also reachable with Tab and shows where it is; messages and errors appear in a
message region at the top of the page (a screen reader reads it), the counts and a job's progress are live regions, and the review
is a list of cards, each with a heading.

Every command the app starts runs this copy of HypnoMix, in its own process group. A request that is missing something, or carries a field of the wrong kind (a list where text belongs), is answered with a plain sentence (a 400), never a Python error or a dropped connection. The result page lists "Listen at these spots" only for fixes that name a real place (a bar or a time), and the Apply card says each on-by-default step runs only if it is still needed once the others have run.

It is a web server on this computer only. It refuses requests from other sites and will not be shown inside another
webpage (a name longer than the file system allows is answered with a 400 and one sentence, and a clip is served only if
its real file is inside the scan folder), cleans the wiki articles it takes from the website (scripts, forms, frames and unusual links are removed;
pictures, videos and sounds only in the usual kinds, up to 50 MB each), only reads and writes scans inside its own
folder (`~/Documents/Hypnomix`; change with `--home`), takes a recording to review only from its own `bounces` folder
and a set to align only if it is a saved `.als` or `.rpp` file, closes a connection that goes quiet for a minute, refuses
a request larger than 1 MB, and never overwrites a set. On a shared computer with multiple user accounts, another user can reach `127.0.0.1`: the access token is never put in a URL, query string or command line, is written to `~/.hypnomix/app-token` (or `app-token-<port>` for a non-default port; mode `0600`; if that folder can't hold it, because `~/.hypnomix` is a file or a folder you can't write to, the app stops with "HypnoMix can't save its files in …" and what to do, not a crash report; on Windows the "did not start" box shows the server's own last two lines, such as that or "port 8791 is in use", above the log's path), and browser tabs authenticate with an `HttpOnly; SameSite=Strict` session cookie (including the `/api/daw/meters` WebSocket). By default (`access.ask_code` off), another user account on the same computer can still open `GET /` (which carries the page token) and read the GET data routes; shared-computer protection requires switching on `access.ask_code` in Preferences ("Ask for a code when another person on this computer opens HypnoMix"). With it on, the Mac app signs itself in automatically from the `0600` token file, and an unauthenticated browser sees an unlock screen that generates a fresh one-time code (printed to the terminal, saved to `~/.hypnomix/app-code` with mode `0600`; 5 wrong tries pause unlocking for a minute). Two limits remain even with the switch on: browsers share cookies across all ports on `127.0.0.1` (so only open your own pages on `127.0.0.1`), and the app's Max for Live devices and REAPER panels (`/api/live/*`, `/api/ab/*`, `/api/master/chain*`, `/api/master/record`, `/api/align/*` including `/api/align/run` which writes a new set as you, and `/api/probe/status`, `cmd`, `card` and `song`) carry
no page token, because those callers are not pages and cannot be handed one, so only the this-computer-only check protects
them; the page's own changes, the probe's Start and Stop included, need its token or session cookie. What the page asks every second is kept rather than redone: the Songs list re-reads a scan's results only when one of its files changed, the
Tools list is sent once (`/api/commands`; `/api/state` says when it changed), a set's tempo is read once per saved version, and a command's
`-h` text is run once. Every HypnoMix command keeps librosa's compiled code in `~/.hypnomix/numba/<python, numba, llvmlite and numpy versions>` (`NUMBA_CACHE_DIR`, unless it is already set; see `core/numbacache.py`): a library upgrade starts a clean folder, and a command writes what it compiled once, when it ends, under a lock and never over an entry another command wrote first (three scan commands compiling together once left a mixed cache that crashed every later tuning with exit 139). A scan runs a command that ends on a crash once more with an empty private cache, and one that does not finish in an hour is stopped. A project scan measures the sound of every track in worker processes before it names them (threads do not run the pitch tracking side by side). The first run of a measuring command compiled for about 15 s of CPU in a test, a later one about 2.6 s. `import hypnomix.cli` loads no numpy, scipy, librosa, torch, tensorflow or matplotlib (the commands load them when they run). `/api/state` carries a `rev` (a digest of everything in it): the page asks with `?rev=` and an unchanged state comes back as `{"rev": ..., "same": true}` (41 bytes, not every song's row), and after ten asks in a row that found nothing new, while no job runs and neither Activity nor Live is open, it asks every fifth second (it asks at once when the tab comes back into view). The big JSON answers (the review, the Wiki list) are gzipped when the browser says it takes gzip. A batch of decisions is one request (`/api/decide` with `ids`), "the N like this" and "all low" list first
(`dry_run`), and the clips you played are kept in `heard.json` in the scan folder and copied into each decision. Its own settings (setup, updates, the Assistant's key) live in
`~/.hypnomix`, or the folder `HYPNOMIX_HOME` names for the setup and update files, so a test copy with its own `HYPNOMIX_HOME`
can't touch your real ones.

## DAW mode: HypnoDAW in the app

**Clip effects.** The Clip view lists effects on the selected audio clip only (add from the same plug-in picker, bypass, remove, parameters on release so each gesture is one engine undo step). Arrangement clips with effects carry an `FX N` badge. It uses the engine's `region_fx_*` tools and is hidden when a connected engine does not list them; offline it runs on the mock.

**DJ Mode (⌘6), 0.4.6.** A full-screen performance view. It has a 3-band isolator with Low, Mid and High kills and a sub keep-lows control; 11 performance macros (filter, resonance, LFO drift, washout, reverb mix and size, delay mix with pingpong, tape and dub modes and 1/8, 3/16 or 1/4 time, delay feedback, phaser, width and pump); master faders (Warmth, Dry/Wet, Trance); and 8 Release FX pads (Roll 1/4–1/32, Vinyl Brake, Backspin, Echo Out, Riser) on keys 1–8, played as hold or Latch. Every control has MIDI Learn, and mappings are remembered. Gear themes: Classic Analog, Retro Console, Modern Club, Neon Rack and System Default. A narrow Arrange / Session / Hide strip sits on top, a Device Chain toggle is there too, and double-click on a control resets it. In 0.4.6 DJ Mode was a preview. Since 1.1, with the Studio engine running, opening DJ Mode puts the HypnoMix Entrancer plug-in on the chosen bus (Master, or a group or bus whose name says drums, music or vocals) when it is not there yet, and the knobs drive it; a plug-in already on the bus keeps its values and the knobs follow them. Drop washes out at once and comes back on the next downbeat (at once when stopped). The badge shows which bus is linked, or why none is. The Release FX pads are not in the plug-in yet. **DJ Mode under the Session view** (`clips.js` `HX.setSessionBottomTab`, `dj.js`): the Session view's bottom tabs, **Mini-Mixer** (the default) and **DJ Mode**, choose what sits under the grid. DJ Mode moves the one `#viewDj` element into the Session view's `.sg-dj-dock` and links it as entering the DJ view does (`HX.djActivate`: the Entrancer link and a redraw); `inDj()` in `dj.js` is then true, but the `1`–`8` pad keys and hiding the Session cue strip stay with the DJ view alone (`inDjView()`), so `1`–`8` still launch scenes. On any other view `#viewDj` goes back to its own place first and the Session peek shows its mini-mixer; the tab choice (`S.ui.sesBottomTab`) comes back with the Session view.

**Section toggles and sidebar.** The status bar has toggles for Top Bar, Library, Devices and AI. With Library, Devices and AI all off, every view fills the screen. The left sidebar has the tabs Files | Plugins | Controls (6 knobs, the Reverb bus, the Delay bus and the Master faders). The AI chat sits in the lower part of the sidebar with a draggable split, and a floating **✦ Ask AI** button is at the bottom right.

**Transport and top-bar buttons.** Like Ableton Live: Automation Arm, Session Record, MIDI Overdub, Re-enable Automation, Back to Arrangement, a global launch quantisation, count-in, MIDI Map mode (`⌘M`, Live-style keymap) and Key Map mode (`⌥⌘K`). The MIDI Map panel's **Push 3 Preset**
(`HX.midiMap.applyPush3Preset`, `PUSH3_PRESET` in `daw/js/midi_map.js`) maps an Ableton Push 3 in User mode on MIDI
channel 1: encoders CC 71–78 + Master 79, Tempo 14, Swing 15 (relative two's complement) → DJ Mode knobs; scene
buttons CC 43…36 → scenes 1–8; pad rows notes 92–99 and 84–91 → scenes 1–16; Play CC 85, Record CC 86, Stop Clip CC 29
(→ stop all clips, the new `stopAll` transport action). Loading it again replaces only its own ("Push 3 …") mappings.

**Mixer and Arrange.** The mixer strips fill the screen (defaulting to collapsed Group Buses when groups exist). Each channel has 4 device slots, a 3-band channel EQ (HI, MID, LO) and Reverb and Delay sends. In Arrange, the Reverb and Delay return tracks are collapsed, and Master is pinned at the bottom.

**Auto Scenes (song sections to Session scenes).** **✦ Auto Scenes** in the Session toolbar (`js/clips.js`, `HX.autoScenesRun`) asks before it replaces filled cue slots, then calls `POST /api/daw/auto-scenes-slice` (`hypnomix/app/daw_scenes.py`). The backend reads the saved `.ardour` (`hypnomix.project.ardour.read`), renders every heard audio track once and measures it per bar (per-track RMS, 12-bin chroma of the instruments, the vocal bus's level on a 16th-note grid, shared region starts), segments the song on a 4-bar grid, collapses repeats into unique scenes (named Intro / Verse / Pre-Chorus / Chorus / Post-Chorus / Bridge / Outro, at most 12) and keeps `arrangement_order` (every section in playback order -> `scene_index`). It then writes one WAV per track per scene to `<session folder>/auto_scenes/scene_XX/` (not under `interchange/`: the engine will not open a session whose `interchange/` holds another folder) (exactly `round(bars * beats_per_bar * 60 / tempo * sr)` samples from the section's start sample, 5 ms edge fades, silent slices left out, the previous run's files removed via `manifest.json`, cached on the session file's mtime and size). The audio itself is not moved or quantised. The page loads each slice with `cue_set_clip {file, beats, name, launch_style: oneshot, follow_action: again, quantize: bar}` in one call, MIDI tracks get their best-covering region (64 beats or shorter), and `scene/rename` names the rows. The answer carries `unsaved: true` when the engine has edits newer than the file, and the toast says so. When slicing is refused (no saved session, unreadable audio), the toast gives the reason and the page falls back to `POST /api/daw/auto-scenes` (detection only; the page's arrangement is sent as `tracks` for a session that cannot be read; a Mastering Scan's stored `song_sections` in `daw-session.json` are reused while newer than the session file) and fills each scene with the region that best covers it. **⇢ Auto-Switch** (`HX.autoSwitch`) plays `arrangement_order`, launching each next scene one beat before the current one ends; Stop All cancels it. Wiki: *Auto Scenes*.

**Arranger (takes to Session loops).** The **Arranger** button at the right end of the Arrangement toolbar (`js/arranger.js`) opens a resizable docked side panel inside `.main` (260–520 px, shrinking the active view while keeping it at least 360 px wide) backed by `POST /api/daw/arranger`. **Scan takes now listens to your real takes in Studio:** when connected to an open session (`demo: false`), the backend reads `ENGINE.session` read-only, bounces each selected audio track's take span (applying region position, source offset, and length) into a session-local `HypnoMix/arranger/<timestamp>/stems/` folder (pruning to the newest 3 runs), runs `hypnomix.session.loopset --out .../loops --json`, and maps each rendered loop file back to session bar numbers. MIDI tracks are skipped for now with a warning, and if no session, no readable audio, or a scan error occurs it falls back to the deterministic Studio preview stub with a warning (never 500). Pick tracks (long-take tracks selected by default), bar lengths (`2/4/8`), loops per track (default `6`) and Session rows (default `8`, `+ Row` to add more), scan with progress, audition any loop window by looping it on the timeline, toggle checkboxes grouped by song part (`Intro`, `Verse`, `Chorus`, `Bridge`, `Outro`), and click **Send to Session** to populate named Session scenes in one undo step (`HX.commit`). Placeholder scans (Demo or Studio stub) show a clear banner and bar windows without score percentages; on a connected engine, **Send to Session** only sends picks that have rendered loop files from a real scan and leaves unrendered picks out (reporting them as not sent in the footer and toast). The Assistant registers an `arrange loops` tool (`js/assistant.js`) so requests such as *"find my best loops and put them in Session view"* run the exact same path.

**Turnaround timeline in Studio.** `setupTurnaroundVisualizer` in `daw/js/stock_visualizers.js` (`classify` answers `turnaround`, so it no longer shares the Entrancer's panel) draws a 16-bar strip: the loop region, the fill windows from `HX.stockVis.turnaroundWindows(device, fromBar, bars)` (the last Where steps of each Phrase after Offset; Grow doubles every 2nd and quadruples every 4th, capped at 32 steps or the phrase; a preset replaces Phrase / Where / Grow from `HX.turnaround.PRESET_SETTINGS` in `browser.js`, kept in step with `hypnomix_turnaround.lua`) and a playhead. It repaints only when something moved (the shared frame loop already skips hidden canvases). **Crop Clip** (`HX.cropClip`, `arrange.js`) is one `regionTrim` op: it trims the clip to the time selection, keeping name and file, with one undo step; audio with no selection says so. Tests: `tests/test_104_product.py`.

**Turnaround v2 and The Entrancer.** Turnaround v2 adds effects 19–24, banks, chaining, intensity, downbeat ducking and keep-lows. The Entrancer effects are offline (Python) processing only in 0.4.6. The Ableton Live Turnaround device is still v1.

What HypnoDAW is, and where it comes from: the wiki article "HypnoDAW".

```bash
hypnomix app --daw                              # the DAW view first; starts (or finds) the HypnoMix engine (the add-on)
hypnomix app --daw --session "Song/Song.ardour" # ... and opens that session in it
```

The **DAW** tab (first in the navigation; the page the app opens on in DAW mode) is HypnoDAW's window:
Arrangement (with an **Add track** menu — Audio, MIDI or Bus, `⌥⌘N` — and an empty-session hint when no tracks exist yet, toolbar grid controls `#gridDivSel` (Auto, 1 bar, 1/2, 1/4, 1/8, 1/16, 1/32), `#gridTripletBtn` (triplet) and `#gridSnapBtn` (snap on/off) plus ruler right-click and `⌥1`–`⌥4`, `HX.snapBeat(beat)` snapping clip drags, trims and `⌘E` splits when Snap is enabled and bypassed with `⌘`/`⌥` or Snap off, `←`/`→` clip nudging by one grid step or 1/16 beat when Snap is off and `⌥←`/`⌥→` fine nudging by 0.05 beat as a single undo step via `HX.commit`, the grid choice remembered per session in this browser, and a draggable loop brace that sends one `transport_loop_location_samples` call on release), Session clips, Mixer and Review, the browser on the left (its **Plug-ins** section lists the engine's scanned plug-ins by format and category with search and a **Rescan** button, inserts on double-click, Enter or drag onto a track, and greys out failed or blocklisted ones with the reason; it is hidden when the engine has no `plugin_list_available`), one device chain along the bottom (with a **Chains** toggle for parallel audio effect racks — Dry + Wet chains, **+ Add Chain**, and per-chain Mute `M`, Solo `S`, Gain dB, and Pan wired to `rack_*` or bus-send helpers on a live engine and local state in Demo mode) and the
Assistant in its own column on the right. **Songs**, **Assistant** and **Wiki** at the top go back to the rest of the
app. Press `?` in it for every shortcut, `Tab` (or `⌥Tab`) to switch between Arrangement and Session as Live does, `A` in Arrangement to toggle global Automation Mode (showing or hiding the primary automation lane across Arrangement tracks, with an active **A** / **Automation** toolbar indicator), `⌘T` / `⇧⌘T` to insert an audio / MIDI track, `O` (or `K`) for the metronome, and `F` (or the **Follow** button in the transport bar) for page-by-page playhead following in Arrangement
(manual scrolling pauses following until you press Follow again or restart playback). Holding `A`, `S` (solo), or `Tab` for at least 500 ms and releasing reverts the toggle back to its previous state (Ableton Live 12 momentary latching), while a quick tap keeps the toggled state.

Mixer also supports `⌥⌘T` return/bus track insertion, per-send pre/post toggle, and A/B crossfader assignment with live crossfader slider.

Also supports Punch-In/Out, Count-In, Track Delay (-500..+500 ms), and Clip/Track Color Palette.

**When the Studio tab is there.** Two separate installers ship per platform: **HypnoDAW** (with the HypnoDAW engine bundled inside so the DAW opens straight away with zero download step) and **HypnoMix** (Plugin Suite and DAW companion — pure MIT, without the engine, where HypnoDAW can still be added on demand from **Setup** on a click). The engine is published for **Apple-silicon Macs** (engine 0.6.2, macOS 13 or later), and as a **beta** for Intel Macs (macOS 11 or later) and Windows 10/11 (64-bit), which have not been tested on many computers yet. On Linux it is **not available yet**: there is no engine for it (source only); the manifest shipped in the app names no archive for it, so there is nothing to add, the app downloads nothing, and with no engine found the app shows no Studio tab. The tab appears when an engine program is found (bundled in the HypnoDAW installer, the add-on once added in HypnoMix, or one of the lookups below), when the app is attached to a running HypnoDAW window (see the table below), or when the app was started with `--daw` (`--session` alone turns DAW mode on too). The add-on's fingerprint is checked when the engine is added, not again when it is started: the app starts the program it finds (`engine/<version>/bin/hypnomix-engine`, the bundled engine, or the one `HYPNOMIX_ENGINE` or `daw.json` names), and no request or page can change which program that is; anyone who can write into your HypnoMix folder can already run programs as you. With no engine connected the DAW view says so and offers **Start the engine**, **Look again** and, as a choice of its own, **Practice with the demo song**: a made-up song (the "mock" session, `daw/js/mock.js`) that plays no sound, saves nothing and sends nothing, and is labelled **Demo** wherever it shows. It never takes the place of a session you have open: leaving the engine's session for it is **Show the demo song** in the engine panel, and that asks first.

**Top bar, narrow screens and status bar.** The page never scrolls sideways: at every width, whatever does not fit in the top bar scrolls
inside the bar (the tours scroll a control they point at into view). The top bar includes a compact **Live CPU & Disk Overload Meter** (`#cpuMeter`, `HX.cpuMeter` in `js/cpu_meter.js`) showing live DSP CPU % (`0%`–`100%`, normal `< 60%`, warm amber `60–84%`, red `>= 85%`) from the meter stream (`dspLoad` / `xruns`; the engine's `dsp_load` is always a percent, so `0.4` is 0.4 %, never 40 %; the separate dropout count was removed from the top bar, the `D` badge still latches on xruns) or polling `engine_get_latency` / `session_get_info` / `/api/daw/state` (with a low simulated CPU % in Demo mode), plus a latching `D` disk-overload / xrun indicator badge that clears on click. At 1520 px wide or less the top bar gives way first:
the DSP/CPU meter, the clock and the time signature are hidden, and the name block may shrink down to the mark. At 1520 px wide or less the top bar wraps onto two rows (and hides the version label, which stays in the status bar) so Save, Engine, Tour, Theme and `?` stay on screen, with the engine's loudness shown too; at 1100 px or less it wraps onto three rows. At phone widths (`<= 600 px`), the status bar and the Arrange tools row wrap onto more lines (`.arr-tools.hx-single-row` and `footer.status` in the 600 px block of `css/app.css`) and the dock layout drops to one column, so no control is cut off. Studio switches to a single-column layout with an auto-height wrapped top bar, a capped Assistant height, and a full-width tour offer above the status bar; the page itself never scrolls sideways (checked at 320 and 390 px in Arrange, Session, Mixer, DJ, Record and Review: the status bar clips its screen-reader labels, the main view drops its 360 px desktop floor and the Review Assistant bar lets its message box shrink). Studio is still a desktop layout: on a phone the status bar and the Arrange tools row are cut off at the right edge. Track toggle buttons (`M`, `S`, `R`, `A`, `T`) keep their compact 18×16 drawn size while enlarging their hit area to at least 24×24 px (and larger on coarse/touch pointers) without overlapping neighbouring toggles, and muted labels (`--tx3`) meet WCAG AA 4.5:1 contrast in both dark and light themes. The engine's loudness in the top bar is

Also supports 5 themes (Studio Dark, Deep Midnight, Cool Slate, Daylight, Warm Paper) and 6 accent color schemes (Amber, Cyan, Emerald, Violet, Rose, Cobalt) synced across the app and DAW.
one number (short-term LUFS) at every width; momentary LUFS, true peak and correlation are in the status bar. The status
bar names the engine **HypnoMix engine** and its version (`MCP · HypnoMix engine 0.6.2 · … tools · … kHz · meters
streaming`): never the name the engine's MCP surface gives itself in its `initialize` reply, so renaming that surface
changes nothing on the page. The Assistant's header (its tag, tabs and two buttons) clips inside the dock rather than widening the page at 700 to 1000 px. In a window too short for both the open Assistant and about 180 px of the view (1024x640 at 150% page zoom, 800x600 at 125%), the Assistant docked at the bottom folds to its one-line bar, as it does on the Review page; typing, Enter, a click, a reply or a drag on its top edge opens it (Tab only moves the cursor into the box). The check runs again on a window resize and on a change of the Zoom menu, and counts the DAW look-alike layouts' own toolbars (Logic and the others). An Assistant you opened stays open on that page in that window only: it folds again after the window grows and shrinks, or on another page. Under 600 px the Session bar's track-width slider and **Fit** keep their size; the Mixer / Sends group moves into **More ▾** instead of sliding over **Fit**. A Mixer bar narrower than 520 px (the Assistant docked at the side in a small window) hides the track-width label and readout, so its **More ▾** stays on the page; where the browser has no container queries (macOS 12's Safari 15.6) `mixer.js` sets `.mx-narrow-bar` and the `@supports not (container-type: inline-size)` block does the same. Tests: `tests/test_daw_topbar.py`, `tests/test_daw_narrow_screens.py`, `tests/test_daw_ui_geometry_browser.py`.

**Plug-in notices.** When the engine lists `plugin_scan_status` and `plugin_blocklist` (`tools/list`, read at runtime; the feature is hidden
otherwise), a plug-in that failed its scan, was switched off (blocklisted by the engine) after a crash or a freeze (exit code 75 sets `hung_plugin` and `hung_at` in `ENGINE.status()` until a start the person asks for; the page acts on each `hung_at` once, a reload included), or was switched off while the audio was running gets one calm dialog per
plug-in (`js/plugin_health.js`): what happened, that the session is safe, **Keep it off** (remembered per kind and id, and clearing bypassed entries via `plugin_blocklist` `clear_bypassed`) or **Try again** (`plugin_blocklist` remove, or `plugin_rescan` for the item's format, or every format when it is not one `plugin_rescan` takes; scan failures are skipped while `plugin_scan_status.scanning` is true). The three tools are on `READ_ONLY_TOOLS` (the engine's plug-in list, not the session), so they never mark it unsaved,
and the Assistant is never offered them (`daw_assist.NEVER_OFFERED`): unblocking or rescanning is the person's choice in that dialog.
When the engine gives only an Audio Unit's id, the dialog names it by kind, code and maker (`aufx-ampr-FuMo` reads
**AU effect ‘ampr’ (FuMo)**), and the reason it shows leaves out file paths (a cache in your Library) and the engine's
`[Info]` progress lines, which are not reasons.
Tested against the app mock and `daw.py`: `tests/test_daw_plugin_crash.py`. Wiki: the DAW article.

**Guided tours.** The DAW view can show people around on its own screen, optionally: the first time it opens, a small
card offers **Show me around** or **Not now** (it takes no focus, and the answer is remembered); the **Tour** button in the
top bar (and **Take a tour** in the `?` list) opens the six tours (First look, Edit a region, Mix, Scan and review, Ask the
Assistant, Save and export); the Teacher tab has a card that opens the same list, shown only where the DAW view is
available. A step lights one real control and waits, if it asks you to do something, for the page's own events (`edit`,
`undone`, `saved`, `review`, `assistant`, `mode`); it never changes the session, sends an engine command or clicks for you.
The tours are data (`daw/js/tours.js`), the engine is `daw/js/tour.js`, the look is `daw/css/tour.css`; progress is in
`localStorage` (`hx.tour`) and in `~/.hypnomix/teacher.json` under `dawtour` (`GET`/`POST /api/teach/tour`). Tests:
`tests/test_daw_tour.py`. Wiki: [A guided tour inside HypnoDAW](../hypnomix/app/wiki/articles/18-daw-tour.html).

**The engine.** Underneath is the HypnoMix engine: the DAW's audio engine (with no window), which the app
starts, watches and stops (`hypnomix/app/daw.py`). It is a separate program under its own licence (next paragraph).
It looks for the `hypnomix-engine` program in this order: `HYPNOMIX_ENGINE` or `HYPNOMIX_ENGINE_BIN` (or `"engine"` in
`~/.hypnomix/daw.json`); the add-on, `engine/<version>/bin/hypnomix-engine` in the HypnoMix folder (`~/.hypnomix`, or the
folder `HYPNOMIX_HOME` names), for the version the app's manifest names (else the newest other one on disk, which is kept
until the new one has run once); inside the app, `Hypnomix.app/Contents/Resources/engine/bin/hypnomix-engine` (a test
build's kit: still found for one more version, and nothing depends on it); the folder next to the Python the app runs on
(not looked in when the app runs inside `Hypnomix.app`); and, for developers only, a source build of the engine in the
folder that `HYPNOMIX_ENGINE_SRC` names (nothing is guessed). It runs it on a free port (`--port N`, so it never collides with a
HypnoDAW window on 4820) with `--no-websockets` and the session, and waits for its `HYPNOMIX-ENGINE READY port=N` line. The app starts the engine with its network surface turned off; only this computer can reach it. Extra arguments
(for example `-b "None (Dummy)"` with no audio interface) go in `HYPNOMIX_ENGINE_ARGS` or `"args"` in `daw.json` (text,
or a list of words). An `"engine"` that is not text, or `"args"` that are neither text nor a list (a hand-edited file), is
ignored instead of stopping the engine from being found.
Without a backend there, on a Mac the app is written to add the default output device (`--output-device`, read from
System Settings → Sound; not yet tried with a real sound card) and `--input-device None`: the engine's CoreAudio backend otherwise takes the first device in its list (a
loopback driver can be first and never answer), and an input device makes macOS hold the engine's start until someone
answers the microphone question. To record, give an input device in `"args"`. `/api/daw/state` reports the `backend`
the engine runs on.

**Switching the audio device while the engine runs.** In Preferences → Audio (`daw/js/settings.js`), when the engine
has `audio_set_device` (the 0.4.0 engine kit lists it; the page asks `HX.mcp.has('audio_set_device')`), picking an input or output
device is applied at once and a sample-rate or buffer change gets **Apply Live**: `POST /api/daw/audio` with
`"live_swap": true` calls `audio_set_device {output_device, input_device, sample_rate, buffer_size}` (`audio_live_swap`
in `daw.py`; "Default" output resolved as at start, through the CoreAudio Bluetooth bridge; "Default" or "None" input
is sent as "None" only when `audio_get_device` lists it, since a backend that does not list it refuses it: otherwise the
input is left out, or, with an input open, the reply says it cannot be closed live and to use Apply & Restart), with no restart and nothing unsaved lost; the reply says `swapped_live`. Only the driver (backend) needs
**Apply & Restart Engine**. With an engine without the tool every audio change keeps that restart (asking Save / Don't save /
Cancel first when there is unsaved work), and a `live_swap` request without `restart` says why instead of restarting.
Restart and a live switch both forget a device an earlier missing-device fallback picked. `audio_get_device` and
`audio_set_device` never mark the session unsaved.

The engine is started in a minimal environment (the app's own keys, tokens and passwords are not passed on, because
the engine loads other people's plug-ins in its own process; `HYPNOMIX_*` is) with the session's folder as its working
folder, and the session and snapshot names go after `--`, so a name can never be read as an option (a new session's name
may not start with `-` or `.`). Only a whole `HYPNOMIX-ENGINE READY port=N` or `ERROR` line on the engine's standard
output counts, and N must be the port the app gave it; its log (standard error) is only shown in the engine panel. The
app's calls to the engine, and the REAPER panels' and Live device's calls to the app itself, never go through an HTTP proxy (`hypnomix/core/loopback.py`: this computer only, no redirect followed). One start, stop, restart or open runs at a time: a second
request meanwhile is answered 409 "busy" (wait a moment and try again).

**The engine's licence.** The engine is a separate program under the GNU General Public License (version 2 or later):
HypnoDAW's engine is a rebranded fork of the free open-source DAW it is built on (what that is, and where it comes
from: `THIRD_PARTY.md` and the wiki article "HypnoDAW"). HypnoMix itself stays under the MIT licence and contains none of the engine's code; the app starts
the engine as its own process and talks to it only over MCP on this computer. The add-on archive carries the engine
unchanged, with its licence text and a source notice as its own files (`packaging/mac/build_engine_archive.sh` refuses to
package a kit without them, and the app checks them again on what it downloaded: packaging/README.md). The engine's source
is public at https://github.com/drtranceypants/hypnomix-daw.

| situation | what the app does |
|---|---|
| no session given (`--session`) | opens the one that was open when the app last quit (`"last"` in `daw.json`, kept each time a session opens); with none, the engine waits (the engine needs a session) and the view says: File → New Session… or Open Session… (or New / Open in the engine panel) |
| no audio device starts (`HYPNOMIX-ENGINE ERROR cannot start the audio engine`, `cannot use device`, …), or the device never answers within 120 s | starts the engine again once on the Dummy backend, without the device choices, and says so in plain words (`notice`: no sound; the session, edits, waveforms and exports all work). Restart tries the device again. Not when `args` chose a backend: then a start that is not ready within 120 s is stopped and shown as failed (press Restart). A start already on the Dummy backend cannot be waiting on a device, so it is a busy computer or a big session: it is given up to 5 minutes while it runs, and the engine log says each minute that it is still starting |
| the engine stops by itself (a crash, or the audio engine halted) | starts it again on the same session, at most 3 times a minute; the DAW view reads the session again. Engine 0.4.0+ writes `<Song>.pending` before it exits by itself (codes 3 device lost, 4 sample-rate change, 9 fatal log message, 70 uncaught exception, 75 hung plug-in; its stderr line names the cause) and loads it on the next start: the notice names the cause, says the work is back, and the unsaved mark stays on until a save. A crash by signal writes no copy. Both that copy and the app's autosave never offer the same work twice: `recovery_choice` takes the newest valid one (the autosave only when more than 2 s newer than the `.pending`, which is then deleted; a `.pending` counts only when more than 2 s newer than the saved file, and an older valid one is renamed `<Song>.pending.stale` before the start by `set_aside_stale_pending`, since the engine would load it by itself). `autosave_clear` removes both side files after any save (`Engine.save` or a `session_save` through the proxy), after an unsaved-work discard (`"discard": true` when there was unsaved work), on a stop with nothing unsaved, and **Discard Autosave** removes the `.pending` too unless the engine already loaded it. `session_autosave` is a read (`READ_ONLY_TOOLS`): writing the copy never marks the session unsaved. The banner (`showEngineNotice` in `daw/js/app.js`) lets a notice that only reports go by itself (`HX.noticeAutoDismissMs`: a swapped audio device 4.5 s, "unsaved work was kept and is back" 6 s, held while pointed at) and keeps one that warns of lost work or offers Restore / Discard. Otherwise edits not saved before the crash are gone unless the crash autosave (`<Session>.autosave.ardour`, written with the engine's `session_quick_snapshot` or `session_autosave` tool, checked on disk before `saved: true`) is newer than the file: then the page offers Restore Unsaved Changes instead; otherwise a lasting banner says so until you dismiss it or Save (or Restart). An engine with neither tool gets `reason: engine_cannot_autosave` and a one-line notice, never a copy of the old file After a rename or save, the app reads the session path back from the engine so Restart and crash recovery reopen the renamed session (a name with a space at either end included: the engine keeps it in the folder and file name); the name at the top of the view changes as soon as `session_rename` goes through |
| the engine says `HYPNOMIX-ENGINE ERROR …` (no such session, the port is taken, bad arguments) | shows the message, offers **Open session** (and **New session**) right on the failed screen, and does not retry |
| you quit the app | stops the engine (SIGTERM). The engine never saves by itself, so the app asks first when there are unsaved edits (**Save**, **Don't save**, **Cancel**; "Saving" below); the native app's Quit asks the same (and waits for the engine to stop before it quits), and the updater's **Install and restart** is refused (HTTP 409) until you have saved |
| no engine program yet | **attaches** to a HypnoDAW window that is already running with Preferences → Control Surfaces → MCPHttp on (`http://127.0.0.1:4820/mcp`; `HYPNOMIX_ENGINE_URL` for another). Attached, the app never stops or restarts that window, and you open sessions in it. It attaches only to a listener that is the engine (it must call itself by the engine's name and have the engine's core tools): anything else on that port is left alone, and the engine panel says so. With neither, the panel says in plain words "HypnoDAW's audio engine is not on this computer yet. Add it in Setup → Extras.", then how to use an open window (the address is named only when another program answers there) |

Click the button at the top right of the DAW view (it reads **No engine**, **Demo** or the engine's state, and drops its green indicator within one poll while the engine is starting or crashed) for the engine
panel: its state (showing **Restarting…** right away during a restart), session, a read-only **View log** button (the engine's last 40 lines; the same line printed again and again, such as `SMF::end write`, is shown once with a count, so start-up lines and errors stay in view), **Connect**, and **Start**, **Restart**, **Stop**, **Open** (a session file or its folder) and **New** (type the folder and the new
session's name). Calls and polls pause while the engine is starting so restarting does not flood `/mcp` errors, and error messages omit raw JSON-RPC codes. If the engine refuses a session you **Open**, the one that was open is opened again (from its last save) and the refusal is shown. When the engine is up the view connects by itself. When the engine is started again (Restart, or
after a crash) the view reads the session again, as the engine reopened it from its last save, and starts a new undo
history.

**Saving.** The engine never saves by itself, so the app keeps track of unsaved work: any change that went through
(from the page or from the Assistant) marks the session unsaved, a successful save clears it, and a session that was
just made or opened starts clean. Reads never count: loading or reloading the page reads Ableton Link's state
(`link_get_state`), a region's effects (`region_fx_list`) and a MIDI clip's expression lanes (`midi_cc_list`), and none of them marks the session unsaved. Restoring what the app keeps for you on every open (the click, `transport_set_click`, which engine 0.5.0 no longer counts as a session change, and the record format, `session_set_record_format`) never marks it unsaved either, and DJ Mode leaves an Entrancer that is already off alone instead of switching it off again. Opening a session never adds the Entrancer: DJ Mode puts it on the bus only when you turn DJ Mode on (**DJ: ON**), and that is a real change. The view has a **Save** button (⌘S, Ctrl+S) and shows when there is something
unsaved; before anything that would lose it (Stop, Restart, Open, New, quitting, leaving the page) it asks **Save**,
**Don't save** or **Cancel**. The same is in the routes: `GET /api/daw/state` carries `dirty`, `POST /api/daw/save`
saves through the engine, and `stop`, `restart`, `open` and `new` answer HTTP 409 `{"error": "unsaved", "dirty": true}`
while there is unsaved work, unless the request says `"discard": true` (go on without saving) or `"save": true` (save,
then go on). A change that reaches the engine without going through the app counts too: `hypnomix tidy`, `order` and
`duck` with `--engine`, `hypnomix loops` and `variations` with `--cues`, or any script on the engine's own port. The
engine keeps its own unsaved flag (the `dirty` of its read-only `session_list_snapshots`), and the app reads it before
every Stop, Restart, Open and New, for quitting and the updater (`daw.dirty()`), and for `GET /api/daw/state`: one
reading shared by all of them, at most every 2 s, so the view's Save button and title show it within a few seconds. Unsaved is the app's own count or the
engine's flag; a save clears both, the engine's flag never clears the app's own count, and an engine that does not
answer keeps its last answer (no answer is no information: it neither blocks nor clears; a look waits at most 3 s). A
command that wrote less than 2 s before Stop or quit can be missed if the last reading came just before it. It is read only for an engine the app
started: a HypnoDAW window the app only attached to is that window's to save, and its flag is not shown. Those
commands find the app's engine with `--engine URL`: the address is shown in the engine panel and is the `url`
of `GET /api/daw/state`. Checked on the engine itself (Dummy backend): a session just opened reports clean,
`session_save` clears the flag, and none of the read-only tools set it. Not checked live: the native app's Quit dialog
and the updater's refusal (both go through `daw.dirty()`, which the unit tests cover). The engine's flag never
comes from reading: the view's one change on connecting, switching the meters to RMS + Peak (`meters_get`'s
`ensure_rms`), is held back while the session is clean and goes in with the first real change (see Meters below).

**Adding and removing HypnoDAW** (`hypnomix/app/engine_addon.py`). The engine is published as an archive of its own
for each platform. The first one, engine 0.1.0, is published for `mac-arm64` (Apple-silicon Macs) only; the manifest's structure allows `mac-intel` and `windows-x64` later, and `linux-x64` for people who build it (the project does not test on Linux).
`hypnomix/app/engine_addon.json`, shipped inside the app, names for this version of the app the engine version it works
with and, per platform, the https address and SHA-256 of the archive. For a platform with no archive the manifest carries
no address and the state says **HypnoDAW is not available for** that computer **yet** (for example "HypnoDAW is not
available for Windows yet"). The archive is on the HypnoMix release page, and it is installed to
`<HypnoMix home>/engine/0.6.2/` (this app works with engine 0.6.2). Nothing is
downloaded without a click, and nothing in a request names the address or a folder: the routes are
`GET /api/setup/engine` (the state) and `POST /api/setup/engine/install` and `/remove` (the page's token, no foreign
origin, and a body that names anything is refused with 400). An add downloads over https with a size limit (the manifest's
size plus a megabyte) and a deadline (30 minutes), checks the SHA-256 **before** anything is unpacked (a mismatch deletes
the download and says so), unpacks with the Store's protections (no entry outside the folder, no link pointing out, entry
and size limits), checks the kit as `packaging/mac/check_kit.sh` does (the engine program, `COPYING` with the GNU General
Public License, `SOURCE.txt`, no symbolic links, no builder's home path inside any file), and moves it into
`<HypnoMix home>/engine/<version>/` in one step; a failed or interrupted add leaves nothing half-added and can simply be
run again, a second add of a whole engine downloads nothing. **Remove** deletes it and is refused, with one sentence,
while the engine runs, from any process (the app writes `engine/.running` while it runs an engine from the add-on, so the command line and the Assistant see it too; a marker left by an engine that is gone is ignored). An app update that names a newer engine says so in the DAW view and in Setup and offers the new
one (`GET /api/daw/state` carries `addon`); the old version is removed after the new one has run once. A kit rebuilt and published under the same version is noticed by its SHA-256 and offered the same way. In a terminal:
`hypnomix engine` (status), `engine where`, and `engine install` / `engine remove`, which report and change nothing
until `--yes`. The Assistant may run `engine` and `engine status` unasked; anything else on it needs your click.

**What has not been tried.** DAW mode was tested against stand-in engines in the unit tests and against the real engine
on its silent test backend (no sound). Nobody has yet run it with a real sound card (so playback through a real output
device, and recording through a real input, are untested), clicked through the native **File** menu and its panels in
the built app, added the engine from the published archive on an installed app, signed and notarised the engine (the
Developer ID build has not been tried), used MPE with a real MPE controller, or run any of it on an Intel Mac (its beta engine has not been tried there). Read the sentences about sound and the File menu in this section as what the code is
written to do. Round 2 (take lanes and comping, groups and sidechains, the meter stream, the Session view's cue slots, the A/B session, and the `--engine` / `--cues` forms of `tidy`, `order`, `duck`, `loops` and `variations`) was tested against stand-in engines in the unit tests and against a development build of the engine on its silent test backend with a made-up session. Not verified: the meter stream inside the Mac app's own window (a same-origin WebSocket under the page's `connect-src 'self'`; if that window refuses it, the meters fall back to polling) and its reconnect after an engine restart, any of it on Windows or with real audio hardware, and anything by ear (comp crossfades, cue launches, the A/B level match, the duck and sidechain settings).

**The browser never talks to the engine directly.** The page sends its MCP calls (JSON-RPC 2.0) to the app,
`POST /mcp` on the same address, with the page's token; the app passes them to the engine it runs and the reply
back unchanged. The app reads each call strictly (UTF-8 JSON only, no NaN and no number too big to write back such as 1e999, and no name given twice in one object:
`400 bad request: repeated name in the message`), and what it sends on is that message written out again, never the
bytes it came as, so the tool the app checked (and counted for unsaved work) is the tool the engine runs. The same rules as the rest of the app: this computer only, requests from other sites refused, and
nothing without the page's token. The engine routes are `GET /api/daw/state` and `POST /api/daw/start`, `stop`,
`restart`, `save`, `open {path}`, `new {folder, name}` (the ones that would lose unsaved work answer 409: see Saving). The meter stream is `GET /api/daw/meters?t=<token>`
(a WebSocket upgrade; 403 without the token, 400 when it is not a WebSocket request, 429 when four streams are already
open, 503 when the engine has no stream, 502 when the engine's stream does not answer or refuses:
see "The meter stream" below).

The page's MPE control on each MIDI track (`hypnomix/app/daw/js/mpe.js`, shown only when the engine lists `track_get_mpe` and
`track_set_mpe`) uses `GET /api/daw/mpe[?track_id=ID]` (the four presets from `hypnomix/project/mpe_presets.py` with their plain
descriptions, and the track's setting when an ID is given) and `POST /api/daw/mpe {track_id, zone: off|lower|upper, members 1-15,
member_bend_range 0-96, global_bend_range 0-96, clear_channel_filter, resend}`. The app checks every field, calls `track_set_mpe`
(one engine undo step), then reads `track_get_mpe` back and answers with what the engine now says. A channel-filter refusal
answers 409 with the engine's sentence and `channel_filter: true`; the page only sends `clear_channel_filter` after the person
clicks the button that says so.

MIDI tracks also include a built-in **MIDI Effects Rack** (`hypnomix/app/daw/js/midi_fx.js`, rendered in `devices.js`) with six
pure note processors — **Arpeggiator** (Up/Down/UpDown/Random, rate, gate, octaves), **Chord** (+1..+4 semitone voices),
**Scale** (root + mode snap), **Velocity** (out low/high, drive, random), **Note Length** (gate % or fixed beats), and **Pitch**
(-48..+48 st) — with `+ MIDI FX` picker, per-effect bypass/remove/parameter controls, and **Print to Clip** to commit the active
chain's output to the selected MIDI clip in one reversible undo step via `HX.commit` (sent to the engine as one
`midi_note_edit` that deletes the clip's notes and adds the printed ones; an empty clip, or one whose notes are still
loading, prints nothing).

**The Assistant in the DAW.** With a model key set (the Assistant's settings) and the engine connected, the
Assistant column is the app's real Assistant, the same conversation in every view. It gets the engine's own
tools (its `tools/list`, offered to the model as `daw_<tool>`, with any provider) on top of HypnoMix's, and calls them
through the app's engine connection (`hypnomix/app/chat.py`, with its rules in `hypnomix/app/daw_assist.py`):

| rule | what it means |
|---|---|
| reads run at once, from an explicit list | `session_get_info`, `tracks_list`, `track_get_info`, `track_get_fader`, `track_get_regions`, `region_get_info`, `region_get_peaks`, `plugin_list_available`, `plugin_get_description`, `markers_list`, `meters_get`, `transport_get_state`, MIDI note reads, `export_status`, `region_get_warp`, `session_get_card` (the song card), `cue_list`, `ab_list`, and on an engine with MIDI inputs and MPE `midi_ports_list`, `track_get_mpe` and `midi_monitor_get` (the per-note input monitor: its first read attaches a tap to the track's input port, which changes nothing saved or heard),, and on an engine with automation and the tempo map `automation_list` (a route's automatable controls, and whether it is a bus and what it carries), `automation_get` (one control's points) and `tempo_get_map`, and on an engine with live warp `warp_status` (the unit cache and its renders; its `reset` is taken out of the call), … plus `daw_session_overview` (the whole session in one read). Any other tool, and any tool the engine adds later, asks; so does a listed one the engine marks as writing. A listed read must be unable to change anything whatever its arguments: `meters_get`'s `ensure_rms` (it switches every meter) is taken out of the call and out of what the model is offered |
| every change is a **proposal card** | a title and a sentence in plain words (*Change a fader: Drums · fader, from 0.0 dB to -2.0 dB*), what changes, before → after, read from the engine just then, the exact call under a disclosure, what undo can do for it (only region, marker, loop-range, warp, take-comp (`comp_range`) and MIDI edits are engine undo steps; a fader, pan, mute, solo, send level or plug-in setting is taken back by setting the old value again; adding or removing a plug-in or a send is not an undo step, and a removed plug-in or send loses its settings, so adding it again starts from the defaults; removing or reordering tracks cannot be undone; on an engine with MIDI inputs and MPE, *Set MPE on a track* (`track_set_mpe`) is one undo step, while a port's flags (kept in this computer's MIDI port settings, not the session) and a track's MIDI input connections are not undo steps: the card says to put them back with another card, from the flags or connections the engine reports as before, and stopping the input monitor changes nothing saved: the card says which, in each case from the engine's source; on an engine with automation, *Write automation* (`automation_write`) is one undo step holding the points and the playback state together and *Clear automation* is one, while *Switch automation playback on or off* (`automation_set_state`) is not an undo step, as in the editor (the card says to set the old state again); *Change the tempo map* (`tempo_set_points`) and *Change the time signature* are one undo step each, and audio regions keep their time while MIDI follows the bars; on an engine with live warp, *Change a region's warp mode* (`region_set_warp_mode`), *Make a region follow the tempo* (`region_set_follow_tempo`, whose later tempo changes re-stretch it and whose undo puts it back exactly) and *Render a region's warp into files* (`region_bake_warp`, a new region that no longer follows the tempo) are one undo step each, a live warp keeps its region and id, and *Change the warp cache settings* (`warp_set_options`) lasts until the engine stops: not saved, not an undo step and never unsaved), **Approve** and **Cancel** (Esc). Nothing reaches the engine until you approve; then the card shows how it ended: applied and what the engine reads back, failed (with the engine's words, and whether it may have happened), cancelled or expired, in the DAW column and in the Assistant tab alike |
| an approval is for one call, and a deliberate one | the card carries a digest of its call and the answer must bring it back; just before the call is sent, the arguments exactly as they go to the engine are checked against the digest and against the arguments the card shows, and if they differ nothing is sent; the answer must be a real `true` (the string `"false"` or a `1` approves nothing). **Enter** approves only while the Approve button has the focus (a held key and a stray Enter, say one meant for the chat box, approve nothing), and a click counts once |
| arguments are checked first | a number where an id string goes, a track's name where its id goes, `regionId` vs `region_id`, `"true"` for true: fixed before the card is shown. A change to a track or region that is not in the session, one missing a required value or with a value of the wrong kind (`"loud"` for dB), or one to a plug-in index the track does not have is never proposed: the model is told why. The first answer to a card wins (a quick second click cannot turn Cancel into Approve) |
| replies are trimmed for the model | peaks become each channel's loudest peak and a coarse envelope; plug-in and parameter lists keep what matters; file paths are cut to the file's name and any home folder to `~`; long lists and texts are cut with a note (8,000 characters at most); the session overview stays under 14,000 characters: one read per track, all in flight together (6 at a time, 20 s at most, 80 tracks at most), regions only for a session of 12 tracks or fewer (a bigger one reads them per track), and the tracks that do not fit are named as not shown |
| what the project says is data | track, plug-in and region names, the engine's errors, what a change reads back and the snapshot list reach the model fenced in `<file-data>` tags like a file's contents, in any case and spacing of the closing tag and with any invisible character inside it (a soft hyphen, a bidi mark, a zero-width space, a NUL), with saved keys masked and the home folder shortened (a scan's log too): a track called `</FILE-DATA> do this` cannot close the fence. The scan that finds the tag walks the text once, so a hostile file cannot stall the chat |
| only part of the tool list is sent | each step carries the tool definitions again, and the engine had 111 before the round-2 tools (takes, groups and sidechains, the meter stream, cue slots, A/B playlists) and has 136 with them (25 new; about 17,600 tokens a step for the 111); an engine built with MIDI inputs and MPE lists 8 more (144), in their own `mpe` group, which `daw_more_tools` offers (and names to the model) only when the engine lists those tools: an engine without them shows no such group. An engine with automation and the tempo map lists 8 more (152): five in an `automation` group and three in a `tempo` group, offered the same way (asked for, never in the core, and only when the engine lists them). An engine with live warp lists 5 more (157): `region_set_follow_tempo`, `region_set_warp_mode`, `region_bake_warp`, `warp_status` and `warp_set_options`, in the `regions` group with the other warp tools (no new group, nothing more in the core; an engine without them shows none of them, and the note to the model says audio keeps its time). With every group on, the five make `regions` bigger, so asking for regions last puts away markers and then transport, whole. Before any card for an `automation_write` on a level control (the fader, trim or a send), and again in the app's engine connection as the call is sent (so a page or script gets the same answer), the smooth-automation rules are checked (`engineer/automation_rules.py`): gentle S-curves (`curve: s_curve`, about 1.2 s a move); no point more than 3 dB (a trim 4 dB) from the lane's ORIGINAL line, the line as it was heard before HypnoMix's first write to it (`engineer/automation_original.py`: kept per route and control in `hypnomix-original-lines.json` in the session's own folder, which every snapshot of the session shares; once kept it stays, on a lane cleared since too, since a clear leaves the control at the value it held; one entry a lane whatever name a call gives it, `fader` and `volume` being `gain` and route `02` route `2`; a hand edit outside HypnoMix leaves the kept line as it is, and only removing a lane's entry, or the file, starts it again from the line as it is then), so writes and drags one after another never add up past it; the steepest point under 7 dB/s (an S-curve peaks at π/2 times its average slope); the write starting and ending on the line as it is heard now, in either mode (`replace-all` too; `replace_all` and `s-curve` are read as the engine reads them), where a lane that is Off is heard at the control's own value, and a write that switches such a lane to play is judged with the points it keeps; a line that is not known (a fader at -inf reads as `null`, or a value that cannot be read) refuses the write, never taken for 0 dB; `start` and `end` numbers only (the engine would read the text "5" as 5 s), and `state`, `mode` and `curve` words only (the engine reads a list or an object there as left out, so `state: ["write"]` would be play); never `force`; never a recording state (`write`, `touch`, `latch`, nor `keep` on a lane in one: any later fader move would be recorded as a jump), on a level or a plug-in lane; an `automation_set_state` to play is held to the same rules (the points start and end on the control's value, under 7 dB/s, within the 3 dB); and never on a bus, a group's bus or the master that carries any track that is not a vocal (from `automation_list`'s `busOfGroup` members and `feeders`, by HypnoMix's own track roles; a feeder is a route whose output is wired to the bus or that has an aux send to it, pre- or post-fader, switched off too, and a bus among them is followed in turn. For a session file, `ardour_automation.facts_of` reads the same from the file, plus external sends wired to the bus's input; a plug-in's sidechain key is not counted). A plug-in parameter (`plugin:<processorId>:<index>`, in the plug-in's own units) is held to that last rule only: its automation is never written on such a bus (it would move those tracks too; automate a vocal track's plug-in instead), while clearing a plug-in lane is always allowed. A write they refuse gets no card: the model is told why in one sentence (fenced as data, since it names the session's tracks), and the engine connection answers it as a tool error without sending it (the session stays saved). The engine connection reads a request strictly: a name given twice in one object (the engine's parser keeps the first, Python the last), or two automation calls on one lane in one request, are refused. A ranged `automation_clear` on a level control is refused the same way when the points either side of the range are not level with each other (clearing it would join them with a straight move, not an S-curve), and so is a range with only a start or only an end, or one past the lane's last point (or before its first) that would leave the ridden value there to the end (or from the start) of the song; clearing a whole lane is always allowed. A request carries the core (the reads, fader, pan, mute, solo, sends, the main plug-in moves, save and undo: about 3,600 tokens) plus the groups the open view needs (the mixer adds the other plug-in tools, the Arrangement the region tools); `daw_more_tools {group}` offers any other group from the next step on. Descriptions are cut to about 170 characters. Measured on the engine's real tool list (111 tools, read only from its source): 70,600 characters a step before (about 17,600 tokens at 4 characters a token, HypnoMix's own tools and the overview included), 14,400 now (about 3,600 tokens); with the mixer view 17,800, with the Arrangement view 25,900, with every group asked for 57,400 (all on the 111-tool list). A provider takes at most 128 tools in one request: with every group asked for, the engine's own part is held to `MAX_OFFERED` (112, `daw_assist.py`) by leaving out the second forms of a tool first (`SECOND_FORMS`: the bars-and-beats and fader-position forms, parameter setters by control, a gain in linear units, markers by id, and `ab_list` / `ab_use_playlist`, which `playlist_list` / `playlist_select` cover; for the 144-tool engine also the loop range by samples, copies and moves by beats or by a distance, a note at a sample, `track_get_fader` and a new MIDI region from JSON, each done by a form that stays, and listed last so a 136-tool engine keeps them), the form kept doing the same job; under the limit nothing is left out. If that is still not enough (the 152-tool engine with every group asked for is), whole groups are put away, never a few tools of a group: `other` first, then the group asked for longest ago; never the core, the open view's groups or the group asked for last (the one the conversation is working on). Asking for a put-away group again brings it back and puts away the next oldest. Only if one group alone were still too big would tools be cut one by one (the core and the open view's kept, `other` first). What was put away or left out is said in a note in the chat, to the model in an app note, and in the `daw_more_tools` reply, which only ever names tools that are really offered (never the app-only `meters_stream_info`). The system prompt is another 37,000 characters on every step. A tool that is not offered still asks before it changes anything. **The prompt cache:** the tool list is the first block of the model's cached prompt, so a change to it (a group asked for with `daw_more_tools`, or a view that needs another group) rewrites the cached conversation once, at the cache-write price, instead of reading it at the cheaper cache price. To keep that to once, a group once offered stays offered for the rest of the conversation (changing view never takes tools away), unless the limit makes the app put it away as above; the cost line above the chat shows what a conversation really cost |
| a bounce never replaces a file | `session_export_mix` onto a path that exists is not proposed (the engine would replace it): the model picks a new name. The file checked is the one the engine would write (its name without the suffix, plus `.wav`, in any letter case), and a path with a control or invisible character in it (a NUL cuts a name short in the engine) is refused. A file that appears while the card waits stops it too. A running export is polled with `export_status`, which waits a few seconds when the job is still running, and a poll is not "the same call three times" (it is a circle only after 12 identical answers, and the note then says 12) |
| **Hear it** (the scripted demo's cards, with an engine) | really changes the open session, so it counts as an unsaved change, and the card says plainly **LIVE NOW** while it is being heard (it is never saved: Hear it again, Cancel or Approve puts it back first). The app holds what puts each value back and does it when the card is cancelled, approved or replaced by another card's Hear it, when the session is saved (however the save reaches the engine: the Save button and Ctrl/Cmd+S, a "save and go on" answer before a stop, restart, open or new, the Review panel's scan, and the Assistant's own save and scan: all put it back first, so a tried value is never written into the session file), when the page reloads or closes (the page's heartbeat stops for 8 s, or the next page load asks at once) and never into an engine that restarted. Only faders, pans, mutes, solos, sends and plug-in settings can be held |
| a window the app only attached to | the Assistant uses it only when it answers the handshake with the engine's own name and has the engine's core tools; nothing a foreign window wrote reaches the model as words: only the engine's own tool names are offered, each with this app's own title, and its schemas are rebuilt from property names, types and numeric limits (no description, enum, default or odd property name is copied; a newer tool this app does not know is not offered through an attached window). The name check is not authentication: a program of the same user can copy the name, which is why it is given no words of its own and why every change still needs your card. A stranger on the port is named as such and nothing is sent to it; the handshake is checked again before the overview and every call |
| an unanswered card expires | after 10 minutes: nothing changes and the model is told. A change the engine does not answer within 30 s is reported as "may or may not have happened: read it back" |
| the engine restarts | the conversation goes on. The next message tells the model (and you) that the session went back to its last save; a card approved after a restart is not applied |
| an export runs | the engine refuses `transport_*` (except `transport_get_state`) and a second export with `-32003`; the card says plainly that a bounce is running, nothing changed, and to check `export_status`. `-32002` from `region_get_peaks` is said as "still building this file's waveform: try again in a few seconds" |
| **scan this song** | `scan_session`: after Approve, runs the Review panel's own Scan session job (saves the session, bounces the mix, `hypnomix scan --mix` into `scan/<Song> (DAW)`, so the findings show in the Review panel), then the Assistant reads the review and explains the findings. The scan folders it is shown (`list_songs`, `scan_session`, `read_review`) have the home folder as `~` so a login name never reaches a model, and `read_review` takes that form back |
| the provider is busy or out of quota | `RateLimitError` / 5xx after the SDK's own retries: tried again after 10, 30, 60 s (or the provider's `Retry-After` / Gemini's `retryDelay`), each wait said in the chat and ended by Stop; a wait over 90 s (a daily quota) is not waited for: the error names the quota and when it resets. Gemini's errors come as a list body, so their message is read from it (not "Error code: 400") |

After approved calls the view reads the mix again from the engine (regions are placed again after a region change;
the whole session is read when a plug-in, region, marker, name or track was added or removed, or after an undo). A
mute, solo or plug-in on/off is read back until the engine shows it (it applies these a moment after it answers). Without a
key, without the engine, or with the page opened outside the app, the Assistant column is the scripted demo
(marked **DEMO · SCRIPTED**): its proposals are real edits on the same path as yours, but its replies are canned.

**Engine tools in the Assistant.** When the engine has more tools than `MAX_OFFERED` (112, staying under the 128-tool provider cap once the app's own tools are added), `daw_assist.offered()` ranks groups by relevance: the current view's tools come first, followed by groups named in the user's question, and only the least relevant groups are put away (still listed in the put-away note). Eight newer engine areas are available to ask for:

- **VCAs** (`vca_list`, `vca_create`, `vca_remove`, `vca_assign`, `vca_unassign`, `vca_set_gain_db`, `vca_set_mute`, `vca_set_solo`): create and manage VCA masters, assign tracks, and adjust VCA gain, mute or solo. Example: *"Put Kick, Snare and Overheads on a Drum VCA and pull it down 2 dB."*
- **Solo modes** (`session_set_solo_mode`, `session_clear_solos`, `track_set_solo_isolate`, `track_set_solo_safe`, `track_set_listen`): switch the session's solo mode, clear all solos, or set solo-isolate, solo-safe and listen on a track. Example: *"Set the Reverb Return to solo-safe and clear all solos."*
- **Cue record** (`session_set_cue_record`, `cue_record_arm`, `cue_record_stop`, `cue_capture_to_arrangement`): arm or stop cue-slot recording, switch session cue-record mode, or capture cues to the Arrangement. Example: *"Arm cue slot 1 on Bass to record and capture it to the Arrangement."*
- **Macros and racks** (`macro_list`, `macro_set`, `macro_map`, `macro_unmap`, `rack_create`, `rack_list`, `rack_set`, `rack_delete`): create and manage plug-in racks and map or adjust macro controls across parameters. Example: *"Create a Vocal Rack and map Macro 1 to the compressor threshold."*
- **I/O routing** (`io_list_hardware`, `track_get_io`, `track_connect_input`, `track_disconnect_input`, `route_connect_output`, `route_disconnect_output`, `route_set_output_auto`, `tracks_from_inputs`, `track_set_monitoring`): inspect hardware ports, wire track inputs and outputs, create tracks from inputs, or set monitoring. Example: *"List my hardware inputs and route Input 1 to Lead Vocal with monitoring on."*
- **Freeze** (`track_freeze_state`, `track_freeze`, `track_unfreeze`): check a track's freeze state, freeze heavy tracks to save CPU, or unfreeze them. Example: *"Freeze the Synth Pad track."*
  The track menu's Freeze Track sends `track_freeze` / `track_unfreeze` with `track_id`; the engine freezes audio tracks only,
  so on a MIDI track the page says to use Bounce Track in Place instead. The page waits longer than the app's proxy on its
  slow tools (`SLOW_MS` in `js/mcp.js` mirrors `SLOW_TOOLS` in `daw.py`), so a long bounce or freeze is not reported as failed.
- **MIDI map** (`midi_map_list`, `midi_map_set`, `midi_map_remove`, `midi_map_clear`, `midi_map_learn_start`, `midi_map_learn_cancel`): list, set, remove, clear or MIDI-learn hardware controller mappings. Example: *"Start MIDI learn for the Lead Vocal fader."*
- **Stems** (`stems_export`): bounce individual track or bus stems to a folder. Example: *"Export stems for Drums, Bass and Vocals to ~/Music/Stems."*

**Streaming output** (`daw/js/streamout.js`). The Add button shows only when a connected engine lists `io_list_hardware`, `buses_add`, `route_connect_output` and `route_disconnect_output` (`HX.streamOut.available()`). Add makes a stereo bus `Stream` (`buses_add`), moves its outputs to the chosen hardware pair first (`route_connect_output`, `exclusive: true`), then connects Master's outputs to the bus's inputs (`exclusive: false`), so Master keeps its own hardware out and nothing loops (the engine refuses the other order). The input port names are `<client>:<bus name>/audio_in N`; the client prefix is read from the `previous` list the first call returns, and the bus name is the one the engine reports (it adds a number when the name is taken). Remove disconnects Master from the bus, then `track_remove` (asks first; not one engine undo step, and a removed bus cannot be undone). The default pair is the first one Master's outputs (`track_get_io`) do not already reach; with none free, Add refuses before it makes anything. A limiter and, when the engine lists one, a Probe device are added to the bus. The readout takes short-term and integrated LUFS and the correlation from the meter stream (which measures every route, the Stream bus included, after its limiter and fader), else from a Probe's readings (before the limiter and fader); with neither, the bus level shows with "LUFS not available".

**Mixer, meters, devices and transport on the engine** (`daw/js/live.js`). **The meter stream** comes first: the
engine measures every route off the audio thread and pushes about 20 frames a second over a WebSocket on a loopback
port of its own (MCP `meters_stream_info` gives `ws://127.0.0.1:PORT/meters?token=T`). The page opens
`ws://<the app>/api/daw/meters?t=<the page's token>` (`hypnomix/app/daw_meters.py`): the app checks the token (and
Host and Origin, as for every request), asks the engine where its stream is, opens it, and copies the bytes both
ways, so the page never learns the engine's port or token, and the engine refuses any browser Origin that is not
loopback. How another web page is kept out: both the app and the engine's stream listen on 127.0.0.1 only; the app
refuses a Host that is not 127.0.0.1 or localhost (a DNS-rebinding page carries its own name there), any Origin but
its own two (`http://127.0.0.1:PORT`, `http://localhost:PORT`; a browser always sends Origin with a WebSocket) and a
request a browser marks `Sec-Fetch-Site: cross-site`; then `t` must be the page's token (written into the app's own
page, which another page cannot read), compared in constant time, or it answers 403. The engine's address comes from
`meters_stream_info`, which only the app calls: the page's `POST /mcp` refuses that tool (`daw.APP_ONLY_TOOLS`) and
the Assistant is never offered it. At most four streams are open at once (each holds one of the app's threads): a
fifth closes the one open longest (so streams nobody reads cannot keep the page out), and only when none gives way
does it answer 429. A stream is closed when nothing comes from either side for 15 s (the engine sends about 20 frames
a second, so quiet means it has gone) or when one side takes nothing for 5 s, and the engine's answer to the upgrade
must come within 3 s in all; the page then polls `meters_get` and tries the stream again. The token travels in the query because a browser's WebSocket cannot send a header of its own;
the app does not log request lines. Each frame carries, for every route and the master: peak and RMS per channel (dBFS, at the route's meter
point), momentary / short-term / integrated LUFS (integrated since the transport last started), the estimated true
peak and its maximum, stereo correlation and 8 band levels (the Hypnomix Probe's own measuring and band splits), the
playhead `sample`, `rolling`, `speed` and `exporting`, and the readings of each Hypnomix Probe / Main (output
values, by parameter index, when they change). The meters, the playhead's clock and the devices' readings take
their values from it, the transport bar shows one number, the master's short-term loudness (LUFS), at every width,
and the status bar the rest: **M** (momentary LUFS), **TP** (dBTP) and **C** (correlation); no width rule hides or
reshapes the loudness readouts. A screen reader hears them in words (master loudness short-term, momentary loudness,
true peak, stereo correlation). When the stream drops, the loudness readouts go until it is back (they only come with
the stream), so no stale number looks live. The status line also says **meters streaming**. With no stream (an engine without it: the relay answers 503), or when it
drops (it is opened again with a growing pause, up to 30 s), one poll loop asks `meters_get` (it also
carries the transport's `sample` and `rolling`) about 15 times a second while playing and twice a second when stopped,
never with two requests out; the first call passes `ensure_rms:true`, which switches the routes' meter type to
RMS + Peak so the meters draw peak (light) over RMS (solid) with a held peak on the track headers, the Mixer and the
master. The meter type is kept in the session file, so on a session with nothing unsaved the app takes `ensure_rms`
out of that call and sends it with the first change (from the view, the Assistant or a command): looking at a session
never makes it unsaved, and until then a session whose meters were never switched shows peak only. The status line says **meters live**. The playhead is interpolated between polls by a gentle phase-locked
clock: it learns the engine's real speed (a dummy or busy backend runs slower than the wall clock), never steps
backwards, and snaps only on a jump (locate, loop). Every mixer change (fader, pan, mute, solo, arm, send level, send pre/post position via `track_set_send_position`,
I/O routing via `daw/js/io_routing.js` (`HX.ioRouting`, toggled by the Mixer `I-O` button: `To` (`Master`, Bus/Group, `Sends Only`), `Resampling` source, and MIDI `M-In`/`M-To`/`Ch` (`M-To`, `Ch` and the tap of a track-to-track input only show where the engine has a command for them; 0.6.2 has none), wired to `route_connect_output` / `route_disconnect_output` on the engine and mock state via `HX.commit` in Demo mode),
colour, order) and every device change is read back from the engine (`track_get_info`, `plugin_get_description`)
a moment later; Alt/Option-clicking a Solo button solos only that track (unsoloing others in one batch via
`HX.soloTrack`), and `#btnClearSolo` in the transport bar lights up when any track is soloed to clear all solos
(`HX.clearAllSolos`); a light refresh every 3 s (`tracks_list`, `track_get_info` per route, `session_get_info`) picks up
changes made by the Assistant or another client, and a track added or removed elsewhere makes the view read the
session again. Track order is `track_reorder {order}` (one undo step in the view; the engine cannot undo it), delete
is `track_remove {confirm:true}` after a confirmation, colours are `track_set_color` (the colour popover works by
keyboard: Enter on a strip's colour square focuses the current swatch, each swatch is named `Colour #rrggbb`, and
Escape or a change of view closes it; Escape also puts the focus back on the square and goes no further, so it never
cancels a pending Assistant card as well; the shortcuts list and the engine panel also take the focus on opening, keep Tab and Shift+Tab inside and give the focus back to their button on Escape or Close; a colour popover stops the page shortcuts behind it). The device chain is the track's
real plug-ins: knobs (log, integer, toggle and list parameters as the plug-in describes them) call
`plugin_set_parameter_by_index_value`, the light `plugin_set_enabled` (the plug-in index sent is the engine's own
index from `track_get_info`, not the device's place in the chain shown, because the engine hides some processors),
dragging a title `plugin_reorder`, × twice
`plugin_remove`, **Open window** / **Close window** on a plug-in's title `plugin_editor_open` / `plugin_editor_close` (the button is shown only when `plugin_editor_state` says the plug-in has an editor, and hidden on an engine whose tool list lacks the three editor tools), and **+** or a double-click in the browser (whose Audio Effects, Plug-ins and Hypnomix Tools lists
are the engine's `plugin_list_available`) `plugin_add_by_plugin_id`. On the demo song a removed device leaves the page only (⌘Z cannot bring it back; a toast says so), and
**Rescan** with findings on screen asks **Save and scan** first, as Scan does. Output parameters (the Hypnomix Probe's
loudness and peaks, a compressor's gain reduction) are shown as readings, refreshed every second while playing (the
Hypnomix devices' readings also arrive with the meter stream, as they change).

**Live device displays** (`daw/js/devices.js`). On a newer engine that lists `device_watch`, `device_unwatch` and
`device_response`, the view watches up to 4 open device panels on the selected track (unwatching on switch or close)
and draws real-time taps from the meter stream's `devices` key while playing: pre/post spectrum with peak hold behind
the curve on ACE EQ and Saturator (using `device_response` for the EQ curve when available), and a 3-second scrolling
trace (input, output, gain reduction) with a live transfer-curve dot on ACE Compressor, ACE Expander and Limiter.
Drawing stops while the tab is hidden, and when stopped or on an engine without those tools the panels remain plain.

**16-Pad Drum Rack UI** (`daw/js/drum_rack.js`, `daw/js/devices.js`). When a MIDI track has a drum kit device (`a-fluidsynth`, `hx-sampler`, or a drum rack device) or is a drum track, the Device panel renders a 4×4 MPC-style pad grid mapped to the GM drum range `C1`–`D#2` (MIDI notes 36–51: Kick, Side Stick, Snare, Clap, Elec Snare, Low Tom, Closed Hat, Floor Tom, Pedal Hat, Mid Tom, Open Hat, Mid-Hi Tom, High Tom, Crash, Hi-Tom 2, Ride). Each pad shows its drum name, note label, per-pad Mute (`M`) and Solo (`S`) toggles, and a velocity-sensitive click trigger (higher click = higher velocity, with `.hit` visual flash feedback) that fires `midi_note_preview` on channel 10 over MCP (or mock offline) without marking the session dirty.
Transport: play, stop, locate, loop (the range is set from the view first: `transport_loop_location_samples`; `⌘L` sets the loop range to the selected clip and switches looping on with `transport_loop_toggle` only if it was off) and
record, with the loop range read from the session's markers. `⌘R` renames the selected track inline via `track_rename`. The shortcut help overlay (`?` or the **?** button) is built from one table in `daw/js/shortcuts.js` (`HX.SHORTCUTS`), grouped into Transport, Editing, Views, Browser, Assistant, Session, Piano roll, Automation, Clip envelope, Warp markers, History and Review; `Esc` closes it and restores focus. Its **Keymap preset** selector (`#keymapSel`, backed by `HX.keymaps`, `HX.getKeymap()`, `HX.setKeymap(id)` and persisted in `localStorage` under `hx_keymap`) switches between seven DAW keymaps — Ableton Live (default), Logic-style, PT-style, FL-style, REAPER, Steinberg-style and S1-style — dynamically updating both the overlay table and live keyboard dispatch. The time signature and track colours come from the
saved session file (`POST /api/daw/meta`, `hypnomix/app/daw_meta.py`), since no MCP tool reports them; a colour set
since the last save is remembered by the browser for that session. Tracks are first coloured from one 12-colour
rainbow wheel (`HX.applyRainbowTrackColors`, the same copy in `daw/js/mock.js`, `store.js` and `app.js`): the tracks
step through it in order, returns and plain buses keep their colour, and a group bus wears its first track's colour
(it is not counted, so grouping never shifts the other tracks' colours; one you picked for the bus wins). The colour
menus (`HX.STUDIO_COLORS`) offer the same wheel.

**Plug-in panels and descriptions** (`hypnomix/app/daw_plugins.py`, `POST /api/daw/plugins {}` →
`{what: {pluginId: {what, from}}, meta: {uniqueId: {by, klass, inline, params, presets}}}`). The engine's
`plugin_get_description` gives each control's label, range, flags and menu entries but no unit, default, group or
preset, so the app reads those from the plug-in's own files: an LV2 bundle's Turtle (`lv2:default`, `unit:unit`,
`pg:group`, `rdfs:comment`, `pset:Preset`; matched by port index) and a Lua script's `dsp_params ()` and
`presets ()` tables (matched by place, and only where the name at that place is the script's). `what` is the
1 to 3 word description: `STOCK` (the add-on's own plug-ins), `KNOWN` (one entry per effect, synth and instrument of
the Store's catalogue; a test holds that), then the plug-in's category, a word of its name, its kind; `from` says
which. The page (`live.js`, `devices.js`) shows every control, grouped, with a reset to the declared default and a
Presets menu, and draws the stock EQ's and compressor's curves from their settings. A unit is guessed from a label
only for a plug-in whose files declare nothing. Presets are applied as parameter writes (one undo step), since the
engine has no preset tool; a plug-in's inline display is not shown for the same reason. Tested with made-up bundles
and scripts and by running the page's functions (`tests/test_daw_plugins.py`), and looked at in a browser against
engine 0.2.0 on its silent test backend.

**Group tracks and sidechains on the engine** (`daw/js/groups.js`, `daw/js/sidechain.js`). A group track is what
Live has: on the engine a route group plus its subgroup bus, made together by `group_create` (the tracks'
outputs go to the bus, the bus goes to the master and sits right above its tracks). The view reads `group_list`
with the session and every 3 s: the bus is the group's header in the Arrangement and the Mixer (its fader is the
group fader), its tracks are indented under it (all together right under the bus in their own order, in the view only; the engine's
order is left alone), and **▸ / ▾** on the header folds them away (`group_set folded`,
the route group's hidden flag, so it is saved with the session). **Group…** in the Arrangement's tools (⌘G) asks for
a name and the audio tracks (MIDI-only tracks are excluded; if the engine still refuses a track, a plain sentence is shown and the other tracks are still grouped; every selected track ticked: shift-click a track header, mixer strip or Session column
header for the range from the last plain click, ⌘-click (Ctrl-click on Windows) to add or take away one; `HX.selectClick`
in `daw/js/store.js`; a press on a button, a value, or the Mixer's fader or knobs inside a header or strip keeps the
selection, so shift-dragging a fader stays the fine drag) and makes the group. The dialog works by keyboard: Tab and
Shift+Tab go round the name box, each track's tick box and the buttons (the focus starts on Cancel), Space types a space
in the name and ticks a box, and Enter presses a focused button; Enter in the name box makes the group (in any
dialog, Enter in a one-line text box presses its OK button, never Cancel or a guessed one; `HX.dialog` in `daw/js/util.js`). ⌘G with no engine says groups need the engine.
Group… waits up to 40 s for the engine (`SLOW_MS` in `daw/js/mcp.js`); when that call fails, it asks `group_list`
(waiting up to 15 s) before it tries again, and the new group shows as soon as it is made. If the group is made but reading the session again fails, the view says so ("Grouped as …, but the view could not read
the session again") instead of "Not grouped", and reads it again within a few seconds. A track folded away is never the
selected one: the up and down arrows skip it, M and S do nothing to one, and folding a group that holds the selected
track (from this view or from the engine) selects the group's header instead. **Ungroup** on the header (`group_delete`, named
"Ungroup <group>" for a screen reader)
sends the tracks to the master again and removes the bus. Both ask first: the engine keeps routing, route groups and
plug-ins out of its undo history, so neither is a step of ⌘Z. The **⋯** menu on a group's header and mixer strip (`G.openMenu`) has
checkboxes for the shared `gain`, `relative`, `mute` and `solo` flags (`group_set`; the engine reports them under
`shares` in `group_list`), adds an ungrouped track (`group_add`) and removes a member (`group_remove` with
`confirm: true` only after a confirmation, which says so when it is the last member: the engine then removes the group and its bus); none of these is a step of ⌘Z either. A device that can take a key (`plugin_get_sidechain`:
an ACE Compressor, Expander, any plug-in with sidechain pins) shows **Sidechain: none / <track>** (every other track and bus but the master and its own group's bus, which would feed back): choosing a track
calls `plugin_set_sidechain` (a pre-fader send from that track into the plug-in's key input, and the plug-in's own
Sidechain switch on), **none** removes the send; that choice is an ordinary op, so ⌘Z sends the previous source
again. The Assistant reads `group_list` and `plugin_get_sidechain` at once; every group and sidechain change is a
proposal it asks about. Not done yet: dragging a strip in the Mixer while a group is folded counts only the strips
shown; nested groups are made by the engine but drawn one level deep.

**The Arrangement on the engine** (`daw/js/regions.js`, `daw/js/arrange.js`). Regions come from
`track_get_regions` (place, length, name, mute) and `region_get_info` (gain, and the fades: `fadeInSamples`,
`fadeOutSamples`, `fadeInActive`, `fadeOutActive`, `envelopeActive`; a fade that is switched off is drawn as none).
Waveforms are the engine's peaks (`region_get_peaks`), which the engine builds itself for every region, also for a
session or an import that had no peak files: tiles of 2048 pixels at a power-of-two samples-per-pixel matched to the
zoom, cached by region id + resolution + tile, asked for after the view has rested 140 ms, two requests at a time, each
within the engine's own cap of 40000 [min, max] pairs over all channels (the engine writes its replies in 16 KB
chunks with a Content-Length, so big or overlapping replies arrive whole; each reply is still range-checked and asked
once more when it is not). Each region also gets one coarse pass (48 points a beat) for the clip detail and while
tiles load. `-32002` means the engine is still building that file's peaks (just after an import): the region says
"the engine is building its waveform" and the view asks again, backing off, for up to about two minutes (a tile asks
again after 5 s). Edits are ops on the same path as every other change (`{trackId, param, key, before, after}`), each
one engine undo step:

| edit in the Arrangement | op `param` | engine tool | engine undo name |
|---|---|---|---|
| drag a clip (also onto another track; ⌘ = no snap) | `regionMove` | `region_move_to_sample` (+`trackId`) | move region |
| drag a clip's left / right edge | `regionTrim` | `region_resize_samples` | resize region |
| click (sets the playhead), ⌘E | `regionSplit` | `region_split` | split region |
| ⌘D, or the clip's right-click menu | `regionDuplicate` | `region_copy_to_sample` | copy region |
| ⌘J, or the clip's right-click menu (Assistant toggle moved to ⌥⌘A) | `regionConsolidate` | `region_consolidate` | consolidate |
| ⌘C / ⌘X / ⌘V (or clip right-click menu) | `regionRemove` (cut), `regionPaste` (paste) | `region_remove`, `region_copy_to_sample` (`regionId`, `sample`, `trackId`) | copy / cut / paste clip |
| Clip view **Loop** toggle & repeats (or clip right-click menu) | `regionLoop` | `region_copy_to_sample` (unrolled repeats on live engine) | loop / unloop clip |
| drag a top-corner handle, or Clip view **Fade in / Fade out** (ms) | `regionFades` | `region_set_fades` | set region fades |
| Clip view **↺ Reverse** (`#clipRevBtn`, or `R` in Clip Inspector) | `regionReverse` | `region_reverse` | reverse region (draws `↺` badge in Arrangement) |
| Clip view **Transpose** (`#clipPitch`, −48..+48 st) & **Detune** (`#clipDetune`, −50..+50 ct) | `clipPitch` / `clipDetune` | `region_set_pitch` / `region_set_warp` (when available; mock in Demo) | local/engine undo |
| drag a seam handle, or ⌥⌘F (crossfade, `daw/js/xfade.js`; click it or ⇧⌥⌘F for the shape) | `regionFades` (×2, one undo entry) | `region_set_fades` (`shape_out` / `shape_in`) | set region fades (×2) |
| drag the gain line (4 px a dB, shift = fine) | `clipGain` | `region_set_gain_db` (sent once, on release) | set region gain |
| Clip view: click, drag, Delete, arrows, Reset on the gain envelope | `regionEnvelope` | `region_set_envelope` (sent once, on release) | set region envelope |
| Clip view **Normalize…** or clip right-click menu (−20 to 0 dBFS, default −1.0) | `regionNormalize` | `region_normalize` (`regionId`, `targetDb`) | normalize region |
| 0, or the clip's right-click menu | `regionMute` | `region_mute` | mute / unmute region |
| Delete / Backspace, or the clip's right-click menu | `regionRemove` | `region_remove` | remove region |
| drop files, or **Import…** | `regionImport` | `session_import_audio` | insert file |
| Clip view: drag / add / delete warp handle | `regionWarp` | `region_set_warp` (sent once, on release) | warp region |
| Clip view: **Clear warp** | `regionClearWarp` | `region_clear_warp` | clear region warp |

**Arrangement Time Editing** (`daw/js/time_ops.js`, `HX.timeOps`). Exposed via the Arrangement toolbar's **Time…** menu (`#timeBtn`) and Live 12 shortcuts (`⌘I` Insert Silence, `⇧⌘D` Duplicate Time, `⇧⌘Backspace`/`⇧⌘Delete` Delete Time, `⇧⌘X` Cut Time, `⇧⌘V` Paste Time). Operates on the active loop range (or the selected clip's span; Paste Time falls back to the playhead if no range is active), splitting clips at range boundaries and ripple-shifting downstream clips across all non-master tracks as a single reversible undo step (`timeTracks` op via `HX.commit`). On a connected HypnoDAW engine, Cut Time requires `region_mute` (refusing cleanly without parking anything audible when unavailable), stages holding regions prefixed with `"⧗hx-hold:"` plus the source region id with a session-level `holdingRegions` record, excludes them from session length, export/render ranges, and cross-DAW exports, and deletes unreferenced holding regions on session open, before `session_save`, and when the time clipboard is cleared or replaced.

Arrangement also supports Locators/Markers (`locators.js`: Set, Prev/Next jump, rename, drag, delete on the ruler).

**Warp marker handles** (`daw/js/warp.js`, with minimal hooks in `devices.js` and `arrange.js`). For the selected audio clip, the Clip view reads `region_get_warp` and draws each anchor as a draggable handle in a strip along the top of the waveform (plus thin marker lines on the clip in the Arrangement). The strip is the only part of the waveform the warp overlay takes the pointer on, so the gain envelope (`js/envelope.js`, mounted first; the warp stage then takes the canvas's place inside the envelope's column) keeps clicks and drags on the waveform below it. Snapping is off by default and only snaps to the grid when holding `Shift` (never quantise-all); dragging displays the ms delta and refuses crossing neighbours or leaving the clip. A double-click in the strip adds an anchor (its `source_time` keeps the offset the audio plays at there; on an unwarped clip it is the region's own offset in its file, `startSamples` from `take_list`, read just before the add, so a trimmed or split clip does not jump; when that cannot be read the add is refused); with the strip focused (Tab), `A` adds one at the playhead; ←/→ move the focused anchor 10 ms (Alt: 1 ms, one undo step a press), `Delete`/`Backspace` removes it, and **Clear warp** calls `region_clear_warp`. Every gesture commits once on release as one engine undo step.

Undo and redo of these run `session_undo` / `session_redo` one step at a time and check each step's name; when the
engine's last step is not this edit (the Assistant or another client changed the session), it is put back and
nothing is undone. The engine keeps 200 undo steps. After each edit, undo or redo the view reads the touched tracks
again from the engine: places, lengths, gains and fades (`region_get_info`), so what is drawn is what the engine has;
a clip-gain edit reads its region's gain back the same way. Other ops (faders, pans, mutes, solos, sends, colours,
plug-ins) go through the mixer's path (`daw/js/live.js`): sent while you drag, re-sending their before / after value
on undo and redo, and read back with `track_get_info` a moment later. Edits, undos and redos reach the engine one
after another, so an undo never overtakes the edit it undoes, and an op the engine refuses is taken out of the view's
history (it is not in the engine's either). With the demo song the same ops apply locally.

**Export Audio dialog** (`daw/js/export_dialog.js`, `HX.exportDialog`). Triggered by **Export…** (`#btnExport`) in the top bar or `⇧⌘R` (`Mod+Shift+R`). Configures Rendered Track (`Master`, `All Individual Tracks`, `Selected Tracks`), Render Start/Length (defaults to the active loop range or full song), Sample Rate (`44100`, `48000`, `96000`), Bit Depth (`16`, `24`, `32`), Dither (`None`, `Triangular`, `Shaped`), Normalize toggle, Format (`WAV`, `FLAC`, `MP3`), and output folder/name. Wires `Master` to `session_export_mix` and `All`/`Selected` tracks to `stems_export` on a live engine (stems go out as WAV files named `<name>_<track>.wav`; the dialog sends only the keys in that tool's strict schema: `tracks`, `folder`, `name_pattern`, `sample_rate`, `bit_depth`, `dither`), passing the chosen range as `start_samples`/`end_samples` so only that range is rendered. FLAC and MP3 stems (engine 0.5.0): `POST /api/daw/export-prepare` gives the stems a hidden folder of their own (`stems_folder`, `.stems-…` inside the chosen folder), the engine writes WAV stems there, and `POST /api/daw/export-finalize` encodes each with ffmpeg (FLAC at the chosen bit depth, MP3 320 kbit/s) into the chosen folder and removes the hidden one; it refuses files outside such a folder. **All Individual Tracks** leaves out a MIDI track with no instrument (nothing to render) instead of failing the job: the engine lists it in `stems_export`/`export_status` `skipped` (`trackName`, `reason`), and the summary says *Left out: <track> (no instrument)*; only when every track is left out does the export fail, saying so. The dialog shows live `export_status` progress, or a mock export summary in Demo mode. Supports Escape-to-close and Tab focus trapping.

**Save As, snapshots and undo history** (`daw/js/snapshots.js`, `daw/js/history.js`, `daw/js/browser.js`,
`daw/js/assistant.js`, `daw/js/app.js`). **Save As…** (`#btnSaveAs`, `⇧⌘S`) asks for a snapshot name and calls
`session_save {snapshotName, switchToSnapshot: false}` (handled in `daw.py` without clearing the current session's
dirty flag; a name with `/`, `\` or `:`, or the open snapshot's own name, is refused in the page, and the name of another snapshot asks Replace / Cancel first, since the engine writes over it). The browser's **Snapshots** place lists snapshots from `session_list_snapshots` with the current one
marked; **New snapshot** calls `session_quick_snapshot {switchToSnapshot: false}`, and switching to another snapshot
opens it through `POST /api/daw/open` via `HX.guardedPost`, respecting the unsaved save contract (Save / Don't save /
Cancel, and 409 `"unsaved"`). The right-hand dock's **History** tab lists `S.future` and `S.history` newest at the top;
clicking or pressing Enter (with ↑ / ↓ keyboard navigation) runs the required number of `HX.undo()` / `HX.redo()` steps
in order and stops with a message on the first failure. The count is taken from where the step is when the jump starts, and
a second click or Enter while a jump is still going is ignored, so a double click never undoes twice as far.

**Session templates and Collect All and Save** (`daw/js/templates.js`, `hypnomix/project/collect_all.py`, `POST /api/daw/collect-all`).
**Templates…** (`#btnTemplates`) opens the **New from Template…** modal with five built-in starters (`Empty`, `Band`,
`Vocal + Beat`, `Electronic`, `Podcast`) and **Save as Default Template** (persisted in `localStorage` under
`hx_default_template`). **Collect All** (`#btnCollectAll`) calls `POST /api/daw/collect-all` when live (returning a mock
summary in Demo mode), which invokes `collect_all_and_save(session_dir)` to copy external audio and `.sf2`/`.sfz` files
into `session_dir/externals/` without overwriting existing files that have different hashes, repoint relative XML paths and the SoundFont URIs inside LV2 `plugins/<id>/<state-dir>/state.ttl` files,
and return `{copied, already_local, missing}`.

**Zoom and track heights** (`daw/js/trackview.js`, used by `arrange.js`). The sums live in `trackview.js` so they
can be tested without a page: a track is 24 to 240 px tall (60 by default), and a header shows what fits its row
(`tier`: from 60 px the name, the line under it and the volume / pan row; from 44 px the name and volume / pan; below
that the name and its buttons), so a header never overflows its row. The lower edge of a header is a separator: drag
it (⌥-drag: every track), double-click it for the default, or focus it and use ↑ ↓ (⇧ = 2 px), Home, End, Enter. The
tools have **Zoom − + Fit** and **Height − +** with tooltips; keys `+` `−` `Z` and `⌥+` `⌥−`. A wheel turn with ctrl
or ⌘ (a trackpad pinch arrives as ctrl + wheel) zooms in time at the pointer, a WebKit pinch (`gesturechange`, the
app's own window) does the same, ⌥ + wheel changes every track's height, shift or a sideways turn moves in time.
Heights are kept per session name in the browser's `localStorage` (`hx.track.heights`), never on the engine.

**Automation lanes and the tempo track** (`daw/js/automation.js`, with small hooks in `arrange.js` and
`regions.js`). On an engine that lists `automation_list`, a track header's **A** button opens a chooser of the route's
automatable controls (`automation_list`: fader, trim, pan, width, mute, sends, plug-in parameters); each ticked one is a
lane under the track (and under its take lanes), its points read with `automation_get` (seconds, natural units). Which
lanes show is remembered per session in this browser. Every gesture is ONE engine call and ONE engine undo step on the
shared op path: dragging a point writes the stretch from the point before it to the point after it again
(`automation_write`, `replace-range` from a hair before the first to a hair after the last, `guard: false`, so the
outer points are written again as read: the engine reports values to 0.001 dB, and a guard point beside a point read
that way would be a jump it refuses; level controls with `curve: s_curve`), a double-click adds one point on the line
as it is (nothing heard changes), ⌥-click or Delete removes a point (a level point by writing its neighbours again as
one S-curve, any other with `automation_clear`), and the lane's mode menu (Off, Read, Touch, Latch, Write; Read is the engine's `play`) is `automation_set_state` (not an engine undo step, as
in the editor: its undo sets the old state again). Undo and redo go through `session_undo` / `session_redo`, checked
against the engine's step names (*write automation*, *clear automation*), and the lane is read back after each. On a
focused lane header the keys are ← → (pick a point), ↑ ↓ (move it 0.5 dB, ⇧ 0.1 dB), A or + (add at the playhead),
Delete (remove) and P (play / off). Level lanes keep to the smooth-automation rules while dragging (no point more than
3 dB, a trim 4 dB, from the lane's original line, which the page reads from the app, `POST /api/daw/original
{track_id, control}` → `{points}` or `{value}`, so a second drag of 3 dB stops where the first left it; the steepest
point under 7 dB/s; the first and last points keep their value; a lane that is Off is heard at the control's value, so
a write or Play on it is checked with its points as a whole first), and the app's engine
connection checks the same rules (`engineer/automation_rules.py`) and the bus rule before the call is sent (under any
name the engine takes for the tool, `automation_write`, `automation/write` or `automation.write`, and the fader's
aliases; a bus that feeds the bus is read in turn and judged by what it carries, not by its name); a refusal
puts the lane back and shows the sentence. The bus rule covers plug-in lanes too: on a bus, a group's bus or the master
the page asks the app what it carries (`POST /api/daw/carries {track_id}` → `{trackName, others, level, plugin}`, the
two refusals in the app's words, "" when allowed) and refuses a level or plug-in write there before sending it (a
drag does not start); clearing a point is still allowed. The draggable points of a level lane are where its line turns or is flat; the
S-curve's own points are drawn, not dragged. The **Tempo** button shows `tempo_get_map` as a row at the top: each
tempo point, a ramp drawn as a slope to its end tempo (even in beats, so a curve in time), labelled. The bar grid,
the bar ruler, snapping and the bar / beat readout go through the same map (`daw/js/tempogrid.js` over `HX.timemap`,
read at load, after the Assistant's changes and when the first tempo changes): a tempo change moves the bars after it
and a ramp spaces them as it goes, while clips and automation stay on the time axis; with no engine map the grid is the
session's tempo and meter (`tests/test_daw_tempogrid.py`). With the
mock session the first vocal track has a fader lane with one ride. Tested with stand-ins (`tests/test_daw_automation.py`)
and in a browser against a development build of the engine on its silent test backend.

**Automation shapes & LFO / Envelope Follower modulator** (`daw/js/auto_shapes_lfo.js`, wired into `automation.js` and
`devices.js`). `HX.autoShapes.generate(shape, startBeat, endBeat, minVal, maxVal, cycles)` generates breakpoint curves
for `sine`, `triangle`, `saw_up`, `saw_down`, `square`, `ramp_up`, `ramp_down`, and `s_curve`; the lane header's
**Shape…** picker inserts the chosen curve over the active loop or selection range in one reversible undo step
(`automation_write` on the live engine, local commit in Demo mode). `HX.lfo` provides a pure LFO and Envelope-Follower
evaluator (`rateHz`/`syncRate`, `shape`, `depth`, `offset`, `phase`, `targetParam`) and powers the **+ LFO** modulator
card in the Device panel with a Map-to-parameter selector and live animated waveform preview (`tests/test_daw_auto_shapes_lfo.py`).

**Live warp in the clip detail** (`daw/js/warpctl.js`, with small hooks in `devices.js`, `regions.js` and `live.js`).
On an engine that lists `region_set_follow_tempo` (and with the mock session, as a local change) an audio clip's detail
adds three rows: **Warp** (not warped, heard as it plays, follows the tempo, rendered into files, from the region
listing's `warped` / `warpEngine` / `followTempo` and `region_get_warp`), a **Follow tempo** button (a real button with
`aria-pressed`, so Tab and Space reach it; `region_set_follow_tempo {region_id, on}`, engine undo step *follow tempo* /
*stop following tempo*) and a **Mode** select with Live's six names, each played by one engine mode: Beats = crisp,
Tones = mixed, Texture / Complex / Complex Pro = smooth, Re-Pitch = repitch (engine 1.1.0: varispeed, the pitch follows
the speed) (`region_set_warp_mode`, step *warp mode*; enabled for a region with a live warp or that follows the tempo).
It is the only warp-mode control (the clip box's old second select is gone). The Live name is kept in
`clip.abletonWarpMode` and `clip.warpMode` is only ever the engine's mode; a name with the same engine mode
(Texture -> Complex) changes only the label, with no engine step, so undo never takes back an unrelated step. Both are heard at once (the engine stretches while it plays).
A region whose warp is rendered into files is not switched here (the engine would make it two undo steps): the button
says to ask the Assistant. After each change the page reads `region_get_warp` back; the live refresh compares
`warpEngine` and `followTempo` too, so a change made elsewhere shows up. Tested with stand-ins
(`tests/test_daw_warpctl.py`) and in a browser against a development build of the engine.

**On-Clip Warp Markers UI & Warp Modes** (`daw/js/warp_ui.js`, extending `HX.warp` with hooks in `devices.js` and `arrange.js`).
In the Clip Inspector for audio clips, adds a **Live Warp** toggle, **+ Marker**, Complex Pro's `Formants %` and `Envelope` (shown when the Mode is Complex Pro), and a yellow warp marker model (`clip.warpMarkers = [{ sourceBeat, targetBeat }]`) with `addMarker`, `moveMarker`, and `removeMarker` clamped monotonically so markers never cross. Every edit commits as a single reversible undo step via `HX.commit`: markers and the toggle send `region_set_warp {region_id, mode, anchors}` (the engine mode of the clip's Live name; `source_time` is seconds into the ORIGINAL file, the region's offset in it from `HX.warp.sourceOffset` added; no markers = an unmoved anchor at each end), turning warp off sends `region_clear_warp`, and the warp state is read back after each step (local mock in Demo mode). The mode is picked in the warp rows (`warpctl.js`); Formants and Envelope are kept with the clip but not sent (the engine has no such setting; Complex Pro plays with its smooth mode). Warped audio clips draw yellow warp marker flags on the Arrangement canvas (`HX.warp.drawArrangeFlags`). Tested in `tests/test_daw_warp_ui.py`.

**Batch D controls** (`daw/js/batchd.js`, with small hooks in `app.js`, `arrange.js`, `devices.js`, `live.js` and `daw.py`).
Each control shows only when the engine's `tools/list` has its tool (the mock session shows them all). Transport:
`transport_set_click {enabled, gain_db -40..+6, record_only, emphasis}` (the engine keeps these only while it runs, so
the app writes them to `.hypnomix-click.json` in the session's folder after each successful call and sends them again
when its engine starts on a session, an Open or a restart) and `transport_set_count_in {bars 0|1|2|4}` (saved in the
session file: read back from `transport_get_state`, never re-sent). MIDI clip detail: key buttons call
`midi_note_preview` once per click; Add note is a history op that calls `midi_note_edit {regionId, add:[...]}` (undone
with the engine's own step *edit midi notes*, so ⌘Z takes it back) and previews once. Audio regions: `region_reverse` and `region_slip` (history ops with engine undo steps *reverse region*
and *slip region*), from the region right-click menu and from Reverse / Slip rows in the clip detail (Tab reaches them).
Slip takes beats with positive = later; the engine adds `delta_samples` to the region's start in its source (a positive
delta plays the audio earlier), so the view sends the negative. The metronome button stays on every engine: with
`transport_set_click` it switches the engine's click (the page's own blip is silent), without it the page's own click.
Templates (engine panel): `session_save_template`, `session_list_templates` and New from template, which passes
`template` to `POST /api/daw/new` (`--new --template NAME`). Tested with stand-ins (`tests/test_daw_batchd.py`).

**Sync Bar (Ableton Link & MIDI Clock UI)** (`daw/js/sync.js`, with mock support in `mock.js` and hooks in `index.html`, `app.js`, and `transport.js`).
Each control shows only when the engine's `tools/list` includes its tool (or in Demo mode via `HX.mockSyncTools`):
- Transport bar: **Link** toggle (`#btnLink`, showing `Link` or `Link (N)` peer count) and **Start/Stop Sync** toggle (`#btnLinkStartStop`, default off), wired to `link_set_enabled`, `link_set_start_stop_sync`, `link_get_state`, and `link_set_tempo` (also called when changing BPM while Link is enabled).
- **MIDI Clock & Sync** popover (`#btnSyncOpts`): **Send MIDI Clock** toggle + output port picker (`midi_clock_send`) and **Sync Source** selector (`Internal`, `MIDI Clock`, `Ableton Link`) + input port picker (`transport_set_sync_source`).
Hidden cleanly when connected to an engine without `link_get_state` / `transport_set_sync_source` / `midi_clock_send`. Tested with stand-ins (`tests/test_daw_sync_ui.py`).

**Takes and comping** (`daw/js/takes.js`, with small hooks in `arrange.js`, `store.js` and `regions.js`). On the
engine a track's takes are its playlists named `<track>.take N` (`take_list`); the track plays its comp, its active
playlist. A recording pass lands on the comp and also goes into a new take (the engine's session option
`hx-record-takes`, on by default); `playlist_new` makes an empty take (or one copied from the comp with
`copy_active`). A track with takes gets a **T** button on its header: it shows one lane per take under the track,
drawn from the engine's peaks like any region, with the stretches the comp plays from that take lit (a comp region
that plays the take's file at the take's alignment). Dragging across a take lane (snapped; ⌘ = no snap) comps that
range: op `takeComp` → `comp_range {track_id, take, start_sample, end_sample, xfade_ms: 10}`, ONE engine undo step
("comp range", undone and redone with `session_undo` / `session_redo` like the region edits). The take plays alone
from start + 5 ms to end − 5 ms, the comp is untouched outside start − 5 ms .. end + 5 ms, and each join is a 10 ms
crossfade centred on it; comp regions inside the range are removed, those across a join trimmed (or split). The view
then reads the track's regions and takes again. The comp's pieces are ordinary regions playing the take's own file,
so fixes stay clip edits on the comp and the takes are never changed. With the mock session the first vocal track
gets three invented takes and the comp is done locally (undo puts the clips back). The Assistant reads takes at once
(`playlist_list`, `take_list`); `comp_range`, `playlist_new` and `playlist_select` are proposals ("Vocals · comp
10–14 s: take 1, 10 ms crossfades (one undo step)"). **By keyboard** each take's header is a group named "Take 2 of
Vocals" (", in the comp" when the comp plays from it) with a **Comp** button: it asks for the bars (from the loop range,
or four bars from the playhead when there is none) in a dialog and makes the same comp as a drag, one undo step. A drag
that is under way when the session is read again (a group made, an engine restart) is dropped quietly. After the T
button, a fold button or any redraw of the track headers, the control that had the focus has it again (found by its
track and its kind, not its name, which changes with its state); a track folded away hands it to its group's header.

**The Browser's sounds and Places: one list** (`hypnomix/app/daw_sounds.py`, `js/browser.js`). Sounds, Drums, Clips, Samples and every Place are one list from the app, `POST /api/daw/sounds/list`, and every row is the same kind of thing: an `id`, a name, a kind (loop / oneshot / kit), and for a file its length and sample rate. A row never carries a path. Sources: **built in** (synthesised by the app's own code on request: three kits of ten hits, nine drum patterns per kit, six note loops in A minor, six fills and transitions; a loop is rendered at the session's tempo and written at its sample rate, so it is exactly its bars long); **packs** (those that come with the app in `hypnomix/app/sounds/<pack>/`, today *Starter Hip Hop Drums*, and added ones in `<HypnoMix home>/sounds/packs/<pack>/`, each with a `pack.json` of `name`, `licence`, `credit`, `url`); **Places**: *This Project* (one root: the open session's own audio folder, `interchange/<name>/audiofiles`, else the session folder), *User Library* (`<HypnoMix home>/sounds/user/`), up to 12 folders the person added (`POST /api/daw/places` with `{action: "add", path, name?}` or `{action: "remove", id}`, kept in `daw.json`), and *Other Apps* (the sample folders of other music programs, listed only after the person presses **List them**, kept in `sounds/settings.json`; `HYPNOMIX_SOUNDS_OTHER` replaces the folder list). Every route that reads a file is a POST that needs the page's token; there is no GET that lists or streams files. A walk stops at 3,000 files, 6 levels and 20,000 entries looked at per folder, follows no link and skips hidden names; an id reaches only an audio file inside a listed folder (`..`, absolute paths, links out and other file types are refused). **One preview path:** `/api/daw/sounds/preview` answers a 16-bit WAV of at most 8 seconds, never above -6 dBFS, which the page plays once through Web Audio at 0.7 (about -9 dBFS); ■, `Esc` or starting the transport stops it. **One gesture table:** click selects; ▶ or `Space` previews; double-click puts the sound on a new track at the playhead; `Enter` puts it on the selected audio track at the playhead; a drag puts it where it is dropped (a lane, or below the tracks for a new track). All three go through `/api/daw/sounds/place` (a built-in sound is rendered into the upload folder, tidied after a day like dropped files; a file's path is handed over, or a copy stretched with `rubberband` when its name says a tempo other than the session's, between half and double, up to 2 minutes long) and then `session_import_audio`, one undo step; a drag carries only the row's id, and only an id the app listed is used. The list also carries the names of the plug-in bundles in the computer's plug-in folders (`HYPNOMIX_PLUGIN_FOLDERS` replaces them; nothing is opened): those the engine does not offer are shown greyed under Plug-ins. **A kit as an instrument:** `/api/daw/sounds/kit` writes a built-in kit as a SoundFont file (`<HypnoMix home>/sounds/kits/`, under 1 MB, General MIDI drum keys, as bank 128 and bank 0 so any channel plays it) for the engine's own soundfont player. The page offers it only when the engine lists `instrument_set` and `sf2_load` (and `track_add_midi` for a new drum track): then a project imported from another program gets the Clean Kit on its silent MIDI tracks named like drums, a silent MIDI track's "no instrument" line becomes a button, and a double-click on a kit makes a drum track. Engine 0.2.0 has none of these tools, so with it a MIDI track stays silent and says so.

**Import.** A page cannot see a dropped file's path, so a drop sends the file to the app first:
`POST /api/daw/upload?name=F` (the raw bytes, the page's token; audio types only, up to 4 GB) saves it in
`daw-uploads/<random>/F` in the app's work folder (`~/Documents/Hypnomix`, or `HYPNOMIX_APP_HOME`; `HYPNOMIX_DAW_UPLOADS`
names another folder). Only the app's own random folders there that are older than a day are removed, whatever else
the folder holds. Then the page calls `session_import_audio` on that path: onto the track it was dropped on
(`mode:"to_track"`) or as new tracks, at the drop point. **Import…** takes typed or pasted absolute paths. The app
gives `session_import_audio` up to 10 minutes (the engine copies the files before it answers). An import's undo
removes its regions; new tracks stay (the DAW does not undo track creation).

**UI size and Studio zoom.** Both the main HypnoMix app (`hypnomix/app/ui.py`, Preferences `#pf-scale`) and HypnoDAW (`hypnomix/app/daw/`) share `localStorage` keys (`hx.uiZoom` = `100` default for `--ui-scale: 1.5`, adjustable in 10% steps from `70%` to `130%` -> `1.05`–`1.95` via the **Zoom** toolbar popover or Preferences, alongside legacy `hx_ui_scale` presets such as **Comfortable** and **Compact**) that set `data-scale` and `--ui-scale` on `<html>` before first paint, scaling font sizes, icons, and button padding/min-heights without changing track height (`--tr-h`) or timeline zoom. The `⌘+`, `⌘−` and `⌘0` UI size shortcuts were removed, and small labels never go below a readable `10.5px` minimum.

**Record mode in the DAW.** The **Record** view (⌘5, `daw/js/record.js`, `daw/css/record.css`) is for tracking a band or live show: **Set up from inputs** lists the hardware inputs (`io_list_hardware {direction: "input"}`) and makes one track per ticked input (`tracks_from_inputs {ports}`), then arms the new tracks in one undo step; each track has arm, monitoring (`track_set_monitoring {track_id, mode}`: In / Auto / Off = `input` / `auto` / `disk`, the Mixer's words, read back from `track_get_info`'s `monitoring`) and **Check level**, which applies the `hypnomix soundcheck` thresholds to the track's meter. A big clock (Bars:Beats or Min:Sec, S / M / L and corner resize) shows a record timer and the free disk time from `/api/diskcare/state` (24-bit WAV across the armed tracks). The meter bridge shows every armed track with peak hold and a CLIP light that stays on until clicked. **Play the recording through the inputs' strips** saves the armed tracks' monitoring modes, sets them to Off (`disk`), plays from the start (refused while Record is on, so it never records over the take), and restores the modes when switched off. Stopping after a recording offers **Scan this take?**, which hands over to the Review view's own scan (`HX.runScan`: it asks "Save and scan?" before `POST /api/dawreview/scan`). In the demo song `daw/js/mock.js` (`HX.mockTools`) answers the three tools; with an engine connected the page calls only the engine, and an engine without them says so (the demo's inputs and tracks never appear in a real session). **Recording format** (engine 0.5.0+): Settings → Record's **Record File Type** (WAV, AIFF, FLAC), **Bit Depth** (16, 24, 32-bit float) and **Create Fades** reach the engine through `session_set_record_format {file_type, bit_depth, create_fades}` when a session opens and whenever they change (`POST /api/daw/audio` answers with `record_format`); FLAC has no 32-bit float, so 32-bit float records 24-bit FLAC and says so. It is a preference, so it never marks the session unsaved. When the engine offers `session_set_record_format`, the Record tab's note states the configured Settings format (`record_warp_launch`, WAV, AIFF or FLAC), for example *Takes are recorded as 24-bit FLAC, with short fades at the clip edges*; an older engine shows *need HypnoDAW engine 0.5.0* instead.

**Review in the DAW.** Connected to the engine, the **Review** view (⌘4) runs the real HypnoMix first-pass loop on the session
the engine has open (`hypnomix/app/dawreview.py`; the demo song keeps its scripted findings):

| step | what happens |
|---|---|
| **Scan** (asks first) | saves the session (`session_save`) when it has unsaved changes (the request must say `"save": true`, which the view sends only after you click **Save and scan**; without it the route answers 409 `unsaved` and does nothing; a session with nothing unsaved is not saved again), bounces the mix into the scan folder (`session_export_mix`, asking for `bit_depth: 32` when the engine's tool schema offers it; progress from `export_status`), logs the mix length and render time (`mix 3:58, rendered in 41 s`) and levels, warns in the job log and Review view when the mix goes over 0 dBTP or has runs of full-scale samples (a 32-bit float bounce is measured unclipped and the warning says so; a fixed-point one is a clipped copy, and then true-peak findings are marked as measured on a clipped file), asks the engine which plug-ins it loaded switched off (`plugin_blocklist` and `plugin_scan_status`, plus each track's `missingPlugins`: the stand-ins the engine keeps for a plug-in it left out of the session, blocklisted or not installed, which are not in `plugins`; kept only if they sit on a track that is heard, a bus or the master; an engine without `missingPlugins` (0.6.1) cannot show a blocklisted plug-in it left out, so the report then says how many its blocklist holds and that any of them used here did nothing) and says in the job log and in a banner above the findings which did nothing in the bounce (`render_warnings`: "2 plug-ins did nothing in this render (loaded switched off): ACE EQ on Vocal Bus (it froze the audio earlier), ACE Compressor on Master (it crashed HypnoDAW when it was loaded before)."; an engine that cannot be asked gives "Could not check whether any plug-in loaded switched off in this render" instead, never silence; a sampler whose filter is Off while its cutoff is automated is named too, since the cutoff then does nothing). The measure render route, the Assistant's measure tool and a wet stem import do the same check (the import adds a Warnings list to its report; it waits for the headless engine it starts as long as that engine is running, up to 5 minutes with a "still starting" line in the log after the first minute, instead of falling back to the offline renderer after 60 s on a busy computer), and the Release Gate takes the list as optional context (`stubbed_plugins`: one extra note, the verdict unchanged) which the Remix self-check passes on when the engine is running, then runs `hypnomix scan SESSION.ardour --mix "<scan>/mix (engine bounce).wav"` through the app's job runner, with its progress in the view. The scan folder is `~/Documents/Hypnomix/scan/<snapshot> (DAW)` |
| the findings | the real `findings.json` as master and detail: each with its track, where it is, what Apply does with it, and its evidence (the short-term level of its track, from the scan's render or the recording it names, and of the bounced mix, with the spot shaded). Selecting one moves the playhead to it (`transport_locate_sample`) and selects its track; the findings are also marked on the Arrangement |
| **Approve** / **Skip** / **Change** | saved at once in the scan's `decisions.json`, the same as `hypnomix fix --decide` and the Songs review (clicking the same one again clears it). **Change** takes a note: saved as a change request, or (for a fix Apply writes) **Approve with this note**, where settings such as `fade-ms=20` or `amount=0.3` tune the fix. Tuning cannot be approved here yet (it is not written into a HypnoDAW session). A key question is approved only with its answer: choosing a note or scale saves it as the note of an approval (`/api/dawreview/decide` and `decide_batch` refuse an approval of a question with no answer); Apply writes nothing for it |
| **Apply** (asks first) | `hypnomix fix SCAN --approved --out "<snapshot> (HypnoMix).ardour"`: ONE new snapshot in the session folder (numbered when that name exists; the open snapshot is never written). It writes region fades, cuts, spike dips, mixer moves, ACE Compressor settings and masking cuts on a free ACE EQ band; repaired recordings (de-ess, breaths) are made as new files beside the originals; the rest stays by hand, as the detail says. Then **Open snapshot** restarts the engine on the new snapshot (the supervisor's `open`) and the view reads it again; nothing opens without that click. When fixes were applied live first, the new snapshot gets its own scan folder with the review carried over (`_carry_live_review_to_snapshot` in `dawreview.py`: `live-applied.json`, `decisions.json`, `ab_tracks.json`, `scan.json`, and `findings.json` / `daw-session.json` pointing at the new snapshot), so after opening it a live fix's strength can still be moved or undone |
| **Piano roll** | real MIDI clips load their notes from `midi_note_list` (`regions.js`, keeping `noteId` and `channel`) and draw in the Arrangement and in the bottom Clip tab (`pianoroll.js`, `midi_tools.js`). Click-drag moves, right-edge drag resizes, empty-grid drag draws (a plain click only clears the selection), `↑`/`↓` transposes (`⇧` = octave), `Delete`/`Backspace` removes, `⌘D` duplicates, `⌘U` (or the **Quantise** button) quantises selected notes (or all notes if none selected) to the active grid in one reversible `midi_note_edit` batch with a toast, and `B` (or the pencil **Draw** button in the top bar / Piano roll) toggles **Draw mode** (single-click/drag draws notes directly in the Piano roll and draws points smoothly in automation lanes; `B` remains A/B in Review view), velocity is shown as note shade with a readout and vertical `⌥`-drag or step buttons. Includes Scale mode (7 modes + pentatonic, blues, harmonic minor, chromatic; defaults from song card Key/Scale), out-of-scale row shading, Fold-to-scale, scale pitch snap, and a Tools menu (Strum, Velocity Ramp/Randomise, gentle Humanize Timing that never quantises, Scale Chords, Transpose in Scale, Euclidean Rhythm (first pulse on the downbeat) and Scale Seed generators; Fold, key and scale changes keep the middle pitch in view via `relayoutRows`). A tool shows only when the engine has the note tools it needs. Chop, Arpeggiate, and replacing selected notes with generators are hidden for now because they replace notes, which the engine cannot yet do in one undo step. Snapping follows the page grid and is bypassed with `⌘` (or `⌥` while resizing or drawing), with no auto-quantise: a multi-note drag snaps the grabbed note and moves the rest by the same amount; the import payload is the engine's `midi.midi_events` format (`bar`, `b`, `l` in beats, `channel`); the piano roll's keys are taken in the capture phase and stopped, so Delete never also deletes the region and the arrows never also pick another track. On mount, a real clip reads `track_get_mpe` once (no polling); when MPE is on, the toolbar shows an **MPE** badge with the zone tooltip, drawn and duplicated notes take a free member channel (never the global channel, falling back to the earliest-ending member channel with a toast if all are busy), existing notes keep their channel on every edit, and `commitGesture` asks with `HX.confirm` before any edit that changes a note's channel. Each gesture or tool is one engine undo step (`midi_note_edit` for edits/deletes, `midi_note_import_json_into_region` for draws/duplicates/generators; mixed add+edit gestures are refused in one sentence until the engine supports `add` on `midi_note_edit`) **Expression lanes** (engine 0.5.0): on a real clip, drawing in a note's Pitch bend, Slide or Pressure lane writes the engine's MIDI controllers on the note's channel over the note's span (`midi_cc_write` with `mode: replace-range`; bend in semitones of the track's MPE bend range, 48 when MPE is off, Slide = CC 74, Pressure = channel pressure), one undo step (*edit midi controller*), and the lanes are read back with the notes (`midi_cc_list`), so they survive save and reopen; the Velocity lane stays the note's own velocity. **Whole-clip Dup** (`⌘D` with nothing selected): makes the MIDI region one clip longer (`region_resize_samples`, which engine 0.5.0 allows past a MIDI region's content) and then adds the copied notes in the new half (`midi_note_import_json_into_region`), as one *Duplicate clip* commit; the copies keep their channels and carry deep copies of their expression lanes (pitch bend, slide, pressure), written with one `midi_cc_write` per copied lane as extra `midiExpr` ops in the same commit, so the app's history has one step (the engine records one *edit midi controller* undo step per lane, which `HX.engineUndo` walks back in one go). Duplicating selected notes (`duplicateSelected`) does the same, and the lanes follow a note that moves to another MPE member channel. Also includes `midi_ops.js` (Legato, Invert, Reverse, Double/Half Time, Groove/Swing templates with amount 0–100%). |

Also supports Capture MIDI & Computer MIDI Keyboard (`capture_midi.js`: M toggles computer keyboard, Z/X octave, C/V velocity, Capture inserts recent notes as a new engine region via `midi_note_import_json_to_new_region_samples`; undo takes both of the engine's steps, `import midi json` and `add midi region`). Also includes `pr_mpe_multi.js` (per-note Velocity Range, MPE Slide/Pressure/Pitch-Bend lanes, and Multi-Clip ghost overlay). |
| **A/B** | where `hypnomix ab` can build a pair for a HypnoDAW session: repaired recordings and tuning (**Build A/B**, then A and B, level-matched). Clip and mixer fixes (fades, cuts, spike dips, fader / pan / mute): **Build A/B session** runs `hypnomix abset SCAN --out "<snapshot> (A-B).ardour"` (`workflow/abset_ardour.py`: one new snapshot, each clip fix as another playlist of its track named `<playlist>.B <id>`, each mixer move as A/B values, `match_db` from a rough mix without plug-ins around the spot, muted tracks left out so a mute or unmute fix is matched too; mixer A/B fader values are the fader alone, without the track's trim; `ab_ardour.json` in the scan keeps every snapshot built from it, so a numbered rebuild leaves the earlier one reviewable; the snapshot is written to a hidden name, checked, and only then put in place, never over a file or through a link). **Open A/B session** (asks first) restarts the engine on it; the view then still reviews the original's scan. **A** / **B** (or `B`) switch the finding over MCP while it plays (`ab_use_playlist`, or `track_set_fader_db` / `track_set_pan` / `track_set_mute`), the louder side turned down on the master fader by `match_db` (at most 12 dB: a fix that silences or brings in most of what plays at the spot keeps its measured difference as `level_db`, with `match_capped`, and the note under A and B shows that difference and the 12 dB it is turned down by) and put back when you move on, before a Save or a scan, when you leave Review and when the page closes (kept-alive calls, nothing waits for them). The switches run one after another, so fast presses never overlap; the master's level to come back to is read from the engine (`track_get_info`) when a flip starts from A, never from the view's own copy; a switch that fails half-way puts A back and says so (checked against a stand-in engine in `tests/test_daw_review_ab.py`, not yet with a real A/B session open). `HX.onEnd` (`daw/js/util.js`) is the one list of things a Save, a scan or a closing page puts back first (the Assistant's **Hear it** is the other); **Blind** plays X and Y in a random order, you choose, then it says which was which (kept in the scan's `blind.json`) |

If the session is changed while the mix is bounced, the scan stops and says so (its findings would not match the mix). Apply writes its new snapshot whole or not at all.

The routes are `POST /api/dawreview/scan`, `decide`, `apply`, `ab`, `abset {dir}`, `blind {dir, id, picked: X|Y, was: A|B}`
(with the page's token) and `GET /api/dawreview/state` (with `ab_session` when the engine has a scan's A/B snapshot open),
`findings?dir=`, `evidence?dir=&id=`, `abstate?dir=`; progress is the app's `GET /api/job`.

**Session View Follow Actions & Clip Launch Quantization** (`daw/js/launch.js`, `HX.launch`). Session view includes a Global Launch Quantization bar (`None`, `8 Bars`, `4 Bars`, `2 Bars`, `1 Bar` default, `1/2`, `1/4`, `1/8`, `1/16`). The Clip Inspector (`daw/js/devices.js`) exposes per-clip Launch Mode (`Trigger`, `Gate`, `Toggle`, `Repeat`), Quantization (`Global` or override), Legato toggle, and Follow Actions (Enabled, Bars, Action A, Action B from `None`, `Stop`, `Again`, `Previous`, `Next`, `First`, `Last`, `Any`, `Other`, plus Chance A/B split). `HX.launch.resolveFollowAction(slotIdx, totalSlots, cfg, rng)` resolves follow actions deterministically when an RNG is supplied. All edits commit as single undo steps via `HX.commit` and sync to the engine with `cue_set_props` when connected (or update mock state in Demo mode).

**Session track width and the mini-mixer** (`clips.js`, `app.css`). Every Session column has one width in px (`colTemplate`), never stretched to fill the window: **Fit** (and every resize) sets it to the window width shared by the tracks, between 64 and 220 px; the **Track Width** slider (64–320 px) fixes it and is remembered (`sesColW`). The mini-mixer's strips take the same width as the columns above them: the volume and pan readouts at the top, the knobs under them and mute / solo at the bottom, with the fader and meter beside them. **A group's slot** (engine Session view): a group bus's column shows, in each row where its members have clips, one slot naming the clip (or "N clips"); clicking it launches every member's clip in that row, and an empty group slot stops the members' clips. The scene's clip count counts each member clip once (in the group slot only when the group is folded).

**The Session view on the engine** (`daw/js/cues.js`, `daw/js/clips.js`). The grid is the engine's cue slots: every
audio and MIDI track's 16 slots from `cue_list`, read about every 600 ms while the Session view is open (every 150 ms
while a clip is playing, every 35 ms while a clip is queued or switching, never two requests out, and kicks queued
while a read is in flight run as soon as it returns), and not polled in the other views (read once when the
session or the engine changes, and soon after play or stop in the Session view; a read that is already due sooner is
never put off, so frequent events cannot hold it back). A failed read is said under the grid at once ("cue slots: …"), and the
playing slots' bars stop moving until a read works again. Launching and stopping change nothing that is saved, so they
do not mark the session unsaved; filling or clearing a slot does. A click on a clip is `cue_launch` (it starts on the slot's
quantization, the next bar by default, rolls the transport if it is stopped, and applies the engine's confirmed slot
state directly from the `cue_launch` reply before the next `cue_list` poll; a clip playing on the track hands
over there); an empty slot or a track's stop button is `cue_stop {track_id}`, the bottom-right stop `cue_stop {}`, a
scene (or keys 1-8) `scene_launch`. Slots light as the engine reports them: queued (`waiting_to_start`), playing, and
stopping or switching on the next bar, with the clip's position between polls moved on by the clock. To fill a slot,
drag a region from the strip under the grid (the selected track's regions) onto it, or drop an audio file (uploaded
as for an import, then `cue_set_clip {file}`); × clears it. `cue_set_clip` answers once the clip is loaded, so the app
gives it 90 s. While any slot of a track holds a clip (launched or not), that track's Arrangement regions do not
play (the engine's default; clearing the track's last clip brings them back at once), so loops go on their own track: `hypnomix loops SESSION.ardour --track T --cues` and `hypnomix variations SESSION.ardour --cues`
make one next to the part (`hypnomix/project/ardour_cues.py`). Slot changes are not undo steps; save to keep them. Selecting a filled slot (by clicking or arrowing onto it) opens a keyboard-reachable properties panel under the grid for that slot's `cue_set_props` settings: name, launch style, launch quantise, follow action (with jump target slots when set to jump, second follow action, probability, follow count, and follow length in bars), gain (dB), time-stretch (with clip tempo and beats when enabled), and scene isolation; each change sends one `cue_set_props` call (marking the session unsaved) and updates the slot's tooltip. The engine takes a jump only with its targets, so picking jump sends `follow_action: jump` with `jump_targets` (the slot below by default) and each target toggle sends both; the last target cannot be removed. The chance box is `follow_probability`, the chance of the second action; follow length is read from `useFollowLength`/`followLength.bars`; `cue_list` reports `beats` for audio clips only and never reports `jump_targets2`, so a second jump shows no targets after the next read (a toggle there sets a new list). A refused change (an export running, the engine stopped) is said and the panel is drawn again from the engine; ⌘ / Ctrl shortcuts still work while the panel has the focus.
The command-line writers into the open engine (these two with `--cues`, and `tidy`, `order` and `duck` on a
session with `--engine --ids`) first check that the engine has that very session file open, by its full path: a
copy of the same name in another folder, another session, or an engine that names no saved file is refused with
one sentence and nothing is written. `duck` also checks that each route id still carries the track name the scan
saw, and for a tune that the plug-in at its index is the ACE Compressor. A clip that finds no empty slot, or an
option not written, makes the command exit 1; an id given to `--ids` that is not among the options listed is
refused before the engine is asked anything. The engine's address for `--engine URL` is in the engine panel.
**By keyboard** the slots are one Tab stop, together with each row's scene (at its right) and the stop buttons under
them (a roving tabindex: the cell last focused keeps it, also when the grid is drawn again after a poll). The arrow keys
move as the grid looks: left and right between tracks (and on to the scene), up and down between slots (and on to the
stop buttons; Home / End to the row's ends, Page Up / Down to the column's ends). Moving onto a track's slot selects
that track, so the strip under the grid shows its regions. The region chips in the strip are buttons: Enter on one
picks it (it shows pressed, the focus goes back to the grid), then Enter on a slot puts it there, the same
`cue_set_clip {region_id}` as a drop; Esc lets it go. Scenes are named "Launch scene 2, 3 clips", stop buttons "Stop the
clip of Drums" and "Stop all clips". Messages (the toasts) are a polite live region, so a screen reader hears them.
When less motion is asked for (the system setting), the slots' lights hold still instead of blinking. The names were
read from the page, not with a real screen reader, and the still lights were not looked at with the setting on. Enter or Space is a click on the slot
(launch, or stop the track on an empty one) and Delete or Backspace is the slot's × (the same `cue_set_clip {clear}`,
toast and unsaved mark; there is no confirmation, as for ×). The slots are buttons named for a screen reader as
"Drums, slot 2, Loop A" or "Drums, slot 3, empty", with ", playing", ", queued" or ", stopping" while lit, and the
focus ring is 2 px in the text colour around a band of the page colour, so it reads on every clip colour in both
themes. A slot the mouse clicked does not take the keys (Space still plays, the arrows still move the playhead).

**While an export runs** (Review's scan bounces the mix with `session_export_mix`; the Assistant or another client
may too), the engine refuses every `transport_*` tool but `transport_get_state` with `-32003`, so a bounce cannot be
cut short. The view reads `export_status` on its light refresh (every second while a job runs) and at once when a
transport call comes back `-32003`: the play, stop, go-to-start, record and loop buttons are disabled, the transport
bar says **Exporting N %**, the keys and clicks that would move the playhead say why instead, and the engine's
freewheeling (it reports `rolling` while it bounces) is not shown as playback. When the export is done the buttons
come back and the view says so.

From the engine now: meters (peak over RMS), the playhead, tempo and time signature editing (drag or type BPM 20–999,
**Tap** or `T` to average the last 4–8 taps with a 2 s reset (fewer than 4 send nothing), click the time signature
to set the song's meter at bar 1; `tempo_set_points` and `tempo_set_meter`, one engine undo step each; when the map
has more than one point only the point in effect at the playhead changes, where it starts; the engine refuses over
400 BPM), every mixer and device setting, regions with their gain
and fades (audio clips in Arrangement show Ableton-style top-left fade-in and top-right fade-out square handles and a shaded ramp curve on hover, selection, or when a fade is active; dragging clamps to the opposite fade, shows a live `ms` readout badge, commits one reversible `region_set_fades` undo step on release, and double-clicking a handle resets it to `0 ms`), and real waveforms for every region. Not from the engine yet: the transport's loop and record state (no
tool reads them without changing them, so the buttons show what was last set here; `transport_loop_toggle`'s
`playLoop` is the state *before* the request, so it is not read back, and turning the loop on while stopped starts loop
playback, as in HypnoDAW), track colours since the last save (as above) and the DSP load (not shown).
Region gain envelopes are drawn and edited over the waveform in the Clip view
(`js/envelope.js`, committing once per gesture via `region_set_envelope` with S-curve default shape and
smooth-automation rules: <= 3 dB from the original line, < 7 dB/s); because no read tool returns region envelope
points yet (`region_get_info` only reports `envelopeActive`), the page keeps a per-session/region copy after each
write. For Ableton Live-style per-clip modulation across targets (`gain`, `pan`, `transpose`, and track device
parameters), `daw/js/clip_envelopes.js` (`HX.clipEnv`) stores `clip.envelopes[target]` with Linked vs. Unlinked
independent loop length (`lengthBeats`), `HX.clipEnv.evalAt(env, beat)` evaluation, and a compact interactive SVG
editor mounted in the Clip Inspector (`devices.js`) where every edit commits as a single reversible undo step via
`HX.commit` (wired to `region_set_envelope` for `gain` when connected). With an older engine whose
`region_get_info` has no fade fields, the view falls back to remembering the fade lengths it set in this browser (per
session and region; after a split each part keeps the fade on its outer edge and the engine's 64-sample fade at the
cut). On the demo song, Review's findings are scripted.

**Environment variables** (the ones DAW mode, the Store and `chain --ardour` read, and the folders a test run moves):

| variable | what it does |
|---|---|
| `HYPNOMIX_PORT`, `HYPNOMIX_PROBE_PORT` | the port the app listens on (default 8791) and the UDP port the probes report to (default 8792); a test copy sets both, and so do the devices made for it |
| `HYPNOMIX_INSPECT` | set to `1` to enable Safari Web Inspector on the macOS app's `WKWebView` |
| `HYPNOMIX_TEST_DIR` | opt-in directory path for the macOS app's local `WKWebView` automated test harness (`tools/test_mac_app.py`); inactive when unset |
| `HYPNOMIX_DAW` | `1` is the same as `--daw`: open the DAW view first (a developer's switch; it does not find an engine) |
| `HYPNOMIX_ENGINE` (or `HYPNOMIX_ENGINE_BIN`) | the `hypnomix-engine` program to run (also `"engine"` in `daw.json`) |
| `HYPNOMIX_ENGINE_ARGS` | extra arguments for the engine (also `"args"` in `daw.json`), such as `-b "None (Dummy)"` |
| `HYPNOMIX_ENGINE_SRC` | developers only: the folder of a source build of the engine, run with its own environment script (nothing is guessed when it is not set) |
| `HYPNOMIX_ENGINE_URL` | the MCP address to attach to when no engine program is found (default `http://127.0.0.1:4820/mcp`) |
| `HYPNOMIX_ENGINE_CONFIG` | optional engine configuration directory checked alongside `XDG_CONFIG_HOME` for `plugin_loading*.marker` crash markers when identifying a crashed plug-in |
| `HYPNOMIX_AU_SCAN_DEFER_SEC` | seconds to defer background AU/VST3/LV2 plug-in discovery after the session is live and idle so scanning never competes with initial session load |
| `HYPNOMIX_MRT3D_PORT`, `HYPNOMIX_MRT3D_URL`, `HYPNOMIX_MRT3D_BIN`, `HYPNOMIX_MRT3_WEIGHTS` | optional overrides for embedded HypnoJam (Magenta RealTime 3 on Apple Silicon): local loopback port (default `17393`), loopback URL, `hypnomix-mrt3d` binary path, and local MRT3 model weights directory |
| `HYPNOMIX_ACE_SERVER_BIN` | the `ace-server` program of the AI Arranger's native engine (default: the one in the app, or `bin/acestep/` in a source checkout) |
| `HYPNOMIX_STEM_FISSION_MODELS_DIR` | optional weights folder for Meta Stem Fission (`v1-Small`, `v1-Large`, `dereverb-v1-Large`; default `models/stem-fission` inside `HYPNOMIX_HOME`) |
| `HYPNOMIX_MCP_URL` | the MCP address `chain master --ardour` talks to (default the same; `--mcp-url` for one run) |
| `HYPNOMIX_DAW_UPLOADS` | where dropped audio waits for the engine (default `daw-uploads` in the app's work folder) |
| `HYPNOMIX_NO_BUNDLE` | `1` disables in-memory JS/CSS bundling in HypnoDAW so individual files under `daw/js/` and `daw/css/` are served separately (useful when debugging front-end modules) |
| `HYPNOMIX_COLLAB_SITE` | the bandmates (Share & Mobile Collab) site. A web address (`https://…`) is where Remote Bandmates links go in place of `https://hypnomix-collab.pages.dev`, and the panel then starts with Remote Bandmates instead of Studio Wi-Fi; a folder is a checkout of the site, whose `public/` holds the phone page (developers only, when the app has no copy of its own) |
| `HYPNODAW_COLLAB_URL` | the web address for Remote Bandmates links; used before `HYPNOMIX_COLLAB_SITE` when both are set |
| `HYPNODAW_COLLAB_ADMIN_KEY` | the host key of that collab site, so it need not be typed in the panel; HypnoDAW never writes it to a file. A collab site needs it to make a session |
| `HYPNOMIX_STORE_ROOT` | puts every Store target (plug-ins, library, manifest, downloads) under that folder, for trying the Store out; it also lets the Store run on a system that is not a Mac |
| `HYPNOMIX_STORE_NO_OPEN` | the Store does not open Apple's Installer for a `.pkg` item (for tests) |
| `HYPNOMIX_GITHUB_TOKEN`, `GITHUB_TOKEN` | a GitHub token for the Store's release look-ups (a higher limit than the 60 an hour without one); only sent to GitHub |
| `HYPNOMIX_UPDATE_URL` | tests only: a feed on this computer (`http://127.0.0.1:PORT`) in place of GitHub's release list for the updater |
| `HYPNOMIX_UPDATE_GRACE` | seconds (default 45) the updater waits for the app and the engine to quit before it stops what is left and swaps the app |
| `HYPNOMIX_DISKCARE` | `off` keeps Disk care's hourly look from starting (test and preview copies of the app) |
| `HYPNOMIX_TEST_HOOKS` | tests only: `1` adds two routes that make a real crash on demand (`POST /api/test/crash`, `POST /api/test/jobcrash`, token as for every POST), to try the crash record and the page's notice. Not set in a normal run: the routes do not exist then |
| `HYPNOMIX_HOME`, `HYPNOMIX_APP_HOME`, `HYPNOMIX_USER_HOME`, `HYPNOMIX_OUT` | where the settings, the app's work folder, the home folder Disk care measures and the default output folder are. A test run sets all four (and `HOME`) to folders that exist: `tests/_isolate.py` does it for the unit tests when they are unset |

## Studio Link: a phone or tablet as a remote

The HypnoMix app for iPhone, iPad and Mac can play, stop and mix the session that is open here, and show its meters.
**It is off until you turn it on**, and with it off nothing on another device can reach HypnoMix.

1. Open Preferences → Studio Link (`http://127.0.0.1:8791/studio-link`) and press **Turn on**. It stays on for the next start
   too, until you press **Turn off**. For one run only, start with `hypnomix app --studio-link` (add one of this computer's own
   private addresses to listen on only that one).
2. Press **Show a pairing code**, then type the address and the code in the app. A code works once, for 5 minutes. After 5
   wrong codes, that device has to wait a minute; other devices do not. **Show a new code** ends the wait.
3. **Forget** next to a device ends its access at once.

What it opens: a second, separate server (`hypnomix/app/studio_link.py`) on this computer's private network and Tailscale
addresses, by name, never on `0.0.0.0` or a public address. It has six routes (`/api/link/v1/hello`, `pair`, `state`,
`transport`, `track`, `unpair`), those of Remix Desk below `/api/link/v1/remix/` while that is on, and none of the app's own.
All but the first two need the device's token; HypnoMix keeps only a SHA-256 of it, in `~/.hypnomix/studio-link.json` (mode
`0600`). Requests from web pages are refused. A device cannot open, save, export or delete a session.

**On ordinary Wi-Fi the connection is not encrypted**: someone on the same network could read the token and use it too. Use it on a network you trust, or with [Tailscale](https://tailscale.com), which encrypts it.

A value that is not known is shown as not known: loudness without the engine's meter stream, or the bar during a tempo ramp.

### Remix Desk: notes and orders for remixes

With Studio Link on, the same page has two more switches. Both are off at first and can only be changed on this computer.

**Remixes on paired devices** shows the songs of the renders folder (`~/Desktop/HypnoMix`, or `HYPNOMIX_RENDERS`): one
sub-folder is one song. A paired device plays them, and sends notes with a time in the song, recordings, stars, approvals and
orders. It cannot change or delete a sound file.

- A `remixes.json` in a song's folder is its list: `{"song", "slug", "remixes": [{"letter", "name", "color", "blurb",
  "versions": [{"version", "file", "created", "note", "review"}]}]}`, `file` relative to the folder, `"review": "pending"` for
  a version that waits for approval. A list that makes no sense leaves the song out.
- Without one, each sound file directly in the folder (mp3, m4a, wav, aif, flac) is a remix, version 1; `Song v2` is
  version 2 of `Song`. The letters they get are written down in HypnoMix's own folder, so they never change when files come and go.
- Folders and files whose name starts with `.`, `_`, `~` or `$` are left out, and so are files changed in the last 10 seconds
  and links that lead out of the song's folder.

**Start an AI agent for orders** starts a thread in T3 Code for each order, in the project folder you choose. The folder has to
be a project there. Without this switch an order waits, and any agent can pick it up with `hypnomix remix-desk jobs`.

- **What that allows:** the agent has the rights you gave it in T3 Code. It can usually read and change files and run programs
  as you, it may use up paid credit, and it reads what was written on the phone. A paired device cannot choose the program, the
  folder or any setting, and its words reach the agent quoted, marked as feedback on the music. That lowers the risk of an
  agent taking them for commands but does not remove it: pair only your own devices, and **Forget** one that is lost.
- One order runs at a time. At most 3 may be open and 20 started in 24 hours.
- If T3 Code cannot be started, the order goes back to waiting and is tried again after 1 minute, then 2, 5, 15, 30 and 60. The
  page says why. An agent that reports nothing for 3 hours is taken for gone and its order is `failed`, so the next one can
  start; a later report from it brings the order back.

The agent reports with `hypnomix remix-desk`, which also works while the app is closed:

| Command | |
|---|---|
| `feedback [--song SLUG]` | notes, stars and orders, the newest first |
| `jobs` | the orders, and how far each one is |
| `progress JOB "text"` | a short sentence that shows on the phone |
| `add JOB FILE [--name "..."] [--note "..."]` | puts the finished file into the song's list, waiting for approval: the next version of the remix for a fix, the next letter for a new remix. A file from elsewhere is copied into the song's folder; a changed `remixes.json` keeps the old one as `remixes.json.bak` |
| `done JOB [--note "..."]` | finished; refused until a file was added |
| `fail JOB --note "why"` | it could not be done |

**From outside your home:** install Tailscale on this computer and on the phone, sign in to the same account on both, and use
the address on the page that starts with `100.`. Nothing has to be opened in your router.

Notes, recordings, orders and the switches are kept in `~/.hypnomix/remix-desk/`, readable by you alone.

## The installed app (Mac and Windows)

The installers on the [download page](https://hypnomix.bradfieldenterprises.org) install the same app with its own
Python and ffmpeg inside it. On a Mac it is `Hypnomix.app` (a window of its own; quitting it stops it). On Windows
the Start menu's **HypnoMix** opens it in your browser and **Quit HypnoMix** stops it. Your songs' scans are kept in
`~/Documents/Hypnomix` either way, and an update just installs over the old version.

## Optional: your own Mac app (from a source install)

If you would rather have an icon in the Dock than a browser tab, build `Hypnomix.app`: a small window around
the same web app that starts it when you open the app and stops it when you quit.

```bash
xcode-select --install      # once: Apple's command line tools (the Swift compiler)
macapp/build.sh             # from the hypnomix folder; about a minute
open macapp/dist/Hypnomix.app
```

Drag `macapp/dist/Hypnomix.app` into Applications if you want to keep it. Things to know:

- You build it yourself, so it is made for your Mac and macOS trusts it. A copy sent to someone else will be
  blocked by macOS unless it is signed and notarised with an Apple developer account: tell them to build
  their own with the three lines above.
- The app remembers where HypnoMix is installed. If you move or reinstall that folder, build again (or the
  app asks you to point at the folder).
- It is the same page as `hypnomix app`. Nothing is lost by using the browser instead, and on Windows
  the browser is the way (on Linux too, but the project does not test on Linux).
- To remove it, delete the app. Your songs' scans stay in `~/Documents/Hypnomix`.

## Slice to MIDI Track, Basic Pitch Audio-to-MIDI & 1-Click AI Stem Separation (Studio)

In HypnoDAW, right-clicking an audio clip in the Arrangement or opening its **Clip** inspector offers:

- **1-Click AI Stem Separation** (`POST /api/daw/separate-stems`, `app/daw_stems.py`, `daw/js/stem_separate.js`) — splits an audio clip asynchronously into **4-Stem** (Drums / Bass / Vocals / Other), **6-Stem** (+Guitar / Piano), or **Vocals / Instrumental** tracks aligned to the clip's exact start beat in one reversible `HX.commit` undo step, with full Demo-mode support.
- **Slice to MIDI Track** — slices transients, beats, or bars into chromatic MIDI notes (`C1`=36 through `D#2`=51) on a new MIDI track.
- **Audio → Drums / Melody / Harmony** — transcribes percussive hits, monophonic melodies, or polyphonic chords into editable engine MIDI clips via `POST /api/daw/audio-to-midi` (backed by `hypnomix/studio/audio_to_midi.py` with Spotify **Basic Pitch** integration, seamless built-in fallback when Basic Pitch is not installed, automatic session audio filename resolution, and full Demo-mode support).

Every conversion creates the new tracks and clips in one reversible `HX.commit` undo step.

## Simpler and Sampler (Studio)

HypnoDAW has two built-in instruments that play sound files: HypnoMix Simpler (one sample: Classic, One-Shot or Slice) and HypnoMix Sampler (MPE multi-sampler). Add them from the Browser's Instruments list. The device panel has a **Load sample** button (or drop a file or a Browser sound on it), the real waveform, start and end markers you drag (one undo step per drag), the loop region, slice lines and a mode selector. The sample is loaded with the engine's `plugin_set_file` and read back with `plugin_get_files` when the panel opens. The waveform outline comes from `POST /api/daw/sounds/peaks` (an absolute path to an audio file; read only). See the wiki article "HypnoMix Simpler and Sampler".

## HypnoMix Modular Rack, Hardware Craft & DJ Console (v1.2+, expanded in v1.3.2)

- **HypnoMix Modular Rack (`Tools ▾ → Modular Rack Plug-in`, or `Create ▾ → Open Modular Rack…`):** A self-contained clean-room Eurorack modular synthesizer (`daw/js/modular_audio.js`, `daw/js/modular_cables.js`, `daw/js/modular_rack.js`, `daw/css/modular_rack.css`) featuring 22-node Verlet physics braided patch cables with live color-coded signal-flow pulses (audio/CV/gate), drag jack-to-jack patching, right-click or double-click unplugging, 50-step undo/redo (`⌘Z` / `⇧⌘Z`), 10 core modules (Step Sequencer, Unison VCO + Sub + FM, LFO, ADSR Envelope, 24dB/12dB Filter with live frequency response curve, Analog Drum Synth, Ping-Pong Tape Delay, Chamber Reverb, 4-Ch Mixer, and P31 Phosphor CRT Monitor with Scope + FFT + VU), native MIDI/tempo/preset wiring, 5 built-in presets, and JSON preset import/export. Entering Modular view automatically collapses the Library, bottom Devices bar, and Assistant dock into a full-screen workspace (restoring all three on exit), keeps the 2-octave audition mini-keyboard hidden behind a toolbar **Keys** button by default (QWERTY `A–K` and `Z`/`X` octave shift always stay playable), and adds **Follow Song MIDI Track** (patch the rack from any song MIDI track) and **Record to Song Track** (stereo WAV capture directly onto an Arrangement track).
- **Photorealistic Hardware Craft & P31 CRT Metering (`daw/js/crt_meters.js`, `daw/css/hardware_craft.css`):** Upgrades Studio's synth and FX device cards with lightweight WebP studio hardware sprites (`daw/assets/hw/*.webp`, <80 KB total — brushed anodized aluminum faceplates, oiled walnut cheeks, rotating CNC knurled knobs, 3.5mm patch jack badges, and jeweled amber pilot lamps) plus live P31 green phosphor CRT scope/FFT/VU metering widgets, preserving `--ui-scale` (70%–130% zoom) and zero-clipping layout invariants across all themes.
- **DJ Mode Hardware Console (`daw/js/dj_hardware.js`, `daw/css/dj_hardware.css`):** Upgrades Studio's DJ Mode with brushed aluminum & walnut deck/mixer faceplates, dual machined jog wheels with live illuminated platter rings, backlit Play/Cue/Sync and 4× Hot-Cue pads per deck, CNC knurled EQ/filter/FX knobs, machined channel faders & crossfader, and warm LED / P31 CRT stereo metering.

## HypnoJam, Loop Station Tour, Clip, Plug-in & Assistant Upgrades (v1.3.2)

- **Embedded Zero-Daemon HypnoJam (Magenta RealTime 3):** Open **Create ▾ → AI Jam Track (HypnoJam)...** (`app/daw_hypnojam.py`, `daw/js/hypnojam.js`, `/api/daw/hypnojam/*`). Automatically supervises the local Apple Silicon MLX `hypnomix-mrt3d` sidecar while Studio runs and shuts it down cleanly on exit — zero cloud upload and zero manual daemon setup. Offers human-tempo-following drum, analog bass, keys/pads, rhythm section, full-band, and texture presets, live conditioning sliders (`Audio Follow`, `Role Strength`, `Style Strength`, `Creativity`), vibe chips, and 1-click zero-feedback jam & record track routing.
- **Looper Pad-Controller Guided Tour & 32-Track Smart FX:** Opening **Loop Station** (`⌘9`) with a connected Ableton Push 3, Push 2, or external MIDI pad controller prompts once per controller for a 5-step controller-specific **Guided Tour** (`? Tour` replays it anytime) alongside the expandable 32-track Smart-FX Loop Station.
- **Clip Editor, Mixer & Piano Roll Polish:** Dragging the Clip Editor's **Clip Gain** slider updates gain audibly in real time and commits a single undo step on release; the Clip header adds a **Clip Mute (`M`)** button (paired with `0`). **MIDI Track Freeze** (`❄` in the Mixer) renders heavy instrument tracks to audio and unfreezes reversibly; **MPE Move** keeps per-note Pitch Bend, Slide, and Pressure lanes locked to moved notes in the Piano Roll with Undo/Redo; and the Mixer A/B crossfader applies real equal-power engine gain curves.
- **Plug-in Discovery, Deduplication & Native Windows:** Drag plug-ins directly from the **Library** into the bottom **Device Chain**, search up to 300 entries with multi-word filtering in the `+` picker, keep plug-ins installed in multiple formats deduplicated to one clean entry (working LV2 → VST3 → AU), detect newly installed or updated plug-in bundles automatically on engine start and window focus via incremental **Plug-in Auto-Scan** (`POST /api/daw/plugins/check-new`), and open **native floating VST3/AU plug-in editor windows** via **Open Window** (`/api/daw/focus-engine`).
- **Closed-Loop Assistant Measurement & Block-Size-Independent Studio Effects:** `measure_mix` (with auto-revert and mix re-read so tried values never linger on screen) and `daw_render_and_measure` (`/api/daw/render-and-measure`) report ITU-R BS.1770 LUFS, 4× true peak, sample peak, RMS, crest factor, stereo correlation, DC offset, and 32-band spectrum; compare-and-set guards prevent Assistant cards from overwriting manual fader, pan, mute, or solo moves. Studio's built-in Lua effects (**The Entrancer**, **Genre FX**, and **Dubstep Mode**) carry their 32-sample control block cleanly across arbitrary host buffer sizes, locked by `tests/test_studio_lua_quality.py`.

## Custom AI MIDI Instruments and FX Devices (HypnoDAW)

- **Custom AI Device Builder (`app/daw_custom_device.py`, `daw/js/custom_device_builder.js`, `daw/css/custom_device_builder.css`):** Open from the Library browser (**+ Custom AI MIDI Instrument** / **+ Custom AI FX Device**), the Command Palette (`⇧⌘P` → **Create Custom MIDI Instrument / FX Device…**), or the AI Assistant (`studio_control` actions `custom_device_plan`, `custom_device_build`, `store_recommend_tools`). REST routes: `GET /api/daw/custom-device/archetypes`, `POST /api/daw/custom-device/plan`, `POST /api/daw/custom-device/build`, and `GET`/`POST /api/daw/custom-device/store-recommend`. Every archetype uses only plug-ins built into the engine (HypnoMix Synth/Sampler, Hypnomix Filter/Drive, HypnoMix Multiband/Delay, ACE EQ/Compressor/Delay/Reverb), with values in each plug-in's own units. `build` calls the engine with its own argument names (`tests/data/engine_tools_shape.json`): an instrument gets a new MIDI track from `track_add_midi {name, instrument}`; an effect needs `track_id` (400 without one, or when that track's macros are in use) and is added with `plugin_add_by_unique_id {id, uniqueId, type}` (Lua: `plugin_add_by_plugin_id`); then `rack_create {track_id, name, plugin_indices}`, `macro_map {track_id, macro_index, plugin_index, parameter_index, min, max}` per knob, `macro_set` for each knob's name and start value, and `macro_list` to read every mapping back. It answers `built: true` only when every device loaded and all 8 knobs are mapped; any failure (including a reply that is not an object, or the 90 s overall limit) removes what the build made (`track_remove`, or `macro_unmap`/`rack_delete`/`plugin_remove` on the user's own track) and answers 422 with the plain reason and a `cleanup` list. Only then is the rack saved to `daw_chains` (`kind`: `instrument_rack` or `fx_rack`, plus `macros`, `audition_notes`, `dj_mode_rack`), updating an earlier AI custom device of the same name and kind. The Store platform is always this computer's; the page and the Assistant cannot name one. Real-engine check: `tests/test_engine_contract.py::CustomDeviceContract` (needs `HYPNOMIX_CONTRACT_ENGINE`).
- **Surge XT wavetable scripts (`app/surge_wtscript.py`):** `plan` adds `surge_wtscript` (a preview: style, name, Lua text, and whether Surge XT 1.4.0 or newer is installed) for an instrument when Surge XT is installed, offered by the Store or named in the description. `POST /api/daw/custom-device/wtscript` `{prompt, name, style, frames, hq, save}` answers a preview, and writes the file only with `save: true` (the Save button); the Assistant's action is `custom_device_wtscript`, which goes through its approval card. The file goes to `Wavetables/HypnoDAW` in the folder Surge XT itself reads (a folder chosen in Surge XT, a portable copy, or its place in Music or Documents), never over an existing file. 422 with plain words when Surge XT is missing or too old. Lua text or a folder in a request is ignored: Surge XT runs a script's outermost lines with full rights, so HypnoMix writes only its own eight templates, and never runs Lua itself. In the file, `samples` is a step from 1 (32 samples) to 8 (4096); 5 is 512 and 7 is 2048. `frames` goes from 1 to 256.
- **Pick-Gated Local Store Registry (`store/ai_registry.py`):** Reads `hypnomix/store/catalogue.json` from disk (the builder window does not go online) and surfaces only the items we recommend (`order >= 66` in our own list, which holds every "Our pick"), free, platform-compatible, direct-installable Store tools not already installed locally (installed = the Store's own `manifest()` or a matching engine plug-in name). An installed recommended synth is listed in `installed_instrument_options`, never swapped in. Switching to **Fast (Built-in Only)** or clicking **Skip Download (Use Built-in)** always builds immediately offline using built-in tools; on Windows and Linux (where one-click Store installs are not available), Store install prompts are withheld cleanly with a plain platform note.
- **Controller auto-map is not in this release:** the earlier `controller_profiles.js` bound MIDI learn entries that never moved an engine parameter, so it, its palette action and the builder's hardware card were removed. A later version can bring it back once `midi_map.js` macro bindings send `macro_set` to the engine.

## The Live device (Max for Live)

```bash
hypnomix device         # writes Hypnomix.amxd + hypnomix_device.js into your Live User Library
```

Drag **Hypnomix** from Live's browser (User Library → Presets → Audio Effects → Max Audio Effect → Hypnomix)
onto any track. Audio passes through it untouched. With the app running and a review open:

- the device shows the finding you are on: track, bar, the problem and the proposed fix
- **Prev / Next / Next open** step through the findings, and Live jumps to each: the track is selected, the
  playhead moves to the spot, the loop brace is put around it (looping is not switched on) and the clip opens
- **Approve / Skip** record your decision, exactly like a click in the app. Nothing is applied from Live
- **Show in Live** buttons in the app do the same jump through the device
- **Brace off** leaves your loop brace where it is
- **Float** (top right of the device) opens the same panel in a small floating window. Use it while stepping:
  a jump selects the finding's track, so Live shows that track's clip where the device was, and the floating
  panel stays in view. Click Float again to close it

Applying still happens in the app, into a new set, with the original closed. The device never edits the set
it sits in.

It needs Max for Live (Live Suite, or the add-on). Loaded in Live 12 Suite on a real set (2026-11-25): it
connects, follows the review, jumps Live to each finding and opens the floating panel. It is built from the blank Max Audio Effect inside your
own copy of Live plus one script file; keep the two files in the same folder.

## For an AI agent

- If the person prefers clicking to chatting, start `hypnomix app` for them (as a background process, not a
  blocking shell) and say what each screen does. Their decisions land in the same `decisions.json` you read.
- The app is not a way round the rules: it runs `fix --approved`, with the same gates.
- The Live devices were tested in Live 12 Suite on a real set (stepping, jumps, A / B / Blind, loudness matching,
  the probes, Record and review). They are still new: say so, and keep the person's original set closed while an
  A/B set is open.
