"""要介護認定の申請準備ナビ（デモ）の API とフロントの配信。

中身は `app/service.py` にあり、ここは HTTP との橋渡しだけをする。
起動: `uvicorn app.main:app --reload`
"""

from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from app import service
from app.config import SAMPLES_DIR, STATIC_DIR
from app.schema import (
    ApplyRequest,
    ChatRequest,
    IcsRequest,
    NaviResponse,
    NaviState,
    OcrResponse,
    PlanResponse,
    SkipRequest,
)

T = TypeVar("T")

app = FastAPI(title="要介護認定の申請準備ナビ")


def _call(fn: Callable[[], T]) -> T:
    """業務の関数（service）を呼び、利用者向けのエラーを HTTP のエラーに直す。"""
    try:
        return fn()
    except service.ServiceError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@app.get("/api/config")
def get_config() -> dict[str, str]:
    """動作モードとモデル名を返す（画面のバッジ用）。"""
    return service.get_config()


@app.post("/api/start")
def start() -> NaviResponse:
    """聞き取りを始める。最初の質問を返す。"""
    return service.start()


@app.post("/api/chat")
def chat(req: ChatRequest) -> NaviResponse:
    """家族の発話を受け取り、項目を取り出して次の質問を返す。"""
    return _call(lambda: service.chat(req))


@app.post("/api/ocr")
async def ocr(
    slot: Annotated[str, Form()],
    sample_id: Annotated[str, Form()] = "",
    file: Annotated[UploadFile | None, File()] = None,
) -> OcrResponse:
    """書類の写真を読み取る。まだ状態には反映しない（人が確認してから /api/apply で反映）。"""
    image = await file.read() if file is not None else None
    mime = (file.content_type if file is not None else None) or "image/png"
    return _call(lambda: service.ocr(slot, sample_id, image, mime))


@app.post("/api/apply")
def apply_photo(req: ApplyRequest) -> NaviResponse:
    """人が確認した写真の読み取り結果を反映する。"""
    return service.apply_photo(req)


@app.post("/api/skip")
def skip(req: SkipRequest) -> NaviResponse:
    """いまの質問を後回しにする。未確認として下書きに残る。"""
    return service.skip(req)


@app.post("/api/plan")
def plan(state: NaviState) -> PlanResponse:
    """申請書の下書きと、次にやることを作る。"""
    return service.plan(state)


@app.post("/api/ics")
def ics(req: IcsRequest) -> Response:
    """予定を .ics ファイルにして返す。"""
    return Response(
        content=service.ics(req),
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="kaigo-nintei-plan.ics"'},
    )


@app.get("/")
def index() -> FileResponse:
    """フロントの1枚を返す。"""
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
app.mount("/samples/images", StaticFiles(directory=SAMPLES_DIR / "images"), name="sample-images")
