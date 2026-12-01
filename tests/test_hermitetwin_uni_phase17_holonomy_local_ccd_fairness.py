"""Phase 17 Unit Tests: Exact Bishop-Holonomy Peano Bounds, Local-Envelope Curved CCD,
Single-Launch Batched GPU Rod Hessian, Exact Eq. (13) -zeta Barb Contact, and Consistent Mid-Edge C0 Shell.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys

import ipctk
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from convert_asset.hermitetwin_uni import (
    HermiteRodSpec,
    IPCTKC1ContactSystem,
    WarpBrazierRodSolver,
    build_rod_proxy_topology,
    build_straight_rod_mesh,
    solve_3olive_barb_interference_fit,
)
from convert_asset.hermitetwin_uni.ipc_proxy_contact_warp import (
    DEFAULT_CONDENSER_BARB_V10,
    evaluate_rod_on_3olive_barb_contact,
)
from convert_asset.hermitetwin_uni.ipctk_c1_contact import RigidProxySpec
from convert_asset.hermitetwin_uni.baselines.cipc_linear_baseline import build_c0_rect_shell_mesh
from scripts.run_phase17_2d_shell_fairness import ConsistentMidEdgeC0Shell, _solve_newton_sparse


def test_bishop_holonomy_peano_bound_soundness_and_decay() -> None:
    """Theorem 2 v2: closed-form Fuller-Bishop holonomy bound must rigorously enclose exact W(q(tau))
    under simultaneous large 3D bending, twist, hoop expansion, and ovalization, and decay O(4^{-m}).
    """
    spec = HermiteRodSpec(
        length_m=0.22, n_elems=8, r_in_m=0.0040, r_out_m=0.0052,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=True,
    )
    mesh = build_straight_rod_mesh(spec)
    proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=10)
    csys = IPCTKC1ContactSystem(rod_specs=[proxy])

    q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, 10)
    q1 = q0.copy()
    s_grid = np.linspace(0.0, spec.length_m, mesh.n_nodes)
    for i, s in enumerate(s_grid):
        th_y = 1.15 * (s / spec.length_m)
        th_z = 0.65 * (s / spec.length_m)
        q1[i, 0] = s * math.cos(0.45 * th_y)
        q1[i, 1] = 0.032 * math.sin(th_z)
        q1[i, 2] = -0.055 * (s / spec.length_m) ** 2
        q1[i, 3:6] = np.array([math.cos(th_y) * math.cos(th_z), math.sin(th_z), -math.sin(th_y)])
        q1[i, 6] = 0.85 * (s / spec.length_m)
        q1[i, 7] = 0.08 * math.sin(math.pi * s / spec.length_m)
        q1[i, 8] = 0.25 * math.sin(math.pi * s / spec.length_m)
        q1[i, 9] = -0.18 * math.sin(math.pi * s / spec.length_m)
    q0_f, q1_f = q0.ravel(), q1.ravel()

    v0 = csys.eval_coordinate_vertices(q0_f, q1_f, 0.0)
    v1 = csys.eval_coordinate_vertices(q0_f, q1_f, 1.0)
    per_vert, ok_b, _ = csys.per_vertex_coord_peano_bounds(q0_f, q1_f, 0.0, 1.0)
    assert ok_b

    max_ratio = 0.0
    for tau in np.linspace(0.04, 0.96, 25):
        v_true = csys.eval_coordinate_vertices(q0_f, q1_f, float(tau))
        v_lin = (1.0 - tau) * v0 + tau * v1
        dev = np.linalg.norm(v_true - v_lin, axis=1)
        assert np.all(dev <= per_vert + 1.0e-12), f"Peano violation at tau={tau}: max={np.max(dev - per_vert):.3e}"
        max_ratio = max(max_ratio, float(np.max(dev / np.maximum(per_vert, 1e-12))))
    assert 0.01 < max_ratio < 1.0

    # Verify super-quadratic O(4^{-m}) dyadic decay across m=0, 1, 2
    b_m = []
    for m in (0, 1, 2):
        n_sub = 2 ** m
        sub_max = max(
            float(np.max(csys.per_vertex_coord_peano_bounds(q0_f, q1_f, k / n_sub, (k + 1) / n_sub)[0]))
            for k in range(n_sub)
        )
        b_m.append(sub_max)
    assert b_m[1] < 0.35 * b_m[0], f"Expected ~4x decay m=0->1, got {b_m}"
    assert b_m[2] < 0.35 * b_m[1], f"Expected ~4x decay m=1->2, got {b_m}"


def test_local_envelope_curved_ccd_blocks_grazing_blade_tunneling() -> None:
    """Per-ring local-envelope Curved CCD + Embedded-Ring-Strip pruning must certify 0 tunneling on
    an adversarial twisting/ovalizing grazing-blade step that fools naive linear CCD.
    """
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

    # Ovalized cross-section twisting 170 deg so major axis swings across +Y blade while endpoints stay clear!
    q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, 10)
    q0[:, 8] = -0.45
    q1 = q0.copy()
    q1[:, 6] += math.radians(170.0)
    v0 = csys.eval_coordinate_vertices(q0.ravel(), q1.ravel(), 0.0)
    v1 = csys.eval_coordinate_vertices(q0.ravel(), q1.ravel(), 1.0)
    if ipctk.has_intersections(csys.collision_mesh, v0) or ipctk.has_intersections(csys.collision_mesh, v1):
        q0[:, 8] = +0.45
        q1[:, 8] = +0.45
        v0 = csys.eval_coordinate_vertices(q0.ravel(), q1.ravel(), 0.0)
        v1 = csys.eval_coordinate_vertices(q0.ravel(), q1.ravel(), 1.0)
    q0_f, q1_f = q0.ravel(), q1.ravel()

    # 1. Analytical embedded-ring-strip certificate holds on non-degenerate tube
    emb = csys._embedded_rod_strips_mask(q0_f, q1_f, 0.0, 1.0)
    assert all(np.all(m) for m in emb)

    # 2. Naive linear CCD misses the blade (toi > 0.99) even though midpoint slices straight through!
    toi_naive = float(ipctk.compute_collision_free_stepsize(csys.collision_mesh, v0, v1, min_distance=0.0))
    assert toi_naive > 0.99, f"Expected naive linear CCD to tunnel (>0.99), got {toi_naive}"
    assert ipctk.has_intersections(csys.collision_mesh, csys.eval_coordinate_vertices(q0_f, q1_f, 0.5))

    # 3. Local-Envelope Bishop-Coordinate Curved CCD MUST reject full step and certify a strictly safe prefix!
    cert = csys.certify_curved_trajectory_step(
        q0_f, q1_f,
        trajectory_mode="bishop_coordinate",
        use_local_envelopes=True,
        max_bisect_depth=6,
    )
    assert not cert.certified and 0.0 < cert.max_safe_alpha < 0.65, f"Curved CCD failed to stop before grazing blade: {cert}"
    assert cert.n_chords >= 2
    for tau in np.linspace(0.0, cert.max_safe_alpha, 15):
        assert not ipctk.has_intersections(csys.collision_mesh, csys.eval_coordinate_vertices(q0_f, q1_f, float(tau)))


def test_batched_gpu_rod_hessian_fd_parity() -> None:
    """Single-launch batched Warp CUDA rod Hessian must match central finite differences < 1e-8."""
    spec = HermiteRodSpec(
        length_m=0.20, n_elems=6, r_in_m=0.006, r_out_m=0.008,
        youngs_modulus_pa=2.0e6, poissons_ratio=0.40, enable_brazier=True, brazier_model="kink_exact",
    )
    mesh = build_straight_rod_mesh(spec)
    solver = WarpBrazierRodSolver(mesh, device="cuda:0")
    rng = np.random.default_rng(123)
    q = mesh.rest_q.copy()
    q[10:] += rng.normal(0.0, 2.0e-3, len(q) - 10)
    _, g0 = solver.eval_energy_and_grad(q, refresh_frames=True)
    H = solver.eval_hessian_sparse(q).toarray()
    assert np.max(np.abs(H - H.T)) < 1.0e-10
    eps = 1.0e-6
    max_rel = 0.0
    for j in rng.choice(len(q), size=15, replace=False):
        qp = q.copy(); qm = q.copy(); qp[j] += eps; qm[j] -= eps
        _, gp = solver.eval_energy_and_grad(qp, refresh_frames=False)
        _, gm = solver.eval_energy_and_grad(qm, refresh_frames=False)
        col_fd = (gp - gm) / (2.0 * eps)
        denom = max(float(np.linalg.norm(col_fd)), float(np.linalg.norm(H[:, j])), 1.0e-8)
        max_rel = max(max_rel, float(np.linalg.norm(H[:, j] - col_fd)) / denom)
    assert max_rel < 1.0e-7, f"Batched GPU rod Hessian FD rel err too high: {max_rel:.3e}"


def test_eq13_barb_minus_zeta_and_axial_slope_fd_parity() -> None:
    """Upgraded Eq. (13) barb gap d = r_in*(1 + a0 - zeta) - (r_barb(s) + ecc) must match FD < 1e-5
    on active positive-clearance contact AND preserve hands-off self-locking at mu=0.85 vs slip at mu=0.
    """
    spec = HermiteRodSpec(
        length_m=0.10, n_elems=10, r_in_m=0.0034, r_out_m=0.0052,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=True,
    )
    mesh = build_straight_rod_mesh(spec)
    q = mesh.rest_q.copy().reshape(mesh.n_nodes, 10)
    q[:, 1] += 0.00015
    q[:, 7] = 0.86
    q[:, 8] = 0.06
    q[:, 9] = -0.04
    qf = q.ravel()

    e0, g0, H0, diag = evaluate_rod_on_3olive_barb_contact(mesh, qf, barb_geom=DEFAULT_CONDENSER_BARB_V10, d_hat_m=0.0012)
    assert diag["min_bore_clearance_mm"] > 0.0 and e0 > 0.0
    eps = 1.0e-7
    active_idx = np.where(np.abs(g0) > 1.0e-6)[0]
    assert len(active_idx) > 10
    max_rel = 0.0
    for j in active_idx:
        qp = qf.copy(); qm = qf.copy(); qp[j] += eps; qm[j] -= eps
        ep, _, _, _ = evaluate_rod_on_3olive_barb_contact(mesh, qp, barb_geom=DEFAULT_CONDENSER_BARB_V10, d_hat_m=0.0012)
        em, _, _, _ = evaluate_rod_on_3olive_barb_contact(mesh, qm, barb_geom=DEFAULT_CONDENSER_BARB_V10, d_hat_m=0.0012)
        g_fd = (ep - em) / (2.0 * eps)
        max_rel = max(max_rel, abs(g0[j] - g_fd) / max(abs(g_fd), abs(g0[j]), 1.0e-8))
    assert max_rel < 1.0e-5, f"Barb Eq. (13) FD grad rel err = {max_rel:.3e}"

    solver = WarpBrazierRodSolver(mesh, device="cuda:0")
    r_lock = solve_3olive_barb_interference_fit(solver, barb_geom=DEFAULT_CONDENSER_BARB_V10, mu_friction=0.85, hose_weight_n=0.35)
    r_slip = solve_3olive_barb_interference_fit(solver, barb_geom=DEFAULT_CONDENSER_BARB_V10, mu_friction=0.0, hose_weight_n=0.35)
    assert r_lock.hands_off_self_lock is True
    assert r_slip.hands_off_self_lock is False
    assert r_lock.min_bore_clearance_mm > 0.0


def test_consistent_midedge_c0_shell_fd_and_twist_patch() -> None:
    """Consistent Mid-Edge C0 Kirchhoff-Love Shell baseline must pass gradient FD < 1e-7
    and reproduce exact pure-twist quadratic energy (ratio == 1.0000 +/- 1e-4).
    """
    Ls, cb, nus = 0.24, 0.025, 0.32
    m = build_c0_rect_shell_mesh(nx=4, ny=4, length_u_m=Ls, length_v_m=Ls, area_density_kg_m2=0.30)
    me = ConsistentMidEdgeC0Shell(
        m.rest_V, m.faces, membrane_rigidity=260.0, bending_rigidity=cb, poissons_ratio=nus,
        clamped_wall_x=float(m.rest_V[:, 0].min()), device="cuda:0",
    )
    rng = np.random.default_rng(17)
    q = np.concatenate([m.rest_V.ravel() + rng.normal(0.0, 1.0e-3, 3 * me.n_verts), rng.normal(0.0, 0.02, me.n_edges)])
    _, g0, _ = me.eval_energy_grad_hess_sparse(q)
    max_rel = 0.0
    for j in rng.choice(len(q), size=16, replace=False):
        qp = q.copy(); qm = q.copy(); qp[j] += 1.0e-6; qm[j] -= 1.0e-6
        ep, _, _ = me.eval_energy_grad_hess_sparse(qp)
        em, _, _ = me.eval_energy_grad_hess_sparse(qm)
        g_fd = (ep - em) / 2.0e-6
        max_rel = max(max_rel, abs(g0[j] - g_fd) / max(abs(g_fd), abs(g0[j]), 1.0e-8))
    assert max_rel < 1.0e-7, f"Mid-Edge C0 FD grad err = {max_rel:.3e}"

    me_b = ConsistentMidEdgeC0Shell(m.rest_V, m.faces, membrane_rigidity=0.0, bending_rigidity=cb, poissons_ratio=nus, device="cuda:0")
    kappa = 0.01
    V_tw = m.rest_V.copy()
    V_tw[:, 2] = kappa * V_tw[:, 0] * V_tw[:, 1]
    q0 = np.concatenate([V_tw.ravel(), np.zeros(me_b.n_edges)])
    d_v = list(range(3 * me_b.n_verts))
    q_opt, _, _, _ = _solve_newton_sparse(me_b.eval_energy_grad_hess_sparse, q0, d_v, q0[d_v], np.zeros(me_b.n_dofs), max_iters=25, tol=1e-12, step_cap=1.0)
    e_num, _, _ = me_b.eval_energy_grad_hess_sparse(q_opt)
    e_exact = 0.5 * cb * (Ls * Ls) * (1.0 - nus) * 2.0 * (kappa ** 2)
    assert abs(e_num / e_exact - 1.0) < 1.0e-4, f"Mid-Edge C0 pure twist patch ratio={e_num/e_exact:.6f}"
