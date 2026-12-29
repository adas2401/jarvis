"""Kulka Jarvisa - przezroczyste, bezramkowe okno zawsze na wierzchu (PySide6).

Sterowanie:  przeciagnij = przesun | klik = przerwij mowienie / wycisz-wlacz mikrofon | prawy klik = menu
Stany:       loading, idle (slucha), hearing (slyszy Cie), thinking, speaking, muted, error
"""
import json
import math
import os
import random
import signal
import sys
import threading
import time

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QGuiApplication,
                           QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from core.engine import Jarvis

STATES = {
    "loading":  dict(col=(110, 170, 210), energy=0.20, spin=0.6,  glow=0.55, label="URUCHAMIAM"),
    "idle":     dict(col=(0, 200, 255),   energy=0.22, spin=0.45, glow=0.75, label="SŁUCHAM"),
    "hearing":  dict(col=(70, 225, 255),  energy=0.80, spin=1.3,  glow=1.05, label="SŁYSZĘ"),
    "thinking": dict(col=(125, 150, 255), energy=0.55, spin=3.2,  glow=0.95, label="MYŚLĘ"),
    "speaking": dict(col=(0, 230, 255),   energy=0.75, spin=1.0,  glow=1.15, label="MÓWIĘ"),
    "muted":    dict(col=(95, 105, 125),  energy=0.04, spin=0.08, glow=0.25, label="WYCISZONY"),
    "error":    dict(col=(255, 85, 85),   energy=0.50, spin=1.0,  glow=0.85, label="BŁĄD"),
}
QUIET = ("idle", "muted", "loading")          # w tych stanach rysujemy rzadziej (oszczednosc baterii)

# (promien w R, splaszczenie, predkosc, alfa, kreskowanie)
RINGS = [(1.90, 0.38, 1.0, 150, None), (2.15, 0.55, -0.7, 110, [6, 5]), (1.65, 0.28, 1.6, 170, [2, 4])]
# (promien w R, grubosc, rozpietosc deg, predkosc, przesuniecie deg, alfa)
ARCS = [(1.20, 3.0, 80, 1.2, 0, 215), (1.20, 3.0, 40, 1.2, 180, 215),
        (1.29, 2.0, 120, -0.8, 60, 160), (1.12, 1.2, 360, 0.0, 0, 70)]


def rgba(c, a=255):
    return QColor(int(max(0, min(255, c[0]))), int(max(0, min(255, c[1]))),
                  int(max(0, min(255, c[2]))), int(max(0, min(255, a))))


def tint(c, k):      # w strone bieli
    return tuple(v + (255 - v) * k for v in c)


def shade(c, k):     # przyciemnienie
    return tuple(v * k for v in c)


class Bridge(QObject):
    """Przenosi zdarzenia z watku silnika do watku GUI."""
    event = Signal(str, str)


class OrbWindow(QWidget):
    def __init__(self, engine, bridge, ui_cfg):
        super().__init__()
        self.engine = engine
        self.captions = bool(ui_cfg.get("captions", True))
        size = int(ui_cfg.get("size", 360))
        self.W, self.H = size, size + 80
        self.state_file = os.path.join("data", "ui_state.json")

        self.setWindowTitle("Jarvis")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(self.W, self.H)
        self._place()

        # --- stan animacji
        self.state = "loading"
        self.col = list(STATES["loading"]["col"])
        self.energy, self.spin, self.glow, self.amp = 0.2, 0.6, 0.55, 0.0
        self.ang, self.t = 0.0, 0.0
        self.last = time.perf_counter()
        rnd = random.Random(7)
        # czasteczki: [kat, promien(R), predkosc, rozmiar, faza]
        self.parts = [[rnd.uniform(0, 6.283), rnd.uniform(1.65, 2.45), rnd.uniform(-0.5, 0.5),
                       rnd.uniform(0.8, 2.2), rnd.uniform(0, 6.283)] for _ in range(36)]

        # --- napisy
        self.info, self.err, self.err_t = "Ładuję modele…", "", 0.0
        self.cap_user, self.cap_jarvis, self.cap_t = "", "", 0.0

        # --- mysz
        self._press = None
        self._origin = None
        self._moved = False

        bridge.event.connect(self.on_event)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)

    # ------------------------------------------------------------ pozycja okna
    def _place(self):
        pos = None
        try:
            with open(self.state_file, encoding="utf-8") as f:
                d = json.load(f)
            pt = QPoint(int(d["x"]), int(d["y"]))
            if QGuiApplication.screenAt(pt + QPoint(self.W // 2, self.H // 2)) is not None:
                pos = pt
        except Exception:
            pass
        if pos is None:
            g = QGuiApplication.primaryScreen().availableGeometry()
            pos = QPoint(g.right() - self.W - 24, g.bottom() - self.H - 24)
        self.move(pos)

    def _save_pos(self):
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump({"x": self.x(), "y": self.y()}, f)
        except Exception:
            pass

    # ------------------------------------------------------------ zdarzenia z silnika
    @Slot(str, str)
    def on_event(self, kind, value):
        now = time.perf_counter()
        if kind == "state" and value in STATES:
            self.state = value
            self.timer.setInterval(33 if value in QUIET else 16)
        elif kind == "heard":
            self.cap_user, self.cap_jarvis, self.cap_t = value, "", now
            self.err = ""
        elif kind == "reply":
            self.cap_jarvis, self.cap_t = value, now
        elif kind == "info":
            self.info = value
        elif kind == "error":
            self.err, self.err_t = value, now

    # ------------------------------------------------------------ animacja
    def _speech_env(self):
        """Sztuczna 'obwiednia mowy' - `say` nie daje poziomu audio."""
        t = self.t
        syll = abs(math.sin(t * 9.0)) * (0.55 + 0.45 * math.sin(t * 2.3 + 1.0))
        jitter = 0.5 + 0.5 * math.sin(t * 23.0 + math.sin(t * 5.0) * 2.0)
        return min(1.0, 0.25 + 0.55 * syll + 0.25 * jitter * syll)

    def tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self.last)
        self.last = now
        self.t += dt

        tgt = STATES.get(self.state, STATES["idle"])
        k = 1 - math.exp(-dt * 5.0)
        self.col = [c + (g - c) * k for c, g in zip(self.col, tgt["col"])]
        self.energy += (tgt["energy"] - self.energy) * k
        self.spin += (tgt["spin"] - self.spin) * k
        self.glow += (tgt["glow"] - self.glow) * k

        lvl = self.engine.level
        if self.state == "hearing":
            a = min(1.0, lvl * 1.4 + 0.15)
        elif self.state == "speaking":
            a = self._speech_env()
        elif self.state == "thinking":
            a = 0.25 + 0.15 * math.sin(self.t * 6.0)
        elif self.state == "idle":
            a = 0.08 + 0.05 * math.sin(self.t * 1.6) + min(0.25, lvl * 0.5)
        else:
            a = 0.05
        rate = 18.0 if a > self.amp else 6.0              # szybki atak, wolne opadanie
        self.amp += (a - self.amp) * (1 - math.exp(-dt * rate))

        self.ang += dt * 40.0 * self.spin
        for p in self.parts:
            p[0] += p[2] * dt * (0.25 + 0.6 * self.spin)
        self.update()

    # ------------------------------------------------------------ rysowanie
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx = cy = self.W / 2.0
        R = self.W * 0.15
        c = tuple(self.col)
        amp, t, glow = self.amp, self.t, self.glow
        centre = QPointF(cx, cy)

        # 1) poswiata
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        halo_r = R * (3.0 + 0.3 * amp)
        g = QRadialGradient(centre, halo_r)
        a0 = 120 * glow * (0.55 + 0.45 * amp)
        g.setColorAt(0.0, rgba(c, a0))
        g.setColorAt(0.35, rgba(c, a0 * 0.45))
        g.setColorAt(1.0, rgba(c, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(centre, halo_r, halo_r)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        # 2) pierscienie "zyroskopu" (przechylone elipsy)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i, (rad, squash, speed, alpha, dash) in enumerate(RINGS):
            p.save()
            p.translate(cx, cy)
            p.rotate(self.ang * speed + i * 60)
            p.scale(1.0, squash)
            pen = QPen(rgba(c, alpha * (0.5 + 0.5 * glow)), 1.6)
            pen.setCosmetic(True)
            if dash:
                pen.setDashPattern(dash)
            p.setPen(pen)
            p.drawEllipse(QPointF(0, 0), R * rad, R * rad)
            p.restore()

        # 3) pierscien kresek - "korektor" reagujacy na glos
        n = 72
        pen = QPen()
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        for i in range(n):
            a = math.radians(i * 360.0 / n + self.ang * 0.25)
            major = i % 6 == 0
            bump = amp * max(0.0, math.sin(a * 3 + t * 4.0))
            r1 = R * 1.36
            r2 = R * ((1.50 if major else 1.43) + 0.32 * bump)
            pen.setColor(rgba(c, (150 if major else 75) * (0.5 + 0.5 * glow)))
            pen.setWidthF(1.6 if major else 1.0)
            p.setPen(pen)
            p.drawLine(QPointF(cx + r1 * math.cos(a), cy + r1 * math.sin(a)),
                       QPointF(cx + r2 * math.cos(a), cy + r2 * math.sin(a)))

        # 4) luki
        for rad, width, span, speed, off, alpha in ARCS:
            pen = QPen(rgba(c, alpha * (0.5 + 0.5 * glow)), width)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            rr = R * rad
            start = int((self.ang * speed + off) * 16)
            p.drawArc(QRectF(cx - rr, cy - rr, 2 * rr, 2 * rr), start, int(span * 16))

        # 5) falujace kontury - oddychaja w rytmie glosu
        self._wobble(p, cx, cy, R * 1.08, R * 0.22 * amp, t, 1.0, 190, 2.0, c)
        self._wobble(p, cx, cy, R * 1.05, R * 0.14 * amp, t + 1.7, -1.4, 100, 1.2, c)

        # 6) rdzen - kula z odblaskiem
        core_r = R * (1.0 + 0.07 * amp + 0.012 * math.sin(t * 1.8))
        g = QRadialGradient(centre, core_r, QPointF(cx - core_r * 0.30, cy - core_r * 0.38))
        g.setColorAt(0.00, rgba((255, 255, 255), 255))
        g.setColorAt(0.20, rgba(tint(c, 0.65), 255))
        g.setColorAt(0.58, rgba(c, 240))
        g.setColorAt(1.00, rgba(shade(c, 0.28), 255))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(centre, core_r, core_r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(rgba(tint(c, 0.6), 170), 1.5))
        p.drawEllipse(centre, core_r, core_r)

        # 7) czasteczki
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.setPen(Qt.PenStyle.NoPen)
        for ang, rad, _sp, size, ph in self.parts:
            rr = R * rad * (1 + 0.04 * math.sin(t + ph))
            alpha = (40 + 120 * (0.5 + 0.5 * math.sin(t * 2.0 + ph))) * (0.4 + 0.6 * glow)
            p.setBrush(QBrush(rgba(tint(c, 0.3), alpha)))
            p.drawEllipse(QPointF(cx + rr * math.cos(ang), cy + rr * math.sin(ang) * 0.8), size, size)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

        if self.captions:
            self._draw_caption(p, c)
        p.end()

    def _wobble(self, p, cx, cy, base, depth, t, direction, alpha, width, c):
        N = 120
        path = QPainterPath()
        for i in range(N + 1):
            th = 2 * math.pi * i / N
            nz = (math.sin(th * 3 + direction * t * 2.1) * 0.5
                  + math.sin(th * 5 - direction * t * 3.3) * 0.3
                  + math.sin(th * 9 + direction * t * 5.2) * 0.2)
            rr = base + depth * (0.4 + nz)
            pt = QPointF(cx + rr * math.cos(th), cy + rr * math.sin(th))
            if i == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(rgba(c, alpha), width))
        p.drawPath(path)

    @staticmethod
    def _wrap(text, fm, maxw, maxlines=3):
        lines, cur = [], ""
        for w in text.split():
            trial = (cur + " " + w).strip()
            if fm.horizontalAdvance(trial) <= maxw or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) > maxlines:                    # pokaz koncowke (to, co wlasnie jest mowione)
            lines = lines[-maxlines:]
            lines[0] = "… " + lines[0]
        return lines

    def _draw_caption(self, p, c):
        now = time.perf_counter()
        cx = self.W / 2.0
        label = STATES.get(self.state, STATES["idle"])["label"]

        f = QFont()
        f.setPixelSize(11)
        f.setWeight(QFont.Weight.DemiBold)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(f)
        fm = QFontMetrics(f)
        a = 120 if self.state in QUIET else 225
        p.setPen(rgba(tint(c, 0.35), a))
        p.drawText(QPointF(cx - fm.horizontalAdvance(label) / 2.0, self.W - 10), label)

        text, color, alpha = "", (225, 248, 255), 1.0
        if self.err and (self.state == "error" or now - self.err_t < 12):
            text, color = self.err, (255, 140, 140)
        elif self.state == "loading" and self.info:
            text = self.info
        elif self.cap_user or self.cap_jarvis:
            age = now - self.cap_t
            if age < 9.0:
                text = self.cap_jarvis or ("› " + self.cap_user)
                alpha = 1.0 if age < 7.5 else max(0.0, (9.0 - age) / 1.5)
        if not text or alpha <= 0.01:
            return

        f2 = QFont()
        f2.setPixelSize(13)
        p.setFont(f2)
        fm2 = QFontMetrics(f2)
        lines = self._wrap(text, fm2, self.W - 56)
        wmax = max(fm2.horizontalAdvance(s) for s in lines)
        lh = 17
        box = QRectF(cx - wmax / 2.0 - 14, self.W + 2, wmax + 28, len(lines) * lh + 14)
        p.setBrush(QBrush(QColor(4, 14, 24, int(150 * alpha))))
        p.setPen(QPen(rgba(c, 80 * alpha), 1))
        p.drawRoundedRect(box, 10, 10)
        p.setPen(rgba(color, 255 * alpha))
        y = self.W + 2 + 7 + 12
        for s in lines:
            p.drawText(QPointF(cx - fm2.horizontalAdvance(s) / 2.0, y), s)
            y += lh

    # ------------------------------------------------------------ mysz / menu
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._press = e.globalPosition().toPoint()
            self._origin = self.pos()
            self._moved = False

    def mouseMoveEvent(self, e):
        if self._press is not None:
            d = e.globalPosition().toPoint() - self._press
            if self._moved or d.manhattanLength() > 5:
                self._moved = True
                self.move(self._origin + d)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._press is not None:
            if self._moved:
                self._save_pos()
            elif self.engine.state in ("thinking", "speaking"):
                self.engine.interrupt()
            else:
                self.engine.toggle_mute()
            self._press = None

    def contextMenuEvent(self, e):
        m = QMenu(self)
        a_mute = m.addAction("Włącz mikrofon" if self.engine.muted else "Wycisz mikrofon")
        a_stop = m.addAction("Przerwij mówienie")
        m.addSeparator()
        a_cap = m.addAction("Ukryj napisy" if self.captions else "Pokaż napisy")
        a_quit = m.addAction("Zakończ Jarvisa")
        act = m.exec(e.globalPos())
        if act == a_mute:
            self.engine.toggle_mute()
        elif act == a_stop:
            self.engine.interrupt()
        elif act == a_cap:
            self.captions = not self.captions
        elif act == a_quit:
            QApplication.quit()

    def closeEvent(self, e):
        self.engine.stop()
        e.accept()


def run_gui(cfg):
    app = QApplication(sys.argv)
    app.setApplicationName("Jarvis")
    bridge = Bridge()
    engine = Jarvis(cfg, on_event=lambda k, v: bridge.event.emit(k, str(v)))
    win = OrbWindow(engine, bridge, cfg.get("ui", {}))
    win.show()
    app.aboutToQuit.connect(engine.stop)

    signal.signal(signal.SIGINT, lambda *a: app.quit())     # Ctrl+C w terminalu
    tick = QTimer()
    tick.start(250)                                          # pozwala Pythonowi obsluzyc sygnaly
    tick.timeout.connect(lambda: None)

    threading.Thread(target=engine.run, daemon=True, name="jarvis-engine").start()
    sys.exit(app.exec())
