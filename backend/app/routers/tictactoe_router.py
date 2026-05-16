"""Tic Tac Toe router - exposes LLM agent move endpoint."""
from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

from app.agents.tictactoe_agent import check_winner, run_tictactoe_agent

router = APIRouter(prefix="/api/tictactoe", tags=["tictactoe"])
logger = logging.getLogger(__name__)


class MoveRequest(BaseModel):
    board: str          # 9-char string: X / O / -
    last_move: int = -1 # position X just played (0-8), -1 if unknown

    @field_validator("board")
    @classmethod
    def validate_board(cls, v: str) -> str:
        if len(v) != 9 or not all(c in "XO-" for c in v):
            raise ValueError("board must be exactly 9 characters containing only X, O, or -")
        return v


class MoveResponse(BaseModel):
    board: str
    winner: str | None
    ai_thinking: list[str]
    position: int


@router.post("/move", response_model=MoveResponse)
async def make_ai_move(body: MoveRequest) -> MoveResponse:
    """
    Accept current board state after X played, run LLM agent to pick O's move.
    Returns updated board, winner status, and AI reasoning steps.
    """
    logger.info("[TicTacToe] move request | board='%s' last_move=%s", body.board, body.last_move)

    # Check game isn't already over
    existing_winner = check_winner(body.board)
    if existing_winner:
        logger.info("[TicTacToe] game already over | winner=%s", existing_winner)
        return MoveResponse(
            board=body.board,
            winner=existing_winner,
            ai_thinking=[],
            position=-1,
        )

    # Run LLM agent
    result = run_tictactoe_agent(board=body.board, last_move=body.last_move)

    logger.info(
        "[TicTacToe] move complete | board='%s' winner=%s position=%s",
        result["board"],
        result["winner"],
        result["position"],
    )

    return MoveResponse(
        board=result["board"],
        winner=result["winner"],
        ai_thinking=result["ai_thinking"],
        position=result["position"],
    )


@router.get("/new")
async def new_game() -> dict[str, str]:
    """Return a fresh empty board."""
    return {"board": "---------"}
