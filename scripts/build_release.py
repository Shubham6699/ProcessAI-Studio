"""Build the release ZIP from the committed files only (git archive), e.g. dist/ProcessAI-Studio-v1.0.0.zip.

Internal working notes (docs/superpowers) are left out; everything else that is committed goes in.
"""

import argparse
import io
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from processai import __version__  # noqa: E402

EXCLUDE = ("docs/superpowers/",)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist"))
    args = ap.parse_args()
    name = f"ProcessAI-Studio-v{__version__}"
    raw = subprocess.run(["git", "archive", "--format=zip", f"--prefix={name}/", "HEAD"], cwd=ROOT,
                         capture_output=True, check=True).stdout
    src = zipfile.ZipFile(io.BytesIO(raw))
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            rel = info.filename[len(name) + 1:]
            if any(rel.startswith(e) for e in EXCLUDE):
                continue
            z.writestr(info, src.read(info.filename))
    print(f"wrote {target} ({target.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
