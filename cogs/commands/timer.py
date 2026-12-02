import discord
from discord.ext import commands
import asyncio
from utils.Tools import *
from core.v2 import V2

class Timer(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def _format_remaining(self, seconds: int) -> str:
        if seconds >= 3600:
            return f"**{seconds // 3600}** hours, **{seconds % 3600 // 60}** minutes, **{seconds % 60}** seconds"
        if seconds >= 60:
            return f"**{seconds // 60}** minutes, **{seconds % 60}** seconds"
        return f"**{seconds}** seconds"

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
            message = await ctx.send(view=V2.embed_to_v2(embed))
            await message.add_reaction("⏱️")

            while remaining > 0:
                sleep_step = min(6, remaining)
                await asyncio.sleep(sleep_step)
                remaining -= sleep_step
                if remaining > 0:
                    embed = discord.Embed(title=title, description=self._format_remaining(remaining), color=0x000000)
                    embed.set_footer(text=f"Requested by {ctx.author.name}")
                    await message.edit(content=None, view=V2.embed_to_v2(embed))

            end_embed = discord.Embed(title=title, description="Time is up!", color=0x000000)
            await message.edit(content=None, view=V2.with_content(V2.embed_to_v2(end_embed), ctx.author.mention))
            m = await ctx.channel.fetch_message(message.id)
            reactants = []
            if m.reactions:
                reactants = [f"<@{u.id}>" async for u in m.reactions[0].users() if u.id != self.bot.user.id]
            if reactants:
                await ctx.send(view=V2.simple(f"The timer for **{title}** has ended!\n{', '.join(reactants)}"))
            else:
                await ctx.send(view=V2.simple(f"The timer for **{title}** has ended!"))
        except ValueError:
            await ctx.send(view=V2.simple("Invalid time input."), delete_after=5)
        except Exception:
            pass

async def setup(bot):
    await bot.add_cog(Timer(bot))
