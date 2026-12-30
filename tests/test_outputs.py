# SPDX-License-Identifier: MIT
import json
import unittest
from dataclasses import replace

from meeting_alarm.outputs import Output, find_problem, parse_outputs

from .pipewire import default_output, sink, sound_card

SPEAKERS = Output(1, "speakers", "Laptop speakers", False, False, True)
HEADSET = Output(2, "headset", "Headset", False, True, False)
MUTED_HEADSET = replace(HEADSET, muted=True)


class ParseOutputsTest(unittest.TestCase):
    def test_finds_outputs_and_the_default(self):
        objects = [
            {"id": 1, "info": None},
            {"id": 2, "metadata": [default_output("headset")]},
            {"id": 3, "info": {"props": {"media.class": "Audio/Source"}}},
            sink(4, "speakers", muted=True),
            sink(5, "headset", muted=False),
        ]
        self.assertEqual(
            parse_outputs(json.dumps(objects)),
            [
                Output(4, "speakers", "The speakers", True, False, False),
                Output(5, "headset", "The headset", False, True, False),
            ],
        )

    def test_only_the_active_speaker_counts_as_a_speaker(self):
        outputs = [
            sink(4, "analog", card=9, device=3),
            sink(5, "hdmi", card=9, device=1),
        ]
        other_card = sound_card(8, device=3, port="speaker")
        for port, expected in (("speaker", True), ("headphones", False)):
            objects = [*outputs, other_card, sound_card(9, device=3, port=port)]
            with self.subTest(port=port):
                [analog, hdmi] = parse_outputs(json.dumps(objects))
                self.assertEqual(analog.is_speaker, expected)
                self.assertFalse(hdmi.is_speaker)


class FindProblemTest(unittest.TestCase):
    def test_no_problem(self):
        self.assertIsNone(find_problem("speakers", [SPEAKERS, HEADSET]))
        self.assertIsNone(find_problem("speakers", [SPEAKERS, MUTED_HEADSET]))
        self.assertIsNone(find_problem(None, [SPEAKERS, HEADSET]))

    def test_chosen_output_is_not_connected(self):
        self.assertIn("not connected", find_problem("speakers", [HEADSET]))

    def test_muted_output(self):
        self.assertIn("Headset is muted", find_problem(None, [SPEAKERS, MUTED_HEADSET]))
        self.assertIn("Headset is muted", find_problem("headset", [MUTED_HEADSET]))
        self.assertIn("Headset is muted", find_problem("speakers", [MUTED_HEADSET]))

    def test_no_outputs(self):
        self.assertIn("No sound output", find_problem(None, []))


if __name__ == "__main__":
    unittest.main()
