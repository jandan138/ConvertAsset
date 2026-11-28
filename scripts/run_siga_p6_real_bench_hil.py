"""Phase 6B Hardware-in-the-Loop (HIL) Blind Validation of the Desktop Multi-View + Force-Gauge Real-to-Sim Bench.

Zero-shortcut end-to-end verification:
  1. Generates the real printable A4 300-DPI ChArUco calibration mat (`hermitetwin_a4_charuco_300dpi.pdf/.png`).
  2. Simulates a HIDDEN ground-truth silicone tube (`E_true=1.45 MPa, mu_true=0.78`) + unseen thicker tube (`r_out=4.8 mm`)
     and writes a realistic noisy digital force-gauge CSV (with tare offset + Gaussian sensor noise).
  3. Uses Blender 4.4.3 Cycles OptiX to render 3 tabletop smartphone camera views of the printed ChArUco board and
     the bent hollow silicone tube (NO ground-truth camera matrices are handed to the calibration pipeline!).
  4. Runs the exact production `real_capture_bench` pipeline completely BLIND:
       ChArUco calibration -> flash sync test -> force CSV tare/denoise -> 3D centerline & Brazier ovalization
       triangulation -> Joint Vision + Force SysID -> Unseen Wall/Load Zero-Shot Generalization!
  5. Exports `siga_p6_real_bench_hil_summary.json` and a 6-panel publication proof figure.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any

import cv2
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from convert_asset.hose_softbody_v10.specs_v10 import DEFAULT_CONDENSER_BARB_V10
from convert_asset.hermitetwin_uni.real_capture_bench import (
    CharucoBoardSpec,
    ForceGaugeSample,
    calibrate_multiview_charuco,
    detect_flash_sync_frames,
    generate_printable_charuco_mat,
    load_force_csv,
    run_joint_vision_force_sysid_and_zeroshot,
    save_force_csv,
    save_rig_calibration,
    triangulate_multiview_tube_and_ovalization,
)
from convert_asset.hermitetwin_uni.real_capture_bench.real2sim_joint_sysid import (
    _simulate_barb_pull_curve,
    _simulate_cantilever_or_kink_rod,
)
from convert_asset.hermitetwin_uni.state_and_basis import DOFS_PER_ROD_NODE, HermiteRodSpec, evaluate_brazier_tube_surface

BLENDER_DEFAULT = Path(r"G:\my_program\blender-4.4.3-windows-x64\blender.exe")


_BLENDER_HIL_RENDER_SCRIPT = r'''
import argparse, json, math, sys
from pathlib import Path
import bpy
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
ap = argparse.ArgumentParser()
ap.add_argument("--scene-json", type=Path, required=True)
args = ap.parse_args(argv)
cfg = json.loads(args.scene_json.read_text(encoding="utf-8"))

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = int(cfg["samples"])
scene.cycles.use_denoising = True
scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
scene.cycles.max_bounces = 6
prefs = bpy.context.preferences.addons["cycles"].preferences
prefs.compute_device_type = "OPTIX"
prefs.get_devices()
for d in prefs.devices:
    d.use = (d.type == "OPTIX")
scene.cycles.device = "GPU"
scene.render.resolution_x = int(cfg["width"])
scene.render.resolution_y = int(cfg["height"])
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.view_settings.view_transform = "Standard"

# Bright clean neutral lab studio world (realistic tabletop capture lighting!)
world = bpy.data.worlds.new("BenchWorld")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.14, 0.16, 0.20, 1.0)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.85

def _add_light(name, loc, tgt, energy, size):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = energy
    ld.size = size
    lo = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(lo)
    lo.location = loc
    lo.rotation_euler = (Vector(tgt) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()

_add_light("Key", (0.25, -0.45, 0.70), (0.0, 0.0, 0.03), 12.0, 0.45)
_add_light("Fill", (-0.40, -0.35, 0.55), (0.0, 0.0, 0.03), 7.0, 0.55)
_add_light("Top", (0.0, 0.05, 0.85), (0.0, 0.0, 0.0), 8.0, 0.60)

# Matte neutral dark tabletop at Z=-0.001
bpy.ops.mesh.primitive_plane_add(size=1.4, location=(0.0, 0.0, -0.0012))
table = bpy.context.active_object
mt = bpy.data.materials.new("MatteTable")
mt.use_nodes = True
bs = mt.node_tree.nodes["Principled BSDF"]
bs.inputs["Base Color"].default_value = (0.04, 0.05, 0.07, 1.0)
bs.inputs["Roughness"].default_value = 0.90
bs.inputs["Specular IOR Level"].default_value = 0.05
table.data.materials.append(mt)

# Printable ChArUco board textured plane at Z=0 with exact board dimensions (board_w x board_h)
bw, bh = float(cfg["board_w"]), float(cfg["board_h"])
mesh_b = bpy.data.meshes.new("CharucoBoard")
verts_b = [(-0.5*bw, -0.5*bh, 0.0), (0.5*bw, -0.5*bh, 0.0), (0.5*bw, 0.5*bh, 0.0), (-0.5*bw, 0.5*bh, 0.0)]
mesh_b.from_pydata(verts_b, [], [(0, 1, 2, 3)])
uv_layer = mesh_b.uv_layers.new(name="UVMap")
for li, uv in enumerate([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]):
    uv_layer.data[li].uv = uv
obj_b = bpy.data.objects.new("CharucoBoard", mesh_b)
scene.collection.objects.link(obj_b)
mb = bpy.data.materials.new("CharucoMat")
mb.use_nodes = True
nt = mb.node_tree
nt.nodes.clear()
out_n = nt.nodes.new("ShaderNodeOutputMaterial")
bs_b = nt.nodes.new("ShaderNodeBsdfPrincipled")
bs_b.inputs["Roughness"].default_value = 0.98
bs_b.inputs["Specular IOR Level"].default_value = 0.0
tex = nt.nodes.new("ShaderNodeTexImage")
tex.image = bpy.data.images.load(cfg["board_tex"])
tex.interpolation = "Closest"
nt.links.new(tex.outputs["Color"], bs_b.inputs["Base Color"])
nt.links.new(bs_b.outputs["BSDF"], out_n.inputs["Surface"])
obj_b.data.materials.append(mb)

# Camera object
cd = bpy.data.cameras.new("Cam")
cd.sensor_width = 36.0
co = bpy.data.objects.new("Cam", cd)
scene.collection.objects.link(co)
scene.camera = co

def _set_cam(eye, tgt, lens_mm):
    cd.lens = float(lens_mm)
    co.location = Vector(eye)
    co.rotation_euler = (Vector(tgt) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()

# 1. Render Calibration images (board visible, tube absent)
calib_dir = Path(cfg["calib_dir"])
calib_dir.mkdir(parents=True, exist_ok=True)
for c in cfg["cameras"]:
    _set_cam(c["eye"], c["tgt"], c["lens_mm"])
    scene.render.filepath = str(calib_dir / f"{c['id']}_00.png")
    bpy.ops.render.render(write_still=True)

# 2. Hide ChArUco board, spawn hollow amber silicone tube + metallic clamp block at anchor
obj_b.hide_render = True
data = np.load(cfg["tube_npz"])
m_t = bpy.data.meshes.new("SiliconeTube")
m_t.from_pydata(data["V"].tolist(), [], data["F"].tolist())
for p in m_t.polygons:
    p.use_smooth = True
obj_t = bpy.data.objects.new("SiliconeTube", m_t)
scene.collection.objects.link(obj_t)
mtube = bpy.data.materials.new("AmberSilicone")
mtube.use_nodes = True
bst = mtube.node_tree.nodes["Principled BSDF"]
bst.inputs["Base Color"].default_value = (0.94, 0.52, 0.04, 1.0)
bst.inputs["Roughness"].default_value = 0.34
obj_t.data.materials.append(mtube)

# Dark neutral clamp stand at anchor (grey so HSV ignores it cleanly!)
anc = cfg["anchor_xyz"]
bpy.ops.mesh.primitive_cube_add(size=0.022, location=(anc[0] - 0.012, anc[1], anc[2]))
clamp = bpy.context.active_object
mc = bpy.data.materials.new("ClampMetal")
mc.use_nodes = True
mc.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.18, 0.20, 0.23, 1.0)
mc.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.7
clamp.data.materials.append(mc)

trial_dir = Path(cfg["trial_dir"])
trial_dir.mkdir(parents=True, exist_ok=True)
for c in cfg["cameras"]:
    _set_cam(c["eye"], c["tgt"], c["lens_mm"])
    scene.render.filepath = str(trial_dir / f"{c['id']}_00.png")
    bpy.ops.render.render(write_still=True)
'''


def _build_closed_tube_mesh(mesh_rod, q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Build smooth hollow silicone tube render mesh (outer + inner wall + end rims)."""
    n_phi = 28
    surf = evaluate_brazier_tube_surface(mesh_rod, q, samples_per_elem=4, n_phi=n_phi)
    n_s = len(surf["centerline"])
    vo = surf["vertices"].reshape(n_s, n_phi, 3)
    ctr = surf["centerline"][:, None, :]
    r_rat = float(mesh_rod.spec.r_in_m / max(mesh_rod.spec.r_out_m, 1e-6))
    vi = ctr + r_rat * (vo - ctr)
    V = np.vstack([vo.reshape(-1, 3), vi.reshape(-1, 3)]).astype(np.float32)
    off = n_s * n_phi
    tris = []
    for i in range(n_s - 1):
        for j in range(n_phi):
            jn = (j + 1) % n_phi
            a, b, c, d = i * n_phi + j, i * n_phi + jn, (i + 1) * n_phi + j, (i + 1) * n_phi + jn
            tris.append((a, c, d)); tris.append((a, d, b))
            tris.append((off + a, off + d, off + c)); tris.append((off + a, off + b, off + d))
    for j in range(n_phi):
        jn = (j + 1) % n_phi
        tris.append((j, off + j, off + jn)); tris.append((j, off + jn, jn))
        b = (n_s - 1) * n_phi
        tris.append((b + j, b + jn, off + b + jn)); tris.append((b + j, off + b + jn, off + b + j))
    F = np.asarray(tris, dtype=np.int32)
    return V, F


def run_hil_bench_validation(out_dir: Path, *, device: str = "cuda:0") -> dict[str, Any]:
    t0 = time.perf_counter()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate real printable A4 300-DPI ChArUco calibration mat
    board_spec = CharucoBoardSpec(squares_x=8, squares_y=6, square_length_m=0.032, marker_length_m=0.024)
    board_paths = generate_printable_charuco_mat(out_dir / "printable_charuco_mat", board_spec)

    # 2. Hidden Ground-Truth Standard Lab Condenser Hose (7mm ID) & 3-Olive Glass Barb Experiment
    E_TRUE_MPA = 1.45
    MU_TRUE = 0.78
    R_IN_M = 0.0035
    R_OUT_TRAIN_M = 0.0052
    R_OUT_ZEROSHOT_M = 0.0060
    L_TUBE_M = 0.165
    ANCHOR_XYZ = np.array([-0.082, 0.0, 0.135], dtype=np.float64)
    TIP_LOAD_TRAIN_N = -0.105
    TIP_LOAD_ZS_N = -0.165
    barb_spec = DEFAULT_CONDENSER_BARB_V10

    gt_spec = HermiteRodSpec(
        length_m=L_TUBE_M, n_elems=10, r_in_m=R_IN_M, r_out_m=R_OUT_TRAIN_M,
        youngs_modulus_pa=E_TRUE_MPA * 1e6, poissons_ratio=0.45, brazier_model="kink_exact",
    )
    sol_gt, q_gt = _simulate_cantilever_or_kink_rod(gt_spec, anchor_xyz=ANCHOR_XYZ, tip_load_z_n=TIP_LOAD_TRAIN_N, device=device)
    V_tube, F_tube = _build_closed_tube_mesh(sol_gt.mesh, q_gt)
    tube_npz = out_dir / "hil_hidden_gt_tube.npz"
    np.savez_compressed(tube_npz, V=V_tube, F=F_tube)

    # Ground-truth force-gauge pull-off curve + realistic USB sensor noise (tare drift + Gaussian jitter)
    rng = np.random.default_rng(2027)
    d_gt, f_gt_clean, f_peak_gt = _simulate_barb_pull_curve(
        youngs_pa=E_TRUE_MPA * 1e6, mu_barb=MU_TRUE, r_in_m=R_IN_M, r_out_m=R_OUT_TRAIN_M,
        barb_spec=barb_spec, n_pull_pts=40, device=device,
    )
    # Build realistic 50 Hz serial time series: 0.35s idle baseline + 2.4s steady pull + +0.08N tare offset + ±0.025N noise
    t_idle = np.linspace(0.0, 0.34, 18)
    t_pull = np.linspace(0.36, 2.76, 40)
    t_all = np.concatenate([t_idle, t_pull])
    f_all = np.concatenate([np.zeros_like(t_idle), f_gt_clean]) + 0.082 + rng.normal(0.0, 0.022, size=len(t_all))
    d_all = np.concatenate([np.zeros_like(t_idle), d_gt])
    train_force_csv = out_dir / "force_train_noisy.csv"
    save_force_csv(
        [ForceGaugeSample(time_s=float(t), force_n=float(f), disp_mm=float(d)) for t, f, d in zip(t_all, f_all, d_all)],
        train_force_csv,
    )

    # Ground-truth Zero-Shot unseen thicker-wall tube (r_out=4.8 mm, heavier load -0.215 N)
    _, _, f_zs_gt = _simulate_barb_pull_curve(
        youngs_pa=E_TRUE_MPA * 1e6, mu_barb=MU_TRUE, r_in_m=R_IN_M, r_out_m=R_OUT_ZEROSHOT_M,
        barb_spec=barb_spec, n_pull_pts=12, device=device,
    )
    zs_spec_gt = HermiteRodSpec(
        length_m=L_TUBE_M, n_elems=10, r_in_m=R_IN_M, r_out_m=R_OUT_ZEROSHOT_M,
        youngs_modulus_pa=E_TRUE_MPA * 1e6, poissons_ratio=0.45, brazier_model="kink_exact",
    )
    sol_zs_gt, q_zs_gt = _simulate_cantilever_or_kink_rod(zs_spec_gt, anchor_xyz=ANCHOR_XYZ, tip_load_z_n=TIP_LOAD_ZS_N, device=device)
    tip_zs_gt = q_zs_gt[(sol_zs_gt.mesh.n_nodes - 1) * DOFS_PER_ROD_NODE : (sol_zs_gt.mesh.n_nodes - 1) * DOFS_PER_ROD_NODE + 3]

    # 3. Render 3 Photorealistic Smartphone Views via Blender 4.4.3 Cycles OptiX
    blender_bin = str(BLENDER_DEFAULT) if BLENDER_DEFAULT.is_file() else (shutil.which("blender") or "blender")
    cam_defs = [
        {"id": "cam0_front", "eye": [0.00, -0.46, 0.25], "tgt": [0.0, 0.0, 0.055], "lens_mm": 36.0},
        {"id": "cam1_oblique", "eye": [0.34, -0.36, 0.27], "tgt": [0.0, 0.0, 0.055], "lens_mm": 36.0},
        {"id": "cam2_overhead", "eye": [-0.06, -0.14, 0.54], "tgt": [0.0, 0.0, 0.035], "lens_mm": 36.0},
    ]
    calib_dir = out_dir / "calib_imgs"
    trial_dir = out_dir / "trial_imgs"
    hil_cfg = {
        "samples": 36,
        "width": 960,
        "height": 540,
        "board_w": board_spec.board_width_m,
        "board_h": board_spec.board_height_m,
        "board_tex": str(board_paths["board_texture_png"]),
        "tube_npz": str(tube_npz),
        "anchor_xyz": ANCHOR_XYZ.tolist(),
        "calib_dir": str(calib_dir),
        "trial_dir": str(trial_dir),
        "cameras": cam_defs,
    }
    cfg_path = out_dir / "hil_blender_cfg.json"
    cfg_path.write_text(json.dumps(hil_cfg, indent=2), encoding="utf-8")
    b_script = out_dir / "_hil_render_worker.py"
    b_script.write_text(_BLENDER_HIL_RENDER_SCRIPT, encoding="utf-8")
    subprocess.run(
        [blender_bin, "--background", "--python", str(b_script), "--", "--scene-json", str(cfg_path)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # 4. BLIND Production Pipeline Execution (reads ONLY rendered PNGs + noisy force CSV!)
    # 4a. Flash Temporal Sync Verification (simulated +1/+2 frame async camera offsets @ 30fps)
    flash_seqs = {}
    for idx, c in enumerate(cam_defs):
        frames = [np.full((32, 32, 3), 25, dtype=np.uint8) for _ in range(15)]
        frames[4 + idx] = np.full((32, 32, 3), 245, dtype=np.uint8)
        flash_seqs[c["id"]] = frames
    sync_offsets = detect_flash_sync_frames(flash_seqs, fps=30.0)

    # 4b. Multi-view ChArUco Calibration (completely blind to Blender camera coordinates!)
    calib_inputs = {c["id"]: [calib_dir / f"{c['id']}_00.png"] for c in cam_defs}
    rig = calibrate_multiview_charuco(calib_inputs, board_spec, time_offsets_s=sync_offsets)
    rig_path = save_rig_calibration(rig, out_dir / "calibration_rig.json")

    # Verify recovered 3D camera center accuracy vs Blender true eye_xyz
    cam_pos_errs_mm = {}
    for c in cam_defs:
        err_mm = float(np.linalg.norm(rig.cameras[c["id"]].camera_center_world - np.asarray(c["eye"]))) * 1000.0
        cam_pos_errs_mm[c["id"]] = round(err_mm, 2)

    # 4c. Multi-View 3D Tube Centerline & Orthogonal-View Brazier Ovalization Triangulation
    trial_bgr = {c["id"]: cv2.imread(str(trial_dir / f"{c['id']}_00.png"), cv2.IMREAD_COLOR) for c in cam_defs}
    meas = triangulate_multiview_tube_and_ovalization(rig, trial_bgr, n_samples=28)

    # 4d. Load Noisy Force CSV + Joint Multi-View Vision + Force SysID & Zero-Shot Generalization
    f_series = load_force_csv(train_force_csv, tare_window_s=0.30, savgol_window=7, contact_threshold_n=0.08)
    rod_base = HermiteRodSpec(
        length_m=L_TUBE_M, n_elems=10, r_in_m=R_IN_M, r_out_m=R_OUT_TRAIN_M,
        youngs_modulus_pa=3.6e6, poissons_ratio=0.45, brazier_model="kink_exact",
    )
    sysid = run_joint_vision_force_sysid_and_zeroshot(
        rig,
        meas,
        f_series,
        rod_base_spec=rod_base,
        anchor_xyz=ANCHOR_XYZ,
        train_tip_load_z_n=TIP_LOAD_TRAIN_N,
        barb_spec=barb_spec,
        zeroshot_unseen_r_out_m=R_OUT_ZEROSHOT_M,
        zeroshot_unseen_tip_load_z_n=TIP_LOAD_ZS_N,
        zeroshot_measured_force_n=f_zs_gt,
        zeroshot_measured_tip_xyz=tip_zs_gt,
        gt_youngs_mpa=E_TRUE_MPA,
        gt_mu_barb=MU_TRUE,
        e_init_mpa=3.60,
        mu_init=0.42,
        device=device,
    )

    # 5. Render Crisp 6-Panel Academic Proof Figure
    fig_path = out_dir / "siga_p6_real_bench_hil_proof.png"
    fig, axes = plt.subplots(2, 3, figsize=(16.5, 9.6), dpi=150)
    fig.patch.set_facecolor("#0b1220")
    for ax in axes.ravel():
        ax.set_facecolor("#111b2e")
        ax.tick_params(colors="#cbd5e1", labelsize=9)
        for sp in ax.spines.values():
            sp.set_color("#334155")

    # Top row: 3 calibrated smartphone views with reprojected identified 3D centerline overlay!
    qa_opt = sysid.q_bent_opt.reshape(sol_gt.mesh.n_nodes, DOFS_PER_ROD_NODE)[:, 0:3]
    for i, c in enumerate(cam_defs):
        ax = axes[0, i]
        cid = c["id"]
        rgb = cv2.cvtColor(trial_bgr[cid], cv2.COLOR_BGR2RGB)
        # Blend faint ChArUco board inset in top-right corner
        cal_rgb = cv2.cvtColor(cv2.imread(str(calib_dir / f"{cid}_00.png")), cv2.COLOR_BGR2RGB)
        ih, iw = rgb.shape[:2]
        thumb = cv2.resize(cal_rgb, (iw // 3, ih // 3))
        rgb[10 : 10 + ih // 3, iw - iw // 3 - 10 : iw - 10] = thumb
        ax.imshow(rgb)
        cam = rig.cameras[cid]
        # Project triangulated 3D centerline (cyan dashed) and identified sim centerline (lime solid)
        for pts3, col, ls, lbl in [
            (meas.centerline_3d_m, "#38bdf8", "--", "Triangulated 3D"),
            (qa_opt, "#4ade80", "-", "Identified Sim (Ours)"),
        ]:
            uvs = []
            for p3 in pts3:
                pc = cam.R_wc @ p3 + cam.t_wc
                uv = (cam.K @ (pc / max(pc[2], 1e-6)))[:2]
                uvs.append(uv)
            uvs = np.asarray(uvs)
            ax.plot(uvs[:, 0], uvs[:, 1], color=col, linestyle=ls, linewidth=2.2, label=lbl)
        ax.set_title(
            f"{cid} · Reproj={cam.reproj_rmse_px:.2f} px · PoseErr={cam_pos_errs_mm[cid]:.1f} mm",
            color="#f8fafc", fontsize=10.5, fontweight="bold",
        )
        ax.legend(loc="lower left", fontsize=8, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")
        ax.set_xticks([]); ax.set_yticks([])

    # Bottom-left: 3D Centerline Comparison (X-Z plane)
    ax = axes[1, 0]
    qa_gt = q_gt.reshape(sol_gt.mesh.n_nodes, DOFS_PER_ROD_NODE)[:, 0:3]
    ax.plot(qa_gt[:, 0] * 1000, qa_gt[:, 2] * 1000, "w-", lw=2.5, label=f"Hidden GT (E={E_TRUE_MPA:.2f} MPa)")
    ax.plot(meas.centerline_3d_m[:, 0] * 1000, meas.centerline_3d_m[:, 2] * 1000, "o", color="#38bdf8", ms=4, label="3-Cam Triangulated 3D")
    ax.plot(qa_opt[:, 0] * 1000, qa_opt[:, 2] * 1000, "--", color="#4ade80", lw=2.3, label=f"Identified Ours (E={sysid.e_identified_mpa:.2f} MPa)")
    ax.set_title(f"3D Triangulation & Vision SysID (RMSE={sysid.train_centerline_rmse_mm:.2f} mm, IoU={sysid.train_multiview_iou_opt:.3f})", color="#f8fafc", fontsize=10, fontweight="bold")
    ax.set_xlabel("X (mm)", color="#cbd5e1"); ax.set_ylabel("Z (mm)", color="#cbd5e1")
    ax.grid(True, color="#1e293b", alpha=0.8)
    ax.legend(fontsize=8.2, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    # Bottom-center: Noisy USB Force-Gauge CSV vs Identified 3-Olive Barb Pull-Off Curve
    ax = axes[1, 1]
    pull_mask = f_series.disp_mm > 0.1
    ax.plot(f_series.disp_mm[pull_mask], f_series.force_raw_n[pull_mask], ".", color="#94a3b8", ms=4, alpha=0.75, label="Raw Noisy USB Force Gauge CSV")
    ax.plot(f_series.disp_mm[pull_mask], f_series.force_n[pull_mask], "-", color="#38bdf8", lw=2.0, label=f"SavGol Denoised (Peak={f_series.peak_force_n:.2f} N)")
    ax.plot(sysid.barb_pull_disp_mm, sysid.barb_pull_curve_sim_n, "--", color="#f59e0b", lw=2.4, label=f"Identified Sim (μ={sysid.mu_identified:.2f}, Peak={sysid.train_force_peak_sim_n:.2f} N)")
    ax.set_title(f"USB Force-Gauge Pull-Off SysID (RMSE={sysid.train_force_rmse_n:.3f} N)", color="#f8fafc", fontsize=10, fontweight="bold")
    ax.set_xlabel("Pull Displacement (mm)", color="#cbd5e1"); ax.set_ylabel("Pull-Off Force (N)", color="#cbd5e1")
    ax.grid(True, color="#1e293b", alpha=0.8)
    ax.legend(fontsize=8.0, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    # Bottom-right: Parameter Recovery & Zero-Shot Unseen Wall-Thickness Prediction Bar Chart
    ax = axes[1, 2]
    labels = ["E (MPa)\nTrain", "μ_barb\nTrain", "Pull-Off (N)\nTrain OD10.4", "Pull-Off (N)\nZero-Shot OD12.0"]
    gt_vals = [E_TRUE_MPA, MU_TRUE, f_peak_gt, f_zs_gt]
    pred_vals = [sysid.e_identified_mpa, sysid.mu_identified, sysid.train_force_peak_sim_n, sysid.zeroshot_unseen_load_force_pred_n]
    x = np.arange(len(labels))
    w = 0.34
    ax.bar(x - w / 2, gt_vals, w, color="#38bdf8", label="Hidden Physical GT")
    ax.bar(x + w / 2, pred_vals, w, color="#4ade80", label="Blind Identified / Zero-Shot")
    for xi, gv, pv in zip(x, gt_vals, pred_vals):
        ax.text(xi + w / 2, pv + 0.08, f"{pv:.2f}", ha="center", va="bottom", color="#e2e8f0", fontsize=8.5, fontweight="bold")
    ax.set_xticks(x); ax.set_xticklabels(labels, color="#cbd5e1", fontsize=8.5)
    ax.set_title(f"Blind SysID & Zero-Shot (E err={sysid.e_err_vs_gt_pct:.1f}%, μ err={sysid.mu_err_vs_gt_pct:.1f}%, ZS={sysid.zeroshot_force_err_pct:.1f}%)", color="#f8fafc", fontsize=10, fontweight="bold")
    ax.grid(True, axis="y", color="#1e293b", alpha=0.8)
    ax.legend(fontsize=8.2, facecolor="#0f172a", edgecolor="#334155", labelcolor="#e2e8f0")

    fig.suptitle(
        "HermiteTwin-Uni Phase 6B · Low-Cost (<$200) 3-Camera ChArUco + USB Force-Gauge Real-to-Sim Blind HIL Proof",
        color="#f8fafc", fontsize=13.5, fontweight="bold", y=0.985,
    )
    plt.tight_layout(rect=[0, 0, 1, 0.955])
    fig.savefig(str(fig_path), facecolor=fig.get_facecolor())
    plt.close(fig)

    summary = {
        "printable_charuco_mat": {k: str(v) for k, v in board_paths.items()},
        "calibration_rig_json": str(rig_path),
        "rig_mean_reproj_rmse_px": round(rig.mean_reproj_rmse_px, 4),
        "cam_pose_errors_mm": cam_pos_errs_mm,
        "flash_sync_offsets_s": sync_offsets,
        "hidden_gt": {"e_mpa": E_TRUE_MPA, "mu_barb": MU_TRUE, "zs_force_n": round(f_zs_gt, 3)},
        "identified": {
            "e_init_mpa": sysid.e_init_mpa,
            "mu_init": sysid.mu_init,
            "e_identified_mpa": sysid.e_identified_mpa,
            "mu_identified": sysid.mu_identified,
            "e_err_pct": sysid.e_err_vs_gt_pct,
            "mu_err_pct": sysid.mu_err_vs_gt_pct,
        },
        "vision_and_force_fit": {
            "train_multiview_iou_init": sysid.train_multiview_iou_init,
            "train_multiview_iou_opt": sysid.train_multiview_iou_opt,
            "train_centerline_rmse_mm": sysid.train_centerline_rmse_mm,
            "train_peak_oval_meas_pct": sysid.train_peak_oval_meas_pct,
            "train_peak_oval_sim_pct": sysid.train_peak_oval_sim_pct,
            "train_force_peak_meas_n": sysid.train_force_peak_meas_n,
            "train_force_peak_sim_n": sysid.train_force_peak_sim_n,
            "train_force_rmse_n": sysid.train_force_rmse_n,
        },
        "zeroshot_unseen_wall_and_load": {
            "unseen_r_out_mm": R_OUT_ZEROSHOT_M * 1000.0,
            "force_meas_n": sysid.zeroshot_unseen_load_force_meas_n,
            "force_pred_n": sysid.zeroshot_unseen_load_force_pred_n,
            "force_err_pct": sysid.zeroshot_force_err_pct,
            "tip_rmse_mm": sysid.zeroshot_tip_rmse_mm,
        },
        "proof_figure_png": str(fig_path),
        "wall_time_s": round(time.perf_counter() - t0, 2),
    }
    (out_dir / "siga_p6_real_bench_hil_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    res = run_hil_bench_validation(args.out_dir)
    print(json.dumps(res, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
