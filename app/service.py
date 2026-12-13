"""API の中身。FastAPI に依存しない関数として書く。

`app/main.py`（FastAPI）と、公開デモでブラウザ内の Python（Pyodide）から呼ぶ
`web/local_api.js` の両方が、ここを通る。どちらでも同じルールが動く。
"""

from datetime import date

from app import navigator as nav
from app.config import SAMPLES_DIR, load_settings
from app.extractor import ExtractorError, extract_from_message, extract_from_photo
from app.planner import build_ics, build_plan, today_jst
from app.schema import (
    FIELD_BY_KEY,
    SLOT_BY_ID,
    ApplyRequest,
    ChatRequest,
    Extracted,
    ExtractedView,
    IcsRequest,
    NaviResponse,
    NaviState,
    OcrResponse,
    PlanResponse,
    SkipRequest,
    Source,
)

SAMPLE_IMAGES: dict[str, tuple[str, str]] = {
    "kaigo_card": ("介護保険被保険者証", "images/kaigo_card.png"),
    "shinsatsuken": ("診察券", "images/shinsatsuken.png"),
}
MAX_IMAGE_BYTES = 8 * 1024 * 1024
NOT_HEARD = (
    "ごめんなさい、うまく聞き取れませんでした。言い方を変えるか、「あとで確認する」を押してください。"
    "（「例文を入れる」で言い方の例を見られます）"
)

settings = load_settings()


class ServiceError(Exception):
    """利用者に返すエラー。HTTP の状態コードに対応させる。"""

    def __init__(self, status: int, detail: str) -> None:
        """状態コードと、利用者に見せる説明を持たせる。"""
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _finish(
    state: NaviState,
    replies: list[str],
    today: date,
    extracted: list[ExtractedView] | None = None,
    guarded: bool = False,
) -> NaviResponse:
    """ルールを当て、次の質問を決めて応答を作る。"""
    nav.apply_rules(state, today)
    slot = nav.next_slot(state, today)
    common = {"state": state, "replies": replies, "extracted": extracted or [], "guarded": guarded}
    if slot is None:
        state.slot = "done"
        replies.append("申請書に書く項目がそろいました。「申請書の下書きと次にやることを作る」を押してください。")
        return NaviResponse(**common, done=True)
    state.slot = slot.slot_id
    return NaviResponse(**common, next=nav.question_for(slot, state))


def get_config() -> dict[str, str]:
    """動作モードとモデル名を返す（画面のバッジ用）。"""
    return {"mode": settings.mode, "model": settings.model}


def start() -> NaviResponse:
    """聞き取りを始める。最初の質問を返す。"""
    return _finish(
        NaviState(),
        [
            "突然のことで大変でしたね。要介護認定の申請に必要なことを、ひとつずつ一緒にそろえていきます。",
            "要介護度の判定は市区町村が行います。このナビは、申請書の下書きと次にやることの整理までをお手伝いします。",
        ],
        today_jst(),
    )


def chat(req: ChatRequest) -> NaviResponse:
    """家族の発話を受け取り、項目を取り出して次の質問を返す。

    Args:
        req: 状態と発話。

    Returns:
        受け止めのひとこと、取り出した項目、次の質問。

    Raises:
        ServiceError: 発話が空、または抽出に失敗したとき。
    """
    today = today_jst()
    state = req.state
    message = req.message.strip()
    if not message:
        raise ServiceError(400, "発話が空です")
    slot = nav.current_slot(state)
    if nav.is_guarded(message):
        return _finish(state, [nav.GUARD_REPLY], today, guarded=True)
    state.turn += 1
    ref = f"発話{state.turn}"
    if slot.kind == "choice":
        value = nav.resolve_choice(slot, message)
        applied = nav.merge(
            state,
            [Extracted(key=slot.fills[0], value=value, quote=message)],
            Source(type="choice", ref=ref),
            slot,
        )
        return _finish(state, ["わかりました。"], today, extracted=applied)
    try:
        result = extract_from_message(settings, slot, message, today)
    except ExtractorError as exc:
        raise ServiceError(502, str(exc)) from exc
    # Gemini が発話を言い換えて引用したときは、発話全体を根拠にする
    items = [i if i.quote and i.quote in message else i.model_copy(update={"quote": message}) for i in result.items]
    applied = nav.merge(state, items, Source(type="utterance", ref=ref), slot)
    replies = [result.reply] if result.reply else []
    if not applied:
        replies.append(NOT_HEARD)
        return NaviResponse(state=state, replies=replies, next=nav.question_for(slot, state))
    return _finish(state, replies, today, extracted=applied)


def ocr(slot: str, sample_id: str = "", image: bytes | None = None, mime: str = "image/png") -> OcrResponse:
    """書類の写真を読み取る。まだ状態には反映しない（人が確認してから apply で反映）。

    Args:
        slot: いま聞いているスロットの ID。
        sample_id: 架空のサンプル画像を使うときの ID。
        image: 利用者が送った画像。サンプルを使うときは None。
        mime: 画像の MIME タイプ。

    Returns:
        読み取った項目と引用。

    Raises:
        ServiceError: 画像がない・大きすぎる・画像でない、または読み取りに失敗したとき。
    """
    image_url = ""
    if image is not None:
        if len(image) > MAX_IMAGE_BYTES:
            raise ServiceError(413, "画像が大きすぎます（8MB まで）")
        if not mime.startswith("image/"):
            raise ServiceError(400, "画像ファイルを選んでください")
        sample_id = ""
    elif sample_id in SAMPLE_IMAGES:
        image = (SAMPLES_DIR / SAMPLE_IMAGES[sample_id][1]).read_bytes()
        image_url = f"/samples/{SAMPLE_IMAGES[sample_id][1]}"
    else:
        raise ServiceError(400, "画像がありません")
    try:
        result = extract_from_photo(settings, slot, image, mime, sample_id, today_jst())
    except ExtractorError as exc:
        raise ServiceError(502, str(exc)) from exc
    items = [
        ExtractedView(key=i.key, label=FIELD_BY_KEY[i.key].label, value=i.value, quote=i.quote)
        for i in result.items
        if i.key in FIELD_BY_KEY and i.key != "my_number" and i.value.strip()
    ]
    label = result.photo_label or (SAMPLE_IMAGES[sample_id][0] if sample_id else "送った写真")
    return OcrResponse(photo_label=label, items=items, note=result.note, image_url=image_url)


def apply_photo(req: ApplyRequest) -> NaviResponse:
    """人が確認した写真の読み取り結果を反映する。

    Args:
        req: 状態、反映する項目、写真の種類。

    Returns:
        次の質問。
    """
    today = today_jst()
    state = req.state
    slot = nav.current_slot(state)
    applied = nav.merge(state, req.items, Source(type="photo", ref=req.photo_label), slot)
    return _finish(state, [f"{req.photo_label}から{len(applied)}項目を反映しました。"], today, extracted=applied)


def skip(req: SkipRequest) -> NaviResponse:
    """いまの質問を後回しにする。未確認として下書きに残る。"""
    state = req.state
    if state.slot in SLOT_BY_ID and state.slot not in state.skipped:
        state.skipped.append(state.slot)
    return _finish(state, ["あとで確認する項目にしました。下書きに「未確認」として残します。"], today_jst())


def plan(state: NaviState) -> PlanResponse:
    """申請書の下書きと、次にやることを作る。"""
    nav.apply_rules(state, today_jst())
    return build_plan(state, today_jst())


def ics(req: IcsRequest) -> str:
    """予定を .ics の本文にする。"""
    return build_ics(req.events)
