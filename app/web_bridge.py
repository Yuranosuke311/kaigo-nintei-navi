"""公開デモ用：ブラウザ内の Python（Pyodide）から service を呼ぶ入口。

`web/local_api.js` が `/api/*` への fetch の代わりにここを呼ぶ。FastAPI（`app/main.py`）と
同じ service を通すので、ルールの実装は1つだけで済む。入力も写真もブラウザの外に出ない。
"""

import json
import traceback
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ValidationError

from app import service
from app.schema import ApplyRequest, ChatRequest, IcsRequest, NaviState, SkipRequest

JSON = "application/json"


def _dump(result: BaseModel | dict[str, str]) -> str:
    """応答を JSON にする。"""
    if isinstance(result, BaseModel):
        return result.model_dump_json()
    return json.dumps(result, ensure_ascii=False)


def _json_routes(body: str) -> dict[str, Callable[[], BaseModel | dict[str, str]]]:
    """JSON を受け取る API の一覧。"""
    return {
        "/api/config": service.get_config,
        "/api/start": service.start,
        "/api/chat": lambda: service.chat(ChatRequest.model_validate_json(body)),
        "/api/apply": lambda: service.apply_photo(ApplyRequest.model_validate_json(body)),
        "/api/skip": lambda: service.skip(SkipRequest.model_validate_json(body)),
        "/api/plan": lambda: service.plan(NaviState.model_validate_json(body)),
    }


def handle(path: str, body: str = "", form: Any = None, image: Any = None, mime: str = "") -> list[Any]:
    """API を1回呼ぶ。

    Args:
        path: `/api/chat` などのパス。
        body: JSON の本文（JSON を受け取る API のとき）。
        form: `/api/ocr` のフォームの値（slot, sample_id を持つ辞書。JS のオブジェクトでもよい）。
        image: `/api/ocr` で送られた画像（JS の Uint8Array）。なければ None。
        mime: 画像の MIME タイプ。

    Returns:
        [状態コード, Content-Type, 本文] の3つ。
    """
    try:
        if path == "/api/ocr":
            fields = form.to_py() if hasattr(form, "to_py") else dict(form or {})
            data = image.to_bytes() if image is not None else None
            result = service.ocr(fields.get("slot", ""), fields.get("sample_id", ""), data, mime or "image/png")
            return [200, JSON, _dump(result)]
        if path == "/api/ics":
            return [200, "text/calendar; charset=utf-8", service.ics(IcsRequest.model_validate_json(body))]
        route = _json_routes(body or "{}").get(path)
        if route is None:
            return [404, JSON, json.dumps({"detail": "見つかりません"}, ensure_ascii=False)]
        return [200, JSON, _dump(route())]
    except service.ServiceError as exc:
        return [exc.status, JSON, json.dumps({"detail": exc.detail}, ensure_ascii=False)]
    except ValidationError as exc:
        return [422, JSON, json.dumps({"detail": exc.errors(include_url=False)}, ensure_ascii=False, default=str)]
    except Exception:  # noqa: BLE001  画面の入口なので想定外も受け止め、詳細はコンソールに残す
        traceback.print_exc()
        return [
            500,
            JSON,
            json.dumps({"detail": "処理に失敗しました。ページを読み込み直してください"}, ensure_ascii=False),
        ]
