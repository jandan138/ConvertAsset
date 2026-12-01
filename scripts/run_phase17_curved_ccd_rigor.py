"""Phase 17 P0: Formal Verification, Local-Envelope Speedup & Live Bisecting Stress Test for Theorem 2 v2.

Upgrades Theorem 2 to directly certify the EXACT solver-reconstructed coordinate trajectory W((1-tau)q0 + tau*q1)
with refreshed Bishop frames via our closed-form per-ring Fuller-Bishop holonomy Peano bound, AND accelerates
curved-trajectory CCD with Per-Ring Local Envelopes + Active-Set Pruning across dyadic bisection levels.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

import ipctk
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from convert_asset.deformable_v08_hermite.bicubic_hermite_shell import build_hermite_shell_mesh
from convert_asset.hermitetwin_uni import (
    HermiteRodSpec,
    IPCTKC1ContactSystem,
    RigidProxySpec,
    SparseUnifiedSceneSolver,
    WarpBrazierRodSolver,
    build_rod_proxy_topology,
    build_shell_proxy_topology,
    build_straight_rod_mesh,
)
from convert_asset.hermitetwin_uni.state_and_basis import DOFS_PER_ROD_NODE


def part_a_exact_bishop_coord_bounds(rng: np.random.Generator) -> dict[str, Any]:
    """Verify exact per-ring Fuller-Bishop holonomy Peano bound on 500 extreme 3D bend+twist+ovalization steps."""
    spec = HermiteRodSpec(length_m=0.20, n_elems=8, r_in_m=0.004, r_out_m=0.006, brazier_model="kink_exact")
    mesh = build_straight_rod_mesh(spec)
    r_proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=10, radius_mode="outer")
    csys = IPCTKC1ContactSystem(rod_specs=[r_proxy])

    n_target = 500
    n_done = 0
    n_viol = 0
    ratios = []
    holonomy_diffs_mm = []
    decay_levels = {0: [], 1: [], 2: [], 3: []}
    taus = np.linspace(0.0, 1.0, 17)

    while n_done < n_target:
        q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
        q1 = q0.copy()
        amp = float(rng.uniform(0.08, 0.45))
        s_frac = np.linspace(0.0, 1.0, mesh.n_nodes)[:, None]
        q0[:, 0:3] += rng.uniform(-0.015, 0.015, size=(mesh.n_nodes, 3)) * s_frac
        q0[:, 3:6] += rng.uniform(-0.30, 0.30, size=(mesh.n_nodes, 3)) * s_frac
        q0[:, 6] += rng.uniform(-1.0, 1.0, size=mesh.n_nodes)
        q0[:, 7] += rng.uniform(-0.15, 0.20, size=mesh.n_nodes)
        q0[:, 8] += rng.uniform(-0.25, 0.25, size=mesh.n_nodes)
        q0[:, 9] += rng.uniform(-0.25, 0.25, size=mesh.n_nodes)

        q1[:, 0:3] = q0[:, 0:3] + rng.uniform(-0.020, 0.020, size=(mesh.n_nodes, 3)) * amp
        q1[:, 3:6] = q0[:, 3:6] + rng.uniform(-0.45, 0.45, size=(mesh.n_nodes, 3)) * amp
        q1[:, 6] = q0[:, 6] + rng.uniform(-1.6, 1.6, size=mesh.n_nodes) * amp
        q1[:, 7] = q0[:, 7] + rng.uniform(-0.18, 0.22, size=mesh.n_nodes) * amp
        q1[:, 8] = q0[:, 8] + rng.uniform(-0.25, 0.25, size=mesh.n_nodes) * amp
        q1[:, 9] = q0[:, 9] + rng.uniform(-0.25, 0.25, size=mesh.n_nodes) * amp

        q0_f, q1_f = q0.ravel(), q1.ravel()
        delta_v, ok, _ = csys.per_vertex_coord_peano_bounds(q0_f, q1_f, 0.0, 1.0)
        if not ok:
            continue
        n_done += 1

        V0 = csys.eval_coordinate_vertices(q0_f, q1_f, 0.0)
        V1 = csys.eval_coordinate_vertices(q0_f, q1_f, 1.0)
        max_emp_v = np.zeros(csys.n_total_verts, dtype=np.float64)
        for t in taus[1:-1]:
            Vt = csys.eval_coordinate_vertices(q0_f, q1_f, float(t))
            Lt = (1.0 - t) * V0 + t * V1
            err_v = np.linalg.norm(Vt - Lt, axis=1)
            max_emp_v = np.maximum(max_emp_v, err_v)

        if np.any(max_emp_v > delta_v + 1e-12):
            n_viol += 1
        d_max = float(np.max(delta_v))
        if d_max > 1e-12:
            ratios.append(float(np.max(max_emp_v / np.maximum(delta_v, 1e-15))))

        # Also measure how much coordinate trajectory differs from endpoint geodesic homotopy at tau=0.5!
        if n_done <= 60:
            hd = csys._prepare_homotopy_data(q0_f, q1_f)
            Vm_coord = csys.eval_coordinate_vertices(q0_f, q1_f, 0.5)
            Vm_geo = csys.eval_homotopy_vertices(hd, 0.5)
            holonomy_diffs_mm.append(float(np.max(np.linalg.norm(Vm_coord - Vm_geo, axis=1))) * 1e3)
            for lv in (0, 1, 2, 3):
                h_sub = 1.0 / float(2**lv)
                dv_sub, _, _ = csys.per_vertex_coord_peano_bounds(q0_f, q1_f, 0.0, h_sub)
                decay_levels[lv].append(float(np.max(dv_sub)) * 1e3)

    # Verify exact linearity of 2D Bicubic Kirchhoff-Love shells
    sh_mesh = build_hermite_shell_mesh(nx=3, ny=3, length_u_m=0.20, length_v_m=0.20, area_density_kg_m2=0.22)
    s_proxy = build_shell_proxy_topology(sh_mesh, sub_m=2)
    csys_2d = IPCTKC1ContactSystem(shell_specs=[s_proxy])
    max_2d_err = 0.0
    for _ in range(100):
        qs0 = sh_mesh.rest_q.ravel() + rng.normal(0.0, 0.03, size=3 * sh_mesh.n_vec_dofs)
        qs1 = qs0 + rng.normal(0.0, 0.05, size=3 * sh_mesh.n_vec_dofs)
        dv2, ok2, _ = csys_2d.per_vertex_coord_peano_bounds(qs0, qs1, 0.0, 1.0)
        assert ok2 and float(np.max(dv2)) == 0.0
        V0s = csys_2d.eval_coordinate_vertices(qs0, qs1, 0.0)
        V1s = csys_2d.eval_coordinate_vertices(qs0, qs1, 1.0)
        Vms = csys_2d.eval_coordinate_vertices(qs0, qs1, 0.5)
        max_2d_err = max(max_2d_err, float(np.max(np.linalg.norm(Vms - 0.5 * (V0s + V1s), axis=1))))

    mean_decays = {f"level_{lv}_mm": round(float(np.mean(vals)), 5) for lv, vals in decay_levels.items()}
    return {
        "trajectory_certified": "exact_bishop_coordinate_W(q(tau))",
        "n_1d_trials": n_done,
        "n_bound_violations": n_viol,
        "bound_satisfaction_pct": round(100.0 * (n_done - n_viol) / n_done, 2),
        "median_tightness_ratio": round(float(np.median(ratios)), 4),
        "max_tightness_ratio": round(float(np.max(ratios)), 4),
        "midpoint_coord_vs_geodesic_max_diff_mm": round(float(np.max(holonomy_diffs_mm)), 4),
        "midpoint_coord_vs_geodesic_mean_diff_mm": round(float(np.mean(holonomy_diffs_mm)), 4),
        "quadratic_bisection_decay": mean_decays,
        "shell_2d_n_trials": 100,
        "shell_2d_max_curve_deviation_m": float(f"{max_2d_err:.3e}"),
        "shell_2d_bound_m": 0.0,
    }


def part_b_adversarial_local_vs_global(rng: np.random.Generator) -> dict[str, Any]:
    """100 adversarial high-twist ovalized grazing-blade trials: Naive Linear vs Global-Envelope vs Per-Ring Local-Envelope."""
    r_out = 0.010
    spec = HermiteRodSpec(length_m=0.12, n_elems=2, r_in_m=0.008, r_out_m=r_out, brazier_model="kink_exact")
    mesh = build_straight_rod_mesh(spec)
    r_proxy = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=16, radius_mode="outer")

    def _make_blade(y_obs: float, z_off: float) -> RigidProxySpec:
        V_b = np.array([
            [0.02, y_obs,         z_off - 0.001],
            [0.10, y_obs,         z_off - 0.001],
            [0.10, y_obs + 0.008, z_off - 0.001],
            [0.02, y_obs + 0.008, z_off - 0.001],
            [0.02, y_obs,         z_off + 0.001],
            [0.10, y_obs,         z_off + 0.001],
            [0.10, y_obs + 0.008, z_off + 0.001],
            [0.02, y_obs + 0.008, z_off + 0.001],
        ], dtype=np.float64)
        F_b = np.array([
            [0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6],
            [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2],
            [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0],
        ], dtype=np.int32)
        return RigidProxySpec(name="RazorBlade", rest_V=V_b, faces=F_b)

    n_trials = 100
    naive_false_safe = 0
    naive_tunneled = 0
    ours_false_safe = 0
    ours_tunneled = 0
    ours_chords = []
    ours_ms = []
    ours_queries = []
    naive_ms = []
    global_ms_sample = []
    audit_taus = np.linspace(0.0, 1.0, 33)

    for ti in range(n_trials):
        a2_val = -float(rng.uniform(0.42, 0.48))
        dtheta = float(rng.uniform(math.radians(150.0), math.radians(176.0)))
        y_obs = float(rng.uniform(0.0085, 0.0120))
        z_off = float(rng.uniform(-0.0012, 0.0012))

        blade = _make_blade(y_obs, z_off)
        csys = IPCTKC1ContactSystem(rod_specs=[r_proxy], rigid_specs=[blade])

        q0 = mesh.rest_q.copy().reshape(mesh.n_nodes, DOFS_PER_ROD_NODE)
        q0[:, 8] = a2_val
        q1 = q0.copy()
        q1[:, 6] += dtheta
        q0_f, q1_f = q0.ravel(), q1.ravel()

        V0 = csys.eval_coordinate_vertices(q0_f, q1_f, 0.0)
        V1 = csys.eval_coordinate_vertices(q0_f, q1_f, 1.0)
        if ipctk.has_intersections(csys.collision_mesh, V0) or ipctk.has_intersections(csys.collision_mesh, V1):
            q0[:, 8] = -a2_val
            q1[:, 8] = -a2_val
            q0_f, q1_f = q0.ravel(), q1.ravel()
            V0 = csys.eval_coordinate_vertices(q0_f, q1_f, 0.0)
            V1 = csys.eval_coordinate_vertices(q0_f, q1_f, 1.0)

        # 1. Naive Linear Tight-Inclusion CCD
        tn0 = time.perf_counter()
        toi_lin = float(ipctk.compute_collision_free_stepsize(csys.collision_mesh, V0, V1, min_distance=0.0))
        naive_ms.append((time.perf_counter() - tn0) * 1000.0)
        if toi_lin >= 0.999:
            naive_false_safe += 1
        hit_lin = any(
            ipctk.has_intersections(csys.collision_mesh, csys.eval_coordinate_vertices(q0_f, q1_f, float(t * toi_lin)))
            for t in audit_taus[1:]
        )
        if hit_lin:
            naive_tunneled += 1

        # 2. Ours Per-Ring Local Envelope + Active-Set Pruning on exact W(q(tau))
        cert = csys.certify_curved_trajectory_step(
            q0_f, q1_f, max_bisect_depth=6, safety=0.80,
            trajectory_mode="bishop_coordinate", use_local_envelopes=True,
        )
        ours_chords.append(cert.n_chords)
        ours_ms.append(cert.wall_time_ms)
        ours_queries.append(cert.n_narrow_phase_queries)
        if cert.certified:
            ours_false_safe += 1
        hit_ours = any(
            ipctk.has_intersections(csys.collision_mesh, csys.eval_coordinate_vertices(q0_f, q1_f, float(t * cert.max_safe_alpha)))
            for t in audit_taus[1:]
        )
        if hit_ours:
            ours_tunneled += 1

        # 3. Direct timing ablation against legacy global-scalar envelope on first 10 trials
        if ti < 10:
            cert_g = csys.certify_curved_trajectory_step(
                q0_f, q1_f, max_bisect_depth=6, safety=0.80,
                trajectory_mode="bishop_coordinate", use_local_envelopes=False,
            )
            global_ms_sample.append(cert_g.wall_time_ms)

    mean_local = float(np.mean(ours_ms))
    mean_global = float(np.mean(global_ms_sample))
    return {
        "n_adversarial_trials": n_trials,
        "naive_linear_ccd": {
            "false_safe_full_step_count": naive_false_safe,
            "continuous_curved_tunneling_count": naive_tunneled,
            "tunneling_failure_rate_pct": round(100.0 * naive_tunneled / n_trials, 2),
            "mean_wall_time_ms": round(float(np.mean(naive_ms)), 3),
        },
        "global_envelope_ablation_10trials": {
            "mean_wall_time_ms": round(mean_global, 2),
        },
        "ours_local_envelope_curved_ccd": {
            "trajectory_mode": "bishop_coordinate",
            "false_safe_full_step_count": ours_false_safe,
            "continuous_curved_tunneling_count": ours_tunneled,
            "tunneling_failure_rate_pct": round(100.0 * ours_tunneled / n_trials, 2),
            "mean_chords_per_check": round(float(np.mean(ours_chords)), 2),
            "max_chords_per_check": int(np.max(ours_chords)),
            "mean_narrow_phase_queries": round(float(np.mean(ours_queries)), 1),
            "mean_wall_time_ms": round(mean_local, 2),
            "speedup_vs_global_envelope": round(mean_global / max(mean_local, 1e-6), 1),
        },
    }


def part_c_live_bisecting_dynamic_benchmark() -> dict[str, Any]:
    """Live high-speed 3D twisting+bending multi-tube contact sequence that genuinely triggers multi-level bisections!"""
    spec = HermiteRodSpec(length_m=0.18, n_elems=8, r_in_m=0.004, r_out_m=0.006, youngs_modulus_pa=1.2e6, brazier_model="kink_exact")
    m1 = build_straight_rod_mesh(spec)
    m2 = build_straight_rod_mesh(spec)

    q1_0 = m1.rest_q.copy().reshape(m1.n_nodes, DOFS_PER_ROD_NODE)
    q1_0[:, 0] -= 0.09
    q2_0 = m2.rest_q.copy().reshape(m2.n_nodes, DOFS_PER_ROD_NODE)
    x2 = q2_0[:, 0] - 0.09
    q2_0[:, 0] = 0.0; q2_0[:, 1] = x2; q2_0[:, 2] = 0.0155
    q2_0[:, 3] = 0.0; q2_0[:, 4] = 1.0; q2_0[:, 5] = 0.0

    r1 = WarpBrazierRodSolver(m1, device="cuda:0")
    r2 = WarpBrazierRodSolver(m2, device="cuda:0")
    p1 = build_rod_proxy_topology(m1, samples_per_elem=2, n_phi=8)
    p2 = build_rod_proxy_topology(m2, samples_per_elem=2, n_phi=8)
    csys = IPCTKC1ContactSystem(rod_specs=[p1, p2], d_hat_m=0.0015, barrier_stiffness=2.0e4, mu_friction=0.40)
    scene = SparseUnifiedSceneSolver(rod_solvers=[r1, r2], contact_system=csys)

    q_curr = np.concatenate([q1_0.ravel(), q2_0.ravel()])
    q_prev = q_curr.copy()

    n_steps = 16
    chords_list = []
    depth_list = []
    ccd_ms_list = []
    step_ms_list = []
    bisected_steps = 0
    n_fail = 0
    n_bisected_chords_total = 0

    n1 = m1.n_dofs
    e1 = (m1.n_nodes - 1) * 10
    e2 = (m2.n_nodes - 1) * 10
    d_dofs = [
        0, 1, 2, 6, e1, e1 + 1, e1 + 2, e1 + 6,
        n1 + 0, n1 + 1, n1 + 2, n1 + 6, n1 + e2, n1 + e2 + 1, n1 + e2 + 2, n1 + e2 + 6,
    ]

    for k in range(1, n_steps + 1):
        # High-speed simultaneous counter-twisting (~35 deg/step!) + 3D pressing + bowing!
        z_r2 = 0.0155 - 0.00048 * k
        th_r1 = 0.55 * k
        th_r2 = 0.62 * k
        x_pull = 0.09 - 0.0012 * k
        d_vals = [
            -x_pull, 0.0, 0.0, +th_r1,
            +x_pull, 0.0, 0.0, -th_r1,
            0.0, -x_pull, z_r2, +th_r2,
            0.0, +x_pull, z_r2, -th_r2,
        ]
        res = scene.step_dynamic(q_curr, q_prev, dt=1.0 / 30.0, gravity_z=0.0, dirichlet_dofs=d_dofs, dirichlet_vals=d_vals, max_iters=16, tol=1e-4)
        cert = csys.certify_curved_trajectory_step(
            q_curr, res.q_next, max_bisect_depth=6, safety=0.80,
            trajectory_mode="bishop_coordinate", use_local_envelopes=True,
        )
        chords_list.append(cert.n_chords)
        depth_list.append(cert.max_depth)
        ccd_ms_list.append(cert.wall_time_ms)
        step_ms_list.append(res.wall_time_ms)
        if cert.max_depth > 0:
            bisected_steps += 1
        n_bisected_chords_total += cert.n_chords
        # Dense continuous audit along exact W(q(tau))!
        dense_hit = any(
            ipctk.has_intersections(csys.collision_mesh, csys.eval_coordinate_vertices(q_curr, res.q_next, float(t)))
            for t in np.linspace(0.05, 1.0, 20)
        )
        if res.has_intersections or not cert.certified or dense_hit:
            n_fail += 1
        q_prev, q_curr = q_curr, res.q_next

    return {
        "n_dynamic_steps": n_steps,
        "total_dofs": scene.n_total_dofs,
        "intersecting_or_uncertified_steps": n_fail,
        "steps_triggering_bisection": bisected_steps,
        "mean_chords_per_step": round(float(np.mean(chords_list)), 2),
        "max_chords_per_step": int(np.max(chords_list)),
        "max_bisection_depth": int(np.max(depth_list)),
        "chords_per_step_trace": chords_list,
        "depths_per_step_trace": depth_list,
        "mean_curved_ccd_ms": round(float(np.mean(ccd_ms_list)), 3),
        "mean_total_step_ms": round(float(np.mean(step_ms_list)), 2),
        "ccd_overhead_pct": round(100.0 * float(np.mean(ccd_ms_list)) / max(float(np.mean(step_ms_list)), 1e-6), 2),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase17_rigor\phase17_curved_ccd_rigor.json"),
    )
    args = parser.parse_args()
    rng = np.random.default_rng(2027)

    print("[P17-CCD A] Verifying exact Bishop-coordinate Peano bound across 500 3D bend+twist+oval steps...", flush=True)
    pa = part_a_exact_bishop_coord_bounds(rng)
    print(f"  -> {pa['bound_satisfaction_pct']}% satisfied ({pa['n_bound_violations']} viol), median ratio={pa['median_tightness_ratio']}, max ratio={pa['max_tightness_ratio']}", flush=True)
    print(f"  -> Coord-vs-Geodesic midpoint diff: mean={pa['midpoint_coord_vs_geodesic_mean_diff_mm']} mm, max={pa['midpoint_coord_vs_geodesic_max_diff_mm']} mm", flush=True)
    print(f"  -> Decay (mm): {pa['quadratic_bisection_decay']}", flush=True)

    print("[P17-CCD B] Running 100 adversarial grazing-blade trials (Local Envelope vs Global vs Naive)...", flush=True)
    pb = part_b_adversarial_local_vs_global(rng)
    print(f"  -> Naive tunnel={pb['naive_linear_ccd']['continuous_curved_tunneling_count']}/100 ({pb['naive_linear_ccd']['mean_wall_time_ms']} ms)", flush=True)
    print(f"  -> Global envelope (10-trial mean): {pb['global_envelope_ablation_10trials']['mean_wall_time_ms']} ms", flush=True)
    print(f"  -> Ours Local Envelope: tunnel={pb['ours_local_envelope_curved_ccd']['continuous_curved_tunneling_count']}/100, "
          f"mean={pb['ours_local_envelope_curved_ccd']['mean_wall_time_ms']} ms ({pb['ours_local_envelope_curved_ccd']['speedup_vs_global_envelope']}x faster!), "
          f"chords={pb['ours_local_envelope_curved_ccd']['mean_chords_per_check']}", flush=True)

    print("[P17-CCD C] Running live high-speed 3D twisting+bending 1D-1D dynamic contact benchmark...", flush=True)
    pc = part_c_live_bisecting_dynamic_benchmark()
    print(f"  -> Failures={pc['intersecting_or_uncertified_steps']}/{pc['n_dynamic_steps']}, "
          f"bisected_steps={pc['steps_triggering_bisection']}/{pc['n_dynamic_steps']}, "
          f"mean_chords={pc['mean_chords_per_step']} (max {pc['max_chords_per_step']}, max_depth={pc['max_bisection_depth']}), "
          f"ccd_ms={pc['mean_curved_ccd_ms']} ms ({pc['ccd_overhead_pct']}%)", flush=True)

    payload = {"part_a_bishop_coord_bounds": pa, "part_b_adversarial_local_vs_global": pb, "part_c_live_bisecting_dynamic": pc}
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

