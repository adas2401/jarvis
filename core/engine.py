"""Silnik Jarvisa: mikrofon jest otwarty caly czas, VAD sam wykrywa poczatek i koniec wypowiedzi
- nie trzeba mowic "hey Jarvis". Tekst -> (szybka sciezka | LLM) -> mowa, a GUI dostaje zdarzenia.

Zdarzenia (on_event(kind, value)):
  state : loading | idle | hearing | thinking | speaking | muted | error
  heard : rozpoznany tekst uzytkownika
  reply : (narastajaca) odpowiedz Jarvisa
  info / error : komunikaty dla uzytkownika
"""
import queue
import socket
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import yaml

from core import intents
from core.segmenter import Segmenter
from core.textutil import is_junk


def load_config(path="config/settings.yaml"):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


class Jarvis:
    def __init__(self, cfg, on_event=None, parts=None):
        """parts: opcjonalne gotowe komponenty (mic, vad, stt, llm, tts, mem) - do testow."""
        self.cfg = cfg
        self.on_event = on_event or (lambda kind, val: None)
        self.parts = parts or {}

        v = cfg.get("vad", {})
        self.thr = v.get("threshold", 0.5)
        self.silence_ms = v.get("silence_ms", 500)
        self.preroll_ms = v.get("preroll_ms", 320)
        self.min_speech_ms = v.get("min_speech_ms", 250)
        self.max_s = v.get("max_utterance_s", 20)
        self.barge_in = bool(v.get("barge_in", False))
        self.barge_thr = v.get("barge_in_threshold", 0.92)
        self.deaf_after = v.get("deaf_after_speech_ms", 350) / 1000.0

        self.level = 0.0                  # poziom mikrofonu 0..1 (czyta go GUI)
        self.muted = False
        self.state = "loading"
        self.mic = self.vad = self.stt = self.llm = self.tts = self.mem = None

        self._stop = threading.Event()
        self._busy = threading.Event()    # trwa przetwarzanie/mowienie
        self._job = None                  # Event anulowania biezacego zadania
        self._hearing = False
        self._deaf_until = 0.0
        self._lock = threading.RLock()

    # ------------------------------------------------------------ zdarzenia / stan
    def _emit(self, kind, val=""):
        try:
            self.on_event(kind, val)
        except Exception:
            pass

    def _set(self, state):
        with self._lock:
            if self.muted and state in ("idle", "hearing", "thinking", "speaking"):
                state = "muted"
            if state != self.state:
                self.state = state
                self._emit("state", state)

    # ------------------------------------------------------------ sterowanie z GUI
    def set_muted(self, flag):
        self.muted = bool(flag)
        if self.muted:
            self.interrupt()
            self._hearing = False
            self._set("muted")
        else:
            self._set("idle")

    def toggle_mute(self):
        self.set_muted(not self.muted)

    def interrupt(self, deaf=True):
        """Przerywa mowienie/generowanie natychmiast (klik w kulke, barge-in).
        deaf=True: chwila ciszy po ucieciu glosu (zeby nie zlapac jego ogona); przy barge-in
        uzytkownik juz mowi, wiec nie wolno go ogluszyc."""
        with self._lock:
            job, self._job = self._job, None
            self._busy.clear()
            if deaf:
                self._deaf_until = time.monotonic() + 0.3
        if job is not None:
            job.set()
        if self.tts:
            self.tts.stop()
        self._set("hearing" if self._hearing else "idle")

    def stop(self):
        self._stop.set()
        try:
            self.interrupt()
            if self.mic:
                self.mic.stop()
        except Exception:
            pass

    # ------------------------------------------------------------ ladowanie
    def _mk_llm(self):
        from modules.llm import LLM
        llm = LLM(self.cfg["llm"])
        llm.warm()
        return llm

    def _mk_mem(self):
        from modules.memory import Memory
        m = self.cfg["memory"]
        mem = Memory(m["session_db"], m["vector_db"], m.get("turns", 20))
        mem.warm()
        return mem

    def _mk_vad(self):
        from modules.vad import VAD
        return VAD()

    def _mk_router(self):
        """MikroTik jest opcjonalny; sprawdzamy go krotko, zeby brak routera nie blokowal startu."""
        from modules import tools
        m = self.cfg.get("mikrotik") or {}
        ok = False
        if m.get("host") and m.get("password") not in (None, "", "CHANGE_ME"):
            try:
                socket.create_connection((m["host"], m.get("port", 8728)), timeout=1.5).close()
                from modules.mikrotik import Router
                tools.ROUTER = Router(m["host"], m["user"], m["password"], m.get("port", 8728))
                ok = True
            except Exception as e:
                print("[INFO] MikroTik niedostepny:", e)
        if not ok:
            tools.REG.pop("lan_devices", None)
            tools.REG.pop("interface_toggle", None)
            tools.SCHEMAS[:] = [s for s in tools.SCHEMAS if s["function"]["name"] in tools.REG]

    def _load(self):
        from modules import tools
        p = self.parts
        if p:
            for k in ("mic", "vad", "stt", "llm", "tts", "mem"):
                setattr(self, k, p.get(k))
            tools.MEM = self.mem
            return
        c = self.cfg
        from audio.mic import Mic
        from modules.stt import STT
        from modules.tts import TTS
        self._emit("info", "Ładuję modele…")
        self.stt = STT(c["stt"]["model"], c["stt"].get("language", "pl"))   # rozgrzewa sie we wlasnym watku
        self.tts = TTS(c["tts"].get("voice", "Zosia"), c["tts"].get("rate", 190))
        self.mic = Mic()
        with ThreadPoolExecutor(4, thread_name_prefix="load") as ex:       # wszystko rownolegle
            f_vad, f_llm = ex.submit(self._mk_vad), ex.submit(self._mk_llm)
            f_mem, f_net = ex.submit(self._mk_mem), ex.submit(self._mk_router)
            self.vad, self.llm, self.mem = f_vad.result(), f_llm.result(), f_mem.result()
            f_net.result()
        self.stt.wait_ready()
        tools.MEM = self.mem

    # ------------------------------------------------------------ glowna petla nasluchu
    def run(self):
        try:
            self._load()
            self.mic.start()
        except Exception as e:
            traceback.print_exc()
            self._emit("error", f"{type(e).__name__}: {e}")
            self._set("error")
            return

        seg = Segmenter(self.thr, self.silence_ms, self.preroll_ms, self.min_speech_ms, self.max_s)
        print("[READY] Mów do mnie - nie trzeba mówić 'hey Jarvis'.")
        self._emit("info", "")
        self._set("idle")

        t0, peak, checked = time.monotonic(), 0.0, False
        skipping = True
        while not self._stop.is_set():
            try:
                blk = self.mic.read(0.5)
            except queue.Empty:
                continue

            rms = float(np.sqrt(np.mean(blk * blk)))
            self.level = max(min(1.0, rms * 10), self.level * 0.8)
            if not checked:
                peak = max(peak, float(np.max(np.abs(blk))))
                if time.monotonic() - t0 > 5:
                    checked = True
                    if peak == 0.0:
                        self._emit("error", "Mikrofon nie daje sygnału. Zezwól na dostęp: "
                                            "Ustawienia → Prywatność → Mikrofon.")

            busy = self._busy.is_set()
            if (self.muted or (busy and not self.barge_in)
                    or time.monotonic() < self._deaf_until):
                seg.reset()                  # nie slyszymy wlasnego glosu
                skipping = True
                continue
            if skipping:
                self.vad.reset()
                skipping = False

            seg.thr = self.barge_thr if busy else self.thr
            ev, audio = seg.feed(blk, self.vad(blk))

            if ev == "start":
                if busy:
                    self.interrupt(deaf=False)   # barge-in: uzytkownik przerywa Jarvisa
                self._hearing = True
                self._set("hearing")
            elif ev == "drop":               # za krotkie/szum
                self._hearing = False
                self.vad.reset()
                if not self._busy.is_set():
                    self._set("idle")
            elif ev == "end":
                self._hearing = False
                self.vad.reset()
                self._launch(audio)

    # ------------------------------------------------------------ obsluga wypowiedzi
    def _launch(self, audio):
        job = threading.Event()
        with self._lock:
            self._job = job
            self._busy.set()
        self._set("thinking")
        threading.Thread(target=self._handle, args=(audio, job), daemon=True, name="handle").start()

    def _handle(self, audio, job):
        from modules import tools
        t0 = time.perf_counter()
        out, text = [], ""
        try:
            text = self.stt(audio)
            if job.is_set():
                return
            if not text or is_junk(text):
                if text:
                    print("[SKIP]", text)
                return
            print(f"[STT {time.perf_counter() - t0:.2f}s] {text}")
            self._emit("heard", text)

            fast = intents.handle(text, tools)
            if fast is not None:
                chunks = [fast] if fast else []
            else:
                chunks = self.llm.reply(text, self.mem.history(), self.mem.recall(text), job)

            for s in chunks:
                if job.is_set():
                    break
                if not out:
                    self._set("speaking")
                    print(f"[1. kawalek po {time.perf_counter() - t0:.2f}s{' (szybka sciezka)' if fast is not None else ''}]")
                out.append(s)
                self.tts.say(s)
                self._emit("reply", " ".join(out))
        except Exception as e:
            traceback.print_exc()
            if not job.is_set():
                self._set("error")
                msg = ("Nie mogę połączyć się z modelem. Uruchom aplikację Ollama."
                       if type(e).__name__.startswith("Connect") else "Coś poszło nie tak.")
                self._emit("error", f"{type(e).__name__}: {e}")
                self.tts.say(msg)
                out.append(msg)
        finally:
            try:
                self.tts.wait()
            except Exception:
                pass
            answer = " ".join(out)
            if out and text:
                try:
                    self.mem.add("user", text)
                    self.mem.add("assistant", answer)
                except Exception:
                    traceback.print_exc()
            print(f"[LLM] {answer}" if answer else "[--]")
            with self._lock:
                if self._job is job:         # jesli nas ktos przerwal, stanem zajal sie interrupt()
                    self._job = None
                    self._busy.clear()
                    if out:
                        self._deaf_until = time.monotonic() + self.deaf_after
                    self._set("hearing" if self._hearing else "idle")


def run_headless(cfg):
    """Tryb bez okna (python main.py --no-gui) - do diagnostyki."""
    j = Jarvis(cfg, on_event=lambda k, v: print(f"  <{k}> {v}") if k != "reply" else None)
    try:
        j.run()
    except KeyboardInterrupt:
        pass
    finally:
        j.stop()
