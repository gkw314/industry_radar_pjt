"""Free-tier startup: migrate before accepting traffic, without external API calls."""

import os
import subprocess
import sys
from pathlib import Path


root = Path(__file__).resolve().parents[1]
subprocess.run(
    [sys.executable, "manage.py", "migrate", "--noinput"],
    cwd=root / "backend",
    check=True,
)
port = int(os.environ.get("PORT", "10000"))
os.execvp("gunicorn", [
    "gunicorn", "--chdir", str(root / "backend"),
    "config.wsgi:application", "--bind", f"0.0.0.0:{port}",
    "--workers", "1", "--threads", "4", "--timeout", "180",
    "--access-logfile", "-", "--error-logfile", "-",
])
