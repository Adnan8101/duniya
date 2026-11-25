import discord
from discord.ext import commands
import asyncio
from ._base import AntiNukeBase

class AntiMemberUpdate(AntiNukeBase):
    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        guild = before.guild
        if await self.is_blacklisted_guild(guild.id) or not await self.is_antinuke_enabled(guild.id):
            return
        new_roles = [role for role in after.roles if role not in before.roles]
        if not new_roles:
            return
        dangerous_perms = (
            "ban_members", "kick_members", "administrator", "manage_channels",
            "manage_guild", "manage_roles", "mention_everyone", "manage_webhooks",
        )
        if not any(any(getattr(role.permissions, p, False) for p in dangerous_perms) for role in new_roles):
            return
        if not self.can_fetch_audit(guild.id, "member_role_update", max_requests=5, interval=10, cooldown_duration=300):
            return
        entry = await self.fetch_audit_logs(guild, discord.AuditLogAction.member_role_update, target_id=after.id)
        if not entry or not entry.user:
            return
        if not guild.me or guild.me.top_role.position <= entry.user.top_role.position:
            return
        if entry.user.id in (guild.owner_id, self.bot.user.id):
            return
        if await self.is_whitelisted(guild.id, entry.user.id, "memup"):
            return
        try:
            await after.edit(roles=[r for r in after.roles if r not in new_roles], reason="Member Role Update | Unwhitelisted User")
        except Exception:
            pass
        await self.ban_executor(guild, entry.user, "Member Role Update with Dangerous Permissions | Unwhitelisted User")
