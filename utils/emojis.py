"""
Central emoji registry. Every emoji the bot shows comes from here — never hardcode
``<:name:id>`` strings in cogs. Import with ``from utils.emojis import E``.

The bot must be in the server that owns these emojis, otherwise Discord shows
them as plain ``:name:`` text.

Two kinds of constants live here:

* **custom emojis** — ``<:name:id>`` strings from the bot's emoji server. These
  are the "branded" icons and should be preferred wherever one exists.
* **unicode emojis** — plain characters (``✅``, ``❌``, ``⚠️`` …). These are the
  fallbacks for concepts the emoji server has no artwork for. They render in
  every server, so they are safe to use anywhere.

Never invent a ``<:name:id>`` string. If the artwork does not exist, use the
unicode constant instead — it will always render.
"""

import re
import logging
from typing import Dict, Iterable, List, Optional, Tuple

__all__ = (
    "E",
    "emoji_url",
    "is_custom",
    "resolve",
    "resolve_when_ready",
    "status",
    "raw",
    "MISSING",
)

_log = logging.getLogger("emojis")

# Filled in at the bottom of this module: constant name -> the literal
# ``<:name:id>`` string written in the source.
_RAW: Dict[str, str] = {}
# Constant names that could not be found in any guild/app the bot can see.
MISSING: List[str] = []
# Where the resolved emojis came from (guild names / "application").
SOURCES: List[str] = []
_RESOLVED = False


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

    # Music emojis (play / pause / skip / sources / volume ...) are NOT defined
    # here - they live in ``music/emojis.py``. Look there for anything audio
    # related; everything in this file is non-music UI.

    # ---- available, not used anywhere yet -----------------------------------
    ANTI = "<:ghost_anti:1396840680705364119>"
    DESK = "<:ghost_desk:1396840550908559494>"              # support desk
    LIVE = "<:icons_live:1471030913860239370>"              # live stream

    # ---- status symbols (unicode — the emoji server has no artwork) --------
    CHECK = "<a:ghost_tick:1444002413114818623>"          # success / confirmed / allowed
    CROSS = "<a:ghost_crosss:1444002415740194826>"          # failure / denied / removed
    WARNING = "<:ghost_warn:1403327780438933549>"        # caution / warning
    DANGER = "<:ghost_warn:1403327780438933549>"         # blocked / forbidden
    QUESTION = "<:ghost_info:1396840648727855177>"       # unknown / help / prompt
    BANG = "<:ghost_info:1403365997431361540>"           # important / attention
    HOURGLASS = "<:ghost_clock:1403328697485885552>"      # pending / in progress
    LOCK = "<:icons_locked:1577630665782857819>"           # locked / closed
    UNLOCKED = "<:ghost_unlock:1403328738338537472>"       # unlocked / open
    SHIELD = "<:ghost_antinuke:1396840583225540658>"         # protection / security

    # ---- arrows & navigation ---------------------------------------------
    ARROW = "<:ghost_input:1403327617284706415>"           # inline "then" / flow
    ARROW_RIGHT = "<:forward_play:1455839022848151813>"     # bullet arrow used in lists
    ARROW_LEFT = "<:ghost_backward:1396840594550161549>"
    ARROW_UP = "<:icons_up:1577632645859250247>"
    ARROW_DOWN = "<:icons_downarrow:1577632368972267570>"
    REFRESH = "<:ghost_update:1396840613181132932>"        # reload / retry / loop
    BACK = "<:ghost_backward:1396840594550161549>"           # return / undo
    LINK = "<:iconAdd:1473910310791282781>"           # url / invite
    PIN = "<:icons_pin:1473914987897426083>"            # location / channel pointer

    # ---- ui & objects -----------------------------------------------------
    STAR_FILLED = "<:ghost_star:1416388589075300422>"    # rating / favourite
    SPARKLE = "<:icon_bright:1473915342660046990>"        # new / shiny / premium
    GLOW = "<:icon_bright:1473915342660046990>"           # highlight / featured
    BOLT = "<:nightcore:1473914452788252777>"           # fast / boost / power
    FIRE = "<:icons_fire:1577650393578475661>"           # hot / trending / streak
    HEART = "<:ghost_heart:1444192482215723151>"          # like / love
    PARTY = "<:ghost_winner:1401886621011283998>"          # celebration / giveaway end
    GIFT = "<:Icon_Gift:1577647957472186449>"           # giveaway / reward
    CROWN = "<:icons_crown:1473914992024879159>"          # owner / top rank
    MEDAL_1 = "<:ghost_medal1:1577644319601463377>"        # first place
    MEDAL_2 = "<:ghost_medal2:1577644348537839696>"        # second place
    MEDAL_3 = "<:ghost_medal3:1577646651730952192>"        # third place
    TROPHY = "<:icon_trophy:1577640058792444064>"         # winner / leaderboard
    TARGET = "<:ghost_tag:1403328722471485641>"         # goal / objective / aim
    GAME = "<:ghost_gamenight:1396840596467093606>"           # games / fun
    PALETTE = "<:art:1577639691329478746>"        # customise / appearance
    PENCIL = "<:ghost_ignore:1396840697864261683>"         # edit / rename
    NOTE = "<:ghost_ignore:1396840697864261683>"           # notes / description
    CLIPBOARD = "<:ghost_page:1403328734379114607>"      # list / log / records
    CHART = "<:icons_pings:1471800289538474069>"          # statistics / analytics
    CHART_UP = "<:icons_pings:1471800289538474069>"       # growth / increase
    INBOX = "<:lyrics22:1471049619839516755>"          # download / incoming
    OUTBOX = "<:ghost_upvote:1403328736371413084>"         # upload / outgoing
    IMAGE = "<:icons_imagen:1577636741974859779>"          # image / media
    CAMERA = "<:icon_camera:1577636666145906718>"         # screenshot / photo
    FILE = "<:ghost_files:1396840653702566060>"           # document / transcript
    FOLDER = "<:ghost_page:1403328734379114607>"         # category / directory
    BELL = "<:icon_bulb:1577635486732656802>"           # notification / reminder
    SEARCH = "<:icons_search:1577637854648078366>"         # search / lookup
    WRENCH = "<:icon_key:1577637311041110067>"         # fix / utility
    GEAR = "<:icon_settings:1470700055907274804>"           # settings / config
    KEY = "<:icon_key:1577635399688523828>"            # access / permission
    MAGIC = "<:icons_magicwand:1577636141023100968>"          # automatic / magic
    BULB = "<:icon_bulb:1577635486732656802>"           # idea / tip
    BOOKMARK = "<:icon_bookmark:1473914285414551678>"       # saved / pinned
    TRASH = "<:ghost_delete:1444192441832968203>"          # delete / remove
    PLUS = "<:icons_add:1473910312330592316>"           # add
    MINUS = "<:icon_minus:1577634857608159242>"          # remove
    TIMER = "<:ghost_clock:1403328697485885552>"          # reminder / timeout
    CLOCK_FACE = "<:ghost_clock:1403328697485885552>"     # time / duration
    CALENDAR = "<:icons_event:1473915352554672302>"       # date / schedule
    DOT = "<:ghost_dot:1409758751774216273>"             # list bullet
    BLANK = "\u200b"      # zero-width space (never send an empty container)

    # ---- people & reactions ----------------------------------------------
    USER = "<:Members_Icon:1473911410298851505>"           # single member
    USERS = "<:Members_Icon:1473911410298851505>"          # several members
    WAVE_HAND = "<a:AQ_BongoWave:1577656143080329247>"      # hello / goodbye
    HUG = "<:Hug:1577654804296110160>"            # welcome / friendly
    KISS = "<:cute_kiss:1577654670170652742>"           # affection
    THINK = "<:thinkingggg:1577654578537701466>"          # thinking / unsure
    LAUGH = "<a:Rd_muffin_laugh:1577655840884785183>"          # funny
    CRY = "<:cute_cry:1577654046615937044>"            # sad / lost
    ANGRY = "<:hsp_angry:1577654147405193276>"          # angry / denied
    COOL = "<:cute_chill:1577654049820377190>"           # cool / confident
    ROBOT = "<:icon_bot:1473915347596869643>"          # bot / automation
    GHOST = "<:xtreme_Ghost_Buddies:1577655646503968789>"          # hidden / ghost ping
    SKULL = "<:skullzr:1577652788903551036>"          # dead / ended
    EYES = "<:eyes:1577652650407895150>"           # watching / look here
    EYE = "<:eyes:1577652650407895150>"            # view / visibility
    BRAIN = "<:brain:1577652403292078181>"          # knowledge / smart
    ABACUS = "<:abacus:1577652106079502507>"         # counting / maths
    DICE = "<:30_Icon_TreasureIslandDice:1577651917973098517>"           # random / chance

    # ---- misc / economy ---------------------------------------------------
    TICKET_UNICODE = "<:ghost_bilet:1403328692972683336>"  # plain ticket glyph (panels, categories)
    FLAG = "<:icon_flag:1577656988362608680>"            # report / flag
    MAP = "<:icons_imagen:1577636741974859779>"            # roadmap / plan
    COMPASS = "<:Cooldown:1577653326261256294>"         # explore / navigate
    CART = "<:cart:1577657165898973255>"            # shop
    COIN = "<:ghost_coin:1426592681374650499>"            # currency
    MONEY = "<:icon_money:1577657397109858459>"           # balance / wallet
    BANK = "<:icons_BankIcon:1577657241023156286>"            # bank / deposit

    # ---- navigation & text symbols (no custom set for these) -------------
    FIRST = "<:ghost_rewind:1396840738188296382>"
    PREV = "<:ghost_backward:1396840594550161549>"
    NEXT = "<:forward_play:1455839022848151813>"
    LAST = "<:ghost_forward:1396840676158603415>"
    BULLET = "➺"

    # ---- full coverage set ------------------------------------------------
    # Every glyph that appears hardcoded anywhere in the repo now has a name,
    # so new code can use ``E.X`` instead of pasting a raw character.
    GEM = "<:ghost_diamond:1403328701612953681>"                     # diamond / premium
    SPEECH = "<:ghost_text:1403328688300232816>"                  # comment / feedback
    SMILE = "😊"                   # friendly / thanks
    ARROW_RIGHT_SOLID = "➡"       # next / go
    BLOSSOM = "🌸"                 # aesthetic / spring
    RAINBOW = "🌈"                 # colour / pride
    STOPWATCH = "⏱"               # timing / duration
    THEATER = "🎭"                 # roleplay / drama
    BLACK_SQUARE = "⬛"            # board cell / off
    RING = "⭕"                    # correct / circle
    ARROW_LEFT_SOLID = "⬅"        # back
    ARROW_UP_SOLID = "⬆"          # up / move up
    ARROW_DOWN_SOLID = "⬇"        # down / move down
    CHESS_PAWN = "♟"              # chess
    CONSTRUCTION = "👷"            # work in progress
    PERSON = "🧑"                  # generic person
    PEOPLE_HUGGING = "<:Hug:1577654804296110160>"          # support / comfort
    RAISED_HAND = "✋"             # stop / volunteer
    SHUSH = "🤭"                   # oops / secret
    POINT_RIGHT = "👉"             # look here
    DANCER = "💃"                  # celebrate
    WINK = "😉"                    # playful
    THUMBS_UP = "👍"               # approved
    CLAP = "👏"                    # applause
    BOW = "🙇"                     # thanks / respect
    SALUTE = "🫡"                  # acknowledged
    SHRUG = "🤷"                   # unsure
    FACE_PALM = "🤦"               # mistake
    SLEEPING = "<:venti_sleep:1577660842000785510>"
    SLEEP = "<:venti_sleep:1577660842000785510>"
    EXPRESSIONLESS = "😑"
    DIZZY_FACE = "😵"              # idle / afk
    RUNNER = "🏃"                  # fast / sprint
    DETECTIVE = "🕵"               # investigate / snipe
    GRIN = "😄"                    # happy
    PENSIVE = "😔"                 # sad
    FLUSHED = "😳"                 # embarrassed
    SCREAM = "😱"                  # shock
    LAUGHING = "😹"                # laughing
    NEUTRAL = "😐"                 # neutral
    DISAPPOINTED = "😞"            # let down
    SMILING_HEARTS = "🥰"          # love / thanks
    LEMON = "🍋"                   # sour / slots
    ORANGE = "🍊"                  # fruit
    GRAPES = "🍇"                  # fruit
    APPLE = "🍎"                   # fruit
    CHERRY = "🍒"                  # fruit
    STRAWBERRY = "🍓"              # fruit
    KIWI = "🥝"                    # fruit
    MANGO = "🥭"                   # fruit
    PINEAPPLE = "🍍"               # fruit
    PEACH = "🍑"                   # fruit
    WATERMELON = "🍉"              # fruit
    CUCUMBER = "🥬"                # vegetable
    FORK_KNIFE = "🍴"              # food
    DINING = "🍽"                  # meal
    CUP = "🥤"                     # drink
    COCKTAIL = "🍹"                # drink
    SLOT = "🎰"                    # slots
    BOWLING = "🎳"                 # bowling
    EIGHT_BALL = "🎱"              # board games
    CHESS = "♟️"                  # chess
    MOUSE = "🖱"                   # click / input
    ROCK = "🪨"                    # rock paper scissors
    SWORDS = "⚔"                  # battle / duel
    CHECK_MARK = "✓"              # tick (thin)
    HEAVY_CHECK = "✔"             # tick (heavy)
    CROSS_MARK = "✗"              # cross (thin)
    HEAVY_X = "✖"                 # cross (heavy)
    STAR_SOLID = "★"              # rating star
    GREEN_CIRCLE = "<:icon_online:1577665431601418462>"            # online
    YELLOW_CIRCLE = "<:icons_idle:1577665434252091413>"           # idle
    RED_CIRCLE = "<:Icon_Dnd:1577665438337335357>"              # do not disturb / live
    BLACK_CIRCLE = "<:icons_offline:1577665984947552412>"            # offline
    BLUE_CIRCLE = "🔵"             # info
    NO_ENTRY = "<:ghost_raidmode:1396840730810388501>"                # blocked
    LOCK_KEY = "🔐"                # secure / private
    NEW = "<:icons_New:1577665020970410177>"                     # new
    CLOUD = "<:icons_clouddown:1577665261526585354>"                   # weather
    EARTH = "<:ghost_general:1402241487990951987>"                   # global
    GLOBE_ASIA = "<:ghost_general:1402241487990951987>"              # global
    GLOBE = "<:ghost_general:1402241487990951987>"                   # web / language
    MILKY_WAY = "🌌"               # space
    SEEDLING = "🌱"                # growth / level up
    UFO = "🛸"                     # alien
    SATELLITE = "📡"               # broadcast / tracking
    WIRELESS = "🛜"                # network
    FIREWORKS = "🎆"               # celebration
    CONFETTI = "🎊"                # celebration
    PACKAGE = "📦"                 # delivery / stock
    OPEN_FOLDER = "📂"             # files
    PAPERCLIP = "📎"               # attachment
    BRIEFCASE = "💼"               # staff / business
    ID = "🆔"                      # identifier
    LABEL = "<:ghost_tag:1403328722471485641>"                   # tag / role
    TV = "<:ghost_desk:1396840550908559494>"                      # media
    MOD_HAMMER = "<:ghost_hammer:1396840602565607518>"              # moderation / build
    TOOLS = "🛠"                   # settings / tools
    ROCKET = "🚀"                  # boost / launch
    MEGAPHONE = "📢"               # announcement
    TEST_TUBE = "🧪"               # experiment / test
    CLAPPER = "🎬"                 # media / recording
    STUDIO_MIC = "🎙"              # recording
    HUNDRED = "💯"                 # perfect
    DIZZY = "💫"                   # sparkle / dizzy
    GIFT_HEART = "<:ghost_heart:1444192482215723151>"              # gift
    SPARKLING_HEART = "<:ghost_heart:1444192482215723151>"         # love
    FLAG_WHITE = "<:icon_flag:1577656988362608680>"              # surrender / neutral
    SKULL_CROSSBONES = "☠"        # danger / dead
    MEDAL = "<:ghost_medal1:1577644319601463377>"                   # achievement
    HANDSHAKE = "🤝"               # deal / partnership
    TWISTED_ARROWS = "<:ghost_partner:1403328732151677019>"          # shuffle
    REPEAT = "<:ghost_update:1396840613181132932>"                 # loop
    PLAY_PAUSE = "<:ghost_blackforward:1396840651374727238>"              # toggle playback
    ARROW_BRANCH = "↳"            # sub-item
    INFINITY = "♾"                # unlimited
    NOTES = "<:ghost_music:1396840701915824273>"                   # music
    HEADPHONES = "<:ghost_headphone:1396840695637086270>"              # audio
    SCORE = "<:ghost_queue:1396840728910499840>"                   # sheet music


def is_custom(emoji: str) -> bool:
    """``True`` when *emoji* is a custom ``<:name:id>`` / ``<a:name:id>`` string."""
    return bool(re.fullmatch(r"<a?:\w+:\d+>", str(emoji)))


def emoji_url(emoji: str) -> str:
    """Image URL for a custom emoji from the registry, e.g. for thumbnails and author icons."""
    match = re.fullmatch(r"<(a?):\w+:(\d+)>", emoji)
    if not match:
        raise ValueError(f"Not a custom emoji: {emoji!r}")
    return f"https://cdn.discordapp.com/emojis/{match.group(2)}.{'gif' if match.group(1) else 'png'}"


# ---------------------------------------------------------------------------
# Runtime resolution
# ---------------------------------------------------------------------------
# Discord only renders a custom emoji when the bot can actually see it: either
# it is a guild emoji of a server the bot is a member of, or it is one of the
# app's own "application emojis". A hardcoded ``<:name:id>`` string that points
# at an emoji the bot cannot see renders as literal ``:name:`` text.
#
# The ids above are only a starting point. ``resolve(bot)`` looks every constant
# up against the emojis the bot can really see (by id first, then by name) and
# rewrites the class attribute to the live ``<a?:name:id>`` string. That means:
#
#   * a stale / wrong id is fixed automatically as long as the emoji *name*
#     still exists somewhere the bot is in,
#   * a renamed emoji keeps working because the id match wins,
#   * animated flags are corrected,
#   * anything the bot genuinely cannot see is reported in ``MISSING``.
#
# Call it once the client is ready (guild caches are only populated after
# READY) and again whenever the bot joins or leaves a guild.

_CUSTOM_RE = re.compile(r"<(a?):(\w+):(\d+)>")


def raw(name: str) -> str:
    """The ``<:name:id>`` literal exactly as written in this file."""
    return _RAW.get(name, getattr(E, name, ""))


def _collect(bot) -> Tuple[Dict[int, object], Dict[str, object], List[str]]:
    """Every emoji the bot can use, indexed by id and by name."""
    by_id: Dict[int, object] = {}
    by_name: Dict[str, object] = {}
    sources: List[str] = []

    for emoji in list(getattr(bot, "emojis", []) or []):
        by_id.setdefault(emoji.id, emoji)
        by_name.setdefault(emoji.name, emoji)
        guild = getattr(emoji, "guild", None)
        guild_name = getattr(guild, "name", None)
        if guild_name and guild_name not in sources:
            sources.append(guild_name)

    app_emojis = getattr(bot, "_application_emojis", None)
    if app_emojis:
        for emoji in app_emojis:
            by_id.setdefault(emoji.id, emoji)
            by_name.setdefault(emoji.name, emoji)
        if "application" not in sources:
            sources.append("application")

    return by_id, by_name, sources


async def resolve(bot, *, fetch_application: bool = True) -> Dict[str, object]:
    """Point every ``E.*`` constant at an emoji the bot can actually use.

    Returns a small report dict: ``{"total", "resolved", "missing", "sources"}``.
    """
    global _RESOLVED

    # Application emojis live outside any guild, so they are not in bot.emojis.
    if fetch_application and hasattr(bot, "fetch_application_emojis"):
        try:
            # discord.py does not cache these, so keep them on the bot for
            # _collect() (and for anything else that wants them).
            bot._application_emojis = await bot.fetch_application_emojis()
        except Exception as exc:  # pragma: no cover - network/permission dependent
            _log.debug("application emoji fetch failed: %s", exc)

    by_id, by_name, sources = _collect(bot)

    resolved = 0
    missing: List[str] = []
    for name, literal in _RAW.items():
        match = _CUSTOM_RE.fullmatch(literal)
        if not match:
            continue
        emoji_name, emoji_id = match.group(2), int(match.group(3))
        found = (
            by_id.get(emoji_id)
            or by_name.get(emoji_name)
            # last resort: the constant's own name, in case the emoji was
            # renamed on the server (E.VERIFIED -> emoji named "verified")
            or by_name.get(name)
            or by_name.get(name.lower())
        )
        if found is None:
            missing.append(name)
            continue
        setattr(
            E,
            name,
            f"<{'a' if getattr(found, 'animated', False) else ''}:{found.name}:{found.id}>",
        )
        resolved += 1

    MISSING[:] = missing
    SOURCES[:] = sources
    _RESOLVED = True

    total = len(_RAW)
    if resolved == 0:
        _log.warning(
            "emojis: 0/%s resolved - the bot cannot see any of the emoji server's "
            "emojis. Invite the bot to the emoji server (or upload them as "
            "application emojis) and restart.",
            total,
        )
    elif missing:
        _log.warning(
            "emojis: %s/%s resolved from %s; missing: %s",
            resolved,
            total,
            ", ".join(sources) or "no guild",
            ", ".join(missing),
        )
    else:
        _log.info(
            "emojis: %s/%s resolved from %s", resolved, total, ", ".join(sources) or "no guild"
        )

    return {"total": total, "resolved": resolved, "missing": list(missing), "sources": list(sources)}


async def resolve_when_ready(bot) -> Dict[str, object]:
    """Wait for READY (guild + emoji caches filled) and then resolve."""
    await bot.wait_until_ready()
    return await resolve(bot)


def status() -> Dict[str, object]:
    """Current resolution state, for diagnostics."""
    return {
        "resolved": _RESOLVED,
        "total": len(_RAW),
        "missing": list(MISSING),
        "sources": list(SOURCES),
    }


# Snapshot the literals declared above, before anything rewrites them.
for _name, _value in list(vars(E).items()):
    if isinstance(_value, str) and is_custom(_value):
        _RAW[_name] = _value
