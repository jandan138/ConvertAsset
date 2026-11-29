"""Blender 4.4.3 Cycles OptiX GPU Cinema Renderer for SIGGRAPH Asia 2027 Hero 1-4 Animations & 4K Keyframe Plates.

Invoke directly via Blender 4.4.3:
  blender.exe --background --python blender_cycles_reel.py -- --scene hero1 --cache hero1.npz --out-dir ...

Features SIGGRAPH Technical Papers Trailer visual production:
  - RTX 4090 Cycles OptiX GPU ray tracing with AI OptiX Denoiser
  - Translucent subsurface-scattering amber latex & emerald silicone shaders (optional strain-field emission tint)
  - Procedural woven linen/silk micro-bump 2D cloth pouch shader with grazing sheen
  - Refractive IOR 1.47 borosilicate 3-olive laboratory glass shader
  - Dark architectural studio cyclorama + 3-point softbox lighting + crisp keyframe 4K plates + 1080p MP4 reels
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import bpy
import numpy as np


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _setup_cycles_optix(*, width: int = 1280, height: int = 720, samples: int = 36) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = int(samples)
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPTIX"
    except Exception:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 8
    scene.cycles.transparent_max_bounces = 6

    prefs = bpy.context.preferences.addons["cycles"].preferences
    for backend in ("OPTIX", "CUDA"):
        try:
            prefs.compute_device_type = backend
            prefs.get_devices()
            gpu_found = False
            for d in prefs.devices:
                if d.type in ("OPTIX", "CUDA"):
                    d.use = True
                    gpu_found = True
                else:
                    d.use = False
            if gpu_found:
                scene.cycles.device = "GPU"
                break
        except Exception:
            continue

    scene.render.resolution_x = int(width)
    scene.render.resolution_y = int(height)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Punchy"
    except Exception:
        pass
    scene.view_settings.exposure = -0.35


def _setup_studio_world_and_lights(*, floor_z: float = -0.10, target_xyz=(0.0, 0.0, 0.0), scale: float = 1.0) -> None:
    scene = bpy.context.scene
    world = bpy.data.worlds.new("SIGAStudioWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.010, 0.015, 0.026, 1.0)
        bg.inputs[1].default_value = 0.40

    # Matte architectural dark slate studio floor (lets translucent latex & glass pop!)
    bpy.ops.mesh.primitive_plane_add(size=6.0 * scale, location=(target_xyz[0], target_xyz[1], floor_z))
    floor = bpy.context.active_object
    floor.name = "StudioFloor"
    mat_fl = bpy.data.materials.new("SlateFloorMat")
    mat_fl.use_nodes = True
    bsdf = mat_fl.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.014, 0.019, 0.030, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.62
    bsdf.inputs["Specular IOR Level"].default_value = 0.25
    floor.data.materials.append(mat_fl)

    tx, ty, tz = target_xyz
    # 3-Point Studio Area Softboxes: Warm Key, Cool Rim, Soft Overhead Fill
    lights = [
        ("KeyLight", (tx + 0.55 * scale, ty - 0.70 * scale, tz + 0.65 * scale), 32.0 * scale * scale, 0.55 * scale, (1.0, 0.96, 0.90)),
        ("RimLight", (tx - 0.50 * scale, ty + 0.65 * scale, tz + 0.50 * scale), 26.0 * scale * scale, 0.45 * scale, (0.76, 0.88, 1.0)),
        ("FillLight", (tx, ty - 0.25 * scale, tz + 0.95 * scale), 14.0 * scale * scale, 0.85 * scale, (0.90, 0.94, 1.0)),
    ]
    for name, loc, energy, sz, col in lights:
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = energy
        ld.size = sz
        ld.color = col
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        direction = np.array(target_xyz, dtype=np.float64) - np.array(loc, dtype=np.float64)
        from mathutils import Vector
        lo.rotation_euler = Vector(direction.tolist()).to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lo)


def _setup_camera(eye_xyz, target_xyz, *, lens_mm: float = 55.0) -> bpy.types.Object:
    from mathutils import Vector
    cd = bpy.data.cameras.new("MainCam")
    cd.lens = float(lens_mm)
    cd.clip_start = 0.002
    cd.clip_end = 50.0
    cam = bpy.data.objects.new("MainCam", cd)
    cam.location = eye_xyz
    direction = Vector(target_xyz) - Vector(eye_xyz)
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.collection.objects.link(cam)
    bpy.context.scene.camera = cam
    return cam


def _orbit_camera(cam: bpy.types.Object, base_eye, target_xyz, angle_deg: float) -> None:
    """Smoothly orbit camera around vertical Z axis passing through `target_xyz` by `angle_deg`."""
    if abs(angle_deg) < 1e-6:
        return
    from mathutils import Vector
    bx, by, bz = float(base_eye[0]), float(base_eye[1]), float(base_eye[2])
    tx, ty, tz = float(target_xyz[0]), float(target_xyz[1]), float(target_xyz[2])
    dx, dy = bx - tx, by - ty
    rad = math.radians(angle_deg)
    ca, sa = math.cos(rad), math.sin(rad)
    ex = tx + ca * dx - sa * dy
    ey = ty + sa * dx + ca * dy
    cam.location = (ex, ey, bz)
    direction = Vector((tx, ty, tz)) - Vector((ex, ey, bz))
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _make_latex_material(name: str, base_rgb: tuple[float, float, float], *, use_strain_vc: bool = False) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.24
    bsdf.inputs["IOR"].default_value = 1.48
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = 0.42
    if "Subsurface Scale" in bsdf.inputs:
        bsdf.inputs["Subsurface Scale"].default_value = 0.004
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.35
        bsdf.inputs["Coat Roughness"].default_value = 0.14

    if use_strain_vc:
        vc = nt.nodes.new("ShaderNodeVertexColor")
        vc.layer_name = "StrainColor"
        nt.links.new(vc.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (*base_rgb, 1.0)
    return mat


def _make_cloth_material(name: str = "WovenLinenCloth") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.20, 0.46, 0.72, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.76
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = 0.65
        bsdf.inputs["Sheen Roughness"].default_value = 0.45
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = 0.12

    # Crisp procedural woven fabric checker + micro-bump
    tc = nt.nodes.new("ShaderNodeTexCoord")
    chk = nt.nodes.new("ShaderNodeTexChecker")
    chk.inputs["Scale"].default_value = 48.0
    chk.inputs["Color1"].default_value = (0.17, 0.43, 0.68, 1.0)
    chk.inputs["Color2"].default_value = (0.28, 0.56, 0.80, 1.0)
    nt.links.new(tc.outputs["Object"], chk.inputs["Vector"])
    nt.links.new(chk.outputs["Color"], bsdf.inputs["Base Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.18
    bump.inputs["Distance"].default_value = 0.001
    nt.links.new(chk.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_borosilicate_glass_material(name: str = "BorosilicateGlass") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.86, 0.96, 1.0, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.03
    bsdf.inputs["IOR"].default_value = 1.47
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = 0.94
    elif "Transmission" in bsdf.inputs:
        bsdf.inputs["Transmission"].default_value = 0.94
    return mat


def _make_metal_material(name: str, base_rgb: tuple[float, float, float], *, roughness: float = 0.22) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*base_rgb, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.96
    bsdf.inputs["Roughness"].default_value = float(roughness)
    return mat


def _build_revolved_mesh(name: str, s_vals: np.ndarray, r_vals: np.ndarray, origin_xyz, axis_xyz, mat: bpy.types.Material, *, n_phi: int = 36) -> bpy.types.Object:
    """Create a smooth surface of revolution along `axis_xyz` from `(s_vals, r_vals)` (for borosilicate glass barbs)."""
    orig = np.asarray(origin_xyz, dtype=np.float64)
    ax = np.asarray(axis_xyz, dtype=np.float64)
    ax = ax / max(float(np.linalg.norm(ax)), 1e-12)
    ref = np.array([1.0, 0.0, 0.0]) if abs(ax[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
    e1 = ref - np.dot(ref, ax) * ax
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(ax, e1)
    phis = np.linspace(0.0, 2.0 * math.pi, n_phi, endpoint=False)
    verts = []
    for s, r in zip(s_vals, r_vals):
        c = orig + float(s) * ax
        for ph in phis:
            verts.append(c + float(r) * (math.cos(ph) * e1 + math.sin(ph) * e2))
    tris = []
    n_s = len(s_vals)
    for i in range(n_s - 1):
        for j in range(n_phi):
            jn = (j + 1) % n_phi
            a, b, c_i, d = i * n_phi + j, i * n_phi + jn, (i + 1) * n_phi + j, (i + 1) * n_phi + jn
            tris.append((a, c_i, d))
            tris.append((a, d, b))
    return _create_mesh_object(name, np.asarray(verts), np.asarray(tris, dtype=np.int32), mat, smooth=True)


def _create_mesh_object(name: str, V: np.ndarray, F: np.ndarray, mat: bpy.types.Material, *, offset_xyz=(0.0, 0.0, 0.0), smooth: bool = True) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "Mesh")
    V_off = np.asarray(V, dtype=np.float64) + np.asarray(offset_xyz, dtype=np.float64)[None, :]
    mesh.from_pydata(V_off.tolist(), [], np.asarray(F, dtype=np.int32).tolist())
    mesh.update()
    if smooth:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    return obj


def _update_mesh_vertices(obj: bpy.types.Object, V: np.ndarray, *, offset_xyz=(0.0, 0.0, 0.0), strain_vals: np.ndarray | None = None, strain_max: float = 0.60, base_rgb=(0.82, 0.44, 0.08)) -> None:
    V_off = (np.asarray(V, dtype=np.float64) + np.asarray(offset_xyz, dtype=np.float64)[None, :]).ravel()
    obj.data.vertices.foreach_set("co", V_off)
    if strain_vals is not None:
        me = obj.data
        ca = me.color_attributes.get("StrainColor")
        if ca is None:
            ca = me.color_attributes.new(name="StrainColor", type="BYTE_COLOR", domain="CORNER")
        s = np.clip(np.asarray(strain_vals, dtype=np.float64) / max(strain_max, 1e-6), 0.0, 1.0)
        # Blend warm amber latex -> glowing coral-red at high Brazier ovalization/hoop bulge!
        r = np.clip(base_rgb[0] * (1.0 - s) + 1.00 * s, 0.0, 1.0)
        g = np.clip(base_rgb[1] * (1.0 - s) + 0.16 * s, 0.0, 1.0)
        b = np.clip(base_rgb[2] * (1.0 - s) + 0.06 * s, 0.0, 1.0)
        v_rgba = np.column_stack([r, g, b, np.ones_like(r)]).astype(np.float32)
        loop_v = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", loop_v)
        ca.data.foreach_set("color", v_rgba[loop_v].ravel())
    obj.data.update()


def render_hero_scene(scene_name: str, cache_npz: Path, out_dir: Path, *, width: int = 1280, height: int = 720, samples: int = 36, frame_stride: int = 1, keyframe_only: bool = False, orbit_deg: float = 0.0) -> None:
    _clear_scene()
    _setup_cycles_optix(width=width, height=height, samples=samples)
    data = np.load(cache_npz)
    frames_dir = out_dir / f"{scene_name}_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    def _apply_orbit(cam_obj, base_eye, tgt_xyz, idx: int, total: int) -> None:
        if keyframe_only or abs(orbit_deg) < 1e-6 or total <= 1:
            return
        u = float(idx) / float(total - 1)
        # Smooth ease-in-out S-curve centered around base view [-orbit_deg/2, +orbit_deg/2]
        s = 0.5 - 0.5 * math.cos(math.pi * u)
        _orbit_camera(cam_obj, base_eye, tgt_xyz, (s - 0.5) * orbit_deg)

    if scene_name == "hero1":
        # 3-Way side-by-side: Back=DER (Rigid), Mid=3D Tet FEM, Front=Ours C1-Brazier — framed with full head-to-tail clearance!
        _setup_studio_world_and_lights(floor_z=-0.20, target_xyz=(0.11, 0.0, -0.07), scale=1.1)
        eye1, tgt1 = (0.40, -0.44, 0.14), (0.09, 0.0, -0.065)
        cam1 = _setup_camera(eye1, tgt1, lens_mm=44.0)

        m_der = _make_latex_material("DERMat", (0.50, 0.56, 0.64))
        m_fem = _make_latex_material("FEM3DMat", (0.12, 0.52, 0.85))
        m_ours = _make_latex_material("OursBrazierMat", (0.82, 0.40, 0.05), use_strain_vc=True)

        off_d = (0.0, +0.085, 0.0)
        off_f = (0.0, 0.000, 0.0)
        off_o = (0.0, -0.085, 0.0)

        obj_d = _create_mesh_object("DER_Tube", data["der_V"][0], data["der_F"], m_der, offset_xyz=off_d)
        obj_f = _create_mesh_object("FEM3D_Tube", data["fem_V"][0], data["fem_F"], m_fem, offset_xyz=off_f)
        obj_o = _create_mesh_object("Ours_Tube", data["ours_V"][0], data["ours_F"], m_ours, offset_xyz=off_o)

        n_tot = len(data["ours_V"])
        f_list = [44] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam1, eye1, tgt1, out_i, len(f_list))
            _update_mesh_vertices(obj_d, data["der_V"][fi], offset_xyz=off_d)
            _update_mesh_vertices(obj_f, data["fem_V"][fi], offset_xyz=off_f)
            _update_mesh_vertices(obj_o, data["ours_V"][fi], offset_xyz=off_o, strain_vals=data["ours_ov"][fi], strain_max=0.58)
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_4k_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero2":
        _setup_studio_world_and_lights(floor_z=-0.045, target_xyz=(0.0, 0.0, 0.0), scale=0.6)
        eye2, tgt2 = (0.0, -0.22, 0.18), (0.0, 0.0, 0.0)
        cam2 = _setup_camera(eye2, tgt2, lens_mm=65.0)
        m_a = _make_latex_material("KnotAmber", (0.88, 0.48, 0.08), use_strain_vc=True)
        m_b = _make_latex_material("KnotEmerald", (0.08, 0.62, 0.46), use_strain_vc=True)
        obj_a = _create_mesh_object("KnotTubeA", data["Va"][0], data["Fa"], m_a)
        obj_b = _create_mesh_object("KnotTubeB", data["Vb"][0], data["Fb"], m_b)
        n_tot = len(data["Va"])
        f_list = [n_tot - 1] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam2, eye2, tgt2, out_i, len(f_list))
            _update_mesh_vertices(obj_a, data["Va"][fi], strain_vals=data["ova"][fi], strain_max=0.45, base_rgb=(0.88, 0.48, 0.08))
            _update_mesh_vertices(obj_b, data["Vb"][fi], strain_vals=data["ovb"][fi], strain_max=0.45, base_rgb=(0.08, 0.62, 0.46))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_4k_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero3":
        _setup_studio_world_and_lights(floor_z=-0.11, target_xyz=(0.0, 0.0, 0.028), scale=0.95)
        eye3, tgt3 = (0.34, -0.44, 0.27), (0.0, 0.0, 0.028)
        cam3 = _setup_camera(eye3, tgt3, lens_mm=46.0)
        m_rod = _make_latex_material("DrawstringLatex", (0.90, 0.50, 0.10))
        m_sh = _make_cloth_material("WovenClothPouch")
        obj_r = _create_mesh_object("DrawstringTube", data["rod_V"][0], data["rod_F"], m_rod)
        obj_s = _create_mesh_object("ClothPouch", data["shell_V"][0], data["shell_F"], m_sh)
        n_tot = len(data["rod_V"])
        f_list = [n_tot - 1] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam3, eye3, tgt3, out_i, len(f_list))
            _update_mesh_vertices(obj_r, data["rod_V"][fi])
            _update_mesh_vertices(obj_s, data["shell_V"][fi])
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_4k_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero4":
        _setup_studio_world_and_lights(floor_z=-0.055, target_xyz=(0.036, 0.0, 0.0), scale=0.50)
        eye4, tgt4 = (0.036, -0.195, 0.050), (0.036, 0.0, 0.0)
        cam4 = _setup_camera(eye4, tgt4, lens_mm=58.0)
        m_glass = _make_borosilicate_glass_material("BorosilicateBarb")
        m_lock = _make_latex_material("HoseSelfLock", (0.86, 0.48, 0.08), use_strain_vc=True)
        m_slip = _make_latex_material("HoseZeroMuSlip", (0.30, 0.62, 0.85), use_strain_vc=True)

        off_top = (0.0, 0.0, +0.016)
        off_bot = (0.0, 0.0, -0.016)
        _create_mesh_object("GlassBarbTop", data["barb_V"], data["barb_F"], m_glass, offset_xyz=off_top)
        _create_mesh_object("GlassBarbBot", data["barb_V"], data["barb_F"], m_glass, offset_xyz=off_bot)
        obj_l = _create_mesh_object("HoseLock", data["lock_V"][0], data["hose_F"], m_lock, offset_xyz=off_top)
        obj_s = _create_mesh_object("HoseSlip", data["slip_V"][0], data["hose_F"], m_slip, offset_xyz=off_bot)

        n_tot = len(data["lock_V"])
        f_list = [n_tot - 1] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam4, eye4, tgt4, out_i, len(f_list))
            _update_mesh_vertices(obj_l, data["lock_V"][fi], offset_xyz=off_top, strain_vals=data["lock_hp"][fi], strain_max=0.72, base_rgb=(0.86, 0.48, 0.08))
            _update_mesh_vertices(obj_s, data["slip_V"][fi], offset_xyz=off_bot, strain_vals=data["slip_hp"][fi], strain_max=0.72, base_rgb=(0.30, 0.62, 0.85))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_4k_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero5":
        # Large-Scale 10x10 C1 Woven Cloth + 28-Elem Amber Hollow Drawstring + Heavy Brushed Brass Sphere Payload!
        _setup_studio_world_and_lights(floor_z=-0.13, target_xyz=(0.0, 0.0, 0.040), scale=1.15)
        eye5, tgt5 = (0.40, -0.50, 0.34), (0.0, 0.0, 0.042)
        cam5 = _setup_camera(eye5, tgt5, lens_mm=46.0)
        m_rod = _make_latex_material("Hero5DrawstringAmber", (0.92, 0.48, 0.08))
        m_sh = _make_cloth_material("Hero5WovenRoyalCloth")
        # Rich royal-indigo / sapphire velvet sheen to contrast gleaming brushed brass sphere!
        for n in m_sh.node_tree.nodes:
            if n.type == "TEX_CHECKER":
                n.inputs["Scale"].default_value = 64.0
                n.inputs["Color1"].default_value = (0.12, 0.24, 0.56, 1.0)
                n.inputs["Color2"].default_value = (0.20, 0.36, 0.72, 1.0)
        m_brass = _make_metal_material("HeavyBrassPayload", (0.92, 0.72, 0.28), roughness=0.18)

        obj_r = _create_mesh_object("Drawstring28", data["rod_V"][0], data["rod_F"], m_rod)
        obj_s = _create_mesh_object("Cloth12x12", data["shell_V"][0], data["shell_F"], m_sh)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=32, radius=float(data["ball_radius"]), location=tuple(data["ball_centers"][0].tolist()))
        obj_b = bpy.context.active_object
        obj_b.name = "BrassPayloadSphere"
        obj_b.data.polygons.foreach_set("use_smooth", [True] * len(obj_b.data.polygons))
        obj_b.data.materials.append(m_brass)

        n_tot = len(data["rod_V"])
        kf5 = min(32, n_tot - 1) if n_tot >= 64 else (n_tot - 1)
        f_list = [kf5] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam5, eye5, tgt5, out_i, len(f_list))
            _update_mesh_vertices(obj_r, data["rod_V"][fi])
            _update_mesh_vertices(obj_s, data["shell_V"][fi])
            obj_b.location = tuple(data["ball_centers"][fi].tolist())
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_4k_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero6":
        # Full Borosilicate Chemistry Lab Bench: Tilted Liebig Condenser + Dual 3-Olive Glass Barbs + Retort Stand + Braided Cooling Hoses!
        _setup_studio_world_and_lights(floor_z=0.0, target_xyz=(0.0, 0.0, 0.145), scale=1.25)
        eye6, tgt6 = (0.02, -0.60, 0.19), (0.0, 0.0, 0.140)
        cam6 = _setup_camera(eye6, tgt6, lens_mm=42.0)
        m_glass = _make_borosilicate_glass_material("CondenserBorosilicate")
        m_steel = _make_metal_material("RetortStainless", (0.72, 0.75, 0.80), roughness=0.26)
        m_base = _make_metal_material("RetortDarkCastIron", (0.10, 0.12, 0.16), roughness=0.48)
        m_a = _make_latex_material("CoolingHoseAmber", (0.88, 0.46, 0.06), use_strain_vc=True)
        m_b = _make_latex_material("CoolingHoseEmerald", (0.06, 0.60, 0.48), use_strain_vc=True)

        ba_orig = data["barb_a_orig"]
        bb_orig = data["barb_b_orig"]
        b_axis = data["barb_axis"]
        _build_revolved_mesh("GlassBarbInlet", data["barb_s"], data["barb_r"], ba_orig, b_axis, m_glass)
        _build_revolved_mesh("GlassBarbOutlet", data["barb_s"], data["barb_r"], bb_orig, b_axis, m_glass)

        # Build tilted Borosilicate Liebig Condenser connecting directly above both 3-olive glass barbs!
        p_mid = 0.5 * (ba_orig + bb_orig) + np.array([0.0, 0.0, 0.015])
        c_dir = (bb_orig - ba_orig)
        c_dir = c_dir / np.linalg.norm(c_dir)
        from mathutils import Vector
        c_rot = Vector(c_dir.tolist()).to_track_quat("Z", "Y").to_euler()
        # Outer cooling jacket (borosilicate glass) + inner vapor tube + ground-glass taper ends
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.0155, depth=0.185, location=tuple(p_mid.tolist()), rotation=c_rot)
        jacket = bpy.context.active_object; jacket.data.polygons.foreach_set("use_smooth", [True]*len(jacket.data.polygons)); jacket.data.materials.append(m_glass)
        bpy.ops.mesh.primitive_cylinder_add(vertices=36, radius=0.0052, depth=0.255, location=tuple(p_mid.tolist()), rotation=c_rot)
        inner = bpy.context.active_object; inner.data.polygons.foreach_set("use_smooth", [True]*len(inner.data.polygons)); inner.data.materials.append(m_glass)

        # Retort stand behind condenser (cast iron base + stainless rod + bosshead + clamp arm gripping condenser center!)
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.085, 0.007))
        r_base = bpy.context.active_object; r_base.scale = (0.14, 0.09, 0.014); r_base.data.materials.append(m_base)
        bpy.ops.mesh.primitive_cylinder_add(vertices=28, radius=0.0055, depth=0.31, location=(0.0, 0.085, 0.162))
        r_rod = bpy.context.active_object; r_rod.data.polygons.foreach_set("use_smooth", [True]*len(r_rod.data.polygons)); r_rod.data.materials.append(m_steel)
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=0.0042, depth=0.088, location=(0.0, 0.044, float(p_mid[2])), rotation=(math.pi / 2.0, 0.0, 0.0))
        r_arm = bpy.context.active_object; r_arm.data.polygons.foreach_set("use_smooth", [True]*len(r_arm.data.polygons)); r_arm.data.materials.append(m_steel)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.0175, minor_radius=0.0032, location=tuple(p_mid.tolist()), rotation=c_rot)
        r_ring = bpy.context.active_object; r_ring.data.polygons.foreach_set("use_smooth", [True]*len(r_ring.data.polygons)); r_ring.data.materials.append(m_steel)

        obj_a = _create_mesh_object("BraidedHoseA", data["Va"][0], data["Fa"], m_a)
        obj_b = _create_mesh_object("BraidedHoseB", data["Vb"][0], data["Fb"], m_b)
        n_tot = len(data["Va"])
        kf6 = min(46, n_tot - 1) if n_tot >= 64 else (n_tot - 1)
        f_list = [kf6] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam6, eye6, tgt6, out_i, len(f_list))
            sa = np.maximum(data["ova"][fi], data["hpa"][fi])
            sb = np.maximum(data["ovb"][fi], data["hpb"][fi])
            _update_mesh_vertices(obj_a, data["Va"][fi], strain_vals=sa, strain_max=0.68, base_rgb=(0.88, 0.46, 0.06))
            _update_mesh_vertices(obj_b, data["Vb"][fi], strain_vals=sb, strain_max=0.68, base_rgb=(0.06, 0.60, 0.48))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_4k_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero7":
        # Exact matched-camera Cycles OptiX path-traced reference for Hero 7 3DGS Split-Screen Ablation!
        eye = tuple(data["cam_eye"].tolist())
        tgt = tuple(data["cam_tgt"].tolist())
        fov_y = float(data["cam_fov_y"])
        _setup_studio_world_and_lights(floor_z=-0.065, target_xyz=tgt, scale=0.75)
        # Convert exact vertical FOV to Blender lens_mm (sensor_width=36mm, aspect=width/height)
        aspect = float(width) / max(float(height), 1.0)
        sensor_h = 36.0 / aspect
        lens_mm = 0.5 * sensor_h / math.tan(0.5 * math.radians(fov_y))
        _setup_camera(eye, tgt, lens_mm=lens_mm)
        m_gt = _make_latex_material("Hero7CyclesGT", (0.86, 0.50, 0.10), use_strain_vc=True)
        obj_gt = _create_mesh_object("Hero7KinkTube", data["V"][0], data["F"], m_gt)
        n_tot = len(data["V"])
        peak_i = int(np.argmax([float(o.max()) for o in data["ov"]]))
        f_list = [peak_i] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _update_mesh_vertices(obj_gt, data["V"][fi], strain_vals=data["ov"][fi], strain_max=0.58, base_rgb=(0.86, 0.50, 0.10))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}_cycles_gt_keyframe.png") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)


def main() -> int:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", choices=["hero1", "hero2", "hero3", "hero4", "hero5", "hero6", "hero7"], required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--samples", type=int, default=36)
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--orbit-deg", type=float, default=0.0)
    parser.add_argument("--keyframe-only", action="store_true")
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    render_hero_scene(
        args.scene,
        args.cache,
        args.out_dir,
        width=args.width,
        height=args.height,
        samples=args.samples,
        frame_stride=args.stride,
        keyframe_only=args.keyframe_only,
        orbit_deg=args.orbit_deg,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

