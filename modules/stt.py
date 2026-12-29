from concurrent.futures import ThreadPoolExecutor
import numpy as np
from audio import SR


class STT:
    """mlx-whisper. Ladowanie modelu i KAZDA transkrypcja ida przez jeden dedykowany watek
    (MLX nie lubi, gdy model jest uzywany z innego watku niz ten, w ktorym go zaladowano)."""

    def __init__(self, model, lang="pl"):
        self.model, self.lang = model, lang
        self.ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix="stt")
        self.ready = self.ex.submit(self._warm)

    def _transcribe(self, audio):
        import mlx_whisper
        return mlx_whisper.transcribe(
            audio, path_or_hf_repo=self.model, language=self.lang,
            temperature=0.0,                    # jedna proba, bez wolnych "fallbackow" na wyzsze temperatury
            condition_on_previous_text=False)

    def _warm(self):
        self._transcribe(np.zeros(SR, dtype=np.float32))

    def _run(self, audio):
        r = self._transcribe(audio)
        segs = r.get("segments") or []
        if segs and sum(s.get("no_speech_prob", 0.0) for s in segs) / len(segs) > 0.8:
            return ""                           # Whisper sam twierdzi, ze to nie mowa
        return (r.get("text") or "").strip()

    def wait_ready(self):
        self.ready.result()

    def __call__(self, audio):
        return self.ex.submit(self._run, audio).result()
