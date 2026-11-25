import discord
import aiosqlite
import logging
from typing import Optional, List

logger = logging.getLogger("discord")

async def check_database_connection() -> bool:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            await db.execute("SELECT 1")
            return True
    except Exception as e:
        logger.error(f"Ticket database connection failed: {e}")
        return False

async def get_ticket_channel(bot, guild: discord.Guild) -> Optional[discord.TextChannel]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT channel_id FROM tickets WHERE guild_id = ?", (guild.id,)) as cursor:
                result = await cursor.fetchone()
                return guild.get_channel(result[0]) if result and result[0] else None
    except Exception as e:
        logger.error(f"Error getting ticket channel for guild {guild.id}: {e}")
        return None

async def get_ticket_role(bot, guild: discord.Guild) -> Optional[discord.Role]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT role_id FROM tickets WHERE guild_id = ?", (guild.id,)) as cursor:
                result = await cursor.fetchone()
                return guild.get_role(result[0]) if result and result[0] else None
    except Exception as e:
        logger.error(f"Error getting ticket role for guild {guild.id}: {e}")
        return None

async def get_additional_support_roles(bot, guild: discord.Guild) -> List[discord.Role]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT role_id FROM ticket_support_roles WHERE guild_id = ?", (guild.id,)) as cursor:
                results = await cursor.fetchall()
                roles = []
                for (role_id,) in results:
                    role = guild.get_role(role_id)
                    if role:
                        roles.append(role)
                return roles
    except Exception as e:
        logger.error(f"Error getting additional support roles for guild {guild.id}: {e}")
        return []

async def validate_ticket_data(guild_id: int) -> bool:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT channel_id, role_id FROM tickets WHERE guild_id = ?", (guild_id,)) as cursor:
                result = await cursor.fetchone()
                return bool(result and result[0] and result[1])
    except Exception as e:
        logger.error(f"Error validating ticket data for guild {guild_id}: {e}")
        return False

async def is_ticket_channel(bot, channel: discord.TextChannel) -> bool:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT 1 FROM ticket_instances WHERE channel_id = ? AND status = 'open'", (channel.id,)) as cursor:
                if await cursor.fetchone():
                    return True
        return channel.name.startswith("ticket-") or (channel.topic and "Ticket" in channel.topic)
    except Exception as e:
        logger.error(f"Error checking if channel {channel.id} is ticket: {e}")
        return channel.name.startswith("ticket-") or (channel.topic and "Ticket" in channel.topic)

async def user_has_support_role(bot, user: discord.Member) -> bool:
    if not user or not user.guild:
        return False
    try:
        if user.guild_permissions.administrator or user.guild_permissions.manage_guild:
            return True
        main_role = await get_ticket_role(bot, user.guild)
        if main_role and main_role in user.roles:
            return True
        additional_roles = await get_additional_support_roles(bot, user.guild)
        for role in additional_roles:
            if role in user.roles:
                return True
        return False
    except Exception as e:
        logger.error(f"Error checking support role for user {user.id}: {e}")
        return user.guild_permissions.administrator or user.guild_permissions.manage_guild

async def get_ticket_category(bot, guild: discord.Guild, category_name: str = None) -> Optional[discord.CategoryChannel]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            if category_name:
                async with db.execute("SELECT discord_category_id FROM ticket_categories WHERE guild_id = ? AND category_name = ?", (guild.id, category_name)) as cursor:
                    result = await cursor.fetchone()
                    if result and result[0]:
                        category = guild.get_channel(result[0])
                        if category:
                            return category
            async with db.execute("SELECT category_id FROM tickets WHERE guild_id = ?", (guild.id,)) as cursor:
                result = await cursor.fetchone()
                return guild.get_channel(result[0]) if result and result[0] else None
    except Exception as e:
        logger.error(f"Error getting ticket category for guild {guild.id}: {e}")
        return None

async def get_ticket_log_channel(bot, guild: discord.Guild) -> Optional[discord.TextChannel]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT log_channel_id FROM tickets WHERE guild_id = ?", (guild.id,)) as cursor:
                result = await cursor.fetchone()
                return guild.get_channel(result[0]) if result and result[0] else None
    except Exception as e:
        logger.error(f"Error getting ticket log channel for guild {guild.id}: {e}")
        return None

async def get_ticket_ping_role(bot, guild: discord.Guild) -> Optional[discord.Role]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT ping_role_id FROM tickets WHERE guild_id = ?", (guild.id,)) as cursor:
                result = await cursor.fetchone()
                return guild.get_role(result[0]) if result and result[0] else None
    except Exception as e:
        logger.error(f"Error getting ticket ping role for guild {guild.id}: {e}")
        return None

async def cleanup_deleted_channels(bot, guild: discord.Guild):
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT channel_id FROM ticket_instances WHERE guild_id = ? AND status = 'open'", (guild.id,)) as cursor:
                channels = await cursor.fetchall()
            for (channel_id,) in channels:
                channel = guild.get_channel(channel_id)
                if not channel:
                    await db.execute("UPDATE ticket_instances SET status = 'deleted' WHERE channel_id = ?", (channel_id,))
            await db.commit()
    except Exception as e:
        logger.error(f"Error cleaning up deleted channels for guild {guild.id}: {e}")

async def get_user_open_tickets(bot, user_id: int, guild_id: int) -> List[int]:
    try:
        async with aiosqlite.connect("db/tickets.db") as db:
            async with db.execute("SELECT channel_id FROM ticket_instances WHERE creator_id = ? AND guild_id = ? AND status = 'open'", (user_id, guild_id)) as cursor:
                results = await cursor.fetchall()
            valid_channels = []
            for (channel_id,) in results:
                channel = bot.get_channel(channel_id)
                if channel:
                    valid_channels.append(channel_id)
                else:
                    await db.execute("UPDATE ticket_instances SET status = 'deleted' WHERE channel_id = ?", (channel_id,))
            await db.commit()
            return valid_channels
    except Exception as e:
        logger.error(f"Error getting open tickets for user {user_id}: {e}")
        return []

async def get_all_support_roles(bot, guild_id: int) -> List[discord.Role]:
    guild = bot.get_guild(guild_id)
    if not guild:
        return []
    roles = []
    main_role = await get_ticket_role(bot, guild)
    if main_role:
        roles.append(main_role)
    additional_roles = await get_additional_support_roles(bot, guild)
    for role in additional_roles:
        if role not in roles:
            roles.append(role)
    return roles
