import discord
from discord.ext import commands
import asyncio
from utils.Tools import *
from core.v2 import V2
from utils.logger import logger

class Timer(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _format_remaining(self, seconds: int) -> str:
        if seconds >= 3600:
            return f"**{seconds // 3600}** hours, **{seconds % 3600 // 60}** minutes, **{seconds % 60}** seconds"
        if seconds >= 60:
            return f"**{seconds // 60}** minutes, **{seconds % 60}** seconds"
        return f"**{seconds}** seconds"

    async def _edit(self, message, view) -> bool:
        """Edit the timer message. False means it was deleted, which cancels the timer."""
        try:
            await message.edit(view=view)
        except discord.NotFound:
            return False
        except discord.HTTPException as e:
            logger.warning("TIMER", f"Could not update timer: {e}")
        return True

    @commands.hybrid_command(name="timer", aliases=["tstart"], description="Starts a timer")
    @blacklist_check()
    @ignore_check()
    @commands.cooldown(1, 30, commands.BucketType.user)
    async def _timer(self, ctx, times: str, *, title: str = "Timer"):
        try:
            try:
                remaining = int(times)
            except ValueError:
                units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
                unit = times[-1].lower()
                if unit not in units:
                    raise ValueError
                remaining = int(times[:-1]) * units[unit]
            if remaining > 86400:
                return await ctx.send(view=V2.simple("Timers should not exceed a day in duration."))
            if remaining <= 0:
                return await ctx.send(view=V2.simple("Timers do not go into negatives."))

            embed = discord.Embed(title=title, description=self._format_remaining(remaining), color=0x000000)
            embed.set_footer(text=f"Requested by {ctx.author.name}")
            sent = await ctx.send(view=V2.embed_to_v2(embed))
            # A slash reply can only be edited through its interaction for 15 minutes,
            # so edit it as a normal channel message.
            message = ctx.channel.get_partial_message(sent.id)
            try:
                await message.add_reaction("⏱️")
            except discord.HTTPException:
                pass

            loop = asyncio.get_running_loop()
            deadline = loop.time() + remaining
            while remaining > 0:
                # Long timers do not need a refresh every few seconds.
                interval = 6 if remaining <= 600 else 30 if remaining <= 3600 else 60
                await asyncio.sleep(min(interval, remaining))
                remaining = max(0, round(deadline - loop.time()))
                if remaining > 0:
                    embed = discord.Embed(title=title, description=self._format_remaining(remaining), color=0x000000)
                    embed.set_footer(text=f"Requested by {ctx.author.name}")
                    if not await self._edit(message, V2.embed_to_v2(embed)):
                        return

            end_embed = discord.Embed(title=title, description="Time is up!", color=0x000000)
            if not await self._edit(message, V2.with_content(V2.embed_to_v2(end_embed), ctx.author.mention)):
                return
            reactants = []
            try:
                m = await message.fetch()
                for reaction in m.reactions:
                    if str(reaction.emoji).startswith("⏱"):
                        reactants = [f"<@{u.id}>" async for u in reaction.users() if u.id != self.bot.user.id]
            except discord.HTTPException as e:
                logger.warning("TIMER", f"Could not read timer reactions: {e}")
            if reactants:
                await ctx.send(view=V2.simple(f"The timer for **{title}** has ended!\n{', '.join(reactants)}"))
            else:
                await ctx.send(view=V2.simple(f"The timer for **{title}** has ended!"))
        except ValueError:
            await ctx.send(view=V2.simple("Invalid time input."), delete_after=5)
        except Exception as e:
            logger.error("TIMER", f"Error running timer: {e}")

async def setup(bot):
    await bot.add_cog(Timer(bot))
