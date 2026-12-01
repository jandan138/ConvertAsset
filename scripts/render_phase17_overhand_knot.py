"""Render True 3-Crossing Self-Contact Hollow-Tube Overhand Knot in Blender 4.4.3 Cycles OptiX (ACM TOG White Studio)."""

from __future__ import annotations

import math
from pathlib import Path
import sys

import bpy
import numpy as np

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "blender_tog_white_studio",
    r"I:\cpfs\shared\simulation\zhuzihou\dev\ConvertAsset\convert_asset\hermitetwin_uni\blender_tog_white_studio.py",
)
assert _spec is not None and _spec.loader is not None
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)
_clear_scene = _mod._clear_scene
_create_mesh_object = _mod._create_mesh_object
_make_satin_silicone_material = _mod._make_satin_silicone_material
_setup_camera = _mod._setup_camera
_setup_cycles_optix = _mod._setup_cycles_optix
_setup_white_tog_studio = _mod._setup_white_tog_studio
_update_mesh_vertices = _mod._update_mesh_vertices


def main() -> None:
    out_dir = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase17_rigor")
    npz_path = out_dir / "phase17_true_overhand_knot.npz"
    data = np.load(npz_path)
    V_all = data["V"]
    F = data["F"]
    ov_all = data["ov"]

    # Center Frame 55 tightened knot core around origin for a razor-sharp macro product shot!
    V_fin = V_all[-1].astype(np.float64)
    ov_fin = ov_all[-1].astype(np.float64)
    # Find centroid of the high-ovalization knot core (middle 50% of vertices)
    n_out = len(V_fin) // 2
    n_rings = n_out // 32
    ring_c = V_fin[:n_out].reshape(n_rings, 32, 3).mean(axis=1)
    core_c = ring_c[int(0.28 * n_rings) : int(0.72 * n_rings)].mean(axis=0)
    V_centered = V_fin - core_c[None, :]
    # Slight upward tilt so all 3 alternating crossings (Over-Under-Over) AND hollow bore cross-section flattening read unmistakably!
    floor_z = float(np.min(V_centered[:, 2])) - 0.004

    _clear_scene()
    _setup_cycles_optix(width=2000, height=1300, samples=64, transparent_bg=True)
    _setup_white_tog_studio(floor_z=floor_z, target_xyz=(0.0, 0.0, 0.0), scale=0.45, transparent_bg=True)

    # Front-3/4 macro camera pulled back cleanly so ALL 3 tightened Over-Under-Over crossings sit dead-center!
    cam_eye = (-0.004, -0.068, 0.195)
    cam_tgt = (-0.008, 0.002, 0.000)
    _setup_camera(cam_eye, cam_tgt, lens_mm=56.0)

    mat_tube = _make_satin_silicone_material(
        "OverhandKnotSilicone",
        (0.14, 0.34, 0.56),
        use_strain_vc=True,
        roughness=0.22,
        sss=0.16,
    )
    obj = _create_mesh_object("OverhandKnotTube", V_centered, F, mat_tube, smooth=True, subsurf_levels=1)
    _update_mesh_vertices(
        obj,
        V_centered,
        strain_vals=ov_fin,
        strain_max=0.62,
        base_rgb=(0.14, 0.36, 0.58),   # calm academic steel-teal on undeformed tails
        peak_rgb=(0.86, 0.24, 0.08),   # crisp terracotta-vermilion on 65.8% Brazier pinch crossings!
    )

    out_png = out_dir / "hero_overhand_knot_tight_tog_alpha.png"
    bpy.context.scene.render.filepath = str(out_png)
    bpy.ops.render.render(write_still=True)

    # Also render Frame 0 (open 3-crossing loose knot) with identical camera for optional inset / visual proof!
    V_init = V_all[0].astype(np.float64)
    ov_init = ov_all[0].astype(np.float64)
    rc0 = V_init[:n_out].reshape(n_rings, 32, 3).mean(axis=1)
    c0 = rc0[int(0.28 * n_rings) : int(0.72 * n_rings)].mean(axis=0)
    V0_c = V_init - c0[None, :]
    _update_mesh_vertices(
        obj,
        V0_c,
        strain_vals=ov_init,
        strain_max=0.62,
        base_rgb=(0.14, 0.36, 0.58),
        peak_rgb=(0.86, 0.24, 0.08),
    )
    _setup_camera((0.005, -0.045, 0.235), (0.0, 0.012, 0.0), lens_mm=58.0)
    out_png0 = out_dir / "hero_overhand_knot_open_tog_alpha.png"
    bpy.context.scene.render.filepath = str(out_png0)
    bpy.ops.render.render(write_still=True)
    print(f"Rendered -> {out_png} & {out_png0}")


if __name__ == "__main__":
    main()
