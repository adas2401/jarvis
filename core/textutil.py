"""Czyste funkcje tekstowe (bez zaleznosci od audio/GUI) - latwe do testowania."""
import re

_TR = str.maketrans("ąćęłńóśźż", "acelnoszz")


def norm(text):
    """male litery, bez interpunkcji, pojedyncze spacje."""
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return re.sub(r"\s+", " ", t).strip()


def fold(text):
    """usuwa polskie ogonki (1 znak -> 1 znak, wiec indeksy sie zgadzaja)."""
    return text.translate(_TR)


# ---- halucynacje Whispera na szumie/ciszy (typowe dla polskiego) ----
_JUNK_SUBSTR = ("amara", "napisy", "ogladanie", "dziekuje za uwage",
                "dziekujemy za uwage", "subskrybuj", "tlumaczenie")


def is_junk(text):
    f = fold(norm(text))
    if len(f.replace(" ", "")) < 2:
        return True
    if f == "muzyka":
        return True
    if any(j in f for j in _JUNK_SUBSTR):
        return True
    w = f.split()
    if len(w) >= 6 and len(set(w)) <= 2:      # petla "tak tak tak tak ..."
        return True
    return False


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF]")


def clean_for_tts(text):
    t = _EMOJI.sub("", text)
    t = re.sub(r"[*_`#>|~\[\]{}]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t.lstrip("-–— ")


# ---- dzielenie strumienia LLM na kawalki do mowienia ----
_SENT = re.compile(r"(?<=[.!?…])\s+")
_CLAUSE = re.compile(r"(?<=[,;:])\s+")
MIN_FIRST = 18   # pierwszy kawalek moze byc krotszy niz zdanie, ale nie krotszy niz tyle znakow


def take_chunks(buf, first):
    """Zwraca (lista_gotowych_kawalkow, reszta_bufora).
    Pierwszy kawalek odpowiedzi tniemy tez na przecinku, zeby glos ruszyl szybciej."""
    parts = _SENT.split(buf)
    ready, rest = parts[:-1], parts[-1]
    if first and not ready:
        for m in _CLAUSE.finditer(rest):
            if m.start() >= MIN_FIRST:
                ready, rest = [rest[:m.start()]], rest[m.end():]
                break
    return [s.strip() for s in ready if s.strip()], rest
