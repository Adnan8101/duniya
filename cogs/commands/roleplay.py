import discord
from discord .ext import commands
from discord import app_commands
from discord import ui
import aiohttp
import os
import random
from types import SimpleNamespace
from core import Context
from core.v2 import V2
from utils.emojis import E
from core .Cog import Cog
from core .bot import Bot
from utils .Tools import *

class Roleplay (Cog ,name ="roleplay"):
    def __init__ (self ,client :Bot ):
        self .client =client

    def help_custom (self ):
        emoji ='🎭'
        label ="Roleplay"
        description ="Interactive roleplay commands"
        return emoji ,label ,description

    # nekos.best has no endpoint with these names; use its closest one.
    GIF_ALIASES ={"eat":"nom","drink":"sip"}
    GIF_TIMEOUT =aiohttp .ClientTimeout (total =8 )

    # (with a target, without one)
    ACTION_VERBS ={
    "tickle":("tickles","tickles the air"),"poke":("pokes","pokes the air"),"wave":("waves at","waves"),
    "dance":("dances with","dances"),"cry":("cries with","cries"),"laugh":("laughs at","laughs"),
    "smile":("smiles at","smiles"),"blush":("blushes at","blushes"),"wink":("winks at","winks"),
    "thumbsup":("gives a thumbs up to","gives a thumbs up"),"clap":("claps for","claps"),
    "bow":("bows to","bows"),"salute":("salutes","salutes"),"facepalm":("facepalms at","facepalms"),
    "shrug":("shrugs at","shrugs"),"sleep":("sleeps next to","sleeps"),"eat":("eats with","eats"),
    "drink":("drinks with","drinks"),"run":("runs with","runs")
    }

    async def cog_check (self ,ctx ):
        return await blacklist_check ().predicate (ctx )and await ignore_check ().predicate (ctx )

    async def interaction_check (self ,interaction :discord .Interaction )->bool :
        # Same rules for /roleplay: the prefix command with the same name decides.
        ctx =SimpleNamespace (author =interaction .user ,guild =interaction .guild ,channel =interaction .channel ,
        bot =self .client ,command =self .client .get_command (interaction .command .name ))
        if await self .cog_check (ctx ):
            return True
        await interaction .response .send_message (view=V2.simple("You can't use this command here."),ephemeral =True )
        return False

    def describe_action (self ,user ,action ,target ):
        with_target ,alone =self .ACTION_VERBS .get (action ,(f"{action}s",f"{action}s"))
        return f"{user.display_name} {with_target} {target.display_name}!"if target else f"{user.display_name} {alone}!"

    async def get_roleplay_gif (self ,action ):
        """A GIF url, or None when no image service answers."""
        try :
            async with aiohttp .ClientSession (timeout =self .GIF_TIMEOUT )as session :
                url =f"https://nekos.best/api/v2/{self.GIF_ALIASES.get(action, action)}"
                async with session .get (url )as response :
                    if response .status ==200 :
                        data =await response .json ()
                        if data .get ("results")and len (data ["results"])>0 :
                            return data ["results"][0 ].get ("url")
        except Exception as e :
            print (f"Nekos.best API error: {e}")

        tenor_key =os .getenv ("TENOR_API_KEY","")
        if not tenor_key :
            return None
        try :
            async with aiohttp .ClientSession (timeout =self .GIF_TIMEOUT )as session :
                url ="https://tenor.googleapis.com/v2/search"
                params ={
                "q":f"anime {action}",
                "key":tenor_key ,
                "limit":25 ,
                "contentfilter":"medium",
                "media_filter":"gif"
                }

                async with session .get (url ,params =params )as response :
                    if response .status ==200 :
                        data =await response .json ()
                        all_gifs =[result .get ("media_formats",{}).get ("gif",{}).get ("url")
                        for result in data .get ("results")or []
                        if result .get ("media_formats",{}).get ("gif",{}).get ("url")]

                        if all_gifs :
                            return random .choice (all_gifs )

        except Exception as e :
            print (f"Tenor API error: {type(e).__name__}")
        return None

    async def create_action_embed (self ,ctx ,action ,target =None ):
        if target and target .id ==ctx .author .id :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)

            container.add_item(ui.TextDisplay(f"# {E.WARN} Invalid Action"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay("You can't perform this action on yourself! Try targeting someone else."))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay(f"**Requested by:** {ctx.author.mention}"))

            view.add_item(container)
            return await ctx .reply (view=view ,mention_author =False )

        gif_url =await self .get_roleplay_gif (action )

        action_emojis ={
        "hug":"🤗","kiss":"💋","cuddle":"🫂","pat":"👋","slap":"✋",
        "tickle":"🤭","poke":"👉","wave":"👋","dance":"💃","cry":"😢",
        "laugh":"😂","smile":"😊","blush":"😊","wink":"😉","thumbsup":"👍",
        "clap":"👏","bow":"🙇","salute":"🫡","facepalm":"🤦","shrug":"🤷",
        "sleep":"😴","eat":"🍽️","drink":"🥤","run":"🏃"
        }

        emoji =action_emojis .get (action ,"✨")

        action_colors ={
        "hug":0xff9ff3 ,"kiss":0xff69b4 ,"cuddle":0xffa07a ,"pat":0x98fb98 ,
        "slap":0xff6347 ,"tickle":0xffd700 ,"poke":0x87ceeb ,"wave":0x90ee90 ,
        "dance":0xda70d6 ,"cry":0x4169e1 ,"laugh":0xffd700 ,"smile":0xffb6c1 ,
        "blush":0xffb6c1 ,"wink":0xdda0dd ,"thumbsup":0x32cd32 ,"clap":0xffa500 ,
        "bow":0xd2691e ,"salute":0x4682b4 ,"facepalm":0xf0e68c ,"shrug":0xc0c0c0 ,
        "sleep":0x9370db ,"eat":0xff8c00 ,"drink":0x20b2aa ,"run":0xff4500
        }

        color =action_colors .get (action ,0x7289da )

        action_descriptions ={
        "hug":[
        f"{ctx.author.display_name} hugs {target.display_name if target else 'everyone'}! 🤗",
        f"{ctx.author.display_name} gives {target.display_name if target else 'everyone'} a warm hug~",
        f"{ctx.author.display_name} wraps {target.display_name if target else 'everyone'} in a loving embrace!"
        ],
        "kiss":[
        f"{ctx.author.display_name} kisses {target.display_name if target else 'the air'}'s lips~"if target else f"{ctx.author.display_name} kisses the air",
        f"{ctx.author.display_name} kissed {target.display_name if target else 'someone'}! Cute!",
        f"{ctx.author.display_name} gives {target.display_name if target else 'everyone'} a sweet kiss 💋"
        ],
        "cuddle":[
        f"{ctx.author.display_name} cuddles {target.display_name if target else 'a pillow'} warmly~",
        f"{ctx.author.display_name} snuggles up to {target.display_name if target else 'someone'}!",
        f"{ctx.author.display_name} gives {target.display_name if target else 'everyone'} cozy cuddles!"
        ],
        "pat":[
        f"{ctx.author.display_name} pats {target.display_name if target else 'someone'} gently",
        f"{ctx.author.display_name} gives {target.display_name if target else 'someone'} headpats~",
        f"{ctx.author.display_name} softly pats {target.display_name if target else 'someone'}"
        ],
        "slap":[
        f"{ctx.author.display_name} slaps {target.display_name if target else 'the air'} playfully!",
        f"{ctx.author.display_name} gives {target.display_name if target else 'someone'} a light slap",
        f"{ctx.author.display_name} playfully slaps {target.display_name if target else 'around'}!"
        ]
        }

        descriptions =action_descriptions .get (action ,[self .describe_action (ctx .author ,action ,target )])
        author_text =random .choice (descriptions )

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"**{emoji} {author_text}**"))
        if gif_url:
            gallery = ui.MediaGallery()
            gallery.add_item(media=gif_url)
            container.add_item(gallery)

        view.add_item(container)
        await ctx .reply (view=view ,mention_author =False )

    async def create_action_embed_interaction (self ,interaction :discord .Interaction ,action ,target =None ):
        if target and target .id ==interaction .user .id :
            view = ui.LayoutView()
            container = ui.Container(accent_color=None)

            container.add_item(ui.TextDisplay(f"# {E.WARN} Invalid Action"))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay("You can't perform this action on yourself! Try targeting someone else."))
            container.add_item(ui.Separator())
            container.add_item(ui.TextDisplay(f"**Requested by:** {interaction.user.mention}"))

            view.add_item(container)
            return await interaction .response .send_message (view=view )

        # Fetching the GIF can take longer than the 3 seconds Discord allows.
        await interaction .response .defer ()
        gif_url =await self .get_roleplay_gif (action )

        action_emojis ={
        "hug":"🤗","kiss":"💋","cuddle":"🫂","pat":"👋","slap":"✋",
        "tickle":"🤭","poke":"👉","wave":"👋","dance":"💃","cry":"😢",
        "laugh":"😂","smile":"😊","blush":"😊","wink":"😉","thumbsup":"👍",
        "clap":"👏","bow":"🙇","salute":"🫡","facepalm":"🤦","shrug":"🤷",
        "sleep":"😴","eat":"🍽️","drink":"🥤","run":"🏃"
        }

        emoji =action_emojis .get (action ,"✨")

        action_colors ={
        "hug":0xff9ff3 ,"kiss":0xff69b4 ,"cuddle":0xffa07a ,"pat":0x98fb98 ,
        "slap":0xff6347 ,"tickle":0xffd700 ,"poke":0x87ceeb ,"wave":0x90ee90 ,
        "dance":0xda70d6 ,"cry":0x4169e1 ,"laugh":0xffd700 ,"smile":0xffb6c1 ,
        "blush":0xffb6c1 ,"wink":0xdda0dd ,"thumbsup":0x32cd32 ,"clap":0xffa500 ,
        "bow":0xd2691e ,"salute":0x4682b4 ,"facepalm":0xf0e68c ,"shrug":0xc0c0c0 ,
        "sleep":0x9370db ,"eat":0xff8c00 ,"drink":0x20b2aa ,"run":0xff4500
        }

        color =action_colors .get (action ,0x7289da )

        action_descriptions ={
        "hug":[
        f"{interaction.user.display_name} hugs {target.display_name if target else 'everyone'}! 🤗",
        f"{interaction.user.display_name} gives {target.display_name if target else 'everyone'} a warm hug~",
        f"{interaction.user.display_name} wraps {target.display_name if target else 'everyone'} in a loving embrace!"
        ],
        "kiss":[
        f"{interaction.user.display_name} kisses {target.display_name if target else 'the air'}'s lips~"if target else f"{interaction.user.display_name} kisses the air",
        f"{interaction.user.display_name} kissed {target.display_name if target else 'someone'}! Cute!",
        f"{interaction.user.display_name} gives {target.display_name if target else 'everyone'} a sweet kiss 💋"
        ],
        "cuddle":[
        f"{interaction.user.display_name} cuddles {target.display_name if target else 'a pillow'} warmly~",
        f"{interaction.user.display_name} snuggles up to {target.display_name if target else 'someone'}!",
        f"{interaction.user.display_name} gives {target.display_name if target else 'everyone'} cozy cuddles!"
        ],
        "pat":[
        f"{interaction.user.display_name} pats {target.display_name if target else 'someone'} gently",
        f"{interaction.user.display_name} gives {target.display_name if target else 'someone'} headpats~",
        f"{interaction.user.display_name} softly pats {target.display_name if target else 'someone'}"
        ],
        "slap":[
        f"{interaction.user.display_name} slaps {target.display_name if target else 'the air'} playfully!",
        f"{interaction.user.display_name} gives {target.display_name if target else 'someone'} a light slap",
        f"{interaction.user.display_name} playfully slaps {target.display_name if target else 'around'}!"
        ]
        }

        descriptions =action_descriptions .get (action ,[self .describe_action (interaction .user ,action ,target )])
        author_text =random .choice (descriptions )

        view = ui.LayoutView()
        container = ui.Container(accent_color=None)

        container.add_item(ui.TextDisplay(f"**{emoji} {author_text}**"))
        if gif_url:
            gallery = ui.MediaGallery()
            gallery.add_item(media=gif_url)
            container.add_item(gallery)

        view.add_item(container)
        await interaction .followup .send (view=view )

    @commands .command (name="hug")
    async def hug (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"hug",target )

    @commands .command (name="kiss")
    async def kiss (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"kiss",target )

    @commands .command (name="cuddle")
    async def cuddle (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"cuddle",target )

    @commands .command (name="pat")
    async def pat (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"pat",target )

    @commands .command (name="slap")
    async def slap (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"slap",target )

    @commands .command (name="tickle")
    async def tickle (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"tickle",target )

    @commands .command (name="poke")
    async def poke (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"poke",target )

    @commands .command (name="wave")
    async def wave (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"wave",target )

    @commands .command (name="dance")
    async def dance (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"dance")

    @commands .command (name="cry")
    async def cry (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"cry")

    @commands .command (name="laugh")
    async def laugh (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"laugh")

    @commands .command (name="smile")
    async def smile (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"smile")

    @commands .command (name="blush")
    async def blush (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"blush")

    @commands .command (name="wink")
    async def wink (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"wink",target )

    @commands .command (name="thumbsup")
    async def thumbsup (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"thumbsup")

    @commands .command (name="clap")
    async def clap (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"clap")

    @commands .command (name="bow")
    async def bow (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"bow",target )

    @commands .command (name="salute")
    async def salute (self ,ctx :Context ,target :discord .Member =None ):
        await self .create_action_embed (ctx ,"salute",target )

    @commands .command (name="facepalm")
    async def facepalm (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"facepalm")

    @commands .command (name="shrug")
    async def shrug (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"shrug")

    @commands .command (name="sleep")
    async def sleep (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"sleep")

    @commands .command (name="eat")
    async def eat (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"eat")

    @commands .command (name="drink")
    async def drink (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"drink")

    @commands .command (name="run")
    async def run_command (self ,ctx :Context ):
        await self .create_action_embed (ctx ,"run")

    roleplay_group = app_commands .Group (name="roleplay",description="Interactive roleplay slash commands")

    @roleplay_group .command (name="hug")
    async def roleplay_hug (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"hug",target )

    @roleplay_group .command (name="kiss")
    async def roleplay_kiss (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"kiss",target )

    @roleplay_group .command (name="cuddle")
    async def roleplay_cuddle (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"cuddle",target )

    @roleplay_group .command (name="pat")
    async def roleplay_pat (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"pat",target )

    @roleplay_group .command (name="slap")
    async def roleplay_slap (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"slap",target )

    @roleplay_group .command (name="tickle")
    async def roleplay_tickle (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"tickle",target )

    @roleplay_group .command (name="poke")
    async def roleplay_poke (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"poke",target )

    @roleplay_group .command (name="wave")
    async def roleplay_wave (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"wave",target )

    @roleplay_group .command (name="dance")
    async def roleplay_dance (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"dance")

    @roleplay_group .command (name="cry")
    async def roleplay_cry (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"cry")

    @roleplay_group .command (name="laugh")
    async def roleplay_laugh (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"laugh")

    @roleplay_group .command (name="smile")
    async def roleplay_smile (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"smile")

    @roleplay_group .command (name="blush")
    async def roleplay_blush (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"blush")

    @roleplay_group .command (name="wink")
    async def roleplay_wink (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"wink",target )

    @roleplay_group .command (name="thumbsup")
    async def roleplay_thumbsup (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"thumbsup")

    @roleplay_group .command (name="clap")
    async def roleplay_clap (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"clap")

    @roleplay_group .command (name="bow")
    async def roleplay_bow (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"bow",target )

    @roleplay_group .command (name="salute")
    async def roleplay_salute (self ,interaction :discord .Interaction ,target :discord .Member =None ):
        await self .create_action_embed_interaction (interaction ,"salute",target )

    @roleplay_group .command (name="facepalm")
    async def roleplay_facepalm (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"facepalm")

    @roleplay_group .command (name="shrug")
    async def roleplay_shrug (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"shrug")

    @roleplay_group .command (name="sleep")
    async def roleplay_sleep (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"sleep")

    @roleplay_group .command (name="eat")
    async def roleplay_eat (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"eat")

    @roleplay_group .command (name="drink")
    async def roleplay_drink (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"drink")

    @roleplay_group .command (name="run")
    async def roleplay_run (self ,interaction :discord .Interaction ):
        await self .create_action_embed_interaction (interaction ,"run")

async def setup (client :Bot ):
    cog =Roleplay (client )
    await client .add_cog (cog )
    client .tree .add_command (cog .roleplay_group )
