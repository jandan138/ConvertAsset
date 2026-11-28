"""Low-Cost (<$200) Desktop Multi-View Calibration + Digital Force Gauge Real-to-Sim Capture Bench.

Provides a turnkey, field-ready hardware + software pipeline for SIGGRAPH Asia 2027 physical validation:
  1. Printable A4 300-DPI ChArUco metric calibration mat (`charuco_board_gen.py`)
  2. Multi-camera OpenCV ChArUco intrinsics/extrinsics bundle calibration + audio/flash sync (`multiview_charuco_calib.py`)
  3. USB/RS232 Digital Push-Pull Force Gauge real-time serial driver & CSV time-alignment (`force_gauge_ingest.py`)
  4. Multi-view 3D hollow-tube centerline + orthogonal-view Brazier ovalization triangulation (`multiview_tube_tracker.py`)
  5. Joint Multi-View Vision (C1-3DGS) + 3D Geometry + Force-Gauge Implicit-Adjoint SysID & Zero-Shot Validator (`real2sim_joint_sysid.py`)
"""

from .charuco_board_gen import CharucoBoardSpec, generate_printable_charuco_mat
from .force_gauge_ingest import (
    ForceGaugeSample,
    ForceSeries,
    align_force_to_video_contact,
    load_force_csv,
    parse_force_ascii_line,
    record_force_gauge_serial,
    save_force_csv,
)
from .multiview_charuco_calib import (
    CalibratedCamera,
    MultiViewRigCalibration,
    calibrate_multiview_charuco,
    detect_flash_sync_frames,
    estimate_audio_clap_offsets_s,
    load_rig_calibration,
    save_rig_calibration,
)
from .multiview_tube_tracker import (
    MultiViewTubeMeasurement,
    segment_tube_mask_hsv,
    triangulate_multiview_tube_and_ovalization,
)
from .real2sim_joint_sysid import (
    JointBenchSysIDResult,
    run_joint_vision_force_sysid_and_zeroshot,
)

__all__ = [
    "CalibratedCamera",
    "CharucoBoardSpec",
    "ForceGaugeSample",
    "ForceSeries",
    "JointBenchSysIDResult",
    "MultiViewRigCalibration",
    "MultiViewTubeMeasurement",
    "align_force_to_video_contact",
    "calibrate_multiview_charuco",
    "detect_flash_sync_frames",
    "estimate_audio_clap_offsets_s",
    "generate_printable_charuco_mat",
    "load_force_csv",
    "load_rig_calibration",
    "parse_force_ascii_line",
    "record_force_gauge_serial",
    "run_joint_vision_force_sysid_and_zeroshot",
    "save_force_csv",
    "save_rig_calibration",
    "segment_tube_mask_hsv",
    "triangulate_multiview_tube_and_ovalization",
]

