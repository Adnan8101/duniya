import discord
from ._base import AntiNukeBase

class AntiPrune(AntiNukeBase):
    actions = {discord.AuditLogAction.member_prune: ("prune", "Member Prune")}
