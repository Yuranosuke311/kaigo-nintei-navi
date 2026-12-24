"""公開デモ（静的サイト）を dist/ に組み立てる。

FastAPI の代わりに、ブラウザ内の Python（Pyodide）が app/*.py を動かす形にする。
Pyodide 本体は CDN から一度だけ取得して `.cache/pyodide/` に置き、dist/ にも同梱する
（公開後に CDN の都合でリンクが動かなくならないように）。

使い方: `.venv/Scripts/python.exe scripts/build_static.py`
"""

import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

PYODIDE_VERSION = "314.0.8"
PYODIDE_URL = f"https://cdn.jsdelivr.net/pyodide/v{PYODIDE_VERSION}/full/"
PYODIDE_FILES = (
    "pyodide.mjs",
    "pyodide.asm.mjs",
    "pyodide.asm.wasm",
    "python_stdlib.zip",
    "pyodide-lock.json",
    "pydantic-2.12.5-py3-none-any.whl",
    "pydantic_core-2.41.5-cp314-cp314-pyemscripten_2026_0_wasm32.whl",
    "typing_extensions-4.15.0-py3-none-any.whl",
    "annotated_types-0.7.0-py3-none-any.whl",
    "typing_inspection-0.4.2-py3-none-any.whl",
)
# ブラウザで動かす Python（main.py は FastAPI 用なので入れない）
PY_MODULES = (
    "__init__.py",
    "config.py",
    "schema.py",
    "navigator.py",
    "prompts.py",
    "rule_extractor.py",
    "extractor.py",
    "planner.py",
    "service.py",
    "web_bridge.py",
)

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
CACHE = ROOT / ".cache" / "pyodide" / PYODIDE_VERSION


def fetch_pyodide() -> None:
    """Pyodide の必要なファイルを `.cache/` に取得する（あれば取得しない）。"""
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in PYODIDE_FILES:
        target = CACHE / name
        if target.exists():
            continue
        print(f"取得: {name}")
        with urllib.request.urlopen(PYODIDE_URL + name, timeout=60) as resp:  # noqa: S310  固定の https URL
            target.write_bytes(resp.read())


def build_python_zip(path: Path) -> None:
    """app/*.py とサンプルの固定応答・画像を zip にまとめる。"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in PY_MODULES:
            zf.write(ROOT / "app" / name, f"app/{name}")
        for f in sorted((ROOT / "samples" / "mock").glob("ocr_*.json")):
            zf.write(f, f"samples/mock/{f.name}")
        for f in sorted((ROOT / "samples" / "images").glob("*.png")):
            zf.write(f, f"samples/images/{f.name}")


def build_index() -> str:
    """index.html に、Pyodide を読み込む local_api.js を足す。"""
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    inject = '<script src="/static/local_api.js"></script>\n  <script src="/static/app.js"></script>'
    marker = '<script src="/static/app.js"></script>'
    if marker not in html:
        sys.exit("index.html に app.js の読み込みが見つかりません")
    return html.replace(marker, inject)


def main() -> None:
    """dist/ を作り直す。"""
    fetch_pyodide()
    if DIST.exists():
        shutil.rmtree(DIST)
    shutil.copytree(ROOT / "static", DIST / "static")
    shutil.copy(ROOT / "web" / "local_api.js", DIST / "static" / "local_api.js")
    shutil.copytree(ROOT / "samples" / "images", DIST / "samples" / "images")
    shutil.copytree(CACHE, DIST / "pyodide")
    (DIST / "py").mkdir()
    build_python_zip(DIST / "py" / "app.zip")
    (DIST / "index.html").write_text(build_index(), encoding="utf-8")
    total = sum(f.stat().st_size for f in DIST.rglob("*") if f.is_file())
    print(f"dist/ を作りました（{total / 1024 / 1024:.1f} MB）")


if __name__ == "__main__":
    main()
