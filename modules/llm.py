import json
from core.textutil import take_chunks
from modules import tools


class LLM:
    def __init__(self, cfg):
        import httpx
        self.host = cfg["ollama_host"]
        self.model = cfg["local_model"]
        self.sys = cfg["system_prompt"]
        self.opts = {"num_ctx": cfg.get("num_ctx", 4096),          # mniejszy kontekst = szybszy start odpowiedzi
                     "num_predict": cfg.get("num_predict", 220),   # glosowy asystent nie powinien się rozgadywac
                     "temperature": cfg.get("temperature", 0.6)}
        self.cl = httpx.Client(timeout=httpx.Timeout(120, connect=3))

    def warm(self):
        """Laduje model do pamieci przed pierwsza rozmowa. Nie wywala aplikacji, gdy Ollama nie dziala."""
        try:
            self.cl.post(f"{self.host}/api/chat",
                         json={"model": self.model, "messages": [], "keep_alive": "24h"})
            return True
        except Exception as e:
            print(f"[WARN] Ollama niedostepna ({e}). Uruchom aplikacje Ollama.")
            return False

    def _stream(self, msgs):
        body = {"model": self.model, "messages": msgs, "stream": True, "keep_alive": "24h",
                "options": self.opts, "tools": tools.SCHEMAS}
        with self.cl.stream("POST", f"{self.host}/api/chat", json=body) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if line:
                    yield json.loads(line).get("message", {})

    def reply(self, text, history, facts, cancel=None):
        """Generator kawalkow tekstu gotowych do wypowiedzenia (pierwszy leci juz po pierwszym przecinku/zdaniu)."""
        sysmsg = self.sys + (" Znane fakty o uzytkowniku: " + "; ".join(facts) if facts else "")
        msgs = [{"role": "system", "content": sysmsg}] + history + [{"role": "user", "content": text}]
        first = True
        for _ in range(3):
            buf, calls = "", []
            for m in self._stream(msgs):
                if cancel is not None and cancel.is_set():
                    return
                c = m.get("content", "")
                if c:
                    buf += c
                    ready, buf = take_chunks(buf, first)
                    for s in ready:
                        first = False
                        yield s
                calls += m.get("tool_calls") or []
            if buf.strip():
                first = False
                yield buf.strip()
            if not calls:
                return
            msgs.append({"role": "assistant", "content": buf, "tool_calls": calls})
            for tc in calls:
                if cancel is not None and cancel.is_set():
                    return
                f = tc["function"]
                args = f.get("arguments", {})
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                res = tools.run(f["name"], args)
                msgs.append({"role": "tool", "tool_name": f["name"],
                             "content": json.dumps(res, ensure_ascii=False)})
