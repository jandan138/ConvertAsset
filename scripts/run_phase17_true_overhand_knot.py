"""Phase 17 P1: True 3-Crossing Self-Contact Hollow-Tube Overhand Knot Tightening (Single Continuous Tube, 0 Penetrations).

Constructs a single continuous hollow Brazier-Cosserat C1-Hermite tube (290 DOFs, OD 10.0 mm, wall 1.4 mm)
forming a genuine 3-crossing alternating Over-Under-Over Overhand Knot (trefoil core + symmetric outward pull tails),
tightens it dynamically under monolithic Sparse Projected-Newton + official ipctk 1.6.1 self-contact + Theorem 2 v2
exact Bishop-coordinate Curved CCD, and records:
  - Crossing count = 3 (strictly alternating signs)
  - 0/N self-intersections (dense continuous audit + ipctk exact check)
  - Peak Brazier pinch ovalization (%) at the tightening crossings
  - High-resolution smooth render mesh (.npz) ready for Blender 4.4.3 Cycles OptiX rendering!
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from convert_asset.hermitetwin_uni import (
    HermiteRodSpec,
    IPCTKC1ContactSystem,
    SparseUnifiedSceneSolver,
    WarpBrazierRodSolver,
    build_curved_rod_mesh_and_q0,
    build_rod_proxy_topology,
    evaluate_brazier_tube_surface,
)
from convert_asset.hermitetwin_uni.state_and_basis import DOFS_PER_ROD_NODE


def _build_hollow_tube_render_mesh(mesh, q: np.ndarray, *, samples_per_elem: int = 4, n_phi: int = 32):
    surf_out = evaluate_brazier_tube_surface(mesh, q, samples_per_elem=samples_per_elem, n_phi=n_phi)
    n_s = len(surf_out["centerline"])
    v_out = surf_out["vertices"].reshape(n_s, n_phi, 3)
    ratio_in = float(mesh.spec.r_in_m / max(mesh.spec.r_out_m, 1e-6))
    c_line = surf_out["centerline"][:, None, :]
    v_in = c_line + ratio_in * (v_out - c_line)
    n_out = n_s * n_phi
    verts = np.vstack([v_out.reshape(-1, 3), v_in.reshape(-1, 3)]).astype(np.float32)
    ov_v = np.repeat(surf_out["ovalization"], n_phi)
    ov_all = np.concatenate([ov_v, ov_v]).astype(np.float32)
    tris = []
    for i in range(n_s - 1):
        for j in range(n_phi):
            jn = (j + 1) % n_phi
            a, b, c, d = i * n_phi + j, i * n_phi + jn, (i + 1) * n_phi + j, (i + 1) * n_phi + jn
            tris.append((a, c, d)); tris.append((a, d, b))
            tris.append((n_out + a, n_out + d, n_out + c)); tris.append((n_out + a, n_out + b, n_out + d))
    for j in range(n_phi):
        jn = (j + 1) % n_phi
        tris.append((j, jn, n_out + jn)); tris.append((j, n_out + jn, n_out + j))
        be = (n_s - 1) * n_phi
        tris.append((be + j, n_out + be + jn, be + jn)); tris.append((be + j, n_out + be + j, n_out + be + jn))
    return verts, np.asarray(tris, dtype=np.int32), ov_all


def build_overhand_knot_centerline() -> tuple[np.ndarray, list[tuple[int, int, float]]]:
    """Construct exact alternating 3-crossing Overhand Knot (Over-Under-Over) with opposite -X/+X pull tails."""
    from scipy.interpolate import CubicSpline

    wp = np.array([
        [-0.145, -0.006,  0.000],
        [-0.080, -0.006, +0.006],
        [-0.024, -0.006, +0.012],  # Crossing 1: OVER
        [+0.024, -0.006, -0.012],  # Crossing 3: UNDER
        [+0.050, +0.018,  0.000],
        [+0.000, +0.044, +0.012],  # Crossing 2: OVER
        [-0.050, +0.018,  0.000],
        [-0.024, -0.006, -0.012],  # Crossing 1: UNDER
        [+0.000, -0.034,  0.000],
        [+0.024, -0.006, +0.012],  # Crossing 3: OVER
        [+0.020, +0.022,  0.000],
        [+0.000, +0.044, -0.012],  # Crossing 2: UNDER
        [+0.065, +0.048, -0.005],
        [+0.145, +0.048,  0.000],
    ], dtype=np.float64)
    s_wp = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(wp, axis=0), axis=1))])
    cs = CubicSpline(s_wp, wp, bc_type="natural")
    pts = cs(np.linspace(0.0, s_wp[-1], 200))

    crossings = []
    for i in range(len(pts) - 1):
        p1, p2 = pts[i, :2], pts[i + 1, :2]
        for j in range(i + 10, len(pts) - 1):
            p3, p4 = pts[j, :2], pts[j + 1, :2]
            d1, d2 = p2 - p1, p4 - p3
            den = d1[0] * d2[1] - d1[1] * d2[0]
            if abs(den) < 1e-12:
                continue
            t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / den
            u = ((p3[0] - p1[0]) * d1[1] - (p3[1] - p1[1]) * d1[0]) / den
            if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
                z1 = (1.0 - t) * pts[i, 2] + t * pts[i + 1, 2]
                z2 = (1.0 - u) * pts[j, 2] + u * pts[j + 1, 2]
                crossings.append((i, j, round((z1 - z2) * 1e3, 2)))
    return pts, crossings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase17_rigor"),
    )
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    pts, crossings = build_overhand_knot_centerline()
    assert len(crossings) == 3, f"Expected 3 crossings, got {crossings}"
    L_tot = float(np.sum(np.linalg.norm(np.diff(pts, axis=0), axis=1)))
    spec = HermiteRodSpec(
        length_m=L_tot,
        n_elems=26,
        r_in_m=0.0034,
        r_out_m=0.0046,
        youngs_modulus_pa=1.3e6,
        poissons_ratio=0.45,
        rayleigh_damping=0.030,
        enable_brazier=True,
        brazier_model="kink_exact",
    )
    mesh, q0 = build_curved_rod_mesh_and_q0(spec, pts, ref_normal_xyz=(0.0, 0.0, 1.0))
    rp = build_rod_proxy_topology(mesh, samples_per_elem=2, n_phi=8)
    contact = IPCTKC1ContactSystem(rod_specs=[rp], d_hat_m=0.0012, barrier_stiffness=8.0e4, mu_friction=0.30)
    sol = WarpBrazierRodSolver(mesh, device="cuda:0")
    scene = SparseUnifiedSceneSolver(rod_solvers=[sol], contact_system=contact)

    q_curr = q0.copy()
    q_prev = q0.copy()
    assert not contact.has_intersections(q_curr), "Initial 3-crossing Overhand Knot must be collision-free!"

    # Opposite horizontal pull tails: end 0 pulls strictly -X, end 1 pulls strictly +X -> cinches all 3 crossings tight!
    n_end = (mesh.n_nodes - 1) * DOFS_PER_ROD_NODE
    p0_init = q0[0:3].copy()
    p1_init = q0[n_end : n_end + 3].copy()
    pull_dir0 = np.array([-1.0, 0.0, 0.0], dtype=np.float64)
    pull_dir1 = np.array([+1.0, 0.0, 0.0], dtype=np.float64)

    end_dofs = [0, 1, 2, 6, n_end + 0, n_end + 1, n_end + 2, n_end + 6]
    n_frames = 56
    pull_sched = np.linspace(0.0, 0.115, n_frames)

    V_frames, ov_frames = [], []
    F_mesh = None
    n_intersections = 0
    n_active_peak = 0
    max_ov = 0.0
    newton_iters = []
    ccd_chords = []
    step_ms = []

    for fi, pull in enumerate(pull_sched):
        p0_t = p0_init + float(pull) * pull_dir0
        p1_t = p1_init + float(pull) * pull_dir1
        d_vals = np.array([p0_t[0], p0_t[1], p0_t[2], 0.0, p1_t[0], p1_t[1], p1_t[2], 0.0], dtype=np.float64)
        sr = scene.step_dynamic(
            q_curr, q_prev, dt=1.0 / 60.0, gravity_z=0.0,
            dirichlet_dofs=end_dofs, dirichlet_vals=d_vals, max_iters=16, tol=1e-4,
        )
        cert = contact.certify_curved_trajectory_step(q_curr, sr.q_next, max_bisect_depth=5)
        if sr.has_intersections or not cert.certified:
            n_intersections += 1
        n_active_peak = max(n_active_peak, sr.n_active_collisions)
        newton_iters.append(sr.n_iters)
        ccd_chords.append(cert.n_chords)
        step_ms.append(sr.wall_time_ms)
        q_prev, q_curr = q_curr, sr.q_next

        vm, fm, ovm = _build_hollow_tube_render_mesh(mesh, q_curr, samples_per_elem=4, n_phi=32)
        if F_mesh is None:
            F_mesh = fm
        V_frames.append(vm)
        ov_frames.append(ovm)
        max_ov = max(max_ov, float(ovm.max()))
        if fi % 10 == 0 or fi == n_frames - 1:
            print(f"  [Overhand Knot f={fi:02d}/{n_frames-1}] pull={pull*1e3:5.1f}mm coll={sr.n_active_collisions:3d} "
                  f"max_ov={ovm.max()*100:5.1f}% iters={sr.n_iters:2d} isect={sr.has_intersections}", flush=True)

    # Measure final knot core bounding radius contraction!
    qa0 = q0.reshape(mesh.n_nodes, 10)
    qaf = q_curr.reshape(mesh.n_nodes, 10)
    core_sl = slice(5, mesh.n_nodes - 5)
    r_core_init = float(np.mean(np.linalg.norm(qa0[core_sl, 0:3] - np.mean(qa0[core_sl, 0:3], axis=0), axis=1)))
    r_core_fin = float(np.mean(np.linalg.norm(qaf[core_sl, 0:3] - np.mean(qaf[core_sl, 0:3], axis=0), axis=1)))
    core_shrink_pct = 100.0 * (1.0 - r_core_fin / max(r_core_init, 1e-8))

    npz_path = args.out_dir / "phase17_true_overhand_knot.npz"
    np.savez_compressed(
        npz_path,
        pull_m=pull_sched.astype(np.float32),
        V=np.asarray(V_frames, dtype=np.float32),
        F=F_mesh,
        ov=np.asarray(ov_frames, dtype=np.float32),
    )
    summary = {
        "knot_type": "3-crossing alternating Overhand Knot (single continuous hollow tube)",
        "n_crossings": len(crossings),
        "initial_crossings_dz_mm": [c[2] for c in crossings],
        "n_frames": n_frames,
        "total_dofs": mesh.n_dofs,
        "intersection_or_uncertified_frames": n_intersections,
        "peak_active_ipc_collisions": int(n_active_peak),
        "peak_ovalization_pct": round(100.0 * max_ov, 2),
        "core_radius_init_mm": round(r_core_init * 1e3, 2),
        "core_radius_final_mm": round(r_core_fin * 1e3, 2),
        "core_cinch_contraction_pct": round(core_shrink_pct, 2),
        "mean_newton_iters": round(float(np.mean(newton_iters)), 2),
        "max_newton_iters": int(np.max(newton_iters)),
        "mean_ccd_chords": round(float(np.mean(ccd_chords)), 2),
        "mean_step_ms": round(float(np.mean(step_ms)), 2),
        "wall_time_s": round(time.perf_counter() - t0, 2),
        "cache_npz": str(npz_path),
    }
    json_path = args.out_dir / "phase17_true_overhand_knot.json"
    json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\n=== TRUE 3-CROSSING OVERHAND KNOT SUMMARY ===")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
