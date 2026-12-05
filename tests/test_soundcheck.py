import unittest

import numpy as np

from hypnomix.studio import soundcheck as SC


class SoundcheckAdvice(unittest.TestCase):
    SR = 48000

    def test_silence_says_no_signal_not_turn_up_a_hundred_db(self):
        r = SC.analyse(np.zeros((self.SR, 1)), self.SR)
        self.assertEqual(len(r["advice"]), 1)
        self.assertIn("No signal", r["advice"][0])
        self.assertNotIn("gain up", r["advice"][0])

    def test_a_quiet_signal_is_still_told_to_turn_up(self):
        t = np.arange(self.SR) / self.SR
        y = (0.02 * np.sin(2 * np.pi * 440 * t))[:, None]            # about -34 dBFS
        r = SC.analyse(y, self.SR)
        self.assertIn("Too quiet", r["advice"][0])


if __name__ == "__main__":
    unittest.main()
