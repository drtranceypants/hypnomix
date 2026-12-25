"""Tests for copy-on-write audio cloning, transcode caching, fasttest cleanup, and Disk Care APFS dedup."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from hypnomix.app import daw, diskcare
from hypnomix.core import cow, tmp
from tests._fixtures import FixtureCase


class CowAndDiskCare(FixtureCase):
    def test_cow_clone_or_copy_and_dedup(self):
        tmp_path = self.tmp_path
        blob = b"RIFF" + os.urandom(200_000)
        a = tmp_path / "stem_a.wav"
        b = tmp_path / "stem_b.wav"
        a.write_bytes(blob)

        mode = cow.clone_or_copy(a, b)
        assert b.read_bytes() == blob
        if sys.platform == "darwin":
            assert mode == "cloned"

        old = time.time() - 7200
        os.utime(a, (old, old))
        os.utime(b, (old, old))

        res = cow.dedup_audio_tree(tmp_path, apply=True, min_bytes=100_000, active_s=3600)
        assert res["ok"] is True
        # Windows cannot share the bytes of two files: nothing is scanned there, and the answer has the same keys.
        found = 1 if cow.cow_supported() else 0
        assert res["duplicate_groups"] == found
        assert res["duplicate_files"] == found
        if sys.platform == "darwin":
            assert res["cloned_files"] == 1
            assert res["errors"] == 0
        assert b.read_bytes() == blob
        assert abs(b.stat().st_mtime - old) < 1.0

    def test_dedup_answers_with_the_same_keys_where_files_cannot_be_shared(self):
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        for n in ("a.wav", "b.wav"):
            (tmp_path / n).write_bytes(b"RIFF" + b"x" * 200_000)
        full = cow.dedup_audio_tree(tmp_path, active_s=0)
        missing = cow.dedup_audio_tree(tmp_path / "gone", active_s=0)
        monkeypatch.setattr(cow, "cow_supported", lambda: False)
        unsupported = cow.dedup_audio_tree(tmp_path, apply=True, active_s=0)
        assert set(unsupported) == set(missing) == set(full)
        assert unsupported["supported"] is False
        assert unsupported["duplicate_groups"] == unsupported["cloned_files"] == 0

    def test_daw_copy_or_link_file_uses_cow_without_burning_budget(self):
        tmp_path = self.tmp_path
        src = tmp_path / "src.wav"
        dst = tmp_path / "dst.wav"
        src.write_bytes(b"A" * 200_000)

        budget = {"remaining": 50_000}
        daw._copy_or_link_file(src, dst, budget)
        assert dst.exists()
        assert dst.read_bytes() == src.read_bytes()
        if sys.platform == "darwin":
            assert not dst.is_symlink()
            assert budget["remaining"] == 50_000

    def test_tmp_recognizes_fasttest_folders(self):
        assert tmp.OWN.match("hypnomix-fasttest-abcd1234") is not None

    def test_diskcare_run_dedups_hypnomix_projects(self):
        tmp_path, monkeypatch = self.tmp_path, self.monkeypatch
        home = tmp_path / "home"
        proj = home / "Music" / "HypnoMix" / "DemoSong" / "interchange" / "DemoSong" / "audiofiles"
        proj.mkdir(parents=True)
        blob = b"RIFF" + os.urandom(150_000)
        f1 = proj / "vox-1%L.wav"
        f2 = proj / "vox-2%L.wav"
        f1.write_bytes(blob)
        f2.write_bytes(blob)
        old = time.time() - 7200
        os.utime(f1, (old, old))
        os.utime(f2, (old, old))

        monkeypatch.setenv("HYPNOMIX_USER_HOME", str(home))
        monkeypatch.setenv("HYPNOMIX_HOME", str(tmp_path / "hx"))
        monkeypatch.setenv("HYPNOMIX_APP_HOME", str(home / "Documents" / "Hypnomix"))

        view = diskcare.run("by hand")
        dedup = view["last"]["dedup"]
        if sys.platform == "darwin":
            assert dedup["supported"] is True
            assert dedup["cloned_files"] == 1
            assert dedup["errors"] == 0
        assert f1.read_bytes() == blob
        assert f2.read_bytes() == blob
