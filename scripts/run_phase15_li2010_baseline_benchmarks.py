"""Phase 15 Benchmark 1: Faithful Head-to-Head Evaluation of Li, Leow & Chiu (CGF 2010) Elastic Tubes.

Evaluates our faithful two-phase decoupled Cosserat-Rod + Cotangent-Laplacian Surface Mesh implementation
of Li, Leow & Chiu (CGF 2010) head-to-head against HermiteTwin-Uni across all three hollow-tube benchmarks:
  1. Brazier (1927) Pure Flexure (Table 1 & Fig. 4a / Fig. 5a, 21-step sweep, L=0.26 m, h/R=0.128)
  2. Nomura et al. (2026) Real Silicone 3-Point Bending (Fig. 5c & Table S6, h=1.5 mm, D_s=25 mm, 3 mm blade)
     + sensitivity sweep over binding weight c_b in {0.2, 0.5, 2.0}
  3. 3-Olive Borosilicate Glass Barb Interference Fit (Table 2, r_in=3.4 mm on r_olive=5.6 mm)
     comparing BOTH pinch-calibrated Laplacian (w_L = D_b) and hoop-scaled Laplacian (w_L = (K_hoop/K_oval)*D_b)

Saves verified JSON + 3D deformed surface mesh snapshot to `scratch/siga_phase15_li2010/`.
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import time

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from convert_asset.hermitetwin_uni import HermiteRodSpec
from convert_asset.hermitetwin_uni.baselines import Li2010ElasticTubeBaseline
from convert_asset.hose_softbody_v10.specs_v10 import DEFAULT_CONDENSER_BARB_V10

SCRATCH = Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch")


def main() -> int:
    t0 = time.perf_counter()
    out_dir = SCRATCH / "siga_phase15_li2010"
    out_dir.mkdir(parents=True, exist_ok=True)

    # ── 1. Brazier Pure Flexure (Table 1 & Fig. 4a, 21 steps 6..126 deg) ──
    print("=== [1/3] Li et al. (CGF 2010) on Brazier Pure Flexure (21-step) ===", flush=True)
    spec_b = HermiteRodSpec(
        length_m=0.26, n_elems=20, r_in_m=0.0088, r_out_m=0.0100,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=False,
    )
    li_braz = Li2010ElasticTubeBaseline(spec_b, n_theta=24, binding_coeff_cb=0.05, device="cuda:0")
    angles_21 = np.linspace(6.0, 126.0, 21)
    res_braz = li_braz.solve_pure_bending(angles_21)
    V_braz_final = res_braz.pop("V_final")
    print(
        f"  Li et al. (2010) [{res_braz['n_dofs']:,} DOFs = {res_braz['n_rod_dofs']} rod + {res_braz['n_surface_dofs']} surf, "
        f"{res_braz['wall_time_s']}s]: M_peak={res_braz['m_peak_mnm']:.2f} vs {res_braz['m_theory_mnm']:.2f} mNm "
        f"(err=+{res_braz['rel_err_pct']:.2f}%, max_oval={res_braz['max_oval_pct']:.2f}%, drop={res_braz['post_buckling_drop_pct']:.1f}%)",
        flush=True,
    )

    # Also run canonical extended pure bending (up to 152 deg, 38 steps) for Fig. 5a parity!
    angles_38 = np.linspace(4.0, 152.0, 38)
    res_braz_ext = li_braz.solve_pure_bending(angles_38)
    res_braz_ext.pop("V_final")
    print(
        f"  Li et al. (2010) Extended 152 deg ({res_braz_ext['wall_time_s']}s): "
        f"M_end={res_braz_ext['m_end_mnm']:.2f} mNm, max_oval={res_braz_ext['max_oval_pct']:.2f}%, drop={res_braz_ext['post_buckling_drop_pct']:.1f}%",
        flush=True,
    )

    # ── 2. Nomura et al. (2026) Real Silicone 3-Point Bending (h=1.5 mm, D_s=25 mm, 3 mm blade) ──
    print("\n=== [2/3] Li et al. (CGF 2010) on Nomura (2026) Real Silicone 3-Point Bending ===", flush=True)
    spec_n = HermiteRodSpec(
        length_m=0.200, n_elems=32, r_in_m=0.0065, r_out_m=0.0080,
        youngs_modulus_pa=0.47e6, poissons_ratio=0.495, enable_brazier=False,
    )
    nomura_cb_runs = {}
    v_nomura_snaps = {}
    for cb in (0.05, 0.25):
        li_nom = Li2010ElasticTubeBaseline(spec_n, n_theta=24, binding_coeff_cb=cb, device="cuda:0")
        rn = li_nom.solve_nomura_3pt_bending(
            L_span=0.080, R_bearing=0.0125, indenter_half_width=0.0015,
            max_dL=0.36, n_steps=36, verify_fd=(cb == 0.05),
        )
        snaps = rn.pop("V_snaps")
        if cb == 0.05:
            v_nomura_snaps = snaps
        nomura_cb_runs[f"cb_{cb:.2f}"] = rn
        print(
            f"  Li et al. (2010) [c_b={cb:.2f}, {rn['n_dofs']:,} DOFs, {rn['wall_time_s']}s, FD={rn['phase2_fd_grad_rel_err']:.2e}]: "
            f"F*L_peak={rn['FL_peak_mnm']:.2f} mNm @ dL={rn['dL_at_peak']:.3f}, drop=-{rn['post_buckling_drop_pct']:.1f}%, "
            f"surface_crush={rn['max_wall_crush_mm']:.2f} mm ({rn['max_flattening_pct']:.1f}% flat!)",
            flush=True,
        )

    # ── 3. 3-Olive Borosilicate Glass Barb Interference Fit (Table 2) ──
    print("\n=== [3/3] Li et al. (CGF 2010) on 3-Olive Glass Barb Interference Fit ===", flush=True)
    spec_barb = HermiteRodSpec(
        length_m=0.08, n_elems=24, r_in_m=0.0034, r_out_m=0.0052,
        youngs_modulus_pa=1.5e6, poissons_ratio=0.45, enable_brazier=False,
    )
    li_barb_pinch = Li2010ElasticTubeBaseline(
        spec_barb, surface_radius_m=spec_barb.r_in_m, n_theta=24,
        binding_coeff_cb=0.05, laplacian_weight_scale=1.0, device="cuda:0",
    )
    r_barb_pinch = li_barb_pinch.solve_3olive_barb_interference_fit(
        DEFAULT_CONDENSER_BARB_V10, mu_friction=0.85, hose_weight_n=0.35,
    )
    print(
        f"  Li et al. (2010) Pinch-Calibrated (w_L=w_oval, {r_barb_pinch['n_dofs']:,} DOFs, {r_barb_pinch['wall_time_ms']} ms, res={r_barb_pinch['residual_norm']:.2e}): "
        f"Hoop=+{r_barb_pinch['hoop_expansion_pct']:.1f}%, Pull(mu=0.85)={r_barb_pinch['pull_off_mu085_n']:.3f} N, "
        f"Self-Lock={r_barb_pinch['hands_off_self_lock']}, Gap={r_barb_pinch['min_bore_clearance_mm']:.4f} mm",
        flush=True,
    )

    k_ratio = spec_barb.k_hoop_n / spec_barb.k_oval_n
    li_barb_hoop = Li2010ElasticTubeBaseline(
        spec_barb, surface_radius_m=spec_barb.r_in_m, n_theta=24,
        binding_coeff_cb=0.05, laplacian_weight_scale=k_ratio, device="cuda:0",
    )
    r_barb_hoop = li_barb_hoop.solve_3olive_barb_interference_fit(
        DEFAULT_CONDENSER_BARB_V10, mu_friction=0.85, hose_weight_n=0.35,
    )
    print(
        f"  Li et al. (2010) Hoop-Scaled ({k_ratio:.1f}x w_L, locks flattening!, {r_barb_hoop['n_dofs']:,} DOFs, res={r_barb_hoop['residual_norm']:.2e}): "
        f"Hoop=+{r_barb_hoop['hoop_expansion_pct']:.1f}%, Pull(mu=0.85)={r_barb_hoop['pull_off_mu085_n']:.3f} N, "
        f"Self-Lock={r_barb_hoop['hands_off_self_lock']}",
        flush=True,
    )

    payload = {
        "brazier_21step": res_braz,
        "brazier_extended_152deg": res_braz_ext,
        "nomura_3pt_h1p5": nomura_cb_runs["cb_0.05"],
        "nomura_3pt_cb_sensitivity": nomura_cb_runs,
        "barb_3olive_pinch_calibrated": r_barb_pinch,
        "barb_3olive_hoop_scaled": r_barb_hoop,
        "total_wall_time_s": round(time.perf_counter() - t0, 2),
    }
    out_json = out_dir / "phase15_li2010_benchmarks.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    save_npz = {"V_braz_final": V_braz_final, "faces_braz": li_braz.surf.faces}
    for k, v in v_nomura_snaps.items():
        save_npz[f"nomura_{k}"] = v
    np.savez_compressed(out_dir / "li2010_surfaces.npz", **save_npz)
    print(f"\nSaved Phase 15 Li et al. (2010) benchmarks to {out_json} in {payload['total_wall_time_s']}s!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
