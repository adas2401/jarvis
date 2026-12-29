import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))   # sciezki config/ i data/ dzialaja z dowolnego miejsca


def main():
    from core.engine import load_config
    cfg = load_config()
    if "--no-gui" in sys.argv or not cfg.get("ui", {}).get("enabled", True):
        from core.engine import run_headless
        run_headless(cfg)
        return
    try:
        from ui.orb import run_gui
    except ImportError as e:
        sys.exit(f"Brak biblioteki okna ({e}).\nZainstaluj:  pip install PySide6   "
                 f"albo uruchom bez kulki:  python main.py --no-gui")
    run_gui(cfg)


if __name__ == "__main__":
    main()
