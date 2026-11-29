"""Phase 7 Unit & Integration Tests for Real-World Open-Source Benchmarks (PhysTwin ICCV'25 + Coltraro IJRR'25)."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pytest

from convert_asset.hermitetwin_uni.real_benchmarks.coltraro_cloth_benchmark import (
    ColtraroMoCapSequence,
    _free_marker_rmse_mm,
    _simulate_coltraro_c0_linear_baseline,
    _simulate_coltraro_c1_shell,
    load_coltraro_mocap_csv,
)
from convert_asset.hermitetwin_uni.real_benchmarks.phystwin_benchmark import (
    _extract_ordered_rope_centerline,
    _pt_to_zup,
    _zup_to_pt,
    load_phystwin_episode,
)

DEFAULT_PHASE7_DS = Path(
    r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase7\datasets"
)


def test_phystwin_coord_involution_and_rope_centerline_extractor() -> None:
    """Coordinate transform is an exact right-handed involution & rope centerline recovers curved 3D arcs."""
    rng = np.random.default_rng(11)
    pts = rng.uniform(-0.5, 0.5, size=(50, 3))
    assert np.allclose(_zup_to_pt(_pt_to_zup(pts)), pts, atol=1e-12)

    # Synthetic 3D curved rope point cloud with radial thickness
    s = np.linspace(0.0, 0.40, 120)
    cl = np.column_stack([0.05 * np.sin(8.0 * s), s, 0.02 * np.cos(6.0 * s)])
    cloud = np.vstack([cl + rng.normal(0.0, 0.003, size=cl.shape) for _ in range(4)])
    est = _extract_ordered_rope_centerline(cloud, n_samples=40)
    assert est.shape == (40, 3)
    len_est = float(np.sum(np.linalg.norm(np.diff(est, axis=0), axis=1)))
    len_gt = float(np.sum(np.linalg.norm(np.diff(cl, axis=0), axis=1)))
    assert abs(len_est - len_gt) / len_gt < 0.08


def test_coltraro_c1_and_c0_shell_solvers_on_hanging_sheet() -> None:
    """Both C1 Kirchhoff-Love and matched-DOF C0 Discrete Shells run stably on a hanging 3x4 marker sequence."""
    T = 16
    grid = np.zeros((T, 3, 4, 3), dtype=np.float64)
    xs = np.linspace(-0.20, 0.20, 4)
    zs = np.array([0.50, 0.35, 0.20])
    for t in range(T):
        sway = 0.025 * np.sin(2.0 * np.pi * t / 15.0)
        for r in range(3):
            for c in range(4):
                grid[t, r, c] = [xs[c], sway, zs[r]]
    seq = ColtraroMoCapSequence(fabric="synthetic", size_tag="A3", motion_tag="shake", fps=30.0, grid_xyz=grid, width_m=0.40, height_m=0.30)
    p1 = _simulate_coltraro_c1_shell(seq, membrane_rigidity=200.0, bending_rigidity=0.005, rayleigh_damping=0.05, c_drag=2.5)
    p0 = _simulate_coltraro_c0_linear_baseline(seq, membrane_rigidity=200.0, bending_rigidity=0.005, rayleigh_damping=0.05, c_drag=2.5)
    assert np.all(np.isfinite(p1)) and np.all(np.isfinite(p0))
    assert _free_marker_rmse_mm(p1, grid) < 45.0
    assert _free_marker_rmse_mm(p0, grid) < 45.0


@pytest.mark.skipif(not (DEFAULT_PHASE7_DS / "phystwin" / "data" / "single_lift_rope").is_dir(), reason="Local Phase 7 datasets not cached")
def test_real_downloaded_phystwin_and_coltraro_loaders() -> None:
    """Verify real downloaded PhysTwin & Coltraro datasets parse cleanly with exact metric dimensions."""
    ep = load_phystwin_episode(DEFAULT_PHASE7_DS / "phystwin", "single_lift_rope")
    assert ep.n_frames == 50 and ep.train_end == 35 and len(ep.intrinsics) == 3
    seq = load_coltraro_mocap_csv(
        DEFAULT_PHASE7_DS / "coltraro" / "tracking_dataset" / "Free-hanging" / "cotton_A3_shake_slow_hanger.csv",
        fabric="cotton", size_tag="A3", motion_tag="shake_slow", max_frames=30,
    )
    assert seq.grid_xyz.shape == (30, 3, 4, 3) and 0.35 < seq.width_m < 0.45 and 0.25 < seq.height_m < 0.33


def test_tension_field_shell_warp_gradient_fd_parity() -> None:
    """SO(3)-invariant Pipkin-Steigmann Tension-Field shell kernel matches central finite differences < 1e-5."""
    from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import build_hermite_shell_mesh
    from convert_asset.hermitetwin_uni.shell_kl_warp import WarpKirchhoffLoveShellSolver

    mesh = build_hermite_shell_mesh(nx=2, ny=2, length_u_m=0.30, length_v_m=0.30, area_density_kg_m2=0.20, origin_xyz=(0.0, 0.0, 0.0))
    sol = WarpKirchhoffLoveShellSolver(mesh, membrane_rigidity=200.0, bending_rigidity=0.002, compression_scale=0.05)
    rng = np.random.default_rng(17)
    q = mesh.rest_q.copy()
    # Mixed tension-compression state (lam1 > 0 > lam2)
    q[:, 0] *= 1.06
    q[:, 1] *= 0.84
    q[:, 2] += rng.normal(0.0, 0.012, size=len(q))
    _, _, g, K = sol.eval_energy_grad_stiffness_sparse(q, compute_stiffness=True)
    assert K is not None and K.nnz > 0
    eps = 1e-6
    qf = q.ravel()
    max_rel = 0.0
    for idx in range(0, len(qf), 6):
        qp = qf.copy(); qp[idx] += eps
        qm = qf.copy(); qm[idx] -= eps
        ep, ebp, _, _ = sol.eval_energy_grad_stiffness_sparse(qp, compute_stiffness=False)
        em, ebm, _, _ = sol.eval_energy_grad_stiffness_sparse(qm, compute_stiffness=False)
        fd = ((ep + ebp) - (em + ebm)) / (2.0 * eps)
        max_rel = max(max_rel, abs(fd - g[idx]) / max(abs(fd), 1e-6))
    assert max_rel < 1e-5


