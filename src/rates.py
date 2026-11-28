"""Керування швидкістю видачі потоку.

Три режими: реальний час (одна модельна секунда за одну справжню), прискорення
в K разів і максимальна швидкість без очікування для навантажувального тесту.
"""

from __future__ import annotations

import time


class Pacer:
    """Витримувати задане співвідношення модельного і справжнього часу."""

    MODES = ("realtime", "accel", "max")

    def __init__(self, mode: str = "max", speed: float = 1.0):
        if mode not in self.MODES:
            raise ValueError(f"режим має бути одним із {self.MODES}")
        self.mode = mode
        self.speed = 1.0 if mode == "realtime" else float(speed)
        self.t_wall0 = time.perf_counter()
        self.slept_s = 0.0
        self.overruns = 0

    def wait_until(self, model_time_s: float) -> None:
        """Зачекати, поки справжній час дожене модельний."""
        if self.mode == "max":
            return
        target = self.t_wall0 + model_time_s / self.speed
        delta = target - time.perf_counter()
        if delta > 0:
            self.slept_s += delta
            time.sleep(delta)
        else:
            self.overruns += 1

    @property
    def elapsed_s(self) -> float:
        return time.perf_counter() - self.t_wall0

    def summary(self, model_time_s: float) -> dict:
        el = self.elapsed_s
        return {
            "mode": self.mode,
            "speed": self.speed,
            "model_time_s": model_time_s,
            "wall_time_s": round(el, 3),
            "achieved_speedup": round(model_time_s / el, 1) if el > 0 else None,
            "slept_s": round(self.slept_s, 3),
            "overruns": self.overruns,
        }
