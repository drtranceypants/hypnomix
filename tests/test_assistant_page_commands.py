"""The chat never calls an engine tool that damages the song when the DAW page has a command that does the same right: it
says which command (daw_assist.page_command_problem, in both ways the chat reaches the engine)."""
import unittest

from hypnomix.app import daw_app_tools as DAT
from hypnomix.app import daw_assist as DA


class Engine:
    def __init__(self, tempos=1, meters=1):
        self.map = {"tempos": [{"bpm": 120}] * tempos, "meters": [{"divisionsPerBar": 4}] * meters}
        self.ran = []

    def connected(self):
        return True

    def call(self, _method, params, timeout=20.0):
        name, args = params["name"], params.get("arguments") or {}
        if name == "tempo_get_map":
            return {"structuredContent": self.map}
        if name == "track_get_info":
            return {"structuredContent": {"id": args["id"], "type": {"1": "audio_track", "2": "midi_track"}[args["id"]]}}
        self.ran.append(name)
        return {"structuredContent": {"ok": True}}

    def read(self, name, args):
        return self.call("tools/call", {"name": name, "arguments": args})["structuredContent"]


class PageCommands(unittest.TestCase):
    def test_time_among_tempo_changes_is_left_to_the_page(self):
        for tool, command in (("session_insert_time", "Insert Silence"), ("session_delete_time", "Delete Time")):
            for e in (Engine(tempos=2), Engine(meters=2)):
                with self.subTest(tool=tool, map=e.map):
                    self.assertIn(command, DA.page_command_problem(tool, {}, e.read))
            self.assertEqual(DA.page_command_problem(tool, {}, Engine().read), "")          # one tempo: the tool is right

    def test_flatten_and_the_freeze_of_a_midi_track_name_the_track_menu(self):
        e = Engine()
        self.assertIn("Bounce Track in Place", DA.page_command_problem("track_flatten", {"track_id": "1"}, e.read))
        self.assertIn("Freeze Track", DA.page_command_problem("track_freeze", {"track_id": "2"}, e.read))
        self.assertEqual(DA.page_command_problem("track_freeze", {"track_id": "1"}, e.read), "")

    def test_a_direct_call_and_a_batch_are_refused_before_anything_ran(self):
        e = Engine(tempos=3)
        fader = {"tool": "track_set_fader_db", "arguments": {"id": "1", "db": -2}}
        time = {"tool": "session_insert_time", "arguments": {"at_bar": 2, "length_bars": 2}}
        for action, params in (("engine_call_tool", time), ("run_batch", {"steps": [fader, time]})):
            with self.subTest(action=action):
                with self.assertRaisesRegex(ValueError, "Insert Silence"):
                    DAT.execute(action, params, engine=e)
        self.assertEqual(e.ran, [])


if __name__ == "__main__":
    unittest.main()
