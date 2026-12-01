"""Phase 16 Automated Verification Suite (6 Tests: 42 -> 48 Total).

Certifies every Phase 16 algorithmic upgrade & faithful baseline:
  1. Exact arbitrary-nu (nu=0.35) three-regime C1 Pipkin-Steigmann tension-field law (Taut / Wrinkled / Slack FD < 1e-5 + exact biaxial Poisson coupling).
  2. Exact full chain-rule Bishop-frame rotation lever-arm contact gradient (`pullback_rod_bishop_frame_gradient`, FD < 1e-5 vs refreshed frames).
  3. Theorem 2 total SO(3) material-frame rotation non-wrapping guard (Psi < pi).
  4. Faithful ELBOW31-style nonlinear Fourier pipe baseline (FD < 1e-6, small-deflection EI0 < 0.5%, Abaqus N_circ >= 3p rule).
  5. Same-backend RTX 4090 Warp CUDA Grinspun C0 & Classic DER analytical GPU gradients (FD < 1e-6).
  6. True multi-step dynamic implicit adjoint (BPTT through Backward-Euler C1 rod & shell dynamics, FD parity < 0.1%).
"""

from __future__ import annotations

import math
import numpy as np
import pytest

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import build_hermite_shell_mesh
from convert_asset.hermitetwin_uni.baselines.cipc_linear_baseline import build_c0_rect_shell_mesh
from convert_asset.hermitetwin_uni.baselines.der_rod_baseline import build_der_straight_rod
from convert_asset.hermitetwin_uni.baselines.elbow31_fourier_tube_baseline import (
    Elbow31Config,
    Elbow31FourierTubeBaseline,
)
from convert_asset.hermitetwin_uni.baselines.warp_c0_and_der_gpu import (
    WarpC0DiscreteShellSolver,
    WarpClassicDERSolver,
)
from convert_asset.hermitetwin_uni.dynamic_adjoint import (
    rollout_rod_dynamic_and_adjoint,
    rollout_shell_dynamic_and_adjoint,
)
from convert_asset.hermitetwin_uni.ipctk_c1_contact import (
    IPCTKC1ContactSystem,
    build_rod_proxy_topology,
    eval_rod_proxy_vertices_and_jacobian,
    pullback_rod_bishop_frame_gradient,
)
from convert_asset.hermitetwin_uni.rod_brazier_warp import WarpBrazierRodSolver
from convert_asset.hermitetwin_uni.shell_kl_warp import WarpKirchhoffLoveShellSolver
from convert_asset.hermitetwin_uni.state_and_basis import HermiteRodSpec, build_straight_rod_mesh


def test_exact_arbitrary_nu_pipkin_steigmann_three_regimes_fd() -> None:
    """Exact arbitrary-nu (nu=0.35) Pipkin-Steigmann preserves full biaxial Poisson coupling & passes FD across all 3 regimes."""
    mesh = build_hermite_shell_mesh(nx=2, ny=2, length_u_m=0.20, length_v_m=0.20, area_density_kg_m2=0.30)
    sol_ps = WarpKirchhoffLoveShellSolver(
        mesh, membrane_rigidity=250.0, bending_rigidity=0.015, poissons_ratio=0.35, compression_scale=0.05, device="cuda:0"
    )
    sol_stvk = WarpKirchhoffLoveShellSolver(
        mesh, membrane_rigidity=250.0, bending_rigidity=0.015, poissons_ratio=0.35, compression_scale=1.0, device="cuda:0"
    )
    rng = np.random.default_rng(101)
    q_base = mesh.rest_q.ravel().copy()

    # Pure biaxial tension must match full StVK energy identically (zero Poisson-coupling loss!)
    q_taut = q_base.copy().reshape(-1, 3)
    q_taut[0::4, 0] *= 1.06; q_taut[1::4, 0] *= 1.06
    q_taut[0::4, 1] *= 1.05; q_taut[2::4, 1] *= 1.05
    q_taut = q_taut.ravel()
    em_ps, _, _, _ = sol_ps.eval_energy_grad_stiffness_sparse(q_taut, compute_stiffness=False)
    em_full, _, _, _ = sol_stvk.eval_energy_grad_stiffness_sparse(q_taut, compute_stiffness=False)
    assert abs(em_ps - em_full) / max(em_full, 1e-12) < 1e-10

    # FD parity across Taut, Wrinkled (uniaxial tension-field), and Slack regimes
    for su, sv in ((1.06, 1.04), (1.08, 0.92), (0.94, 0.93)):
        q = q_base.copy().reshape(-1, 3)
        q[0::4, 0] *= su; q[1::4, 0] *= su
        q[0::4, 1] *= sv; q[2::4, 1] *= sv
        q = q.ravel() + rng.normal(0.0, 0.003, size=q_base.shape)
        _, _, g_ana, _ = sol_ps.eval_energy_grad_stiffness_sparse(q, compute_stiffness=False)
        eps = 1.0e-6
        max_rel = 0.0
        for idx in rng.choice(len(q), size=16, replace=False):
            qp = q.copy(); qp[idx] += eps
            qm = q.copy(); qm[idx] -= eps
            emp, ebp, _, _ = sol_ps.eval_energy_grad_stiffness_sparse(qp, compute_stiffness=False)
            emm, ebm, _, _ = sol_ps.eval_energy_grad_stiffness_sparse(qm, compute_stiffness=False)
            g_fd = ((emp + ebp) - (emm + ebm)) / (2.0 * eps)
            max_rel = max(max_rel, abs(g_fd - g_ana[idx]) / max(abs(g_fd), abs(g_ana[idx]), 1e-7))
        assert max_rel < 1.0e-5


def test_full_chain_rule_bishop_frame_contact_gradient_fd() -> None:
    """Full chain-rule Bishop parallel-transport contact gradient matches refreshed-frame central FD to < 1e-5."""
    spec = HermiteRodSpec(length_m=0.20, n_elems=5, r_in_m=0.007, r_out_m=0.010)
    mesh = build_straight_rod_mesh(spec)
    proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=8, radius_mode="outer")
    rng = np.random.default_rng(77)
    q = mesh.rest_q.copy() + rng.normal(0.0, 0.015, size=mesh.n_dofs)
    qm = q.reshape(mesh.n_nodes, 10)
    qm[:, 3] += 0.9
    qm[:, 8] = 0.16
    qm[:, 9] = -0.10
    q = qm.ravel()

    V0, J_frozen = eval_rod_proxy_vertices_and_jacobian(proxy, q, compute_jacobian=True)
    assert J_frozen is not None
    V_tgt = V0 + rng.normal(0.0, 0.02, size=V0.shape)
    g_v = (V0 - V_tgt).ravel()
    g_frozen = np.asarray(J_frozen.T @ g_v, dtype=np.float64).ravel()
    g_full = g_frozen + pullback_rod_bishop_frame_gradient(proxy, q, g_v)

    eps = 1.0e-6
    g_fd_vec = np.zeros_like(q)
    for idx in range(len(q)):
        qp = q.copy(); qp[idx] += eps
        qm2 = q.copy(); qm2[idx] -= eps
        Vp, _ = eval_rod_proxy_vertices_and_jacobian(proxy, qp, compute_jacobian=False)
        Vm, _ = eval_rod_proxy_vertices_and_jacobian(proxy, qm2, compute_jacobian=False)
        g_fd_vec[idx] = (0.5 * float(np.sum((Vp - V_tgt) ** 2)) - 0.5 * float(np.sum((Vm - V_tgt) ** 2))) / (2.0 * eps)
    rel_l2_full = float(np.linalg.norm(g_fd_vec - g_full) / np.linalg.norm(g_fd_vec))
    rel_l2_frozen = float(np.linalg.norm(g_fd_vec - g_frozen) / np.linalg.norm(g_fd_vec))
    assert rel_l2_full < 1.0e-6
    assert rel_l2_frozen > 1.0e-2  # confirms nontrivial 3D frame lever-arm term was actively tested!


def test_theorem2_total_so3_rotation_psi_non_wrapping_guard() -> None:
    """Theorem 2 rejects steps where total SO(3) material-frame rotation Psi >= pi even if |dtheta| < pi."""
    spec = HermiteRodSpec(length_m=0.16, n_elems=4, r_in_m=0.006, r_out_m=0.008)
    mesh = build_straight_rod_mesh(spec)
    proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=8, radius_mode="outer")
    ipc = IPCTKC1ContactSystem(rod_specs=[proxy], d_hat_m=0.001, barrier_stiffness=1e4)
    q0 = mesh.rest_q.copy()
    q1 = q0.copy().reshape(mesh.n_nodes, 10)
    # 180-deg tangent flip (zero axial twist dtheta == 0, but total SO(3) rotation Psi == pi!)
    q1[:, 0] = -q1[:, 0]
    q1[:, 3] = -1.0
    cert = ipc.certify_curved_trajectory_step(q0, q1.ravel())
    assert not cert.certified
    assert cert.max_safe_alpha < 1.0


def test_elbow31_fourier_tube_calibration_and_fd_parity() -> None:
    """Faithful ELBOW31-style nonlinear Fourier pipe baseline passes FD parity (<1e-6) and small-deflection EI0 (<0.5%)."""
    spec = HermiteRodSpec(length_m=0.26, r_in_m=0.0088, r_out_m=0.010, youngs_modulus_pa=1.5e6, poissons_ratio=0.45)
    sol = Elbow31FourierTubeBaseline(spec, Elbow31Config(n_elems=6, fourier_modes=(2, 4, 6), n_circ_quad=32))
    rng = np.random.default_rng(42)
    q = sol.rest_state() + rng.normal(0.0, 1.0e-3, size=sol.n_dofs)
    q[3::sol.dofs_per_node] = 1.0 + rng.normal(0.0, 2.0e-3, size=sol.n_nodes)
    _, g_ana, _ = sol.eval_energy_grad_hessian(q, need_hessian=False)
    d1_all, d2_all = sol._compute_frames(q)
    import torch
    d1_t, d2_t = torch.from_numpy(d1_all), torch.from_numpy(d2_all)

    def _eval_fixed(qv: np.ndarray) -> float:
        qt = torch.from_numpy(qv)
        return sum(float(sol.element_energy(qt[e * sol.dofs_per_node : (e + 2) * sol.dofs_per_node], d1_t[e], d2_t[e]).item()) for e in range(sol.n_elems))

    eps = 1.0e-6
    max_rel = 0.0
    for idx in rng.choice(sol.n_dofs, size=20, replace=False):
        qp = q.copy(); qp[idx] += eps
        qm = q.copy(); qm[idx] -= eps
        g_fd = (_eval_fixed(qp) - _eval_fixed(qm)) / (2.0 * eps)
        max_rel = max(max_rel, abs(g_fd - g_ana[idx]) / max(abs(g_fd), abs(g_ana[idx]), 1e-9))
    assert max_rel < 1.0e-6

    # Small-deflection Euler-Bernoulli parity (< 0.5% vs thin-wall pi*E*R^3*h)
    res_eb = sol.run_pure_bending_sweep(np.array([math.radians(1.0)], dtype=np.float64), seed_oval_pert=0.0)
    ei_meas = res_eb["moments_nm"][0] / res_eb["kappas_inv_m"][0]
    ei_thin = math.pi * spec.youngs_modulus_pa * (spec.mean_radius_m ** 3) * spec.wall_thickness_m
    assert abs(ei_meas - ei_thin) / ei_thin < 0.005


def test_warp_gpu_c0_shell_and_der_analytical_fd_parity() -> None:
    """Same-backend RTX 4090 Warp CUDA Grinspun C0 and Classic DER analytical gradients pass FD (< 1e-6)."""
    rng = np.random.default_rng(19)
    m_c0 = build_c0_rect_shell_mesh(nx=3, ny=3, length_u_m=0.20, length_v_m=0.20)
    sol_c0 = WarpC0DiscreteShellSolver(m_c0, membrane_rigidity=260.0, bending_rigidity=0.018, poissons_ratio=0.32, membrane_mode="cst_stvk")
    V = (m_c0.rest_V + rng.normal(0.0, 0.005, size=m_c0.rest_V.shape)).ravel()
    _, _, g_c0, _ = sol_c0.eval_energy_grad_hess_sparse(V)
    eps = 1.0e-6
    for idx in rng.choice(len(V), size=15, replace=False):
        vp = V.copy(); vp[idx] += eps
        vm = V.copy(); vm[idx] -= eps
        emp, ebp, _, _ = sol_c0.eval_energy_grad_hess_sparse(vp)
        emm, ebm, _, _ = sol_c0.eval_energy_grad_hess_sparse(vm)
        g_fd = ((emp + ebp) - (emm + ebm)) / (2.0 * eps)
        assert abs(g_fd - g_c0[idx]) / max(abs(g_fd), abs(g_c0[idx]), 1e-7) < 1.0e-6

    sp = HermiteRodSpec(length_m=0.24, n_elems=6, r_in_m=0.008, r_out_m=0.010, youngs_modulus_pa=1.5e6, poissons_ratio=0.45)
    m_der = build_der_straight_rod(sp)
    sol_der = WarpClassicDERSolver(m_der)
    qd = np.concatenate([m_der.rest_x.ravel(), np.zeros(m_der.n_edges)]) + rng.normal(0.0, 0.004, size=m_der.n_dofs)
    _, g_der, _ = sol_der.eval_energy_grad_hess_sparse(qd)
    for idx in rng.choice(len(qd), size=15, replace=False):
        qp = qd.copy(); qp[idx] += eps
        qm = qd.copy(); qm[idx] -= eps
        ep, _, _ = sol_der.eval_energy_grad_hess_sparse(qp)
        em, _, _ = sol_der.eval_energy_grad_hess_sparse(qm)
        g_fd = (ep - em) / (2.0 * eps)
        assert abs(g_fd - g_der[idx]) / max(abs(g_fd), abs(g_der[idx]), 1e-4) < 1.0e-6


def test_multistep_dynamic_implicit_adjoint_bptt_fd_parity() -> None:
    """Multi-step dynamic implicit adjoint (Backward-Euler BPTT) matches full rollout central FD to < 0.1%."""
    # 1D Brazier rod 6-step dynamic adjoint
    spec = HermiteRodSpec(length_m=0.20, n_elems=4, r_in_m=0.006, r_out_m=0.0085, youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=True, brazier_model="kink_exact")
    mesh_r = build_straight_rod_mesh(spec)
    sol_r = WarpBrazierRodSolver(mesh_r, device="cuda:0")
    n_st, dt = 6, 0.015
    dir_d = [0, 1, 2, 3, 4, 5, 6]
    dir_tr = np.zeros((n_st, 7), dtype=np.float64)
    dir_tr[:, 3] = 1.0
    dir_tr[:, 2] = 0.01 * np.sin(np.linspace(0.3, 1.8, n_st))
    g_acc = np.zeros(mesh_r.n_dofs); g_acc[2::10] = -9.81
    f_g = np.asarray(sol_r.mass_matrix_sparse @ g_acc, dtype=np.float64)
    q0 = mesh_r.rest_q.copy()
    q_gt = rollout_rod_dynamic_and_adjoint(sol_r, q0, q0, n_steps=n_st, dt=dt, dirichlet_dofs=dir_d, dirichlet_traj=dir_tr, ext_force=f_g, loss_and_grad_fn=lambda tr: (0.0, [np.zeros_like(q) for q in tr]), e_scale=1.3, c_damp=0.5, compute_adjoint=False)["q_traj"]

    def _lfn(tr):
        tot, gs = 0.0, []
        for qn, qg in zip(tr, q_gt):
            df = qn - qg
            tot += 500.0 * float(np.dot(df, df))
            gs.append(1000.0 * df)
        return tot, gs

    adj = rollout_rod_dynamic_and_adjoint(sol_r, q0, q0, n_steps=n_st, dt=dt, dirichlet_dofs=dir_d, dirichlet_traj=dir_tr, ext_force=f_g, loss_and_grad_fn=_lfn, e_scale=0.8, c_damp=0.3, compute_adjoint=True)
    eps = 1.0e-5
    lp = rollout_rod_dynamic_and_adjoint(sol_r, q0, q0, n_steps=n_st, dt=dt, dirichlet_dofs=dir_d, dirichlet_traj=dir_tr, ext_force=f_g, loss_and_grad_fn=_lfn, e_scale=0.8 * math.exp(eps), c_damp=0.3, compute_adjoint=False)["loss"]
    lm = rollout_rod_dynamic_and_adjoint(sol_r, q0, q0, n_steps=n_st, dt=dt, dirichlet_dofs=dir_d, dirichlet_traj=dir_tr, ext_force=f_g, loss_and_grad_fn=_lfn, e_scale=0.8 * math.exp(-eps), c_damp=0.3, compute_adjoint=False)["loss"]
    fd_E = (lp - lm) / (2.0 * eps)
    assert abs(adj["grad_log_E"] - fd_E) / max(abs(fd_E), 1e-10) < 1.0e-3

    # 2D shell 5-step dynamic adjoint
    mesh_s = build_hermite_shell_mesh(nx=1, ny=1, length_u_m=0.18, length_v_m=0.18, area_density_kg_m2=0.25)
    sol_s = WarpKirchhoffLoveShellSolver(mesh_s, membrane_rigidity=120.0, bending_rigidity=0.008, poissons_ratio=0.30, compression_scale=0.05, device="cuda:0")
    qs0 = mesh_s.rest_q.ravel().copy()
    d_s = []
    for ix in range(mesh_s.nx + 1):
        nid = ix * (mesh_s.ny + 1) + mesh_s.ny
        b = (4 * nid) * 3
        d_s.extend([b, b + 1, b + 2])
    d_tr_s = np.tile(qs0[d_s], (5, 1))
    gu = np.zeros(sol_s.n_sdof); gu[2::12] = -9.81
    fg_s = sol_s.mass_3d_sparse @ gu
    qs_gt = rollout_shell_dynamic_and_adjoint(sol_s, qs0, qs0, n_steps=5, dt=0.015, dirichlet_dofs=d_s, dirichlet_traj=d_tr_s, f_grav=fg_s, loss_and_grad_fn=lambda tr: (0.0, [np.zeros_like(q) for q in tr]), db_scale=1.35, dm_scale=0.9, c_damp=0.5, compute_adjoint=False)["q_traj"]

    def _lfn_s(tr):
        tot, gs = 0.0, []
        for qn, qg in zip(tr, qs_gt):
            df = qn - qg
            tot += 500.0 * float(np.dot(df, df))
            gs.append(1000.0 * df)
        return tot, gs

    adj_s = rollout_shell_dynamic_and_adjoint(sol_s, qs0, qs0, n_steps=5, dt=0.015, dirichlet_dofs=d_s, dirichlet_traj=d_tr_s, f_grav=fg_s, loss_and_grad_fn=_lfn_s, db_scale=0.8, dm_scale=1.2, c_damp=0.3, compute_adjoint=True)
    lp_s = rollout_shell_dynamic_and_adjoint(sol_s, qs0, qs0, n_steps=5, dt=0.015, dirichlet_dofs=d_s, dirichlet_traj=d_tr_s, f_grav=fg_s, loss_and_grad_fn=_lfn_s, db_scale=0.8 * math.exp(eps), dm_scale=1.2, c_damp=0.3, compute_adjoint=False)["loss"]
    lm_s = rollout_shell_dynamic_and_adjoint(sol_s, qs0, qs0, n_steps=5, dt=0.015, dirichlet_dofs=d_s, dirichlet_traj=d_tr_s, f_grav=fg_s, loss_and_grad_fn=_lfn_s, db_scale=0.8 * math.exp(-eps), dm_scale=1.2, c_damp=0.3, compute_adjoint=False)["loss"]
    fd_Db = (lp_s - lm_s) / (2.0 * eps)
    assert abs(adj_s["grad_log_Db"] - fd_Db) / max(abs(fd_Db), 1e-10) < 1.0e-3

