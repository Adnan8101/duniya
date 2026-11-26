# AIO Discord Bot (Components V2)

Production-ready, modular all-in-one Discord bot built with `discord.py` (Components V2 `LayoutView` / `Container` architecture), `wavelink` (Lavalink v4), and `aiosqlite`.

## Architecture

```
├── main.py                 # Entrypoint: bot runner, lifecycle hooks, command logging
├── run.sh                  # Build + run 24/7 under PM2
├── core/                   # Core framework (Bot class in core/bot.py, Context, Cog, V2 UI builder)
├── cogs/
│   ├── antinuke/           # Centralized AntiNukeBase + 17 security event listeners
│   ├── automod/            # Centralized AutomodBase + 6 automod engines
│   ├── commands/           # Feature command cogs (Music, Leveling, Tickets, Giveaways, etc.)
│   ├── events/             # Global event listeners (Errors, Autorole, Greet, Sticky, Guild)
│   └── moderation/         # Moderation command suite (Ban, Kick, Mute, Role, Snipe, Warn)
├── db/                     # Async SQLite connection manager & adminlock state
├── games/                  # Interactive Discord games & button games
├── music/                  # Wavelink v3 / Lavalink v4 music manager, player, filters, & V2 views
├── pfps/                   # Curated profile picture datasets
└── utils/                  # Shared checks, paginators, logger, and ticket transcript generator
```

## Quick Start

1. **Create and activate a virtual environment**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Fill in `.env`. The bot's name, avatar and invite link come from your Discord application automatically; nothing is branded in code.

   | Key | Required | Purpose |
   |---|---|---|
   | `TOKEN` / `DISCORD_TOKEN` | yes | Bot token |
   | `OWNER_IDS` | yes | Comma-separated user IDs with bot-owner access |
   | `BOT_PREFIX` | no | Default prefix (default `&`) |
   | `DISCORD_CLIENT_ID` | no | Invite link client ID (defaults to the bot's own ID) |
   | `SUPPORT_LINK` | no | Support server invite, shown in help/invite/appeal messages when set |
   | `WEBSITE_LINK` | no | Website link in the help menu (defaults to `SUPPORT_LINK`) |
   | `LOG_CHANNEL_ID` | no | Channel for guild join/leave, no-prefix and bug-report logs |

   Plus optional Lavalink / API credentials.

4. **Run the bot**
   ```bash
   python3 main.py
   ```

## Modrole System

Give any role access to specific bot commands without granting Discord permissions. A member with no Ban/Kick/Administrator permission can still run `ban` if one of their roles is a Modrole with `ban` enabled and they're within its action limits. The bot performs the action with its **own** permissions, so it still needs the right Discord permissions and role hierarchy.

| Command | Purpose |
|---|---|
| `modrole add <role>` | Add a role to the system (starts with no permissions) |
| `modrole remove <role>` | Remove a role and delete its configuration |
| `modrole edit [role]` | Interactive editor: pick a role → category → enable commands, set per-command emoji reactions, Save/Cancel |
| `modrole show` | Overview of every Modrole, its permissions, limits and emojis |
| `modrole limit <role>` | Per-command action limits for that role, e.g. `ban` 6 per 10m |

Only the server owner and members with Discord **Administrator** can use these commands. Modrole management itself can never be granted through a Modrole.

**How it works**: `utils/modrole.py` is the engine. When a command is added to the bot (`Bot.add_command` in `core/bot.py`), its `@commands.has_permissions` / `@commands.has_guild_permissions` checks are wrapped. Members with the native permissions behave exactly as before. Members without them are checked against their Modroles. Every other check (`bot_has_permissions`, blacklist, ignore, top-check, hierarchy checks inside commands) still applies.

- **New commands are picked up automatically.** Any command using `has_permissions` appears in `modrole edit`. Use `@modrole_exempt` (from `utils.modrole`) under the command decorator to opt a command out.
- **Never grantable:** `antinuke`, `whitelist`/`unwhitelist`/`whitelisted`/`whitelistreset`, `extraowner`, `nightmode`, `topcheck`, `modrole` (`PROTECTED_ROOTS` in `utils/modrole.py`).
- **Action limits** are tracked per member, per command, over a rolling window, and stored in `db/modrole.db`. An action is counted when the command starts and refunded if the command raises an error. If a member has several Modroles granting the same command, the most permissive one applies.

## Emojis

Every emoji the bot shows is defined once in `utils/emojis.py` (`from utils.emojis import E`, then `E.VERIFIED`, `E.WARN`, `E.HAMMER`, …). Don't hardcode `<:name:id>` strings in cogs. To change an icon bot-wide, edit its line in that file. The bot must be in the server that owns the emojis, or Discord shows them as `:name:` text. Music keeps its own key names in `music/emojis.py`, which read from the same registry and fall back to Unicode if an emoji isn't available.
