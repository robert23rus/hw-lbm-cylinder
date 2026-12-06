"""Portable animated vorticity contours built from measured fields (text SVG for Git)."""

import xml.etree.ElementTree as ET
from pathlib import Path

import contourpy
import numpy as np
from matplotlib.path import Path as PlotPath


def write_wake(frames_file, path, case):
    with np.load(frames_file, allow_pickle=False) as archive:
        times = archive["times"]
        curl = archive["vorticity"]
        solid = archive["solid"]
    if not len(times):
        raise ValueError("В архиве нет кадров завихренности.")
    freq = case["frequency_star"]
    start = np.searchsorted(times, times[-1] - 2/freq) if freq else 0
    indices = np.unique(np.linspace(start, len(times)-1, min(36, len(times)-start), dtype=int))
    ny, nx = solid.shape
    width = 1000
    scale = width/(nx-1)
    height = ny*scale
    left, top = 22, 65
    svg = ET.Element("svg", xmlns="http://www.w3.org/2000/svg",
                     viewBox=f"0 0 1044 {height+137:.1f}", role="img")
    svg.set("aria-labelledby", "title desc")
    ET.SubElement(svg, "title", id="title").text = "Обтекание цилиндра. Завихренность потока"
    ET.SubElement(svg, "desc", id="desc").text = "Реальные последовательные поля D2Q9. Синий цвет — вращение по часовой стрелке, оранжевый — против."

    def label(parent, x, y, value, size, color="#d1deed"):
        ET.SubElement(parent, "text", x=str(x), y=str(y), fill=color,
                      attrib={"font-family": "Arial, sans-serif", "font-size": str(size)}).text = value

    ET.SubElement(svg, "rect", width="100%", height="100%", fill="#0b1626", rx="8")
    label(svg, left, 34, f"Вихревой след за цилиндром   ·   Re = {case['re']:g}", 24, "#f4f7fc")
    label(svg, left, 54, f"D2Q9   /   {nx} × {ny} узлов", 13, "#a7bcce")
    plot = ET.SubElement(svg, "g", transform=f"translate({left} {top})")
    ET.SubElement(plot, "rect", width=str(width), height=f"{height:.1f}", fill="#f3f0e9")
    # Matched positive and negative thresholds. The sign is defined in a y-up coordinate system.
    thresholds = (0.16, 0.42, 0.82, 1.4, 2.3, 3.6)
    blue = ("#d8e7ed", "#aecfdf", "#78abc9", "#4886b4", "#295f94", "#193969")
    red = ("#f6e0ce", "#edbc97", "#e99a64", "#d97442", "#bd4f33", "#843728")
    x = np.arange(nx)*scale
    y = (ny-.5-np.arange(ny))*scale
    total = len(indices)
    for k, index in enumerate(indices):
        group = ET.SubElement(plot, "g", visibility="visible" if k == 0 else "hidden")
        if total > 1:
            if k == 0:
                kt, values = f"0;{1/total:.8f};1", "visible;hidden;hidden"
            elif k == total-1:
                kt, values = f"0;{k/total:.8f};1", "hidden;visible;visible"
            else:
                kt = f"0;{k/total:.8f};{(k+1)/total:.8f};1"
                values = "hidden;visible;hidden;hidden"
            ET.SubElement(group, "animate", attributeName="visibility", dur="4s",
                          repeatCount="indefinite", calcMode="discrete", keyTimes=kt, values=values)
        for sign, colors in ((-1, blue), (1, red)):
            field = np.ma.array(sign*curl[index], mask=solid)
            gen = contourpy.contour_generator(x, y, field, fill_type="OuterOffset")
            ceiling = max(thresholds[-1]+1, float(field.max())+1)
            for level, color in zip(thresholds, colors):
                polygons, offsets = gen.filled(level, ceiling)
                paths = []
                for points, cuts in zip(polygons, offsets):
                    for a, b in zip(cuts[:-1], cuts[1:]):
                        pts = points[a:b]
                        # The drawing is 1000 pixels wide. Subpixel contour deviations
                        # can be dropped without discarding the measured field archive.
                        line = PlotPath(pts)
                        line.simplify_threshold = 0.55
                        reduced = line.cleaned(simplify=True)
                        coords = reduced.vertices[reduced.codes != PlotPath.STOP]
                        if len(coords) >= 3:
                            pts = coords
                        paths.append("M" + " ".join(f"{px:.1f},{py:.1f}" for px, py in pts) + "Z")
                if paths:
                    ET.SubElement(group, "path", d="".join(paths), fill=color, attrib={"fill-rule":"evenodd"})
        label(group, 0, height+30, f"tU/D = {times[index]:.2f}", 15)
    ET.SubElement(plot, "circle", cx=str(2*case["diameter"]*scale),
                  cy=str(height-2*case["diameter"]*scale), r=str(case["diameter"]*scale/2),
                  fill="#162a3b", stroke="#fbf6e2", attrib={"stroke-width":"1.3"})
    label(plot, 235, height+30, "−   по часовой стрелке", 15, "#96c7e8")
    label(plot, 471, height+30, "+   против часовой стрелки", 15, "#f2aa79")
    label(plot, 0, height+53, "Контуры безразмерной завихренности ωD/U. Цветовые уровни одинаковы во всех кадрах.", 13)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(svg).write(path, encoding="utf-8", xml_declaration=True)
