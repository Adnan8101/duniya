import discord
from discord.ext import commands
import aiosqlite
import asyncio
import json
import re
from core import Yuna, Cog

DATABASE_PATH = "db/autorole.db"

def parse_role_ids(raw) -> list[int]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [int(x) for x in raw if str(x).isdigit()]
    text = str(raw).strip()
    if not text or text == "[]":
        return []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [int(x) for x in parsed if str(x).isdigit()]
        if isinstance(parsed, int):
            return [parsed]
    except Exception:
        pass
    return [int(m) for m in re.findall(r"\d+", text)]

class Autorole2(Cog):
    def __init__(self, bot: Yuna):
        self.bot = bot
        self.headers = {"Authorization": f"Bot {self.bot.http.token}"}

    async def get_autorole(self, guild_id: int):
        async with aiosqlite.connect(DATABASE_PATH) as db:
            async with db.execute("SELECT bots, humans FROM autorole WHERE guild_id = ?", (guild_id,)) as cursor:
                row = await cursor.fetchone()
                if not row:
                    return {"bots": [], "humans": []}
                return {"bots": parse_role_ids(row[0]), "humans": parse_role_ids(row[1])}

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        data = await self.get_autorole(member.guild.id)
        role_ids = data["bots"] if member.bot else data["humans"]
        for role_id in role_ids:
            role = member.guild.get_role(role_id)
            if role:
                try:
                    await member.add_roles(role, reason="Yuna Autorole")
                except (discord.Forbidden, discord.HTTPException):
                    pass
                except Exception:
                    await asyncio.sleep(1)

async def setup(bot: Yuna):
    await bot.add_cog(Autorole2(bot))
