import random
from collections import Counter

MIN_MAFIA_PLAYERS = 4

ROLE_LABELS = {
    "don": "Don",
    "mafia": "Mafiya",
    "detective": "Komissar",
    "doctor": "Doktor",
    "bomj": "Bomj",
    "mashuqa": "Mashuqa",
    "suicide": "Suidsit",
    "serial_killer": "Manyak",
}

MAFIA_TEAM = {"don", "mafia"}


def build_role_pool(player_count: int) -> list[str]:
    if player_count < MIN_MAFIA_PLAYERS:
        return []

    if player_count == 4:
        roles = ["mafia", "detective", "doctor", "bomj"]
    elif player_count == 5:
        roles = ["don", "detective", "doctor", "bomj", "mashuqa"]
    elif player_count == 6:
        roles = ["don", "mafia", "detective", "doctor", "bomj", "mashuqa"]
    elif player_count == 7:
        roles = ["don", "mafia", "detective", "doctor", "bomj", "mashuqa", "suicide"]
    else:
        roles = ["don", "mafia", "detective", "doctor", "bomj", "mashuqa", "suicide", "serial_killer"]
        extra_pool = ["mafia", "detective", "doctor", "bomj", "mashuqa"]
        idx = 0
        while len(roles) < player_count:
            roles.append(extra_pool[idx % len(extra_pool)])
            idx += 1

    return roles[:player_count]


def _empty_night_actions() -> dict:
    return {
        "mafia_votes": {},          # voter -> target
        "doctor_target": None,
        "mashuqa_target": None,
        "bomj_target": None,
        "bomj_result": None,          # {"target": ..., "visitors": [...]}
        "sk_target": None,
        "detective_target": None,
        "detective_result": None,     # {"target": ..., "is_mafia": ...}
    }


def init_mafia_state(players: list[str], host_username: str) -> dict:
    ordered = list(dict.fromkeys([host_username] + list(players or [])))
    can_start = len(ordered) >= MIN_MAFIA_PLAYERS

    roles_map: dict[str, str] = {}
    if can_start:
        pool = build_role_pool(len(ordered))
        random.shuffle(pool)
        roles_map = {p: pool[i] for i, p in enumerate(ordered)}

    return {
        "game_type": "mafia",
        "phase": "night" if can_start else "lobby",
        "round": 1 if can_start else 0,
        "players": ordered,
        "alive": list(ordered),
        "roles": roles_map,
        "night_actions": _empty_night_actions(),
        "day_votes": {},
        "last_night_summary": None,
        "last_eliminated": None,
        "winner": None,  # "mafia" | "town" | "suicide" | "serial_killer" | None
        "history": [
            {
                "by": "system",
                "text": (
                    f"Mafiya 1-kechasi boshlandi ({len(ordered)} o'yinchi)."
                    if can_start
                    else f"Mafiya lobbisi. Boshlash uchun kamida {MIN_MAFIA_PLAYERS} o'yinchi kerak."
                ),
            }
        ],
    }


def _check_winner(state: dict) -> str | None:
    alive = list(state.get("alive") or [])
    roles = state.get("roles") or {}

    mafia_alive = [p for p in alive if roles.get(p) in MAFIA_TEAM]
    sk_alive = [p for p in alive if roles.get(p) == "serial_killer"]
    town_alive = [
        p for p in alive
        if roles.get(p) not in MAFIA_TEAM and roles.get(p) != "serial_killer"
    ]

    if len(alive) == 1 and sk_alive:
        return "serial_killer"
    if not mafia_alive and not sk_alive:
        return "town"
    if mafia_alive and not sk_alive and len(mafia_alive) >= len(town_alive):
        return "mafia"
    return None


def _win_text(winner: str) -> str:
    return {
        "mafia": "Mafiya g'olib bo'ldi!",
        "town": "Shahar (tinch tomon) g'olib bo'ldi!",
        "suicide": "Suidsit o'z maqsadiga erishib g'olib bo'ldi!",
        "serial_killer": "Manyak g'olib bo'ldi!",
    }.get(winner, "O'yin tugadi!")


def _resolve_night(state: dict, history: list[dict]) -> str:
    alive = list(state.get("alive") or [])
    roles = state.get("roles") or {}
    night = dict(state.get("night_actions") or _empty_night_actions())

    blocked = night.get("mashuqa_target")
    doctor_user = next((p for p in alive if roles.get(p) == "doctor"), None)
    sk_user = next((p for p in alive if roles.get(p) == "serial_killer"), None)
    bomj_user = next((p for p in alive if roles.get(p) == "bomj"), None)

    doctor_target = None if (blocked and doctor_user == blocked) else night.get("doctor_target")
    sk_target = None if (blocked and sk_user == blocked) else night.get("sk_target")
    bomj_target = None if (blocked and bomj_user == blocked) else night.get("bomj_target")

    mafia_votes = dict(night.get("mafia_votes") or {})
    mafia_target = None
    active_mafia_voters = [v for v in mafia_votes if v in alive and v != blocked]
    if active_mafia_voters:
        counts = Counter(mafia_votes[v] for v in active_mafia_voters if mafia_votes[v] in alive)
        if counts:
            top = counts.most_common()
            if len(top) == 1 or top[0][1] > top[1][1]:
                mafia_target = top[0][0]

    # Bomj kuzatuvi: nishonga borgan faol tungi ishtirokchilar
    visitors: list[str] = []
    if bomj_target:
        if mafia_target == bomj_target:
            visitors.extend([m for m in alive if roles.get(m) in MAFIA_TEAM and m != blocked])
        if doctor_target == bomj_target and doctor_user:
            visitors.append(doctor_user)
        if sk_target == bomj_target and sk_user:
            visitors.append(sk_user)
        det_target = night.get("detective_target")
        det_user = next((p for p in alive if roles.get(p) == "detective"), None)
        if det_target == bomj_target and det_user and det_user != blocked:
            visitors.append(det_user)
        night["bomj_result"] = {
            "target": bomj_target,
            "visitors": list(dict.fromkeys(visitors)),
        }
        state["night_actions"] = night

    killed: list[str] = []
    saved_notes: list[str] = []

    for target, source in ((mafia_target, "mafiya"), (sk_target, "manyak")):
        if not target or target not in alive:
            continue
        if target == doctor_target:
            saved_notes.append(f"Doktor bir o'yinchini ({source}) hujumidan qutqardi.")
            continue
        if target not in killed:
            killed.append(target)

    if killed:
        alive = [p for p in alive if p not in killed]
        summary = "Kecha halok bo'lganlar: " + ", ".join(f"@{u}" for u in killed) + "."
    else:
        summary = "Kecha tinch o'tdi, hech kim halok bo'lmadi."

    if saved_notes:
        summary += " " + " ".join(saved_notes)

    state["alive"] = alive
    state["last_night_summary"] = summary
    state["last_eliminated"] = killed[-1] if killed else None
    state["day_votes"] = {}
    history.append({"by": "system", "text": summary})

    winner = _check_winner(state)
    if winner:
        state["phase"] = "finished"
        state["winner"] = winner
        win_txt = _win_text(winner)
        history.append({"by": "system", "text": win_txt})
        return f"{summary} {win_txt}"

    state["phase"] = "day_vote"
    history.append({"by": "system", "text": f"{state['round']}-kun: ovoz berish boshlandi."})
    return f"{summary} Kunduzgi ovoz berish boshlandi."


def _resolve_day_votes(state: dict, history: list[dict]) -> str:
    alive = list(state.get("alive") or [])
    roles = state.get("roles") or {}
    votes = dict(state.get("day_votes") or {})

    tally = Counter(v for voter, v in votes.items() if voter in alive and (v == "skip" or v in alive))
    eliminated = None
    if tally:
        top = tally.most_common()
        choice, count = top[0]
        is_tie = len(top) > 1 and top[1][1] == count
        if not is_tie and choice != "skip":
            eliminated = choice
            alive = [p for p in alive if p != eliminated]
            msg = f"Ovoz berish yakuni: @{eliminated} shahardan chiqarildi."
        else:
            msg = "Ovoz berishda durang yoki o'tkazib yuborish ko'p bo'ldi. Hech kim chiqarilmadi."
    else:
        msg = "Ovozlar tushmadi. Hech kim chiqarilmadi."

    state["alive"] = alive
    state["last_eliminated"] = eliminated
    state["day_votes"] = {}
    history.append({"by": "system", "text": msg})

    if eliminated and roles.get(eliminated) == "suicide":
        state["phase"] = "finished"
        state["winner"] = "suicide"
        win_txt = _win_text("suicide")
        history.append({"by": "system", "text": win_txt})
        return f"{msg} {win_txt}"

    winner = _check_winner(state)
    if winner:
        state["phase"] = "finished"
        state["winner"] = winner
        win_txt = _win_text(winner)
        history.append({"by": "system", "text": win_txt})
        return f"{msg} {win_txt}"

    state["round"] = int(state.get("round") or 1) + 1
    state["phase"] = "night"
    state["night_actions"] = _empty_night_actions()
    history.append({"by": "system", "text": f"{state['round']}-kecha boshlandi."})
    return f"{msg} {state['round']}-kecha boshlandi."


def apply_mafia_event(state: dict, username: str, payload: dict) -> tuple[bool, str, dict]:
    state = dict(state or {})
    players = list(state.get("players") or [])
    if not players:
        return False, "Xonada o'yinchi yo'q.", state

    if username not in players and state.get("phase") == "lobby":
        players.append(username)
        state["players"] = players

    action = (payload or {}).get("action") or (payload or {}).get("type") or ""
    history = list(state.get("history") or [])
    phase = state.get("phase") or "lobby"
    roles = dict(state.get("roles") or {})
    alive = list(state.get("alive") or [])

    if action == "start_mafia":
        if phase in ("night", "day_vote") and not state.get("winner"):
            return False, "Mafiya o'yini allaqachon davom etmoqda.", state
        if len(players) < MIN_MAFIA_PLAYERS:
            return (
                False,
                f"Mafiya boshlash uchun kamida {MIN_MAFIA_PLAYERS} ishtirokchi kerak (hozir {len(players)} ta).",
                state,
            )
        fresh = init_mafia_state(players, players[0])
        return True, "Yangi Mafiya o'yini boshlandi! Rollar tarqatildi.", fresh

    if state.get("winner") or phase == "finished":
        if action == "restart_mafia":
            if len(players) < MIN_MAFIA_PLAYERS:
                return False, f"Qayta boshlash uchun kamida {MIN_MAFIA_PLAYERS} o'yinchi kerak.", state
            fresh = init_mafia_state(players, players[0])
            return True, "Mafiya o'yini qayta boshlandi.", fresh
        return False, "O'yin tugagan.", state

    if username not in alive:
        return False, "Siz o'yindan chiqib ketgansiz (tomoshabin).", state

    my_role = roles.get(username)

    if phase == "night":
        night = dict(state.get("night_actions") or _empty_night_actions())
        target = (payload or {}).get("target")

        if action == "mafia_kill":
            if my_role not in MAFIA_TEAM:
                return False, "Faqat Don yoki Mafiya hujum qila oladi.", state
            if target not in alive or roles.get(target) in MAFIA_TEAM:
                return False, "Noto'g'ri nishon tanlandi.", state
            votes = dict(night.get("mafia_votes") or {})
            votes[username] = target
            night["mafia_votes"] = votes
            state["night_actions"] = night
            return True, "Tungi hujum ovozi qabul qilindi.", state

        if action == "doctor_save":
            if my_role != "doctor":
                return False, "Faqat Doktor davolay oladi.", state
            if target not in alive:
                return False, "Noto'g'ri o'yinchi tanlandi.", state
            night["doctor_target"] = target
            state["night_actions"] = night
            return True, "Doktor tanlovi saqlandi.", state

        if action == "mashuqa_block":
            if my_role != "mashuqa":
                return False, "Faqat Mashuqa bloklay oladi.", state
            if target not in alive or target == username:
                return False, "Noto'g'ri o'yinchi tanlandi.", state
            night["mashuqa_target"] = target
            state["night_actions"] = night
            return True, "Mashuqa tanlovi saqlandi.", state

        if action == "bomj_watch":
            if my_role != "bomj":
                return False, "Faqat Bomj kuzata oladi.", state
            if target not in alive or target == username:
                return False, "Noto'g'ri o'yinchi tanlandi.", state
            night["bomj_target"] = target
            state["night_actions"] = night
            return True, "Bomj kuzatuv nishoni saqlandi.", state

        if action == "sk_kill":
            if my_role != "serial_killer":
                return False, "Faqat Manyak bu amalni bajara oladi.", state
            if target not in alive or target == username:
                return False, "Noto'g'ri o'yinchi tanlandi.", state
            night["sk_target"] = target
            state["night_actions"] = night
            return True, "Manyak nishonni tanladi.", state

        if action == "detective_check":
            if my_role != "detective":
                return False, "Faqat Komissar tekshira oladi.", state
            if target not in alive or target == username:
                return False, "Noto'g'ri o'yinchi tanlandi.", state
            # Don tekshiruvda tinch aholi bo'lib ko'rinadi
            is_mafia = roles.get(target) == "mafia"
            night["detective_target"] = target
            night["detective_result"] = {"target": target, "is_mafia": is_mafia}
            state["night_actions"] = night
            verdict = "MAFIYA" if is_mafia else "Tinch aholi"
            return True, f"Tekshiruv natijasi: @{target} — {verdict}.", state

        if action == "end_night":
            if username != players[0]:
                return False, "Kechani faqat host yakunlashi mumkin.", state
            msg = _resolve_night(state, history)
            state["history"] = history[-60:]
            return True, msg, state

        return False, "Kechasi uchun noto'g'ri amal.", state

    if phase == "day_vote":
        if action == "day_vote":
            target = (payload or {}).get("target")
            if target != "skip" and target not in alive:
                return False, "Noto'g'ri nomzod tanlandi.", state
            day_votes = dict(state.get("day_votes") or {})
            day_votes[username] = target
            state["day_votes"] = day_votes
            label = "O'tkazib yuborish" if target == "skip" else f"@{target}"
            history.append({"by": username, "text": f"Ovoz berdi: {label}."})
            state["history"] = history[-60:]

            if len(day_votes) >= len(alive):
                msg = _resolve_day_votes(state, history)
                state["history"] = history[-60:]
                return True, msg, state
            return True, f"@{username} ovoz berdi.", state

        if action == "end_day_vote":
            if username != players[0]:
                return False, "Ovoz berishni faqat host yakunlashi mumkin.", state
            msg = _resolve_day_votes(state, history)
            state["history"] = history[-60:]
            return True, msg, state

        return False, "Kunduzgi bosqich uchun noto'g'ri amal.", state

    return False, "Noma'lum Mafiya amali.", state


def sanitize_mafia_state_for_user(state: dict, username: str) -> dict:
    players = list(state.get("players") or [])
    alive = list(state.get("alive") or [])
    roles = dict(state.get("roles") or {})
    phase = state.get("phase") or "lobby"
    winner = state.get("winner")

    my_role = roles.get(username)
    teammates = []
    if my_role in MAFIA_TEAM and phase != "finished" and not winner:
        teammates = [p for p in players if roles.get(p) in MAFIA_TEAM and p != username]

    night = state.get("night_actions") or {}
    detective_result = night.get("detective_result") if my_role == "detective" else None
    bomj_result = night.get("bomj_result") if my_role == "bomj" else None

    public_roles = roles if (phase == "finished" or winner) else ({username: my_role} if my_role else {})

    return {
        "game_type": "mafia",
        "phase": phase,
        "round": int(state.get("round") or 0),
        "min_players": MIN_MAFIA_PLAYERS,
        "players": players,
        "alive": alive,
        "my_role": my_role,
        "my_role_label": ROLE_LABELS.get(my_role, "Tomoshabin"),
        "mafia_teammates": teammates,
        "roles": public_roles,
        "role_counts": dict(Counter(roles.values())) if (phase == "finished" or winner) else {},
        "day_votes_count": len(state.get("day_votes") or {}),
        "alive_count": len(alive),
        "detective_result": detective_result,
        "bomj_result": bomj_result,
        "last_night_summary": state.get("last_night_summary"),
        "last_eliminated": state.get("last_eliminated"),
        "winner": winner,
        "history": list(state.get("history") or [])[-40:],
    }