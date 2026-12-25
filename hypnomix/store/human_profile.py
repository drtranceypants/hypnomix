"""HypnoDAW · Human-First Preference & Feel Engine.

Persistent, project- and artist-isolated preference and feedback store that
helps generative AI adapt to the human musician rather than forcing machine
perfection.

Design principles:
  - Always preserves human timing, dynamics, and vocal/instrumental nuance.
  - Non-destructive by design: AI never overwrites human takes.
  - Strict artist + project isolation (no cross-artist or cross-song bleed).
  - Explicit ``schema_version: 1`` and UTF-8 JSON persistence across
    macOS, Windows, and Linux.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import tempfile
import threading
import unicodedata
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
DEFAULT_HUMAN_FEEL_PRESERVE = 0.85
DEFAULT_AI_SUPPORT_LEVEL = "bandmate"
DEFAULT_KEEP_VIBRATO = True
DEFAULT_KEEP_BREATH = True
DEFAULT_HUMAN_TIMING_ANCHOR = True
MAX_FEEDBACK_ENTRIES = 500

VALID_AI_SUPPORT_LEVELS = ("whisper", "bandmate", "co-producer")

KNOWN_FEEDBACK_TAGS = (
    "too_robotic",
    "too_busy",
    "loved_groove",
    "keep_my_timing",
    "warmer_tone",
    "more_space",
    "too_bright",
    "too_simple",
    "too_loud",
    "too_quiet",
)

_SUPPORT_PROFILES: dict[str, dict[str, Any]] = {
    "whisper": {
        "label": "Whisper",
        "desc": "Minimal, sparse support that leaves maximum room for your performance.",
        "density_mult": 0.72,
        "space_bonus": 0.18,
        "role_strength_base": 2.4,
        "audio_follow_bonus": 0.35,
        "creativity_base": 0.88,
        "prompt_cue": "subtle minimal accompaniment that stays out of the human performer's way",
    },
    "bandmate": {
        "label": "Bandmate",
        "desc": "Responsive studio bandmate that locks to your pocket and dynamics.",
        "density_mult": 0.95,
        "space_bonus": 0.06,
        "role_strength_base": 3.4,
        "audio_follow_bonus": 0.15,
        "creativity_base": 1.0,
        "prompt_cue": "responsive live-band accompaniment that breathes with the human groove",
    },
    "co-producer": {
        "label": "Co-Producer",
        "desc": "Fuller arrangement ideas and harmonic layers while keeping your takes untouched.",
        "density_mult": 1.08,
        "space_bonus": 0.0,
        "role_strength_base": 4.0,
        "audio_follow_bonus": 0.0,
        "creativity_base": 1.12,
        "prompt_cue": "imaginative arrangement layers that complement without crowding the human lead",
    },
}

# A tool or role that is about someone singing. An empty role means the whole song, which has vocals too.
_VOCAL_RE = re.compile(r"vocal|vox|voice|(?:^|_)sing(?:er|ers|ing)?(?:_|$)|harmon(?:y|ies)|choir|bgv")

_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
# Device names Windows refuses as a file or folder name, with or without an extension
_WINDOWS_RESERVED = frozenset(
    ["con", "prn", "aux", "nul"]
    + [f"com{i}" for i in range(1, 10)]
    + [f"lpt{i}" for i in range(1, 10)]
)
# Held across every load -> change -> save cycle, so parallel requests never drop entries
_LOCK = threading.RLock()


def _utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _token_slug(raw: Any, fallback: str = "default") -> str:
    """Plain ASCII token for tool and role names (never used as a storage path)."""
    text = str(raw or "").strip().lower()
    slug = _SLUG_RE.sub("_", text).strip("_-")
    return slug[:64] or fallback


def _safe_slug(raw: Any, fallback: str = "default") -> str:
    """Collision-resistant, filename-safe slug for an artist or project id.

    Returns ``<ascii_prefix>_<8 hex of SHA-256(raw id)>``. The prefix only keeps
    files recognisable; the hash of the untouched id is what separates songs whose
    ASCII forms match (non-Latin titles, punctuation, long shared prefixes). The
    empty id and ``fallback`` itself map to ``fallback``. Ids are NFC-normalised
    first, because macOS file names can spell the same title in decomposed form.
    """
    text = unicodedata.normalize("NFC", str(raw if raw is not None else "")).strip()
    if not text or text == fallback:
        return fallback
    digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:8]
    # Projects are identified by their path: name the file after the project, not the home folder
    leaf = re.split(r"[\\/]", text.rstrip("\\/"))[-1]
    prefix = _SLUG_RE.sub("_", leaf.lower()).strip("_-")[:48].rstrip("_-") or "id"
    if prefix in _WINDOWS_RESERVED:
        prefix = f"id_{prefix}"
    return f"{prefix}_{digest}"


def _default_base_dir() -> Path:
    env_home = os.environ.get("HYPNOMIX_HOME", "").strip()
    if env_home:
        p = Path(env_home)
        try:
            p = p.expanduser()
        except RuntimeError:
            pass
        return p
    return Path.home() / ".hypnomix"


def _clamp_float(value: Any, lo: float, hi: float, name: str) -> float:
    if isinstance(value, bool) or value is None:
        raise ValueError(f"{name} must be a finite number between {lo} and {hi}")
    try:
        num = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{name} must be a finite number between {lo} and {hi}") from exc
    if not math.isfinite(num):
        raise ValueError(f"{name} must be a finite number between {lo} and {hi}")
    return max(lo, min(hi, num))


def _require_bool(value: Any, name: str) -> bool:
    """A real JSON true/false. 1, "true" and friends are refused, not guessed at."""
    if not isinstance(value, bool):
        raise ValueError(f"{name} must be true or false")
    return value


def _normalize_support_level(raw: Any) -> str:
    val = str(raw or DEFAULT_AI_SUPPORT_LEVEL).strip().lower().replace("_", "-")
    if val in ("coproducer", "co producer"):
        val = "co-producer"
    if val not in VALID_AI_SUPPORT_LEVELS:
        raise ValueError(
            f"ai_support_level must be one of {', '.join(VALID_AI_SUPPORT_LEVELS)} (got {raw!r})"
        )
    return val


def _normalize_rating(raw: Any) -> int:
    if isinstance(raw, bool):
        return 1 if raw else -1
    if isinstance(raw, (int, float)):
        # Compared as is: float() overflows on very large integers. NaN is neither > 0 nor < 0.
        return 1 if raw > 0 else -1 if raw < 0 else 0
    s = str(raw or "").strip().lower()
    if s in ("love", "loved", "like", "up", "positive", "good", "+1", "1"):
        return 1
    if s in ("dislike", "down", "negative", "bad", "reject", "-1"):
        return -1
    return 0


def _coerce_schema_version(raw: Any) -> int:
    """Stored schema version as a sane positive int; anything unusable reads as the current one."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return SCHEMA_VERSION
    try:
        val = int(raw)
    except (TypeError, ValueError, OverflowError):
        return SCHEMA_VERSION
    return val if 1 <= val <= 9999 else SCHEMA_VERSION


def _normalize_tags(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",") if x.strip()]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(x).strip() for x in raw if str(x).strip()]
    else:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        slug = _SLUG_RE.sub("_", item.lower()).strip("_")[:48]
        if slug and slug not in seen:
            seen.add(slug)
            out.append(slug)
    return out


class HumanFeelProfile:
    """Project- and artist-isolated Human-First preference & feedback profile."""

    def __init__(
        self,
        artist_id: str = "default",
        project_id: str = "default",
        base_dir: str | Path | None = None,
    ) -> None:
        self.artist_id = _safe_slug(artist_id, "default")
        self.project_id = _safe_slug(project_id, "default")
        self.base_dir = Path(base_dir) if base_dir is not None else _default_base_dir()
        self.schema_version = SCHEMA_VERSION
        self.human_feel_preserve: float = DEFAULT_HUMAN_FEEL_PRESERVE
        self.ai_support_level: str = DEFAULT_AI_SUPPORT_LEVEL
        self.keep_vibrato: bool = DEFAULT_KEEP_VIBRATO
        self.keep_breath: bool = DEFAULT_KEEP_BREATH
        self.human_timing_anchor: bool = DEFAULT_HUMAN_TIMING_ANCHOR
        self.feedback_log: list[dict[str, Any]] = []
        self.updated_at: str = _utc_now_iso()
        self.load()

    @property
    def storage_path(self) -> Path:
        return self.base_dir / "human_profiles" / self.artist_id / f"{self.project_id}.json"

    def _read_disk(self) -> dict[str, Any] | None:
        """Parsed profile, or None when the file is absent. ValueError when it is unreadable JSON."""
        try:
            raw = self.storage_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        try:
            data = json.loads(raw)
        except RecursionError as exc:
            raise ValueError("profile JSON is nested too deeply") from exc
        if not isinstance(data, dict):
            raise ValueError("profile JSON must be an object")
        return data

    def load(self) -> dict[str, Any]:
        """Load persisted JSON state from disk if present; otherwise keep the current state."""
        with _LOCK:
            try:
                data = self._read_disk()
            except (OSError, ValueError):
                data = None
            if data is not None:
                self._apply(data)
            return self.to_dict()

    def _apply(self, data: dict[str, Any]) -> None:
        """Take over stored values, falling back to defaults for anything malformed."""
        self.schema_version = _coerce_schema_version(data.get("schema_version"))
        try:
            self.human_feel_preserve = round(
                _clamp_float(
                    data.get("human_feel_preserve", DEFAULT_HUMAN_FEEL_PRESERVE),
                    0.0,
                    1.0,
                    "human_feel_preserve",
                ),
                4,
            )
        except ValueError:
            self.human_feel_preserve = DEFAULT_HUMAN_FEEL_PRESERVE

        try:
            self.ai_support_level = _normalize_support_level(
                data.get("ai_support_level", DEFAULT_AI_SUPPORT_LEVEL)
            )
        except ValueError:
            self.ai_support_level = DEFAULT_AI_SUPPORT_LEVEL

        # Optional: profiles saved before these switches existed have none of the three
        for name, default in (
            ("keep_vibrato", DEFAULT_KEEP_VIBRATO),
            ("keep_breath", DEFAULT_KEEP_BREATH),
            ("human_timing_anchor", DEFAULT_HUMAN_TIMING_ANCHOR),
        ):
            stored = data.get(name)
            setattr(self, name, stored if isinstance(stored, bool) else default)

        raw_log = data.get("feedback_log")
        if isinstance(raw_log, list):
            cleaned: list[dict[str, Any]] = []
            for entry in raw_log[-MAX_FEEDBACK_ENTRIES:]:
                if isinstance(entry, dict):
                    cleaned.append(dict(entry))
            self.feedback_log = cleaned
        else:
            self.feedback_log = []

        self.updated_at = str(data.get("updated_at") or _utc_now_iso())

    def update(self, mutate: Callable[["HumanFeelProfile"], Any]) -> Any:
        """Atomic read-modify-write: reload, apply ``mutate(self)``, save, all under one lock.

        A damaged file is kept beside the new one as ``*.corrupt-<id>`` instead of being
        overwritten. An unreadable file (OSError) aborts the update: saving over it would
        drop feedback that is still on disk.
        """
        with _LOCK:
            try:
                data = self._read_disk()
            except ValueError:
                path = self.storage_path
                os.replace(path, path.with_name(f"{path.name}.corrupt-{uuid.uuid4().hex[:8]}"))
                data = None
            if data is not None:
                self._apply(data)
            result = mutate(self)
            self.save()
            return result

    def save(self) -> Path:
        """Atomically persist profile JSON using UTF-8 encoding."""
        with _LOCK:
            path = self.storage_path
            path.parent.mkdir(parents=True, exist_ok=True)
            self.updated_at = _utc_now_iso()
            payload = self.to_dict()
            serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{self.project_id}.",
                suffix=".tmp",
                dir=str(path.parent),
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as fh:
                    fh.write(serialized)
                os.replace(tmp_name, path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
            return path

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "artist_id": self.artist_id,
            "project_id": self.project_id,
            "human_feel_preserve": round(float(self.human_feel_preserve), 4),
            "ai_support_level": self.ai_support_level,
            "keep_vibrato": self.keep_vibrato,
            "keep_breath": self.keep_breath,
            "human_timing_anchor": self.human_timing_anchor,
            "feedback_log": list(self.feedback_log),
            "updated_at": self.updated_at,
        }

    def update_preferences(
        self,
        *,
        human_feel_preserve: float | None = None,
        ai_support_level: str | None = None,
        keep_vibrato: bool | None = None,
        keep_breath: bool | None = None,
        human_timing_anchor: bool | None = None,
    ) -> dict[str, Any]:
        """Update human-first preference sliders/toggles and persist immediately."""
        # Validated before the lock, so a bad request changes nothing in memory or on disk
        feel = (
            None
            if human_feel_preserve is None
            else round(_clamp_float(human_feel_preserve, 0.0, 1.0, "human_feel_preserve"), 4)
        )
        level = None if ai_support_level is None else _normalize_support_level(ai_support_level)
        switches = {
            name: _require_bool(value, name)
            for name, value in (
                ("keep_vibrato", keep_vibrato),
                ("keep_breath", keep_breath),
                ("human_timing_anchor", human_timing_anchor),
            )
            if value is not None
        }

        def mutate(prof: HumanFeelProfile) -> None:
            if feel is not None:
                prof.human_feel_preserve = feel
            if level is not None:
                prof.ai_support_level = level
            for name, value in switches.items():
                setattr(prof, name, value)

        with _LOCK:
            self.update(mutate)
            return self.to_dict()

    def record_feedback(
        self,
        tool: str,
        action_id: str,
        rating: int | str,
        tags: list[str] | tuple[str, ...] | str | None = None,
        context: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Record user feedback on any AI action and persist immediately."""
        clean_tool = _token_slug(tool, "generate")
        clean_action = str(action_id or "").strip()[:120] or f"act_{uuid.uuid4().hex[:10]}"
        norm_rating = _normalize_rating(rating)
        norm_tags = _normalize_tags(tags)
        ctx = dict(context) if isinstance(context, dict) else {}
        clean_note = str(note or "").strip()[:300]

        entry: dict[str, Any] = {
            "id": f"fb_{uuid.uuid4().hex[:10]}",
            "ts": _utc_now_iso(),
            "tool": clean_tool,
            "action_id": clean_action,
            "rating": norm_rating,
            "tags": norm_tags,
            "context": ctx,
        }
        if clean_note:
            entry["note"] = clean_note

        def mutate(prof: HumanFeelProfile) -> None:
            prof.feedback_log = [*prof.feedback_log, entry][-MAX_FEEDBACK_ENTRIES:]

        self.update(mutate)
        return entry

    def _weighted_tag_scores(
        self,
        tool: str | None = None,
        role: str | None = None,
    ) -> tuple[dict[str, float], dict[str, int], dict[str, int]]:
        """Aggregate tag signals with recency and role/tool relevance weighting."""
        target_tool = _token_slug(tool, "") if tool else ""
        target_role = _token_slug(role, "") if role else ""

        weighted: dict[str, float] = {}
        raw_counts: dict[str, int] = {}
        role_busy_hits: dict[str, int] = {}

        entries = list(self.feedback_log)
        total = len(entries)
        for idx, entry in enumerate(entries):
            # Mild recency boost (older: 0.65 -> newest: 1.35)
            recency = 0.65 + (0.70 * ((idx + 1) / max(1, total)))
            e_tool = _token_slug(entry.get("tool"), "")
            e_ctx = entry.get("context") if isinstance(entry.get("context"), dict) else {}
            e_role = _token_slug(e_ctx.get("role") or e_ctx.get("instrument"), "")

            relevance = 1.0
            if target_tool and e_tool == target_tool:
                relevance += 0.25
            if target_role and e_role:
                if e_role == target_role:
                    relevance += 0.55
                else:
                    relevance *= 0.70

            tags = entry.get("tags") if isinstance(entry.get("tags"), list) else []
            for tag in tags:
                t = str(tag).strip().lower()
                if not t:
                    continue
                raw_counts[t] = raw_counts.get(t, 0) + 1
                weighted[t] = weighted.get(t, 0.0) + (recency * relevance)
                if t == "too_busy" and e_role:
                    role_busy_hits[e_role] = role_busy_hits.get(e_role, 0) + 1

        return weighted, raw_counts, role_busy_hits

    def summarize_learned_preferences(self, role: str | None = None) -> list[str]:
        """Generate concise human-readable learned preference notes for UI display."""
        _, counts, role_busy_hits = self._weighted_tag_scores(role=role)
        notes: list[str] = []

        robotic = counts.get("too_robotic", 0) + counts.get("keep_my_timing", 0)
        busy = counts.get("too_busy", 0)
        space = counts.get("more_space", 0)
        warm = counts.get("warmer_tone", 0) + counts.get("too_bright", 0)
        loved = counts.get("loved_groove", 0)

        if robotic > 0 and busy > 0:
            top_role = max(role_busy_hits.items(), key=lambda kv: kv[1])[0] if role_busy_hits else "parts"
            notes.append(f"Learned: you prefer looser pocket & less busy {top_role}")
        else:
            if robotic > 0:
                notes.append("Learned: you prefer a looser, unquantized human pocket")
            if busy > 0:
                top_role = max(role_busy_hits.items(), key=lambda kv: kv[1])[0] if role_busy_hits else "arrangements"
                notes.append(f"Learned: keep {top_role} simpler and less busy")

        if space > 0:
            notes.append("Learned: leave more breathing room around your takes")
        if warm > 0:
            notes.append("Learned: favor warmer analog tone with softer highs")
        if loved > 0:
            notes.append(f"Learned: locking onto your loved groove style ({loved} saved)")

        if not notes:
            if self.human_feel_preserve >= 0.8:
                notes.append(
                    f"Human Feel at {int(round(self.human_feel_preserve * 100))}% — following your natural pocket"
                )
            elif self.human_feel_preserve <= 0.35:
                notes.append(
                    f"Human Feel at {int(round(self.human_feel_preserve * 100))}% — tighter grid lock"
                )
            else:
                notes.append(
                    f"Balanced pocket ({int(round(self.human_feel_preserve * 100))}% human feel · {self.ai_support_level})"
                )
        return notes

    def compute_prompt_guidance(
        self,
        tool: str = "generate",
        role: str | None = None,
    ) -> dict[str, Any]:
        """Compute concrete prompt modifiers & DSP/MIDI parameters from profile + feedback."""
        clean_tool = _token_slug(tool, "generate")
        clean_role = _token_slug(role, "") if role else ""
        support = _SUPPORT_PROFILES.get(self.ai_support_level, _SUPPORT_PROFILES[DEFAULT_AI_SUPPORT_LEVEL])
        feel = float(self.human_feel_preserve)

        weighted, raw_counts, _ = self._weighted_tag_scores(tool=clean_tool, role=clean_role or None)

        robotic_sig = weighted.get("too_robotic", 0.0)
        timing_sig = weighted.get("keep_my_timing", 0.0)
        busy_sig = weighted.get("too_busy", 0.0)
        space_sig = weighted.get("more_space", 0.0)
        warm_sig = weighted.get("warmer_tone", 0.0) + 0.7 * weighted.get("too_bright", 0.0)
        simple_sig = weighted.get("too_simple", 0.0)
        loved_sig = weighted.get("loved_groove", 0.0)

        # Compute concrete DSP / MIDI parameters
        humanize_ms = 2.0 + (feel * 16.0) + min(10.0, robotic_sig * 2.8 + timing_sig * 1.8)
        humanize_ms = round(max(0.0, min(28.0, humanize_ms)), 2)

        swing_amount = (feel * 0.16) + min(0.18, robotic_sig * 0.045 + loved_sig * 0.015)
        swing_amount = round(max(0.0, min(0.42, swing_amount)), 3)

        timing_drift_follow = feel + min(0.15, timing_sig * 0.05 + robotic_sig * 0.03)
        timing_drift_follow = round(max(0.0, min(1.0, timing_drift_follow)), 3)
        if not self.human_timing_anchor:
            timing_drift_follow = 0.0

        density_cap = float(support["density_mult"])
        density_cap -= min(0.45, busy_sig * 0.13 + space_sig * 0.08)
        density_cap += min(0.18, simple_sig * 0.08)
        density_cap = round(max(0.30, min(1.0, density_cap)), 3)

        dynamics_preserve = 0.40 + (feel * 0.50) + min(0.10, robotic_sig * 0.03)
        dynamics_preserve = round(max(0.30, min(1.0, dynamics_preserve)), 3)

        velocity_jitter = int(round(3 + feel * 10 + min(6.0, robotic_sig * 1.8)))
        velocity_jitter = max(2, min(20, velocity_jitter))

        warmth_tilt_db = round(min(3.0, warm_sig * 0.75), 2)
        space_ratio = round(
            max(0.08, min(0.70, 0.12 + float(support["space_bonus"]) + busy_sig * 0.08 + space_sig * 0.10)),
            3,
        )

        # HypnoJam conditioning bridge parameters
        hj_audio_follow = round(
            max(0.25, min(2.4, 0.55 + feel * 0.85 + float(support["audio_follow_bonus"]) + timing_sig * 0.18)),
            2,
        )
        hj_creativity = round(
            max(0.65, min(1.45, float(support["creativity_base"]) + robotic_sig * 0.05 - busy_sig * 0.04)),
            2,
        )
        hj_role_strength = round(
            max(1.5, min(5.0, float(support["role_strength_base"]) - space_sig * 0.2)),
            2,
        )

        # Prompt modifiers (ordered, deduplicated, concrete)
        modifiers: list[str] = [str(support["prompt_cue"])]
        if not self.human_timing_anchor:
            modifiers.append("start new parts on the grid while keeping natural velocity feel")
        elif feel >= 0.70 or timing_sig > 0 or robotic_sig > 0:
            modifiers.append("follow human micro-timing drift and unquantized pocket rather than rigid grid")
        elif feel <= 0.30:
            modifiers.append("tighter rhythmic lock while keeping natural velocity feel")
        if self.human_timing_anchor:
            modifiers.append("anchor new parts to the human performer's own timing")

        if not clean_role or _VOCAL_RE.search(clean_role) or _VOCAL_RE.search(clean_tool):
            if self.keep_vibrato:
                modifiers.append("keep the singer's natural vibrato")
            if self.keep_breath:
                modifiers.append("keep the singer's natural breaths")

        if robotic_sig > 0:
            modifiers.append("avoid mechanical quantization; add expressive ghost notes and organic phrasing")
        if timing_sig > 0 and self.human_timing_anchor:
            modifiers.append("preserve the performer's original tempo fluctuations and rubato")
        if busy_sig > 0:
            role_txt = clean_role or "instrument"
            modifiers.append(f"keep {role_txt} phrasing simpler, less busy, with strong purposeful rests")
        if space_sig > 0:
            modifiers.append("leave generous negative space so human vocals and lead instruments breathe")
        if warm_sig > 0:
            modifiers.append("use warm analog tone with gentle high-frequency roll-off and tape smoothness")
        if simple_sig > 0:
            modifiers.append("add tasteful melodic movement and syncopated fills on phrase turnarounds")
        if loved_sig > 0:
            modifiers.append("stay faithful to the user's favored groove feel and pocket")

        modifiers.append("always land on non-destructive take lanes and never overwrite human recordings")

        dsp_params = {
            "humanize_ms": humanize_ms,
            "swing_amount": swing_amount,
            "timing_drift_follow": timing_drift_follow,
            "density_cap": density_cap,
            "dynamics_preserve": dynamics_preserve,
            "velocity_jitter": velocity_jitter,
            "warmth_tilt_db": warmth_tilt_db,
            "space_ratio": space_ratio,
            "hypnojam_audio_follow": hj_audio_follow,
            "hypnojam_creativity": hj_creativity,
            "hypnojam_role_strength": hj_role_strength,
        }

        learned_summary = self.summarize_learned_preferences(role=clean_role or None)
        return {
            "schema_version": self.schema_version,
            "artist_id": self.artist_id,
            "project_id": self.project_id,
            "tool": clean_tool,
            "role": clean_role or None,
            "human_feel_preserve": round(feel, 4),
            "ai_support_level": self.ai_support_level,
            "keep_vibrato": self.keep_vibrato,
            "keep_breath": self.keep_breath,
            "human_timing_anchor": self.human_timing_anchor,
            "prompt_modifiers": modifiers,
            "prompt_suffix": "; ".join(modifiers),
            "dsp_params": dsp_params,
            "learned_summary": learned_summary,
            "tag_counts": raw_counts,
            "feedback_count": len(self.feedback_log),
            "non_destructive": True,
        }


def get_profile(
    artist_id: str = "default",
    project_id: str = "default",
    base_dir: str | Path | None = None,
) -> HumanFeelProfile:
    """Convenience constructor returning a loaded HumanFeelProfile."""
    return HumanFeelProfile(artist_id=artist_id, project_id=project_id, base_dir=base_dir)


def update_profile(
    artist_id: str,
    project_id: str,
    mutate: Callable[[HumanFeelProfile], Any],
    base_dir: str | Path | None = None,
) -> HumanFeelProfile:
    """Atomic load -> ``mutate(profile)`` -> save for one artist + project; returns the saved profile."""
    with _LOCK:
        profile = get_profile(artist_id=artist_id, project_id=project_id, base_dir=base_dir)
        profile.update(mutate)
        return profile


def forget_feedback(ids: set[str], base_dir: str | Path | None = None) -> int:
    """Take feedback entries out of every saved profile by id (Memory & Tastes: Forget). Returns how many went."""
    base = Path(base_dir) if base_dir is not None else _default_base_dir()
    n = 0
    for f in sorted((base / "human_profiles").glob("*/*.json")):
        with _LOCK:
            prof = HumanFeelProfile(artist_id=f.parent.name, project_id=f.stem, base_dir=base)
            hits = sum(1 for e in prof.feedback_log if e.get("id") in ids)
            if not hits:
                continue
            n += hits

            def mutate(p: HumanFeelProfile) -> None:
                p.feedback_log = [e for e in p.feedback_log if e.get("id") not in ids]

            prof.update(mutate)
    return n


def _save_failed(exc: OSError) -> tuple[int, dict[str, Any]]:
    return 500, {"ok": False, "error": f"Could not save to disk: {exc.strerror or type(exc).__name__}"}


def _q_param(query: dict[str, Any] | None, key: str, default: str = "") -> str:
    if not isinstance(query, dict) or key not in query:
        return default
    val = query[key]
    if isinstance(val, (list, tuple)):
        return str(val[0]) if val else default
    return str(val) if val is not None else default


# ---------------------------------------------------------------------------
# Studio HTTP Route Dispatchers (for wiring into daw.py)
# ---------------------------------------------------------------------------

def handle_get(
    path: str,
    query: dict[str, Any] | None = None,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch GET /api/daw/human-feel/* routes."""
    if not path.startswith("/api/daw/human-feel"):
        return None
    artist_id = _q_param(query, "artist_id", "default")
    project_id = _q_param(query, "project_id", "default")
    tool = _q_param(query, "tool", "generate")
    role = _q_param(query, "role", "") or None

    profile = get_profile(artist_id=artist_id, project_id=project_id, base_dir=base_dir)
    guidance = profile.compute_prompt_guidance(tool=tool, role=role)

    if path in ("/api/daw/human-feel", "/api/daw/human-feel/profile"):
        return 200, {
            "ok": True,
            "profile": profile.to_dict(),
            "guidance": guidance,
            "learned_summary": guidance["learned_summary"],
            "support_levels": [
                {"id": k, "label": v["label"], "desc": v["desc"]}
                for k, v in _SUPPORT_PROFILES.items()
            ],
            "known_tags": list(KNOWN_FEEDBACK_TAGS),
        }

    if path == "/api/daw/human-feel/guidance":
        return 200, {"ok": True, "guidance": guidance}

    return 404, {"ok": False, "error": "not found"}


def handle_post(
    path: str,
    body: Any,
    *,
    base_dir: str | Path | None = None,
) -> tuple[int, dict[str, Any]] | None:
    """Dispatch POST /api/daw/human-feel/* routes.

    ``base_dir`` is for Python callers only. The storage folder is never read from ``body``.
    """
    if not path.startswith("/api/daw/human-feel"):
        return None
    if body is None:
        body = {}
    if not isinstance(body, dict):
        return 400, {"ok": False, "error": "request body must be a JSON object"}

    artist_id = str(body.get("artist_id") or "default")
    project_id = str(body.get("project_id") or "default")
    profile = get_profile(artist_id=artist_id, project_id=project_id, base_dir=base_dir)

    if path in ("/api/daw/human-feel", "/api/daw/human-feel/profile"):
        try:
            updated = profile.update_preferences(
                human_feel_preserve=body.get("human_feel_preserve"),
                ai_support_level=body.get("ai_support_level"),
                keep_vibrato=body.get("keep_vibrato"),
                keep_breath=body.get("keep_breath"),
                human_timing_anchor=body.get("human_timing_anchor"),
            )
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        except OSError as exc:
            return _save_failed(exc)
        guidance = profile.compute_prompt_guidance(
            tool=str(body.get("tool") or "generate"),
            role=body.get("role"),
        )
        return 200, {
            "ok": True,
            "profile": updated,
            "guidance": guidance,
            "learned_summary": guidance["learned_summary"],
        }

    if path == "/api/daw/human-feel/feedback":
        tool = str(body.get("tool") or "generate")
        action_id = str(body.get("action_id") or "")
        rating = body.get("rating", 0)
        tags = body.get("tags")
        context = body.get("context") if isinstance(body.get("context"), dict) else {}
        note = str(body.get("note") or "")
        try:
            entry = profile.record_feedback(
                tool=tool,
                action_id=action_id,
                rating=rating,
                tags=tags,
                context=context,
                note=note,
            )
        except OSError as exc:
            return _save_failed(exc)
        role = context.get("role") or body.get("role")
        guidance = profile.compute_prompt_guidance(tool=tool, role=role)
        return 200, {
            "ok": True,
            "entry": entry,
            "profile": profile.to_dict(),
            "guidance": guidance,
            "learned_summary": guidance["learned_summary"],
        }

    return 404, {"ok": False, "error": "not found"}
