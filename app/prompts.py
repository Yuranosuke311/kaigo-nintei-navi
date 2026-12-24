"""Gemini に渡す指示文を作る。

項目の書き方をここで決めておくと、live の値の形が mock（ルール抽出）とそろう。
"""

from collections.abc import Iterable
from datetime import date, timedelta

from app.schema import FIELD_BY_KEY

_WEEKDAYS = "月火水木金土日"
_WEEK_NAMES = {-2: "先々週", -1: "先週", 0: "今週", 1: "来週", 2: "再来週"}

SUBJECT_CALLED = "subject_called"

# 項目名だけでは書き方が決まらないものの補足
_FIELD_NOTES: dict[str, str] = {
    "current_status": "「入院中（自宅で転倒し骨折）」のように短く書く。気持ちや不安は入れない",
    "admission_date": (
        "入院した日。入院の日を別に言っていなければ、入院のきっかけになったけがや発症の日を入れる。"
        "「先週の火曜日」なども日付に直して必ず入れる"
    ),
    "discharge_date": (
        "「来月末くらい」のようなおおよその時期も日付にする（月末はその月の最後の日）。"
        "決まっていないと言われたら「未定」と入れる"
    ),
    "med_insurer": "略称は正式な名前に直す。例：国保 → 国民健康保険、協会けんぽ → 全国健康保険協会",
    "subject_phone": "番号のあとに種類を付ける。例：000-0000-0000（自宅）",
    "applicant_phone": "番号のあとに種類を付ける。例：000-0000-0000（携帯）",
    "survey_contact": "誰のどの連絡先か。例：申請者（氏名）の携帯",
    "insurer": "市区町村の名前だけ。保険者番号は入れない",
    "doctor_name": "「先生」は付けない。姓だけと姓名の両方があれば姓名",
    "last_visit": "受診日が複数あれば最も新しい日",
}

CHAT_SYSTEM = """\
あなたは、要介護認定の申請書を家族が下書きするのを手伝う聞き取り係です。
仕事は、家族の発話から申請書の項目に当てはまる情報を取り出すことだけです。

守ること:
- 発話に出てきた情報だけを取り出す。推測で埋めない。わからない項目は items に入れない
- 発話に出てきた情報は、もれなく取り出す。「特に埋めたい項目」は1つずつ、発話にあるか確かめる
- quote には、根拠になった発話の一部をそのまま入れる
- 日付は YYYY-MM-DD に直す。曜日や「先週」「4週間後」などは、下の日付の表をもとに直す
- 本人（介護を受ける人）の呼び方が出てきたら、subject_called に「母」「義父」のような続柄で入れる
- applicant_relation は「申請者から見た本人との関係」ではなく「本人から見た申請者」で書く（例：母の申請を子がする → 子）
- 要介護度の見込み、使うべきサービス、病状の評価は絶対に言わない
- reply は家族の話を受け止める1〜2文。質問はしない（次の質問は別の仕組みが出す）
"""

PHOTO_SYSTEM = """\
あなたは、書類の写真から申請書の項目を写し取る係です。
- 写真に印字・手書きされている文字だけを使う。読めない・写っていない項目は items に入れない
- quote には、写真の中の文字をそのまま入れる
- 日付は YYYY-MM-DD に直す（和暦は西暦に直す）。過去の日付に年が書かれていなければ、今日より前で最も近い年にする
- photo_label には書類の種類（例：介護保険被保険者証、診察券）を入れる
- 写真が申請に関係ない書類なら items を空にし、note にその旨を書く
"""


def fields_spec(keys: Iterable[str]) -> str:
    """プロンプトに入れる項目一覧を作る。

    Args:
        keys: 項目のキー。

    Returns:
        1行に1項目の一覧。書き方の補足があれば添える。
    """
    lines = []
    for key in keys:
        field = FIELD_BY_KEY[key]
        note = _FIELD_NOTES.get(key)
        lines.append(f"- {key}: {field.label}（{field.section}）" + (f"。{note}" if note else ""))
    return "\n".join(lines)


def date_table(today: date) -> str:
    """今日と、前後2週間の日付の表を作る（週は月曜始まり）。

    曜日から日付への計算をモデルに任せると誤るため、答えを表で渡す。

    Args:
        today: 今日の日付。

    Returns:
        週ごとの日付の表。
    """
    monday = today - timedelta(days=today.weekday())
    lines = [f"今日: {today.isoformat()}（{_WEEKDAYS[today.weekday()]}）"]
    for offset, name in _WEEK_NAMES.items():
        days = (monday + timedelta(days=offset * 7 + i) for i in range(7))
        lines.append(f"{name}: " + " ".join(f"{_WEEKDAYS[d.weekday()]}={d.isoformat()}" for d in days))
    return "\n".join(lines)
