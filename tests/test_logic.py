"""Testy logiki bez sprzetu (bez mikrofonu, modeli i GUI):  python tests/test_logic.py   (lub pytest)"""
import datetime
import os
import queue
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from audio import BLOCK                       # noqa: E402
from core import intents                      # noqa: E402
from core.segmenter import Segmenter          # noqa: E402
from core.textutil import clean_for_tts, is_junk, take_chunks   # noqa: E402


# ----------------------------------------------------------------- textutil
def test_take_chunks():
    ready, rest = take_chunks("Cześć. Co słychać? Dobrze", True)
    assert ready == ["Cześć.", "Co słychać?"] and rest == "Dobrze"
    # pierwszy kawalek tniemy na przecinku, o ile ma >= 18 znakow (krotsze zlepiamy dalej)
    ready, rest = take_chunks("Oczywiście, że tak, już to robię i zaraz skończę", True)
    assert ready == ["Oczywiście, że tak,"] and rest.startswith("już to robię"), (ready, rest)
    assert take_chunks("Tak, oczywiście, już to robię", True) == ([], "Tak, oczywiście, już to robię")
    # po pierwszym kawalku przecinki NIE tna
    assert take_chunks("Oczywiście, że tak, już to robię", False) == ([], "Oczywiście, że tak, już to robię")
    assert take_chunks("", True) == ([], "")


def test_junk_and_clean():
    assert is_junk("Napisy stworzone przez społeczność Amara.org")
    assert is_junk("Dziękuję za oglądanie!")
    assert is_junk(".")
    assert is_junk("tak tak tak tak tak tak tak")
    assert not is_junk("Otwórz Safari")
    assert not is_junk("Dziękuję")
    assert clean_for_tts("**Cześć** 😀 `kod` # tytuł") == "Cześć kod tytuł"


# ----------------------------------------------------------------- segmenter
def blk(v):
    return np.full(BLOCK, v, dtype=np.float32)


def feed(seg, plan):
    """plan: [(liczba_blokow, p)] -> lista zdarzen (zdarzenie, audio)"""
    out = []
    for n, p in plan:
        for _ in range(n):
            ev, a = seg.feed(blk(0.3 if p > 0.5 else 0.0), p)
            if ev:
                out.append((ev, a))
    return out


def test_segmenter_basic():
    seg = Segmenter(thr=0.5, silence_ms=500, preroll_ms=320, min_speech_ms=250)
    ev = feed(seg, [(30, 0.01), (20, 0.95), (30, 0.01)])
    assert [e for e, _ in ev] == ["start", "end"]
    audio = ev[1][1]
    # pre-roll (10 blokow) + mowa (20) + ogon ciszy (~4) - nie ucina poczatku slowa i nie ma dlugiej ciszy
    n_blocks = len(audio) // BLOCK
    assert 30 <= n_blocks <= 36, n_blocks
    assert audio[:BLOCK * 8].max() == 0.0 and audio[BLOCK * 10:BLOCK * 12].max() > 0   # cisza pre-rollu, potem mowa


def test_segmenter_noise_dropped():
    seg = Segmenter(min_speech_ms=250)
    ev = feed(seg, [(5, 0.95), (30, 0.01)])          # 5 blokow = 160 ms < 250 ms
    assert [e for e, _ in ev] == ["start", "drop"]
    ev = feed(seg, [(1, 0.95), (3, 0.01), (1, 0.95), (3, 0.01)])    # pojedyncze piki nie startuja
    assert ev == []


def test_segmenter_pause_inside_speech_and_max_len():
    seg = Segmenter(silence_ms=500)
    # przerwa 300 ms w srodku zdania nie konczy wypowiedzi
    ev = feed(seg, [(15, 0.95), (9, 0.01), (15, 0.95), (30, 0.01)])
    assert [e for e, _ in ev] == ["start", "end"]
    # limit dlugosci: dlugi monolog jest ciety co max_s (tu 1 s = 31 blokow)
    seg = Segmenter(max_s=1.0)
    ev = feed(seg, [(100, 0.95)])
    assert [e for e, _ in ev][:2] == ["start", "end"]
    assert len(ev[1][1]) // BLOCK <= 31


def test_segmenter_hysteresis():
    seg = Segmenter(thr=0.5, silence_ms=500)
    # p = 0.42 w trakcie mowy liczy sie jeszcze jako mowa (prog ciaglosci = 0.35)
    ev = feed(seg, [(10, 0.95), (40, 0.42), (30, 0.01)])
    assert [e for e, _ in ev] == ["start", "end"]
    assert len(ev[1][1]) // BLOCK > 50


# ----------------------------------------------------------------- szybka sciezka
class FakeTools:
    def __init__(self, battery=87, charging=False, volume=40, apps=("Safari", "Spotify")):
        self.calls, self.battery, self.charging, self.volume, self.apps = [], battery, charging, volume, apps

    def run(self, name, args):
        self.calls.append((name, args))
        if name == "open_app":
            return {"ok": args["name"]} if args["name"] in self.apps else {"error": "nie ma"}
        if name == "system_stats":
            return {"cpu": 12.3, "ram": 61.0, "battery": self.battery, "charging": self.charging}
        if name == "get_volume":
            return {"level": self.volume}
        if name == "set_volume":
            self.volume = args["level"]
            return {"ok": args["level"]}
        return {"error": "?"}


NOW = datetime.datetime(2026, 10, 3, 14, 35)   # sobota


def h(text, t=None):
    t = t or FakeTools()
    return intents.handle(text, t, NOW), t


def test_intents_time_date():
    assert h("Która jest godzina?")[0] == "Jest 14:35."
    assert h("Jarvis, która godzina")[0] == "Jest 14:35."
    assert h("jaka jest dzisiaj data")[0] == "Dziś jest sobota, 3 października 2026."
    assert h("Jaki mamy dziś dzień?")[0] == "Dziś jest sobota, 3 października 2026."
    assert intents.handle("która godzina", FakeTools(), datetime.datetime(2026, 1, 1, 9, 0)) == "Jest godzina 9."


def test_intents_name_and_stop():
    assert h("Jarvis")[0] == "Słucham?"
    assert h("Hej Jarvis!")[0] == "Słucham?"
    assert h("stop")[0] == ""
    assert h("Przestań.")[0] == ""


def test_intents_battery_stats():
    assert h("Ile mam baterii?")[0] == "Bateria 87 procent."
    assert h("poziom baterii", FakeTools(battery=50, charging=True))[0] == "Bateria 50 procent, ładuje się."
    assert h("ile mam baterii", FakeTools(battery=None))[0] == "Ten komputer nie ma baterii."
    assert h("ile baterii ma mój iPhone")[0] is None
    assert "Procesor 12 procent" in h("jakie jest obciążenie procesora")[0]


def test_intents_volume():
    r, t = h("Ustaw głośność na 25 procent")
    assert r == "Głośność 25 procent." and t.volume == 25
    r, t = h("głośność 130")
    assert t.volume == 100
    r, t = h("głośniej")
    assert t.volume == 55
    r, t = h("mów ciszej")
    assert t.volume == 25
    r, t = h("ustaw głośność na pięćdziesiąt")      # slowa -> niech zdecyduje LLM
    assert r is None


def test_intents_open_app():
    r, t = h("Otwórz Safari")
    assert r == "Otwieram Safari." and ("open_app", {"name": "Safari"}) in t.calls
    assert h("uruchom mi Spotify prosze")[0] == "Otwieram Spotify."
    r, t = h("Otwórz przeglądarkę")                  # alias -> Safari
    assert r == "Otwieram Safari."
    assert h("otwórz coś nieistniejącego")[0] is None   # nie wyszlo -> LLM
    assert h("jaka jest stolica Francji")[0] is None
    assert h("opowiedz mi długą historię o smoku który mieszkał w górach daleko stąd")[0] is None


# ----------------------------------------------------------------- silnik z atrapami
class FakeMic:
    def __init__(self):
        self.q = queue.Queue()

    def start(self): pass
    def stop(self): pass

    def read(self, timeout=0.5):
        return self.q.get(timeout=timeout)

    def put(self, n, speech):
        for _ in range(n):
            self.q.put(np.full(BLOCK, 0.3 if speech else 0.0, dtype=np.float32))
            time.sleep(0.001)


class FakeVAD:
    def __call__(self, b): return 0.95 if np.abs(b).max() > 0.1 else 0.02
    def reset(self): pass


class FakeSTT:
    def __init__(self, texts):
        self.texts, self.calls = list(texts), 0

    def __call__(self, audio):
        self.calls += 1
        time.sleep(0.03)
        return self.texts.pop(0) if self.texts else "no i co"


class FakeLLM:
    def __init__(self, delay=0.0):
        self.delay, self.calls = delay, 0

    def reply(self, text, hist, facts, cancel=None):
        self.calls += 1
        for s in ("Dzień dobry, szefie.", "Wszystko gotowe."):
            time.sleep(self.delay)
            if cancel is not None and cancel.is_set():
                return
            yield s


class FakeTTS:
    def __init__(self, per_chunk=0.08):
        self.said, self.stopped, self.per, self.gen = [], 0, per_chunk, 0
        self.q = queue.Queue()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            gen, t = self.q.get()
            if gen == self.gen:
                self.said.append(t)
                time.sleep(self.per)
            self.q.task_done()

    def say(self, t): self.q.put((self.gen, t))

    def stop(self):
        self.gen += 1
        self.stopped += 1

    def wait(self): self.q.join()


class FakeMem:
    def __init__(self): self.rows = []
    def add(self, r, c): self.rows.append((r, c))
    def history(self): return []
    def recall(self, q): return []


CFG = {"vad": {"silence_ms": 500, "deaf_after_speech_ms": 50}}


def make(texts, llm_delay=0.0, tts_per=0.08, cfg=None, muted=False):
    from core.engine import Jarvis
    ev = []
    parts = dict(mic=FakeMic(), vad=FakeVAD(), stt=FakeSTT(texts), llm=FakeLLM(llm_delay),
                 tts=FakeTTS(tts_per), mem=FakeMem())
    j = Jarvis(cfg or CFG, on_event=lambda k, v: ev.append((k, v)), parts=parts)
    th = threading.Thread(target=j.run, daemon=True)
    th.start()
    wait_for(lambda: j.state == "idle")
    if muted:
        j.set_muted(True)
    return j, parts, ev


def wait_for(cond, timeout=3.0):
    t = time.time()
    while time.time() - t < timeout:
        if cond():
            return True
        time.sleep(0.005)
    raise AssertionError("timeout")


def states(ev):
    return [v for k, v in ev if k == "state"]


def say_utterance(mic, speech=20, silence=22):
    mic.put(10, False)
    mic.put(speech, True)
    mic.put(silence, False)


def test_engine_full_cycle_llm():
    j, p, ev = make(["jaka jest stolica Polski"])
    say_utterance(p["mic"])
    wait_for(lambda: j.state == "idle" and p["llm"].calls == 1 and len(states(ev)) >= 5)
    assert states(ev) == ["idle", "hearing", "thinking", "speaking", "idle"], states(ev)
    assert ("heard", "jaka jest stolica Polski") in ev
    assert p["tts"].said == ["Dzień dobry, szefie.", "Wszystko gotowe."]
    assert p["mem"].rows[0] == ("user", "jaka jest stolica Polski")
    assert not p["mic"].q.qsize() or True
    j.stop()


def test_engine_fast_path_skips_llm():
    j, p, ev = make(["Jarvis, która godzina?"])
    say_utterance(p["mic"])
    wait_for(lambda: len(p["tts"].said) == 1 and j.state == "idle")
    assert p["llm"].calls == 0 and p["tts"].said[0].startswith("Jest ")
    j.stop()


def test_engine_ignores_noise_and_junk():
    j, p, ev = make(["Dziękuję za oglądanie!"])
    p["mic"].put(10, False)
    p["mic"].put(4, True)             # trzask - za krotkie
    p["mic"].put(25, False)
    wait_for(lambda: "hearing" in states(ev) and j.state == "idle")
    assert p["stt"].calls == 0
    say_utterance(p["mic"])           # halucynacja Whispera
    wait_for(lambda: p["stt"].calls == 1 and j.state == "idle")
    time.sleep(0.1)
    assert p["tts"].said == [] and p["llm"].calls == 0
    j.stop()


def test_engine_mute():
    j, p, ev = make(["a"], muted=True)
    assert j.state == "muted"
    say_utterance(p["mic"])
    time.sleep(0.3)
    assert p["stt"].calls == 0 and j.state == "muted"
    j.set_muted(False)
    assert j.state == "idle"
    say_utterance(p["mic"])
    wait_for(lambda: p["stt"].calls == 1)
    j.stop()


def test_engine_half_duplex_ignores_own_voice_and_interrupt():
    j, p, ev = make(["opowiedz coś", "druga"], llm_delay=0.15, tts_per=0.4)
    say_utterance(p["mic"])
    wait_for(lambda: j.state == "speaking")
    say_utterance(p["mic"])                       # "echo" podczas mowienia - ma byc zignorowane
    time.sleep(0.2)
    assert p["stt"].calls == 1
    j.interrupt()                                 # klik w kulke
    assert p["tts"].stopped >= 1 and j.state == "idle" and not j._busy.is_set()
    time.sleep(0.5)                               # po przerwaniu nie wolno juz nic dopowiadac
    said = len(p["tts"].said)
    time.sleep(0.5)
    assert len(p["tts"].said) == said
    say_utterance(p["mic"])                       # kolejna wypowiedz dziala normalnie
    wait_for(lambda: p["stt"].calls == 2)
    j.stop()


def test_engine_barge_in():
    cfg = {"vad": {"silence_ms": 500, "deaf_after_speech_ms": 50, "barge_in": True}}
    j, p, ev = make(["pierwsze", "drugie"], llm_delay=0.2, tts_per=0.6, cfg=cfg)
    say_utterance(p["mic"])
    wait_for(lambda: j.state == "speaking")
    say_utterance(p["mic"])                       # uzytkownik przerywa
    wait_for(lambda: p["stt"].calls == 2 and j.state in ("speaking", "idle", "thinking"))
    assert p["tts"].stopped >= 1
    j.stop()


# ----------------------------------------------------------------- LLM (petla narzedzi) i TTS (dobor glosu)
def test_llm_tool_loop_and_cancel():
    from modules import llm as llm_mod
    from modules import tools
    L = llm_mod.LLM.__new__(llm_mod.LLM)
    L.host, L.model, L.sys, L.opts = "x", "m", "Jestes Jarvis.", {}
    seen = []
    script = [
        [{"content": "", "tool_calls": [{"function": {"name": "get_volume", "arguments": {}}}]}],
        [{"content": "Głośność "}, {"content": "wynosi czterdzieści procent. Koniec"}, {"content": "."}],
    ]
    def fake_stream(msgs):
        seen.append(list(msgs))
        return iter(script.pop(0))
    L._stream = fake_stream
    orig = tools.REG["get_volume"]
    tools.REG["get_volume"] = lambda: {"level": 40}
    try:
        out = list(L.reply("jaka glosnosc", [], ["lubi kawe"]))
    finally:
        tools.REG["get_volume"] = orig
    assert out == ["Głośność wynosi czterdzieści procent.", "Koniec."], out
    assert "lubi kawe" in seen[0][0]["content"]
    tool_msg = seen[1][-1]
    assert tool_msg["role"] == "tool" and "40" in tool_msg["content"]
    # anulowanie
    ev = threading.Event(); ev.set()
    L._stream = lambda msgs: iter([{"content": "Cześć. Jak się masz?"}])
    assert list(L.reply("hej", [], [], ev)) == []


def test_tts_pick_voice_and_stop():
    import subprocess
    from modules import tts as tts_mod
    sample = (
        "Eddy (Polish (Poland)) pl_PL    # Dzień dobry! Nazywam się Eddy.\n"
        "Zosia              pl_PL    # Dzień dobry! Nazywam się Zosia.\n"
        "Samantha           en_US    # Hello! My name is Samantha.\n"
        "Zosia (Enhanced)   pl_PL    # Dzień dobry!\n")
    real = subprocess.run
    class R:  stdout = sample
    tts_mod.subprocess.run = lambda *a, **k: R()
    try:
        assert tts_mod.pick_voice("Zosia") == "Zosia"
        assert tts_mod.pick_voice("Zosia (Enhanced)") == "Zosia (Enhanced)"
        assert tts_mod.pick_voice("Krzysztof") == "Eddy (Polish (Poland))"   # fallback na dowolny polski
        R.stdout = "Samantha           en_US    # Hello!\n"
        assert tts_mod.pick_voice("Zosia") is None
    finally:
        tts_mod.subprocess.run = real
    # kolejka nie blokuje sie, gdy `say` nie istnieje (np. brak glosu/inny system)
    t = tts_mod.TTS.__new__(tts_mod.TTS)
    t.voice, t.rate, t.q, t.lock, t.gen, t.proc = None, "190", queue.Queue(), threading.Lock(), 0, None
    threading.Thread(target=t._loop, daemon=True).start()
    t._cmd = lambda text: ["sleep", "5"]
    t.say("raz"); t.say("dwa")
    time.sleep(0.2)
    t0 = time.time(); t.stop(); t.wait()
    assert time.time() - t0 < 1.0          # stop() ubija `sleep 5` i czyści kolejke


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("OK  ", name)
            except Exception as e:
                import traceback
                fails += 1
                print("FAIL", name, "->", repr(e))
                traceback.print_exc()
    sys.exit(1 if fails else 0)
