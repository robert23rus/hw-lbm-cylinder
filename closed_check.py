"""Conservation diagnostic for the production stream-and-collide kernel."""

import numpy as np
from numba import njit

from lbm_core import CX, CY, _collide, equilibrium


@njit(cache=True)
def _periodic_step(padded, result, omega):
    for y in range(1, padded.shape[1]-1):
        for x in range(1, padded.shape[2]-1):
            _collide(padded, result, y, x, omega, 0., False)


def _moments(populations):
    total = populations.sum(axis=(1, 2))
    return total.sum(), np.array([CX@total, CY@total])


def closed_validation():
    """Measure drift in total mass and total vector momentum on a periodic 13×7 grid.

    A fixed seed perturbs each positive population away from equilibrium.
    The reported errors are the largest encountered over 30 steps:
    |M(t)-M(0)|/M(0) and the Euclidean norm |J(t)-J(0)| in lattice units.
    """
    rng = np.random.default_rng(228)
    noise = rng.uniform(.92, 1.08, (9, 7, 13))
    f = equilibrium(1., .03, -.01)[:, None, None] * noise
    initial_mass, initial_momentum = _moments(f)
    max_mass_error = max_momentum_error = 0.
    steps = 30
    for _ in range(steps):
        padded = np.pad(f, ((0, 0), (1, 1), (1, 1)), mode="wrap")
        new = np.empty_like(padded)
        _periodic_step(padded, new, 1.54)
        f = new[:, 1:-1, 1:-1]
        mass, momentum = _moments(f)
        if not np.isfinite(mass) or not np.isfinite(momentum).all():
            raise FloatingPointError("non-finite periodic conservation diagnostic")
        max_mass_error = max(max_mass_error, abs(mass-initial_mass)/initial_mass)
        max_momentum_error = max(max_momentum_error, np.linalg.norm(momentum-initial_momentum))
    return {
        "closed_mass_rel": float(max_mass_error),
        "closed_momentum_error": float(max_momentum_error),
        "closed_steps": steps,
    }
