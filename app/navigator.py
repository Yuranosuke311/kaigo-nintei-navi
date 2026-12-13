"""聞き取りの進め方を決めるルール。

AI（抽出器）が取り出した項目を状態に反映し、次に聞く質問をルールで決める。
要介護度の見込みや、使うべきサービスの助言を求められたら、答えずに相談先を案内する。
"""

import re
from datetime import date

from app.schema import (
    FIELD_BY_KEY,
    SLOT_BY_ID,
    SLOTS,
    Extracted,
    ExtractedView,
    FieldValue,
    NaviState,
    NextQuestion,
    SlotDef,
    Source,
)

# 申請書には載せないが、聞き取りに使う内部の項目
INTERNAL_KEYS: frozenset[str] = frozenset({"subject_called"})

_HONORIFIC: dict[str, str] = {
    "母": "お母様",
    "父": "お父様",
    "義母": "お義母様",
    "義父": "お義父様",
    "祖母": "おばあ様",
    "祖父": "おじい様",
}

CHOICE_HOSPITAL = "入院先の担当医"
CHOICE_FAMILY_DOCTOR = "普段のかかりつけ医"
CHOICE_UNDECIDED = "まだ決めていない"

_GUARD = re.compile(
    r"要介護度|要介護\s*[1-5１-５]|要介護\s*(いくつ|何|どれ)|要支援\s*[12１２]|何級|どのくらいの(認定|介護度)|認定(され|が下り)(る|ます)か"
    r"|どの(サービス|施設)|(デイサービス|ショートステイ|特養|老健|施設).{0,12}(べき|いい|どれ|どっち|おすすめ)"
)

GUARD_REPLY = (
    "ごめんなさい、要介護度の見込みや、どのサービスを使うべきかは、このナビではお答えしません。"
    "判定は市区町村が、認定調査と主治医意見書をもとに行います。"
    "サービスの相談は、お住まいの地域の「地域包括支援センター」が無料で受けてくれます。"
    "このナビでは、その相談と申請に必要な情報をそろえるところまでお手伝いします。"
)


def is_guarded(message: str) -> bool:
    """判定や助言を求める発話かどうかを返す。

    Args:
        message: 家族の発話。

    Returns:
        答えずに相談先を案内すべきなら True。
    """
    return bool(_GUARD.search(message))


def who_label(state: NaviState) -> str:
    """質問文で使う、本人の呼び方（お母様など）を返す。"""
    called = state.fields.get("subject_called")
    if called is None:
        return "ご本人"
    return _HONORIFIC.get(called.value, "ご本人")


def age_on(birthdate: str, today: date) -> int | None:
    """生年月日（YYYY-MM-DD）から満年齢を計算する。

    Args:
        birthdate: 生年月日。
        today: 基準日。

    Returns:
        満年齢。読めない形式なら None。
    """
    try:
        born = date.fromisoformat(birthdate)
    except ValueError:
        return None
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _set(state: NaviState, key: str, value: str, source: Source) -> None:
    """状態に項目を書き込む。"""
    state.fields[key] = FieldValue(value=value, source=source)


def apply_rules(state: NaviState, today: date) -> None:
    """ルールで決まる項目を埋める。

    - 65歳以上なら医療保険の欄は記入不要（第2号被保険者だけが書く欄）
    - 入院先の担当医に頼むなら、医療機関名は入院先と同じ

    Args:
        state: 聞き取りの状態（その場で書き換える）。
        today: 年齢計算の基準日。
    """
    birth = state.fields.get("birthdate")
    age = age_on(birth.value, today) if birth else None
    if age is not None and age >= 65:
        note = f"生年月日から{age}歳。65歳以上（第1号被保険者）は医療保険の欄を書かない"
        for key in ("med_insurer", "med_number"):
            current = state.fields.get(key)
            if current is None or current.source.type == "rule":
                _set(state, key, "記入不要", Source(type="rule", ref="年齢のルール", quote=note))
    choice = state.fields.get("doctor_choice")
    hospital = state.fields.get("hospital_name")
    if choice and choice.value == CHOICE_HOSPITAL and hospital and "clinic_name" not in state.fields:
        _set(
            state,
            "clinic_name",
            hospital.value,
            Source(type="rule", ref="入院先と同じ", quote=f"「{CHOICE_HOSPITAL}」を選んだため"),
        )


def _slot_needed(slot: SlotDef, state: NaviState, today: date) -> bool:
    """このスロットをまだ聞く必要があるかどうか。"""
    if slot.slot_id in state.skipped:
        return False
    if slot.slot_id == "med_insurance":
        birth = state.fields.get("birthdate")
        age = age_on(birth.value, today) if birth else None
        if age is None or not 40 <= age <= 64:
            return False
    if slot.slot_id in ("doctor_info", "doctor_name"):
        choice = state.fields.get("doctor_choice")
        if choice is None or choice.value == CHOICE_UNDECIDED:
            return False
    return any(key not in state.fields for key in slot.fills)


def next_slot(state: NaviState, today: date) -> SlotDef | None:
    """次に聞くスロットを返す。全部そろっていれば None。"""
    for slot in SLOTS:
        if _slot_needed(slot, state, today):
            return slot
    return None


def question_for(slot: SlotDef, state: NaviState) -> NextQuestion:
    """スロットの質問文を、状態に合わせて組み立てる。

    Args:
        slot: 聞くスロット。
        state: 聞き取りの状態。

    Returns:
        画面に出す質問。
    """
    who = who_label(state)
    clinic = state.fields.get("clinic_name")
    text = slot.question.format(who=who, clinic=clinic.value if clinic else "その医療機関")
    choice = state.fields.get("doctor_choice")
    if slot.slot_id == "doctor_info" and choice and choice.value == CHOICE_HOSPITAL:
        hospital = state.fields.get("hospital_name")
        name = hospital.value if hospital else "入院先"
        text = f"{name}の診察券があれば写真を撮ってください。診療科・電話番号・受診日を読み取ります。"
    return NextQuestion(
        slot=slot.slot_id,
        kind=slot.kind,
        question=text,
        choices=list(slot.choices),
        example=slot.example,
        sample_id=slot.sample_id,
    )


def merge(state: NaviState, items: list[Extracted], source: Source, slot: SlotDef | None) -> list[ExtractedView]:
    """抽出された項目を状態に反映する。

    人が写真の読み取り結果を確認して反映するときも、発話から取り出したときも、ここを通る。
    すでに人が入れた値（発話・写真・選択）は、別の根拠で上書きしない。ただし、いま聞いている
    スロットの項目は、答え直しとして上書きする。

    Args:
        state: 聞き取りの状態（その場で書き換える）。
        items: 抽出された項目。
        source: 根拠の種類と場所（quote は項目ごとに入れ直す）。
        slot: いま聞いているスロット。

    Returns:
        反映した項目（画面表示用）。
    """
    applied: list[ExtractedView] = []
    for item in items:
        key = item.key
        value = item.value.strip()
        if not value or (key not in FIELD_BY_KEY and key not in INTERNAL_KEYS) or key == "my_number":
            continue
        current = state.fields.get(key)
        answering = slot is not None and key in slot.fills
        if current is not None and current.source.type != "rule" and not answering:
            continue
        _set(state, key, value, source.model_copy(update={"quote": item.quote}))
        if key in FIELD_BY_KEY:
            applied.append(ExtractedView(key=key, label=FIELD_BY_KEY[key].label, value=value, quote=item.quote))
    return applied


def resolve_choice(slot: SlotDef, message: str) -> str:
    """選択式の質問への答えを、選択肢のどれかに寄せる。

    Args:
        slot: 選択式のスロット。
        message: 押されたボタンの文字、または自由入力。

    Returns:
        選択肢に合えばその選択肢、合わなければ入力そのもの。
    """
    text = message.strip()
    if text in slot.choices:
        return text
    for choice in slot.choices:
        if choice in text or text in choice:
            return choice
    return text


def current_slot(state: NaviState) -> SlotDef:
    """状態が指しているスロットを返す（不明なら最初のスロット）。"""
    return SLOT_BY_ID.get(state.slot, SLOTS[0])
