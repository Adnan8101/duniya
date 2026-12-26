import discord
from ._base import AntiNukeBase

class AntiIntegration(AntiNukeBase):
    actions = {discord.AuditLogAction.integration_create: ("mngweb", "Integration Create")}

    def column_for(self, entry: discord.AuditLogEntry) -> str:
        # Adding a bot also creates an integration; that is covered by the Bot Add permission.
        if getattr(entry.after, "type", None) == "discord":
            return "botadd"
        return super().column_for(entry)
