#!/bin/bash
# Dwuklik uruchamia Jarvisa: startuje Ollame (jesli nie dziala) i pokazuje kulke.
cd "$(dirname "$0")" || exit 1

if [ ! -d .venv ]; then
  echo "Brak .venv - najpierw wykonaj instalacje z README.md"; read -n 1 -s -r -p "Nacisnij klawisz..."; exit 1
fi
source .venv/bin/activate

if ! curl -s -m 1 http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
  echo "Uruchamiam Ollame..."
  (open -a Ollama 2>/dev/null || (ollama serve >/dev/null 2>&1 &))
  for _ in $(seq 1 30); do
    curl -s -m 1 http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
    sleep 0.5
  done
fi

exec python main.py "$@"
