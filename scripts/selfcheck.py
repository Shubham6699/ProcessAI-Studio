"""Quick post-install check: libraries import and Graphviz can draw. Used by install.bat and install.sh."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main() -> int:
    problems = []
    try:
        import langgraph  # noqa: F401
        import streamlit  # noqa: F401

        import processai
    except Exception as exc:  # pragma: no cover - shown to the user
        print(f"  Problem: a library is missing ({exc}).")
        return 1
    from processai.render import find_dot, render

    if not find_dot():
        if os.environ.get("PROCESSAI_ALLOW_NO_GRAPHVIZ") == "1":  # install.bat already warned; the app still works
            print("  Note: Graphviz is missing, so PDF/SVG/PNG flowchart downloads are off.")
        else:
            problems.append("Graphviz (dot) was not found.")
    else:
        try:
            svg = render('digraph { "Start" -> "Done" }', "svg")
            if b"<svg" not in svg:
                problems.append("Graphviz did not produce a picture.")
        except Exception as exc:
            problems.append(f"Graphviz failed ({exc.__class__.__name__}).")
    from processai.diagram import ocr_available

    if not ocr_available():
        print("  Note: offline text recognition (OCR) is not available; images and scans will be skipped.")
    for p in problems:
        print(f"  Problem: {p}")
    if problems:
        return 1
    print(f"  Self-check passed (ProcessAI Studio v{processai.__version__}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
