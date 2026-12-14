"""ProcessAI Studio: evidence-backed process models from heterogeneous documents."""

from pathlib import Path

__version__ = "1.0.1"

# The public repository (the only place it is defined).
GITHUB_REPO = "Shubham6699/ProcessAI-Studio"
GITHUB_URL = f"https://github.com/{GITHUB_REPO}"

# Local AI (Ollama) and chat are switched off in v1.0.0: on normal laptops a local model takes many minutes per
# document. The code stays and is tested; set this to True to try it.
LOCAL_AI_ENABLED = False

SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples"
