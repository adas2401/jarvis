"""Szybka sciezka: proste komendy obslugiwane lokalnie, BEZ czekania na LLM (odpowiedz w ulamku sekundy).
handle() zwraca: tekst do powiedzenia | "" (zrobione po cichu) | None (zapytaj LLM)."""
import datetime
import re
from core.textutil import norm, fold

NAME = re.compile(r"^(?:(?:hej|hey|ej|halo|ok|okej) )?(?:jarvis\w*|jarwis\w*|dzarwis\w*|garwis\w*)\b ?")
STOP = {"stop", "cicho", "przestan", "wystarczy", "dosc", "cisza", "zamilknij"}
OPEN_VERBS = {"otworz", "uruchom", "odpal", "wlacz", "wystartuj"}
SKIP_WORDS = {"aplikacje", "aplikacja", "program", "apke"}
FILLER = {"prosze", "teraz", "dla", "mnie", "na", "komputerze", "macu"}

ALIASES = {
    "przegladarke": "Safari", "przegladarka": "Safari", "internet": "Safari", "safari": "Safari",
    "chrome": "Google Chrome", "chroma": "Google Chrome", "krom": "Google Chrome",
    "terminal": "Terminal", "finder": "Finder",
    "kalendarz": "Calendar", "kalendarza": "Calendar",
    "notatki": "Notes", "notatnik": "Notes",
    "wiadomosci": "Messages", "poczte": "Mail", "poczta": "Mail", "maila": "Mail",
    "muzyke": "Music", "muzyka": "Music",
    "ustawienia": "System Settings", "kalkulator": "Calculator", "mapy": "Maps",
    "zdjecia": "Photos", "przypomnienia": "Reminders",
    "code": "Visual Studio Code", "vs code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
}

DNI = ["poniedziałek", "wtorek", "środa", "czwartek", "piątek", "sobota", "niedziela"]
MIES = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca",
        "sierpnia", "września", "października", "listopada", "grudnia"]


def _time_reply(now):
    if now.minute == 0:
        return f"Jest godzina {now.hour}."
    return f"Jest {now.hour}:{now.minute:02d}."


def _date_reply(now):
    return f"Dziś jest {DNI[now.weekday()]}, {now.day} {MIES[now.month - 1]} {now.year}."


def _open_app(f, n, tools):
    fw, nw = f.split(), n.split()
    i = 1 if fw and fw[0] == "prosze" else 0
    if i >= len(fw) or fw[i] not in OPEN_VERBS:
        return None
    i += 1
    if i < len(fw) and fw[i] in ("mi", "nam"):
        i += 1
    if i < len(fw) and fw[i] in SKIP_WORDS:
        i += 1
    name_f, name_n = fw[i:], nw[i:]
    while name_f and name_f[-1] in FILLER:
        name_f.pop()
        name_n.pop()
    if not name_f:
        return None
    key = " ".join(name_f)
    app = ALIASES.get(key) or " ".join(w.capitalize() for w in name_n)
    res = tools.run("open_app", {"name": app})
    return f"Otwieram {app}." if "ok" in res else None     # nie wyszlo -> niech zdecyduje LLM


def _volume(f, tools):
    m = re.search(r"\bglosnosc\w*\b.*?(\d{1,3})", f) or re.search(r"(\d{1,3})\D*\bglosnosc", f)
    if m:
        lvl = max(0, min(100, int(m.group(1))))
        res = tools.run("set_volume", {"level": lvl})
        return f"Głośność {lvl} procent." if "ok" in res else None
    if re.search(r"\b(wycisz|wylacz) (dzwiek|glosniki|komputer)\b", f):
        tools.run("set_volume", {"level": 0})
        return "Wyciszone."
    delta = 15 if re.search(r"\bglosniej\b", f) else -15 if re.search(r"\bciszej\b", f) else 0
    if delta:
        cur = tools.run("get_volume", {})
        cur = cur.get("level") if isinstance(cur, dict) else None
        lvl = max(0, min(100, (50 if cur is None else cur) + delta))
        tools.run("set_volume", {"level": lvl})
        return f"Głośność {lvl} procent."
    return None


def handle(text, tools, now=None):
    now = now or datetime.datetime.now()
    n = norm(text)
    f = fold(n)
    had_name = False
    m = NAME.match(f)
    if m:
        had_name = True
        n, f = n[m.end():], f[m.end():]
    if not f:
        return "Słucham?" if had_name else ""
    if len(f.split()) > 9:
        return None                                   # dlugie/zlozone -> LLM
    if f in STOP:
        return ""

    if re.search(r"\b(ktora|jaka)\b.{0,15}\bgodzin", f) or f in ("godzina", "czas"):
        return _time_reply(now)
    if re.search(r"\b(jaki|jaka)\b.{0,20}\b(dzis\w*|dzien|date|data)\b", f):
        return _date_reply(now)

    if re.search(r"\bbateri\w*", f) and not re.search(r"iphone|telefon|sluchawk|zegarek|pilot", f):
        s = tools.run("system_stats", {})
        pct = s.get("battery") if isinstance(s, dict) else None
        if pct is None:
            return "Ten komputer nie ma baterii."
        return f"Bateria {int(pct)} procent" + (", ładuje się." if s.get("charging") else ".")
    if re.search(r"\b(procesor\w*|cpu|ram|obciazeni\w*)\b", f):
        s = tools.run("system_stats", {})
        if isinstance(s, dict) and "cpu" in s:
            return f"Procesor {int(s['cpu'])} procent, pamięć {int(s['ram'])} procent."

    v = _volume(f, tools)
    if v:
        return v
    return _open_app(f, n, tools)
