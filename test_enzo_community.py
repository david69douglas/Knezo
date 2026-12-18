import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as S

from enzo_community import Tickets, create_client, moderation_error


class Tests(unittest.TestCase):
    def test_roles_and_permissions(self):
        g = S(id=1, owner_id=99)

        def m(id, role, allowed=True):
            return S(id=id, guild=g, top_role=role, guild_permissions=S(ban_members=allowed))

        actor, bot, target = m(2, 4), m(3, 5), m(4, 3)
        self.assertIsNone(moderation_error(g, actor, target, bot, "ban_members"))
        self.assertIsNotNone(moderation_error(g, m(2, 4, False), target, bot, "ban_members"))
        self.assertIsNotNone(moderation_error(g, actor, m(99, 1), bot, "ban_members"))
        self.assertIsNotNone(moderation_error(g, actor, m(4, 4), bot, "ban_members"))
        self.assertIsNotNone(moderation_error(g, actor, target, m(3, 3), "ban_members"))
        self.assertIsNotNone(moderation_error(g, actor, actor, bot, "ban_members"))
        actor.guild_permissions.kick_members = True
        bot.guild_permissions.kick_members = False
        self.assertIsNotNone(moderation_error(g, actor, target, bot, "kick_members"))
        target.guild = S(id=8)
        self.assertIsNotNone(moderation_error(g, actor, target, bot, "ban_members"))

    def test_storage_persistence_and_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tickets.sqlite3"
            t = Tickets(path)
            t.add(1, 2, 3)
            self.assertEqual(Tickets(path).find(1, 2), 3)
            self.assertEqual(t.owner(1, 3), 2)
            self.assertIsNone(t.owner(9, 3))
            t.remove(9, 3)
            self.assertEqual(t.find(1, 2), 3)
            t.remove(1, 3)
            self.assertIsNone(t.find(1, 2))

    def test_construct_client_without_token(self):
        client = create_client(1, 2, 3, None)
        self.assertIsNotNone(client)


if __name__ == "__main__":
    unittest.main()
