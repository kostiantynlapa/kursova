"""Векторизована вибірка профілів усього парку приладів одним викликом.

Відрізки всіх приладів зведені в суцільні масиви, упорядковані за складеним
ключем `dev_idx * 2 * 86400 + start`. Тоді потужність для довільного набору пар
(вузол, час) знаходиться одним `np.searchsorted`, без циклу по вузлах. Це
потрібно для рівнів навантаження L3 і L4, де вузлів десятки тисяч.
"""

from __future__ import annotations

import numpy as np

from profiles import ApplianceProfile, SEC_PER_DAY

KEY_SPAN = 2 * SEC_PER_DAY


class ParkSampler:
    def __init__(self, park: list[ApplianceProfile]):
        self.n = len(park)
        keys, starts, ends, p, pf, inr, rip, rper = [], [], [], [], [], [], [], []
        self.standby_w = np.empty(self.n, dtype=np.float64)
        self.standby_pf = np.empty(self.n, dtype=np.float64)
        for i, prof in enumerate(park):
            if prof._starts is None:
                prof.finalize()
            self.standby_w[i] = prof.standby_w
            self.standby_pf[i] = prof.standby_pf
            # службовий відрізок нульової довжини, щоб пошук не виходив за межі вузла
            s = np.concatenate(([0.0], prof._starts))
            e = np.concatenate(([0.0], prof._ends))
            keys.append(i * KEY_SPAN + s)
            starts.append(s)
            ends.append(e)
            p.append(np.concatenate(([prof.standby_w], prof._p)))
            pf.append(np.concatenate(([prof.standby_pf], prof._pf)))
            inr.append(np.concatenate(([1.0], prof._inrush)))
            rip.append(np.concatenate(([0.0], prof._ripple)))
            rper.append(np.concatenate(([600.0], prof._rperiod)))
        self.keys = np.concatenate(keys)
        self.starts = np.concatenate(starts)
        self.ends = np.concatenate(ends)
        self.p = np.concatenate(p)
        self.pf = np.concatenate(pf)
        self.inrush = np.concatenate(inr)
        self.ripple = np.concatenate(rip)
        self.rperiod = np.concatenate(rper)
        self.appliance_ids = [prof.appliance_id for prof in park]

    def sample(self, dev_idx: np.ndarray, t: np.ndarray
               ) -> tuple[np.ndarray, np.ndarray]:
        """Потужність, Вт, і коефіцієнт потужності для пар (вузол, час)."""
        tt = np.asarray(t, dtype=np.float64) % SEC_PER_DAY
        q = dev_idx.astype(np.float64) * KEY_SPAN + tt
        idx = np.searchsorted(self.keys, q, side="right") - 1
        np.clip(idx, 0, len(self.keys) - 1, out=idx)
        inside = tt < self.ends[idx]

        p = np.where(inside, self.p[idx], self.standby_w[dev_idx])
        pf = np.where(inside, self.pf[idx], self.standby_pf[dev_idx])

        rel = tt - self.starts[idx]
        start_up = inside & (rel < 1.0)
        if np.any(start_up):
            p = np.where(start_up, p * self.inrush[idx], p)

        rip = np.where(inside, self.ripple[idx], 0.0)
        need = rip > 0
        if np.any(need):
            phase = 2 * np.pi * rel / np.maximum(self.rperiod[idx], 1.0)
            wave = 0.5 * (np.sin(phase) + np.sin(2.7 * phase + 1.1))
            p = np.where(need, p * (1.0 + rip * wave), p)
        return np.maximum(p, 0.0), np.clip(pf, 0.05, 1.0)
