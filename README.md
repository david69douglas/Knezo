# Enzo Community Edition

A standalone Python adaptation of Enzo's member ban, kick, and support ticket workflows. This is not the full hosted Enzo bot. Production adoption figures do not measure adoption of this edition. Staff management, automated promotions, production storage, and all production credentials are excluded.

## Try the offline tests first (no Discord token needed)

From the repository directory, with Python 3.11 or newer installed, create an isolated environment and run the tests:

**macOS/Linux**

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m unittest -v
```

**Windows (PowerShell)**

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
```

No Discord account, server, application, or token is required for this test suite. It uses synthetic interactions and temporary local storage; passing it does not validate live Discord permissions or connectivity. You do not need to start the bot.

## Try it in a test Discord server

1. Use Python 3.11+. Set up the virtual environment and install the requirements as shown above if you have not already done so. Activate that environment or use its Python interpreter for the commands below.
2. Create a separate Discord application and bot. Invite it to a test server with the bot and applications.commands scopes. Use a bot you control; slash command sync replaces that application's guild command list. Do not use a production bot token.
3. Give the bot View Channel, Send Messages, Read Message History, Manage Channels, Manage Roles, Ban Members, and Kick Members where applicable. Do not grant Administrator. Put the bot's role above the support role and moderatable members. Create a support category and dedicated support role. Administrators can still see ticket channels; do not use tickets for secrets or payment details.
4. In your local environment set `DISCORD_TOKEN`, `DISCORD_GUILD_ID`, `SUPPORT_CATEGORY_ID`, and `SUPPORT_ROLE_ID`. Use IDs from your own server. Do not commit them or any token. This app reads environment variables and does not load a dotenv file. Optionally set `TICKET_DB` to a private writable database location.
5. Start with `python enzo_community.py`. Run only one instance per database. Check that the test bot appears and all five slash commands are listed. In your test server, run `/hello` first: you should receive a private greeting containing your display name, without a ping. This checks basic connectivity before you test moderation or ticket creation.

- `/hello`: privately greets you by display name without pinging anyone.
- `/ban` and `/kick`: one member at a time, checked against actor and bot permissions and role hierarchy. Ban does not delete messages.
- `/ticket-open`: a private support channel visible to the requester, configured support role, and the bot, subject to Discord administrator overrides. One open ticket per member.
- `/ticket-close confirm:True`: deletes the channel when used by the opener, support role, or someone with Manage Channels. No transcript is saved. Local SQLite stores only guild, opener, and channel IDs and removes the mapping when closed.

Before a public deployment, test all five commands in a separate Discord server with a regular member, a support member, and a moderator; confirm an unrelated member cannot see the ticket.

### Find the three configuration IDs

Enable [Discord's Developer Mode](https://support.discord.com/hc/en-us/articles/206346498-Where-can-I-find-my-User-Server-Message-ID) in User Settings → Advanced. Use the IDs from your separate test server, not from the bot's application page:

- `DISCORD_GUILD_ID`: the test server's ID (Copy Server ID), not the application/client ID.
- `SUPPORT_CATEGORY_ID`: the ID of the support category itself (Copy Channel ID), not of a text channel inside it.
- `SUPPORT_ROLE_ID`: the ID of the dedicated support role in Server Settings → Roles, not a user ID or bot role ID.

All three values must be positive integers. Keep them in your local environment.

### Smoke-test the support ticket flow

Use two regular test members without Administrator or support roles, plus one test account with the support role. Use a disposable ticket with no real support information.

1. As the first regular member, run `/ticket-open` twice. Both replies should point to the same ticket, not create two channels.
2. Open the channel as the support member. As the second regular member, confirm the channel is not visible in the sidebar or accessible from its direct link.
3. As the opener, run `/ticket-close confirm:False` and confirm the channel stays open. Then run it with `confirm:True` and confirm the channel disappears.
4. As the opener, run `/ticket-open` again. It should create a fresh ticket, not point back to the deleted channel.

### Troubleshoot ticket setup

- **“Support is not configured.”** Check that `SUPPORT_CATEGORY_ID` points to a category (not a text channel) and `SUPPORT_ROLE_ID` points to a dedicated, manually managed role below the bot's highest role. Check the bot's effective **Manage Channels** and **Manage Roles** permissions on that category, including its permission overrides.
- **“Discord did not create a ticket.”** The setup checks passed, but Discord rejected or did not complete channel creation. Check whether the category has room for another channel and whether the bot can grant the permissions it uses for participants: **View Channel**, **Send Messages**, and **Read Message History**. Don't grant Administrator to troubleshoot.

Licensed under Apache-2.0; see LICENSE.
