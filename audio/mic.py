import queue
import sounddevice as sd
from audio import SR, BLOCK


class Mic:
    """Mikrofon otwarty CALY CZAS (bez kosztu ponownego startu strumienia)."""

    def __init__(self):
        self.q = queue.Queue(maxsize=600)   # ~19 s zapasu
        self.s = None

    def _cb(self, data, frames, time_info, status):
        try:
            self.q.put_nowait(data[:, 0].copy())
        except queue.Full:
            pass

    def start(self):
        if self.s:
            return
        self.s = sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                                blocksize=BLOCK, latency="low", callback=self._cb)
        self.s.start()

    def read(self, timeout=0.5):
        return self.q.get(timeout=timeout)

    def stop(self):
        if self.s:
            self.s.stop()
            self.s.close()
            self.s = None
