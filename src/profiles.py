"""Моделі навантаження побутових приладів.

Кожна модель віддає потужність приладу в задані моменти часу. Модель описана
як набір відрізків (segment) з постійною потужністю, коефіцієнтом потужності,
множником пускового струму та розмахом внутрішньої мінливості. Поза відрізками
прилад перебуває в режимі очікування і споживає `standby_w`.

Числові значення параметрів: див. `PARAM_SOURCES` у кінці модуля. Там, де
даташиту конкретного приладу немає, значення позначене як оцінка, узгоджена з
формою профілів набору UK-DALE.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import numpy as np

SEC_PER_DAY = 86400


@dataclass
class Segment:
    """Відрізок роботи приладу: [start, end) секунд від початку добового циклу."""

    start: float
    end: float
    power_w: float
    pf: float
    inrush: float = 1.0          # множник потужності на першій секунді відрізка
    ripple: float = 0.0          # відносний розмах мінливості всередині відрізка
    ripple_period_s: float = 600.0


@dataclass
class ApplianceProfile:
    """Профіль одного приладу: добовий розклад відрізків плюс режим очікування."""

    appliance_id: str
    standby_w: float
    standby_pf: float
    segments: list[Segment] = field(default_factory=list)

    # службові масиви, зібрані один раз у `finalize`
    _starts: np.ndarray | None = None
    _ends: np.ndarray | None = None
    _p: np.ndarray | None = None
    _pf: np.ndarray | None = None
    _inrush: np.ndarray | None = None
    _ripple: np.ndarray | None = None
    _rperiod: np.ndarray | None = None

    def finalize(self) -> "ApplianceProfile":
        segs = sorted(self.segments, key=lambda s: s.start)
        if not segs:
            segs = [Segment(-1.0, -1.0, self.standby_w, self.standby_pf)]
        self._starts = np.array([s.start for s in segs], dtype=np.float64)
        self._ends = np.array([s.end for s in segs], dtype=np.float64)
        self._p = np.array([s.power_w for s in segs], dtype=np.float64)
        self._pf = np.array([s.pf for s in segs], dtype=np.float64)
        self._inrush = np.array([s.inrush for s in segs], dtype=np.float64)
        self._ripple = np.array([s.ripple for s in segs], dtype=np.float64)
        self._rperiod = np.array([s.ripple_period_s for s in segs], dtype=np.float64)
        return self

    def sample(self, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Потужність, Вт, і коефіцієнт потужності в моменти `t` (секунди доби)."""
        if self._starts is None:
            self.finalize()
        tt = np.asarray(t, dtype=np.float64) % SEC_PER_DAY
        idx = np.searchsorted(self._starts, tt, side="right") - 1
        valid = idx >= 0
        idx_c = np.clip(idx, 0, len(self._starts) - 1)
        inside = valid & (tt < self._ends[idx_c])

        p = np.where(inside, self._p[idx_c], self.standby_w)
        pf = np.where(inside, self._pf[idx_c], self.standby_pf)

        # пусковий струм: перша секунда після вмикання
        rel = tt - self._starts[idx_c]
        start_up = inside & (rel < 1.0)
        p = np.where(start_up, p * self._inrush[idx_c], p)

        # мінливість усередині відрізка: детермінована, без генератора випадкових чисел
        rip = self._ripple[idx_c]
        need = inside & (rip > 0)
        if np.any(need):
            phase = 2 * np.pi * rel / np.maximum(self._rperiod[idx_c], 1.0)
            wave = 0.5 * (np.sin(phase) + np.sin(2.7 * phase + 1.1))
            p = np.where(need, p * (1.0 + rip * wave), p)
        return np.maximum(p, 0.0), np.clip(pf, 0.05, 1.0)


def _rand_times(rng: np.random.Generator, n: int, lo_h: float, hi_h: float) -> np.ndarray:
    return np.sort(rng.uniform(lo_h * 3600, hi_h * 3600, size=n))


def fridge(rng: np.random.Generator) -> ApplianceProfile:
    """Холодильник: циклічна робота компресора, пусковий струм на вмиканні."""
    period = float(rng.uniform(1800, 2700))        # 30–45 хв повний цикл
    duty = float(rng.uniform(0.30, 0.42))
    p_on = float(rng.uniform(90, 140))
    offset = float(rng.uniform(0, period))
    segs: list[Segment] = []
    t = -offset
    while t < SEC_PER_DAY:
        s0 = max(t, 0.0)
        s1 = min(t + duty * period, SEC_PER_DAY)
        if s1 > s0:
            segs.append(Segment(s0, s1, p_on, 0.65, inrush=5.0, ripple=0.04,
                                ripple_period_s=120.0))
        t += period
    return ApplianceProfile("fridge", standby_w=1.2, standby_pf=0.45,
                            segments=segs).finalize()


def kettle(rng: np.random.Generator) -> ApplianceProfile:
    """Електрочайник: короткі імпульси повної потужності, активне навантаження."""
    n = int(rng.integers(4, 8))
    p = float(rng.uniform(1800, 2200))
    segs = []
    for t0 in _rand_times(rng, n, 6.0, 23.0):
        dur = float(rng.uniform(140, 220))
        segs.append(Segment(float(t0), float(t0) + dur, p, 0.99))
    return ApplianceProfile("kettle", standby_w=0.4, standby_pf=0.40,
                            segments=segs).finalize()


def washer(rng: np.random.Generator) -> ApplianceProfile:
    """Пральна машина: залив, нагрів, прання, віджим."""
    t0 = float(rng.uniform(9 * 3600, 20 * 3600))
    phases = [
        (float(rng.uniform(100, 160)), 55.0, 0.60, 1.0),      # залив
        (float(rng.uniform(780, 1020)), float(rng.uniform(1800, 2100)), 0.99, 1.0),  # нагрів
        (float(rng.uniform(1500, 2100)), 320.0, 0.58, 3.0),   # прання, обертання барабана
        (float(rng.uniform(360, 540)), 480.0, 0.62, 2.5),     # віджим
    ]
    segs, t = [], t0
    for dur, p, pf, inr in phases:
        segs.append(Segment(t, t + dur, p, pf, inrush=inr, ripple=0.12,
                            ripple_period_s=90.0))
        t += dur
    return ApplianceProfile("washer", standby_w=0.5, standby_pf=0.40,
                            segments=segs).finalize()


def tv(rng: np.random.Generator) -> ApplianceProfile:
    """Телевізор: тривале змінне навантаження у вечірні години."""
    t0 = float(rng.uniform(17 * 3600, 19.5 * 3600))
    dur = float(rng.uniform(2.0, 5.0)) * 3600
    p = float(rng.uniform(55, 115))
    return ApplianceProfile("tv", standby_w=0.8, standby_pf=0.45, segments=[
        Segment(t0, t0 + dur, p, 0.92, ripple=0.18, ripple_period_s=900.0)
    ]).finalize()


def pc(rng: np.random.Generator) -> ApplianceProfile:
    """Персональний комп'ютер: робочий день, перехід між простоєм і навантаженням."""
    t0 = float(rng.uniform(8 * 3600, 10 * 3600))
    dur = float(rng.uniform(6.0, 10.0)) * 3600
    p = float(rng.uniform(95, 180))
    return ApplianceProfile("pc", standby_w=2.1, standby_pf=0.50, segments=[
        Segment(t0, t0 + dur, p, 0.95, ripple=0.35, ripple_period_s=1200.0)
    ]).finalize()


def standby(rng: np.random.Generator) -> ApplianceProfile:
    """Пристрій постійного очікування: маршрутизатор, зарядний блок, приставка."""
    p = float(rng.uniform(1.5, 4.0))
    return ApplianceProfile("standby", standby_w=p, standby_pf=0.48,
                            segments=[]).finalize()


FACTORY = {
    "fridge": fridge,
    "kettle": kettle,
    "washer": washer,
    "tv": tv,
    "pc": pc,
    "standby": standby,
}

#: Частки типів приладів у парку для імітації. Сума дорівнює одиниці.
DEFAULT_MIX = {
    "fridge": 0.20,
    "kettle": 0.15,
    "washer": 0.10,
    "tv": 0.20,
    "pc": 0.15,
    "standby": 0.20,
}

PARAM_SOURCES = {
    "fridge": "потужність компресора 90–140 Вт і робочий цикл 0,30–0,42: оцінка за "
              "формою добових профілів холодильників у наборі UK-DALE [UK-DALE]; "
              "пусковий струм 5x на час до 1 с: властивість асинхронного двигуна",
    "kettle": "1800–2200 Вт: типова потужність побутових електрочайників, що "
              "обмежена струмом розетки 10–16 А при 230 В; PF близько 1, бо "
              "навантаження активне",
    "washer": "фази й тривалості: оцінка за профілями пральних машин UK-DALE; "
              "потужність нагрівача 1800–2100 Вт",
    "tv":     "55–115 Вт: оцінка для телевізорів з діагоналлю 43–55 дюймів",
    "pc":     "95–180 Вт: оцінка для настільного комп'ютера без дискретної "
              "відеокарти високого класу",
    "standby": "1,5–4,0 Вт: сукупне споживання групи пристроїв у режимі "
               "очікування; нормативна межа на один пристрій 0,5–1,0 Вт за "
               "Регламентом (ЄС) 1275/2008 [EU1275]",
}


def build_park(n: int, seed: int = 8, mix: dict[str, float] | None = None,
               kinds: list[str] | None = None) -> list[ApplianceProfile]:
    """Побудувати парк із `n` приладів: або перелік типів, або розподіл частками."""
    rng = np.random.default_rng(seed)
    if kinds:
        seq = [kinds[i % len(kinds)] for i in range(n)]
        return [FACTORY[k](rng) for k in seq]
    mix = mix or DEFAULT_MIX
    kinds = list(mix.keys())
    probs = np.array([mix[k] for k in kinds], dtype=np.float64)
    probs = probs / probs.sum()
    chosen = rng.choice(len(kinds), size=n, p=probs)
    return [FACTORY[kinds[int(c)]](rng) for c in chosen]
