import xml.etree.ElementTree as ET

import numpy as np
import pytest

from main import parser, resolve_diameter
from study import analyse_signals, positive_crossings, run_case
from wake_svg import write_wake


def test_strouhal_uses_full_period_and_separate_lift_signal():
    t = np.linspace(0, 80, 1601)
    probe = np.sin(2*np.pi*.30*t)
    lift = np.sin(2*np.pi*.30*t+.4)
    stat = analyse_signals(t, probe, lift, np.full_like(t, 3.1), 40.)
    assert stat["status"] == "periodic"
    assert stat["frequency_star"] == pytest.approx(.30, rel=.002)
    assert stat["cd_mean"] == pytest.approx(3.1)
    assert len(positive_crossings(t, probe)) >= 23


def test_no_frequency_for_stationary_and_growing_signals():
    t = np.linspace(0, 80, 1601)
    y = np.sin(2*np.pi*.3*t)
    quiet = analyse_signals(t, y*1e-6, y, y, 40.)
    growing = analyse_signals(t, y*np.exp(t*.08), y, y, 40.)
    assert quiet["frequency_star"] is None and quiet["periods"] == 0
    assert growing["frequency_star"] is None


def test_grid_arguments_preserve_channel_proportions(tmp_path):
    args = parser().parse_args(["simulate", "--nx", "441", "--ny", "82"])
    assert resolve_diameter(args) == 20
    with pytest.raises(ValueError, match="геометрии"):
        run_case(tmp_path, "bad", 20, 10, .04, 10, nx=441)


def test_vector_animation_contains_measured_frames(tmp_path):
    y, x = np.mgrid[:16, :32]
    solid = (x-8)**2 + (y-8)**2 <= 4
    curls = np.stack([np.sin((x+i)/4)*np.cos(y/5) for i in range(4)])
    source = tmp_path / "frames.npz"
    np.savez(source, times=np.arange(4), solid=solid, vorticity=curls)
    target = tmp_path / "wake.svg"
    write_wake(source, target, dict(re=100., diameter=4, frequency_star=None))
    root = ET.parse(target).getroot()
    assert len(root.findall(".//{*}animate")) == 4
    assert root.findall(".//{*}path")
