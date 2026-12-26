"""Tests for copy-on-write audio cloning, transcode caching, fasttest cleanup, and Disk Care APFS dedup."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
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
        b.write_bytes(blob)                                  # a second real copy, with blocks of its own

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

    @unittest.skipUnless(sys.platform == "darwin", "Finder tags and the block look-up are macOS")
    def test_a_file_keeps_its_own_tags_and_permissions_and_is_shared_only_once(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-cow-") as td:
            a, b = Path(td) / "a.wav", Path(td) / "b.wav"
            blob = os.urandom(300_000)
            for p, tag, mode in ((a, "red", 0o644), (b, "blue", 0o600)):
                p.write_bytes(blob)
                subprocess.run(["xattr", "-w", "com.example.tag", tag, str(p)], check=True)
                p.chmod(mode)
                os.utime(p, (1_600_000_000, 1_600_000_000))
            self.assertFalse(cow.share_the_same_space(a, b))
            r = cow.dedup_audio_tree(td, apply=True)
            if not r["supported"]:
                self.skipTest("this disk cannot share blocks")
            self.assertEqual(r["cloned_files"], 1)
            self.assertEqual((a.read_bytes(), b.read_bytes()), (blob, blob))
            tag = subprocess.run(["xattr", "-p", "com.example.tag", str(b)], capture_output=True, text=True, encoding="utf-8").stdout.strip()
            self.assertEqual((tag, b.stat().st_mode & 0o777, int(b.stat().st_mtime)), ("blue", 0o600, 1_600_000_000))
            self.assertTrue(cow.share_the_same_space(a, b))
            self.assertEqual(cow.dedup_audio_tree(td, apply=True)["duplicate_files"], 0)       # the next clean leaves them alone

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

    @unittest.skipUnless(cow.cow_supported(), "nothing is shared on this system")
    def test_a_file_written_to_while_others_are_compared_keeps_the_new_sound(self):
        with tempfile.TemporaryDirectory(prefix="hypnomix-cow-") as td:
            a, b = Path(td) / "a.wav", Path(td) / "b.wav"
            for p in (a, b):
                p.write_bytes(b"R" * 300_000)
                os.utime(p, (1_600_000_000, 1_600_000_000))
            real = cow._sha256_file

            def hashed(p):
                out = real(p)
                if p.name == "b.wav":
                    p.write_bytes(b"N" * 300_000)                    # a take lands in the file just after it was read
                return out
            self.monkeypatch.setattr(cow, "_sha256_file", hashed)
            cow.dedup_audio_tree(td, apply=True)
            self.assertEqual(b.read_bytes(), b"N" * 300_000)

    def test_sharing_stops_when_a_recording_begins_and_leaves_online_only_files_alone(self):
        for n in ("a.wav", "b.wav"):
            (self.tmp_path / n).write_bytes(b"RIFF" + b"x" * 200_000)
        read = []
        real = cow._sha256_file
        self.monkeypatch.setattr(cow, "_sha256_file", lambda p: read.append(p) or real(p))
        cow.dedup_audio_tree(self.tmp_path, apply=True, active_s=0, stop=lambda: True)
        self.assertEqual(read, [])
        self.monkeypatch.setattr(cow, "_in_the_cloud", lambda st: True)
        cow.dedup_audio_tree(self.tmp_path, apply=True, active_s=0)
        self.assertEqual(read, [])

    def test_a_copy_that_fails_in_the_middle_leaves_nothing_behind(self):
        src, dst = self.tmp_path / "s.wav", self.tmp_path / "d.wav"
        src.write_bytes(b"x" * 1000)

        def full(a, b):
            Path(b).write_bytes(b"x" * 10)
            raise OSError(28, "No space left on device")
        self.monkeypatch.setattr(cow, "try_clone_file", lambda *a, **k: False)
        self.monkeypatch.setattr(cow.shutil, "copy2", full)
        with self.assertRaises(OSError):
            cow.clone_or_copy(src, dst)
        self.assertEqual([p.name for p in self.tmp_path.iterdir()], ["s.wav"])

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
