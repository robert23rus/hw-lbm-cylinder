"""Проверки ориентации вихрей и единой цветовой шкалы GIF."""
import numpy as np
from PIL import Image

from visuals import _hero


def test_animation_keeps_orientation_and_palette_between_frames(tmp_path):
    # Размеченное поле даёт известный знак отдельно вверху и внизу.
    base = np.zeros((6, 32))
    base[:3, :] = -1
    base[3:, :] = 1
    frames = np.stack([base, base.copy()])
    frames[1, 1:3, 2:7] *= -1
    mask = np.zeros_like(base, dtype=bool)
    times = np.array([1.0, 2.0])
    case = {"re": 100, "mean_speed": 0.03, "status": "periodic"}
    _hero(tmp_path, case, times, frames, mask, (times, np.array([0.0, 0.01])))
    with Image.open(tmp_path / "flow.gif") as gif:
        assert gif.n_frames == 2 and gif.info["loop"] == 0
        gif.seek(0)
        first = gif.convert("RGB")
        gif.seek(1)
        last = gif.convert("RGB")
        top = first.getpixel((500, 150))
        bottom = first.getpixel((500, 280))
        assert top[0] > top[2] and bottom[0] < bottom[2]
        assert last.getpixel((500, 150)) == top
        assert first.getpixel((190, 270)) != last.getpixel((190, 270))
