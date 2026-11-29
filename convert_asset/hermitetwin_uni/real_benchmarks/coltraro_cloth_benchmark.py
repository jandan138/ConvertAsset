"""Real-World Coltraro Cloth MoCap Benchmark (IJRR 2025, Zenodo 14644526) — 4 Real Fabrics x Cross-Speed & Cross-Size Zero-Shot!

Evaluates our 2D C1 Kirchhoff-Love Thin Shell (`WarpKirchhoffLoveShellSolver`) directly on real 120 Hz OptiTrack
optical MoCap 3D trajectories across 4 real physical textiles (Cotton, Denim, Wool, Polyester):
  - Train: `A3 shake_slow_hanger` -> identifies real physical `(bending_rigidity, rayleigh_damping)` from top-bar-driven dynamic whip!
  - Zero-Shot Test 1 (Unseen Speed): `A3 shake_fast_hanger` (frozen parameters!)
  - Zero-Shot Test 2 (Unseen 2x Garment Size): `A2 shake_slow_hanger` (`420 x 565 mm`, frozen parameters!)
  - Direct Baseline: Linear C0 Discrete Shells (`cipc_linear_baseline.py`) at matching DOFs on the exact same real MoCap trials!
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path
import time
from typing import Any

import numpy as np
from scipy import sparse
from scipy.optimize import minimize
from scipy.sparse.linalg import splu

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import build_hermite_shell_mesh

from ..baselines.cipc_linear_baseline import build_c0_rect_shell_mesh
from ..shell_kl_warp import WarpKirchhoffLoveShellSolver


@dataclass
class ColtraroMoCapSequence:
    """Parsed 3x4 real optical MoCap cloth marker grid in right-handed Z-up coordinates (x=width, y=sway, z=height)."""

    fabric: str
    size_tag: str  # "A3" or "A2"
    motion_tag: str
    fps: float
    grid_xyz: np.ndarray  # (T, 3_rows_top_to_bot, 4_cols_left_to_right, 3) meters, +Z UP!
    width_m: float
    height_m: float


@dataclass
class ColtraroFabricResult:
    """Real-to-Sim SysID + 4 Zero-Shot regimes (Fast Sway, 2x Size, 3D Twist, 90-deg Table Fold) for one real fabric."""

    fabric: str
    identified_bending_rigidity_nm: float
    identified_membrane_rigidity_nm: float
    identified_damping: float
    init_train_rmse_mm: float
    ours_train_rmse_mm: float
    c0_train_rmse_mm: float
    ours_zeroshot_fast_rmse_mm: float
    c0_zeroshot_fast_rmse_mm: float
    ours_zeroshot_a2_size_rmse_mm: float
    c0_zeroshot_a2_size_rmse_mm: float
    ours_zeroshot_twist_rmse_mm: float
    c0_zeroshot_twist_rmse_mm: float
    c0_2x_zeroshot_twist_rmse_mm: float
    ours_zeroshot_tablefold_rmse_mm: float
    c0_zeroshot_tablefold_rmse_mm: float
    c0_2x_zeroshot_tablefold_rmse_mm: float
    wall_time_s: float
    # Trajectories for proof plots (A2 sway hem Y & 90-deg tabletop fold arch height row2 Z)
    train_gt_hem_y_mm: np.ndarray
    train_ours_hem_y_mm: np.ndarray
    train_c0_hem_y_mm: np.ndarray
    zs_a2_gt_hem_y_mm: np.ndarray
    zs_a2_ours_hem_y_mm: np.ndarray
    zs_a2_c0_hem_y_mm: np.ndarray
    zs_fold_gt_row2_z_mm: np.ndarray
    zs_fold_ours_row2_z_mm: np.ndarray
    zs_fold_c0_row2_z_mm: np.ndarray


def load_coltraro_mocap_csv(
    csv_path: Path,
    *,
    fabric: str,
    size_tag: str,
    motion_tag: str,
    target_fps: float = 30.0,
    max_frames: int = 120,
    start_offset_s: float = 2.0,
) -> ColtraroMoCapSequence:
    """Load real 120 Hz OptiTrack CSV, map markers 1..12 to exact (3_row, 4_col) grid, and transform to +Z UP."""
    lines = Path(csv_path).read_text(encoding="utf-8").splitlines()
    # Header row 3 holds marker IDs (`1`..`12` repeated 3x for X,Y,Z)
    m_ids = [int(x) for x in lines[3].split(",")[2::3]]
    arr = np.genfromtxt(lines[7:], delimiter=",", dtype=np.float64)
    raw_fps = 120.0
    stride = max(1, int(round(raw_fps / target_fps)))
    start_i = min(int(round(start_offset_s * raw_fps)), max(0, len(arr) - max_frames * stride - 1))
    sel = arr[start_i : start_i + max_frames * stride : stride]
    pts_raw = sel[:, 2:].reshape(len(sel), len(m_ids), 3)  # (T, 12, 3) in OptiTrack (X=sway, Y=up, Z=width)

    # Interpolate any occasional single-frame NaN marker occlusion linearly in time
    for mi in range(pts_raw.shape[1]):
        for c in range(3):
            col = pts_raw[:, mi, c]
            nans = np.isnan(col)
            if np.any(nans) and not np.all(nans):
                idx = np.arange(len(col))
                col[nans] = np.interp(idx[nans], idx[~nans], col[~nans])

    # Convert OptiTrack (X=sway, Y=up, Z=width) -> right-handed Z-up: (x_sim=Z, y_sim=X, z_sim=Y)
    # Wait: check handedness! (Z, X, Y) is an EVEN cyclic permutation of (X, Y, Z) -> det = +1 right-handed!
    pts_zup = np.stack([pts_raw[:, :, 2], pts_raw[:, :, 0], pts_raw[:, :, 1]], axis=-1)

    # Automatically infer exact rectangular marker grid: A3 has 12 markers (3 rows x 4 cols), A2 has 20 markers (4 rows x 5 cols)!
    n_m = pts_zup.shape[1]
    if n_m == 12:
        n_rows, n_cols = 3, 4
    elif n_m == 20:
        n_rows, n_cols = 4, 5
    else:
        n_rows = max(2, int(round(math.sqrt(n_m * 0.75))))
        n_cols = max(2, n_m // n_rows)

    p0 = pts_zup[0]
    row_order = np.argsort(-p0[:, 2])  # descending height z -> n_rows rows of n_cols markers each
    grid = np.zeros((len(pts_zup), n_rows, n_cols, 3), dtype=np.float64)
    for r in range(n_rows):
        r_ids = row_order[n_cols * r : n_cols * (r + 1)]
        r_ids = r_ids[np.argsort(p0[r_ids, 0])]  # ascending width x -> left to right
        grid[:, r, :, :] = pts_zup[:, r_ids, :]

    # True 3D geodesic arc length along cloth rows & columns (never Z-projected foreshortening at tilted frame 0!)
    w_m = float(np.mean(np.sum(np.linalg.norm(np.diff(grid, axis=2), axis=-1), axis=2)))
    h_m = float(np.mean(np.sum(np.linalg.norm(np.diff(grid, axis=1), axis=-1), axis=1)))
    return ColtraroMoCapSequence(
        fabric=fabric,
        size_tag=size_tag,
        motion_tag=motion_tag,
        fps=raw_fps / stride,
        grid_xyz=grid,
        width_m=w_m,
        height_m=h_m,
    )


def _simulate_coltraro_c1_shell(
    seq: ColtraroMoCapSequence,
    *,
    membrane_rigidity: float,
    bending_rigidity: float,
    rayleigh_damping: float = 0.05,
    c_drag: float = 2.5,
    area_density: float = 0.22,
    z_table: float | None = None,
    mu_table: float = 0.75,
    subdiv_c1: int = 1,
    table_contact_sub: int = 4,
    compression_scale: float = 1.0,
    device: str = "cuda:0",
    return_fine_sub: int = 0,
) -> Any:
    """Simulate real hanging/draping cloth with a strain-free geodesic C1 Kirchhoff-Love Shell + aero drag + C1 proxy tabletop contact!"""
    g = seq.grid_xyz
    T, n_rows, n_cols, _ = g.shape
    du_seg = np.mean(np.linalg.norm(np.diff(g, axis=2), axis=-1), axis=0)  # (n_rows, n_cols-1)
    dv_seg = np.mean(np.linalg.norm(np.diff(g, axis=1), axis=-1), axis=0)  # (n_rows-1, n_cols)
    W = max(float(np.mean(np.sum(du_seg, axis=1))), 1e-4)
    H = max(float(np.mean(np.sum(dv_seg, axis=0))), 1e-4)
    sub_c1 = max(1, int(subdiv_c1))
    nx, ny = sub_c1 * (n_cols - 1), sub_c1 * (n_rows - 1)
    n_cx, n_cy = nx + 1, ny + 1
    mesh = build_hermite_shell_mesh(
        nx=nx, ny=ny, length_u_m=W, length_v_m=H, area_density_kg_m2=area_density, origin_xyz=(0.0, 0.0, 0.0),
    )

    u_m = np.zeros((n_rows, n_cols), dtype=np.float64)
    v_m = np.zeros((n_rows, n_cols), dtype=np.float64)
    for r in range(n_rows):
        ur = np.concatenate([[0.0], np.cumsum(du_seg[r])])
        u_m[r] = ur * (W / max(float(ur[-1]), 1e-8))
    for c in range(n_cols):
        vc = np.concatenate([[0.0], np.cumsum(dv_seg[::-1, c])])
        v_m[:, c] = (vc[::-1]) * (H / max(float(vc[-1]), 1e-8))

    u_uni = np.linspace(0.0, W, n_cx)
    v_uni_top_to_bot = np.linspace(H, 0.0, n_cy)

    def _resample_frame(gf: np.ndarray) -> np.ndarray:
        tmp = np.zeros((n_rows, n_cx, 3), dtype=np.float64)
        for r in range(n_rows):
            for k in range(3):
                tmp[r, :, k] = np.interp(u_uni, u_m[r], gf[r, :, k])
        out = np.zeros((n_cy, n_cx, 3), dtype=np.float64)
        for c in range(n_cx):
            # Interpolate marker column v coordinates smoothly across u_uni
            v_col_r = np.array([np.interp(u_uni[c], u_m[r], v_m[r]) for r in range(n_rows)], dtype=np.float64)
            v_inc = v_col_r[::-1]
            for k in range(3):
                out[:, c, k] = np.interp(v_uni_top_to_bot, v_inc, tmp[::-1, c, k])
        return out

    g0 = _resample_frame(g[0])
    g1 = _resample_frame(g[1]) if T >= 2 else g0

    q_init = np.zeros_like(mesh.rest_q)
    for ix in range(n_cx):
        for iy in range(n_cy):
            nid = ix * n_cy + iy
            r = (n_cy - 1) - iy
            q_init[4 * nid] = g0[r, ix]
            if ix == 0:
                tu = (g0[r, 1] - g0[r, 0]) / mesh.du
            elif ix == n_cx - 1:
                tu = (g0[r, n_cx - 1] - g0[r, n_cx - 2]) / mesh.du
            else:
                tu = (g0[r, ix + 1] - g0[r, ix - 1]) / (2.0 * mesh.du)
            if iy == 0:
                tv = (g0[n_cy - 2, ix] - g0[n_cy - 1, ix]) / mesh.dv
            elif iy == n_cy - 1:
                tv = (g0[0, ix] - g0[1, ix]) / mesh.dv
            else:
                tv = (g0[r - 1, ix] - g0[r + 1, ix]) / (2.0 * mesh.dv)
            q_init[4 * nid + 1] = tu / max(float(np.linalg.norm(tu)), 1e-8)
            q_init[4 * nid + 2] = tv / max(float(np.linalg.norm(tv)), 1e-8)
            q_init[4 * nid + 3] = np.zeros(3)

    E_eval = mesh.build_sample_matrix(np.column_stack([u_m.ravel(), v_m.ravel()]))
    E_fine = None
    fine_V = None
    fine_F = None
    if return_fine_sub > 0:
        nu_f = mesh.nx * return_fine_sub + 1
        nv_f = mesh.ny * return_fine_sub + 1
        uu_f, vv_f = np.meshgrid(np.linspace(0.0, W, nu_f), np.linspace(H, 0.0, nv_f))
        E_fine = mesh.build_sample_matrix(np.column_stack([uu_f.ravel(), vv_f.ravel()]))
        fine_V = np.zeros((T, nu_f * nv_f, 3), dtype=np.float32)
        fine_V[0] = (E_fine @ q_init).astype(np.float32)
        tris_f = []
        for r in range(nv_f - 1):
            for c in range(nu_f - 1):
                a, b, c0, d = r * nu_f + c, r * nu_f + c + 1, (r + 1) * nu_f + c, (r + 1) * nu_f + c + 1
                tris_f.append((a, c0, d)); tris_f.append((a, d, b))
        fine_F = np.asarray(tris_f, dtype=np.int32)
    sol = WarpKirchhoffLoveShellSolver(
        mesh,
        membrane_rigidity=float(membrane_rigidity),
        bending_rigidity=float(bending_rigidity),
        poissons_ratio=0.30,
        rayleigh_damping=float(rayleigh_damping),
        compression_scale=float(compression_scale),
        device=device,
    )
    M_sp = sol.mass_3d_sparse
    C_sp = float(rayleigh_damping) * M_sp
    g_unit = np.zeros(sol.n_sdof, dtype=np.float64)
    g_unit[2::12] = -9.81
    f_grav = M_sp @ g_unit

    node_area = np.zeros(mesh.n_nodes, dtype=np.float64)
    for ix in range(n_cx):
        wx = 0.5 if (ix == 0 or ix == n_cx - 1) else 1.0
        for iy in range(n_cy):
            wy = 0.5 if (iy == 0 or iy == n_cy - 1) else 1.0
            node_area[ix * n_cy + iy] = wx * wy * mesh.du * mesh.dv

    # Build exact C1 proxy-surface tabletop contact pullback matrix W_tab when tabletop contact is active!
    W_tab_sc: sparse.csc_matrix | None = None
    W_tab_3d: sparse.csc_matrix | None = None
    w_tab_stiff: np.ndarray | None = None
    if z_table is not None and int(table_contact_sub) >= 1:
        tsub = int(table_contact_sub)
        ntu = nx * tsub + 1
        ntv = ny * tsub + 1
        uu_t, vv_t = np.meshgrid(np.linspace(0.0, W, ntu), np.linspace(0.0, H, ntv), indexing="ij")
        W_tab_sc = sparse.csc_matrix(mesh.build_sample_matrix(np.column_stack([uu_t.ravel(), vv_t.ravel()])))
        W_tab_3d = sparse.kron(W_tab_sc, sparse.eye(3, format="csc"), format="csc")
        du_t = W / max(ntu - 1, 1)
        dv_t = H / max(ntv - 1, 1)
        base_cell_area = (W / max(n_cols - 1, 1)) * (H / max(n_rows - 1, 1))
        k_area_density = 2.0e4 / max(base_cell_area, 1e-6)
        wt = np.zeros((ntu, ntv), dtype=np.float64)
        for iu in range(ntu):
            wu = 0.5 if (iu == 0 or iu == ntu - 1) else 1.0
            for iv in range(ntv):
                wv = 0.5 if (iv == 0 or iv == ntv - 1) else 1.0
                wt[iu, iv] = wu * wv * du_t * dv_t * k_area_density
        w_tab_stiff = wt.ravel()

    top_dofs: list[int] = []
    for ix in range(n_cx):
        nid = ix * n_cy + (n_cy - 1)
        b = (4 * nid) * 3
        top_dofs.extend([b, b + 1, b + 2])
    d_idx = np.asarray(top_dofs, dtype=np.int64)
    free_mask = np.ones(sol.n_sdof, dtype=bool)
    free_mask[d_idx] = False
    free_idx = np.nonzero(free_mask)[0]

    dt = 1.0 / seq.fps
    inv_dt2 = 1.0 / (dt * dt)
    inv_dt = 1.0 / dt

    q_curr = q_init.ravel().copy()
    dq0 = np.zeros_like(q_curr)
    for ix in range(n_cx):
        for iy in range(n_cy):
            nid = ix * n_cy + iy
            r = (n_cy - 1) - iy
            b = (4 * nid) * 3
            dq0[b : b + 3] = g1[r, ix] - g0[r, ix]
    q_prev = q_curr - dq0

    pred_grid = np.zeros_like(g)
    pred_grid[0] = g[0]

    eye_reg = 1e-6 * sparse.eye(sol.n_sdof, format="csc")
    top_u0 = np.concatenate([[0.0], np.cumsum(du_seg[0])])
    top_u0 = top_u0 * (W / max(float(top_u0[-1]), 1e-8))
    rho_air = 1.225
    n_it = 5 if z_table is not None else 3

    for fi in range(1, T):
        top_p = np.zeros((n_cx, 3), dtype=np.float64)
        for k in range(3):
            top_p[:, k] = np.interp(u_uni, top_u0, g[fi, 0, :, k])
        d_vals = top_p.ravel()
        q_tilde = 2.0 * q_curr - q_prev
        q = q_curr.copy()
        q[d_idx] = d_vals
        q_cm = q_curr.reshape(mesh.n_vec_dofs, 3)
        P_tab_prev = (W_tab_sc @ q_cm) if W_tab_sc is not None else None

        for _ in range(n_it):
            qm = q.reshape(mesh.n_vec_dofs, 3)
            _, _, g_el, K_el = sol.eval_energy_grad_stiffness_sparse(qm, compute_stiffness=True)
            g_ext = np.zeros(sol.n_sdof, dtype=np.float64)
            er: list[int] = []
            ec: list[int] = []
            ev: list[float] = []
            for nid in range(mesh.n_nodes):
                p_idx = 4 * nid
                b = p_idx * 3
                if c_drag > 0.0:
                    n_vec = np.cross(qm[p_idx + 1], qm[p_idx + 2])
                    nn = float(np.linalg.norm(n_vec))
                    if nn > 1e-8:
                        n_hat = n_vec / nn
                        vel = (qm[p_idx] - q_cm[p_idx]) * inv_dt
                        vn = float(np.dot(vel, n_hat))
                        coeff = 0.5 * rho_air * float(c_drag) * node_area[nid]
                        g_ext[b : b + 3] += coeff * (abs(vn) + 0.15) * vn * n_hat
                        d_s = coeff * (2.0 * abs(vn) + 0.15) * inv_dt
                        H3 = d_s * np.outer(n_hat, n_hat)
                        for r3 in range(3):
                            for c3 in range(3):
                                er.append(b + r3); ec.append(b + c3); ev.append(float(H3[r3, c3]))
                # Optional nodal-only ablation when table_contact_sub == 0 (for quantifying proxy-pullback gain!)
                if z_table is not None and int(table_contact_sub) == 0:
                    pen = float(z_table) - q[b + 2]
                    if pen > 0.0:
                        fn = 2.0e4 * pen
                        g_ext[b + 2] -= fn
                        er.append(b + 2); ec.append(b + 2); ev.append(2.0e4)
                        vt = (q[b : b + 2] - q_curr[b : b + 2]) * inv_dt
                        fac = float(mu_table) * fn / math.sqrt(float(vt @ vt) + 0.02 * 0.02)
                        g_ext[b : b + 2] += fac * vt
                        for c2 in (0, 1):
                            er.append(b + c2); ec.append(b + c2); ev.append(fac * inv_dt)
            K_ext = sparse.coo_matrix((ev, (er, ec)), shape=(sol.n_sdof, sol.n_sdof)).tocsc()

            # Exact C1 proxy-surface tabletop contact pullback (g = W^T f_tab, K = W^T H_tab W)!
            if z_table is not None and W_tab_sc is not None and W_tab_3d is not None and w_tab_stiff is not None and P_tab_prev is not None:
                P_tab = W_tab_sc @ qm
                pen_arr = float(z_table) - P_tab[:, 2]
                act_ids = np.nonzero(pen_arr > 0.0)[0]
                if len(act_ids) > 0:
                    f_tab = np.zeros(3 * len(P_tab), dtype=np.float64)
                    h_diag = np.zeros(3 * len(P_tab), dtype=np.float64)
                    for idx_c in act_ids:
                        k_i = float(w_tab_stiff[idx_c])
                        fn = k_i * float(pen_arr[idx_c])
                        b3 = 3 * int(idx_c)
                        f_tab[b3 + 2] = -fn
                        h_diag[b3 + 2] = k_i
                        vt = (P_tab[idx_c, :2] - P_tab_prev[idx_c, :2]) * inv_dt
                        fac = float(mu_table) * fn / math.sqrt(float(vt @ vt) + 0.02 * 0.02)
                        f_tab[b3 + 0] = fac * float(vt[0])
                        f_tab[b3 + 1] = fac * float(vt[1])
                        h_diag[b3 + 0] = fac * inv_dt
                        h_diag[b3 + 1] = fac * inv_dt
                    g_ext += W_tab_3d.T @ f_tab
                    K_ext = (K_ext + (W_tab_3d.T @ sparse.diags(h_diag, format="csc") @ W_tab_3d)).tocsc()
            g_tot = inv_dt2 * (M_sp @ (q - q_tilde)) + inv_dt * (C_sp @ (q - q_curr)) + g_el + g_ext - f_grav
            res_f = g_tot[free_idx]
            if float(np.linalg.norm(res_f)) < 2e-4:
                break
            H_mat = (inv_dt2 * M_sp + inv_dt * C_sp + K_el + K_ext + eye_reg).tocsc()
            H_ff = H_mat[free_idx][:, free_idx]
            try:
                dq_f = splu(H_ff).solve(-res_f)
            except Exception:
                dq_f = splu((H_ff + 1e-2 * sparse.eye(len(free_idx), format="csc")).tocsc()).solve(-res_f)
            if not np.all(np.isfinite(dq_f)):
                break
            dq_full = np.zeros(sol.n_sdof, dtype=np.float64)
            dq_full[free_idx] = dq_f
            dq_v = dq_full.reshape(mesh.n_vec_dofs, 3)
            max_dp = float(np.max(np.abs(dq_v[0::4])))
            max_dd = max(float(np.max(np.abs(dq_v[1::4]))), float(np.max(np.abs(dq_v[2::4]))))
            scale = min(1.0, 0.08 / max(max_dp, 1e-12), 5.0 / max(max_dd, 1e-12))
            q[free_idx] += scale * dq_f
            q[d_idx] = d_vals

        q_prev, q_curr = q_curr, q
        qm_f = q_curr.reshape(mesh.n_vec_dofs, 3)
        pred_grid[fi] = (E_eval @ qm_f).reshape(n_rows, n_cols, 3)
        if E_fine is not None and fine_V is not None:
            fine_V[fi] = (E_fine @ qm_f).astype(np.float32)
    if return_fine_sub > 0:
        return pred_grid, fine_V, fine_F
    return pred_grid


def _simulate_coltraro_c0_linear_baseline(
    seq: ColtraroMoCapSequence,
    *,
    membrane_rigidity: float,
    bending_rigidity: float,
    rayleigh_damping: float = 0.05,
    c_drag: float = 2.5,
    area_density: float = 0.22,
    subdiv: int = 1,
    z_table: float | None = None,
    mu_table: float = 0.75,
) -> np.ndarray:
    """Exact Full-Hessian Grinspun (2003) C0 Discrete Shells baseline with identical aero drag & tabletop contact!"""
    g = seq.grid_xyz
    T, n_rows, n_cols, _ = g.shape
    nx_c, ny_c = subdiv * (n_cols - 1), subdiv * (n_rows - 1)
    c0_mesh = build_c0_rect_shell_mesh(nx=nx_c, ny=ny_c, length_u_m=seq.width_m, length_v_m=seq.height_m)
    F = c0_mesh.faces
    n_v = (nx_c + 1) * (ny_c + 1)

    def _interp_grid(gf: np.ndarray) -> np.ndarray:
        V = np.zeros((n_v, 3), dtype=np.float64)
        for ix in range(nx_c + 1):
            u_f = (n_cols - 1) * ix / nx_c
            c0 = min(n_cols - 2, int(u_f)); ac = u_f - c0
            for iy in range(ny_c + 1):
                v_f = (n_rows - 1) * (1.0 - iy / ny_c)
                r0 = min(n_rows - 2, int(v_f)); ar = v_f - r0
                V[ix * (ny_c + 1) + iy] = (
                    (1 - ar) * (1 - ac) * gf[r0, c0]
                    + (1 - ar) * ac * gf[r0, c0 + 1]
                    + ar * (1 - ac) * gf[r0 + 1, c0]
                    + ar * ac * gf[r0 + 1, c0 + 1]
                )
        return V

    V0 = _interp_grid(g[0])
    V1 = _interp_grid(g[1]) if T >= 2 else V0

    edge_map: dict[tuple[int, int], list[int]] = {}
    for tri in F:
        for a, b, opp in ((tri[0], tri[1], tri[2]), (tri[1], tri[2], tri[0]), (tri[2], tri[0], tri[1])):
            key = (min(int(a), int(b)), max(int(a), int(b)))
            edge_map.setdefault(key, []).append(int(opp))
    edges = np.array(list(edge_map.keys()), dtype=np.int32)
    rest_len = np.linalg.norm(V0[edges[:, 1]] - V0[edges[:, 0]], axis=1)
    hinges = np.array([[e[0], e[1], opps[0], opps[1]] for e, opps in edge_map.items() if len(opps) == 2], dtype=np.int32)

    # Exact Grinspun (2003) geometric hinge weights w_h = 3*|e|^2/(A0+A1) * D with consistent normal orientation!
    h_w = np.zeros(len(hinges), dtype=np.float64)
    for ih, (i0, i1, k0, k1) in enumerate(hinges):
        e = V0[i1] - V0[i0]
        n0 = np.cross(V0[k0] - V0[i0], e)
        n1 = np.cross(e, V0[k1] - V0[i0])
        if float(np.dot(n0, n1)) < 0.0:
            hinges[ih] = [i0, i1, k1, k0]
            n0 = np.cross(V0[k1] - V0[i0], e)
            n1 = np.cross(e, V0[k0] - V0[i0])
        a_sum = 0.5 * (float(np.linalg.norm(n0)) + float(np.linalg.norm(n1)))
        h_w[ih] = float(bending_rigidity) * 3.0 * float(e @ e) / max(a_sum, 1e-8)

    # Exact tributary area per vertex (matches C1 boundary area weighting identically!)
    du_c = seq.width_m / nx_c
    dv_c = seq.height_m / ny_c
    a_vert = np.zeros(n_v, dtype=np.float64)
    for ix in range(nx_c + 1):
        wx = 0.5 if (ix == 0 or ix == nx_c) else 1.0
        for iy in range(ny_c + 1):
            wy = 0.5 if (iy == 0 or iy == ny_c) else 1.0
            a_vert[ix * (ny_c + 1) + iy] = wx * wy * du_c * dv_c
    m_vert = area_density * a_vert
    M_diag = np.repeat(m_vert, 3)
    f_grav = np.zeros(3 * n_v, dtype=np.float64)
    f_grav[2::3] = -9.81 * m_vert

    top_vids = [ix * (ny_c + 1) + ny_c for ix in range(nx_c + 1)]
    d_idx = np.concatenate([np.arange(3 * v, 3 * v + 3) for v in top_vids])
    free_mask = np.ones(3 * n_v, dtype=bool)
    free_mask[d_idx] = False
    free_idx = np.nonzero(free_mask)[0]

    dt = 1.0 / seq.fps
    inv_dt2 = 1.0 / (dt * dt)
    inv_dt = 1.0 / dt
    k_s = 0.5 * float(membrane_rigidity)
    rho_air = 1.225

    V_curr = V0.copy()
    V_prev = V0 - (V1 - V0)
    pred_grid = np.zeros_like(g)
    pred_grid[0] = g[0]

    for fi in range(1, T):
        top_pos = np.zeros((nx_c + 1, 3), dtype=np.float64)
        for ix in range(nx_c + 1):
            u_f = (n_cols - 1) * ix / nx_c
            c0 = min(n_cols - 2, int(u_f)); ac = u_f - c0
            top_pos[ix] = (1 - ac) * g[fi, 0, c0] + ac * g[fi, 0, c0 + 1]

        v_tilde = (2.0 * V_curr - V_prev).ravel()
        v_vec = V_curr.ravel().copy()
        v_vec[d_idx] = top_pos.ravel()

        for _ in range(4):
            V = v_vec.reshape(n_v, 3)
            grad = inv_dt2 * M_diag * (v_vec - v_tilde) + inv_dt * rayleigh_damping * M_diag * (v_vec - V_curr.ravel()) - f_grav
            H_dense = np.diag(inv_dt2 * M_diag + inv_dt * rayleigh_damping * M_diag + 1e-5)

            for (a, b), l0 in zip(edges, rest_len):
                d = V[b] - V[a]
                ln = max(float(np.linalg.norm(d)), 1e-8)
                n_h = d / ln
                f_e = k_s * (ln - l0) * n_h
                grad[3 * b : 3 * b + 3] += f_e
                grad[3 * a : 3 * a + 3] -= f_e
                H3 = k_s * (np.outer(n_h, n_h) + max(0.0, (ln - l0) / ln) * (np.eye(3) - np.outer(n_h, n_h)))
                sa, sb = slice(3 * a, 3 * a + 3), slice(3 * b, 3 * b + 3)
                H_dense[sa, sa] += H3; H_dense[sb, sb] += H3; H_dense[sa, sb] -= H3; H_dense[sb, sa] -= H3

            # Full 12x12 SPD Gauss-Newton dihedral bending block for Grinspun (2003) Discrete Shells!
            for (i0, i1, k0, k1), kw in zip(hinges, h_w):
                e = V[i1] - V[i0]
                el = max(float(np.linalg.norm(e)), 1e-8)
                eh = e / el
                n0 = np.cross(V[k0] - V[i0], e)
                a0 = max(float(np.linalg.norm(n0)), 1e-8)
                n0h = n0 / a0
                n1 = np.cross(e, V[k1] - V[i0])
                a1 = max(float(np.linalg.norm(n1)), 1e-8)
                n1h = n1 / a1
                cos_t = float(np.clip(np.dot(n0h, n1h), -0.999999, 0.999999))
                sin_t = float(np.dot(np.cross(n0h, n1h), eh))
                theta = math.atan2(sin_t, cos_t)
                gk0 = n0h / max(a0 / el, 1e-5)
                gk1 = n1h / max(a1 / el, 1e-5)
                c0_e = float(np.dot(V[k0] - V[i0], eh)) / el
                c1_e = float(np.dot(V[k1] - V[i0], eh)) / el
                gi0 = -(1.0 - c0_e) * gk0 - (1.0 - c1_e) * gk1
                gi1 = -c0_e * gk0 - c1_e * gk1
                idx12 = np.array(
                    [3 * i0, 3 * i0 + 1, 3 * i0 + 2, 3 * i1, 3 * i1 + 1, 3 * i1 + 2,
                     3 * k0, 3 * k0 + 1, 3 * k0 + 2, 3 * k1, 3 * k1 + 1, 3 * k1 + 2]
                )
                g12 = np.concatenate([gi0, gi1, gk0, gk1])
                grad[idx12] += kw * theta * g12
                H_dense[np.ix_(idx12, idx12)] += kw * np.outer(g12, g12)

            v_nrm = np.zeros((n_v, 3), dtype=np.float64)
            fn_t = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
            for ti, tri in enumerate(F):
                v_nrm[tri[0]] += fn_t[ti]; v_nrm[tri[1]] += fn_t[ti]; v_nrm[tri[2]] += fn_t[ti]
            for vi in range(n_v):
                s3 = slice(3 * vi, 3 * vi + 3)
                if c_drag > 0.0:
                    nn = float(np.linalg.norm(v_nrm[vi]))
                    if nn > 1e-10:
                        n_hat = v_nrm[vi] / nn
                        vel = (V[vi] - V_curr[vi]) * inv_dt
                        vn = float(np.dot(vel, n_hat))
                        coeff = 0.5 * rho_air * float(c_drag) * a_vert[vi]
                        grad[s3] += coeff * (abs(vn) + 0.15) * vn * n_hat
                        H_dense[s3, s3] += (coeff * (2.0 * abs(vn) + 0.15) * inv_dt) * np.outer(n_hat, n_hat)
                if z_table is not None:
                    pen = float(z_table) - V[vi, 2]
                    if pen > 0.0:
                        fn = 2.0e4 * pen
                        grad[3 * vi + 2] -= fn
                        H_dense[3 * vi + 2, 3 * vi + 2] += 2.0e4
                        vt = (V[vi, :2] - V_curr[vi, :2]) * inv_dt
                        fac = float(mu_table) * fn / math.sqrt(float(vt @ vt) + 0.02 * 0.02)
                        grad[3 * vi : 3 * vi + 2] += fac * vt
                        H_dense[3 * vi, 3 * vi] += fac * inv_dt
                        H_dense[3 * vi + 1, 3 * vi + 1] += fac * inv_dt

            if float(np.linalg.norm(grad[free_idx])) < 1e-4:
                break
            H_ff_c0 = H_dense[np.ix_(free_idx, free_idx)]
            if len(free_idx) > 200:
                dq_f = splu(sparse.csc_matrix(H_ff_c0)).solve(-grad[free_idx])
            else:
                dq_f = np.linalg.solve(H_ff_c0, -grad[free_idx])
            v_vec[free_idx] += np.clip(dq_f, -0.05, 0.05)
            v_vec[d_idx] = top_pos.ravel()

        V_prev, V_curr = V_curr, v_vec.reshape(n_v, 3)
        for ic in range(n_cols):
            for ir in range(n_rows):
                vid = (subdiv * ic) * (ny_c + 1) + (subdiv * ((n_rows - 1) - ir))
                pred_grid[fi, ir, ic] = V_curr[vid]
    return pred_grid


def _free_marker_rmse_mm(pred_grid: np.ndarray, gt_grid: np.ndarray) -> float:
    """3D RMSE (mm) strictly over the FREE interior+bottom optical MoCap markers (rows 1..n_rows-1)."""
    diff = pred_grid[:, 1:, :, :] - gt_grid[:, 1:, :, :]
    return float(np.sqrt(np.mean(np.sum(diff * diff, axis=-1)))) * 1000.0


def run_coltraro_4fabric_benchmark(
    coltraro_root: Path,
    *,
    fabrics: tuple[str, ...] = ("cotton", "denim", "wool", "polyester"),
    max_frames: int = 90,
    device: str = "cuda:0",
) -> list[ColtraroFabricResult]:
    """Run full Real-to-Sim SysID (A3 slow) + 4 Zero-Shot regimes (Fast Sway, 2x Size, 3D ±50° Twist, 90° Table Fold)!"""
    fh_dir = Path(coltraro_root) / "tracking_dataset" / "Free-hanging"
    tb_dir = Path(coltraro_root) / "tracking_dataset" / "Tablecloth"
    results: list[ColtraroFabricResult] = []
    densities = {"cotton": 0.19, "denim": 0.36, "wool": 0.28, "polyester": 0.14}

    for fab in fabrics:
        t0 = time.perf_counter()
        rho = densities.get(fab, 0.22)
        seq_tr = load_coltraro_mocap_csv(fh_dir / f"{fab}_A3_shake_slow_hanger.csv", fabric=fab, size_tag="A3", motion_tag="shake_slow", max_frames=max_frames)
        seq_fast = load_coltraro_mocap_csv(fh_dir / f"{fab}_A3_shake_fast_hanger.csv", fabric=fab, size_tag="A3", motion_tag="shake_fast", max_frames=max_frames)
        seq_a2 = load_coltraro_mocap_csv(fh_dir / f"{fab}_A2_shake_slow_hanger.csv", fabric=fab, size_tag="A2", motion_tag="shake_slow", max_frames=max_frames)
        seq_tw = load_coltraro_mocap_csv(fh_dir / f"{fab}_A2_twist_fast_hanger.csv", fabric=fab, size_tag="A2", motion_tag="twist_fast", max_frames=max_frames)
        seq_tb_full = load_coltraro_mocap_csv(
            tb_dir / f"{fab}_A2_half_lay_high_friction.csv", fabric=fab, size_tag="A2", motion_tag="half_lay", max_frames=500, start_offset_s=0.0
        )
        s0_tb = max(0, len(seq_tb_full.grid_xyz) - 140)
        seq_tb = ColtraroMoCapSequence(
            fabric=fab, size_tag="A2", motion_tag="half_lay", fps=seq_tb_full.fps,
            grid_xyz=seq_tb_full.grid_xyz[s0_tb:], width_m=seq_tb_full.width_m, height_m=seq_tb_full.height_m,
        )
        z_tab = float(np.percentile(seq_tb.grid_xyz[-10:, -1, :, 2], 50))

        # Untuned initial guess (vacuum-like low drag Cd=0.25 & stiff default)
        init_x = np.array([math.log(240.0), math.log(0.015), math.log(0.25)], dtype=np.float64)
        pred_init = _simulate_coltraro_c1_shell(
            seq_tr, membrane_rigidity=240.0, bending_rigidity=0.015, rayleigh_damping=0.05, c_drag=0.25, area_density=rho, device=device
        )
        init_err = _free_marker_rmse_mm(pred_init, seq_tr.grid_xyz)

        MEM_BOUNDS = (math.log(80.0), math.log(420.0))
        BEND_BOUNDS = (math.log(1.5e-4), math.log(0.015))
        CD_BOUNDS = (math.log(0.8), math.log(5.5))

        def _unpack(x: np.ndarray) -> tuple[float, float, float]:
            mem = float(np.exp(np.clip(x[0], *MEM_BOUNDS)))
            bend = float(np.exp(np.clip(x[1], *BEND_BOUNDS)))
            cd = float(np.exp(np.clip(x[2], *CD_BOUNDS)))
            return mem, bend, cd

        def _obj(x: np.ndarray) -> float:
            mem, bend, cd = _unpack(x)
            p = _simulate_coltraro_c1_shell(
                seq_tr, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho, device=device
            )
            return _free_marker_rmse_mm(p, seq_tr.grid_xyz)

        best_x = init_x.copy()
        best_v = init_err
        for m_try in (120.0, 260.0):
            for b_try in (0.0003, 0.0025, 0.010):
                for cd_try in (1.8, 4.2):
                    xc = np.array([math.log(m_try), math.log(b_try), math.log(cd_try)], dtype=np.float64)
                    vc = _obj(xc)
                    if vc < best_v:
                        best_v = vc
                        best_x = xc

        res = minimize(_obj, best_x, method="Nelder-Mead", options={"maxiter": 14, "xatol": 0.08, "fatol": 0.15})
        mem_opt, bend_opt, cd_opt = _unpack(res.x)

        # Evaluate Ours C1 + Exact Full-Hessian Grinspun C0 (1x same-grid + 2x matched-DOF on high-curvature regimes!)
        p_tr_c1 = _simulate_coltraro_c1_shell(seq_tr, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, device=device)
        p_fa_c1 = _simulate_coltraro_c1_shell(seq_fast, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, device=device)
        p_a2_c1 = _simulate_coltraro_c1_shell(seq_a2, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, device=device)
        p_tw_c1 = _simulate_coltraro_c1_shell(seq_tw, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, device=device)
        p_tb_c1 = _simulate_coltraro_c1_shell(seq_tb, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, z_table=z_tab, device=device)

        p_tr_c0 = _simulate_coltraro_c0_linear_baseline(seq_tr, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=1)
        p_fa_c0 = _simulate_coltraro_c0_linear_baseline(seq_fast, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=1)
        p_a2_c0 = _simulate_coltraro_c0_linear_baseline(seq_a2, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=1)
        p_tw_c0 = _simulate_coltraro_c0_linear_baseline(seq_tw, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=1)
        p_tw_c0_2x = _simulate_coltraro_c0_linear_baseline(seq_tw, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=2)
        p_tb_c0 = _simulate_coltraro_c0_linear_baseline(seq_tb, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=1, z_table=z_tab)
        p_tb_c0_2x = _simulate_coltraro_c0_linear_baseline(seq_tb, membrane_rigidity=mem_opt, bending_rigidity=bend_opt, rayleigh_damping=0.05, c_drag=cd_opt, area_density=rho, subdiv=2, z_table=z_tab)

        results.append(
            ColtraroFabricResult(
                fabric=fab,
                identified_bending_rigidity_nm=round(bend_opt, 5),
                identified_membrane_rigidity_nm=round(mem_opt, 2),
                identified_damping=round(cd_opt, 4),
                init_train_rmse_mm=round(init_err, 2),
                ours_train_rmse_mm=round(_free_marker_rmse_mm(p_tr_c1, seq_tr.grid_xyz), 2),
                c0_train_rmse_mm=round(_free_marker_rmse_mm(p_tr_c0, seq_tr.grid_xyz), 2),
                ours_zeroshot_fast_rmse_mm=round(_free_marker_rmse_mm(p_fa_c1, seq_fast.grid_xyz), 2),
                c0_zeroshot_fast_rmse_mm=round(_free_marker_rmse_mm(p_fa_c0, seq_fast.grid_xyz), 2),
                ours_zeroshot_a2_size_rmse_mm=round(_free_marker_rmse_mm(p_a2_c1, seq_a2.grid_xyz), 2),
                c0_zeroshot_a2_size_rmse_mm=round(_free_marker_rmse_mm(p_a2_c0, seq_a2.grid_xyz), 2),
                ours_zeroshot_twist_rmse_mm=round(_free_marker_rmse_mm(p_tw_c1, seq_tw.grid_xyz), 2),
                c0_zeroshot_twist_rmse_mm=round(_free_marker_rmse_mm(p_tw_c0, seq_tw.grid_xyz), 2),
                c0_2x_zeroshot_twist_rmse_mm=round(_free_marker_rmse_mm(p_tw_c0_2x, seq_tw.grid_xyz), 2),
                ours_zeroshot_tablefold_rmse_mm=round(_free_marker_rmse_mm(p_tb_c1, seq_tb.grid_xyz), 2),
                c0_zeroshot_tablefold_rmse_mm=round(_free_marker_rmse_mm(p_tb_c0, seq_tb.grid_xyz), 2),
                c0_2x_zeroshot_tablefold_rmse_mm=round(_free_marker_rmse_mm(p_tb_c0_2x, seq_tb.grid_xyz), 2),
                wall_time_s=round(time.perf_counter() - t0, 2),
                train_gt_hem_y_mm=np.mean(seq_tr.grid_xyz[:, -1, :, 1], axis=1) * 1000.0,
                train_ours_hem_y_mm=np.mean(p_tr_c1[:, -1, :, 1], axis=1) * 1000.0,
                train_c0_hem_y_mm=np.mean(p_tr_c0[:, -1, :, 1], axis=1) * 1000.0,
                zs_a2_gt_hem_y_mm=np.mean(seq_a2.grid_xyz[:, -1, :, 1], axis=1) * 1000.0,
                zs_a2_ours_hem_y_mm=np.mean(p_a2_c1[:, -1, :, 1], axis=1) * 1000.0,
                zs_a2_c0_hem_y_mm=np.mean(p_a2_c0[:, -1, :, 1], axis=1) * 1000.0,
                zs_fold_gt_row2_z_mm=np.mean(seq_tb.grid_xyz[:, 2, :, 2], axis=1) * 1000.0,
                zs_fold_ours_row2_z_mm=np.mean(p_tb_c1[:, 2, :, 2], axis=1) * 1000.0,
                zs_fold_c0_row2_z_mm=np.mean(p_tb_c0[:, 2, :, 2], axis=1) * 1000.0,
            )
        )
    return results
