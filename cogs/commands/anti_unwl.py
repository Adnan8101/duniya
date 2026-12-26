import discord
from discord.ext import commands
import aiosqlite
from utils.Tools import *
from utils.emojis import E
from core.v2 import V2
from cogs.antinuke._base import invalidate_settings
from cogs.antinuke.database_migration import ensure_schema

class Unwhitelist(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.bot.loop.create_task(self.initialize_db())

    async def initialize_db(self):
        await ensure_schema()
        self.db = await aiosqlite.connect("db/anti.db")

    @commands.hybrid_command(name="unwhitelist", aliases=["unwl"], help="Unwhitelist a user from antinuke")
    @commands.has_permissions(administrator=True)
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 10, commands.BucketType.user)
    @commands.max_concurrency(1, per=commands.BucketType.guild, wait=False)
    @commands.guild_only()
    async def unwhitelist(self, ctx, member: discord.User = None):
        if ctx.guild.member_count < 2:
            embed = discord.Embed(
                color=0x08FF00,
                description=f"{E.ERROR} | Your Server Doesn't Meet My 30 Member Criteria",
            )
            return await ctx.send(view=V2.embed_to_v2(embed))

        async with self.db.execute(
            "SELECT owner_id FROM extraowners WHERE guild_id = ? AND owner_id = ?",
            (ctx.guild.id, ctx.author.id),
        ) as cursor:
            check = await cursor.fetchone()

        async with self.db.execute(
            "SELECT status FROM antinuke WHERE guild_id = ?",
            (ctx.guild.id,),
        ) as cursor:
            antinuke = await cursor.fetchone()

        is_owner = ctx.author.id == ctx.guild.owner_id
        if not is_owner and not check:
            embed = discord.Embed(
                title=f"{E.ERROR} Access Denied",
                color=0x08FF00,
                description="Only Server Owner or Extra Owner can Run this Command!",
            )
            return await ctx.send(view=V2.embed_to_v2(embed))

        if not antinuke or not antinuke[0]:
            embed = discord.Embed(
                color=0x08FF00,
                description=(
                    f"**{ctx.guild.name} Security Settings {E.ANTINUKE}\n"
                    "Ohh NO! looks like your server doesn't enabled security\n\n"
                    f"Current Status : {E.DISABLED}\n\n"
                    f"To enable use `{ctx.prefix}antinuke enable` **"
                ),
            )
            return await ctx.send(view=V2.embed_to_v2(embed))

        if not member:
            embed = discord.Embed(
                color=0x08FF00,
                title="__**Unwhitelist Commands**__",
                description="**Removes user from whitelisted users which means that the antinuke module will now take actions on them if they trigger it.**",
            )
            embed.add_field(name="__**Usage**__", value=f"{E.BULLET} `{ctx.prefix}unwhitelist @user/id`\n{E.BULLET} `{ctx.prefix}unwl @user`")
            return await ctx.send(view=V2.embed_to_v2(embed))

        async with self.db.execute(
            "SELECT * FROM whitelisted_users WHERE guild_id = ? AND user_id = ?",
            (ctx.guild.id, member.id),
        ) as cursor:
            data = await cursor.fetchone()

        if not data:
            embed = discord.Embed(
                title=f"{E.ERROR} Error",
                color=0x000000,
                description=f"<@{member.id}> is not a whitelisted member.",
            )
            return await ctx.send(view=V2.embed_to_v2(embed))

        await self.db.execute(
            "DELETE FROM whitelisted_users WHERE guild_id = ? AND user_id = ?",
            (ctx.guild.id, member.id),
        )
        await self.db.commit()
        invalidate_settings(ctx.guild.id)

        embed = discord.Embed(
            title=f"{E.VERIFIED} Success",
            color=0x000000,
            description=f"User <@!{member.id}> has been removed from the whitelist.",
        )
        await ctx.send(view=V2.embed_to_v2(embed))

async def setup(bot):
    await bot.add_cog(Unwhitelist(bot))
