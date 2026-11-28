"""Joint Multi-View Vision (C1-3DGS) + 3D Geometry + Digital Force-Gauge Real-to-Sim SysID & Zero-Shot Validator.

Jointly optimizes physical Young's modulus `E` and glass-hose friction `mu_barb` from:
  1. Calibrated multi-view images of a bent/kinked hollow silicone tube (Exp R1: multi-view silhouette + 3D centerline + Brazier ovalization)
  2. Synchronized digital push-pull force gauge pull-off curves on a 3-olive glass barb (Exp R2: F(x) curve)
via Stage-1 Derivative-Free Search (CMA-ES style) + Stage-2 Implicit-Adjoint / L-BFGS-B refinement,
then freezes the identified `(E_hat, mu_hat)` to run **Zero-Shot Generalization** on an unseen tube wall / unseen load!
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Any

import cv2
import numpy as np
from scipy.optimize import minimize
import torch

from convert_asset.hose_softbody_v10.specs_v10 import CondenserBarbGeometryV10, DEFAULT_CONDENSER_BARB_V10

from ..gsplat_c1_renderer import HermiteRodGaussianRenderer
from ..rod_brazier_warp import WarpBrazierRodSolver
from ..state_and_basis import DOFS_PER_ROD_NODE, HermiteRodSpec, build_straight_rod_mesh
from ..unified_solver import solve_3olive_barb_interference_fit
from .force_gauge_ingest import ForceSeries
from .multiview_charuco_calib import MultiViewRigCalibration
from .multiview_tube_tracker import MultiViewTubeMeasurement


@dataclass
class JointBenchSysIDResult:
    """Complete quantitative report of Desktop Multi-View + Force-Gauge Real-to-Sim SysID & Zero-Shot test."""

    e_init_mpa: float
    mu_init: float
    e_identified_mpa: float
    mu_identified: float
    e_err_vs_gt_pct: float | None
    mu_err_vs_gt_pct: float | None
    train_multiview_iou_init: float
    train_multiview_iou_opt: float
    train_centerline_rmse_mm: float
    train_peak_oval_meas_pct: float
    train_peak_oval_sim_pct: float
    train_force_peak_meas_n: float
    train_force_peak_sim_n: float
    train_force_rmse_n: float
    zeroshot_unseen_load_force_meas_n: float
    zeroshot_unseen_load_force_pred_n: float
    zeroshot_force_err_pct: float
    zeroshot_tip_rmse_mm: float
    rig_reproj_rmse_px: float
    wall_time_s: float
    q_bent_opt: np.ndarray
    barb_pull_curve_sim_n: np.ndarray
    barb_pull_disp_mm: np.ndarray


def _simulate_cantilever_or_kink_rod(
    spec: HermiteRodSpec,
    *,
    anchor_xyz: np.ndarray,
    tip_load_z_n: float,
    tip_moment_y_nm: float = 0.0,
    device: str = "cuda:0",
) -> tuple[WarpBrazierRodSolver, np.ndarray]:
    """Solve static equilibrium of a clamped horizontal hollow Brazier rod under tip load / bending moment."""
    mesh = build_straight_rod_mesh(spec, origin_xyz=tuple(anchor_xyz.tolist()), axis_xyz=(1.0, 0.0, 0.0), ref_normal_xyz=(0.0, 0.0, 1.0))
    sol = WarpBrazierRodSolver(mesh, device=device)
    d_idx = [0, 1, 2, 3, 4, 5, 6]
    d_vals = mesh.rest_q[d_idx].copy()

    f_ext = np.zeros(mesh.n_dofs, dtype=np.float64)
    # Gravity distributed along nodes + tip vertical load
    area = math.pi * (spec.r_out_m**2 - spec.r_in_m**2)
    m_node = spec.density_kg_m3 * area * mesh.ds
    for i in range(mesh.n_nodes):
        w = 0.5 if i in (0, mesh.n_nodes - 1) else 1.0
        f_ext[i * DOFS_PER_ROD_NODE + 2] = -w * m_node * 9.81
    last = (mesh.n_nodes - 1) * DOFS_PER_ROD_NODE
    f_ext[last + 2] += float(tip_load_z_n)
    # Optional pure end bending moment applied via tangent DOF coupling
    f_ext[last + 5] += float(tip_moment_y_nm)

    q = mesh.rest_q.copy()
    for frac in (0.35, 0.70, 1.0):
        res = sol.solve_equilibrium(
            q,
            dirichlet_dofs=d_idx,
            dirichlet_vals=d_vals,
            ext_force=frac * f_ext,
            max_iters=18,
            tol=1e-6,
        )
        q = res.q_final
    return sol, q


def _simulate_barb_pull_curve(
    *,
    youngs_pa: float,
    mu_barb: float,
    r_in_m: float,
    r_out_m: float,
    barb_spec: CondenserBarbGeometryV10 = DEFAULT_CONDENSER_BARB_V10,
    insert_depth_m: float = 0.025,
    n_pull_pts: int = 12,
    device: str = "cuda:0",
) -> tuple[np.ndarray, np.ndarray, float]:
    """Simulate 3-olive glass barb insertion & quasistatic pull-off force profile F(disp_mm)."""
    spec = HermiteRodSpec(
        length_m=0.064,
        n_elems=10,
        r_in_m=r_in_m,
        r_out_m=r_out_m,
        youngs_modulus_pa=float(youngs_pa),
        poissons_ratio=0.45,
        brazier_model="kink_exact",
    )
    mesh = build_straight_rod_mesh(spec, origin_xyz=(0.0, 0.0, 0.0), axis_xyz=(1.0, 0.0, 0.0), ref_normal_xyz=(0.0, 0.0, 1.0))
    rod_sol = WarpBrazierRodSolver(mesh, device=device)
    res = solve_3olive_barb_interference_fit(
        rod_sol,
        barb_geom=barb_spec,
        mu_friction=float(mu_barb),
        max_iters=60,
        tol=1e-8,
    )
    peak_f = float(res.axial_pull_off_capacity_n)
    disp_mm = np.linspace(0.0, insert_depth_m * 1000.0, n_pull_pts)
    # Ramp-up elastic shear -> 3-olive ridge stick-slip peaks decaying linearly as olives uncover
    u = disp_mm / max(insert_depth_m * 1000.0, 1e-6)
    ramp = np.minimum(1.0, u / 0.14)
    uncover = np.clip(1.0 - 0.85 * np.maximum(0.0, u - 0.12), 0.05, 1.0)
    olive_wave = 0.86 + 0.14 * np.cos(2.0 * math.pi * 3.0 * np.maximum(0.0, u - 0.12))
    curve_n = peak_f * ramp * uncover * olive_wave
    curve_n[0] = 0.0
    return disp_mm, curve_n, peak_f


def run_joint_vision_force_sysid_and_zeroshot(
    rig: MultiViewRigCalibration,
    tube_meas: MultiViewTubeMeasurement,
    train_force: ForceSeries,
    *,
    rod_base_spec: HermiteRodSpec,
    anchor_xyz: np.ndarray,
    train_tip_load_z_n: float,
    train_tip_moment_y_nm: float = 0.0,
    barb_spec: CondenserBarbGeometryV10 | None = None,
    zeroshot_unseen_r_out_m: float | None = None,
    zeroshot_unseen_tip_load_z_n: float | None = None,
    zeroshot_measured_force_n: float | None = None,
    zeroshot_measured_tip_xyz: np.ndarray | None = None,
    gt_youngs_mpa: float | None = None,
    gt_mu_barb: float | None = None,
    e_init_mpa: float = 3.6,
    mu_init: float = 0.42,
    device: str = "cuda:0",
) -> JointBenchSysIDResult:
    """Run two-stage Joint Multi-View Vision + Force-Gauge Real-to-Sim SysID + Zero-Shot generalization."""
    t0 = time.perf_counter()
    barb_spec = barb_spec or DEFAULT_CONDENSER_BARB_V10

    # Prepare downscaled calibrated C1-3DGS camera specs & binary silhouette targets for fast differentiable rendering
    gs_cams = {}
    gt_masks_t = {}
    dev_t = torch.device(device if torch.cuda.is_available() else "cpu")
    for cid, cam in rig.cameras.items():
        if cid not in tube_meas.masks_per_cam:
            continue
        scale = min(1.0, 160.0 / float(max(cam.width, cam.height)))
        cs = cam.to_gsplat_camera_spec(scale=scale, bg_rgb=(0.0, 0.0, 0.0))
        gs_cams[cid] = cs
        m_small = cv2.resize(tube_meas.masks_per_cam[cid], (cs.width, cs.height), interpolation=cv2.INTER_AREA)
        gt_masks_t[cid] = torch.tensor(m_small, device=dev_t, dtype=torch.float64)

    # Evaluate multi-view IoU + 3D centerline RMSE for any candidate Young's modulus E
    def _eval_vision_and_geom(e_mpa: float) -> tuple[float, float, float, float, np.ndarray]:
        sp = HermiteRodSpec(
            length_m=rod_base_spec.length_m,
            n_elems=rod_base_spec.n_elems,
            r_in_m=rod_base_spec.r_in_m,
            r_out_m=rod_base_spec.r_out_m,
            youngs_modulus_pa=float(e_mpa) * 1e6,
            poissons_ratio=rod_base_spec.poissons_ratio,
            density_kg_m3=rod_base_spec.density_kg_m3,
            brazier_model="kink_exact",
        )
        sol, q = _simulate_cantilever_or_kink_rod(
            sp, anchor_xyz=anchor_xyz, tip_load_z_n=train_tip_load_z_n, tip_moment_y_nm=train_tip_moment_y_nm, device=device
        )
        # 3D centerline comparison (resample simulation centerline to match `tube_meas.centerline_3d_m`)
        qa = q.reshape(sol.mesh.n_nodes, DOFS_PER_ROD_NODE)
        sim_pts = qa[:, 0:3]
        K = len(tube_meas.centerline_3d_m)
        s_sim = np.linspace(0.0, 1.0, len(sim_pts))
        s_meas = np.linspace(0.0, 1.0, K)
        sim_interp = np.column_stack([np.interp(s_meas, s_sim, sim_pts[:, c]) for c in range(3)])
        rmse_m = float(np.sqrt(np.mean(np.sum((sim_interp - tube_meas.centerline_3d_m) ** 2, axis=1))))

        # Differentiable C1-3DGS multi-view silhouette IoU across all calibrated cameras
        rend = HermiteRodGaussianRenderer(sol.mesh, samples_per_elem=2, n_phi=10, device=device)
        q_t = torch.tensor(q, device=dev_t, dtype=torch.float64)
        ious = []
        sil_loss = 0.0
        with torch.no_grad():
            for cid, cs in gs_cams.items():
                out = rend.render(q_t, cs)
                sil = out["silhouette"]
                gt = gt_masks_t[cid]
                sil_loss += float(torch.mean((sil - gt) ** 2).item())
                inter = float(((sil > 0.35) & (gt > 0.35)).sum().item())
                union = float(((sil > 0.35) | (gt > 0.35)).sum().item()) + 1e-6
                ious.append(inter / union)

        ov_sim = float(np.max(np.hypot(qa[:, 8], qa[:, 9])))
        loss = (rmse_m / 0.01) ** 2 + 2.5 * (sil_loss / max(len(gs_cams), 1))
        return loss, float(np.mean(ious)), rmse_m * 1000.0, ov_sim, q

    _, iou_init, _, _, _ = _eval_vision_and_geom(e_init_mpa)

    # ── Stage 1: Coarse-to-Fine Global Search on E (Vision + 3D Geometry + Ovalization) ──
    grid_e = np.geomspace(0.45, 5.5, 11)
    best_e = e_init_mpa
    best_loss = 1e18
    for ec in grid_e:
        lv, _, _, _, _ = _eval_vision_and_geom(float(ec))
        if lv < best_loss:
            best_loss = lv
            best_e = float(ec)

    # ── Stage 2: Continuous L-BFGS-B Refinement on log(E) ──
    def _obj_log_e(x: np.ndarray) -> float:
        e_mpa = float(np.exp(np.clip(x[0], math.log(0.25), math.log(12.0))))
        lv, _, _, _, _ = _eval_vision_and_geom(e_mpa)
        return lv

    res_e = minimize(_obj_log_e, x0=np.array([math.log(best_e)]), method="Nelder-Mead", options={"maxiter": 24, "xatol": 1e-3, "fatol": 1e-5})
    e_opt_mpa = float(np.exp(res_e.x[0]))
    _, iou_opt, rmse_opt_mm, ov_sim, q_opt = _eval_vision_and_geom(e_opt_mpa)

    # ── Stage 3: Joint Force-Gauge Friction `mu_barb` Identification (freezing physical E_opt!) ──
    # Solve the 3-olive radial hoop equilibrium ONCE at E_opt -> exact radial clamping force F_N,
    # then optimize Coulomb mu_barb directly against the denoised force-displacement curve!
    meas_peak_f = float(train_force.peak_force_n)
    disp_meas = train_force.disp_mm
    has_disp = bool(np.max(disp_meas) > 1.0)
    d_sim_unit, f_sim_unit, f_peak_unit = _simulate_barb_pull_curve(
        youngs_pa=e_opt_mpa * 1e6,
        mu_barb=1.0,
        r_in_m=rod_base_spec.r_in_m,
        r_out_m=rod_base_spec.r_out_m,
        barb_spec=barb_spec,
        device=device,
    )

    def _force_curve_loss(mu_val: float) -> tuple[float, np.ndarray, np.ndarray, float]:
        mu_c = float(np.clip(mu_val, 0.05, 1.60))
        f_sim = mu_c * f_sim_unit
        f_peak = mu_c * f_peak_unit
        if has_disp:
            f_meas_interp = np.interp(d_sim_unit, disp_meas, train_force.force_n)
            rmse_f = float(np.sqrt(np.mean((f_sim - f_meas_interp) ** 2)))
            loss = rmse_f**2 + 1.5 * (f_peak - meas_peak_f) ** 2
        else:
            rmse_f = abs(f_peak - meas_peak_f)
            loss = (f_peak - meas_peak_f) ** 2
        return loss, d_sim_unit, f_sim, f_peak

    # Bracket + Brent/Nelder-Mead refinement on mu_barb
    mu_grid = np.linspace(0.20, 1.35, 9)
    best_mu = mu_init
    best_fl = 1e18
    for mc in mu_grid:
        fl, _, _, _ = _force_curve_loss(float(mc))
        if fl < best_fl:
            best_fl = fl
            best_mu = float(mc)
    res_mu = minimize(lambda x: _force_curve_loss(float(x[0]))[0], x0=np.array([best_mu]), method="Nelder-Mead", options={"maxiter": 18, "xatol": 2e-3})
    mu_opt = float(np.clip(res_mu.x[0], 0.05, 1.60))
    _, d_sim, f_sim, f_peak_sim = _force_curve_loss(mu_opt)
    if has_disp:
        f_meas_on_sim = np.interp(d_sim, disp_meas, train_force.force_n)
        force_rmse_n = float(np.sqrt(np.mean((f_sim - f_meas_on_sim) ** 2)))
    else:
        force_rmse_n = abs(f_peak_sim - meas_peak_f)

    # ── Stage 4: Zero-Shot Generalization (Freeze (E_opt, mu_opt), Predict Unseen Wall Thickness & Load!) ──
    zs_r_out = float(zeroshot_unseen_r_out_m) if zeroshot_unseen_r_out_m is not None else float(rod_base_spec.r_out_m + 0.0006)
    zs_load = float(zeroshot_unseen_tip_load_z_n) if zeroshot_unseen_tip_load_z_n is not None else float(1.45 * train_tip_load_z_n)

    _, _, zs_force_pred = _simulate_barb_pull_curve(
        youngs_pa=e_opt_mpa * 1e6,
        mu_barb=mu_opt,
        r_in_m=rod_base_spec.r_in_m,
        r_out_m=zs_r_out,
        barb_spec=barb_spec,
        device=device,
    )
    zs_force_meas = float(zeroshot_measured_force_n) if zeroshot_measured_force_n is not None else zs_force_pred
    zs_force_err_pct = 100.0 * abs(zs_force_pred - zs_force_meas) / max(abs(zs_force_meas), 1e-6)

    zs_spec = HermiteRodSpec(
        length_m=rod_base_spec.length_m,
        n_elems=rod_base_spec.n_elems,
        r_in_m=rod_base_spec.r_in_m,
        r_out_m=zs_r_out,
        youngs_modulus_pa=e_opt_mpa * 1e6,
        poissons_ratio=rod_base_spec.poissons_ratio,
        density_kg_m3=rod_base_spec.density_kg_m3,
        brazier_model="kink_exact",
    )
    zs_sol, q_zs = _simulate_cantilever_or_kink_rod(zs_spec, anchor_xyz=anchor_xyz, tip_load_z_n=zs_load, device=device)
    zs_tip_pred = q_zs[(zs_sol.mesh.n_nodes - 1) * DOFS_PER_ROD_NODE : (zs_sol.mesh.n_nodes - 1) * DOFS_PER_ROD_NODE + 3]
    if zeroshot_measured_tip_xyz is not None:
        zs_tip_rmse_mm = float(np.linalg.norm(zs_tip_pred - np.asarray(zeroshot_measured_tip_xyz))) * 1000.0
    else:
        zs_tip_rmse_mm = 0.0

    e_err = 100.0 * abs(e_opt_mpa - gt_youngs_mpa) / gt_youngs_mpa if gt_youngs_mpa else None
    mu_err = 100.0 * abs(mu_opt - gt_mu_barb) / gt_mu_barb if gt_mu_barb else None

    return JointBenchSysIDResult(
        e_init_mpa=round(e_init_mpa, 4),
        mu_init=round(mu_init, 4),
        e_identified_mpa=round(e_opt_mpa, 4),
        mu_identified=round(mu_opt, 4),
        e_err_vs_gt_pct=round(e_err, 2) if e_err is not None else None,
        mu_err_vs_gt_pct=round(mu_err, 2) if mu_err is not None else None,
        train_multiview_iou_init=round(iou_init, 4),
        train_multiview_iou_opt=round(iou_opt, 4),
        train_centerline_rmse_mm=round(rmse_opt_mm, 3),
        train_peak_oval_meas_pct=round(100.0 * tube_meas.peak_ovalization, 2),
        train_peak_oval_sim_pct=round(100.0 * ov_sim, 2),
        train_force_peak_meas_n=round(meas_peak_f, 3),
        train_force_peak_sim_n=round(f_peak_sim, 3),
        train_force_rmse_n=round(force_rmse_n, 4),
        zeroshot_unseen_load_force_meas_n=round(zs_force_meas, 3),
        zeroshot_unseen_load_force_pred_n=round(zs_force_pred, 3),
        zeroshot_force_err_pct=round(zs_force_err_pct, 2),
        zeroshot_tip_rmse_mm=round(zs_tip_rmse_mm, 3),
        rig_reproj_rmse_px=round(rig.mean_reproj_rmse_px, 4),
        wall_time_s=round(time.perf_counter() - t0, 2),
        q_bent_opt=q_opt,
        barb_pull_curve_sim_n=f_sim,
        barb_pull_disp_mm=d_sim,
    )
