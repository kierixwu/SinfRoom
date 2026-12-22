import asyncio
from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .chess_engine import START_BOARD, apply_move, compute_legal_moves_map, is_in_check
from .mafia_engine import (
    MAFIA_TEAM,
    MIN_MAFIA_PLAYERS,
    apply_mafia_event,
    init_mafia_state,
    sanitize_mafia_state_for_user,
)
from .models import GameRoom
from .uno_engine import apply_uno_event, init_uno_state, sanitize_uno_state_for_user

ACTIVE_ROOM_CHANNELS: dict[str, set[str]] = {}
ROOM_CLOSE_TASKS: dict[str, asyncio.Task] = {}
ROOM_EMPTY_TTL_SECONDS = 5


class GameConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.room_code = (self.scope["url_route"]["kwargs"].get("code") or "").strip().upper()
        user = self.scope.get("user")
        if not self.room_code:
            await self.close(code=4404)
            return
        if not user or not user.is_authenticated:
            await self.close(code=4401)
            return

        exists = await self.can_join_room(self.room_code, user.username)
        if not exists:
            await self.close(code=4404)
            return

        self.group_name = f"game_{self.room_code}"

        pending_task = ROOM_CLOSE_TASKS.pop(self.room_code, None)
        if pending_task and not pending_task.done():
            pending_task.cancel()

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        ACTIVE_ROOM_CHANNELS.setdefault(self.room_code, set()).add(self.channel_name)

        room_info = await self.ensure_room_state_for_user(self.room_code, user.username)
        if not room_info:
            return

        game_type, state = room_info
        chat_meta = self._build_chat_meta(game_type, state, user.username)
        chat_history = self._filter_chat_for_user(state, game_type, user.username)

        if game_type == "uno":
            await self.send_json({
                "type": "uno_sync",
                "game_type": "uno",
                "state": sanitize_uno_state_for_user(state, user.username),
                "players": state.get("players", []),
                "chat_history": chat_history,
                "chat_meta": chat_meta,
            })
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.uno_sync",
                    "raw_state": state,
                    "event_type": "players_update",
                    "message": f"@{user.username} UNO xonasiga qo‘shildi.",
                },
            )
        elif game_type == "mafia":
            await self.send_json({
                "type": "mafia_sync",
                "game_type": "mafia",
                "state": sanitize_mafia_state_for_user(state, user.username),
                "players": state.get("players", []),
                "chat_history": chat_history,
                "chat_meta": chat_meta,
            })
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.mafia_sync",
                    "raw_state": state,
                    "event_type": "players_update",
                    "message": f"@{user.username} Mafiya xonasiga qo‘shildi.",
                },
            )
        else:
            my_color = self._color_for_user(state.get("roles") or {}, user.username)
            await self.send_json({
                "type": "room_sync",
                "game_type": game_type,
                "my_color": my_color,
                "state": state,
                "players": state.get("players", []),
                "chat_history": chat_history,
                "chat_meta": chat_meta,
            })
            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.event",
                    "payload": {
                        "type": "players_update",
                        "game_type": game_type,
                        "state": state,
                        "players": state.get("players", []),
                    },
                },
            )

    def _color_for_user(self, roles: dict, username: str) -> str:
        if roles.get("white") == username:
            return "white"
        if roles.get("black") == username:
            return "black"
        return "spectator"

    def _build_chat_meta(self, game_type: str, state: dict, username: str) -> dict:
        phase = state.get("phase") or "lobby"
        winner = state.get("winner")
        is_finished = bool(winner) or phase == "finished"

        if game_type != "mafia":
            return {
                "public_enabled": not is_finished,
                "mafia_enabled": False,
                "reason": "O‘yin tugagach chat o‘chiriladi." if is_finished else "",
            }

        roles = state.get("roles") or {}
        alive = set(state.get("alive") or [])
        my_role = roles.get(username)
        is_mafia_alive = (my_role in MAFIA_TEAM) and (username in alive) and (phase == "night") and not is_finished

        if is_finished:
            return {
                "public_enabled": False,
                "mafia_enabled": False,
                "reason": "O‘yin tugadi — chat tozalandi.",
            }
        if phase == "night":
            return {
                "public_enabled": False,
                "mafia_enabled": is_mafia_alive,
                "reason": "Kecha: umumiy chat yopiq. Faqat ertalab (kunduzi) gaplashish mumkin.",
            }
        return {
            "public_enabled": True,
            "mafia_enabled": False,
            "reason": "",
        }

    def _filter_chat_for_user(self, state: dict, game_type: str, username: str) -> list[dict]:
        phase = state.get("phase") or "lobby"
        if state.get("winner") or phase == "finished":
            return []

        messages = list(state.get("room_chat") or [])
        if game_type != "mafia":
            return messages[-80:]

        roles = state.get("roles") or {}
        my_role = roles.get(username)
        out = []
        for m in messages[-80:]:
            channel = m.get("channel", "public")
            if channel == "mafia":
                if my_role in MAFIA_TEAM:
                    out.append(m)
            else:
                out.append(m)
        return out

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

        code = getattr(self, "room_code", None)
        if code:
            channels_set = ACTIVE_ROOM_CHANNELS.get(code)
            if channels_set:
                channels_set.discard(self.channel_name)
                if len(channels_set) == 0:
                    ACTIVE_ROOM_CHANNELS.pop(code, None)
                    ROOM_CLOSE_TASKS[code] = asyncio.create_task(
                        self._delete_room_if_still_empty(code)
                    )

    async def _delete_room_if_still_empty(self, code: str):
        try:
            await asyncio.sleep(ROOM_EMPTY_TTL_SECONDS)
            if ACTIVE_ROOM_CHANNELS.get(code):
                return
            await self._delete_room_db(code)
        except asyncio.CancelledError:
            pass
        finally:
            ROOM_CLOSE_TASKS.pop(code, None)

    async def receive_json(self, content, **kwargs):
        msg_type = content.get("type")
        if msg_type == "ping":
            await self.send_json({"type": "pong"})
            return

        actor = self.scope["user"].username
        game_type = await self.get_game_type(self.room_code)

        # Chat xabari (Mafiya kechasi qoidalari bilan)
        if msg_type == "chat_message":
            text = (content.get("text") or "").strip()[:400]
            requested_channel = (content.get("channel") or "public").strip().lower()
            if not text:
                return

            ok, err, msg_obj, cleared = await self.append_room_chat(
                self.room_code, game_type, actor, text, requested_channel
            )
            if not ok:
                await self.send_json({"type": "error", "message": err})
                return

            if cleared:
                await self.channel_layer.group_send(
                    self.group_name,
                    {"type": "game.event", "payload": {"type": "room_chat_clear"}},
                )
                return

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.chat_message",
                    "message_obj": msg_obj,
                },
            )
            return

        # UNO oqimi
        if game_type == "uno":
            payload = dict(content.get("payload") or {})
            if msg_type == "start_game":
                payload["action"] = "start_uno"
            elif msg_type == "uno_action":
                payload.setdefault("action", content.get("action", ""))
            elif msg_type == "move" and not payload.get("action"):
                payload["action"] = content.get("action", "")

            action = payload.get("action")

            if action in ("rematch_request", "rematch_response"):
                await self.channel_layer.group_send(
                    self.group_name,
                    {
                        "type": "game.event",
                        "payload": {
                            "type": "uno_rematch",
                            "action": action,
                            "actor": actor,
                            "accept": bool(payload.get("accept")),
                        },
                    },
                )
                return

            ok, message, new_state = await self.apply_uno_action(self.room_code, actor, payload)
            if not ok:
                await self.send_json({"type": "error", "message": message})
                return

            cleared = bool(new_state.get("winner")) or new_state.get("phase") == "finished"
            if cleared:
                await self.channel_layer.group_send(
                    self.group_name,
                    {"type": "game.event", "payload": {"type": "room_chat_clear"}},
                )

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.uno_sync",
                    "raw_state": new_state,
                    "event_type": "uno_update",
                    "message": message,
                },
            )
            return

        # Mafiya oqimi
        if game_type == "mafia":
            payload = dict(content.get("payload") or {})
            if msg_type == "start_game":
                payload["action"] = "start_mafia"
            elif msg_type == "mafia_action":
                payload.setdefault("action", content.get("action", ""))

            ok, message, new_state = await self.apply_mafia_action(self.room_code, actor, payload)
            if not ok:
                await self.send_json({"type": "error", "message": message})
                return

            cleared = bool(new_state.get("winner")) or new_state.get("phase") == "finished"
            if cleared:
                await self.channel_layer.group_send(
                    self.group_name,
                    {"type": "game.event", "payload": {"type": "room_chat_clear"}},
                )

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.mafia_sync",
                    "raw_state": new_state,
                    "event_type": "mafia_update",
                    "message": message,
                },
            )
            return

        # Chess oqimi
        if msg_type == "start_game":
            state = await self.set_phase(self.room_code, "playing")
            if state:
                await self.channel_layer.group_send(
                    self.group_name,
                    {
                        "type": "game.event",
                        "payload": {
                            "type": "game_started",
                            "game_type": game_type,
                            "state": state,
                            "message": f"@{actor} o‘yinni boshladi.",
                        },
                    },
                )
            return

        if msg_type == "chess_move":
            result = await self.apply_chess_move(
                self.room_code,
                actor,
                content.get("from") or {},
                content.get("to") or {},
            )
            if not result["ok"]:
                await self.send_json({"type": "error", "message": result["error"]})
                return

            if result["state"].get("phase") == "finished":
                await self.channel_layer.group_send(
                    self.group_name,
                    {"type": "game.event", "payload": {"type": "room_chat_clear"}},
                )

            await self.channel_layer.group_send(
                self.group_name,
                {
                    "type": "game.event",
                    "payload": {
                        "type": "chess_update",
                        "game_type": game_type,
                        "state": result["state"],
                        "players": result["state"].get("players", []),
                        "message": result["message"],
                    },
                },
            )

    async def game_event(self, event):
        payload = dict(event["payload"])
        user = self.scope.get("user")
        roles = (payload.get("state") or {}).get("roles") or {}
        if user and user.is_authenticated and roles:
            payload["my_color"] = self._color_for_user(roles, user.username)
        await self.send_json(payload)

    async def game_chat_message(self, event):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            return
        msg_obj = event.get("message_obj") or {}
        channel = msg_obj.get("channel", "public")

        if channel == "mafia":
            game_type, state = await self.get_room_state_snapshot(self.room_code)
            if game_type == "mafia":
                roles = (state or {}).get("roles") or {}
                if roles.get(user.username) not in MAFIA_TEAM:
                    return

        await self.send_json({
            "type": "chat_message",
            "sender": msg_obj.get("sender"),
            "text": msg_obj.get("text"),
            "channel": channel,
        })

    async def game_uno_sync(self, event):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            return
        raw_state = event.get("raw_state") or {}
        safe_state = sanitize_uno_state_for_user(raw_state, user.username)
        await self.send_json({
            "type": event.get("event_type", "uno_sync"),
            "game_type": "uno",
            "state": safe_state,
            "players": safe_state.get("players", []),
            "chat_history": self._filter_chat_for_user(raw_state, "uno", user.username),
            "chat_meta": self._build_chat_meta("uno", raw_state, user.username),
            "message": event.get("message", ""),
        })

    async def game_mafia_sync(self, event):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            return
        raw_state = event.get("raw_state") or {}
        safe_state = sanitize_mafia_state_for_user(raw_state, user.username)
        await self.send_json({
            "type": event.get("event_type", "mafia_sync"),
            "game_type": "mafia",
            "state": safe_state,
            "players": safe_state.get("players", []),
            "chat_history": self._filter_chat_for_user(raw_state, "mafia", user.username),
            "chat_meta": self._build_chat_meta("mafia", raw_state, user.username),
            "message": event.get("message", ""),
        })

    @database_sync_to_async
    def _delete_room_db(self, code: str):
        GameRoom.objects.filter(code=code).delete()

    @database_sync_to_async
    def can_join_room(self, code: str, username: str) -> bool:
        return GameRoom.objects.filter(code=code).exists()

    @database_sync_to_async
    def get_game_type(self, code: str) -> str:
        room = GameRoom.objects.filter(code=code).first()
        return (room.game_type or "chess").lower() if room else "chess"

    @database_sync_to_async
    def get_room_state_snapshot(self, code: str):
        room = GameRoom.objects.filter(code=code).first()
        if not room:
            return "chess", {}
        return (room.game_type or "chess").lower(), dict(room.state or {})

    @database_sync_to_async
    def append_room_chat(self, code: str, game_type: str, actor: str, text: str, requested_channel: str):
        room = GameRoom.objects.filter(code=code).first()
        if not room:
            return False, "Xona topilmadi.", None, False

        state = dict(room.state or {})
        phase = state.get("phase") or "lobby"
        winner = state.get("winner")
        is_finished = bool(winner) or phase == "finished"

        if is_finished:
            state["room_chat"] = []
            room.state = state
            room.save(update_fields=["state"])
            return False, "O‘yin tugagan, chat tozalandi.", None, True

        channel = "public"
        if game_type == "mafia":
            roles = state.get("roles") or {}
            alive = set(state.get("alive") or [])
            my_role = roles.get(actor)

            if phase == "night":
                if requested_channel == "mafia" and (my_role in MAFIA_TEAM) and (actor in alive):
                    channel = "mafia"
                else:
                    return False, "Kechasi umumiy chat yopiq. Faqat kunduzi gaplashish mumkin.", None, False
            else:
                channel = "public"

        msg_obj = {"sender": actor, "text": text, "channel": channel}
        chat = list(state.get("room_chat") or [])
        chat.append(msg_obj)
        state["room_chat"] = chat[-120:]
        room.state = state
        room.save(update_fields=["state"])
        return True, "", msg_obj, False

    @database_sync_to_async
    def set_phase(self, code: str, phase: str):
        room = GameRoom.objects.filter(code=code).first()
        if not room:
            return None
        state = dict(room.state or {})
        if state.get("phase") != "finished":
            state["phase"] = phase
            room.state = state
            room.save(update_fields=["state"])
        return state

    @database_sync_to_async
    def ensure_room_state_for_user(self, code: str, username: str):
        room = GameRoom.objects.select_related("host").filter(code=code).first()
        if not room:
            return None

        game_type = (room.game_type or "chess").lower()
        state = dict(room.state or {})
        state.setdefault("room_chat", [])
        host_username = getattr(getattr(room, "host", None), "username", None) or username

        if game_type == "uno":
            players = list(state.get("players") or [])
            if not state.get("hands"):
                seed_players = [host_username] if username == host_username else [host_username, username]
                state = init_uno_state(seed_players, host_username)
                state["room_chat"] = []
            elif username not in players:
                players.append(username)
                state["players"] = players
                hands = {k: list(v) for k, v in (state.get("hands") or {}).items()}
                deck = list(state.get("deck") or [])
                hands[username] = [deck.pop() for _ in range(7) if deck]
                state["hands"] = hands
                state["deck"] = deck
                if len(players) >= 2 and state.get("phase") == "lobby":
                    state["phase"] = "playing"

            room.state = state
            room.save(update_fields=["state"])
            return game_type, state

        if game_type == "mafia":
            players = list(state.get("players") or [])
            if not players:
                state = init_mafia_state([host_username], host_username)
                state["room_chat"] = []
                players = list(state.get("players") or [])
            if username not in players:
                players.append(username)
                state["players"] = players
                if state.get("phase") == "lobby":
                    state["alive"] = list(players)
                    if len(players) >= MIN_MAFIA_PLAYERS:
                        state = init_mafia_state(players, host_username)
                        state["room_chat"] = []

            room.state = state
            room.save(update_fields=["state"])
            return game_type, state

        roles = dict(state.get("roles") or {})
        players = list(state.get("players") or [])

        if host_username:
            roles["white"] = host_username
            if host_username not in players:
                players.insert(0, host_username)

        if username != roles.get("white") and not roles.get("black"):
            roles["black"] = username

        if username not in players:
            players.append(username)

        board = state.get("board") or [row[:] for row in START_BOARD]
        turn = state.get("turn", "white")
        phase = state.get("phase", "lobby")

        state["board"] = board
        state["turn"] = turn
        state["phase"] = phase
        state.setdefault("history", [])
        state["roles"] = roles
        state["players"] = players
        state["in_check"] = is_in_check(board, turn)
        state["legal_moves"] = compute_legal_moves_map(board, turn) if phase != "finished" else {}

        room.state = state
        room.save(update_fields=["state"])
        return game_type, state

    @database_sync_to_async
    def apply_uno_action(self, code: str, actor: str, payload: dict):
        room = GameRoom.objects.filter(code=code).first()
        if not room:
            return False, "Xona topilmadi.", {}

        ok, message, new_state = apply_uno_event(room.state or {}, actor, payload)
        if ok:
            if new_state.get("winner") or new_state.get("phase") == "finished":
                new_state["room_chat"] = []
            else:
                new_state["room_chat"] = list((room.state or {}).get("room_chat") or [])
            room.state = new_state
            room.save(update_fields=["state"])
        return ok, message, new_state

    @database_sync_to_async
    def apply_mafia_action(self, code: str, actor: str, payload: dict):
        room = GameRoom.objects.filter(code=code).first()
        if not room:
            return False, "Xona topilmadi.", {}

        ok, message, new_state = apply_mafia_event(room.state or {}, actor, payload)
        if ok:
            if new_state.get("winner") or new_state.get("phase") == "finished":
                new_state["room_chat"] = []
            else:
                new_state["room_chat"] = list((room.state or {}).get("room_chat") or [])
            room.state = new_state
            room.save(update_fields=["state"])
        return ok, message, new_state

    @database_sync_to_async
    def apply_chess_move(self, code: str, actor: str, src: dict, dst: dict):
        room = GameRoom.objects.filter(code=code).first()
        if not room:
            return {"ok": False, "error": "Xona topilmadi."}

        state = dict(room.state or {})
        if state.get("phase") == "finished":
            return {"ok": False, "error": "O‘yin tugagan."}

        roles = dict(state.get("roles") or {})
        board = [row[:] for row in (state.get("board") or START_BOARD)]
        turn = state.get("turn", "white")
        history = list(state.get("history") or [])

        actor_color = "white" if roles.get("white") == actor else ("black" if roles.get("black") == actor else None)
        if not actor_color:
            return {"ok": False, "error": "Siz tomoshabinsiz (spectator), yurish mumkin emas."}
        if actor_color != turn:
            return {"ok": False, "error": f"Hozir {turn} navbati."}

        res = apply_move(board, turn, src, dst)
        if not res["ok"]:
            return res

        fr, fc = res["from"]
        tr, tc = res["to"]
        capture_txt = f" x {res['captured']}" if res["captured"] else ""
        move_text = f"@{actor} ({actor_color}): {res['piece']}{capture_txt} ({fr},{fc}) → ({tr},{tc}){res['event_note']}"
        history.append(move_text)

        state["board"] = res["board"]
        state["turn"] = res["next_turn"]
        state["phase"] = "finished" if res["status"] == "finished" else "playing"
        state["winner"] = res["winner"]
        state["in_check"] = res["in_check"]
        state["legal_moves"] = res["legal_moves"]
        state["roles"] = roles
        state["history"] = history[-50:]
        if state["phase"] == "finished":
            state["room_chat"] = []

        room.state = state
        room.save(update_fields=["state"])
        return {"ok": True, "state": state, "message": move_text}