import { useState, useCallback } from 'react'

type Cell = 'X' | 'O' | null
type Winner = 'X' | 'O' | 'draw' | null

const EMPTY_BOARD = '---------'
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000/api'

function boardToCells(board: string): Cell[] {
  return board.split('').map((c) => (c === 'X' ? 'X' : c === 'O' ? 'O' : null))
}

function winningLine(cells: Cell[]): number[] | null {
  const lines = [
    [0, 1, 2], [3, 4, 5], [6, 7, 8],
    [0, 3, 6], [1, 4, 7], [2, 5, 8],
    [0, 4, 8], [2, 4, 6],
  ]
  for (const [a, b, c] of lines) {
    if (cells[a] && cells[a] === cells[b] && cells[a] === cells[c]) return [a, b, c]
  }
  return null
}

export default function TicTacToe() {
  const [board, setBoard] = useState(EMPTY_BOARD)
  const [thinking, setThinking] = useState(false)
  const [winner, setWinner] = useState<Winner>(null)
  const [status, setStatus] = useState('You are X. Click a cell to start!')
  const [aiSteps, setAiSteps] = useState<string[]>([])
  const [showSteps, setShowSteps] = useState(false)
  const [disabled, setDisabled] = useState(false)

  const cells = boardToCells(board)
  const highlighted = winningLine(cells)

  const resetGame = useCallback(() => {
    setBoard(EMPTY_BOARD)
    setWinner(null)
    setStatus('You are X. Click a cell to start!')
    setAiSteps([])
    setThinking(false)
    setDisabled(false)
  }, [])

  const handleCellClick = useCallback(
    async (idx: number) => {
      if (disabled || thinking || winner || cells[idx] !== null) return

      // Place X
      const newBoard = board.split('')
      newBoard[idx] = 'X'
      const boardAfterX = newBoard.join('')
      setBoard(boardAfterX)
      setDisabled(true)
      setThinking(true)
      setStatus('AI is thinking…')
      setAiSteps([])

      try {
        const res = await fetch(`${API_BASE_URL}/tictactoe/move`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ board: boardAfterX, last_move: idx }),
        })

        if (!res.ok) {
          const text = await res.text()
          setStatus(`Error: ${res.status} – ${text.slice(0, 120)}`)
          setThinking(false)
          setDisabled(false)
          return
        }

        const data: { board: string; winner: string | null; ai_thinking: string[]; position: number } =
          await res.json()

        setBoard(data.board)
        setAiSteps(data.ai_thinking ?? [])

        const w = data.winner as Winner
        setWinner(w)
        if (w === 'X') setStatus('🎉 You win!')
        else if (w === 'O') setStatus('🤖 AI wins!')
        else if (w === 'draw') setStatus("It's a draw!")
        else setStatus('Your turn (X)')
      } catch (err) {
        setStatus(`Network error: ${String(err)}`)
      } finally {
        setThinking(false)
        setDisabled(false)
      }
    },
    [board, cells, disabled, thinking, winner],
  )

  return (
    <div style={styles.page}>
      <div style={styles.card}>
        {/* Header */}
        <div style={styles.header}>
          <span style={styles.logo}>⚡</span>
          <h1 style={styles.title}>Tic Tac Toe</h1>
          <span style={styles.badge}>LangChain ReAct Agent</span>
        </div>

        {/* Status bar */}
        <div style={{ ...styles.statusBar, ...(thinking ? styles.statusBarThinking : {}) }}>
          {thinking && <span style={styles.spinner}>⟳ </span>}
          {status}
        </div>

        {/* Board */}
        <div style={styles.board}>
          {cells.map((cell, idx) => {
            const isWin = highlighted?.includes(idx) ?? false
            return (
              <button
                key={idx}
                style={{
                  ...styles.cell,
                  ...(cell === 'X' ? styles.cellX : {}),
                  ...(cell === 'O' ? styles.cellO : {}),
                  ...(isWin ? styles.cellWin : {}),
                  cursor: !cell && !disabled && !winner ? 'pointer' : 'default',
                }}
                onClick={() => handleCellClick(idx)}
                aria-label={`Cell ${idx}: ${cell ?? 'empty'}`}
              >
                {cell}
              </button>
            )
          })}
        </div>

        {/* Action buttons */}
        <div style={styles.actions}>
          <button style={styles.btnPrimary} onClick={resetGame}>
            New Game
          </button>
          {aiSteps.length > 0 && (
            <button style={styles.btnSecondary} onClick={() => setShowSteps((p) => !p)}>
              {showSteps ? 'Hide' : 'Show'} AI Reasoning ({aiSteps.length})
            </button>
          )}
        </div>

        {/* AI reasoning panel */}
        {showSteps && aiSteps.length > 0 && (
          <div style={styles.stepsPanel}>
            <h3 style={styles.stepsTitle}>🧠 AI Reasoning Steps</h3>
            {aiSteps.map((step, i) => (
              <pre key={i} style={styles.step}>
                {step}
              </pre>
            ))}
          </div>
        )}

        {/* Legend */}
        <div style={styles.legend}>
          <span style={{ ...styles.legendDot, background: '#3b82f6' }} /> You (X)
          &nbsp;&nbsp;
          <span style={{ ...styles.legendDot, background: '#f59e0b' }} /> AI (O)
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Inline styles (no extra CSS file needed)
// ---------------------------------------------------------------------------
const styles: Record<string, React.CSSProperties> = {
  page: {
    minHeight: '100vh',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    background: 'linear-gradient(135deg, #0f172a 0%, #1e293b 100%)',
    fontFamily: "'Inter', 'Segoe UI', sans-serif",
    padding: 16,
  },
  card: {
    background: '#1e293b',
    borderRadius: 20,
    padding: '32px 28px',
    boxShadow: '0 25px 60px rgba(0,0,0,0.5)',
    width: '100%',
    maxWidth: 480,
    color: '#f1f5f9',
  },
  header: {
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    marginBottom: 20,
  },
  logo: { fontSize: 28 },
  title: { margin: 0, fontSize: 24, fontWeight: 700, flex: 1 },
  badge: {
    fontSize: 11,
    fontWeight: 600,
    background: '#312e81',
    color: '#a5b4fc',
    padding: '4px 10px',
    borderRadius: 999,
    letterSpacing: '0.05em',
    textTransform: 'uppercase',
  },
  statusBar: {
    background: '#0f172a',
    borderRadius: 10,
    padding: '10px 16px',
    marginBottom: 24,
    fontSize: 15,
    fontWeight: 500,
    color: '#94a3b8',
    minHeight: 40,
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    transition: 'color 0.2s',
  },
  statusBarThinking: { color: '#f59e0b' },
  spinner: { display: 'inline-block', animation: 'spin 1s linear infinite', fontSize: 18 },
  board: {
    display: 'grid',
    gridTemplateColumns: 'repeat(3, 1fr)',
    gap: 10,
    marginBottom: 24,
  },
  cell: {
    height: 110,
    borderRadius: 14,
    border: '2px solid #334155',
    background: '#0f172a',
    fontSize: 44,
    fontWeight: 800,
    color: '#94a3b8',
    transition: 'all 0.15s',
    outline: 'none',
  },
  cellX: { color: '#60a5fa', borderColor: '#3b82f6' },
  cellO: { color: '#fbbf24', borderColor: '#f59e0b' },
  cellWin: { background: '#1d2d44', boxShadow: '0 0 0 3px #22c55e' },
  actions: {
    display: 'flex',
    gap: 10,
    marginBottom: 16,
    flexWrap: 'wrap',
  },
  btnPrimary: {
    flex: 1,
    padding: '12px 20px',
    borderRadius: 10,
    border: 'none',
    background: 'linear-gradient(135deg, #3b82f6, #6366f1)',
    color: '#fff',
    fontWeight: 600,
    fontSize: 14,
    cursor: 'pointer',
  },
  btnSecondary: {
    flex: 1,
    padding: '12px 20px',
    borderRadius: 10,
    border: '1px solid #334155',
    background: 'transparent',
    color: '#94a3b8',
    fontWeight: 600,
    fontSize: 14,
    cursor: 'pointer',
  },
  stepsPanel: {
    background: '#0f172a',
    borderRadius: 12,
    padding: 16,
    marginBottom: 16,
    maxHeight: 280,
    overflowY: 'auto',
  },
  stepsTitle: { margin: '0 0 12px', fontSize: 14, fontWeight: 600, color: '#a5b4fc' },
  step: {
    margin: '0 0 10px',
    padding: '10px 12px',
    background: '#1e293b',
    borderRadius: 8,
    fontSize: 12,
    color: '#cbd5e1',
    whiteSpace: 'pre-wrap',
    wordBreak: 'break-word',
    lineHeight: 1.5,
  },
  legend: {
    display: 'flex',
    alignItems: 'center',
    gap: 4,
    fontSize: 12,
    color: '#64748b',
  },
  legendDot: { display: 'inline-block', width: 10, height: 10, borderRadius: '50%' },
}
