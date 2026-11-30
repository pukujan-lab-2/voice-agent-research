"""Hush (Weya AI, Apache 2.0) over one finished turn: takes a second voice and noise out of the caller's audio before it is
recognised or fingerprinted (POST /stt?...&clean=1, POST /voice/embed?clean=1). Hush is DeepFilterNet3 fine-tuned to treat a
second voice as noise too; the browser's own noise suppression only knows steady noise, and another person passes it untouched.

Ported from design-bakery's call worker (voice-agent/hush.py), which runs it causally on a LiveKit stream. A project here sends
one finished utterance, so the same library runs over the whole clip in 10 ms hops (160 samples at 16 kHz) on a session of
its own, then the clip is flushed with silence and the model's delay trimmed, so the cleaned turn lines up with the one sent.

The library (libweya_nc, Rust) is built from Hush's source at HUSH_COMMIT (native/weya_nc_build/weya_nc: `cargo build
--release`); the model is the 8 MB ONNX bundle from huggingface.co/weya-ai/hush, pinned by checksum. Where either is missing,
or the library won't load, Hush is off: clean() hands the audio back unchanged and says so, once in the log and in the reply's
`cleaned: false`. It is never an error.

  HUSH_LIB      the built library (default speech/models/hush/libweya_nc.{dylib,so,dll})
  HUSH_MODEL    the model bundle (default speech/models/hush/hush.tar.gz)
  HUSH          off turns it off
  HUSH_ATTEN_DB how far a sound may be turned down, in dB (default 100: no limit)
"""
from __future__ import annotations

import ctypes, hashlib, os, sys, threading

import numpy as np

RATE = 16000
HERE = os.path.dirname(os.path.abspath(__file__))
HUSH_COMMIT = '9f6414e91461a8f4bdf9840c0cdcdcb7da986339'  # pulp-vision/Hush, the commit design-bakery's Dockerfile builds
MODEL_URL = 'https://huggingface.co/weya-ai/hush/resolve/a55d932cbf6344d284ac985f21e7f6e5bc4d38a5/onnx/advanced_dfnet16k_model_best_onnx.tar.gz'
MODEL_SHA256 = '45632ccaa82b71bb743d6caa7c78e983fe2f2790a3af7f6ec48e6ed7ba085df6'
_EXT = {'darwin': 'dylib', 'win32': 'dll'}.get(sys.platform, 'so')
LIB = os.environ.get('HUSH_LIB') or os.path.join(HERE, 'models', 'hush', f'libweya_nc.{_EXT}')
MODEL = os.environ.get('HUSH_MODEL') or os.path.join(HERE, 'models', 'hush', 'hush.tar.gz')
ATTEN_DB = float(os.environ.get('HUSH_ATTEN_DB', 100))
# DeepFilterNet looks ahead, so its output trails its input. Measured on the pinned model and library (docs/voice-room-filter.md):
# a clean voice's cleaned clip lines up with the input one hop (160 samples, 10 ms) later, at 0.998 correlation; at 0 or 320
# samples it doesn't line up at all.
DELAY = int(os.environ.get('HUSH_DELAY_SAMPLES', 160))


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def resample(audio: np.ndarray, sr: int, to: int = RATE) -> np.ndarray:
    """Linear resampling, as the server's other listeners do; turns arrive at 16 kHz already from every project we have."""
    if sr == to or not len(audio):
        return audio.astype('float32')
    return np.interp(np.arange(0, len(audio), sr / to), np.arange(len(audio)), audio).astype('float32')


class Hush:
    """The library and model, loaded once per process; each clean() runs on a session of its own (sessions share the
    model's weights since Hush's shared-model-concurrency fix, the pinned commit)."""

    def __init__(self, lib_path: str = LIB, model_path: str = MODEL, log=print):
        self.lib_path, self.model_path, self.log = lib_path, model_path, log
        self._lib = None
        self._model = None
        self.off_reason: str | None = None  # why Hush is off here, for /health and the log
        self._loaded = False
        self._lock = threading.Lock()

    @property
    def on(self) -> bool:
        self._load()
        return self._model is not None

    def _load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            self.off_reason = self._try_load()
            self.log('hush on' if self.off_reason is None else f'hush off: {self.off_reason}; clean=1 passes audio through')

    def _try_load(self) -> str | None:
        if os.environ.get('HUSH', 'on') == 'off':
            return 'HUSH=off'
        if not os.path.exists(self.lib_path):
            return f'no library at {os.path.basename(self.lib_path)} (build Hush for {sys.platform})'
        if not os.path.exists(self.model_path):
            return f'no model at {os.path.basename(self.model_path)}'
        got = sha256(self.model_path)
        if got != MODEL_SHA256:
            return f'model checksum {got[:12]} is not the pinned {MODEL_SHA256[:12]}'
        try:
            lib = ctypes.CDLL(self.lib_path)
        except OSError as e:
            return f'library did not load: {e}'
        f32 = ctypes.POINTER(ctypes.c_float)
        lib.weya_nc_model_load_from_path.argtypes, lib.weya_nc_model_load_from_path.restype = [ctypes.c_char_p], ctypes.c_void_p
        lib.weya_nc_session_create.argtypes, lib.weya_nc_session_create.restype = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_float], ctypes.c_void_p
        lib.weya_nc_session_free.argtypes, lib.weya_nc_session_free.restype = [ctypes.c_void_p], None
        lib.weya_nc_get_frame_length.argtypes, lib.weya_nc_get_frame_length.restype = [ctypes.c_void_p], ctypes.c_size_t
        lib.weya_nc_process_frame.argtypes, lib.weya_nc_process_frame.restype = [ctypes.c_void_p, f32, f32], ctypes.c_float
        model = lib.weya_nc_model_load_from_path(self.model_path.encode())
        if not model:
            return 'the model did not load'
        self._lib, self._model = lib, model
        return None

    def clean(self, audio: np.ndarray, sr: int) -> tuple[np.ndarray, int, bool]:
        """(audio, rate, cleaned). Hush off: the audio as it came, and cleaned False. On: the cleaned turn at 16 kHz."""
        if not self.on or not len(audio):
            return audio, sr, False
        pcm = resample(audio, sr)
        session = self._lib.weya_nc_session_create(self._model, RATE, ctypes.c_float(ATTEN_DB))
        if not session:
            return audio, sr, False
        try:
            hop = int(self._lib.weya_nc_get_frame_length(session))
            return run_hops(pcm, hop, DELAY, self._hop_fn(session, hop)), RATE, True
        finally:
            self._lib.weya_nc_session_free(session)

    def _hop_fn(self, session, hop: int):
        buf_in, buf_out = np.zeros(hop, dtype=np.float32), np.zeros(hop, dtype=np.float32)
        p_in = buf_in.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        p_out = buf_out.ctypes.data_as(ctypes.POINTER(ctypes.c_float))

        def one(x: np.ndarray) -> np.ndarray:
            buf_in[:] = x
            self._lib.weya_nc_process_frame(session, p_in, p_out)
            return buf_out.copy()
        return one


def removed_db(before: np.ndarray, after: np.ndarray) -> float:
    """How much Hush took out of a turn, in dB of its energy. A learner at a laptop loses about 1 dB; a voice across the room
    that Hush took out loses 20 dB or more (docs/voice-room-filter.md). A project may use it as one more sign of the room."""
    e_in, e_out = float(np.sum(np.square(before, dtype='float64'))), float(np.sum(np.square(after, dtype='float64')))
    return round(10 * np.log10((e_in + 1e-12) / (e_out + 1e-12)), 1)


def run_hops(pcm: np.ndarray, hop: int, delay: int, one) -> np.ndarray:
    """Feed a whole clip through a causal hop-by-hop filter and line its output up with the input: pad the end with enough
    silence to push the last real sample through, then drop the first `delay` samples. `one` maps one hop to one hop."""
    n = len(pcm)
    total = -(-(n + delay) // hop) * hop
    x = np.zeros(total, dtype=np.float32)
    x[:n] = np.clip(pcm, -1, 1)
    out = np.empty(total, dtype=np.float32)
    for i in range(0, total, hop):
        out[i:i + hop] = one(x[i:i + hop])
    return out[delay:delay + n]
