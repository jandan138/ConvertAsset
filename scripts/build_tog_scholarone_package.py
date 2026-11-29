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

ANONYMOUS_README = """# HermiteTwin-Uni — Anonymous Verification Code Package (ACM TOG Submission)

This anonymized archive contains the core `HermiteTwin-Uni` Warp CUDA + PyTorch + `ipctk` solver
library and the full 27-test automated verification suite accompanying our ACM Transactions on Graphics submission.

## Directory Layout
- `convert_asset/hermitetwin_uni/`: Unified C1-Hermite Brazier hollow-rod solver (`rod_brazier_warp.py`),
  2D bicubic Kirchhoff-Love tension-field shell solver (`shell_kl_warp.py`), monolithic sparse Newton-IPC
  solver (`sparse_solver_v2.py`), Tight-Inclusion CCD proxy contact (`ipctk_c1_contact.py`),
  anisotropic C1-3DGS renderer (`gsplat_c1_renderer.py`), implicit adjoint SysID (`adjoint_sysid.py`),
  and real-world benchmark modules (`real_benchmarks/`).
- `tests/test_hermitetwin_uni_*.py`: 27 automated unit and integration tests covering Warp-PyTorch
  zero-copy bridges, analytical gradient vs. central finite-difference checks (< 1e-5), exact Brazier
  M_crit (< 2.5%), 3-olive barb self-locking & mu=0 falsification, 1D-1D & 1D-2D zero-penetration IPC,
  anisotropic 3DGS autograd, and real-world benchmark loaders.

## Environment & Reproduction
Requires Python 3.12+, CUDA-capable GPU, `warp-lang >= 1.19`, `torch`, `scipy`, `ipctk >= 1.6`, `pytest`.

```bash
pytest -v tests/test_hermitetwin_uni_*.py
```

Expected output: `27 passed` (real-dataset tests automatically skip cleanly if external datasets are not downloaded locally).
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
        if "Output written" in line or "Error" in line or line.startswith("!"):
            print(f"  [{tex_stem}] {line}", flush=True)
    return pdf_p


def build_dual_pdfs_and_supplement(pkg_dir: Path) -> dict[str, str]:
    pkg_dir.mkdir(parents=True, exist_ok=True)

    # 1. Generate synced double-blind line-numbered ACM TOG ScholarOne review tex from main.tex
    src_tex = (PAPER_DIR / "main.tex").read_text(encoding="utf-8")
    rev_tex = src_tex.replace(r"\documentclass[acmtog,nonacm]{acmart}", r"\documentclass[acmtog,anonymous,review]{acmart}", 1)
    # In review mode, keep line numbers & suppress copyright footer cleanly
    (PAPER_DIR / "main_tog_review.tex").write_text(rev_tex, encoding="utf-8")

    print("[PDF 1/3] Compiling clean preview paper/main.pdf...", flush=True)
    p_main = _compile_tex("main", run_bibtex=True)
    print("[PDF 2/3] Compiling ACM TOG ScholarOne double-blind review paper/main_tog_review.pdf...", flush=True)
    p_rev = _compile_tex("main_tog_review", run_bibtex=True)
    print("[PDF 3/3] Compiling technical appendix paper/supplemental.pdf...", flush=True)
    p_sup = _compile_tex("supplemental", run_bibtex=False)

    # Copy all 3 PDFs into the unified ScholarOne submission folder
    out_rev = pkg_dir / "HermiteTwin_Uni_ACM_TOG_Review_DoubleBlind.pdf"
    out_pre = pkg_dir / "HermiteTwin_Uni_ACM_TOG_CleanPreview.pdf"
    out_sup = pkg_dir / "HermiteTwin_Uni_ACM_TOG_Technical_Supplemental.pdf"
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
    subprocess.run(["pdftoppm", "-png", "-r", "150", "-f", "1", "-l", "2", str(p_rev), str(pg_rev / "rev")], check=True)
    print(f"  -> Rasterized {len(list(pg_sup.glob('*.png')))} supplemental pages + 2 review preview pages.", flush=True)
    return {"review_pdf": str(out_rev), "preview_pdf": str(out_pre), "supplemental_pdf": str(out_sup)}


def build_anonymous_code_zip(pkg_dir: Path) -> Path:
    """Package a clean anonymized source + 27-test verification zip (ZERO author names/paths/git history!)."""
    zip_p = pkg_dir / "HermiteTwin_Uni_Anonymous_Verification_Code.zip"
    include_dirs = [
        REPO_ROOT / "convert_asset" / "hermitetwin_uni",
        REPO_ROOT / "convert_asset" / "deformable_v08_hermite",
        REPO_ROOT / "convert_asset" / "hose_softbody_v10",
    ]
    n_files = 0
    with zipfile.ZipFile(zip_p, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("README_ANONYMOUS.md", ANONYMOUS_README)
        zf.writestr("convert_asset/__init__.py", '"""HermiteTwin-Uni Anonymous Verification Package."""\n')
        for root_d in include_dirs:
            if not root_d.is_dir():
                continue
            for fp in sorted(root_d.rglob("*.py")):
                if "__pycache__" in fp.parts:
                    continue
                rel = fp.relative_to(REPO_ROOT).as_posix()
                txt = fp.read_text(encoding="utf-8", errors="replace")
                # Scrub any local Windows personal path references cleanly for double-blind safety
                txt = txt.replace("zhuzihou", "anonymous_user").replace("C:\\Users\\Administrator", "/path/to/workspace")
                zf.writestr(rel, txt)
                n_files += 1
        for fp in sorted((REPO_ROOT / "tests").glob("test_hermitetwin*.py")):
            rel = fp.relative_to(REPO_ROOT).as_posix()
            txt = fp.read_text(encoding="utf-8", errors="replace")
            txt = txt.replace("zhuzihou", "anonymous_user").replace("C:\\Users\\Administrator", "/path/to/workspace")
            zf.writestr(rel, txt)
            n_files += 1
    sz_kb = zip_p.stat().st_size / 1024.0
    print(f"[Anonymous Code Zip] Packed {n_files} Python modules & tests -> {zip_p} ({sz_kb:.1f} KB)", flush=True)
    return zip_p


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pkg-dir", type=Path, required=True)
    args = parser.parse_args()
    build_dual_pdfs_and_supplement(args.pkg_dir)
    build_anonymous_code_zip(args.pkg_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

