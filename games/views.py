import json
import uuid
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from .mafia_engine import sanitize_mafia_state_for_user
from .models import GameRoom
from .uno_engine import init_uno_state, sanitize_uno_state_for_user


@login_required
def lobby_view(request):
    if request.method == "POST":
        game_type = (request.POST.get("game_type") or "chess").lower()
        valid_types = dict(GameRoom.GAME_CHOICES)
        if game_type not in valid_types:
            game_type = "chess"

        code = uuid.uuid4().hex[:6].upper()
        initial_state = {"game_type": game_type, "phase": "lobby", "history": []}
        if game_type == "uno":
            initial_state = init_uno_state([request.user.username], request.user.username)

        room = GameRoom.objects.create(
            code=code,
            game_type=game_type,
            host=request.user,
            state=initial_state,
        )
        room.players.add(request.user)
        return redirect("games:room", code=room.code)

    rooms = GameRoom.objects.select_related("host").order_by("-created_at")[:20]
    return render(request, "lobby.html", {"rooms": rooms, "choices": GameRoom.GAME_CHOICES})


@login_required
def room_view(request, code):
    room = get_object_or_404(GameRoom.objects.select_related("host").prefetch_related("players"), code=code.upper())
    room.players.add(request.user)

    game_type = (room.game_type or "chess").lower()
    state = dict(room.state or {})
    username = request.user.username

    if game_type == "uno":
        players = list(state.get("players") or [])
        host_name = room.host.username if room.host else username
        if not state.get("hands"):
            state = init_uno_state([host_name, username] if username != host_name else [host_name], host_name)
        elif username not in players:
            players.append(username)
            state["players"] = players
            hands = dict(state.get("hands") or {})
            deck = list(state.get("deck") or [])
            hands[username] = [deck.pop() for _ in range(7) if deck]
            state["hands"] = hands
            state["deck"] = deck
            if len(players) >= 2 and state.get("phase") == "lobby":
                state["phase"] = "playing"

        if room.state != state:
            room.state = state
            room.save(update_fields=["state"])

        safe_state = sanitize_uno_state_for_user(state, username)
    elif game_type == "mafia":
        state.setdefault("game_type", game_type)
        state.setdefault("phase", "lobby")
        state.setdefault("history", [])
        safe_state = sanitize_mafia_state_for_user(state, username)
    else:
        state.setdefault("game_type", game_type)
        state.setdefault("phase", "lobby")
        state.setdefault("history", [])
        safe_state = state

    if game_type in ("uno", "mafia"):
        my_color = "player"
    else:
        roles = state.get("roles") or {}
        if roles.get("white") == username:
            my_color = "white"
        elif roles.get("black") == username:
            my_color = "black"
        else:
            my_color = "spectator"

    return render(
        request,
        "games_room.html",
        {
            "room": room,
            "game_type": game_type,
            "safe_state": safe_state,
            "safe_state_json": json.dumps(safe_state),
            "my_color": my_color,
        },
    )