"""Standalone Enzo community edition: local moderation and private support tickets."""
import asyncio
from collections import defaultdict
from contextlib import closing
import os
import sqlite3

import discord
from discord import app_commands

NO_MENTIONS = discord.AllowedMentions.none()


def moderation_error(guild, actor, target, bot, permission):
    if any(member is None or member.guild.id != guild.id for member in (actor, target, bot)):
        return "All members must belong to this server."
    if target.id in (actor.id, guild.owner_id, bot.id):
        return "You cannot moderate yourself, the server owner, or this bot."
    if not getattr(actor.guild_permissions, permission):
        return "You do not have the required moderation permission."
    if actor.id != guild.owner_id and actor.top_role <= target.top_role:
        return "Your top role must be above the target."
    if not getattr(bot.guild_permissions, permission) or bot.top_role <= target.top_role:
        return "The bot needs the matching permission and a higher role."
    return None


class Tickets:
    """Store only ticket identifiers, never message bodies."""
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS tickets (
                guild INTEGER NOT NULL, opener INTEGER NOT NULL, channel INTEGER NOT NULL UNIQUE,
                PRIMARY KEY (guild, opener))""")

    def find(self, guild, opener):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT channel FROM tickets WHERE guild=? AND opener=?", (guild, opener)).fetchone()
            return row[0] if row else None

    def owner(self, guild, channel):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT opener FROM tickets WHERE guild=? AND channel=?", (guild, channel)).fetchone()
            return row[0] if row else None

    def add(self, guild, opener, channel):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO tickets VALUES (?, ?, ?)", (guild, opener, channel))

    def remove(self, guild, channel):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM tickets WHERE guild=? AND channel=?", (guild, channel))


def create_client(guild_id, category_id, support_role_id, tickets):
    """Register commands for a single explicitly configured server."""
    client = discord.Client(intents=discord.Intents.default(), allowed_mentions=NO_MENTIONS)
    tree = app_commands.CommandTree(client)
    scope = discord.Object(id=guild_id)
    locks = defaultdict(asyncio.Lock)

    @client.event
    async def setup_hook():
        await tree.sync(guild=scope)

    async def moderate(i, member, reason, action):
        if i.guild is None or i.guild.id != guild_id:
            await i.response.send_message("This server is not configured.", ephemeral=True)
            return
        perm = "ban_members" if action == "ban" else "kick_members"
        error = moderation_error(i.guild, i.user, member, i.guild.me, perm)
        if error:
            await i.response.send_message(error, ephemeral=True)
            return
        await i.response.defer(ephemeral=True, thinking=True)
        audit = f"Requested by Discord member {i.user.id}: {reason}"[:512]
        try:
            if action == "ban":
                await member.ban(reason=audit, delete_message_seconds=0)
            else:
                await member.kick(reason=audit)
        except discord.HTTPException:
            await i.followup.send("Discord did not complete the action. Check permissions.", ephemeral=True)
            return
        await i.followup.send(f"Action recorded: {action}. See your server audit log.", ephemeral=True)

    @tree.command(name="hello", description="Get a private greeting from Enzo", guild=scope)
    async def hello(i: discord.Interaction):
        name = discord.utils.escape_mentions(discord.utils.escape_markdown(i.user.display_name))
        await i.response.send_message(f"Hello, {name}!", ephemeral=True, allowed_mentions=NO_MENTIONS)

    @tree.command(name="ban", description="Ban a member without deleting message history", guild=scope)
    @app_commands.default_permissions(ban_members=True)
    async def ban(i: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
        await moderate(i, member, reason, "ban")

    @tree.command(name="kick", description="Kick a member from this server", guild=scope)
    @app_commands.default_permissions(kick_members=True)
    async def kick(i: discord.Interaction, member: discord.Member, reason: str = "No reason provided"):
        await moderate(i, member, reason, "kick")

    @tree.command(name="ticket-open", description="Open a private support channel", guild=scope)
    async def ticket_open(i: discord.Interaction):
        guild, member = i.guild, i.user
        if guild is None or guild.id != guild_id or not isinstance(member, discord.Member) or member.bot:
            await i.response.send_message("Open a ticket as a member of the configured server.", ephemeral=True)
            return
        await i.response.defer(ephemeral=True, thinking=True)
        async with locks[guild.id]:
            existing = tickets.find(guild.id, member.id)
            if existing:
                try:
                    channel = await guild.fetch_channel(existing)
                except discord.NotFound:
                    tickets.remove(guild.id, existing)
                except discord.HTTPException:
                    await i.followup.send("Could not check your existing ticket. Ask a moderator.", ephemeral=True)
                    return
                else:
                    message = ("You already have " + channel.mention if isinstance(channel, discord.TextChannel)
                               and channel.permissions_for(member).view_channel else
                               "You already have a ticket. Ask a moderator for access.")
                    await i.followup.send(message, ephemeral=True)
                    return
            category, role, bot = guild.get_channel(category_id), guild.get_role(support_role_id), guild.me
            if (not isinstance(category, discord.CategoryChannel) or role is None or role.is_default()
                    or role.managed or bot is None or role >= bot.top_role
                    or not category.permissions_for(bot).manage_channels
                    or not category.permissions_for(bot).manage_roles):
                await i.followup.send("Support is not configured. Ask an administrator.", ephemeral=True)
                return
            participant = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            try:
                channel = await guild.create_text_channel(
                    name="ticket-support", category=category,
                    overwrites={guild.default_role: discord.PermissionOverwrite(view_channel=False),
                                member: participant, role: participant, bot: participant},
                    reason="Member requested a support ticket",
                )
            except discord.HTTPException:
                await i.followup.send("Discord did not create a ticket. Ask an administrator.", ephemeral=True)
                return
            try:
                tickets.add(guild.id, member.id, channel.id)
            except sqlite3.Error:
                await i.followup.send(f"{channel.mention} was created, but its record could not be saved. "
                                      "Ask an administrator to handle it before retrying.", ephemeral=True)
                return
            await i.followup.send(f"Support ticket opened: {channel.mention}", ephemeral=True)

    @tree.command(name="ticket-close", description="Close and delete your support ticket", guild=scope)
    async def ticket_close(i: discord.Interaction, confirm: bool):
        guild, member, channel = i.guild, i.user, i.channel
        if (guild is None or guild.id != guild_id or not isinstance(member, discord.Member)
                or not isinstance(channel, discord.TextChannel)):
            await i.response.send_message("Use this inside a support ticket.", ephemeral=True)
            return
        owner = tickets.owner(guild.id, channel.id)
        if owner is None or (member.id != owner and
                not any(role.id == support_role_id for role in member.roles)
                and not member.guild_permissions.manage_channels):
            await i.response.send_message("This is not your ticket, or you do not have permission.", ephemeral=True)
            return
        if not confirm:
            await i.response.send_message("Set confirm to True to delete this channel. No transcript is saved.",
                                          ephemeral=True)
            return
        await i.response.defer(ephemeral=True, thinking=True)
        async with locks[guild.id]:
            if tickets.owner(guild.id, channel.id) != owner:
                await i.followup.send("This ticket is already closed.", ephemeral=True)
                return
            try:
                await channel.delete(reason=f"Support ticket closed by member {member.id}")
            except discord.NotFound:
                pass
            except discord.HTTPException:
                await i.followup.send("Discord did not close the ticket. Ask an administrator.", ephemeral=True)
                return
            tickets.remove(guild.id, channel.id)
        try:
            await i.followup.send("Ticket closed.", ephemeral=True)
        except discord.NotFound:
            pass  # The interaction channel has been deleted.

    return client


def main():
    names = ("DISCORD_TOKEN", "DISCORD_GUILD_ID", "SUPPORT_CATEGORY_ID", "SUPPORT_ROLE_ID")
    if any(not os.getenv(name) for name in names):
        raise SystemExit("Set DISCORD_TOKEN, DISCORD_GUILD_ID, SUPPORT_CATEGORY_ID and SUPPORT_ROLE_ID.")
    try:
        guild, category, role = (int(os.environ[name]) for name in names[1:])
        if min(guild, category, role) <= 0:
            raise ValueError()
    except ValueError:
        raise SystemExit("Guild, category, and role IDs must be positive integers.") from None
    client = create_client(guild, category, role, Tickets(os.getenv("TICKET_DB", "tickets.sqlite3")))
    client.run(os.environ["DISCORD_TOKEN"])


if __name__ == "__main__":
    main()
