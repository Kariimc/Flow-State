"""Real PortAudio capture of production cues through a private Pulse sink."""
import os
import sys
import unittest


@unittest.skipUnless(sys.platform.startswith("linux") and
                     os.environ.get("FLOW_TESTS_MAY_USE_AUDIO") == "1" and
                     os.environ.get("PULSE_SOURCE") == "flowproof.monitor",
                     "requires the private PulseAudio loopback")
class LinuxAudioTests(unittest.TestCase):
    def test_cues_reach_the_recording_backend_without_blocking(self):
        import time
        import numpy as np
        import sounddevice as sd
        import flow
        from unittest import mock
        peaks = []
        for start in (True, False):
            with sd.InputStream(samplerate=16000, channels=1, dtype="float32") as stream:
                began = time.perf_counter()
                with mock.patch.object(flow, "SOUND_CUES", True):
                    flow.beep(start)
                self.assertLess(time.perf_counter() - began, 0.2)
                samples, overflowed = stream.read(16000)
                self.assertFalse(overflowed)
            peak = float(np.max(np.abs(samples)))
            self.assertGreater(peak, 0.01, "production cue was silent")
            peaks.append(peak)
        print("Private Pulse capture cue peaks:", peaks)


if __name__ == "__main__":
    unittest.main()
