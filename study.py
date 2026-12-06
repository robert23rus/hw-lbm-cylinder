"""Measurements for the DFG channel. Length and time inside the solver are lattice units."""

import csv
import json
import platform
from pathlib import Path

import numpy as np

from lbm_core import Solver


PHYSICAL_DIAMETER = 0.1
PHYSICAL_VISCOSITY = 0.001
REFERENCE_CD = 5.57953523384
REFERENCE_ST = 0.30188


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
                          encoding="utf-8")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def positive_crossings(t, y):
    """Times of rising crossings of the sample mean, with linear interpolation."""
    centred = y - np.mean(y)
    indices = np.flatnonzero((centred[:-1] <= 0) & (centred[1:] > 0))
    a, b = centred[indices], centred[indices + 1]
    return t[indices] - a * (t[indices + 1] - t[indices]) / (b - a)


def analyse_signals(t, probe, cl, cd, window):
    """Use the developed part only. A numerical frequency is conditional on a resolved cycle."""
    keep = t >= window
    t, probe, cl, cd = (np.asarray(a)[keep] for a in (t, probe, cl, cd))
    if len(t) < 8:
        raise ValueError("Для анализа положите не менее восьми отсчётов в конечное окно.")
    crossings = positive_crossings(t, probe)
    intervals = np.diff(crossings)
    lift_times = positive_crossings(t, cl)
    halves = np.array_split(probe, 2)
    rms = [float(np.std(s)) for s in halves]
    amplitude_ratio = min(rms) / max(rms) if max(rms) else 0.0
    probe_rms = float(np.std(probe))
    st = None
    status = "no_resolved_signal"
    if probe_rms >= 0.001 and len(intervals) >= 3 and len(lift_times) >= 4:
        fp = 1 / float(np.mean(intervals))
        fl = (len(lift_times) - 1) / (lift_times[-1] - lift_times[0])
        stable = (np.std(intervals) / np.mean(intervals) <= 0.08
                  and amplitude_ratio >= 0.75 and abs(fp - fl) <= 0.08 * fp)
        status = "periodic" if stable else "transient_or_unresolved"
        if stable:
            st = fp
    elif probe_rms >= 0.001:
        status = "transient_or_unresolved"
    return dict(window_start=float(window), probe_rms=probe_rms, cd_mean=float(np.mean(cd)),
                cl_mean=float(np.mean(cl)), frequency_star=st,
                periods=int(len(intervals)) if st is not None else 0,
                amplitude_ratio=amplitude_ratio, status=status)


def run_case(out, case_id, re, diameter, mean_speed, t_end, *, frames=False,
             rho_inf=1.0, p_inf=100000.0, nx=None, ny=None):
    if not all(np.isfinite(k) and k > 0 for k in (t_end, rho_inf, p_inf)) or t_end < 6:
        raise ValueError("Требуются t* ≥ 6 и положительные конечные фоновые давление и плотность.")
    solver = Solver(diameter=diameter, re=re, mean_speed=mean_speed)
    if (nx is not None and nx != solver.nx) or (ny is not None and ny != solver.ny):
        raise ValueError(f"Для этого диаметра геометрии канала соответствует {solver.nx} × {solver.ny}.")
    folder = Path(out) / "cases" / case_id
    folder.mkdir(parents=True, exist_ok=True)
    scale = mean_speed / diameter
    until = int(np.ceil(t_end / scale))
    stride = max(1, int(round(0.13 / scale)))
    samples, frame_times, curls = [], [], []
    u_phys = re * PHYSICAL_VISCOSITY / PHYSICAL_DIAMETER
    velocity_scale = u_phys / mean_speed
    while solver.step < until:
        solver.advance(min(until - solver.step, stride))
        time_star = solver.step * scale
        row = (solver.step, time_star, solver.probe_y, solver.drag, solver.lift)
        if not np.isfinite(row).all():
            raise FloatingPointError(f"Неустойчивый расчёт на шаге {solver.step}.")
        samples.append(row)
        if frames and time_star >= t_end - 14:
            _, ux, uy = solver.fields()
            curl = (np.gradient(uy, axis=1) - np.gradient(ux, axis=0)) / scale
            curl[solver.solid] = 0
            curls.append(curl.astype(np.float32))
            frame_times.append(time_star)
    step, t, probe, cd, cl = np.asarray(samples).T
    stats = analyse_signals(t, probe / mean_speed, cl, cd, t_end / 2)
    with (folder / "signals.csv").open("w", newline="", encoding="utf-8") as target:
        writer = csv.writer(target)
        writer.writerow(("step", "time_star", "probe_y", "cd", "cl"))
        writer.writerows(samples)
    rho, ux, uy = solver.fields()
    fluid = ~solver.solid
    if not (np.isfinite(rho[fluid]).all() and (rho[fluid] > 0).all()
            and np.isfinite(ux[fluid]).all() and np.isfinite(uy[fluid]).all()):
        raise FloatingPointError("Получены недопустимые поля плотности или скорости.")
    j = rho * ux
    flux_in = float(j[:, 0][fluid[:, 0]].sum())
    flux_out = float(j[:, -1][fluid[:, -1]].sum())
    np.savez_compressed(folder / "fields.npz", rho=rho, ux=ux, uy=uy, solid=solver.solid,
                        rho_phys=rho_inf * rho, ux_phys=ux * velocity_scale, uy_phys=uy * velocity_scale,
                        speed_phys=np.hypot(ux, uy) * velocity_scale,
                        pressure_pa=p_inf + rho_inf * velocity_scale**2 * (rho - 1) / 3)
    frames_path = folder / "frames.npz"
    if frames:
        np.savez_compressed(frames_path, times=frame_times, vorticity=curls, solid=solver.solid)
    elif frames_path.exists():
        frames_path.unlink()
    ny_actual, nx_actual = fluid.shape
    data = dict(id=case_id, re=re, diameter=diameter, mean_speed=mean_speed, nx=nx_actual,
                ny=ny_actual, tau=0.5 + 3 * diameter * mean_speed / re, steps=solver.step,
                t_end=float(t[-1]), mass_flux_rel=abs(flux_out-flux_in)/abs(flux_in),
                density_min=float(rho[fluid].min()), density_max=float(rho[fluid].max()),
                max_mach=float(np.sqrt(3)*np.hypot(ux[fluid],uy[fluid]).max()),
                u_phys=u_phys, dx_m=PHYSICAL_DIAMETER/diameter,
                dt_s=(PHYSICAL_DIAMETER/diameter)/velocity_scale, rho_inf=rho_inf, p_inf=p_inf,
                has_frames=frames, **stats)
    write_json(folder / "case.json", data)
    return data


# Case IDs also name the per-run data directories.
STUDY_PLAN = [(20, 10, 70), (40, 10, 95), (60, 10, 110), (80, 10, 105),
              (100, 10, 115), (20, 20, 65), (40, 20, 90), (60, 20, 110),
              (80, 20, 105), (100, 20, 110), (100, 30, 100)]
SHOWCASE = "re100-d20"


def channel_validation():
    """Compare an obstacle-free, developed channel against the Poiseuille profile."""
    width = 10
    mean_speed = 0.04
    solver = Solver(width, 20, mean_speed, with_cylinder=False)
    solver.advance(round(35 * width / mean_speed))
    _, ux, _ = solver.fields()
    ny, nx = ux.shape
    y = (np.arange(ny) + 0.5) / ny
    exact = 6 * mean_speed * y * (1-y)
    profile = ux[:, nx//2]
    from closed_check import closed_validation
    return dict(poiseuille_l2=float(np.linalg.norm(profile - exact)/np.linalg.norm(exact)),
                poiseuille_steps=solver.step, profile_y=y.tolist(), profile_ux=(profile/mean_speed).tolist(),
                profile_exact=(exact/mean_speed).tolist(), **closed_validation())


def collect(out, ids, showcase, validation):
    cases = [read_json(Path(out) / "cases" / i / "case.json") for i in ids]
    if showcase not in ids:
        raise ValueError("Демонстрационный прогон отсутствует в серии.")
    summary = dict(cases=cases, showcase_id=showcase, validation=validation,
                   reference_cd20=REFERENCE_CD, reference_st100=REFERENCE_ST,
                   python=platform.python_version(), numpy=np.__version__)
    write_json(Path(out) / "summary.json", summary)
    return summary


def export_measurements(summary, dest):
    """Publish the numerical appendix in text formats used by GitHub."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    write_json(dest / "measurements.json", summary)
    columns = ("id", "re", "diameter", "nx", "ny", "mean_speed", "u_phys", "tau",
               "steps", "t_end", "window_start", "probe_rms", "cd_mean", "cl_mean",
               "periods", "frequency_star", "status", "mass_flux_rel", "max_mach")
    with (dest / "measurements.csv").open("w", newline="", encoding="utf-8") as target:
        writer = csv.DictWriter(target, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(summary["cases"])
