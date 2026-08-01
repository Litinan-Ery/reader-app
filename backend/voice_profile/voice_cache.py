"""Voice profile cache management.

Manages voice profiles stored in ~/.reader/voice_profiles/index.json.
Each profile has a unique SHA256-based ID with 'vp_' prefix and tracks
reference audio files, selected segments, and readiness state.
"""

import hashlib
import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import VOICE_CACHE_DIR


def _ensure_dir(path):
    """Create directory if it does not exist."""
    Path(path).mkdir(parents=True, exist_ok=True)


def _make_profile_id(name, timestamp=None):
    """Generate a deterministic profile ID from name and timestamp.

    Format: vp_<sha256_hex[:16]>
    """
    ts = timestamp or time.time()
    raw = "%s:%s:%s" % (name, ts, uuid.uuid4().hex)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return "vp_" + digest[:16]


class VoiceCache:
    """Manages voice profile storage and retrieval.

    Profiles are stored as JSON records in
    ~/.reader/voice_profiles/index.json. Reference audio files are
    copied into the profile directory to ensure they persist.
    """

    def __init__(self, cache_dir=None):
        """Initialize the voice cache.

        Args:
            cache_dir: Optional override for the cache directory.
                Defaults to VOICE_CACHE_DIR from config.
        """
        self._cache_dir = cache_dir or VOICE_CACHE_DIR
        self._index_path = os.path.join(self._cache_dir, "index.json")
        _ensure_dir(self._cache_dir)
        self._ensure_index()

    # ------------------------------------------------------------------
    # Index I/O
    # ------------------------------------------------------------------
    def _ensure_index(self):
        """Create the index file if it does not exist."""
        if not os.path.exists(self._index_path):
            self._write_index({"profiles": {}})

    def _read_index(self):
        """Read the full index from disk. Returns dict with 'profiles' key."""
        try:
            with open(self._index_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, FileNotFoundError):
            data = {"profiles": {}}
        if not isinstance(data, dict):
            data = {"profiles": {}}
        if "profiles" not in data:
            data["profiles"] = {}
        return data

    def _write_index(self, data):
        """Atomically write the index to disk."""
        tmp_path = self._index_path + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self._index_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def create_profile(self, name, ref_files, consent):
        """Create a new voice profile.

        Args:
            name: Human-readable profile name.
            ref_files: List of paths to reference audio files.
            consent: Boolean indicating user consent for voice cloning.

        Returns:
            dict with profile data including the generated ID.
        """
        profile_id = _make_profile_id(name)
        profile_dir = os.path.join(self._cache_dir, profile_id)
        _ensure_dir(profile_dir)

        # Copy reference files into the profile directory
        stored_refs = []
        for i, src_path in enumerate(ref_files):
            if not os.path.isfile(src_path):
                continue
            ext = os.path.splitext(src_path)[1] or ".wav"
            dst_name = "ref_%02d%s" % (i, ext)
            dst_path = os.path.join(profile_dir, dst_name)
            shutil.copy2(src_path, dst_path)
            stored_refs.append({
                "original": src_path,
                "stored": dst_path,
                "name": dst_name,
            })

        profile = {
            "id": profile_id,
            "name": name,
            "consent": bool(consent),
            "created_at": time.time(),
            "updated_at": time.time(),
            "reference_files": stored_refs,
            "segments": [],
            "ready": False,
            "model_size": None,    # "0.6b" | "1.7b" | None
            "audio_dir": profile_dir,
        }

        data = self._read_index()
        data["profiles"][profile_id] = profile
        self._write_index(data)

        return dict(profile)

    def get_profile(self, profile_id):
        """Retrieve a profile by ID.

        Args:
            profile_id: The profile ID (e.g. "vp_abc123...").

        Returns:
            dict profile data or None if not found.
        """
        if not profile_id or not profile_id.startswith("vp_"):
            return None
        data = self._read_index()
        return data["profiles"].get(profile_id)

    def list_profiles(self):
        """List all stored profiles.

        Returns:
            List of profile dicts, sorted by created_at descending.
        """
        data = self._read_index()
        profiles = list(data["profiles"].values())
        profiles.sort(key=lambda p: p.get("created_at", 0), reverse=True)
        return profiles

    def update_segments(self, profile_id, segments):
        """Store selected reference segments for a profile.

        Args:
            profile_id: The profile ID.
            segments: List of segment dicts from segment_selector.

        Returns:
            Updated profile dict or None if profile not found.
        """
        data = self._read_index()
        profile = data["profiles"].get(profile_id)
        if profile is None:
            return None

        profile["segments"] = list(segments)
        profile["updated_at"] = time.time()
        data["profiles"][profile_id] = profile
        self._write_index(data)
        return dict(profile)

    def mark_ready(self, profile_id, model_size):
        """Mark a profile as ready for TTS use.

        Args:
            profile_id: The profile ID.
            model_size: Str identifying the model ("0.6b" or "1.7b").

        Returns:
            Updated profile dict or None if profile not found.
        """
        data = self._read_index()
        profile = data["profiles"].get(profile_id)
        if profile is None:
            return None

        profile["ready"] = True
        profile["model_size"] = str(model_size)
        profile["updated_at"] = time.time()
        data["profiles"][profile_id] = profile
        self._write_index(data)
        return dict(profile)

    def delete_profile(self, profile_id):
        """Delete a profile and its reference audio files.

        Args:
            profile_id: The profile ID.

        Returns:
            True if deleted, False if not found.
        """
        data = self._read_index()
        if profile_id not in data["profiles"]:
            return False

        profile = data["profiles"].pop(profile_id)
        self._write_index(data)

        # Remove profile directory
        profile_dir = profile.get("audio_dir", "")
        if profile_dir and os.path.isdir(profile_dir):
            shutil.rmtree(profile_dir, ignore_errors=True)

        return True
