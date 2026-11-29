"""Blender 4.4.3 Cycles OptiX 3D Animated Method Walkthrough Reels & Dynamic Macro Cut-Ins
for the Cinema-Grade 4-Minute ACM TOG Supplementary Video.

Renders 3 brand-new animated pure-white (#FFFFFF Shadow Catcher) 1080p 3D method reels:
  1. method_1_tube_modes (60 frames): Live 3D hollow cylinder -> hoop alpha_0 expansion (+3D crimson arrows)
     -> Brazier quadrupole ovalization (+3D emerald pinch arrows) with sculptural studio camera glide.
  2. method_2_barb_cutaway (60 frames): Live 180-deg longitudinal 3D cutaway of terracotta silicone hose sliding
     coaxially onto crystal borosilicate 3-olive glass barb as translucent emerald IPC clearance d(V)>0 glows!
  3. method_3_aniso_3dgs (60 frames): Live 3D tube bending & Brazier-flattening from straight to 52% kink while
     15 glossy emerald anisotropic 3DGS ellipsoids deform tangentially vs 3 crimson isotropic spheres bloating!
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
import numpy as np

# Reuse exact studio lighting, materials, and geometry helpers from render_fig2_3d_schematics!
sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_fig2_3d_schematics import (
    _add_3d_arrow,
    _add_mesh,
    _clear_scene,
    _mat_glass,
    _mat_metal,
    _mat_satin,
    _mat_translucent_splat,
    _set_cam,
    _setup_cycles_white_studio,
)


def _update_obj_verts(obj: bpy.types.Object, V: np.ndarray) -> None:
    obj.data.vertices.foreach_set("co", np.asarray(V, dtype=np.float32).ravel())
    obj.data.update()


def _hollow_tube_verts(length: float, r_in: float, r_out: float, alpha0: float, alpha2: float, n_s: int = 24, n_phi: int = 64) -> np.ndarray:
    ys = np.linspace(-length * 0.5, length * 0.5, n_s)
    phis = np.linspace(0.0, 2.0 * math.pi, n_phi, endpoint=False)
    V = []
    for layer_r in (r_out, r_in):
        for si, y in enumerate(ys):
            t_r = 0.72 + 0.28 * (si / max(n_s - 1, 1))
            a0, a2 = alpha0 * t_r, alpha2 * t_r
            for phi in phis:
                er_x, er_z = math.cos(phi), math.sin(phi)
                ep_x, ep_z = -math.sin(phi), math.cos(phi)
                rf = 1.0 + a0 + a2 * math.cos(2.0 * phi)
                tf = -0.5 * a2 * math.sin(2.0 * phi)
                V.append((layer_r * (rf * er_x + tf * ep_x), y, layer_r * (rf * er_z + tf * ep_z)))
    return np.asarray(V, dtype=np.float64)


def _hollow_tube_faces(n_s: int = 24, n_phi: int = 64) -> list[tuple[int, int, int, int]]:
    off = n_s * n_phi
    F = []
    for si in range(n_s - 1):
        for pi in range(n_phi):
            pn = (pi + 1) % n_phi
            a, b, c, d = si * n_phi + pi, si * n_phi + pn, (si + 1) * n_phi + pn, (si + 1) * n_phi + pi
            F.append((a, b, c, d))
            F.append((off + a, off + d, off + c, off + b))
    for pi in range(n_phi):
        pn = (pi + 1) % n_phi
        F.append((pi, off + pi, off + pn, pn))
        b0 = (n_s - 1) * n_phi
        F.append((b0 + pi, b0 + pn, off + b0 + pn, off + b0 + pi))
    return F


def render_method_1_tube_modes_anim(out_dir: Path, n_frames: int = 60, samples: int = 28) -> None:
    """Animate 3D hollow cylinder morphing smoothly: Rest -> Hoop alpha_0 expansion -> Brazier alpha_2 kink!"""
    fdir = out_dir / "method_1_tube_modes_frames"
    fdir.mkdir(parents=True, exist_ok=True)
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.036, target_xyz=(0.0, 0.0, 0.0), scale=0.22, width=1920, height=1080, samples=samples)
    _set_cam(eye=(0.0, -0.22, 0.055), tgt=(0.0, 0.0, 0.0), lens_mm=58.0)
    cam = bpy.context.scene.camera

    m_tube = _mat_satin("AnimTubeMat", (0.28, 0.34, 0.42), rough=0.25, sss=0.20, coat=0.30)
    bsdf = m_tube.node_tree.nodes.get("Principled BSDF")
    m_arr_r = _mat_metal("AnimArrRed", (0.65, 0.08, 0.04), rough=0.22)
    m_arr_g = _mat_metal("AnimArrGrn", (0.04, 0.34, 0.20), rough=0.22)

    F = _hollow_tube_faces(24, 64)
    obj = _add_mesh("AnimTube", _hollow_tube_verts(0.068, 0.0115, 0.0155, 0.0, 0.0), F, m_tube, smooth=True)

    # Create animated radial hoop arrows & vertical Brazier pinch arrows (scaled smoothly during their active phases!)
    hoop_arrows = []
    for ang in (0.0, math.pi * 0.5, math.pi, math.pi * 1.5):
        p0 = np.array([0.013 * math.cos(ang), -0.036, 0.013 * math.sin(ang)])
        p1 = np.array([0.029 * math.cos(ang), -0.036, 0.029 * math.sin(ang)])
        _add_3d_arrow(p0, p1, 0.0012, m_arr_r, f"HA_{ang:.1f}")
        hoop_arrows.extend([bpy.data.objects[f"HA_{ang:.1f}_S"], bpy.data.objects[f"HA_{ang:.1f}_H"]])

    pinch_arrows = []
    _add_3d_arrow(np.array([0.0, -0.036, +0.028]), np.array([0.0, -0.036, +0.012]), 0.0012, m_arr_g, "PA_T")
    _add_3d_arrow(np.array([0.0, -0.036, -0.028]), np.array([0.0, -0.036, -0.012]), 0.0012, m_arr_g, "PA_B")
    for nm in ("PA_T_S", "PA_T_H", "PA_B_S", "PA_B_H"):
        pinch_arrows.append(bpy.data.objects[nm])

    c_rest = np.array([0.28, 0.34, 0.42])
    c_hoop = np.array([0.56, 0.14, 0.06])
    c_oval = np.array([0.03, 0.26, 0.17])

    for fi in range(n_frames):
        u = fi / max(n_frames - 1, 1)
        # Gentle 3/4 sculptural orbit (-16 deg -> +16 deg)
        orb = math.radians(-16.0 + 32.0 * u)
        ex, ey = 0.215 * math.sin(orb), -0.215 * math.cos(orb)
        cam.location = (ex, ey, 0.056)
        cam.rotation_euler = (Vector((0.0, 0.0, 0.0)) - Vector((ex, ey, 0.056))).to_track_quat("-Z", "Y").to_euler()

        # Phase 1 (0.05..0.48): smooth bell hoop expansion; Phase 2 (0.52..0.95): smooth Brazier ovalization!
        w_hoop = math.sin(math.pi * np.clip((u - 0.04) / 0.44, 0.0, 1.0)) ** 1.4
        w_oval = math.sin(math.pi * np.clip((u - 0.50) / 0.46, 0.0, 1.0)) ** 1.4
        a0 = 0.44 * w_hoop
        a2 = 0.48 * w_oval
        _update_obj_verts(obj, _hollow_tube_verts(0.068, 0.0115, 0.0155, a0, a2))

        col = (1.0 - max(w_hoop, w_oval)) * c_rest + w_hoop * c_hoop + w_oval * c_oval
        bsdf.inputs["Base Color"].default_value = (float(col[0]), float(col[1]), float(col[2]), 1.0)

        for ob in hoop_arrows:
            ob.hide_render = (w_hoop < 0.08)
        for ob in pinch_arrows:
            ob.hide_render = (w_oval < 0.08)

        bpy.context.scene.render.filepath = str(fdir / f"frame_{fi:04d}.png")
        bpy.ops.render.render(write_still=True)


def render_method_2_barb_cutaway_anim(out_dir: Path, n_frames: int = 60, samples: int = 28) -> None:
    """Animate 180-deg 3D longitudinal cutaway of terracotta hose sliding smoothly onto crystal 3-olive glass barb!"""
    fdir = out_dir / "method_2_barb_cutaway_frames"
    fdir.mkdir(parents=True, exist_ok=True)
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.015, target_xyz=(0.028, 0.0, 0.0), scale=0.14, width=1920, height=1080, samples=samples, glass_flags=True)
    _set_cam(eye=(0.028, -0.105, 0.025), tgt=(0.028, 0.0, 0.0), lens_mm=60.0)
    cam = bpy.context.scene.camera

    xs = np.linspace(0.0, 0.046, 96)
    r_barb = (
        0.0036
        + 0.00175 * np.exp(-((xs - 0.010) / 0.0029) ** 2)
        + 0.00175 * np.exp(-((xs - 0.020) / 0.0029) ** 2)
        + 0.00175 * np.exp(-((xs - 0.030) / 0.0029) ** 2)
    )
    r_barb = np.where(xs > 0.036, r_barb * np.clip(1.0 - 52.0 * (xs - 0.036), 0.42, 1.0), r_barb)

    def _rev_verts(x_arr, r_in_arr, r_out_arr, p0, p1, n_phi):
        phis = np.linspace(p0, p1, n_phi)
        V = []
        for r_arr in (r_out_arr, r_in_arr):
            for xi in range(len(x_arr)):
                for phi in phis:
                    V.append((float(x_arr[xi]), float(r_arr[xi] * math.cos(phi)), float(r_arr[xi] * math.sin(phi))))
        return np.asarray(V, dtype=np.float64)

    def _rev_faces(nx, n_phi):
        off = nx * n_phi
        F = []
        for xi in range(nx - 1):
            for pi in range(n_phi - 1):
                a, b, c, d = xi * n_phi + pi, xi * n_phi + pi + 1, (xi + 1) * n_phi + pi + 1, (xi + 1) * n_phi + pi
                F.append((a, b, c, d))
                F.append((off + a, off + d, off + c, off + b))
        for xi in range(nx - 1):
            a0, b0 = xi * n_phi, (xi + 1) * n_phi
            F.append((a0, b0, off + b0, off + a0))
            a1, b1 = xi * n_phi + (n_phi - 1), (xi + 1) * n_phi + (n_phi - 1)
            F.append((a1, off + a1, off + b1, b1))
        for pi in range(n_phi - 1):
            F.append((pi, off + pi, off + pi + 1, pi + 1))
            e0 = (nx - 1) * n_phi
            F.append((e0 + pi, e0 + pi + 1, off + e0 + pi + 1, off + e0 + pi))
        return F

    m_glass = _mat_glass("AnimCutGlass", (0.91, 0.96, 1.0), rough=0.025, trans=0.94)
    m_hose = _mat_satin("AnimCutHose", (0.58, 0.16, 0.03), rough=0.22, sss=0.24, coat=0.35)
    m_gap = _mat_translucent_splat("AnimCutGap", (0.04, 0.48, 0.30), alpha=0.68)

    _add_mesh("AnimBarb", _rev_verts(xs, np.full_like(xs, 0.0017), r_barb, -math.pi, math.pi, 52), _rev_faces(len(xs), 52), m_glass, smooth=True)
    nx_h, np_h = 96, 40
    xh0 = np.linspace(0.044, 0.095, nx_h)
    obj_h = _add_mesh("AnimHose", _rev_verts(xh0, np.full_like(xh0, 0.0034), np.full_like(xh0, 0.0051), -math.pi * 0.52, math.pi * 0.52, np_h), _rev_faces(nx_h, np_h), m_hose, smooth=True)
    nx_g, np_g = 64, 32
    xg0 = np.linspace(0.006, 0.036, nx_g)
    obj_g = _add_mesh("AnimGap", _rev_verts(xg0, np.full_like(xg0, 0.0034), np.full_like(xg0, 0.0039), -math.pi * 0.52, math.pi * 0.52, np_g), _rev_faces(nx_g, np_g), m_gap, smooth=True)

    gap = 0.00072
    for fi in range(n_frames):
        u = fi / max(n_frames - 1, 1)
        # Smooth S-curve coaxial insertion from x_lead = 0.044 -> 0.005 (seated over all 3 olives!)
        t_in = 0.5 - 0.5 * math.cos(math.pi * min(1.0, u / 0.82))
        x_lead = 0.044 - 0.039 * t_in
        xh = np.linspace(x_lead, x_lead + 0.052, nx_h)
        r_b_at_h = np.interp(xh, xs, r_barb, right=0.0020)
        # Smooth elastic hoop swelling strictly where hose overlaps barb!
        r_h_in = np.maximum(0.0034, r_b_at_h + gap)
        # Smooth transition downstream of barb tip (x > 0.037)
        past = xh > 0.037
        if np.any(past):
            r_tip = float(np.interp(0.037, xs, r_barb)) + gap
            r_h_in = np.where(past, 0.0034 + max(0.0, r_tip - 0.0034) * np.exp(-((xh - 0.037) / 0.0042) ** 2), r_h_in)
        _update_obj_verts(obj_h, _rev_verts(xh, r_h_in, r_h_in + 0.00175, -math.pi * 0.52, math.pi * 0.52, np_h))

        # Glowing emerald IPC clearance ribbon strictly spans the currently seated zone [x_lead, 0.0365]
        x_g0 = max(x_lead + 0.0006, 0.0055)
        x_g1 = 0.0365
        if x_g1 - x_g0 > 0.0025:
            obj_g.hide_render = False
            xg = np.linspace(x_g0, x_g1, nx_g)
            rgi = np.interp(xg, xs, r_barb) + 0.00012
            _update_obj_verts(obj_g, _rev_verts(xg, rgi, rgi + (gap - 0.00022), -math.pi * 0.52, math.pi * 0.52, np_g))
        else:
            obj_g.hide_render = True

        # Subtle subtle cinematic dolly-orbit
        orb = math.radians(-8.0 + 16.0 * u)
        ex = 0.028 + 0.105 * math.sin(orb)
        ey = -0.105 * math.cos(orb)
        cam.location = (ex, ey, 0.025)
        cam.rotation_euler = (Vector((0.028, 0.0, 0.0)) - Vector((ex, ey, 0.025))).to_track_quat("-Z", "Y").to_euler()

        bpy.context.scene.render.filepath = str(fdir / f"frame_{fi:04d}.png")
        bpy.ops.render.render(write_still=True)


def render_method_3_aniso_3dgs_anim(out_dir: Path, n_frames: int = 60, samples: int = 28) -> None:
    """Animate 3D tube bending & Brazier-flattening while emerald anisotropic 3DGS ellipsoids deform tangentially
    and 3 crimson isotropic spherical splats visibly bloat outside the flattened kink silhouette!"""
    fdir = out_dir / "method_3_aniso_3dgs_frames"
    fdir.mkdir(parents=True, exist_ok=True)
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.026, target_xyz=(0.0, 0.0, 0.015), scale=0.26, width=1920, height=1080, samples=samples)
    _set_cam(eye=(0.0, -0.190, 0.068), tgt=(0.0, 0.0, 0.014), lens_mm=58.0)
    cam = bpy.context.scene.camera

    ns, np_phi = 56, 48
    ss = np.linspace(-1.0, 1.0, ns)
    phis = np.linspace(0.0, 2.0 * math.pi, np_phi, endpoint=False)
    r0 = 0.0115

    def _cl(s: float, bend_amp: float, ov_amp: float):
        x = 0.062 * s
        z = bend_amp * math.cos(1.38 * s)
        dx = 0.062
        dz = -bend_amp * 1.38 * math.sin(1.38 * s)
        t = np.array([dx, 0.0, dz]); t = t / np.linalg.norm(t)
        d1 = np.array([0.0, 1.0, 0.0])
        d2 = np.cross(t, d1); d2 = d2 / np.linalg.norm(d2)
        if d2[2] < 0:
            d2 = -d2
        ov = ov_amp * math.exp(-((s / 0.46) ** 2))
        return np.array([x, 0.0, z]), t, d1, d2, ov

    def _tube_v(bend_amp: float, ov_amp: float) -> np.ndarray:
        Vl = []
        for s in ss:
            p, t, d1, d2, ov = _cl(float(s), bend_amp, ov_amp)
            for phi in phis:
                Vl.append(p + r0 * (1.0 + ov) * math.cos(phi) * d1 + r0 * (1.0 - ov) * math.sin(phi) * d2)
        return np.asarray(Vl, dtype=np.float64)

    F = [(si * np_phi + pi, si * np_phi + (pi + 1) % np_phi, (si + 1) * np_phi + (pi + 1) % np_phi, (si + 1) * np_phi + pi) for si in range(ns - 1) for pi in range(np_phi)]
    m_tube = _mat_satin("Anim3DGSTube", (0.24, 0.30, 0.38), rough=0.30, sss=0.12, coat=0.25)
    m_aniso = _mat_translucent_splat("AnimAniso", (0.04, 0.46, 0.28), alpha=0.62)
    m_iso = _mat_translucent_splat("AnimIso", (0.72, 0.08, 0.05), alpha=0.44)
    obj_t = _add_mesh("AnimCurvedTube", _tube_v(0.0, 0.0), F, m_tube, smooth=True)

    # Pre-create anisotropic ellipsoid objects & 3 crimson isotropic sphere objects
    aniso_specs = []
    aniso_objs = []
    for s_val in np.linspace(-0.78, 0.78, 9):
        for phi_k in (math.pi * 0.50, math.pi * 0.72, math.pi * 0.28):
            if abs(phi_k - math.pi * 0.50) > 0.05 and abs(s_val) > 0.55:
                continue
            bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=14, radius=1.0, location=(0.0, 0.0, 0.0))
            el = bpy.context.active_object
            el.data.polygons.foreach_set("use_smooth", [True] * len(el.data.polygons))
            el.data.materials.append(m_aniso)
            aniso_specs.append((float(s_val), float(phi_k)))
            aniso_objs.append(el)

    iso_s = [-0.16, 0.0, +0.16]
    iso_objs = []
    for _ in iso_s:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=18, radius=0.0074, location=(0.0, 0.0, 0.0))
        sp = bpy.context.active_object
        sp.data.polygons.foreach_set("use_smooth", [True] * len(sp.data.polygons))
        sp.data.materials.append(m_iso)
        iso_objs.append(sp)

    for fi in range(n_frames):
        u = fi / max(n_frames - 1, 1)
        # Bend & flatten smoothly (0 -> peak at u=0.72 -> slight settle)
        w = 0.5 - 0.5 * math.cos(math.pi * min(1.0, u / 0.78))
        b_amp = 0.003 + 0.024 * w
        o_amp = 0.02 + 0.48 * (w ** 1.3)
        _update_obj_verts(obj_t, _tube_v(b_amp, o_amp))

        for el, (sv, pk) in zip(aniso_objs, aniso_specs):
            p, t, d1, d2, ov = _cl(sv, b_amp, o_amp)
            pos = p + r0 * (1.0 + ov) * math.cos(pk) * d1 + r0 * (1.0 - ov) * math.sin(pk) * d2
            c_t = -r0 * (1.0 + ov) * math.sin(pk) * d1 + r0 * (1.0 - ov) * math.cos(pk) * d2
            c_t = c_t / np.linalg.norm(c_t)
            n_out = np.cross(t, c_t)
            if np.dot(n_out, pos - p) < 0:
                n_out = -n_out
            n_out = n_out / np.linalg.norm(n_out)
            Rm = Matrix(((float(t[0]), float(c_t[0]), float(n_out[0]), 0.0), (float(t[1]), float(c_t[1]), float(n_out[1]), 0.0), (float(t[2]), float(c_t[2]), float(n_out[2]), 0.0), (0.0, 0.0, 0.0, 1.0)))
            el.location = tuple((pos + n_out * 0.0005).tolist())
            el.rotation_euler = Rm.to_euler()
            el.scale = (0.0080, 0.0054 * (1.0 + 0.55 * ov), 0.0017 * (1.0 - 0.35 * ov))

        for sp, sv in zip(iso_objs, iso_s):
            p, t, d1, d2, ov = _cl(sv, b_amp, o_amp)
            pos = p + r0 * (1.0 - ov) * d2 + np.array([0.0, -0.001, 0.0015])
            sp.location = tuple(pos.tolist())

        orb = math.radians(-10.0 + 20.0 * u)
        ex, ey = 0.190 * math.sin(orb), -0.190 * math.cos(orb)
        cam.location = (ex, ey, 0.068)
        cam.rotation_euler = (Vector((0.0, 0.0, 0.014)) - Vector((ex, ey, 0.068))).to_track_quat("-Z", "Y").to_euler()

        bpy.context.scene.render.filepath = str(fdir / f"frame_{fi:04d}.png")
        bpy.ops.render.render(write_still=True)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--samples", type=int, default=28)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    render_method_1_tube_modes_anim(args.out_dir, n_frames=args.frames, samples=args.samples)
    render_method_2_barb_cutaway_anim(args.out_dir, n_frames=args.frames, samples=args.samples)
    render_method_3_aniso_3dgs_anim(args.out_dir, n_frames=args.frames, samples=args.samples)
    print("[TOG Cinema v2] All 3 animated 3D method walkthrough reels rendered OK.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

