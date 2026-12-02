"""Animated replay of a simulation (tkinter, no extra dependency).

Left  : the building - one shaft per elevator, cars with their load, open doors
        highlighted, and the people waiting on each floor, coloured by the car
        they were allocated to (the key information of destination dispatch).
Right : clock, live metrics, per-car status and the latest stops.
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


class ReplayApp:
    def __init__(self, root: tk.Tk, cfg, result):
        self.root = root
        self.cfg = cfg
        self.res = result
        self.frames = result.frames
        self.floors = cfg.building.floors
        self.n_cars = cfg.elevators.count
        self.idx = 0
        self.playing = False
        self.speed = tk.IntVar(value=10)    # simulated seconds per real second
        self._pos = 0.0                     # fractional frame position while playing
        self._syncing = False               # True while the slider is moved by the code

        # journeys finished up to time t, for the live metrics
        done = sorted((p.alight_time, p.journey_time, p.wait_time)
                      for p in result.passengers if p.alight_time is not None)
        self._done_t = [d[0] for d in done]
        self._done_journey_cum = []
        acc = 0
        for d in done:
            acc += d[1]
            self._done_journey_cum.append(acc)
        self._call_t = sorted(p.time for p in result.passengers)
        self._stops = sorted(result.stops, key=lambda s: s.time)
        self._stop_t = [s.time for s in self._stops]

        root.title(f"Smart elevators - {cfg.name} - allocator: {result.metrics.allocator}")
        root.configure(bg=BG)
        self._build_layout()
        self.root.bind("<space>", lambda e: self.toggle())
        self.root.after(50, self._draw)

    # ------------------------------------------------------------------ layout
    def _build_layout(self):
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=12, pady=(12, 4))
        self.canvas = tk.Canvas(main, bg="white", highlightthickness=1,
                                highlightbackground=LINE, width=640, height=720)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self._draw())

        side = tk.Frame(main, bg=BG, width=330)
        side.pack(side="left", fill="y", padx=(12, 0))
        side.pack_propagate(False)
        self.clock = tk.Label(side, text="", font=("Segoe UI", 22, "bold"), bg=BG, fg=INK, anchor="w")
        self.clock.pack(fill="x")
        self.stats = tk.Label(side, text="", font=("Consolas", 10), bg=BG, fg=INK,
                              justify="left", anchor="w")
        self.stats.pack(fill="x", pady=(6, 10))
        tk.Label(side, text="Cars", font=("Segoe UI", 11, "bold"), bg=BG, fg=INK, anchor="w").pack(fill="x")
        self.cars = tk.Label(side, text="", font=("Consolas", 10), bg=BG, fg=INK, justify="left", anchor="w")
        self.cars.pack(fill="x", pady=(2, 10))
        tk.Label(side, text="Latest stops", font=("Segoe UI", 11, "bold"), bg=BG, fg=INK, anchor="w").pack(fill="x")
        self.log = tk.Listbox(side, font=("Consolas", 9), height=12, bg="white", fg=INK,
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
        self.slider = ttk.Scale(bar, from_=0, to=len(self.frames) - 1, orient="horizontal",
                                command=self._on_slide)
        self.slider.pack(side="left", fill="x", expand=True, padx=12)

    # ----------------------------------------------------------------- control
    def toggle(self):
        self.playing = not self.playing
        self.play_btn.configure(text="Pause" if self.playing else "Play")
        if self.playing:
            if self.idx >= len(self.frames) - 1:
                self.idx = 0
                self._pos = 0.0
            self._tick()

    def _on_slide(self, value):
        if self._syncing:            # moved by _tick, which draws itself
            return
        self.idx = int(float(value))
        self._pos = float(self.idx)
        self._draw()

    TICK_MS = 40                     # 25 redraws per second whatever the speed

    def _tick(self):
        if not self.playing:
            return
        try:
            speed = max(1, int(self.speed.get()))
        except (tk.TclError, ValueError):
            speed = 1
        # linear speed: `speed` simulated seconds (= frames) per real second
        self._pos = min(len(self.frames) - 1, max(self._pos, self.idx) + speed * self.TICK_MS / 1000)
        self.idx = int(self._pos)
        self._syncing = True
        self.slider.set(self.idx)
        self._syncing = False
        self._draw()
        if self.idx >= len(self.frames) - 1:
            self.toggle()
            return
        self.root.after(self.TICK_MS, self._tick)

    # ----------------------------------------------------------------- drawing
    def _draw(self):
        c = self.canvas
        c.delete("all")
        w, h = max(c.winfo_width(), 200), max(c.winfo_height(), 200)
        f = self.frames[self.idx]
        top, bottom, left = 20, 20, 90
        row = (h - top - bottom) / self.floors
        shaft_w = min(110, (w - left - 20) / self.n_cars)
        right = left + shaft_w * self.n_cars + 10

        def y_of(pos):
            return h - bottom - (pos + 1) * row

        for fl in range(self.floors):
            y = y_of(fl)
            c.create_line(left - 80, y + row, right, y + row, fill=LINE)
            label = "L" if fl == self.cfg.building.lobby_floor else str(fl)
            c.create_text(left - 70, y + row / 2, text=label, fill=MUTED, font=("Segoe UI", 9))
            # one dot per waiting person, in the colour of the car allocated to them
            dots = [k for k, cnt in enumerate(f.waiting_by_car[fl]) for _ in range(cnt)]
            for j, k in enumerate(dots[:6]):
                x = left - 52 + j * 8
                c.create_oval(x, y + row / 2 - 3, x + 6, y + row / 2 + 3,
                              fill=CAR_COLORS[k % len(CAR_COLORS)], outline="")
            if len(dots) > 6:
                c.create_text(left - 4, y + row / 2, text=f"+{len(dots) - 6}", fill=INK,
                              font=("Segoe UI", 8), anchor="e")
        cap = self.cfg.elevators.capacity
        for k in range(self.n_cars):
            x0 = left + k * shaft_w + 6
            x1 = x0 + shaft_w - 12
            c.create_rectangle(x0, top, x1, h - bottom, outline=LINE)
            y = y_of(f.positions[k])
            color = CAR_COLORS[k % len(CAR_COLORS)]
            fill_h = (row - 4) * f.loads[k] / cap
            c.create_rectangle(x0 + 2, y + 2, x1 - 2, y + row - 2, outline=color, width=2,
                               fill="#ffffff")
            if f.loads[k]:
                c.create_rectangle(x0 + 3, y + row - 3 - fill_h, x1 - 3, y + row - 3,
                                   outline="", fill=color)
            if f.doors[k]:
                c.create_rectangle(x0 - 1, y, x1 + 1, y + row, outline="#f2c94c", width=3)
            c.create_text((x0 + x1) / 2, y + row / 2, text=str(f.loads[k]),
                          fill=INK, font=("Segoe UI", 9, "bold"))
            c.create_text((x0 + x1) / 2, top - 9, text=f"E{k}", fill=color, font=("Segoe UI", 9, "bold"))
        self._update_side(f)

    def _update_side(self, f):
        t = max(f.t, 0)
        self.clock.configure(text=f"t = {t // 60:02d}:{t % 60:02d}")
        calls = bisect.bisect_right(self._call_t, t)
        k = bisect.bisect_right(self._done_t, t)
        avg = self._done_journey_cum[k - 1] / k if k else 0.0
        self.stats.configure(text=(f"calls so far     : {calls}\n"
                                   f"delivered        : {k}\n"
                                   f"waiting now      : {sum(f.waiting)}\n"
                                   f"riding now       : {sum(f.loads)}\n"
                                   f"avg journey (s)  : {avg:.1f}"))
        lines = []
        for i in range(self.n_cars):
            lines.append(f"E{i}  floor {f.positions[i]:4.1f}  load {f.loads[i]:2d}  {f.states[i]}")
        self.cars.configure(text="\n".join(lines))
        j = bisect.bisect_right(self._stop_t, t)
        self.log.delete(0, "end")
        for s in reversed(self._stops[max(0, j - 18):j]):
            self.log.insert("end", f"{s.time:5d}s E{s.elevator} @{s.floor:2d}  in:{len(s.boarded)} out:{len(s.alighted)}")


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
    root.geometry("1040x800")
    ReplayApp(root, cfg, result)
    root.mainloop()
