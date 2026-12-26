import discord
from ._base import AntiNukeBase

class AntiKick(AntiNukeBase):
    actions = {discord.AuditLogAction.kick: ("kick", "Member Kick")}
