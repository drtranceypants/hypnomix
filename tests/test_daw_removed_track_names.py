"""The engine holds a track it wrote out as a stem until the session closes, and its name with it. A track that is about to
be removed gives its name up first, so the next one can have it (Engine._give_up_names in app/daw.py)."""
import json
import unittest
from unittest import mock

from hypnomix.app import daw as DW


class FakeSession:
    """tracks_list, track_rename, track_remove and stems_export of an engine that keeps names like the real one."""

    def __init__(self):
        self.tracks, self.held, self.refuse, self.calls = {"5": "New Beat", "6": "Keys"}, set(), False, []

    def post(self, url, payload, timeout=None):
        m = json.loads(payload) if isinstance(payload, (bytes, str)) else payload
        name, args = m["params"]["name"], m["params"].get("arguments") or {}
        self.calls.append(name)
        ok = {}
        if name == "stems_export":
            self.held |= set(args["tracks"])
        elif name == "tracks_list":
            ok = {"tracks": [{"id": i, "name": n} for i, n in self.tracks.items()]}
        elif name == "track_rename":
            self.tracks[args["id"]] = args["newName"]
        elif name == "track_remove":
            if self.refuse or args.get("confirm") is not True:
                return 200, json.dumps({"jsonrpc": "2.0", "id": m.get("id"), "error": {"code": -32602, "message": "refused"}}).encode()
            gone = self.tracks.pop(args["track_id"])
            if args["track_id"] in self.held:
                self.stuck = gone
        elif name == "group_list":
            ok = {"groups": [{"groupId": "8", "busId": "9", "members": [{"trackId": "5"}, {"trackId": "6"}]}]}
        elif name == "group_delete" or (name == "group_remove" and len(args["track_ids"]) == 2):
            self.stuck = self.tracks.pop("9")
        body = {"content": [{"type": "text", "text": json.dumps(ok)}], "structuredContent": ok}
        return 200, json.dumps({"jsonrpc": "2.0", "id": m.get("id"), "result": body}).encode()


class RemovedTrackNames(unittest.TestCase):
    def setUp(self):
        self.eng = DW.Engine()
        self.eng.mode, self.eng.state, self.eng.port = "engine", "running", 49123
        self.fake = FakeSession()
        p = mock.patch.object(DW, "post_json", side_effect=self.fake.post)
        p.start()
        self.addCleanup(p.stop)

    def call(self, name, **args):
        return self._item(name, args)

    def _item(self, name, args, send=True):
        m = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
        return self.eng._rpc_send(self.eng.url(), m, 8.0, 0) if send else m

    def test_the_name_is_free_once_the_track_is_gone(self):
        self.call("stems_export", tracks=["5"], folder="/x")
        self.call("track_remove", track_id="5", confirm=True)
        self.assertNotIn("5", self.fake.tracks)
        self.assertEqual(self.fake.stuck, "New Beat (removed 5)")

    def test_nothing_is_renamed_while_no_stem_was_written(self):
        self.call("track_remove", track_id="5", confirm=True)
        self.assertNotIn("track_rename", self.fake.calls)

    def test_a_track_that_stays_keeps_its_name(self):
        self.call("stems_export", tracks=["5"], folder="/x")
        self.call("track_remove", track_id="5")                      # without confirm the engine refuses
        self.assertNotIn("track_rename", self.fake.calls)
        self.fake.refuse = True
        self.call("track_remove", track_id="5", confirm=True)
        self.assertEqual(self.fake.tracks["5"], "New Beat")

    def test_in_a_batch_too(self):
        self.call("stems_export", tracks=["5", "6"], folder="/x")
        batch = [self._item("track_remove", {"track_id": t, "confirm": True}, send=False) for t in ("5", "6")]
        self.eng._rpc_send(self.eng.url(), batch, 8.0, 0)
        self.assertEqual(self.fake.tracks, {})
        self.assertEqual(self.fake.stuck, "Keys (removed 6)")

    def test_a_group_that_is_taken_apart_frees_the_name_of_its_channel(self):
        for tool, more in (("group_delete", {}), ("group_remove", {"track_ids": ["5", "6"]})):
            with self.subTest(tool):
                self.fake.tracks["9"] = "Band"
                self.call("stems_export", tracks=["5", "9"], folder="/x")
                self.call(tool, group_id="8", confirm=True, **more)
                self.assertEqual(self.fake.stuck, "Band (removed 9)")

    def test_a_group_that_stays_keeps_the_name_of_its_channel(self):
        self.fake.tracks["9"] = "Band"
        self.call("stems_export", tracks=["9"], folder="/x")
        self.call("group_remove", group_id="8", track_ids=["5"], confirm=True)
        self.assertEqual(self.fake.tracks["9"], "Band")


if __name__ == "__main__":
    unittest.main()
