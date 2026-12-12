"""The engine's ACE Reverb 'Room Size' runs 0.5 to 1.0 (checked against the real engine): a starter chain asking for less
was silently clamped, so what a built-in chain says must match what the engine can hold."""
import unittest

from hypnomix.app import daw_chains


class FactoryReverbRangeTests(unittest.TestCase):
    def test_room_size_is_inside_the_engine_range(self):
        seen = 0
        for chain in daw_chains.FACTORY:
            for dev in chain["devices"]:
                if dev["unique_id"] == "urn:ardour:a-reverb":
                    rs = dev["params"].get("Room size")
                    if rs is not None:
                        seen += 1
                        self.assertTrue(0.5 <= rs <= 1.0, (chain["name"], rs))
        self.assertGreaterEqual(seen, 2)


if __name__ == "__main__":
    unittest.main()
