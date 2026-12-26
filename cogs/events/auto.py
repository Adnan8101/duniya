import discord
from discord .utils import *
from core import Bot ,Cog
from utils .Tools import getConfig
from discord .ext import commands
from discord import ui
from utils.emojis import E

class Autorole (Cog ):
    def __init__ (self ,bot :Bot ):
        self .bot =bot

    @commands .Cog .listener (name ="on_guild_join")
    async def send_msg_to_adder (self ,guild :discord .Guild ):
        data =await getConfig (guild .id )
        prefix =data .get ("prefix","!")

        try:
            async for entry in guild .audit_logs (limit =10 ,action =discord .AuditLogAction .bot_add ):
                # Other bots may have been added recently too: only thank whoever added this one.
                if getattr (entry .target ,"id",None )==self .bot .user .id :
                    view = ui.LayoutView()
                    container = ui.Container(accent_color=None)

                    container.add_item(ui.TextDisplay(f"{E.WAVE} **Thanks for adding {self.bot.user.name}!**"))
                    container.add_item(ui.Separator())

                    content_text = (
                        f"{E.BULLET} My default prefix is `{prefix}`\n"
                        f"{E.BULLET} Use `{prefix}help` to see a list of commands\n"
                        f"{E.BULLET} For detailed guides, FAQ, and information, check out our help command!"
                    )

                    bot_avatar_url = self.bot.user.avatar.url if self.bot.user.avatar else self.bot.user.default_avatar.url

                    container.add_item(
                        ui.Section(
                            ui.TextDisplay(content_text),
                            accessory=ui.Thumbnail(bot_avatar_url)
                        )
                    )

                    view.add_item(container)

                    try :
                        await entry .user .send (view=view)
                    except Exception as e :
                        print (f"Failed to send welcome message: {e}")
                    break
        except discord.Forbidden:
            print(f"Missing permissions to view audit logs in {guild.name}")
        except Exception as e:
            print(f"Error in on_guild_join: {e}")
