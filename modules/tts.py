import queue
import re
import subprocess
import threading
from core.textutil import clean_for_tts


def pick_voice(want):
    """Zosia, a jesli nie ma - dowolny polski glos systemowy; None = glos domyslny."""
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return want
    names, pl = [], []
    for line in out.splitlines():
        m = re.match(r"^(.*?)\s+([a-z]{2}_[A-Z]{2})\s+#", line)
        if m:
            names.append(m.group(1).strip())
            if m.group(2) == "pl_PL":
                pl.append(m.group(1).strip())
    if want in names:
        return want
    for n in names:
        if want and n.startswith(want):
            return n
    if pl:
        print(f"[WARN] brak glosu '{want}', uzywam '{pl[0]}'")
        return pl[0]
    print(f"[WARN] brak polskiego glosu (Ustawienia -> Dostepnosc -> Tresc mowiona). Uzywam domyslnego.")
    return None


class TTS:
    """macOS `say`, kolejka zdan, mozliwosc natychmiastowego przerwania (stop)."""

    def __init__(self, voice="Zosia", rate=190):
        self.voice = pick_voice(voice)
        self.rate = str(rate)
        self.q = queue.Queue()
        self.lock = threading.Lock()
        self.gen = 0
        self.proc = None
        threading.Thread(target=self._loop, daemon=True, name="tts").start()

    def _cmd(self, text):
        c = ["say"]
        if self.voice:
            c += ["-v", self.voice]
        return c + ["-r", self.rate, text]

    def _loop(self):
        while True:
            gen, text = self.q.get()
            try:
                p = None
                with self.lock:
                    if gen == self.gen:
                        p = subprocess.Popen(self._cmd(text))
                        self.proc = p
                if p:
                    p.wait()
            except Exception as e:
                print("[TTS]", e)
            finally:
                with self.lock:
                    self.proc = None
                self.q.task_done()

    def say(self, text):
        text = clean_for_tts(text)
        if text:
            self.q.put((self.gen, text))

    def stop(self):
        """Ucisza natychmiast: zabija biezace `say` i odrzuca cala kolejke."""
        with self.lock:
            self.gen += 1
            p = self.proc
        if p and p.poll() is None:
            p.terminate()

    def wait(self):
        self.q.join()
