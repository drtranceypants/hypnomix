"""Plug-in updates (hypnomix/app/plugin_updates.py): only installed parts, old files backed up, never a downgrade.
Everything points into a temporary folder: the User Library, the HypnoMix home, REAPER's folder and the device templates."""
import json, os, tempfile, unittest
from pathlib import Path
from unittest import mock

from hypnomix import install as I
from hypnomix.app import device as D
from hypnomix.app import engine_addon as EA
from hypnomix.app import plugin_updates as PU
from hypnomix.app import update as UP
from hypnomix.core import paths
from hypnomix.reaper import probes
from tests.test_entrancerdevice import _write_fake_template


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.r = Path(self.td.name)
        self.lib = self.r / "User Library"
        self.home = self.r / "home"
        tpl = _write_fake_template(self.r / "Max Audio Effect.amxd")
        self.engine = dict(installed="", bundled=False, needs_update=False, available=True)
        self.installs = []
        patches = [mock.patch.object(I, "user_library", lambda: self.lib),
                   mock.patch.object(paths, "HOME", self.home),
                   mock.patch.object(D, "template", lambda: tpl),
                   mock.patch.object(UP, "STATE", self.home / "update.json"),
                   mock.patch.object(UP, "current", lambda: "2.0.0"),
                   mock.patch.object(EA, "state", lambda: dict(self.engine)),
                   mock.patch.object(EA, "start_install", lambda: self.installs.append(1)),
                   mock.patch.dict(os.environ, {"HYPNOMIX_REAPER_RESOURCES": str(self.r / "REAPER"), "HYPNOMIX_PORT": ""})]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        PU._cache.update(at=0.0, items=None)
        self.fx = self.lib / "Presets" / "Audio Effects" / "Max Audio Effect"

    def status(self):
        return {i["id"]: i["status"] for i in PU.state(fresh=True)["items"]}

    def install_entrancer(self):
        from hypnomix.app import entrancerdevice as E
        return E.build(self.fx / "HypnoMix Entrancer")


class PluginUpdateTests(Base):
    def test_nothing_installed_nothing_added(self):
        res = PU.update_all()
        self.assertEqual((res["items"], res["updated"], res["failed"]), ([], [], []))
        self.assertFalse(self.lib.exists())
        self.assertFalse((self.r / "REAPER").exists())

    def test_old_device_is_updated_and_the_old_copy_kept(self):
        folder = self.install_entrancer()
        js = folder / "hypnomix_entrancer_chain.js"
        new = js.read_bytes()
        self.assertEqual(self.status(), {"live-entrancer": "current"})
        js.write_bytes(b"// old\n")
        self.assertEqual(self.status(), {"live-entrancer": "outdated"})
        res = PU.update_all()
        self.assertEqual((res["updated"], res["failed"], res["restart"]), (["HypnoMix Entrancer"], [], ["Live"]))
        self.assertEqual(js.read_bytes(), new)
        self.assertEqual(res["outdated"], [])
        kept = list((self.home / "backups").glob("plugins */HypnoMix Entrancer/hypnomix_entrancer_chain.js"))
        self.assertEqual([k.read_bytes() for k in kept], [b"// old\n"])
        self.assertEqual(list(folder.glob("*.new")), [])

    def test_a_part_a_newer_app_updated_is_left_alone(self):
        folder = self.install_entrancer()
        (folder / "hypnomix_entrancer_chain.js").write_bytes(b"// from the future\n")
        self.home.mkdir(parents=True, exist_ok=True)
        (self.home / "plugins.json").write_text(json.dumps({"live-entrancer": "2.1.0"}), encoding="utf-8")
        self.assertEqual(self.status(), {"live-entrancer": "newer"})
        self.assertEqual(PU.update_all()["updated"], [])
        self.assertEqual((folder / "hypnomix_entrancer_chain.js").read_bytes(), b"// from the future\n")

    def test_a_device_that_cannot_be_made_is_reported_and_left_alone(self):
        folder = self.install_entrancer()
        before = (folder / "HypnoMix Entrancer.amxd").read_bytes()
        with mock.patch.object(D, "template", lambda: None):
            self.assertEqual(self.status(), {"live-entrancer": "unknown"})
            self.assertEqual(PU.update_all()["updated"], [])
        self.assertEqual((folder / "HypnoMix Entrancer.amxd").read_bytes(), before)

    def test_reaper_effects_and_remote_script(self):
        d = probes.resource_dir() / "Effects" / "hypnomix"
        d.mkdir(parents=True)
        (d / "hypnomix_main.jsfx").write_text("desc:old\n", encoding="utf-8")
        osc = self.lib / "Remote Scripts" / "AbletonOSC"
        osc.mkdir(parents=True)
        (osc / "__init__.py").write_text("# old\n", encoding="utf-8")
        self.assertEqual(self.status(), {"reaper": "outdated", "abletonosc": "outdated"})
        res = PU.update_all()
        self.assertEqual(res["failed"], [])
        self.assertEqual(res["restart"], ["REAPER", "Live"])
        self.assertEqual(self.status(), {"reaper": "current", "abletonosc": "current"})
        self.assertTrue(list((self.home / "backups").glob("plugins */hypnomix/hypnomix_main.jsfx")))
        self.assertTrue(list((self.home / "backups").glob("AbletonOSC (backup *")))

    def test_added_engine_is_fetched_but_a_built_in_one_is_not_listed(self):
        self.engine.update(installed="0.5.1", needs_update=True)
        self.assertEqual(self.status(), {"engine": "outdated"})
        PU.update_all()
        self.assertEqual(self.installs, [1])
        self.engine.update(bundled=True)
        self.assertEqual(self.status(), {})

    def test_later_hides_until_something_else_goes_out_of_date(self):
        folder = self.install_entrancer()
        (folder / "hypnomix_entrancer_chain.js").write_bytes(b"// old\n")
        PU._cache.update(items=None)
        self.assertTrue(PU.skip()["skipped"])
        self.engine.update(installed="0.5.1", needs_update=True)
        self.assertFalse(PU.state(fresh=True)["skipped"])


class NativeUpdateTests(unittest.TestCase):
    def test_a_partly_updated_native_plugin_is_a_failure_that_names_the_format(self):
        from hypnomix.app import native_plugins as NP
        res = dict(installed=[], failed=[], skipped=[], backup="", note="",
                   partial=[dict(name="HypnoBass", installed_formats=["CLAP"], failed_formats={"VST3": "in use"})])
        with mock.patch.object(NP, "install", return_value=res):
            with self.assertRaises(RuntimeError) as cm:
                PU._update_native("native:hypnobass", None)
        self.assertIn("VST3 (in use)", str(cm.exception))

    def test_a_whole_native_update_passes(self):
        from hypnomix.app import native_plugins as NP
        res = dict(installed=["HypnoBass"], failed=[], partial=[], skipped=[], backup="", note="")
        with mock.patch.object(NP, "install", return_value=res):
            PU._update_native("native:hypnobass", None)


class AfterAppUpdateTests(Base):
    """"Update app and plug-ins": remembered by the old version, done by the new one, once."""

    def setUp(self):
        super().setUp()
        folder = self.install_entrancer()
        self.js = folder / "hypnomix_entrancer_chain.js"
        self.js.write_bytes(b"// old\n")
        UP.save({"latest": "2.1.0"})
        UP.settings({"plugins_after": True})

    def test_waits_until_the_new_version_is_running(self):
        self.assertIsNone(UP.apply_pending())
        self.assertEqual(self.js.read_bytes(), b"// old\n")
        self.assertTrue(UP.view()["plugins_after"])

    def test_runs_once_on_the_new_version_and_says_what_it_did(self):
        with mock.patch.object(UP, "current", lambda: "2.1.0"):
            self.assertEqual(UP.apply_pending()["updated"], ["HypnoMix Entrancer"])
            self.assertNotEqual(self.js.read_bytes(), b"// old\n")
            self.assertEqual(UP.view()["plugins_result"]["updated"], ["HypnoMix Entrancer"])
            self.assertFalse(UP.view()["plugins_after"])
            self.assertIsNone(UP.apply_pending())
            self.assertIsNone(UP.settings({"seen_result": True})["plugins_result"])

    def test_later_cancels_it(self):
        UP.settings({"skip": True})
        with mock.patch.object(UP, "current", lambda: "2.1.0"):
            self.assertIsNone(UP.apply_pending())


class RouteTests(Base):
    def test_routes(self):
        self.assertEqual(UP.handle_get("/api/update/plugins", {})[1]["items"], [])
        self.assertEqual(UP.handle_post("/api/update/plugins", {})[1]["updated"], [])
        self.assertFalse(UP.handle_post("/api/update/plugins", {"skip": True})[1]["skipped"])


if __name__ == "__main__":
    unittest.main()
