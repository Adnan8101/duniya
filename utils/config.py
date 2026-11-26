"""
Bot configuration. Everything comes from `.env`; nothing about a specific bot,
developer or server is hardcoded here.

.env keys used:
    TOKEN / DISCORD_TOKEN   bot token (required)
    OWNER_IDS               comma-separated Discord user IDs with bot-owner access
    BOT_PREFIX              default command prefix (default "&")
    DISCORD_CLIENT_ID       used for the invite link (falls back to the bot's own ID)
    SUPPORT_LINK            optional support-server invite
    WEBSITE_LINK            optional website (falls back to SUPPORT_LINK)
    LOG_CHANNEL_ID          optional channel for bot logs (guild joins, no-prefix, bug reports)
"""
import os
import re

import discord
from dotenv import load_dotenv

load_dotenv()


def _id_list(raw: str) -> list:
    return [int(part) for part in re.split(r"[,\s]+", raw or "") if part.isdigit()]


def _int_or_none(raw: str):
    raw = (raw or "").strip()
    return int(raw) if raw.isdigit() else None


TOKEN = os.environ.get("TOKEN") or os.environ.get("DISCORD_TOKEN")
OWNER_IDS = _id_list(os.environ.get("OWNER_IDS", ""))
PREFIX = (os.environ.get("BOT_PREFIX") or "&").strip()
CLIENT_ID = (os.environ.get("DISCORD_CLIENT_ID") or "").strip()
SUPPORT_LINK = (os.environ.get("SUPPORT_LINK") or "").strip()
WEBSITE_LINK = (os.environ.get("WEBSITE_LINK") or "").strip() or SUPPORT_LINK
LOG_CHANNEL_ID = _int_or_none(os.environ.get("LOG_CHANNEL_ID"))


def bot_name(bot=None) -> str:
    """The bot's actual Discord username."""
    user = getattr(bot, "user", None)
    return user.name if user else "Bot"


def invite_link(bot=None) -> str:
    """OAuth invite for this bot (Administrator + slash commands)."""
    client_id = CLIENT_ID or (str(bot.user.id) if getattr(bot, "user", None) else "")
    if not client_id:
        return ""
    return discord.utils.oauth_url(
        client_id,
        permissions=discord.Permissions(administrator=True),
        scopes=("bot", "applications.commands"),
    )


def log_channel(bot):
    """The configured log channel, or None when LOG_CHANNEL_ID isn't set."""
    return bot.get_channel(LOG_CHANNEL_ID) if LOG_CHANNEL_ID else None
