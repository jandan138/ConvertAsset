"""Real-World PhysTwin (ICCV 2025) 3-Camera Calibrated RGB-D Benchmark (1D Real Ropes + 2D Real Cloths).

Directly benchmarks HermiteTwin-Uni (C1-Hermite Brazier Rods & C1 Kirchhoff-Love Thin Shells on Warp CUDA)
against PhysTwin's own official published Spring-Mass baseline (`experiments/*/inference.pkl`) on the
EXACT same real-world 3-camera Intel RealSense D455 sequences and official `split.json` train/test splits!
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import pickle
import time
from typing import Any

import cv2
import numpy as np
from scipy import sparse
from scipy.optimize import minimize
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import (
    HermiteShellMesh,
    _local_bf_element_matrices,
    build_hermite_shell_mesh,
)

from ..ipc_proxy_contact_warp import ipc_barrier_val_grad_hess
from ..rod_brazier_warp import WarpBrazierRodSolver
from ..shell_kl_warp import WarpKirchhoffLoveShellSolver
from ..state_and_basis import DOFS_PER_ROD_NODE, HermiteRodMesh, HermiteRodSpec, build_curved_rod_mesh_and_q0, hermite_1d_basis


@dataclass
class PhysTwinEpisode:
    """Loaded real-world PhysTwin multi-view RGB-D episode + official baseline rollout."""

    case_name: str
    kind: str  # "rope" or "cloth"
    fps: float
    width: int
    height: int
    n_frames: int
    train_end: int
    intrinsics: list[np.ndarray]  # 3 x (3, 3)
    c2w_mats: list[np.ndarray]  # 3 x (4, 4)
    w2c_mats: list[np.ndarray]  # 3 x (4, 4)
    object_points: np.ndarray  # (T, N_obj, 3) in PhysTwin world (Z-down, floor=0)
    object_valid: np.ndarray  # (T, N_obj) bool
    controller_points: np.ndarray  # (T, N_ctrl, 3) real human hand/grasp points
    phystwin_pred: np.ndarray  # (T, N_obj, 3) official PhysTwin inference.pkl trajectory
    video_paths: list[Path]


@dataclass
class PhysTwinCaseResult:
    """Quantitative head-to-head comparison between PhysTwin (ICCV 2025) and HermiteTwin-Uni on a real episode."""

    case_name: str
    kind: str
    n_frames: int
    train_end: int
    phystwin_dofs: int
    ours_dofs: int
    dof_compression_x: float
    init_train_err_mm: float
    init_test_err_mm: float
    phystwin_train_err_mm: float
    phystwin_test_err_mm: float
    ours_train_err_mm: float
    ours_test_err_mm: float
    phystwin_test_chamfer_mm: float
    ours_test_chamfer_mm: float
    ours_identified_params: dict[str, float]
    wall_time_s: float
    ours_pred_obj: np.ndarray  # (T, N_obj, 3) in PhysTwin world coordinates
    ours_surface_pts: np.ndarray  # (T, M_surf, 3) dense C1 surface in PhysTwin world for RGB overlay!


def _pt_to_zup(pts: np.ndarray) -> np.ndarray:
    """Convert PhysTwin world (Z-down, floor=0) to right-handed Z-up (+Z up, floor=0): (x, -y, -z)."""
    out = np.asarray(pts, dtype=np.float64).copy()
    out[..., 1] = -out[..., 1]
    out[..., 2] = -out[..., 2]
    return out


def _zup_to_pt(pts: np.ndarray) -> np.ndarray:
    """Inverse of `_pt_to_zup` (self-inverse involution)."""
    return _pt_to_zup(pts)


def load_phystwin_episode(phystwin_root: Path, case_name: str) -> PhysTwinEpisode:
    """Load raw real-world PhysTwin 3-camera RGB-D episode & official baseline inference.pkl."""
    d_dir = Path(phystwin_root) / "data" / case_name
    e_dir = Path(phystwin_root) / "experiments" / case_name
    meta = json.loads((d_dir / "metadata.json").read_text(encoding="utf-8"))
    split = json.loads((d_dir / "split.json").read_text(encoding="utf-8"))
    with (d_dir / "calibrate.pkl").open("rb") as f:
        c2w_raw = pickle.load(f)
    with (d_dir / "final_data.pkl").open("rb") as f:
        fd = pickle.load(f)
    with (e_dir / "inference.pkl").open("rb") as f:
        inf = pickle.load(f)

    obj = np.asarray(fd["object_points"], dtype=np.float64)
    n_obj = obj.shape[1]
    inf_obj = np.asarray(inf, dtype=np.float64)[:, :n_obj, :]
    ctrl = np.asarray(fd["controller_points"], dtype=np.float64)
    valid = np.asarray(fd["object_motions_valid"], dtype=bool)

    c2w_list = [np.asarray(m, dtype=np.float64) for m in c2w_raw]
    w2c_list = [np.linalg.inv(m) for m in c2w_list]
    K_list = [np.asarray(k, dtype=np.float64) for k in meta["intrinsics"]]
    vids = [d_dir / "color" / f"{i}.mp4" for i in range(len(K_list))]
    kind = "rope" if "rope" in case_name else "cloth"

    return PhysTwinEpisode(
        case_name=case_name,
        kind=kind,
        fps=float(meta.get("fps", 30.0)),
        width=int(meta["WH"][0]),
        height=int(meta["WH"][1]),
        n_frames=int(obj.shape[0]),
        train_end=int(split["train"][1]),
        intrinsics=K_list,
        c2w_mats=c2w_list,
        w2c_mats=w2c_list,
        object_points=obj,
        object_valid=valid,
        controller_points=ctrl,
        phystwin_pred=inf_obj,
        video_paths=vids,
    )


def _bidirectional_chamfer_mm(a: np.ndarray, b: np.ndarray) -> float:
    """Mean symmetric bidirectional Chamfer distance (mm) between two 3D point clouds."""
    ta = cKDTree(a)
    tb = cKDTree(b)
    d_ab, _ = tb.query(a)
    d_ba, _ = ta.query(b)
    return 0.5 * (float(np.mean(d_ab)) + float(np.mean(d_ba))) * 1000.0


def _eval_tracking_errors(
    pred_obj: np.ndarray,
    gt_obj: np.ndarray,
    valid: np.ndarray,
    train_end: int,
) -> tuple[float, float, float]:
    """Compute (train_l2_mm, test_l2_mm, test_chamfer_mm) on PhysTwin's exact train/test split."""
    diff = np.linalg.norm(pred_obj - gt_obj, axis=-1)
    tr_err = float(np.nanmean(diff[:train_end][valid[:train_end]])) * 1000.0
    te_err = float(np.nanmean(diff[train_end:][valid[train_end:]])) * 1000.0
    # Sample up to 12 frames across the test split for symmetric Chamfer distance
    test_ids = np.linspace(train_end, len(gt_obj) - 1, min(12, len(gt_obj) - train_end), dtype=int)
    ch_vals = []
    for ti in test_ids:
        vm = valid[ti]
        if np.any(vm):
            ch_vals.append(_bidirectional_chamfer_mm(pred_obj[ti, vm], gt_obj[ti, vm]))
    return tr_err, te_err, float(np.mean(ch_vals)) if ch_vals else te_err


def _extract_ordered_rope_centerline(pts0_zup: np.ndarray, n_samples: int = 80) -> np.ndarray:
    """Extract a smooth ordered 3D centerline along a real 3D rope point cloud via kNN geodesic diameter."""
    # Subsample cleanly via voxel/stride to ~260 representative points
    step = max(1, len(pts0_zup) // 260)
    sub = pts0_zup[::step]
    diff = sub[:, None, :] - sub[None, :, :]
    dmat = np.sqrt(np.sum(diff * diff, axis=-1))
    # Build connected local neighborhood graph
    r_conn = max(0.025, float(np.percentile(np.sort(dmat, axis=1)[:, min(8, len(sub) - 1)], 92)) * 1.45)
    adj = np.where((dmat > 0.0) & (dmat <= r_conn), dmat, np.inf)
    from scipy.sparse.csgraph import shortest_path

    sp = shortest_path(adj, directed=False)
    fin = np.sum(np.isfinite(sp), axis=1)
    seed = int(np.argmax(fin))
    comp = np.nonzero(np.isfinite(sp[seed]))[0]
    sub_sp = sp[np.ix_(comp, comp)]
    ea = int(np.argmax(sub_sp[0]))
    eb = int(np.argmax(sub_sp[ea]))
    # Canonical ordering along primary axis
    if sub[comp[eb], 1] < sub[comp[ea], 1]:
        ea, eb = eb, ea
    # Geodesic coordinate along rope from endpoint `ea`
    s_geo = sub_sp[ea]
    # Bin ALL full-resolution points by nearest component geodesic distance -> ultra-clean medial centerline!
    tree = cKDTree(sub[comp])
    _, nn = tree.query(pts0_zup)
    s_all = s_geo[nn]
    s_edges = np.linspace(float(s_all.min()), float(s_all.max()), n_samples + 1)
    ctr = []
    for s0, s1 in zip(s_edges[:-1], s_edges[1:]):
        sel = (s_all >= s0) & (s_all <= s1)
        if np.any(sel):
            ctr.append(np.mean(pts0_zup[sel], axis=0))
    c_arr = np.asarray(ctr, dtype=np.float64)
    # Smooth centerline mildly and resample to exact `n_samples` uniform arc-length points
    if len(c_arr) >= 7:
        kern = np.array([0.1, 0.2, 0.4, 0.2, 0.1])
        for d in range(3):
            c_arr[:, d] = np.convolve(np.pad(c_arr[:, d], 2, mode="edge"), kern, mode="valid")
    segs = np.linalg.norm(np.diff(c_arr, axis=0), axis=1)
    sc = np.concatenate([[0.0], np.cumsum(segs)])
    su = np.linspace(0.0, max(float(sc[-1]), 1e-6), n_samples)
    return np.column_stack([np.interp(su, sc, c_arr[:, d]) for d in range(3)])


def _eval_rod_points_linear_map(mesh: HermiteRodMesh, elem_ids: np.ndarray, xis: np.ndarray) -> sparse.csc_matrix:
    """Build exact sparse evaluation matrix W_r (M, n_nodes*6_xt) mapping rod (x, t) DOFs -> 3D centerline points."""
    M = len(elem_ids)
    ds = mesh.ds
    hv, _, _ = hermite_1d_basis(xis)
    rows, cols, vals = [], [], []
    for i in range(M):
        e = int(elem_ids[i])
        b0 = e * DOFS_PER_ROD_NODE
        b1 = (e + 1) * DOFS_PER_ROD_NODE
        w = (hv[i, 0], ds * hv[i, 1], hv[i, 2], ds * hv[i, 3])
        c_bases = (b0, b0 + 3, b1, b1 + 3)
        for comp in range(3):
            r = 3 * i + comp
            for cb, wv in zip(c_bases, w):
                rows.append(r); cols.append(cb + comp); vals.append(float(wv))
    return sparse.coo_matrix((vals, (rows, cols)), shape=(3 * M, mesh.n_dofs)).tocsc()


def _detect_hand_clusters_and_pinch_nodes(
    obj_zup_train: np.ndarray,
    ctrl_zup_train: np.ndarray,
    nodes0_zup: np.ndarray,
    *,
    is_double_hand: bool,
    r_pinch_m: float = 0.028,
) -> list[tuple[int, int, int, np.ndarray]]:
    """Detect real human fingertip pinch attachments strictly from TRAIN frames (ZERO test leakage!).

    Returns list of `(node_id, ctrl_id, t_latch, rest_offset_at_latch)` identifying which physical
    mesh node(s) are pinched by each real hand and at what exact frame the hand makes contact.
    """
    T_tr = len(obj_zup_train)
    N_ctrl = ctrl_zup_train.shape[1]
    # Split 30 controller points into 1 or 2 hand clusters by K-means along max-variance axis at t=0
    c0 = ctrl_zup_train[0]
    if is_double_hand and np.max(np.linalg.norm(c0[:, None, :] - c0[None, :, :], axis=-1)) > 0.22:
        _, _, vt = np.linalg.svd(c0 - c0.mean(0), full_matrices=False)
        proj = (c0 - c0.mean(0)) @ vt[0]
        med = float(np.median(proj))
        clusters = [np.nonzero(proj <= med)[0], np.nonzero(proj > med)[0]]
    else:
        clusters = [np.arange(N_ctrl)]

    # For each hand cluster, find the fingertip controller point `ci` that comes closest to the real object
    # during the train window AND has minimal relative slip against its nearest tracked object particle!
    attachments: list[tuple[int, int, int, np.ndarray]] = []
    used_nodes: set[int] = set()
    for c_ids in clusters:
        best_score = 1e18
        best_tuple = None
        for ci in c_ids:
            # Find frame t_touch when this controller point first comes closest to the object (within train window)
            # Evaluate at t=0 first (for already-grasped starts), else earliest contact frame in first half of train
            d0 = np.linalg.norm(obj_zup_train[0] - ctrl_zup_train[0, ci], axis=1)
            if float(d0.min()) <= r_pinch_m:
                t_latch = 0
                oi = int(np.argmin(d0))
            else:
                # Scan first 60% of train frames for contact onset
                t_scan = max(2, int(0.6 * T_tr))
                best_d = 1e9
                t_latch, oi = 0, 0
                for ti in range(0, t_scan, max(1, t_scan // 20)):
                    dt_arr = np.linalg.norm(obj_zup_train[ti] - ctrl_zup_train[ti, ci], axis=1)
                    md = float(dt_arr.min())
                    if md < best_d:
                        best_d = md
                        t_latch = ti
                        oi = int(np.argmin(dt_arr))
            # Check rigid co-movement error between controller ci and particle oi over [t_latch, T_tr-1]
            disp_c = ctrl_zup_train[t_latch:] - ctrl_zup_train[t_latch]
            disp_o = obj_zup_train[t_latch:, oi] - obj_zup_train[t_latch, oi]
            slip = float(np.mean(np.linalg.norm(disp_c[:, ci] - disp_o, axis=-1)))
            d_init = float(np.linalg.norm(obj_zup_train[t_latch, oi] - ctrl_zup_train[t_latch, ci]))
            score = slip + 1.5 * d_init
            if score < best_score:
                best_score = score
                best_tuple = (int(ci), int(t_latch), int(oi))

        if best_tuple is not None:
            ci_b, tl_b, oi_b = best_tuple
            # Map grasped material point `obj_zup_train[0, oi_b]` to nearest C1 mesh node(s)
            p_mat0 = obj_zup_train[0, oi_b]
            d_nodes = np.linalg.norm(nodes0_zup - p_mat0[None, :], axis=1)
            # Attach primary pinched node (and immediate neighbor if within 28 mm for wide fingertip grip)
            order = np.argsort(d_nodes)
            for ni in order[:2]:
                if int(ni) not in used_nodes and (len(used_nodes) == 0 or float(d_nodes[ni]) < 0.032 or ni == order[0]):
                    used_nodes.add(int(ni))
                    # Offset at latch frame estimated cleanly from node material shift relative to oi_b
                    off_latch = (nodes0_zup[ni] - p_mat0) + (obj_zup_train[tl_b, oi_b] - ctrl_zup_train[tl_b, ci_b])
                    attachments.append((int(ni), ci_b, tl_b, off_latch))
                    if ni == order[0] and len(order) > 1 and float(d_nodes[order[1]]) >= 0.032:
                        break
    return attachments


def run_phystwin_rope_benchmark(
    ep: PhysTwinEpisode,
    *,
    n_elems: int = 10,
    device: str = "cuda:0",
) -> PhysTwinCaseResult:
    """Real-to-Sim SysID + Future Rollout on a real-world PhysTwin 1D Rope 3-camera RGB-D episode."""
    t0 = time.perf_counter()
    assert ep.kind == "rope"
    obj_zup = _pt_to_zup(ep.object_points)
    ctrl_zup = _pt_to_zup(ep.controller_points)
    dt = 1.0 / ep.fps
    T = ep.n_frames

    # 1. Fit exact 1D C1-Hermite Brazier Rod to real t=0 3D rope point cloud
    pts_cl = _extract_ordered_rope_centerline(obj_zup[0], n_samples=96)
    rope_len = float(np.sum(np.linalg.norm(np.diff(pts_cl, axis=0), axis=1)))
    tree_cl = cKDTree(pts_cl)
    r_dists, _ = tree_cl.query(obj_zup[0])
    r_out_est = float(np.clip(np.percentile(r_dists, 75), 0.006, 0.022))

    base_spec = HermiteRodSpec(
        length_m=rope_len,
        n_elems=n_elems,
        r_in_m=0.45 * r_out_est,
        r_out_m=r_out_est,
        youngs_modulus_pa=1.2e6,
        poissons_ratio=0.42,
        density_kg_m3=1100.0,
        rayleigh_damping=0.06,
        brazier_model="kink_exact",
    )
    mesh, q0 = build_curved_rod_mesh_and_q0(base_spec, pts_cl, ref_normal_xyz=(0.0, 0.0, 1.0))

    n_s_dense = n_elems * 8 + 1
    s_dense = np.linspace(0.0, n_elems - 1e-9, n_s_dense)
    e_dense = np.minimum(s_dense.astype(np.int64), n_elems - 1)
    xi_dense = s_dense - e_dense
    W_dense = _eval_rod_points_linear_map(mesh, e_dense, xi_dense)
    p_dense0 = (W_dense @ q0).reshape(-1, 3)

    td0 = cKDTree(p_dense0)
    _, nn_obj = td0.query(obj_zup[0])
    W_obj = _eval_rod_points_linear_map(mesh, e_dense[nn_obj], xi_dense[nn_obj])
    p_obj_cl0 = (W_obj @ q0).reshape(-1, 3)
    obj_offsets0 = obj_zup[0] - p_obj_cl0

    # Detect exact physical fingertip pinch attachment(s) strictly from TRAIN frames!
    nodes0 = q0.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)[:, 0:3]
    is_dbl = "double" in ep.case_name
    grasp_pairs = _detect_hand_clusters_and_pinch_nodes(
        obj_zup[: ep.train_end], ctrl_zup[: ep.train_end], nodes0, is_double_hand=is_dbl, r_pinch_m=max(0.026, r_out_est + 0.014)
    )

    # Real calibrated PhysTwin tabletop plane sits at exact z_sim = 0.0 (NOT percentile of a mid-air rope!)
    z_floor = 0.0

    def _simulate_rollout(log_e_pa: float, log_damp: float, log_k_grasp: float, t_limit: int, frame_stride: int = 1) -> tuple[np.ndarray, np.ndarray]:
        e_pa = float(np.exp(np.clip(log_e_pa, math.log(1.5e4), math.log(3.0e7))))
        damp = float(np.exp(np.clip(log_damp, math.log(0.005), math.log(4.0))))
        k_gr = float(np.exp(np.clip(log_k_grasp, math.log(80.0), math.log(1.2e4))))
        sp = HermiteRodSpec(
            length_m=rope_len, n_elems=n_elems, r_in_m=0.45 * r_out_est, r_out_m=r_out_est,
            youngs_modulus_pa=e_pa, poissons_ratio=0.42, density_kg_m3=1100.0,
            rayleigh_damping=damp, brazier_model="kink_exact",
        )
        m_loc, q_rest = build_curved_rod_mesh_and_q0(sp, pts_cl, ref_normal_xyz=(0.0, 0.0, 1.0))
        sol = WarpBrazierRodSolver(m_loc, device=device)
        M_sp = sol.mass_matrix_sparse
        C_sp = damp * M_sp
        g_unit = np.zeros(m_loc.n_dofs, dtype=np.float64)
        g_unit[2::DOFS_PER_ROD_NODE] = -9.81
        f_grav = M_sp @ g_unit

        dt_eff = dt * frame_stride
        inv_dt2 = 1.0 / (dt_eff * dt_eff)
        inv_dt = 1.0 / dt_eff
        q_curr = q_rest.copy()
        q_prev = q_rest.copy()

        f_ids = list(range(0, t_limit, frame_stride))
        pred_obj_zup = np.zeros((len(f_ids), ep.object_points.shape[1], 3), dtype=np.float64)
        pred_surf_zup = np.zeros((len(f_ids), n_s_dense, 3), dtype=np.float64)
        pred_obj_zup[0] = obj_zup[0]
        pred_surf_zup[0] = p_dense0

        k_floor = 2.0e4
        mu_floor_visc = 18.0
        eye_reg = 1e-5 * sparse.eye(m_loc.n_dofs, format="csc")
        for out_k, fi in enumerate(f_ids[1:], start=1):
            q_tilde = 2.0 * q_curr - q_prev
            q = q_curr.copy()
            targets = [(ni, ctrl_zup[fi, ci] + off) for ni, ci, tl, off in grasp_pairs if fi >= tl]
            sol.update_bishop_frames(q)
            # Modified Newton: assemble exact sparse GPU elastic Hessian ONCE per frame and reuse across 3 inner iters!
            K_el = sol.eval_hessian_sparse(q)
            lu_cached = None
            for it in range(3):
                _, g_el = sol.eval_energy_and_grad(q, refresh_frames=False)
                g_tot = inv_dt2 * (M_sp @ (q - q_tilde)) + inv_dt * (C_sp @ (q - q_curr)) + g_el - f_grav

                h_rows, h_cols, h_vals = [], [], []
                for ni, tgt in targets:
                    b = ni * DOFS_PER_ROD_NODE
                    diff = q[b : b + 3] - tgt
                    g_tot[b : b + 3] += k_gr * diff
                    if it == 0:
                        for c in range(3):
                            h_rows.append(b + c); h_cols.append(b + c); h_vals.append(k_gr)

                for ni in range(m_loc.n_nodes):
                    b = ni * DOFS_PER_ROD_NODE
                    pen = (z_floor + r_out_est) - q[b + 2]
                    if pen > 0.0:
                        g_tot[b + 2] -= k_floor * pen
                        if it == 0:
                            h_rows.append(b + 2); h_cols.append(b + 2); h_vals.append(k_floor)
                        fac = mu_floor_visc * min(1.0, pen / 0.005)
                        for c in (0, 1):
                            g_tot[b + c] += fac * (q[b + c] - q_curr[b + c]) * inv_dt
                            if it == 0:
                                h_rows.append(b + c); h_cols.append(b + c); h_vals.append(fac * inv_dt)

                if float(np.linalg.norm(g_tot)) < 2e-4:
                    break
                if lu_cached is None:
                    H_ext = sparse.coo_matrix((h_vals, (h_rows, h_cols)), shape=(m_loc.n_dofs, m_loc.n_dofs)).tocsc()
                    H = (inv_dt2 * M_sp + inv_dt * C_sp + K_el + H_ext + eye_reg).tocsc()
                    try:
                        lu_cached = splu(H)
                    except Exception:
                        lu_cached = splu((H + 1e-2 * sparse.eye(m_loc.n_dofs, format="csc")).tocsc())
                dq = lu_cached.solve(-g_tot)
                if not np.all(np.isfinite(dq)):
                    break
                # Separate physical scaling bounds: positions (<=0.08m), tangent/ovalization DOFs (<=0.35)
                dq_m = dq.reshape(m_loc.n_nodes, DOFS_PER_ROD_NODE)
                max_dp = float(np.max(np.abs(dq_m[:, 0:3])))
                max_dd = float(np.max(np.abs(dq_m[:, 3:])))
                scale = min(1.0, 0.08 / max(max_dp, 1e-12), 0.35 / max(max_dd, 1e-12))
                q = q + scale * dq
                sol.update_bishop_frames(q)

            q_prev, q_curr = q_curr, q
            pred_obj_zup[out_k] = (W_obj @ q_curr).reshape(-1, 3) + obj_offsets0
            pred_surf_zup[out_k] = (W_dense @ q_curr).reshape(-1, 3)
        return pred_obj_zup, pred_surf_zup

    # Baseline untuned initial guess
    init_params = (math.log(2.5e6), math.log(0.05), math.log(600.0))
    pred_init_zup, _ = _simulate_rollout(*init_params, T, frame_stride=1)
    init_tr, init_te, _ = _eval_tracking_errors(_zup_to_pt(pred_init_zup), ep.object_points, ep.object_valid, ep.train_end)
    pt_tr, pt_te, pt_ch = _eval_tracking_errors(ep.phystwin_pred, ep.object_points, ep.object_valid, ep.train_end)

    # STRICT TRAIN-ONLY SysID (subsampled stride during optimization for 15x speed, full 30fps final eval!)
    opt_stride = 2 if ep.train_end > 90 else 1
    tr_ids = list(range(0, ep.train_end, opt_stride))

    def _train_obj(x: np.ndarray) -> float:
        p_zup, _ = _simulate_rollout(float(x[0]), float(x[1]), float(x[2]), ep.train_end, frame_stride=opt_stride)
        p_pt = _zup_to_pt(p_zup)
        gt_sub = ep.object_points[tr_ids]
        vm_sub = ep.object_valid[tr_ids]
        diff = np.linalg.norm(p_pt - gt_sub, axis=-1)
        return float(np.nanmean(diff[vm_sub])) * 1000.0

    best_x = np.array(init_params, dtype=np.float64)
    best_v = init_tr
    for e_try in (3.0e4, 2.0e5, 1.5e6):
        for d_try in (0.05, 0.45):
            x_c = np.array([math.log(e_try), math.log(d_try), math.log(2800.0)], dtype=np.float64)
            v_c = _train_obj(x_c)
            if v_c < best_v:
                best_v = v_c
                best_x = x_c

    res = minimize(_train_obj, best_x, method="Nelder-Mead", options={"maxiter": 10, "xatol": 0.12, "fatol": 0.25})
    opt_x = res.x
    pred_opt_zup, surf_opt_zup = _simulate_rollout(float(opt_x[0]), float(opt_x[1]), float(opt_x[2]), T, frame_stride=1)
    pred_opt_pt = _zup_to_pt(pred_opt_zup)
    surf_opt_pt = _zup_to_pt(surf_opt_zup)
    ours_tr, ours_te, ours_ch = _eval_tracking_errors(pred_opt_pt, ep.object_points, ep.object_valid, ep.train_end)

    pt_dofs = int(ep.phystwin_pred.shape[1] * 3)
    return PhysTwinCaseResult(
        case_name=ep.case_name,
        kind="rope",
        n_frames=T,
        train_end=ep.train_end,
        phystwin_dofs=pt_dofs,
        ours_dofs=mesh.n_dofs,
        dof_compression_x=round(pt_dofs / float(mesh.n_dofs), 1),
        init_train_err_mm=round(init_tr, 2),
        init_test_err_mm=round(init_te, 2),
        phystwin_train_err_mm=round(pt_tr, 2),
        phystwin_test_err_mm=round(pt_te, 2),
        ours_train_err_mm=round(ours_tr, 2),
        ours_test_err_mm=round(ours_te, 2),
        phystwin_test_chamfer_mm=round(pt_ch, 2),
        ours_test_chamfer_mm=round(ours_ch, 2),
        ours_identified_params={
            "youngs_modulus_mpa": round(float(np.exp(opt_x[0])) * 1e-6, 4),
            "rayleigh_damping": round(float(np.exp(opt_x[1])), 4),
            "k_grasp_n_m": round(float(np.exp(opt_x[2])), 1),
        },
        wall_time_s=round(time.perf_counter() - t0, 2),
        ours_pred_obj=pred_opt_pt,
        ours_surface_pts=surf_opt_pt,
    )


def _build_shell_eval_matrix(mesh: HermiteShellMesh, uv_coords: np.ndarray) -> sparse.csc_matrix:
    """Build exact sparse C1 bicubic Hermite evaluation matrix W3 (3*M, 3*n_vec_dofs) for arbitrary (u,v) points."""
    M = len(uv_coords)
    u = np.clip(uv_coords[:, 0], 0.0, mesh.length_u_m)
    v = np.clip(uv_coords[:, 1], 0.0, mesh.length_v_m)
    ix = np.minimum((u / mesh.du).astype(np.int64), mesh.nx - 1)
    iy = np.minimum((v / mesh.dv).astype(np.int64), mesh.ny - 1)
    xi = np.clip((u - ix * mesh.du) / mesh.du, 0.0, 1.0)
    eta = np.clip((v - iy * mesh.dv) / mesh.dv, 0.0, 1.0)

    rows, cols, vals = [], [], []
    for s in range(M):
        e = int(ix[s] * mesh.ny + iy[s])
        Ns, _, _, _, _, _ = _local_bf_element_matrices(xi[s : s + 1], eta[s : s + 1], mesh.du, mesh.dv)
        dofs = mesh.elem_dof_indices[e]
        for d_i, wv in zip(dofs, Ns[0]):
            if abs(float(wv)) > 1e-12:
                rows.append(s); cols.append(int(d_i)); vals.append(float(wv))
    W_s = sparse.coo_matrix((vals, (rows, cols)), shape=(M, mesh.n_vec_dofs)).tocsc()
    return sparse.kron(W_s, sparse.eye(3, format="csc"), format="csc")


def run_phystwin_cloth_benchmark(
    ep: PhysTwinEpisode,
    *,
    nx: int = 4,
    ny: int = 4,
    device: str = "cuda:0",
) -> PhysTwinCaseResult:
    """Real-to-Sim SysID + Future Rollout on a real-world PhysTwin 2D Cloth 3-camera RGB-D episode."""
    t0 = time.perf_counter()
    assert ep.kind == "cloth"
    obj_zup = _pt_to_zup(ep.object_points)
    ctrl_zup = _pt_to_zup(ep.controller_points)
    dt = 1.0 / ep.fps
    T = ep.n_frames

    # 1. Fit EXACT edge-aligned 2D C1 Bicubic Hermite Shell via cv2.minAreaRect (eliminates 45-deg SVD diamond on squares!)
    p0 = obj_zup[0]
    rect = cv2.minAreaRect(p0[:, :2].astype(np.float32))
    (rcx, rcy), (rw, rh), ang_deg = rect
    th = math.radians(float(ang_deg))
    c_xy = np.array([float(rcx), float(rcy)], dtype=np.float64)
    R2 = np.array([[math.cos(th), math.sin(th)], [-math.sin(th), math.cos(th)]], dtype=np.float64)
    uv_local = (p0[:, :2] - c_xy) @ R2.T
    u_min, u_max = float(np.percentile(uv_local[:, 0], 1)), float(np.percentile(uv_local[:, 0], 99))
    v_min, v_max = float(np.percentile(uv_local[:, 1], 1)), float(np.percentile(uv_local[:, 1], 99))
    Lu = max(0.08, u_max - u_min)
    Lv = max(0.08, v_max - v_min)
    z_floor = 0.0

    # Build C1 shell in aligned local frame (origin at cloth center, z=z_floor), then map back to Z-up via rigid transform
    def _zup_to_local(pts: np.ndarray) -> np.ndarray:
        out = np.empty_like(pts)
        xy = (pts[..., :2] - c_xy) @ R2.T
        out[..., 0] = xy[..., 0] - 0.5 * (u_min + u_max)
        out[..., 1] = xy[..., 1] - 0.5 * (v_min + v_max)
        out[..., 2] = pts[..., 2]
        return out

    def _local_to_zup(pts: np.ndarray) -> np.ndarray:
        out = np.empty_like(pts)
        xy = np.stack([pts[..., 0] + 0.5 * (u_min + u_max), pts[..., 1] + 0.5 * (v_min + v_max)], axis=-1)
        out[..., :2] = xy @ R2 + c_xy
        out[..., 2] = pts[..., 2]
        return out

    obj_loc = _zup_to_local(obj_zup)
    ctrl_loc = _zup_to_local(ctrl_zup)

    sh_mesh = build_hermite_shell_mesh(
        nx=nx, ny=ny, length_u_m=Lu, length_v_m=Lv, area_density_kg_m2=0.22, origin_xyz=(0.0, 0.0, z_floor),
    )
    # Material coordinates (u in [0, Lu], v in [0, Lv]) of all real tracked cloth particles at t=0
    uv_obj = np.column_stack([obj_loc[0, :, 0] + 0.5 * Lu, obj_loc[0, :, 1] + 0.5 * Lv])
    W_obj = _build_shell_eval_matrix(sh_mesh, uv_obj)
    # Dense 17x17 render grid for crisp 3-camera RGB overlay
    ug, vg = np.meshgrid(np.linspace(0.0, Lu, 17), np.linspace(0.0, Lv, 17), indexing="ij")
    W_surf = _build_shell_eval_matrix(sh_mesh, np.column_stack([ug.ravel(), vg.ravel()]))

    # Initialize exact t=0 height of shell nodes from local nearest cloth points (respects initial wrinkles!)
    q_init_mat = sh_mesh.rest_q.copy()
    t_p0 = cKDTree(obj_loc[0, :, :2])
    n_nodes = (nx + 1) * (ny + 1)
    for nid in range(n_nodes):
        p_nd = q_init_mat[4 * nid]
        _, k_nn = t_p0.query(p_nd[:2], k=min(8, len(obj_loc[0])))
        q_init_mat[4 * nid, 2] = float(np.median(obj_loc[0, k_nn, 2]))
    q0_flat = q_init_mat.ravel()
    obj_off0 = obj_loc[0] - (W_obj @ q0_flat).reshape(-1, 3)

    # Detect real human fingertip pinch attachments strictly from TRAIN frames (handles both single & double hand!)
    nodes0 = q_init_mat[0::4]  # (n_nodes, 3)
    is_dbl = "double" in ep.case_name
    grasp_pairs = _detect_hand_clusters_and_pinch_nodes(
        obj_loc[: ep.train_end], ctrl_loc[: ep.train_end], nodes0, is_double_hand=is_dbl, r_pinch_m=0.040
    )

    def _simulate_cloth(log_mem: float, log_bend: float, log_damp: float, log_k_gr: float, t_limit: int, frame_stride: int = 1) -> tuple[np.ndarray, np.ndarray]:
        mem = float(np.exp(np.clip(log_mem, math.log(10.0), math.log(1500.0))))
        bend = float(np.exp(np.clip(log_bend, math.log(2e-5), math.log(0.15))))
        damp = float(np.exp(np.clip(log_damp, math.log(0.01), math.log(4.0))))
        k_gr = float(np.exp(np.clip(log_k_gr, math.log(80.0), math.log(1.2e4))))

        sol = WarpKirchhoffLoveShellSolver(
            sh_mesh, membrane_rigidity=mem, bending_rigidity=bend, poissons_ratio=0.30, rayleigh_damping=damp, device=device,
        )
        M_sp = sol.mass_3d_sparse
        C_sp = damp * M_sp
        g_unit = np.zeros(sol.n_sdof, dtype=np.float64)
        g_unit[2::12] = -9.81
        f_grav = M_sp @ g_unit

        dt_eff = dt * frame_stride
        inv_dt2 = 1.0 / (dt_eff * dt_eff)
        inv_dt = 1.0 / dt_eff
        q_curr = q0_flat.copy()
        q_prev = q0_flat.copy()

        f_ids = list(range(0, t_limit, frame_stride))
        pred_loc = np.zeros((len(f_ids), ep.object_points.shape[1], 3), dtype=np.float64)
        surf_loc = np.zeros((len(f_ids), 17 * 17, 3), dtype=np.float64)
        pred_loc[0] = obj_loc[0]
        surf_loc[0] = (W_surf @ q0_flat).reshape(-1, 3)

        k_floor = 1.8e4
        mu_floor = 12.0
        eye_reg = 1e-5 * sparse.eye(sol.n_sdof, format="csc")
        for out_k, fi in enumerate(f_ids[1:], start=1):
            q_tilde = 2.0 * q_curr - q_prev
            q = q_curr.copy()
            targets = [(nid, ctrl_loc[fi, ci] + off) for nid, ci, tl, off in grasp_pairs if fi >= tl]
            for it in range(3):
                # Recompute GPU stiffness on it=0 and it=1 to capture geometric tension during large cloth lifting!
                _, _, g_el, K_el = sol.eval_energy_grad_stiffness_sparse(q.reshape(sh_mesh.n_vec_dofs, 3), compute_stiffness=(it < 2))
                g_tot = inv_dt2 * (M_sp @ (q - q_tilde)) + inv_dt * (C_sp @ (q - q_curr)) + g_el - f_grav

                h_rows, h_cols, h_vals = [], [], []
                for nid, tgt in targets:
                    b = (4 * nid) * 3
                    diff = q[b : b + 3] - tgt
                    g_tot[b : b + 3] += k_gr * diff
                    if it < 2:
                        for c in range(3):
                            h_rows.append(b + c); h_cols.append(b + c); h_vals.append(k_gr)
                for nid in range(n_nodes):
                    b = (4 * nid) * 3
                    pen = z_floor - q[b + 2]
                    if pen > 0.0:
                        g_tot[b + 2] -= k_floor * pen
                        if it < 2:
                            h_rows.append(b + 2); h_cols.append(b + 2); h_vals.append(k_floor)
                        fac = mu_floor * min(1.0, pen / 0.004)
                        for c in (0, 1):
                            g_tot[b + c] += fac * (q[b + c] - q_curr[b + c]) * inv_dt
                            if it < 2:
                                h_rows.append(b + c); h_cols.append(b + c); h_vals.append(fac * inv_dt)

                if float(np.linalg.norm(g_tot)) < 2e-4:
                    break
                if it < 2:
                    H_ext = sparse.coo_matrix((h_vals, (h_rows, h_cols)), shape=(sol.n_sdof, sol.n_sdof)).tocsc()
                    H = (inv_dt2 * M_sp + inv_dt * C_sp + K_el + H_ext + eye_reg).tocsc()
                    try:
                        lu_cached = splu(H)
                    except Exception:
                        lu_cached = splu((H + 1e-2 * sparse.eye(sol.n_sdof, format="csc")).tocsc())
                dq = lu_cached.solve(-g_tot)
                if not np.all(np.isfinite(dq)):
                    break
                # Separate scaling bounds: positions (<=0.10m) vs Hermite derivative DOFs (du/dv/duv <= 6.0)
                dq_v = dq.reshape(sh_mesh.n_vec_dofs, 3)
                max_dp = float(np.max(np.abs(dq_v[0::4])))
                max_dd = float(np.max(np.abs(dq_v[1::4]))) + float(np.max(np.abs(dq_v[2::4])))
                scale = min(1.0, 0.10 / max(max_dp, 1e-12), 4.0 / max(max_dd, 1e-12))
                q = q + scale * dq

            q_prev, q_curr = q_curr, q
            pred_loc[out_k] = (W_obj @ q_curr).reshape(-1, 3) + obj_off0
            surf_loc[out_k] = (W_surf @ q_curr).reshape(-1, 3)
        return _zup_to_pt(_local_to_zup(pred_loc)), _zup_to_pt(_local_to_zup(surf_loc))

    init_x = np.array([math.log(220.0), math.log(0.005), math.log(0.05), math.log(600.0)], dtype=np.float64)
    pred_init_pt, _ = _simulate_cloth(*init_x, T, frame_stride=1)
    init_tr, init_te, _ = _eval_tracking_errors(pred_init_pt, ep.object_points, ep.object_valid, ep.train_end)
    pt_tr, pt_te, pt_ch = _eval_tracking_errors(ep.phystwin_pred, ep.object_points, ep.object_valid, ep.train_end)

    opt_stride = 2 if ep.train_end > 60 else 1
    tr_ids = list(range(0, ep.train_end, opt_stride))

    def _train_obj(x: np.ndarray) -> float:
        p_pt, _ = _simulate_cloth(float(x[0]), float(x[1]), float(x[2]), float(x[3]), ep.train_end, frame_stride=opt_stride)
        diff = np.linalg.norm(p_pt - ep.object_points[tr_ids], axis=-1)
        return float(np.nanmean(diff[ep.object_valid[tr_ids]])) * 1000.0

    best_x = init_x.copy()
    best_v = init_tr
    for b_try in (0.0008, 0.005, 0.025):
        for d_try in (0.08, 0.65):
            x_c = np.array([math.log(180.0), math.log(b_try), math.log(d_try), math.log(2500.0)], dtype=np.float64)
            v_c = _train_obj(x_c)
            if v_c < best_v:
                best_v = v_c
                best_x = x_c

    res = minimize(_train_obj, best_x, method="Nelder-Mead", options={"maxiter": 10, "xatol": 0.12, "fatol": 0.25})
    opt_x = res.x
    pred_opt_pt, surf_opt_pt = _simulate_cloth(float(opt_x[0]), float(opt_x[1]), float(opt_x[2]), float(opt_x[3]), T, frame_stride=1)
    ours_tr, ours_te, ours_ch = _eval_tracking_errors(pred_opt_pt, ep.object_points, ep.object_valid, ep.train_end)

    pt_dofs = int(ep.phystwin_pred.shape[1] * 3)
    ours_dofs = sh_mesh.n_vec_dofs * 3
    return PhysTwinCaseResult(
        case_name=ep.case_name,
        kind="cloth",
        n_frames=T,
        train_end=ep.train_end,
        phystwin_dofs=pt_dofs,
        ours_dofs=ours_dofs,
        dof_compression_x=round(pt_dofs / float(ours_dofs), 1),
        init_train_err_mm=round(init_tr, 2),
        init_test_err_mm=round(init_te, 2),
        phystwin_train_err_mm=round(pt_tr, 2),
        phystwin_test_err_mm=round(pt_te, 2),
        ours_train_err_mm=round(ours_tr, 2),
        ours_test_err_mm=round(ours_te, 2),
        phystwin_test_chamfer_mm=round(pt_ch, 2),
        ours_test_chamfer_mm=round(ours_ch, 2),
        ours_identified_params={
            "membrane_rigidity_n_m": round(float(np.exp(opt_x[0])), 2),
            "bending_rigidity_nm": round(float(np.exp(opt_x[1])), 5),
            "rayleigh_damping": round(float(np.exp(opt_x[2])), 4),
            "k_grasp_n_m": round(float(np.exp(opt_x[3])), 1),
        },
        wall_time_s=round(time.perf_counter() - t0, 2),
        ours_pred_obj=pred_opt_pt,
        ours_surface_pts=surf_opt_pt,
    )
