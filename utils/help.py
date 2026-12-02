import discord
import functools
from utils.Tools import *
from utils.emojis import E
from core.v2 import V2

class Dropdown(discord.ui.Select):
    def __init__(self, ctx, options, placeholder="Choose a Category for Help", row=None):
        super().__init__(placeholder=placeholder, min_values=1, max_values=1, options=options, row=row)
        self.invoker = ctx.author

    async def callback(self, interaction: discord.Interaction):
        if self.invoker == interaction.user:
            index = self.view.find_index_from_select(self.values[0])
            if not index:
                index = 0
            await self.view.set_page(index, interaction)
        else:
            await interaction.response.send_message(view=V2.simple("You must run this command to interact with it."), ephemeral=True)

class Button(discord.ui.Button):
    def __init__(self, command, ctx, label, style: discord.ButtonStyle, emoji=None, args=None):
        disable = False
        if args == -1 or args == 0:
            disable = True
        super().__init__(label=label, style=style, emoji=emoji, disabled=disable)
        self.command = command
        self.invoker = ctx.author
        self.args = args

    async def callback(self, interaction: discord.Interaction):
        if self.invoker == interaction.user:
            if self.args or self.args == 0:
                func = functools.partial(self.command, self.args, interaction)
                await func()
            else:
                await self.command(interaction)
        else:
            await interaction.response.send_message(view=V2.simple("You must run this command to interact with it."), ephemeral=True)

class View(discord.ui.View):
    def __init__(self, mapping: dict, ctx: discord.ext.commands.context.Context, homeembed: discord.embeds.Embed, ui: int):
        super().__init__(timeout=None)
        self.mapping, self.ctx, self.home = mapping, ctx, homeembed
        self.index, self.buttons = 0, None
        self.options, self.pages, self.total_pages = self.gen_embeds()
        if ui == 0:
            self.add_item(Dropdown(ctx=self.ctx, options=self.options))
        elif ui == 1:
            self.buttons = self.add_buttons()
        else:
            self.buttons = self.add_buttons()
            self.add_item(Dropdown(ctx=self.ctx, options=self.options[:11], placeholder="Server Features", row=1))
            if len(self.options) > 11:
                self.add_item(Dropdown(ctx=self.ctx, options=self.options[11:], placeholder="Extra Features", row=2))

    def add_buttons(self):
        self.homeB = Button(label="", style=discord.ButtonStyle.secondary, emoji=E.FIRST, command=self.set_page, args=0, ctx=self.ctx)
        self.backB = Button(label="", style=discord.ButtonStyle.secondary, emoji=E.PREV, command=self.to_page, args=-1, ctx=self.ctx)
        self.quitB = Button(label="", style=discord.ButtonStyle.danger, emoji=E.DELETE, command=self.quit, ctx=self.ctx)
        self.nextB = Button(label="", style=discord.ButtonStyle.secondary, emoji=E.NEXT, command=self.to_page, args=1, ctx=self.ctx)
        self.lastB = Button(label="", style=discord.ButtonStyle.secondary, emoji=E.LAST, command=self.set_last_page, args=self.total_pages - 1, ctx=self.ctx)
        buttons = [self.homeB, self.backB, self.quitB, self.nextB, self.lastB]
        for button in buttons:
            self.add_item(button)
        return buttons

    def find_index_from_select(self, value):
        i = 0
        for cog in self.get_cogs():
            if "help_custom" in dir(cog):
                _, label, _ = cog.help_custom()
                if label == value:
                    return i + 1
                i += 1

    def get_cogs(self):
        return list(self.mapping.keys())

    def gen_embeds(self):
        options, pages = [], []
        options.append(discord.SelectOption(label="Home", emoji=E.HOME, description=""))
        pages.append(("home", None))
        for cog in self.get_cogs():
            if "help_custom" in dir(cog):
                emoji, label, description = cog.help_custom()
                options.append(discord.SelectOption(label=label, emoji=emoji, description=description))
                fields = []
                for command in cog.get_commands():
                    params = "".join(f" <{param}>" for param in command.clean_params if not param.startswith("_"))
                    fields.append((f"{command.name}{params}", f"{command.help}\n\u200b"))
                pages.append((f"{emoji} {label}", fields))
        return options, pages, len(pages)

    def _footer(self):
        return f"\u2022 Help page {self.index + 1}/{self.total_pages} | Requested by: {self.ctx.author.display_name}"

    def _build_page(self):
        key, fields = self.pages[self.index]
        if key == "home":
            if isinstance(self.home, discord.Embed):
                self.home.set_footer(text=self._footer(), icon_url=f"{self.ctx.bot.user.display_avatar.url}")
                return V2.embed_to_v2(self.home)
            return self.home
        return V2.card(title=key, fields=fields, footer=self._footer(), color=0x000000)

    def _render(self):
        layout = self._build_page()
        container = layout.children[0]
        selects = [c for c in self.children if isinstance(c, discord.ui.Select)]
        buttons = [c for c in self.children if isinstance(c, discord.ui.Button)]
        for sel in selects:
            row = discord.ui.ActionRow()
            row.add_item(sel)
            container.add_item(row)
        if buttons:
            row = discord.ui.ActionRow()
            for button in buttons[:5]:
                row.add_item(button)
            container.add_item(row)
        return layout

    async def quit(self, interaction: discord.Interaction):
        await interaction.response.defer()
        await interaction.delete_original_response()

    async def to_page(self, page: int, interaction: discord.Interaction):
        if not self.index + page < 0 or not self.index + page > len(self.options):
            await self.set_index(page)
            await interaction.response.edit_message(view=self._render())

    async def set_page(self, page: int, interaction: discord.Interaction):
        self.index = page
        await self.to_page(0, interaction)

    async def set_index(self, page):
        self.index += page
        if self.buttons:
            for button in self.buttons[0:-1]:
                button.disabled = False
            if self.index == 0:
                self.backB.disabled = True
            elif self.index == len(self.options) - 1:
                self.nextB.disabled = True

    async def set_last_page(self, page: int, interaction: discord.Interaction):
        await self.set_page(page, interaction)
