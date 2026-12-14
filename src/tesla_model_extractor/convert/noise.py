"""Procedural Godot `NoiseTexture` (`OpenSimplexNoise`) parser and deterministic PNG baker.

The Tesla app's climate airflow and front-defrost shaders sample `mobile/materials/noiseTexture.tres`, which is a
Godot `NoiseTexture` backed by `OpenSimplexNoise` (not an external PNG). Baking it to a seamless PNG during
conversion lets both the Home Assistant card and glTF/Unreal consumers sample it as a normal texture.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Any

from PIL import Image

from ..godot.resolve import ResourceRoot
from ..godot.text import GodotFile
from ..godot.values import SubRef

_STRETCH_2D = -0.211324865405187  # (1 / sqrt(2 + 1) - 1) / 2
_SQUISH_2D = 0.366025403784439  # (sqrt(2 + 1) - 1) / 2
_NORM_2D = 47.0

_F4 = (math.sqrt(5.0) - 1.0) / 4.0
_G4 = (5.0 - math.sqrt(5.0)) / 20.0

_GRADIENTS_2D = (
    5, 2, 2, 5,
    -5, 2, -2, 5,
    5, -2, 2, -5,
    -5, -2, -2, -5,
)

# 32 4D simplex gradients: all permutations and sign-flips of (0, ±1, ±1, ±1).
_GRAD4 = (
    (0, 1, 1, 1), (0, 1, 1, -1), (0, 1, -1, 1), (0, 1, -1, -1),
    (0, -1, 1, 1), (0, -1, 1, -1), (0, -1, -1, 1), (0, -1, -1, -1),
    (1, 0, 1, 1), (1, 0, 1, -1), (1, 0, -1, 1), (1, 0, -1, -1),
    (-1, 0, 1, 1), (-1, 0, 1, -1), (-1, 0, -1, 1), (-1, 0, -1, -1),
    (1, 1, 0, 1), (1, 1, 0, -1), (1, -1, 0, 1), (1, -1, 0, -1),
    (-1, 1, 0, 1), (-1, 1, 0, -1), (-1, -1, 0, 1), (-1, -1, 0, -1),
    (1, 1, 1, 0), (1, 1, -1, 0), (1, -1, 1, 0), (1, -1, -1, 0),
    (-1, 1, 1, 0), (-1, 1, -1, 0), (-1, -1, 1, 0), (-1, -1, -1, 0),
)

_LCG_MUL = 6364136223846793005
_LCG_ADD = 1442695040888963407
_MASK64 = 0xFFFFFFFFFFFFFFFF


@dataclass(frozen=True)
class NoiseSpec:
    width: int = 512
    height: int = 512
    seamless: bool = False
    seed: int = 0
    octaves: int = 3
    period: float = 64.0
    persistence: float = 0.5
    lacunarity: float = 2.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "seamless": self.seamless,
            "seed": self.seed,
            "octaves": self.octaves,
            "period": self.period,
            "persistence": self.persistence,
            "lacunarity": self.lacunarity,
        }


def parse_noise_texture(gf: GodotFile) -> NoiseSpec | None:
    """Parse a Godot `NoiseTexture` resource (with its `OpenSimplexNoise` sub-resource)."""
    if gf.resource_type != "NoiseTexture" or gf.resource is None:
        return None
    rp = gf.resource.props
    noise_props: dict[str, Any] = {}
    noise_ref = rp.get("noise")
    if isinstance(noise_ref, SubRef):
        sub = gf.sub(noise_ref)
        if sub is not None:
            noise_props = sub.props
    return NoiseSpec(
        width=max(1, int(rp.get("width", 512))),
        height=max(1, int(rp.get("height", 512))),
        seamless=bool(rp.get("seamless", False)),
        seed=int(noise_props.get("seed", 0)),
        octaves=max(1, int(noise_props.get("octaves", 3))),
        period=float(noise_props.get("period", 64.0)),
        persistence=float(noise_props.get("persistence", 0.5)),
        lacunarity=float(noise_props.get("lacunarity", 2.0)),
    )


def _lcg_step(seed: int) -> int:
    return (seed * _LCG_MUL + _LCG_ADD) & _MASK64


def _to_signed64(val: int) -> int:
    val &= _MASK64
    return val - 0x10000000000000000 if val >= 0x8000000000000000 else val


def _build_perm(seed: int) -> list[int]:
    """Build Godot 3.2's 256-entry OpenSimplexNoise permutation table for `seed`."""
    source = list(range(256))
    s = seed & _MASK64
    s = _lcg_step(_lcg_step(_lcg_step(s)))
    perm = [0] * 256
    for i in range(255, -1, -1):
        s = _lcg_step(s)
        r = (_to_signed64(s) + 31) % (i + 1)
        perm[i] = source[r]
        source[r] = source[i]
    return perm


class _OpenSimplex:
    """2D OpenSimplex / 4D Simplex noise evaluator using Godot 3.2's permutation table."""

    def __init__(self, spec: NoiseSpec):
        self.spec = spec
        self.perms = [_build_perm(spec.seed + i * 2) for i in range(spec.octaves)]
        self.period = spec.period if spec.period > 0 else 1e-6

    def _extrapolate2(self, perm: list[int], xsb: int, ysb: int, dx: float, dy: float) -> float:
        idx = perm[(perm[xsb & 0xFF] + ysb) & 0xFF] & 0x0E
        return _GRADIENTS_2D[idx] * dx + _GRADIENTS_2D[idx + 1] * dy

    def _noise2(self, perm: list[int], x: float, y: float) -> float:
        stretch_offset = (x + y) * _STRETCH_2D
        xs = x + stretch_offset
        ys = y + stretch_offset

        xsb = math.floor(xs)
        ysb = math.floor(ys)

        squish_offset = (xsb + ysb) * _SQUISH_2D
        xb = xsb + squish_offset
        yb = ysb + squish_offset

        xins = xs - xsb
        yins = ys - ysb
        in_sum = xins + yins

        dx0 = x - xb
        dy0 = y - yb

        value = 0.0

        dx1 = dx0 - 1.0 - _SQUISH_2D
        dy1 = dy0 - 0.0 - _SQUISH_2D
        attn1 = 2.0 - dx1 * dx1 - dy1 * dy1
        if attn1 > 0:
            attn1 *= attn1
            value += attn1 * attn1 * self._extrapolate2(perm, xsb + 1, ysb, dx1, dy1)

        dx2 = dx0 - 0.0 - _SQUISH_2D
        dy2 = dy0 - 1.0 - _SQUISH_2D
        attn2 = 2.0 - dx2 * dx2 - dy2 * dy2
        if attn2 > 0:
            attn2 *= attn2
            value += attn2 * attn2 * self._extrapolate2(perm, xsb, ysb + 1, dx2, dy2)

        if in_sum <= 1.0:
            zins = 1.0 - in_sum
            if zins > xins or zins > yins:
                if xins > yins:
                    xsv_ext = xsb + 1
                    ysv_ext = ysb - 1
                    dx_ext = dx0 - 1.0
                    dy_ext = dy0 + 1.0
                else:
                    xsv_ext = xsb - 1
                    ysv_ext = ysb + 1
                    dx_ext = dx0 + 1.0
                    dy_ext = dy0 - 1.0
            else:
                xsv_ext = xsb + 1
                ysv_ext = ysb + 1
                dx_ext = dx0 - 1.0 - 2.0 * _SQUISH_2D
                dy_ext = dy0 - 1.0 - 2.0 * _SQUISH_2D
        else:
            zins = 2.0 - in_sum
            if zins < xins or zins < yins:
                if xins > yins:
                    xsv_ext = xsb + 2
                    ysv_ext = ysb + 0
                    dx_ext = dx0 - 2.0 - 2.0 * _SQUISH_2D
                    dy_ext = dy0 + 0.0 - 2.0 * _SQUISH_2D
                else:
                    xsv_ext = xsb + 0
                    ysv_ext = ysb + 2
                    dx_ext = dx0 + 0.0 - 2.0 * _SQUISH_2D
                    dy_ext = dy0 - 2.0 - 2.0 * _SQUISH_2D
            else:
                dx_ext = dx0
                dy_ext = dy0
                xsv_ext = xsb
                ysv_ext = ysb
            xsb += 1
            ysb += 1
            dx0 = dx0 - 1.0 - 2.0 * _SQUISH_2D
            dy0 = dy0 - 1.0 - 2.0 * _SQUISH_2D

        attn0 = 2.0 - dx0 * dx0 - dy0 * dy0
        if attn0 > 0:
            attn0 *= attn0
            value += attn0 * attn0 * self._extrapolate2(perm, xsb, ysb, dx0, dy0)

        attn_ext = 2.0 - dx_ext * dx_ext - dy_ext * dy_ext
        if attn_ext > 0:
            attn_ext *= attn_ext
            value += attn_ext * attn_ext * self._extrapolate2(perm, xsv_ext, ysv_ext, dx_ext, dy_ext)

        return value / _NORM_2D

    def _noise4(self, perm: list[int], x: float, y: float, z: float, w: float) -> float:
        """Stefan Gustavson's 4D Simplex Noise (C2-continuous across all simplex boundaries)."""
        s = (x + y + z + w) * _F4
        i = math.floor(x + s)
        j = math.floor(y + s)
        k = math.floor(z + s)
        m = math.floor(w + s)
        t = (i + j + k + m) * _G4
        x0 = x - (i - t)
        y0 = y - (j - t)
        z0 = z - (k - t)
        w0 = w - (m - t)

        rx = ry = rz = rw = 0
        if x0 > y0:
            rx += 1
        else:
            ry += 1
        if x0 > z0:
            rx += 1
        else:
            rz += 1
        if x0 > w0:
            rx += 1
        else:
            rw += 1
        if y0 > z0:
            ry += 1
        else:
            rz += 1
        if y0 > w0:
            ry += 1
        else:
            rw += 1
        if z0 > w0:
            rz += 1
        else:
            rw += 1

        i1 = 1 if rx >= 3 else 0
        j1 = 1 if ry >= 3 else 0
        k1 = 1 if rz >= 3 else 0
        m1 = 1 if rw >= 3 else 0

        i2 = 1 if rx >= 2 else 0
        j2 = 1 if ry >= 2 else 0
        k2 = 1 if rz >= 2 else 0
        m2 = 1 if rw >= 2 else 0

        i3 = 1 if rx >= 1 else 0
        j3 = 1 if ry >= 1 else 0
        k3 = 1 if rz >= 1 else 0
        m3 = 1 if rw >= 1 else 0

        x1 = x0 - i1 + _G4
        y1 = y0 - j1 + _G4
        z1 = z0 - k1 + _G4
        w1 = w0 - m1 + _G4

        x2 = x0 - i2 + 2.0 * _G4
        y2 = y0 - j2 + 2.0 * _G4
        z2 = z0 - k2 + 2.0 * _G4
        w2 = w0 - m2 + 2.0 * _G4

        x3 = x0 - i3 + 3.0 * _G4
        y3 = y0 - j3 + 3.0 * _G4
        z3 = z0 - k3 + 3.0 * _G4
        w3 = w0 - m3 + 3.0 * _G4

        x4 = x0 - 1.0 + 4.0 * _G4
        y4 = y0 - 1.0 + 4.0 * _G4
        z4 = z0 - 1.0 + 4.0 * _G4
        w4 = w0 - 1.0 + 4.0 * _G4

        ii = i & 0xFF
        jj = j & 0xFF
        kk = k & 0xFF
        mm = m & 0xFF

        val = 0.0
        for oi, oj, ok, om, dx, dy, dz, dw in (
            (0, 0, 0, 0, x0, y0, z0, w0),
            (i1, j1, k1, m1, x1, y1, z1, w1),
            (i2, j2, k2, m2, x2, y2, z2, w2),
            (i3, j3, k3, m3, x3, y3, z3, w3),
            (1, 1, 1, 1, x4, y4, z4, w4),
        ):
            tt = 0.6 - dx * dx - dy * dy - dz * dz - dw * dw
            if tt > 0.0:
                tt *= tt
                gi = perm[(ii + oi + perm[(jj + oj + perm[(kk + ok + perm[(mm + om) & 0xFF]) & 0xFF]) & 0xFF]) & 0xFF] & 31
                g = _GRAD4[gi]
                val += tt * tt * (g[0] * dx + g[1] * dy + g[2] * dz + g[3] * dw)
        return 27.0 * val

    def noise_2d(self, x: float, y: float) -> float:
        amp = 1.0
        max_amp = 0.0
        total = 0.0
        px = x / self.period
        py = y / self.period
        for perm in self.perms:
            total += self._noise2(perm, px, py) * amp
            max_amp += amp
            amp *= self.spec.persistence
            px *= self.spec.lacunarity
            py *= self.spec.lacunarity
        return total / max_amp

    def noise_4d(self, x: float, y: float, z: float, w: float) -> float:
        amp = 1.0
        max_amp = 0.0
        total = 0.0
        px = x / self.period
        py = y / self.period
        pz = z / self.period
        pw = w / self.period
        for perm in self.perms:
            total += self._noise4(perm, px, py, pz, pw) * amp
            max_amp += amp
            amp *= self.spec.persistence
            px *= self.spec.lacunarity
            py *= self.spec.lacunarity
            pz *= self.spec.lacunarity
            pw *= self.spec.lacunarity
        return total / max_amp


def _to_byte(val: float) -> int:
    b = int(round((val * 0.5 + 0.5) * 255.0))
    return 0 if b < 0 else (255 if b > 255 else b)


def render_noise_png(spec: NoiseSpec) -> bytes:
    """Render `spec` to deterministic RGB PNG bytes."""
    simp = _OpenSimplex(spec)
    w, h = spec.width, spec.height
    max_cycles = max(w, h) / max(spec.period, 1.0) * (spec.lacunarity ** max(spec.octaves - 1, 0))
    use_downsample = max(w, h) > 128 and max_cycles * 16.0 <= 128.0

    if use_downsample:
        gw = min(w, 128)
        gh = min(h, 128)
        pad = 2 if spec.seamless else 0
        ew = gw + 2 * pad
        eh = gh + 2 * pad
        buf = bytearray(ew * eh)
        if spec.seamless:
            rx = w / (2.0 * math.pi)
            ry = h / (2.0 * math.pi)
            xs = [((i - pad) % gw) * (2.0 * math.pi / gw) for i in range(ew)]
            cos_x = [math.cos(u) * rx for u in xs]
            sin_x = [math.sin(u) * rx for u in xs]
            for j in range(eh):
                v = ((j - pad) % gh) * (2.0 * math.pi / gh)
                cz = math.cos(v) * ry
                sw = math.sin(v) * ry
                row = j * ew
                for i in range(ew):
                    buf[row + i] = _to_byte(simp.noise_4d(cos_x[i], sin_x[i], cz, sw))
        else:
            sx = w / gw
            sy = h / gh
            for j in range(eh):
                yy = j * sy
                row = j * ew
                for i in range(ew):
                    buf[row + i] = _to_byte(simp.noise_2d(i * sx, yy))
        grid = Image.frombytes("L", (ew, eh), bytes(buf))
        if pad:
            scale_x = w / gw
            scale_y = h / gh
            target_w = int(round(ew * scale_x))
            target_h = int(round(eh * scale_y))
            resized = grid.resize((target_w, target_h), Image.Resampling.BICUBIC)
            left = int(round(pad * scale_x))
            top = int(round(pad * scale_y))
            gray = resized.crop((left, top, left + w, top + h))
        else:
            gray = grid.resize((w, h), Image.Resampling.BICUBIC)
    else:
        buf = bytearray(w * h)
        if spec.seamless:
            rx = w / (2.0 * math.pi)
            ry = h / (2.0 * math.pi)
            cos_x = [math.cos(2.0 * math.pi * i / w) * rx for i in range(w)]
            sin_x = [math.sin(2.0 * math.pi * i / w) * rx for i in range(w)]
            for j in range(h):
                v = 2.0 * math.pi * j / h
                cz = math.cos(v) * ry
                sw = math.sin(v) * ry
                row = j * w
                for i in range(w):
                    buf[row + i] = _to_byte(simp.noise_4d(cos_x[i], sin_x[i], cz, sw))
        else:
            for j in range(h):
                row = j * w
                for i in range(w):
                    buf[row + i] = _to_byte(simp.noise_2d(float(i), float(j)))
        gray = Image.frombytes("L", (w, h), bytes(buf))

    out = io.BytesIO()
    Image.merge("RGB", (gray, gray, gray)).save(out, format="PNG", optimize=False, compress_level=6)
    return out.getvalue()


def bake_noise_texture(root: ResourceRoot, tres_rel: str) -> tuple[bytes, NoiseSpec] | None:
    """Load `tres_rel` (`NoiseTexture`), bake its procedural image, and return `(png_bytes, spec)`."""
    gf = root.try_load(tres_rel)
    if gf is None:
        return None
    spec = parse_noise_texture(gf)
    if spec is None:
        return None
    return render_noise_png(spec), spec
