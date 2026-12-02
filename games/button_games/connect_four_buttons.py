from __future__ import annotations

from typing import Optional

import discord
from discord .ext import commands

from ..connect_four import ConnectFour ,BLANK
from ..utils import *
from core.v2 import V2

class ConnectFourButton (discord .ui .Button ["ConnectFourView"]):
    def __init__ (self ,number :int ,style :discord .ButtonStyle )->None :
        self .number =number

        super ().__init__ (
        label =str (self .number ),
        style =style ,
        )

    async def callback (self ,interaction :discord .Interaction )->None :
        game =self .view .game

        if interaction .user not in (game .red_player ,game .blue_player ):
            return await interaction .response .send_message (
            view=V2.simple("You are not part of this game!"),ephemeral =True
            )

        if interaction .user !=game .turn :
            return await interaction .response .send_message (
            view=V2.simple("It is not your turn yet!"),ephemeral =True
            )

        if game .board [0 ][self .number -1 ]!=BLANK :
            return await interaction .response .send_message (
            view=V2.simple("Selected column is full!"),ephemeral =True
            )

        game .place_move (self .number -1 ,interaction .user )

        status =game .is_game_over ()

        embed =game .make_embed (status =status )

        if status :
            self .view .disable_all ()
            self .view .stop ()

        return await interaction.response.edit_message(content=None, view=V2.with_content(V2.from_view(embed, self.view), game.board_string()))

class ConnectFourView (BaseView ):
    game :ConnectFour

    def __init__ (self ,game :BetaConnectFour ,timeout :float )->None :
        super ().__init__ (timeout =timeout )

        self .game =game

        for i in range (1 ,8 ):
            self .add_item (ConnectFourButton (i ,self .game .button_style ))

class BetaConnectFour (ConnectFour ):

    async def start (
    self ,
    ctx :commands .Context [commands .Bot ],
    *,
    timeout :Optional [float ]=None ,
    button_style :discord .ButtonStyle =discord .ButtonStyle .blurple ,
    embed_color :DiscordColor =DEFAULT_COLOR ,
    )->discord .Message :
        self .embed_color =discord .Color .random ()
        self .button_style =button_style

        self .view =ConnectFourView (self ,timeout =timeout )

        embed =self .make_embed (status =False )
        self .message =await ctx.send(view=V2.with_content(V2.from_view(embed, self.view), self.board_string()))

        await self .view .wait ()
        return self .message
