from __future__ import annotations
from discord.ext import commands

__all__ = ("Cog",)

class Cog(commands.Cog):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

    @property
    def messages(self) -> int:
        return sum(c.messages for c in self.walk_commands() if isinstance(c, commands.Command))

    @property
    def commands(self) -> int:
        return len(tuple(self.walk_commands()))

    def __repr__(self) -> str:
        return f"<Cog name={self.qualified_name!r}>"
