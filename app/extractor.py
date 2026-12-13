"""発話と写真から申請書の項目を取り出す。

Gemini に任せるのは「書いてあること・言ったことを項目に写し、引用を添える」ことだけ。
次に何を聞くか、何が足りないかはルール（navigator.py）が決める。

- mock: 発話は決まったルールで読む（`rule_extractor.py`）。写真は架空のサンプル画像だけを
  `samples/mock/` の固定 JSON で読む（API キー不要）
- live: Gemini API を呼ぶ（`DEMO_MODE=live` のときだけ）
"""

import json
import re
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, Field

from app.config import SAMPLES_DIR, Settings
from app.rule_extractor import extract_by_rules
from app.schema import FIELD_BY_KEY, SLOT_BY_ID, Extracted, SlotDef

MOCK_DIR = SAMPLES_DIR / "mock"
_DATE_TOKEN = re.compile(r"\{\{today([+-]\d+)?\}\}")
MOCK_UPLOAD_NOTE = (
    "公開デモでは、写真の読み取りは架空のサンプル画像だけです（送った写真はどこにも保存していません）。"
    "本番モードでは Gemini が読み取ります。"
)


class ExtractionResult(BaseModel):
    """抽出の結果。Gemini の構造化出力にも使う。"""

    items: list[Extracted] = Field(default_factory=list)
    reply: str = Field(default="", description="相手の話を受け止める短いひとこと（1〜2文）")
    photo_label: str = Field(default="", description="写真の書類の種類")
    note: str = Field(default="", description="読み取れなかった点などの補足")


class ExtractorError(RuntimeError):
    """抽出に失敗したときの例外。"""


def _render_dates(text: str, today: date) -> str:
    """モック JSON の `{{today+N}}` を日付（YYYY-MM-DD）に置き換える。"""

    def repl(m: re.Match[str]) -> str:
        offset = int(m.group(1) or 0)
        return (today + timedelta(days=offset)).isoformat()

    return _DATE_TOKEN.sub(repl, text)


def _load_mock(name: str, today: date) -> ExtractionResult:
    """`samples/mock/{name}.json` を読み、日付を埋めて返す。"""
    path = MOCK_DIR / f"{name}.json"
    if not path.exists():
        return ExtractionResult()
    raw = _render_dates(path.read_text(encoding="utf-8"), today)
    return ExtractionResult.model_validate(json.loads(raw))


def _fields_spec(keys: tuple[str, ...] | list[str]) -> str:
    """プロンプトに入れる項目一覧を作る。"""
    return "\n".join(f"- {k}: {FIELD_BY_KEY[k].label}（{FIELD_BY_KEY[k].section}）" for k in keys)


_CHAT_SYSTEM = """\
あなたは、要介護認定の申請書を家族が下書きするのを手伝う聞き取り係です。
仕事は、家族の発話から申請書の項目に当てはまる情報を取り出すことだけです。

守ること:
- 発話にはっきり出てきた情報だけを取り出す。推測で埋めない。わからない項目は items に入れない
- quote には、根拠になった発話の一部をそのまま入れる
- 日付は今日（{today}）を基準に YYYY-MM-DD に直す。「4週間後」などは計算してよい
- applicant_relation は「申請者から見た本人との関係」ではなく「本人から見た申請者」で書く（例：母の申請を子がする → 子）
- 要介護度の見込み、使うべきサービス、病状の評価は絶対に言わない
- reply は家族の話を受け止める1〜2文。質問はしない（次の質問は別の仕組みが出す）
"""

_PHOTO_SYSTEM = """\
あなたは、書類の写真から申請書の項目を写し取る係です。
- 写真に印字・手書きされている文字だけを使う。読めない・写っていない項目は items に入れない
- quote には、写真の中の文字をそのまま入れる
- 日付は YYYY-MM-DD に直す（和暦は西暦に直す）
- photo_label には書類の種類（例：介護保険被保険者証、診察券）を入れる
- 写真が申請に関係ない書類なら items を空にし、note にその旨を書く
"""


def _call_gemini(settings: Settings, contents: list[Any], system: str) -> ExtractionResult:
    """Gemini を呼んで構造化出力を受け取る。

    Args:
        settings: 設定。
        contents: Gemini に渡す内容。
        system: システム指示。

    Returns:
        抽出結果。

    Raises:
        ExtractorError: キーがない、または呼び出しに失敗したとき。
    """
    if not settings.api_key:
        raise ExtractorError("GEMINI_API_KEY が設定されていません")
    # live のときだけ読み込む（mock では SDK の初期化もしない）
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=settings.api_key)
    try:
        resp = client.models.generate_content(
            model=settings.model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=ExtractionResult,
                temperature=0.1,
                thinking_config=types.ThinkingConfig(thinking_budget=0),
            ),
        )
    except Exception as exc:  # SDK の例外の型が多いため、まとめて包む
        raise ExtractorError(f"Gemini の呼び出しに失敗しました: {exc}") from exc
    parsed = resp.parsed
    if isinstance(parsed, ExtractionResult):
        return parsed
    try:
        return ExtractionResult.model_validate_json(resp.text or "{}")
    except ValueError as exc:
        raise ExtractorError("Gemini の応答を JSON として読めませんでした") from exc


def extract_from_message(settings: Settings, slot: SlotDef, message: str, today: date) -> ExtractionResult:
    """発話から項目を取り出す。

    Args:
        settings: 設定。
        slot: いま聞いている質問。
        message: 家族の発話。
        today: 今日の日付（相対的な日付の基準）。

    Returns:
        抽出結果。live では申請書の全項目を対象にし、質問以外の情報も拾う。
        mock ではいまの質問の項目だけを、ルールで読める範囲で返す。
    """
    if not settings.is_live:
        items, reply = extract_by_rules(slot, message, today)
        return ExtractionResult(items=items, reply=reply)
    keys = [k for k in FIELD_BY_KEY if k != "my_number"]
    prompt = (
        f"いまの質問: {slot.question}\n"
        f"特に埋めたい項目: {', '.join(slot.fills)}\n\n"
        f"取り出してよい項目:\n{_fields_spec(keys)}\n\n"
        f"家族の発話:\n「{message}」"
    )
    return _call_gemini(settings, [prompt], _CHAT_SYSTEM.format(today=today.isoformat()))


def extract_from_photo(
    settings: Settings,
    slot_id: str,
    image: bytes | None,
    mime_type: str,
    sample_id: str,
    today: date,
) -> ExtractionResult:
    """書類の写真から項目を取り出す。

    Args:
        settings: 設定。
        slot_id: いま聞いている質問の ID。
        image: 画像のバイト列。サンプル画像を使うときは None でもよい。
        mime_type: 画像の MIME タイプ。
        sample_id: サンプル画像の ID（モックの応答を選ぶのに使う）。空なら利用者の写真。
        today: 今日の日付。

    Returns:
        抽出結果。
    """
    slot = SLOT_BY_ID.get(slot_id)
    if not settings.is_live:
        if not sample_id:
            # 利用者の写真は読まない（固定 JSON を返すと、別の書類の値が入ってしまう）
            return ExtractionResult(note=MOCK_UPLOAD_NOTE)
        return _load_mock(f"ocr_{sample_id}", today)
    if image is None:
        raise ExtractorError("画像がありません")
    from google.genai import types

    keys = [k for k in FIELD_BY_KEY if k != "my_number"]
    target = ", ".join(slot.fills) if slot else "なし"
    prompt = (
        f"特に読み取りたい項目: {target}\n\n読み取ってよい項目:\n{_fields_spec(keys)}\n\n"
        "診察券の場合、医療機関名・診療科・所在地・電話番号・最後の受診日を読む。"
    )
    contents = [types.Part.from_bytes(data=image, mime_type=mime_type), prompt]
    return _call_gemini(settings, contents, _PHOTO_SYSTEM)
