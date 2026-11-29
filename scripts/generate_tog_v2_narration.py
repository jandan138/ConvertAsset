"""Synthesize 12-Chapter Pure Academic English Voiceover (~4 min) for the ACM TOG Supplementary Video.

Zero conference leakage (pure neutral ACM Transactions on Graphics journal submission).
Matches our upgraded 4-minute cinema structure:
  - 01_intro: Opening pure-white showcase
  - 02_method_3d: NEW 30s animated 3D method walkthrough (tube modes + 180-deg barb cutaway + dynamic 3DGS ellipsoids)
  - 03_brazier_macro: 3-Way Brazier kinking + native dynamic macro kink cut-in
  - 04_knot: Tight reef knot IPC contact
  - 05_cloth_pouch: Upgraded 12-brass-grommet plush linen Hero 5 pouch
  - 06_barb_lock: 3-olive glass barb interference fit & mu=0 falsification
  - 07_lab_bench_macro: Full borosilicate condenser bench + native dynamic macro barb cut-in
  - 08_aniso_3dgs: Deformation-gradient anisotropic C1-3DGS live wipe ablation
  - 09_phystwin: Real PhysTwin 3-camera RGB-D validation
  - 10_coltraro_fold: Real Coltraro 120 Hz MoCap 90-deg tabletop fold
  - 11_twist_and_lab: Real Coltraro +-50-deg twist + live moving real lab distillation video
  - 12_outro: Neutral ACM TOG closing summary
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import wave

import edge_tts

FFMPEG_BIN = Path(r"G:\my_program\ffmpeg-2023-06-04-git-b1c3d81e71-full_build\bin\ffmpeg.exe")
VOICE = "en-US-ChristopherNeural"

CHAPTER_SCRIPTS: list[tuple[str, str]] = [
    (
        "01_intro",
        "HermiteTwin-Uni: a unified C-one Hermite continuum mechanics and differentiable three-D Gaussian splatting framework for hollow rods and thin shells.",
    ),
    (
        "02_method_3d",
        "Our formulation elevates both one-D tubes and two-D shells to C-one Hermite manifolds. Each hollow-rod node carries radial hoop expansion and quadrupole Brazier ovalization, morphing seamlessly from circular rest sections to hoop stretch and sharp flattening. On ribbed laboratory glassware, our nonlinear proxy Jacobian pulls tight-inclusion IPC contact back onto C-one coordinates, maintaining a strictly positive inner-bore clearance across every glass olive. To render severe cross-sectional collapse without silhouette bloat, three-D Gaussians deform analytically through the local C-one surface Jacobian, hugging curved walls tangentially where isotropic spheres visibly bulge.",
    ),
    (
        "03_brazier_macro",
        "We begin with Brazier tube flexure. Classic discrete elastic rods assume rigid circular sections, overpredicting collapse torque by over one hundred percent. Our two-hundred-fifty-DOF C-one rod matches Brazier's exact critical moment within two point six percent, rivaling a five-thousand-DOF three-D finite element mesh. In close-up macro view, the hollow wall smoothly collapses to sixty-one percent ovalization at the kink apex before snapping back elastically.",
    ),
    (
        "04_knot",
        "Pulling tight-inclusion continuous collision detection back onto C-one coordinates allows two hollow elastomeric tubes to tighten into an interlocking reef knot, exhibiting sixty-one percent contact pinch flattening with strictly zero interpenetration.",
    ),
    (
        "05_cloth_pouch",
        "Unifying one-D rods and two-D Kirchhoff-Love shells in a single monolithic solver, a ten-by-ten C-one woven linen sheet—equivalent to forty-by-forty linear elements—cinches around a heavy brass sphere via a hollow drawstring, completing a full pendulum swing with zero intersections.",
    ),
    (
        "06_barb_lock",
        "On a three-olive borosilicate glass barb, inner-bore radial barriers drive sixty-five percent hoop expansion and emergent hands-off frictional self-locking at mu equals zero point eight five. Setting friction to zero falsifies sticky artifacts as elastic recoil slides the hose cleanly off, matching three-D FEM and PhysX five with up to one hundred sixty times fewer degrees of freedom.",
    ),
    (
        "07_lab_bench_macro",
        "Scaling to a complete borosilicate Liebig condenser bench, dual braided cooling hoses expand sixty-eight percent onto both glass barbs. Macro inspection confirms smooth cuff dilation over each glass olive with strictly positive two-micron minimum bore clearance and zero rod-to-rod intersections at just four hundred twenty total DOFs.",
    ),
    (
        "08_aniso_3dgs",
        "Across a seventy-two-frame dynamic kink cycle, comparing equal-count isotropic spherical splats against our deformation-gradient anisotropic C-one three-D Gaussian splatting eliminates silhouette staircasing and kink bleed, improving photometric fidelity by three point four two decibels mean PSNR and up to seven decibels at peak collapse.",
    ),
    (
        "09_phystwin",
        "We validate on three public real-world datasets under strict unseen-future protocols. On PhysTwin three-camera RGB-D manipulation sequences, our continuum models compress state degrees of freedom by twenty-four to thirty-eight times, matching unseen-future L-two error within two millimeters while surpassing official Chamfer accuracy on both ropes and cloths.",
    ),
    (
        "10_coltraro_fold",
        "On Coltraro's one-hundred-twenty-hertz optical cloth motion capture benchmark, material parameters identified solely on gentle hanging sway transfer zero-shot to severe ninety-degree tabletop folds. While full-Hessian Grinspun C-zero shells lock into rigid triangular creases, our C-one shell tracks the real fold smoothly, reducing four-fabric error by twenty-three point nine percent.",
    ),
    (
        "11_twist_and_lab",
        "The same high-curvature advantage holds on zero-shot fifty-degree three-D torsional twists across real textiles. Finally, on a real monocular chemistry distillation video, stiffness identified from the right inlet hose generalizes zero-shot to the unseen left outlet hose at zero point eight five five intersection over union.",
    ),
    (
        "12_outro",
        "HermiteTwin-Uni delivers twenty-four to one-hundred-sixty times state compression, exact Brazier kinking, zero-penetration contact, and real-world physical transfer across both hollow rods and thin shells. Thank you for watching.",
    ),
]


async def _synth_one(key: str, text: str, out_dir: Path) -> dict[str, object]:
    mp3_p = out_dir / f"{key}.mp3"
    wav_p = out_dir / f"{key}.wav"
    for v_name in (VOICE, "en-US-GuyNeural"):
        try:
            comm = edge_tts.Communicate(text=text, voice=v_name)
            await comm.save(str(mp3_p))
            break
        except Exception:
            continue
    subprocess.run(
        [str(FFMPEG_BIN), "-y", "-i", str(mp3_p), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(wav_p)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
    )
    mp3_p.unlink(missing_ok=True)
    with wave.open(str(wav_p), "rb") as wf:
        dur = wf.getnframes() / float(wf.getframerate())
    return {"key": key, "text": text, "wav": str(wav_p), "duration_s": round(dur, 3)}


async def _run_all(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, object] = {}
    tot = 0.0
    for key, txt in CHAPTER_SCRIPTS:
        info = await _synth_one(key, txt, out_dir)
        manifest[key] = info
        tot += float(info["duration_s"])
        print(f"  [TTS v2] {key}: {info['duration_s']}s", flush=True)
    (out_dir / "narration_v2_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"[TTS v2] All {len(CHAPTER_SCRIPTS)} pure academic voiceover tracks ready (total speech {tot:.2f}s).", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(_run_all(args.out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

