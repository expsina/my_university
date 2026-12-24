# /// script
# requires-python = ">=3.13,<3.14"
# dependencies = []
# ///
"""Установка окружения и Git-фильтра в текущем клоне через uv run bootstrap.py."""

import os
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    root = Path(__file__).resolve().parent
    if not shutil.which("git"):
        sys.exit("Установите Git и повторите запуск.")
    if not (root / ".git").exists():
        sys.exit("Для настройки nbstripout нужна копия проекта, полученная через git clone.")

    # uv запускает сам скрипт в отдельном временном окружении.
    os.environ.pop("VIRTUAL_ENV", None)
    os.environ["UV_PROJECT_ENVIRONMENT"] = str(root / ".venv")
    subprocess.run(["uv", "sync", "--locked", "--all-groups"], cwd=root, check=True)
    nbstripout = ["uv", "run", "--no-sync", "nbstripout"]
    subprocess.run(
        [*nbstripout, "--install", "--attributes", ".gitattributes"], cwd=root, check=True
    )
    subprocess.run([*nbstripout, "--is-installed"], cwd=root, check=True)
    print("Окружение готово. Фильтр nbstripout включён для этого клона.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
