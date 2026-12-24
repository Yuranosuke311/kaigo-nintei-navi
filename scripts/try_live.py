"""live モード（Gemini）で、架空データの聞き取りを最後まで通す。料金がかかる。

使い方:
    DEMO_MODE=live uv run --no-project --python .venv/Scripts/python.exe \
        --env-file .env python scripts/try_live.py [--runs 3] [--interval 4]

実行前に README のコスト見積もりで承認を取ること。例文と架空の見本画像だけを送る。
同じ流れをモックで通した結果を正解とみなし、項目ごとに比べる。
そのあと、ルール抽出のテストの言い換え（人が付けた正解つき）も読ませて比べる。
"""

import argparse
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google.genai import models as genai_models  # noqa: E402

from app import service  # noqa: E402
from app.extractor import ExtractorError, extract_from_message  # noqa: E402
from app.schema import (  # noqa: E402
    SLOT_BY_ID,
    ApplyRequest,
    ChatRequest,
    Extracted,
    NaviResponse,
    SkipRequest,
)
from tests.test_rule_extractor import CASES, TODAY  # noqa: E402

MAX_CALLS = 30
MAX_STEPS = 15
PRICE_IN = 0.30 / 1_000_000
PRICE_OUT = 2.50 / 1_000_000


class Recorder:
    """Gemini の呼び出し回数・使用トークン・応答時間を記録し、間隔と上限を守らせる。"""

    def __init__(self, interval: float) -> None:
        """generate_content を、記録つきのものに差し替える。

        Args:
            interval: 呼び出しの間隔（秒）。
        """
        self.calls = 0
        self.tokens_in = 0
        self.tokens_out = 0
        self.seconds: list[float] = []
        self._last = 0.0
        original = genai_models.Models.generate_content

        def wrapped(models: genai_models.Models, **kwargs: Any) -> Any:
            if self.calls >= MAX_CALLS:
                raise RuntimeError(f"呼び出しが上限の {MAX_CALLS} 回に達しました")
            time.sleep(max(0.0, self._last + interval - time.monotonic()))
            self.calls += 1
            self._last = began = time.monotonic()
            response = original(models, **kwargs)
            self.seconds.append(time.monotonic() - began)
            usage = response.usage_metadata
            if usage:
                self.tokens_in += usage.prompt_token_count or 0
                self.tokens_out += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
            return response

        genai_models.Models.generate_content = wrapped


def run_flow() -> tuple[dict[str, str], bool]:
    """例文と見本画像で、聞き取りを最後まで通す。

    Returns:
        項目ごとの値と、最後まで進んだかどうか。
    """
    r: NaviResponse = service.start()
    for _ in range(MAX_STEPS):
        if r.done or r.next is None:
            break
        slot = SLOT_BY_ID[r.next.slot]
        before = r.next.slot
        if slot.kind == "photo":
            ocr = service.ocr(slot.slot_id, sample_id=slot.sample_id)
            items = [Extracted(key=i.key, value=i.value, quote=i.quote) for i in ocr.items]
            r = service.apply_photo(ApplyRequest(state=r.state, items=items, photo_label=ocr.photo_label))
        else:
            message = slot.choices[0] if slot.kind == "choice" else slot.example
            r = service.chat(ChatRequest(state=r.state, message=message))
        if not r.done and r.next is not None and r.next.slot == before:
            print(f"  ! 「{before}」が埋まらず、後回しにしました")
            r = service.skip(SkipRequest(state=r.state))
    return {key: field.value for key, field in r.state.fields.items()}, r.done


def run_phrases(limit: int) -> None:
    """言い換えの発話を等間隔に選んで読ませ、正解の項目と比べて表示する。

    Args:
        limit: 読ませる数。
    """
    cases = [c for c in CASES if c[2]]
    total = same = 0
    for i in range(min(limit, len(cases))):
        slot_id, message, want = cases[i * len(cases) // min(limit, len(cases))]
        try:
            result = extract_from_message(service.settings, SLOT_BY_ID[slot_id], message, TODAY)
        except ExtractorError as exc:
            print(f"  ! 失敗: {str(exc)[:120]}")
            continue
        got = {item.key: item.value for item in result.items}
        # 「今の状況」は自由な文なので、値は比べない
        diff = {k: (v, got.get(k)) for k, v in want.items() if k != "current_status" and got.get(k) != v}
        extra = {k: v for k, v in got.items() if k not in want}
        checked = [k for k in want if k != "current_status"]
        total += len(checked)
        same += len(checked) - len(diff)
        print(f"  {'o' if not diff else 'x'} {message}")
        if diff:
            print(f"      （正解, Gemini）: {diff}")
        if extra:
            print(f"      正解にない項目: {extra}")
    print(f"  言い換えの一致: {same}/{total} 項目")


def main() -> int:
    """聞き取りを通し、モックとの差・応答時間・実費を表示する。

    Returns:
        終了コード。Gemini の呼び出しに失敗したら 1。
    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--phrases", type=int, default=0, help="言い換えの発話を読ませる数")
    parser.add_argument("--interval", type=float, default=4.0)
    args = parser.parse_args()
    live = service.settings
    if not live.is_live or not live.api_key:
        print("DEMO_MODE=live と GEMINI_API_KEY が必要です（Gemini は呼んでいません）")
        return 2
    service.settings = replace(live, mode="mock")
    want, _ = run_flow()
    service.settings = live
    recorder = Recorder(args.interval)
    print(f"モデル: {live.model} / {args.runs} 回")
    code = 0
    for n in range(1, args.runs + 1):
        print(f"--- {n} 回目")
        try:
            got, done = run_flow()
        except service.ServiceError as exc:
            print(f"  ! 失敗: {exc.detail[:300]}")
            code = 1
            continue
        same = sum(1 for key, value in want.items() if got.get(key) == value)
        print(f"  最後まで進んだ: {'はい' if done else 'いいえ'} / 一致 {same}/{len(want)} 項目")
        for key in sorted(want.keys() | got.keys()):
            if want.get(key) != got.get(key):
                print(f"    {key}: 正解 {want.get(key)!r} / Gemini {got.get(key)!r}")
    if args.phrases:
        print("--- 言い換え")
        run_phrases(args.phrases)
    if recorder.seconds:
        mean = sum(recorder.seconds) / len(recorder.seconds)
        print(f"\n応答時間: 平均 {mean:.1f}秒・最大 {max(recorder.seconds):.1f}秒")
    cost = recorder.tokens_in * PRICE_IN + recorder.tokens_out * PRICE_OUT
    print(f"呼び出し {recorder.calls} 回・入力 {recorder.tokens_in}・出力 {recorder.tokens_out} トークン（思考を含む）")
    print(f"有料枠での費用: ${cost:.4f}")
    return code


if __name__ == "__main__":
    sys.exit(main())
