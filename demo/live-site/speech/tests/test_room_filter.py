"""Hush and the voice match without their native files: a clip runs through the hop loop and lines up with what was sent; a
missing library or a model with the wrong checksum turns the part off (audio as it came, voice None), never an error; the
embedding is unit length and comes from the pinned model only; seconds of speech don't change when the caller is 6 dB quieter."""
import os, sys, tempfile, unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import hush  # noqa: E402
import room_scenarios  # noqa: E402
import voiceprint  # noqa: E402

RATE = 16000


def tone(seconds: float, level: float = 0.3, f: float = 220.0) -> np.ndarray:
    t = np.arange(int(RATE * seconds)) / RATE
    return (level * np.sin(2 * np.pi * f * t)).astype('float32')


class HopLoopTest(unittest.TestCase):
    def test_a_delayed_filter_is_lined_up_with_its_input(self):
        delay, hop = 320, 160
        held = np.zeros(delay, dtype=np.float32)

        def late(x):  # a filter that passes sound through `delay` samples late, as DeepFilterNet's look-ahead does
            nonlocal held
            both = np.concatenate([held, x])
            held = both[len(x):]
            return both[:len(x)]
        clip = np.random.default_rng(1).uniform(-0.5, 0.5, 16037).astype('float32')
        out = hush.run_hops(clip, hop, delay, late)
        self.assertEqual(len(out), len(clip))
        np.testing.assert_allclose(out, clip, atol=1e-7)

    def test_removed_db_is_the_energy_hush_took_out(self):
        x = tone(1.0)
        self.assertEqual(hush.removed_db(x, x), 0.0)
        self.assertAlmostEqual(hush.removed_db(x, x * 0.1), 20.0, places=1)

    def test_resample_keeps_the_length_in_time(self):
        self.assertEqual(len(hush.resample(np.zeros(48000, 'float32'), 48000)), 16000)


class HushOffTest(unittest.TestCase):
    def test_no_library_is_a_logged_no_op(self):
        logged = []
        h = hush.Hush(lib_path='/nonexistent/libweya_nc.dylib', model_path='/nonexistent/hush.tar.gz', log=logged.append)
        clip = tone(1.0)
        out, sr, cleaned = h.clean(clip, RATE)
        self.assertFalse(cleaned)
        self.assertIs(out, clip)
        self.assertEqual(sr, RATE)
        h.clean(clip, RATE)
        self.assertEqual(len(logged), 1, 'said once, not on every turn')
        self.assertIn('no library', logged[0])

    def test_a_model_that_is_not_the_pinned_one_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            lib, model = os.path.join(d, 'lib.so'), os.path.join(d, 'hush.tar.gz')
            for p in (lib, model):
                with open(p, 'wb') as f:
                    f.write(b'not it')
            h = hush.Hush(lib_path=lib, model_path=model, log=lambda *_: None)
            self.assertFalse(h.on)
            self.assertIn('checksum', h.off_reason)

    def test_hush_off_by_env(self):
        os.environ['HUSH'] = 'off'
        try:
            h = hush.Hush(log=lambda *_: None)
            self.assertFalse(h.on)
            self.assertEqual(h.off_reason, 'HUSH=off')
        finally:
            del os.environ['HUSH']


class FakeExtractor:
    """sherpa-onnx's SpeakerEmbeddingExtractor, shaped the same: the 'embedding' is the clip's loudness and pitch."""

    def __init__(self, path):
        self.path = path

    def create_stream(self):
        return FakeStream()

    def compute(self, stream):
        x = np.concatenate(stream.got)
        return [float(np.sqrt(np.mean(x ** 2))) * 10, float(np.mean(np.abs(np.diff(np.sign(x))))) * 10, 1.0]


class FakeStream:
    def __init__(self):
        self.got = []

    def accept_waveform(self, sr, samples):
        assert sr == RATE
        self.got.append(np.asarray(samples))

    def input_finished(self):
        pass


class VoicePrintTest(unittest.TestCase):
    def pinned(self, d: str) -> str:
        path = os.path.join(d, voiceprint.MODEL_FILE)
        with open(path, 'wb') as f:
            f.write(b'model')
        return path

    def test_only_the_pinned_model_is_used(self):
        with tempfile.TemporaryDirectory() as d:
            v = voiceprint.VoicePrint(self.pinned(d), log=lambda *_: None, extractor_factory=FakeExtractor)
            self.assertFalse(v.on)
            self.assertIn('checksum', v.off_reason)
            self.assertEqual(v.fields(tone(1.5), RATE)['voice'], None)
            self.assertIsNone(v.model_id)

    def test_the_embedding_is_unit_length_and_names_its_model(self):
        with tempfile.TemporaryDirectory() as d:
            path = self.pinned(d)
            real = voiceprint.MODEL_SHA256
            voiceprint.MODEL_SHA256 = hush.sha256(path)  # the fake file stands in for the pinned one
            try:
                v = voiceprint.VoicePrint(path, log=lambda *_: None, extractor_factory=FakeExtractor)
                got = v.fields(tone(1.5), RATE)
            finally:
                voiceprint.MODEL_SHA256 = real
        self.assertAlmostEqual(float(np.linalg.norm(got['voice'])), 1.0, places=4)
        self.assertEqual(got['voice_model'], voiceprint.MODEL_ID)
        self.assertTrue(voiceprint.MODEL_ID.startswith('eres2net-sv-en-voxceleb-16k@c4947caf150b'))

    def test_a_missing_model_gives_voice_none_and_still_counts_speech(self):
        v = voiceprint.VoicePrint('/nonexistent.onnx', log=lambda *_: None)
        got = v.fields(np.concatenate([np.zeros(8000, 'float32'), tone(1.2), np.zeros(8000, 'float32')]), RATE)
        self.assertIsNone(got['voice'])
        self.assertAlmostEqual(got['speech_s'], 1.2, delta=0.06)


class SpeechSecondsTest(unittest.TestCase):
    def test_padding_and_pauses_are_not_speech(self):
        quiet = np.zeros(int(RATE * 0.5), 'float32')
        clip = np.concatenate([quiet, tone(0.8), quiet, tone(0.7), quiet])
        self.assertAlmostEqual(voiceprint.speech_seconds(clip, RATE), 1.5, delta=0.07)

    def test_six_db_quieter_is_the_same_seconds(self):
        clip = np.concatenate([np.zeros(4000, 'float32'), tone(1.1), np.zeros(4000, 'float32')])
        clip = clip + np.random.default_rng(0).normal(0, 0.0005, len(clip)).astype('float32')
        self.assertEqual(voiceprint.speech_seconds(clip, RATE), voiceprint.speech_seconds(clip * 10 ** (-6 / 20), RATE))

    def test_silence_is_no_speech(self):
        self.assertEqual(voiceprint.speech_seconds(np.zeros(RATE, 'float32'), RATE), 0.0)
        self.assertEqual(voiceprint.speech_seconds(np.zeros(10, 'float32'), RATE), 0.0)



class DecisionTest(unittest.TestCase):
    """The spec's drop rules as the scenario set applies them (specs/voice-room-filter.md in study-os, part 2)."""

    def test_the_rules_in_order(self):
        d = room_scenarios.decide
        self.assertEqual(d(0.05, 0.6, 1, 0.3), (True, 'not judged'), 'under a second of speech passes: "yes", "okay"')
        self.assertEqual(d(None, 3.0, 8, 0.9), (True, 'not judged'), 'no print or no model: kept')
        self.assertEqual(d(0.12, 2.0, 8, 0.99), (False, 'other voice'))
        self.assertEqual(d(0.30, 1.4, 3, 0.56), (False, 'unsure'))
        self.assertEqual(d(0.47, 1.4, 3, 0.56), (True, 'kept'), "TASK-DB-0158's 'They are showing.' at 0.47 is kept")
        self.assertEqual(d(0.20, 2.0, 6, 0.95), (True, 'kept'), "TASK-DB-0158's 0.20 line is over the 0.18 cut-off")

    def test_word_error_rate(self):
        self.assertEqual(room_scenarios.wer('What is 7 times 8?', 'what is 7 times 8'), 0.0)
        self.assertAlmostEqual(room_scenarios.wer('a b c d', 'a x c'), 0.5)

    def test_the_near_room_keeps_the_direct_sound_8_db_over_its_tail(self):
        click = np.zeros(RATE, 'float32')
        click[0] = 1.0
        wet = room_scenarios.room(click, np.random.default_rng(0), far=False)
        direct, tail = float(wet[0] ** 2), float(np.sum(wet[1:] ** 2))
        self.assertAlmostEqual(10 * np.log10(direct / tail), 8.0, delta=0.1)

    def test_levels_and_mixing(self):
        x = room_scenarios.at(tone(1.0), -30)
        self.assertAlmostEqual(room_scenarios.rms_db(x), -30, delta=0.5)
        self.assertEqual(len(room_scenarios.mix(x, x[:100], 1.5)), int(RATE * 1.5) + 100)


if __name__ == '__main__':
    unittest.main()
