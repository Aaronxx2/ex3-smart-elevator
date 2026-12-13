"""Animated replay of a simulation (tkinter, no extra dependency).

Left  : the building - one shaft per elevator (floors it does not serve are
        hatched), cars with their load, open doors highlighted, and the people
        waiting on each floor coloured by the car allocated to them.
Right : clock, live metrics, per-car status and the latest contract events.
Bottom: play / pause, speed, and a time slider to jump anywhere.
"""
from __future__ import annotations

import bisect
import tkinter as tk
from tkinter import ttk

CAR_COLORS = ["#2f80ed", "#eb5757", "#27ae60", "#f2994a", "#9b51e0", "#00a3a3", "#c0392b", "#6d4c41"]
BG = "#f7f8fa"
INK = "#1f2933"
MUTED = "#7b8794"
LINE = "#d9dde3"
HATCH = "#eef0f3"


class ReplayApp:
    TICK_MS = 40                     # 25 redraws per second whatever the speed

    def __init__(self, root: tk.Tk, cfg, result):
        self.root = root
        self.cfg = cfg
        self.res = result
        self.frames = result.frames
        self.floors = result.floors
        self.lo, self.hi = self.floors[0], self.floors[-1]
        self.specs = cfg.building.elevators
        self.n_cars = len(self.specs)
        self.idx = 0
        self.playing = False
        self.speed = tk.IntVar(value=10)    # simulated seconds per real second
        self._pos = 0.0
        self._syncing = False
        self._frame_t = [f.t for f in self.frames]
        done = sorted((p.t_drop, p.journey) for p in result.trips if p.t_drop is not None)
        self._done_t = [d[0] for d in done]
        self._done_cum = []
        acc = 0.0
        for d in done:
            acc += d[1]
            self._done_cum.append(acc)
        self._call_t = sorted(p.t_call for p in result.trips)
        self._rows = [r for r in result.rows if r.event != "ASSIGN"]
        self._row_t = [r.time_s for r in self._rows]
        self._lobby = cfg.building.lobby

        root.title(f"Smart elevators - {cfg.building.name} - algorithm: {result.metrics.algorithm}")
        root.configure(bg=BG)
        self._build_layout()
        root.bind("<space>", lambda e: self.toggle())
        root.after(50, self._draw)

    # ------------------------------------------------------------------ layout
    def _build_layout(self):
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=12, pady=(12, 4))
        self.canvas = tk.Canvas(main, bg="white", highlightthickness=1, highlightbackground=LINE,
                                width=640, height=720)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._draw())
        side = tk.Frame(main, bg=BG, width=410)
        side.pack(side="left", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        self.clock = tk.Label(side, text="", font=("Segoe UI", 22, "bold"), bg=BG, fg=INK, anchor="w")
        self.clock.pack(fill="x")
        self.stats = tk.Label(side, text="", font=("Consolas", 10), bg=BG, fg=INK, justify="left", anchor="w")
        self.stats.pack(fill="x", pady=(6, 10))
        tk.Label(side, text="Cars", font=("Segoe UI", 11, "bold"), bg=BG, fg=INK, anchor="w").pack(fill="x")
        self.cars = tk.Label(side, text="", font=("Consolas", 10), bg=BG, fg=INK, justify="left", anchor="w")
        self.cars.pack(fill="x", pady=(2, 10))
        tk.Label(side, text="Latest events", font=("Segoe UI", 11, "bold"), bg=BG, fg=INK, anchor="w").pack(fill="x")
        self.log = tk.Listbox(side, font=("Consolas", 9), height=14, bg="white", fg=INK,
                              highlightthickness=0, borderwidth=1, relief="solid")
        self.log.pack(fill="x", pady=(2, 0))
        m = self.res.metrics
        tk.Label(side, text=(f"Final: avg journey {m.avg_journey}s, avg wait {m.avg_wait}s,\n"
                             f"p95 {m.p95_journey}s, {m.delivered}/{m.requests} delivered"),
                 font=("Segoe UI", 9), bg=BG, fg=MUTED, justify="left", anchor="w").pack(fill="x", pady=6)
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        self.play_btn = ttk.Button(bar, text="Play", width=8, command=self.toggle)
        self.play_btn.pack(side="left")
        ttk.Label(bar, text="  speed x").pack(side="left")
        ttk.Spinbox(bar, from_=1, to=200, textvariable=self.speed, width=5).pack(side="left")
        self.slider = ttk.Scale(bar, from_=0, to=max(0, len(self.frames) - 1), orient="horizontal",
                                command=self._on_slide)
        self.slider.pack(side="left", fill="x", expand=True, padx=12)

    # ----------------------------------------------------------------- control
    def toggle(self):
        self.playing = not self.playing
        self.play_btn.configure(text="Pause" if self.playing else "Play")
        if self.playing:
            if self.idx >= len(self.frames) - 1:
                self.idx, self._pos = 0, 0.0
            self._tick()

    def _on_slide(self, value):
        if self._syncing:
            return
        self.idx = int(float(value))
        self._pos = float(self.idx)
        self._draw()

    def _tick(self):
        if not self.playing:
            return
        try:
            speed = max(1, int(self.speed.get()))
        except (tk.TclError, ValueError):
            speed = 1
        dt = self.cfg_dt()
        self._pos = min(len(self.frames) - 1, max(self._pos, self.idx) + speed * self.TICK_MS / 1000 / dt)
        self.idx = int(self._pos)
        self._syncing = True
        self.slider.set(self.idx)
        self._syncing = False
        self._draw()
        if self.idx >= len(self.frames) - 1:
            self.toggle()
            return
        self.root.after(self.TICK_MS, self._tick)

    def cfg_dt(self) -> float:
        if len(self.frames) > 1:
            return max(1e-3, self.frames[1].t - self.frames[0].t)
        return 1.0

    # ----------------------------------------------------------------- drawing
    def _draw(self):
        if not self.frames:
            return
        c = self.canvas
        c.delete("all")
        w, h = max(c.winfo_width(), 200), max(c.winfo_height(), 200)
        f = self.frames[self.idx]
        top, bottom, left = 24, 20, 96
        n_rows = self.hi - self.lo + 1
        row = (h - top - bottom) / n_rows
        shaft_w = min(110, (w - left - 20) / self.n_cars)
        right = left + shaft_w * self.n_cars + 10

        def y_of(pos):
            return h - bottom - (pos - self.lo + 1) * row

        for fl in range(self.lo, self.hi + 1):
            y = y_of(fl)
            c.create_line(left - 86, y + row, right, y + row, fill=LINE)
            if fl not in self.cfg.building.floors:
                continue
            label = "L" if fl == self._lobby else str(fl)
            c.create_text(left - 76, y + row / 2, text=label, fill=MUTED, font=("Segoe UI", 9))
            dots = f.waiting.get(fl, [])
            for j, k in enumerate(dots[:6]):
                x = left - 58 + j * 8
                c.create_oval(x, y + row / 2 - 3, x + 6, y + row / 2 + 3,
                              fill=CAR_COLORS[k % len(CAR_COLORS)], outline="")
            if len(dots) > 6:
                c.create_text(left - 4, y + row / 2, text=f"+{len(dots) - 6}", fill=INK,
                              font=("Segoe UI", 8), anchor="e")
        for k, spec in enumerate(self.specs):
            x0 = left + k * shaft_w + 6
            x1 = x0 + shaft_w - 12
            for fl in range(self.lo, self.hi + 1):
                if fl not in spec.floors:
                    y = y_of(fl)
                    c.create_rectangle(x0, y, x1, y + row, fill=HATCH, outline="")
            c.create_rectangle(x0, top, x1, h - bottom, outline=LINE)
            y = y_of(f.positions[k])
            color = CAR_COLORS[k % len(CAR_COLORS)]
            cap = max(1, spec.max_persons)
            fill_h = (row - 4) * min(1.0, f.loads[k] / cap)
            c.create_rectangle(x0 + 2, y + 2, x1 - 2, y + row - 2, outline=color, width=2, fill="#ffffff")
            if f.loads[k]:
                c.create_rectangle(x0 + 3, y + row - 3 - fill_h, x1 - 3, y + row - 3, outline="", fill=color)
            if f.doors[k]:
                c.create_rectangle(x0 - 1, y, x1 + 1, y + row, outline="#f2c94c", width=3)
            c.create_text((x0 + x1) / 2, y + row / 2, text=str(f.loads[k]), fill=INK, font=("Segoe UI", 9, "bold"))
            c.create_text((x0 + x1) / 2, top - 10, text=spec.id, fill=color, font=("Segoe UI", 9, "bold"))
        self._update_side(f)

    def _update_side(self, f):
        t = max(f.t, 0.0)
        self.clock.configure(text=f"t = {int(t) // 60:02d}:{t % 60:04.1f}")
        calls = bisect.bisect_right(self._call_t, t)
        k = bisect.bisect_right(self._done_t, t)
        avg = self._done_cum[k - 1] / k if k else 0.0
        waiting = sum(len(v) for v in f.waiting.values())
        self.stats.configure(text=(f"calls so far     : {calls}\n"
                                   f"delivered        : {k}\n"
                                   f"waiting now      : {waiting}\n"
                                   f"riding now       : {sum(f.loads)}\n"
                                   f"avg journey (s)  : {avg:.1f}"))
        lines = [f"{s.id:3s} floor {f.positions[i]:5.1f}  load {f.loads[i]:2d}  {f.states[i]}"
                 for i, s in enumerate(self.specs)]
        self.cars.configure(text="\n".join(lines))
        j = bisect.bisect_right(self._row_t, t)
        self.log.delete(0, "end")
        for r in reversed(self._rows[max(0, j - 20):j]):
            self.log.insert("end", f"{r.time_s:8.2f}s {r.elevator_id:3s} {r.event:7s} {r.request_id} @{r.floor}")


def enable_dpi_awareness() -> None:
    """Crisp rendering on Windows high-DPI screens (no-op elsewhere)."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def run_gui(cfg, result) -> None:
    enable_dpi_awareness()
    root = tk.Tk()
    root.geometry("1140x840")
    ReplayApp(root, cfg, result)
    root.mainloop()
