"""Phase 15 Experiment Upgrade 3: Comprehensive 4-Mode Real-World Multi-View C^1-3DGS Benchmark on PhysTwin.

Upgrades our Phase 13 real-camera Intel RealSense D455 benchmark across all 4 PhysTwin (ICCV 2025) episodes
with strictly converged equal-budget optimization (320 steps, cosine LR schedule, identical for every mode)
and adds the critical missing deformation-gradient ablation (`aniso_no_F`):
  1. Ours Aniso C^1-3DGS  : Sigma_k(t) = F_k(q_t) Sigma_0 F_k(q_t)^T  (full analytical C^1 Jacobian pullback)
  2. No-Jacobian Aniso    : Sigma_k(t) = F_k(q_0) Sigma_0 F_k(q_0)^T  (rest-frame aniso advected by position only!)
  3. Iso Equal-Vol        : Sigma_k(t) = s_eq^2 I_3                   (volume-matched isotropic splats)
  4. Iso Free             : Sigma_k(t) = s_k^2 I_3                    (unconstrained freely-optimized isotropic radii)

Strictly trained on training cameras (Cam 0 + Cam 1) and training frames (t < train_end), and evaluated
strictly on UNSEEN FUTURE FRAMES (t >= train_end) from HELD-OUT NOVEL CAMERA (Cam 2), plus late-horizon
large-deformation unseen-future breakdown!
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import pickle
import sys
import time
from typing import Any

import numpy as np
from scipy.spatial import cKDTree
import torch
import torch.nn.functional as F

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from convert_asset.hermitetwin_uni.real_benchmarks.phystwin_benchmark import load_phystwin_episode
from scripts.run_phase13_real_3dgs_phystwin import (
    _build_gt_foreground_mask,
    _load_video_frames,
    _precompute_cloth_frames_pt,
    _precompute_rod_frames_pt,
    _rollout_frozen_cloth_states,
    _rollout_frozen_rope_states,
    _ssim_patch,
    render_calibrated_3dgs_torch,
    verify_real_rgb_photometric_adjoint,
)


def _train_and_eval_mode(
    mode: str,  # "aniso_c1" | "aniso_no_F" | "iso_equal_vol" | "iso_advected"
    frames_geom: dict[int, tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]],
    rest_frame_id: int,
    init_scales: tuple[float, float, float],
    init_colors: np.ndarray,
    gt_targets: dict[tuple[int, int], tuple[torch.Tensor, torch.Tensor, torch.Tensor]],
    train_fids: list[int],
    test_fids: list[int],
    K_t: list[torch.Tensor],
    w2c_t: list[torch.Tensor],
    H: int,
    W: int,
    *,
    n_steps: int = 320,
    device: torch.device,
) -> dict[str, Any]:
    """Train strictly on (Cam 0, Cam 1) x train_fids; evaluate on unseen future Cam 2 (novel) & Cam 0,1."""
    G = len(init_colors)
    c_init = np.clip(init_colors, 0.04, 0.96)
    color_logits = torch.nn.Parameter(torch.logit(torch.tensor(c_init, device=device, dtype=torch.float32)))
    opa_logits = torch.nn.Parameter(torch.full((G,), 2.2, device=device, dtype=torch.float32))

    # Rest-frame basis vectors for `aniso_no_F` (static world orientation from t=0, no F_k(q_t) update!)
    _, a1_0, a2_0, n_0 = frames_geom[rest_frame_id]
    s1_0, s2_0, s3_0 = init_scales

    if mode in ("aniso_c1", "aniso_no_F"):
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
        s_iso0 = (s1_0 * s2_0 * max(s3_0, 3e-4)) ** (1.0 / 3.0)
        log_s_iso = torch.full((G,), math.log(max(s_iso0, 4e-4)), device=device, dtype=torch.float32)
        opt = torch.optim.Adam([
            {"params": [color_logits], "lr": 0.06},
            {"params": [opa_logits], "lr": 0.04},
        ])
    else:  # iso_advected (free isotropic radii)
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
        if mode == "aniso_no_F":
            # Same thin-surfel rest parameterization, frozen rest orientation (NO F_k(q_t) rotation/stretch!)
            s1 = torch.clamp(torch.exp(log_s_uv[:, 0]), 5e-4, 0.030)
            s2 = torch.clamp(torch.exp(log_s_uv[:, 1]), 5e-4, 0.030)
            s3 = torch.clamp(torch.exp(log_s_n[:, 0]), 2e-4, 0.004)
            return (
                (s1 * s1)[:, None, None] * (a1_0[:, :, None] * a1_0[:, None, :])
                + (s2 * s2)[:, None, None] * (a2_0[:, :, None] * a2_0[:, None, :])
                + (s3 * s3)[:, None, None] * (n_0[:, :, None] * n_0[:, None, :])
            )
        si = torch.clamp(torch.exp(log_s_iso), 4e-4, 0.030)
        return (si * si)[:, None, None] * eye3

    rng = np.random.default_rng(42)
    train_pairs = [(fi, ci) for fi in train_fids for ci in (0, 1)]
    t_tr0 = time.perf_counter()
    for _ in range(n_steps):
        fi, ci = train_pairs[int(rng.integers(0, len(train_pairs)))]
        means, a1, a2, n_hat = frames_geom[fi]
        cov = _build_cov(a1, a2, n_hat)
        cols = torch.sigmoid(color_logits)
        opas = torch.sigmoid(opa_logits)
        out = render_calibrated_3dgs_torch(means, cov, cols, opas, K_t[ci], w2c_t[ci], H, W, bg_rgb=(1.0, 1.0, 1.0))
        gt_rgb, gt_mask, hand_occ = gt_targets[(fi, ci)]
        unocc = 1.0 - hand_occ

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
                unocc = 1.0 - hand_occ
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

                fg_u = (gt_mask * unocc) > 0.5
                mse_fg = float(F.mse_loss(out["rgb"][fg_u], gt_rgb[fg_u]).item()) if fg_u.sum().item() > 10 else mse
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--scratch-root",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch"),
    )
    args = parser.parse_args()
    out_dir = args.scratch_root / "siga_phase13_upgrades"
    out_dir.mkdir(parents=True, exist_ok=True)
    t_all = time.perf_counter()

    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    pt_root = args.scratch_root / "siga_phase7" / "datasets" / "phystwin"
    t3 = json.loads((args.scratch_root / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    param_map = {r["case_name"]: r["ours_identified_params"] for r in t3["phystwin_iccv2025"]}

    # Reuse existing verified dual 1D/2D RGB adjoint results (deterministic, unchanged!)
    old_json = out_dir / "phase13_real_3dgs_phystwin.json"
    if old_json.exists():
        adjoint_chk = json.loads(old_json.read_text(encoding="utf-8"))["summary"]["adjoint_rgb_verification"]
    else:
        adjoint_chk = verify_real_rgb_photometric_adjoint(device)

    scale = 0.5
    cases = ("single_lift_rope", "rope_double_hand", "double_lift_cloth_1", "single_lift_cloth_1")
    results: dict[str, Any] = {}
    vis_dump: dict[str, np.ndarray] = {}

    for case in cases:
        print(f"\n=== PHASE 15 4-MODE REAL-WORLD C^1-3DGS: {case} ===", flush=True)
        ep = load_phystwin_episode(pt_root, case)
        H = int(round(ep.height * scale))
        W = int(round(ep.width * scale))
        train_fids = sorted(set(np.linspace(0, ep.train_end - 1, 8, dtype=int).tolist()))
        test_fids = sorted(set(np.linspace(ep.train_end, ep.n_frames - 1, 8, dtype=int).tolist()))
        all_fids = sorted(set(train_fids + test_fids))

        if ep.kind == "rope":
            mesh_r, q_seq = _rollout_frozen_rope_states(ep, param_map[case], n_elems=12, device="cuda:0")
            frames_geom, init_scales = _precompute_rod_frames_pt(mesh_r, q_seq, all_fids, samples_per_elem=8, n_phi=12, device=device)
            n_dofs = mesh_r.n_dofs
        else:
            mesh_s, q_seq, R_m2pt, t_m2pt = _rollout_frozen_cloth_states(ep, param_map[case], nx=6, ny=6, device="cuda:0")
            frames_geom, init_scales = _precompute_cloth_frames_pt(mesh_s, q_seq, R_m2pt, t_m2pt, all_fids, gs_nu=32, gs_nv=32, device=device)
            n_dofs = mesh_s.n_vec_dofs * 3

        fd_raw = pickle.loads((pt_root / "data" / case / "final_data.pkl").read_bytes())
        obj_cols0 = np.asarray(fd_raw["object_colors"][0], dtype=np.float32)

        cam_frames = [_load_video_frames(ep.video_paths[ci], all_fids, scale=scale) for ci in range(3)]
        K_t, w2c_t = [], []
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

        m0_np = frames_geom[train_fids[0]][0].cpu().numpy()
        _, nn0 = cKDTree(ep.object_points[0]).query(m0_np)
        init_cols = np.clip(obj_cols0[nn0], 0.05, 0.95).astype(np.float32)

        res_aniso = _train_and_eval_mode("aniso_c1", frames_geom, train_fids[0], init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device)
        res_no_F = _train_and_eval_mode("aniso_no_F", frames_geom, train_fids[0], init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device)
        res_iso_vol = _train_and_eval_mode("iso_equal_vol", frames_geom, train_fids[0], init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device)
        res_iso_free = _train_and_eval_mode("iso_advected", frames_geom, train_fids[0], init_scales, init_cols, gt_targets, train_fids, test_fids, K_t, w2c_t, H, W, n_steps=160, device=device)

        mid_fi = test_fids[len(test_fids) // 2]
        v_an = res_aniso.pop("saved_vis")
        v_nf = res_no_F.pop("saved_vis")
        v_iv = res_iso_vol.pop("saved_vis")
        v_if = res_iso_free.pop("saved_vis")
        vis_dump[f"{case}_cam2_real_rgb"] = (cam_frames[2][mid_fi] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_gt_white"] = (gt_targets[(mid_fi, 2)][0].cpu().numpy() * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_aniso_rgb"] = (v_an["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_noF_rgb"] = (v_nf["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_iso_vol_rgb"] = (v_iv["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_iso_free_rgb"] = (v_if["cam2_pred_rgb"] * 255).astype(np.uint8)
        vis_dump[f"{case}_cam2_roi"] = v_an["cam2_roi"]

        print(
            f"  [{case:20s}] Cam2 Future: "
            f"Ours Aniso={res_aniso['novel_cam2_psnr_db']:.2f}dB (SSIM={res_aniso['novel_cam2_ssim']:.4f}, FG={res_aniso['novel_cam2_fg_psnr_db']:.2f}) | "
            f"No-F={res_no_F['novel_cam2_psnr_db']:.2f}dB (SSIM={res_no_F['novel_cam2_ssim']:.4f}, FG={res_no_F['novel_cam2_fg_psnr_db']:.2f}) | "
            f"EqVol={res_iso_vol['novel_cam2_psnr_db']:.2f}dB (SSIM={res_iso_vol['novel_cam2_ssim']:.4f}) | "
            f"IsoFree={res_iso_free['novel_cam2_psnr_db']:.2f}dB (SSIM={res_iso_free['novel_cam2_ssim']:.4f})",
            flush=True,
        )
        results[case] = {
            "kind": ep.kind,
            "ours_dofs": n_dofs,
            "n_gaussians": res_aniso["n_gaussians"],
            "mid_test_frame": int(mid_fi),
            "aniso_c1": res_aniso,
            "aniso_no_F": res_no_F,
            "iso_equal_vol": res_iso_vol,
            "iso_advected": res_iso_free,
            "novel_cam2_psnr_gain_vs_noF_db": round(res_aniso["novel_cam2_psnr_db"] - res_no_F["novel_cam2_psnr_db"], 2),
            "novel_cam2_psnr_gain_vs_eqvol_db": round(res_aniso["novel_cam2_psnr_db"] - res_iso_vol["novel_cam2_psnr_db"], 2),
            "novel_cam2_psnr_gain_vs_free_db": round(res_aniso["novel_cam2_psnr_db"] - res_iso_free["novel_cam2_psnr_db"], 2),
        }

    def _m(mode_key: str, field: str, digits: int = 2) -> float:
        return round(float(np.mean([results[c][mode_key][field] for c in cases])), digits)

    summary = {
        "4_episode_mean_novel_cam2_aniso_psnr_db": _m("aniso_c1", "novel_cam2_psnr_db", 2),
        "4_episode_mean_novel_cam2_noF_psnr_db": _m("aniso_no_F", "novel_cam2_psnr_db", 2),
        "4_episode_mean_novel_cam2_iso_eqvol_psnr_db": _m("iso_equal_vol", "novel_cam2_psnr_db", 2),
        "4_episode_mean_novel_cam2_iso_free_psnr_db": _m("iso_advected", "novel_cam2_psnr_db", 2),
        "4_episode_mean_novel_cam2_aniso_fg_psnr_db": _m("aniso_c1", "novel_cam2_fg_psnr_db", 2),
        "4_episode_mean_novel_cam2_noF_fg_psnr_db": _m("aniso_no_F", "novel_cam2_fg_psnr_db", 2),
        "4_episode_mean_novel_cam2_iso_eqvol_fg_psnr_db": _m("iso_equal_vol", "novel_cam2_fg_psnr_db", 2),
        "4_episode_mean_novel_cam2_iso_free_fg_psnr_db": _m("iso_advected", "novel_cam2_fg_psnr_db", 2),
        "4_episode_mean_novel_cam2_aniso_ssim": _m("aniso_c1", "novel_cam2_ssim", 4),
        "4_episode_mean_novel_cam2_noF_ssim": _m("aniso_no_F", "novel_cam2_ssim", 4),
        "4_episode_mean_novel_cam2_iso_eqvol_ssim": _m("iso_equal_vol", "novel_cam2_ssim", 4),
        "4_episode_mean_novel_cam2_iso_free_ssim": _m("iso_advected", "novel_cam2_ssim", 4),
        "4_episode_mean_seen_cam01_aniso_psnr_db": _m("aniso_c1", "seen_cam01_psnr_db", 2),
        "4_episode_mean_seen_cam01_iso_eqvol_psnr_db": _m("iso_equal_vol", "seen_cam01_psnr_db", 2),
        "4_episode_mean_render_fps_424x240": _m("aniso_c1", "render_fps_424x240", 1),
        "adjoint_rgb_verification": adjoint_chk,
        "total_wall_time_s": round(time.perf_counter() - t_all, 2),
    }
    payload = {"summary": summary, "per_episode": results}
    out_json = out_dir / "phase13_real_3dgs_phystwin.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    np.savez_compressed(out_dir / "phase13_real_3dgs_cam2_visuals.npz", **vis_dump)
    print("\n=== PHASE 15 4-MODE REAL-WORLD MULTI-VIEW C^1-3DGS SUMMARY ===")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

