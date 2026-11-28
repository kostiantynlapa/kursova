"""Генератор потоку подій від вузлів обліку.

Модуль зводить профілі приладів (`profiles.py`) у події за схемою підрозділу
3.1 пояснювальної записки: додає вимірювальний шум датчика, квантування ADC,
дрейф годинника вузла та керовані дефекти потоку (втрати, дублікати,
позачергова доставка, пропуски полів, фізичні аномалії).

Обчислення векторизоване по всьому парку: один блок тиків для всіх вузлів
рахується кількома операціями numpy, тому кількість вузлів не множить
накладні витрати інтерпретатора.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import heapq
import numpy as np

from profiles import ApplianceProfile, build_park
from park_sampler import ParkSampler

SCHEMA_V = 1

# Параметри вимірювального тракту вузла (ті самі, що в прошивці, Додаток А).
ADC_MAX = 4095
# Повні шкали аналогових каналів навмисно взяті з запасом над порогами алертів:
# інакше порушення маскується насиченням ADC (підрозділ 3.3 записки).
V_FS = 300.0          # повна шкала каналу напруги, В
I_FS = 20.0           # повна шкала каналу струму, А

# Пороги станів приладу, Вт. Перераховані під окремий побутовий прилад:
# межа 1 Вт відділяє вимкнений прилад від режиму очікування, 15 Вт відділяє
# режим очікування від найменших тривало працюючих навантажень, 1500 Вт
# відділяє нагрівальні навантаження (чайник, нагрівач пральної машини).
P_OFF_MAX, P_STANDBY_MAX, P_PEAK_MIN = 1.0, 15.0, 1500.0

# Пороги алертів для розетки 230 В / 16 А
V_MIN, V_MAX = 200.0, 250.0
I_MAX, P_MAX = 16.0, 3680.0

ALERT_V_LOW, ALERT_V_HIGH, ALERT_I_HIGH, ALERT_P_HIGH = 0x01, 0x02, 0x04, 0x08

STATE_NAMES = {0: "off", 1: "standby", 2: "active", 3: "peak"}

# Відносне середньоквадратичне відхилення вимірювального шуму.
# PZEM-004T v3.0 нормує похибку 0,5 % як межу; за правилом трьох сигм
# прийнято sigma = 0,005 / 3. Це припущення, а не значення з даташиту.
SIGMA_REL = 0.005 / 3.0

ANOMALY_KINDS = ("sag", "inrush", "stuck", "out_of_range")


@dataclass
class GenConfig:
    """Параметри одного прогону генератора."""

    n_devices: int = 5
    duration_s: float = 86400.0
    period_s: float = 10.0
    adc_hz: float = 10.0
    hifi: bool = True                  # True: інтегрувати інтервал на adc_hz
    seed: int = 8
    start_ms: int = 1795564800000      # 2026-11-25T00:00:00Z, початок модельної доби
    plugs_per_home: int = 5

    loss: float = 0.0
    dup: float = 0.0
    late: float = 0.0
    late_delay_s: float = 45.0
    null: float = 0.0
    anomaly: float = 0.0

    net_delay_s: float = 0.12          # середня мережева затримка доставки, с
    reorder: bool = True
    tick_block: int = 6                # скільки періодів в одному блоці
    adaptive: bool = False             # рідша публікація в стані спокою
    idle_every: int = 6                # у спокої публікувати кожен K-й інтервал
    hifi_chunk_events: int = 200_000   # обмеження пам'яті для режиму hifi


@dataclass
class GenStats:
    intervals_measured: int = 0
    events_generated: int = 0
    events_emitted: int = 0
    events_lost: int = 0
    events_duplicated: int = 0
    events_late: int = 0
    fields_nulled: int = 0
    anomalies: dict = field(default_factory=lambda: {k: 0 for k in ANOMALY_KINDS})
    delays_ms: list = field(default_factory=list)
    keep_delays: bool = False

    def as_dict(self) -> dict:
        d = {"intervals_measured": self.intervals_measured,
             "events_generated": self.events_generated,
             "events_emitted": self.events_emitted,
             "events_lost": self.events_lost,
             "events_duplicated": self.events_duplicated,
             "events_late": self.events_late,
             "fields_nulled": self.fields_nulled}
        d.update({f"anomaly_{k}": v for k, v in self.anomalies.items()})
        return d


def grid_voltage(t_s: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Напруга мережі: номінал 230 В, добова хвиля та шум.

    Добова складова відтворює просідання у вечірній пік споживання. Номінал
    230 В і допуск 10 % (207…253 В) відповідають чинним нормам якості
    електроенергії [NKREKP550].
    """
    hour = (t_s % 86400) / 3600.0
    daily = (-4.5 * np.exp(-0.5 * ((hour - 20.0) / 2.6) ** 2)
             - 2.0 * np.exp(-0.5 * ((hour - 8.5) / 1.8) ** 2)
             + 1.8 * np.exp(-0.5 * ((hour - 3.5) / 2.2) ** 2))
    return 230.0 + daily + rng.normal(0.0, 0.8, size=t_s.shape)


def quantize(x: np.ndarray, full_scale: float) -> np.ndarray:
    """Квантування на 4095 рівнів 12-бітного ADC у межах повної шкали."""
    codes = np.clip(np.rint(x / full_scale * ADC_MAX), 0, ADC_MAX)
    return codes * full_scale / ADC_MAX


def classify_state(p: np.ndarray) -> np.ndarray:
    st = np.zeros(p.shape, dtype=np.uint8)
    st = np.where(p >= P_OFF_MAX, 1, st)
    st = np.where(p >= P_STANDBY_MAX, 2, st)
    st = np.where(p >= P_PEAK_MIN, 3, st)
    return st.astype(np.uint8)


def check_alerts(v: np.ndarray, i: np.ndarray, p: np.ndarray) -> np.ndarray:
    a = np.zeros(v.shape, dtype=np.uint8)
    a |= np.where(v < V_MIN, ALERT_V_LOW, 0).astype(np.uint8)
    a |= np.where(v > V_MAX, ALERT_V_HIGH, 0).astype(np.uint8)
    a |= np.where(i > I_MAX, ALERT_I_HIGH, 0).astype(np.uint8)
    a |= np.where(p > P_MAX, ALERT_P_HIGH, 0).astype(np.uint8)
    return a


class StreamGenerator:
    """Потік подій за моделлю схеми 3.1."""

    def __init__(self, cfg: GenConfig, park: list[ApplianceProfile] | None = None,
                 kinds: list[str] | None = None):
        self.cfg = cfg
        self.rng = np.random.default_rng(cfg.seed)
        park = park or build_park(cfg.n_devices, seed=cfg.seed, kinds=kinds)
        self.park = park
        self.sampler = ParkSampler(park)
        n = cfg.n_devices
        idx = np.arange(n)
        self.home_ids = [f"home{i // cfg.plugs_per_home + 1:05d}" for i in idx]
        self.device_ids = [f"plug{i + 1:05d}" for i in idx]
        self.appliance_ids = self.sampler.appliance_ids
        self.phase_s = self.rng.uniform(0.0, cfg.period_s, size=n)
        self.drift_ppm = self.rng.normal(0.0, 30.0, size=n)
        self.rssi_base = self.rng.integers(-78, -48, size=n)
        self.energy_wh = np.zeros(n, dtype=np.float64)
        self.seq_base = np.zeros(n, dtype=np.int64)
        self.last_state = np.zeros(n, dtype=np.uint8)
        self.last_v = np.full(n, 230.0)
        self.last_i = np.zeros(n)
        self.last_p = np.zeros(n)
        self.stats = GenStats()
        self.n_ticks = int(cfg.duration_s // cfg.period_s)

    # ------------------------------------------------------------------ фізика

    def _measure_block(self, tick_from: int, tick_to: int) -> dict:
        """Виміряні величини для всіх вузлів на тиках [tick_from, tick_to)."""
        cfg = self.cfg
        nd, nt = cfg.n_devices, tick_to - tick_from
        ticks = np.arange(tick_from, tick_to, dtype=np.float64)
        dev_idx = np.repeat(np.arange(nd), nt)
        t_end = ((np.tile(ticks, nd) + 1.0) * cfg.period_s
                 + self.phase_s[dev_idx])

        if cfg.hifi:
            k = max(int(round(cfg.period_s * cfg.adc_hz)), 1)
            offs = (np.arange(k, dtype=np.float64) + 0.5) * (cfg.period_s / k)
            m = t_end.size
            step = max(cfg.hifi_chunk_events // max(k, 1), 1)
            v_rms = np.empty(m); i_rms = np.empty(m)
            p_act = np.empty(m); pf = np.empty(m)
            for a in range(0, m, step):
                b = min(a + step, m)
                tg = (t_end[a:b, None] - cfg.period_s + offs[None, :])
                di = np.repeat(dev_idx[a:b], k)
                pi, pfi = self.sampler.sample(di, tg.ravel())
                pi = pi.reshape(b - a, k); pfi = pfi.reshape(b - a, k)
                vi = grid_voltage(tg.ravel(), self.rng).reshape(b - a, k)
                ii = pi / np.maximum(vi * pfi, 1e-6)
                v_rms[a:b] = np.sqrt((vi * vi).mean(axis=1))
                i_rms[a:b] = np.sqrt((ii * ii).mean(axis=1))
                p_act[a:b] = (vi * ii * pfi).mean(axis=1)
                pf[a:b] = pfi.mean(axis=1)
        else:
            t_mid = t_end - cfg.period_s * 0.5
            p_act, pf = self.sampler.sample(dev_idx, t_mid)
            v_rms = grid_voltage(t_mid, self.rng)
            i_rms = p_act / np.maximum(v_rms * pf, 1e-6)

        # фізичні аномалії
        if cfg.anomaly > 0:
            m = t_end.size
            sel = self.rng.random(m) < cfg.anomaly
            if np.any(sel):
                kinds = self.rng.integers(0, len(ANOMALY_KINDS), size=m)
                for code, kind in enumerate(ANOMALY_KINDS):
                    mk = sel & (kinds == code)
                    cnt = int(mk.sum())
                    if not cnt:
                        continue
                    self.stats.anomalies[kind] += cnt
                    if kind == "sag":
                        v_rms[mk] = self.rng.uniform(178.0, 199.0, cnt)
                        i_rms[mk] = p_act[mk] / np.maximum(v_rms[mk] * pf[mk], 1e-6)
                    elif kind == "inrush":
                        p_act[mk] = np.maximum(p_act[mk], 60.0) * \
                            self.rng.uniform(4.0, 9.0, cnt)
                        i_rms[mk] = p_act[mk] / np.maximum(v_rms[mk] * pf[mk], 1e-6)
                    elif kind == "stuck":
                        prev = np.where(np.arange(m)[mk] % nt == 0,
                                        self.last_v[dev_idx[mk]], np.nan)
                        shift_v = np.concatenate(([np.nan], v_rms[:-1]))
                        shift_i = np.concatenate(([np.nan], i_rms[:-1]))
                        shift_p = np.concatenate(([np.nan], p_act[:-1]))
                        vv = np.where(np.isnan(prev), shift_v[mk], prev)
                        ii_ = np.where(np.isnan(prev), shift_i[mk],
                                       self.last_i[dev_idx[mk]])
                        pp = np.where(np.isnan(prev), shift_p[mk],
                                      self.last_p[dev_idx[mk]])
                        v_rms[mk], i_rms[mk], p_act[mk] = vv, ii_, pp
                    else:  # out_of_range
                        v_rms[mk] = self.rng.uniform(258.0, 268.0, cnt)
                        i_rms[mk] = self.rng.uniform(17.0, 24.0, cnt)
                        p_act[mk] = v_rms[mk] * i_rms[mk] * pf[mk]

        m = t_end.size
        v_meas = quantize(v_rms * (1.0 + self.rng.normal(0.0, SIGMA_REL, m)), V_FS)
        i_meas = quantize(i_rms * (1.0 + self.rng.normal(0.0, SIGMA_REL, m)), I_FS)
        p_meas = v_meas * i_meas * pf

        # накопичена енергія: інтеграл потужності в межах кожного вузла, Вт*год
        e = (np.cumsum(p_meas.reshape(nd, nt), axis=1) * (cfg.period_s / 3600.0)
             + self.energy_wh[:, None])
        self.energy_wh = e[:, -1].copy()
        e = e.ravel()

        state = classify_state(p_meas)

        # Адаптивна періодика: у станах off і standby вузол публікує кожен
        # idle_every-й інтервал, а також завжди при зміні стану. Поле seq при
        # цьому нумерує надіслані повідомлення, а не інтервали вимірювання,
        # інакше розрив seq не відрізняв би втрату від навмисного пропуску.
        if cfg.adaptive:
            st2 = state.reshape(nd, nt)
            prev = np.concatenate((self.last_state[:, None], st2[:, :-1]), axis=1)
            tick_no = np.tile(np.arange(tick_from, tick_to), (nd, 1))
            keep2 = (st2 >= 2) | (st2 != prev) | (tick_no % cfg.idle_every == 0)
            self.last_state = st2[:, -1].copy()
            pub = keep2.ravel()
            seq2 = np.cumsum(keep2, axis=1) + self.seq_base[:, None]
            self.seq_base = seq2[:, -1].copy()
            seq = seq2.ravel()
        else:
            pub = np.ones(nd * nt, dtype=bool)
            seq = (self.seq_base[:, None] + np.arange(1, nt + 1)).ravel()
            self.seq_base = self.seq_base + nt

        ts_ms = (self.cfg.start_ms
                 + np.rint(t_end * 1000.0
                           * (1.0 + self.drift_ppm[dev_idx] * 1e-6)).astype(np.int64))
        rssi = (self.rssi_base[dev_idx] + self.rng.integers(-3, 4, size=m)).astype(np.int16)

        tail = (nt - 1) + np.arange(nd) * nt
        self.last_v = v_meas[tail].copy()
        self.last_i = i_meas[tail].copy()
        self.last_p = p_meas[tail].copy()

        return {"dev_idx": dev_idx, "t_end": t_end, "ts": ts_ms, "seq": seq,
                "voltage": v_meas, "current": i_meas, "power": p_meas, "pf": pf,
                "energy": e, "state": state, "published": pub,
                "alerts": check_alerts(v_meas, i_meas, p_meas), "rssi": rssi}

    # ------------------------------------------------------------------- потік

    def _events_for_block(self, tick_from: int, tick_to: int) -> list:
        cfg = self.cfg
        m_arrays = self._measure_block(tick_from, tick_to)
        m = m_arrays["ts"].size
        published = m_arrays["published"]
        self.stats.intervals_measured += m
        self.stats.events_generated += int(published.sum())

        delay = self.rng.exponential(cfg.net_delay_s, size=m)
        if cfg.late > 0:
            late_mask = self.rng.random(m) < cfg.late
            delay = delay + np.where(
                late_mask, self.rng.uniform(0.5, 1.5, size=m) * cfg.late_delay_s, 0.0)
            self.stats.events_late += int(late_mask.sum())
        keep = (self.rng.random(m) >= cfg.loss) if cfg.loss > 0 else np.ones(m, bool)
        keep = keep & published
        self.stats.events_lost += int(published.sum() - keep.sum())
        dup_mask = (self.rng.random(m) < cfg.dup) if cfg.dup > 0 else np.zeros(m, bool)
        null_mask = (self.rng.random(m) < cfg.null) if cfg.null > 0 else np.zeros(m, bool)

        dev_idx = m_arrays["dev_idx"]
        ts = m_arrays["ts"]; seq = m_arrays["seq"]
        v = np.round(m_arrays["voltage"], 2); c = np.round(m_arrays["current"], 3)
        p = np.round(m_arrays["power"], 1); pf = np.round(m_arrays["pf"], 3)
        en = np.round(m_arrays["energy"], 3)
        st = m_arrays["state"]; al = m_arrays["alerts"]; rs = m_arrays["rssi"]
        t_end = m_arrays["t_end"]
        home_ids, device_ids, app_ids = self.home_ids, self.device_ids, self.appliance_ids
        keep_delays = self.stats.keep_delays
        delays_sink = self.stats.delays_ms

        out = []
        append = out.append
        for j in np.flatnonzero(keep):
            d = int(dev_idx[j])
            ev = {"schema_v": SCHEMA_V, "home_id": home_ids[d],
                  "device_id": device_ids[d], "appliance_id": app_ids[d],
                  "ts": int(ts[j]), "seq": int(seq[j]), "voltage": float(v[j]),
                  "current": float(c[j]), "power": float(p[j]), "pf": float(pf[j]),
                  "energy": float(en[j]), "state": int(st[j]), "alerts": int(al[j]),
                  "rssi": int(rs[j])}
            if null_mask[j]:
                ev["pf"] = None
                ev["rssi"] = None
                self.stats.fields_nulled += 1
            dl = float(delay[j])
            append((float(t_end[j]) + dl, ev))
            if keep_delays:
                delays_sink.append(dl * 1000.0)
            if dup_mask[j]:
                append((float(t_end[j]) + dl + float(self.rng.uniform(0.2, 2.0)),
                        dict(ev)))
                self.stats.events_duplicated += 1
        return out

    def iter_batches(self):
        """Віддавати події блоками, у порядку доставки."""
        cfg = self.cfg
        pending: list = []
        counter = 0
        for tick_from in range(0, self.n_ticks, cfg.tick_block):
            tick_to = min(tick_from + cfg.tick_block, self.n_ticks)
            block = self._events_for_block(tick_from, tick_to)
            if cfg.reorder and (cfg.late > 0 or cfg.dup > 0):
                for d, ev in block:
                    counter += 1
                    heapq.heappush(pending, (d, counter, ev))
                horizon = tick_to * cfg.period_s
                ready = []
                while pending and pending[0][0] <= horizon:
                    ready.append(heapq.heappop(pending)[2])
                batch = ready
            else:
                block.sort(key=lambda x: x[0])
                batch = [ev for _, ev in block]
            self.stats.events_emitted += len(batch)
            yield tick_to * cfg.period_s, batch
        if pending:
            rest = [heapq.heappop(pending)[2] for _ in range(len(pending))]
            self.stats.events_emitted += len(rest)
            yield self.n_ticks * cfg.period_s, rest
