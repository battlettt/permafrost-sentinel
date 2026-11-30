"""1-D ground heat conduction with freezing and thawing, driven by air temperature.

Implicit finite differences on a grid that is 2.5 cm fine down to 2.6 m and coarser below, to 15 m.
Phase change uses an enthalpy (chord-slope) heat capacity. Pore water starts to freeze a little below 0 C
(the site's freezing point, -0.02 to -0.1 C) and the unfrozen fraction then falls as a power law,
(T / T_freeze) ** -b, the usual shape for silty soils: most latent heat comes out right at the freezing point.
Several sites can be solved at once: their grids are stacked into one banded system with no coupling.

Ground surface temperature = n-factor x air temperature (n_thaw above 0 C, n_freeze below, which stands
in for snow cover). This is the standard simple surface model; it ignores rain, moisture changes,
snow that varies from year to year, and ground ice that melts out (thaw settlement is not in the heat model).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.linalg import solve_banded

DT = 3600.0           # s
L_ICE = 3.34e8        # J/m3 of water


def grid():
    fine = np.arange(0.0, 2.6 + 1e-9, 0.025)
    coarse = [fine[-1]]
    dz = 0.025
    while coarse[-1] < 15.0:
        dz *= 1.25
        coarse.append(coarse[-1] + dz)
    return np.concatenate([fine, coarse[1:]])


Z = grid()


@dataclass
class Site:
    theta: float = 0.35       # volumetric water/ice content
    k_thaw: float = 1.2       # W/m/K
    k_frozen: float = 1.9
    c_thaw: float = 2.6e6     # J/m3/K
    c_frozen: float = 1.9e6
    n_thaw: float = 1.2       # gravel near a runway runs warmer than the air in summer
    n_freeze: float = 0.6     # snow cover
    q_geo: float = 0.06       # W/m2 from below
    t_init: float = -3.0
    t_freeze: float = -0.05   # C, freezing point of the pore water
    b: float = 0.6            # unfrozen-water power-law exponent

    @staticmethod
    def random(rng: np.random.Generator) -> "Site":
        theta = rng.uniform(0.22, 0.45)
        kt = rng.uniform(0.9, 1.6)
        return Site(theta=theta, k_thaw=kt, k_frozen=kt * rng.uniform(1.3, 1.7),
                    c_thaw=2.0e6 + 2.0e6 * theta, c_frozen=1.6e6 + 0.8e6 * theta,
                    n_thaw=rng.uniform(0.85, 1.35), n_freeze=rng.uniform(0.35, 0.85),
                    t_init=rng.uniform(-6.0, -2.0), t_freeze=rng.uniform(-0.1, -0.02), b=rng.uniform(0.4, 0.8))


def _liquid(T, tf, b):
    ratio = np.minimum(T, tf) / tf          # >= 1 below the freezing point
    return np.where(T >= tf, 1.0, ratio ** -b)


class Model:
    def __init__(self, sites: list[Site]):
        self.sites = sites
        nz = len(Z)
        self.nz, self.nv = nz, len(sites)
        P = lambda a: np.repeat(np.asarray(a, float), nz)
        self.theta = P([s.theta for s in sites])
        self.kt, self.kf = P([s.k_thaw for s in sites]), P([s.k_frozen for s in sites])
        self.ct, self.cf = P([s.c_thaw for s in sites]), P([s.c_frozen for s in sites])
        self.nt = np.array([s.n_thaw for s in sites])
        self.nf = np.array([s.n_freeze for s in sites])
        self.qg = np.array([s.q_geo for s in sites])
        self.tf = P([s.t_freeze for s in sites])
        self.b = P([s.b for s in sites])
        self.T = P([s.t_init for s in sites]) + np.tile(Z * 0.0, self.nv)
        h = np.diff(Z)
        self.h = h
        vol = np.empty(nz)
        vol[0] = h[0] / 2
        vol[1:-1] = (h[:-1] + h[1:]) / 2
        vol[-1] = h[-1] / 2
        self.vol = np.tile(vol, self.nv)
        self.hm = np.tile(np.append(h, 1.0), self.nv)       # spacing to the next node
        self.first = np.arange(self.nv) * nz
        self.last = self.first + nz - 1

    def liquid(self, T):
        return _liquid(T, self.tf, self.b)

    def enthalpy(self, T):
        f = self.liquid(T)
        c = self.cf + (self.ct - self.cf) * f
        return c * T + L_ICE * self.theta * f

    def surface(self, t_air):
        t_air = np.asarray(t_air, float)
        return np.where(t_air > 0, self.nt * t_air, self.nf * t_air)

    def step(self, t_surf, iters=2):
        T0 = self.T
        H0 = self.enthalpy(T0)
        f = self.liquid(T0)
        k = self.kf + (self.kt - self.kf) * f
        kh = np.empty_like(k)
        kh[:-1] = 2 * k[:-1] * k[1:] / (k[:-1] + k[1:])       # harmonic mean between nodes
        kh[self.last] = 0.0
        g = kh / self.hm                                       # conductance to the next node
        gl = np.roll(g, 1)
        gl[self.first] = 0.0
        T = T0.copy()
        for _ in range(iters):
            dT = T - T0
            Ht = self.enthalpy(T)
            Tm = np.minimum(T, self.tf - 1e-3)
            dfdT = self.b / -self.tf * (Tm / self.tf) ** (-self.b - 1)
            capp = self.cf + (self.ct - self.cf) * self.liquid(T) + np.where(T < self.tf, L_ICE * self.theta * dfdT, 0.0)
            c = np.where(np.abs(dT) > 1e-4, (Ht - H0) / np.where(np.abs(dT) > 1e-4, dT, 1.0), capp)
            a = c * self.vol / DT
            diag = a + g + gl
            rhs = a * T0
            rhs[self.last] += self.qg
            up = -g      # coefficient of T[i+1] in row i
            lo = -gl     # coefficient of T[i-1] in row i
            diag[self.first] = 1.0
            up[self.first] = 0.0
            rhs[self.first] = t_surf
            ab = np.zeros((3, len(T)))
            ab[0, 1:] = up[:-1]
            ab[1] = diag
            ab[2, :-1] = lo[1:]
            T = solve_banded((1, 1), ab, rhs)
        self.T = T
        return T

    def profiles(self):
        return self.T.reshape(self.nv, self.nz)


def thaw_depth(profile: np.ndarray, z: np.ndarray = Z, zmax: float = 5.0) -> float:
    """Deepest 0 C crossing above zmax (m). 0 when nothing above zmax is above 0 C."""
    sel = z <= zmax
    T, zz = profile[sel], z[sel]
    pos = np.flatnonzero(T > 0)
    if not len(pos):
        return 0.0
    i = pos[-1]
    if i + 1 >= len(T):
        return float(zz[-1])
    return float(zz[i] + T[i] / (T[i] - T[i + 1]) * (zz[i + 1] - zz[i]))


def climatology(daily_mean: np.ndarray, doy: np.ndarray) -> np.ndarray:
    out = np.zeros(366)
    for d in range(366):
        m = doy == d
        out[d] = daily_mean[m].mean() if m.any() else np.nan
    out[365] = out[364] if np.isnan(out[365]) else out[365]
    return out


def run(air_hourly: np.ndarray, sites: list[Site], depths=(0.25, 0.5, 1.0, 1.5, 2.0), spinup_air: np.ndarray | None = None,
        sample_every: int = 1):
    """Simulate every site through the hourly air series.

    Returns (temps at the probe depths [nv, nt, ndepth], true thaw depth [nv, nt], ground surface [nv, nt]).
    """
    m = Model(sites)
    if spinup_air is not None:
        for ta in spinup_air:
            m.step(m.surface(ta), iters=1)
    idx = [int(np.argmin(np.abs(Z - d))) for d in depths]
    nt = len(air_hourly) // sample_every
    out = np.zeros((m.nv, nt, len(depths)))
    thaw = np.zeros((m.nv, nt))
    surf = np.zeros((m.nv, nt))
    for t, ta in enumerate(air_hourly):
        ts = m.surface(ta)
        m.step(ts)
        if t % sample_every == 0:
            j = t // sample_every
            if j >= nt:
                break
            P = m.profiles()
            out[:, j] = P[:, idx]
            surf[:, j] = ts
            for v in range(m.nv):
                thaw[v, j] = thaw_depth(P[v])
    return out, thaw, surf
