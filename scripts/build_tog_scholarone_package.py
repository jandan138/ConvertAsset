"""Build Complete ACM Transactions on Graphics (TOG) ScholarOne Submission Package.

Produces:
  1. paper/main.pdf             — Clean 2-column arXiv / camera-preview manuscript
  2. paper/main_tog_review.pdf  — Official ACM TOG double-blind line-numbered review PDF ([acmtog,anonymous,review])
  3. paper/supplemental.pdf     — Complete Technical Supplemental Material (derivations, algorithms, 3 ablations, full tables)
  4. anonymous_verification_code.zip — Clean anonymized source + 27-test verification suite + README_ANONYMOUS.md
  5. Rasterizes all pages of supplemental.pdf & main_tog_review.pdf (p1, p3) for mandatory visual audit.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import subprocess
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
PAPER_DIR = REPO_ROOT / "paper"

ANONYMOUS_README = """# HermiteIPC — Anonymous Verification Code Package (ACM TOG Submission)

This anonymized archive contains the core `HermiteIPC` Warp CUDA + PyTorch + `ipctk` solver
library and the full 53-test automated verification suite accompanying our ACM Transactions on Graphics submission.

## Directory Layout
- `hermite_ipc/`: Unified C1-Hermite Brazier hollow-rod solver with single-launch batched GPU
  Hessian assembly (`rod_brazier_warp.py`), 2D bicubic Kirchhoff-Love exact arbitrary-nu 3-regime Pipkin-Steigmann
  shell solver (`shell_kl_warp.py`), monolithic sparse Newton-IPC solver (`sparse_solver_v2.py`), Exact
  Coordinate-Trajectory Conservative CCD with closed-form discrete Fuller-Bishop holonomy Peano bounds, per-ring
  local envelopes, analytical embedded-ring-strip pruning, and exact O(N_rings) Bishop parallel-transport contact
  adjoint (`ipctk_c1_contact.py`), multi-step implicit Backward-Euler dynamic adjoint (`dynamic_adjoint.py`),
  anisotropic C1-3DGS renderer (`gsplat_c1_renderer.py`), implicit adjoint SysID (`real_to_sim_sysid.py`),
  independent locking-free 3D cylindrical thin-shell reference (`baselines/cylindrical_shell3d_reference.py`),
  same-GPU faithful ELBOW31-style p=6 nonlinear Fourier pipe baseline (`baselines/elbow31_fourier_tube_baseline.py`),
  faithful two-phase Cosserat-Laplacian hollow-tube baseline (`baselines/li2010_elastic_tube_baseline.py`),
  same-backend Warp CUDA GPU DER & Grinspun C0 Discrete Shells baselines (`baselines/warp_c0_and_der_gpu.py`),
  and real-world benchmark modules (`real_benchmarks/`).
- `scripts/run_phase17_2d_shell_fairness.py`: Zero-bias Consistent Mid-Edge C0 Kirchhoff-Love shell baseline
  (Grinspun et al. 2006 / Chen et al. 2026) and converged nonlinear Kirchhoff-Love reference harness.
- `tests/test_hermite_ipc_*.py`: 53 automated unit and integration tests covering Warp-PyTorch
  zero-copy bridges, single-launch batched GPU rod Hessian FD parity (< 3e-8), exact arbitrary-nu three-regime
  Pipkin-Steigmann FD parity (< 1e-6 at nu=0.35), exact O(N_rings) Bishop parallel-transport contact adjoint
  (< 1e-6 FD), exact Eq. (13) -zeta + axial-slope barb FD parity (< 1e-5), Theorem 1 exact zero-bias Brazier
  limit point (dM/dk = 0, C1 transition at zeta_s = 0.56, analytical flat-ribbon floor lam_f = (2/3)*(h/R)^2,
  Calladine-Vlasov shell gradient stiffness, analytical n >= 3 crown-denting compliance) and exact SO(2)
  material-twist invariance, Theorem 2 exact Bishop-holonomy W(q(tau)) Peano bounds (0 violations), per-ring
  local-envelope + embedded-ring-strip Curved CCD, |dtheta| < pi wrap rejection, BC ramp certification, and
  adversarial curved-arc tunneling prevention, locking-free 3D cylindrical shell calibration, same-GPU ELBOW31-style
  Fourier pipe baseline parity & inner-wall inversion check, Li et al. (CGF 2010) Cosserat-Laplacian baseline
  parity, zero-bias Consistent Mid-Edge C0 Kirchhoff-Love shell FD (< 1e-7) & pure-twist patch reproduction,
  native Warp CUDA GPU DER and Grinspun C0 Discrete Shells FD parity (< 1e-7), scale-invariant E = 200 GPa
  zero-tuning validation on Tanaka & Noguchi (2006), Eq. (2) deformable outer-wall indenter contact gradients
  (< 1e-6 FD), 3-olive barb self-locking & mu=0 falsification, 1D-1D & 1D-2D zero-penetration IPC, multi-step
  dynamic Backward-Euler BPTT adjoints (20-step 1D & 15-step 2D), anisotropic 3DGS autograd, dual 1D/2D calibrated
  EWA 3DGS photometric implicit adjoints (< 0.5% FD), and Coltraro proxy contact.

## Environment & Reproduction
Requires Python 3.12+, CUDA-capable GPU, `warp-lang >= 1.19`, `torch`, `scipy`, `ipctk >= 1.6`, `pytest`.

```bash
PYTHONPATH=. pytest -v tests/test_hermite_ipc_*.py
```

Expected output: `53 passed` (real-dataset tests automatically skip cleanly if external datasets are not downloaded locally).
"""


def _compile_tex(tex_stem: str, *, run_bibtex: bool = True) -> Path:
    cmd1 = ["pdflatex", "-interaction=nonstopmode", f"{tex_stem}.tex"]
    subprocess.run(cmd1, cwd=PAPER_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    if run_bibtex:
        subprocess.run(["bibtex", tex_stem], cwd=PAPER_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        subprocess.run(cmd1, cwd=PAPER_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    res = subprocess.run(cmd1, cwd=PAPER_DIR, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    pdf_p = PAPER_DIR / f"{tex_stem}.pdf"
    if not pdf_p.is_file():
        raise RuntimeError(f"Failed to compile {tex_stem}.tex:\n{res.stdout[-1500:]}")
    for line in res.stdout.splitlines():
        if any(k in line for k in ("Output written", "Error", "Undefined", "Warning: Reference", "Warning: Citation", "Overfull \\hbox")) or line.startswith("!"):
            print(f"  [{tex_stem}] {line}", flush=True)
    return pdf_p


def build_dual_pdfs_and_supplement(pkg_dir: Path, *, submission_id: str = "") -> dict[str, str]:
    pkg_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate synced double-blind line-numbered ACM TOG ScholarOne review tex from main.tex
    src_tex = (PAPER_DIR / "main.tex").read_text(encoding="utf-8")
    rev_tex = src_tex.replace(r"\documentclass[acmtog,nonacm]{acmart}", r"\documentclass[acmtog,anonymous,review]{acmart}", 1)
    rev_tex = rev_tex.replace(r"\author{HermiteIPC Research Group}", r"\author{Anonymous Author(s)}", 1)
    if submission_id.strip():
        rev_tex = rev_tex.replace(
            r"\acmJournal{TOG}",
            f"\\acmJournal{{TOG}}\n\\acmSubmissionID{{{submission_id.strip()}}}",
            1,
        )
    # In review mode, keep line numbers & suppress copyright footer cleanly
    (PAPER_DIR / "main_tog_review.tex").write_text(rev_tex, encoding="utf-8")

    print("[PDF 1/3] Compiling clean preview paper/main.pdf...", flush=True)
    p_main = _compile_tex("main", run_bibtex=True)
    print("[PDF 2/3] Compiling ACM TOG ScholarOne double-blind review paper/main_tog_review.pdf...", flush=True)
    p_rev = _compile_tex("main_tog_review", run_bibtex=True)
    print("[PDF 3/3] Compiling technical appendix paper/supplemental.pdf...", flush=True)
    p_sup = _compile_tex("supplemental", run_bibtex=False)

    # Copy all 3 PDFs into the unified ScholarOne submission folder
    out_rev = pkg_dir / "HermiteIPC_ACM_TOG_Review_DoubleBlind.pdf"
    out_pre = pkg_dir / "HermiteIPC_ACM_TOG_CleanPreview.pdf"
    out_sup = pkg_dir / "HermiteIPC_ACM_TOG_Technical_Supplemental.pdf"
    shutil.copy2(p_rev, out_rev)
    shutil.copy2(p_main, out_pre)
    shutil.copy2(p_sup, out_sup)

    # Rasterize all pages of supplemental.pdf + page 1 of review PDF for visual audit
    pg_sup = pkg_dir / "sup_pages"
    pg_rev = pkg_dir / "rev_pages"
    for d in (pg_sup, pg_rev):
        d.mkdir(parents=True, exist_ok=True)
        for fp in d.glob("*.png"):
            fp.unlink()
    subprocess.run(["pdftoppm", "-png", "-r", "150", str(p_sup), str(pg_sup / "sup")], check=True)
    subprocess.run(["pdftoppm", "-png", "-r", "150", str(p_rev), str(pg_rev / "rev")], check=True)
    print(f"  -> Rasterized {len(list(pg_sup.glob('*.png')))} supplemental pages + {len(list(pg_rev.glob('*.png')))} review pages.", flush=True)
    return {"review_pdf": str(out_rev), "preview_pdf": str(out_pre), "supplemental_pdf": str(out_sup)}


def _scrub_for_double_blind(txt: str) -> str:
    """Scrub all local workstation paths, internal repo names, scratch UUIDs, and usernames for strict double-blind safety."""
    import re

    # Replace absolute Windows/workstation paths to external datasets or scratch directories with neutral placeholders
    txt = re.sub(
        r'r?"[A-Za-z]:\\[^"\r\n]*(?:cpfs|antigravity|siga_phase|embodied-eval|zhuzihou)[^"\r\n]*"',
        '"./data/external_benchmarks"',
        txt,
        flags=re.IGNORECASE,
    )
    txt = re.sub(
        r"r?'[A-Za-z]:\\[^'\r\n]*(?:cpfs|antigravity|siga_phase|embodied-eval|zhuzihou)[^'\r\n]*'",
        "'./data/external_benchmarks'",
        txt,
        flags=re.IGNORECASE,
    )
    txt = re.sub(r"zhuzihou", "anonymous_user", txt, flags=re.IGNORECASE)
    txt = re.sub(r"embodied-eval-os", "anonymous-workspace", txt, flags=re.IGNORECASE)
    txt = re.sub(r"siga_?phase\d+[a-z0-9_]*", "benchmark_data", txt, flags=re.IGNORECASE)
    txt = re.sub(r"siga2027", "hermite_ipc", txt, flags=re.IGNORECASE)
    txt = re.sub(r"convert_asset\.hermitetwin_uni", "hermite_ipc", txt)
    txt = re.sub(r"convert_asset/hermitetwin_uni", "hermite_ipc", txt)
    txt = re.sub(r"convert_asset\\hermitetwin_uni", "hermite_ipc", txt)
    txt = re.sub(r"HermiteTwin[-_]Uni", "HermiteIPC", txt)
    txt = re.sub(r"hermitetwin_uni", "hermite_ipc", txt, flags=re.IGNORECASE)
    txt = re.sub(r"hermitetwin", "hermite_ipc", txt, flags=re.IGNORECASE)
    txt = re.sub(r"C:\\Users\\Administrator", "./workspace", txt, flags=re.IGNORECASE)
    txt = re.sub(r"I:\\cpfs", "./workspace", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\.gemini\\antigravity\\brain\\[0-9a-f-]+", "local_scratch", txt, flags=re.IGNORECASE)
    return txt


def build_anonymous_code_zip(pkg_dir: Path) -> Path:
    """Package a clean anonymized source + 53-test verification zip (ZERO author names/paths/old names/git history!)."""
    zip_p = pkg_dir / "HermiteIPC_Anonymous_Verification_Code.zip"
    include_dirs = [
        REPO_ROOT / "convert_asset" / "hermitetwin_uni",
        REPO_ROOT / "convert_asset" / "deformable_v08_hermite",
        REPO_ROOT / "convert_asset" / "deformable_parity",
        REPO_ROOT / "convert_asset" / "deformable_v03",
        REPO_ROOT / "convert_asset" / "deformable_v05",
        REPO_ROOT / "convert_asset" / "distillation_v04",
        REPO_ROOT / "convert_asset" / "hose_softbody_v10",
    ]
    n_files = 0
    banned_tokens = [
        "zhuzihou", "cpfs", "embodied-eval", "antigravity", "siga_phase", "siga2027",
        "siggraph asia", "cgf 2027", "sa2027", "C:\\Users", "2833f00c", "hermitetwin",
    ]
    leaks: list[str] = []
    with zipfile.ZipFile(zip_p, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("readme.txt", ANONYMOUS_README)
        zf.writestr("README_ANONYMOUS.md", ANONYMOUS_README)
        zf.writestr("convert_asset/__init__.py", '"""HermiteIPC Auxiliary Modules."""\n')
        # Include the Phase 17 Consistent Mid-Edge C0 fairness module required by test_hermite_ipc_phase17
        p17_fair = REPO_ROOT / "scripts" / "run_phase17_2d_shell_fairness.py"
        if p17_fair.is_file():
            zf.writestr("scripts/__init__.py", "")
            txt_p17 = _scrub_for_double_blind(p17_fair.read_text(encoding="utf-8", errors="replace"))
            for tok in banned_tokens:
                if tok.lower() in txt_p17.lower():
                    leaks.append(f"scripts/run_phase17_2d_shell_fairness.py: {tok}")
            zf.writestr("scripts/run_phase17_2d_shell_fairness.py", txt_p17)
            n_files += 1
        for root_d in include_dirs:
            if not root_d.is_dir():
                continue
            for fp in sorted(root_d.rglob("*.py")):
                if "__pycache__" in fp.parts:
                    continue
                rel = fp.relative_to(REPO_ROOT).as_posix()
                if rel.startswith("convert_asset/hermitetwin_uni/"):
                    rel = "hermite_ipc/" + rel[len("convert_asset/hermitetwin_uni/"):]
                txt = _scrub_for_double_blind(fp.read_text(encoding="utf-8", errors="replace"))
                for tok in banned_tokens:
                    if tok.lower() in (rel + "\n" + txt).lower():
                        leaks.append(f"{rel}: {tok}")
                zf.writestr(rel, txt)
                n_files += 1
        for fp in sorted((REPO_ROOT / "tests").glob("test_hermitetwin*.py")):
            rel = fp.relative_to(REPO_ROOT).as_posix().replace("test_hermitetwin_uni_", "test_hermite_ipc_").replace("test_hermitetwin", "test_hermite_ipc")
            txt = _scrub_for_double_blind(fp.read_text(encoding="utf-8", errors="replace"))
            for tok in banned_tokens:
                if tok.lower() in (rel + "\n" + txt).lower():
                    leaks.append(f"{rel}: {tok}")
            zf.writestr(rel, txt)
            n_files += 1
    if leaks:
        raise RuntimeError(f"Double-blind anonymity leak detected in ZIP: {leaks[:20]}")
    sz_kb = zip_p.stat().st_size / 1024.0
    print(f"[Anonymous Code Zip] Packed {n_files} Python modules & tests (0 anonymity/name leaks verified!) -> {zip_p} ({sz_kb:.1f} KB)", flush=True)
    return zip_p


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pkg-dir", type=Path, required=True)
    parser.add_argument("--submission-id", type=str, default="")
    args = parser.parse_args()
    build_dual_pdfs_and_supplement(args.pkg_dir, submission_id=args.submission_id)
    build_anonymous_code_zip(args.pkg_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

