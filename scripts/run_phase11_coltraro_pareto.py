"""Phase 11 Pillar 3: Complete Multi-Resolution Coltraro (IJRR 2025) Pareto Frontier & C1 Proxy-Surface Tabletop Contact Study.

Evaluates ALL 4 real fabrics (Cotton, Denim, Wool, Polyester) across ALL high-curvature zero-shot regimes
(±50° 3D Bilateral Twist + 90° Tabletop Fold) using strictly frozen physical parameters identified on gentle A3 slow sway:
  1. Full-Hessian Grinspun (2003) C0 Discrete Shells at 4 resolutions: 1x (60 DOF), 2x (189 DOF), 3x (390 DOF), 4x (663 DOF)
  2. Ours C1 Bicubic Kirchhoff-Love Shell:
     - 1x (240 DOF) with nodal-only tabletop contact (ablation showing why coarse nodal contact under-supported the crease!)
     - 1x (240 DOF) with exact C1 proxy-surface tabletop contact pullback (sub=4, g = W^T f, H = W^T K W)
     - 1x (240 DOF) with C1 proxy contact + Pipkin-Steigmann tension-field (gamma_c = 0.05)
     - 2x (756 DOF) with exact C1 proxy-surface tabletop contact pullback (sub=4)
  Records EXACT 3D Free-Marker RMSE (mm), Total DOFs, and Wall-Clock Solve Time (ms/frame) for the full Pareto frontier!
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from convert_asset.hermitetwin_uni.real_benchmarks.coltraro_cloth_benchmark import (
    ColtraroMoCapSequence,
    _free_marker_rmse_mm,
    _simulate_coltraro_c0_linear_baseline,
    _simulate_coltraro_c1_shell,
    load_coltraro_mocap_csv,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    args = parser.parse_args()

    col_root = args.scratch_root / "siga_phase7" / "datasets" / "coltraro"
    t3_json = args.scratch_root / "siga_phase7" / "siga_p7_real_world_table3.json"
    t3 = json.loads(t3_json.read_text(encoding="utf-8"))
    # Use the EXACT frozen identified parameters from Table 3 (strictly zero test-set retuning!)
    param_map = {r["fabric"]: r for r in t3["coltraro_ijrr2025"]}
    densities = {"cotton": 0.19, "denim": 0.36, "wool": 0.28, "polyester": 0.14}

    fh_dir = col_root / "tracking_dataset" / "Free-hanging"
    tb_dir = col_root / "tracking_dataset" / "Tablecloth"
    fabrics = ("cotton", "denim", "wool", "polyester")

    # Configurations to sweep cleanly on A2 (4 rows x 5 cols -> base 4x3 quads)
    c0_subs = (1, 2, 3, 4)
    c1_configs = [
        ("c1_1x_nodal_only",   1, 0, 1.0),    # Ablation: old nodal-only tabletop contact (sub=0 falls back to coarse nodes)
        ("c1_1x_proxy",        1, 4, 1.0),    # Ours C1 1x (240 DOFs) with exact W^T K W proxy-surface contact!
        ("c1_1x_proxy_tf",     1, 4, 0.05),   # Ours C1 1x (240 DOFs) + Pipkin-Steigmann tension-field
        ("c1_2x_proxy",        2, 4, 1.0),    # Ours C1 2x (756 DOFs) with exact W^T K W proxy-surface contact!
    ]

    per_fabric: dict[str, Any] = {}
    for fab in fabrics:
        pr = param_map[fab]
        mem = float(pr["identified_membrane_rigidity_nm"])
        bend = float(pr["identified_bending_rigidity_nm"])
        cd = float(pr["identified_damping"])
        rho = densities[fab]

        seq_tw = load_coltraro_mocap_csv(fh_dir / f"{fab}_A2_twist_fast_hanger.csv", fabric=fab, size_tag="A2", motion_tag="twist_fast", max_frames=90)
        seq_tb_full = load_coltraro_mocap_csv(tb_dir / f"{fab}_A2_half_lay_high_friction.csv", fabric=fab, size_tag="A2", motion_tag="half_lay", max_frames=500, start_offset_s=0.0)
        s0_tb = max(0, len(seq_tb_full.grid_xyz) - 140)
        seq_tb = ColtraroMoCapSequence(
            fabric=fab, size_tag="A2", motion_tag="half_lay", fps=seq_tb_full.fps,
            grid_xyz=seq_tb_full.grid_xyz[s0_tb:], width_m=seq_tb_full.width_m, height_m=seq_tb_full.height_m,
        )
        z_tab = float(np.percentile(seq_tb.grid_xyz[-10:, -1, :, 2], 50))
        n_rows, n_cols = seq_tb.grid_xyz.shape[1], seq_tb.grid_xyz.shape[2]

        f_entry: dict[str, Any] = {"params": {"D_m": mem, "D_b": bend, "c_d": cd, "rho": rho}, "c0": {}, "c1": {}}

        for sub in c0_subs:
            n_v = (sub * (n_cols - 1) + 1) * (sub * (n_rows - 1) + 1)
            dofs = 3 * n_v
            t0 = time.perf_counter()
            p_tw = _simulate_coltraro_c0_linear_baseline(seq_tw, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho, subdiv=sub)
            tw_ms = (time.perf_counter() - t0) * 1000.0 / max(len(seq_tw.grid_xyz) - 1, 1)
            t1 = time.perf_counter()
            p_tb = _simulate_coltraro_c0_linear_baseline(seq_tb, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho, subdiv=sub, z_table=z_tab)
            tb_ms = (time.perf_counter() - t1) * 1000.0 / max(len(seq_tb.grid_xyz) - 1, 1)
            f_entry["c0"][f"{sub}x"] = {
                "subdiv": sub,
                "dofs": dofs,
                "n_tris": 2 * (sub * (n_cols - 1)) * (sub * (n_rows - 1)),
                "twist_rmse_mm": round(_free_marker_rmse_mm(p_tw, seq_tw.grid_xyz), 2),
                "fold_rmse_mm": round(_free_marker_rmse_mm(p_tb, seq_tb.grid_xyz), 2),
                "twist_ms_per_frame": round(tw_ms, 2),
                "fold_ms_per_frame": round(tb_ms, 2),
            }
            print(f"  [{fab:9s} C0 {sub}x | {dofs:3d} DOF] Twist={f_entry['c0'][f'{sub}x']['twist_rmse_mm']:5.2f} mm ({tw_ms:5.1f} ms/f) | Fold={f_entry['c0'][f'{sub}x']['fold_rmse_mm']:6.2f} mm ({tb_ms:5.1f} ms/f)", flush=True)

        for tag, sub_c1, tab_sub, gc in c1_configs:
            n_nodes = (sub_c1 * (n_cols - 1) + 1) * (sub_c1 * (n_rows - 1) + 1)
            dofs = 12 * n_nodes
            t0 = time.perf_counter()
            p_tw = _simulate_coltraro_c1_shell(
                seq_tw, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho,
                subdiv_c1=sub_c1, table_contact_sub=max(1, tab_sub), compression_scale=gc, device="cuda:0",
            )
            tw_ms = (time.perf_counter() - t0) * 1000.0 / max(len(seq_tw.grid_xyz) - 1, 1)
            t1 = time.perf_counter()
            p_tb = _simulate_coltraro_c1_shell(
                seq_tb, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho,
                z_table=z_tab, subdiv_c1=sub_c1, table_contact_sub=tab_sub, compression_scale=gc, device="cuda:0",
            )
            tb_ms = (time.perf_counter() - t1) * 1000.0 / max(len(seq_tb.grid_xyz) - 1, 1)
            f_entry["c1"][tag] = {
                "subdiv_c1": sub_c1,
                "table_contact_sub": tab_sub,
                "compression_scale": gc,
                "dofs": dofs,
                "n_patches": (sub_c1 * (n_cols - 1)) * (sub_c1 * (n_rows - 1)),
                "twist_rmse_mm": round(_free_marker_rmse_mm(p_tw, seq_tw.grid_xyz), 2),
                "fold_rmse_mm": round(_free_marker_rmse_mm(p_tb, seq_tb.grid_xyz), 2),
                "twist_ms_per_frame": round(tw_ms, 2),
                "fold_ms_per_frame": round(tb_ms, 2),
            }
            print(f"  [{fab:9s} {tag:16s} | {dofs:3d} DOF] Twist={f_entry['c1'][tag]['twist_rmse_mm']:5.2f} mm ({tw_ms:5.1f} ms/f) | Fold={f_entry['c1'][tag]['fold_rmse_mm']:6.2f} mm ({tb_ms:5.1f} ms/f)", flush=True)

        per_fabric[fab] = f_entry

    # Compute 4-fabric Pareto means cleanly
    summary_c0 = {}
    for sub in c0_subs:
        k = f"{sub}x"
        summary_c0[k] = {
            "dofs": per_fabric["cotton"]["c0"][k]["dofs"],
            "n_tris": per_fabric["cotton"]["c0"][k]["n_tris"],
            "mean_twist_rmse_mm": round(float(np.mean([per_fabric[f]["c0"][k]["twist_rmse_mm"] for f in fabrics])), 2),
            "mean_fold_rmse_mm": round(float(np.mean([per_fabric[f]["c0"][k]["fold_rmse_mm"] for f in fabrics])), 2),
            "mean_twist_ms_per_frame": round(float(np.mean([per_fabric[f]["c0"][k]["twist_ms_per_frame"] for f in fabrics])), 2),
            "mean_fold_ms_per_frame": round(float(np.mean([per_fabric[f]["c0"][k]["fold_ms_per_frame"] for f in fabrics])), 2),
        }
    summary_c1 = {}
    for tag, _, _, _ in c1_configs:
        summary_c1[tag] = {
            "dofs": per_fabric["cotton"]["c1"][tag]["dofs"],
            "n_patches": per_fabric["cotton"]["c1"][tag]["n_patches"],
            "mean_twist_rmse_mm": round(float(np.mean([per_fabric[f]["c1"][tag]["twist_rmse_mm"] for f in fabrics])), 2),
            "mean_fold_rmse_mm": round(float(np.mean([per_fabric[f]["c1"][tag]["fold_rmse_mm"] for f in fabrics])), 2),
            "mean_twist_ms_per_frame": round(float(np.mean([per_fabric[f]["c1"][tag]["twist_ms_per_frame"] for f in fabrics])), 2),
            "mean_fold_ms_per_frame": round(float(np.mean([per_fabric[f]["c1"][tag]["fold_ms_per_frame"] for f in fabrics])), 2),
        }

    payload = {"per_fabric": per_fabric, "mean_pareto_c0": summary_c0, "mean_pareto_c1": summary_c1}
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("\n=== COLTRARO 4-FABRIC MEAN PARETO SUMMARY ===", flush=True)
    print("C0:", json.dumps(summary_c0, indent=2), flush=True)
    print("C1:", json.dumps(summary_c1, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

