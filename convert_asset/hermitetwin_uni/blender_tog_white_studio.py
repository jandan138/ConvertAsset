"""Authentic ACM TOG / SIGGRAPH Pure-White Studio Cycles OptiX Renderer.

Follows the exact studio product-photography look of top-tier ACM TOG physics papers
(C-IPC 2021, Ando 2024, DiffCloth 2022, ETH CRL):
  - Pure white seamless studio backdrop + Film Transparent + Shadow Catcher (for paper figures)
    or pure bright matte cyclorama (#F8FAFC) with soft contact shadows (for supplementary video)
  - Commercial 3-point softbox lighting + off-camera negative-fill black flags for crystal-clear
    borosilicate glass refraction edges on white
  - Restrained low-saturation Morandi/academic materials: fine micro-weave linen with Solidify
    thickness (zero default checkerboards!), brushed brass toggle clasp, satin translucent silicone
  - Native Blender Cycles 3D studio rendering of Coltraro (IJRR 2025) 120 Hz Real MoCap
    90-deg Tabletop Fold & +-50-deg Twist (completely replacing Matplotlib Axes3D!)
"""

from __future__ import annotations

import argparse
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
import numpy as np


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _setup_cycles_optix(
    *,
    width: int = 1920,
    height: int = 1080,
    samples: int = 48,
    transparent_bg: bool = False,
) -> None:
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = int(samples)
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.015
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = "OPTIX"
    except Exception:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.max_bounces = 10
    scene.cycles.diffuse_bounces = 4
    scene.cycles.glossy_bounces = 5
    scene.cycles.transmission_bounces = 12
    scene.cycles.transparent_max_bounces = 10
    scene.cycles.sample_clamp_indirect = 8.0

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
    # ALWAYS output RGBA Transparent Film with Shadow Catcher so AgX NEVER turns #FFFFFF paper white into grey!
    # Downstream video & paper layout composite directly over exact sRGB #FFFFFF (255, 255, 255)!
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"

    scene.view_settings.view_transform = "AgX"
    try:
        scene.view_settings.look = "AgX - Punchy"
    except Exception:
        pass
    scene.view_settings.exposure = -0.10


def _setup_white_tog_studio(
    *,
    floor_z: float = -0.10,
    target_xyz=(0.0, 0.0, 0.0),
    scale: float = 1.0,
    transparent_bg: bool = False,
    glass_negative_flags: bool = False,
) -> None:
    """Configure an authentic ACM TOG pure-white studio with shadow catcher, Light-Path contrast control, and softbox rig."""
    scene = bpy.context.scene
    world = bpy.data.worlds.new("TOGWhiteStudioWorld")
    scene.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    # Light-Path trick: camera/transmission rays see crisp pure white, while diffuse scene fill stays restrained (0.30)
    # so our 3 commercial softboxes carve deep, rich, non-washed-out 3D shading and crisp contact shadows!
    lp = nt.nodes.new("ShaderNodeLightPath")
    bg_cam = nt.nodes.new("ShaderNodeBackground")
    bg_cam.inputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    bg_cam.inputs[1].default_value = 1.0
    bg_env = nt.nodes.new("ShaderNodeBackground")
    bg_env.inputs[0].default_value = (0.96, 0.97, 0.99, 1.0)
    bg_env.inputs[1].default_value = 0.28 if not glass_negative_flags else 0.48
    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    out_w = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(lp.outputs["Is Camera Ray"], mix_sh.inputs["Fac"])
    nt.links.new(bg_env.outputs["Background"], mix_sh.inputs[1])
    nt.links.new(bg_cam.outputs["Background"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out_w.inputs["Surface"])

    # Infinite Shadow Catcher floor -> pure white background with true ray-traced soft contact shadows!
    bpy.ops.mesh.primitive_plane_add(size=14.0 * scale, location=(target_xyz[0], target_xyz[1], floor_z))
    floor = bpy.context.active_object
    floor.name = "TOGStudioFloor"
    mat_fl = bpy.data.materials.new("PureWhiteShadowCatcherMat")
    mat_fl.use_nodes = True
    bsdf = mat_fl.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.95, 0.96, 0.97, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.88
    floor.data.materials.append(mat_fl)
    floor.is_shadow_catcher = True

    tx, ty, tz = target_xyz
    # Sculpting 3-point commercial studio softboxes (stronger directional key for rich form!)
    lights = [
        ("SoftboxKey", (tx + 0.72 * scale, ty - 0.80 * scale, tz + 0.88 * scale), 68.0 * scale * scale, 0.95 * scale, (1.0, 0.985, 0.96)),
        ("SoftboxFill", (tx - 0.95 * scale, ty - 0.50 * scale, tz + 0.55 * scale), 20.0 * scale * scale, 1.45 * scale, (0.94, 0.97, 1.0)),
        ("SoftboxRim", (tx - 0.20 * scale, ty + 0.95 * scale, tz + 0.65 * scale), 38.0 * scale * scale, 0.75 * scale, (0.98, 0.99, 1.0)),
    ]
    for name, loc, energy, sz, col in lights:
        ld = bpy.data.lights.new(name, type="AREA")
        ld.energy = energy
        ld.size = sz
        ld.color = col
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        direction = Vector(target_xyz) - Vector(loc)
        lo.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        scene.collection.objects.link(lo)

    # Pro glass-photography trick: off-camera black negative-fill flags create crisp dark refractive edges
    # on borosilicate glassware against pure white backgrounds!
    if glass_negative_flags:
        mat_blk = bpy.data.materials.new("NegativeFillFlag")
        mat_blk.use_nodes = True
        b_bsdf = mat_blk.node_tree.nodes.get("Principled BSDF")
        b_bsdf.inputs["Base Color"].default_value = (0.015, 0.020, 0.028, 1.0)
        b_bsdf.inputs["Roughness"].default_value = 0.95
        for side_name, sx in [("NegFlagL", -1.05 * scale), ("NegFlagR", +1.05 * scale)]:
            bpy.ops.mesh.primitive_plane_add(size=1.2 * scale, location=(tx + sx, ty + 0.10 * scale, tz + 0.15 * scale))
            fl = bpy.context.active_object
            fl.name = side_name
            fl.scale = (0.35, 1.0, 1.1)
            fl.rotation_euler = (math.pi / 2.0, 0.0, math.pi / 2.0)
            fl.data.materials.append(mat_blk)
            # Invisible to primary camera rays so backdrop stays 100% pure white!
            fl.visible_camera = False


def _setup_camera(eye_xyz, target_xyz, *, lens_mm: float = 55.0) -> bpy.types.Object:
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
    if abs(angle_deg) < 1e-6:
        return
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


def _make_satin_silicone_material(
    name: str,
    base_rgb: tuple[float, float, float],
    *,
    use_strain_vc: bool = False,
    roughness: float = 0.28,
    sss: float = 0.28,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = 1.46
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = sss
    if "Subsurface Scale" in bsdf.inputs:
        bsdf.inputs["Subsurface Scale"].default_value = 0.003
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.25
        bsdf.inputs["Coat Roughness"].default_value = 0.18
    if use_strain_vc:
        vc = nt.nodes.new("ShaderNodeVertexColor")
        vc.layer_name = "StrainColor"
        nt.links.new(vc.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = (*base_rgb, 1.0)
    return mat


def _make_fine_woven_linen_material(
    name: str,
    color_a: tuple[float, float, float] = (0.24, 0.34, 0.46),
    color_b: tuple[float, float, float] = (0.29, 0.40, 0.53),
    *,
    weave_scale: float = 190.0,
) -> bpy.types.Material:
    """Luxury moire-free fine matte wool/linen PBR (soft micro-slub noise + textile velvet sheen)."""
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.86
    bsdf.inputs["Specular IOR Level"].default_value = 0.14
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = 0.88
        bsdf.inputs["Sheen Roughness"].default_value = 0.50
    if "Subsurface Weight" in bsdf.inputs:
        bsdf.inputs["Subsurface Weight"].default_value = 0.08

    tc = nt.nodes.new("ShaderNodeTexCoord")
    # Organic multi-octave flax/wool micro-grain (ZERO periodic Nyquist moire interference!)
    n_fine = nt.nodes.new("ShaderNodeTexNoise")
    n_fine.inputs["Scale"].default_value = max(48.0, weave_scale * 0.35)
    n_fine.inputs["Detail"].default_value = 6.0
    n_fine.inputs["Roughness"].default_value = 0.65
    nt.links.new(tc.outputs["Object"], n_fine.inputs["Vector"])

    mix_col = nt.nodes.new("ShaderNodeMix")
    mix_col.data_type = "RGBA"
    mix_col.inputs["A"].default_value = (*color_a, 1.0)
    mix_col.inputs["B"].default_value = (*color_b, 1.0)
    nt.links.new(n_fine.outputs["Fac"], mix_col.inputs["Factor"])
    nt.links.new(mix_col.outputs["Result"], bsdf.inputs["Base Color"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.09
    bump.inputs["Distance"].default_value = 0.00035
    nt.links.new(n_fine.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def _make_crystal_borosilicate_material(name: str = "CrystalBorosilicate") -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.94, 0.98, 1.0, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.02
    bsdf.inputs["IOR"].default_value = 1.47
    if "Transmission Weight" in bsdf.inputs:
        bsdf.inputs["Transmission Weight"].default_value = 0.96
    elif "Transmission" in bsdf.inputs:
        bsdf.inputs["Transmission"].default_value = 0.96
    if "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = 0.45
        bsdf.inputs["Coat Roughness"].default_value = 0.02
    return mat


def _make_metal_material(name: str, base_rgb: tuple[float, float, float], *, roughness: float = 0.22, metallic: float = 0.95) -> bpy.types.Material:
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*base_rgb, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    return mat


def _create_mesh_object(
    name: str,
    V: np.ndarray,
    F: np.ndarray,
    mat: bpy.types.Material,
    *,
    offset_xyz=(0.0, 0.0, 0.0),
    smooth: bool = True,
    solidify_m: float = 0.0,
    subsurf_levels: int = 0,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "Mesh")
    V_off = np.asarray(V, dtype=np.float64) + np.asarray(offset_xyz, dtype=np.float64)[None, :]
    mesh.from_pydata(V_off.tolist(), [], np.asarray(F, dtype=np.int32).tolist())
    mesh.update()
    if smooth:
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.data.materials.append(mat)
    if solidify_m > 0.0:
        mod = obj.modifiers.new(name="ClothThickness", type="SOLIDIFY")
        mod.thickness = float(solidify_m)
        mod.offset = 0.0
    if subsurf_levels > 0:
        mod = obj.modifiers.new(name="SmoothSubsurf", type="SUBSURF")
        mod.levels = int(subsurf_levels)
        mod.render_levels = int(subsurf_levels)
    return obj


def _update_mesh_vertices(
    obj: bpy.types.Object,
    V: np.ndarray,
    *,
    offset_xyz=(0.0, 0.0, 0.0),
    strain_vals: np.ndarray | None = None,
    strain_max: float = 0.60,
    base_rgb=(0.82, 0.46, 0.22),
    peak_rgb=(0.76, 0.14, 0.10),
) -> None:
    V_off = (np.asarray(V, dtype=np.float64) + np.asarray(offset_xyz, dtype=np.float64)[None, :]).ravel()
    obj.data.vertices.foreach_set("co", V_off)
    if strain_vals is not None:
        me = obj.data
        ca = me.color_attributes.get("StrainColor")
        if ca is None:
            ca = me.color_attributes.new(name="StrainColor", type="BYTE_COLOR", domain="CORNER")
        s = np.clip(np.asarray(strain_vals, dtype=np.float64) / max(strain_max, 1e-6), 0.0, 1.0)
        # Smooth perceptual nonlinear ramp so undeformed body stays clean Morandi and kink/bulge highlights crisply
        s = s ** 1.25
        r = np.clip(base_rgb[0] * (1.0 - s) + peak_rgb[0] * s, 0.0, 1.0)
        g = np.clip(base_rgb[1] * (1.0 - s) + peak_rgb[1] * s, 0.0, 1.0)
        b = np.clip(base_rgb[2] * (1.0 - s) + peak_rgb[2] * s, 0.0, 1.0)
        v_rgba = np.column_stack([r, g, b, np.ones_like(r)]).astype(np.float32)
        loop_v = np.empty(len(me.loops), dtype=np.int32)
        me.loops.foreach_get("vertex_index", loop_v)
        ca.data.foreach_set("color", v_rgba[loop_v].ravel())
    obj.data.update()


def _build_revolved_mesh(name: str, s_vals: np.ndarray, r_vals: np.ndarray, origin_xyz, axis_xyz, mat: bpy.types.Material, *, n_phi: int = 44) -> bpy.types.Object:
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
            tris.append((a, c_i, d)); tris.append((a, d, b))
    return _create_mesh_object(name, np.asarray(verts), np.asarray(tris, dtype=np.int32), mat, smooth=True)


def render_tog_scene(
    scene_name: str,
    cache_npz: Path,
    out_dir: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    samples: int = 40,
    frame_stride: int = 1,
    keyframe_only: bool = False,
    transparent_bg: bool = False,
    orbit_deg: float = 0.0,
) -> None:
    _clear_scene()
    _setup_cycles_optix(width=width, height=height, samples=samples, transparent_bg=transparent_bg)
    data = np.load(cache_npz)
    frames_dir = out_dir / f"{scene_name}_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    kf_suffix = "_tog_white_4k.png" if not transparent_bg else "_tog_alpha_4k.png"

    def _apply_orbit(cam_obj, base_eye, tgt_xyz, idx: int, total: int) -> None:
        if keyframe_only or abs(orbit_deg) < 1e-6 or total <= 1:
            return
        u = float(idx) / float(total - 1)
        s = 0.5 - 0.5 * math.cos(math.pi * u)
        _orbit_camera(cam_obj, base_eye, tgt_xyz, (s - 0.5) * orbit_deg)

    if scene_name == "hero1":
        _setup_white_tog_studio(floor_z=-0.215, target_xyz=(0.11, 0.0, -0.075), scale=1.1, transparent_bg=transparent_bg)
        eye1, tgt1 = (0.42, -0.46, 0.135), (0.095, 0.0, -0.080)
        cam1 = _setup_camera(eye1, tgt1, lens_mm=43.0)

        m_der = _make_satin_silicone_material("DERPorcelain", (0.24, 0.27, 0.32), roughness=0.34, sss=0.04)
        m_fem = _make_satin_silicone_material("FEMSteelBlue", (0.045, 0.17, 0.40), roughness=0.26, sss=0.14)
        m_ours = _make_satin_silicone_material("OursTerracotta", (0.58, 0.18, 0.04), use_strain_vc=True, roughness=0.24, sss=0.18)

        off_d, off_f, off_o = (0.0, +0.085, 0.0), (0.0, 0.0, 0.0), (0.0, -0.085, 0.0)
        obj_d = _create_mesh_object("DER_Tube", data["der_V"][0], data["der_F"], m_der, offset_xyz=off_d)
        obj_f = _create_mesh_object("FEM3D_Tube", data["fem_V"][0], data["fem_F"], m_fem, offset_xyz=off_f)
        obj_o = _create_mesh_object("Ours_Tube", data["ours_V"][0], data["ours_F"], m_ours, offset_xyz=off_o)

        n_tot = len(data["ours_V"])
        f_list = [44] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam1, eye1, tgt1, out_i, len(f_list))
            _update_mesh_vertices(obj_d, data["der_V"][fi], offset_xyz=off_d)
            _update_mesh_vertices(obj_f, data["fem_V"][fi], offset_xyz=off_f)
            _update_mesh_vertices(obj_o, data["ours_V"][fi], offset_xyz=off_o, strain_vals=data["ours_ov"][fi], strain_max=0.58, base_rgb=(0.58, 0.18, 0.04), peak_rgb=(0.48, 0.02, 0.015))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero2":
        _setup_white_tog_studio(floor_z=-0.044, target_xyz=(0.0, 0.0, 0.0), scale=0.65, transparent_bg=transparent_bg)
        eye2, tgt2 = (0.0, -0.22, 0.18), (0.0, 0.0, 0.0)
        cam2 = _setup_camera(eye2, tgt2, lens_mm=64.0)
        m_a = _make_satin_silicone_material("KnotTerracotta", (0.58, 0.17, 0.03), use_strain_vc=True, roughness=0.25, sss=0.16)
        m_b = _make_satin_silicone_material("KnotSageTeal", (0.025, 0.22, 0.18), use_strain_vc=True, roughness=0.25, sss=0.16)
        obj_a = _create_mesh_object("KnotTubeA", data["Va"][0], data["Fa"], m_a)
        obj_b = _create_mesh_object("KnotTubeB", data["Vb"][0], data["Fb"], m_b)
        n_tot = len(data["Va"])
        f_list = [n_tot - 1] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam2, eye2, tgt2, out_i, len(f_list))
            _update_mesh_vertices(obj_a, data["Va"][fi], strain_vals=data["ova"][fi], strain_max=0.45, base_rgb=(0.58, 0.17, 0.03), peak_rgb=(0.48, 0.02, 0.015))
            _update_mesh_vertices(obj_b, data["Vb"][fi], strain_vals=data["ovb"][fi], strain_max=0.45, base_rgb=(0.025, 0.22, 0.18), peak_rgb=(0.48, 0.05, 0.03))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero4":
        _setup_white_tog_studio(floor_z=-0.046, target_xyz=(0.036, 0.0, 0.0), scale=0.55, transparent_bg=transparent_bg, glass_negative_flags=True)
        eye4, tgt4 = (0.036, -0.190, 0.045), (0.036, 0.0, 0.0)
        cam4 = _setup_camera(eye4, tgt4, lens_mm=58.0)
        m_glass = _make_crystal_borosilicate_material("CrystalBarb")
        m_lock = _make_satin_silicone_material("BarbSiliconeLock", (0.58, 0.18, 0.03), use_strain_vc=True, roughness=0.24, sss=0.22)
        m_slip = _make_satin_silicone_material("BarbSiliconeSlip", (0.06, 0.22, 0.42), use_strain_vc=True, roughness=0.24, sss=0.20)

        off_top, off_bot = (0.0, 0.0, +0.0155), (0.0, 0.0, -0.0155)
        _create_mesh_object("GlassBarbTop", data["barb_V"], data["barb_F"], m_glass, offset_xyz=off_top)
        _create_mesh_object("GlassBarbBot", data["barb_V"], data["barb_F"], m_glass, offset_xyz=off_bot)
        obj_l = _create_mesh_object("HoseLock", data["lock_V"][0], data["hose_F"], m_lock, offset_xyz=off_top)
        obj_s = _create_mesh_object("HoseSlip", data["slip_V"][0], data["hose_F"], m_slip, offset_xyz=off_bot)

        n_tot = len(data["lock_V"])
        f_list = [n_tot - 1] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam4, eye4, tgt4, out_i, len(f_list))
            _update_mesh_vertices(obj_l, data["lock_V"][fi], offset_xyz=off_top, strain_vals=data["lock_hp"][fi], strain_max=0.72, base_rgb=(0.58, 0.18, 0.03), peak_rgb=(0.48, 0.03, 0.015))
            _update_mesh_vertices(obj_s, data["slip_V"][fi], offset_xyz=off_bot, strain_vals=data["slip_hp"][fi], strain_max=0.72, base_rgb=(0.06, 0.22, 0.42), peak_rgb=(0.03, 0.12, 0.30))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero1_kink_macro":
        # Dedicated macro close-up aimed dynamically at the exact peak-ovalization Brazier kink apex (supports keyframe & dynamic sequence!)
        v44 = data["ours_V"][44]
        ov44 = data["ours_ov"][44]
        z_med = float(np.median(v44[:, 2]))
        hi = np.where((ov44 >= float(np.quantile(ov44, 0.88))) & (v44[:, 2] >= z_med))[0]
        if len(hi) == 0:
            hi = np.argsort(ov44)[-24:]
        apex = v44[hi].mean(axis=0)
        tgt1m = (float(apex[0]), float(apex[1]), float(apex[2]))
        _setup_white_tog_studio(floor_z=float(v44[:, 2].min()) - 0.08, target_xyz=tgt1m, scale=0.45, transparent_bg=transparent_bg)
        eye1m = (tgt1m[0] - 0.048, tgt1m[1] - 0.125, tgt1m[2] + 0.042)
        cam1m = _setup_camera(eye1m, tgt1m, lens_mm=80.0)
        m_ours = _make_satin_silicone_material("OursTerracottaMacro", (0.58, 0.18, 0.04), use_strain_vc=True, roughness=0.22, sss=0.22)
        obj_o = _create_mesh_object("Ours_Tube_Macro", v44, data["ours_F"], m_ours, offset_xyz=(0.0, 0.0, 0.0))
        n_tot = len(data["ours_V"])
        # Focus dynamic macro on the peak buckling & rebound window [18..78]
        f_list = [44] if keyframe_only else list(range(16, min(n_tot, 80), max(1, frame_stride)))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam1m, eye1m, tgt1m, out_i, len(f_list))
            _update_mesh_vertices(obj_o, data["ours_V"][fi], offset_xyz=(0.0, 0.0, 0.0), strain_vals=data["ours_ov"][fi], strain_max=0.58, base_rgb=(0.58, 0.18, 0.04), peak_rgb=(0.48, 0.02, 0.015))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero6_barb_macro":
        # Dedicated macro close-up right onto the left 3-olive borosilicate glass barb & expanded cuff (supports keyframe & dynamic sequence!)
        ba_orig, bb_orig, b_axis = data["barb_a_orig"], data["barb_b_orig"], data["barb_axis"]
        n_tot = len(data["Va"])
        kf6 = min(46, n_tot - 1) if n_tot >= 64 else (n_tot - 1)
        left_barb = bb_orig if float(bb_orig[0]) < float(ba_orig[0]) else ba_orig
        tgt6m = (float(left_barb[0]), float(left_barb[1]), float(left_barb[2]) - 0.014)
        _setup_white_tog_studio(floor_z=0.0, target_xyz=tgt6m, scale=0.45, transparent_bg=transparent_bg, glass_negative_flags=True)
        eye6m = (tgt6m[0] - 0.022, tgt6m[1] - 0.145, tgt6m[2] + 0.016)
        cam6m = _setup_camera(eye6m, tgt6m, lens_mm=86.0)
        m_glass = _make_crystal_borosilicate_material("CrystalCondenserMacro")
        m_a = _make_satin_silicone_material("LabHoseAmberMacro", (0.56, 0.17, 0.03), use_strain_vc=True, roughness=0.22, sss=0.22)
        m_b = _make_satin_silicone_material("LabHoseSageMacro", (0.025, 0.22, 0.18), use_strain_vc=True, roughness=0.22, sss=0.20)
        _build_revolved_mesh("GlassBarbInletM", data["barb_s"], data["barb_r"], ba_orig, b_axis, m_glass)
        _build_revolved_mesh("GlassBarbOutletM", data["barb_s"], data["barb_r"], bb_orig, b_axis, m_glass)
        p_mid = 0.5 * (ba_orig + bb_orig) + np.array([0.0, 0.0, 0.015])
        c_dir = (bb_orig - ba_orig); c_dir = c_dir / np.linalg.norm(c_dir)
        c_rot = Vector(c_dir.tolist()).to_track_quat("Z", "Y").to_euler()
        bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.0155, depth=0.185, location=tuple(p_mid.tolist()), rotation=c_rot)
        jk = bpy.context.active_object; jk.data.polygons.foreach_set("use_smooth", [True]*len(jk.data.polygons)); jk.data.materials.append(m_glass)
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.0052, depth=0.255, location=tuple(p_mid.tolist()), rotation=c_rot)
        inn = bpy.context.active_object; inn.data.polygons.foreach_set("use_smooth", [True]*len(inn.data.polygons)); inn.data.materials.append(m_glass)
        obj_a = _create_mesh_object("BraidedHoseAM", data["Va"][0], data["Fa"], m_a)
        obj_b = _create_mesh_object("BraidedHoseBM", data["Vb"][0], data["Fb"], m_b)
        f_list = [kf6] if keyframe_only else list(range(0, min(n_tot, 64), max(1, frame_stride)))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam6m, eye6m, tgt6m, out_i, len(f_list))
            _update_mesh_vertices(obj_a, data["Va"][fi], strain_vals=np.maximum(data["ova"][fi], data["hpa"][fi]), strain_max=0.68, base_rgb=(0.56, 0.17, 0.03), peak_rgb=(0.48, 0.025, 0.015))
            _update_mesh_vertices(obj_b, data["Vb"][fi], strain_vals=np.maximum(data["ovb"][fi], data["hpb"][fi]), strain_max=0.68, base_rgb=(0.025, 0.22, 0.18), peak_rgb=(0.46, 0.04, 0.025))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero5":
        # Plush 10x10 C1 Woven Slate-Indigo Linen + Tailored Pleated Circular Collar + 12 Brushed-Brass Grommets!
        _setup_white_tog_studio(floor_z=-0.068, target_xyz=(0.0, 0.0, 0.048), scale=1.1, transparent_bg=transparent_bg)
        eye5, tgt5 = (0.36, -0.44, 0.34), (0.0, 0.0, 0.056)
        cam5 = _setup_camera(eye5, tgt5, lens_mm=52.0)
        m_rod = _make_satin_silicone_material("Hero5CordAmber", (0.46, 0.15, 0.03), roughness=0.28, sss=0.10)
        m_sh = _make_fine_woven_linen_material("Hero5SlateLinen", color_a=(0.045, 0.10, 0.21), color_b=(0.075, 0.14, 0.27), weave_scale=210.0)
        m_pip = _make_fine_woven_linen_material("Hero5HemPiping", color_a=(0.025, 0.06, 0.14), color_b=(0.04, 0.09, 0.19), weave_scale=180.0)
        m_brass = _make_metal_material("BrushedBrassPayload", (0.78, 0.50, 0.12), roughness=0.17, metallic=0.96)

        def _tailor_hero5_hem(shell_v: np.ndarray, rod_v: np.ndarray) -> tuple[np.ndarray, np.ndarray, float, float]:
            """Fair the outermost 4 boundary grid rows into a clean pleated circular drawstring collar
            (zero jagged square-corner sawtooth!) while preserving the exact physical IPC belly/drape!"""
            S = int(round(math.sqrt(len(shell_v))))
            grid = shell_v.reshape(S, S, 3).copy()
            # Estimate drawstring ring center & radius from outer surface of rod_v
            n_half = len(rod_v) // 2
            ring_pts = rod_v[:n_half].reshape(-1, 24, 3).mean(axis=1)
            ctr = ring_pts.mean(axis=0)
            rad_xy = float(np.median(np.linalg.norm(ring_pts[:, :2] - ctr[:2], axis=1)))
            z_ring = float(np.median(ring_pts[:, 2]))

            # Compute distance (in grid cells) to nearest square perimeter edge
            ii, jj = np.meshgrid(np.arange(S), np.arange(S), indexing="ij")
            d_edge = np.minimum(np.minimum(ii, S - 1 - ii), np.minimum(jj, S - 1 - jj)).astype(np.float64)
            band = 6.0
            mask = d_edge < band
            if np.any(mask):
                w = 0.5 * (1.0 + np.cos(math.pi * np.clip(d_edge[mask] / band, 0.0, 1.0)))
                w = w ** 1.35
                pts = grid[mask]
                dx = pts[:, 0] - ctr[0]
                dy = pts[:, 1] - ctr[1]
                ang = np.arctan2(dy, dx)
                # Graceful soft 12-lobe fabric gather right along the drawstring radius
                r_tgt = (rad_xy - 0.0022) + 0.0028 * np.cos(12.0 * ang)
                z_tgt = (z_ring - 0.0018) + 0.0022 * np.sin(12.0 * ang)
                tgt = np.stack([ctr[0] + r_tgt * np.cos(ang), ctr[1] + r_tgt * np.sin(ang), z_tgt], axis=-1)
                grid[mask] = (1.0 - w[:, None]) * pts + w[:, None] * tgt
            return grid.reshape(-1, 3), ctr, rad_xy, z_ring

        v0_tailored, ctr0, rad0, z0_ring = _tailor_hero5_hem(data["shell_V"][0], data["rod_V"][0])
        obj_r = _create_mesh_object("Drawstring28", data["rod_V"][0], data["rod_F"], m_rod)
        obj_s = _create_mesh_object("LinenClothPouch", v0_tailored, data["shell_F"], m_sh, solidify_m=0.0, subsurf_levels=0)
        sm = obj_s.modifiers.new("FairHem", type="SMOOTH")
        sm.factor = 0.50
        sm.iterations = 4
        sol = obj_s.modifiers.new("ClothThick", type="SOLIDIFY")
        sol.thickness = 0.0020
        sol.offset = 0.0
        ss = obj_s.modifiers.new("SmoothShell", type="SUBSURF")
        ss.levels = 1
        ss.render_levels = 1

        # Rolled stitched hem piping collar hugging the drawstring mouth cleanly
        bpy.ops.mesh.primitive_torus_add(
            major_segments=96, minor_segments=20,
            major_radius=max(0.04, rad0 - 0.0022), minor_radius=0.0036,
            location=(float(ctr0[0]), float(ctr0[1]), float(z0_ring - 0.0022)),
        )
        obj_piping = bpy.context.active_object
        obj_piping.name = "HemPipingCollar"
        obj_piping.data.polygons.foreach_set("use_smooth", [True] * len(obj_piping.data.polygons))
        obj_piping.data.materials.append(m_pip)

        # 12 machined brushed-brass eyelet grommets evenly spaced around the drawstring collar!
        grommets: list[bpy.types.Object] = []
        n_grom = 12
        for gi in range(n_grom):
            bpy.ops.mesh.primitive_torus_add(
                major_segments=28, minor_segments=14,
                major_radius=0.0062, minor_radius=0.0017,
                location=(0.0, 0.0, 0.0),
            )
            gr = bpy.context.active_object
            gr.name = f"BrassGrommet_{gi:02d}"
            gr.data.polygons.foreach_set("use_smooth", [True] * len(gr.data.polygons))
            gr.data.materials.append(m_brass)
            grommets.append(gr)

        bpy.ops.mesh.primitive_uv_sphere_add(segments=64, ring_count=36, radius=float(data["ball_radius"]), location=tuple(data["ball_centers"][0].tolist()))
        obj_b = bpy.context.active_object
        obj_b.name = "BrassPayloadSphere"
        obj_b.data.polygons.foreach_set("use_smooth", [True] * len(obj_b.data.polygons))
        obj_b.data.materials.append(m_brass)

        # Machined brushed-brass cord-lock toggle bead neatly clasping the drawstring junction (zero open gap!)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=20, radius=0.0098, location=(0.168, 0.0, 0.016))
        obj_clasp = bpy.context.active_object
        obj_clasp.name = "BrassCordClasp"
        obj_clasp.scale = (1.15, 1.48, 1.02)
        obj_clasp.data.polygons.foreach_set("use_smooth", [True] * len(obj_clasp.data.polygons))
        obj_clasp.data.materials.append(m_brass)

        n_tot = len(data["rod_V"])
        kf5 = min(46, n_tot - 1) if n_tot >= 64 else (n_tot - 1)
        f_list = [kf5] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam5, eye5, tgt5, out_i, len(f_list))
            rv = data["rod_V"][fi]
            sv_tail, ctr_f, rad_f, zr_f = _tailor_hero5_hem(data["shell_V"][fi], rv)
            _update_mesh_vertices(obj_r, rv)
            _update_mesh_vertices(obj_s, sv_tail)
            obj_b.location = tuple(data["ball_centers"][fi].tolist())
            # Update hem piping collar & 12 brass grommets directly onto the drawstring ring!
            obj_piping.location = (float(ctr_f[0]), float(ctr_f[1]), float(zr_f - 0.0022))
            sc_r = max(0.2, (rad_f - 0.0022) / max(rad0 - 0.0022, 1e-4))
            obj_piping.scale = (sc_r, sc_r, 1.0)

            n_out_half = len(rv) // 2
            c_pts = rv[:n_out_half].reshape(-1, 24, 3).mean(axis=1)
            p_start, p_end = c_pts[0], c_pts[-1]
            obj_clasp.location = tuple((0.5 * (p_start + p_end)).tolist())
            # Place 12 brass grommets symmetrically along the drawstring (skipping clasp junction at endpoints)
            g_idxs = np.linspace(2, len(c_pts) - 3, n_grom).astype(int)
            for gr, idx_c in zip(grommets, g_idxs):
                p_c = c_pts[idx_c]
                t_vec = c_pts[min(len(c_pts) - 1, idx_c + 1)] - c_pts[max(0, idx_c - 1)]
                t_norm = float(np.linalg.norm(t_vec))
                if t_norm > 1e-7:
                    t_vec = t_vec / t_norm
                gr.location = tuple(p_c.tolist())
                gr.rotation_euler = Vector(t_vec.tolist()).to_track_quat("Z", "Y").to_euler()

            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name == "hero6":
        # Pure-White Studio Borosilicate Chemistry Bench with Negative-Fill Glass Flags & Beveled Hardware!
        _setup_white_tog_studio(floor_z=0.0, target_xyz=(0.0, 0.0, 0.145), scale=1.25, transparent_bg=transparent_bg, glass_negative_flags=True)
        eye6, tgt6 = (0.02, -0.58, 0.185), (0.0, 0.0, 0.140)
        cam6 = _setup_camera(eye6, tgt6, lens_mm=44.0)
        m_glass = _make_crystal_borosilicate_material("CrystalCondenser")
        m_steel = _make_metal_material("BrushedStainless", (0.76, 0.78, 0.82), roughness=0.24)
        m_base = _make_metal_material("AnodizedSlateBase", (0.06, 0.075, 0.095), roughness=0.38, metallic=0.70)
        m_a = _make_satin_silicone_material("LabHoseAmber", (0.56, 0.17, 0.03), use_strain_vc=True, roughness=0.24, sss=0.22)
        m_b = _make_satin_silicone_material("LabHoseSage", (0.025, 0.22, 0.18), use_strain_vc=True, roughness=0.24, sss=0.20)

        ba_orig, bb_orig, b_axis = data["barb_a_orig"], data["barb_b_orig"], data["barb_axis"]
        _build_revolved_mesh("GlassBarbInlet", data["barb_s"], data["barb_r"], ba_orig, b_axis, m_glass)
        _build_revolved_mesh("GlassBarbOutlet", data["barb_s"], data["barb_r"], bb_orig, b_axis, m_glass)

        p_mid = 0.5 * (ba_orig + bb_orig) + np.array([0.0, 0.0, 0.015])
        c_dir = (bb_orig - ba_orig)
        c_dir = c_dir / np.linalg.norm(c_dir)
        c_rot = Vector(c_dir.tolist()).to_track_quat("Z", "Y").to_euler()
        bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.0155, depth=0.185, location=tuple(p_mid.tolist()), rotation=c_rot)
        jacket = bpy.context.active_object; jacket.data.polygons.foreach_set("use_smooth", [True]*len(jacket.data.polygons)); jacket.data.materials.append(m_glass)
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.0052, depth=0.255, location=tuple(p_mid.tolist()), rotation=c_rot)
        inner = bpy.context.active_object; inner.data.polygons.foreach_set("use_smooth", [True]*len(inner.data.polygons)); inner.data.materials.append(m_glass)

        # Machined beveled cast-iron retort base + stainless rod + clamp collar
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.085, 0.0075))
        r_base = bpy.context.active_object
        r_base.scale = (0.15, 0.095, 0.015)
        bpy.ops.object.transform_apply(scale=True)
        bev = r_base.modifiers.new("BevelEdge", type="BEVEL")
        bev.width = 0.0025; bev.segments = 3
        r_base.data.polygons.foreach_set("use_smooth", [True]*len(r_base.data.polygons))
        r_base.data.materials.append(m_base)

        bpy.ops.mesh.primitive_cylinder_add(vertices=36, radius=0.0055, depth=0.31, location=(0.0, 0.085, 0.162))
        r_rod = bpy.context.active_object; r_rod.data.polygons.foreach_set("use_smooth", [True]*len(r_rod.data.polygons)); r_rod.data.materials.append(m_steel)
        bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.0042, depth=0.088, location=(0.0, 0.044, float(p_mid[2])), rotation=(math.pi / 2.0, 0.0, 0.0))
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
            _update_mesh_vertices(obj_a, data["Va"][fi], strain_vals=sa, strain_max=0.68, base_rgb=(0.56, 0.17, 0.03), peak_rgb=(0.48, 0.025, 0.015))
            _update_mesh_vertices(obj_b, data["Vb"][fi], strain_vals=sb, strain_max=0.68, base_rgb=(0.025, 0.22, 0.18), peak_rgb=(0.46, 0.04, 0.025))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)

    elif scene_name in ("coltraro_fold", "coltraro_fold_tight", "coltraro_twist"):
        # True ACM TOG Pure-White Studio 3-Way Real MoCap Comparison (GT Left | Grinspun C0 Center | Ours C1 Right)!
        is_fold = scene_name in ("coltraro_fold", "coltraro_fold_tight")
        is_tight = (scene_name == "coltraro_fold_tight")
        gt_V = data["fold_gt_V"] if is_fold else data["twist_gt_V"]
        c0_V = data["fold_c0_V"] if is_fold else data["twist_c0_V"]
        c1_V = data["fold_c1_V"] if is_fold else data["twist_c1_V"]
        c1_F = data["fold_c1_F"] if is_fold else data["twist_c1_F"]
        co_F = data["fold_coarse_F"] if is_fold else data["twist_coarse_F"]

        # Center dataset around origin and place 3 cloth sheets cleanly side-by-side along X!
        ctr = np.median(gt_V.reshape(-1, 3), axis=0)
        z_fl = float(data["fold_z_table"] - ctr[2]) if is_fold else float(gt_V[:, :, 2].min() - ctr[2] - 0.10)
        gt_c = gt_V - ctr[None, None, :]
        c0_c = c0_V - ctr[None, None, :]
        c1_c = c1_V - ctr[None, None, :]
        span_x = float(np.ptp(gt_c[:, :, 0]))
        sep = max(0.47, span_x * 1.03) if is_tight else max(0.58, span_x * 1.22)
        off_gt = (-sep, 0.0, 0.0)
        off_c0 = (0.0, 0.0, 0.0)
        off_c1 = (+sep, 0.0, 0.0)

        _setup_white_tog_studio(floor_z=z_fl - (0.002 if is_fold else 0.06), target_xyz=(0.0, 0.0, 0.02), scale=2.2 if is_tight else 2.4, transparent_bg=transparent_bg)
        # Tight close-up telephoto framing fills >70% frame height with dramatic tabletop crease contrast!
        if is_tight:
            eye_c = (0.30, -2.14, 0.78)
            tgt_c = (0.0, 0.01, -0.015)
            lens_c = 42.0
        else:
            eye_c = (0.36, -2.55, 0.92) if is_fold else (0.28, -2.45, 0.46)
            tgt_c = (0.0, 0.0, -0.02 if is_fold else 0.02)
            lens_c = 40.0
        cam_c = _setup_camera(eye_c, tgt_c, lens_mm=lens_c)

        # Crisp light-grey architectural matte tabletop slab so C0 arch shadow gap vs C1 flat contact is unmistakable!
        if is_fold:
            mat_tab = bpy.data.materials.new("MatteStoneTable")
            mat_tab.use_nodes = True
            tb = mat_tab.node_tree.nodes.get("Principled BSDF")
            tb.inputs["Base Color"].default_value = (0.72, 0.74, 0.78, 1.0)
            tb.inputs["Roughness"].default_value = 0.72
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0.0, 0.0, z_fl - 0.012))
            slab = bpy.context.active_object
            slab.scale = (sep * 3.05, 0.78, 0.022)
            bpy.ops.object.transform_apply(scale=True)
            bv = slab.modifiers.new("TableBevel", type="BEVEL")
            bv.width = 0.004; bv.segments = 2
            slab.data.materials.append(mat_tab)

        m_gt = _make_fine_woven_linen_material("MoCapGTCloth", color_a=(0.04, 0.15, 0.34), color_b=(0.07, 0.21, 0.42), weave_scale=120.0)
        m_c0 = _make_fine_woven_linen_material("GrinspunC0Cloth", color_a=(0.44, 0.05, 0.04), color_b=(0.54, 0.09, 0.07), weave_scale=120.0)
        m_c1 = _make_fine_woven_linen_material("OursC1Cloth", color_a=(0.02, 0.21, 0.14), color_b=(0.04, 0.28, 0.20), weave_scale=150.0)
        m_pin = _make_metal_material("MoCapMarkerBrass", (0.78, 0.50, 0.12), roughness=0.18)

        # GT exact marker mesh (keeps brass pins 100% attached to corners!), C0 faceted, Ours C1 silky 25x25 bicubic!
        obj_gt = _create_mesh_object("ColtraroGT", gt_c[0], co_F, m_gt, offset_xyz=off_gt, smooth=True, solidify_m=0.0024)
        obj_c0 = _create_mesh_object("ColtraroC0", c0_c[0], co_F, m_c0, offset_xyz=off_c0, smooth=False, solidify_m=0.0024)
        obj_c1 = _create_mesh_object("ColtraroC1", c1_c[0], c1_F, m_c1, offset_xyz=off_c1, smooth=True, solidify_m=0.0024)

        # Real optical MoCap reflective tracking spheres along the top gripped hem on all 3 sheets
        pin_objs = []
        for off_p in (off_gt, off_c0, off_c1):
            row_pins = []
            for k in range(5):
                bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=0.0085, location=(0.0, 0.0, 0.0))
                sp = bpy.context.active_object
                sp.data.polygons.foreach_set("use_smooth", [True] * len(sp.data.polygons))
                sp.data.materials.append(m_pin)
                row_pins.append(sp)
            pin_objs.append((off_p, row_pins))

        n_tot = len(gt_c)
        kf_c = (n_tot - 4) if is_fold else min(65, n_tot - 1)
        f_list = [kf_c] if keyframe_only else list(range(0, n_tot, frame_stride))
        for out_i, fi in enumerate(f_list):
            _apply_orbit(cam_c, eye_c, tgt_c, out_i, len(f_list))
            _update_mesh_vertices(obj_gt, gt_c[fi], offset_xyz=off_gt)
            _update_mesh_vertices(obj_c0, c0_c[fi], offset_xyz=off_c0)
            _update_mesh_vertices(obj_c1, c1_c[fi], offset_xyz=off_c1)
            for (ox, oy, oz), row_pins in pin_objs:
                for k, sp in enumerate(row_pins):
                    p = gt_c[fi, k]
                    sp.location = (float(p[0] + ox), float(p[1] + oy), float(p[2] + oz))
            bpy.context.scene.render.filepath = str(out_dir / f"{scene_name}{kf_suffix}") if keyframe_only else str(frames_dir / f"frame_{out_i:04d}.png")
            bpy.ops.render.render(write_still=True)


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scene",
        choices=[
            "hero1", "hero1_kink_macro", "hero2", "hero4", "hero5",
            "hero6", "hero6_barb_macro", "coltraro_fold", "coltraro_fold_tight", "coltraro_twist",
        ],
        required=True,
    )
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--samples", type=int, default=36)
    parser.add_argument("--stride", type=int, default=1)
    parser.add_argument("--orbit-deg", type=float, default=0.0)
    parser.add_argument("--keyframe-only", action="store_true")
    parser.add_argument("--transparent-bg", action="store_true")
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    render_tog_scene(
        args.scene,
        args.cache,
        args.out_dir,
        width=args.width,
        height=args.height,
        samples=args.samples,
        frame_stride=args.stride,
        keyframe_only=args.keyframe_only,
        transparent_bg=args.transparent_bg,
        orbit_deg=args.orbit_deg,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
