"""Phase 15 Automated GPU/CPU Verification Tests: Faithful Li et al. (CGF 2010) Baseline & Vlasov n>=3 Crown Compliance."""

from __future__ import annotations

import math

import numpy as np
import pytest

from convert_asset.hermitetwin_uni import HermiteRodSpec
from convert_asset.hermitetwin_uni.baselines import Li2010ElasticTubeBaseline
from convert_asset.hermitetwin_uni.state_and_basis import vlasov_higher_harmonic_crown_stiffness
from convert_asset.hose_softbody_v10.specs_v10 import DEFAULT_CONDENSER_BARB_V10


def test_li2010_rest_frame_identity_ring_calibration_and_fd_gradient() -> None:
    """Verify Li et al. (2010) rest-frame identity R_0 == I_3, 1.000x ring K_oval calibration, and FD gradient parity."""
    spec = HermiteRodSpec(
        length_m=0.20, n_elems=12, r_in_m=0.0065, r_out_m=0.0080,
        youngs_modulus_pa=0.47e6, poissons_ratio=0.495, enable_brazier=False,
    )
    li = Li2010ElasticTubeBaseline(spec, n_theta=24, binding_coeff_cb=0.05, device="cuda:0")

    # 1. Exact rest-frame identity
    V_ref, d_rot, x_rod = li.build_reference_targets(li.rod_mesh.rest_q)
    assert np.allclose(V_ref, li.surf.rest_V, atol=1e-12)
    assert np.allclose(d_rot, li.surf.delta_0, atol=1e-12)
    e0, g0 = li.eval_surface_energy_and_grad(li.surf.rest_V, V_ref, d_rot, x_rod)
    assert abs(e0) < 1e-15 and float(np.linalg.norm(g0)) < 1e-12

    # 2. Exact 1.000x quadrupole ring bending calibration against analytical K_oval
    V0 = li.surf.rest_V
    R_s = li.surface_radius_m
    phis = np.arctan2(V0[:, 1], V0[:, 2])
    a2 = 0.08
    dV = np.zeros_like(V0)
    c2, s2 = np.cos(2.0 * phis), np.sin(2.0 * phis)
    dV[:, 1] = a2 * R_s * (c2 * np.sin(phis) - 0.5 * s2 * np.cos(phis))
    dV[:, 2] = a2 * R_s * (c2 * np.cos(phis) + 0.5 * s2 * np.sin(phis))
    LV = li.surf.L_cot @ dV
    e_lap = 0.5 * li.w_L * float(np.sum((1.0 / li.surf.vertex_areas)[:, None] * (LV * LV)))
    e_oval_exact = 0.5 * spec.k_oval_n * (a2**2) * spec.length_m
    assert abs(e_lap - e_oval_exact) / e_oval_exact < 1e-6

    # 3. Exact analytical surface gradient vs. central finite differences (< 1e-7)
    rng = np.random.default_rng(15)
    V_p = V0 + 1e-4 * rng.standard_normal(V0.shape)
    _, g_an = li.eval_surface_energy_and_grad(V_p, V_ref, d_rot, x_rod)
    g_an_f = g_an.ravel()
    pick = np.linspace(0, len(g_an_f) - 1, 16, dtype=int)
    eps = 1e-7
    g_fd = np.zeros(len(pick))
    for k, idx in enumerate(pick):
        vp = V_p.ravel().copy(); vp[idx] += eps
        vm = V_p.ravel().copy(); vm[idx] -= eps
        ep, _ = li.eval_surface_energy_and_grad(vp.reshape(-1, 3), V_ref, d_rot, x_rod)
        em, _ = li.eval_surface_energy_and_grad(vm.reshape(-1, 3), V_ref, d_rot, x_rod)
        g_fd[k] = (ep - em) / (2.0 * eps)
    rel_err = float(np.linalg.norm(g_an_f[pick] - g_fd) / max(np.linalg.norm(g_fd), 1e-12))
    assert rel_err < 1e-7, f"Li2010 surface gradient FD rel_err={rel_err}"


def test_li2010_pure_bending_lacks_two_way_brazier_collapse() -> None:
    """Verify Li et al. (2010) decoupled Cosserat+Laplacian climbs monotonically with 0% Brazier drop."""
    spec = HermiteRodSpec(
        length_m=0.26, n_elems=12, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=False,
    )
    li = Li2010ElasticTubeBaseline(spec, n_theta=16, binding_coeff_cb=0.05, device="cuda:0")
    res = li.solve_pure_bending(np.linspace(20.0, 126.0, 6))
    assert res["n_dofs"] > 600
    assert res["post_buckling_drop_pct"] == 0.0
    assert res["max_oval_pct"] < 2.0
    assert res["m_peak_mnm"] > 1.5 * res["m_theory_mnm"]


def test_li2010_3olive_barb_converges_cleanly_zero_penetration() -> None:
    """Verify Li et al. (2010) 3-olive barb surface deformation converges cleanly with strictly positive bore gap."""
    spec = HermiteRodSpec(
        length_m=0.08, n_elems=16, r_in_m=0.0034, r_out_m=0.0052,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=False,
    )
    li = Li2010ElasticTubeBaseline(spec, surface_radius_m=spec.r_in_m, n_theta=16, binding_coeff_cb=0.05, device="cuda:0")
    res = li.solve_3olive_barb_interference_fit(DEFAULT_CONDENSER_BARB_V10, mu_friction=0.85)
    assert res["residual_norm"] < 1e-6
    assert res["penetrations"] == 0
    assert res["min_bore_clearance_mm"] > 0.0
    assert res["hoop_expansion_pct"] > 50.0
    assert res["pull_off_mu085_n"] > 1.0


def test_vlasov_higher_harmonic_crown_stiffness_analytical_scaling() -> None:
    """Verify analytical Calladine-Vlasov n>=3 crown-denting stiffness K_dent scales as E*h^(5/2)/R^(3/2) for point loads."""
    E, nu, R = 0.47e6, 0.495, 0.00725
    k_h1 = vlasov_higher_harmonic_crown_stiffness(E, nu, R, 0.0010, b_blade=1e-6)
    k_h2 = vlasov_higher_harmonic_crown_stiffness(E, nu, R, 0.0020, b_blade=1e-6)
    # Point-load scaling: K_dent ~ h^(5/2) => doubling h multiplies K_dent by 2^(2.5) = 5.6569
    ratio_h = k_h2 / k_h1
    assert abs(ratio_h - (2.0**2.5)) / (2.0**2.5) < 1e-3

    # Finite 3 mm blade increases stiffness slightly relative to concentrated point load
    k_pt = vlasov_higher_harmonic_crown_stiffness(E, nu, R, 0.0015, b_blade=1e-6)
    k_3mm = vlasov_higher_harmonic_crown_stiffness(E, nu, R, 0.0015, b_blade=0.003)
    assert k_3mm > k_pt and 350.0 < k_3mm < 460.0
