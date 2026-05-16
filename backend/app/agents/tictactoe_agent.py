"""Tic Tac Toe LLM Agent - uses LangGraph ReAct agent with analyze_board and make_move tools."""
from __future__ import annotations

import logging
import os
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Board helpers
# ---------------------------------------------------------------------------

WINNING_LINES = [
    (0, 1, 2), (3, 4, 5), (6, 7, 8),  # rows
    (0, 3, 6), (1, 4, 7), (2, 5, 8),  # cols
    (0, 4, 8), (2, 4, 6),              # diags
]


def check_winner(board: str) -> str | None:
    """Return 'X', 'O', 'draw', or None (game ongoing)."""
    for a, b, c in WINNING_LINES:
        if board[a] == board[b] == board[c] and board[a] != "-":
            return board[a]
    if "-" not in board:
        return "draw"
    return None


def _board_to_grid(board: str) -> str:
    """Render board as 3x3 readable grid."""
    cells = [c if c != "-" else str(i) for i, c in enumerate(board)]
    return f"{cells[0]}|{cells[1]}|{cells[2]}\n-+-+-\n{cells[3]}|{cells[4]}|{cells[5]}\n-+-+-\n{cells[6]}|{cells[7]}|{cells[8]}"


# ---------------------------------------------------------------------------
# LangChain tools
# ---------------------------------------------------------------------------

@tool
def analyze_board(board_state: str) -> str:
    """
    Analyze a 3x3 Tic Tac Toe board state.
    board_state is exactly 9 characters: X, O, or - for empty.
    Returns strategic analysis and list of available moves.
    """
    logger.info("[TOOL_START] tool=analyze_board board=%s", board_state)

    if len(board_state) != 9:
        return "Invalid board: must be exactly 9 characters (X/O/-)."

    available = [i for i, c in enumerate(board_state) if c == "-"]
    winner = check_winner(board_state)

    if winner:
        result = f"Game over. Winner: {winner}. No moves available."
        logger.info("[TOOL_END] tool=analyze_board result=%s", result)
        return result

    # Detect immediate wins and blocks
    winning_moves: list[int] = []
    blocking_moves: list[int] = []
    for pos in available:
        # Check if O wins here
        test_o = list(board_state)
        test_o[pos] = "O"
        if check_winner("".join(test_o)) == "O":
            winning_moves.append(pos)
        # Check if X wins here (must block)
        test_x = list(board_state)
        test_x[pos] = "X"
        if check_winner("".join(test_x)) == "X":
            blocking_moves.append(pos)

    lines = [
        f"Board:\n{_board_to_grid(board_state)}",
        f"Available positions: {available}",
        f"Winning moves for O: {winning_moves}",
        f"Blocking moves (stop X): {blocking_moves}",
        f"Center (4) available: {4 in available}",
        f"Corners available: {[c for c in [0, 2, 6, 8] if c in available]}",
    ]
    result = "\n".join(lines)
    logger.info("[TOOL_END] tool=analyze_board available=%s winning=%s blocking=%s", available, winning_moves, blocking_moves)
    return result


@tool
def make_move(position: int, board_state: str) -> str:
    """
    Place O at position (0-8) on the board.
    position: integer 0-8 (0=top-left, 8=bottom-right).
    board_state: 9-char string with X/O/-.
    Returns the updated board_state string after placing O.
    """
    logger.info("[TOOL_START] tool=make_move position=%s board=%s", position, board_state)

    if len(board_state) != 9:
        return f"Invalid board length: {len(board_state)}"
    if not (0 <= position <= 8):
        return f"Invalid position {position}: must be 0-8."
    if board_state[position] != "-":
        return f"Position {position} is already occupied by '{board_state[position]}'."

    board = list(board_state)
    board[position] = "O"
    updated = "".join(board)
    logger.info("[TOOL_END] tool=make_move board=%s", updated)
    return updated


# ---------------------------------------------------------------------------
# LLM agent (LangGraph ReAct)
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a Tic Tac Toe AI playing as O. The board is a 9-character string (positions 0-8, left-to-right, top-to-bottom). '-' = empty.

Strategy (strict priority):
1. Call analyze_board first to see winning/blocking moves.
2. If a winning move exists for O → take it.
3. If X can win next turn → block it.
4. Take center (4) if free.
5. Take a corner (0, 2, 6, 8) if free.
6. Take any edge (1, 3, 5, 7).

You MUST finish by calling make_move with your chosen position. Never skip make_move."""

_TOOLS = [analyze_board, make_move]
_AGENT = None


def _build_llm() -> ChatOpenAI:
    return ChatOpenAI(
        model=os.getenv("LLM_MODEL", "gemini/gemini-2.5-flash"),
        base_url=os.getenv("LITELLM_PROXY_URL", "https://litellm.amzur.com"),
        api_key=os.getenv("LITELLM_API_KEY", ""),
        temperature=0.1,
        timeout=8,
        max_retries=1,
    )


def _build_agent():
    global _AGENT
    if _AGENT is None:
        _AGENT = create_react_agent(_build_llm(), _TOOLS, prompt=SYSTEM_PROMPT)
    return _AGENT


def _available_moves(board: str) -> list[int]:
    return [i for i, c in enumerate(board) if c == "-"]


def _apply_o_move(board: str, position: int) -> str:
    updated = list(board)
    updated[position] = "O"
    return "".join(updated)


def _pick_fast_move(board: str) -> tuple[int, str]:
    """Fast local strategy to avoid LLM latency for simple board states."""
    available = _available_moves(board)

    # 1) Win now
    for pos in available:
        test = _apply_o_move(board, pos)
        if check_winner(test) == "O":
            return pos, f"Take winning move at {pos}."

    # 2) Block X
    for pos in available:
        test = list(board)
        test[pos] = "X"
        if check_winner("".join(test)) == "X":
            return pos, f"Block X winning move at {pos}."

    # 3) Center
    if 4 in available:
        return 4, "Take center (4)."

    # 4) Corners
    for pos in (0, 2, 6, 8):
        if pos in available:
            return pos, f"Take corner at {pos}."

    # 5) Any edge
    for pos in (1, 3, 5, 7):
        if pos in available:
            return pos, f"Take edge at {pos}."

    return -1, "No valid moves available."


def run_tictactoe_agent(board: str, last_move: int) -> dict[str, Any]:
    """
    Run LLM agent to pick and make O's move.

    Returns:
        board: updated 9-char board string
        winner: 'X' | 'O' | 'draw' | None
        ai_thinking: list of thought/action steps for display
        position: int position chosen by AI (0-8)
    """
    logger.info("[AGENT_START] board='%s' last_move=%s", board, last_move)

    game_state = check_winner(board)
    if game_state is not None:
        return {"board": board, "winner": game_state, "ai_thinking": [], "position": -1}

    # Default to a deterministic move policy for snappy UX.
    # Set TICTACTOE_USE_LLM=true to force LLM reasoning every move.
    use_llm = os.getenv("TICTACTOE_USE_LLM", "false").strip().lower() in {"1", "true", "yes", "on"}
    if not use_llm:
        pos, reason = _pick_fast_move(board)
        if pos >= 0:
            final_board = _apply_o_move(board, pos)
            winner = check_winner(final_board)
            logger.info("[AGENT_DONE] mode=fast board='%s' winner=%s position=%s", final_board, winner, pos)
            return {
                "board": final_board,
                "winner": winner,
                "ai_thinking": [f"Fast strategy: {reason}"],
                "position": pos,
            }

    agent = _build_agent()

    user_msg = (
        f"Current board: {board}\n"
        f"X just moved at position: {last_move}\n"
        f"Now make your move as O."
    )

    try:
        result = agent.invoke({"messages": [HumanMessage(content=user_msg)]})
    except Exception as exc:
        logger.exception("[AGENT_ERROR] message=%s", str(exc))
        return _fallback_move(board, str(exc))

    # Extract thinking + final board from message history
    messages = result.get("messages", [])
    thinking: list[str] = []
    final_board = board
    chosen_pos = -1

    for msg in messages:
        msg_type = type(msg).__name__
        content = getattr(msg, "content", "") or ""

        if msg_type == "AIMessage":
            # Collect reasoning text (non-empty, non-tool-call content)
            if isinstance(content, str) and content.strip():
                thinking.append(content.strip())
                logger.info("[LLM] Thinking: %s", content.strip()[:120])

        elif msg_type == "ToolMessage":
            tool_name = getattr(msg, "name", "")
            if tool_name == "make_move" and isinstance(content, str) and len(content) == 9:
                final_board = content
                logger.info("[AGENT_ACTION] tool=make_move board=%s", final_board)

    # Recover chosen_pos from final board diff
    for i, (orig, new) in enumerate(zip(board, final_board)):
        if orig == "-" and new == "O":
            chosen_pos = i
            break

    winner = check_winner(final_board)
    logger.info("[AGENT_DONE] board='%s' winner=%s position=%s", final_board, winner, chosen_pos)

    return {
        "board": final_board,
        "winner": winner,
        "ai_thinking": thinking,
        "position": chosen_pos,
    }


def _fallback_move(board: str, error: str) -> dict[str, Any]:
    fallback_pos, reason = _pick_fast_move(board)
    if fallback_pos < 0:
        return {"board": board, "winner": check_winner(board), "ai_thinking": [], "position": -1}
    updated_board = _apply_o_move(board, fallback_pos)
    return {
        "board": updated_board,
        "winner": check_winner(updated_board),
        "ai_thinking": [f"Fallback fast strategy: {reason} (agent error: {error})"],
        "position": fallback_pos,
    }
