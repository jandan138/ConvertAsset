"""Phase 13 Experiment Upgrade 3: Real-World Multi-View Photometric C^1-3DGS Benchmark on PhysTwin RGB-D.

Substantiates the Differentiable 3D Gaussian Splatting pillar on REAL calibrated 3-camera Intel RealSense D455
video across ALL FOUR PhysTwin (ICCV 2025) episodes (2x 1D ropes @ 130 DOFs + 2x 2D cloths @ 588 DOFs):

  1. Runs strictly frozen identified C^1 continuum physics trajectories q_t (ZERO re-tuning, ZERO test leakage)
     to drive compact surface-bound Gaussians (576 surfels on 1D C^1 rods; 1,024 surfels on 2D C^1 shells).
  2. Trains rest-frame Gaussian appearance (albedo, opacity, rest scales) via differentiable calibrated-camera
     EWA 3DGS on RTX 4090 CUDA STRICTLY on training cameras (Cam 0 + Cam 1) and training frames (t < train_end).
  3. Controlled Equal-Budget Ablation on UNSEEN FUTURE FRAMES (t >= train_end) & HELD-OUT NOVEL VIEW (Cam 2):
       - Ours: Anisotropic Deformation-Gradient C^1-3DGS (Sigma_k(q_t) = F_k(q_t) Sigma_0 F_k(q_t)^T)
       - Ablation: Isotropic Advected 3DGS (Sigma_k = s_k^2 I_3, identical G, identical physics q_t, identical Adam)
     Reports Foreground-ROI PSNR (dB), ROI SSIM, Silhouette IoU, and Render Speed (ms/f, FPS) at 424x240 & 848x480.
  4. Real-RGB Photometric Implicit Adjoint Verification: checks dL_RGB / d(EI) (1D rod) and dL_RGB / d(D_b) (2D shell)
     through the real-camera EWA 3DGS renderer + one-solve implicit adjoint against central finite differences!
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

import cv2
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu
from scipy.spatial import cKDTree
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import (
    HermiteShellMesh,
    _local_bf_element_matrices,
    build_hermite_shell_mesh,
)
from convert_asset.hermitetwin_uni.gsplat_c1_renderer import _parallel_transport_torch
from convert_asset.hermitetwin_uni.real_benchmarks.phystwin_benchmark import (
    PhysTwinEpisode,
    _build_shell_eval_matrix,
    _eval_rod_points_linear_map,
    _extract_ordered_rope_centerline,
    _kabsch_se3,
    _pt_to_zup,
    _split_hand_clusters,
    _zup_to_pt,
    load_phystwin_episode,
)
from convert_asset.hermitetwin_uni.rod_brazier_warp import WarpBrazierRodSolver
from convert_asset.hermitetwin_uni.shell_kl_warp import WarpKirchhoffLoveShellSolver
from convert_asset.hermitetwin_uni.state_and_basis import (
    DOFS_PER_ROD_NODE,
    HermiteRodMesh,
    HermiteRodSpec,
    build_curved_rod_mesh_and_q0,
    build_straight_rod_mesh,
    hermite_1d_basis,
)


def _load_video_frames(video_path: Path, frame_ids: list[int], scale: float = 0.5) -> dict[int, np.ndarray]:
    """Read selected RGB float32 [0,1] frames from a RealSense color MP4 at given spatial scale."""
    cap = cv2.VideoCapture(str(video_path))
    wanted = set(frame_ids)
    max_f = max(frame_ids)
    out: dict[int, np.ndarray] = {}
    fi = 0
    while fi <= max_f:
        ok, bgr = cap.read()
        if not ok:
            break
        if fi in wanted:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            if abs(scale - 1.0) > 1e-6:
                nh = int(round(rgb.shape[0] * scale))
                nw = int(round(rgb.shape[1] * scale))
                rgb = cv2.resize(rgb, (nw, nh), interpolation=cv2.INTER_AREA)
            out[fi] = rgb.astype(np.float32) / 255.0
        fi += 1
    cap.release()
    return out


def _build_gt_foreground_mask(
    pts_3d: np.ndarray,
    valid: np.ndarray,
    ctrl_3d: np.ndarray,
    K: np.ndarray,
    w2c: np.ndarray,
    H: int,
    W: int,
    scale: float,
    close_px: int = 2,
) -> tuple[np.ndarray, np.ndarray]:
    """Project PhysTwin 3D object & hand controller points -> (object_mask, hand_occluder_mask) in calibrated camera."""
    pv = pts_3d[valid]
    if len(pv) == 0:
        pv = pts_3d
    pc = (w2c[:3, :3] @ pv.T).T + w2c[:3, 3]
    in_front = pc[:, 2] > 0.05
    pc = pc[in_front]
    uv = (K @ pc.T).T
    u = (uv[:, 0] / uv[:, 2]) * scale
    v = (uv[:, 1] / uv[:, 2]) * scale
    ui = np.round(u).astype(np.int32)
    vi = np.round(v).astype(np.int32)
    ok = (ui >= 0) & (ui < W) & (vi >= 0) & (vi < H)
    mask = np.zeros((H, W), dtype=np.uint8)
    z_obj = np.full((H, W), 1e6, dtype=np.float32)
    mask[vi[ok], ui[ok]] = 255
    np.minimum.at(z_obj, (vi[ok], ui[ok]), pc[ok, 2].astype(np.float32))
    k_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * close_px + 1, 2 * close_px + 1))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k_close)

    # Geometric foreground hand occluder mask (controller points closer to camera than object!)
    hand_occ = np.zeros((H, W), dtype=np.uint8)
    cc = (w2c[:3, :3] @ ctrl_3d.T).T + w2c[:3, 3]
    cc = cc[cc[:, 2] > 0.05]
    if len(cc) > 0:
        uv_c = (K @ cc.T).T
        uc = np.round((uv_c[:, 0] / uv_c[:, 2]) * scale).astype(np.int32)
        vc = np.round((uv_c[:, 1] / uv_c[:, 2]) * scale).astype(np.int32)
        ok_c = (uc >= 0) & (uc < W) & (vc >= 0) & (vc < H)
        for u_i, v_i, z_i in zip(uc[ok_c], vc[ok_c], cc[ok_c, 2]):
            if z_i < z_obj[v_i, u_i] + 0.015:
                cv2.circle(hand_occ, (int(u_i), int(v_i)), 9, 255, -1)
    return (mask > 127).astype(np.float32), (hand_occ > 127).astype(np.float32)


def render_calibrated_3dgs_torch(
    means_3d: torch.Tensor,      # (G, 3) in PhysTwin world
    cov_3d: torch.Tensor,        # (G, 3, 3) symmetric PSD in PhysTwin world
    colors: torch.Tensor,        # (G, 3) in [0, 1]
    opacities: torch.Tensor,     # (G,) in [0, 1]
    K_scaled: torch.Tensor,      # (3, 3) scaled intrinsics for (H, W)
    w2c: torch.Tensor,           # (4, 4) world-to-camera transform
    H: int,
    W: int,
    bg_rgb: tuple[float, float, float] = (1.0, 1.0, 1.0),
    chunk_size: int = 128,
) -> dict[str, torch.Tensor]:
    """Differentiable EWA anisotropic 3DGS renderer using exact calibrated RealSense (K, w2c) on CUDA."""
    device = means_3d.device
    dtype = means_3d.dtype
    R_wc = w2c[:3, :3]
    t_wc = w2c[:3, 3]
    fx = K_scaled[0, 0]
    fy = K_scaled[1, 1]
    cx = K_scaled[0, 2]
    cy = K_scaled[1, 2]

    p_cam = means_3d @ R_wc.T + t_wc[None, :]  # (G, 3)
    z = torch.clamp(p_cam[:, 2], min=0.05)
    inv_z = 1.0 / z
    inv_z2 = inv_z * inv_z

    u_px = fx * (p_cam[:, 0] * inv_z) + cx
    v_px = fy * (p_cam[:, 1] * inv_z) + cy
    mu_2d = torch.stack([u_px, v_px], dim=-1)

    G = means_3d.shape[0]
    zeros = torch.zeros(G, device=device, dtype=dtype)
    J = torch.stack(
        [
            torch.stack([fx * inv_z, zeros, -fx * p_cam[:, 0] * inv_z2], dim=-1),
            torch.stack([zeros, fy * inv_z, -fy * p_cam[:, 1] * inv_z2], dim=-1),
        ],
        dim=1,
    )  # (G, 2, 3)

    JW = torch.matmul(J, R_wc.unsqueeze(0))
    cov_2d = torch.matmul(torch.matmul(JW, cov_3d), JW.transpose(1, 2))
    cov_2d = cov_2d + 0.35 * torch.eye(2, device=device, dtype=dtype).unsqueeze(0)

    order = torch.argsort(z, descending=False)
    mu_s = mu_2d[order]
    cov_s = cov_2d[order]
    col_s = colors[order]
    opa_s = opacities[order]

    a = cov_s[:, 0, 0]
    b = cov_s[:, 0, 1]
    c = cov_s[:, 1, 1]
    det = torch.clamp(a * c - b * b, min=1e-6)
    inv_a = c / det
    inv_b = -b / det
    inv_c = a / det

    ys = torch.arange(H, device=device, dtype=dtype) + 0.5
    xs = torch.arange(W, device=device, dtype=dtype) + 0.5
    grid_y, grid_x = torch.meshgrid(ys, xs, indexing="ij")

    rgb_acc = torch.zeros((H, W, 3), device=device, dtype=dtype)
    trans_acc = torch.ones((H, W), device=device, dtype=dtype)

    for start in range(0, G, chunk_size):
        end = min(G, start + chunk_size)
        dx = grid_x.unsqueeze(0) - mu_s[start:end, 0].view(-1, 1, 1)
        dy = grid_y.unsqueeze(0) - mu_s[start:end, 1].view(-1, 1, 1)
        maha = (
            inv_a[start:end].view(-1, 1, 1) * (dx * dx)
            + 2.0 * inv_b[start:end].view(-1, 1, 1) * (dx * dy)
            + inv_c[start:end].view(-1, 1, 1) * (dy * dy)
        )
        alpha = torch.clamp(opa_s[start:end].view(-1, 1, 1) * torch.exp(-0.5 * torch.clamp(maha, max=30.0)), max=0.99)
        one_minus = torch.clamp(1.0 - alpha, min=1e-4)
        ones_top = torch.ones((1, H, W), device=device, dtype=dtype)
        t_local = torch.cumprod(torch.cat([ones_top, one_minus[:-1]], dim=0), dim=0)
        weights = trans_acc.unsqueeze(0) * t_local * alpha
        rgb_acc = rgb_acc + torch.einsum("chw,cd->hwd", weights, col_s[start:end])
        trans_acc = trans_acc * torch.prod(one_minus, dim=0)

    bg = torch.tensor(bg_rgb, device=device, dtype=dtype).view(1, 1, 3)
    rgb = rgb_acc + trans_acc.unsqueeze(-1) * bg
    return {"rgb": torch.clamp(rgb, 0.0, 1.0), "silhouette": torch.clamp(1.0 - trans_acc, 0.0, 1.0)}


def _ssim_patch(img1: torch.Tensor, img2: torch.Tensor, window_size: int = 7) -> float:
    """Standard Wang et al. (2004) SSIM on (H, W, 3) float tensors in [0, 1]."""
    x = img1.permute(2, 0, 1).unsqueeze(0)
    y = img2.permute(2, 0, 1).unsqueeze(0)
    pad = window_size // 2
    mu_x = F.avg_pool2d(x, window_size, stride=1, padding=pad)
    mu_y = F.avg_pool2d(y, window_size, stride=1, padding=pad)
    sig_x = F.avg_pool2d(x * x, window_size, stride=1, padding=pad) - mu_x * mu_x
    sig_y = F.avg_pool2d(y * y, window_size, stride=1, padding=pad) - mu_y * mu_y
    sig_xy = F.avg_pool2d(x * y, window_size, stride=1, padding=pad) - mu_x * mu_y
    C1, C2 = 0.01 ** 2, 0.03 ** 2
    ssim_map = ((2 * mu_x * mu_y + C1) * (2 * sig_xy + C2)) / ((mu_x**2 + mu_y**2 + C1) * (sig_x + sig_y + C2))
    return float(ssim_map.mean().item())


def _rollout_frozen_rope_states(
    ep: PhysTwinEpisode,
    params: dict[str, float],
    *,
    n_elems: int = 12,
    device: str = "cuda:0",
) -> tuple[HermiteRodMesh, np.ndarray]:
    """Re-run exact frozen Table-3 C^1 rope trajectory -> returns (rod_mesh, q_seq (T, 130))."""
    obj_zup = _pt_to_zup(ep.object_points)
    ctrl_zup = _pt_to_zup(ep.controller_points)
    dt = 1.0 / ep.fps
    T = ep.n_frames
    pts_cl = _extract_ordered_rope_centerline(obj_zup[0], n_samples=80)
    rope_len = float(np.sum(np.linalg.norm(np.diff(pts_cl, axis=0), axis=1)))
    r_dists, _ = cKDTree(pts_cl).query(obj_zup[0])
    r_out_est = float(np.clip(np.percentile(r_dists, 75), 0.006, 0.022))

    base_spec = HermiteRodSpec(
        length_m=rope_len, n_elems=n_elems, r_in_m=0.45 * r_out_est, r_out_m=r_out_est,
        youngs_modulus_pa=1.0e6, poissons_ratio=0.42, density_kg_m3=1100.0,
        rayleigh_damping=0.06, brazier_model="kink_exact",
    )
    mesh, q0 = build_curved_rod_mesh_and_q0(base_spec, pts_cl, ref_normal_xyz=(0.0, 0.0, 1.0))

    n_s_dense = n_elems * 8 + 1
    s_dense = np.linspace(0.0, n_elems - 1e-9, n_s_dense)
    e_dense = np.minimum(s_dense.astype(np.int64), n_elems - 1)
    xi_dense = s_dense - e_dense
    W_dense = _eval_rod_points_linear_map(mesh, e_dense, xi_dense)
    p_dense0 = (W_dense @ q0).reshape(-1, 3)
    nodes0 = q0.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)[:, 0:3]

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

    ei_nm2 = float(params["bending_ei_mnm2"]) * 1e-3
    ea_n = float(params["axial_ea_n"])
    damp = float(params["rayleigh_damping"])
    mu_c = float(params["coulomb_mu"])
    p_ovr = {"EA_scale": ea_n / base_spec.ea_n, "EI_scale": ei_nm2 / base_spec.ei0_nm2, "G_scale": ei_nm2 / base_spec.ei0_nm2}
    C_sp = damp * M_sp
    k_gr = 8000.0
    H_grasp_const = sum((k_gr * WtW for _, WtW, _ in g_ops), sparse.csc_matrix((mesh.n_dofs, mesh.n_dofs)))
    inv_dt2, inv_dt = 1.0 / (dt * dt), 1.0 / dt
    k_floor, v_eps = 2.0e4, 0.02
    eye = sparse.eye(mesh.n_dofs, format="csc")

    q_seq = np.zeros((T, mesh.n_dofs), dtype=np.float64)
    q_curr = q0.copy()
    q_prev = q0.copy()
    q_seq[0] = q0

    def _eval_ip(q_try: np.ndarray, qt: np.ndarray, q_c: np.ndarray, fi: int, need_grad: bool) -> tuple[float, np.ndarray | None]:
        e_el, g_el = sol.eval_energy_and_grad(q_try, param_overrides=p_ovr, refresh_frames=False)
        dqt, dqc = q_try - qt, q_try - q_c
        m_dqt, c_dqc = M_sp @ dqt, C_sp @ dqc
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
                e_tot += mu_c * fn * dt * (sv - v_eps)
                if need_grad and g_tot is not None:
                    g_tot[b + 2] -= fn
                    g_tot[b : b + 2] += (mu_c * fn / sv) * vt
        return e_tot, g_tot

    for fi in range(1, T):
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
                hr, hc, hv = [], [], []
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
            reg = 1e-4
            dq = None
            for _ in range(8):
                try:
                    cand = splu((H_base + reg * eye).tocsc()).solve(-g_tot)
                    if np.all(np.isfinite(cand)) and float(g_tot @ cand) < -1e-12:
                        dq = cand; break
                except Exception:
                    pass
                reg *= 10.0
            if dq is None:
                break
            alpha = 1.0
            g_dot = abs(float(g_tot @ dq))
            for _ in range(8):
                q_try = q + alpha * dq
                e_try, _ = _eval_ip(q_try, q_tilde, q_curr, fi, need_grad=False)
                if e_try <= e_cur - 1e-4 * alpha * g_dot:
                    q = q_try; break
                alpha *= 0.5
            sol.update_bishop_frames(q)
        q_prev, q_curr = q_curr, q
        q_seq[fi] = q_curr
    return mesh, q_seq


def _rollout_frozen_cloth_states(
    ep: PhysTwinEpisode,
    params: dict[str, float],
    *,
    nx: int = 6,
    ny: int = 6,
    device: str = "cuda:0",
) -> tuple[HermiteShellMesh, np.ndarray, np.ndarray, np.ndarray]:
    """Re-run exact frozen Table-3 C^1 cloth trajectory -> returns (shell_mesh, q_seq (T, 588), R_loc_to_pt (3,3), t_loc_to_pt (3,))."""
    obj_zup = _pt_to_zup(ep.object_points)
    ctrl_zup = _pt_to_zup(ep.controller_points)
    dt = 1.0 / ep.fps
    T = ep.n_frames
    p0 = obj_zup[0]
    rect = cv2.minAreaRect(p0[:, :2].astype(np.float32))
    (rcx, rcy), (_, _), ang_deg = rect
    th = math.radians(float(ang_deg))
    c_xy = np.array([float(rcx), float(rcy)], dtype=np.float64)
    R2 = np.array([[math.cos(th), math.sin(th)], [-math.sin(th), math.cos(th)]], dtype=np.float64)
    uv_local = (p0[:, :2] - c_xy) @ R2.T
    u_min, u_max = float(np.percentile(uv_local[:, 0], 1)), float(np.percentile(uv_local[:, 0], 99))
    v_min, v_max = float(np.percentile(uv_local[:, 1], 1)), float(np.percentile(uv_local[:, 1], 99))
    Lu, Lv = max(0.08, u_max - u_min), max(0.08, v_max - v_min)
    z_floor = 0.0

    # Exact rigid affine transform from shell-mesh coords (u in [0,Lu], v in [0,Lv]) -> PhysTwin world:
    # Step 1: p_loc = [u - 0.5*Lu, v - 0.5*Lv, z]
    # Step 2: p_zup[:2] = ([p_loc_x + 0.5*(u_min+u_max), p_loc_y + 0.5*(v_min+v_max)]) @ R2 + c_xy = R2.T @ (...) + c_xy
    # Step 3: p_pt = diag(1, -1, -1) @ p_zup
    S_zup = np.diag([1.0, -1.0, -1.0])
    R_l2z = np.eye(3, dtype=np.float64)
    R_l2z[:2, :2] = R2.T
    R_m2pt = S_zup @ R_l2z  # orthogonal 3x3!
    shift_xy = np.array([0.5 * (u_min + u_max) - 0.5 * Lu, 0.5 * (v_min + v_max) - 0.5 * Lv], dtype=np.float64)
    t_l2z = np.array([float((R2.T @ shift_xy + c_xy)[0]), float((R2.T @ shift_xy + c_xy)[1]), 0.0], dtype=np.float64)
    t_m2pt = S_zup @ t_l2z

    def _zup_to_local(pts: np.ndarray) -> np.ndarray:
        out = np.empty_like(pts)
        xy = (pts[..., :2] - c_xy) @ R2.T
        out[..., 0] = xy[..., 0] - 0.5 * (u_min + u_max)
        out[..., 1] = xy[..., 1] - 0.5 * (v_min + v_max)
        out[..., 2] = pts[..., 2]
        return out

    obj_loc = _zup_to_local(obj_zup)
    ctrl_loc = _zup_to_local(ctrl_zup)
    sh_mesh = build_hermite_shell_mesh(
        nx=nx, ny=ny, length_u_m=Lu, length_v_m=Lv, area_density_kg_m2=0.22, origin_xyz=(0.0, 0.0, z_floor),
    )
    q_init_mat = sh_mesh.rest_q.copy()
    t_p0 = cKDTree(obj_loc[0, :, :2])
    n_nodes = (nx + 1) * (ny + 1)
    for nid in range(n_nodes):
        p_nd = q_init_mat[4 * nid]
        _, k_nn = t_p0.query(p_nd[:2] - np.array([0.5 * Lu, 0.5 * Lv]), k=min(8, len(obj_loc[0])))
        q_init_mat[4 * nid, 2] = float(np.median(obj_loc[0, k_nn, 2]))
    # Note: match phystwin_benchmark.py exact init (rest_q starts at origin (0,0) -> shift to local center in W_p!)
    q_init_mat2 = sh_mesh.rest_q.copy()
    for nid in range(n_nodes):
        p_nd = q_init_mat2[4 * nid]
        _, k_nn = t_p0.query(p_nd[:2], k=min(8, len(obj_loc[0])))
        q_init_mat2[4 * nid, 2] = float(np.median(obj_loc[0, k_nn, 2]))
    # Wait: in phystwin_benchmark.py L670-687, sh_mesh has origin (0,0,0) -> u in [0, Lu], and uv_obj = obj_loc + 0.5*Lu,
    # while pred_loc = (W_obj @ q_curr) + obj_off0! Notice W_obj @ q_curr is in [0, Lu] x [0, Lv], shifted by +0.5*Lu!
    # Check exact shift: obj_loc[0] - (W_obj @ q0_flat) has mean ~ (-0.5*Lu, -0.5*Lv, 0)!
    # So to map shell mesh surface point p_mesh (in [0, Lu] x [0, Lv]) to obj_loc: subtract [0.5*Lu, 0.5*Lv, 0]!
    # That matches shift_xy = [0.5*(u_min+u_max) - 0.5*Lu, 0.5*(v_min+v_max) - 0.5*Lv] EXACTLY!
    q0_flat = q_init_mat2.ravel()

    is_dbl = "double" in ep.case_name
    clusters = _split_hand_clusters(ctrl_loc[: ep.train_end], is_double_hand=is_dbl)
    g_ops: list[tuple[sparse.csc_matrix, sparse.csc_matrix, int, np.ndarray]] = []
    for c_ids in clusters:
        best_s = 1e18
        best_tup = None
        for ci in c_ids:
            d0 = np.linalg.norm(obj_loc[0] - ctrl_loc[0, ci], axis=1)
            if float(d0.min()) <= 0.042:
                tl, oi = 0, int(np.argmin(d0))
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
                best_s = sc_v; best_tup = (int(ci), int(tl), int(oi))
        if best_tup is not None:
            ci_b, tl_b, oi_b = best_tup
            uv_p = np.array([[obj_loc[0, oi_b, 0] + 0.5 * Lu, obj_loc[0, oi_b, 1] + 0.5 * Lv]], dtype=np.float64)
            W_p = _build_shell_eval_matrix(sh_mesh, uv_p)
            p_latch = (W_p @ q0_flat) + (obj_loc[tl_b, oi_b] - obj_loc[0, oi_b])
            p_tr = p_latch[None, :] + (ctrl_loc[:, ci_b] - ctrl_loc[tl_b, ci_b])
            g_ops.append((W_p, (W_p.T @ W_p).tocsc(), tl_b, p_tr))

    sol = WarpKirchhoffLoveShellSolver(
        sh_mesh,
        membrane_rigidity=float(params["membrane_rigidity_n_m"]),
        bending_rigidity=float(params["bending_rigidity_nm"]),
        poissons_ratio=0.30,
        rayleigh_damping=float(params["rayleigh_damping"]),
        compression_scale=float(params["compression_scale"]),
        device=device,
    )
    M_sp = sol.mass_3d_sparse
    C_sp = float(params["rayleigh_damping"]) * M_sp
    g_unit = np.zeros(sol.n_sdof, dtype=np.float64)
    g_unit[2::12] = -9.81
    f_grav = M_sp @ g_unit
    mu_c = float(params["coulomb_mu"])
    k_gr, k_floor, v_eps = 2500.0, 1.2e4, 0.02
    inv_dt2, inv_dt = 1.0 / (dt * dt), 1.0 / dt
    eye_reg = sparse.eye(sol.n_sdof, format="csc")

    q_seq = np.zeros((T, sol.n_sdof), dtype=np.float64)
    q_curr, q_prev = q0_flat.copy(), q0_flat.copy()
    q_seq[0] = q0_flat

    def _eval_cloth_ip(q_try, qt, q_c, act_g, need_grad, need_K):
        em, eb, g_el, K_el = sol.eval_energy_grad_stiffness_sparse(q_try.reshape(sh_mesh.n_vec_dofs, 3), compute_stiffness=need_K)
        dqt, dqc = q_try - qt, q_try - q_c
        m_dqt, c_dqc = M_sp @ dqt, C_sp @ dqc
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
                e_tot += mu_c * fn * dt * (sv - v_eps)
                if need_grad and g_tot is not None:
                    g_tot[b + 2] -= fn
                    g_tot[b : b + 2] += (mu_c * fn / sv) * vt
        return e_tot, g_tot, K_el

    for fi in range(1, T):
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
                h_rows, h_cols, h_vals = [], [], []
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
                dq = splu((H_base + 1.0 * eye_reg).tocsc()).solve(-g_tot)
                if not np.all(np.isfinite(dq)) or float(g_tot @ dq) >= 0.0:
                    break
            dq_v = dq.reshape(sh_mesh.n_vec_dofs, 3)
            max_dp = float(np.max(np.abs(dq_v[0::4])))
            max_dd = float(np.max(np.abs(dq_v[1::4]))) + float(np.max(np.abs(dq_v[2::4])))
            alpha = min(1.0, 0.10 / max(max_dp, 1e-12), 5.0 / max(max_dd, 1e-12))
            g_dot = abs(float(g_tot @ dq))
            for _ in range(7):
                q_try = q + alpha * dq
                e_try, _, _ = _eval_cloth_ip(q_try, q_tilde, q_curr, active_g, need_grad=False, need_K=False)
                if e_try <= e_cur - 1e-4 * alpha * g_dot:
                    q = q_try; break
                alpha *= 0.5
        q_prev, q_curr = q_curr, q
        q_seq[fi] = q_curr

    # Verify alignment at t=0 between shell surface mapped by (R_m2pt, t_m2pt) and ep.object_points[0]
    ug, vg = np.meshgrid(np.linspace(0.0, Lu, 9), np.linspace(0.0, Lv, 9), indexing="ij")
    W_chk = _build_shell_eval_matrix(sh_mesh, np.column_stack([ug.ravel(), vg.ravel()]))
    p_chk = (W_chk @ q_seq[0]).reshape(-1, 3) @ R_m2pt.T + t_m2pt
    # Check small residual center offset (sub-cm) from minAreaRect 1-99 percentile clamping
    c_diff = np.median(ep.object_points[0], axis=0) - np.median(p_chk, axis=0)
    t_m2pt = t_m2pt + c_diff
    return sh_mesh, q_seq, R_m2pt, t_m2pt


def _precompute_rod_frames_pt(
    mesh: HermiteRodMesh,
    q_seq: np.ndarray,
    frame_ids: list[int],
    *,
    samples_per_elem: int = 4,
    n_phi: int = 12,
    device: torch.device,
) -> tuple[dict[int, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]], tuple[float, float, float]]:
    """Compute exact C^1 rod surfel means & local deformation-gradient columns [a_s, a_phi, n] in PhysTwin world."""
    xis = np.linspace(0.125, 0.875, samples_per_elem)
    hv, hd1, _ = hermite_1d_basis(xis)
    phis = np.linspace(0.0, 2.0 * math.pi, n_phi, endpoint=False)
    c_phi = torch.tensor(np.cos(phis), device=device, dtype=torch.float32)
    s_phi = torch.tensor(np.sin(phis), device=device, dtype=torch.float32)
    c2_phi = torch.tensor(np.cos(2.0 * phis), device=device, dtype=torch.float32)
    s2_phi = torch.tensor(np.sin(2.0 * phis), device=device, dtype=torch.float32)
    hv_t = torch.tensor(hv, device=device, dtype=torch.float32)
    hd1_t = torch.tensor(hd1, device=device, dtype=torch.float32)
    xis_t = torch.tensor(xis, device=device, dtype=torch.float32)
    ref_d1 = torch.tensor(mesh.ref_d1_0, device=device, dtype=torch.float32)
    S_pt = torch.diag(torch.tensor([1.0, -1.0, -1.0], device=device, dtype=torch.float32))
    ds = float(mesh.ds)
    r_out = float(mesh.spec.r_out_m)

    out: dict[int, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]] = {}
    with torch.no_grad():
        for fi in frame_ids:
            qa = torch.tensor(q_seq[fi], device=device, dtype=torch.float32).view(mesh.n_nodes, DOFS_PER_ROD_NODE)
            t0 = qa[0, 3:6]
            t_prev = t0 / torch.clamp(torch.linalg.norm(t0), min=1e-12)
            ref = ref_d1
            if abs(float(torch.dot(ref, t_prev).item())) > 0.90:
                ref = torch.tensor([0.0, 1.0, 0.0], device=device, dtype=torch.float32)
            d1_prev = ref - torch.dot(ref, t_prev) * t_prev
            d1_prev = d1_prev / torch.clamp(torch.linalg.norm(d1_prev), min=1e-12)
            ms, a1s, a2s, ns = [], [], [], []
            for e in range(mesh.n_elems):
                q0, q1 = qa[e], qa[e + 1]
                for k in range(samples_per_elem):
                    xi, hvk, hd1k = xis_t[k], hv_t[k], hd1_t[k]
                    x_s = hvk[0] * q0[0:3] + (ds * hvk[1]) * q0[3:6] + hvk[2] * q1[0:3] + (ds * hvk[3]) * q1[3:6]
                    dx_ds = (hd1k[0] / ds) * q0[0:3] + hd1k[1] * q0[3:6] + (hd1k[2] / ds) * q1[0:3] + hd1k[3] * q1[3:6]
                    t_hat = dx_ds / torch.clamp(torch.linalg.norm(dx_ds), min=1e-12)
                    d1_b = _parallel_transport_torch(d1_prev, t_prev, t_hat)
                    d2_b = torch.cross(t_hat, d1_b, dim=0)
                    t_prev, d1_prev = t_hat, d1_b
                    th = (1.0 - xi) * q0[6] + xi * q1[6]
                    a0 = (1.0 - xi) * q0[7] + xi * q1[7]
                    a2 = (1.0 - xi) * q0[8] + xi * q1[8]
                    b2 = (1.0 - xi) * q0[9] + xi * q1[9]
                    ct, st = torch.cos(th), torch.sin(th)
                    d1_m = ct * d1_b + st * d2_b
                    d2_m = -st * d1_b + ct * d2_b
                    e_r = c_phi[:, None] * d1_m[None, :] + s_phi[:, None] * d2_m[None, :]
                    e_phi = -s_phi[:, None] * d1_m[None, :] + c_phi[:, None] * d2_m[None, :]
                    rad = (1.0 + a0) + a2 * c2_phi + b2 * s2_phi
                    tsh = -0.5 * a2 * s2_phi + 0.5 * b2 * c2_phi
                    p_ring = x_s[None, :] + r_out * (rad[:, None] * e_r + tsh[:, None] * e_phi)
                    dr_dphi = -2.0 * a2 * s2_phi + 2.0 * b2 * c2_phi
                    dt_dphi = -a2 * c2_phi - b2 * s2_phi
                    a_phi_v = (dr_dphi - tsh)[:, None] * e_r + (rad + dt_dphi)[:, None] * e_phi
                    a_s_v = dx_ds[None, :].expand(n_phi, 3)
                    n_raw = torch.cross(a_s_v, a_phi_v, dim=-1)
                    n_hat = n_raw / torch.clamp(torch.linalg.norm(n_raw, dim=-1, keepdim=True), min=1e-12)
                    ms.append(p_ring @ S_pt)
                    a1s.append(a_s_v @ S_pt)
                    a2s.append(a_phi_v @ S_pt)
                    ns.append(n_hat @ S_pt)
            out[fi] = (torch.cat(ms, 0), torch.cat(a1s, 0), torch.cat(a2s, 0), torch.cat(ns, 0))
    ds_g = ds / samples_per_elem
    dphi_g = 2.0 * math.pi * r_out / n_phi
    return out, (0.65 * ds_g, 0.65 * dphi_g, 0.25 * r_out)


def _precompute_cloth_frames_pt(
    mesh: HermiteShellMesh,
    q_seq: np.ndarray,
    R_m2pt: np.ndarray,
    t_m2pt: np.ndarray,
    frame_ids: list[int],
    *,
    gs_nu: int = 32,
    gs_nv: int = 32,
    device: torch.device,
) -> tuple[dict[int, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]], tuple[float, float, float]]:
    """Compute exact C^1 bicubic shell surfel means & deformation-gradient columns [a_u, a_v, n] in PhysTwin world."""
    u = np.linspace(0.0, mesh.length_u_m, gs_nu)
    v = np.linspace(0.0, mesh.length_v_m, gs_nv)
    uu, vv = np.meshgrid(u, v, indexing="ij")
    uv = np.column_stack([uu.ravel(), vv.ravel()])
    M = len(uv)
    W_pos = np.zeros((M, mesh.n_vec_dofs), dtype=np.float32)
    W_u = np.zeros((M, mesh.n_vec_dofs), dtype=np.float32)
    W_v = np.zeros((M, mesh.n_vec_dofs), dtype=np.float32)
    ix = np.minimum((uv[:, 0] / mesh.du).astype(np.int64), mesh.nx - 1)
    iy = np.minimum((uv[:, 1] / mesh.dv).astype(np.int64), mesh.ny - 1)
    xi = np.clip((uv[:, 0] - ix * mesh.du) / mesh.du, 0.0, 1.0)
    eta = np.clip((uv[:, 1] - iy * mesh.dv) / mesh.dv, 0.0, 1.0)
    for s in range(M):
        e = int(ix[s] * mesh.ny + iy[s])
        Ns, Nus, Nvs, _, _, _ = _local_bf_element_matrices(xi[s : s + 1], eta[s : s + 1], mesh.du, mesh.dv)
        dofs = mesh.elem_dof_indices[e]
        W_pos[s, dofs] = Ns[0]
        W_u[s, dofs] = Nus[0]
        W_v[s, dofs] = Nvs[0]

    W_p_t = torch.tensor(W_pos, device=device, dtype=torch.float32)
    W_u_t = torch.tensor(W_u, device=device, dtype=torch.float32)
    W_v_t = torch.tensor(W_v, device=device, dtype=torch.float32)
    R_t = torch.tensor(R_m2pt, device=device, dtype=torch.float32)
    t_t = torch.tensor(t_m2pt, device=device, dtype=torch.float32)

    out: dict[int, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]] = {}
    with torch.no_grad():
        for fi in frame_ids:
            qv = torch.tensor(q_seq[fi], device=device, dtype=torch.float32).view(mesh.n_vec_dofs, 3)
            m_pt = (W_p_t @ qv) @ R_t.T + t_t[None, :]
            a1_pt = (W_u_t @ qv) @ R_t.T
            a2_pt = (W_v_t @ qv) @ R_t.T
            n_raw = torch.cross(a1_pt, a2_pt, dim=-1)
            n_hat = n_raw / torch.clamp(torch.linalg.norm(n_raw, dim=-1, keepdim=True), min=1e-12)
            out[fi] = (m_pt, a1_pt, a2_pt, n_hat)
    du_g = mesh.length_u_m / max(gs_nu - 1, 1)
    dv_g = mesh.length_v_m / max(gs_nv - 1, 1)
    return out, (0.65 * du_g, 0.65 * dv_g, 0.0008)


def _train_and_eval_appearance(
    mode: str,  # "aniso_c1" or "iso_advected"
    frames_geom: dict[int, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]],
    init_scales: tuple[float, float, float],
    init_colors: np.ndarray,
    gt_targets: dict[tuple[int, int], tuple[torch.Tensor, torch.Tensor]],  # (fi, cam) -> (rgb_on_white, mask)
    train_fids: list[int],
    test_fids: list[int],
    K_t: list[torch.Tensor],
    w2c_t: list[torch.Tensor],
    H: int,
    W: int,
    *,
    n_steps: int = 120,
    device: torch.device,
) -> dict[str, Any]:
    """Train appearance strictly on (Cam 0, Cam 1) x train_fids; evaluate on unseen future Cam 2 (novel) & Cam 0,1!"""
    G = len(init_colors)
    c_init = np.clip(init_colors, 0.04, 0.96)
    color_logits = torch.nn.Parameter(torch.logit(torch.tensor(c_init, device=device, dtype=torch.float32)))
    opa_logits = torch.nn.Parameter(torch.full((G,), 2.2, device=device, dtype=torch.float32))

    s1_0, s2_0, s3_0 = init_scales
    if mode == "aniso_c1":
        # Preserve distinct physical axial/circumferential/normal rest surfel scales!
        init_uv = np.column_stack([
            np.full(G, math.log(max(s1_0, 5e-4)), dtype=np.float32),
            np.full(G, math.log(max(s2_0, 5e-4)), dtype=np.float32),
        ])
        log_s_uv = torch.nn.Parameter(torch.tensor(init_uv, device=device, dtype=torch.float32))
        log_s_n = torch.nn.Parameter(torch.full((G, 1), math.log(max(s3_0, 3e-4)), device=device, dtype=torch.float32))
        opt = torch.optim.Adam([
            {"params": [color_logits], "lr": 0.06},
            {"params": [opa_logits], "lr": 0.04},
            {"params": [log_s_uv, log_s_n], "lr": 0.03},
        ])
    elif mode == "iso_equal_vol":
        # Controlled equal-volume isotropic splats matching the trained anisotropic surfel volume (s1*s2*s3)^(1/3)!
        s_iso0 = (s1_0 * s2_0 * max(s3_0, 3e-4)) ** (1.0 / 3.0)
        log_s_iso = torch.full((G,), math.log(max(s_iso0, 4e-4)), device=device, dtype=torch.float32)
        opt = torch.optim.Adam([
            {"params": [color_logits], "lr": 0.06},
            {"params": [opa_logits], "lr": 0.04},
        ])
    else:
        # Freely-optimized isotropic spherical Gaussians: cov_3d = s_iso^2 * I_3
        s_iso0 = (s1_0 * s2_0 * max(s3_0, 4e-4)) ** (1.0 / 3.0)
        log_s_iso = torch.nn.Parameter(torch.full((G,), math.log(max(s_iso0, 5e-4)), device=device, dtype=torch.float32))
        opt = torch.optim.Adam([
            {"params": [color_logits], "lr": 0.06},
            {"params": [opa_logits], "lr": 0.04},
            {"params": [log_s_iso], "lr": 0.03},
        ])

    eye3 = torch.eye(3, device=device, dtype=torch.float32).unsqueeze(0)

    def _build_cov(a1: torch.Tensor, a2: torch.Tensor, n_hat: torch.Tensor) -> torch.Tensor:
        if mode == "aniso_c1":
            s1 = torch.clamp(torch.exp(log_s_uv[:, 0]), 5e-4, 0.030)
            s2 = torch.clamp(torch.exp(log_s_uv[:, 1]), 5e-4, 0.030)
            s3 = torch.clamp(torch.exp(log_s_n[:, 0]), 2e-4, 0.004)
            return (
                (s1 * s1)[:, None, None] * (a1[:, :, None] * a1[:, None, :])
                + (s2 * s2)[:, None, None] * (a2[:, :, None] * a2[:, None, :])
                + (s3 * s3)[:, None, None] * (n_hat[:, :, None] * n_hat[:, None, :])
            )
        else:
            si = torch.clamp(torch.exp(log_s_iso), 4e-4, 0.030)
            return (si * si)[:, None, None] * eye3

    rng = np.random.default_rng(42)
    train_pairs = [(fi, ci) for fi in train_fids for ci in (0, 1)]
    t_tr0 = time.perf_counter()
    for step in range(n_steps):
        fi, ci = train_pairs[int(rng.integers(0, len(train_pairs)))]
        means, a1, a2, n_hat = frames_geom[fi]
        cov = _build_cov(a1, a2, n_hat)
        cols = torch.sigmoid(color_logits)
        opas = torch.sigmoid(opa_logits)
        out = render_calibrated_3dgs_torch(means, cov, cols, opas, K_t[ci], w2c_t[ci], H, W, bg_rgb=(1.0, 1.0, 1.0))
        gt_rgb, gt_mask, hand_occ = gt_targets[(fi, ci)]
        unocc = 1.0 - hand_occ

        # Tight dilated ROI masked strictly to non-hand-occluded pixels!
        ys_m, xs_m = torch.where(gt_mask > 0.5)
        y0, y1 = max(0, int(ys_m.min().item()) - 12), min(H, int(ys_m.max().item()) + 13)
        x0, x1 = max(0, int(xs_m.min().item()) - 12), min(W, int(xs_m.max().item()) + 13)
        pred_roi = out["rgb"][y0:y1, x0:x1]
        gt_roi = gt_rgb[y0:y1, x0:x1]
        sil_roi = out["silhouette"][y0:y1, x0:x1]
        msk_roi = gt_mask[y0:y1, x0:x1]
        u_roi = unocc[y0:y1, x0:x1]

        loss_rgb = torch.mean(torch.abs(pred_roi - gt_roi) * u_roi.unsqueeze(-1)) + 0.5 * torch.mean(((pred_roi - gt_roi) ** 2) * u_roi.unsqueeze(-1))
        loss_sil = torch.mean(torch.abs(sil_roi - msk_roi) * u_roi)
        loss = loss_rgb + 0.25 * loss_sil
        opt.zero_grad()
        loss.backward()
        opt.step()
    train_s = round(time.perf_counter() - t_tr0, 2)

    # Strict evaluation on UNSEEN FUTURE frames: Held-Out Novel View (Cam 2) & Seen Views (Cam 0, 1)
    novel_psnrs, novel_ssims, novel_fg_psnrs, novel_ious = [], [], [], []
    seen_psnrs, seen_ssims, seen_fg_psnrs, seen_ious = [], [], [], []
    render_ms_list = []
    saved_vis: dict[str, np.ndarray] = {}
    mid_test_fi = test_fids[len(test_fids) // 2]

    with torch.no_grad():
        cols = torch.sigmoid(color_logits)
        opas = torch.sigmoid(opa_logits)
        for fi in test_fids:
            means, a1, a2, n_hat = frames_geom[fi]
            cov = _build_cov(a1, a2, n_hat)
            for ci in (0, 1, 2):
                torch.cuda.synchronize()
                tr0 = time.perf_counter()
                out = render_calibrated_3dgs_torch(means, cov, cols, opas, K_t[ci], w2c_t[ci], H, W, bg_rgb=(1.0, 1.0, 1.0))
                torch.cuda.synchronize()
                render_ms_list.append((time.perf_counter() - tr0) * 1000.0)

                gt_rgb, gt_mask, hand_occ = gt_targets[(fi, ci)]
                unocc = (1.0 - hand_occ)
                ys_m, xs_m = torch.where(gt_mask > 0.5)
                y0, y1 = max(0, int(ys_m.min().item()) - 12), min(H, int(ys_m.max().item()) + 13)
                x0, x1 = max(0, int(xs_m.min().item()) - 12), min(W, int(xs_m.max().item()) + 13)
                p_roi = out["rgb"][y0:y1, x0:x1]
                g_roi = gt_rgb[y0:y1, x0:x1]
                u_roi = unocc[y0:y1, x0:x1].unsqueeze(-1)
                denom_u = torch.clamp(u_roi.sum() * 3.0, min=1.0)
                mse = float((((p_roi - g_roi) ** 2) * u_roi).sum().item() / denom_u.item())
                psnr = -10.0 * math.log10(max(mse, 1e-8))
                ssim = _ssim_patch(p_roi * u_roi + (1.0 - u_roi), g_roi * u_roi + (1.0 - u_roi))

                # Un-occluded object-interior PSNR (directly measures surface coverage vs. Swiss-cheese pinhole tearing!)
                fg_u = (gt_mask * unocc) > 0.5
                if fg_u.sum().item() > 10:
                    mse_fg = float(F.mse_loss(out["rgb"][fg_u], gt_rgb[fg_u]).item())
                else:
                    mse_fg = mse
                fg_psnr = -10.0 * math.log10(max(mse_fg, 1e-8))

                p_bin = (out["silhouette"] > 0.45) & (unocc > 0.5)
                g_bin = (gt_mask > 0.5) & (unocc > 0.5)
                iou = float((p_bin & g_bin).sum().item()) / max(float((p_bin | g_bin).sum().item()), 1.0)

                if ci == 2:
                    novel_psnrs.append(psnr); novel_ssims.append(ssim); novel_fg_psnrs.append(fg_psnr); novel_ious.append(iou)
                    if fi == mid_test_fi:
                        saved_vis["cam2_pred_rgb"] = out["rgb"].cpu().numpy()
                        saved_vis["cam2_pred_sil"] = out["silhouette"].cpu().numpy()
                        saved_vis["cam2_roi"] = np.array([y0, y1, x0, x1], dtype=np.int32)
                else:
                    seen_psnrs.append(psnr); seen_ssims.append(ssim); seen_fg_psnrs.append(fg_psnr); seen_ious.append(iou)

    mean_ms = float(np.mean(render_ms_list))
    return {
        "mode": mode,
        "n_gaussians": G,
        "train_time_s": train_s,
        "novel_cam2_psnr_db": round(float(np.mean(novel_psnrs)), 2),
        "novel_cam2_fg_psnr_db": round(float(np.mean(novel_fg_psnrs)), 2),
        "novel_cam2_ssim": round(float(np.mean(novel_ssims)), 4),
        "novel_cam2_iou": round(float(np.mean(novel_ious)), 4),
        "seen_cam01_psnr_db": round(float(np.mean(seen_psnrs)), 2),
        "seen_cam01_fg_psnr_db": round(float(np.mean(seen_fg_psnrs)), 2),
        "seen_cam01_ssim": round(float(np.mean(seen_ssims)), 4),
        "seen_cam01_iou": round(float(np.mean(seen_ious)), 4),
        "render_ms_per_frame_424x240": round(mean_ms, 2),
        "render_fps_424x240": round(1000.0 / max(mean_ms, 1e-3), 1),
        "saved_vis": saved_vis,
    }


def verify_real_rgb_photometric_adjoint(device: torch.device) -> dict[str, Any]:
    """Verify exact 1-solve Implicit Adjoint gradient dL_RGB / dE through calibrated EWA C^1-3DGS on 1D tube & 2D shell."""
    # 1. 1D Hollow Tube photometric RGB adjoint check
    spec_r = HermiteRodSpec(length_m=0.20, n_elems=8, r_in_m=0.006, r_out_m=0.008, youngs_modulus_pa=1.5e6, poissons_ratio=0.45, brazier_model="kink_exact")
    mesh_r = build_straight_rod_mesh(spec_r)
    sol_r = WarpBrazierRodSolver(mesh_r, device="cuda:0")
    dir_r = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]
    f_ext_r = np.zeros(mesh_r.n_dofs, dtype=np.float64)
    f_ext_r[-10 + 2] = -0.18

    K_cam = torch.tensor([[260.0, 0.0, 80.0], [0.0, 260.0, 60.0], [0.0, 0.0, 1.0]], device=device, dtype=torch.float64)
    # Camera looking from (0.10, -0.34, 0.04) toward (0.10, 0.0, -0.02)
    w2c_cam = torch.tensor([
        [1.0, 0.0, 0.0, -0.10],
        [0.0, 0.0, -1.0, -0.01],
        [0.0, 1.0, 0.0, 0.34],
        [0.0, 0.0, 0.0, 1.0],
    ], device=device, dtype=torch.float64)
    from convert_asset.hermitetwin_uni.gsplat_c1_renderer import HermiteRodGaussianRenderer
    ren_r = HermiteRodGaussianRenderer(mesh_r, samples_per_elem=2, n_phi=10, device="cuda:0", dtype=torch.float64)

    def _solve_rod(e_scale: float) -> np.ndarray:
        res = sol_r.solve_equilibrium(
            mesh_r.rest_q, ext_force=f_ext_r, dirichlet_dofs=dir_r,
            dirichlet_vals=mesh_r.rest_q[dir_r], param_overrides={"E_scale": e_scale}, max_iters=30, tol=1e-10,
        )
        return res.q_final

    q_gt_r = _solve_rod(1.35)
    with torch.no_grad():
        m_gt, c_gt, col_gt, op_gt = ren_r.build_gaussians(torch.tensor(q_gt_r, device=device, dtype=torch.float64))
        img_gt_r = render_calibrated_3dgs_torch(m_gt, c_gt, col_gt, op_gt, K_cam, w2c_cam, 120, 160, bg_rgb=(1.0, 1.0, 1.0))["rgb"]

    e_cur = 1.0
    q_cur = _solve_rod(e_cur)
    q_t = torch.tensor(q_cur, device=device, dtype=torch.float64, requires_grad=True)
    m_c, c_c, col_c, op_c = ren_r.build_gaussians(q_t)
    img_c = render_calibrated_3dgs_torch(m_c, c_c, col_c, op_c, K_cam, w2c_cam, 120, 160, bg_rgb=(1.0, 1.0, 1.0))["rgb"]
    loss_r = 0.5 * torch.mean((img_c - img_gt_r) ** 2)
    dL_dq = torch.autograd.grad(loss_r, q_t)[0].detach().cpu().numpy()
    # One-solve implicit adjoint: H_ff * lam_f = -dL_dq_f, dL/dE_scale = lam_f^T * (dg_f / dE_scale)
    free_r = np.array([i for i in range(mesh_r.n_dofs) if i not in set(dir_r)], dtype=np.int64)
    H_r = sol_r.eval_hessian_fd_banded(q_cur, param_overrides={"E_scale": e_cur})
    lam_f = np.linalg.solve(H_r[np.ix_(free_r, free_r)], -dL_dq[free_r])
    eps = 1e-4
    _, gp = sol_r.eval_energy_and_grad(q_cur, param_overrides={"E_scale": e_cur + eps}, refresh_frames=True)
    _, gm = sol_r.eval_energy_and_grad(q_cur, param_overrides={"E_scale": e_cur - eps}, refresh_frames=True)
    dg_dE = (gp - gm) / (2.0 * eps)
    adj_grad_rod = float(np.dot(lam_f, dg_dE[free_r]))

    # Central FD reference through full nonlinear solve + 3DGS render
    def _loss_rod(es: float) -> float:
        qs = _solve_rod(es)
        with torch.no_grad():
            mm, cc, co, op = ren_r.build_gaussians(torch.tensor(qs, device=device, dtype=torch.float64))
            im = render_calibrated_3dgs_torch(mm, cc, co, op, K_cam, w2c_cam, 120, 160, bg_rgb=(1.0, 1.0, 1.0))["rgb"]
            return float(0.5 * torch.mean((im - img_gt_r) ** 2).item())

    fd_grad_rod = (_loss_rod(e_cur + 5e-3) - _loss_rod(e_cur - 5e-3)) / (1e-2)
    rod_rel_err = abs(adj_grad_rod - fd_grad_rod) / max(abs(fd_grad_rod), 1e-12)

    # 2. 2D Kirchhoff-Love Shell photometric RGB adjoint check (oblique 35-deg view of drooping cantilever plate!)
    sh_m = build_hermite_shell_mesh(nx=3, ny=3, length_u_m=0.20, length_v_m=0.20, area_density_kg_m2=1.80)
    from convert_asset.hermitetwin_uni.gsplat_c1_renderer import HermiteShellGaussianRenderer
    ren_s = HermiteShellGaussianRenderer(sh_m, gs_nu=12, gs_nv=12, device="cuda:0", dtype=torch.float64)
    pin_s = []
    for iy in range(sh_m.ny + 1):
        nid = 0 * (sh_m.ny + 1) + iy
        for loc in range(4):
            b = (4 * nid + loc) * 3
            pin_s.extend([b, b + 1, b + 2])
    pin_s = sorted(set(pin_s))
    free_s = np.array([i for i in range(sh_m.n_vec_dofs * 3) if i not in set(pin_s)], dtype=np.int64)
    # Build proper oblique camera looking from (0.12, -0.34, 0.24) toward (0.10, 0.10, -0.02)
    eye_s = np.array([0.12, -0.34, 0.24], dtype=np.float64)
    tgt_s = np.array([0.10, 0.10, -0.02], dtype=np.float64)
    fwd_s = (tgt_s - eye_s); fwd_s /= np.linalg.norm(fwd_s)
    rgt_s = np.cross(fwd_s, np.array([0.0, 0.0, 1.0])); rgt_s /= np.linalg.norm(rgt_s)
    dwn_s = np.cross(fwd_s, rgt_s)
    R_wcs = np.vstack([rgt_s, dwn_s, fwd_s])
    t_wcs = -R_wcs @ eye_s
    w2c_np = np.eye(4, dtype=np.float64); w2c_np[:3, :3] = R_wcs; w2c_np[:3, 3] = t_wcs
    w2c_s = torch.tensor(w2c_np, device=device, dtype=torch.float64)

    def _solve_shell(db_val: float) -> np.ndarray:
        ss = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=db_val, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
        g_u = np.zeros(ss.n_sdof, dtype=np.float64); g_u[2::12] = -9.81
        fg = ss.mass_3d_sparse @ g_u
        q = sh_m.rest_q.ravel().copy()
        for _ in range(35):
            _, _, g_el, K_el = ss.eval_energy_grad_stiffness_sparse(q.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=True)
            res = (g_el - fg)[free_s]
            if float(np.linalg.norm(res)) < 1e-11:
                break
            K_ff = K_el[free_s, :][:, free_s] + 1e-8 * sparse.eye(len(free_s), format="csc")
            dq_f = splu(K_ff.tocsc()).solve(-res)
            q[free_s] += dq_f
        return q

    db_gt, db_cur = 0.0040, 0.0022
    q_gt_s = _solve_shell(db_gt)
    with torch.no_grad():
        ms, cs, cols, ops = ren_s.build_gaussians(torch.tensor(q_gt_s, device=device, dtype=torch.float64))
        img_gt_s = render_calibrated_3dgs_torch(ms, cs, cols, ops, K_cam, w2c_s, 120, 160, bg_rgb=(1.0, 1.0, 1.0))["rgb"]

    q_cs = _solve_shell(db_cur)
    qs_t = torch.tensor(q_cs, device=device, dtype=torch.float64, requires_grad=True)
    ms, cs, cols, ops = ren_s.build_gaussians(qs_t)
    img_cs = render_calibrated_3dgs_torch(ms, cs, cols, ops, K_cam, w2c_s, 120, 160, bg_rgb=(1.0, 1.0, 1.0))["rgb"]
    loss_s = 0.5 * torch.mean((img_cs - img_gt_s) ** 2)
    dL_dqs = torch.autograd.grad(loss_s, qs_t)[0].detach().cpu().numpy()

    ss_cur = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=db_cur, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
    n_f = len(free_s)
    H_s_fd = np.zeros((n_f, n_f), dtype=np.float64)
    eps_q = 1e-6
    for idx_k, gi in enumerate(free_s):
        qp = q_cs.copy(); qp[gi] += eps_q
        qm = q_cs.copy(); qm[gi] -= eps_q
        _, _, gp, _ = ss_cur.eval_energy_grad_stiffness_sparse(qp.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
        _, _, gm, _ = ss_cur.eval_energy_grad_stiffness_sparse(qm.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
        H_s_fd[:, idx_k] = (gp[free_s] - gm[free_s]) / (2.0 * eps_q)
    lam_s = np.linalg.solve(0.5 * (H_s_fd + H_s_fd.T), -dL_dqs[free_s])
    eps_db = 1e-6
    ss_p = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=db_cur + eps_db, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
    ss_m = WarpKirchhoffLoveShellSolver(sh_m, membrane_rigidity=120.0, bending_rigidity=db_cur - eps_db, poissons_ratio=0.30, compression_scale=0.15, device="cuda:0")
    _, _, gp_s, _ = ss_p.eval_energy_grad_stiffness_sparse(q_cs.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
    _, _, gm_s, _ = ss_m.eval_energy_grad_stiffness_sparse(q_cs.reshape(sh_m.n_vec_dofs, 3), compute_stiffness=False)
    adj_grad_shell = float(np.dot(lam_s, ((gp_s - gm_s) / (2.0 * eps_db))[free_s]))

    def _loss_sh(dbv: float) -> float:
        qs = _solve_shell(dbv)
        with torch.no_grad():
            mm, cc, co, op = ren_s.build_gaussians(torch.tensor(qs, device=device, dtype=torch.float64))
            im = render_calibrated_3dgs_torch(mm, cc, co, op, K_cam, w2c_s, 120, 160, bg_rgb=(1.0, 1.0, 1.0))["rgb"]
            return float(0.5 * torch.mean((im - img_gt_s) ** 2).item())

    fd_grad_shell = (_loss_sh(db_cur + 2e-5) - _loss_sh(db_cur - 2e-5)) / (4e-5)
    shell_rel_err = abs(adj_grad_shell - fd_grad_shell) / max(abs(fd_grad_shell), 1e-12)
    print(f"  [ADJOINT RGB CHECK] 1D Rod rel_err = {rod_rel_err*100:.3f}% | 2D Shell rel_err = {shell_rel_err*100:.3f}%", flush=True)
    return {
        "rod_1d_adjoint_grad": round(adj_grad_rod, 8),
        "rod_1d_fd_grad": round(fd_grad_rod, 8),
        "rod_1d_rel_err_pct": round(rod_rel_err * 100.0, 4),
        "shell_2d_adjoint_grad": round(adj_grad_shell, 8),
        "shell_2d_fd_grad": round(fd_grad_shell, 8),
        "shell_2d_rel_err_pct": round(shell_rel_err * 100.0, 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scratch-root",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch"),
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase13_upgrades"),
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    t_all = time.perf_counter()

    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    pt_root = args.scratch_root / "siga_phase7" / "datasets" / "phystwin"
    t3 = json.loads((args.scratch_root / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    param_map = {r["case_name"]: r["ours_identified_params"] for r in t3["phystwin_iccv2025"]}

    scale = 0.5  # 424 x 240
    cases = ("single_lift_rope", "rope_double_hand", "double_lift_cloth_1", "single_lift_cloth_1")
    results: dict[str, Any] = {}
    vis_dump: dict[str, np.ndarray] = {}

    for case in cases:
        print(f"\n=== REAL-WORLD MULTI-VIEW C^1-3DGS: {case} ===", flush=True)
        ep = load_phystwin_episode(pt_root, case)
        H = int(round(ep.height * scale))
        W = int(round(ep.width * scale))

        # Select 8 evenly spaced train frames + 8 evenly spaced unseen-future test frames
        train_fids = sorted(set(np.linspace(0, ep.train_end - 1, 8, dtype=int).tolist()))
        test_fids = sorted(set(np.linspace(ep.train_end, ep.n_frames - 1, 8, dtype=int).tolist()))
        all_fids = sorted(set(train_fids + test_fids))

        # Roll out frozen Table-3 C^1 physics states (ZERO re-tuning!)
        if ep.kind == "rope":
            mesh_r, q_seq = _rollout_frozen_rope_states(ep, param_map[case], n_elems=12, device="cuda:0")
            frames_geom, init_scales = _precompute_rod_frames_pt(mesh_r, q_seq, all_fids, samples_per_elem=8, n_phi=12, device=device)
            n_dofs = mesh_r.n_dofs
        else:
            mesh_s, q_seq, R_m2pt, t_m2pt = _rollout_frozen_cloth_states(ep, param_map[case], nx=6, ny=6, device="cuda:0")
            frames_geom, init_scales = _precompute_cloth_frames_pt(mesh_s, q_seq, R_m2pt, t_m2pt, all_fids, gs_nu=32, gs_nv=32, device=device)
            n_dofs = mesh_s.n_vec_dofs * 3

        # Load real calibrated 3-camera RGB frames & build occlusion-clean segmented GT foreground targets
        import pickle
        fd_raw = pickle.loads((pt_root / "data" / case / "final_data.pkl").read_bytes())
        obj_cols0 = np.asarray(fd_raw["object_colors"][0], dtype=np.float32)

        cam_frames = [_load_video_frames(ep.video_paths[ci], all_fids, scale=scale) for ci in range(3)]
        K_t = []
        w2c_t = []
        for ci in range(3):
            Ks = ep.intrinsics[ci].copy()
            Ks[0, :] *= scale; Ks[1, :] *= scale
            K_t.append(torch.tensor(Ks, device=device, dtype=torch.float32))
            w2c_t.append(torch.tensor(ep.w2c_mats[ci], device=device, dtype=torch.float32))

        gt_targets: dict[tuple[int, int], tuple[torch.Tensor, torch.Tensor, torch.Tensor]] = {}
        for fi in all_fids:
            for ci in range(3):
                m_np, hand_np = _build_gt_foreground_mask(
                    ep.object_points[fi], ep.object_valid[fi], ep.controller_points[fi],
                    ep.intrinsics[ci], ep.w2c_mats[ci], H, W, scale, close_px=2,
                )
                real_rgb = cam_frames[ci][fi]
                gt_on_white = real_rgb * m_np[:, :, None] + (1.0 - m_np[:, :, None])
                gt_targets[(fi, ci)] = (
                    torch.tensor(gt_on_white, device=device, dtype=torch.float32),
                    torch.tensor(m_np, device=device, dtype=torch.float32),
                    torch.tensor(hand_np, device=device, dtype=torch.float32),
                )

        # Initialize surfel colors strictly from clean frame-0 multi-view object_colors (zero white-table bleed!)
        m0_np = frames_geom[train_fids[0]][0].cpu().numpy()
        _, nn0 = cKDTree(ep.object_points[0]).query(m0_np)
        init_cols = np.clip(obj_cols0[nn0], 0.05, 0.95).astype(np.float32)

        res_aniso = _train_and_eval_appearance(
            "aniso_c1", frames_geom, init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device,
        )
        res_iso_vol = _train_and_eval_appearance(
            "iso_equal_vol", frames_geom, init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device,
        )
        res_iso_free = _train_and_eval_appearance(
            "iso_advected", frames_geom, init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device,
        )

        # Save mid-test held-out Cam 2 visual comparison images for publication figure!
        mid_fi = test_fids[len(test_fids) // 2]
        v_an = res_aniso.pop("saved_vis")
        v_iv = res_iso_vol.pop("saved_vis")
        v_if = res_iso_free.pop("saved_vis")
        vis_dump[f"{case}_cam2_real_rgb"] = (cam_frames[2][mid_fi] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_gt_white"] = (gt_targets[(mid_fi, 2)][0].cpu().numpy() * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_aniso_rgb"] = (v_an["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_iso_vol_rgb"] = (v_iv["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_iso_free_rgb"] = (v_if["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_roi"] = v_an["cam2_roi"]

        delta_psnr_vol = round(res_aniso["novel_cam2_psnr_db"] - res_iso_vol["novel_cam2_psnr_db"], 2)
        delta_psnr_free = round(res_aniso["novel_cam2_psnr_db"] - res_iso_free["novel_cam2_psnr_db"], 2)
        print(
            f"  [{case:20s} | {n_dofs:3d} DOF, {res_aniso['n_gaussians']} GS] "
            f"Held-Out Cam2 Future: Aniso={res_aniso['novel_cam2_psnr_db']:.2f} dB (FG={res_aniso['novel_cam2_fg_psnr_db']:.2f} dB, SSIM={res_aniso['novel_cam2_ssim']:.4f}) "
            f"| Iso-EqVol={res_iso_vol['novel_cam2_psnr_db']:.2f} dB (FG={res_iso_vol['novel_cam2_fg_psnr_db']:.2f} dB, SSIM={res_iso_vol['novel_cam2_ssim']:.4f}) "
            f"| Iso-Free={res_iso_free['novel_cam2_psnr_db']:.2f} dB (FG={res_iso_free['novel_cam2_fg_psnr_db']:.2f} dB) "
            f"| ({res_aniso['render_fps_424x240']:.1f} FPS)",
            flush=True,
        )
        results[case] = {
            "kind": ep.kind,
            "ours_dofs": n_dofs,
            "n_gaussians": res_aniso["n_gaussians"],
            "mid_test_frame": int(mid_fi),
            "aniso_c1": res_aniso,
            "iso_equal_vol": res_iso_vol,
            "iso_advected": res_iso_free,
            "novel_cam2_psnr_gain_vs_eqvol_db": delta_psnr_vol,
            "novel_cam2_psnr_gain_vs_free_db": delta_psnr_free,
        }

    # Verify end-to-end differentiable RGB photometric implicit adjoint on both 1D rod & 2D shell
    print("\n=== VERIFYING REAL-CAMERA EWA 3DGS PHOTOMETRIC IMPLICIT ADJOINT ===", flush=True)
    adjoint_chk = verify_real_rgb_photometric_adjoint(device)

    mean_aniso_novel_psnr = round(float(np.mean([results[c]["aniso_c1"]["novel_cam2_psnr_db"] for c in cases])), 2)
    mean_iso_vol_novel_psnr = round(float(np.mean([results[c]["iso_equal_vol"]["novel_cam2_psnr_db"] for c in cases])), 2)
    mean_iso_free_novel_psnr = round(float(np.mean([results[c]["iso_advected"]["novel_cam2_psnr_db"] for c in cases])), 2)
    mean_aniso_novel_ssim = round(float(np.mean([results[c]["aniso_c1"]["novel_cam2_ssim"] for c in cases])), 4)
    mean_iso_vol_novel_ssim = round(float(np.mean([results[c]["iso_equal_vol"]["novel_cam2_ssim"] for c in cases])), 4)
    mean_iso_free_novel_ssim = round(float(np.mean([results[c]["iso_advected"]["novel_cam2_ssim"] for c in cases])), 4)
    mean_aniso_seen_psnr = round(float(np.mean([results[c]["aniso_c1"]["seen_cam01_psnr_db"] for c in cases])), 2)
    mean_iso_vol_seen_psnr = round(float(np.mean([results[c]["iso_equal_vol"]["seen_cam01_psnr_db"] for c in cases])), 2)
    mean_fps = round(float(np.mean([results[c]["aniso_c1"]["render_fps_424x240"] for c in cases])), 1)

    summary = {
        "4_episode_mean_novel_cam2_aniso_psnr_db": mean_aniso_novel_psnr,
        "4_episode_mean_novel_cam2_iso_eqvol_psnr_db": mean_iso_vol_novel_psnr,
        "4_episode_mean_novel_cam2_iso_free_psnr_db": mean_iso_free_novel_psnr,
        "4_episode_mean_novel_cam2_psnr_gain_vs_eqvol_db": round(mean_aniso_novel_psnr - mean_iso_vol_novel_psnr, 2),
        "4_episode_mean_novel_cam2_psnr_gain_vs_free_db": round(mean_aniso_novel_psnr - mean_iso_free_novel_psnr, 2),
        "4_episode_mean_novel_cam2_aniso_ssim": mean_aniso_novel_ssim,
        "4_episode_mean_novel_cam2_iso_eqvol_ssim": mean_iso_vol_novel_ssim,
        "4_episode_mean_novel_cam2_iso_free_ssim": mean_iso_free_novel_ssim,
        "4_episode_mean_seen_cam01_aniso_psnr_db": mean_aniso_seen_psnr,
        "4_episode_mean_seen_cam01_iso_eqvol_psnr_db": mean_iso_vol_seen_psnr,
        "4_episode_mean_render_fps_424x240": mean_fps,
        "adjoint_rgb_verification": adjoint_chk,
        "total_wall_time_s": round(time.perf_counter() - t_all, 2),
    }
    payload = {"summary": summary, "per_episode": results}
    out_json = args.out_dir / "phase13_real_3dgs_phystwin.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    np.savez_compressed(args.out_dir / "phase13_real_3dgs_cam2_visuals.npz", **vis_dump)
    print("\n=== PHASE 13 REAL-WORLD MULTI-VIEW C^1-3DGS SUMMARY ===")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
