import random

COLORS = ("red", "yellow", "green", "blue")
VALUES = ("0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "skip", "reverse", "draw2")


def _card_label(card: dict) -> str:
    color_map = {
        "red": "Qizil",
        "yellow": "Sariq",
        "green": "Yashil",
        "blue": "Ko'k",
        "wild": "Wild",
    }
    val_map = {
        "skip": "Skip",
        "reverse": "Reverse",
        "draw2": "+2",
        "wild": "Rang tanlash",
        "wild4": "+4",
    }
    c = color_map.get(card.get("color"), card.get("color", ""))
    v = val_map.get(card.get("value"), card.get("value", ""))
    if card.get("color") == "wild":
        return v
    return f"{c} {v}".strip()


def build_deck() -> list[dict]:
    deck = []
    cid = 1
    for color in COLORS:
        deck.append({"id": f"c{cid}", "color": color, "value": "0"})
        cid += 1
        for val in VALUES[1:]:
            for _ in range(2):
                deck.append({"id": f"c{cid}", "color": color, "value": val})
                cid += 1
    for _ in range(4):
        deck.append({"id": f"w{cid}", "color": "wild", "value": "wild"})
        cid += 1
        deck.append({"id": f"w{cid}", "color": "wild", "value": "wild4"})
        cid += 1
    random.shuffle(deck)
    return deck


def init_uno_state(players: list[str], host_username: str) -> dict:
    ordered = list(dict.fromkeys([host_username] + list(players or [])))
    deck = build_deck()
    hands = {}
    for p in ordered:
        hands[p] = [deck.pop() for _ in range(7)]

    discard = []
    while deck:
        top = deck.pop()
        if top["color"] != "wild":
            discard.append(top)
            break
        deck.insert(0, top)

    top_card = discard[-1] if discard else {"id": "init", "color": "red", "value": "5"}

    return {
        "game_type": "uno",
        "phase": "playing" if len(ordered) >= 2 else "lobby",
        "players": ordered,
        "hands": hands,
        "deck": deck,
        "discard": discard,
        "current_color": top_card["color"],
        "current_value": top_card["value"],
        "turn_index": 0,
        "direction": 1,
        "pending_draw": 0,
        "pending_draw_type": None,  # "draw2" | "wild4" | None
        "uno_called": {},
        "winner": None,
        "history": [
            {
                "by": "system",
                "text": f"UNO boshlandi. Yuqori karta: {_card_label(top_card)}",
            }
        ],
    }


def _ensure_deck(state: dict):
    if state.get("deck"):
        return
    discard = list(state.get("discard") or [])
    if len(discard) <= 1:
        state["deck"] = build_deck()
        return
    top = discard[-1]
    rest = [c for c in discard[:-1] if c.get("color") != "wild"]
    random.shuffle(rest)
    state["deck"] = rest
    state["discard"] = [top]


def can_stack_on_pending(pending_type: str | None, card: dict) -> bool:
    val = card.get("value")
    if pending_type == "wild4":
        return val == "wild4"
    if pending_type == "draw2":
        return val in ("draw2", "wild4")
    return False


def can_play_card(state: dict, card: dict) -> bool:
    pending_draw = int(state.get("pending_draw") or 0)
    if pending_draw > 0:
        return can_stack_on_pending(state.get("pending_draw_type"), card)
    if card.get("color") == "wild":
        return True
    return (
        card.get("color") == state.get("current_color")
        or card.get("value") == state.get("current_value")
    )


def _next_index(idx: int, total: int, direction: int, steps: int = 1) -> int:
    return (idx + direction * steps) % total


def apply_uno_event(state: dict, username: str, payload: dict) -> tuple[bool, str, dict]:
    state = dict(state or {})
    players = list(state.get("players") or [])
    if not players:
        return False, "Xonada o'yinchi yo'q.", state

    if username not in players:
        players.append(username)
        state["players"] = players
        hands = dict(state.get("hands") or {})
        _ensure_deck(state)
        hands[username] = [state["deck"].pop() for _ in range(7) if state["deck"]]
        state["hands"] = hands

    action = (payload or {}).get("action") or (payload or {}).get("type") or ""
    hands = {k: list(v) for k, v in (state.get("hands") or {}).items()}
    history = list(state.get("history") or [])

    if action == "start_uno":
        if state.get("phase") == "playing" and not state.get("winner"):
            return False, "O'yin hali tugamagan! Tugamaguncha yangi UNO boshlab bo'lmaydi.", state
        if len(players) < 2:
            return False, "UNO boshlash uchun kamida 2 o'yinchi kerak.", state
        fresh = init_uno_state(players, players[0])
        return True, "Yangi UNO o'yini boshlandi.", fresh

    if state.get("winner"):
        if action == "restart_uno":
            fresh = init_uno_state(players, players[0])
            return True, "UNO qayta boshlandi.", fresh
        return False, f"O'yin tugagan. G'olib: @{state['winner']}", state

    turn_index = int(state.get("turn_index", 0)) % len(players)
    current_player = players[turn_index]
    direction = int(state.get("direction", 1))
    pending_draw = int(state.get("pending_draw") or 0)
    pending_draw_type = state.get("pending_draw_type")
    uno_called = dict(state.get("uno_called") or {})

    if action == "call_uno":
        uno_called[username] = True
        state["uno_called"] = uno_called
        history.append({"by": username, "text": "UNO! deb e'lon qildi."})
        state["history"] = history[-40:]
        return True, f"@{username} UNO dedi!", state

    if username != current_player:
        return False, f"Hozir @{current_player} navbati.", state

    # O'yinchi + zarbani qabul qilib olishni tanladi
    if action == "accept_draw":
        if pending_draw <= 0:
            return False, "Qabul qilinadigan + karta yo'q.", state
        for _ in range(pending_draw):
            _ensure_deck(state)
            if state["deck"]:
                hands[username].append(state["deck"].pop())
        uno_called[username] = False
        next_idx = _next_index(turn_index, len(players), direction, 1)
        msg_txt = f"+{pending_draw} karta oldi va navbatni o'tkazdi."
        state.update({
            "hands": hands,
            "pending_draw": 0,
            "pending_draw_type": None,
            "uno_called": uno_called,
            "turn_index": next_idx,
            "history": (history + [{"by": username, "text": msg_txt}])[-40:],
        })
        return True, f"@{username} {msg_txt}", state

    if action == "draw_card":
        if pending_draw > 0:
            return False, f"Avval +{pending_draw} kartani oling yoki mos + karta tashlang.", state
        _ensure_deck(state)
        card = state["deck"].pop() if state["deck"] else {"id": "d_extra", "color": "blue", "value": "1"}
        hands[username].append(card)
        uno_called[username] = False
        next_idx = _next_index(turn_index, len(players), direction, 1)
        state.update({
            "hands": hands,
            "uno_called": uno_called,
            "turn_index": next_idx,
            "history": (history + [{"by": username, "text": "Karta oldi va navbatni o'tkazdi."}])[-40:],
        })
        return True, f"@{username} karta oldi.", state

    if action in ("play_card", "play_cards"):
        raw_ids = (payload or {}).get("card_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            single_id = (payload or {}).get("card_id")
            raw_ids = [single_id] if single_id else []

        card_ids = list(dict.fromkeys([cid for cid in raw_ids if cid]))
        if not card_ids:
            return False, "Kamida bitta karta tanlang.", state

        chosen_color = (payload or {}).get("chosen_color") or "red"
        if chosen_color not in COLORS:
            chosen_color = "red"

        user_hand = list(hands.get(username, []))
        hand_by_id = {c.get("id"): c for c in user_hand}

        selected_cards = []
        for cid in card_ids:
            card = hand_by_id.get(cid)
            if not card:
                return False, "Tanlangan kartalardan biri qo'lingizda topilmadi.", state
            selected_cards.append(card)

        first_card = selected_cards[0]
        if not can_play_card(state, first_card):
            if pending_draw_type == "wild4":
                return False, "+4 ustidan faqat +4 tashlash mumkin.", state
            if pending_draw_type == "draw2":
                return False, "+2 ustidan faqat +2 yoki +4 tashlash mumkin.", state
            return False, "Bu kartani hozir tashlab bo'lmaydi.", state

        first_value = first_card.get("value")
        for card in selected_cards[1:]:
            if card.get("value") != first_value:
                return False, "Faqat bir xil raqam yoki belgili kartalarni birga tashlash mumkin.", state

        if first_card.get("color") == "wild" and any(c.get("color") != "wild" for c in selected_cards):
            return False, "Wild/+4 kartani rangli karta bilan aralashtirib tashlab bo'lmaydi.", state

        selected_set = set(card_ids)
        remaining_hand = [c for c in user_hand if c.get("id") not in selected_set]
        hands[username] = remaining_hand

        discard = list(state.get("discard") or [])
        discard.extend(selected_cards)

        labels_txt = ", ".join(_card_label(c) for c in selected_cards)
        count = len(selected_cards)

        if len(remaining_hand) == 0:
            state.update({
                "hands": hands,
                "discard": discard,
                "pending_draw": 0,
                "pending_draw_type": None,
                "phase": "finished",
                "winner": username,
                "history": (history + [{"by": username, "text": f"G'olib bo'ldi! ({labels_txt})"}])[-40:],
            })
            return True, f"@{username} UNO o'yinida g'olib bo'ldi!", state

        if len(remaining_hand) > 1:
            uno_called[username] = False

        steps = 1
        extra_msg = f" ({count} ta karta)" if count > 1 else ""
        last_card = selected_cards[-1]

        if last_card.get("color") == "wild":
            state["current_color"] = chosen_color
            state["current_value"] = last_card.get("value")
            extra_msg += f" [rang: {chosen_color}]"
            if last_card.get("value") == "wild4":
                new_pending = pending_draw + (4 * count)
                victim = players[_next_index(turn_index, len(players), direction, 1)]
                state["pending_draw"] = new_pending
                state["pending_draw_type"] = "wild4"
                steps = 1
                extra_msg += f", @{victim} ga +{new_pending} zarba o'tdi"
        else:
            state["current_color"] = last_card.get("color")
            state["current_value"] = last_card.get("value")
            val = last_card.get("value")
            if val == "draw2":
                new_pending = pending_draw + (2 * count)
                victim = players[_next_index(turn_index, len(players), direction, 1)]
                state["pending_draw"] = new_pending
                state["pending_draw_type"] = "draw2"
                steps = 1
                extra_msg += f", @{victim} ga +{new_pending} zarba o'tdi"
            elif val == "reverse":
                if len(players) == 2:
                    steps = 2 if (count % 2 == 1) else 1
                else:
                    if count % 2 == 1:
                        direction *= -1
                    steps = 1
            elif val == "skip":
                steps = 1 + count
                extra_msg += f", {count} navbat o'tkazildi"

        next_idx = _next_index(turn_index, len(players), direction, steps)
        state.update({
            "hands": hands,
            "discard": discard,
            "direction": direction,
            "uno_called": uno_called,
            "turn_index": next_idx,
            "history": (history + [{"by": username, "text": f"{labels_txt} tashladi{extra_msg}."}])[-40:],
        })
        return True, f"@{username} {labels_txt} tashladi{extra_msg}.", state

    return False, "Noma'lum UNO amali.", state


def sanitize_uno_state_for_user(state: dict, username: str) -> dict:
    hands_src = state.get("hands") or {}
    players = list(state.get("players") or [])
    turn_index = int(state.get("turn_index", 0)) % max(len(players), 1)
    current_turn = players[turn_index] if players else None

    counts = {p: len(hands_src.get(p, [])) for p in players}
    discard = list(state.get("discard") or [])
    top_card = discard[-1] if discard else None

    return {
        "game_type": "uno",
        "phase": state.get("phase", "lobby"),
        "players": players,
        "card_counts": counts,
        "my_hand": list(hands_src.get(username, [])),
        "top_card": top_card,
        "current_color": state.get("current_color", "red"),
        "current_value": state.get("current_value", "0"),
        "current_turn": current_turn,
        "direction": state.get("direction", 1),
        "pending_draw": int(state.get("pending_draw") or 0),
        "pending_draw_type": state.get("pending_draw_type"),
        "uno_called": dict(state.get("uno_called") or {}),
        "winner": state.get("winner"),
        "history": list(state.get("history") or [])[-30:],
    }