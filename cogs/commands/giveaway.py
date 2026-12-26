import discord
from discord.ext import commands
from discord import ui, app_commands
import datetime
import random
import asyncio
import aiosqlite
from core import Context
from core.Cog import Cog
from utils.logger import logger
from utils.emojis import E
from utils.Tools import blacklist_check, ignore_check
from core.v2 import V2

_not_blacklisted = blacklist_check().predicate
_not_ignored = ignore_check().predicate

DB_PATH = 'db/giveaways.db'
MAX_WINNERS = 100
MAX_PRIZE_LENGTH = 1000
MAX_DURATION = 5 * 365 * 86400

async def giveaway_button_callback(interaction: discord.Interaction, giveaway_id: int):
    now = int(datetime.datetime.now().timestamp())
    async with aiosqlite.connect(DB_PATH) as db:
        # One statement checks and enters, so a double click or a giveaway ending
        # at the same moment cannot slip through.
        cursor = await db.execute(
            "INSERT OR IGNORE INTO giveaway_entries (giveaway_id, user_id) "
            "SELECT id, ? FROM giveaways WHERE id = ? AND ended = 0 AND end_time > ?",
            (interaction.user.id, giveaway_id, now)
        )
        entered = cursor.rowcount == 1
        await db.commit()

        cursor = await db.execute("SELECT ended, end_time FROM giveaways WHERE id = ?", (giveaway_id,))
        giveaway = await cursor.fetchone()
        cursor = await db.execute(
            "SELECT COUNT(*) FROM giveaway_entries WHERE giveaway_id = ?",
            (giveaway_id,)
        )
        count = (await cursor.fetchone())[0]

    if entered:
        text = f"{E.VERIFIED} Entry Confirmed!\n\nYou've successfully entered the giveaway!\n\n**Total Entries:** {count}"
    elif giveaway and not giveaway[0] and giveaway[1] > now:
        text = f"{E.ERROR} Already Entered\n\nYou've already entered this giveaway!"
    else:
        text = f"{E.ERROR} Giveaway Ended\n\nThis giveaway is no longer accepting entries!"
    await interaction.response.send_message(view=V2.simple(text), ephemeral=True)

class GiveawayEnterButton(ui.DynamicItem[ui.Button], template=r'giveaway_(?P<id>[0-9]+)'):
    """Enter button. Matched by custom_id, so it works on old messages and after a restart."""

    def __init__(self, giveaway_id: int):
        self.giveaway_id = giveaway_id
        super().__init__(ui.Button(
            label="Enter Giveaway",
            style=discord.ButtonStyle.primary,
            custom_id=f"giveaway_{giveaway_id}"
        ))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match['id']))

    async def callback(self, interaction: discord.Interaction):
        try:
            await giveaway_button_callback(interaction, self.giveaway_id)
        except Exception as e:
            logger.error("GIVEAWAY", f"Error entering giveaway {self.giveaway_id}: {e}")
            if not interaction.response.is_done():
                await interaction.response.send_message(
                    view=V2.simple(f"{E.ERROR} Something went wrong. Please try again."), ephemeral=True
                )

class Giveaway(Cog):
    def __init__(self, bot):
        self.bot = bot
        self.giveaway_task = None

    async def cog_load(self):
        await self.setup_database()
        self.bot.add_dynamic_items(GiveawayEnterButton)
        self.giveaway_task = asyncio.create_task(self.check_giveaways())

    async def cog_unload(self):
        if self.giveaway_task:
            self.giveaway_task.cancel()
        self.bot.remove_dynamic_items(GiveawayEnterButton)

    async def cog_check(self, ctx):
        return await _not_blacklisted(ctx) and await _not_ignored(ctx)

    async def setup_database(self):
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS giveaways (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    guild_id INTEGER,
                    channel_id INTEGER,
                    message_id INTEGER,
                    host_id INTEGER,
                    prize TEXT,
                    winners INTEGER,
                    end_time INTEGER,
                    ended INTEGER DEFAULT 0
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS giveaway_entries (
                    giveaway_id INTEGER,
                    user_id INTEGER,
                    FOREIGN KEY(giveaway_id) REFERENCES giveaways(id)
                )
            """)
            await db.execute("""
                CREATE TABLE IF NOT EXISTS giveaway_winners (
                    giveaway_id INTEGER,
                    user_id INTEGER,
                    PRIMARY KEY (giveaway_id, user_id)
                )
            """)
            await db.commit()

            cursor = await db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'giveaway_entries_unique'"
            )
            if not await cursor.fetchone():
                # The index cannot be built while the same entry is stored twice.
                await db.execute("BEGIN IMMEDIATE")
                await db.execute(
                    "DELETE FROM giveaway_entries WHERE rowid NOT IN "
                    "(SELECT MIN(rowid) FROM giveaway_entries GROUP BY giveaway_id, user_id)"
                )
                await db.execute(
                    "CREATE UNIQUE INDEX giveaway_entries_unique ON giveaway_entries (giveaway_id, user_id)"
                )
                await db.commit()

    async def check_giveaways(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            try:
                now = int(datetime.datetime.now().timestamp())
                async with aiosqlite.connect(DB_PATH) as db:
                    cursor = await db.execute(
                        "SELECT * FROM giveaways WHERE ended = 0 AND end_time <= ?",
                        (now,)
                    )
                    giveaways = await cursor.fetchall()

                for giveaway in giveaways:
                    guild = self.bot.get_guild(giveaway[1])
                    # The server may only be unavailable for a moment: keep trying for a week.
                    if (guild is None or guild.unavailable) and giveaway[7] > now - 7 * 86400:
                        continue
                    await self.end_giveaway_internal(giveaway)
            except Exception as e:
                logger.error("GIVEAWAY", f"Error checking giveaways: {e}")

            await asyncio.sleep(10)

    async def pick_winners(self, guild, giveaway_id: int, count: int):
        """Draw entrants who are still in the server and have not won this giveaway yet."""
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT DISTINCT user_id FROM giveaway_entries WHERE giveaway_id = ? AND user_id NOT IN "
                "(SELECT user_id FROM giveaway_winners WHERE giveaway_id = ?)",
                (giveaway_id, giveaway_id)
            )
            entrants = [row[0] for row in await cursor.fetchall()]

            random.shuffle(entrants)
            winners = []
            for user_id in entrants:
                if len(winners) >= count:
                    break
                member = guild.get_member(user_id)
                if member is None:
                    try:
                        member = await guild.fetch_member(user_id)
                    except discord.HTTPException:
                        continue
                if not member.bot:
                    winners.append(member)

            await db.executemany(
                "INSERT OR IGNORE INTO giveaway_winners (giveaway_id, user_id) VALUES (?, ?)",
                [(giveaway_id, member.id) for member in winners]
            )
            await db.commit()
        return winners

    async def dm_winners(self, winners, prize: str, guild, jump_url):
        for winner in winners:
            try:
                buttons = [ui.Button(
                    label="View Winning Message",
                    style=discord.ButtonStyle.link,
                    url=jump_url
                )] if jump_url else None
                await winner.send(view=V2.simple(
                    f"{E.WINNER} You won **{prize}** in **{guild.name}** {E.LIKES}", buttons=buttons
                ))
            except Exception as e:
                logger.error("GIVEAWAY", f"Failed to DM winner {winner.id}: {e}")

    async def end_giveaway_internal(self, giveaway) -> bool:
        """End a giveaway once. Returns False when it had already been ended."""
        giveaway_id, guild_id, channel_id, message_id, host_id, prize, winner_count = giveaway[:7]

        # Claim it first: gend and the background loop may arrive together.
        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "UPDATE giveaways SET ended = 1 WHERE id = ? AND ended = 0", (giveaway_id,)
            )
            await db.commit()
            if cursor.rowcount != 1:
                return False

        try:
            guild = self.bot.get_guild(guild_id)
            channel = guild.get_channel_or_thread(channel_id) if guild else None
            if not channel:
                logger.warning("GIVEAWAY", f"Giveaway {giveaway_id} ended, but its channel is gone")
                return True

            winners = await self.pick_winners(guild, giveaway_id, winner_count)
            winner_text = ', '.join(w.mention for w in winners) if winners else "No valid entries"

            giveaway_msg = None
            try:
                giveaway_msg = await channel.fetch_message(message_id)
                await giveaway_msg.edit(view=V2.simple(
                    f"{E.BULLET} **{prize}** {E.BULLET}\n\n"
                    f"{E.BULLET} **Winners:** {winner_text}\n"
                    f"{E.BULLET} **Ended:** <t:{int(datetime.datetime.now().timestamp())}:R>\n"
                    f"{E.BULLET} **Hosted by:** <@{host_id}>\n\n"
                    f"**Giveaway Ended!**"
                ))
            except discord.HTTPException as e:
                logger.warning("GIVEAWAY", f"Could not update giveaway message {message_id}: {e}")

            if not winners:
                return True

            try:
                host = guild.get_member(host_id) or await self.bot.fetch_user(host_id)
                host_link = f"[{host.display_name}](https://discord.com/users/{host_id})"
            except discord.HTTPException:
                host_link = f"<@{host_id}>"

            jump_url = giveaway_msg.jump_url if giveaway_msg else None
            buttons = [ui.Button(
                label="Giveaway Link",
                style=discord.ButtonStyle.link,
                url=jump_url
            )] if jump_url else None
            await channel.send(view=V2.simple(
                f"Congrats! {E.WINNER} {winner_text}, you've won the **{prize}** {E.LIKES}, hosted by {host_link}",
                buttons=buttons
            ))

            await self.dm_winners(winners, prize, guild, jump_url)

        except Exception as e:
            logger.error("GIVEAWAY", f"Error ending giveaway: {e}")
        return True

    async def find_giveaway(self, ctx: Context, message, ended: int):
        """Return (message, giveaway row) for gend/greroll, or None after telling the user why not."""
        if message is None and ctx.message.reference and ctx.message.reference.message_id:
            try:
                message = await ctx.channel.fetch_message(ctx.message.reference.message_id)
            except discord.HTTPException:
                pass

        if message is None:
            await ctx.send(view=V2.simple(f"{E.ERROR} No Message Found\n\nReply to a giveaway message or provide message ID!"))
            return None

        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "SELECT * FROM giveaways WHERE message_id = ? AND guild_id = ? AND ended = ?",
                (message.id, ctx.guild.id, ended)
            )
            giveaway = await cursor.fetchone()

        if not giveaway:
            state = "ended" if ended else "active"
            await ctx.send(view=V2.simple(f"{E.ERROR} Not Found\n\nNo {state} giveaway found for this message!"))
            return None
        return message, giveaway

    def parse_time(self, time_str: str) -> int:
        units = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}
        try:
            unit = time_str[-1].lower()
            value = int(time_str[:-1])
            return value * units.get(unit, 0)
        except:
            return 0

    @commands.hybrid_command(name="gstart", aliases=["giveaway-start"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(
        time="Duration of the giveaway (e.g., 1h, 30m, 1d)",
        winners="Number of winners",
        prize="Prize for the giveaway"
    )
    async def gstart(self, ctx: Context, time: str, winners: int, *, prize: str):
        seconds = self.parse_time(time)
        if not 0 < seconds <= MAX_DURATION:
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"{E.ERROR} Invalid Time\n\nPlease use format: `1s`, `1m`, `1h`, or `1d`"))

            view = ui.LayoutView()
            view.add_item(container)
            return await ctx.reply(view=view)

        if winners < 1:
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"{E.ERROR} Invalid Winners\n\nMust have at least 1 winner!"))

            view = ui.LayoutView()
            view.add_item(container)
            return await ctx.reply(view=view)

        if winners > MAX_WINNERS:
            return await ctx.reply(view=V2.simple(f"{E.ERROR} Invalid Winners\n\nA giveaway can have at most {MAX_WINNERS} winners!"))

        if len(prize) > MAX_PRIZE_LENGTH:
            return await ctx.reply(view=V2.simple(f"{E.ERROR} Invalid Prize\n\nThe prize can be at most {MAX_PRIZE_LENGTH} characters!"))

        end_time = int((datetime.datetime.now() + datetime.timedelta(seconds=seconds)).timestamp())

        async with aiosqlite.connect(DB_PATH) as db:
            cursor = await db.execute(
                "INSERT INTO giveaways (guild_id, channel_id, host_id, prize, winners, end_time) VALUES (?, ?, ?, ?, ?, ?)",
                (ctx.guild.id, ctx.channel.id, ctx.author.id, prize, winners, end_time)
            )
            await db.commit()
            giveaway_id = cursor.lastrowid

        if giveaway_id is None:
            container = ui.Container(accent_color=None)
            container.add_item(ui.TextDisplay(f"{E.ERROR} Error\n\nFailed to create giveaway!"))

            view = ui.LayoutView()
            view.add_item(container)
            return await ctx.reply(view=view)

        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"{E.BULLET} **{prize}** {E.BULLET}"))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(
            f"{E.BULLET} **Winners:** {winners}\n"
            f"{E.BULLET} **Ends:** <t:{end_time}:R>\n"
            f"{E.BULLET} **Hosted by:** {ctx.author.mention}\n"
            f"Click the button below to enter!"
        ))

        button_row = ui.ActionRow(GiveawayEnterButton(giveaway_id))
        container.add_item(button_row)

        layout_view = ui.LayoutView(timeout=None)
        layout_view.add_item(container)

        try:
            msg = await ctx.send(view=layout_view)
        except discord.HTTPException:
            # Never leave a giveaway behind that nobody can see.
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute("DELETE FROM giveaways WHERE id = ?", (giveaway_id,))
                await db.commit()
            raise

        if msg:
            async with aiosqlite.connect(DB_PATH) as db:
                await db.execute(
                    "UPDATE giveaways SET message_id = ? WHERE id = ?",
                    (msg.id, giveaway_id)
                )
                await db.commit()

    @commands.hybrid_command(name="gend", aliases=["giveaway-end"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(message="Message ID or reply to giveaway message")
    async def gend(self, ctx: Context, message: discord.Message | None = None):
        await ctx.defer(ephemeral=True)
        found = await self.find_giveaway(ctx, message, ended=0)
        if not found:
            return

        if not await self.end_giveaway_internal(found[1]):
            await ctx.send(view=V2.simple(f"{E.ERROR} Not Found\n\nNo active giveaway found for this message!"), ephemeral=True)
            return

        await ctx.send(view=V2.simple(f"{E.VERIFIED} Giveaway Ended\n\nThe giveaway has been ended successfully!"), ephemeral=True)

    @commands.hybrid_command(name="greroll", aliases=["giveaway-reroll"])
    @commands.guild_only()
    @commands.has_permissions(manage_guild=True)
    @app_commands.describe(message="Message ID or reply to giveaway message")
    async def greroll(self, ctx: Context, message: discord.Message | None = None):
        await ctx.defer()
        found = await self.find_giveaway(ctx, message, ended=1)
        if not found:
            return
        target_message, giveaway = found

        winners = await self.pick_winners(ctx.guild, giveaway[0], giveaway[6])
        if not winners:
            await ctx.send(view=V2.simple(f"{E.ERROR} No Entries\n\nNo other entries found to reroll!"))
            return

        container = ui.Container(accent_color=None)
        container.add_item(ui.TextDisplay(f"{E.BULLET} **New Winners!** {E.BULLET}"))
        container.add_item(ui.Separator())
        container.add_item(ui.TextDisplay(
            f"**Prize:** {giveaway[5]}\n"
            f"**New Winners:** {', '.join(w.mention for w in winners)}\n\n"
            f"Congratulations! 🎊"
        ))

        view = ui.LayoutView()
        view.add_item(container)
        await ctx.send(view=view)

        await self.dm_winners(winners, giveaway[5], ctx.guild, target_message.jump_url)

async def setup(bot):
    await bot.add_cog(Giveaway(bot))
