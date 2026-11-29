"""Blender 4.4.3 Cycles OptiX 3D Cutaway Concept Renderer for ACM TOG Fig. 2 (Method Overview).

Replaces flat 2D Matplotlib wireframe sketches with genuine physically path-traced 3D cutaway
illustrations on a pure #FFFFFF Shadow-Catcher studio backdrop:
  1. fig2_1a_tube_modes_3d: 3D hollow cylinder -> hoop alpha_0 (+3D radial arrows) -> Brazier oval (alpha_2, beta_2)
  2. fig2_1b_shell_patch_3d: 3D doubly-curved C^1 bicubic patch + metallic iso-ribs + brass corner nodes + 3D tangent/normal arrows
  3. fig2_2_barb_cutaway_3d: 180-deg longitudinal 3D cutaway of actual 3-olive borosilicate glass barb + thick silicone hose + emerald IPC gap d>0
  4. fig2_3_aniso_3dgs_3d: 3D curved Brazier-flattened tube tiled with glossy translucent emerald anisotropic 3DGS ellipsoids vs crimson isotropic spheres
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector
import numpy as np


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _setup_cycles_white_studio(
    floor_z: float,
    target_xyz: tuple[float, float, float],
    scale: float = 0.5,
    *,
    width: int = 1600,
    height: int = 1000,
    samples: int = 64,
    glass_flags: bool = False,
) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type == backend]
            if gpus:
                for d in prefs.devices:
                    d.use = (d.type == backend)
                scene.cycles.device = "GPU"
                break
        except Exception:
            continue

    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 4
    scene.cycles.glossy_bounces = 6
    scene.cycles.transmission_bounces = 10
    scene.cycles.transparent_max_bounces = 8

    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Medium High Contrast"
    except Exception:
        scene.view_settings.look = "None"
    scene.view_settings.exposure = 0.12

    # Bright neutral studio world (invisible to camera via film_transparent -> exact #FFFFFF post-AgX composite!)
    w = bpy.data.worlds.new("Fig2StudioWorld")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs["Strength"].default_value = 0.85
    out = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])

    # Soft shadow catcher floor
    tx, ty, tz = target_xyz
    bpy.ops.mesh.primitive_plane_add(size=18.0 * scale, location=(tx, ty, floor_z))
    fl = bpy.context.active_object
    fl.name = "StudioShadowFloor"
    fl.is_shadow_catcher = True

    # Sculptural 3-point museum softbox rig
    lights = [
        ("KeySoft", (tx + 1.8 * scale, ty - 2.1 * scale, tz + 2.4 * scale), 65.0 * (scale ** 2), 1.5 * scale, (1.0, 0.99, 0.97)),
        ("FillCool", (tx - 2.2 * scale, ty - 1.4 * scale, tz + 1.6 * scale), 32.0 * (scale ** 2), 1.8 * scale, (0.95, 0.97, 1.0)),
        ("RimEdge", (tx + 0.2 * scale, ty + 2.2 * scale, tz + 2.0 * scale), 42.0 * (scale ** 2), 1.2 * scale, (1.0, 1.0, 1.0)),
    ]
    for name, loc, en, sz, col in lights:
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = en
        ld.size = sz
        ld.color = col
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        lo.rotation_euler = (Vector(target_xyz) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lo)

    if glass_flags:
        mat_blk = bpy.data.materials.new("NegFlag")
        mat_blk.use_nodes = True
        mat_blk.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = (0.015, 0.02, 0.028, 1.0)
        for nm, sx in [("FlagL", -1.1 * scale), ("FlagR", +1.1 * scale)]:
            bpy.ops.mesh.primitive_plane_add(size=1.3 * scale, location=(tx + sx, ty + 0.1 * scale, tz + 0.2 * scale))
            ob = bpy.context.active_object
            ob.name = nm
            ob.scale = (0.35, 1.0, 1.0)
            ob.rotation_euler = (math.pi / 2.0, 0.0, math.pi / 2.0)
            ob.data.materials.append(mat_blk)
            ob.visible_camera = False


def _set_cam(eye, tgt, lens_mm: float = 54.0) -> None:
    cd = bpy.data.cameras.new("Cam")
    cd.lens = lens_mm
    cd.clip_start = 0.001
    cd.clip_end = 20.0
    cam = bpy.data.objects.new("Cam", cd)
    cam.location = eye
    cam.rotation_euler = (Vector(tgt) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam


def _mat_satin(name: str, rgb: tuple[float, float, float], *, rough: float = 0.28, sss: float = 0.18, coat: float = 0.25) -> bpy.types.Material:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1.0)
    b.inputs["Roughness"].default_value = rough
    if "Subsurface Weight" in b.inputs:
        b.inputs["Subsurface Weight"].default_value = sss
    if "Subsurface Scale" in b.inputs:
        b.inputs["Subsurface Scale"].default_value = 0.004
    if "Coat Weight" in b.inputs:
        b.inputs["Coat Weight"].default_value = coat
    return m


def _mat_metal(name: str, rgb: tuple[float, float, float], rough: float = 0.20) -> bpy.types.Material:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1.0)
    b.inputs["Metallic"].default_value = 0.94
    b.inputs["Roughness"].default_value = rough
    return m


def _mat_glass(name: str, rgb: tuple[float, float, float] = (0.93, 0.97, 1.0), rough: float = 0.03, trans: float = 0.94) -> bpy.types.Material:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1.0)
    b.inputs["Roughness"].default_value = rough
    b.inputs["IOR"].default_value = 1.47
    if "Transmission Weight" in b.inputs:
        b.inputs["Transmission Weight"].default_value = trans
    if "Coat Weight" in b.inputs:
        b.inputs["Coat Weight"].default_value = 0.50
    return m


def _mat_translucent_splat(name: str, rgb: tuple[float, float, float], alpha: float = 0.55) -> bpy.types.Material:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*rgb, 1.0)
    b.inputs["Roughness"].default_value = 0.16
    b.inputs["Alpha"].default_value = alpha
    if "Coat Weight" in b.inputs:
        b.inputs["Coat Weight"].default_value = 0.65
    return m


def _add_mesh(name: str, V: np.ndarray, F: list[tuple[int, ...]] | np.ndarray, mat: bpy.types.Material, smooth: bool = True) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(V.tolist(), [], [tuple(int(i) for i in f) for f in F])
    mesh.update()
    if smooth:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def _add_3d_arrow(p0: np.ndarray, p1: np.ndarray, radius: float, mat: bpy.types.Material, name: str = "Arrow") -> None:
    d = p1 - p0
    L = float(np.linalg.norm(d))
    if L < 1e-6:
        return
    u = d / L
    head_l = min(L * 0.36, radius * 4.4)
    shaft_l = max(1e-5, L - head_l)
    rot = Vector(u.tolist()).to_track_quat("Z", "Y").to_euler()
    p_s = p0 + u * (shaft_l * 0.5)
    bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=radius, depth=shaft_l, location=tuple(p_s.tolist()), rotation=rot)
    sh = bpy.context.active_object; sh.name = name + "_S"; sh.data.polygons.foreach_set("use_smooth", [True]*len(sh.data.polygons)); sh.data.materials.append(mat)
    p_h = p0 + u * (shaft_l + head_l * 0.5)
    bpy.ops.mesh.primitive_cone_add(vertices=28, radius1=radius * 2.35, radius2=0.0, depth=head_l, location=tuple(p_h.tolist()), rotation=rot)
    hd = bpy.context.active_object; hd.name = name + "_H"; hd.data.polygons.foreach_set("use_smooth", [True]*len(hd.data.polygons)); hd.data.materials.append(mat)


def _build_hollow_tube_segment(
    name: str,
    center: tuple[float, float, float],
    length: float,
    r_in: float,
    r_out: float,
    *,
    alpha0: float = 0.0,
    alpha2: float = 0.0,
    mat: bpy.types.Material,
    n_s: int = 24,
    n_phi: int = 64,
) -> None:
    """Exact Eq. (2) hollow thin-walled tube 3D solid mesh (with crisp capped front/back walls!)."""
    cx, cy, cz = center
    ys = np.linspace(-length * 0.5, length * 0.5, n_s)
    phis = np.linspace(0.0, 2.0 * math.pi, n_phi, endpoint=False)
    # Taper deformation smoothly from back (rest) -> front (full mode) so viewer sees 3D evolution!
    V_list = []
    for layer_r in (r_out, r_in):
        for si, y in enumerate(ys):
            # Subtle 65%..100% ramp along length so cross-section looks alive in 3D
            t_ramp = 0.72 + 0.28 * (si / max(n_s - 1, 1))
            a0 = alpha0 * t_ramp
            a2 = alpha2 * t_ramp
            for phi in phis:
                # Eq. (2) radial + inextensible azimuthal tangential shift!
                er_x, er_z = math.cos(phi), math.sin(phi)
                ep_x, ep_z = -math.sin(phi), math.cos(phi)
                r_fac = 1.0 + a0 + a2 * math.cos(2.0 * phi)
                t_fac = -0.5 * a2 * math.sin(2.0 * phi)
                px = cx + layer_r * (r_fac * er_x + t_fac * ep_x)
                pz = cz + layer_r * (r_fac * er_z + t_fac * ep_z)
                V_list.append((px, cy + y, pz))
    V = np.asarray(V_list, dtype=np.float64)
    off_in = n_s * n_phi
    F: list[tuple[int, int, int, int]] = []
    # Outer wall & Inner wall
    for si in range(n_s - 1):
        for pi in range(n_phi):
            pn = (pi + 1) % n_phi
            # Outer
            a, b, c, d = si * n_phi + pi, si * n_phi + pn, (si + 1) * n_phi + pn, (si + 1) * n_phi + pi
            F.append((a, b, c, d))
            # Inner (reversed winding)
            ai, bi, ci, di = off_in + a, off_in + b, off_in + c, off_in + d
            F.append((ai, di, ci, bi))
    # Front cap (si=0) and Back cap (si=n_s-1)
    for pi in range(n_phi):
        pn = (pi + 1) % n_phi
        # Front cap (y = -length/2)
        F.append((pi, off_in + pi, off_in + pn, pn))
        # Back cap (y = +length/2)
        b0 = (n_s - 1) * n_phi
        F.append((b0 + pi, b0 + pn, off_in + b0 + pn, off_in + b0 + pi))
    _add_mesh(name, V, F, mat, smooth=True)


def render_fig2_1a_tube_modes(out_path: Path) -> None:
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.036, target_xyz=(0.0, 0.0, 0.0), scale=0.26, width=1650, height=780, samples=64)
    _set_cam(eye=(0.0, -0.435, 0.105), tgt=(0.0, 0.0, -0.002), lens_mm=58.0)

    m_rest = _mat_satin("RestSlate", (0.28, 0.34, 0.42), rough=0.30, sss=0.12)
    m_hoop = _mat_satin("HoopCrimson", (0.56, 0.14, 0.06), rough=0.24, sss=0.22)
    m_oval = _mat_satin("OvalEmerald", (0.03, 0.24, 0.16), rough=0.25, sss=0.20)
    m_arr_r = _mat_metal("ArrRed", (0.65, 0.08, 0.04), rough=0.24)
    m_arr_g = _mat_metal("ArrGrn", (0.04, 0.32, 0.20), rough=0.24)

    sep = 0.078
    _build_hollow_tube_segment("RestTube", (-sep, 0.0, 0.0), 0.064, 0.0115, 0.0155, alpha0=0.0, alpha2=0.0, mat=m_rest)
    _build_hollow_tube_segment("HoopTube", (0.0, 0.0, 0.0), 0.064, 0.0115, 0.0155, alpha0=0.40, alpha2=0.0, mat=m_hoop)
    _build_hollow_tube_segment("OvalTube", (+sep, 0.0, 0.0), 0.064, 0.0115, 0.0155, alpha0=0.0, alpha2=0.44, mat=m_oval)

    # 3D radial expansion arrows on HoopTube front face (y = -0.035)
    for ang in (0.0, math.pi * 0.5, math.pi, math.pi * 1.5):
        p0 = np.array([0.014 * math.cos(ang), -0.035, 0.014 * math.sin(ang)])
        p1 = np.array([0.0285 * math.cos(ang), -0.035, 0.0285 * math.sin(ang)])
        _add_3d_arrow(p0, p1, 0.0011, m_arr_r, f"HoopArr_{ang:.1f}")

    # 3D vertical pinch arrows on OvalTube front face
    _add_3d_arrow(np.array([+sep, -0.035, +0.028]), np.array([+sep, -0.035, +0.0125]), 0.0012, m_arr_g, "OvalArrT")
    _add_3d_arrow(np.array([+sep, -0.035, -0.028]), np.array([+sep, -0.035, -0.0125]), 0.0012, m_arr_g, "OvalArrB")

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)


def render_fig2_1b_shell_patch(out_path: Path) -> None:
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.034, target_xyz=(0.0, 0.0, 0.015), scale=0.38, width=1650, height=920, samples=64)
    _set_cam(eye=(0.185, -0.355, 0.235), tgt=(-0.006, 0.0, 0.015), lens_mm=52.0)

    def _surf(u: float, v: float) -> np.ndarray:
        x = (u - 0.5) * 0.145
        y = (v - 0.5) * 0.110
        # Doubly-curved smooth C^1 saddle/dome with gentle tension-field ripple!
        z = 0.026 * math.sin(math.pi * u) * math.sin(math.pi * v) + 0.010 * math.cos(math.pi * (u - 0.3)) + 0.006 * math.sin(2.0 * math.pi * u) * (v - 0.5)
        return np.array([x, y, z], dtype=np.float64)

    nu, nv = 36, 36
    us = np.linspace(0.0, 1.0, nu)
    vs = np.linspace(0.0, 1.0, nv)
    V = np.array([_surf(u, v) for u in us for v in vs], dtype=np.float64)
    F = [(i * nv + j, (i + 1) * nv + j, (i + 1) * nv + j + 1, i * nv + j + 1) for i in range(nu - 1) for j in range(nv - 1)]

    m_shell = _mat_satin("ShellBlue", (0.08, 0.22, 0.42), rough=0.38, sss=0.14, coat=0.15)
    m_rib = _mat_metal("IsoRibSilver", (0.76, 0.80, 0.86), rough=0.22)
    m_brass = _mat_metal("NodeBrass", (0.80, 0.52, 0.12), rough=0.16)
    m_au = _mat_metal("ArrowXu", (0.64, 0.18, 0.04), rough=0.20)
    m_av = _mat_metal("ArrowXv", (0.04, 0.34, 0.20), rough=0.20)
    m_an = _mat_metal("ArrowN", (0.14, 0.18, 0.24), rough=0.22)

    obj_s = _add_mesh("C1Patch", V, F, m_shell, smooth=True)
    sol = obj_s.modifiers.new("Thick", type="SOLIDIFY")
    sol.thickness = 0.0022
    sol.offset = 0.0

    # Sleek 3D isoparametric curve ribs hugging the surface
    def _add_iso_tube(pts: np.ndarray, rad: float, nm: str) -> None:
        crv = bpy.data.curves.new(nm + "C", type="CURVE")
        crv.dimensions = "3D"
        crv.bevel_depth = rad
        crv.bevel_resolution = 5
        sp = crv.splines.new("POLY")
        sp.points.add(len(pts) - 1)
        for k, p in enumerate(pts):
            sp.points[k].co = (float(p[0]), float(p[1]), float(p[2]), 1.0)
        ob = bpy.data.objects.new(nm, crv)
        bpy.context.scene.collection.objects.link(ob)
        ob.data.materials.append(m_rib)

    for k, u0 in enumerate(np.linspace(0.0, 1.0, 5)):
        pts = np.array([_surf(float(u0), float(v)) + np.array([0, 0, 0.0012]) for v in np.linspace(0.0, 1.0, 32)])
        _add_iso_tube(pts, 0.0010 if k in (0, 4) else 0.00055, f"IsoU_{k}")
    for k, v0 in enumerate(np.linspace(0.0, 1.0, 5)):
        pts = np.array([_surf(float(u), float(v0)) + np.array([0, 0, 0.0012]) for u in np.linspace(0.0, 1.0, 32)])
        _add_iso_tube(pts, 0.0010 if k in (0, 4) else 0.00055, f"IsoV_{k}")

    # 4 corner Hermite nodes as gleaming brushed-brass spheres
    for ci, (u0, v0) in enumerate([(0.0, 0.0), (1.0, 0.0), (0.0, 1.0), (1.0, 1.0)]):
        p = _surf(u0, v0) + np.array([0, 0, 0.0012])
        bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=16, radius=0.0046, location=tuple(p.tolist()))
        ob = bpy.context.active_object; ob.name = f"Corner_{ci}"; ob.data.polygons.foreach_set("use_smooth", [True]*len(ob.data.polygons)); ob.data.materials.append(m_brass)

    # 3D machined tangent vectors (x_u, x_v, n) at front-left corner (0, 0)!
    p00 = _surf(0.0, 0.0) + np.array([0, 0, 0.0015])
    du = (_surf(0.05, 0.0) - _surf(0.0, 0.0)); du = du / np.linalg.norm(du)
    dv = (_surf(0.0, 0.05) - _surf(0.0, 0.0)); dv = dv / np.linalg.norm(dv)
    nn = np.cross(du, dv); nn = nn / np.linalg.norm(nn)
    _add_3d_arrow(p00, p00 + du * 0.046, 0.0015, m_au, "VecXu")
    _add_3d_arrow(p00, p00 + dv * 0.044, 0.0015, m_av, "VecXv")
    _add_3d_arrow(p00, p00 + nn * 0.038, 0.0014, m_an, "VecN")

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)


def render_fig2_2_barb_cutaway(out_path: Path) -> None:
    """TRUE 3D 180-deg longitudinal cutaway of 3-olive borosilicate barb + expanded silicone hose + emerald IPC gap d>0!"""
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.015, target_xyz=(0.025, 0.0, 0.0), scale=0.14, width=1650, height=960, samples=64, glass_flags=True)
    _set_cam(eye=(0.026, -0.098, 0.024), tgt=(0.025, 0.0, 0.0), lens_mm=62.0)

    # Exact physical 3-olive laboratory glass barb profile (mm -> m)
    xs = np.linspace(0.0, 0.046, 96)
    r_barb = (
        0.0036
        + 0.00175 * np.exp(-((xs - 0.010) / 0.0029) ** 2)
        + 0.00175 * np.exp(-((xs - 0.020) / 0.0029) ** 2)
        + 0.00175 * np.exp(-((xs - 0.030) / 0.0029) ** 2)
    )
    # Tapered tip at right end (x > 0.036)
    r_barb = np.where(xs > 0.036, r_barb * np.clip(1.0 - 52.0 * (xs - 0.036), 0.42, 1.0), r_barb)

    # Expanded silicone hose inner & outer wall wrapping smoothly over the 3 olives with crisp gap d > 0!
    xh = np.linspace(0.005, 0.056, 96)
    r_b_interp = np.interp(xh, xs, r_barb, right=0.0028)
    gap = 0.00075  # Magnified slightly visually so emerald IPC barrier film is unmistakably clear!
    r_h_in = np.where(
        xh <= 0.038,
        r_b_interp + gap,
        0.0034 + (r_b_interp[np.argmin(np.abs(xh - 0.038))] + gap - 0.0034) * np.exp(-((xh - 0.038) / 0.0045) ** 2),
    )
    r_h_out = r_h_in + 0.00175

    def _build_revolved_cutaway(
        name: str,
        x_arr: np.ndarray,
        r_in_arr: np.ndarray,
        r_out_arr: np.ndarray,
        phi_start: float,
        phi_end: float,
        mat: bpy.types.Material,
        n_phi: int = 40,
    ) -> None:
        phis = np.linspace(phi_start, phi_end, n_phi)
        nx = len(x_arr)
        V_l = []
        for r_arr in (r_out_arr, r_in_arr):
            for xi in range(nx):
                for phi in phis:
                    # phi=0 is +Y (back), phi=+pi/2 is +Z (top), phi=-pi/2 is -Z (bottom)
                    V_l.append((float(x_arr[xi]), float(r_arr[xi] * math.cos(phi)), float(r_arr[xi] * math.sin(phi))))
        V = np.asarray(V_l, dtype=np.float64)
        off_in = nx * n_phi
        F = []
        for xi in range(nx - 1):
            for pi in range(n_phi - 1):
                a, b, c, d = xi * n_phi + pi, xi * n_phi + pi + 1, (xi + 1) * n_phi + pi + 1, (xi + 1) * n_phi + pi
                F.append((a, b, c, d))
                F.append((off_in + a, off_in + d, off_in + c, off_in + b))
        # Longitudinal cutaway section faces at pi=0 and pi=n_phi-1 (solid cross-section!)
        for xi in range(nx - 1):
            a0, b0 = xi * n_phi, (xi + 1) * n_phi
            F.append((a0, b0, off_in + b0, off_in + a0))
            a1, b1 = xi * n_phi + (n_phi - 1), (xi + 1) * n_phi + (n_phi - 1)
            F.append((a1, off_in + a1, off_in + b1, b1))
        # End rings at xi=0 and xi=nx-1
        for pi in range(n_phi - 1):
            F.append((pi, off_in + pi, off_in + pi + 1, pi + 1))
            e0 = (nx - 1) * n_phi
            F.append((e0 + pi, e0 + pi + 1, off_in + e0 + pi + 1, off_in + e0 + pi))
        _add_mesh(name, V, F, mat, smooth=True)

    m_glass = _mat_glass("CutGlassBarb", (0.91, 0.96, 1.0), rough=0.025, trans=0.94)
    m_hose = _mat_satin("CutSiliconeHose", (0.58, 0.16, 0.03), rough=0.22, sss=0.24, coat=0.35)
    m_gap = _mat_translucent_splat("IPCGapRibbon", (0.04, 0.48, 0.30), alpha=0.68)

    # Full glass barb (hollow inside bore r_in = 0.0018) so crystal refraction shines cleanly!
    _build_revolved_cutaway("GlassBarbFull", xs, np.full_like(xs, 0.0017), r_barb, -math.pi, math.pi, m_glass, n_phi=56)
    # 185-deg rear cutaway silicone hose (front half sliced open toward -Y camera!)
    _build_revolved_cutaway("HoseCutaway", xh, r_h_in, r_h_out, -math.pi * 0.52, math.pi * 0.52, m_hose, n_phi=44)
    # Glowing emerald IPC clearance ribbon strictly inside the seated olive zone [0.006, 0.036]
    xg = np.linspace(0.006, 0.036, 64)
    rg_in = np.interp(xg, xs, r_barb) + 0.00012
    rg_out = rg_in + (gap - 0.00022)
    _build_revolved_cutaway("IPCGapFilm", xg, rg_in, rg_out, -math.pi * 0.52, math.pi * 0.52, m_gap, n_phi=36)

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)


def render_fig2_3_aniso_3dgs(out_path: Path) -> None:
    """TRUE 3D curved Brazier-flattened hollow tube tiled with glossy translucent emerald anisotropic 3DGS ellipsoids
    vs 3 crimson isotropic spherical splats bloating outside the flattened apex!"""
    _clear_scene()
    _setup_cycles_white_studio(floor_z=-0.024, target_xyz=(0.0, 0.0, 0.015), scale=0.26, width=1650, height=960, samples=64)
    _set_cam(eye=(0.0, -0.185, 0.068), tgt=(0.0, 0.0, 0.014), lens_mm=58.0)

    # Smooth curved arch centerline x(s) with peak Brazier flattening at apex s=0!
    ns, np_phi = 56, 48
    ss = np.linspace(-1.0, 1.0, ns)
    phis = np.linspace(0.0, 2.0 * math.pi, np_phi, endpoint=False)
    r0 = 0.0115

    def _centerline(s: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]:
        x = 0.062 * s
        z = 0.024 * math.cos(1.38 * s)
        dx = 0.062
        dz = -0.024 * 1.38 * math.sin(1.38 * s)
        t = np.array([dx, 0.0, dz]); t = t / np.linalg.norm(t)
        d1 = np.array([0.0, 1.0, 0.0])  # lateral
        d2 = np.cross(t, d1); d2 = d2 / np.linalg.norm(d2)  # radial normal (points downward/upward)
        if d2[2] < 0:
            d2 = -d2
        # Localized Brazier ovalization peak at apex s=0 (flattening along d2 = Z!)
        ov = 0.46 * math.exp(-((s / 0.46) ** 2))
        return np.array([x, 0.0, z]), t, d1, d2, ov

    V_l = []
    for s in ss:
        p, t, d1, d2, ov = _centerline(float(s))
        for phi in phis:
            # Flatten vertical axis (d2) and widen lateral axis (d1)
            rx = r0 * (1.0 + ov) * math.cos(phi)
            rz = r0 * (1.0 - ov) * math.sin(phi)
            V_l.append(p + rx * d1 + rz * d2)
    V = np.asarray(V_l, dtype=np.float64)
    F = []
    for si in range(ns - 1):
        for pi in range(np_phi):
            pn = (pi + 1) % np_phi
            F.append((si * np_phi + pi, si * np_phi + pn, (si + 1) * np_phi + pn, (si + 1) * np_phi + pi))

    m_tube = _mat_satin("BentTubeSlate", (0.24, 0.30, 0.38), rough=0.30, sss=0.12, coat=0.25)
    m_aniso = _mat_translucent_splat("AnisoEllipsoidEmerald", (0.04, 0.46, 0.28), alpha=0.62)
    m_iso = _mat_translucent_splat("IsoBloatCrimson", (0.72, 0.08, 0.05), alpha=0.42)

    _add_mesh("CurvedBrazierTube", V, F, m_tube, smooth=True)

    # Tile 15 glossy translucent emerald anisotropic 3DGS ellipsoids tangentially across the upper curved wall!
    for s_val in np.linspace(-0.78, 0.78, 9):
        p, t, d1, d2, ov = _centerline(float(s_val))
        for phi_k in (math.pi * 0.50, math.pi * 0.72, math.pi * 0.28):
            if abs(phi_k - math.pi * 0.50) > 0.05 and abs(s_val) > 0.55:
                continue
            rx = r0 * (1.0 + ov) * math.cos(phi_k)
            rz = r0 * (1.0 - ov) * math.sin(phi_k)
            pos = p + rx * d1 + rz * d2
            # Local tangent frame: tangent t, circumferential tangent c_t, outward normal n_out
            c_t = -r0 * (1.0 + ov) * math.sin(phi_k) * d1 + r0 * (1.0 - ov) * math.cos(phi_k) * d2
            c_t = c_t / np.linalg.norm(c_t)
            n_out = np.cross(t, c_t)
            if np.dot(n_out, pos - p) < 0:
                n_out = -n_out
            n_out = n_out / np.linalg.norm(n_out)
            # Construct exact rotation matrix from columns [t, c_t, n_out]
            R_mat = Matrix((
                (float(t[0]), float(c_t[0]), float(n_out[0]), 0.0),
                (float(t[1]), float(c_t[1]), float(n_out[1]), 0.0),
                (float(t[2]), float(c_t[2]), float(n_out[2]), 0.0),
                (0.0, 0.0, 0.0, 1.0),
            ))
            bpy.ops.mesh.primitive_uv_sphere_add(segments=28, ring_count=16, radius=1.0, location=tuple((pos + n_out * 0.0005).tolist()))
            ell = bpy.context.active_object
            ell.rotation_euler = R_mat.to_euler()
            # Stretched tangentially along tube & flattened thin along normal!
            ell.scale = (0.0082, 0.0055 * (1.0 + 0.55 * ov), 0.0017 * (1.0 - 0.35 * ov))
            ell.data.polygons.foreach_set("use_smooth", [True] * len(ell.data.polygons))
            ell.data.materials.append(m_aniso)

    # Contrast: 3 bulging crimson isotropic spherical splats at the kink apex showing silhouette bloat!
    for s_iso in (-0.16, 0.0, +0.16):
        p, t, d1, d2, ov = _centerline(float(s_iso))
        pos = p + r0 * (1.0 - ov) * d2 + np.array([0.0, -0.001, 0.0015])
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, radius=0.0074, location=tuple(pos.tolist()))
        sp = bpy.context.active_object
        sp.data.polygons.foreach_set("use_smooth", [True] * len(sp.data.polygons))
        sp.data.materials.append(m_iso)

    bpy.context.scene.render.filepath = str(out_path)
    bpy.ops.render.render(write_still=True)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    render_fig2_1a_tube_modes(args.out_dir / "fig2_1a_tube_modes_alpha.png")
    render_fig2_1b_shell_patch(args.out_dir / "fig2_1b_shell_patch_alpha.png")
    render_fig2_2_barb_cutaway(args.out_dir / "fig2_2_barb_cutaway_alpha.png")
    render_fig2_3_aniso_3dgs(args.out_dir / "fig2_3_aniso_3dgs_alpha.png")
    print("[Fig2 3D Schematics] All 4 Blender Cycles cutaway renders saved OK.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

