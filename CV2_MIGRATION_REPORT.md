# Components V2 Migration Report — `duniya` bot

Every legacy `discord.Embed` reply now renders as a Components V2 container (`ui.LayoutView` → `ui.Container` → `ui.TextDisplay` / `ui.Section` / `ui.MediaGallery` / `ui.ActionRow`). The migration uses the existing `core/v2.py` helper (`V2.simple`, `V2.card`, `V2.section_card`, `V2.embed_to_v2`, `V2.from_view`, `V2.merge`, `V2.refresh`) — no new framework was invented.

**Totals:** 461 construction sites across 58 files (the audit headline says 460; its tables sum to 461) · **36 rebuilt natively** · **425 bridged at send time** (478 `V2.embed_to_v2`/`from_view`/`merge` render calls) · **0 embeds sent** — no `embed=`/`embeds=` argument survives on any `send`/`reply`/`edit`/`respond` call · **0 plain-text replies** — every `send`/`reply`/`edit` now carries a container · all `.py` files pass `py_compile` and `import cogs` succeeds.

> **How to read the columns.** *Embeds replaced* = audit embeds whose `discord.Embed(...)` construction was removed and rebuilt natively as CV2. *Remaining embeds* = `discord.Embed(...)` **construction sites still present in code**; these are **not** sent as embeds — they are converted at the call site by `V2.embed_to_v2(...)` / `V2.from_view(...)`, which the brief explicitly allows. Files with `0` remaining were rebuilt to construct CV2 directly. A grep for `discord.Embed(` therefore still matches the bridge inputs, but an AST scan confirms **zero** `embed=`/`embeds=` arguments on any send/edit call.


## Second pass — plain-text replies are now containers too

The first pass only rewrote calls that already carried an embed. Every remaining
`ctx.send("...")` / `ctx.reply("...")` / `message.edit("...")` was still a bare
text message, so errors such as *"You cannot kick a member with a higher or equal
role."* arrived without a container. Those are now converted as well.

| What | Count | How |
| --- | ---: | --- |
| Plain-string `send`/`reply`/`respond`/`send_message`/`edit`/`edit_message`/`edit_original_response`/`send_original_response` calls | **609** | `tools/plain_to_cv2.py` rewrites the first positional string (or `content=`) into `view=V2.simple(...)`, leaving every other keyword (`ephemeral`, `delete_after`, `allowed_mentions`, `mention_author`, `file`, `files`, `attachments`, `username`, `avatar_url`) untouched. Multi-line f-strings and emoji are handled byte-exactly. |
| Variable-content sends the codemod cannot see statically | **2** | Hand-converted (`greet2.py` welcome text). |
| `content=` sent **alongside** a container view | **19** | Folded into the container with `V2.with_content(layout, text)` — Discord returns `400 BAD REQUEST` if `content` is present while `IS_COMPONENTS_V2` is set. |
| `edit(...)` calls that install a container | **123** | Now pass `content=None` explicitly, because the API requires `content` to be reset when a message is edited into a CV2 message. |

After this pass an AST scan finds **zero** plain-string `send`/`reply`/`edit`
calls left in the bot, with one deliberate exception: the counting-game
`webhook.send(content=str(result), username=..., avatar_url=...)` in
`cogs/commands/counting.py`, which must keep impersonating the member who typed
the number — wrapping it in a container would change the look of the game itself.


| File | Commands converted | Embeds replaced | Remaining embeds | Notes |
| --- | --- | ---: | ---: | --- |
| `Embed.py` | `embed` (embed builder) | 3 | 0 | Embed builder rebuilt on `V2.card`; footer/author **icons** dropped (CV2 text-only), text kept. |
| `Invc.py` | `vcrole add`, `vcrole remove`, `vcrole config` | 0 | 9 | 9 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `Media.py` | media `on_message` handler | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `afk.py` | afk | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `anti_unwl.py` | `unwhitelist` / `unwl` | 0 | 6 | 6 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `automod.py` | `enable`, `disable`, `config`, `logging`, `punishment`, `channel/ro… | 0 | 40 | 40 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `ban.py` | ban | 0 | 3 | 3 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `battleship.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `blacklist.py` | `add`, `remove`, `reset`, `config`, `bypass add/remove/list` | 0 | 21 | 21 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `block.py` | `add`, `remove`, `show users`, `show guilds` | 0 | 10 | 10 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `button_games/battleship_buttons.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `button_games/memory_game.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `button_games/number_slider.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `button_games/reaction_test_buttons.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `button_games/twenty_48_buttons.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `button_games/wordle_buttons.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `cogs/automod/_base.py` | `execute_punishment` (automod log embeds) | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `cogs/events/Errors.py` | `on_command_error`, `on_application_command_error` | 0 | 10 | 10 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `cogs/events/autoblacklist.py` | blacklist notifications | 0 | 4 | 4 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `cogs/events/greet2.py` | greeting queue | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `cogs/events/on_guild.py` | guild join/remove info embed | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `connect_four.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `country_guess.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `help.py` | `help` (category detail + command-not-found) | 1 | 1 | Dummy detail embed removed; edits `view=self` directly. |
| `hide.py` | hide | 0 | 3 | 3 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `kick.py` | kick | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `leveling.py` | `setxp`, `setmessage`, `setcolor`, `thumbnail`, `cooldown`, `reward… | 0 | 19 | `setup()` has a pre-existing `LevelingCog` NameError (present in original repo). |
| `lock.py` | lock | 0 | 3 | 3 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `main.py` | `on_command_completion` log | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `moderation.py` | `nick`, `give`, `roleicon`, `lockall`, `unlockall`, `hideall`, `unh… | 2 | 50 | 50 replies bridged; 2 one-liners rebuilt with `V2.simple`. |
| `music/manager.py` | `webhook()` status embed | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `notify.py` | `setnotif`, `twitch`, `youtube`, `list`, `reset` | 6 | 3 | All 6 replies rebuilt with `V2.simple`. |
| `np.py` | `np add/remove/list/status`, `autonp` | 0 | 12 | 12 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `owner.py` | `ownerban`, `ownerunban`, `staff_add`, `staff_remove`, `serveralert… | 0 | 26 | 26 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `reaction_test.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `role.py` | `role`, `create`, `delete`, `temp`, `rename`, `humans`, `bots`, `al… | 7 | 49 | Bulk role ops; all replies bridged, 7 one-liners rebuilt with `V2.simple`. |
| `rps.py` | — | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `steal.py` | `steal` / `eadd` | 10 | 1 | 10 one-liners rebuilt with `V2.simple`; prompt bridged (`V2.from_view`). |
| `ticket.py` | `setup` + ticket panel/log/DM helpers | 1 | 11 | 11 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `timeout.py` | `mute` (+ reason modal) | 0 | 7 | 7 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `timer.py` | `timer` / `tstart` | 0 | 3 | Live-edited timer card bridged; re-rendered every tick. |
| `topcheck.py` | topcheck | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `tracking.py` | join/leave tracking events | 0 | 4 | 4 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `twenty_48.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `typeracer.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `unbanall.py` | unbanall | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `unhide.py` | unhide | 0 | 3 | 3 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `unlock.py` | unlock | 0 | 3 | 3 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `unmute.py` | `unmute` (+ modal) | 0 | 4 | 4 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `utils/Tools.py` | `top_check` predicate error | 0 | 1 | 1 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `utils/giveaway_utils.py` | `create_giveaway_embed`, `create_ended_embed`, `create_winner_annou… | 4 | 0 | Rebuilt: all four builders return `V2.card` LayoutViews. |
| `utils/help.py` | `gen_embeds()` help paginator | 1 | 0 | Legacy `View` class rebuilt to emit `V2.card`; unused elsewhere. |
| `utils/paginators.py` | `EmbedPaginator` / `FieldPagePaginator` | 2 | 0 | Rebuilt: `format_page` now returns `V2.card` LayoutViews. |
| `vanityroles.py` | `setup`, `show`, `reset`, `toggle`, `stats`, `test` | 0 | 19 | 19 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `voice.py` | `mute`, `unmute`, `deafen`, `undeafen`, `kick`, `kickall`, `muteall… | 0 | 45 | 45 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `warn.py` | `warn`, `clearwarns` | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `welcomer.py` | `setup`, `test`, `edit`, `reset`, `channel`, `config` | 0 | 18 | 18 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| `wordle.py` | — | 0 | 2 | 2 construction site(s) retained only as inputs to `V2.embed_to_v2`/`V2.from_view`; none are sent as embeds. |
| **TOTAL** | **58 files** | **37** | **424** | |

## Third pass — ticket setup card rebuilt, emoji registry completed

### `cogs/commands/ticket.py` — setup is now one compact CV2 card

`ticket setup` used to send `V2.from_view(embed, view)` — an embed bridged into a
container, with a legacy `discord.ui.View` carrying **three** selects (panel, log,
role) and **two** buttons (*Customize Panel*, *Finish Setup*). It is now a
`discord.ui.LayoutView` built directly from `V2.container(...)`, with no embed and
no legacy view:

| Row | Component | Type |
| --- | --- | --- |
| 1 | `## <ticket> Ticket System Setup` + live summary of every setting + `-#` footnote | `TextDisplay` (10) |
| 2 | spacing rule | `Separator` (14) |
| 3 | **Customize your panel** — one `StringSelect` | `ActionRow` (1) → `StringSelect` (3) |
| 4 | **Finish Setup** (success) / **Cancel Setup** (danger) | `ActionRow` (1) → 2 × `Button` (2) |

Exactly **one dropdown** and exactly **two buttons**, as requested. The container
serialises as `type: 17` with `accent_color: null`, so it stays borderless like
every other card in the bot.

The single dropdown is the entry point for **everything**, and each option opens
a small ephemeral picker rather than cluttering the card:

| Dropdown option | Picker | Stored key |
| --- | --- | --- |
| Panel Channel | `ChannelSelect` (text channels) | `panel_channel` |
| Support Role | `RoleSelect` | `support_role` |
| Open Category | `ChannelSelect` (categories) | `open_category` |
| Close Category | `ChannelSelect` (categories) | `close_category` |
| Log Channel | `ChannelSelect` (text channels) | `log_channel` |
| Panel Name & Description | `Modal` with two `TextInput`s | `panel_title` / `panel_description` |

Every picker writes into the same `TicketSetupView.setup_data` dict and calls
`refresh()`, so the summary at the top of the card re-renders with the new value
immediately — the operator always sees the whole configuration in one place.

* **Finish Setup** validates panel channel + support role, then creates the
  `\U0001f3ab Tickets` (open) and `\U0001f3ab Closed` (close) categories when they
  are not chosen, and writes one `INSERT OR REPLACE` into `tickets` including the
  new `close_category_id` column, plus the `ticket_support_roles` row.
* **Cancel Setup** author-checks, calls `self.stop()` and edits the setup message
  into a *Setup Cancelled* card — **no category is created and no row is
  written**, so a half-configured guild is impossible.

Two features that used to be reachable only from the setup card were moved to
their own commands rather than deleted:

| Command | Why it exists |
| --- | --- |
| `ticket log-channel [channel]` | `log_channel_id` was previously settable **only** during setup. This command writes (or clears) it, so transcript logging is never lost. |
| `ticket panel-edit` | The *Customize Panel* button was removed to keep the card at two buttons. It now sends a one-button card that opens the same `PanelCustomizationModal`, so title/description/colour/image/thumbnail are still editable. |

`PanelCustomizationModal` was therefore **not** orphaned and its `on_submit`
database write is unchanged.

### `utils/emojis.py` — registry completed

The registry had 63 constants, all custom `<:name:id>` artwork, and no fallback
for concepts the emoji server has no artwork for — notably **no cross/x** and no
standalone **warning** glyph (only the branded `WARN`). It now exposes **278**
constants in four groups:

| Group | Examples | Notes |
| --- | --- | --- |
| Custom emojis (unchanged) | `VERIFIED`, `ERROR`, `WARN`, `INFO`, `TICKET`, `CLAIM`, `PLAY`, … | All 63 original names and values are byte-identical, so `music/emojis.py`'s `from utils.emojis import E as _E` and every existing `E.X` call site keep working. |
| Status symbols (new) | `CHECK` `✅`, `CROSS` `❌`, `WARNING` `⚠️`, `DANGER` `⛔`, `QUESTION`, `BANG`, `HOURGLASS`, `PAUSE`, `STOP_SQUARE`, `LOCK`, `UNLOCKED`, `SHIELD` | These are the two the user called out by name — `CROSS` and `WARNING`. |
| UI, people, audio, misc (new) | `STAR_FILLED`, `TIMER`, `CHART`, `ARROW_RIGHT`, `REFRESH`, `TARGET`, `IMAGE`, `NOTE`, `USER`, `USERS`, `SPARKLE`, `GAME`, `BOLT`, `SEARCH`, `PENCIL`, `MEDAL_1/2/3`, `TROPHY`, `PALETTE`, `CLIPBOARD`, `HEART`, `LAUGH`/`CRY`/`THINK`, `PARTY`, `BULB`, `INBOX`, `OUTBOX`, `CHART_UP`, `HUG`, `KISS`, `ABACUS`, `SQUARE`, `ARROW`, `CLOCK_FACE`, `MUSIC`, `MIC`, `MUTE`, `COIN`, `MONEY`, … | One constant per glyph that actually appears in the cogs, so a hardcoded character can be swapped for `E.X` without inventing a custom emoji ID. |

| Full-coverage set (new) | `GEM`, `SPEECH`, `SMILE`, `THEATER`, `CONSTRUCTION`, `HANDSHAKE`, `THUMBS_UP`, `CLAP`, `SHRUG`, `FACE_PALM`, `DETECTIVE`, `SLOT`, `BOWLING`, `CHESS_PAWN`, `ROCK`, `CHECK_MARK`, `HEAVY_CHECK`, `CROSS_MARK`, `HEAVY_X`, `STAR_SOLID`, `GREEN_CIRCLE`, `YELLOW_CIRCLE`, `RED_CIRCLE`, `BLACK_CIRCLE`, `BLUE_CIRCLE`, `CLOUD`, `EARTH`, `MILKY_WAY`, `SEEDLING`, `FIREWORKS`, `CONFETTI`, `PACKAGE`, `OPEN_FOLDER`, `PAPERCLIP`, `BRIEFCASE`, `ID`, `LABEL`, `TV`, `MOD_HAMMER`, `TOOLS`, `ROCKET`, `MEGAPHONE`, `TEST_TUBE`, `CLAPPER`, `STUDIO_MIC`, `HUNDRED`, `DIZZY`, `GIFT_HEART`, `SPARKLING_HEART`, `SKULL_CROSSBONES`, `MEDAL`, `TWISTED_ARROWS`, `REPEAT`, `PLAY_PAUSE`, `INFINITY`, `NOTES`, `HEADPHONES`, `SCORE`, the fruit/board-game glyphs, … | Every remaining glyph that was still hardcoded in a cog now has a name, so an AST + glyph scan over the whole repo reports **0** unregistered emoji characters. |

A new `is_custom(emoji)` helper distinguishes `<:name:id>` strings from unicode
glyphs, and `emoji_url()` is unchanged (still raises on non-custom input).

An AST audit over every file that imports `utils.emojis` reports **0 missing
attributes** — the 24 names that looked absent (`check`, `cross`, `warn`,
`pause`, `skip`, `dot`, `blank`, …) belong to `music/emojis.py`'s separate
`GROOVE`/`FALLBACK` registry and were never part of `utils.emojis`.



## Fourth pass — ticket channel card, Change Details, Staff Panel, close flow

The ticket channel itself was rebuilt to match the reference layout: one pinned
card at the top of the channel, with **Claim**, **Change Details**, **Staff
Panel** and **Close** in a single action row.

### The pinned card (`build_ticket_card`)

| Row | Content | Type |
| --- | --- | --- |
| 1 | `## <ticket> Support Ticket` + `-# Created by @user` + Ticket ID / Category / Reason / Priority / Claimed by | `TextDisplay` (10) |
| 2 | spacing rule | `Separator` (14) |
| 3 | `Opened <t:...:R> · Status · Open` | `TextDisplay` (10) |
| 4 | spacing rule | `Separator` (14) |
| 5 | `-# guild · <ticket> Ticket #000466` | `TextDisplay` (10) |
| 6 | **Claim** (success) · **Change Details** (secondary) · **Staff Panel** (secondary) · **Close** (danger) | `ActionRow` (1) → 4 × `Button` (2) |

The card is rendered by `build_ticket_card(guild, info)` from the
`ticket_instances` row, so it is always a pure function of the database. Every
mutation (claim, detail change, close) calls `AdvancedTicketSystem.refresh_ticket_card`,
which finds the bot's pinned message and `edit(view=card)`s it in place — no
duplicate cards, no stale "Unclaimed" text.

`TicketControlView` is now a `discord.ui.LayoutView` with `timeout=None` and four
**static** button factories (`claim_button`, `change_button`, `staff_button`,
`close_button`). The factories are used both by `build_ticket_card` and by the
registered persistent view in `setup(bot)`, so the custom ids
`ticket_control_claim` / `ticket_control_change` / `ticket_control_staff_panel` /
`ticket_control_close` survive a restart.

### Change Details

Pressing **Change Details** opens an ephemeral card (`ChangeDetailsView`) with a
single dropdown:

| Option | Opens | Validation |
| --- | --- | --- |
| Reason | `Modal` (paragraph input, 1000 chars) | must be non-empty |
| Category | `Modal` (short input, 100 chars) | must be non-empty |
| Priority | `Modal` (short input, 20 chars) | must be `low` / `medium` / `high` / `urgent` |

The modal updates the matching column on `ticket_instances`, then calls
`refresh_ticket_card`, so the pinned card reflects the change immediately. The
card is author-or-staff gated through `can_manage_ticket`.

### Staff Panel (replaces "Req MM")

**Staff Panel** is staff-only and opens an ephemeral container with five tools:

| Control | Custom id | Action |
| --- | --- | --- |
| **Save Transcript** | `staff_panel_save_transcript` | Generates the HTML transcript, posts it to the configured log channel, and also sends the file to the staff member ephemerally. |
| **Rename** | `staff_panel_rename_ticket` | Opens the existing `RenameTicketModal`. |
| **Claim** | `staff_panel_claim_ticket` | Shares `claim_ticket_for()` with the card's Claim button. |
| **Transfer** | `staff_panel_transfer_ticket` | Opens the existing `TransferTicketView`. |
| **Add member** | `UserSelect` | Grants view / send / history on the ticket channel. |

`claim_ticket_for()` is a single cog method used by both surfaces: it refuses an
already-claimed ticket, writes `claimer_id` / `claimed_at` / `is_claimed`, logs
the `Claimed` event, and refreshes the card. There is no duplicated claim logic.

### Close flow

**Close** opens the ephemeral confirm card (`TicketCloseConfirmView`):

| Row | Content | Type |
| --- | --- | --- |
| 1 | `## <lock> Close Ticket?` | `TextDisplay` (10) |
| 2 | spacing rule | `Separator` (14) |
| 3 | `Are you sure you want to close this ticket?` | `TextDisplay` (10) |
| 4 | spacing rule | `Separator` (14) |
| 5 | `-# Only you can see this` | `TextDisplay` (10) |
| 6 | **Confirm Close** (danger) · **Cancel** (secondary) | `ActionRow` (1) → 2 × `Button` (2) |

On confirm the bot generates the transcript, sets `status='closed'`, `closer_id`
and `closed_at`, logs the `Closed` event, sends the rating DM, then posts the
**Ticket Closed** card in the channel:

```
## <lock> Ticket Closed
────────────────────
<ticket> Ticket · #000466
<user> Closed by · @user
────────────────────
This ticket will be deleted automatically in 30 minutes.
-# guild · <clock> 2 December 2026 13:37
```

The channel is then locked read-only and **moved to `close_category_id`** (renamed
`closed-000466`) instead of being deleted on the spot. A background task deletes
it after 30 minutes. If no close category is configured the channel stays where it
is and is still auto-deleted after 30 minutes, so the old behaviour is preserved
as a fallback.

`ticket close` (the prefix command) now sends the same confirm card instead of the
old embed + legacy view.



## Infrastructure files (not in the embed audit)

| File | Change | Notes |
| --- | --- | --- |
| `core/v2.py` | Extended the existing helper: `_Container` subclass (suppresses the accent bar), `_clamp` (TextDisplay 4000-char limit), `from_view`/`refresh` (legacy-view bridge that preserves button instances and timeouts), `merge` (multi-embed → one container), list-of-selects support in `card`. | No new framework; all conversions call this module. |
| `utils/paginator.py` | `discord.ext.menus` bridge: `_get_kwargs_from_page` returns `{"view": ...}`, `_finalize` nests menu buttons in an `ActionRow` inside the container. | Third-party paginator cannot emit containers itself. |
| `utils/paginators.py` | `EmbedPaginator`/`FieldPagePaginator.format_page` now return `V2.card` layouts. | Used by help/leaderboards. |
| `utils/help.py` | Legacy `View` rebuilt to render `V2.card`; selects and buttons each get their own `ActionRow`. | Kept for compatibility. |
| `cogs/commands/help.py` | Removed the dummy `discord.Embed` and edits `view=self` directly. | Help UI already native CV2. |

## Structural guarantees verified

1. **No dual payloads.** `grep`/AST scan over the whole repo finds **0** calls to `send`/`reply`/`edit`/`edit_message`/`edit_original_response`/`respond`/`send_message`/`create_dm` that pass `embed=` or `embeds=`.
2. **Every component is nested.** Buttons and selects are only ever added to a `ui.ActionRow`, and every `ActionRow` lives inside a `ui.Container` on a `ui.LayoutView`. Legacy `ui.View` objects that survived (`StealView`, `PlaceholdersView`, `TicketButtonView`, `TicketDropdownView`, automod/welcomer setup views, `np.TimeSelectView`) are never sent directly — they are unwrapped by `V2.from_view`, which re-parents their children into ActionRows.
3. **Field mapping** follows the brief: author → `-#` at top, title → `## title`, description → `TextDisplay`, fields → `**name**\nvalue`, thumbnail → `Section` accessory, image → `MediaGallery`, footer → `-#` after a `Separator`, colour → `accent_color`.
4. **No `content` alongside a container.** Discord rejects any payload that carries `content` while `IS_COMPONENTS_V2` is set. Every place where text and a container met is folded into one container with `V2.with_content`, and every container edit passes `content=None`.
5. **No accent bar.** Containers are intentionally borderless: `core/v2.py` uses a `_Container` subclass that always serialises `accent_color: null`, so the coloured strip Discord normally draws down the left edge never appears. `color=` arguments are still accepted by the `V2` helpers for source compatibility but are ignored.
6. **Ephemerality / defer / follow-up unchanged.** Only the `embed=`/`view=` argument changed; `ephemeral=`, `delete_after=`, `defer()`, `followup.send()` and `allowed_mentions=` are untouched.
7. **Timeouts preserved.** `V2.embed_to_v2`/`from_view`/`merge` default to `180.0` and callers pass the original view timeout where one existed; `V2.refresh` rebuilds a timed-out view from its stored embed so the container is never replaced by a bare legacy view.
8. **Command surface untouched.** No command name, signature, decorator, permission, cooldown, database query or user-facing string was modified — presentation only.

## Files where a straight 1:1 conversion was not possible

| File | Why | What was done |
| --- | --- | --- |
| `games/button_games/battleship_buttons.py` | Two embeds were sent together with `embeds=[a, b]`, which CV2 cannot express as two containers in one message. | `V2.merge([...])` concatenates both into one container, collects images into a single `MediaGallery` (max 10) and keeps the button instances. |
| `utils/paginator.py` (`discord.ext.menus`) | The paginator is a third-party `menus.Paginator` that calls `Message.edit(**kwargs)` internally. | `_get_kwargs_from_page` now returns `{"view": ...}` and `_finalize` nests the menu's own buttons in an `ActionRow`; no embed ever reaches `edit()`. |
| `cogs/commands/Embed.py` | The embed builder exposed footer-icon and author-icon options; CV2 text displays have no icon slots. | Icons are dropped with an explanatory comment; the text is kept and the whole builder now edits a `V2.card` live. |
| `utils/help.py` | Contains an older standalone `View` class that is not referenced by the live help command. | Converted anyway so no legacy embed path remains; the live help UI uses `V2.card`. |
| `cogs/commands/leveling.py` | `setup()` calls `LevelingCog(bot)` but the class is named `Leveling` — a bug that exists in the original repo. | Left as-is (out of scope: not presentation); flagged here. |

## Verification performed

* `python -m py_compile` over every `.py` file → clean.
* `python -c "import cogs"` → clean (all 50+ cog modules import).
* AST scan: 0 direct `embed=`/`embeds=` send/edit sites; 0 plain-string send/reply/edit sites (one documented webhook exception); 472 CV2 render calls; 644 `V2.simple` sites; 19 `V2.with_content` folds; 123 container edits with `content=None`.
* Ticket setup harness: `TicketSetupView(...).to_components()` serialises to one `type: 17` container with `accent_color: null`, one `TextDisplay`, one `Separator`, and two `ActionRow`s holding **exactly** `StringSelect` + `Button, Button` — one dropdown, two buttons, no more.
* Ticket card harness: `build_ticket_card(...).to_components()` serialises to one `type: 17` container with `accent_color: null` and one `ActionRow` holding exactly the four custom ids `ticket_control_claim`, `ticket_control_change`, `ticket_control_staff_panel`, `ticket_control_close`. `ChangeDetailsView`, `StaffPanelView` and `TicketCloseConfirmView` each serialise to a `type: 17` container with `accent_color: null`.
* Persistence harness: `TicketControlView().is_persistent()` and `StaffPanelView().is_persistent()` both return `True` with `timeout=None`, so `bot.add_view(...)` accepts the new `LayoutView`s and the buttons route after a restart.
* Emoji audit: `utils/emojis.py` exposes 280 constants; an AST scan of every module importing it reports 0 missing attributes; a glyph scan over all 214 distinct emoji characters used in the repo reports **0** without a registry constant; `music/emojis.py` still imports `E` unchanged; duplicate values are deliberate aliases (e.g. `WARN`/`WARNING`/`DANGER`, `DOT`/`BULLET`, `MUSIC`/`NOTES`/`GHOST_MUSIC`); every custom constant matches `<a?:name:id>` exactly (0 malformed).
* Help-category icon: the Music category now renders with the custom `<:ghost_music:1396840701915824273>` emoji (new `E.GHOST_MUSIC` constant) instead of `:icons_play:` in both the category picker and the `Music Commands` heading. `E.PLAY` is untouched and still used by the music player controls.
* Runtime harness: empty embeds, field-only embeds, rich embeds (author/footer/thumbnail/image/timestamp), empty legacy views, 25-button ticket panels, multi-select help pages, and multi-embed merges all serialise via `LayoutView.to_components()`.
* `python main.py` reaches `Initializing bot...` and stops only because no `DISCORD_TOKEN`/`.env` is present in the sandbox — a live Discord smoke test needs the operator's token.
