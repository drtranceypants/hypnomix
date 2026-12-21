"""Dynamic, rating-gated Store AI Tool Registry for HypnoDAW AI features.

Reads ``hypnomix/store/catalogue.json`` live (via ``hypnomix.store.catalogue``) on every query so
any new free synth, instrument, sampler, or effect added to the HypnoMix Store is immediately
discoverable offline with zero network calls at app start:
  - Custom Instrument & FX Builder (``custom_instrument``, ``custom_fx``)
  - AI Assistant & Sound Design (``sound_design``, ``mpe``)
  - Remix Mode (``remix``)
  - AI Mixing & Mastering (``mixing``, ``mastering``)
  - Drum & Beat Creation (``drums``)

Strict quality & honesty gate (never pushes paid, mediocre, or silently unavailable tools):
  1. Free only by default (never suggests a paid plug-in without explicitly marking ``paid=True``)
  2. ``rating >= min_rating`` (default 4.6 / 5.0) and ``popularity >= min_popularity`` (default 80 / 100)
  3. Platform-compatible (on Apple-silicon Macs requires ``macos_arm64 is True``; on Windows/Linux
     flags that one-click Store installs are Mac-only so nothing unavailable is offered silently)
  4. Direct-installable method (``bundles``, ``pkg``, ``content``) unless ``allow_page=True``
  5. Not already installed locally (deduplicated against engine scanned plug-ins + store manifest)
"""
from __future__ import annotations

import platform as _platform
import re
import sys
from pathlib import Path
from typing import Any

from hypnomix.store import catalogue as C

DEFAULT_MIN_RATING = 4.6
DEFAULT_MIN_POPULARITY = 80

# Feature -> preferred Store kinds & bonus tags
FEATURE_PROFILES: dict[str, dict[str, Any]] = {
    "custom_instrument": {
        "kinds": ("synth", "instrument", "sfz instrument", "drum kit"),
        "boost_tags": ("synth", "wavetable", "analog", "fm", "subtractive", "mpe", "modular", "physical", "sampler", "sfz"),
    },
    "custom_fx": {
        "kinds": ("effect",),
        "boost_tags": ("distortion", "reverb", "delay", "filter", "tape", "saturation", "compressor", "eq", "chorus", "modulation", "gate"),
    },
    "sound_design": {
        "kinds": ("synth", "effect", "instrument"),
        "boost_tags": ("wavetable", "fm", "modular", "distortion", "reverb", "delay", "filter", "mpe", "saturation"),
    },
    "remix": {
        "kinds": ("synth", "effect", "instrument"),
        "boost_tags": ("wavetable", "distortion", "compressor", "slicer", "sampler", "reverb", "delay", "filter", "gate"),
    },
    "mixing": {
        "kinds": ("effect",),
        "boost_tags": ("mixing", "eq", "equalizer", "compressor", "tape", "saturation", "reverb", "delay", "analyzer"),
    },
    "mastering": {
        "kinds": ("effect",),
        "boost_tags": ("mastering", "limiter", "compressor", "eq", "loudness", "analyzer", "tape"),
    },
    "drums": {
        "kinds": ("drum kit", "instrument", "effect"),
        "boost_tags": ("drums", "kick", "sampler", "sequencer", "one-shots", "groove", "percussion"),
    },
    "mpe": {
        "kinds": ("synth", "instrument", "effect"),
        "boost_tags": ("mpe", "wavetable", "physical", "modular", "fm", "analog"),
    },
}

# Intent keywords -> semantic Store search tokens so natural prompts match precisely
INTENT_SYNONYMS: dict[str, tuple[str, ...]] = {
    "dubstep": ("wavetable", "fm", "distortion", "ott", "compressor", "filter", "subtractive", "synth"),
    "wobble": ("wavetable", "filter", "distortion", "ott", "synth"),
    "growl": ("wavetable", "fm", "distortion", "ott", "synth"),
    "riddim": ("wavetable", "fm", "distortion", "filter", "synth"),
    "brostep": ("wavetable", "fm", "distortion", "ott", "synth"),
    "reese": ("wavetable", "subtractive", "chorus", "distortion", "filter", "synth"),
    "bass": ("synth", "subtractive", "wavetable", "fm", "distortion", "compressor"),
    "808": ("synth", "kick", "drum", "distortion", "saturation"),
    "classic": ("analog", "subtractive", "chorus", "tape", "synth"),
    "analog": ("analog", "subtractive", "chorus", "tape", "synth"),
    "vintage": ("analog", "subtractive", "tape", "chorus", "reverb", "synth"),
    "pad": ("analog", "wavetable", "reverb", "chorus", "synth", "mpe"),
    "ambient": ("reverb", "delay", "wavetable", "shimmer", "chorus", "mpe"),
    "shimmer": ("reverb", "delay", "modulation"),
    "supersaw": ("wavetable", "subtractive", "chorus", "reverb", "synth"),
    "trance": ("wavetable", "subtractive", "reverb", "delay", "gate", "synth"),
    "acid": ("analog", "subtractive", "filter", "distortion", "synth"),
    "303": ("analog", "subtractive", "filter", "distortion", "synth"),
    "fm": ("fm", "synth", "mpe"),
    "ep": ("fm", "sfz", "piano", "tape", "chorus", "reverb"),
    "piano": ("piano", "sfz", "reverb", "tape"),
    "keys": ("piano", "fm", "analog", "sfz", "chorus", "tape"),
    "lofi": ("tape", "saturation", "reverb", "filter", "chorus", "piano"),
    "lo-fi": ("tape", "saturation", "reverb", "filter", "chorus", "piano"),
    "tape": ("tape", "saturation", "delay", "warm"),
    "modular": ("modular", "synth", "mpe", "instrument"),
    "eurorack": ("modular", "synth", "mpe"),
    "physical": ("physical", "mpe", "synth"),
    "custom": ("modular", "instrument", "synth", "distortion"),
    "dsp": ("modular", "instrument", "distortion"),
    "drum": ("drums", "kick", "sampler", "sequencer", "one-shots"),
    "kick": ("kick", "drums", "compressor", "distortion"),
    "vocal": ("reverb", "compressor", "eq", "delay", "pitch", "saturation"),
    "master": ("mastering", "limiter", "loudness", "compressor", "eq", "analyzer"),
    "guitar": ("distortion", "reverb", "delay", "chorus", "tape", "saturation"),
    "slicer": ("slicer", "sampler", "time-stretch"),
    "chop": ("slicer", "sampler", "gate"),
}

_TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9+-]*")
_FREE_LICENCES = frozenset(lic.lower() for lic in C.LICENCES)


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.findall(str(text or "").lower()) if len(t) >= 2]


def _detect_platform(override: str | None = None) -> str:
    if override:
        return str(override).strip().lower()
    if sys.platform == "darwin":
        arch = _platform.machine().lower()
        return "macos_arm64" if arch in ("arm64", "aarch64") else "macos_x64"
    if sys.platform.startswith("win"):
        return "windows"
    return "linux"


def _store_install_supported(plat: str) -> bool:
    """One-click Store installs (hypnomix.store.install) are macOS-only for now."""
    return plat in ("macos_arm64", "macos_x64")


def _is_paid_item(item: dict[str, Any]) -> bool:
    """True if an item is paid/commercial or lacks a recognized free/open-source licence."""
    if item.get("paid") is True:
        return True
    price = item.get("price")
    if isinstance(price, (int, float)) and not isinstance(price, bool) and float(price) > 0:
        return True
    if isinstance(price, str) and price.strip() and price.strip().lower() not in ("0", "$0", "free", "freeware"):
        return True
    lic = str(item.get("licence") or "").strip().lower()
    if not lic or lic in ("commercial", "paid", "trial", "demo", "subscription"):
        return True
    if lic not in _FREE_LICENCES and not item.get("open_source"):
        return True
    return False


def _platform_supported(item: dict[str, Any], plat: str) -> bool:
    if item.get("available") is False:
        return False
    if plat == "macos_arm64":
        return item.get("macos_arm64") is True
    # Content packs work cross-platform; macOS x64 requires explicit compatibility or formats
    if item.get("kind") in C.CONTENT_KINDS:
        return True
    if plat == "macos_x64":
        return item.get("macos_arm64") is not None and bool(item.get("formats"))
    return False


def _availability_info(item: dict[str, Any], plat: str) -> tuple[bool, str]:
    """Return (installable_in_store, plain-language availability note)."""
    method = str(item.get("method") or "").strip().lower()
    if item.get("available") is False:
        return False, "Unavailable in the HypnoMix Store right now."
    if _is_paid_item(item):
        return False, "Paid third-party plug-in (not included; build with built-in tools instead)."
    if not _store_install_supported(plat):
        return False, "Store one-click install is Mac-only for now; use built-in tools or install manually."
    if method == "page":
        return False, "Publisher website download only (no one-click Store install)."
    if method == "pkg":
        return True, "Free Store download (opens macOS Installer)."
    if method == "content":
        return True, "Free Store sound pack (direct install)."
    return True, "Free Store plug-in (direct install)."


def _store_installed_ids() -> set[str]:
    """Return store IDs currently installed in the local HypnoMix Store manifest."""
    try:
        from hypnomix.store import install as SI
        items = (SI.manifest() or {}).get("items")        # {store id: install record}, as the Store tab keeps it
        if isinstance(items, dict):
            return {str(k).strip().lower() for k in items.keys() if str(k).strip()}
    except Exception:
        pass
    return set()


def _is_installed(item: dict[str, Any], installed_ids: set[str], installed_norm_names: set[str]) -> bool:
    iid = str(item.get("id") or "").strip().lower()
    if iid and iid in installed_ids:
        return True
    name_norm = _norm(str(item.get("name") or ""))
    if not name_norm:
        return False
    for nm in installed_norm_names:
        if not nm:
            continue
        if name_norm == nm or name_norm in nm or (len(nm) >= 5 and nm in name_norm):
            return True
    return False


def _expand_tokens(prompt: str, extra_tags: list[str] | tuple[str, ...] | None = None) -> tuple[set[str], set[str]]:
    raw = set(_tokenize(prompt))
    if extra_tags:
        for tg in extra_tags:
            raw.update(_tokenize(str(tg)))
    expanded = set(raw)
    for tok in list(raw):
        for syn in INTENT_SYNONYMS.get(tok, ()):
            expanded.add(syn)
    return raw, expanded


def _score_item(
    item: dict[str, Any],
    *,
    raw_tokens: set[str],
    expanded_tokens: set[str],
    feature_cfg: dict[str, Any],
    want_mpe: bool = False,
) -> tuple[float, list[str]]:
    item_tags = {str(t).lower() for t in (item.get("tags") or [])}
    item_name_toks = set(_tokenize(str(item.get("name") or "")))
    item_about_toks = set(_tokenize(str(item.get("about") or "")))
    item_type_toks = set(_tokenize(str(item.get("plugin_type") or "")))
    item_kind = str(item.get("kind") or "").lower()

    score = 0.0
    reasons: list[str] = []

    # Direct name hit (e.g., user explicitly mentions "Surge" or "OTT")
    name_hits = raw_tokens & item_name_toks
    if name_hits:
        score += 45.0 + 10.0 * len(name_hits)
        reasons.append(f"matches requested tool ({', '.join(sorted(name_hits))})")

    # Exact prompt token match on tags/type/about
    direct_tag_hits = raw_tokens & item_tags
    if direct_tag_hits:
        score += 18.0 * len(direct_tag_hits)
        reasons.append(f"strong tag fit ({', '.join(sorted(direct_tag_hits)[:3])})")

    # Expanded semantic match on tags & plugin_type
    sem_tag_hits = (expanded_tokens - raw_tokens) & item_tags
    if sem_tag_hits:
        score += 9.5 * len(sem_tag_hits)
        if not direct_tag_hits:
            reasons.append(f"fits sound style ({', '.join(sorted(sem_tag_hits)[:3])})")

    type_hits = expanded_tokens & item_type_toks
    if type_hits:
        score += 6.0 * len(type_hits)

    about_hits = raw_tokens & item_about_toks
    if about_hits:
        score += 4.5 * min(4, len(about_hits))

    # Kind preference for this AI feature
    allowed_kinds = feature_cfg.get("kinds") or ()
    if allowed_kinds:
        if item_kind in allowed_kinds:
            idx = allowed_kinds.index(item_kind)
            score += max(4.0, 12.0 - 3.0 * idx)
        else:
            score -= 20.0

    # Feature boost tags
    boost_hits = expanded_tokens & item_tags & set(feature_cfg.get("boost_tags") or ())
    if boost_hits:
        score += 4.0 * min(3, len(boost_hits))

    # MPE bonus when user/controller wants expressive play
    if want_mpe and item.get("mpe"):
        score += 10.0
        reasons.append("supports MPE expression")

    # Quality tiebreaker (only applied when there is already real topical relevance)
    rating = float(item.get("rating") or 0.0)
    pop = float(item.get("popularity") or 0.0)
    if score > 0:
        score += (rating - 4.0) * 8.0 + (pop / 100.0) * 6.0
        if item.get("open_source"):
            score += 2.0

    return round(score, 2), reasons


def recommend_for_intent(
    prompt: str,
    *,
    feature: str = "custom_instrument",
    extra_tags: list[str] | tuple[str, ...] | None = None,
    installed_names: list[str] | tuple[str, ...] | set[str] | None = None,
    platform: str | None = None,
    min_rating: float = DEFAULT_MIN_RATING,
    min_popularity: int = DEFAULT_MIN_POPULARITY,
    allow_page: bool = False,
    allow_paid: bool = False,
    want_mpe: bool = False,
    limit: int = 3,
    catalogue_path: str | Path | None = None,
) -> dict[str, Any]:
    """Dynamically query ``catalogue.json`` offline and return high-rated, strong-fit Store upgrades.

    Never suggests a paid or unavailable plug-in without explicitly marking it; by default excludes
    paid items, page-only items, and incompatible platforms so every offer is honestly installable.
    """
    data = C.load(path=catalogue_path, check=False)
    all_items = list(data.get("items") or [])
    plat = _detect_platform(platform)
    store_ok = _store_install_supported(plat)
    feat_key = str(feature or "custom_instrument").strip().lower()
    feature_cfg = FEATURE_PROFILES.get(feat_key, FEATURE_PROFILES["custom_instrument"])

    raw_tokens, expanded_tokens = _expand_tokens(prompt, extra_tags)
    if "mpe" in raw_tokens or "push" in raw_tokens or "expressive" in raw_tokens:
        want_mpe = True

    installed_ids = _store_installed_ids()
    installed_norm = {_norm(n) for n in (installed_names or ()) if str(n or "").strip()}

    recommended: list[dict[str, Any]] = []
    already_installed: list[dict[str, Any]] = []

    for it in all_items:
        if not isinstance(it, dict):
            continue
        rating = float(it.get("rating") or 0.0)
        pop = int(it.get("popularity") or 0)
        method = str(it.get("method") or "").strip().lower()
        paid = _is_paid_item(it)
        if paid and not allow_paid:
            continue
        if not allow_page and method == "page":
            continue

        is_inst = _is_installed(it, installed_ids, installed_norm)
        # Already-installed tools may be detected on any platform; new Store offers require platform support
        if not is_inst and not _platform_supported(it, plat):
            continue

        score, reasons = _score_item(
            it,
            raw_tokens=raw_tokens,
            expanded_tokens=expanded_tokens,
            feature_cfg=feature_cfg,
            want_mpe=want_mpe,
        )
        # Require real topical relevance, not just kind match
        if score < 24.0:
            continue

        installable, avail_note = _availability_info(it, plat)
        entry = {
            "id": str(it.get("id") or ""),
            "name": str(it.get("name") or ""),
            "kind": str(it.get("kind") or ""),
            "plugin_type": str(it.get("plugin_type") or ""),
            "vendor": str(it.get("vendor") or ""),
            "rating": rating,
            "popularity": pop,
            "licence": str(it.get("licence") or ""),
            "open_source": bool(it.get("open_source")),
            "free": not paid,
            "paid": paid,
            "installable": installable,
            "availability_note": avail_note,
            "size": str(it.get("size") or ""),
            "formats": list(it.get("formats") or []),
            "mpe": bool(it.get("mpe")),
            "method": method,
            "tags": list(it.get("tags") or []),
            "about": str(it.get("about") or ""),
            "homepage": str(it.get("homepage") or ""),
            "fit_score": score,
            "fit_reason": "; ".join(reasons) if reasons else f"top-rated {it.get('kind', 'tool')} for this sound",
            "installed": is_inst,
        }
        if is_inst:
            already_installed.append(entry)
        elif rating >= float(min_rating) and pop >= int(min_popularity):
            if not store_ok and not allow_page:
                continue
            recommended.append(entry)

    recommended.sort(key=lambda x: (x["fit_score"], x["rating"], x["popularity"]), reverse=True)
    already_installed.sort(key=lambda x: (x["fit_score"], x["rating"], x["popularity"]), reverse=True)

    cap = max(1, min(10, int(limit or 3)))
    platform_note = "" if store_ok else "HypnoMix Store one-click installs are Mac-only for now; built-in tools work offline on every system."
    return {
        "ok": True,
        "feature": feat_key,
        "prompt": str(prompt or ""),
        "store_version": str(data.get("version") or ""),
        "total_catalogue_items": len(all_items),
        "store_install_supported": store_ok,
        "platform_note": platform_note,
        "quality_gate": {
            "min_rating": float(min_rating),
            "min_popularity": int(min_popularity),
            "platform": plat,
            "free_only": not allow_paid,
        },
        "recommended": recommended[:cap],
        "already_installed_matches": already_installed[:cap],
    }


def catalog_summary_for_ai(
    *,
    feature: str | None = None,
    installed_names: list[str] | tuple[str, ...] | set[str] | None = None,
    min_rating: float = DEFAULT_MIN_RATING,
    min_popularity: int = DEFAULT_MIN_POPULARITY,
    platform: str | None = None,
    catalogue_path: str | Path | None = None,
) -> dict[str, Any]:
    """Compact live inventory of high-rated free Store tools so HypnoDAW AI stays synced with the Store."""
    data = C.load(path=catalogue_path, check=False)
    all_items = list(data.get("items") or [])
    plat = _detect_platform(platform)
    store_ok = _store_install_supported(plat)
    installed_ids = _store_installed_ids()
    installed_norm = {_norm(n) for n in (installed_names or ()) if str(n or "").strip()}
    allowed_kinds = None
    if feature and str(feature).lower() in FEATURE_PROFILES:
        allowed_kinds = set(FEATURE_PROFILES[str(feature).lower()]["kinds"])

    top_tools: list[dict[str, Any]] = []
    for it in all_items:
        if not isinstance(it, dict):
            continue
        if _is_paid_item(it):
            continue
        if allowed_kinds and str(it.get("kind") or "").lower() not in allowed_kinds:
            continue
        if not _platform_supported(it, plat):
            continue
        rating = float(it.get("rating") or 0.0)
        pop = int(it.get("popularity") or 0)
        if rating < float(min_rating) or pop < int(min_popularity):
            continue
        installable, avail_note = _availability_info(it, plat)
        top_tools.append({
            "id": it.get("id"),
            "name": it.get("name"),
            "kind": it.get("kind"),
            "rating": rating,
            "popularity": pop,
            "licence": str(it.get("licence") or ""),
            "open_source": bool(it.get("open_source")),
            "free": True,
            "installable": installable,
            "availability_note": avail_note,
            "tags": list(it.get("tags") or [])[:5],
            "mpe": bool(it.get("mpe")),
            "size": it.get("size") or "",
            "installed": _is_installed(it, installed_ids, installed_norm),
        })
    top_tools.sort(key=lambda x: (x["rating"], x["popularity"]), reverse=True)
    return {
        "ok": True,
        "store_version": str(data.get("version") or ""),
        "total_catalogue_items": len(all_items),
        "store_install_supported": store_ok,
        "qualified_count": len(top_tools),
        "quality_gate": {"min_rating": float(min_rating), "min_popularity": int(min_popularity), "platform": plat},
        "tools": top_tools[:40],
    }
