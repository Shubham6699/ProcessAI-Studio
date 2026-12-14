"""Static checks for the Windows launchers (they can only run on Windows) and a real run of the self-check."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BATS = ["install.bat", "start.bat", "uninstall.bat"]
WINGET_FLAGS = "--silent --accept-package-agreements --accept-source-agreements"
START_MSG = "Keep this window open while using ProcessAI Studio. Close it to stop the app."


def read(name: str) -> str:
    return (ROOT / name).read_bytes().decode("ascii")  # ASCII only: cmd.exe code pages differ between PCs


@pytest.mark.parametrize("name", BATS)
def test_bat_uses_dp0(name):
    assert re.search(r'cd /d "%~dp0"', read(name), re.I)


def test_winget_flags_exact():
    text = read("install.bat")
    installs = [line for line in text.splitlines() if re.search(r"winget\s+install", line, re.I)]
    assert len(installs) >= 2  # Python, Graphviz
    for line in installs:
        assert WINGET_FLAGS in line and " -e " in line and "--id " in line
    for pkg in ("Python.Python.3.12", "Graphviz.Graphviz"):
        assert pkg in text
    assert "ollama" not in text.lower()  # v1.0.0 is Offline rules only; Local AI comes in v2


def test_every_failure_path_pauses():
    text = read("install.bat")
    assert ":fail" in text
    fail_block = text[text.index(":fail"):]
    assert "pause" in fail_block.lower() and "exit /b 1" in fail_block.lower()
    # every error branch jumps to :fail
    for m in re.finditer(r"if errorlevel 1 (.*)", text, re.I):
        if "shortcut" in m.group(1).lower():  # a missing shortcut is only a warning: start.bat still works
            continue
        assert "goto" in m.group(1).lower(), m.group(0)
    done = text[text.index("Done!"):text.index("\n:find_python")].lower()
    assert "pause" in done and "exit /b 0" in done


def test_start_message_exact():
    assert START_MSG in read("start.bat")


def test_start_binds_localhost_and_disables_stats():
    text = read("start.bat")
    assert "--server.address 127.0.0.1" in text and "--browser.gatherUsageStats false" in text
    assert "--server.headless true" in text


@pytest.mark.parametrize("name", BATS)
def test_paths_quoted(name):
    for line in read(name).splitlines():
        for var in ("%~dp0", "%APP%", "%PY%", "%VENV_PY%"):
            for m in re.finditer(re.escape(var), line):
                before = line[: m.start()]
                assert before.count('"') % 2 == 1, f"{name}: unquoted {var}: {line.strip()}"


@pytest.mark.parametrize("name", BATS)
def test_crlf_line_endings(name):
    data = (ROOT / name).read_bytes()
    assert b"\r\n" in data and data.count(b"\n") == data.count(b"\r\n")


@pytest.mark.parametrize("name", BATS)
def test_no_delayed_expansion(name):
    # '!' in a folder name would break delayed expansion
    assert "enabledelayedexpansion" not in read(name).lower()


def test_gitattributes_keeps_crlf():
    assert "*.bat -text" in (ROOT / ".gitattributes").read_text(encoding="utf-8")


def test_shortcut_script_and_icon():
    ps = (ROOT / "scripts" / "windows" / "make_shortcut.ps1").read_text(encoding="utf-8")
    assert "GetFolderPath('Desktop')" in ps and "ProcessAI Studio.lnk" in ps and "processai.ico" in ps
    ico = (ROOT / "assets" / "processai.ico").read_bytes()
    assert ico[:4] == b"\x00\x00\x01\x00"


def test_uninstall_removes_venv_and_shortcut():
    text = read("uninstall.bat")
    assert 'rmdir /s /q ".venv"' in text and "ProcessAI Studio.lnk" in text


def test_selfcheck_runs():
    out = subprocess.run([sys.executable, str(ROOT / "scripts" / "selfcheck.py")], capture_output=True, text=True,
                         cwd=ROOT, timeout=120)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Self-check passed" in out.stdout


# ---- macOS / Linux -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["install.sh", "start.sh", "uninstall.sh"])
def test_shell_scripts_parse_and_use_own_folder(name):
    import shutil
    text = (ROOT / name).read_bytes().decode()
    assert text.startswith("#!/usr/bin/env bash") and 'cd "$(dirname "$0")"' in text and "\r" not in text
    if shutil.which("bash"):  # not on a plain Windows PC
        assert subprocess.run(["bash", "-n", str(ROOT / name)]).returncode == 0


def test_start_sh_binds_localhost():
    text = (ROOT / "start.sh").read_text(encoding="utf-8")
    assert "--server.address 127.0.0.1" in text and "--browser.gatherUsageStats false" in text and START_MSG in text


@pytest.mark.skipif(not os.environ.get("PROCESSAI_SLOW_TESTS"), reason="set PROCESSAI_SLOW_TESTS=1 (installs packages)")
def test_install_sh_end_to_end(tmp_path):
    import shutil
    app = tmp_path / "Process AI (copy)"
    shutil.copytree(ROOT, app, ignore=shutil.ignore_patterns(".venv", ".git", ".superpowers", "__pycache__"))
    env = dict(os.environ)
    first = subprocess.run(["bash", str(app / "install.sh")], capture_output=True, text=True, env=env, timeout=1800)
    assert first.returncode == 0, first.stdout[-3000:] + first.stderr[-3000:]
    assert "Self-check passed" in first.stdout and "Done!" in first.stdout
    again = subprocess.run(["bash", str(app / "install.sh")], capture_output=True, text=True, env=env, timeout=900)
    assert again.returncode == 0 and "Repairing" not in again.stdout
    check = subprocess.run(["bash", str(app / "start.sh"), "--check"], capture_output=True, text=True, timeout=120)
    assert check.returncode == 0 and "Self-check passed" in check.stdout


def test_python_found_without_capturing_console_output():
    # for /f capture garbles non-ASCII user names (code pages), so known install folders are checked first
    # and venv creation never depends on a captured path.
    text = read("install.bat")
    fp = text[text.index("\n:find_python"):text.index("\n:find_dot")]
    assert fp.index("Python312\\python.exe") < fp.index("py -3.12")
    assert "print(sys.executable)" not in text


def test_shortcut_failure_does_not_stop_install():
    text = read("install.bat")
    step = text[text.index("[5/6]"):text.index("[6/6]")]
    assert "goto shortcut_failed" not in step and "goto fail" not in step


def test_winget_flags_variable_not_left_unused():
    assert "WINGET_FLAGS=" not in read("install.bat")


def test_start_relaunch_quotes_own_path():
    # ""%~f0"" leaves the path unquoted for the parent cmd, so a folder like "R&D" would split the command.
    text = read("start.bat")
    assert '""%~f0""' not in text
    assert re.search(r'start "ProcessAI Studio" /min "%~f0"', text)


# ---- v1.0.1: the install never stops because winget fails ----------------------------------------------------

def test_winget_is_optional():
    text = read("install.bat")
    assert "no_winget" not in text and "graphviz_failed" not in text
    assert "HAVE_WINGET" in text


def test_graphviz_private_copy_comes_first_and_failure_is_not_fatal():
    text = read("install.bat")
    step = text[text.index("[3/6]"):text.index("[4/6]")]
    assert step.index("get_graphviz.ps1") < step.index("winget install")  # no admin, no installer that can crash
    assert "goto fail" not in step and "_failed" not in step
    assert 'set "PROCESSAI_ALLOW_NO_GRAPHVIZ=1"' in step
    fd = text[text.index("\n:find_dot"):]
    assert fd.index("tools\\graphviz\\bin\\dot.exe") < fd.index("where dot")


def test_python_has_direct_download_fallback():
    text = read("install.bat")
    step = text[text.index("[2/6]"):text.index("[3/6]")]
    assert step.index("winget install") < step.index("get_python.ps1")
    assert "if not defined HAVE_WINGET goto python_direct" in step


@pytest.mark.parametrize("name,host", [("get_graphviz.ps1", "https://gitlab.com/"),
                                       ("get_python.ps1", "https://www.python.org/ftp/python/3.12.10/")])
def test_download_scripts_check_fingerprint(name, host):
    raw = (ROOT / "scripts" / "windows" / name).read_bytes()
    text = raw.decode("ascii")
    assert b"\r\n" in raw and raw.count(b"\n") == raw.count(b"\r\n")
    assert host in text and "Get-FileHash" in text and "Tls12" in text
    assert re.search(r"\$Sha256 = '[0-9A-F]{64}'", text)
    assert "$args" not in text  # automatic variable in PowerShell


def test_python_installs_for_current_user_without_admin():
    text = (ROOT / "scripts" / "windows" / "get_python.ps1").read_text(encoding="ascii")
    assert "/quiet InstallAllUsers=0" in text


def test_start_bat_adds_private_graphviz_to_path():
    assert 'if exist "%APP%tools\\graphviz\\bin\\dot.exe" set "PATH=%APP%tools\\graphviz\\bin;%PATH%"' in read("start.bat")


def test_find_dot_uses_private_copy(tmp_path, monkeypatch):
    from processai import render
    fake = tmp_path / "dot.exe"
    fake.write_bytes(b"")
    monkeypatch.delenv("GRAPHVIZ_DOT", raising=False)
    monkeypatch.setattr(render, "_APP_DOT", fake)
    assert render.find_dot() == str(fake)


def test_selfcheck_tolerates_missing_graphviz_only_when_allowed(tmp_path):
    env = {**os.environ, "PATH": str(tmp_path), "GRAPHVIZ_DOT": ""}
    script = ("import sys, runpy; sys.argv=['selfcheck']; from processai import render; "
              "render.find_dot = lambda: None; runpy.run_path(r'%s', run_name='__main__')" % (ROOT / "scripts" / "selfcheck.py"))
    strict = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=ROOT, env=env, timeout=120)
    assert strict.returncode == 1 and "Graphviz (dot) was not found" in strict.stdout
    env["PROCESSAI_ALLOW_NO_GRAPHVIZ"] = "1"
    loose = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, cwd=ROOT, env=env, timeout=120)
    assert loose.returncode == 0 and "flowchart downloads are off" in loose.stdout
