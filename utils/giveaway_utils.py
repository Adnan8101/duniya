__all__ = ("GiveawaySecurity", "GiveawayTemplates", "GiveawayAnalytics")
import discord
from discord.ext import commands
import random
from datetime import datetime, timezone
from typing import List, Optional, Tuple

class GiveawaySecurity:
    @staticmethod
    def validate_duration(duration_str: str) -> Tuple[bool, Optional[int], str]:
        if not duration_str:
            return False, None, "Duration cannot be empty"
        token_map = {
            "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
            "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
            "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
            "d": 86400, "day": 86400, "days": 86400,
            "w": 604800, "week": 604800, "weeks": 604800,
            "mo": 2592000, "month": 2592000, "months": 2592000,
        }
        duration_str = duration_str.lower().strip()
        num_str = ""
        unit_str = ""
        for char in duration_str:
            if char.isdigit():
                num_str += char
            else:
                unit_str += char
        unit_str = unit_str.strip()
        if not num_str or unit_str not in token_map:
            return False, None, "Invalid duration format. Use formats like: 30s, 5m, 2h, 7d, 1w"
        try:
            num = int(num_str)
            total_seconds = num * token_map[unit_str]
            if total_seconds < 10:
                return False, None, "Giveaway duration must be at least 10 seconds"
            if total_seconds > 5184000:
                return False, None, "Giveaway duration cannot exceed 60 days"
            return True, total_seconds, ""
        except ValueError:
            return False, None, "Invalid number in duration"

    @staticmethod
    def validate_winners_count(winners: int) -> Tuple[bool, str]:
        if winners < 1:
            return False, "Number of winners must be at least 1"
        if winners > 50:
            return False, "Number of winners cannot exceed 50"
        return True, ""

    @staticmethod
    def validate_prize(prize: str) -> Tuple[bool, str]:
        if not prize or not prize.strip():
            return False, "Prize description cannot be empty"
        if len(prize.strip()) < 2:
            return False, "Prize description must be at least 2 characters"
        if len(prize) > 256:
            return False, "Prize description cannot exceed 256 characters"
        forbidden_patterns = ["@everyone", "@here", "discord.gg/", "https://discord.gg/"]
        prize_lower = prize.lower()
        for pattern in forbidden_patterns:
            if pattern in prize_lower:
                return False, f"Prize description cannot contain '{pattern}'"
        return True, ""

    @staticmethod
    def select_fair_winners(participants: List[int], count: int, guild: discord.Guild, host_id: int) -> List[int]:
        valid_participants = []
        for user_id in participants:
            member = guild.get_member(user_id)
            if member and not member.bot:
                valid_participants.append(user_id)
        valid_participants = list(set(valid_participants))
        if not valid_participants:
            return []
        actual_count = min(count, len(valid_participants))
        seed_data = f"{guild.id}_{host_id}_{datetime.now(timezone.utc).timestamp()}_{len(valid_participants)}"
        random.seed(hash(seed_data))
        winners = random.sample(valid_participants, actual_count)
        random.seed()
        return winners

class GiveawayTemplates:
    @staticmethod
    def create_giveaway_embed(prize: str, end_timestamp: int, winners_count: int, host: discord.Member, guild: discord.Guild, custom_image: Optional[str] = None, custom_thumbnail: Optional[str] = None, description: Optional[str] = None, requirements: Optional[List[str]] = None) -> discord.Embed:
        embed = discord.Embed(title=f"<:giveaway:1376600995022639186> {prize} <:giveaway:1376600995022639186>", color=0x000000)
        desc_parts = []
        if description:
            desc_parts.extend([f"*{description}*", ""])
        desc_parts.extend([
            f"<:dot:1479361908766281812> **Ends:** <t:{end_timestamp}:R> (<t:{end_timestamp}:F>)",
            f"<:dot:1479361908766281812> **Winners:** {winners_count}",
            f"<:dot:1479361908766281812> **Hosted by:** {host.mention}",
        ])
        if requirements:
            desc_parts.extend(["", "**Requirements:**"] + [f"<:dot:1479361908766281812> {req}" for req in requirements])
        desc_parts.extend(["", "<a:giveaway:1375872169447788635> **React with <:giveaway:1376600995022639186> to enter!**"])
        embed.description = "\n".join(desc_parts)
        if custom_thumbnail:
            embed.set_thumbnail(url=custom_thumbnail)
        elif guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        if custom_image:
            embed.set_image(url=custom_image)
        embed.set_footer(text="Ends at", icon_url=host.display_avatar.url)
        embed.timestamp = datetime.fromtimestamp(end_timestamp, tz=timezone.utc)
        return embed

    @staticmethod
    def create_ended_embed(prize: str, winners: List[int], participants_count: int, host: discord.Member, guild: discord.Guild, message_url: str, ended_timestamp: Optional[int] = None) -> discord.Embed:
        if ended_timestamp is None:
            ended_timestamp = int(datetime.now(timezone.utc).timestamp())
        embed = discord.Embed(title=f"<:giveaway:1376600995022639186> {prize} <:giveaway:1376600995022639186>", color=0x000000)
        if winners:
            winner_mentions = ", ".join(f"<@{w}>" for w in winners)
            winner_label = "Winner" if len(winners) == 1 else "Winners"
            desc_parts = [
                f"<:dot:1479361908766281812> **{winner_label}:** {winner_mentions}",
                f"<:dot:1479361908766281812> **Hosted by:** {host.mention if host else 'Unknown'}",
                f"<:dot:1479361908766281812> **Total Entries:** {participants_count:,}",
                f"<:dot:1479361908766281812> **Ended:** <t:{ended_timestamp}:R>",
                "",
                "**Thank you to everyone who participated!**",
            ]
        else:
            desc_parts = [
                "<:dot:1479361908766281812> **No valid entries received**",
                f"<:dot:1479361908766281812> **Hosted by:** {host.mention if host else 'Unknown'}",
                f"<:dot:1479361908766281812> **Ended:** <t:{ended_timestamp}:R>",
                "",
                "**Not enough participants to determine a winner**",
            ]
        embed.description = "\n".join(desc_parts)
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.set_footer(text=f"Giveaway Ended • {guild.name}", icon_url=guild.icon.url if guild.icon else None)
        embed.timestamp = datetime.fromtimestamp(ended_timestamp, tz=timezone.utc)
        return embed

    @staticmethod
    def create_winner_announcement_embed(prize: str, winners: List[int], host: discord.Member, message_url: str, is_reroll: bool = False) -> Tuple[str, discord.Embed]:
        winner_mentions = ", ".join(f"<@{w}>" for w in winners)
        action_text = "Reroll Winner" if is_reroll else "Giveaway Winner"
        if len(winners) > 1:
            action_text += "s"
        content = f"**Congratulations {winner_mentions}!**"
        embed = discord.Embed(
            title=f"<a:FallingPetals:1373169695934775387> {action_text}!",
            description=f"You won **{prize}**!\n\n<:dot:1479361908766281812> **Hosted by:** {host.mention if host else 'Unknown'}\n<:dot:1479361908766281812> **[Jump to Giveaway]({message_url})**\n\nContact the host to claim your prize!",
            color=0x000000,
        )
        return content, embed

class GiveawayAnalytics:
    @staticmethod
    def format_duration_pretty(seconds: int) -> str:
        if seconds < 60:
            return f"{seconds} second{'s' if seconds != 1 else ''}"
        if seconds < 3600:
            minutes = seconds // 60
            return f"{minutes} minute{'s' if minutes != 1 else ''}"
        if seconds < 86400:
            hours = seconds // 3600
            minutes = (seconds % 3600) // 60
            return f"{hours}h {minutes}m" if minutes > 0 else f"{hours} hour{'s' if hours != 1 else ''}"
        days = seconds // 86400
        hours = (seconds % 86400) // 3600
        return f"{days}d {hours}h" if hours > 0 else f"{days} day{'s' if days != 1 else ''}"

    @staticmethod
    def create_stats_embed(guild: discord.Guild, active_count: int, total_hosted: int, total_participants: int, most_popular_prize: Optional[str] = None) -> discord.Embed:
        embed = discord.Embed(title=f"Giveaway Statistics - {guild.name}", color=0x000000)
        stats_text = [
            f"**Active Giveaways:** {active_count}",
            f"**Total Hosted:** {total_hosted:,}",
            f"**Total Participants:** {total_participants:,}",
        ]
        if total_hosted > 0:
            stats_text.append(f"**Average Entries:** {total_participants / total_hosted:.1f}")
        if most_popular_prize:
            stats_text.append(f"**Most Popular Prize:** {most_popular_prize}")
        embed.description = "\n".join(stats_text)
        if guild.icon:
            embed.set_thumbnail(url=guild.icon.url)
        embed.timestamp = datetime.now(timezone.utc)
        return embed
