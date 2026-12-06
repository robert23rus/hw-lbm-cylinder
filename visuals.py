"""Рисунки и GIF из результатов расчёта обтекания цилиндра."""
import argparse
import csv
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap
import numpy as np
from PIL import Image, ImageDraw, ImageFont


RAMP = LinearSegmentedColormap.from_list(
    "signed_vorticity",
    ["#BDF9FF", "#41CBEC", "#19729E", "#153D5C", "#101C2C",
     "#593B4F", "#AE5267", "#F69960", "#FFEDAB"],
)
NAVY = "#0C1624"
TEXT = "#E8F1F6"
MUTED = "#A9BECF"
GRID = "#3D566C"
CYAN = "#82E1EC"
ICE = "#DCE7EE"
PALETTE_SIZE = 216


def _font(size, bold=False):
    face = font_manager.FontProperties(family="DejaVu Sans", weight="bold" if bold else "normal")
    return ImageFont.truetype(font_manager.findfont(face), size)


def _num(x):
    return f"{x:.3g}".replace(".", ",")


def _symmetric_bound(values, mask, percentile=98.5):
    # Один предел для всех кадров, включая плоскости мягкого старта.
    stride = max(1, values.size // 700_000)
    samples = np.abs(values.reshape(-1)[::stride])
    fluid = np.logical_not(mask).reshape(-1)
    indices = np.arange(0, values.size, stride) % mask.size
    samples = samples[fluid[indices] & np.isfinite(samples)]
    if not len(samples):
        raise ValueError("В жидкости отсутствуют конечные значения завихренности")
    limit = float(np.percentile(samples, percentile))
    if limit <= 1e-12:
        limit = max(float(np.max(samples)), 1e-12)
    return limit


def _signal(case_dir):
    with (case_dir / "signals.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        pairs = [(float(r["time_star"]), float(r["probe_y"])) for r in rows]
    data = np.asarray(pairs, dtype=float)
    if data.ndim != 2 or len(pairs) < 2 or not np.all(np.isfinite(data)):
        raise ValueError(f"Некорректный временной ряд в {case_dir}")
    if np.any(np.diff(data[:, 0]) <= 0):
        raise ValueError(f"Немонотонное время в {case_dir}")
    return data.T


def _palette():
    rgb = RAMP(np.linspace(0, 1, PALETTE_SIZE), bytes=True)[:, :3].flatten().tolist()
    for h in [NAVY, TEXT, MUTED, GRID, CYAN, ICE, "#FFFFFF", "#000000"]:
        rgb.extend(bytes.fromhex(h[1:]))
    # Оттенки сглаживания подписей в тёмной теме.
    rgb.extend(np.linspace([25, 40, 55], [225, 235, 243], 32, dtype=np.uint8).ravel().tolist())
    pal = Image.new("P", (1, 1))
    pal.putpalette(rgb)
    return pal


def _hero(media, case, times, frames, solid, probe):
    if frames.ndim != 3 or frames.shape[1:] != solid.shape or len(frames) != len(times):
        raise ValueError("Размерности полей и времён анимации расходятся")
    if len(times) < 2 or np.any(np.diff(times) <= 0) or not np.all(np.isfinite(times)):
        raise ValueError("Для GIF нужны как минимум два различных момента расчёта")
    if np.any(~np.isfinite(frames[:, ~solid])):
        raise ValueError("Поле завихренности содержит нечисловые значения в жидкости")
    ny, nx = solid.shape
    limit = _symmetric_bound(frames, solid)
    width, left, right = 1200, 48, 1152
    top = 122
    field_w = right - left
    field_h = max(1, round(field_w * ny / nx))
    bottom = top + field_h
    height = bottom + 168
    scale = (field_w, field_h)
    bg = Image.new("RGB", (width, height), NAVY)
    draw = ImageDraw.Draw(bg)
    title, sub, small, tick = _font(35, True), _font(19), _font(16), _font(14)
    heading = "Вихревая дорожка за цилиндром" if case.get("status") == "periodic" else "Течение за цилиндром"
    draw.text((left, 20), heading, font=title, fill=TEXT)
    draw.text((left, 78), f"Завихренность ωD/U   ·   Re = {_num(case['re'])}   ·   {nx} × {ny} узлов",
              font=sub, fill=MUTED)
    draw.rectangle((left-1, top-1, right, bottom), outline=GRID)
    draw.text((left, bottom+13), "Шкала завихренности  ωD/U", font=small, fill=TEXT)
    grad_w, grad_y = 280, bottom + 48
    grad = RAMP(np.linspace(0, 1, grad_w), bytes=True)[None, :, :3]
    bg.paste(Image.fromarray(grad).resize((grad_w, 10)), (left, grad_y))
    draw.text((left, grad_y+16), f"≤ −{_num(limit)}", font=tick, fill=MUTED)
    draw.text((left+grad_w//2, grad_y+16), "0", font=tick, fill=MUTED, anchor="mt")
    draw.text((left+grad_w, grad_y+16), f"≥ {_num(limit)}", font=tick, fill=MUTED, anchor="rt")
    draw.text((left, height-32), "Синий цвет — вращение по часовой стрелке, тёплый — против.", font=tick, fill=MUTED)
    # Мини-график показывает измеренный сигнал в интервале кадров.
    t, uy = probe
    uy = uy / case["mean_speed"]
    ta, tb = times[0], times[-1]
    pa = np.searchsorted(t, ta, side="right")
    pb = np.searchsorted(t, tb, side="left")
    x = np.r_[ta, t[pa:pb], tb]
    y = np.interp(x, t, uy)
    x0, x1, gy0, gy1 = 474, right, bottom + 47, bottom + 109
    draw.text((x0, bottom+13), "Поперечная скорость в следе  uy/U", font=small, fill=TEXT)
    amplitude = max(float(np.max(np.abs(y))), 1e-12)
    xp = x0 + (x-ta) * (x1-x0) / (tb-ta)
    yp = (gy0+gy1)/2 - y/amplitude * (gy1-gy0)*.5
    draw.line((x0, (gy0+gy1)//2, x1, (gy0+gy1)//2), fill=GRID)
    draw.line(list(zip(xp, yp)), fill=CYAN, width=2)
    draw.text((x0, gy1+6), _num(ta), fill=MUTED, font=tick)
    draw.text(((x0+x1)//2, gy1+6), "Время  tU/D", fill=MUTED, font=tick, anchor="mt")
    draw.text((x1, gy1+6), _num(tb), fill=MUTED, font=tick, anchor="rt")
    draw.text((x0-8, gy0), _num(amplitude), fill=MUTED, font=tick, anchor="rt")
    draw.text((x0-8, gy1), "−"+_num(amplitude), fill=MUTED, font=tick, anchor="rb")
    body_mask = Image.fromarray(np.flipud(solid).astype(np.uint8) * 255).resize(scale, Image.Resampling.NEAREST)
    table = RAMP(np.linspace(0, 1, PALETTE_SIZE), bytes=True)[:, :3]
    palette = _palette()
    output = []
    for i, (time, vorticity) in enumerate(zip(times, frames)):
        norm = np.flipud(np.clip(np.nan_to_num(vorticity, nan=0.0)/limit, -1, 1))
        indices = np.rint((norm+1)*.5*(PALETTE_SIZE-1)).astype(np.uint8)
        field = Image.fromarray(table[indices]).resize(scale, Image.Resampling.BILINEAR)
        field.paste(ICE, (0, 0, *scale), body_mask)
        canvas = bg.copy()
        canvas.paste(field, (left, top))
        pen = ImageDraw.Draw(canvas)
        stamp = f"{time:.2f}".replace(".", ",")
        pen.text((right, 79), f"tU/D = {stamp}", font=sub, fill=TEXT, anchor="rt")
        cx = x0 + (time-ta) * (x1-x0)/(tb-ta)
        cy = np.interp(time, x, yp)
        pen.line((cx, gy0, cx, gy1), fill=MUTED)
        pen.ellipse((cx-4, cy-4, cx+4, cy+4), fill=ICE)
        if i == len(times)-1:
            canvas.save(media / "flow.png", optimize=True)
        output.append(canvas.quantize(palette=palette, dither=Image.Dither.NONE))
    sample_step = np.median(np.diff(times))
    intervals = np.diff(times, append=times[-1]+sample_step)
    durations = (10 * np.maximum(2, np.rint(8 * intervals / sample_step).astype(int))).tolist()
    output[0].save(media/"flow.gif", save_all=True, append_images=output[1:],
                   duration=durations, loop=0, optimize=False, disposal=1)


def _fields(media, case, directory):
    with np.load(directory/"fields.npz", allow_pickle=False) as data:
        rho, ux, uy = [np.asarray(data[k], dtype=float) for k in ["rho", "ux", "uy"]]
        solid = np.asarray(data["solid"], dtype=bool)
    if any(arr.shape != solid.shape for arr in (rho, ux, uy)) or solid.ndim != 2:
        raise ValueError("Размерности итоговых полей различаются")
    d, u = case["diameter"], case["mean_speed"]
    ny, nx = solid.shape
    speed_factor = (case["re"] * 0.001 / 0.1) / u
    speed = np.hypot(ux, uy)*speed_factor
    rho_scale = case.get("rho_inf", 1.0)
    gauge_p = (rho-1)*rho_scale*speed_factor**2/3
    ux_m, uy_m = np.where(solid, np.nan, ux), np.where(solid, np.nan, uy)
    curl = (np.gradient(uy_m, axis=1)-np.gradient(ux_m, axis=0))*d/u
    extent = [-.5/d, (nx-.5)/d, 0, ny/d]
    fig, axes = plt.subplots(4, 1, figsize=(11.8, 10.9), layout="constrained")
    specs = [(speed, "Скорость и направление потока", "|u|, м/с", "viridis"),
             (gauge_p, "Давление относительно фонового", "p − p∞, Па", "RdBu_r"),
             (rho*rho_scale, "Плотность", "ρ, кг/м³", "cividis"),
             (curl, "Завихренность", "ωD/U", "RdBu_r")]
    for i,(ax, (values,title,unit,cmap_name)) in enumerate(zip(axes, specs)):
        ax.set_title(title, loc="left", color="#17334C", fontweight="bold", fontsize=12)
        field = np.ma.masked_invalid(np.ma.masked_where(solid, values))
        cmap = plt.get_cmap(cmap_name).copy()
        cmap.set_bad("#C6CFD5")
        settings = {}
        if i==3 or i==1:
            cap = _symmetric_bound(values, solid, 99 if i==1 else 98.5)
            settings.update(vmin=-cap, vmax=cap)
        im=ax.imshow(field, origin="lower", extent=extent, interpolation="nearest", cmap=cmap, **settings)
        bar=fig.colorbar(im, ax=ax, aspect=13, shrink=.86, extend="both" if settings else "neither")
        bar.set_label(unit, fontsize=9)
        if i==2:
            bar.formatter.set_useOffset(False)
            bar.update_ticks()
        ax.set_ylabel("y/D"); ax.set_xlabel("x/D")
        if i==0:
            stride=max(1, int(round(nx/43)))
            ys, xs = np.mgrid[stride//2:ny:stride, stride//2:nx:stride]
            ax.quiver(xs/d, (ys+.5)/d, ux_m[ys,xs]/u, uy_m[ys,xs]/u, color="white",
                      pivot="mid", angles="xy", scale_units="xy", scale=3, width=.0016)
    fig.suptitle(f"Обтекание цилиндра  ·  Re = {_num(case['re'])}  ·  поля на последнем шаге",
                 fontsize=17, fontweight="bold", color="#17334C")
    fig.savefig(media/"fields.png", dpi=160)
    plt.close(fig)


def _signals(media, cases, root, preferred):
    available=[c for c in cases if (root/c["id"]/"signals.csv").exists()]
    if not available:
        raise ValueError("Не найдены временные ряды для графика")
    diameters=dict.fromkeys(c["diameter"] for c in available)
    d=max(diameters, key=lambda x:(len({c["re"] for c in available if c["diameter"]==x}), x==preferred))
    chosen={}
    for case in available:
        if case["diameter"]==d:
            chosen.setdefault(case["re"],case)
    fig,axes=plt.subplots(len(chosen),1,figsize=(11,1.55*len(chosen)+1.4),sharex=True,
                          squeeze=False, layout="constrained")
    color=plt.get_cmap("viridis")(np.linspace(.2,.7,len(chosen)))
    for ax,case,tint in zip(axes[:,0],sorted(chosen.values(),key=lambda c:c["re"]),color):
        t,uy=_signal(root/case["id"])
        ax.plot(t, uy/case["mean_speed"], lw=1.25, color=tint)
        ax.axhline(0,color="#96A9B7",lw=.6,zorder=0)
        ax.set_ylabel(r"$u_y/U$")
        ax.set_title(f"Re = {_num(case['re'])}", loc="left", color="#17334C", fontsize=10, fontweight="bold")
        ax.grid(axis="x",color="#E2E9EB",lw=.65)
        ax.spines[["top","right"]].set_visible(False)
        ax.ticklabel_format(axis="y", useOffset=False, scilimits=(-2,3))
    axes[-1,0].set_xlabel("Безразмерное время  tU/D")
    fig.suptitle(f"Поперечная скорость в следе  ·  диаметр цилиндра в ячейках: {_num(d)}",
                 fontsize=15, color="#17334C", fontweight="bold")
    fig.savefig(media/"signals.png",dpi=160)
    plt.close(fig)


def _validation(media, summary):
    v = summary.get("validation", {})
    if not all(k in v for k in ("profile_y", "profile_ux", "profile_exact")):
        return
    grid_cases = sorted((c for c in summary["cases"] if c["re"] == 100 and c.get("frequency_star") is not None),
                        key=lambda c: c["diameter"])
    cols = 2 if grid_cases else 1
    fig, panels = plt.subplots(1, cols, figsize=(5.8*cols, 4.0), layout="constrained", squeeze=False)
    ax = panels[0, 0]
    ax.plot(v["profile_y"], v["profile_exact"], color="#253F64", lw=2, label="Аналитический профиль")
    ax.scatter(v["profile_y"], v["profile_ux"], s=14, facecolors="none", edgecolors="#0C867D", label="Расчёт D2Q9")
    ax.set(xlabel="Поперечная координата  y/H", ylabel="Скорость  uₓ/U", title="Канал без цилиндра")
    if cols > 1:
        bx = panels[0, 1]
        ds = [c["diameter"] for c in grid_cases]
        bx.scatter(ds, [c["frequency_star"] for c in grid_cases], color="#0C867D", s=40, label="Сигнал в следе")
        bx.axhline(summary["reference_st100"], color="#253F64", ls="--", label="DFG 2D-2")
        bx.set(xlabel="Число ячеек на диаметр цилиндра", ylabel="Число Струхаля  St", title="Частота срыва вихрей при Re = 100")
        bx.set_xticks(sorted(set(ds)))
        bx.ticklabel_format(axis="y",useOffset=False)
    for ax in panels.ravel():
        ax.spines[["top","right"]].set_visible(False)
        ax.grid(color="#E2E9EB",lw=.65)
        ax.legend(frameon=False,fontsize=9)
        ax.set_axisbelow(True)
    fig.savefig(media/"validation.png", dpi=160)
    plt.close(fig)


def build_visuals(results_dir, media_dir):
    """Построить GIF, рисунки полей, сигналов и доступной валидации."""
    base,media=Path(results_dir),Path(media_dir)
    with (base/"summary.json").open(encoding="utf-8-sig") as stream:
        desc=json.load(stream)
    cases=desc["cases"]
    root=base/"cases"
    choices=[c for c in cases if (root/c["id"]/"frames.npz").is_file()]
    if not choices:
        raise ValueError("Для анимации отсутствует архив frames.npz")
    case=max(choices,key=lambda c:(c["id"]==desc.get("showcase_id"),c["re"]==100,c["re"]))
    folder=root/case["id"]
    media.mkdir(parents=True,exist_ok=True)
    probe=_signal(folder)
    with np.load(folder/"frames.npz",allow_pickle=False) as data:
        _hero(media,case,data["times"],data["vorticity"],np.asarray(data["solid"],dtype=bool),probe)
    _fields(media,case,folder)
    _signals(media,cases,root,case["diameter"])
    _validation(media, desc)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results",type=Path,default=Path("results"))
    parser.add_argument("--media",type=Path,default=Path("docs/media"))
    args=parser.parse_args()
    build_visuals(args.results,args.media)
