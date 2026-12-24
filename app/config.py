"""環境変数から読む設定。

`DEMO_MODE=mock`（既定）では Gemini を呼ばず、`samples/mock/` の固定応答を返す。
`DEMO_MODE=live` のときだけ `GEMINI_API_KEY` を使って Gemini API を呼ぶ。
"""

import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
SAMPLES_DIR = BASE_DIR / "samples"
STATIC_DIR = BASE_DIR / "static"


@dataclass(frozen=True)
class Settings:
    """アプリ全体の設定値。

    Attributes:
        mode: "mock" または "live"。
        model: 使う Gemini のモデル名。
        api_key: Gemini API キー（live のときだけ使う）。
    """

    mode: str
    model: str
    api_key: str | None

    @property
    def is_live(self) -> bool:
        """Gemini API を実際に呼ぶモードかどうかを返す。"""
        return self.mode == "live"


def load_settings() -> Settings:
    """環境変数から設定を読み込む。

    Returns:
        読み込んだ設定。DEMO_MODE が不正な値なら mock とみなす。
    """
    mode = os.getenv("DEMO_MODE", "mock").strip().lower()
    if mode not in ("mock", "live"):
        mode = "mock"
    return Settings(
        mode=mode,
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        api_key=os.getenv("GEMINI_API_KEY") or None,
    )
