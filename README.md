# Jarvis — wersja MacBook (Apple Silicon)

Asystent głosowy z kulką jak w Iron Manie: **mikrofon słucha cały czas** (nie trzeba mówić „hey Jarvis"),
a na ekranie świeci animowana kulka, która reaguje na Twój głos i na to, co mówi Jarvis.

## Co się zmieniło
- **Bez wake wordu.** Mikrofon jest otwarty non-stop, Silero VAD sam wykrywa początek i koniec wypowiedzi
  (z „pre-rollem", żeby nie ucinać pierwszej sylaby). `openwakeword` został usunięty.
- **Kulka (PySide6):** przezroczyste okno zawsze na wierzchu, stany: słucham / słyszę / myślę / mówię / wyciszony / błąd.
- **Szybsze odpowiedzi:**
  - proste komendy (otwórz aplikację, głośność, bateria, CPU/RAM, godzina, data) idą **szybką ścieżką bez LLM**,
  - głos rusza już po pierwszym przecinku/zdaniu odpowiedzi LLM,
  - modele ładują się równolegle przy starcie (Whisper, Ollama, pamięć, VAD) i są rozgrzane przed pierwszą rozmową,
  - Whisper bez wolnych „fallbacków" temperatury, krótszy kontekst LLM, krótsza cisza kończąca wypowiedź (500 ms zamiast 700).
- **Poprawki:** filtr halucynacji Whispera na szumie („Napisy stworzone przez…"), `open_app` zgłasza błąd,
  gdy aplikacji nie ma, brak Ollamy/routera nie zawiesza już startu, automatyczny wybór polskiego głosu,
  `silero-vad` z pip (wcześniej `torch.hub` wymagał nieujętego w requirements `torchaudio`).

## Instalacja
```bash
brew install ollama portaudio
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ollama pull qwen2.5:7b
chmod +x Jarvis.command
```
- macOS: *System Settings → Privacy & Security → Microphone* → zezwól Terminalowi (to on uruchamia Jarvisa).
- Polski głos: *System Settings → Accessibility → Spoken Content → System voice → Manage Voices* → pobierz Zosia (Enhanced/Premium).
- Pierwszy start pobiera modele (Whisper ok. 1,6 GB, model embeddingów Chroma) — potrwa dłużej, kolejne są szybkie.
- Jeśli macOS blokuje `Jarvis.command` (plik z internetu): `xattr -dr com.apple.quarantine .`

## Start
Dwuklik na **`Jarvis.command`** (uruchomi też Ollamę, jeśli nie działa) albo:
```bash
python main.py            # z kulką
python main.py --no-gui   # tylko terminal (diagnostyka)
```
Po „READY" po prostu mów: „otwórz Safari", „ile mam baterii", „która godzina", „zapamiętaj, że trenuję w poniedziałki".

## Sterowanie kulką
| Akcja | Efekt |
|---|---|
| przeciągnięcie | przesuwa kulkę (pozycja jest zapamiętywana) |
| klik, gdy Jarvis myśli/mówi | natychmiast go ucisza |
| klik, gdy czeka | wycisza / włącza mikrofon (kulka szarzeje) |
| prawy klik | menu: wycisz, przerwij, napisy, zakończ |

Skoro słucha cały czas, **wycisz mikrofon kliknięciem**, gdy oglądasz film albo rozmawiasz z kimś obok.

## Strojenie (`config/settings.yaml`)
- **Jeszcze szybciej:** `vad.silence_ms: 400`; `llm.local_model: qwen2.5:3b`;
  `stt.model: mlx-community/whisper-small-mlx` (szybszy, ale słabszy po polsku).
- **Zbyt często reaguje na tło/TV:** `vad.threshold: 0.65`.
- **Ucina Ci koniec zdania, gdy robisz pauzy:** `vad.silence_ms: 700`.
- **Przerywanie Jarvisa głosem:** `vad.barge_in: true` — tylko ze słuchawkami. Na głośnikach laptopa Jarvis
  słyszałby sam siebie, dlatego domyślnie mikrofon jest „głuchy" podczas jego mówienia (klik w kulkę ucisza).

## Rozwiązywanie problemów
- **Kulka czerwona + „Mikrofon nie daje sygnału":** brak zgody w Privacy → Microphone.
- **„Nie mogę połączyć się z modelem":** uruchom aplikację Ollama.
- **Nic nie mówi:** sprawdź głos w *Spoken Content*; w terminalu zobaczysz ostrzeżenie o wybranym głosie.
- Czasy w terminalu: `[STT 0.8s]` = rozpoznawanie, `[1. kawalek po 1.6s]` = czas do pierwszego słowa Jarvisa.

## Moduły
VAD: Silero (ciągły) | STT: mlx-whisper (large-v3-turbo, pl) | LLM: Ollama (qwen2.5:7b, streaming + tool calling) |
TTS: macOS `say` (Zosia) | Pamięć: SQLite + ChromaDB | Sieć: RouterOS API (opcjonalnie) | GUI: PySide6

```
main.py              start        core/engine.py     pętla nasłuchu, stany, przerywanie
core/segmenter.py    wykrywanie wypowiedzi            core/intents.py   szybkie komendy bez LLM
ui/orb.py            kulka        modules/*          vad, stt, llm, tts, pamięć, narzędzia
tests/test_logic.py  testy logiki bez sprzętu (python tests/test_logic.py)
```

Uwaga: kod nie był uruchamiany na Twoim sprzęcie — przy błędzie wklej traceback.
