"""Command-line interface for running and inspecting the cylinder experiment."""

import argparse
from pathlib import Path

from study import (SHOWCASE, STUDY_PLAN, channel_validation, collect, export_measurements,
                   read_json, run_case, write_json)


def parser():
    app = argparse.ArgumentParser(description="Дозвуковое обтекание цилиндра. Модель D2Q9 / BGK.")
    sub = app.add_subparsers(dest="command", required=True)
    sim = sub.add_parser("simulate", help="один режим и его измерения")
    sim.add_argument("--re", type=float, default=100, help="Re по диаметру и средней скорости")
    sim.add_argument("--diameter", type=int, help="диаметр в шагах сетки (по умолчанию 10)")
    sim.add_argument("--nx", type=int, help="число узлов по x, nx = 22D + 1")
    sim.add_argument("--ny", type=int, help="число слоёв по y, ny = round(4.1D)")
    sim.add_argument("--mean-speed", type=float, default=.04, help="средняя входная скорость в единицах решётки")
    sim.add_argument("--duration", type=float, default=80., help="конечное безразмерное время tU/D")
    sim.add_argument("--rho-inf", type=float, default=1., help="опорная плотность, кг/м³")
    sim.add_argument("--p-inf", type=float, default=100000., help="опорное давление, Па")
    sim.add_argument("--animate", action="store_true", help="сохранить кадры и построить GIF и рисунки")
    sim.add_argument("--out", type=Path, default=Path("results-demo"))
    sweep = sub.add_parser("study", help="повторить полную серию и проверку пустого канала")
    sweep.add_argument("--out", type=Path, default=Path("results"))
    check = sub.add_parser("validate", help="сравнить профиль скорости с решением Пуазейля")
    check.add_argument("--out", type=Path, default=Path("results-validation"))
    render = sub.add_parser("render", help="построить визуализацию из сохранённых измерений")
    render.add_argument("--input", type=Path, default=Path("results"))
    render.add_argument("--out", type=Path, default=Path("docs/media"))
    return app


def resolve_diameter(args):
    if args.diameter is not None:
        return args.diameter
    if args.nx is not None:
        return round((args.nx-1) / 22)
    if args.ny is not None:
        return round(args.ny / 4.1)
    return 10


def render_results(source, dest):
    from visuals import build_visuals
    from wake_svg import write_wake
    build_visuals(source, dest)
    summary = read_json(source / "summary.json")
    case = next(c for c in summary["cases"] if c["id"] == summary["showcase_id"])
    write_wake(source / "cases" / case["id"] / "frames.npz", dest / "wake.svg", case)
    export_measurements(summary, dest)


def main():
    app = parser()
    args = app.parse_args()
    try:
        if args.command == "simulate":
            case = run_case(args.out, "simulation", args.re, resolve_diameter(args), args.mean_speed,
                            args.duration, frames=args.animate, rho_inf=args.rho_inf, p_inf=args.p_inf,
                            nx=args.nx, ny=args.ny)
            collect(args.out, ["simulation"], "simulation", {})
            if args.animate:
                render_results(args.out, args.out / "media")
            print(f"Re={case['re']:g}, {case['steps']} шагов, режим {case['status']}. {args.out.resolve()}")
        elif args.command == "study":
            ids = []
            for re, diameter, time_star in STUDY_PLAN:
                name = f"re{re}-d{diameter}"
                print(f"{name}, t*={time_star:g}", flush=True)
                run_case(args.out, name, re, diameter, .04, time_star,
                         frames=(re == 100 and diameter in (10, 20)))
                ids.append(name)
            collect(args.out, ids, SHOWCASE, channel_validation())
            print(args.out.resolve())
        elif args.command == "validate":
            stats = channel_validation()
            args.out.mkdir(parents=True, exist_ok=True)
            write_json(args.out / "validation.json", stats)
            print(f"Относительная ошибка профиля L2 = {stats['poiseuille_l2']:.6g}")
        else:
            render_results(args.input, args.out)
            print(args.out.resolve())
    except (ValueError, FloatingPointError, FileNotFoundError) as exc:
        app.exit(2, f"Ошибка: {exc}\n")


if __name__ == "__main__":
    main()
