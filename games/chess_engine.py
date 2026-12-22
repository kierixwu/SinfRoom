START_BOARD = [
    ["♜", "♞", "♝", "♛", "♚", "♝", "♞", "♜"],
    ["♟", "♟", "♟", "♟", "♟", "♟", "♟", "♟"],
    ["", "", "", "", "", "", "", ""],
    ["", "", "", "", "", "", "", ""],
    ["", "", "", "", "", "", "", ""],
    ["", "", "", "", "", "", "", ""],
    ["♙", "♙", "♙", "♙", "♙", "♙", "♙", "♙"],
    ["♖", "♘", "♗", "♕", "♔", "♗", "♘", "♖"],
]

WHITE_PIECES = set("♖♘♗♕♔♙")
BLACK_PIECES = set("♜♞♝♛♚♟")

PIECE_TYPE = {
    "♙": "pawn", "♟": "pawn",
    "♖": "rook", "♜": "rook",
    "♘": "knight", "♞": "knight",
    "♗": "bishop", "♝": "bishop",
    "♕": "queen", "♛": "queen",
    "♔": "king", "♚": "king",
}

PROMOTION_MAP = {"white": "♕", "black": "♛"}


def opposite_color(color: str) -> str:
    return "black" if color == "white" else "white"


def piece_color(piece: str):
    if piece in WHITE_PIECES:
        return "white"
    if piece in BLACK_PIECES:
        return "black"
    return None


def clone_board(board):
    return [list(row) for row in board]


def in_bounds(r: int, c: int) -> bool:
    return 0 <= r < 8 and 0 <= c < 8


def find_king(board, color: str):
    target = "♔" if color == "white" else "♚"
    for r in range(8):
        for c in range(8):
            if board[r][c] == target:
                return (r, c)
    return None


def is_square_attacked(board, target_r: int, target_c: int, by_color: str) -> bool:
    pawn_dir = 1 if by_color == "white" else -1
    pawn_sym = "♙" if by_color == "white" else "♟"
    for dc in (-1, 1):
        pr, pc = target_r + pawn_dir, target_c + dc
        if in_bounds(pr, pc) and board[pr][pc] == pawn_sym:
            return True

    knight_sym = "♘" if by_color == "white" else "♞"
    for dr, dc in ((-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)):
        nr, nc = target_r + dr, target_c + dc
        if in_bounds(nr, nc) and board[nr][nc] == knight_sym:
            return True

    king_sym = "♔" if by_color == "white" else "♚"
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            kr, kc = target_r + dr, target_c + dc
            if in_bounds(kr, kc) and board[kr][kc] == king_sym:
                return True

    ortho_set = {"♖", "♕"} if by_color == "white" else {"♜", "♛"}
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        r, c = target_r + dr, target_c + dc
        while in_bounds(r, c):
            p = board[r][c]
            if p:
                if p in ortho_set:
                    return True
                break
            r += dr
            c += dc

    diag_set = {"♗", "♕"} if by_color == "white" else {"♝", "♛"}
    for dr, dc in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        r, c = target_r + dr, target_c + dc
        while in_bounds(r, c):
            p = board[r][c]
            if p:
                if p in diag_set:
                    return True
                break
            r += dr
            c += dc

    return False


def is_in_check(board, color: str) -> bool:
    king_pos = find_king(board, color)
    if not king_pos:
        return False
    return is_square_attacked(board, king_pos[0], king_pos[1], opposite_color(color))


def pseudo_legal_moves_for_piece(board, r: int, c: int):
    piece = board[r][c]
    color = piece_color(piece)
    if not color:
        return []

    ptype = PIECE_TYPE[piece]
    moves = []

    if ptype == "pawn":
        step = -1 if color == "white" else 1
        start_row = 6 if color == "white" else 1
        nr = r + step
        if in_bounds(nr, c) and not board[nr][c]:
            moves.append((nr, c))
            nr2 = r + 2 * step
            if r == start_row and in_bounds(nr2, c) and not board[nr2][c]:
                moves.append((nr2, c))
        for dc in (-1, 1):
            nc = c + dc
            if in_bounds(nr, nc) and board[nr][nc] and piece_color(board[nr][nc]) == opposite_color(color):
                moves.append((nr, nc))

    elif ptype == "knight":
        for dr, dc in ((-2, -1), (-2, 1), (-1, -2), (-1, 2), (1, -2), (1, 2), (2, -1), (2, 1)):
            nr, nc = r + dr, c + dc
            if in_bounds(nr, nc) and piece_color(board[nr][nc]) != color:
                moves.append((nr, nc))

    elif ptype == "king":
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                if dr == 0 and dc == 0:
                    continue
                nr, nc = r + dr, c + dc
                if in_bounds(nr, nc) and piece_color(board[nr][nc]) != color:
                    moves.append((nr, nc))

    else:
        dirs = []
        if ptype in ("rook", "queen"):
            dirs.extend([(-1, 0), (1, 0), (0, -1), (0, 1)])
        if ptype in ("bishop", "queen"):
            dirs.extend([(-1, -1), (-1, 1), (1, -1), (1, 1)])
        for dr, dc in dirs:
            nr, nc = r + dr, c + dc
            while in_bounds(nr, nc):
                target = board[nr][nc]
                if not target:
                    moves.append((nr, nc))
                else:
                    if piece_color(target) != color:
                        moves.append((nr, nc))
                    break
                nr += dr
                nc += dc

    return moves


def get_legal_moves_for_square(board, r: int, c: int):
    piece = board[r][c]
    color = piece_color(piece)
    if not color:
        return []

    legal = []
    for tr, tc in pseudo_legal_moves_for_piece(board, r, c):
        if board[tr][tc] in ("♔", "♚"):
            continue
        nxt = clone_board(board)
        nxt[tr][tc] = piece
        nxt[r][c] = ""
        if not is_in_check(nxt, color):
            legal.append((tr, tc))
    return legal


def has_any_legal_move(board, color: str) -> bool:
    for r in range(8):
        for c in range(8):
            if piece_color(board[r][c]) == color and get_legal_moves_for_square(board, r, c):
                return True
    return False


def compute_legal_moves_map(board, color: str):
    mapping = {}
    for r in range(8):
        for c in range(8):
            if piece_color(board[r][c]) == color:
                targets = get_legal_moves_for_square(board, r, c)
                if targets:
                    mapping[f"{r},{c}"] = [[tr, tc] for tr, tc in targets]
    return mapping


def apply_move(board, turn: str, src: dict, dst: dict):
    try:
        fr, fc = int(src["r"]), int(src["c"])
        tr, tc = int(dst["r"]), int(dst["c"])
    except (KeyError, TypeError, ValueError):
        return {"ok": False, "error": "Noto‘g‘ri koordinata."}

    if not (in_bounds(fr, fc) and in_bounds(tr, tc)):
        return {"ok": False, "error": "Taxtadan tashqari yurish."}

    piece = board[fr][fc]
    color = piece_color(piece)
    if not color:
        return {"ok": False, "error": "Tanlangan katak bo‘sh."}
    if color != turn:
        return {"ok": False, "error": f"Hozir {turn} navbati."}

    legal_targets = get_legal_moves_for_square(board, fr, fc)
    if (tr, tc) not in legal_targets:
        if is_in_check(board, color):
            return {"ok": False, "error": "Shoh (check) holatida faqat shohni himoya qiladigan yurish mumkin."}
        return {"ok": False, "error": "Bu figura bu katakka yura olmaydi."}

    captured = board[tr][tc]
    nxt = clone_board(board)
    moved_piece = PROMOTION_MAP[color] if (PIECE_TYPE[piece] == "pawn" and tr in (0, 7)) else piece
    nxt[tr][tc] = moved_piece
    nxt[fr][fc] = ""

    next_turn = opposite_color(turn)
    next_in_check = is_in_check(nxt, next_turn)
    next_has_moves = has_any_legal_move(nxt, next_turn)

    status = "playing"
    winner = None
    event_note = ""

    if not next_has_moves:
        status = "finished"
        if next_in_check:
            winner = turn
            event_note = f" — MOT! {winner.upper()} g‘olib!"
        else:
            winner = "draw"
            event_note = " — PAT! Durang."
    elif next_in_check:
        event_note = f" — SHOH {next_turn}ga!"

    return {
        "ok": True,
        "board": nxt,
        "piece": moved_piece,
        "captured": captured,
        "from": (fr, fc),
        "to": (tr, tc),
        "next_turn": next_turn,
        "status": status,
        "winner": winner,
        "in_check": next_in_check,
        "event_note": event_note,
        "legal_moves": compute_legal_moves_map(nxt, next_turn) if status == "playing" else {},
    }