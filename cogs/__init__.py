from __future__ import annotations
from importlib import import_module
from core import Bot
from utils.logger import logger
import traceback

# "<package>.<module>:<CogClass>", in load order.
COGS = (
    "commands.help:Help",
    "commands.helpslash:HelpSlash",
    "commands.leveling:Leveling",
    "commands.tracking:TrackingCog",
    "commands.counting:Counting",
    "commands.unblacklist:Unblacklist",
    "commands.general:General",
    "commands.automod:Automod",
    "commands.welcomer:Welcomer",
    "commands.sticky:Sticky",
    "events.stickymessage:StickyMessageListener",
    "commands.fun:Fun",
    "commands.Games:Games",
    "commands.extra:Extra",
    "commands.voice:Voice",
    "commands.owner:Owner",
    "commands.customrole:Customrole",
    "commands.afk:afk",
    "commands.Embed:Embed",
    "commands.Media:Media",
    "commands.ignore:Ignore",
    "commands.Invc:Invcrole",
    "commands.giveaway:Giveaway",
    "commands.steal:Steal",
    "commands.ticket:AdvancedTicketSystem",
    "commands.timer:Timer",
    "commands.roleplay:Roleplay",
    "commands.blacklist:Blacklist",
    "commands.block:Block",
    "commands.nightmode:Nightmode",
    "commands.owner:Badges",
    "commands.antinuke:Antinuke",
    "commands.anti_wl:Whitelist",
    "commands.anti_unwl:Unwhitelist",
    "commands.extraown:Extraowner",
    "commands.slots:Slots",
    "commands.stats:Stats",
    "commands.np:NoPrefix",
    "commands.music:Music",
    "events.music:MusicEvents",
    "commands.owner2:Global",
    "commands.vanityroles:VanityRoles",
    "commands.pfps:ProfilePictures",
    "commands.guildprofile:GuildProfile",
    "commands.modrole:Modrole",
    "events.autoblacklist:AutoBlacklist",
    "events.on_guild:Guild",
    "events.Errors:Errors",
    "events.autorole:Autorole2",
    "events.auto:Autorole",
    "events.greet2:greet",
    "commands.autoresponder:AutoResponder",
    "events.mention:Mention",
    "commands.autorole:AutoRole",
    "commands.autoreact:AutoReaction",
    "events.autoreact:AutoReactListener",
    "commands.notify:NotifCommands",
    "antinuke.anti_member_update:AntiMemberUpdate",
    "antinuke.antiban:AntiBan",
    "antinuke.antibotadd:AntiBotAdd",
    "antinuke.antichcr:AntiChannelCreate",
    "antinuke.antichdl:AntiChannelDelete",
    "antinuke.antichup:AntiChannelUpdate",
    "antinuke.antieveryone:AntiEveryone",
    "antinuke.antiguild:AntiGuildUpdate",
    "antinuke.antiIntegration:AntiIntegration",
    "antinuke.antiunban:AntiUnban",
    "antinuke.antikick:AntiKick",
    "antinuke.antiprune:AntiPrune",
    "antinuke.antirlcr:AntiRoleCreate",
    "antinuke.antirldl:AntiRoleDelete",
    "antinuke.antirlup:AntiRoleUpdate",
    "antinuke.antiwebhook:AntiWebhookUpdate",
    "antinuke.antiwebhookcr:AntiWebhookCreate",
    "antinuke.antiwebhookdl:AntiWebhookDelete",
    "automod.antispam:AntiSpam",
    "automod.anticaps:AntiCaps",
    "automod.antilink:AntiLink",
    "automod.anti_invites:AntiInvite",
    "automod.anti_mass_mention:AntiMassMention",
    "automod.anti_emoji_spam:AntiEmojiSpam",
    "moderation.ban:Ban",
    "moderation.unban:Unban",
    "moderation.timeout:Mute",
    "moderation.unmute:Unmute",
    "moderation.lock:Lock",
    "moderation.unlock:Unlock",
    "moderation.hide:Hide",
    "moderation.unhide:Unhide",
    "moderation.kick:Kick",
    "moderation.warn:Warn",
    "moderation.role:Role",
    "moderation.message:Message",
    "moderation.moderation:Moderation",
    "moderation.topcheck:TopCheck",
    "moderation.snipe:Snipe",
)

async def setup(bot: Bot):
    # Each cog is imported on its own, so one broken file cannot stop the others.
    failed_cogs = []
    for path in COGS:
        module, cog_name = path.split(":")
        try:
            cog_class = getattr(import_module(f".{module}", __name__), cog_name)
            await bot.add_cog(cog_class(bot))
            logger.info("INIT", f"Cog loaded: {cog_name}")
        except Exception as e:
            failed_cogs.append(cog_name)
            logger.error("INIT", f"Failed to load cog {cog_name}: {e}")
            traceback.print_exc()

    if failed_cogs:
        logger.error("INIT", f"Failed to load {len(failed_cogs)} cogs: {', '.join(failed_cogs)}")
    else:
        logger.success("INIT", f"All {len(COGS)} cogs loaded successfully")
