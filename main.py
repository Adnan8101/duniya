"""Bot entry point: python main.py"""
import os
import sys
import traceback
import asyncio
import datetime
import time
import warnings
import aiohttp
import discord
from discord.ext import commands, tasks
from dotenv import load_dotenv
from core.Context import Context
from core.bot import Bot
from utils.Tools import getConfig, updateConfig, setup_db
from utils.config import OWNER_IDS, TOKEN, PREFIX
from utils.logger import logger
from db.adminlock_db import adminlock_db
from core.v2 import V2

warnings.filterwarnings("ignore", category=ResourceWarning)
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", message="Unclosed client session")
warnings.filterwarnings("ignore", message="Unclosed connector")

load_dotenv()

os.environ["JISHAKU_NO_DM_TRACEBACK"] = "False"
os.environ["JISHAKU_HIDE"] = "True"
os.environ["JISHAKU_NO_UNDERSCORE"] = "True"
os.environ["JISHAKU_FORCE_PAGINATOR"] = "True"

client = Bot()
tree = client.tree

os.makedirs("db", exist_ok=True)

async def setup_hook():
    start_time = time.time()
    total_guilds = len(client.guilds)
    total_users = sum(g.member_count or 0 for g in client.guilds)
    logger.startup_banner(
        bot_name="DISCORD BOT",
        version="2.6.0+",
        guilds=total_guilds,
        users=total_users,
        prefix=PREFIX,
    )
    logger.phase_start("SYSTEM INITIALIZATION")
    await setup_db()
    await adminlock_db.init_db()
    logger.phase_end("SYSTEM INITIALIZATION")

    logger.phase_start("COG LOADING")
    await client.load_extensions()
    cog_count = len(client.cogs)
    cmd_count = len(list(client.walk_commands()))
    slash_count = len(client.tree.get_commands())
    logger.stats_box(
        "LOAD SUMMARY",
        {
            "Total Cogs Loaded": f"{cog_count} cogs",
            "Prefix Commands": f"{cmd_count} commands",
            "Slash Commands": f"{slash_count} commands",
            "Load Duration": f"{time.time() - start_time:.2f}s",
        },
    )
    logger.phase_end("COG LOADING")
    client.status_rotation_task = asyncio.create_task(client.rotate_status())

client.setup_hook = setup_hook

@client.event
async def on_ready():
    await client.wait_until_ready()
    logger.phase_start("BOT CONNECTION & SYNC")
    logger.system(f"Connected as {client.user} (ID: {client.user.id})")
    try:
        synced = await client.tree.sync()
        logger.command_sync(len(synced))
    except Exception as e:
        logger.error("SYNC", f"Failed to sync commands: {e}")

    music_cog = client.get_cog("Music")
    if music_cog and hasattr(music_cog, "manager"):
        try:
            restored = await music_cog.manager.restore_247()
            logger.success("MUSIC", f"Restored {restored} 24/7 voice session(s)")
        except Exception as e:
            logger.error("MUSIC", f"Failed to restore 24/7 sessions: {e}")

    if not hasattr(client, "_Giveaway__giveaway_task_started"):
        giveaway_cog = client.get_cog("Giveaway")
        if giveaway_cog and hasattr(giveaway_cog, "Giveaway_task"):
            logger.success("GIVEAWAY", "Giveaway background task initialized")
            client._Giveaway__giveaway_task_started = True

    logger.phase_end("BOT CONNECTION & SYNC")
    logger.final_ready(str(client.user))

@client.event
async def on_command_completion(context: commands.Context) -> None:
    if not context.guild:
        return
    full_command_name = context.command.qualified_name
    executed_command = str(full_command_name.split("\n")[0])
    webhook_url = os.getenv("WEBHOOK_URL")
    if not webhook_url:
        return
    try:
        async with aiohttp.ClientSession() as session:
            webhook = discord.Webhook.from_url(webhook_url, session=session)
            embed = discord.Embed(color=0x000000)
            avatar_url = context.author.display_avatar.url
            embed.set_author(name=f"Executed {executed_command} Command By : {context.author}", icon_url=avatar_url)
            embed.set_thumbnail(url=avatar_url)
            embed.add_field(name="Command Name :", value=f"{executed_command}", inline=False)
            embed.add_field(name="Command Executed By :", value=f"{context.author} | ID: [{context.author.id}](https://discord.com/users/{context.author.id})", inline=False)
            embed.add_field(name="Command Executed In :", value=f"{context.guild.name} | ID: [{context.guild.id}](https://discord.com/guilds/{context.guild.id})", inline=False)
            embed.add_field(name="Command Executed In Channel :", value=f"{context.channel.name} | ID: [{context.channel.id}](https://discord.com/channels/{context.guild.id}/{context.channel.id})", inline=False)
            embed.timestamp = discord.utils.utcnow()
            embed.set_footer(text=client.user.name, icon_url=client.user.display_avatar.url)
            await webhook.send(view=V2.embed_to_v2(embed))
    except Exception as e:
        logger.warning("WEBHOOK", f"Failed to send command log: {e}")

async def main():
    logger.info("STARTUP", "Initializing bot...")
    token = os.getenv("DISCORD_TOKEN") or TOKEN
    if not token:
        logger.critical("CONFIG", "DISCORD_TOKEN not found in environment variables! Please check your .env file.")
        sys.exit(1)
    try:
        async with client:
            await client.start(token)
    except discord.LoginFailure:
        logger.critical("AUTH", "Invalid Discord token provided! Please check your DISCORD_TOKEN.")
        sys.exit(1)
    except KeyboardInterrupt:
        logger.info("SHUTDOWN", "Bot shutdown requested by user.")
    except Exception as e:
        logger.critical("RUNTIME", f"Unexpected error during bot execution: {e}")
        traceback.print_exc()
    finally:
        await cleanup_resources()

async def cleanup_resources():
    logger.info("CLEANUP", "Cleaning up resources...")
    try:
        if not client.is_closed():
            await client.close()
        await asyncio.sleep(0.5)
        logger.success("CLEANUP", "Resources cleaned up successfully")
    except Exception as e:
        logger.warning("CLEANUP", f"Error during cleanup: {e}")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("SHUTDOWN", "Bot stopped by user.")
    except Exception as e:
        logger.critical("FATAL", f"Fatal error: {e}")
        sys.exit(1)
