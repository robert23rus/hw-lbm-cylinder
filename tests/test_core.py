import numpy as np
import pytest
from closed_check import closed_validation
from lbm_core import CX, CY, OPPOSITE, Solver, WEIGHTS, equilibrium


def test_equilibrium_recovers_density_momentum_and_opposites():
    rho, ux, uy = 1.2, .04, -.025
    f = equilibrium(rho, ux, uy)
    np.testing.assert_allclose([f.sum(), CX@f, CY@f], [rho, rho*ux, rho*uy],
                               atol=1e-15, rtol=0)
    np.testing.assert_array_equal(CX[OPPOSITE], -CX)
    np.testing.assert_array_equal(CY[OPPOSITE], -CY)
    np.testing.assert_allclose(equilibrium(1., 0., 0.), WEIGHTS)


def test_periodic_bulk_conserves_mass_and_both_momenta():
    metrics = closed_validation()
    assert metrics["closed_steps"] == 30
    assert 0 <= metrics["closed_mass_rel"] < 1e-13
    assert 0 <= metrics["closed_momentum_error"] < 8e-13


def test_channel_geometry_profile_inlet_and_outlet():
    solver = Solver(10, 20, .04, with_cylinder=False)
    assert (solver.nx, solver.ny) == (221, 41)
    solver.advance(5000)
    rho, ux, uy = solver.fields()
    y = (np.arange(solver.ny)+.5)/solver.ny
    analytic = 6*solver.mean_speed*y*(1-y)
    # The initial velocity is parabolic but density starts uniformly. Let
    # the pressure gradient develop before comparing the mid-channel profile.
    mid = ux[:, solver.nx//2]
    assert np.linalg.norm(mid-analytic)/np.linalg.norm(analytic) < .012
    np.testing.assert_allclose(ux[:, 0], analytic, atol=1e-12)
    np.testing.assert_allclose(uy[:, 0], 0., atol=1e-12)
    np.testing.assert_allclose(rho[:, -1], 1., atol=1e-12)
    np.testing.assert_allclose(ux[:, -1], ux[:, -2], atol=1e-12)
    np.testing.assert_allclose(uy[:, -1], uy[:, -2], atol=1e-12)
    assert (rho > 0).all() and (solver.drag, solver.lift) == (0, 0)


def test_step_chunks_probe_and_solid_mask():
    a, b = (Solver(10, 100, .04) for _ in range(2))
    a.advance(12)
    for length in (1, 4, 7, 0):
        b.advance(length)
    assert a.step == b.step == 12
    for u, v in zip(a.fields(), b.fields()):
        np.testing.assert_array_equal(u, v)
    rho, ux, uy = b.fields()
    assert abs(b.probe_y - uy[b.probe_index]) < 1e-15
    np.testing.assert_allclose(ux[b.solid], 0.)
    np.testing.assert_allclose(uy[b.solid], 0.)
    assert b.solid.sum() > 60 and np.isfinite(rho).all()
    assert a.drag == b.drag and a.lift == b.lift


def test_regularized_inlet_is_stable_on_coarse_high_re_grid():
    # With unregularized velocity reconstruction this geometry acquired
    # growing short waves at the inlet, even without a cylinder.
    solver = Solver(10, 100, .04)
    solver.advance(2000)
    rho, ux, uy = solver.fields()
    assert rho.min() > .95 and rho.max() < 1.05
    assert np.hypot(ux, uy).max() < .15


@pytest.mark.parametrize("args", [(5, 20, .03), (8, 0, .03), (8, 20, 0.),
                                  (8, 20, np.nan), (8, np.inf, .03)])
def test_invalid_parameters(args):
    with pytest.raises(ValueError):
        Solver(*args)
