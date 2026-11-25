# Yuna AIO Discord Bot (Components V2)

Production-ready, modular all-in-one Discord bot built with `discord.py` (Components V2 `LayoutView` / `Container` architecture), `wavelink` (Lavalink v4), and `aiosqlite`.

## Architecture

```
├── main.py                 # Entrypoint
├── aerox.py                # Bot runner, lifecycle hooks, and command logging
├── core/                   # Core framework (Yuna AutoShardedBot, Context, Cog, V2 UI builder)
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
   Fill in `DISCORD_TOKEN` (or `TOKEN`) and optional Lavalink / API credentials in `.env`.

4. **Run the bot**
   ```bash
   python3 main.py
   ```
