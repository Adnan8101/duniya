from __future__ import annotations

from typing import Optional ,ClassVar ,Literal
import asyncio

import discord
from discord .ext import commands
import chess

from .utils import DiscordColor ,DEFAULT_COLOR
from utils.emojis import E
from core.v2 import V2

class Chess :
    BASE_URL :ClassVar [str ]="http://www.fen-to-image.com/image/64/double/coords/"

    def __init__ (self ,*,white :discord .User ,black :discord .User )->None :
        self .white =white
        self .black =black
        self .turn =self .white

        self .winner :Optional [discord .User ]=None
        self .message :Optional [discord .Message ]=None

        self .board :chess .Board =chess .Board ()

        self .last_move :dict [str ,str ]={}

    def get_color (self )->Literal ["white","black"]:
        return "white"if self .turn ==self .white else "black"

    async def make_view (self )->discord .ui .LayoutView :
        view =discord .ui .LayoutView ()
        container =discord .ui .Container (accent_color =None )

        container .add_item (discord .ui .TextDisplay ("# ♟️ Chess Game"))
        container .add_item (discord .ui .Separator ())

        game_info =f"**Turn:** `{self.turn}`\n**Color:** `{self.get_color()}`\n**Check:** `{self.board.is_check()}`"
        container .add_item (discord .ui .TextDisplay (game_info ))

        container .add_item (discord .ui .Separator ())

        last_move_text =f"**Last Move:**\n```yml\n{self.last_move.get('color', '-')}: {self.last_move.get('move', '-')}\n```"
        container .add_item (discord .ui .TextDisplay (last_move_text ))

        media =discord .ui .MediaGallery ()
        media .add_item (media =f"{self.BASE_URL}{self.board.board_fen()}")
        container .add_item (media )

        view .add_item (container )
        return view

    async def place_move (self ,uci :str )->chess .Board :
        self .last_move ={"color":self .get_color (),"move":f"{uci[:2]} -> {uci[2:]}"}

        self .board .push_uci (uci )
        self .turn =self .white if self .turn ==self .black else self .black
        return self .board

    async def fetch_results (self )->discord .ui .LayoutView :
        results =self .board .result ()
        view =discord .ui .LayoutView ()
        container =discord .ui .Container (accent_color =None )

        container .add_item (discord .ui .TextDisplay ("# ♟️ Chess Game Over"))
        container .add_item (discord .ui .Separator ())

        if self .board .is_checkmate ():
            description =f"Game over\nCheckmate | Score: `{results}`"
        elif self .board .is_stalemate ():
            description =f"Game over\nStalemate | Score: `{results}`"
        elif self .board .is_insufficient_material ():
            description =f"Game over\nInsufficient material left to continue the game | Score: `{results}`"
        elif self .board .is_seventyfive_moves ():
            description =f"Game over\n75-moves rule | Score: `{results}`"
        elif self .board .is_fivefold_repetition ():
            description =f"Game over\nFive-fold repitition. | Score: `{results}`"
        else :
            description =f"Game over\nVariant end condition. | Score: `{results}`"

        container .add_item (discord .ui .TextDisplay (description ))

        media =discord .ui .MediaGallery ()
        media .add_item (media =f"{self.BASE_URL}{self.board.board_fen()}")
        container .add_item (media )

        view .add_item (container )
        return view

    async def start (
    self ,
    ctx :commands .Context [commands .Bot ],
    *,
    timeout :Optional [float ]=None ,
    embed_color :DiscordColor =0x000000 ,
    add_reaction_after_move :bool =False ,
    **kwargs ,
    )->discord .Message :
        self .embed_color =discord .Color .random ()

        view =await self .make_view ()
        self .message =await ctx .send (view =view ,**kwargs )

        while not ctx .bot .is_closed ():

            def check (m :discord .Message )->bool :
                try :
                    if self .board .parse_uci (m .content .lower ()):
                        return m .author ==self .turn and m .channel ==ctx .channel
                    else :
                        return False
                except ValueError :
                    return False

            try :
                message :discord .Message =await ctx .bot .wait_for (
                "message",timeout =timeout ,check =check
                )
            except asyncio .TimeoutError :
                return

            await self .place_move (message .content .lower ())
            view =await self .make_view ()

            if add_reaction_after_move :
                await message .add_reaction (E.VERIFIED)

            if self .board .is_game_over ():
                break

            await self .message .edit (view =view )

        view =await self .fetch_results ()
        await self .message .edit (view =view )
        await ctx .send (view=V2.simple("~ Game Over ~"))

        return self .message
