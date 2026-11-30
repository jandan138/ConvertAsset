"""Phase 13 Experiment Upgrade 2: Expanded Coltraro (IJRR 2025) Thin-Shell Cloth Pareto Frontier.

Extends the Phase 11 multi-resolution benchmark (all 4 real fabrics: Cotton, Denim, Wool, Polyester; strictly
frozen physical parameters identified ONLY on gentle A3 slow hanging sway — ZERO test-set retuning!) by:
  1. Filling the missing high-resolution tension-field Pareto point: `Ours C^1 2x + TF` (756 DOFs, 48 bicubic
     patches, gamma_c = 0.05, sub=4 proxy tabletop pullback) on BOTH A2 +/-50-deg Twist AND A2 90-deg Half-Lay Fold!
  2. Adding a THIRD distinct unseen zero-shot tabletop contact regime across all 4 fabrics:
     `A2 full_lay_high_friction` (lowering the hanging textile all the way onto the high-friction tabletop,
     sweeping a traveling S-curve buckling wave from bottom hem to top edge), evaluated across Grinspun C^0
     (1x, 2x, 3x, 4x: 60..663 DOFs) vs. Ours C^1 (1x+TF: 240 DOFs; 2x+TF: 756 DOFs).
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
    parser.add_argument(
        "--scratch-root",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch"),
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        default=Path(r"C:\Users\Administrator\.gemini\antigravity\brain\2833f00c-81d5-45e3-842f-b50f4070bffb\scratch\siga_phase13_upgrades\phase13_coltraro_expanded_pareto.json"),
    )
    args = parser.parse_args()
    t_all = time.perf_counter()

    col_root = args.scratch_root / "siga_phase7" / "datasets" / "coltraro"
    p11_path = args.scratch_root / "siga_phase11_rigor" / "phase11_coltraro_pareto.json"
    p11 = json.loads(p11_path.read_text(encoding="utf-8"))

    fh_dir = col_root / "tracking_dataset" / "Free-hanging"
    tb_dir = col_root / "tracking_dataset" / "Tablecloth"
    fabrics = ("cotton", "denim", "wool", "polyester")

    per_fabric = json.loads(json.dumps(p11["per_fabric"]))  # deep copy existing verified Phase 11 runs
    full_lay_per_fabric: dict[str, Any] = {}

    for fab in fabrics:
        pr = per_fabric[fab]["params"]
        mem = float(pr["D_m"])
        bend = float(pr["D_b"])
        cd = float(pr["c_d"])
        rho = float(pr["rho"])

        seq_tw = load_coltraro_mocap_csv(fh_dir / f"{fab}_A2_twist_fast_hanger.csv", fabric=fab, size_tag="A2", motion_tag="twist_fast", max_frames=90)
        seq_tb_full = load_coltraro_mocap_csv(tb_dir / f"{fab}_A2_half_lay_high_friction.csv", fabric=fab, size_tag="A2", motion_tag="half_lay", max_frames=500, start_offset_s=0.0)
        s0_tb = max(0, len(seq_tb_full.grid_xyz) - 140)
        seq_tb = ColtraroMoCapSequence(
            fabric=fab, size_tag="A2", motion_tag="half_lay", fps=seq_tb_full.fps,
            grid_xyz=seq_tb_full.grid_xyz[s0_tb:], width_m=seq_tb_full.width_m, height_m=seq_tb_full.height_m,
        )
        z_tab_half = float(np.percentile(seq_tb.grid_xyz[-10:, -1, :, 2], 50))
        n_rows, n_cols = seq_tb.grid_xyz.shape[1], seq_tb.grid_xyz.shape[2]

        # 1. Missing Pareto point: Ours C^1 2x + TF (756 DOFs, gamma_c = 0.05, sub=4 proxy tabletop contact)
        sub_c1 = 2
        n_nodes = (sub_c1 * (n_cols - 1) + 1) * (sub_c1 * (n_rows - 1) + 1)
        dofs = 12 * n_nodes
        t0 = time.perf_counter()
        p_tw = _simulate_coltraro_c1_shell(
            seq_tw, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho,
            subdiv_c1=sub_c1, table_contact_sub=4, compression_scale=0.05, device="cuda:0",
        )
        tw_ms = (time.perf_counter() - t0) * 1000.0 / max(len(seq_tw.grid_xyz) - 1, 1)
        t1 = time.perf_counter()
        p_tb = _simulate_coltraro_c1_shell(
            seq_tb, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho,
            z_table=z_tab_half, subdiv_c1=sub_c1, table_contact_sub=4, compression_scale=0.05, device="cuda:0",
        )
        tb_ms = (time.perf_counter() - t1) * 1000.0 / max(len(seq_tb.grid_xyz) - 1, 1)
        per_fabric[fab]["c1"]["c1_2x_proxy_tf"] = {
            "subdiv_c1": sub_c1,
            "table_contact_sub": 4,
            "compression_scale": 0.05,
            "dofs": dofs,
            "n_patches": (sub_c1 * (n_cols - 1)) * (sub_c1 * (n_rows - 1)),
            "twist_rmse_mm": round(_free_marker_rmse_mm(p_tw, seq_tw.grid_xyz), 2),
            "fold_rmse_mm": round(_free_marker_rmse_mm(p_tb, seq_tb.grid_xyz), 2),
            "twist_ms_per_frame": round(tw_ms, 2),
            "fold_ms_per_frame": round(tb_ms, 2),
        }
        r_new = per_fabric[fab]["c1"]["c1_2x_proxy_tf"]
        print(f"  [{fab:9s} c1_2x_proxy_tf   | {dofs:3d} DOF] Twist={r_new['twist_rmse_mm']:5.2f} mm ({tw_ms:5.1f} ms/f) | Fold={r_new['fold_rmse_mm']:6.2f} mm ({tb_ms:5.1f} ms/f)", flush=True)

        # 2. NEW 3rd Unseen Zero-Shot Regime: A2 full_lay_high_friction (full cloth laydown onto tabletop!)
        seq_fl_full = load_coltraro_mocap_csv(tb_dir / f"{fab}_A2_full_lay_high_friction.csv", fabric=fab, size_tag="A2", motion_tag="full_lay", max_frames=500, start_offset_s=0.0)
        s0_fl = max(0, len(seq_fl_full.grid_xyz) - 140)
        seq_fl = ColtraroMoCapSequence(
            fabric=fab, size_tag="A2", motion_tag="full_lay", fps=seq_fl_full.fps,
            grid_xyz=seq_fl_full.grid_xyz[s0_fl:], width_m=seq_fl_full.width_m, height_m=seq_fl_full.height_m,
        )
        z_tab_full = float(np.percentile(seq_fl.grid_xyz[-10:, -1, :, 2], 50))
        fl_entry: dict[str, Any] = {"c0": {}, "c1": {}}

        for sub in (1, 2, 3, 4):
            n_v = (sub * (n_cols - 1) + 1) * (sub * (n_rows - 1) + 1)
            t_s = time.perf_counter()
            p_fl = _simulate_coltraro_c0_linear_baseline(
                seq_fl, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho,
                subdiv=sub, z_table=z_tab_full,
            )
            fl_ms = (time.perf_counter() - t_s) * 1000.0 / max(len(seq_fl.grid_xyz) - 1, 1)
            fl_entry["c0"][f"{sub}x"] = {
                "dofs": 3 * n_v,
                "n_tris": 2 * (sub * (n_cols - 1)) * (sub * (n_rows - 1)),
                "full_lay_rmse_mm": round(_free_marker_rmse_mm(p_fl, seq_fl.grid_xyz), 2),
                "full_lay_ms_per_frame": round(fl_ms, 2),
            }
            print(f"    [Full-Lay {fab:9s} C0 {sub}x | {3*n_v:3d} DOF] RMSE={fl_entry['c0'][f'{sub}x']['full_lay_rmse_mm']:6.2f} mm ({fl_ms:5.1f} ms/f)", flush=True)

        for tag, sc1, gc in (("c1_1x_proxy", 1, 1.0), ("c1_1x_proxy_tf", 1, 0.05), ("c1_2x_proxy_tf", 2, 0.05)):
            n_nd = (sc1 * (n_cols - 1) + 1) * (sc1 * (n_rows - 1) + 1)
            t_s = time.perf_counter()
            p_fl = _simulate_coltraro_c1_shell(
                seq_fl, membrane_rigidity=mem, bending_rigidity=bend, rayleigh_damping=0.05, c_drag=cd, area_density=rho,
                z_table=z_tab_full, subdiv_c1=sc1, table_contact_sub=4, compression_scale=gc, device="cuda:0",
            )
            fl_ms = (time.perf_counter() - t_s) * 1000.0 / max(len(seq_fl.grid_xyz) - 1, 1)
            fl_entry["c1"][tag] = {
                "dofs": 12 * n_nd,
                "n_patches": (sc1 * (n_cols - 1)) * (sc1 * (n_rows - 1)),
                "full_lay_rmse_mm": round(_free_marker_rmse_mm(p_fl, seq_fl.grid_xyz), 2),
                "full_lay_ms_per_frame": round(fl_ms, 2),
            }
            print(f"    [Full-Lay {fab:9s} {tag:14s} | {12*n_nd:3d} DOF] RMSE={fl_entry['c1'][tag]['full_lay_rmse_mm']:6.2f} mm ({fl_ms:5.1f} ms/f)", flush=True)

        full_lay_per_fabric[fab] = fl_entry

    # Aggregate 4-fabric means cleanly
    summary_c0 = json.loads(json.dumps(p11["mean_pareto_c0"]))
    summary_c1 = json.loads(json.dumps(p11["mean_pareto_c1"]))
    summary_c1["c1_2x_proxy_tf"] = {
        "dofs": per_fabric["cotton"]["c1"]["c1_2x_proxy_tf"]["dofs"],
        "n_patches": per_fabric["cotton"]["c1"]["c1_2x_proxy_tf"]["n_patches"],
        "mean_twist_rmse_mm": round(float(np.mean([per_fabric[f]["c1"]["c1_2x_proxy_tf"]["twist_rmse_mm"] for f in fabrics])), 2),
        "mean_fold_rmse_mm": round(float(np.mean([per_fabric[f]["c1"]["c1_2x_proxy_tf"]["fold_rmse_mm"] for f in fabrics])), 2),
        "mean_twist_ms_per_frame": round(float(np.mean([per_fabric[f]["c1"]["c1_2x_proxy_tf"]["twist_ms_per_frame"] for f in fabrics])), 2),
        "mean_fold_ms_per_frame": round(float(np.mean([per_fabric[f]["c1"]["c1_2x_proxy_tf"]["fold_ms_per_frame"] for f in fabrics])), 2),
    }

    mean_full_lay_c0 = {}
    for sub in (1, 2, 3, 4):
        k = f"{sub}x"
        mean_full_lay_c0[k] = {
            "dofs": full_lay_per_fabric["cotton"]["c0"][k]["dofs"],
            "n_tris": full_lay_per_fabric["cotton"]["c0"][k]["n_tris"],
            "mean_full_lay_rmse_mm": round(float(np.mean([full_lay_per_fabric[f]["c0"][k]["full_lay_rmse_mm"] for f in fabrics])), 2),
            "mean_full_lay_ms_per_frame": round(float(np.mean([full_lay_per_fabric[f]["c0"][k]["full_lay_ms_per_frame"] for f in fabrics])), 2),
        }
    mean_full_lay_c1 = {}
    for tag in ("c1_1x_proxy", "c1_1x_proxy_tf", "c1_2x_proxy_tf"):
        mean_full_lay_c1[tag] = {
            "dofs": full_lay_per_fabric["cotton"]["c1"][tag]["dofs"],
            "n_patches": full_lay_per_fabric["cotton"]["c1"][tag]["n_patches"],
            "mean_full_lay_rmse_mm": round(float(np.mean([full_lay_per_fabric[f]["c1"][tag]["full_lay_rmse_mm"] for f in fabrics])), 2),
            "mean_full_lay_ms_per_frame": round(float(np.mean([full_lay_per_fabric[f]["c1"][tag]["full_lay_ms_per_frame"] for f in fabrics])), 2),
        }

    payload = {
        "per_fabric": per_fabric,
        "mean_pareto_c0": summary_c0,
        "mean_pareto_c1": summary_c1,
        "full_lay_per_fabric": full_lay_per_fabric,
        "mean_full_lay_c0": mean_full_lay_c0,
        "mean_full_lay_c1": mean_full_lay_c1,
        "total_wall_time_s": round(time.perf_counter() - t_all, 2),
    }
    args.out_json.parent.mkdir(parents=True, exist_ok=True)
    args.out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("\n=== PHASE 13 COLTRARO EXPANDED PARETO SUMMARY ===")
    print("C1 2x+TF:", json.dumps(summary_c1["c1_2x_proxy_tf"], indent=2))
    print("Full-Lay C0:", json.dumps(mean_full_lay_c0, indent=2))
    print("Full-Lay C1:", json.dumps(mean_full_lay_c1, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

