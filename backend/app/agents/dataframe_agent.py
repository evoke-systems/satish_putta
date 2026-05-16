from __future__ import annotations

import asyncio
import json
import uuid
from io import BytesIO
from threading import Lock

import gspread
import pandas as pd
from langchain_experimental.agents.agent_toolkits import create_pandas_dataframe_agent
from langchain_openai import ChatOpenAI

from app.core.config import settings

_DF_STORE: dict[str, pd.DataFrame] = {}
_STORE_LOCK = Lock()


def _get_or_create_session_id(session_id: str | None) -> str:
    return session_id.strip() if session_id and session_id.strip() else str(uuid.uuid4())


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.LLM_MODEL,
        base_url=settings.LITELLM_PROXY_URL,
        api_key=settings.LITELLM_API_KEY,
        timeout=60,
        max_retries=2,
        temperature=0,
    )


def _service_account_dict() -> dict:
    raw = (settings.GOOGLE_SERVICE_ACCOUNT_JSON or "").strip()
    if not raw:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is not set")
    # If it looks like a file path, read the file
    import os
    if os.path.exists(raw):
        with open(raw, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        # Try parsing as raw JSON string
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"GOOGLE_SERVICE_ACCOUNT_JSON is neither a valid file path nor valid JSON. Value: {raw[:80]}"
            ) from exc
    if not isinstance(data, dict):
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON must decode to an object")
    return data


def _store_dataframe(session_id: str, df: pd.DataFrame) -> None:
    with _STORE_LOCK:
        _DF_STORE[session_id] = df


def _get_dataframe(session_id: str) -> pd.DataFrame:
    with _STORE_LOCK:
        df = _DF_STORE.get(session_id)
    if df is None:
        raise RuntimeError("No dataframe found for this session_id")
    return df


def dataframe_from_upload(file_name: str, content: bytes, session_id: str | None = None) -> tuple[str, pd.DataFrame]:
    session = _get_or_create_session_id(session_id)
    lower_name = file_name.lower()

    if lower_name.endswith(".csv"):
        df = pd.read_csv(BytesIO(content))
    elif lower_name.endswith(".xlsx"):
        df = pd.read_excel(BytesIO(content), engine="openpyxl")
    else:
        raise RuntimeError("Only .csv and .xlsx files are supported")

    _store_dataframe(session, df)
    return session, df


def dataframe_from_google_sheet(sheet_id: str, session_id: str | None = None) -> tuple[str, pd.DataFrame, str]:
    if not sheet_id.strip():
        raise RuntimeError("sheet_id is required")

    try:
        # Extract sheet ID from URL if user pasted the full URL
        if "spreadsheets/d/" in sheet_id:
            sheet_id = sheet_id.split("spreadsheets/d/")[1].split("/")[0]
        
        gc = gspread.service_account_from_dict(_service_account_dict())
        spreadsheet = gc.open_by_key(sheet_id)
        worksheet = spreadsheet.get_worksheet(0)
        records = worksheet.get_all_records()
        df = pd.DataFrame(records)

        session = _get_or_create_session_id(session_id)
        _store_dataframe(session, df)
        return session, df, worksheet.title
    except Exception as exc:
        # Provide better error messages for common failures
        error_msg = str(exc)
        if "404" in error_msg:
            raise RuntimeError(
                f"Google Sheet not found or not accessible. Sheet ID: {sheet_id}. "
                f"Make sure the sheet is shared with the service account. Error: {error_msg}"
            ) from exc
        elif "401" in error_msg or "permission" in error_msg.lower():
            raise RuntimeError(
                f"Permission denied. The service account may not have access to this sheet. "
                f"Share the sheet with the service account email. Error: {error_msg}"
            ) from exc
        else:
            raise


def query_dataframe_sync(question: str, session_id: str) -> str:
    if not question.strip():
        raise RuntimeError("question is required")

    df = _get_dataframe(session_id)

    agent = create_pandas_dataframe_agent(
        _build_llm(),
        df,
        verbose=True,
        agent_type="zero-shot-react-description",
        max_iterations=6,
        allow_dangerous_code=True,
    )

    result = agent.invoke({"input": question})
    if isinstance(result, dict):
        output = result.get("output")
        if output is not None:
            return str(output)
    return str(result)


async def query_dataframe(question: str, session_id: str) -> str:
    return await asyncio.to_thread(query_dataframe_sync, question, session_id)
