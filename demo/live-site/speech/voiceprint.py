"""Whose voice a turn is in, as numbers: the speaker embedding of a turn (POST /stt?...&embed=1, POST /voice/embed) and how many
seconds of it are speech. The server only measures; it never keeps a print or decides. A project compares a turn's `voice`
with the print it stores for its learner (the cosine of two unit vectors is their dot product) and decides what to drop.

The speaker model is 3D-Speaker's ERes2Net (VoxCeleb, English, Apache 2.0) on sherpa-onnx, as in design-bakery's call worker
(voice-agent/voiceprint.py), pinned by checksum. sherpa-onnx re-uploaded the file on 2026-11-19 (re-exported with a newer
PyTorch; its weights and graph are the same as the earlier upload), and a pin on the old checksum broke a deploy there; this is
the new one. A file with any other checksum is refused: an embedding from another model can't be compared with a stored print,
so the reply names the model (`voice_model`) and a project re-learns a print made by another.

  VOICE_MATCH_MODEL  the model file (default speech/models/voice-match/3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx)

wespeaker's CAM++ export was tried in design-bakery first and could not tell people apart under sherpa-onnx.
"""
from __future__ import annotations

import os, threading

import numpy as np

from hush import RATE, resample, sha256

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_FILE = '3dspeaker_speech_eres2net_sv_en_voxceleb_16k.onnx'
MODEL_URL = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/{MODEL_FILE}'
MODEL_SHA256 = 'c4947caf150b8502fdd75bbe4089b971ab1ec42e90ee3ba547faca2cde44d9ee'
MODEL_ID = f'eres2net-sv-en-voxceleb-16k@{MODEL_SHA256[:12]}'
MODEL = os.environ.get('VOICE_MATCH_MODEL') or os.path.join(HERE, 'models', 'voice-match', MODEL_FILE)
FRAME_S = 0.03
# A frame counts as speech when it is within this many dB of the turn's loudest frame and above an absolute floor. Relative,
# so a learner who speaks 6 dB quieter has the same seconds of speech.
SPEECH_BELOW_PEAK_DB = 30.0
SPEECH_FLOOR_DBFS = -55.0


def speech_seconds(audio: np.ndarray, sr: int) -> float:
    """Seconds of the clip that are speech, by loudness in 30 ms frames. Turns come cut by a speech detector already, so this
    mostly takes off the padding at each end and the pauses; a project uses it to leave turns under a second unjudged."""
    n = int(sr * FRAME_S)
    if n <= 0 or len(audio) < n:
        return 0.0
    frames = audio[: len(audio) // n * n].astype('float64').reshape(-1, n)
    db = 10 * np.log10(np.mean(frames ** 2, axis=1) + 1e-12)
    loud = db >= max(db.max() - SPEECH_BELOW_PEAK_DB, SPEECH_FLOOR_DBFS)
    return round(float(loud.sum()) * FRAME_S, 2)


def unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n else v


class VoicePrint:
    """The speaker model, loaded once on first use. embed() returns None when it is missing or not the pinned file."""

    def __init__(self, model_path: str = MODEL, log=print, extractor_factory=None):
        self.model_path, self.log = model_path, log
        self._factory = extractor_factory  # tests pass a fake; the server uses sherpa-onnx
        self._extractor = None
        self.off_reason: str | None = None
        self._loaded = False
        self._lock = threading.Lock()

    @property
    def on(self) -> bool:
        self._load()
        return self._extractor is not None

    @property
    def model_id(self) -> str | None:
        return MODEL_ID if self.on else None

    def _load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            self.off_reason = self._try_load()
            self.log('voice match on: ' + MODEL_ID if self.off_reason is None else f'voice match off: {self.off_reason}')

    def _try_load(self) -> str | None:
        if not os.path.exists(self.model_path):
            return f'no model at {os.path.basename(self.model_path)}'
        got = sha256(self.model_path)
        if got != MODEL_SHA256:
            return f'model checksum {got[:12]} is not the pinned {MODEL_SHA256[:12]}'
        if self._factory is not None:
            self._extractor = self._factory(self.model_path)
            return None
        import sherpa_onnx
        self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
            sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=self.model_path, num_threads=1))
        return None

    def embed(self, audio: np.ndarray, sr: int) -> list[float] | None:
        """The turn's unit-length embedding (192 numbers for this model), or None when the model is off or the clip is empty.
        Tens of milliseconds on a CPU; the server runs it beside the recogniser."""
        if not self.on or not len(audio):
            return None
        pcm = resample(audio, sr)
        with self._lock:  # one extractor, one stream at a time
            stream = self._extractor.create_stream()
            stream.accept_waveform(RATE, np.ascontiguousarray(pcm, dtype=np.float32))
            stream.input_finished()
            e = np.asarray(self._extractor.compute(stream), dtype=np.float32)
        return [round(float(x), 6) for x in unit(e)]

    def fields(self, audio: np.ndarray, sr: int) -> dict:
        """What embed=1 adds to a reply: voice (None when the model is off), speech_s and the model that made voice."""
        return {'voice': self.embed(audio, sr), 'speech_s': speech_seconds(audio, sr), 'voice_model': self.model_id}
