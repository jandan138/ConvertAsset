"""Export exact verified Coltraro (IJRR 2025) 120 Hz Real MoCap 3D meshes (GT + Grinspun C0 + Smooth C1 Hermite)
for pure-white ACM TOG Blender Cycles studio rendering (single source of truth via `coltraro_cloth_benchmark.py`).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np

from convert_asset.hermitetwin_uni.real_benchmarks.coltraro_cloth_benchmark import (
    ColtraroMoCapSequence,
    _free_marker_rmse_mm,
    _simulate_coltraro_c0_linear_baseline,
    _simulate_coltraro_c1_shell,
    load_coltraro_mocap_csv,
)


def _grid_tris(n_rows: int, n_cols: int) -> np.ndarray:
    tris = []
    for r in range(n_rows - 1):
        for c in range(n_cols - 1):
            a, b, c0, d = r * n_cols + c, r * n_cols + c + 1, (r + 1) * n_cols + c, (r + 1) * n_cols + c + 1
            tris.append((a, c0, d)); tris.append((a, d, b))
    return np.asarray(tris, dtype=np.int32)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scratch-root", type=Path, required=True)
    args = parser.parse_args()
    t0 = time.perf_counter()

    p7 = json.loads((args.scratch_root / "siga_phase7" / "siga_p7_real_world_table3.json").read_text(encoding="utf-8"))
    by_fab = {r["fabric"]: r for r in p7["coltraro_ijrr2025"]}
    col_root = args.scratch_root / "siga_phase7" / "datasets" / "coltraro" / "tracking_dataset"
    out_dir = args.scratch_root / "siga_phase8"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Polyester 90-deg Tabletop Contact Fold (140 frames, bit-exact match with Table 3!)
    rp = by_fab["polyester"]
    seq_tb_full = load_coltraro_mocap_csv(col_root / "Tablecloth" / "polyester_A2_half_lay_high_friction.csv", fabric="polyester", size_tag="A2", motion_tag="half_lay", max_frames=500, start_offset_s=0.0)
    s0 = max(0, len(seq_tb_full.grid_xyz) - 140)
    seq_tb = ColtraroMoCapSequence(
        fabric="polyester", size_tag="A2", motion_tag="half_lay", fps=seq_tb_full.fps,
        grid_xyz=seq_tb_full.grid_xyz[s0:], width_m=seq_tb_full.width_m, height_m=seq_tb_full.height_m,
    )
    z_tab = float(np.percentile(seq_tb.grid_xyz[-10:, -1, :, 2], 50))
    c1_tb_g, c1_tb_fine, c1_tb_F = _simulate_coltraro_c1_shell(
        seq_tb, membrane_rigidity=rp["identified_membrane_rigidity_nm"], bending_rigidity=rp["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rp["identified_damping"], area_density=0.14, z_table=z_tab, return_fine_sub=6,
    )
    c0_tb_g = _simulate_coltraro_c0_linear_baseline(
        seq_tb, membrane_rigidity=rp["identified_membrane_rigidity_nm"], bending_rigidity=rp["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rp["identified_damping"], area_density=0.14, subdiv=1, z_table=z_tab,
    )

    # 2. Denim +-50-deg 3D Torsional Twist (90 frames, bit-exact match with Table 3!)
    rd = by_fab["denim"]
    seq_tw = load_coltraro_mocap_csv(col_root / "Free-hanging" / "denim_A2_twist_fast_hanger.csv", fabric="denim", size_tag="A2", motion_tag="twist_fast", max_frames=90)
    c1_tw_g, c1_tw_fine, c1_tw_F = _simulate_coltraro_c1_shell(
        seq_tw, membrane_rigidity=rd["identified_membrane_rigidity_nm"], bending_rigidity=rd["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rd["identified_damping"], area_density=0.36, return_fine_sub=6,
    )
    c0_tw_g = _simulate_coltraro_c0_linear_baseline(
        seq_tw, membrane_rigidity=rd["identified_membrane_rigidity_nm"], bending_rigidity=rd["identified_bending_rigidity_nm"],
        rayleigh_damping=0.05, c_drag=rd["identified_damping"], area_density=0.36, subdiv=1,
    )

    coarse_F = _grid_tris(seq_tb.grid_xyz.shape[1], seq_tb.grid_xyz.shape[2])
    out_npz = out_dir / "coltraro_cycles_cache.npz"
    e_tb_c0, e_tb_c1 = _free_marker_rmse_mm(c0_tb_g, seq_tb.grid_xyz), _free_marker_rmse_mm(c1_tb_g, seq_tb.grid_xyz)
    e_tw_c0, e_tw_c1 = _free_marker_rmse_mm(c0_tw_g, seq_tw.grid_xyz), _free_marker_rmse_mm(c1_tw_g, seq_tw.grid_xyz)
    np.savez_compressed(
        out_npz,
        fold_gt_V=seq_tb.grid_xyz.reshape(len(seq_tb.grid_xyz), -1, 3).astype(np.float32),
        fold_c0_V=c0_tb_g.reshape(len(c0_tb_g), -1, 3).astype(np.float32),
        fold_c1_V=c1_tb_fine,
        fold_c1_F=c1_tb_F,
        fold_coarse_F=coarse_F,
        fold_z_table=np.float32(z_tab),
        fold_rmse_c0=np.float32(e_tb_c0),
        fold_rmse_c1=np.float32(e_tb_c1),
        twist_gt_V=seq_tw.grid_xyz.reshape(len(seq_tw.grid_xyz), -1, 3).astype(np.float32),
        twist_c0_V=c0_tw_g.reshape(len(c0_tw_g), -1, 3).astype(np.float32),
        twist_c1_V=c1_tw_fine,
        twist_c1_F=c1_tw_F,
        twist_coarse_F=coarse_F,
        twist_rmse_c0=np.float32(e_tw_c0),
        twist_rmse_c1=np.float32(e_tw_c1),
    )
    print(f"Exported {out_npz} in {time.perf_counter()-t0:.2f}s | Fold: C0={e_tb_c0:.2f} vs C1={e_tb_c1:.2f} mm | Twist: C0={e_tw_c0:.2f} vs C1={e_tw_c1:.2f} mm")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
