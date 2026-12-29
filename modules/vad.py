import torch
from audio import SR


class VAD:
    """Silero VAD: prawdopodobienstwo mowy dla jednego bloku 512 probek (32 ms)."""

    def __init__(self):
        torch.set_num_threads(1)          # VAD ma byc lekki, nie walczy z Whisperem o rdzenie
        try:
            from silero_vad import load_silero_vad      # pip install silero-vad (model w paczce, bez sieci)
            self.m = load_silero_vad()
        except ImportError:
            self.m, _ = torch.hub.load("snakers4/silero-vad", "silero_vad", trust_repo=True)

    def __call__(self, block):
        with torch.no_grad():
            return float(self.m(torch.from_numpy(block), SR).item())

    def reset(self):
        self.m.reset_states()
