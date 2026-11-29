"""Generate calm, authoritative SIGGRAPH-style English academic narration tracks via Microsoft Neural TTS (edge-tts)."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import subprocess

import edge_tts

FFMPEG_BIN = r"G:\my_program\ffmpeg-2023-06-04-git-b1c3d81e71-full_build\bin\ffmpeg.exe"
FFPROBE_BIN = r"G:\my_program\ffmpeg-2023-06-04-git-b1c3d81e71-full_build\bin\ffprobe.exe"

VOICE = "en-US-ChristopherNeural"  # Calm, authoritative broadcast academic narrator
FALLBACK_VOICE = "en-US-GuyNeural"

SEGMENTS: list[tuple[str, str]] = [
    (
        "01_intro",
        "We present HermiteTwin-Uni, a unified C-one Hermite continuum mechanics and differentiable 3D Gaussian splatting framework for hollow thin-walled rods and thin shells.",
    ),
    (
        "02_brazier",
        "Classic discrete elastic rods assume rigid circular cross-sections, missing Brazier ovalization and overpredicting collapse torque by over one hundred percent. Enriching each C-one Hermite node with analytical hoop and quadrupole modes matches theoretical collapse torque within two point six percent, replicating five-thousand-DOF tetrahedral FEM kinking with twenty-one times fewer degrees of freedom.",
    ),
    (
        "03_knot",
        "We pull tight-inclusion continuous collision detection and IPC barriers back onto C-one coordinates through exact nonlinear proxy Jacobians. Two hollow tubes tighten into a reef knot with sixty-one percent pinch flattening and strictly zero intersections.",
    ),
    (
        "04_cloth_pouch",
        "Unifying one-D rods and two-D shells, a ten-by-ten C-one woven linen cloth—equivalent to forty-by-forty linear elements—cinches around a heavy brass sphere with strictly positive clearance throughout dynamic swinging.",
    ),
    (
        "05_barb_lock",
        "On a three-olive borosilicate laboratory barb, inner-bore radial barriers drive sixty-five percent hoop expansion and hands-off frictional self-locking, while removing friction produces clean elastic recoil slip-off.",
    ),
    (
        "06_lab_bench",
        "Scaling to a complete Liebig condenser bench, dual braided cooling hoses expand onto both glass barbs with strictly positive inner-bore clearance and zero rod-to-rod intersections.",
    ),
    (
        "07_aniso_3dgs",
        "To render severe cross-sectional flattening without silhouette artifacts, we deform 3D Gaussians analytically through the local C-one surface Jacobian, improving photometric fidelity by over three point four decibels against equal-volume isotropic splats.",
    ),
    (
        "08_phystwin",
        "We validate across three public real-world datasets under strict unseen-future and zero-shot protocols. On PhysTwin three-camera RGB-D manipulation sequences, our continuum models use twenty-four to thirty-eight times fewer degrees of freedom while matching official tracking accuracy and surpassing official Chamfer distance on both rope and tension-field cloth lifting.",
    ),
    (
        "09_coltraro_fold",
        "On Coltraro's one-hundred-twenty-hertz optical cloth motion capture benchmark, material parameters identified solely on gentle hanging sway transfer zero-shot to severe ninety-degree tabletop folds. Coarse full-Hessian Grinspun C-zero shells lock and arch away from the table, whereas our C-one Hermite shell drapes smoothly with twenty-four percent lower mean error.",
    ),
    (
        "10_coltraro_twist_and_lab",
        "The same curvature advantage holds on fifty-degree three-D torsional twists. Finally, silicone stiffness identified from a single hose in a real distillation video transfers zero-shot to the unseen outlet hose at zero point eight five five IoU.",
    ),
    (
        "11_outro",
        "HermiteTwin-Uni unifies high-order hollow-tube and thin-shell mechanics with intersection-free contact and real-to-sim reconstruction. Thank you for watching.",
    ),
]


def _probe_duration(wav_path: Path) -> float:
    out = subprocess.check_output(
        [FFPROBE_BIN, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(wav_path)],
        text=True,
    ).strip()
    return round(float(out), 3)


async def _gen_all(out_dir: Path) -> dict[str, dict[str, object]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict[str, dict[str, object]] = {}
    for key, text in SEGMENTS:
        mp3_p = out_dir / f"{key}.mp3"
        wav_p = out_dir / f"{key}.wav"
        ok = False
        for v in (VOICE, FALLBACK_VOICE):
            try:
                comm = edge_tts.Communicate(text, voice=v)
                await comm.save(str(mp3_p))
                ok = True
                break
            except Exception:
                await asyncio.sleep(0.5)
        if not ok:
            raise RuntimeError(f"edge_tts failed for {key}")
        subprocess.run(
            [FFMPEG_BIN, "-y", "-i", str(mp3_p), "-ar", "48000", "-ac", "2", str(wav_p)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
        )
        dur = _probe_duration(wav_p)
        meta[key] = {"wav": str(wav_p), "duration_s": dur, "text": text}
        print(f"  [TTS] {key}: {dur:.2f}s", flush=True)
    return meta


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    meta = asyncio.run(_gen_all(args.out_dir))
    (args.out_dir / "narration_manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    tot = sum(float(v["duration_s"]) for v in meta.values())
    print(f"TOTAL narration speech duration: {tot:.2f}s across {len(meta)} clips", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
