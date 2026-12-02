import asyncio
import os
import sys

sys.path.insert(0, ".")
import traceback
from pathlib import Path

os.environ.setdefault("DISCORD_TOKEN", "x" * 50)
os.environ.setdefault("TOKEN", "x" * 50)

import discord
from discord.ext import commands


async def main():
    intents = discord.Intents.all()
    bot = commands.Bot(command_prefix="!", intents=intents)
    exts = []
    for p in Path(".").rglob("*.py"):
        if "__pycache__" in str(p):
            continue
        parts = p.with_suffix("").parts
        if parts[0] in ("tools", "db", "lang", "logs", "pfps"):
            continue
        if parts[-1] in ("main", "core.v2"):
            continue
        exts.append(".".join(parts))
    ok, fail = 0, []
    for ext in sorted(exts):
        try:
            await bot.load_extension(ext)
            ok += 1
        except Exception as e:
            fail.append((ext, type(e).__name__, str(e)[:160]))
    print(f"LOADED {ok} / {len(exts)}")
    for f in fail:
        print("FAIL", f)


asyncio.run(main())
