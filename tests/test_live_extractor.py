"""live モードの指示文と、混雑時のやり直しを確かめる。

Gemini は呼ばず、手元に立てた代わりのサーバーで確かめる。
"""

import json
import threading
from collections.abc import Iterator
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import Settings
from app.extractor import ExtractionResult, ExtractorError, extract_from_message
from app.prompts import date_table
from app.rule_extractor import complete_relation
from app.schema import SLOT_BY_ID, Extracted

LIVE = Settings("live", "gemini-test", "dummy")
TODAY = date(2026, 12, 14)  # 月曜日


@pytest.fixture
def busy_gemini(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict]:
    """指定した状態コードを順に返す、Gemini の代わりのサーバーを立てる。"""
    plan: dict = {"codes": [], "body": "{}", "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            size = int(self.headers["Content-Length"])
            plan["requests"].append(json.loads(self.rfile.read(size)))
            code = plan["codes"].pop(0)
            part = {"content": {"role": "model", "parts": [{"text": plan["body"]}]}}
            ok = {"candidates": [part]}
            error = {"error": {"code": code, "message": "busy", "status": "UNAVAILABLE"}}
            data = json.dumps(ok if code == 200 else error).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: object) -> None:
            """テストの出力を汚さない。"""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    yield plan
    server.shutdown()
    server.server_close()


def _extract(plan: dict, codes: list[int]) -> ExtractionResult:
    plan["codes"] = codes
    plan["body"] = json.dumps({"items": [{"key": "hospital_name", "value": "みどり中央病院", "quote": ""}]})
    slot = SLOT_BY_ID["situation"]
    return extract_from_message(LIVE, slot, slot.example, TODAY)


def test_date_table_starts_weeks_on_monday() -> None:
    lines = date_table(TODAY).splitlines()
    assert lines[0] == "今日: 2026-12-14（月）"
    last_week = next(line for line in lines if line.startswith("先週: "))
    assert "火=2026-12-08" in last_week
    assert date_table(date(2026, 12, 20)).splitlines()[1:] == lines[1:]


def test_prompt_asks_for_called_but_not_my_number(busy_gemini: dict) -> None:
    _extract(busy_gemini, [200])
    prompt = busy_gemini["requests"][0]["contents"][0]["parts"][0]["text"]
    assert "- subject_called: " in prompt
    assert "火=2026-12-08" in prompt
    assert "my_number" not in prompt


def test_retries_when_busy(busy_gemini: dict) -> None:
    assert _extract(busy_gemini, [503, 200]).items[0].value == "みどり中央病院"
    assert len(busy_gemini["requests"]) == 2


def test_gives_up_when_still_busy(busy_gemini: dict) -> None:
    with pytest.raises(ExtractorError):
        _extract(busy_gemini, [503, 503, 503])


def test_does_not_retry_quota_error(busy_gemini: dict) -> None:
    with pytest.raises(ExtractorError):
        _extract(busy_gemini, [429, 200])
    assert len(busy_gemini["requests"]) == 1


@pytest.mark.parametrize(
    ("called", "message", "expected"),
    [
        ("母", "母が転びました", {"subject_called": "母", "applicant_relation": "子"}),
        ("母", "おふくろが転びました", {"subject_called": "母", "applicant_relation": "子"}),
        ("義母", "夫の母が転びました", {"subject_called": "義母", "applicant_relation": "子の配偶者"}),
        ("叔母", "叔母が転びました", {"subject_called": "叔母"}),
        ("母", "携帯で000-0000-1111です", {}),
    ],
)
def test_completes_relation_only_from_what_was_said(called: str, message: str, expected: dict[str, str]) -> None:
    items = complete_relation([Extracted(key="subject_called", value=called, quote=message)], message)
    assert {i.key: i.value for i in items} == expected


def test_keeps_relation_given_by_gemini() -> None:
    given = [Extracted(key="subject_called", value="母"), Extracted(key="applicant_relation", value="子の配偶者")]
    assert complete_relation(given, "母が転びました") == given
