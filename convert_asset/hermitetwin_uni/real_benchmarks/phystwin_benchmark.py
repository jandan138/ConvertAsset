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
from scipy.interpolate import CubicSpline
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
    """Extract a smooth, noise-free 3D centerline along a real rope point cloud via kNN geodesic bins + cubic spline."""
    step = max(1, len(pts0_zup) // 260)
    sub = pts0_zup[::step]
    diff = sub[:, None, :] - sub[None, :, :]
    dmat = np.sqrt(np.sum(diff * diff, axis=-1))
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
    if sub[comp[eb], 1] < sub[comp[ea], 1]:
        ea, eb = eb, ea
    s_geo = sub_sp[ea]
    tree = cKDTree(sub[comp])
    _, nn = tree.query(pts0_zup)
    s_all = s_geo[nn]
    # Use ~22 coarse geodesic bins (each averaging ~50-70 points -> eliminates zig-zag depth noise inflation!)
    n_bins = min(22, max(8, n_samples))
    s_edges = np.linspace(float(s_all.min()), float(s_all.max()), n_bins + 1)
    ctr = []
    for s0, s1 in zip(s_edges[:-1], s_edges[1:]):
        sel = (s_all >= s0) & (s_all <= s1)
        if np.any(sel):
            ctr.append(np.mean(pts0_zup[sel], axis=0))
    c_arr = np.asarray(ctr, dtype=np.float64)
    if len(c_arr) >= 5:
        kern = np.array([0.15, 0.70, 0.15])
        for d in range(3):
            c_arr[:, d] = np.convolve(np.pad(c_arr[:, d], 1, mode="edge"), kern, mode="valid")
    segs = np.linalg.norm(np.diff(c_arr, axis=0), axis=1)
    sc = np.concatenate([[0.0], np.cumsum(segs)])
    keep = np.concatenate([[True], np.diff(sc) > 1e-6])
    sc, c_arr = sc[keep], c_arr[keep]
    su = np.linspace(0.0, max(float(sc[-1]), 1e-6), n_samples)
    if len(c_arr) >= 4:
        return CubicSpline(sc, c_arr, axis=0, bc_type="natural")(su)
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


def _kabsch_se3(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute optimal rigid SE(3) transform (R, c_src, c_dst) mapping src -> dst: R @ (x - c_src) + c_dst."""
    c_src = np.mean(src, axis=0)
    c_dst = np.mean(dst, axis=0)
    if len(src) < 3:
        return np.eye(3, dtype=np.float64), c_src, c_dst
    H = (src - c_src).T @ (dst - c_dst)
    U, _, Vt = np.linalg.svd(H)
    R = Vt.T @ U.T
    if float(np.linalg.det(R)) < 0.0:
        Vt[-1, :] *= -1.0
        R = Vt.T @ U.T
    return R, c_src, c_dst


def _split_hand_clusters(ctrl_zup: np.ndarray, is_double_hand: bool) -> list[np.ndarray]:
    """Split tracked controller points into 1 or 2 rigid hand clusters cleanly from frame 0."""
    c0 = ctrl_zup[0]
    if is_double_hand and float(np.max(np.linalg.norm(c0[:, None, :] - c0[None, :, :], axis=-1))) > 0.22:
        _, _, vt = np.linalg.svd(c0 - c0.mean(0), full_matrices=False)
        proj = (c0 - c0.mean(0)) @ vt[0]
        med = float(np.median(proj))
        return [np.nonzero(proj <= med)[0], np.nonzero(proj > med)[0]]
    return [np.arange(ctrl_zup.shape[1])]


def _detect_hand_clusters_and_pinch_nodes(
    obj_zup_train: np.ndarray,
    ctrl_zup_train: np.ndarray,
    nodes0_zup: np.ndarray,
    *,
    is_double_hand: bool,
    r_pinch_m: float = 0.028,
    max_nodes_per_hand: int = 1,
) -> list[tuple[int, np.ndarray, int, np.ndarray]]:
    """Detect real human fingertip pinch attachments strictly from TRAIN frames (ZERO test leakage!).

    Returns list of `(node_id, cluster_ctrl_ids, t_latch, local_pt_at_latch)` where the grasped node
    follows the exact SE(3) rigid hand cluster pose `(R_h(t), c_h(t))` computed via Kabsch SVD!
    """
    T_tr = len(obj_zup_train)
    clusters = _split_hand_clusters(ctrl_zup_train, is_double_hand)

    attachments: list[tuple[int, np.ndarray, int, np.ndarray]] = []
    used_nodes: set[int] = set()
    for c_ids in clusters:
        best_score = 1e18
        best_tuple = None
        for ci in c_ids:
            d0 = np.linalg.norm(obj_zup_train[0] - ctrl_zup_train[0, ci], axis=1)
            if float(d0.min()) <= r_pinch_m:
                t_latch = 0
                oi = int(np.argmin(d0))
            else:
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
            # Check rigid co-movement error between hand cluster SE(3) motion and tracked particle oi over train!
            c_ref = ctrl_zup_train[t_latch, c_ids]
            p_oi_l = obj_zup_train[t_latch, oi]
            err_acc = []
            step_t = max(1, (T_tr - t_latch) // 16)
            for ti in range(t_latch, T_tr, step_t):
                R_h, cs, cd = _kabsch_se3(c_ref, ctrl_zup_train[ti, c_ids])
                pred_oi = R_h @ (p_oi_l - cs) + cd
                err_acc.append(float(np.linalg.norm(pred_oi - obj_zup_train[ti, oi])))
            slip = float(np.mean(err_acc)) if err_acc else 0.0
            d_init = float(np.linalg.norm(obj_zup_train[t_latch, oi] - ctrl_zup_train[t_latch, ci]))
            score = slip + 1.2 * d_init
            if score < best_score:
                best_score = score
                best_tuple = (int(ci), int(t_latch), int(oi))

        if best_tuple is not None:
            ci_b, tl_b, oi_b = best_tuple
            p_mat0 = obj_zup_train[0, oi_b]
            d_nodes = np.linalg.norm(nodes0_zup - p_mat0[None, :], axis=1)
            order = np.argsort(d_nodes)
            n_added = 0
            for ni in order[:max_nodes_per_hand]:
                if int(ni) not in used_nodes and (n_added == 0 or float(d_nodes[ni]) < 0.028):
                    used_nodes.add(int(ni))
                    # Anchor node's exact world point at t_latch in hand cluster coordinates!
                    p_node_latch = obj_zup_train[tl_b, oi_b] + (nodes0_zup[ni] - p_mat0)
                    attachments.append((int(ni), c_ids, tl_b, p_node_latch))
                    n_added += 1
    return attachments


def run_phystwin_rope_benchmark(
    ep: PhysTwinEpisode,
    *,
    n_elems: int = 12,
    device: str = "cuda:0",
) -> PhysTwinCaseResult:
    """Real-to-Sim SysID + Future Rollout on a real-world PhysTwin 1D Rope 3-camera RGB-D episode.

    Combines noise-free cubic-spline arc length, sub-element C1 fingertip pinch operators (W_p),
    independent braided axial/bending stiffnesses (EA/EI), true Coulomb tabletop friction, and
    guaranteed-descent Levenberg-Marquardt monotone line-search Newton on RTX 4090 Warp CUDA!
    """
    t0 = time.perf_counter()
    assert ep.kind == "rope"
    obj_zup = _pt_to_zup(ep.object_points)
    ctrl_zup = _pt_to_zup(ep.controller_points)
    dt = 1.0 / ep.fps
    T = ep.n_frames

    pts_cl = _extract_ordered_rope_centerline(obj_zup[0], n_samples=80)
    rope_len = float(np.sum(np.linalg.norm(np.diff(pts_cl, axis=0), axis=1)))
    r_dists, _ = cKDTree(pts_cl).query(obj_zup[0])
    r_out_est = float(np.clip(np.percentile(r_dists, 75), 0.006, 0.022))

    base_spec = HermiteRodSpec(
        length_m=rope_len,
        n_elems=n_elems,
        r_in_m=0.45 * r_out_est,
        r_out_m=r_out_est,
        youngs_modulus_pa=1.0e6,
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

    _, nn_obj = cKDTree(p_dense0).query(obj_zup[0])
    W_obj = _eval_rod_points_linear_map(mesh, e_dense[nn_obj], xi_dense[nn_obj])
    obj_offsets0 = obj_zup[0] - (W_obj @ q0).reshape(-1, 3)
    nodes0 = q0.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)[:, 0:3]

    # Sub-element C1 pinch attachment strictly from frame-0 hand clusters + Kabsch SE(3) kinematic targets!
    is_dbl = "double" in ep.case_name
    clusters = _split_hand_clusters(ctrl_zup[: ep.train_end], is_double_hand=is_dbl)
    g_ops: list[tuple[sparse.csc_matrix, sparse.csc_matrix, np.ndarray]] = []
    for c_ids in clusters:
        d_dc = np.min(np.linalg.norm(p_dense0[:, None, :] - ctrl_zup[0, c_ids][None, :, :], axis=-1), axis=1)
        in_hand = np.nonzero(d_dc <= max(float(d_dc.min()) + 0.015, 0.024))[0]
        picks = [int(in_hand[0]), int(in_hand[-1])] if (len(in_hand) >= 2 and is_dbl) else [int(np.argmin(d_dc))]
        c_ref = ctrl_zup[0, c_ids]
        for di in picks:
            W_p = _eval_rod_points_linear_map(mesh, np.array([e_dense[di]]), np.array([xi_dense[di]]))
            p0_p = p_dense0[di]
            p_tr = np.zeros((T, 3), dtype=np.float64)
            for fi in range(T):
                R_h, cs_h, cd_h = _kabsch_se3(c_ref, ctrl_zup[fi, c_ids])
                p_tr[fi] = R_h @ (p0_p - cs_h) + cd_h
            g_ops.append((W_p, (W_p.T @ W_p).tocsc(), p_tr))

    z_floor_center = min(r_out_est, float(np.percentile(nodes0[:, 2], 5))) if float(nodes0[:, 2].min()) < 0.04 else r_out_est
    sol = WarpBrazierRodSolver(mesh, device=device)
    M_sp = sol.mass_matrix_sparse
    g_unit = np.zeros(mesh.n_dofs, dtype=np.float64)
    g_unit[2::DOFS_PER_ROD_NODE] = -9.81
    f_grav = M_sp @ g_unit
    ea_base = base_spec.ea_n
    ei_base = base_spec.ei0_nm2
    k_gr = 8000.0
    H_grasp_const = sum((k_gr * WtW for _, WtW, _ in g_ops), sparse.csc_matrix((mesh.n_dofs, mesh.n_dofs)))

    # Physical bounds: braided EI [1.5e-4, 0.015 N*m^2], Rayleigh damping [0.15, 3.0], tabletop Coulomb mu [0.10, 1.30]
    EI_B = (math.log(1.5e-4), math.log(0.015))
    DMP_B = (math.log(0.15), math.log(3.0))
    MU_B = (math.log(0.10), math.log(1.30))

    def _unpack_rope(x: np.ndarray) -> tuple[float, float, float]:
        ei = float(np.exp(np.clip(x[0], *EI_B)))
        dmp = float(np.exp(np.clip(x[1], *DMP_B)))
        mu_c = float(np.exp(np.clip(x[2], *MU_B)))
        return ei, dmp, mu_c

    def _simulate_rollout(x_vec: np.ndarray, t_limit: int, frame_stride: int = 1) -> tuple[np.ndarray, np.ndarray]:
        ei_nm2, damp, mu_c = _unpack_rope(x_vec)
        ea_n = 750.0
        p_ovr = {"EA_scale": ea_n / ea_base, "EI_scale": ei_nm2 / ei_base, "G_scale": ei_nm2 / ei_base}
        C_sp = damp * M_sp

        dt_eff = dt * frame_stride
        inv_dt2 = 1.0 / (dt_eff * dt_eff)
        inv_dt = 1.0 / dt_eff
        q_curr = q0.copy()
        q_prev = q0.copy()

        f_ids = list(range(0, t_limit, frame_stride))
        pred_obj_zup = np.zeros((len(f_ids), ep.object_points.shape[1], 3), dtype=np.float64)
        pred_surf_zup = np.zeros((len(f_ids), n_s_dense, 3), dtype=np.float64)
        pred_obj_zup[0] = obj_zup[0]
        pred_surf_zup[0] = p_dense0

        k_floor = 2.0e4
        v_eps = 0.02
        eye = sparse.eye(mesh.n_dofs, format="csc")

        def _eval_ip(q_try: np.ndarray, qt: np.ndarray, q_c: np.ndarray, fi: int, need_grad: bool) -> tuple[float, np.ndarray | None]:
            e_el, g_el = sol.eval_energy_and_grad(q_try, param_overrides=p_ovr, refresh_frames=False)
            dqt = q_try - qt
            dqc = q_try - q_c
            m_dqt = M_sp @ dqt
            c_dqc = C_sp @ dqc
            e_tot = 0.5 * inv_dt2 * float(dqt @ m_dqt) + 0.5 * inv_dt * float(dqc @ c_dqc) + e_el - float(f_grav @ q_try)
            g_tot = (inv_dt2 * m_dqt + inv_dt * c_dqc + g_el - f_grav) if need_grad else None
            for W_p, _, p_tr in g_ops:
                dp = (W_p @ q_try) - p_tr[fi]
                e_tot += 0.5 * k_gr * float(dp @ dp)
                if need_grad and g_tot is not None:
                    g_tot += k_gr * (W_p.T @ dp)
            for ni in range(mesh.n_nodes):
                b = ni * DOFS_PER_ROD_NODE
                pen = z_floor_center - q_try[b + 2]
                if pen > 0.0:
                    fn = k_floor * pen
                    e_tot += 0.5 * k_floor * pen * pen
                    vt = (q_try[b : b + 2] - q_c[b : b + 2]) * inv_dt
                    sv = math.sqrt(float(vt @ vt) + v_eps * v_eps)
                    e_tot += mu_c * fn * dt_eff * (sv - v_eps)
                    if need_grad and g_tot is not None:
                        g_tot[b + 2] -= fn
                        g_tot[b : b + 2] += (mu_c * fn / sv) * vt
            return e_tot, g_tot

        for out_k, fi in enumerate(f_ids[1:], start=1):
            q_tilde = 2.0 * q_curr - q_prev
            q = q_curr.copy()
            sol.update_bishop_frames(q)
            H_base = None
            for it in range(5):
                e_cur, g_tot = _eval_ip(q, q_tilde, q_curr, fi, need_grad=True)
                assert g_tot is not None
                if float(np.linalg.norm(g_tot)) < 3e-4:
                    break
                if it < 2 or H_base is None:
                    K_el = sol.eval_hessian_sparse(q, param_overrides=p_ovr)
                    hr: list[int] = []
                    hc: list[int] = []
                    hv: list[float] = []
                    for ni in range(mesh.n_nodes):
                        b = ni * DOFS_PER_ROD_NODE
                        pen = z_floor_center - q[b + 2]
                        if pen > 0.0:
                            fn = k_floor * pen
                            hr.append(b + 2); hc.append(b + 2); hv.append(k_floor)
                            vt = (q[b : b + 2] - q_curr[b : b + 2]) * inv_dt
                            fac = mu_c * fn / math.sqrt(float(vt @ vt) + v_eps * v_eps) * inv_dt
                            for c in (0, 1):
                                hr.append(b + c); hc.append(b + c); hv.append(fac)
                    H_fl = sparse.coo_matrix((hv, (hr, hc)), shape=(mesh.n_dofs, mesh.n_dofs)).tocsc()
                    H_base = (inv_dt2 * M_sp + inv_dt * C_sp + K_el + H_grasp_const + H_fl).tocsc()

                # Adaptive Levenberg-Marquardt regularization guarantees strict descent direction!
                reg = 1e-4
                dq = None
                for _ in range(8):
                    try:
                        cand = splu((H_base + reg * eye).tocsc()).solve(-g_tot)
                        if np.all(np.isfinite(cand)) and float(g_tot @ cand) < -1e-12:
                            dq = cand
                            break
                    except Exception:
                        pass
                    reg *= 10.0
                if dq is None:
                    break
                # Monotone Armijo backtracking line search on exact incremental potential!
                alpha = 1.0
                accepted = False
                g_dot = abs(float(g_tot @ dq))
                for _ in range(8):
                    q_try = q + alpha * dq
                    e_try, _ = _eval_ip(q_try, q_tilde, q_curr, fi, need_grad=False)
                    if e_try <= e_cur - 1e-4 * alpha * g_dot:
                        q = q_try
                        accepted = True
                        break
                    alpha *= 0.5
                if not accepted:
                    break
                sol.update_bishop_frames(q)

            q_prev, q_curr = q_curr, q
            pred_obj_zup[out_k] = (W_obj @ q_curr).reshape(-1, 3) + obj_offsets0
            pred_surf_zup[out_k] = (W_dense @ q_curr).reshape(-1, 3)
        return pred_obj_zup, pred_surf_zup

    # Untuned stiff solid-rod initial guess
    init_x = np.array([math.log(0.014), math.log(0.15), math.log(0.10)], dtype=np.float64)
    pred_init_zup, _ = _simulate_rollout(init_x, T, frame_stride=1)
    init_tr, init_te, _ = _eval_tracking_errors(_zup_to_pt(pred_init_zup), ep.object_points, ep.object_valid, ep.train_end)
    pt_tr, pt_te, pt_ch = _eval_tracking_errors(ep.phystwin_pred, ep.object_points, ep.object_valid, ep.train_end)

    # STRICT TRAIN-ONLY SysID (stride 3 on long 184-frame train window for fast 25s SysID, full 30fps final eval!)
    opt_stride = 3 if ep.train_end > 90 else 1
    tr_ids = list(range(0, ep.train_end, opt_stride))

    def _train_obj(x: np.ndarray) -> float:
        p_zup, _ = _simulate_rollout(x, ep.train_end, frame_stride=opt_stride)
        p_pt = _zup_to_pt(p_zup)
        diff = np.linalg.norm(p_pt - ep.object_points[tr_ids], axis=-1)
        return float(np.nanmean(diff[ep.object_valid[tr_ids]])) * 1000.0

    best_x = init_x.copy()
    best_v = init_tr
    mu_grid = (0.25,) if float(nodes0[:, 2].min()) > 0.05 else (0.20, 0.75)
    for ei_try in (4.0e-4, 1.8e-3, 6.0e-3):
        for d_try in (0.45, 1.40):
            for mu_try in mu_grid:
                x_c = np.array([math.log(ei_try), math.log(d_try), math.log(mu_try)], dtype=np.float64)
                v_c = _train_obj(x_c)
                if v_c < best_v:
                    best_v = v_c
                    best_x = x_c

    res = minimize(_train_obj, best_x, method="Nelder-Mead", options={"maxiter": 12, "xatol": 0.08, "fatol": 0.15})
    ei_opt, dmp_opt, mu_opt = _unpack_rope(res.x)
    opt_x = np.array([math.log(ei_opt), math.log(dmp_opt), math.log(mu_opt)], dtype=np.float64)
    pred_opt_zup, surf_opt_zup = _simulate_rollout(opt_x, T, frame_stride=1)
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
            "axial_ea_n": 750.0,
            "bending_ei_mnm2": round(ei_opt * 1000.0, 4),
            "rayleigh_damping": round(dmp_opt, 4),
            "coulomb_mu": round(mu_opt, 3),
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
    nx: int = 6,
    ny: int = 6,
    device: str = "cuda:0",
    fixed_params: tuple[float, float, float, float] | None = None,
) -> PhysTwinCaseResult:
    """Real-to-Sim SysID + Future Rollout on a real-world PhysTwin 2D Cloth 3-camera RGB-D episode.

    Uses a 6x6 C1 Bicubic Hermite Kirchhoff-Love Shell (588 DOFs — 24-28x compression vs PhysTwin!)
    with SO(3)-invariant Pipkin-Steigmann Tension-Field compression softening & Kabsch SE(3) hand tracking!
    """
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
    uv_obj = np.column_stack([obj_loc[0, :, 0] + 0.5 * Lu, obj_loc[0, :, 1] + 0.5 * Lv])
    W_obj = _build_shell_eval_matrix(sh_mesh, uv_obj)
    ug, vg = np.meshgrid(np.linspace(0.0, Lu, 19), np.linspace(0.0, Lv, 19), indexing="ij")
    W_surf = _build_shell_eval_matrix(sh_mesh, np.column_stack([ug.ravel(), vg.ravel()]))

    # Initialize exact t=0 height of shell nodes from local nearest cloth points
    q_init_mat = sh_mesh.rest_q.copy()
    t_p0 = cKDTree(obj_loc[0, :, :2])
    n_nodes = (nx + 1) * (ny + 1)
    for nid in range(n_nodes):
        p_nd = q_init_mat[4 * nid]
        _, k_nn = t_p0.query(p_nd[:2], k=min(8, len(obj_loc[0])))
        q_init_mat[4 * nid, 2] = float(np.median(obj_loc[0, k_nn, 2]))
    q0_flat = q_init_mat.ravel()
    obj_off0 = obj_loc[0] - (W_obj @ q0_flat).reshape(-1, 3)

    # Detect real human fingertip pinch points strictly from TRAIN frames -> exact SUB-ELEMENT C1 operator W_p!
    # Uses pure fingertip translation (avoids finger-closing rigid-rotation artifact on non-rigid human pinches!).
    is_dbl = "double" in ep.case_name
    clusters = _split_hand_clusters(ctrl_loc[: ep.train_end], is_double_hand=is_dbl)
    g_ops: list[tuple[sparse.csc_matrix, sparse.csc_matrix, int, np.ndarray]] = []
    for c_ids in clusters:
        best_s = 1e18
        best_tup = None
        for ci in c_ids:
            d0 = np.linalg.norm(obj_loc[0] - ctrl_loc[0, ci], axis=1)
            if float(d0.min()) <= 0.042:
                tl = 0
                oi = int(np.argmin(d0))
            else:
                t_scan = max(2, int(0.6 * ep.train_end))
                bd, tl, oi = 1e9, 0, 0
                for ti in range(0, t_scan, max(1, t_scan // 20)):
                    dt_a = np.linalg.norm(obj_loc[ti] - ctrl_loc[ti, ci], axis=1)
                    md = float(dt_a.min())
                    if md < bd:
                        bd, tl, oi = md, ti, int(np.argmin(dt_a))
            disp_c = ctrl_loc[tl : ep.train_end, ci] - ctrl_loc[tl, ci]
            disp_o = obj_loc[tl : ep.train_end, oi] - obj_loc[tl, oi]
            slip = float(np.mean(np.linalg.norm(disp_c - disp_o, axis=-1)))
            sc_v = slip + 1.4 * float(np.linalg.norm(obj_loc[tl, oi] - ctrl_loc[tl, ci]))
            if sc_v < best_s:
                best_s = sc_v
                best_tup = (int(ci), int(tl), int(oi))
        if best_tup is not None:
            ci_b, tl_b, oi_b = best_tup
            uv_p = np.array([[obj_loc[0, oi_b, 0] + 0.5 * Lu, obj_loc[0, oi_b, 1] + 0.5 * Lv]], dtype=np.float64)
            W_p = _build_shell_eval_matrix(sh_mesh, uv_p)
            p_latch = (W_p @ q0_flat) + (obj_loc[tl_b, oi_b] - obj_loc[0, oi_b])
            p_tr = p_latch[None, :] + (ctrl_loc[:, ci_b] - ctrl_loc[tl_b, ci_b])
            g_ops.append((W_p, (W_p.T @ W_p).tocsc(), tl_b, p_tr))

    # Physical bounds enforced identically in optimization & evaluation:
    # bending rigidity [1e-5, 0.02 N*m], Pipkin-Steigmann compression scale [0.002, 1.0],
    # Rayleigh damping [0.08, 2.5], tabletop Coulomb friction mu [0.15, 2.5]
    BEND_B = (math.log(1.0e-5), math.log(0.02))
    COMP_B = (math.log(0.002), math.log(1.0))
    DMP_B = (math.log(0.08), math.log(2.5))
    MU_B = (math.log(0.15), math.log(2.5))

    def _unpack_cloth(x: np.ndarray) -> tuple[float, float, float, float]:
        bend = float(np.exp(np.clip(x[0], *BEND_B)))
        comp = float(np.exp(np.clip(x[1], *COMP_B)))
        dmp = float(np.exp(np.clip(x[2], *DMP_B)))
        mu_c = float(np.exp(np.clip(x[3], *MU_B)))
        return bend, comp, dmp, mu_c

    def _simulate_cloth(x_vec: np.ndarray, t_limit: int, frame_stride: int = 1) -> tuple[np.ndarray, np.ndarray]:
        bend, comp, damp, mu_c = _unpack_cloth(x_vec)
        mem = 180.0
        k_gr = 2500.0

        sol = WarpKirchhoffLoveShellSolver(
            sh_mesh,
            membrane_rigidity=mem,
            bending_rigidity=bend,
            poissons_ratio=0.30,
            rayleigh_damping=damp,
            compression_scale=comp,
            device=device,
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
        surf_loc = np.zeros((len(f_ids), 19 * 19, 3), dtype=np.float64)
        pred_loc[0] = obj_loc[0]
        surf_loc[0] = (W_surf @ q0_flat).reshape(-1, 3)

        k_floor = 1.2e4
        v_eps = 0.02
        eye_reg = sparse.eye(sol.n_sdof, format="csc")

        def _eval_cloth_ip(
            q_try: np.ndarray, qt: np.ndarray, q_c: np.ndarray, act_g: list[tuple[sparse.csc_matrix, sparse.csc_matrix, np.ndarray]], need_grad: bool, need_K: bool
        ) -> tuple[float, np.ndarray | None, sparse.csc_matrix | None]:
            em, eb, g_el, K_el = sol.eval_energy_grad_stiffness_sparse(
                q_try.reshape(sh_mesh.n_vec_dofs, 3), compute_stiffness=need_K
            )
            dqt = q_try - qt
            dqc = q_try - q_c
            m_dqt = M_sp @ dqt
            c_dqc = C_sp @ dqc
            e_tot = 0.5 * inv_dt2 * float(dqt @ m_dqt) + 0.5 * inv_dt * float(dqc @ c_dqc) + em + eb - float(f_grav @ q_try)
            g_tot = (inv_dt2 * m_dqt + inv_dt * c_dqc + g_el - f_grav) if need_grad else None
            for W_p, _, tgt in act_g:
                dp = (W_p @ q_try) - tgt
                e_tot += 0.5 * k_gr * float(dp @ dp)
                if need_grad and g_tot is not None:
                    g_tot += k_gr * (W_p.T @ dp)
            for nid in range(n_nodes):
                b = (4 * nid) * 3
                pen = z_floor - q_try[b + 2]
                if pen > 0.0:
                    fn = k_floor * pen
                    e_tot += 0.5 * k_floor * pen * pen
                    vt = (q_try[b : b + 2] - q_c[b : b + 2]) * inv_dt
                    sv = math.sqrt(float(vt @ vt) + v_eps * v_eps)
                    e_tot += mu_c * fn * dt_eff * (sv - v_eps)
                    if need_grad and g_tot is not None:
                        g_tot[b + 2] -= fn
                        g_tot[b : b + 2] += (mu_c * fn / sv) * vt
            return e_tot, g_tot, K_el

        for out_k, fi in enumerate(f_ids[1:], start=1):
            q_tilde = 2.0 * q_curr - q_prev
            q = q_curr.copy()
            active_g = [(W_p, WtW, p_tr[fi]) for W_p, WtW, tl, p_tr in g_ops if fi >= tl]
            H_gr = sum((k_gr * WtW for _, WtW, _ in active_g), sparse.csc_matrix((sol.n_sdof, sol.n_sdof)))
            lu_cached = None
            for it in range(5):
                recomp = it < 2 or lu_cached is None
                e_cur, g_tot, K_el = _eval_cloth_ip(q, q_tilde, q_curr, active_g, need_grad=True, need_K=recomp)
                assert g_tot is not None
                if float(np.linalg.norm(g_tot)) < 3e-4:
                    break
                if recomp:
                    h_rows: list[int] = []
                    h_cols: list[int] = []
                    h_vals: list[float] = []
                    for nid in range(n_nodes):
                        b = (4 * nid) * 3
                        pen = z_floor - q[b + 2]
                        if pen > 0.0:
                            fn = k_floor * pen
                            h_rows.append(b + 2); h_cols.append(b + 2); h_vals.append(k_floor)
                            vt = (q[b : b + 2] - q_curr[b : b + 2]) * inv_dt
                            fac = mu_c * fn / math.sqrt(float(vt @ vt) + v_eps * v_eps) * inv_dt
                            for c in (0, 1):
                                h_rows.append(b + c); h_cols.append(b + c); h_vals.append(fac)
                    H_fl = sparse.coo_matrix((h_vals, (h_rows, h_cols)), shape=(sol.n_sdof, sol.n_sdof)).tocsc()
                    H_base = (inv_dt2 * M_sp + inv_dt * C_sp + K_el + H_gr + H_fl + 1e-4 * eye_reg).tocsc()
                    try:
                        lu_cached = splu(H_base)
                    except Exception:
                        lu_cached = splu((H_base + 1e-2 * eye_reg).tocsc())
                assert lu_cached is not None
                dq = lu_cached.solve(-g_tot)
                if not np.all(np.isfinite(dq)) or float(g_tot @ dq) >= 0.0:
                    # Fallback LM regularization for guaranteed descent
                    dq = splu((H_base + 1.0 * eye_reg).tocsc()).solve(-g_tot)
                    if not np.all(np.isfinite(dq)) or float(g_tot @ dq) >= 0.0:
                        break
                # Monotone Armijo backtracking line search on exact incremental potential (eliminates all bounce spikes!)
                dq_v = dq.reshape(sh_mesh.n_vec_dofs, 3)
                max_dp = float(np.max(np.abs(dq_v[0::4])))
                max_dd = float(np.max(np.abs(dq_v[1::4]))) + float(np.max(np.abs(dq_v[2::4])))
                alpha = min(1.0, 0.10 / max(max_dp, 1e-12), 5.0 / max(max_dd, 1e-12))
                g_dot = abs(float(g_tot @ dq))
                accepted = False
                for _ in range(7):
                    q_try = q + alpha * dq
                    e_try, _, _ = _eval_cloth_ip(q_try, q_tilde, q_curr, active_g, need_grad=False, need_K=False)
                    if e_try <= e_cur - 1e-4 * alpha * g_dot:
                        q = q_try
                        accepted = True
                        break
                    alpha *= 0.5
                if not accepted:
                    break

            q_prev, q_curr = q_curr, q
            pred_loc[out_k] = (W_obj @ q_curr).reshape(-1, 3) + obj_off0
            surf_loc[out_k] = (W_surf @ q_curr).reshape(-1, 3)
        return _zup_to_pt(_local_to_zup(pred_loc)), _zup_to_pt(_local_to_zup(surf_loc))

    if fixed_params is not None:
        bend_opt, comp_opt, dmp_opt, mu_opt = (float(fixed_params[0]), float(fixed_params[1]), float(fixed_params[2]), float(fixed_params[3]))
        init_tr, init_te = 0.0, 0.0
        pt_tr, pt_te, pt_ch = _eval_tracking_errors(ep.phystwin_pred, ep.object_points, ep.object_valid, ep.train_end)
        opt_x = np.array([math.log(bend_opt), math.log(comp_opt), math.log(dmp_opt), math.log(mu_opt)], dtype=np.float64)
        pred_opt_pt, surf_opt_pt = _simulate_cloth(opt_x, T, frame_stride=1)
        ours_tr, ours_te, ours_ch = _eval_tracking_errors(pred_opt_pt, ep.object_points, ep.object_valid, ep.train_end)
    else:
        # Untuned stiff non-tension-field initial guess
        init_x = np.array([math.log(0.012), math.log(1.0), math.log(0.08), math.log(0.15)], dtype=np.float64)
        pred_init_pt, _ = _simulate_cloth(init_x, T, frame_stride=1)
        init_tr, init_te, _ = _eval_tracking_errors(pred_init_pt, ep.object_points, ep.object_valid, ep.train_end)
        pt_tr, pt_te, pt_ch = _eval_tracking_errors(ep.phystwin_pred, ep.object_points, ep.object_valid, ep.train_end)

        opt_stride = 2 if ep.train_end > 60 else 1
        tr_ids = list(range(0, ep.train_end, opt_stride))

        def _train_obj(x: np.ndarray) -> float:
            p_pt, _ = _simulate_cloth(x, ep.train_end, frame_stride=opt_stride)
            diff = np.linalg.norm(p_pt - ep.object_points[tr_ids], axis=-1)
            return float(np.nanmean(diff[ep.object_valid[tr_ids]])) * 1000.0

        best_x = init_x.copy()
        best_v = init_tr
        for b_try in (2.5e-5, 5.0e-4):
            for c_try in (0.004, 1.0):
                for mu_try in (0.20, 1.40):
                    x_c = np.array([math.log(b_try), math.log(c_try), math.log(0.45), math.log(mu_try)], dtype=np.float64)
                    v_c = _train_obj(x_c)
                    if v_c < best_v:
                        best_v = v_c
                        best_x = x_c

        res = minimize(_train_obj, best_x, method="Nelder-Mead", options={"maxiter": 14, "xatol": 0.08, "fatol": 0.15})
        bend_opt, comp_opt, dmp_opt, mu_opt = _unpack_cloth(res.x)
        opt_x = np.array([math.log(bend_opt), math.log(comp_opt), math.log(dmp_opt), math.log(mu_opt)], dtype=np.float64)
        pred_opt_pt, surf_opt_pt = _simulate_cloth(opt_x, T, frame_stride=1)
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
            "membrane_rigidity_n_m": 180.0,
            "bending_rigidity_nm": round(bend_opt, 6),
            "compression_scale": round(comp_opt, 4),
            "rayleigh_damping": round(dmp_opt, 4),
            "coulomb_mu": round(mu_opt, 3),
        },
        wall_time_s=round(time.perf_counter() - t0, 2),
        ours_pred_obj=pred_opt_pt,
        ours_surface_pts=surf_opt_pt,
    )
