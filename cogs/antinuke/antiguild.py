import discord
from ._base import AntiNukeBase

class AntiGuildUpdate(AntiNukeBase):
    actions = {discord.AuditLogAction.guild_update: ("serverup", "Guild Update")}

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        original = self.original_values(entry, dict(entry.before))
        kwargs = {}
        if original.get("name"):
            kwargs["name"] = original["name"]
        for image in ("icon", "splash", "banner"):
            if image in original:
                try:
                    kwargs[image] = await original[image].read() if original[image] else None
                except discord.HTTPException:
                    pass  # Discord no longer has the old image
        if kwargs:
            await entry.guild.edit(**kwargs, reason=reason)
