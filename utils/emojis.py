"""
Central emoji registry. Every emoji the bot shows comes from here — never hardcode
``<:name:id>`` strings in cogs. Import with ``from utils.emojis import E``.

The bot must be in the server that owns these emojis, otherwise Discord shows
them as plain ``:name:`` text.
"""

import re

__all__ = ("E", "emoji_url")


class E:
    # ---- status ----------------------------------------------------------
    VERIFIED = "<:icons_verified:1473915339111792774>"      # success / done
    ERROR = "<:ghost_loading_error:1423190876422803486>"    # failure / denied
    WARN = "<:ghost_warn:1403327780438933549>"              # warning / danger
    INFO = "<:ghost_info:1396840648727855177>"
    ENABLED = "<:toggle_on:1575558469593989250>"            # toggle on: enabled / permission allowed
    DISABLED = "<:ToggleOff:1575558460085370994>"           # toggle off: disabled / permission denied
    LOADING = "<:icons_loading:1473919332521345117>"

    # ---- moderation & security -------------------------------------------
    HAMMER = "<:ghost_hammer:1396840602565607518>"          # moderator / moderation
    ANTINUKE = "<:ghost_antinuke:1396840583225540658>"
    AUTOMOD = "<:ghost_automod:1396840585649721487>"
    BLACKLIST = "<:ghost_blackact:1396840615030951990>"
    IGNORE = "<:ghost_ignore:1396840697864261683>"
    UNLOCK = "<:ghost_unlock:1403328738338537472>"
    DELETE = "<:ghost_delete:1444192441832968203>"
    CLEAR = "<:clear:1473912977064460552>"
    MOVE = "<:move:1473913745951559692>"
    DEAFEN = "<:ghost_HeadphoneDeafean:1396840548702228581>"

    # ---- server & users --------------------------------------------------
    MEMBERS = "<:Members_Icon:1473911410298851505>"
    BOT = "<:icon_bot:1473915347596869643>"
    DIAMOND = "<:ghost_diamond:1403328701612953681>"         # owner / premium
    BOOST = "<:ghost_boost:1444193697699987487>"
    HASHTAG = "<:ghost_hashtag:1403328690934251540>"        # channel
    TAG = "<:ghost_tag:1403328722471485641>"                # mention / tag
    TEXT = "<:ghost_text:1403328688300232816>"              # reason / text
    INPUT = "<:ghost_input:1403327617284706415>"
    CHAT = "<:ghost_chat:1403328941908824135>"
    ANNOUNCEMENT = "<:ghost_announcement:1403328685989429380>"
    GREET = "<:greet:1471405178245615658>"
    WAVE = "<:icons_wave:1473914594845003970>"
    MEET = "<:ghost_meet:1396840693493792909>"              # voice

    # ---- bot info --------------------------------------------------------
    PING = "<:icon_ping:1471800288292896791>"
    PING_BAD = "<:Icon_Bad_Ping:1471800316617031753>"
    UPTIME = "<:icons_uptime:1473914704995946496>"
    CLOCK = "<:ghost_clock:1403328697485885552>"
    SETTINGS = "<:icon_settings:1470700055907274804>"
    CODE = "<:ghost_code:1403327654769328180>"              # commands
    FILES = "<:ghost_files:1396840653702566060>"            # categories / files
    BOOK = "<:Book_Icon:1473914283921375302>"               # help / guide
    HOME = "<:ghost_home:1396840606357131335>"
    EXTRA = "<:ghost_extra:1396840683670605994>"
    ADD = "<:iconAdd:1473910310791282781>"
    ADD_REACT = "<:LM_Icons_AddReact:1473910328084529197>"

    # ---- tickets ---------------------------------------------------------
    TICKET = "<:ghost_ticket:1396840608651546799>"
    CLAIM = "<:ghost_claim:1403328695736733748>"

    # ---- fun / giveaways -------------------------------------------------
    WINNER = "<:ghost_winner:1401886621011283998>"
    STAR = "<:ghost_star:1416388589075300422>"
    LIKES = "<:ghost_likes:1403327809908375674>"

    # ---- music -----------------------------------------------------------
    PLAY = "<:icons_play:1455841785615093833>"
    RESUME = "<:icons_resume:1471046391139668202>"
    STOP = "<:icon_stop:1470720141775077492>"
    STOPPED = "<:icon_Stopped:1471029007419183229>"
    AUTOPLAY = "<:ghost_autoplay:1471040428118900890>"
    LYRICS = "<:lyrics22:1471049619839516755>"
    YOUTUBE = "<:icons_youtube:1482252375052910702>"
    FORWARD = "<:forward_play:1455839022848151813>"

    # ---- available, not used anywhere yet -----------------------------------
    ANTI = "<:ghost_anti:1396840680705364119>"
    DESK = "<:ghost_desk:1396840550908559494>"              # support desk
    LIVE = "<:icons_live:1471030913860239370>"              # live stream

    # ---- navigation & text symbols (no custom set for these) -------------
    FIRST = "⏮️"
    PREV = "◀️"
    NEXT = "▶️"
    LAST = "⏭️"
    BULLET = "•"


def emoji_url(emoji: str) -> str:
    """Image URL for a custom emoji from the registry, e.g. for thumbnails and author icons."""
    match = re.fullmatch(r"<(a?):\w+:(\d+)>", emoji)
    if not match:
        raise ValueError(f"Not a custom emoji: {emoji!r}")
    return f"https://cdn.discordapp.com/emojis/{match.group(2)}.{'gif' if match.group(1) else 'png'}"
