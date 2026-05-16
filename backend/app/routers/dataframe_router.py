from __future__ import annotations

from fastapi import APIRouter, File, Form, UploadFile
from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel

from app.agents.dataframe_agent import dataframe_from_google_sheet, dataframe_from_upload, query_dataframe
from app.db.session import get_db
from app.models.thread import Thread
from app.services.thread_service import save_message

router = APIRouter(prefix="/api/df-agent", tags=["df-agent"])


class LoadSheetRequest(BaseModel):
    sheet_id: str
    session_id: str | None = None


class QueryRequest(BaseModel):
    question: str
    session_id: str


@router.post("/upload-file")
async def upload_file(
    file: UploadFile = File(...),
    session_id: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        content = await file.read()
        if not content:
            return {
                "session_id": session_id,
                "rows": 0,
                "columns": [],
                "error": "Uploaded file is empty",
            }

        resolved_session_id, df = dataframe_from_upload(
            file_name=file.filename or "",
            content=content,
            session_id=session_id,
        )
        thread = await db.get(Thread, resolved_session_id)
        if thread:
            await save_message(
                db,
                resolved_session_id,
                "assistant",
                (
                    "Data file loaded successfully.\n\n"
                    f"File: {file.filename or 'uploaded file'}\n"
                    f"Rows: {int(len(df.index))}\n"
                    f"Columns: {', '.join(str(c) for c in df.columns.tolist())}"
                ),
                attachment_type="df",
            )
        return {
            "session_id": resolved_session_id,
            "rows": int(len(df.index)),
            "columns": [str(c) for c in df.columns.tolist()],
            "error": None,
        }
    except Exception as exc:
        return {
            "session_id": session_id,
            "rows": 0,
            "columns": [],
            "error": str(exc),
        }


@router.post("/load-sheet")
async def load_sheet(body: LoadSheetRequest, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        resolved_session_id, df, sheet_title = dataframe_from_google_sheet(
            sheet_id=body.sheet_id,
            session_id=body.session_id,
        )
        thread = await db.get(Thread, resolved_session_id)
        if thread:
            await save_message(
                db,
                resolved_session_id,
                "assistant",
                (
                    "Google Sheet loaded successfully.\n\n"
                    f"Sheet ID: {body.sheet_id}\n"
                    f"Rows: {int(len(df.index))}\n"
                    f"Columns: {', '.join(str(c) for c in df.columns.tolist())}"
                ),
                attachment_type="df",
            )
        return {
            "session_id": resolved_session_id,
            "rows": int(len(df.index)),
            "columns": [str(c) for c in df.columns.tolist()],
            "sheet_title": sheet_title,
            "error": None,
        }
    except Exception as exc:
        return {
            "session_id": body.session_id,
            "rows": 0,
            "columns": [],
            "sheet_title": None,
            "error": str(exc),
        }


@router.post("/query")
async def query(body: QueryRequest, db: AsyncSession = Depends(get_db)) -> dict:
    try:
        answer = await query_dataframe(body.question, body.session_id)
        thread = await db.get(Thread, body.session_id)
        if thread:
            await save_message(
                db,
                body.session_id,
                "user",
                body.question,
                attachment_type="df_question",
            )
            await save_message(
                db,
                body.session_id,
                "assistant",
                answer,
                attachment_type="df_response",
            )
        return {
            "answer": answer,
            "error": None,
        }
    except Exception as exc:
        return {
            "answer": None,
            "error": str(exc),
        }
