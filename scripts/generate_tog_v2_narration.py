"""Synthesize 12-Chapter Pure Academic English Voiceover (~4.5 min) for the HermiteIPC ACM TOG Supplementary Video.

Zero conference leakage (pure neutral ACM Transactions on Graphics journal submission).
100% synchronized with Phase 17 final audited paper (HermiteIPC):
  - 01_intro: Opening pure-white showcase (HermiteIPC)
  - 02_method_3d: Animated 3D method walkthrough (tube modes + 180-deg barb cutaway + exact Bishop-holonomy Curved CCD + dynamic 3DGS)
  - 03_brazier_macro: Exact Brazier kinking (0.23% M_crit, 22.8-61.2x same-GPU ELBOW31, -52.2% real Nomura drop) + native macro kink
  - 04_knot: Hero 3 True 3-Crossing Single-Tube Overhand Knot (65.8% pinch, 0/56) + Hero 4 Interlocking Dual-Tube Clasp (61.1% pinch, 0/64)
  - 05_cloth_pouch: Upgraded 12-brass-grommet plush linen Hero 5 pouch (1,742 DOFs, +2.44 mm)
  - 06_barb_lock: 3-olive glass barb interference fit (+65.4% hoop, 1.97 N self-lock vs mu=0 slip-off, 17-160x fewer DOFs)
  - 07_lab_bench_macro: Full borosilicate condenser bench + native dynamic macro barb cut-in (+68.1% hoop, +2 um clearance)
  - 08_aniso_3dgs: Deformation-gradient anisotropic C1-3DGS live wipe (+3.43 dB mean, +7.07 dB peak, 28.2-29.3 dB dense, 43.9 FPS real)
  - 09_phystwin: Real PhysTwin 3-camera RGB-D validation (24-38x compression, 1.90 mm mean L2, Chamfer wins)
  - 10_coltraro_fold: Real Coltraro 120 Hz MoCap 90-deg fold (-23.8% vs coarse 1x C0; 8.5x fewer DOFs vs zero-bias Mid-Edge C0)
  - 11_twist_and_lab: Real Coltraro +-50-deg twist (dominating same-GPU C0 1x-6x up to 4.6x faster) + live moving real lab video (0.855 IoU)
  - 12_outro: Neutral ACM TOG closing summary (HermiteIPC, 53/53 verified GPU tests)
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
        "Hermite I-P-C: unified C-one Hermite continuum mechanics and curved-trajectory I-P-C for hollow tubes and thin shells.",
    ),
    (
        "02_method_3d",
        "Our formulation elevates both one-D hollow tubes and two-D Kirchhoff-Love shells to C-one Hermite manifolds. Each hollow-rod node carries radial hoop expansion and quadrupole Brazier ovalization, morphing smoothly from circular rest sections to hoop stretch and sharp flattening. For collision safety, we derive closed-form discrete Fuller-Bishop holonomy bounds that certify the solver's exact coordinate trajectory using per-ring local envelopes—cutting adversarial curved-arc tunneling from one hundred percent to zero in fifty-five milliseconds, seventy-nine times faster than global envelopes. Downstream, three-D Gaussians deform analytically through the local C-one surface Jacobian, hugging severe kinks tangentially without isotropic silhouette bloat.",
    ),
    (
        "03_brazier_macro",
        "We begin with Brazier tube flexure. Classic discrete elastic rods assume rigid circular sections and overpredict collapse torque by seventy-seven percent. Our piecewise-C-one spectral bending model matches Brazier's exact critical moment within zero point two three percent at two hundred ten DOFs, runs twenty-three to sixty-one times faster than same-GPU elbow-thirty-one-style pipes without inner-wall inversion, and captures the sharp post-buckling load drop observed in real silicone tube experiments. In macro close-up, the hollow wall smoothly collapses to sixty-one percent ovalization at the kink apex before rebounding elastically.",
    ),
    (
        "04_knot",
        "Pulling local-envelope curved-trajectory I-P-C back onto C-one coordinates with exact Bishop parallel-transport sensitivity enables severe hollow-tube self-contact. First, a single continuous hollow tube cinches into a true three-crossing overhand knot, contracting loop height by sixty-one percent and reaching sixty-six percent peak Brazier pinch across fifty-six frames with zero intersections. Next, two hollow elastomeric tubes lock into an interlocking dual-tube clasp at sixty-one percent localized contact flattening, also strictly intersection-free.",
    ),
    (
        "05_cloth_pouch",
        "Unifying one-D hollow rods and two-D tension-field shells in a single monolithic solver, a ten-by-ten C-one woven linen sheet—equivalent to forty-by-forty linear triangles—couples via twelve brass grommet pins to a hollow drawstring, cinching around a heavy brass sphere and completing a dynamic pendulum swing with two point four four millimeters minimum clearance and zero intersections.",
    ),
    (
        "06_barb_lock",
        "On a three-olive borosilicate glass barb, coaxial inner-bore barriers accounting for both hoop expansion and Brazier inward contraction drive sixty-five percent dynamic hoop stretch and emergent hands-off self-locking at mu equals zero point eight five. Setting friction to zero falsifies sticky artifacts as elastic recoil slides the hose cleanly off, matching three-D FEM and PhysX five with seventeen to one hundred sixty times fewer degrees of freedom.",
    ),
    (
        "07_lab_bench_macro",
        "Scaling to a complete borosilicate Liebig condenser bench, dual braided cooling hoses expand sixty-eight percent onto both three-olive glass barbs. Native macro inspection confirms smooth cuff dilation over every glass olive with strictly positive two-micron minimum bore clearance and zero rod-to-rod intersections at just four hundred twenty total DOFs.",
    ),
    (
        "08_aniso_3dgs",
        "Across a seventy-two-frame dynamic Brazier kink cycle, deformation-gradient anisotropic C-one three-D Gaussian splatting eliminates isotropic silhouette staircasing and kink bleed, improving photometric fidelity by three point four three decibels mean PSNR and up to seven decibels at peak collapse—while scaling to twenty-eight to twenty-nine decibels on high-density large-strain benchmarks and forty-four frames per second on real held-out camera video.",
    ),
    (
        "09_phystwin",
        "We validate on three public real-world datasets under strict zero-leakage protocols. On PhysTwin three-camera RGB-D manipulation sequences, Hermite I-P-C compresses state degrees of freedom by twenty-four to thirty-eight times, matching unseen-future L-two error within one point nine millimeters while surpassing official Chamfer accuracy on both real ropes and woven cloths.",
    ),
    (
        "10_coltraro_fold",
        "On two-D shell bending, our three-hundred-DOF C-one shell achieves zero point three one percent error, using eight point five times fewer DOFs than a zero-bias consistent mid-edge C-zero shell. On Coltraro's one-hundred-twenty-hertz real cloth motion capture benchmark, parameters identified solely on gentle sway transfer zero-shot to ninety-degree tabletop folds—reducing four-fabric error by twenty-three point eight percent over coarse C-zero meshes that lock into rigid triangular creases.",
    ),
    (
        "11_twist_and_lab",
        "On zero-shot fifty-degree three-D torsional twists, our arbitrary-Poisson tension-field C-one shells dominate same-GPU Grinspun C-zero shells all the way through six-times refinement at up to four point six times speedup. Finally, on a real monocular chemistry distillation video, silicone stiffness identified from the right inlet hose generalizes zero-shot to the unseen left outlet hose at zero point eight five five intersection over union.",
    ),
    (
        "12_outro",
        "Hermite I-P-C delivers exact zero-bias Brazier kinking, guaranteed exact-trajectory curved I-P-C contact, twenty-four to one hundred sixty times state compression, and real-world physical transfer across both hollow tubes and thin shells, backed by fifty-three verified GPU tests. Thank you for watching.",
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

