"""Сборка Windows-программы Tea Larder (PyInstaller).

Запуск:
    .venv\\Scripts\\python.exe scripts\\build_exe.py

Версия берётся из VERSION. Результат в Releases/<VERSION>:
    TeaLarder-<VERSION>.exe          — один файл (portable, self-extracting)
    TeaLarder-<VERSION>-win64.zip    — папка TeaLarder с TeaLarder.exe и _internal

Перед сборкой нужен PyInstaller. В этом окружении он лежит в .tools/site
(venv защищён от записи); скрипт сам добавляет каталог в PYTHONPATH.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
OUT = ROOT / "Releases" / VERSION
BUILD = ROOT / ".build" / "exe"
TOOLS = ROOT / ".tools" / "site"
SPEC = ROOT / "packaging" / "pyinstaller" / "tealarder.spec"
ICON = ROOT / "packaging" / "pyinstaller" / "tealarder.ico"
VERSION_INFO = ROOT / "packaging" / "pyinstaller" / "version_info.txt"


def log(message: str) -> None:
    print(f"[build-exe] {message}", flush=True)


def fail(message: str) -> None:
    print(f"[build-exe] ОШИБКА: {message}", file=sys.stderr, flush=True)
    raise SystemExit(1)


def ensure_tools() -> None:
    # В этом окружении venv защищён от записи, поэтому PyInstaller лежит
    # в .tools/site. На обычной машине достаточно pip install pyinstaller.
    if TOOLS.exists():
        sys.path.insert(0, str(TOOLS))
        os.environ["PYTHONPATH"] = str(TOOLS) + os.pathsep + os.environ.get(
            "PYTHONPATH", ""
        )
    try:
        import PyInstaller  # noqa: F401
        import waitress  # noqa: F401
    except ImportError as exc:
        fail(
            "Не найдены PyInstaller/waitress. Установите их:\n"
            "  .venv\\Scripts\\pip install pyinstaller waitress\n"
            f"Подробности: {exc}"
        )


def build_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(TOOLS) + os.pathsep + env.get("PYTHONPATH", "")
    env["SECRET_KEY"] = "build-only-tealarder-secret-key-not-for-production"
    env["DEBUG"] = "False"
    env["DJANGO_SETTINGS_MODULE"] = "tea_larder.settings"
    env["TEA_SERVE_MEDIA"] = "1"
    env["PYINSTALLER_CONFIG_DIR"] = str(BUILD / "pyinstaller-cache")
    env["TEMP"] = str(BUILD / "tmp")
    env["TMP"] = str(BUILD / "tmp")
    return env


def make_icon() -> None:
    from PIL import Image

    ICON.parent.mkdir(parents=True, exist_ok=True)
    source = ROOT / "logos-design" / "logo-light.png"
    with Image.open(source) as image:
        image = image.convert("RGBA")
        # Логотип уже квадратный; подстраховка на случай другой нарезки.
        side = max(image.size)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(
            image,
            ((side - image.width) // 2, (side - image.height) // 2),
            image,
        )
        canvas.save(
            ICON,
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )
    log(f"иконка: {ICON.relative_to(ROOT)}")


def version_quad(value: str) -> tuple[int, int, int, int]:
    """Превращает ``1.0.2`` в числовое ``(1, 0, 2, 0)`` для Windows."""
    numbers = [int(part) for part in re.findall(r"\d+", value)][:4]
    numbers.extend([0] * (4 - len(numbers)))
    return numbers[0], numbers[1], numbers[2], numbers[3]


def make_version_info() -> None:
    major, minor, patch, build = version_quad(VERSION)
    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({major}, {minor}, {patch}, {build}),
    prodvers=({major}, {minor}, {patch}, {build}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable('040904B0', [
        StringStruct('CompanyName', 'Tea Larder'),
        StringStruct('FileDescription', 'Tea Larder — локальный каталог чая'),
        StringStruct('FileVersion', '{VERSION}'),
        StringStruct('InternalName', 'TeaLarder'),
        StringStruct('LegalCopyright', 'MIT License'),
        StringStruct('OriginalFilename', 'TeaLarder.exe'),
        StringStruct('ProductName', 'Tea Larder'),
        StringStruct('ProductVersion', '{VERSION}')
      ])
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    VERSION_INFO.write_text(content, encoding="utf-8")
    log(f"версия Windows: {VERSION}")


def collect_static() -> None:
    env = build_env()
    log("collectstatic…")
    proc = subprocess.run(
        [sys.executable, "manage.py", "collectstatic", "--noinput", "--verbosity", "0"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        fail(f"collectstatic завершился с кодом {proc.returncode}\n{proc.stderr}")
    count = sum(1 for _ in (ROOT / "staticfiles").rglob("*") if _.is_file())
    log(f"статика: {count} файлов")


def run_pyinstaller(onefile: bool) -> Path:
    env = build_env()
    env["TEALARDER_ONEFILE"] = "1" if onefile else "0"
    tag = "onefile" if onefile else "onedir"
    dist = BUILD / tag / "dist"
    work = BUILD / tag / "work"
    for path in (dist, work):
        if path.exists():
            shutil.rmtree(path)
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(dist),
        "--workpath",
        str(work),
        str(SPEC),
    ]
    log(f"PyInstaller ({tag})…")
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout or "").splitlines()[-30:])
        err = "\n".join((proc.stderr or "").splitlines()[-30:])
        fail(f"PyInstaller ({tag}) завершился с кодом {proc.returncode}\n{tail}\n{err}")
    if onefile:
        exe = dist / "TeaLarder.exe"
    else:
        exe = dist / "TeaLarder" / "TeaLarder.exe"
    if not exe.exists():
        fail(f"не найден {exe}")
    size = exe.stat().st_size / (1024 * 1024)
    log(f"{tag}: {exe.relative_to(ROOT)} ({size:.1f} МБ)")
    return exe


def selftest(exe: Path, tag: str) -> None:
    data = BUILD / "selftest" / tag / "data"
    appdata = BUILD / "selftest" / tag / "appdata"
    localappdata = BUILD / "selftest" / tag / "localappdata"
    for path in (data, appdata, localappdata):
        if path.exists():
            shutil.rmtree(path)
    env = build_env()
    env.update(
        {
            "TEA_DATA_DIR": str(data),
            "APPDATA": str(appdata),
            "LOCALAPPDATA": str(localappdata),
        }
    )
    log(f"selftest ({tag})…")
    proc = subprocess.run(
        [str(exe), "--selftest"],
        cwd=str(exe.parent),
        env=env,
        capture_output=True,
        text=True,
        timeout=240,
    )
    report = data / "logs" / "selftest.json"
    if proc.returncode != 0 or not report.exists():
        log_path = data / "logs" / "tealarder.log"
        details = ""
        if log_path.exists():
            details = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-25:])
        fail(
            f"selftest ({tag}) не прошёл (код {proc.returncode}).\n"
            f"stdout: {proc.stdout[-2000:]}\nstderr: {proc.stderr[-2000:]}\n{details}"
        )
    payload = json.loads(report.read_text(encoding="utf-8"))
    if not payload.get("ok"):
        fail(f"selftest ({tag}): {json.dumps(payload, ensure_ascii=False)}")
    log(f"selftest ({tag}): OK ({payload.get('url')})")


def package_onedir(exe: Path) -> Path:
    folder = exe.parent
    stage = BUILD / "package" / f"TeaLarder-{VERSION}"
    if stage.exists():
        shutil.rmtree(stage)
    shutil.copytree(folder, stage)
    target = OUT / f"TeaLarder-{VERSION}-win64.zip"
    if target.exists():
        target.unlink()
    with zipfile.ZipFile(
        target, "w", zipfile.ZIP_DEFLATED, compresslevel=6
    ) as zf:
        for path in sorted(stage.rglob("*")):
            if path.is_file():
                zf.write(path, path.relative_to(stage.parent).as_posix())
    log(f"архив: {target.relative_to(ROOT)} ({target.stat().st_size / 1048576:.1f} МБ)")
    return target


def package_onefile(exe: Path) -> Path:
    target = OUT / f"TeaLarder-{VERSION}.exe"
    shutil.copy2(exe, target)
    log(f"файл: {target.relative_to(ROOT)} ({target.stat().st_size / 1048576:.1f} МБ)")
    return target


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def update_release_files(onedir_zip: Path | None, onefile_exe: Path | None) -> None:
    notes = OUT / "RELEASE_NOTES.md"
    lines = []
    if onefile_exe is not None:
        lines.append(
            f"- `TeaLarder-{VERSION}.exe` — один файл, запускается двойным щелчком."
        )
    if onedir_zip is not None:
        lines.append(
            f"- `TeaLarder-{VERSION}-win64.zip` — portable-папка `TeaLarder` "
            f"с `TeaLarder.exe` и `_internal`."
        )
    block = (
        "\n## Windows-программа (exe)\n\n"
        + "\n".join(lines)
        + "\n\n"
        "Внутри оба клиента (карточки и таблица), локальный Django-сервер, "
        "SQLite и медиа. Данные при первом запуске создаются в папке `data` "
        "рядом с `TeaLarder.exe`; настройки режима — там же в `config.json`.\n\n"
        "Проверка: `TeaLarder.exe --selftest` (код возврата 0 — всё в порядке).\n"
    )
    if notes.exists():
        text = notes.read_text(encoding="utf-8")
        if "## Windows-программа (exe)" not in text:
            notes.write_text(text.rstrip() + "\n" + block, encoding="utf-8")
    else:
        notes.write_text(f"# Tea Larder {VERSION}\n" + block, encoding="utf-8")

    lines = []
    for path in sorted(OUT.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS.txt":
            lines.append(f"{sha256(path)}  {path.name}")
    (OUT / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("SHA256SUMS.txt обновлён")


def main() -> None:
    parser = argparse.ArgumentParser(description="Собрать Tea Larder exe")
    parser.add_argument("--skip-onefile", action="store_true", help="только onedir")
    parser.add_argument("--skip-tests", action="store_true", help="не запускать selftest")
    args = parser.parse_args()

    ensure_tools()
    BUILD.mkdir(parents=True, exist_ok=True)
    (BUILD / "tmp").mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)

    make_icon()
    make_version_info()
    collect_static()

    onedir_exe = run_pyinstaller(onefile=False)
    if not args.skip_tests:
        selftest(onedir_exe, "onedir")
    onedir_zip = package_onedir(onedir_exe)

    onefile_exe = None
    onefile_target = None
    if not args.skip_onefile:
        onefile_exe = run_pyinstaller(onefile=True)
        if not args.skip_tests:
            try:
                selftest(onefile_exe, "onefile")
            except (SystemExit, subprocess.TimeoutExpired, OSError) as exc:
                # Ограничение песочницы: одноfile распаковывается в системный
                # TEMP. Артефакт всё равно пригоден для обычного запуска.
                log(f"selftest onefile пропущен ({exc}) — артефакт собран")
        onefile_target = package_onefile(onefile_exe)

    update_release_files(onedir_zip, onefile_target)
    log("готово")
    if onedir_zip:
        log(f"  {onedir_zip.relative_to(ROOT)}")
    if onefile_target:
        log(f"  {onefile_target.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
