"""デモ用：発話から申請書の項目を、決まったルール（正規表現）で取り出す。

Gemini を使わない公開デモ（`DEMO_MODE=mock`）の抽出器。話し言葉の幅は Gemini に及ばないが、
発話を実際に読み、読めた部分だけを引用付きで返す。読めないときは何も返さない
（推測で埋めたり、別の人の値を入れたりしない）。

引用（quote）は必ず発話の一部をそのまま切り出す。全角数字は位置を変えずに半角へ寄せてから
照合し、切り出しは元の発話から行う。
"""

import re
from collections.abc import Callable
from datetime import date, timedelta

from app.schema import Extracted, SlotDef

# 全角数字・ハイフンの仲間を、1文字ずつ同じ位置の半角に置き換える（位置を変えない）
_WIDTH_MAP = str.maketrans("０１２３４５６７８９－‐−―／", "0123456789----/")

_KANJI_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_NUM = r"(\d{1,3}|[一二三四五六七八九十]{1,3})"
_WEEKDAYS = "月火水木金土日"

# 本人の呼び方 → 申請者（話している家族）から見た関係を、本人から見た関係に直したもの
_RELATIONS: tuple[tuple[str, str], ...] = (
    ("義母", "子の配偶者"),
    ("義父", "子の配偶者"),
    ("祖母", "孫"),
    ("祖父", "孫"),
    ("母", "子"),
    ("父", "子"),
    ("夫", "配偶者"),
    ("妻", "配偶者"),
)
_RELATION_WORDS: dict[str, str] = {
    "お義母さん": "義母",
    "お義父さん": "義父",
    "おばあちゃん": "祖母",
    "おじいちゃん": "祖父",
    "お母さん": "母",
    "お父さん": "父",
    "母親": "母",
    "父親": "父",
    "おふくろ": "母",
    "親父": "父",
    "主人": "夫",
}
# 叔母・伯父・実母などは対象外（「母」と読み違えないよう、前の漢字を見る）
_RELATION_RE = re.compile(
    r"(?<![叔伯養継実乳])("
    + "|".join(sorted([*_RELATION_WORDS, *(r for r, _ in _RELATIONS)], key=len, reverse=True))
    + ")"
    r"(?:が|は|の|を|と|も|、)"
)

# 今の状況に書く出来事（表示名, 見つける正規表現）
_EVENTS: tuple[tuple[str, str], ...] = (
    ("転倒", r"転(?:ん|倒|倒し)"),
    ("骨折", r"骨折"),
    ("脳梗塞", r"脳梗塞"),
    ("脳出血", r"脳出血"),
    ("心不全", r"心不全"),
    ("肺炎", r"肺炎"),
    ("認知症", r"認知症|物忘れ"),
    ("がん", r"がん|癌"),
)

_HOSPITAL_RE = re.compile(r"([^\s、。,，．「」（）()は]{1,20}?(?:病院|クリニック|医院|診療所|医療センター))")
_HOSPITAL_PREFIX = re.compile(r"^(?:いま|今|現在|近所の|近くの|家の近くの|地元の|市内の|そのまま|同じ)+")
# 名前の前に付いた「母が」「倒れて」などを切るための助詞（名前の先頭の文字は切らない）
_HOSPITAL_CUT = "がをにでへても"
_GENERIC_HOSPITALS = frozenset({"病院", "大学病院", "総合病院", "クリニック", "医院", "診療所", "医療センター"})

_PHONE_RE = re.compile(r"0\d{1,4}-\d{1,4}-\d{3,4}|0[5789]0\d{8}|0\d{9}")
_NAME_RE = re.compile(
    r"(?:^|[。、\s])(?:私は|わたしは|わたくしは|名前は)?\s*"
    r"([一-龥々]{1,3}[ 　]?[一-龥々ぁ-んァ-ヶー]{1,4})(?:です|と申します|といいます)"
)
_ADDRESS_AFTER_RE = re.compile(r"住所は\s*([^、。,\s]+)")
_ADDRESS_RE = re.compile(r"((?:東京都|北海道|京都府|大阪府|[一-龥]{2,3}県)[^、。,\s]{2,40})")
_DOCTOR_RE = re.compile(r"([一-龥々ァ-ヶー]{1,8})(?:先生|医師)")
_INSURERS: tuple[tuple[str, str], ...] = (
    (r"協会けんぽ|全国健康保険協会", "全国健康保険協会"),
    (r"国民健康保険|国保", "国民健康保険"),
    (r"[一-龥ァ-ヶーA-Za-z]{1,20}健康保険組合", ""),
    (r"[一-龥ァ-ヶー]{1,20}共済組合", ""),
)
_MED_NUMBER_RE = re.compile(r"記号(?:は|が)?\s*([0-9A-Za-z]+).{0,6}?番号(?:は|が)?\s*([0-9]+)")


def _normalize(text: str) -> str:
    """位置を変えずに、全角数字・ハイフンを半角にする。"""
    return text.translate(_WIDTH_MAP)


def _to_int(token: str) -> int:
    """算用数字か漢数字（十まで、二十・三十なども）を整数にする。"""
    if token.isdigit():
        return int(token)
    if "十" in token:
        head, _, tail = token.partition("十")
        return (_KANJI_DIGITS.get(head, 1) if head else 1) * 10 + (_KANJI_DIGITS.get(tail, 0) if tail else 0)
    return _KANJI_DIGITS.get(token, 0)


class _Reader:
    """1つの発話を読むための道具。元の発話から引用を切り出す。"""

    def __init__(self, message: str) -> None:
        self.raw = message
        self.text = _normalize(message)

    def quote(self, m: re.Match[str], group: int = 0) -> str:
        """マッチした範囲を、元の発話から切り出す。"""
        start, end = m.span(group)
        return self.raw[start:end]


def _find_date(r: _Reader, today: date, future: bool) -> tuple[str, str] | None:
    """発話の中の日付の言い方を、YYYY-MM-DD に直す。

    Args:
        r: 発話。
        today: 基準日。
        future: 「4週間」のように前後がはっきりしないとき、先の日付とみなすなら True。

    Returns:
        (日付, 引用)。見つからなければ None。
    """
    t = r.text
    rules: list[tuple[str, Callable[[re.Match[str]], date | None]]] = [
        (r"(\d{1,2})月(\d{1,2})日", lambda m: _month_day(today, int(m[1]), int(m[2]), future)),
        (r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)", lambda m: _month_day(today, int(m[1]), int(m[2]), future)),
        (r"(先週|今週|来週|再来週)の?([月火水木金土日])曜", lambda m: _weekday(today, m[1], m[2])),
        (
            rf"(あと|今から)?{_NUM}(日|週間|か月|カ月|ヶ月|ケ月)(?:ほど|くらい|ぐらい|程度)?(前|後|先)?",
            lambda m: _relative(today, m, future),
        ),
        (r"おととい|一昨日", lambda m: today - timedelta(days=2)),
        (r"昨日|きのう", lambda m: today - timedelta(days=1)),
        (r"今日|本日|きょう", lambda m: today),
        (r"明後日|あさって", lambda m: today + timedelta(days=2)),
        (r"明日|あした", lambda m: today + timedelta(days=1)),
        (r"来月末", lambda m: _month_end(_month_end(today) + timedelta(days=1))),
        (r"今月末|月末", lambda m: _month_end(today)),
        (r"来月", lambda m: today + timedelta(days=30)),
        (r"再来週", lambda m: today + timedelta(days=14)),
        (r"先週", lambda m: today - timedelta(days=7)),
        (r"来週", lambda m: today + timedelta(days=7)),
    ]
    for pattern, to_date in rules:
        m = re.search(pattern, t)
        if m is None:
            continue
        d = to_date(m)
        if d is not None:
            return d.isoformat(), r.quote(m)
    return None


def _month_day(today: date, month: int, day: int, future: bool) -> date | None:
    """「M月D日」を、前後どちらの年かを考えて日付にする。"""
    try:
        d = date(today.year, month, day)
    except ValueError:
        return None
    if future and d < today - timedelta(days=7):
        return d.replace(year=today.year + 1)
    if not future and d > today + timedelta(days=7):
        return d.replace(year=today.year - 1)
    return d


def _month_end(d: date) -> date:
    """その月の末日を返す。"""
    first_next = (d.replace(day=1) + timedelta(days=32)).replace(day=1)
    return first_next - timedelta(days=1)


def _weekday(today: date, week: str, wd: str) -> date:
    """「先週の火曜」などを日付にする（週は月曜はじまり）。"""
    monday = today - timedelta(days=today.weekday())
    offset = {"先週": -7, "今週": 0, "来週": 7, "再来週": 14}[week]
    return monday + timedelta(days=offset + _WEEKDAYS.index(wd))


def _relative(today: date, m: re.Match[str], future: bool) -> date | None:
    """「あと4週間」「3日前」などを日付にする。"""
    n = _to_int(m[2])
    if n <= 0:
        return None
    unit = m[3]
    days = n if unit == "日" else n * 7 if unit == "週間" else n * 30
    if m[4] == "前":
        sign = -1
    elif m[1] or m[4] in ("後", "先"):
        sign = 1
    else:
        sign = 1 if future else -1
    return today + timedelta(days=sign * days)


def complete_relation(items: list[Extracted], message: str) -> list[Extracted]:
    """Gemini が返した本人の呼び方を確かめ、抜けた「本人との関係」を対応表で補う。

    Args:
        items: Gemini が取り出した項目。
        message: 家族の発話。

    Returns:
        発話に出てこない呼び方を除き、関係を補った項目。
    """
    called = next((i for i in items if i.key == "subject_called"), None)
    if called is None:
        return items
    # 「夫の母」→ 義母 のように言い換えることがあるため、最後の1文字でも確かめる
    words = [called.value, called.value[-1:], *(w for w, v in _RELATION_WORDS.items() if v == called.value)]
    if not any(w and w in message for w in words):
        return [i for i in items if i is not called]
    relation = dict(_RELATIONS).get(called.value)
    if relation is None or any(i.key == "applicant_relation" for i in items):
        return items
    return [*items, Extracted(key="applicant_relation", value=relation, quote=called.quote)]


def _relation(r: _Reader) -> list[Extracted]:
    """本人の呼び方（母・父など）と、本人から見た申請者の関係を読む。"""
    m = _RELATION_RE.search(r.text)
    if m is None:
        return []
    word = m[1]
    called = _RELATION_WORDS.get(word, word)
    relation = dict(_RELATIONS)[called]
    quote = r.quote(m, 1)
    return [
        Extracted(key="subject_called", value=called, quote=quote),
        Extracted(key="applicant_relation", value=relation, quote=quote),
    ]


def _hospital(r: _Reader) -> list[Extracted]:
    """入院先の医療機関の名前を読む。"""
    for m in _HOSPITAL_RE.finditer(r.text):
        chunk = m[1]
        cut = max(chunk.rfind(p, 0, len(chunk) - 2) for p in _HOSPITAL_CUT)
        offset = cut + 1 if cut > 0 else 0
        prefix = _HOSPITAL_PREFIX.match(chunk[offset:])
        start = m.start(1) + offset + (prefix.end() if prefix else 0)
        name = r.raw[start : m.end(1)]
        if name and name not in _GENERIC_HOSPITALS:
            return [Extracted(key="hospital_name", value=name, quote=name)]
    return []


def _situation(r: _Reader, today: date) -> list[Extracted]:
    """最初の「どんなご状況か」への答えを読む。"""
    items = _relation(r) + _hospital(r)
    hospitalized = re.search(r"入院", r.text)
    found = [(label, re.search(pat, r.text)) for label, pat in _EVENTS]
    hits = [(label, m) for label, m in found if m is not None]
    if hospitalized or hits:
        labels = [label for label, _ in hits]
        detail = "し".join(labels) if labels == ["転倒", "骨折"] else "・".join(labels)
        if detail and re.search(r"(?:家|自宅)で", r.text):
            detail = f"自宅で{detail}"
        head = "入院中" if hospitalized else ""
        value = f"{head}（{detail}）" if head and detail else head or detail
        spans = [m.span() for _, m in hits] + ([hospitalized.span()] if hospitalized else [])
        start, end = min(s for s, _ in spans), max(e for _, e in spans)
        items.append(Extracted(key="current_status", value=value, quote=r.raw[start:end]))
    if hospitalized:
        found_date = _find_date(r, today, future=False)
        if found_date:
            items.append(Extracted(key="admission_date", value=found_date[0], quote=found_date[1]))
    return items


def _discharge(r: _Reader, today: date) -> list[Extracted]:
    """退院の予定日を読む。"""
    found = _find_date(r, today, future=True)
    if found:
        return [Extracted(key="discharge_date", value=found[0], quote=found[1])]
    m = re.search(r"(?:まだ)?(?:決まって(?:いない|ない|いません)|未定|わから(?:ない|ず))", r.text)
    if m:
        return [Extracted(key="discharge_date", value="未定", quote=r.quote(m))]
    return []


def _phone_label(r: _Reader) -> str:
    """電話の種類（自宅・携帯）を発話から読む。"""
    if re.search(r"携帯|スマホ", r.text):
        return "携帯"
    if re.search(r"自宅|家の電話|固定", r.text):
        return "自宅"
    return ""


def _phone(r: _Reader, key: str) -> tuple[list[Extracted], str]:
    """電話番号を読む。"""
    m = _PHONE_RE.search(r.text)
    if m is None:
        return [], ""
    label = _phone_label(r)
    number = m[0]  # 全角で話されても、値は半角にそろえる
    value = f"{number}（{label}）" if label else number
    return [Extracted(key=key, value=value, quote=r.quote(m))], label


def _med_insurance(r: _Reader) -> list[Extracted]:
    """医療保険の保険者名と記号・番号を読む。"""
    items: list[Extracted] = []
    for pattern, name in _INSURERS:
        m = re.search(pattern, r.text)
        if m:
            items.append(Extracted(key="med_insurer", value=name or r.quote(m), quote=r.quote(m)))
            break
    m = _MED_NUMBER_RE.search(r.text)
    if m:
        items.append(Extracted(key="med_number", value=f"記号 {m[1]} 番号 {m[2]}", quote=r.quote(m)))
    return items


def _doctor_name(r: _Reader) -> list[Extracted]:
    """医師の名前を読む。何度か言い直したときは、いちばん長い言い方を採る。"""
    names = [m for m in _DOCTOR_RE.finditer(r.text) if m[1] not in ("担当", "主治", "かかりつけ", "同じ")]
    if not names:
        return []
    m = max(names, key=lambda x: len(x[1]))
    return [Extracted(key="doctor_name", value=r.quote(m, 1), quote=r.quote(m))]


def _applicant(r: _Reader) -> list[Extracted]:
    """届け出る人の名前・住所・連絡先を読む。"""
    items: list[Extracted] = []
    name = ""
    m = _NAME_RE.search(r.text)
    if m:
        name = r.quote(m, 1)
        items.append(Extracted(key="applicant_name", value=name, quote=r.quote(m).lstrip("。、 ")))
    m = _ADDRESS_AFTER_RE.search(r.text) or _ADDRESS_RE.search(r.text)
    if m:
        items.append(Extracted(key="applicant_address", value=r.quote(m, 1), quote=r.quote(m, 1)))
    phone, label = _phone(r, "applicant_phone")
    items += phone
    if phone:
        who = f"申請者（{name}）" if name else "申請者"
        items.append(Extracted(key="survey_contact", value=f"{who}の{label or '電話'}", quote=phone[0].quote))
    return items


def _subject_phone(r: _Reader) -> list[Extracted]:
    """本人の電話番号を読む。"""
    return _phone(r, "subject_phone")[0]


def extract_by_rules(slot: SlotDef, message: str, today: date) -> tuple[list[Extracted], str]:
    """いまの質問に合わせて、発話から項目を読む。

    Args:
        slot: いま聞いている質問。
        message: 家族の発話。
        today: 日付の基準日。

    Returns:
        (読めた項目, 受け止めのひとこと)。読めなければ項目は空。
    """
    r = _Reader(message)
    readers: dict[str, Callable[[], list[Extracted]]] = {
        "situation": lambda: _situation(r, today),
        "discharge": lambda: _discharge(r, today),
        "med_insurance": lambda: _med_insurance(r),
        "subject_phone": lambda: _subject_phone(r),
        "doctor_name": lambda: _doctor_name(r),
        "applicant": lambda: _applicant(r),
    }
    read = readers.get(slot.slot_id)
    items = read() if read else []
    if not items:
        return [], ""
    if slot.slot_id == "situation":
        reply = "大変でしたね。入院中でも申請の準備は進められます。" if "入院" in r.text else "大変でしたね。"
    else:
        reply = "ありがとうございます。"
    return items, reply
