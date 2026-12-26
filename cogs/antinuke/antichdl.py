import discord
from discord.ext import commands
from ._base import AntiNukeBase, recall, remember

class AntiChannelDelete(AntiNukeBase):
    actions = {discord.AuditLogAction.channel_delete: ("chdl", "Channel Delete")}

    def __init__(self, bot):
        super().__init__(bot)
        self._deleted = {}      # channel id -> the deleted channel
        self._parents = {}      # channel id -> id of the category it was in
        self._restored = {}     # old channel id -> the channel that replaced it

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        remember(self._deleted, channel.id, channel)
        if channel.category_id:
            remember(self._parents, channel.id, channel.category_id)
        await self.warn_missing_access(channel.guild)

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
        # Deleting a category moves its channels out of it.
        if before.category_id and not after.category_id:
            remember(self._parents, after.id, before.category_id)

    async def recover(self, entry: discord.AuditLogEntry, reason: str) -> None:
        guild = entry.guild
        if self.is_attacker_item(entry.target.id):
            return
        channel = await self.wait_for(lambda: recall(self._deleted, entry.target.id))
        if channel is None:
            return
        parent_id = recall(self._parents, channel.id)

        # Discord rejects a new channel that refers to a category or role that is gone.
        if channel.category_id and not guild.get_channel(channel.category_id):
            channel.category_id = None
        channel._overwrites = [o for o in channel._overwrites if o.is_member() or guild.get_role(o.id)]
        new_channel = await channel.clone(reason=reason)
        remember(self._restored, channel.id, new_channel)

        if isinstance(channel, discord.CategoryChannel):
            for child_id in [k for k in self._parents if recall(self._parents, k) == channel.id]:
                child = recall(self._restored, child_id) or guild.get_channel(child_id)
                if child:
                    await child.edit(category=new_channel, reason=reason)
        elif parent_id and new_channel.category_id is None:
            category = recall(self._restored, parent_id)
            if category:
                await new_channel.edit(category=category, reason=reason)
        await new_channel.edit(position=channel.position)
