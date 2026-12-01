"""Render True 3-Crossing Self-Contact Hollow-Tube Overhand Knot in Blender 4.4.3 Cycles OptiX (ACM TOG White Studio)."""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys
import time

import bpy
from mathutils import Vector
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


def render_animation_reel(
    out_dir: Path,
    anim_dir: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    samples: int = 28,
) -> None:
    """Render all 56 frames of Hero 3 True 3-Crossing Overhand Knot in pure-white ACM TOG Cycles OptiX studio."""
    t0 = time.perf_counter()
    anim_dir.mkdir(parents=True, exist_ok=True)
    for fp in anim_dir.glob("frame_*.png"):
        fp.unlink()

    data = np.load(out_dir / "phase17_true_overhand_knot.npz")
    V_all = data["V"].astype(np.float64)
    F = data["F"]
    ov_all = data["ov"].astype(np.float64)
    n_frames = len(V_all)
    n_out = V_all.shape[1] // 2
    n_rings = n_out // 32

    # Compute smooth per-frame knot-core centroid so the 3-crossing core stays gracefully centered as tails pull out!
    raw_c = np.zeros((n_frames, 3), dtype=np.float64)
    for fi in range(n_frames):
        rc = V_all[fi, :n_out].reshape(n_rings, 32, 3).mean(axis=1)
        raw_c[fi] = rc[int(0.28 * n_rings) : int(0.72 * n_rings)].mean(axis=0)
    # 7-frame Gaussian kernel smoothing on centroid to eliminate any step jitter
    ks = np.arange(-4, 5, dtype=np.float64)
    kw = np.exp(-0.5 * (ks / 1.8) ** 2)
    kw /= kw.sum()
    smooth_c = np.zeros_like(raw_c)
    for d in range(3):
        pad = np.pad(raw_c[:, d], (4, 4), mode="edge")
        smooth_c[:, d] = np.convolve(pad, kw, mode="valid")

    V_centered_all = V_all - smooth_c[:, None, :]
    floor_z = float(np.min(V_centered_all[:, :, 2])) - 0.004

    _clear_scene()
    _setup_cycles_optix(width=width, height=height, samples=samples, transparent_bg=True)
    _setup_white_tog_studio(floor_z=floor_z, target_xyz=(0.0, 0.0, 0.0), scale=0.48, transparent_bg=True)
    _setup_camera((0.0, -0.065, 0.240), (0.0, 0.004, 0.0), lens_mm=56.0)
    cam = bpy.context.scene.camera

    mat_tube = _make_satin_silicone_material(
        "OverhandKnotSiliconeAnim",
        (0.14, 0.36, 0.58),
        use_strain_vc=True,
        roughness=0.22,
        sss=0.16,
    )
    obj = _create_mesh_object("OverhandKnotTubeAnim", V_centered_all[0], F, mat_tube, smooth=True, subsurf_levels=1)

    for fi in range(n_frames):
        u = fi / max(n_frames - 1, 1)
        # Smooth easing push-in + gentle 14-deg studio orbital glide (matching hero1/hero2/hero5/hero6 cinematography!)
        e = 0.5 - 0.5 * math.cos(math.pi * u)
        orb = math.radians(-7.0 + 14.0 * e)
        rad_y = 0.072 + 0.002 * e
        cam_z = 0.345 - 0.140 * e
        ex = rad_y * math.sin(orb) - 0.004 * e
        ey = -rad_y * math.cos(orb)
        tgt = Vector((-0.004 * e, 0.004 * (1.0 - e), 0.0))
        cam.location = (ex, ey, cam_z)
        cam.rotation_euler = (tgt - Vector((ex, ey, cam_z))).to_track_quat("-Z", "Y").to_euler()

        _update_mesh_vertices(
            obj,
            V_centered_all[fi],
            strain_vals=ov_all[fi],
            strain_max=0.62,
            base_rgb=(0.14, 0.36, 0.58),
            peak_rgb=(0.86, 0.24, 0.08),
        )
        bpy.context.scene.render.filepath = str(anim_dir / f"frame_{fi:04d}.png")
        bpy.ops.render.render(write_still=True)

    print(f"[Hero 3 Overhand Knot Anim] Rendered {n_frames} 1080p RGBA frames -> {anim_dir} in {time.perf_counter() - t0:.1f}s", flush=True)


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--anim-dir", type=Path, default=None)
    parser.add_argument("--samples", type=int, default=28)
    args = parser.parse_args(argv)

    out_dir = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase17_rigor")
    if args.anim_dir is not None:
        render_animation_reel(out_dir, args.anim_dir, samples=args.samples)
        return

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
