from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import UserModel
from games.models import GameRoom

LOCMEM_CACHE = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "games-tests",
    }
}
INMEMORY_CHANNELS = {
    "default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}
}


@override_settings(CACHES=LOCMEM_CACHE, CHANNEL_LAYERS=INMEMORY_CHANNELS)
class GamesViewTests(TestCase):
    def setUp(self):
        self.alice = UserModel.objects.create_user(username="alice", password="TestPass123!")
        self.bob = UserModel.objects.create_user(username="bob", password="TestPass123!")
        self.client.force_login(self.alice)

    def test_games_require_login(self):
        self.client.logout()
        for url in [reverse("games:lobby"), reverse("games:room", kwargs={"code": "ABC123"})]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse("accounts:login"), response["Location"])

    def test_lobby_renders_and_creates_room(self):
        response = self.client.get(reverse("games:lobby"))
        self.assertEqual(response.status_code, 200)

        response = self.client.post(reverse("games:lobby"), {"game_type": "uno"})
        room = GameRoom.objects.get()
        self.assertEqual(room.game_type, "uno")
        self.assertEqual(room.host, self.alice)
        self.assertTrue(room.players.filter(pk=self.alice.pk).exists())
        self.assertEqual(room.state.get("game_type"), "uno")
        self.assertRedirects(response, reverse("games:room", kwargs={"code": room.code}))

    def test_lobby_invalid_game_type_falls_back_to_chess(self):
        self.client.post(reverse("games:lobby"), {"game_type": "poker"})
        room = GameRoom.objects.get()
        self.assertEqual(room.game_type, "chess")

    def test_unknown_room_returns_404(self):
        response = self.client.get(reverse("games:room", kwargs={"code": "NOPE99"}))
        self.assertEqual(response.status_code, 404)

    def test_chess_room_renders_roles_and_unique_start_button(self):
        room = GameRoom.objects.create(
            code="CHESS1",
            game_type="chess",
            host=self.alice,
            state={
                "game_type": "chess",
                "phase": "lobby",
                "history": [],
                "roles": {"white": "alice"},
                "board": None,
                "turn": "white",
                "players": ["alice"],
            },
        )
        response = self.client.get(reverse("games:room", kwargs={"code": room.code.lower()}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["my_color"], "white")
        self.assertEqual(response.context["safe_state"]["game_type"], "chess")
        self.assertContains(response, 'id="chessStartBtn"')
        self.assertNotContains(response, 'id="unoStartBtn"')
        self.assertNotContains(response, 'id="mafiaStartBtn"')
        self.assertContains(response, 'id="initial-state"')

        self.client.force_login(self.bob)
        response = self.client.get(reverse("games:room", kwargs={"code": room.code}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["my_color"], "spectator")
        self.assertTrue(room.players.filter(pk=self.bob.pk).exists())

    def test_uno_room_initializes_and_hides_other_hands(self):
        room = GameRoom.objects.create(
            code="UNO777",
            game_type="uno",
            host=self.alice,
            state={"game_type": "uno", "phase": "lobby", "history": []},
        )
        response = self.client.get(reverse("games:room", kwargs={"code": room.code}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["my_color"], "player")
        safe_state = response.context["safe_state"]
        self.assertNotIn("hands", safe_state)
        self.assertEqual(safe_state["card_counts"]["alice"], 7)
        self.assertEqual(len(safe_state["my_hand"]), 7)
        self.assertContains(response, 'id="unoStartBtn"')
        self.assertNotContains(response, 'id="chessStartBtn"')
        room.refresh_from_db()
        self.assertEqual(room.state.get("game_type"), "uno")
        self.assertTrue(room.state.get("hands", {}).get("alice"))

    def test_mafia_room_hides_roles_in_initial_state(self):
        state = {
            "game_type": "mafia",
            "phase": "lobby",
            "history": [],
            "players": ["alice", "bob"],
            "alive": ["alice", "bob"],
            "roles": {"alice": "mafia", "bob": "detective"},
        }
        room = GameRoom.objects.create(
            code="MAF999", game_type="mafia", host=self.alice, state=state
        )
        response = self.client.get(reverse("games:room", kwargs={"code": room.code}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["my_color"], "player")
        self.assertContains(response, 'id="mafiaStartBtn"')
        self.assertNotContains(response, 'id="unoStartBtn"')
        self.assertNotContains(response, 'id="chessStartBtn"')
        # Boshqa o'yinchilarning xom rollari mijozga chiqmasligi kerak.
        safe_state = response.context["safe_state"]
        self.assertEqual(safe_state["roles"], {"alice": "mafia"})
        self.assertNotIn("bob", safe_state["roles"])
        self.assertNotIn("detective", safe_state["roles"].values())
