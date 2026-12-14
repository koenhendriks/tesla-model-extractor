"""Synthetic "recovered project" fixture: a fake vehicle codename `Kiwi` with the same *structure* the Tesla app uses
(root bindings, AnimationPlayers, Marker nodes, brakes, a wheel family, VehicleOptions/ProductManager tables) but
invented content. Nothing here comes from the Tesla app."""

from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8cfc00000030001"
    "6d84d4270000000049454e44ae426082"
)


def make_glb(nodes: list[str], materials: list[str], prims: dict[str, int] | None = None) -> bytes:
    """A GLB with the given node names: every non-root node gets a one-triangle mesh (POSITION / NORMAL / two UV
    sets / indices) with `prims[name]` primitives (default 1) cycling through the materials, plus one embedded PNG
    texture on the first material. Small, but structurally what GDRE produces for the app's vehicles."""
    prims = prims or {}
    blob = bytearray()
    buffer_views: list[dict] = []
    accessors: list[dict] = []

    def view(data: bytes, target: int | None = None) -> int:
        while len(blob) % 4:
            blob.append(0)
        bv = {"buffer": 0, "byteOffset": len(blob), "byteLength": len(data)}
        if target:
            bv["target"] = target
        blob.extend(data)
        buffer_views.append(bv)
        return len(buffer_views) - 1

    def accessor(values: list[float], kind: str, component: int, target: int, minmax: bool) -> int:
        n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[kind]
        fmt = {5126: "f", 5123: "H"}[component]
        acc = {
            "bufferView": view(struct.pack(f"<{len(values)}{fmt}", *values), target),
            "componentType": component,
            "count": len(values) // n,
            "type": kind,
        }
        if minmax:
            acc["min"] = [min(values[i::n]) for i in range(n)]
            acc["max"] = [max(values[i::n]) for i in range(n)]
        accessors.append(acc)
        return len(accessors) - 1

    meshes: list[dict] = []
    out_nodes: list[dict] = [{"name": nodes[0], "children": list(range(1, len(nodes)))}]
    for i, name in enumerate(nodes[1:]):
        primitives = []
        for k in range(prims.get(name, 1)):
            y = float(k)
            primitives.append(
                {
                    "attributes": {
                        "POSITION": accessor([0, y, 0, 1, y, 0, 0, y + 1, 0], "VEC3", 5126, 34962, True),
                        "NORMAL": accessor([0, 0, 1] * 3, "VEC3", 5126, 34962, False),
                        "TEXCOORD_0": accessor([0, 0, 1, 0, 0, 1], "VEC2", 5126, 34962, False),
                        "TEXCOORD_1": accessor([0, 0, 1, 0, 0, 1], "VEC2", 5126, 34962, False),
                    },
                    "indices": accessor([0, 1, 2], "SCALAR", 5123, 34963, False),
                    "material": (i + k) % len(materials) if materials else 0,
                    "mode": 4,
                }
            )
        meshes.append({"name": name, "primitives": primitives})
        out_nodes.append({"name": name, "mesh": len(meshes) - 1, "translation": [0.0, 0.0, float(i)]})
    image_view = view(TINY_PNG)
    mats = [{"name": m, "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1]}} for m in materials]
    if mats:
        mats[0]["pbrMetallicRoughness"]["baseColorTexture"] = {"index": 0}
    doc = {
        "asset": {"version": "2.0", "generator": "test"},
        "scene": 0,
        "scenes": [{"name": nodes[0], "nodes": [0]}],
        "nodes": out_nodes,
        "materials": mats,
        "meshes": meshes,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(blob)}],
        "images": [{"bufferView": image_view, "mimeType": "image/png", "name": "tiny"}],
        "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}],
        "textures": [{"sampler": 0, "source": 0}],
        "extensionsUsed": ["GODOT_single_root"],
    }
    js = json.dumps(doc).encode()
    js += b" " * ((4 - len(js) % 4) % 4)
    while len(blob) % 4:
        blob.append(0)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js + struct.pack("<II", len(blob), 0x004E4942) + bytes(blob)
    return struct.pack("<4sII", b"glTF", 2, 12 + len(body)) + body


def write(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


KIWI_TSCN = """[gd_scene load_steps=12 format=2]

[ext_resource path="res://Ego/Kiwi/Script/Kiwi.gd" type="Script" id=2]
[ext_resource path="res://Ego/Brakes/Brakes_Std_F.tscn" type="PackedScene" id=3]
[ext_resource path="res://Ego/Brakes/Brakes_Std_R.tscn" type="PackedScene" id=7]
[ext_resource path="res://Ego/Kiwi/Kiwi.glb" type="PackedScene" id=6]
[ext_resource path="res://Ego/Kiwi/Paint.material" type="Material" id=14]
[ext_resource path="res://Ego/Kiwi/Glass.tres" type="Material" id=16]
[ext_resource path="res://Ego/Kiwi/HoodAnimation.tres" type="Animation" id=25]
[ext_resource path="res://mobile/scripts/Marker.gd" type="Script" id=36]

[sub_resource type="Animation" id=8]
resource_name = "TrunkAnimation"
length = 1.2
tracks/0/type = "transform"
tracks/0/path = NodePath("Trunk_Spatial")
tracks/0/keys = PoolRealArray( 0, 1, 0, 1.4, 1.3, 0, 0, 0, 1, 1, 1, 1, 1.2, 1, 0, 1.4, 1.3, -0.5, 0, 0, 0.866, 1, 1, 1 )
tracks/1/type = "value"
tracks/1/path = NodePath("Trunk_Spatial/Strut:transform")
tracks/1/keys = {
"times": PoolRealArray( 0, 1.2 ),
"transitions": PoolRealArray( 1, 1 ),
"update": 0,
"values": [ Transform( 1, 0, 0, 0, 1, 0, 0, 0, 1, -0.5, 0.2, 0.5 ), Transform( 1, 0, 0, 0, 0.99, 0.13, 0, -0.13, 0.99, -0.5, 0.2, 0.5 ) ]
}

[sub_resource type="SpatialMaterial" id=9]
resource_name = "Interior"
albedo_color = Color( 0.1, 0.1, 0.1, 1 )
roughness = 0.9

[node name="ROOT" instance=ExtResource( 6 )]
script = ExtResource( 2 )
has_us_plate = true
body_path = NodePath("../ROOT/Static_Exterior")
plate_us_path = NodePath("Plate_US")
plate_eu_path = NodePath("Plate_EU")
drl_path = NodePath("../ROOT/DRL")
headlights_path = NodePath("../ROOT/Headlights_On")
brake_lights_center_path = NodePath("Trunk_Spatial/Brake_Lights_On")
turn_signal_l_path = NodePath("../ROOT/Left_Turn_On")
turn_signal_r_path = NodePath("../ROOT/Right_Turn_On")
charge_port_path = NodePath("Spatials/ChargePortMarker")
lf_wheel_path = NodePath("../ROOT/Wheel_LF_Spatial")
lr_wheel_path = NodePath("../ROOT/Wheel_RL_Spatial")
rf_wheel_path = NodePath("../ROOT/Wheel_RF_Spatial")
rr_wheel_path = NodePath("../ROOT/Wheel_RR_Spatial")
lf_brake_path = NodePath("../ROOT/Brake_LF_Spatial")
lr_brake_path = NodePath("../ROOT/Brake_RL_Spatial")
rf_brake_path = NodePath("../ROOT/Brake_RF_Spatial")
rr_brake_path = NodePath("../ROOT/Brake_RR_Spatial")
interior_rhd_path = NodePath("RHD")
interior_lhd_path = NodePath("LHD")
fascia_standard_path = NodePath("Fascia_Standard")
fascia_perf_path = NodePath("Fascia_Perf")
tesla_badge_path = NodePath("Hood_Spatial/Tesla_Badge")
hide_tesla_badge = true
brakes_standard_front_left = ExtResource( 3 )
brakes_standard_rear_left = ExtResource( 7 )
marker_locators_paths = [ NodePath("Hood_Spatial/Frunk_Marker"), NodePath("Lock_Marker") ]

[node name="Static_Exterior" parent="." index="0"]
material/0 = ExtResource( 14 )
material/1 = ExtResource( 16 )
material/2 = SubResource( 9 )

[node name="Wheel_LF_Spatial" parent="." index="1"]
transform = Transform( 0, 0, -1.05, 0, 1.05, 0, 1.05, 0, 0, -0.78, 0.35, -1.5 )

[node name="Hood_Spatial" parent="." index="2"]

[node name="Frunk_Marker" type="Spatial" parent="Hood_Spatial" index="0"]
transform = Transform( 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, -0.09, -1.05 )

[node name="Tesla_Badge" parent="Hood_Spatial" index="1"]
visible = false

[node name="Lock_Marker" type="Spatial" parent="." index="3"]
transform = Transform( 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 1.7, 0 )

[node name="Spatials" type="Spatial" parent="." index="4"]

[node name="FrunkMarker" type="Spatial" parent="Spatials" index="0"]
transform = Transform( 1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0.83, -1.75 )
script = ExtResource( 36 )
marker_name = "frunk"

[node name="ChargePortMarker" type="Spatial" parent="Spatials" index="1"]
transform = Transform( 1, 0, 0, 0, 1, 0, 0, 0, 1, -0.78, 1.02, 1.97 )
script = ExtResource( 36 )
marker_name = "chargePort"

[node name="Dashboard" type="Spatial" parent="Spatials" index="2"]
transform = Transform( 1, 0, 0, 0, 1, 0, 0, 0, 1, 0.89, 0.93, 0 )
script = ExtResource( 36 )
marker_name = "dashboard"

[node name="Plate_US" parent="." index="5"]
visible = false

[node name="HoodAnimation" type="AnimationPlayer" parent="." index="6"]
anims/HoodAnimation = ExtResource( 25 )

[node name="TrunkAnimation" type="AnimationPlayer" parent="." index="7"]
anims/TrunkAnimation = SubResource( 8 )

[node name="Dashboard" parent="." index="8"]
material/0 = SubResource( 9 )
"""

HOOD_ANIM = """[gd_resource type="Animation" format=2]

[resource]
resource_name = "HoodAnimation"
length = 1.25
tracks/0/type = "transform"
tracks/0/path = NodePath("Hood_Spatial")
tracks/0/keys = PoolRealArray( 0, 1, 0, 1.05, -1.15, 0, 0, 0, 1, 1, 1, 1, 1.25, 1, 0, 1.05, -1.15, 0.38, 0, 0, 0.92, 1, 1, 1 )
"""

PAINT_MATERIAL = """[gd_resource type="ShaderMaterial" load_steps=2 format=2]

[ext_resource path="res://shaders/opaque_skybox.shader" type="Shader" id=1]

[resource]
shader = ExtResource( 1 )
shader_param/albedo = Color( 0.2, 0.2, 0.2, 1 )
shader_param/roughness = 0.2
"""

GLASS_TRES = """[gd_resource type="SpatialMaterial" load_steps=2 format=2]

[ext_resource path="res://Ego/Kiwi/Textures/Glass_BC.png" type="Texture" id=1]

[resource]
resource_name = "Glass"
flags_transparent = true
albedo_color = Color( 0, 0, 0, 0.86 )
albedo_texture = ExtResource( 1 )
metallic = 1.0
roughness = 0.05
"""

BRAKES_TSCN = """[gd_scene load_steps=3 format=2]

[ext_resource path="res://Ego/Brakes/Objects/Caliper_Std_{S}.obj" type="ArrayMesh" id=1]
[ext_resource path="res://Ego/Brakes/Brakes_Std.tres" type="Material" id=5]

[node name="Spatial" type="Spatial"]

[node name="Caliper_Std_{S}" type="MeshInstance" parent="."]
mesh = ExtResource( 1 )
material/0 = ExtResource( 5 )
"""

BRAKES_TRES = """[gd_resource type="SpatialMaterial" load_steps=2 format=2]

[ext_resource path="res://Ego/Brakes/Textures/Brakes_Std_MRA.png" type="Texture" id=2]

[resource]
resource_name = "Brakes"
albedo_color = Color( 0.66, 0.66, 0.66, 1 )
metallic = 1.0
metallic_texture = ExtResource( 2 )
roughness_texture = ExtResource( 2 )
roughness_texture_channel = 1
"""

WHEEL_TSCN = """[gd_scene load_steps=3 format=2]

[ext_resource path="res://Ego/Wheels_Kiwi/Orbit/Orbit.tres" type="Material" id=1]
[ext_resource path="res://Ego/Wheels_Kiwi/Orbit/Orbit.glb" type="PackedScene" id=2]

[node name="Orbit" instance=ExtResource( 2 )]

[node name="Orbit" parent="." index="0"]
material/0 = ExtResource( 1 )
"""

WHEEL_TRES = """[gd_resource type="SpatialMaterial" format=2]

[resource]
resource_name = "Orbit"
albedo_color = Color( 0.3, 0.3, 0.3, 1 )
metallic = 0.8
"""

CABLE_TSCN = """[gd_scene load_steps=5 format=2]

[ext_resource path="res://mobile/geometry/Charging_Cable/Objects/Cable.obj" type="ArrayMesh" id=5]
[ext_resource path="res://mobile/geometry/Charging_Cable/Textures/Cable_BC.png" type="Texture" id=1]
[ext_resource path="res://mobile/materials/PowerflowSingle.shader" type="Shader" id=7]

[sub_resource type="ShaderMaterial" id=1]
shader = ExtResource( 7 )
shader_param/pulse_length = 1.5
shader_param/flow_state = 0
shader_param/texture_bc = ExtResource( 1 )

[node name="Spatial" type="Spatial"]

[node name="Charger_Cable" type="MeshInstance" parent="."]
mesh = ExtResource( 5 )
material/0 = SubResource( 1 )
"""

VEHICLE_OPTIONS_GD = """extends Node

const BASE_METALLIC = 0.3;
const BASE_ROUGHNESS = 0.04;

const ExteriorColorValue: Dictionary = {
	"SolidBlack": {"color": Color("#0e0e0e"), "metallic": 1.0, "roughness": BASE_ROUGHNESS},
	"PearlWhite": {"color": Color("#181818"), "metallic": 0.25, "roughness": 0.2},
}
const FALLBACK_EXTERIOR_COLOR = {"color": Color("#161616"), "metallic": 0.6, "roughness": BASE_ROUGHNESS}

enum WheelType{
	Apollo,
	Orbit_19 Orbit_20,
	Halo22,
}

const DefaultWheelForVehicleType = {
	"modelk": WheelType.Orbit_19,
}

const WheelTypeToPathMap: Dictionary = {
	WheelType.Apollo: NodePath("res://Ego/Wheels/Wheel_Apollo.tscn"),
	WheelType.Orbit_19: NodePath("res://Ego/Wheels_Kiwi/Orbit/Orbit.tscn"),
	WheelType.Orbit_20: NodePath("res://Ego/Wheels_Kiwi/Orbit20/Orbit20.tscn"),
}

const MobileWheelTypeEnumMap: Dictionary = {
	"Orbit19": WheelType.Orbit_19,
	"Orbit19Dark": WheelType.Orbit_19,
}

const ChargePortTypeToCableMap = {
	"CCS": NodePath("res://mobile/geometry/Charging_Cable/Charging_Cable_CCS2.tscn"),
}
"""

PRODUCT_MANAGER_GD = """extends Node

func get_vehicle_node_path(model_key: String, fascia_type: String, chassis_type: String, default_node_path: NodePath):
	match model_key:
		"modelk":
			match fascia_type:
				"baseKiwi", "performanceKiwi":
					return NodePath("res://Ego/Kiwi/Kiwi.tscn")
				_:
					return NodePath("res://Ego/Kiwi/Kiwi.tscn")
		"models":
			return NodePath("res://Ego/S/Model_S.tscn")
		_:
			return default_node_path
"""

MOBILE_ENV_TEST_GD = """extends Node

enum CameraPosition{
	PARKED, TOP_DOWN
}

const CameraSettings = {
	CameraPosition.PARKED: {"rot": Vector3(68.6, - 138, 0), "offset": Vector3( - 0.06, 6.7, 0)},
	CameraPosition.TOP_DOWN: {"rot": Vector3(0, 0, 0), "offset": Vector3(0, 10, 0)},
}
const EnvironmentSettings = {
	CameraPosition.PARKED: {"rot": Vector3(0, - 7, 83), "env_energy": 4, "amb_energy": 4},
	CameraPosition.TOP_DOWN: {"rot": Vector3( - 10, - 10, 0), "env_energy": 6, "amb_energy": 2.5},
}
"""

ENV_MANAGER_GD = """extends Node
var light_background_color: Color = Color("#F7F7F7")
var dark_background_color: Color = Color("#161718")
func setup(data):
	env_energy = data.get("env_energy", 3)
	amb_energy = data.get("amb_energy", 7)
"""

ENV_TRES = """[gd_resource type="Environment" load_steps=3 format=2]

[ext_resource path="res://shared_misc_textures/Studio.png" type="Texture" id=1]

[sub_resource type="PanoramaSky" id=1]
panorama = ExtResource( 1 )

[resource]
background_mode = 2
background_sky = SubResource( 1 )
ambient_light_energy = 2.5
"""

MOBILE_TSCN = """[gd_scene format=2]

[node name="Root" type="Spatial"]

[node name="Camera" type="Camera" parent="."]
fov = 40.0
"""

VEHICLE_MANAGER_GD = """extends Node
func on_flash_headlights(data: Dictionary):
	var flash_duration: float = data.get("flash_duration", 1.5)
	var flash_interval: float = data.get("flash_interval", 1)
"""


@pytest.fixture
def recovered(tmp_path: Path) -> Path:
    r = tmp_path / "recovered"
    write(r / "project.godot", '[rendering]\nquality/driver/driver_name="GLES2"\n')
    write(r / "Ego/Kiwi/Kiwi.tscn", KIWI_TSCN)
    write(r / "Ego/Kiwi/Script/Kiwi.gd", "extends Node\n")
    write(r / "Ego/Kiwi/HoodAnimation.tres", HOOD_ANIM)
    write(r / "Ego/Kiwi/Paint.material", PAINT_MATERIAL)
    write(r / "Ego/Kiwi/Glass.tres", GLASS_TRES)
    (r / "Ego/Kiwi/Textures").mkdir(parents=True)
    (r / "Ego/Kiwi/Textures/Glass_BC.png").write_bytes(TINY_PNG)
    (r / "Ego/Kiwi/Textures/Skins").mkdir()
    (r / "Ego/Kiwi/Textures/Skins/Wrap.png").write_bytes(TINY_PNG)
    (r / "Ego/Kiwi/Kiwi.glb").write_bytes(
        make_glb(
            [
                "Kiwi",
                "Static_Exterior",
                "DRL",
                "Headlights_On",
                "Left_Turn_On",
                "Right_Turn_On",
                "Wheel_LF_Spatial",
                "Wheel_RF_Spatial",
                "Wheel_RL_Spatial",
                "Wheel_RR_Spatial",
                "Brake_LF_Spatial",
                "Brake_RF_Spatial",
                "Brake_RL_Spatial",
                "Brake_RR_Spatial",
                "Hood_Spatial",
                "Trunk_Spatial",
                "Strut",
                "Brake_Lights_On",
                "Brake_Lights_Off",
                "RHD",
                "LHD",
                "Fascia_Standard",
                "Fascia_Perf",
                "Plate_EU",
                "Plate_US",
                "Tesla_Badge",
                "Dashboard",
            ],
            ["Paint", "Glass", "Interior"],
            prims={"Static_Exterior": 3},
        )
    )
    for side in ("F", "R"):
        write(r / f"Ego/Brakes/Brakes_Std_{side}.tscn", BRAKES_TSCN.replace("{S}", side))
        write(r / f"Ego/Brakes/Objects/Caliper_Std_{side}.obj", "o caliper\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    write(r / "Ego/Brakes/Brakes_Std.tres", BRAKES_TRES)
    (r / "Ego/Brakes/Textures").mkdir(parents=True)
    (r / "Ego/Brakes/Textures/Brakes_Std_MRA.png").write_bytes(TINY_PNG)
    write(r / "Ego/Wheels_Kiwi/Orbit/Orbit.tscn", WHEEL_TSCN)
    write(r / "Ego/Wheels_Kiwi/Orbit/Orbit.tres", WHEEL_TRES)
    (r / "Ego/Wheels_Kiwi/Orbit/Orbit.glb").write_bytes(make_glb(["Orbit", "Orbit"], ["Orbit"]))
    write(r / "mobile/geometry/Charging_Cable/Charging_Cable_CCS2.tscn", CABLE_TSCN)
    write(r / "mobile/geometry/Charging_Cable/Objects/Cable.obj", "o cable\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
    (r / "mobile/geometry/Charging_Cable/Textures").mkdir(parents=True)
    (r / "mobile/geometry/Charging_Cable/Textures/Cable_BC.png").write_bytes(TINY_PNG)
    write(r / "mobile/scripts/VehicleOptions.gd", VEHICLE_OPTIONS_GD)
    write(r / "mobile/scripts/data/ProductManager.gd", PRODUCT_MANAGER_GD)
    write(r / "mobile/scripts/MobileEnvTest.gd", MOBILE_ENV_TEST_GD)
    write(r / "mobile/scripts/EnvironmentManager.gd", ENV_MANAGER_GD)
    write(r / "mobile/scripts/VehicleManager.gd", VEHICLE_MANAGER_GD)
    write(r / "mobile/scripts/Marker.gd", "extends Spatial\nexport (String) var marker_name\n")
    write(r / "env/mobile.tres", ENV_TRES)
    write(r / "mobile.tscn", MOBILE_TSCN)
    (r / "shared_misc_textures").mkdir()
    (r / "shared_misc_textures/Studio.png").write_bytes(TINY_PNG)
    return r


@pytest.fixture
def rules_dir(tmp_path: Path) -> Path:
    d = tmp_path / "rules"
    d.mkdir()
    (d / "kiwi.yaml").write_text(
        "id: kiwi\nname: Kiwi test car\ncodename: Kiwi\nscene: Ego/Kiwi/Kiwi.tscn\naliases: [testcar]\n"
        "wheel_family: Ego/Wheels_Kiwi\ndefault_wheel: Orbit19\n"
    )
    return d


@pytest.fixture
def climate_recovered(recovered: Path) -> Path:
    r = recovered
    write(
        r / "mobile/materials/noiseTexture.tres",
        '[gd_resource type="NoiseTexture" load_steps=2 format=2]\n\n'
        '[sub_resource type="OpenSimplexNoise" id=1]\n'
        "octaves = 1\n"
        "period = 90.2\n\n"
        "[resource]\n"
        "seamless = true\n"
        "noise = SubResource( 1 )\n",
    )
    write(
        r / "mobile/materials/airflow_shader.tres",
        '[gd_resource type="VisualShader" load_steps=4 format=2]\n\n'
        '[sub_resource type="VisualShaderNodeVectorOp" id=4]\n'
        "default_input_values = [ 0, Vector3( 0, 0, 0 ), 1, Vector3( 1.5, 0.35, 1 ) ]\n"
        "operator = 2\n\n"
        '[sub_resource type="VisualShaderNodeScalarOp" id=7]\n'
        "default_input_values = [ 0, 0.0, 1, -0.8 ]\n"
        "operator = 2\n\n"
        "[resource]\n"
        'code = "shader_type spatial;\\nrender_mode blend_add, unshaded, shadows_disabled;\\n"\n',
    )
    write(
        r / "mobile/materials/airflow_above_shader.tres",
        '[gd_resource type="VisualShader" format=2]\n\n'
        "[resource]\n"
        'code = "shader_type spatial;\\nrender_mode blend_add, depth_test_disable, unshaded;\\n"\n',
    )
    write(
        r / "mobile/materials/airflow.material",
        '[gd_resource type="ShaderMaterial" load_steps=3 format=2]\n\n'
        '[ext_resource path="res://mobile/materials/airflow_shader.tres" type="Shader" id=1]\n'
        '[ext_resource path="res://mobile/materials/noiseTexture.tres" type="Texture" id=2]\n\n'
        "[resource]\n"
        "render_priority = -1\n"
        "shader = ExtResource( 1 )\n"
        "shader_param/color = Color( 1, 1, 1, 1 )\n"
        "shader_param/time = 3.0\n"
        "shader_param/Noise = ExtResource( 2 )\n",
    )
    write(
        r / "mobile/materials/defrost_front_shader.tres",
        '[gd_resource type="Shader" format=2]\n\n'
        "[resource]\n"
        'code = "shader_type spatial;\\nrender_mode unshaded, cull_disabled;\\n'
        'void fragment(){ float a = texture(u_noise,vec2(UV.x*0.2+time*0.5,UV.y)).r; }"\n',
    )
    write(
        r / "mobile/materials/defrost_front_above_shader.tres",
        '[gd_resource type="Shader" format=2]\n\n'
        "[resource]\n"
        'code = "shader_type spatial;\\nrender_mode unshaded,cull_disabled,depth_test_disable;\\n"\n',
    )
    write(
        r / "mobile/materials/defrost_front.material",
        '[gd_resource type="ShaderMaterial" load_steps=3 format=2]\n\n'
        '[ext_resource path="res://mobile/materials/defrost_front_shader.tres" type="Shader" id=1]\n'
        '[ext_resource path="res://mobile/materials/noiseTexture.tres" type="Texture" id=2]\n\n'
        "[resource]\n"
        "render_priority = 2\n"
        "shader = ExtResource( 1 )\n"
        "shader_param/time = 1.0\n"
        "shader_param/color = Color( 0.92941177, 0.30588236, 0.23137255, 1 )\n"
        "shader_param/u_noise = ExtResource( 2 )\n",
    )
    write(
        r / "mobile/materials/defrost_rear_shader.tres",
        '[gd_resource type="Shader" format=2]\n\n'
        "[resource]\n"
        'code = "shader_type spatial;\\nrender_mode unshaded;\\n"\n',
    )
    write(
        r / "mobile/materials/defrost_rear_above_shader.tres",
        '[gd_resource type="Shader" format=2]\n\n'
        "[resource]\n"
        'code = "shader_type spatial;\\nrender_mode unshaded, cull_disabled;\\n"\n',
    )
    write(
        r / "mobile/materials/defrost_rear.material",
        '[gd_resource type="ShaderMaterial" load_steps=2 format=2]\n\n'
        '[ext_resource path="res://mobile/materials/defrost_rear_shader.tres" type="Shader" id=1]\n\n'
        "[resource]\n"
        "render_priority = 2\n"
        "shader = ExtResource( 1 )\n"
        "shader_param/color = Color( 0.92941177, 0.30588236, 0.23137255, 1 )\n"
        "shader_param/amplitude = 1.0\n",
    )
    write(
        r / "mobile/scripts/Airflow.gd",
        "extends CSGMesh\nclass_name Airflow\nenum WaveType{COLD, HEAT}\n"
        'const defaultColors = {\n\tWaveType.COLD: Color("#FFFFFF"),\n\tWaveType.HEAT: Color("#EA4040")\n}\n'
        'const colorsWhenAbove = {\n\tWaveType.COLD: Color("#707070"),\n\tWaveType.HEAT: Color("#704040")\n}\n'
        "func _process(delta):\n\tvar time = fmod(shader_mat.get_shader_param(\"time\") + delta * 0.5, 10.0)\n",
    )
    write(
        r / "mobile/scripts/DefrostFront.gd",
        "extends MeshInstance\n"
        "func _process(delta):\n\tvar time = fmod(shader_mat.get_shader_param(\"time\") + delta * 0.5, 10.0)\n",
    )
    write(r / "mobile/scripts/DefrostRear.gd", "extends MeshInstance\n")
    write(
        r / "mobile/scripts/Vehicles/Vehicle.gd",
        "extends Spatial\n"
        "func set_fade_roof(fade: bool = true, animated: bool = true, duration: float = 0.75):\n\tpass\n",
    )
    write(
        r / "mobile/scripts/Vehicles/BaseKiwi.gd",
        'extends "res://mobile/scripts/Vehicles/Vehicle.gd"\n'
        'func get_roof_fade_resource_names():\n\treturn ["PaintFade", "Glass_Fade"]\n',
    )
    write(
        r / "Ego/Kiwi/Script/Kiwi.gd",
        'extends "res://mobile/scripts/Vehicles/BaseKiwi.gd"\n'
        'func get_roof_fade_resource_names():\n\treturn .get_roof_fade_resource_names() + ["GlassTopFade"]\n',
    )
    for part in ("Defrost_Front", "Defrost_Rear"):
        write(
            r / f"Ego/Kiwi/Objects/{part}.obj",
            "o defrost\nv 0 0 0\nv 1 0 0\nv 1 1 0\nv 0 1 0\nvt 0 0\nvt 1 0\nvt 1 1\nvt 0 1\nf 1/1 2/2 3/3 4/4\n",
        )
    kiwi_tscn = KIWI_TSCN.replace(
        '[ext_resource path="res://mobile/scripts/Marker.gd" type="Script" id=36]',
        '[ext_resource path="res://mobile/scripts/Marker.gd" type="Script" id=36]\n'
        '[ext_resource path="res://mobile/materials/airflow.material" type="Material" id=37]\n'
        '[ext_resource path="res://mobile/scripts/Airflow.gd" type="Script" id=38]\n'
        '[ext_resource path="res://Ego/Kiwi/Objects/Defrost_Front.obj" type="ArrayMesh" id=39]\n'
        '[ext_resource path="res://mobile/materials/defrost_front.material" type="Material" id=40]\n'
        '[ext_resource path="res://mobile/scripts/DefrostFront.gd" type="Script" id=41]\n'
        '[ext_resource path="res://Ego/Kiwi/Objects/Defrost_Rear.obj" type="ArrayMesh" id=42]\n'
        '[ext_resource path="res://mobile/materials/defrost_rear.material" type="Material" id=43]\n'
        '[ext_resource path="res://mobile/scripts/DefrostRear.gd" type="Script" id=44]',
    )
    kiwi_tscn = kiwi_tscn.replace(
        '[sub_resource type="SpatialMaterial" id=9]',
        '[sub_resource type="QuadMesh" id=10]\n\n'
        '[sub_resource type="PlaneMesh" id=11]\n'
        "material = ExtResource( 14 )\n"
        "size = Vector2( 2.5, 1.5 )\n\n"
        '[sub_resource type="SpatialMaterial" id=9]',
    )
    kiwi_tscn = kiwi_tscn.replace(
        "charge_port_path = NodePath(\"Spatials/ChargePortMarker\")",
        "charge_port_path = NodePath(\"Spatials/ChargePortMarker\")\n"
        "defrost_front_path = NodePath(\"Spatials/Defrost_Front\")\n"
        "defrost_rear_path = NodePath(\"Trunk_Spatial/Defrost_Rear\")",
    )
    kiwi_tscn += (
        '\n[node name="Airflow_left" type="CSGMesh" parent="Spatials" index="3"]\n'
        "transform = Transform( 0.5444, 0, 0, 0, -0.133, 0.9848, 0, -0.7544, -0.1736, -0.36, 1.12, -0.31 )\n"
        "visible = false\n"
        "mesh = SubResource( 10 )\n"
        "material = ExtResource( 37 )\n"
        "script = ExtResource( 38 )\n"
        '\n[node name="Airflow_right" type="CSGMesh" parent="Spatials" index="4"]\n'
        "transform = Transform( 0.5444, 0, 0, 0, -0.133, 0.9848, 0, -0.7544, -0.1736, 0.38, 1.12, -0.31 )\n"
        "visible = false\n"
        "mesh = SubResource( 10 )\n"
        "material = ExtResource( 37 )\n"
        "script = ExtResource( 38 )\n"
        '\n[node name="Defrost_Front" type="MeshInstance" parent="Spatials" index="5"]\n'
        "visible = false\n"
        "mesh = ExtResource( 39 )\n"
        "material/0 = ExtResource( 40 )\n"
        "script = ExtResource( 41 )\n"
        '\n[node name="Defrost_Rear" type="MeshInstance" parent="Trunk_Spatial" index="0"]\n'
        "visible = false\n"
        "mesh = ExtResource( 42 )\n"
        "material/0 = ExtResource( 43 )\n"
        "script = ExtResource( 44 )\n"
        '\n[node name="BeamGlow" type="MeshInstance" parent="Spatials" index="6"]\n'
        "mesh = SubResource( 11 )\n"
        "material/0 = null\n"
    )
    write(r / "Ego/Kiwi/Kiwi.tscn", kiwi_tscn)
    return r
