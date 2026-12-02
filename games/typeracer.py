from __future__ import annotations

from typing import Optional ,ClassVar ,TypedDict ,Any
from datetime import datetime as dt
from io import BytesIO

import textwrap
import time
import random
import asyncio
import aiohttp
import difflib
import pathlib

from PIL import Image ,ImageDraw ,ImageFont
import discord
from discord .ext import commands

from .utils import *
from core.v2 import V2

class UserData (TypedDict ):
    user :discord .User
    time :float
    wpm :float
    acc :float

class TypeRacer :

    SENTENCE_URL :ClassVar [str ]="https://api.quotable.io/random"
    EMOJI_MAP :ClassVar [dict [int ,str ]]={
    1 :"🥇",
    2 :"🥈",
    3 :"🥉",
    }

    @executor ()
    def _tr_img (self ,text :str ,font :str )->BytesIO :

        text ="\n".join (textwrap .wrap (text ,width =25 ))

        font =ImageFont .truetype (font ,30 )
        dummy_draw =ImageDraw .Draw (Image .new ("RGB",(1 ,1 )))
        bbox =dummy_draw .multiline_textbbox ((0 ,0 ),text ,font =font )
        x ,y =max (1 ,bbox [2 ]-bbox [0 ]),max (1 ,bbox [3 ]-bbox [1 ])

        with Image .new ("RGB",(x +20 ,y +30 ),(0 ,0 ,30 ))as image :
            cursor =ImageDraw .Draw (image )
            cursor .multiline_text ((10 ,10 ),text ,font =font ,fill =(220 ,200 ,220 ))

            buffer =BytesIO ()
            image .save (buffer ,"PNG")
            buffer .seek (0 )
            return buffer

    def format_line (self ,i :int ,data :UserData )->str :
        return f" • {self.EMOJI_MAP[i]} | {data['user'].mention} in {data['time']:.2f}s | **WPM:** {data['wpm']:.2f} | **ACC:** {data['acc']:.2f}%"

    async def wait_for_tr_response (
    self ,
    ctx :commands .Context [commands .Bot ],
    text :str ,
    *,
    timeout :float ,
    min_accuracy :float ,
    )->discord .Message :

        self .embed .description =""

        text =text .lower ().replace ("\n"," ")
        winners =[]
        start =time .perf_counter ()

        while not ctx .bot .is_closed ():

            def check (m :discord .Message )->bool :
                content =m .content .lower ().replace ("\n"," ")
                if (
                m .channel ==ctx .channel
                and not m .author .bot
                and m .author not in map (lambda m :m ["user"],winners )
                ):
                    sim =difflib .SequenceMatcher (None ,content ,text ).ratio ()
                    return sim >=min_accuracy

            try :
                message :discord .Message =await ctx .bot .wait_for (
                "message",timeout =timeout ,check =check
                )
            except asyncio .TimeoutError :
                if winners :
                    break
                else :
                    return await ctx .reply (
                    view=V2.simple("Looks like no one responded"),
                    allowed_mentions =discord .AllowedMentions .none (),
                    )

            end =time .perf_counter ()
            content =message .content .lower ().replace ("\n"," ")
            timeout -=round (end -start )

            winners .append (
            {
            "user":message .author ,
            "time":end -start ,
            "wpm":len (text .split ())/((end -start )/60 ),
            "acc":difflib .SequenceMatcher (None ,content ,text ).ratio ()*100 ,
            }
            )

            self .embed .description +=(
            self .format_line (len (winners ),winners [len (winners )-1 ])+"\n"
            )
            await self.message.edit(content=None, view=V2.embed_to_v2(self.embed))

            await message .add_reaction (self .EMOJI_MAP [len (winners )])

            if len (winners )>=3 :
                break

        desc =[self .format_line (i ,x )for i ,x in enumerate (winners ,1 )]
        embed =discord .Embed (
        title ="Typerace results",color =discord .Color .random (),timestamp =dt .utcnow ()
        )
        embed .add_field (name ="Winners",value ="\n".join (desc ))

        return await ctx.reply(allowed_mentions=discord.AllowedMentions.none(), view=V2.embed_to_v2(embed))

    async def start (
    self ,
    ctx :commands .Context [commands .Bot ],
    *,
    embed_title :str ="Type the following sentence in the chat now!",
    embed_color :DiscordColor =DEFAULT_COLOR ,
    path_to_text_font :Optional [str ]=None ,
    timeout :float =40 ,
    words_mode :bool =False ,
    show_author :bool =True ,
    max_quote_length :Optional [int ]=None ,
    min_accuracy :float =0.9 ,
    )->discord .Message :
        self .embed_color =embed_color
        parent =pathlib .Path (__file__ ).parent

        if not words_mode :
            async with aiohttp .ClientSession ()as session :
                async with session .get (self .SENTENCE_URL )as r :
                    if r .ok :
                        text :dict [str ,Any ]=await r .json ()
                        text =text .get ("content","")
                    else :
                        raise RuntimeError (
                        f"HTTP request raised an error: {r.status}; {r.reason}"
                        )

        else :
            with open (parent /"assets/words.txt","r")as wordsfp :
                words =wordsfp .read ().splitlines ()
                text =" ".join (random .choice (words ).lower ()for _ in range (8 ))

        if max_quote_length is not None :
            if len (text )>max_quote_length :
                text =textwrap .shorten (text ,width =max_quote_length ,placeholder ="")

        if not path_to_text_font :
            path_to_text_font =str (
            parent /"assets/segoe-ui-semilight-411.ttf"
            )

        buffer =await self ._tr_img (text ,path_to_text_font )

        embed =discord .Embed (
        title =embed_title ,color =discord .Color .random (),timestamp =dt .utcnow ()
        )
        embed .set_image (url ="attachment://tr.png")

        if show_author :
            if discord .version_info .major >=2 :
                av =ctx .author .display_avatar .url
            else :
                av =ctx .author .avatar_url
            embed .set_author (name =ctx .author .name ,icon_url =av )

        self .embed =embed
        self .message =await ctx.send(file=discord.File(buffer, 'tr.png'), view=V2.embed_to_v2(embed))

        await self .wait_for_tr_response (
        ctx ,text ,timeout =timeout ,min_accuracy =min_accuracy
        )
        return self .message
