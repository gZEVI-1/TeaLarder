"""Сборка установщика Tea Larder через Inno Setup.

Запуск после ``scripts/build_exe.py --skip-onefile``:

    .venv\\Scripts\\python.exe scripts\\build_installer.py

Берёт готовую onedir-сборку из ``.build/exe/onedir/dist/TeaLarder`` и
кладёт ``TeaLarder-<VERSION>-setup.exe`` в ``Releases/<VERSION>``.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
OUT = ROOT / "Releases" / VERSION
BUILD_DIR = ROOT / ".build" / "exe" / "onedir" / "dist" / "TeaLarder"
ISS = ROOT / "packaging" / "inno" / "tealarder.iss"


def log(message: str) -> None:
    print(f"[build-installer] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[build-installer] ОШИБКА: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def find_iscc() -> str:
    explicit = os.getenv("INNO_SETUP_ISCC", "").strip()
    if explicit and Path(explicit).is_file():
        return explicit
    found = shutil.which("ISCC") or shutil.which("ISCC.exe")
    if found:
        return found

    candidates = [
        ROOT / ".tools" / "inno6" / "{app}" / "ISCC.exe",
        Path(os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 6"
        / "ISCC.exe",
        Path(os.getenv("ProgramFiles", r"C:\Program Files"))
        / "Inno Setup 6"
        / "ISCC.exe",
        Path(os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        / "Inno Setup 7"
        / "ISCC.exe",
        Path(os.getenv("ProgramFiles", r"C:\Program Files"))
        / "Inno Setup 7"
        / "ISCC.exe",
        Path.home() / "scoop" / "shims" / "iscc.exe",
        Path.home() / "scoop" / "apps" / "inno-setup" / "current" / "ISCC.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    fail(
        "не найден Inno Setup (ISCC.exe). Установите:\n"
        "  scoop install inno-setup\n"
        "или https://jrsoftware.org/isdl.php"
    )
    return ""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def version_quad(value: str) -> str:
    """Числовая версия для VERSIONINFO: ``1.0.3alpha`` → ``1.0.3.0``."""
    numbers = [int(part) for part in re.findall(r"\d+", value)][:4]
    numbers.extend([0] * (4 - len(numbers)))
    return ".".join(str(number) for number in numbers)


def update_notes() -> None:
    notes = OUT / "RELEASE_NOTES.md"
    block = (
        "\n## Установщик\n\n"
        f"- `TeaLarder-{VERSION}-setup.exe` — установщик с деинсталлятором.\n"
        "- Ставит `TeaLarder.exe`, `_internal`, шаблоны и статику.\n"
        "- База, медиа, журналы и `config.json` лежат в `data` внутри папки "
        "установки, а не в `%APPDATA%`/`%LOCALAPPDATA%`.\n"
        "- При первом запуске данные старой portable-версии переносятся "
        "из `%LOCALAPPDATA%\\TeaLarder`.\n"
        "- При удалении установщик спросит, удалять ли папку `data`.\n"
    )
    if notes.exists():
        text = notes.read_text(encoding="utf-8")
        if "## Установщик" not in text:
            notes.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    else:
        notes.write_text(f"# Tea Larder {VERSION}\n" + block, encoding="utf-8")


def update_checksums() -> None:
    lines = []
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            lines.append(f"{sha256(path)}  {path.name}")
    (OUT / "SHA256SUMS.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def main() -> None:
    if not (BUILD_DIR / "TeaLarder.exe").is_file():
        fail(
            f"не найдена onedir-сборка: {BUILD_DIR / 'TeaLarder.exe'}\n"
            "Сначала выполните: .venv\\Scripts\\python.exe scripts\\build_exe.py --skip-onefile"
        )
    OUT.mkdir(parents=True, exist_ok=True)
    iscc = find_iscc()
    log(f"Inno Setup: {iscc}")
    command = [
        iscc,
        f"/DMyAppVersion={VERSION}",
        f"/DMyAppVersionQuad={version_quad(VERSION)}",
        str(ISS),
    ]
    proc = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout or "").splitlines()[-40:])
        err = "\n".join((proc.stderr or "").splitlines()[-40:])
        fail(f"ISCC завершился с кодом {proc.returncode}\n{tail}\n{err}")
    log((proc.stdout or "").strip())

    setup = OUT / f"TeaLarder-{VERSION}-setup.exe"
    if not setup.is_file():
        fail(f"установщик не найден: {setup}")
    update_notes()
    update_checksums()
    size = setup.stat().st_size / (1024 * 1024)
    log(f"готово: {setup.relative_to(ROOT)} ({size:.1f} МБ)")
    log(f"SHA256: {sha256(setup)}")


if __name__ == "__main__":
    main()
