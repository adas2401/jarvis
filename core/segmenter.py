"""Maszyna stanow: ciagly strumien blokow audio + prawdopodobienstwo mowy -> gotowe wypowiedzi.
Czysta logika (bez torch/sounddevice), dlatego da sie ja testowac bez sprzetu."""
import collections
import numpy as np
from audio import SR, BLOCK

BLOCK_MS = 1000.0 * BLOCK / SR   # 32 ms


class Segmenter:
    def __init__(self, thr=0.5, silence_ms=500, preroll_ms=320, min_speech_ms=250,
                 max_s=20.0, start_blocks=2):
        self.thr = thr
        self.sil_blocks = max(1, round(silence_ms / BLOCK_MS))
        self.min_blocks = max(1, round(min_speech_ms / BLOCK_MS))
        self.max_blocks = int(max_s * 1000 / BLOCK_MS)
        self.start_blocks = start_blocks
        self.pre = collections.deque(maxlen=max(1, round(preroll_ms / BLOCK_MS)))
        self.reset()

    def reset(self):
        self.pre.clear()
        self.buf = []
        self.active = False
        self.run = 0       # kolejne bloki mowy zanim uznamy, ze sie zaczela
        self.speech = 0    # bloki z mowa w biezacej wypowiedzi
        self.sil = 0       # kolejne bloki ciszy

    def feed(self, block, p):
        """Zwraca (zdarzenie, audio): 'start' | 'end' (z audio) | 'drop' | None."""
        if not self.active:
            self.pre.append(block)
            self.run = self.run + 1 if p >= self.thr else 0
            if self.run >= self.start_blocks:
                self.active = True
                self.buf = list(self.pre)          # pre-roll: nie ucinamy poczatku slowa
                self.pre.clear()
                self.speech, self.sil = self.run, 0
                return "start", None
            return None, None

        self.buf.append(block)
        if p >= max(0.1, self.thr - 0.15):         # histereza: w trakcie mowy prog nizszy
            self.speech += 1
            self.sil = 0
        else:
            self.sil += 1

        if self.sil >= self.sil_blocks or len(self.buf) >= self.max_blocks:
            keep = len(self.buf) - max(0, self.sil - 4)    # zostaw ~130 ms ciszy na koncu
            ok = self.speech >= self.min_blocks
            audio = np.concatenate(self.buf[:keep]) if ok else None
            self.reset()
            return ("end", audio) if ok else ("drop", None)
        return None, None
