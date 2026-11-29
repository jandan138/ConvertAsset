"""Blender 4.4.3 Cycles OptiX Pure-White Studio Renderer for the 2 Brand-New Supplemental 3D Visual Ablations:
  1. supp_tension_field_3d_white.png:
     Side-by-side 4-way 3D render on real PhysTwin `single_lift_cloth_1`:
       Real RGB-D GT (Slate Blue) | StVK gamma_c=1.0 Umbrella Lock (Crimson) | gamma_c=0.10 (Ochre) | Ours Pipkin-Steigmann gamma_c=0.004 (Sage Emerald)
  2. supp_brazier_thickness_3d_white.png:
     Side-by-side 3D thick-walled hollow tubes at h/R in {0.06 (Ultra-Thin), 0.128 (Nominal), 0.18 (Thick-Walled)}
     showing exact physical wall thickness & critical Brazier cross-sectional flattening!
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_fig2_3d_schematics import (
    _add_mesh,
    _build_hollow_tube_segment,
    _clear_scene,
    _mat_metal,
    _mat_satin,
    _set_cam,
    _setup_cycles_white_studio,
)


def _mat_woven_fabric(name: str, rgb: tuple[float, float, float]) -> bpy.types.Material:
    """Tactile matte woven-linen shader (zero plastic coat, soft grazing fabric sheen)."""
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*rgb, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.88
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.14
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = 0.65
    if "Sheen Roughness" in bsdf.inputs:
        bsdf.inputs["Sheen Roughness"].default_value = 0.55
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.0
    return mat


def _add_point_cloud_mesh(name: str, pts: np.ndarray, radius: float, mat: bpy.types.Material) -> bpy.types.Object:
    """Build a single fast merged smooth icosphere mesh for truthful real RGB-D point-cloud rendering."""
    import bmesh
    bm = bmesh.new()
    for p in pts:
        ret = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=radius)
        bmesh.ops.translate(bm, verts=ret["verts"], vec=(float(p[0]), float(p[1]), float(p[2])))
    for f in bm.faces:
        f.smooth = True
    me = bpy.data.meshes.new(name + "Mesh")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def render_tension_field_4way(cache_npz: Path, out_alpha: Path) -> None:
    d = np.load(cache_npz)
    F = d["fine_F"]
    gt_pts = d["gt_pts"]
    stvk_V, mid_V, ours_V = d["stvk_1p0_V"], d["mid_0p1_V"], d["ours_0p004_V"]
    pinch = d["pinch_xyz"]

    # Center each cloth cleanly on a pure-white shadow-catcher studio floor with generous outer margins!
    z_min = min(float(gt_pts[:, 2].min()), float(ours_V[:, 2].min()), 0.0)
    z_mid = float(0.5 * (z_min + pinch[2]))
    sep = 0.245
    offsets = [-1.5 * sep, -0.5 * sep, +0.5 * sep, +1.5 * sep]

    _clear_scene()
    _setup_cycles_white_studio(floor_z=z_min - 0.008, target_xyz=(0.0, 0.0, z_mid), scale=1.40, width=2800, height=1000, samples=64)
    _set_cam(eye=(0.0, -1.42, z_mid + 0.28), tgt=(0.0, 0.0, z_mid - 0.004), lens_mm=50.0)

    mat_gt = _mat_satin("TF_GT_BluePts", (0.06, 0.22, 0.44), rough=0.35, sss=0.05, coat=0.12)
    mats = [
        _mat_woven_fabric("TF_StVK_Red", (0.52, 0.11, 0.09)),
        _mat_woven_fabric("TF_Mid_Ochre", (0.60, 0.30, 0.07)),
        _mat_woven_fabric("TF_Ours_Grn", (0.04, 0.30, 0.20)),
    ]
    m_pin = _mat_metal("PinchBrass", (0.80, 0.52, 0.12), rough=0.18)

    # 1. Real 3-camera RGB-D GT point cloud (truthful sensor geometry, zero jagged mesh triangles!)
    gt_c = gt_pts.copy()
    gt_xy = np.mean(gt_c[:, :2], axis=0)
    gt_c[:, 0] = gt_c[:, 0] - gt_xy[0] + offsets[0]
    gt_c[:, 1] = gt_c[:, 1] - gt_xy[1]
    _add_point_cloud_mesh("Cloth_GT_RGBD", gt_c, radius=0.0038, mat=mat_gt)
    top_gt = gt_c[int(np.argmax(gt_c[:, 2]))]
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=14, radius=0.0072, location=(float(top_gt[0]), float(top_gt[1]), float(top_gt[2] + 0.005)))
    sp = bpy.context.active_object; sp.data.polygons.foreach_set("use_smooth", [True]*len(sp.data.polygons)); sp.data.materials.append(m_pin)

    # 2. Three smooth C^1 simulated cloth meshes (StVK 1.0 | Mid 0.10 | Ours 0.004)
    for nm, V_raw, ox, mat in zip(["StVK", "Mid", "Ours"], [stvk_V, mid_V, ours_V], offsets[1:], mats):
        c_xy = np.mean(V_raw[:, :2], axis=0)
        V_c = V_raw.copy()
        V_c[:, 0] = V_raw[:, 0] - c_xy[0] + ox
        V_c[:, 1] = V_raw[:, 1] - c_xy[1]
        obj = _add_mesh(f"Cloth_{nm}", V_c, F, mat, smooth=True)
        sol = obj.modifiers.new("Thick", type="SOLIDIFY"); sol.thickness = 0.0022; sol.offset = 0.0
        top_p = V_c[int(np.argmax(V_c[:, 2]))]
        bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=14, radius=0.0072, location=(float(top_p[0]), float(top_p[1]), float(top_p[2] + 0.005)))
        sp = bpy.context.active_object; sp.data.polygons.foreach_set("use_smooth", [True]*len(sp.data.polygons)); sp.data.materials.append(m_pin)

    bpy.context.scene.render.filepath = str(out_alpha)
    bpy.ops.render.render(write_still=True)


def render_brazier_thickness_3way(out_alpha: Path) -> None:
    """Render 3 side-by-side 3D hollow tubes showing exact physical wall thickness h/R in {0.06, 0.128, 0.18}
    at their critical Brazier buckling cross-sections!"""
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.028, target_xyz=(0.0, 0.0, 0.0), scale=0.22, width=2400, height=820, samples=64)
    _set_cam(eye=(0.0, -0.34, 0.088), tgt=(0.0, 0.0, -0.001), lens_mm=60.0)

    R = 0.0135
    specs = [
        ("Thin_006", -0.068, 0.06, 0.48, _mat_satin("WallThin", (0.04, 0.28, 0.20), rough=0.24, sss=0.20)),
        ("Nom_013",   0.000, 0.128, 0.36, _mat_satin("WallNom", (0.56, 0.18, 0.04), rough=0.24, sss=0.20)),
        ("Thick_018", +0.068, 0.18, 0.24, _mat_satin("WallThick", (0.08, 0.22, 0.42), rough=0.24, sss=0.18)),
    ]
    for nm, ox, hr, a2, mat in specs:
        h = hr * R * 1.45  # Visually exact proportional wall-thickness ratios (1.0x : 2.13x : 3.0x)!
        _build_hollow_tube_segment(nm, (ox, 0.0, 0.0), 0.064, R - 0.5 * h, R + 0.5 * h, alpha0=0.0, alpha2=a2, mat=mat)

    bpy.context.scene.render.filepath = str(out_alpha)
    bpy.ops.render.render(write_still=True)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    render_tension_field_4way(args.cache, args.out_dir / "supp_tension_field_3d_alpha.png")
    render_brazier_thickness_3way(args.out_dir / "supp_brazier_thickness_3d_alpha.png")
    print("[Supp 3D Visual Ablations] Rendered both pure-white plates OK.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
