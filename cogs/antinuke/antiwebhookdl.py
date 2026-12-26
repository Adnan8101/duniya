import discord
from ._base import AntiNukeBase

class AntiWebhookDelete(AntiNukeBase):
    actions = {discord.AuditLogAction.webhook_delete: ("mngweb", "Webhook Delete")}
