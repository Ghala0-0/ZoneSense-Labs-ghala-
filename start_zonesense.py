"""Local ZoneSense launcher. Reuses working dependencies without deleting data."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
CHECK = "import flask, sqlalchemy, dotenv; from zonesense.app import create_app"


def usable(executable: Path, env: dict[str, str]) -> bool:
    if not executable.is_file():
        return False
    try:
        result = subprocess.run(
            [str(executable), "-c", CHECK],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, timeout=30,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def choose_runtime() -> tuple[Path, dict[str, str]]:
    """Prefer a Windows virtualenv, then installed or existing project packages."""
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONUNBUFFERED"] = "1"
    env.setdefault("HOST", "127.0.0.1")
    env.setdefault("PORT", "5000")
    current = Path(sys.executable)

    candidates = [
        ROOT / ".venv-win" / "Scripts" / "python.exe",
        ROOT / ".venv" / "Scripts" / "python.exe",
        current,
    ]
    for candidate in candidates:
        if usable(candidate, env):
            return candidate, env

    # Older copies of this project include a Linux-format venv with reusable
    # pure-Python dependencies. Only use it when imports actually succeed.
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    existing = ROOT / ".venv" / "lib" / version / "site-packages"
    if existing.is_dir():
        existing_env = {**env, "PYTHONPATH": str(existing)}
        if usable(current, existing_env):
            return current, existing_env

    # A fresh download does not include machine-specific virtual environments.
    # Set up a separate Windows environment; leave every existing file intact.
    print("Installing ZoneSense dependencies (first launch only)...", flush=True)
    target = ROOT / ".venv-win"
    subprocess.run([str(current), "-m", "venv", str(target)], cwd=ROOT, env=env, check=True)
    python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run([str(python), "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")],
                   cwd=ROOT, env=env, check=True)
    if not usable(python, env):
        raise RuntimeError("Python dependencies could not be loaded.")
    return python, env


def main() -> int:
    if sys.version_info < (3, 11):
        print("ZoneSense requires Python 3.11 or newer.", file=sys.stderr)
        return 1
    try:
        python, env = choose_runtime()
        print(f"Python: {python}", flush=True)
        if "--check" in sys.argv:
            return subprocess.call(
                [str(python), "-c",
                 "from zonesense.app import create_app; "
                 "app=create_app({'TESTING':True,'DATABASE_URL':'sqlite:///:memory:','ENABLE_SIMULATOR':False}); "
                 "assert app.test_client().get('/').status_code==200; "
                 "print('ZoneSense is ready.')"],
                cwd=ROOT, env=env,
            )
        return subprocess.call([str(python), "-u", str(ROOT / "run.py")], cwd=ROOT, env=env)
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Could not start ZoneSense: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
