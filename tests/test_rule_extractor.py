"""公開デモ用のルール抽出が、言い方を変えても誤った値を入れないことを確かめる。

各例は「取り出す項目と値」を完全に指定する。余分な項目が出ても失敗にする
（読めないときは空を返すのが正しい）。
"""

from datetime import date

import pytest

from app.rule_extractor import extract_by_rules
from app.schema import SLOT_BY_ID

TODAY = date(2026, 12, 14)  # 月曜日

CASES: list[tuple[str, str, dict[str, str]]] = [
    # --- どんなご状況か ---
    (
        "situation",
        SLOT_BY_ID["situation"].example,
        {
            "subject_called": "母",
            "applicant_relation": "子",
            "current_status": "入院中（自宅で転倒し骨折）",
            "hospital_name": "みどり中央病院",
            "admission_date": "2026-12-08",
        },
    ),
    (
        "situation",
        "父が昨日、脳梗塞で倒れて、さくら総合病院に入院しました。",
        {
            "subject_called": "父",
            "applicant_relation": "子",
            "current_status": "入院中（脳梗塞）",
            "hospital_name": "さくら総合病院",
            "admission_date": "2026-12-13",
        },
    ),
    (
        "situation",
        "義母が3日前に肺炎で市立みどり病院に入院しました",
        {
            "subject_called": "義母",
            "applicant_relation": "子の配偶者",
            "current_status": "入院中（肺炎）",
            "hospital_name": "市立みどり病院",
            "admission_date": "2026-12-11",
        },
    ),
    (
        "situation",
        "祖父が家で転倒して、近くのあおば整形外科医院に入院中です",
        {
            "subject_called": "祖父",
            "applicant_relation": "孫",
            "current_status": "入院中（自宅で転倒）",
            "hospital_name": "あおば整形外科医院",
        },
    ),
    (
        "situation",
        "お母さんが12月1日に骨折して、ひかり病院に入院してます",
        {
            "subject_called": "母",
            "applicant_relation": "子",
            "current_status": "入院中（骨折）",
            "hospital_name": "ひかり病院",
            "admission_date": "2026-12-01",
        },
    ),
    (
        "situation",
        "夫が認知症で、最近一人で外出すると帰ってこられません",
        {"subject_called": "夫", "applicant_relation": "配偶者", "current_status": "認知症"},
    ),
    (
        "situation",
        "母が救急車でみどり中央病院に運ばれて、そのまま入院しました",
        {
            "subject_called": "母",
            "applicant_relation": "子",
            "current_status": "入院中",
            "hospital_name": "みどり中央病院",
        },
    ),
    ("situation", "何から始めればいいかわかりません", {}),
    ("situation", "叔母が一人暮らしで心配です", {}),
    (
        "situation",
        "昨日母が肺炎で入院しました",
        {
            "subject_called": "母",
            "applicant_relation": "子",
            "current_status": "入院中（肺炎）",
            "admission_date": "2026-12-13",
        },
    ),
    # --- 退院の予定 ---
    ("discharge", SLOT_BY_ID["discharge"].example, {"discharge_date": "2027-01-11"}),
    ("discharge", "来週の金曜日に退院です", {"discharge_date": "2026-12-25"}),
    ("discharge", "12月28日の予定です", {"discharge_date": "2026-12-28"}),
    ("discharge", "2週間後と言われました", {"discharge_date": "2026-12-28"}),
    ("discharge", "来月末くらいだそうです", {"discharge_date": "2027-01-31"}),
    ("discharge", "１０日後です", {"discharge_date": "2026-12-24"}),
    ("discharge", "まだ決まっていません", {"discharge_date": "未定"}),
    ("discharge", "先生に聞いてみます", {}),
    # --- 本人の電話 ---
    ("subject_phone", SLOT_BY_ID["subject_phone"].example, {"subject_phone": "000-0000-1111（自宅）"}),
    ("subject_phone", "携帯で０９０１２３４５６７８です", {"subject_phone": "09012345678（携帯）"}),
    ("subject_phone", "固定電話はありません", {}),
    # --- 医療保険 ---
    (
        "med_insurance",
        SLOT_BY_ID["med_insurance"].example,
        {"med_insurer": "全国健康保険協会", "med_number": "記号 1234 番号 56"},
    ),
    ("med_insurance", "国保です", {"med_insurer": "国民健康保険"}),
    # --- 医師の名前 ---
    ("doctor_name", SLOT_BY_ID["doctor_name"].example, {"doctor_name": "青葉誠"}),
    ("doctor_name", "整形外科の佐藤先生です", {"doctor_name": "佐藤"}),
    ("doctor_name", "名前は覚えていません", {}),
    # --- 届け出る人 ---
    (
        "applicant",
        SLOT_BY_ID["applicant"].example,
        {
            "applicant_name": "山田恵子",
            "applicant_address": "東京都架空区みなみ町2-3-4",
            "applicant_phone": "000-0000-2222（携帯）",
            "survey_contact": "申請者（山田恵子）の携帯",
        },
    ),
    (
        "applicant",
        "私は佐藤健です。電話は 03-0000-1234 です",
        {
            "applicant_name": "佐藤健",
            "applicant_phone": "03-0000-1234",
            "survey_contact": "申請者（佐藤健）の電話",
        },
    ),
]


@pytest.mark.parametrize(("slot_id", "message", "expected"), CASES)
def test_reads_only_what_was_said(slot_id: str, message: str, expected: dict[str, str]) -> None:
    items, reply = extract_by_rules(SLOT_BY_ID[slot_id], message, TODAY)
    assert {i.key: i.value for i in items} == expected
    for item in items:
        # 引用は必ず発話の一部（根拠と中身が食い違わない）
        assert item.quote and item.quote in message, item
    assert bool(reply) == bool(expected)


def test_cases_cover_twenty_phrasings() -> None:
    assert len(CASES) >= 20
