import discord
from ._base import AntiNukeBase

A = discord.AuditLogAction
EDITABLE = ("name", "topic", "nsfw", "slowmode_delay", "type", "bitrate", "user_limit", "rtc_region", "video_quality_mode")
# What an unset old value means. The others in EDITABLE are left alone when unset.
UNSET = {"topic": None, "nsfw": False, "slowmode_delay": 0, "user_limit": 0, "rtc_region": None}

class AntiChannelUpdate(AntiNukeBase):
    # Permission overwrites are logged as their own actions, not as a channel update.
    actions = {
        A.channel_update: ("chup", "Channel Update"),
        A.overwrite_create: ("chup", "Channel Update"),
        A.overwrite_update: ("chup", "Channel Update"),
        A.overwrite_delete: ("chup", "Channel Update"),
    }

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        channel = entry.guild.get_channel(entry.target.id)
        if channel is None:
            return
        if entry.action is not A.channel_update:
            return await self.revert_overwrite(entry, channel, reason)
        original = self.original_values(entry, dict(entry.before))
        kwargs = {}
        for name in EDITABLE:
            if name in original and (original[name] is not None or name in UNSET):
                kwargs[name] = UNSET[name] if original[name] is None else original[name]
        if kwargs:
            await channel.edit(**kwargs, reason=reason)

    async def revert_overwrite(self, entry: discord.AuditLogEntry, channel: discord.abc.GuildChannel, reason: str) -> None:
        target = entry.extra
        if not isinstance(target, (discord.Role, discord.Member, discord.User)):
            return  # that role or member no longer exists
        values = {k: v for k, v in entry.before if k in ("allow", "deny") and v is not None}
        original = self.original_values(entry, {**values, "existed": entry.action is not A.overwrite_create}, target.id)
        overwrite = None
        if original["existed"]:
            if entry.action is A.overwrite_update:
                allow, deny = channel.overwrites_for(target).pair()  # only the changed half is in the entry
            else:
                allow, deny = discord.Permissions.none(), discord.Permissions.none()
            overwrite = discord.PermissionOverwrite.from_pair(original.get("allow", allow), original.get("deny", deny))
        await channel.set_permissions(target, overwrite=overwrite, reason=reason)
