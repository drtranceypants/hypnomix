"""Authoritative HypnoMix Studio feature guide and validated UI action registry.

Used by:
- ``hypnomix/app/chat.py`` to inject a compact Studio map into the AI system prompt,
  power the read-only ``studio_help`` lookup tool, and validate + queue safe
  client-side UI actions via ``studio_ui_action``.
- Tests and local helpers that verify every Studio menu path, shortcut, layout,
  emulator, dialog, and UI action stays accurate and safe.
"""
import json
import re

# ---------------------------------------------------------------------------
# Authoritative registry of HypnoMix Studio views, modes, tools, menus & keys
# ---------------------------------------------------------------------------
STUDIO_FEATURES = (
    dict(
        id="simple_advanced_mode",
        name="Simple Mode & Advanced Mode",
        category="Modes & Layouts",
        location="Top bar -> Simple / Advanced mode switcher (or ask the AI Assistant)",
        shortcut="",
        keywords=(
            "simple", "simple mode", "beginner", "easy", "basic", "clean", "streamlined",
            "advanced", "advanced mode", "pro", "full", "layout mode", "complexity",
        ),
        summary=(
            "Switch between Simple Mode (clean, voice-first beginner workspace with essential "
            "controls) and Advanced Mode (every pro view, rack, meter, and toolbar)."
        ),
        ui_action={"action": "set_layout_mode", "params": {"mode": "simple"}},
    ),
    dict(
        id="daw_emulators",
        name="DAW Emulator Layouts",
        category="Modes & Layouts",
        location="Top bar -> Emulator ▾ (or View -> DAW Emulator Mode…)",
        shortcut="⇧⌘E",
        keywords=(
            "emulator", "daw emulator", "layout", "keymap", "default", "native",
            "hypnomix native", "gb", "gb-style", "home studio", "logic", "logic-style",
            "pt", "pt-style", "ableton", "ableton live", "live 12",
        ),
        summary=(
            "Switch the complete Studio look, track header side, toolbar, and keyboard shortcuts "
            "between HypnoMix Native (default), GB-style, Logic-style, PT-style, and Ableton Live."
        ),
        ui_action={"action": "set_emulator", "params": {"emulator": "default"}},
    ),
    dict(
        id="voice_mode",
        name="Voice Mode & Read Replies Aloud",
        category="Voice & AI",
        location="Assistant dock -> Talk to AI / mic button (voice) and speaker icon or Menu ▾ -> Read Replies Aloud",
        shortcut="⌥⇧V",
        keywords=(
            "voice", "voice mode", "talk", "talk to ai", "mic", "microphone", "speak",
            "dictate", "hands free", "hands-free", "read aloud", "read replies aloud", "tts", "audio reply",
        ),
        summary=(
            "Speak commands or questions directly to the AI Assistant with ⌥⇧V (Alt+Shift+V) "
            "or the mic/Talk to AI button, and toggle Read Replies Aloud to hear answers spoken. "
            "Session-changing approval cards still require a click."
        ),
        ui_action={"action": "voice", "params": {"command": "start"}},
    ),
    dict(
        id="new_project",
        name="New Project & New Set",
        category="Files & Import",
        location="Top bar -> File -> New Set… (or Start screen / AI quick New Project)",
        shortcut="⌘N",
        keywords=(
            "new", "new project", "new set", "new song", "start fresh", "blank project",
            "create project", "untitled",
        ),
        summary=(
            "Start a fresh session right away with one-click New Project (creates a uniquely named "
            "Untitled set) or open File -> New Set… (⌘N) to pick a custom folder and name."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "new_project"}},
    ),
    dict(
        id="open_existing_session",
        name="Open Existing Session & Scan Local Projects",
        category="Files & Import",
        location="Top bar -> File -> Open Set… (or Open Existing Session popup with Scan Local Projects)",
        shortcut="⌘O",
        keywords=(
            "open", "open session", "open set", "existing session", "scan projects",
            "scan local projects", "find projects", "recent", "recent sets", "load song", "browse projects",
        ),
        summary=(
            "Open the session picker to scan your computer for existing HypnoMix Studio (.ardour) "
            "and compatible DAW projects (.als, .logicx, .band, .rpp, .dawproject, .mid), browse files, "
            "or drag and drop a project."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "open_session"}},
    ),
    dict(
        id="audio_import",
        name="Multi-Format Audio Import",
        category="Files & Import",
        location="Drag & drop audio files onto Arrangement timeline, Library, or Open Existing Session popup",
        shortcut="",
        keywords=(
            "import audio", "audio import", "drop audio", "m4a", "mp3", "wav", "flac",
            "aif", "aiff", "ogg", "opus", "aac", "voice memo", "beat", "backing track", "stems",
        ),
        summary=(
            "Import .m4a, .mp3, .wav, .aif/.aiff, .flac, .ogg, .opus, and .aac files by dragging "
            "them onto any track or the Open Existing Session popup; HypnoMix auto-converts and places them cleanly."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "open_session"}},
    ),
    dict(
        id="import_project",
        name="Import External DAW Projects",
        category="Files & Import",
        location="Top bar -> File -> Import Project (.als / Stems)…",
        shortcut="",
        keywords=(
            "import project", "band", ".band", "logicx", ".logicx", "als", ".als",
            "rpp", ".rpp", "dawproject", ".dawproject", "ptx", ".ptx", "aaf", ".aaf",
            "mid", ".mid", "midi file", "reaper", "ableton project", "convert project",
        ),
        summary=(
            "Import .band, .logicx, .als, .rpp, .dawproject, .mid, .ptx, or .aaf projects as "
            "Stems Only (Dry/Wet) or Full Import & Rebuild, with an IMPORT-REPORT.md summary."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "import_project"}},
    ),
    dict(
        id="view_arrange",
        name="Arrangement View",
        category="Views",
        location="Top bar -> Arrange tab (or View -> Arrange View)",
        shortcut="⌘1",
        keywords=("arrange", "arrangement", "timeline", "tracks", "clips", "edit window", "song view"),
        summary=(
            "Main horizontal timeline for audio and MIDI tracks, clip editing, fades, warp markers, "
            "locators, and automation lanes. Press Tab to toggle between Arrange and Session."
        ),
        ui_action={"action": "set_view", "params": {"view": "arrange"}},
    ),
    dict(
        id="view_session",
        name="Session View",
        category="Views",
        location="Top bar -> Session tab (or View -> Session View)",
        shortcut="⌘2",
        keywords=("session", "session view", "clip grid", "scenes", "clip launcher", "launch"),
        summary=(
            "Live clip-launching grid organized by track columns and scene rows for jamming, "
            "arranging sections, and live performance."
        ),
        ui_action={"action": "set_view", "params": {"view": "session"}},
    ),
    dict(
        id="view_mixer",
        name="Mixer & Track Groups",
        category="Views",
        location="Top bar -> Mixer tab (or View -> Mixer View); Create -> Group Selected Tracks (⌘G)",
        shortcut="⌘3",
        keywords=(
            "mixer", "mix", "faders", "channels", "sends", "buses", "groups", "track groups",
            "group tracks", "fold groups", "master", "mono check", "ab compare",
        ),
        summary=(
            "Full channel-strip mixer with faders, pan, sends, insert FX, Master strip, "
            "Mix A/B compare, Mono check, and Track Groups (⌘G to group, ⇧⌘G to ungroup, View -> Fold / Unfold All Groups)."
        ),
        ui_action={"action": "set_view", "params": {"view": "mixer"}},
    ),
    dict(
        id="view_review",
        name="Review & Mix Scan",
        category="Mixing & Review",
        location="Top bar -> Review tab (or View -> Review View / Tools ▾ -> Scan Mix)",
        shortcut="⌘4",
        keywords=(
            "review", "scan", "scan mix", "scan session", "findings", "mix check",
            "vocal levels", "masking", "pitch check", "ab", "approve fixes",
        ),
        summary=(
            "Run a HypnoMix scan to inspect vocal levels line-to-line, harmony balance, comp edges, "
            "pitch, timing, masking, noise, and true peak, then A/B and approve fixes into a new snapshot."
        ),
        ui_action={"action": "set_view", "params": {"view": "review"}},
    ),
    dict(
        id="view_record",
        name="Record View",
        category="Recording & Editing",
        location="Top bar -> View -> Record View (global Record arm button in transport: F9)",
        shortcut="⌘5",
        keywords=("record", "record view", "recording", "soundcheck", "meter bridge", "inputs", "count-in", "punch"),
        summary=(
            "Focused recording workspace with hardware inputs, oversized transport clock, meter bridge, "
            "soundcheck, count-in bars, and punch-in/punch-out controls."
        ),
        ui_action={"action": "set_view", "params": {"view": "record"}},
    ),
    dict(
        id="view_dj",
        name="DJ Mode (Entrancer Performance Rack)",
        category="Live & Generative",
        location="Top bar -> DJ tab (or View -> DJ View)",
        shortcut="⌘6",
        keywords=("dj", "dj mode", "entrancer", "kill eq", "washout", "performance fx", "decks", "live fx"),
        summary=(
            "Live DJ performance view featuring the Entrancer rack, 3-band kill EQ, washout transitions, "
            "and momentary performance effects."
        ),
        ui_action={"action": "set_view", "params": {"view": "dj"}},
    ),
    dict(
        id="view_modular",
        name="Modular Rack",
        category="Live & Generative",
        location="Top bar -> Modular tab (or View -> Modular Rack / Create -> Open Modular Rack…)",
        shortcut="⌘8",
        keywords=("modular", "modular rack", "eurorack", "patch cables", "synth", "synthesizer", "oscillator"),
        summary=(
            "Full-screen 10-module Eurorack synthesizer with braided patch cables, collapsible keyboard strip, "
            "Follow Song MIDI Track, and direct Record to Song Track."
        ),
        ui_action={"action": "set_view", "params": {"view": "modular"}},
    ),
    dict(
        id="view_looper",
        name="32-Track Loop Station",
        category="Live & Generative",
        location="Top bar -> Looper tab (or View -> Loop Station)",
        shortcut="⌘9",
        keywords=("looper", "loop station", "32-track", "32 track", "live looper", "drum pads", "freeform", "overdub"),
        summary=(
            "Expandable 32-track live Loop Station with Grid/Freeform timing, 24-pad Drum Kit (10 kits), "
            "40-patch Synth, Per-Track Smart FX, Master DJ FX, and Input 1/2 routing."
        ),
        ui_action={"action": "set_view", "params": {"view": "looper"}},
    ),
    dict(
        id="view_controller",
        name="Control Surface Companion & Push 3 Pedalboard",
        category="Live & Generative",
        location="Top bar -> View -> Control Surface Companion (or View -> Toggle Push 3 Pedalboard LCD)",
        shortcut="⌥⇧P",
        keywords=(
            "push", "push 3", "push3", "controller", "control surface", "companion",
            "pedalboard", "lcd", "hardware", "pads", "encoders",
        ),
        summary=(
            "Interactive Control Surface Companion and Push 3 Pedalboard LCD mirroring pads, encoders, "
            "pedalboard effects, synth, and looper controls."
        ),
        ui_action={"action": "set_view", "params": {"view": "controller"}},
    ),
    dict(
        id="hypnojam",
        name="HypnoJam (MRT3 Live AI Bandmate)",
        category="Live & Generative",
        location="Top bar -> Create -> AI Jam Track (HypnoJam)…",
        shortcut="",
        keywords=(
            "hypnojam", "mrt3", "magenta", "magenta realtime", "jam", "jam track",
            "ai bandmate", "accompaniment", "live ai", "follow my playing",
        ),
        summary=(
            "Embedded Magenta RealTime 3 live AI accompaniment that listens to your playing locally, "
            "follows your human tempo, and records zero-feedback jam tracks (drums, bass, keys, or full band)."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "hypnojam"}},
    ),
    dict(
        id="stem_separate",
        name="AI Stem Separation",
        category="Recording & Editing",
        location="Arrangement -> right-click any audio clip -> Separate Stems (4-Stem / 6-Stem / Vocals)",
        shortcut="",
        keywords=(
            "stem", "stems", "stem split", "stem separation", "separate stems", "split stems",
            "extract vocals", "isolate drums", "isolate bass", "demucs", "unmix", "karaoke", "acapella",
        ),
        summary=(
            "1-click in-timeline AI stem separation splits any audio clip into color-coded Drums, Bass, "
            "Vocals, Guitar, Piano, and Other tracks aligned on the timeline in one undo step."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "stem_separate"}},
    ),
    dict(
        id="slice_midi",
        name="Basic Pitch Audio-to-MIDI & Slice to MIDI",
        category="Recording & Editing",
        location="Arrangement -> right-click an audio clip -> Slice to MIDI / Audio → Melody, Harmony, Drums (or Bottom Clip Editor)",
        shortcut="",
        keywords=(
            "audio to midi", "audio-to-midi", "basic pitch", "slice to midi", "convert to midi",
            "melody to midi", "drums to midi", "harmony to midi", "transcribe", "pitch to midi",
        ),
        summary=(
            "Convert any audio clip into editable MIDI notes (transients, drums, monophonic melody, "
            "or polyphonic chords) on a new MIDI track in one undo step."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "slice_midi"}},
    ),
    dict(
        id="arranger",
        name="Arranger (Best Loops -> Session)",
        category="Recording & Editing",
        location="Arrangement toolbar -> Arranger button (or Command Palette ⌘K -> Arrange loops)",
        shortcut="",
        keywords=("arranger", "best loops", "find loops", "loops to session", "takes to session", "sections"),
        summary=(
            "Scans long audio takes for the strongest bar-aligned 2/4/8-bar loops grouped by Verse, "
            "Chorus, and Bridge, then populates Session view scenes in one undo step."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "arranger"}},
    ),
    dict(
        id="auto_scenes",
        name="Auto Scenes",
        category="Live & Generative",
        location="Session View toolbar -> ✦ Auto Scenes button",
        shortcut="",
        keywords=("auto scenes", "autoscenes", "build scenes", "generate scenes", "session scenes"),
        summary=(
            "Automatically analyzes Arrangement tracks to slice loopable song sections into "
            "ready-to-launch Session scenes."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "auto_scenes"}},
    ),
    dict(
        id="groove_drummer",
        name="Groove Drummer",
        category="Live & Generative",
        location="Devices / Library -> Groove Drummer (or ask AI to open Groove Drummer)",
        shortcut="",
        keywords=("groove drummer", "drummer", "drum machine", "drum pattern", "beat maker", "beats", "swing", "fills"),
        summary=(
            "Interactive drum groove designer with acoustic and electronic kits, human swing, fills, "
            "and direct MIDI pattern insertion onto tracks."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "groove_drummer"}},
    ),
    dict(
        id="midi_freeze",
        name="MIDI Track Freeze",
        category="Recording & Editing",
        location="Track header -> right-click a MIDI/instrument track -> Freeze Track / Unfreeze Track",
        shortcut="",
        keywords=("freeze", "midi freeze", "track freeze", "unfreeze", "save cpu", "bounce in place", "cpu"),
        summary=(
            "Freeze heavy MIDI instrument tracks to audio to cut CPU load while keeping the original "
            "MIDI notes and devices ready to unfreeze any time."
        ),
        ui_action=None,
    ),
    dict(
        id="clip_editor",
        name="Clip Editor (Gain, Mute, Fades & Warp)",
        category="Recording & Editing",
        location="Select any clip -> Bottom Device / Clip panel (View -> Toggle Bottom Device Rack)",
        shortcut="⌘⌥P",
        keywords=(
            "clip editor", "clip gain", "clip mute", "mute clip", "region gain", "fades",
            "warp", "transpose", "inspector", "bottom panel", "devices", "device rack",
        ),
        summary=(
            "Inspect and edit selected clips in the bottom panel: adjust Clip Gain (dB), Mute clip, "
            "Fades, Transpose, Warp mode, and trigger Audio-to-MIDI or Stem Separation."
        ),
        ui_action={"action": "toggle_panel", "params": {"panel": "devices", "visible": True}},
    ),
    dict(
        id="library_browser",
        name="Library Browser & Search",
        category="Panels & Workspace",
        location="Top bar -> Library button (or View -> Toggle Library Browser; Create -> Browse Instruments & Effects)",
        shortcut="⌘⌥B",
        keywords=("library", "browser", "plugins", "plug-ins", "instruments", "effects", "samples", "search library", "⌘F"),
        summary=(
            "Show or hide the left Library Browser (⌘⌥B) to drag instruments, audio effects, samples, "
            "and presets onto tracks. Press ⌘F to jump straight to Library search."
        ),
        ui_action={"action": "toggle_panel", "params": {"panel": "browser"}},
    ),
    dict(
        id="assistant_panel",
        name="AI Assistant & Command Palette",
        category="Voice & AI",
        location="View -> Toggle AI Assistant (⌥⌘A), Focus / Command Palette (⌘K), or Assistant ▾ in top bar to switch LLM",
        shortcut="⌘K",
        keywords=("assistant", "ai", "chat", "command palette", "llm", "gemini", "claude", "ollama", "float assistant"),
        summary=(
            "Ask how to do anything, run Studio UI actions directly, mix with Approve/Cancel safety cards, "
            "or pick your AI model in Top bar -> Assistant ▾."
        ),
        ui_action={"action": "toggle_panel", "params": {"panel": "assistant", "visible": True}},
    ),
    dict(
        id="transport_history",
        name="Transport, Metronome, Loop, Follow & Undo/Redo",
        category="Recording & Editing",
        location="Transport bar & Top bar -> Edit ▾ (Undo ⌘Z / Redo ⇧⌘Z) / Options ▾ (Metronome K, Loop L, Follow F)",
        shortcut="Space",
        keywords=(
            "play", "stop", "pause", "transport", "metronome", "click", "loop", "cycle",
            "follow", "follow playhead", "undo", "redo", "save", "save as", "collect all",
            "low latency", "tap tempo", "bpm",
        ),
        summary=(
            "Play/Stop (Space), Record (F9), Go to Start (Home), Metronome (K or O), Loop (L), "
            "Follow Playhead (F), Low-Latency Monitoring (⌥L), Undo (⌘Z), Redo (⇧⌘Z), Save (⌘S), Save As (⇧⌘S)."
        ),
        ui_action={"action": "transport", "params": {"command": "toggle_play"}},
    ),
    dict(
        id="export_audio",
        name="Export Audio & Stems",
        category="Files & Import",
        location="Top bar -> Export button (or File -> Export Audio / Stems…)",
        shortcut="⇧⌘R",
        keywords=("export", "bounce", "render", "wav", "mp3", "flac", "export stems", "master export", "download mix"),
        summary=(
            "Export your full mix or individual track stems to WAV, FLAC, or MP3 with sample rate, "
            "bit depth, and loudness normalization options."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "export"}},
    ),
    dict(
        id="settings",
        name="Studio Settings",
        category="App Tabs & Help",
        location="Top bar -> Settings button (or Options -> Audio, MIDI & Plug-In Settings…)",
        shortcut="⌘,",
        keywords=(
            "settings", "audio interface", "sound card", "buffer", "latency", "sample rate",
            "headphone cue", "midi settings", "plugin scanner", "plug-ins", "audio settings",
        ),
        summary=(
            "Configure Audio Interface, Sample Rate, Buffer/Latency, Headphone Cue, MIDI & Control Surfaces, "
            "Plug-In Scanner, and Recording/Launch preferences."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "settings"}},
    ),
    dict(
        id="templates",
        name="Session Templates",
        category="Files & Import",
        location="Top bar -> File -> New from Template…",
        shortcut="",
        keywords=("templates", "template", "starter", "band template", "vocal template", "podcast", "default template"),
        summary=(
            "Create a ready-routed session from built-in starters (Empty, Band, Vocal + Beat, Electronic, "
            "Podcast) or save your current setup as the default template."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "templates"}},
    ),
    dict(
        id="shortcuts",
        name="Keyboard Shortcuts & Keymaps",
        category="App Tabs & Help",
        location="Top bar -> ? button (or Help -> Keyboard Shortcuts)",
        shortcut="?",
        keywords=("shortcuts", "keyboard shortcuts", "hotkeys", "keys", "keybindings", "cheat sheet"),
        summary=(
            "Browse every Studio keyboard shortcut and switch keymap presets."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "shortcuts"}},
    ),
    dict(
        id="tour",
        name="Guided Interactive Tour",
        category="App Tabs & Help",
        location="Top bar -> Tour button (or Help -> Guided Interactive Tour)",
        shortcut="",
        keywords=("tour", "guided tour", "walkthrough", "tutorial", "first look", "onboarding", "learn studio"),
        summary=(
            "Interactive step-by-step tours on the real Studio screen: First look, Edit a region, "
            "Mix, Scan and review, Ask the Assistant, and Save and export."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "tour"}},
    ),
    dict(
        id="theme_zoom",
        name="Themes, Colors & UI Zoom",
        category="Modes & Layouts",
        location="Top bar -> Theme button (⇧T) / View -> Theme & Colors… and UI Zoom button / View -> UI Zoom (⌘0)",
        shortcut="⇧T",
        keywords=(
            "theme", "dark mode", "light mode", "colors", "color scheme", "accent", "appearance",
            "zoom", "ui zoom", "text size", "bigger", "smaller", "zoom in", "zoom out", "zoom fit",
        ),
        summary=(
            "Choose from 12 Studio themes (Studio Dark, Ableton Classic/Dark, Midnight, Forest, Crimson, "
            "Slate, Analog, Psychedelic, Rainbow, Daylight, Paper) + 6 accents, or adjust UI Zoom (70%–130%)."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "theme"}},
    ),
    dict(
        id="setup_wizard",
        name="Guided Setup Wizard",
        category="App Tabs & Help",
        location="Top bar -> Setup tab (or Help -> Guided Setup Wizard…)",
        shortcut="",
        keywords=("setup", "setup wizard", "configure ai", "api key", "ollama", "install engine", "extras"),
        summary=(
            "Configure your AI provider (Free Google Gemini, Claude, OpenAI, Ollama, or installed AI CLI), "
            "preferred DAW, and Studio engine add-on."
        ),
        ui_action={"action": "open_dialog", "params": {"dialog": "setup"}},
    ),
    dict(
        id="app_tabs",
        name="App Tabs: Songs, Preferences, Wiki, Teacher, Store & Workshop",
        category="App Tabs & Help",
        location="Top navigation bar -> Songs | Preferences | Wiki | Teacher | Workshop | Store | Setup",
        shortcut="",
        keywords=(
            "songs", "preferences", "prefs", "wiki", "docs", "manual", "teacher", "lessons", "course",
            "store", "free plugins", "soundpacks", "workshop", "compose parts",
        ),
        summary=(
            "Songs (scan & review list), Preferences (mixing targets), Wiki (guides & FAQ), "
            "Teacher (step-by-step song courses), Store (free open-source plug-ins & soundpacks), "
            "and Workshop (rule-based musical parts)."
        ),
        ui_action={"action": "open_app_tab", "params": {"tab": "wiki"}},
    ),
)

# ---------------------------------------------------------------------------
# Strict allowlist of safe client-side Studio UI actions (zero arbitrary JS)
# ---------------------------------------------------------------------------
_VIEWS = ("arrange", "session", "mixer", "review", "record", "dj", "modular", "looper", "controller", "create")
_VIEW_ALIASES = {
    "arrangement": "arrange",
    "timeline": "arrange",
    "clips": "session",
    "mix": "mixer",
    "scan": "review",
    "rec": "record",
    "recording": "record",
    "entrancer": "dj",
    "rack": "modular",
    "modular_rack": "modular",
    "eurorack": "modular",
    "loop_station": "looper",
    "loopstation": "looper",
    "push3": "controller",
    "push_3": "controller",
    "companion": "controller",
    "control_surface": "controller",
    "compose": "create",
}

_LAYOUT_MODES = ("simple", "advanced")
_LAYOUT_ALIASES = {
    "beginner": "simple",
    "basic": "simple",
    "easy": "simple",
    "pro": "advanced",
    "full": "advanced",
    "expert": "advanced",
}

_EMULATORS = ("default", "gb", "logic", "pt", "ableton")
_EMULATOR_ALIASES = {
    "native": "default",
    "hypnomix": "default",
    "hypnomix_native": "default",
    "gb-style": "gb",
    "gb_style": "gb",
    "home_studio": "gb",
    "band": "gb",
    "logic-style": "logic",
    "logic_style": "logic",
    "logic_studio": "logic",
    "pt-style": "pt",
    "pt_style": "pt",
    "pt_studio": "pt",
    "live": "ableton",
    "live12": "ableton",
    "live_12": "ableton",
    "ableton_live": "ableton",
}

_PANELS = ("browser", "devices", "assistant", "push3")
_PANEL_ALIASES = {
    "library": "browser",
    "lib": "browser",
    "device": "devices",
    "device_rack": "devices",
    "bottom": "devices",
    "clip": "devices",
    "clip_editor": "devices",
    "chat": "assistant",
    "dock": "assistant",
    "ai": "assistant",
    "pedalboard": "push3",
    "push": "push3",
    "push_3": "push3",
    "controller": "push3",
}

_DIALOGS = (
    "open_session", "new_project", "new_set_dialog", "import_project", "export",
    "settings", "shortcuts", "templates", "tour", "setup", "hypnojam",
    "stem_separate", "slice_midi", "arranger", "groove_drummer", "auto_scenes", "theme",
)
_DIALOG_ALIASES = {
    "open": "open_session",
    "open_existing_session": "open_session",
    "scan_projects": "open_session",
    "scan_local_projects": "open_session",
    "new": "new_project",
    "new_set": "new_set_dialog",
    "import": "import_project",
    "export_audio": "export",
    "export_stems": "export",
    "audio_settings": "settings",
    "keyboard_shortcuts": "shortcuts",
    "help": "shortcuts",
    "template": "templates",
    "guided_tour": "tour",
    "setup_wizard": "setup",
    "mrt3": "hypnojam",
    "jam": "hypnojam",
    "stems": "stem_separate",
    "stem_split": "stem_separate",
    "separate_stems": "stem_separate",
    "audio_to_midi": "slice_midi",
    "basic_pitch": "slice_midi",
    "drummer": "groove_drummer",
    "autoscenes": "auto_scenes",
    "themes": "theme",
    "colors": "theme",
}

_SETTINGS_TABS = ("audio", "midi", "plugins", "monitoring", "general", "record_warp_launch", "generative", "templates")
_STEM_MODES = ("4stem", "6stem", "vocals")
_MIDI_MODES = ("transients", "drums", "melody", "harmony")

_TRANSPORT_CMDS = ("play", "stop", "toggle_play", "record", "metronome", "loop", "follow")
_TRANSPORT_ALIASES = {
    "start": "play",
    "pause": "stop",
    "toggle": "toggle_play",
    "play_stop": "toggle_play",
    "rec": "record",
    "arm": "record",
    "click": "metronome",
    "metro": "metronome",
    "cycle": "loop",
    "follow_playhead": "follow",
}

_VOICE_CMDS = ("start", "stop", "speak_on", "speak_off")
_VOICE_ALIASES = {
    "listen": "start",
    "on": "start",
    "off": "stop",
    "read_aloud_on": "speak_on",
    "tts_on": "speak_on",
    "read_aloud_off": "speak_off",
    "tts_off": "speak_off",
    "mute": "speak_off",
}

_HISTORY_CMDS = ("undo", "redo")
_ZOOM_CMDS = ("in", "out", "reset", "fit")
_THEMES = (
    "dark", "session-classic", "session-mid-dark", "midnight", "forest", "crimson",
    "slate", "analog", "psychedelic", "rainbow", "light", "paper", "toggle",
)
_SCHEMES = ("amber", "cyan", "emerald", "violet", "rose", "cobalt")

_APP_TABS = ("songs", "prefs", "wiki", "teach", "store", "workshop")
_APP_TAB_ALIASES = {
    "home": "songs",
    "preferences": "prefs",
    "docs": "wiki",
    "teacher": "teach",
    "lessons": "teach",
    "plugins": "store",
    "create": "workshop",
}

UI_ACTIONS = {
    "set_view": {
        "params": {"view": _VIEWS},
        "description": "Switch the active Studio view.",
    },
    "set_layout_mode": {
        "params": {"mode": _LAYOUT_MODES},
        "description": "Switch between Simple and Advanced layout mode.",
    },
    "set_emulator": {
        "params": {"emulator": _EMULATORS},
        "description": "Switch DAW Emulator layout (default, gb, logic, pt, ableton).",
    },
    "toggle_panel": {
        "params": {"panel": _PANELS, "visible": "optional_bool"},
        "description": "Show, hide, or toggle a Studio panel.",
    },
    "open_dialog": {
        "params": {
            "dialog": _DIALOGS,
            "tab": "optional_settings_tab",
            "mode": "optional_tool_mode",
        },
        "description": "Open a Studio dialog or workflow tool.",
    },
    "transport": {
        "params": {"command": _TRANSPORT_CMDS},
        "description": "Control transport playback, record, metronome, loop, or follow.",
    },
    "voice": {
        "params": {"command": _VOICE_CMDS},
        "description": "Start/stop Voice Mode or toggle Read Replies Aloud.",
    },
    "history": {
        "params": {"command": _HISTORY_CMDS},
        "description": "Trigger Undo or Redo in Studio.",
    },
    "zoom": {
        "params": {"command": _ZOOM_CMDS},
        "description": "Zoom in, zoom out, reset UI zoom, or zoom to fit.",
    },
    "set_theme": {
        "params": {"theme": _THEMES, "scheme": "optional_scheme"},
        "description": "Switch Studio color theme or accent scheme.",
    },
    "open_app_tab": {
        "params": {"tab": _APP_TABS},
        "description": "Open a top-level HypnoMix app tab (Songs, Preferences, Wiki, Teacher, Store, Workshop).",
    },
}

_LABELS = {
    "view": {
        "arrange": "Arrangement view",
        "session": "Session view",
        "mixer": "Mixer view",
        "review": "Review view",
        "record": "Record view",
        "dj": "DJ Mode",
        "modular": "Modular Rack",
        "looper": "32-Track Loop Station",
        "controller": "Control Surface Companion",
        "create": "Compose view",
    },
    "emulator": {
        "default": "HypnoMix Native layout",
        "gb": "GB-style layout",
        "logic": "Logic-style layout",
        "pt": "PT-style layout",
        "ableton": "Ableton Live layout",
    },
    "panel": {
        "browser": "Library Browser",
        "devices": "Device / Clip Rack",
        "assistant": "AI Assistant",
        "push3": "Push 3 Pedalboard LCD",
    },
    "dialog": {
        "open_session": "Open Existing Session",
        "new_project": "New Project",
        "new_set_dialog": "New Set dialog",
        "import_project": "Import Project",
        "export": "Export Audio / Stems",
        "settings": "Studio Settings",
        "shortcuts": "Keyboard Shortcuts",
        "templates": "Session Templates",
        "tour": "Guided Interactive Tour",
        "setup": "Setup Wizard",
        "hypnojam": "HypnoJam (MRT3)",
        "stem_separate": "AI Stem Separation",
        "slice_midi": "Audio-to-MIDI",
        "arranger": "Arranger",
        "groove_drummer": "Groove Drummer",
        "auto_scenes": "Auto Scenes",
        "theme": "Theme & Colors",
    },
    "tab": {
        "songs": "Songs",
        "prefs": "Preferences",
        "wiki": "Wiki",
        "teach": "Teacher",
        "store": "Store",
        "workshop": "Workshop",
    },
}


def _norm_token(raw):
    if not isinstance(raw, str):
        raise ValueError("value must be a string")
    return re.sub(r"\s+", "_", raw.strip().lower())


def _pick_enum(raw, allowed, aliases, label):
    tok = _norm_token(raw)
    tok = aliases.get(tok, tok)
    if tok not in allowed:
        raise ValueError(f"{label} must be one of: {', '.join(allowed)}")
    return tok


def validate_ui_action(action, params=None):
    """Validate and normalize a client-side Studio UI action against ``UI_ACTIONS``.

    Returns ``{"action": str, "params": dict, "summary": str}`` or raises ``ValueError``
    on any unknown action, unexpected parameter key, or out-of-allowlist value.
    """
    if not isinstance(action, str) or not action.strip():
        raise ValueError("action must be a non-empty string")
    act = action.strip().lower()
    if act not in UI_ACTIONS:
        raise ValueError(f"unknown UI action {action!r}; allowed: {', '.join(UI_ACTIONS)}")

    if params is None:
        raw = {}
    elif isinstance(params, str):
        s = params.strip()
        if not s:
            raw = {}
        else:
            try:
                raw = json.loads(s)
            except ValueError as e:
                raise ValueError(f"params must be valid JSON object: {e}") from e
            if not isinstance(raw, dict):
                raise ValueError("params must be a JSON object")
    elif isinstance(params, dict):
        raw = dict(params)
    else:
        raise ValueError("params must be a dict or JSON object string")

    allowed_keys = set(UI_ACTIONS[act]["params"])
    extra = sorted(set(raw) - allowed_keys)
    if extra:
        raise ValueError(f"unexpected params for {act}: {', '.join(extra)}")

    clean = {}
    if act == "set_view":
        v = _pick_enum(raw.get("view"), _VIEWS, _VIEW_ALIASES, "view")
        clean["view"] = v
        summary = f"Switched to {_LABELS['view'][v]}"
    elif act == "set_layout_mode":
        m = _pick_enum(raw.get("mode"), _LAYOUT_MODES, _LAYOUT_ALIASES, "mode")
        clean["mode"] = m
        summary = f"Switched to {'Simple' if m == 'simple' else 'Advanced'} Mode"
    elif act == "set_emulator":
        e = _pick_enum(raw.get("emulator"), _EMULATORS, _EMULATOR_ALIASES, "emulator")
        clean["emulator"] = e
        summary = f"Switched to {_LABELS['emulator'][e]}"
    elif act == "toggle_panel":
        p = _pick_enum(raw.get("panel"), _PANELS, _PANEL_ALIASES, "panel")
        clean["panel"] = p
        verb = "Toggled"
        if "visible" in raw and raw["visible"] is not None:
            if not isinstance(raw["visible"], bool):
                raise ValueError("visible must be a boolean")
            clean["visible"] = raw["visible"]
            verb = "Showed" if raw["visible"] else "Hid"
        summary = f"{verb} {_LABELS['panel'][p]}"
    elif act == "open_dialog":
        d = _pick_enum(raw.get("dialog"), _DIALOGS, _DIALOG_ALIASES, "dialog")
        clean["dialog"] = d
        if raw.get("tab") not in (None, ""):
            t = _pick_enum(raw["tab"], _SETTINGS_TABS, {}, "tab")
            clean["tab"] = t
        if raw.get("mode") not in (None, ""):
            modes = _STEM_MODES if d == "stem_separate" else _MIDI_MODES if d == "slice_midi" else (_STEM_MODES + _MIDI_MODES)
            md = _pick_enum(raw["mode"], modes, {}, "mode")
            clean["mode"] = md
        summary = f"Opened {_LABELS['dialog'][d]}"
    elif act == "transport":
        cmd = _pick_enum(raw.get("command"), _TRANSPORT_CMDS, _TRANSPORT_ALIASES, "command")
        clean["command"] = cmd
        labels = {
            "play": "Started playback",
            "stop": "Stopped playback",
            "toggle_play": "Toggled playback",
            "record": "Toggled recording",
            "metronome": "Toggled metronome",
            "loop": "Toggled loop playback",
            "follow": "Toggled follow playhead",
        }
        summary = labels[cmd]
    elif act == "voice":
        cmd = _pick_enum(raw.get("command"), _VOICE_CMDS, _VOICE_ALIASES, "command")
        clean["command"] = cmd
        labels = {
            "start": "Started Voice Mode",
            "stop": "Stopped Voice Mode",
            "speak_on": "Turned Read Replies Aloud on",
            "speak_off": "Turned Read Replies Aloud off",
        }
        summary = labels[cmd]
    elif act == "history":
        cmd = _pick_enum(raw.get("command"), _HISTORY_CMDS, {}, "command")
        clean["command"] = cmd
        summary = "Undid last change" if cmd == "undo" else "Redid last change"
    elif act == "zoom":
        cmd = _pick_enum(raw.get("command"), _ZOOM_CMDS, {}, "command")
        clean["command"] = cmd
        labels = {
            "in": "Zoomed in",
            "out": "Zoomed out",
            "reset": "Reset UI zoom to 100%",
            "fit": "Zoomed arrangement to fit",
        }
        summary = labels[cmd]
    elif act == "set_theme":
        th = _pick_enum(raw.get("theme"), _THEMES, {"daylight": "light", "studio_dark": "dark"}, "theme")
        clean["theme"] = th
        if raw.get("scheme") not in (None, ""):
            sc = _pick_enum(raw["scheme"], _SCHEMES, {}, "scheme")
            clean["scheme"] = sc
        summary = "Toggled light/dark theme" if th == "toggle" else f"Switched theme to {th}"
    elif act == "open_app_tab":
        tb = _pick_enum(raw.get("tab"), _APP_TABS, _APP_TAB_ALIASES, "tab")
        clean["tab"] = tb
        summary = f"Opened {_LABELS['tab'][tb]}"
    else:
        raise ValueError(f"unsupported UI action: {act}")

    return {"action": act, "params": clean, "summary": summary}


# ---------------------------------------------------------------------------
# Guide search (used by LLM `studio_help` tool AND local lookup)
# ---------------------------------------------------------------------------
_STOP_WORDS = frozenset({
    "a", "an", "and", "are", "at", "be", "button", "can", "do", "does", "find",
    "for", "from", "get", "go", "how", "i", "in", "into", "is", "it", "locate",
    "me", "menu", "my", "of", "on", "open", "or", "please", "see", "show", "start",
    "switch", "tell", "the", "to", "turn", "use", "what", "where", "which", "with", "you",
})


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9.+-]+", str(text or "").lower()) if len(t) > 1 or t in ("?", "k", "l", "f")]


def find_features(query, limit=5):
    """Return up to ``limit`` matching feature dicts from ``STUDIO_FEATURES``."""
    q = str(query or "").strip().lower()
    if not q or q in ("all", "help", "overview", "features", "everything", "guide"):
        return list(STUDIO_FEATURES[:max(1, int(limit or 5))])

    raw_toks = _tokens(q)
    toks = [t for t in raw_toks if t not in _STOP_WORDS] or raw_toks
    scored = []
    for idx, feat in enumerate(STUDIO_FEATURES):
        score = 0
        name_l = feat["name"].lower()
        cat_l = feat["category"].lower()
        loc_l = feat["location"].lower()
        sum_l = feat["summary"].lower()
        sc_l = feat["shortcut"].lower()
        kws = [k.lower() for k in feat["keywords"]]

        if q == feat["id"] or q in kws or q in name_l:
            score += 40
        for kw in kws:
            if len(kw) >= 2 and kw in q:
                score += 22
        for t in toks:
            if t in kws:
                score += 18
            elif any(kw.startswith(t) or t in kw for kw in kws):
                score += 12
            if t in name_l:
                score += 14
            if t in loc_l:
                score += 6
            if t in sum_l:
                score += 5
            if t in cat_l:
                score += 4
            if sc_l and t == sc_l:
                score += 15
        if score > 0:
            scored.append((score, -idx, feat))
    scored.sort(reverse=True)
    return [item[2] for item in scored[:max(1, int(limit or 5))]]


def search_guide(query, limit=5):
    """Plain-English lookup of HypnoMix Studio features, menu paths, buttons, and shortcuts."""
    matches = find_features(query, limit=limit)
    if not matches:
        return (
            "No exact feature matched that wording. Main HypnoMix Studio areas:\n"
            "- Views: Arrange (⌘1), Session (⌘2), Mixer (⌘3), Review (⌘4), Record (⌘5), DJ (⌘6), Modular (⌘8), Looper (⌘9), Control Surface (⌥⇧P)\n"
            "- Modes: Simple / Advanced layout, DAW Emulators (HypnoMix Native, GB-style, Logic-style, PT-style, Ableton Live · ⇧⌘E)\n"
            "- Files: New Project, Open Existing Session / Scan Local Projects (⌘O), Import Project, Export Audio/Stems (⇧⌘R), Templates\n"
            "- Tools: HypnoJam (MRT3), AI Stem Separation, Audio-to-MIDI, Arranger, Auto Scenes, Groove Drummer, Settings (⌘,), Shortcuts (?), Tour, Voice Mode (⌥⇧V)"
        )
    lines = []
    for f in matches:
        sc = f" [Shortcut: {f['shortcut']}]" if f["shortcut"] else ""
        act = ""
        if f.get("ui_action"):
            a = f["ui_action"]
            act = f" | Action: studio_ui_action({a['action']}, {json.dumps(a['params'], separators=(',', ':'))})"
        lines.append(
            f"- {f['name']}{sc}\n"
            f"  Where: {f['location']}\n"
            f"  What: {f['summary']}{act}"
        )
    return "\n".join(lines)


def system_prompt_guide():
    """Compact, token-efficient HypnoMix Studio UI map injected into the AI system prompt."""
    return (
        "HypnoMix Studio UI Guide & Direct Actions:\n"
        "- Answering 'where is X?' / 'how do I Y?': give a short plain-English answer naming the exact menu path, "
        "button, and shortcut. Call studio_help(query) whenever you want to verify any Studio feature location.\n"
        "- Doing UI actions directly: call studio_ui_action(action, params) to switch views, change Simple/Advanced "
        "layout or DAW Emulator, open any tool/dialog, toggle panels, control transport/voice/zoom/theme, undo/redo, "
        "or open app tabs immediately without asking the user to click.\n"
        "- Safety: studio_ui_action only runs allowlisted non-destructive UI actions. Any edit to session tracks, "
        "faders, plug-ins, regions, saves, scans, or files MUST still use the daw_* / scan_session / run_hypnomix "
        "tools with their normal Approve / Cancel card.\n"
        "- Views: Arrange (⌘1), Session (⌘2), Mixer & Groups (⌘3, ⌘G), Review/Scan (⌘4), Record (⌘5, F9), "
        "DJ Mode (⌘6), Modular Rack (⌘8), 32-Track Loop Station (⌘9), Control Surface Companion/Push 3 (⌥⇧P).\n"
        "- Modes & Emulators: Simple vs Advanced mode (set_layout_mode); DAW Emulators (set_emulator · ⇧⌘E): "
        "HypnoMix Native (default), GB-style (gb), Logic-style (logic), PT-style (pt), Ableton Live (ableton).\n"
        "- Voice: Voice Mode (⌥⇧V) + Read Replies Aloud (voice: start/stop/speak_on/speak_off).\n"
        "- Files & Import: New Project, File -> New Set… (⌘N), Open Existing Session / Scan Local Projects (⌘O), "
        "Import Project (.band/.logicx/.als/.rpp/.dawproject/.mid), multi-format audio drag-drop (.m4a/.mp3/.wav/.flac), "
        "Templates, Save (⌘S), Export Audio/Stems (⇧⌘R).\n"
        "- Studio Tools & Panels: HypnoJam MRT3, AI Stem Separation, Basic Pitch Audio-to-MIDI, Arranger, Auto Scenes, "
        "Groove Drummer, MIDI Track Freeze, Clip Editor Gain/Mute, Library (⌘⌥B), Devices (⌘⌥P), Assistant (⌥⌘A/⌘K), "
        "Settings (⌘,), Shortcuts (?), Guided Tour, Theme (⇧T), Zoom (⌘0), Setup, and App Tabs (Songs, Preferences, "
        "Wiki, Teacher, Store, Workshop)."
    )
