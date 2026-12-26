# AIO Discord Bot (Components V2)

Production-ready, modular all-in-one Discord bot built with `discord.py` (Components V2 `LayoutView` / `Container` architecture), `wavelink` (Lavalink v4 **or** NodeLink - both supported), and `aiosqlite`.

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
   Create a file named `.env` in the project folder:
   ```bash
   DISCORD_TOKEN=your-bot-token
   OWNER_IDS=123456789012345678
   ```
   Add any other key from the table as `KEY=value`, one per line. The bot's name, avatar and invite link come from your Discord application automatically; nothing is branded in code.

   | Key | Required | Purpose |
   |---|---|---|
   | `TOKEN` / `DISCORD_TOKEN` | yes | Bot token |
   | `OWNER_IDS` | yes | Comma-separated user IDs with bot-owner access |
   | `BOT_PREFIX` | no | Default prefix (default `&`) |
   | `DISCORD_CLIENT_ID` | no | Invite link client ID (defaults to the bot's own ID) |
   | `SUPPORT_LINK` | no | Support server invite, shown in help/invite/appeal messages when set |
   | `WEBSITE_LINK` | no | Website link in the help menu (defaults to `SUPPORT_LINK`) |
   | `LOG_CHANNEL_ID` | no | Channel for guild join/leave, no-prefix and bug-report logs |

   API keys, all optional. Without its key, the command answers that it is not configured:

   | Key | Used by |
   |---|---|
   | `OPENWEATHER_API_KEY` | `weather` ([openweathermap.org](https://openweathermap.org/api)) |
   | `GIPHY_API_KEY` | `gif` |
   | `GOOGLE_API_KEY` and `GOOGLE_ENGINE_ID` | `image` |
   | `GROQ_API_KEY` | `translate` |
   | `TENOR_API_KEY` | extra GIF source for the roleplay commands (they work without it) |

   Plus optional Lavalink / NodeLink credentials.

4. **Run the bot**
   ```bash
   python3 main.py
   ```

## Music Backend (Lavalink or NodeLink)

Music runs on `wavelink`, which speaks the Lavalink **v4** protocol. [NodeLink](https://nodelink.js.org)
implements the same protocol, so the bot drives either engine with no code changes.

| Variable | Purpose |
|---|---|
| `MUSIC_BACKEND` | `auto` (default) uses Lavalink when configured and falls back to NodeLink; `lavalink` / `nodelink` forces one |
| `LAVALINK_URI` / `LAVALINK_NODES` | Lavalink v4 host(s), comma-separated for several |
| `LAVALINK_PASSWORD` | Lavalink password |
| `NODELINK_URI` / `NODELINK_NODES` | NodeLink host(s), comma-separated for several |
| `NODELINK_PASSWORD` | NodeLink password (falls back to `LAVALINK_PASSWORD` when unset) |

```bash
# NodeLink only - no Lavalink needed
NODELINK_URI=http://127.0.0.1:2333
NODELINK_PASSWORD=youshallnotpass
```

On startup each node is probed on `GET /v4/info`: a NodeLink answers with `isNodelink: true`
(and its own semver, e.g. `3.10.0`), a Lavalink answers with `version.major == 4`. The log line
`MUSIC  NodeLink "NodeLink-1" (http://...) is reachable: NodeLink 3.10.0. Connecting...`
confirms which engine answered, and the bot keeps retrying every node with backoff, so a
Lavalink node that is down never blocks a healthy NodeLink (and vice versa). Search prefixes
that differ between the two (e.g. Gaana: `gnsearch` on Lavalink, `gaanasearch` on NodeLink)
are translated automatically for the connected backend.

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

Emojis are split into two registries so there is exactly one place to look for
any icon:

| What you need | Where to look | How to use |
| --- | --- | --- |
| Anything music related — play, pause, skip, shuffle, loop, autoplay, lyrics, volume, like, the music/mic icons and every source icon (YouTube, Spotify, Apple Music, Deezer, JioSaavn, Gaana, SoundCloud) | `music/emojis.py` | `from music import emojis as E` → `E.play`, `E.pause`, `E.spotify` |
| Everything else — status, moderation, tickets, giveaways, help, navigation, … | `utils/emojis.py` | `from utils.emojis import E` → `E.VERIFIED`, `E.WARN`, `E.HAMMER` |

`music/emojis.py` does **not** define its own copies of generic icons: `check`,
`cross`, `info`, `warn`, `dot`, `load`, `add`, `arrowright`, `blank` are
imported from `utils/emojis.py`, so changing `E.VERIFIED` in one place updates
the whole bot including the music UI.

Don't hardcode `<:name:id>` strings in cogs — add the emoji to the right
registry and reference it by name. The bot must be able to see a custom emoji
(it has to be a guild emoji of a server the bot is in, or one of the bot's
application emojis) or Discord shows it as plain `:name:` text. Both registries
resolve their literals at runtime against the emojis the bot can actually see
(by id first, then by name, then by the constant's own name), so a stale id or
a renamed emoji fixes itself on the next start.

## Voice channel status

The bot writes its own status line into the voice channel it is sitting in:

* **Idle in 24/7 mode** (bot stays in the channel, nothing playing) → `**silent. add a track**`
* **Playing a track** → `**{Song title} -** By {Author}` (e.g. `**Tum Hi Ho -** By Arijit Singh`)
* **Idle without 24/7** → `use **{prefix}play** to add songs`
* **Paused because everyone left** → `Song Paused`
* **Leaving the channel** → the status is cleared

The idle text is `IDLE_247_STATUS` in `music/settings.py`; the playing text is
built in `MusicManager.playing_status()` in `music/manager.py`. The status is
refreshed on join, on track start/end, on channel move, on toggling 24/7 and by
the periodic voice health check.
