import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import AsyncMock

import discord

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


class ModerationTests(unittest.IsolatedAsyncioTestCase):
    async def test_ban_explicitly_preserves_message_history(self):
        client = create_client(1, 20, 30, None)
        command = client._connection._command_tree.get_command(
            "ban", guild=discord.Object(id=1)
        )
        self.assertIsNotNone(command)
        guild = S(id=1, owner_id=99)
        guild.me = S(id=3, guild=guild, top_role=5, guild_permissions=S(ban_members=True))
        actor = S(id=2, guild=guild, top_role=4, guild_permissions=S(ban_members=True))
        target = S(id=4, guild=guild, top_role=1, ban=AsyncMock())
        interaction = S(guild=guild, user=actor, response=S(defer=AsyncMock()),
                        followup=S(send=AsyncMock()))

        await command.callback(interaction, target, "Test reason")

        # Omitting the window lets discord.py default to one day of deletion.
        target.ban.assert_awaited_once()
        self.assertEqual(target.ban.await_args.kwargs.get("delete_message_seconds"), 0)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        interaction.followup.send.assert_awaited_once()
        self.assertTrue(interaction.followup.send.await_args.kwargs["ephemeral"])


class GreetingTests(unittest.IsolatedAsyncioTestCase):
    async def test_hello_is_private_and_suppresses_mentions(self):
        client = create_client(1, 2, 3, None)
        tree = client._connection._command_tree
        command = tree.get_command("hello", guild=discord.Object(id=1))
        self.assertIsNotNone(command)
        self.assertIsNone(tree.get_command("hello"))

        send = AsyncMock()
        interaction = S(user=S(display_name="Kenzo"), response=S(send_message=send))
        await command.callback(interaction)
        send.assert_awaited_once()
        args, kwargs = send.await_args
        self.assertEqual(args, ("Hello, Kenzo!",))
        self.assertTrue(kwargs["ephemeral"])
        self.assertEqual(kwargs["allowed_mentions"].to_dict(), {"parse": []})

        send.reset_mock()
        interaction.user.display_name = "@everyone **friend**"
        await command.callback(interaction)
        send.assert_awaited_once()
        text = send.await_args.args[0]
        self.assertNotIn("@everyone", text)
        self.assertIn(r"\*\*friend\*\*", text)


class TicketOpenTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_ticket_is_reused_without_creating_another(self):
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as tmp:
            tickets = Tickets(Path(tmp) / "tickets.sqlite3")
            tickets.add(1, 2, 10)
            client = create_client(1, 20, 30, tickets)
            command = client._connection._command_tree.get_command(
                "ticket-open", guild=discord.Object(id=1)
            )
            self.assertIsNotNone(command)

            member = Mock(spec=discord.Member)
            member.id = 2
            member.bot = False
            channel = Mock(spec=discord.TextChannel)
            channel.id = 10
            channel.mention = "<#10>"
            channel.permissions_for.return_value = S(view_channel=True)
            guild = S(id=1, fetch_channel=AsyncMock(return_value=channel),
                      create_text_channel=AsyncMock())
            interaction = S(guild=guild, user=member,
                            response=S(defer=AsyncMock()),
                            followup=S(send=AsyncMock()))

            await command.callback(interaction)
            guild.fetch_channel.assert_awaited_once_with(10)
            guild.create_text_channel.assert_not_awaited()
            interaction.followup.send.assert_awaited_once_with(
                "You already have <#10>", ephemeral=True
            )
            self.assertEqual(tickets.find(1, 2), 10)
            self.assertEqual(tickets.owner(1, 10), 2)

    async def test_failed_lookup_preserves_existing_ticket_for_retry(self):
        from unittest.mock import Mock

        with tempfile.TemporaryDirectory() as tmp:
            tickets = Tickets(Path(tmp) / "tickets.sqlite3")
            tickets.add(1, 2, 10)
            client = create_client(1, 20, 30, tickets)
            command = client._connection._command_tree.get_command(
                "ticket-open", guild=discord.Object(id=1)
            )
            self.assertIsNotNone(command)

            member = Mock(spec=discord.Member)
            member.id = 2
            member.bot = False
            channel = Mock(spec=discord.TextChannel)
            channel.id = 10
            channel.mention = "<#10>"
            channel.permissions_for.return_value = S(view_channel=True)
            guild = S(id=1, fetch_channel=AsyncMock(side_effect=[
                discord.Forbidden(S(status=403, reason="Forbidden"), "Synthetic lookup failure"),
                channel,
            ]), create_text_channel=AsyncMock())

            def interaction():
                return S(guild=guild, user=member, response=S(defer=AsyncMock()),
                         followup=S(send=AsyncMock()))

            first = interaction()
            await command.callback(first)
            guild.fetch_channel.assert_awaited_once_with(10)
            guild.create_text_channel.assert_not_awaited()
            first.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            first.followup.send.assert_awaited_once_with(
                "Could not check your existing ticket. Ask a moderator.", ephemeral=True
            )
            self.assertEqual(tickets.find(1, 2), 10)
            self.assertEqual(tickets.owner(1, 10), 2)

            retry = interaction()
            await command.callback(retry)
            self.assertEqual(guild.fetch_channel.await_count, 2)
            guild.fetch_channel.assert_awaited_with(10)
            guild.create_text_channel.assert_not_awaited()
            retry.followup.send.assert_awaited_once_with("You already have <#10>", ephemeral=True)
            self.assertEqual(tickets.find(1, 2), 10)
            self.assertEqual(tickets.owner(1, 10), 2)

    async def test_deleted_ticket_is_replaced_once_with_private_ticket(self):
        from unittest.mock import MagicMock, Mock

        with tempfile.TemporaryDirectory() as tmp:
            tickets = Tickets(Path(tmp) / "tickets.sqlite3")
            tickets.add(1, 2, 10)
            client = create_client(1, 20, 30, tickets)
            command = client._connection._command_tree.get_command(
                "ticket-open", guild=discord.Object(id=1)
            )
            self.assertIsNotNone(command)

            member = Mock(spec=discord.Member, id=2, bot=False)
            category = Mock(spec=discord.CategoryChannel, id=20)
            category.permissions_for.return_value = S(manage_channels=True, manage_roles=True)
            role = MagicMock(spec=discord.Role, id=30, managed=False)
            role.is_default.return_value = False
            role.__ge__.return_value = False
            bot = Mock(spec=discord.Member, id=3, top_role=Mock(spec=discord.Role))
            everyone = Mock(spec=discord.Role)
            channel = Mock(spec=discord.TextChannel, id=11, mention="<#11>")
            channel.permissions_for.return_value = S(view_channel=True)
            guild = S(id=1, me=bot, default_role=everyone,
                      get_channel=Mock(return_value=category),
                      get_role=Mock(return_value=role),
                      fetch_channel=AsyncMock(side_effect=[
                          discord.NotFound(S(status=404, reason="Not Found"), "Synthetic missing channel"),
                          channel,
                      ]), create_text_channel=AsyncMock(return_value=channel))

            def interaction():
                return S(guild=guild, user=member, response=S(defer=AsyncMock()),
                         followup=S(send=AsyncMock()))

            first = interaction()
            await command.callback(first)
            guild.fetch_channel.assert_awaited_once_with(10)
            guild.create_text_channel.assert_awaited_once()
            kwargs = guild.create_text_channel.await_args.kwargs
            self.assertIs(kwargs["category"], category)
            overwrites = kwargs["overwrites"]
            self.assertEqual(set(overwrites), {everyone, member, role, bot})
            self.assertIs(overwrites[everyone].view_channel, False)
            for participant in (member, role, bot):
                self.assertIs(overwrites[participant].view_channel, True)
                self.assertIs(overwrites[participant].send_messages, True)
                self.assertIs(overwrites[participant].read_message_history, True)
            self.assertIsNone(tickets.owner(1, 10))
            self.assertEqual(tickets.find(1, 2), 11)
            self.assertEqual(tickets.owner(1, 11), 2)
            first.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
            first.followup.send.assert_awaited_once_with("Support ticket opened: <#11>", ephemeral=True)

            retry = interaction()
            await command.callback(retry)
            guild.fetch_channel.assert_awaited_with(11)
            guild.create_text_channel.assert_awaited_once()
            retry.followup.send.assert_awaited_once_with("You already have <#11>", ephemeral=True)
            self.assertEqual(tickets.find(1, 2), 11)
            self.assertEqual(tickets.owner(1, 11), 2)

    async def test_concurrent_ticket_opens_create_only_one_channel(self):
        import asyncio
        from unittest.mock import MagicMock, Mock

        with tempfile.TemporaryDirectory() as tmp:
            tickets = Tickets(Path(tmp) / "tickets.sqlite3")
            client = create_client(1, 20, 30, tickets)
            command = client._connection._command_tree.get_command(
                "ticket-open", guild=discord.Object(id=1)
            )
            self.assertIsNotNone(command)

            member = Mock(spec=discord.Member, id=2, bot=False)
            category = Mock(spec=discord.CategoryChannel, id=20)
            category.permissions_for.return_value = S(manage_channels=True, manage_roles=True)
            role = MagicMock(spec=discord.Role, id=30, managed=False)
            role.is_default.return_value = False
            role.__ge__.return_value = False
            bot = Mock(spec=discord.Member, id=3, top_role=Mock(spec=discord.Role))
            everyone = Mock(spec=discord.Role)
            channel = Mock(spec=discord.TextChannel, id=11, mention="<#11>")
            channel.permissions_for.return_value = S(view_channel=True)

            creating, release_creation, second_deferred = (asyncio.Event() for _ in range(3))

            async def create(**kwargs):
                creating.set()
                await release_creation.wait()
                return channel

            async def defer_second(**kwargs):
                second_deferred.set()

            guild = S(id=1, me=bot, default_role=everyone,
                      get_channel=Mock(return_value=category),
                      get_role=Mock(return_value=role),
                      fetch_channel=AsyncMock(return_value=channel),
                      create_text_channel=AsyncMock(side_effect=create))

            def interaction(defer):
                return S(guild=guild, user=member, response=S(defer=defer),
                         followup=S(send=AsyncMock()))

            first = interaction(AsyncMock())
            second = interaction(AsyncMock(side_effect=defer_second))
            tasks = [asyncio.create_task(command.callback(first))]
            try:
                # The first request is suspended in channel creation with no DB row yet.
                await asyncio.wait_for(creating.wait(), timeout=5)
                self.assertIsNone(tickets.find(1, 2))
                tasks.append(asyncio.create_task(command.callback(second)))
                await asyncio.wait_for(second_deferred.wait(), timeout=5)
                # Both requests are active. The second must wait for the first.
                self.assertEqual(guild.create_text_channel.await_count, 1)
                self.assertFalse(tasks[1].done())
                release_creation.set()
                await asyncio.wait_for(asyncio.gather(*tasks), timeout=5)
            finally:
                release_creation.set()
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)

            guild.create_text_channel.assert_awaited_once()
            guild.fetch_channel.assert_awaited_once_with(11)
            first.followup.send.assert_awaited_once_with(
                "Support ticket opened: <#11>", ephemeral=True
            )
            second.followup.send.assert_awaited_once_with(
                "You already have <#11>", ephemeral=True
            )
            self.assertEqual(tickets.find(1, 2), 11)
            self.assertEqual(tickets.owner(1, 11), 2)


class TicketCloseTests(unittest.IsolatedAsyncioTestCase):
    def make_fixture(self, member_id, roles=(), manage_channels=False):
        from unittest.mock import Mock

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        tickets = Tickets(Path(tmp.name) / "tickets.sqlite3")
        tickets.add(1, 2, 10)
        # Real SQLite state with synthetic Discord objects; no connection.
        client = create_client(1, 20, 30, tickets)
        command = client._connection._command_tree.get_command(
            "ticket-close", guild=discord.Object(id=1)
        )
        self.assertIsNotNone(command)
        member = Mock(spec=discord.Member)
        member.id = member_id
        member.roles = [S(id=role_id) for role_id in roles]
        member.guild_permissions = S(manage_channels=manage_channels)
        channel = Mock(spec=discord.TextChannel)
        channel.id = 10
        channel.delete = AsyncMock()
        interaction = S(
            guild=S(id=1), user=member, channel=channel,
            response=S(send_message=AsyncMock(), defer=AsyncMock()),
            followup=S(send=AsyncMock()),
        )
        return command.callback, interaction, tickets

    async def test_unrelated_member_cannot_delete_ticket(self):
        close, interaction, tickets = self.make_fixture(4)
        await close(interaction, True)
        interaction.channel.delete.assert_not_awaited()
        interaction.response.defer.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])
        self.assertEqual(tickets.owner(1, 10), 2)

    async def test_owner_must_confirm_deletion(self):
        close, interaction, tickets = self.make_fixture(2)
        await close(interaction, False)
        interaction.channel.delete.assert_not_awaited()
        interaction.response.defer.assert_not_awaited()
        interaction.response.send_message.assert_awaited_once()
        self.assertEqual(tickets.owner(1, 10), 2)

    async def test_confirmed_owner_closes_ticket_once(self):
        close, interaction, tickets = self.make_fixture(2)
        await close(interaction, True)
        interaction.channel.delete.assert_awaited_once()
        self.assertIsNone(tickets.owner(1, 10))
        await close(interaction, True)
        interaction.channel.delete.assert_awaited_once()

    async def test_concurrent_owner_and_support_close_delete_once(self):
        import asyncio
        from unittest.mock import Mock

        close, first, tickets = self.make_fixture(2)
        support = Mock(spec=discord.Member, id=4)
        support.roles = [S(id=30)]
        support.guild_permissions = S(manage_channels=False)
        deleting, release_delete, second_deferred = (asyncio.Event() for _ in range(3))

        async def delete(**kwargs):
            deleting.set()
            await release_delete.wait()

        async def defer_second(**kwargs):
            second_deferred.set()

        first.channel.delete.side_effect = delete
        second = S(guild=first.guild, user=support, channel=first.channel,
                   response=S(send_message=AsyncMock(),
                              defer=AsyncMock(side_effect=defer_second)),
                   followup=S(send=AsyncMock()))
        tasks = [asyncio.create_task(close(first, True))]
        try:
            # The opener has started deleting, but the ticket record still exists.
            await asyncio.wait_for(deleting.wait(), timeout=5)
            self.assertEqual(tickets.owner(1, 10), 2)
            tasks.append(asyncio.create_task(close(second, True)))
            await asyncio.wait_for(second_deferred.wait(), timeout=5)
            first.channel.delete.assert_awaited_once()
            self.assertFalse(tasks[1].done())
            release_delete.set()
            await asyncio.wait_for(asyncio.gather(*tasks), timeout=5)
        finally:
            release_delete.set()
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        first.channel.delete.assert_awaited_once()
        first.followup.send.assert_awaited_once_with("Ticket closed.", ephemeral=True)
        second.followup.send.assert_awaited_once_with(
            "This ticket is already closed.", ephemeral=True
        )
        self.assertIsNone(tickets.owner(1, 10))
        self.assertIsNone(tickets.find(1, 2))

    async def test_missing_channel_during_close_clears_ticket(self):
        close, interaction, tickets = self.make_fixture(2)
        interaction.channel.delete.side_effect = discord.NotFound(
            S(status=404, reason="Not Found"), "Synthetic missing channel"
        )
        await close(interaction, True)
        interaction.channel.delete.assert_awaited_once()
        self.assertIsNone(tickets.owner(1, 10))
        self.assertIsNone(tickets.find(1, 2))
        interaction.followup.send.assert_awaited_once_with("Ticket closed.", ephemeral=True)

    async def test_failed_delete_preserves_ticket_for_retry(self):
        close, interaction, tickets = self.make_fixture(2)
        interaction.channel.delete.side_effect = discord.Forbidden(
            S(status=403, reason="Forbidden"), "Synthetic permission failure"
        )
        await close(interaction, True)
        interaction.channel.delete.assert_awaited_once()
        interaction.followup.send.assert_awaited_once_with(
            "Discord did not close the ticket. Ask an administrator.", ephemeral=True
        )
        self.assertEqual(tickets.owner(1, 10), 2)
        self.assertEqual(tickets.find(1, 2), 10)

        interaction.channel.delete.side_effect = None
        interaction.followup.send.reset_mock()
        await close(interaction, True)
        self.assertEqual(interaction.channel.delete.await_count, 2)
        interaction.followup.send.assert_awaited_once_with("Ticket closed.", ephemeral=True)
        self.assertIsNone(tickets.owner(1, 10))
        self.assertIsNone(tickets.find(1, 2))


if __name__ == "__main__":
    unittest.main()
