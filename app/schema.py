"""申請書の項目と、聞き取りの順番（スロット）の定義、API のデータ型。

項目は多くの自治体の「介護保険 要介護認定・要支援認定 申請書」に共通する欄をもとにしている。
様式は自治体ごとに少しずつ違うため、下書きは「書き写すための材料」として扱う。
"""

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

SourceType = Literal["utterance", "photo", "choice", "rule"]
SlotKind = Literal["text", "choice", "photo"]


@dataclass(frozen=True)
class FieldDef:
    """申請書の1項目。

    Attributes:
        key: 内部で使うキー。
        label: 画面に出す項目名。
        section: 申請書の中の区分。
        hint: 未確認のときに出す、どこで確かめられるかの案内。
    """

    key: str
    label: str
    section: str
    hint: str = ""


@dataclass(frozen=True)
class SlotDef:
    """1回の質問で埋めにいく項目のまとまり。

    Attributes:
        slot_id: スロットの ID。
        kind: 回答の受け方（自由入力・選択・写真）。
        question: 質問文。`{who}` は「お母様」などに置き換える。
        fills: このスロットで埋める項目のキー。
        choices: 選択式のときの選択肢。
        example: 例文（デモで入力を揃えるため）。
        sample_id: 写真スロットで使う架空のサンプル画像の ID。
    """

    slot_id: str
    kind: SlotKind
    question: str
    fills: tuple[str, ...]
    choices: tuple[str, ...] = ()
    example: str = ""
    sample_id: str = ""
    extra: dict[str, str] = field(default_factory=dict)


SECTION_SUBJECT = "被保険者（申請するご本人）"
SECTION_STATUS = "申請の区分と今の状況"
SECTION_MEDICAL = "医療保険（40〜64歳の方だけ記入）"
SECTION_DOCTOR = "主治医（意見書を書いてもらう医師）"
SECTION_APPLICANT = "申請者（届け出る人）"

FIELDS: tuple[FieldDef, ...] = (
    FieldDef("insured_number", "被保険者番号", SECTION_SUBJECT, "介護保険被保険者証に書いてある10桁の番号"),
    FieldDef("subject_name", "氏名", SECTION_SUBJECT, "介護保険被保険者証"),
    FieldDef("subject_kana", "フリガナ", SECTION_SUBJECT, "介護保険被保険者証"),
    FieldDef("birthdate", "生年月日", SECTION_SUBJECT, "介護保険被保険者証"),
    FieldDef("sex", "性別", SECTION_SUBJECT, "介護保険被保険者証"),
    FieldDef("address", "住所", SECTION_SUBJECT, "介護保険被保険者証"),
    FieldDef("subject_phone", "電話番号", SECTION_SUBJECT, "ご本人の自宅や携帯の番号"),
    FieldDef("my_number", "個人番号（マイナンバー）", SECTION_SUBJECT),
    FieldDef("insurer", "保険者（市区町村）", SECTION_SUBJECT, "介護保険被保険者証の保険者名"),
    FieldDef("application_type", "申請区分", SECTION_STATUS, "以前に認定を受けたことがあるか"),
    FieldDef("current_status", "今の状況", SECTION_STATUS),
    FieldDef("hospital_name", "入院先の医療機関", SECTION_STATUS, "入院の案内書や病院の領収書"),
    FieldDef("admission_date", "入院した日", SECTION_STATUS, "入院の案内書"),
    FieldDef("discharge_date", "退院予定日", SECTION_STATUS, "病棟の看護師や地域連携室"),
    FieldDef("med_insurer", "医療保険者名", SECTION_MEDICAL, "健康保険の資格確認書やマイナ保険証"),
    FieldDef("med_number", "記号・番号", SECTION_MEDICAL, "健康保険の資格確認書やマイナ保険証"),
    FieldDef("doctor_choice", "どの医師に頼むか", SECTION_DOCTOR),
    FieldDef("clinic_name", "医療機関名", SECTION_DOCTOR, "診察券"),
    FieldDef("doctor_name", "医師名", SECTION_DOCTOR, "診察券・お薬手帳・病院の受付"),
    FieldDef("department", "診療科", SECTION_DOCTOR, "診察券"),
    FieldDef("clinic_address", "所在地", SECTION_DOCTOR, "診察券"),
    FieldDef("clinic_phone", "電話番号", SECTION_DOCTOR, "診察券"),
    FieldDef("last_visit", "最後に受診した日", SECTION_DOCTOR, "診察券の受診日の欄・お薬手帳"),
    FieldDef("applicant_name", "氏名", SECTION_APPLICANT),
    FieldDef("applicant_relation", "本人との関係", SECTION_APPLICANT),
    FieldDef("applicant_address", "住所", SECTION_APPLICANT),
    FieldDef("applicant_phone", "日中の連絡先", SECTION_APPLICANT),
    FieldDef("survey_contact", "認定調査の日程の連絡先", SECTION_APPLICANT),
)

FIELD_BY_KEY: dict[str, FieldDef] = {f.key: f for f in FIELDS}

SECTIONS: tuple[str, ...] = (
    SECTION_SUBJECT,
    SECTION_STATUS,
    SECTION_MEDICAL,
    SECTION_DOCTOR,
    SECTION_APPLICANT,
)

# 聞き取りの順番。上から順に、まだ埋まっていない項目があるスロットを聞く。
SLOTS: tuple[SlotDef, ...] = (
    SlotDef(
        "situation",
        "text",
        "どんなご状況か、話せる範囲で教えてください。（例：母が転倒して入院した、退院後が不安）",
        ("applicant_relation", "current_status", "hospital_name", "admission_date"),
        example=(
            "母が先週の火曜日に家で転んで、足の付け根を骨折しました。いま、みどり中央病院に入院しています。"
            "退院したあと一人暮らしに戻れるのか不安で、何から始めればいいのかわかりません。"
        ),
    ),
    SlotDef(
        "prior_cert",
        "choice",
        "{who}は、これまでに要介護認定（要支援を含む）を受けたことがありますか？",
        ("application_type",),
        choices=("初めて", "受けたことがある", "わからない"),
    ),
    SlotDef(
        "discharge",
        "text",
        "退院の予定日は決まっていますか？　だいたいの時期でもかまいません。",
        ("discharge_date",),
        example="病院からは、あと4週間くらいで退院と言われています。",
    ),
    SlotDef(
        "kaigo_card",
        "photo",
        "{who}の「介護保険被保険者証」を写真で撮ってください。65歳になると市区町村から届く紙の証です。"
        "番号・氏名・住所などを読み取ります。",
        ("insured_number", "subject_name", "subject_kana", "birthdate", "sex", "address", "insurer"),
        example="（写真を送る）",
        sample_id="kaigo_card",
    ),
    SlotDef(
        "med_insurance",
        "text",
        "{who}は64歳以下なので、医療保険の情報も要ります。健康保険の資格確認書（またはマイナ保険証の画面）にある"
        "保険者名と記号・番号を教えてください。",
        ("med_insurer", "med_number"),
        example="協会けんぽで、記号は1234、番号は56です。",
    ),
    SlotDef(
        "subject_phone",
        "text",
        "{who}のご自宅の電話番号を教えてください。携帯だけなら携帯の番号で大丈夫です。",
        ("subject_phone",),
        example="自宅は 000-0000-1111 です。",
    ),
    SlotDef(
        "doctor_choice",
        "choice",
        "申請には「主治医意見書」が要ります。{who}の体の状態をよく知る医師に、市区町村から依頼が届きます。"
        "{who}のかかりつけ医と、入院先の担当医のどちらにお願いしますか？"
        "（迷ったら、入院先の相談員や地域包括支援センターに相談できます）",
        ("doctor_choice",),
        choices=("普段のかかりつけ医", "入院先の担当医", "まだ決めていない"),
    ),
    SlotDef(
        "doctor_info",
        "photo",
        "{who}のかかりつけ医はどちらですか？　診察券があれば写真を撮ってください。"
        "医療機関名・電話番号・受診日を読み取ります。",
        ("clinic_name", "department", "clinic_address", "clinic_phone", "last_visit"),
        example="（写真を送る）",
        sample_id="shinsatsuken",
    ),
    SlotDef(
        "doctor_name",
        "text",
        "{clinic}で{who}を診ている先生のお名前はわかりますか？",
        ("doctor_name",),
        example="青葉先生です。たしか青葉誠先生。",
    ),
    SlotDef(
        "applicant",
        "text",
        "最後に、届け出るあなたのお名前・ご住所・日中につながる電話番号を教えてください。"
        "認定調査の日程の連絡先にもなります。",
        ("applicant_name", "applicant_address", "applicant_phone", "survey_contact"),
        example=(
            "山田恵子です。住所は東京都架空区みなみ町2-3-4、携帯は 000-0000-2222 です。平日の昼でも携帯なら出られます。"
        ),
    ),
)

SLOT_BY_ID: dict[str, SlotDef] = {s.slot_id: s for s in SLOTS}


class Source(BaseModel):
    """項目の値の根拠。"""

    type: SourceType
    ref: str = Field(description="根拠の場所（例：発話2、写真：介護保険被保険者証）")
    quote: str = Field(default="", description="根拠になった発話・文字の引用")


class FieldValue(BaseModel):
    """埋まった項目の値と根拠。"""

    value: str
    source: Source


class NaviState(BaseModel):
    """聞き取りの状態。サーバーは状態を持たず、毎回クライアントから受け取る。"""

    fields: dict[str, FieldValue] = Field(default_factory=dict)
    slot: str = "situation"
    turn: int = 0
    skipped: list[str] = Field(default_factory=list)


class Extracted(BaseModel):
    """抽出器（Gemini またはモック）が返した1項目。"""

    key: str
    value: str
    quote: str = ""


class ChatRequest(BaseModel):
    """チャット1往復の入力。"""

    state: NaviState
    message: str


class ApplyRequest(BaseModel):
    """写真から読み取った項目を、人が確認したうえで反映する入力。"""

    state: NaviState
    items: list[Extracted]
    photo_label: str


class SkipRequest(BaseModel):
    """いまの質問を後回しにする入力。"""

    state: NaviState


class NextQuestion(BaseModel):
    """次に聞く質問。"""

    slot: str
    kind: SlotKind
    question: str
    choices: list[str] = Field(default_factory=list)
    example: str = ""
    sample_id: str = ""


class ExtractedView(BaseModel):
    """画面に出す、読み取った項目。"""

    key: str
    label: str
    value: str
    quote: str = ""


class NaviResponse(BaseModel):
    """チャット・反映・スキップの応答。"""

    state: NaviState
    replies: list[str]
    extracted: list[ExtractedView] = Field(default_factory=list)
    next: NextQuestion | None = None
    done: bool = False
    guarded: bool = False


class OcrResponse(BaseModel):
    """写真の読み取り結果（まだ反映していない）。"""

    photo_label: str
    items: list[ExtractedView]
    note: str = ""
    image_url: str = ""


class CalendarEvent(BaseModel):
    """Google Calendar に登録するための予定。"""

    title: str
    date: str = Field(description="YYYY-MM-DD")
    start_time: str = Field(default="", description="HH:MM。空なら終日")
    end_time: str = ""
    details: str = ""
    tentative: bool = False
    gcal_url: str = ""


class NextStep(BaseModel):
    """次にやることの1件。"""

    step_id: str
    title: str
    who: str
    why: str
    due: str
    items: list[str] = Field(default_factory=list)
    event: CalendarEvent | None = None


class DraftRow(BaseModel):
    """申請書の下書きの1行。"""

    key: str
    label: str
    value: str
    status: Literal["filled", "missing", "not_required", "counter"]
    source: Source | None = None
    hint: str = ""


class DraftSection(BaseModel):
    """申請書の下書きの1区分。"""

    title: str
    rows: list[DraftRow]


class PlanResponse(BaseModel):
    """申請書の下書きと、次にやることの一覧。"""

    sections: list[DraftSection]
    steps: list[NextStep]
    events: list[CalendarEvent]
    missing_labels: list[str]
    generated_on: str


class IcsRequest(BaseModel):
    """.ics を作るための予定一覧。"""

    events: list[CalendarEvent]
