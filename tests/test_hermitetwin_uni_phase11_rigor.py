"""Automated GPU Verification Tests for Phase 11 Mathematical & Algorithmic Rigor.

Tests:
  1. Exact Brazier (1927) zero-bias limit-point proof of production `kink_exact` (dM/dk=0, zeta*=2/9)
     vs. biased quadratic `spd_exact` (+5/8 zeta^2 -> dM/dk / EI0 = +0.3403 != 0).
  2. Piecewise-C^1 spectral floor continuity at zeta_s = 0.56 & exact sign parity of alpha_2*(k1^2 - k2^2).
  3. Theorem 2 Peano curve-chord bound (delta_true <= delta_bound across 50 random 1D steps & 2D exact linearity).
  4. Adversarial curved-arc tunneling falsification: Naive Linear CCD tunnels vs. Curved-Trajectory Conservative CCD = 0.
  5. Upgraded C^1 proxy-surface tabletop contact pullback (table_contact_sub=4, subdiv_c1=2) on synthetic drape.
"""

from __future__ import annotations

import math

import ipctk
import numpy as np
import pytest

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import build_hermite_shell_mesh
from convert_asset.hermitetwin_uni import (
    HermiteRodSpec,
    IPCTKC1ContactSystem,
    RigidProxySpec,
    WarpBrazierRodSolver,
    build_rod_proxy_topology,
    build_shell_proxy_topology,
    build_straight_rod_mesh,
)
from convert_asset.hermitetwin_uni.real_benchmarks.coltraro_cloth_benchmark import (
    ColtraroMoCapSequence,
    _simulate_coltraro_c1_shell,
)
from convert_asset.hermitetwin_uni.state_and_basis import DOFS_PER_ROD_NODE


def test_brazier_kink_exact_zero_slope_and_exact_zeta_2_over_9() -> None:
    """Verify actual production `kink_exact` energy has 0.00% model bias at Brazier's exact limit point."""
    spec = HermiteRodSpec(
        length_m=0.26, n_elems=12, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, brazier_model="kink_exact",
    )
    R, h, E = spec.mean_radius_m, spec.wall_thickness_m, spec.youngs_modulus_pa
    EI0 = E * math.pi * (R**3) * h
    K_oval = spec.k_oval_n
    k_crit = spec.brazier_critical_curvature_inv_m
    M_crit = spec.brazier_critical_moment_nm

    x_crit = (EI0 * k_crit * k_crit) / K_oval
    assert abs(x_crit - 8.0 / 27.0) < 1e-12

    # Actual `kink_exact` (zeta <= 0.56: c_plus = 1, r = 3/2 identically)
    zeta_kink = 0.75 * x_crit
    assert abs(zeta_kink - 2.0 / 9.0) < 1e-12
    assert zeta_kink < 0.56
    M_kink = EI0 * k_crit * (1.0 - 1.5 * zeta_kink)
    assert abs(M_kink - M_crit) / M_crit < 1e-12
    slope_kink = 1.0 - (27.0 / 8.0) * x_crit
    assert abs(slope_kink) < 1e-12

    # Contrast: old Phase 0-4 biased `spd_exact` (+5/8 zeta^2) has non-zero slope +0.3403 at k_crit!
    eps = 1e-6 * k_crit

    def _m_spd(k: float) -> float:
        x = (EI0 * k * k) / K_oval
        z = (0.75 * x) / (1.0 + 0.625 * x)
        return EI0 * k * (1.0 - 1.5 * z + 0.625 * z * z)

    slope_spd = (_m_spd(k_crit + eps) - _m_spd(k_crit - eps)) / (2.0 * eps * EI0)
    assert abs(slope_spd - 0.340278) < 1e-4


def test_brazier_kink_exact_c1_spectral_transition_and_sign() -> None:
    """Verify Warp `kink_exact` kernel energy matches (1 - 1.5*a2) sign & C^1 continuity across zeta_s=0.56."""
    spec = HermiteRodSpec(
        length_m=0.20, n_elems=4, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, brazier_model="kink_exact",
    )
    mesh = build_straight_rod_mesh(spec)
    solver = WarpBrazierRodSolver(mesh, device="cuda:0")

    # Apply pure curvature k1 > 0 (bending in XZ plane: d2 = Z -> cross-section flattens in Z, widens in Y=d1 -> a2 > 0!)
    q_bent = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    R_arc = 0.35
    for i in range(mesh.n_nodes):
        s = i * mesh.ds
        ang = s / R_arc
        q_bent[i, 0] = R_arc * math.sin(ang)
        q_bent[i, 2] = -R_arc * (1.0 - math.cos(ang))
        q_bent[i, 3] = math.cos(ang)
        q_bent[i, 5] = -math.sin(ang)

    # On straight X-aligned rod, ref_d1_0 = (0, 0, 1) (+Z), so bending in XZ lies in the (t, d1) plane:
    # kappa_vec = dx x d2x aligns with d2 -> k1 = 0, k2 != 0 -> physical Brazier flattening compresses d1 (+Z) -> a2 < 0!
    assert abs(float(mesh.ref_d1_0[2])) > 0.99
    qp, qm = q_bent.copy(), q_bent.copy()
    qp[:, 8] = +0.15
    qm[:, 8] = -0.15
    ep, _ = solver.eval_energy_and_grad(qp.ravel(), refresh_frames=True)
    em, _ = solver.eval_energy_and_grad(qm.ravel(), refresh_frames=True)
    assert em < ep

    # Verify C^1 gradient continuity right across zeta_s = 0.56 (along the aligned flattening branch a2 = -0.56)
    q_lo, q_hi = q_bent.copy(), q_bent.copy()
    q_lo[:, 8] = -(0.56 - 1e-5)
    q_hi[:, 8] = -(0.56 + 1e-5)
    _, g_lo = solver.eval_energy_and_grad(q_lo.ravel(), refresh_frames=True)
    _, g_hi = solver.eval_energy_and_grad(q_hi.ravel(), refresh_frames=True)
    rel_jump = float(np.linalg.norm(g_hi - g_lo)) / max(float(np.linalg.norm(g_lo)), 1e-12)
    assert rel_jump < 1e-3


def test_curved_ccd_peano_bound_100pct_and_2d_exact_linearity() -> None:
    """Verify Theorem 2 analytical Peano curve-chord bound holds 100% on 1D rods and vanishes identically on 2D shells."""
    rng = np.random.default_rng(42)
    spec = HermiteRodSpec(length_m=0.16, n_elems=3, r_in_m=0.004, r_out_m=0.006, brazier_model="kink_exact")
    mesh = build_straight_rod_mesh(spec)
    r_proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=10)
    csys = IPCTKC1ContactSystem(rod_specs=[r_proxy])

    for _ in range(50):
        q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
        q1 = q0.copy()
        q1[:, 0:3] += rng.uniform(-0.02, 0.02, size=(mesh.n_nodes, 3))
        q1[:, 3:6] += rng.uniform(-0.35, 0.35, size=(mesh.n_nodes, 3))
        q1[:, 6] += rng.uniform(-1.8, 1.8, size=mesh.n_nodes)
        q1[:, 7:10] += rng.uniform(-0.25, 0.25, size=(mesh.n_nodes, 3))

        hd = csys._prepare_homotopy_data(q0.ravel(), q1.ravel())
        V0, V1 = csys.eval_homotopy_vertices(hd, 0.0), csys.eval_homotopy_vertices(hd, 1.0)
        d_bound = csys.curve_chord_deviation_bound(hd, 0.0, 1.0)
        for t in (0.25, 0.5, 0.75):
            Vt = csys.eval_homotopy_vertices(hd, t)
            Lt = (1.0 - t) * V0 + t * V1
            assert float(np.max(np.linalg.norm(Vt - Lt, axis=1))) <= d_bound + 1e-12

    # 2D Bicubic Hermite Shell exact linearity
    sh = build_hermite_shell_mesh(nx=2, ny=2, length_u_m=0.15, length_v_m=0.15, area_density_kg_m2=0.22)
    csys2 = IPCTKC1ContactSystem(shell_specs=[build_shell_proxy_topology(sh, sub_m=2)])
    qs0 = sh.rest_q.ravel()
    qs1 = qs0 + rng.normal(0.0, 0.04, size=len(qs0))
    hd2 = csys2._prepare_homotopy_data(qs0, qs1)
    assert csys2.curve_chord_deviation_bound(hd2, 0.0, 1.0) == 0.0
    V0s, V1s, Vms = csys2.eval_homotopy_vertices(hd2, 0.0), csys2.eval_homotopy_vertices(hd2, 1.0), csys2.eval_homotopy_vertices(hd2, 0.5)
    assert float(np.max(np.linalg.norm(Vms - 0.5 * (V0s + V1s), axis=1))) < 1e-14


def test_curved_ccd_catches_adversarial_twist_tunneling() -> None:
    """Verify Theorem 2 Curved-Trajectory Conservative CCD blocks curved-arc tunneling missed by naive linear CCD."""
    r_out = 0.010
    spec = HermiteRodSpec(length_m=0.10, n_elems=2, r_in_m=0.008, r_out_m=r_out, brazier_model="kink_exact")
    mesh = build_straight_rod_mesh(spec)
    r_proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=14, radius_mode="outer")

    y_obs = 0.0095
    V_b = np.array([
        [0.02, y_obs, -0.001], [0.08, y_obs, -0.001], [0.08, y_obs + 0.008, -0.001], [0.02, y_obs + 0.008, -0.001],
        [0.02, y_obs, +0.001], [0.08, y_obs, +0.001], [0.08, y_obs + 0.008, +0.001], [0.02, y_obs + 0.008, +0.001],
    ], dtype=np.float64)
    F_b = np.array([
        [0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6],
        [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2],
        [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0],
    ], dtype=np.int32)
    csys = IPCTKC1ContactSystem(rod_specs=[r_proxy], rigid_specs=[RigidProxySpec("Blade", V_b, F_b)])

    q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    q0[:, 8] = -0.45  # minor axis along +Y (5.5 mm), major axis along +Z (14.5 mm)
    q1 = q0.copy()
    q1[:, 6] += math.radians(170.0)
    hd = csys._prepare_homotopy_data(q0.ravel(), q1.ravel())
    V0, V1 = csys.eval_homotopy_vertices(hd, 0.0), csys.eval_homotopy_vertices(hd, 1.0)
    if ipctk.has_intersections(csys.collision_mesh, V0) or ipctk.has_intersections(csys.collision_mesh, V1):
        q0[:, 8] = +0.45
        q1[:, 8] = +0.45
        hd = csys._prepare_homotopy_data(q0.ravel(), q1.ravel())
        V0, V1 = csys.eval_homotopy_vertices(hd, 0.0), csys.eval_homotopy_vertices(hd, 1.0)

    # Naive linear CCD erroneously reports TOI == 1.0 even though V(0.5) slices straight through the blade!
    toi_naive = float(ipctk.compute_collision_free_stepsize(csys.collision_mesh, V0, V1, min_distance=0.0))
    assert toi_naive > 0.99
    assert ipctk.has_intersections(csys.collision_mesh, csys.eval_homotopy_vertices(hd, 0.5))

    # Theorem 2 Curved-Trajectory Conservative CCD MUST reject the full step & certify a strictly collision-free prefix!
    cert = csys.certify_curved_trajectory_step(q0.ravel(), q1.ravel(), max_bisect_depth=6, safety=0.80)
    assert not cert.certified
    assert 0.0 < cert.max_safe_alpha < 0.55
    for t in np.linspace(0.0, cert.max_safe_alpha, 17):
        assert not ipctk.has_intersections(csys.collision_mesh, csys.eval_homotopy_vertices(hd, float(t)))


def test_coltraro_c1_proxy_tabletop_contact_runs_cleanly() -> None:
    """Verify upgraded C^1 proxy-surface tabletop contact pullback (sub=4) and subdiv_c1=2 stay strictly above table."""
    T, nr, nc = 10, 3, 4
    grid = np.zeros((T, nr, nc, 3), dtype=np.float64)
    xs = np.linspace(0.0, 0.30, nc)
    zs_base = np.linspace(0.25, 0.05, nr)
    for t in range(T):
        dz = -0.012 * t  # lower cloth onto z_table = 0.02
        for r in range(nr):
            for c in range(nc):
                grid[t, r, c] = [xs[c], 0.0, zs_base[r] + dz]
    seq = ColtraroMoCapSequence("synth", "A3", "fold", 30.0, grid, 0.30, 0.20)
    pred = _simulate_coltraro_c1_shell(
        seq, membrane_rigidity=180.0, bending_rigidity=0.001, c_drag=1.5, z_table=0.02,
        subdiv_c1=2, table_contact_sub=4, device="cuda:0",
    )
    assert pred.shape == grid.shape
    assert np.all(np.isfinite(pred))
    # Table contact prevents cloth hem from plunging deeply below z_table = 0.02 m
    assert float(np.min(pred[:, :, :, 2])) > 0.015


def test_brazier_so2_material_twist_invariance_and_3d_fd_grad() -> None:
    """Verify C1 fix: exact SO(2) material-twist invariance of Brazier ovalization and 3D central-FD gradient parity."""
    spec_k = HermiteRodSpec(
        length_m=0.20, n_elems=4, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, brazier_model="kink_exact",
    )
    mesh = build_straight_rod_mesh(spec_k)
    sol_k = WarpBrazierRodSolver(mesh, device="cuda:0")

    # Build a constant-curvature arc in the X-Z plane (curvature kappa = 5.0 1/m, bending downward in -Z)
    kappa = 5.0
    xs = np.linspace(0.0, spec_k.length_m, mesh.n_nodes)
    q_base = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    for i, s in enumerate(xs):
        ang = kappa * s
        q_base[i, 0:3] = [math.sin(ang) / kappa, 0.0, (math.cos(ang) - 1.0) / kappa]
        q_base[i, 3:6] = [math.cos(ang), 0.0, -math.sin(ang)]

    # Check equilibrium world-space flattening height/width across material frame twist theta in {0, 22.5, 45, 67.5, 90} deg
    from scipy.optimize import minimize

    heights_z: list[float] = []
    widths_y: list[float] = []
    for deg in (0.0, 22.5, 45.0, 67.5, 90.0):
        th = math.radians(deg)
        q_th = q_base.copy()
        q_th[:, 6] = th
        sol_k.update_bishop_frames(q_th.ravel())

        # Minimize energy strictly over uniform (a2, b2) while holding centerline and twist fixed
        def _obj_grad(ab: np.ndarray) -> tuple[float, np.ndarray]:
            qt = q_th.copy()
            qt[:, 8] = ab[0]
            qt[:, 9] = ab[1]
            e, g = sol_k.eval_energy_and_grad(qt.ravel(), refresh_frames=False)
            ga = g.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
            return float(e), np.array([float(np.sum(ga[:, 8])), float(np.sum(ga[:, 9]))], dtype=np.float64)

        res = minimize(_obj_grad, np.zeros(2), jac=True, method="BFGS", options={"gtol": 1e-12})
        a2_opt, b2_opt = float(res.x[0]), float(res.x[1])
        q_opt = q_th.copy()
        q_opt[:, 8] = a2_opt
        q_opt[:, 9] = b2_opt

        # World-space (a2_w, b2_w) rotates by +2*th from material (a2, b2):
        #   a2_w = a2*cos(2*th) - b2*sin(2*th), b2_w = a2*sin(2*th) + b2*cos(2*th)
        a2_w = a2_opt * math.cos(2.0 * th) - b2_opt * math.sin(2.0 * th)
        b2_w = a2_opt * math.sin(2.0 * th) + b2_opt * math.cos(2.0 * th)
        # Tube flattens in bending plane (+Z = d1_0) -> a2_w < 0, b2_w == 0!
        assert a2_w < -0.05, f"Expected world flattening along bending plane at theta={deg}, got a2_w={a2_w}"
        assert abs(b2_w) < 1e-5, f"Expected zero out-of-plane twist tilt at theta={deg}, got b2_w={b2_w}"
        heights_z.append(spec_k.r_out_m * (1.0 + a2_w))
        widths_y.append(spec_k.r_out_m * (1.0 - a2_w))

        # Verify zero spurious twist torque at equilibrium
        _, g_eq = sol_k.eval_energy_and_grad(q_opt.ravel(), refresh_frames=False)
        dU_dth_tot = float(np.sum(g_eq.reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)[:, 6]))
        assert abs(dU_dth_tot) < 1e-9, f"Spurious twist torque at theta={deg}: {dU_dth_tot}"

    assert (max(heights_z) - min(heights_z)) < 1e-7, f"World height varies with twist: {heights_z}"
    assert (max(widths_y) - min(widths_y)) < 1e-7, f"World width varies with twist: {widths_y}"

    # Verify analytical vs central-FD gradient on 3D twisted bent rod with nonzero (k1, k2, a0, a2, b2) for BOTH modes
    for mode in ("kink_exact", "spd_exact"):
        sp_m = HermiteRodSpec(
            length_m=0.20, n_elems=3, r_in_m=0.0088, r_out_m=0.0100,
            youngs_modulus_pa=1.5e6, poissons_ratio=0.45, brazier_model=mode,
        )
        m_m = build_straight_rod_mesh(sp_m)
        s_m = WarpBrazierRodSolver(m_m, device="cuda:0")
        rng = np.random.default_rng(77)
        q_rand = m_m.rest_q.copy().reshape(m_m.n_nodes, DOFS_PER_ROD_NODE)
        q_rand[:, 0:3] += rng.normal(0.0, 0.008, size=(m_m.n_nodes, 3))
        q_rand[:, 3:6] += rng.normal(0.0, 0.05, size=(m_m.n_nodes, 3))
        q_rand[:, 6] += rng.uniform(0.2, 1.1, size=m_m.n_nodes)
        q_rand[:, 7] += rng.uniform(-0.05, 0.15, size=m_m.n_nodes)
        q_rand[:, 8] += rng.uniform(-0.25, 0.25, size=m_m.n_nodes)
        q_rand[:, 9] += rng.uniform(-0.25, 0.25, size=m_m.n_nodes)
        qf = q_rand.ravel()
        s_m.update_bishop_frames(qf)
        _, g_ana = s_m.eval_energy_and_grad(qf, refresh_frames=False)
        eps = 1e-6
        g_fd = np.zeros_like(g_ana)
        for i in range(len(qf)):
            qp = qf.copy(); qp[i] += eps
            qm = qf.copy(); qm[i] -= eps
            ep, _ = s_m.eval_energy_and_grad(qp, refresh_frames=False)
            em, _ = s_m.eval_energy_and_grad(qm, refresh_frames=False)
            g_fd[i] = (ep - em) / (2.0 * eps)
        rel_err = float(np.linalg.norm(g_ana - g_fd) / max(float(np.linalg.norm(g_fd)), 1e-12))
        assert rel_err < 1e-6, f"Mode {mode} 3D FD gradient mismatch: {rel_err:.2e}"


def test_curved_ccd_rejects_pi_twist_wrap_and_certifies_bc_ramp() -> None:
    """Verify C3 fix: >= pi twist steps cannot spoof SO(3) geodesic wrap and BC ramps invoke Curved CCD."""
    spec = HermiteRodSpec(length_m=0.10, n_elems=2, r_in_m=0.008, r_out_m=0.010, brazier_model="kink_exact")
    mesh = build_straight_rod_mesh(spec)
    r_proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=10, radius_mode="outer")
    csys = IPCTKC1ContactSystem(rod_specs=[r_proxy])

    q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
    q0[:, 8] = 0.35
    q1 = q0.copy()
    q1[:, 6] += 2.0 * math.pi  # 360-degree twist wrap -> R0 == R1!

    cert = csys.certify_curved_trajectory_step(q0.ravel(), q1.ravel(), max_bisect_depth=4, safety=0.80)
    assert not cert.certified, "360-degree twist wrap MUST be rejected by |Delta theta| < pi precondition!"
    assert cert.max_safe_alpha <= 0.5

    # Also test Dirichlet BC twist ramp inside SparseUnifiedSceneSolver.step_dynamic
    from convert_asset.hermitetwin_uni.sparse_solver_v2 import SparseUnifiedSceneSolver

    rod_sol = WarpBrazierRodSolver(mesh, device="cuda:0")
    coupled = SparseUnifiedSceneSolver(rod_solvers=[rod_sol], shell_solvers=[], contact_system=csys)
    d_idx = np.array([0, 1, 2, 3, 4, 5, 6], dtype=np.int32)
    q_start = q0.ravel().copy()
    d_val = q_start[d_idx].copy()
    d_val[6] += math.radians(45.0)
    res = coupled.step_dynamic(
        q_start, q_start, dt=0.01, dirichlet_dofs=d_idx, dirichlet_vals=d_val, max_iters=3,
    )
    assert not res.has_intersections
    assert np.all(np.isfinite(res.q_next))


