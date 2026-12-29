"""Release hygiene: version, privacy settings, no secret templates, samples in place."""

import tomllib
from pathlib import Path

import pytest

import processai

ROOT = Path(__file__).resolve().parents[1]


def test_version_is_1_1_1():
    assert processai.__version__ == "1.1.1"


def test_github_repo_placeholder_defined_once():
    assert processai.GITHUB_REPO.endswith("/ProcessAI-Studio")


def test_usage_stats_disabled():
    cfg = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert cfg["browser"]["gatherUsageStats"] is False


def test_no_secret_templates():
    for name in (".env.example", ".streamlit/secrets.toml.example", "Dockerfile"):
        assert not (ROOT / name).exists(), name


def test_gitignore_covers():
    lines = (ROOT / ".gitignore").read_text(encoding="utf-8").split()
    for entry in (".venv/", "*.key", ".env", ".streamlit/secrets.toml", "out/", "__pycache__/", "dist/", ".superpowers/",
                  "*.pem", "*.p12", "*.pfx", "credentials.json", "secrets.json", "claude_desktop_config.json", ".mcp.json",
                  "*.log", "logs/", "private/"):
        assert entry in lines, entry


def test_samples_dir_exists_with_core_samples():
    assert processai.SAMPLES_DIR == ROOT / "samples"
    for name in ("equipment_return_sop.pdf", "order_fulfilment_routes.csv", "inspection_cell_blueprint.pdf",
                 "employee_onboarding.txt", "purchase_request_policy.docx"):
        assert (processai.SAMPLES_DIR / name).is_file(), name


def test_upload_limits():
    from processai.ingest import LIMITS
    assert (LIMITS.file_mb, LIMITS.total_mb, LIMITS.files) == (25, 200, 20)
    cfg = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert cfg["server"]["maxUploadSize"] == LIMITS.file_mb


def test_file_over_25_mb_is_skipped_with_a_message():
    from processai.ingest import ingest_files
    big = b"1. Step.\n" * (26 * 1024 * 1024 // 9)
    res = ingest_files([("big.txt", big), ("ok.txt", b"1. Do it.")])
    assert any(w.startswith("big.txt") and "25 MB" in w for w in res.warnings)
    assert any(s.filename == "ok.txt" for s in res.sources)


def test_offline_only_release():
    # This release is install-and-run on your own computer: no hosted demo, no cloud AI.
    assert not (ROOT / "docs" / "STREAMLIT_DEMO.md").exists()
    assert not (ROOT / "packages.txt").exists()
    assert "google-genai" not in (ROOT / "requirements.txt").read_text(encoding="utf-8")
    app = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "Gemini" not in app and "PROCESSAI_DEMO" not in app
    import processai.provider as provider
    assert not hasattr(provider, "GeminiProvider")
    for req in ("requirements.txt", "requirements-dev.txt"):
        assert "google" not in (ROOT / req).read_text(encoding="utf-8")


def test_readme_links_relative_files_exist():
    import re
    for doc in ("README.md", "CHANGELOG.md", "docs/ARCHITECTURE.md"):
        text = (ROOT / doc).read_text(encoding="utf-8")
        for target in re.findall(r"\]\(([^)#]+)\)|src=\"([^\"]+)\"", text):
            t = next(x for x in target if x)
            if t.startswith(("http://", "https://", "mailto:")):
                continue
            assert (ROOT / doc).parent.joinpath(t).exists(), f"{doc}: {t}"


def test_readme_mentions_required_notes():
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    for needle in ("More info → Run anyway", "allow this app to make changes", "5–10 minutes",
                   "never leave your computer", "MIT", ".dwg", "Export to PDF", ".doc", ".xls", ".ppt", ".eml",
                   "scanned"):
        assert needle in text, needle


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="needs the git repository (not part of the download zip)")
def test_zip_contents(tmp_path):
    import subprocess
    import sys
    import zipfile
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_release.py"), "--out", str(tmp_path)],
                         capture_output=True, text=True, cwd=ROOT, timeout=120)
    assert out.returncode == 0, out.stderr
    top = f"ProcessAI-Studio-v{processai.__version__}/"
    z = zipfile.ZipFile(tmp_path / f"{top[:-1]}.zip")
    names = z.namelist()
    assert all(n.startswith(top) for n in names)
    for must in ("install.bat", "start.bat", "uninstall.bat", "install.sh", "app.py", "requirements.txt",
                 "samples/equipment_return_sop.pdf", "assets/processai.ico", "README.md", "LICENSE",
                 "mcp_server.py", "requirements-mcp.txt", "MCP.md"):
        assert top + must in names, must
    for n in names:
        assert not any(bad in n for bad in (".venv/", ".git/", "__pycache__", ".superpowers", "docs/superpowers",
                                            "/out/", ".env", "secrets.toml"))
    assert z.read(top + "install.bat").count(b"\r\n") > 10  # Windows line endings survive
