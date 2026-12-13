"""モックモードで、デモの1本の流れが最後まで通ることを確かめる。"""

import os
from datetime import date, timedelta

os.environ["DEMO_MODE"] = "mock"

from fastapi.testclient import TestClient  # noqa: E402

from app import navigator as nav  # noqa: E402
from app.main import app  # noqa: E402
from app.planner import build_ics, build_plan, business_day  # noqa: E402
from app.schema import SLOT_BY_ID, CalendarEvent, Extracted, NaviState, Source  # noqa: E402

client = TestClient(app)


def _chat(state: dict, message: str) -> dict:
    res = client.post("/api/chat", json={"state": state, "message": message})
    assert res.status_code == 200, res.text
    return res.json()


def _photo(state: dict, sample_id: str) -> dict:
    ocr = client.post("/api/ocr", data={"slot": state["slot"], "sample_id": sample_id})
    assert ocr.status_code == 200, ocr.text
    body = ocr.json()
    items = [{"key": i["key"], "value": i["value"], "quote": i["quote"]} for i in body["items"]]
    res = client.post("/api/apply", json={"state": state, "items": items, "photo_label": body["photo_label"]})
    assert res.status_code == 200, res.text
    return res.json()


def test_full_demo_flow() -> None:
    r = client.post("/api/start").json()
    assert r["next"]["slot"] == "situation"

    r = _chat(r["state"], SLOT_BY_ID["situation"].example)
    assert r["state"]["fields"]["hospital_name"]["value"] == "みどり中央病院"
    assert r["state"]["fields"]["hospital_name"]["source"]["quote"] == "みどり中央病院"
    assert r["next"]["slot"] == "prior_cert"
    assert "お母様" in r["next"]["question"]

    r = _chat(r["state"], "初めて")
    assert r["next"]["slot"] == "discharge"
    r = _chat(r["state"], SLOT_BY_ID["discharge"].example)
    assert r["next"]["slot"] == "kaigo_card"

    r = _photo(r["state"], "kaigo_card")
    fields = r["state"]["fields"]
    assert fields["insured_number"]["source"]["type"] == "photo"
    # 81歳なので医療保険の欄は記入不要になり、医療保険の質問は飛ばす
    assert fields["med_insurer"]["value"] == "記入不要"
    assert r["next"]["slot"] == "subject_phone"

    r = _chat(r["state"], SLOT_BY_ID["subject_phone"].example)
    assert r["next"]["slot"] == "doctor_choice"
    r = _chat(r["state"], "普段のかかりつけ医")
    assert r["next"]["slot"] == "doctor_info"
    assert "かかりつけ医はどちらですか" in r["next"]["question"]

    r = _photo(r["state"], "shinsatsuken")
    assert r["next"]["slot"] == "doctor_name"
    assert "青葉内科クリニック" in r["next"]["question"]
    r = _chat(r["state"], SLOT_BY_ID["doctor_name"].example)
    r = _chat(r["state"], SLOT_BY_ID["applicant"].example)
    assert r["done"] is True

    plan = client.post("/api/plan", json=r["state"]).json()
    assert plan["missing_labels"] == []
    step_ids = [s["step_id"] for s in plan["steps"]]
    assert step_ids[:3] == ["houkatsu", "hospital", "doctor"]
    assert "submit" in step_ids and "missing" not in step_ids
    assert all(e["gcal_url"].startswith("https://calendar.google.com/") for e in plan["events"])
    # 予定の文面に氏名や番号を入れない
    for e in plan["events"]:
        assert "山田" not in e["title"] + e["details"] + e["gcal_url"]
        assert "0000123456" not in e["details"]

    ics = client.post("/api/ics", json={"events": plan["events"]})
    assert ics.status_code == 200
    assert ics.text.startswith("BEGIN:VCALENDAR")


def test_guard_does_not_predict_care_level() -> None:
    state = client.post("/api/start").json()["state"]
    r = _chat(state, "母は要介護いくつになりそうですか？")
    assert r["guarded"] is True
    assert "お答えしません" in r["replies"][0]
    assert r["state"]["fields"] == {}
    assert r["next"]["slot"] == "situation"
    r = _chat(state, "デイサービスとショートステイ、どっちを使うべき？")
    assert r["guarded"] is True


def test_skip_leaves_missing_items() -> None:
    state = client.post("/api/start").json()["state"]
    r = client.post("/api/skip", json={"state": state}).json()
    assert r["next"]["slot"] == "prior_cert"
    plan = client.post("/api/plan", json=r["state"]).json()
    assert "入院先の医療機関" in plan["missing_labels"]
    assert any(s["step_id"] == "missing" for s in plan["steps"])


def test_second_insured_asks_medical_insurance() -> None:
    state = NaviState()
    src = Source(type="photo", ref="写真")
    nav.merge(state, [Extracted(key="birthdate", value="1970-01-01")], src, None)
    nav.apply_rules(state, date(2026, 11, 5))
    assert "med_insurer" not in state.fields
    state.skipped = ["situation", "prior_cert", "discharge", "kaigo_card"]
    slot = nav.next_slot(state, date(2026, 11, 5))
    assert slot is not None and slot.slot_id == "med_insurance"


def test_hospital_doctor_copies_clinic_name() -> None:
    state = NaviState()
    nav.merge(
        state, [Extracted(key="hospital_name", value="みどり中央病院")], Source(type="utterance", ref="発話1"), None
    )
    nav.merge(
        state, [Extracted(key="doctor_choice", value=nav.CHOICE_HOSPITAL)], Source(type="choice", ref="選択"), None
    )
    nav.apply_rules(state, date(2026, 11, 5))
    assert state.fields["clinic_name"].value == "みどり中央病院"
    assert state.fields["clinic_name"].source.type == "rule"


def test_business_day_skips_weekend() -> None:
    assert business_day(date(2026, 11, 6), 1) == date(2026, 11, 9)  # 金 → 月


def test_ics_all_day_and_timed() -> None:
    events = [
        CalendarEvent(title="終日, テスト", date="2026-11-10"),
        CalendarEvent(title="時間あり", date="2026-11-10", start_time="10:00", end_time="10:30"),
    ]
    text = build_ics(events)
    assert "DTSTART;VALUE=DATE:20261110" in text
    assert "DTSTART:20261110T010000Z" in text
    assert "SUMMARY:終日\\, テスト" in text


def test_estimated_dates_fall_on_weekdays() -> None:
    state = NaviState()
    for d in (date(2026, 10, 12) + timedelta(days=i) for i in range(7)):
        plan = build_plan(state, d)
        for e in plan.events:
            if not e.title.startswith("（予定）"):
                assert date.fromisoformat(e.date).weekday() < 5, (d, e.title, e.date)


def test_free_text_is_read_not_replaced() -> None:
    """例文と違う話をしても、固定の値に置き換えない。"""
    state = client.post("/api/start").json()["state"]
    r = _chat(state, "父が昨日、脳梗塞で倒れて、さくら総合病院に入院しました。")
    fields = r["state"]["fields"]
    assert fields["hospital_name"]["value"] == "さくら総合病院"
    assert fields["current_status"]["value"] == "入院中（脳梗塞）"
    assert "お父様" in r["next"]["question"]
    for item in r["extracted"]:
        assert item["quote"] in "父が昨日、脳梗塞で倒れて、さくら総合病院に入院しました。"


def test_unreadable_answer_keeps_question() -> None:
    state = client.post("/api/start").json()["state"]
    r = _chat(state, "何から始めればいいかわかりません")
    assert r["state"]["fields"] == {}
    assert r["next"]["slot"] == "situation"
    assert "聞き取れませんでした" in r["replies"][-1]


def test_uploaded_photo_is_not_read_in_mock() -> None:
    """公開デモでは、利用者の写真に別の書類の値を入れない。"""
    res = client.post(
        "/api/ocr",
        data={"slot": "kaigo_card", "sample_id": ""},
        files={"file": ("card.png", b"\x89PNG\r\n", "image/png")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["items"] == []
    assert "サンプル画像だけ" in body["note"]
