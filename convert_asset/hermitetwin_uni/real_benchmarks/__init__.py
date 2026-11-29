"""Real-World Public Open-Source Benchmarks for HermiteTwin-Uni (SIGGRAPH Asia 2027 Table 3).

Evaluates HermiteTwin-Uni strictly on raw downloaded real-world physical sensor datasets:
  1. PhysTwin (ICCV 2025, Stanford/Columbia): 3-camera calibrated Intel RealSense D455 RGB-D episodes
     for real 1D ropes (`single_lift_rope`, `rope_double_hand`) and real 2D cloths (`double_lift_cloth_1`,
     `single_lift_cloth_1`), directly benchmarked against PhysTwin's own official baseline rollouts (`inference.pkl`).
  2. Coltraro Cloth MoCap (IJRR 2025, Zenodo 14644526): 120 Hz OptiTrack optical MoCap 3D trajectories
     across 4 real fabrics (cotton, denim, wool, polyester) x 2 sizes (A3, A2) x multiple speeds, with
     Train -> Unseen-Fast & Unseen-Size Zero-Shot generalization and C1 vs C0 Discrete Shells comparison.
"""

from .coltraro_cloth_benchmark import (
    ColtraroFabricResult,
    ColtraroMoCapSequence,
    load_coltraro_mocap_csv,
    run_coltraro_4fabric_benchmark,
)
from .phystwin_benchmark import (
    PhysTwinCaseResult,
    PhysTwinEpisode,
    load_phystwin_episode,
    run_phystwin_cloth_benchmark,
    run_phystwin_rope_benchmark,
)

__all__ = [
    "ColtraroFabricResult",
    "ColtraroMoCapSequence",
    "PhysTwinCaseResult",
    "PhysTwinEpisode",
    "load_coltraro_mocap_csv",
    "load_phystwin_episode",
    "run_coltraro_4fabric_benchmark",
    "run_phystwin_cloth_benchmark",
    "run_phystwin_rope_benchmark",
]

