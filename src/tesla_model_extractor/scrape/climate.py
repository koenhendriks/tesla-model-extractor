"""Scrape climate animation settings (airflow waves, front/rear defrosters, noise texture, roof-fade materials)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..convert.noise import parse_noise_texture
from ..godot.resolve import ResourceRoot
from ..godot.text import strip_res
from ..godot.values import Call, ExtRef, Ident, color
from .gdscript import const_block, parse_dict, strip_comments


@dataclass
class ClimateConfig:
    present: bool = False
    airflow_colors: dict[str, str] = field(default_factory=lambda: {"cold": "#FFFFFF", "heat": "#EA4040"})
    airflow_colors_above: dict[str, str] = field(default_factory=lambda: {"cold": "#707070", "heat": "#704040"})
    airflow_speed: float = 0.5
    airflow_loop: float = 10.0
    airflow_uv_scale: list[float] = field(default_factory=lambda: [1.5, 0.35])
    airflow_scroll_speed: list[float] = field(default_factory=lambda: [0.0, -0.8])
    airflow_blend_mode: str = "add"
    airflow_unshaded: bool = True
    airflow_depth_test_disable_above: bool = True
    defrost_front_color: str = "#ED4E3B"
    defrost_front_speed: float = 0.5
    defrost_front_loop: float = 10.0
    defrost_front_uv_scale: list[float] = field(default_factory=lambda: [0.2, 1.0])
    defrost_front_scroll_speed: list[float] = field(default_factory=lambda: [0.5, 0.0])
    defrost_front_unshaded: bool = True
    defrost_front_cull_disabled: bool = True
    defrost_front_depth_test_disable_above: bool = True
    defrost_rear_color: str = "#ED4E3B"
    defrost_rear_amplitude: float = 1.0
    defrost_rear_unshaded: bool = True
    defrost_rear_cull_disabled_above: bool = True
    roof_fade_duration_s: float = 0.75
    noise_tres: str | None = None
    noise_png: str | None = None
    noise_spec: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)

    def to_manifest(self) -> dict[str, Any]:
        airflow: dict[str, Any] = {
            "colors": dict(self.airflow_colors),
            "colors_above": dict(self.airflow_colors_above),
            "speed": self.airflow_speed,
            "loop": self.airflow_loop,
            "uv_scale": list(self.airflow_uv_scale),
            "scroll_speed": list(self.airflow_scroll_speed),
            "blend_mode": self.airflow_blend_mode,
            "unshaded": self.airflow_unshaded,
            "depth_test_disable_above": self.airflow_depth_test_disable_above,
            "noise_texture": self.noise_png,
        }
        if self.noise_spec:
            airflow["noise"] = dict(self.noise_spec)
        return {
            "airflow": airflow,
            "defrost_front": {
                "color": self.defrost_front_color,
                "speed": self.defrost_front_speed,
                "loop": self.defrost_front_loop,
                "uv_scale": list(self.defrost_front_uv_scale),
                "scroll_speed": list(self.defrost_front_scroll_speed),
                "unshaded": self.defrost_front_unshaded,
                "cull_disabled": self.defrost_front_cull_disabled,
                "depth_test_disable_above": self.defrost_front_depth_test_disable_above,
                "noise_texture": self.noise_png,
            },
            "defrost_rear": {
                "color": self.defrost_rear_color,
                "amplitude": self.defrost_rear_amplitude,
                "unshaded": self.defrost_rear_unshaded,
                "cull_disabled_above": self.defrost_rear_cull_disabled_above,
            },
            "roof_fade_duration_s": self.roof_fade_duration_s,
        }


def _read(root: ResourceRoot, rel: str) -> str | None:
    p = root.resolve(rel)
    return p.read_text(encoding="utf-8", errors="replace") if p else None


def _hex_upper(v: Any) -> str | None:
    if isinstance(v, Call) and v.name == "Color" and v.args:
        a = v.args[0]
        if isinstance(a, str):
            return "#" + a.lstrip("#")[:6].upper()
    c = color(v)
    if c is not None and len(c) >= 3:
        return "#" + "".join(f"{int(round(min(max(x, 0.0), 1.0) * 255)):02X}" for x in c[:3])
    return None


def _parse_color_map(text: str, name: str) -> dict[str, str]:
    blk = const_block(text, name)
    if not blk:
        return {}
    out: dict[str, str] = {}
    for k, v in parse_dict(blk).items():
        if isinstance(k, Ident):
            key = k.name.split(".")[-1].lower()
        elif isinstance(k, str):
            key = k.lower()
        else:
            continue
        hx = _hex_upper(v)
        if hx:
            out[key] = hx
    return out


def _parse_process_timing(text: str) -> tuple[float, float] | None:
    m = re.search(r"delta\s*\*\s*([\d.]+)\s*,\s*([\d.]+)", text)
    if not m:
        return None
    return float(m.group(1)), float(m.group(2))


def _render_modes(code: str) -> set[str]:
    m = re.search(r"render_mode\s+([^;]+);", code)
    if not m:
        return set()
    return {tok.strip() for tok in m.group(1).split(",") if tok.strip()}


def scrape_climate(root: ResourceRoot) -> ClimateConfig:
    """Scrape climate shader, script, noise, and roof-fade parameters from a recovered project."""
    cfg = ClimateConfig()
    root.prefetch_binary(
        [
            "mobile/materials/airflow.material",
            "mobile/materials/defrost_front.material",
            "mobile/materials/defrost_rear.material",
        ]
    )

    noise_candidates: list[str] = []

    air_gd = _read(root, "mobile/scripts/Airflow.gd")
    if air_gd is not None:
        cfg.present = True
        clean = strip_comments(air_gd)
        if cols := _parse_color_map(clean, "defaultColors"):
            cfg.airflow_colors = cols
        if cols_above := _parse_color_map(clean, "colorsWhenAbove"):
            cfg.airflow_colors_above = cols_above
        if timing := _parse_process_timing(clean):
            cfg.airflow_speed, cfg.airflow_loop = timing

    air_mat = root.try_load("mobile/materials/airflow.material")
    if air_mat is not None and air_mat.resource is not None:
        cfg.present = True
        noise_ref = air_mat.resource.props.get("shader_param/Noise")
        if isinstance(noise_ref, ExtRef) and (rel := air_mat.ext_rel(noise_ref)):
            noise_candidates.append(rel)

    air_sh = root.try_load("mobile/materials/airflow_shader.tres")
    if air_sh is not None and air_sh.resource is not None:
        cfg.present = True
        for sub in air_sh.subs.values():
            if sub.type == "VisualShaderNodeVectorOp" and sub.props.get("operator") == 2:
                vals = sub.props.get("default_input_values")
                if isinstance(vals, list) and len(vals) >= 4 and isinstance(vals[3], Call) and (f := vals[3].floats()):
                    cfg.airflow_uv_scale = [float(f[0]), float(f[1])]
            elif sub.type == "VisualShaderNodeScalarOp" and sub.props.get("operator") == 2:
                vals = sub.props.get("default_input_values")
                if isinstance(vals, list) and len(vals) >= 4 and isinstance(vals[3], (int, float)):
                    cfg.airflow_scroll_speed = [0.0, float(vals[3])]
        code = str(air_sh.resource.props.get("code") or "")
        modes = _render_modes(code)
        if modes:
            cfg.airflow_blend_mode = "add" if "blend_add" in modes else "mix"
            cfg.airflow_unshaded = "unshaded" in modes

    air_above = root.try_load("mobile/materials/airflow_above_shader.tres")
    if air_above is not None and air_above.resource is not None:
        cfg.present = True
        modes = _render_modes(str(air_above.resource.props.get("code") or ""))
        if modes:
            cfg.airflow_depth_test_disable_above = "depth_test_disable" in modes

    df_gd = _read(root, "mobile/scripts/DefrostFront.gd")
    if df_gd is not None:
        cfg.present = True
        if timing := _parse_process_timing(strip_comments(df_gd)):
            cfg.defrost_front_speed, cfg.defrost_front_loop = timing

    df_mat = root.try_load("mobile/materials/defrost_front.material")
    if df_mat is not None and df_mat.resource is not None:
        cfg.present = True
        if hx := _hex_upper(df_mat.resource.props.get("shader_param/color")):
            cfg.defrost_front_color = hx
        noise_ref = df_mat.resource.props.get("shader_param/u_noise")
        if isinstance(noise_ref, ExtRef) and (rel := df_mat.ext_rel(noise_ref)):
            noise_candidates.append(rel)

    df_sh = root.try_load("mobile/materials/defrost_front_shader.tres")
    if df_sh is not None and df_sh.resource is not None:
        cfg.present = True
        code = str(df_sh.resource.props.get("code") or "")
        modes = _render_modes(code)
        if modes:
            cfg.defrost_front_unshaded = "unshaded" in modes
            cfg.defrost_front_cull_disabled = "cull_disabled" in modes
        m = re.search(r"UV\.x\s*\*\s*([-\d.]+)\s*\+\s*time\s*\*\s*([-\d.]+)", code)
        if m:
            cfg.defrost_front_uv_scale = [float(m.group(1)), 1.0]
            cfg.defrost_front_scroll_speed = [float(m.group(2)), 0.0]

    df_above = root.try_load("mobile/materials/defrost_front_above_shader.tres")
    if df_above is not None and df_above.resource is not None:
        cfg.present = True
        modes = _render_modes(str(df_above.resource.props.get("code") or ""))
        if modes:
            cfg.defrost_front_depth_test_disable_above = "depth_test_disable" in modes

    dr_gd = _read(root, "mobile/scripts/DefrostRear.gd")
    if dr_gd is not None:
        cfg.present = True

    dr_mat = root.try_load("mobile/materials/defrost_rear.material")
    if dr_mat is not None and dr_mat.resource is not None:
        cfg.present = True
        if hx := _hex_upper(dr_mat.resource.props.get("shader_param/color")):
            cfg.defrost_rear_color = hx
        amp = dr_mat.resource.props.get("shader_param/amplitude")
        if isinstance(amp, (int, float)):
            cfg.defrost_rear_amplitude = float(amp)

    dr_sh = root.try_load("mobile/materials/defrost_rear_shader.tres")
    if dr_sh is not None and dr_sh.resource is not None:
        cfg.present = True
        modes = _render_modes(str(dr_sh.resource.props.get("code") or ""))
        if modes:
            cfg.defrost_rear_unshaded = "unshaded" in modes

    dr_above = root.try_load("mobile/materials/defrost_rear_above_shader.tres")
    if dr_above is not None and dr_above.resource is not None:
        cfg.present = True
        modes = _render_modes(str(dr_above.resource.props.get("code") or ""))
        if modes:
            cfg.defrost_rear_cull_disabled_above = "cull_disabled" in modes

    vehicle_gd = _read(root, "mobile/scripts/Vehicles/Vehicle.gd")
    if vehicle_gd is not None:
        m = re.search(r"func\s+set_fade_roof\([^)]*duration[^=]*=\s*([\d.]+)", strip_comments(vehicle_gd))
        if m:
            cfg.roof_fade_duration_s = float(m.group(1))

    noise_candidates.append("mobile/materials/noiseTexture.tres")
    for cand in dict.fromkeys(noise_candidates):
        ngf = root.try_load(cand)
        if ngf is None:
            continue
        spec = parse_noise_texture(ngf)
        if spec is not None:
            cfg.noise_tres = cand
            cfg.noise_png = re.sub(r"\.tres$", ".png", cand, flags=re.IGNORECASE)
            cfg.noise_spec = spec.to_dict()
            break

    return cfg


def _resolve_extends(script_rel: str, extends_target: str) -> str:
    if extends_target.startswith("res://"):
        return strip_res(extends_target).lstrip("/")
    if "/" in script_rel:
        return f"{script_rel.rsplit('/', 1)[0]}/{extends_target}"
    return extends_target


def scrape_roof_fade_materials(
    root: ResourceRoot, script_rel: str | None, _visited: set[str] | None = None
) -> list[str]:
    """Return Godot material `resource_name`s faded during the climate top-down view for a vehicle script."""
    if not script_rel:
        return []
    visited = _visited if _visited is not None else set()
    rel = strip_res(script_rel).lstrip("/")
    if rel in visited:
        return []
    visited.add(rel)

    raw = _read(root, rel)
    if raw is None:
        return []
    text = strip_comments(raw)

    parent_rel: str | None = None
    ext_m = re.search(r'^\s*extends\s+"([^"]+)"', text, re.M)
    if ext_m:
        parent_rel = _resolve_extends(rel, ext_m.group(1))

    fn_m = re.search(
        r"func\s+get_roof_fade_resource_names\s*\([^)]*\)\s*:\s*(.*?)(?=\n\s*func\s+|\Z)",
        text,
        re.S,
    )
    if not fn_m:
        return scrape_roof_fade_materials(root, parent_rel, visited) if parent_rel else []

    body = fn_m.group(1)
    names: list[str] = []
    if ".get_roof_fade_resource_names()" in body and parent_rel:
        names.extend(scrape_roof_fade_materials(root, parent_rel, visited))

    # Extract string literals inside [...] return arrays
    for arr_m in re.finditer(r"\[[^\]]*\]", body, re.S):
        for s_m in re.finditer(r'"([^"]+)"', arr_m.group(0)):
            names.append(s_m.group(1))

    return list(dict.fromkeys(names))
