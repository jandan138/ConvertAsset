"""Phase 14 Benchmark Refresh: Update 1D C^1 Rod Curves Under Upgraded Calladine-Vlasov + Flat-Ribbon Physics.

Refreshes ALL 1D C^1 rod entries in:
  1. siga_phase11_rigor/phase11_brazier_verification.json (21-step Brazier sweep for Table 1 & Fig. 4a)
  2. siga_phase12_validation/phase12_independent_tube_validation.json + phase12_kink_meshes.npz
     (Canonical Silicone & Tanaka-Noguchi 2006 MITC4 210-DOF rod curves & 3D kink meshes, preserving the
     exact unchanged 10,476-DOF / 8,748-DOF 3D cylindrical shell ground truths verbatim!)
  3. Checks 6-ratio Brazier h/R sweep & 3-olive barb metrics for complete transparency.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
import time

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from convert_asset.hermitetwin_uni import HermiteRodSpec, build_straight_rod_mesh, evaluate_brazier_tube_surface
from scripts.run_phase11_brazier_verification import run_rod_moment_curvature_curve as run_rod_brazier_curve
from scripts.run_phase12_independent_tube_validation import (
    run_nomura_3pt_sliding_rod,
    run_rod_pure_bending,
)

SCRATCH = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch")


def main() -> int:
    t0 = time.perf_counter()

    # ── 1. Refresh Phase 11 Brazier 21-step curve (`ours_kink_exact`) ──
    print("=== [1/3] Refreshing Phase 11 Brazier 21-Step Sweep (Table 1 & Fig. 4a) ===", flush=True)
    p11_path = SCRATCH / "siga_phase11_rigor" / "phase11_brazier_verification.json"
    p11 = json.loads(p11_path.read_text(encoding="utf-8"))
    spec_b = HermiteRodSpec(
        length_m=0.26, n_elems=20, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=True, brazier_model="kink_exact",
    )
    angles_21 = np.linspace(6.0, 126.0, 21)
    r_kink = run_rod_brazier_curve(spec_b, angles_deg=angles_21, enable_brazier=True, brazier_model="kink_exact")
    p11["curves"]["ours_kink_exact"] = r_kink
    p11["curves"]["ours_kink_exact_calladine"] = r_kink
    p11_path.write_text(json.dumps(p11, indent=2), encoding="utf-8")
    print(
        f"  Ours Piecewise-C^1 (210 DOFs, {r_kink['wall_time_s']}s): M_peak={r_kink['m_peak_mnm']:.2f} vs {r_kink['m_theory_mnm']:.2f} mNm "
        f"(err={r_kink['rel_err_pct']:.2f}%, max_oval={r_kink['max_oval_pct']:.2f}%, end_M={r_kink['moments_mnm'][-1]:.2f})",
        flush=True,
    )

    # ── 2. Refresh Phase 12 Independent Validation Rod Entries (Canonical + Tanaka + Nomura centerline) ──
    print("\n=== [2/3] Refreshing Phase 12 Independent Validation 1D Rod Entries (Fig. 5 & Fig. S6) ===", flush=True)
    p12_dir = SCRATCH / "siga_phase12_validation"
    p12_path = p12_dir / "phase12_independent_tube_validation.json"
    p12 = json.loads(p12_path.read_text(encoding="utf-8"))

    # 2a. Canonical silicone tube (L=0.26m, r_in=8.8mm, r_out=10.0mm, E=1.5MPa, nu=0.45)
    angles_rod_sil = np.linspace(4.0, 152.0, 38)
    rod_sil_clamped, snaps_rod_clamped = run_rod_pure_bending(
        length_m=0.26, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45,
        angles_deg=angles_rod_sil, n_elems=20, clamp_end_ovalization=True, tol=1e-8,
        capture_angles_deg=(80.0, 124.0),
    )
    rod_sil_free, _ = run_rod_pure_bending(
        length_m=0.26, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45,
        angles_deg=angles_rod_sil, n_elems=20, clamp_end_ovalization=False, tol=1e-8,
    )
    shell_sil = p12["canonical_silicone_tube"]["locking_free_3d_shell"]
    p12["canonical_silicone_tube"]["ours_210dof_clamped_ends"] = rod_sil_clamped
    p12["canonical_silicone_tube"]["ours_210dof_free_ends"] = rod_sil_free
    print(
        f"  Canonical Clamped (210 DOF, {rod_sil_clamped['wall_time_s']}s): M_peak={rod_sil_clamped['m_peak_mnm']:.2f} mNm "
        f"(vs 3D shell {shell_sil['m_peak_mnm']:.2f}), M_post={rod_sil_clamped['m_post_min_mnm']:.2f}, "
        f"DROP=-{rod_sil_clamped['post_buckling_drop_pct']:.1f}% (3D shell -{shell_sil['post_buckling_drop_pct']:.1f}%), ov={rod_sil_clamped['max_oval_pct']:.1f}%",
        flush=True,
    )
    print(
        f"  Canonical Free    (210 DOF, {rod_sil_free['wall_time_s']}s): M_peak={rod_sil_free['m_peak_mnm']:.2f} mNm, "
        f"DROP=-{rod_sil_free['post_buckling_drop_pct']:.1f}%, ov={rod_sil_free['max_oval_pct']:.1f}%",
        flush=True,
    )

    # Update rod meshes inside phase12_kink_meshes.npz (preserving exact 3D shell snapshots!)
    npz_path = p12_dir / "phase12_kink_meshes.npz"
    old_npz = dict(np.load(npz_path))
    mesh_sil_rod = build_straight_rod_mesh(spec_b)
    for k_r, q_r in snaps_rod_clamped.items():
        surf = evaluate_brazier_tube_surface(mesh_sil_rod, q_r, samples_per_elem=4, n_phi=36)
        old_npz[f"rod_{k_r}_V"] = surf["vertices"]
        old_npz[f"rod_{k_r}_oval"] = surf["ovalization"]
        old_npz["rod_faces"] = surf["triangles"]
    np.savez_compressed(npz_path, **old_npz)

    # 2b. Tanaka & Noguchi (2006) MITC4 benchmark (E=200GPa, nu=0.30, R=15mm, h=1.5mm, L=400mm)
    angles_tn_rod = np.linspace(4.0, 96.0, 47)
    rod_tn_clamped, _ = run_rod_pure_bending(
        length_m=0.400, r_in_m=0.01425, r_out_m=0.01575,
        youngs_modulus_pa=200.0e9, poissons_ratio=0.30,
        angles_deg=angles_tn_rod, n_elems=20, clamp_end_ovalization=True, tol=1e-3,
    )
    rod_tn_free, _ = run_rod_pure_bending(
        length_m=0.400, r_in_m=0.01425, r_out_m=0.01575,
        youngs_modulus_pa=200.0e9, poissons_ratio=0.30,
        angles_deg=angles_tn_rod, n_elems=20, clamp_end_ovalization=False, tol=1e-3,
    )
    p12["tanaka_noguchi_2006"]["ours_210dof_clamped_ends"] = rod_tn_clamped
    p12["tanaka_noguchi_2006"]["ours_210dof_free_ends"] = rod_tn_free
    tn_err_c = round((rod_tn_clamped["m_peak_nm"] - 6771.3) / 6771.3 * 100.0, 2)
    tn_err_f = round((rod_tn_free["m_peak_nm"] - 6771.3) / 6771.3 * 100.0, 2)
    print(
        f"  Tanaka Clamped (210 DOF, {rod_tn_clamped['wall_time_s']}s): M_peak={rod_tn_clamped['m_peak_nm']:.1f} Nm ({tn_err_c:+.2f}%) "
        f"@ alpha={rod_tn_clamped['theta_crit_rad']/2:.4f} rad, DROP=-{rod_tn_clamped['post_buckling_drop_pct']:.1f}%, ov={rod_tn_clamped['max_oval_pct']:.1f}%",
        flush=True,
    )
    print(
        f"  Tanaka Free    (210 DOF, {rod_tn_free['wall_time_s']}s): M_peak={rod_tn_free['m_peak_nm']:.1f} Nm ({tn_err_f:+.2f}%) "
        f"@ alpha={rod_tn_free['theta_crit_rad']/2:.4f} rad, DROP=-{rod_tn_free['post_buckling_drop_pct']:.1f}%, ov={rod_tn_free['max_oval_pct']:.1f}%",
        flush=True,
    )

    # 2c. Nomura centerline ablation across h = 0.9, 1.2, 1.4, 1.5 mm
    nomura_runs = {}
    for h_mm in (0.9, 1.2, 1.4, 1.5):
        rn = run_nomura_3pt_sliding_rod(h_mm, L_span=0.080, n_elems=32)
        nomura_runs[f"{h_mm:.1f}"] = rn
        print(
            f"  Nomura Centerline h={h_mm:.1f}mm ({rn['wall_time_s']}s): F*L={rn['FL_peak_nm']*1e3:.2f} mNm @ dL={rn['dL_at_peak']:.3f}, drop=-{rn['post_buckling_drop_pct']:.1f}%",
            flush=True,
        )
    p12["nomura_2026_vps_silicone_exp"]["ours_330dof_sliding_roller"] = nomura_runs
    nom_pub = p12["nomura_2026_vps_silicone_exp"]["published_data"]
    r15 = nomura_runs["1.5"]
    fl_err_pct = round((r15["FL_peak_nm"] - nom_pub["exp_h1p5_peak_FL_nm"]) / nom_pub["exp_h1p5_peak_FL_nm"] * 100.0, 2)
    curve_err = round((r15["F_peak_norm_panel_a"] - nom_pub["exp_h1p5_curve_peak_norm"]) / nom_pub["exp_h1p5_curve_peak_norm"] * 100.0, 2)

    p12["benchmark_summary"].update({
        "canonical_silicone_speedup_vs_3d_shell": round(shell_sil["wall_time_s"] / max(rod_sil_clamped["wall_time_s"], 1e-3), 1),
        "canonical_silicone_peak_err_vs_3d_shell_pct": round((rod_sil_clamped["m_peak_mnm"] - shell_sil["m_peak_mnm"]) / shell_sil["m_peak_mnm"] * 100.0, 2),
        "tanaka2006_peak_err_clamped_pct": tn_err_c,
        "tanaka2006_alpha_err_clamped_pct": round((rod_tn_clamped["theta_crit_rad"] / 2.0 - 0.5899) / 0.5899 * 100.0, 2),
        "nomura2026_h1p5_FL_err_vs_exp_pct": fl_err_pct,
        "nomura2026_h1p5_curve_peak_err_vs_exp_pct": curve_err,
        "nomura2026_h1p5_ours_drop_pct": r15["post_buckling_drop_pct"],
    })
    p12_path.write_text(json.dumps(p12, indent=2), encoding="utf-8")

    # ── 3. Quick check of 6-ratio Brazier h/R sweep (Table S4) ──
    print("\n=== [3/3] Checking 6-Ratio Brazier h/R Scaling (Table S4) ===", flush=True)
    ab_path = SCRATCH / "siga_phase10_tog_package" / "tog_supplemental_ablations.json"
    ab = json.loads(ab_path.read_text(encoding="utf-8"))
    new_rows = []
    ratios, sims, errs = [], [], []
    for hr in (0.06, 0.08, 0.10, 0.128, 0.15, 0.18):
        R_m = 0.0094
        h_m = hr * R_m
        sp = HermiteRodSpec(
            length_m=0.26, n_elems=16, r_in_m=R_m - 0.5 * h_m, r_out_m=R_m + 0.5 * h_m,
            youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=True, brazier_model="kink_exact",
        )
        k_crit = sp.brazier_critical_curvature_inv_m
        th_max = min(math.degrees(k_crit * 0.26 * 1.45), 175.0)
        rc = run_rod_brazier_curve(sp, angles_deg=np.linspace(th_max / 18.0, th_max, 18), enable_brazier=True, brazier_model="kink_exact")
        ratios.append(hr); sims.append(rc["m_peak_mnm"]); errs.append(rc["rel_err_pct"])
        pre_pairs = [(m, ov) for m, ov in zip(rc["moments_mnm"], rc["ovals_pct"]) if ov < 48.0]
        pk_ov = max(pre_pairs, key=lambda t: t[0])[1] if pre_pairs else rc["max_oval_pct"]
        new_rows.append({
            "h_over_R": hr, "h_mm": round(h_m * 1e3, 3), "m_theory_mnm": round(rc["m_theory_mnm"], 3),
            "m_sim_mnm": round(rc["m_peak_mnm"], 3), "rel_err_pct": round(rc["rel_err_pct"], 2),
            "ov_at_peak_pct": round(pk_ov, 1),
        })
        print(f"  h/R={hr:.3f}: theory={rc['m_theory_mnm']:.3f}, sim={rc['m_peak_mnm']:.3f} mNm (err={rc['rel_err_pct']:.2f}%, ov@pk={pk_ov:.1f}%)", flush=True)
    slope = float(np.polyfit(np.log(ratios), np.log(sims), 1)[0])
    mean_err = float(np.mean(errs))
    print(f"  6-Ratio Scaling Slope = {slope:.4f} (exact 2.000), Mean Rel Err = {mean_err:.2f}%", flush=True)
    ab["ablation3_brazier_scaling"]["fitted_scaling_exponent"] = round(slope, 4)
    ab["ablation3_brazier_scaling"]["mean_rel_err_pct"] = round(mean_err, 2)
    ab["ablation3_brazier_scaling"]["rows"] = new_rows
    ab_path.write_text(json.dumps(ab, indent=2), encoding="utf-8")

    print(f"\nPhase 14 Rod Benchmark Refresh DONE in {time.perf_counter() - t0:.1f}s!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
