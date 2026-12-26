import discord
import datetime
import html
import re
from typing import Dict, Any
from utils.tickets import user_has_support_role

def format_message_content(content: str, guild: discord.Guild) -> str:
    if not content:
        return "<em>No text content</em>"
    content = html.escape(content)

    def replace_user_mention(match):
        user_id = int(match.group(1))
        member = guild.get_member(user_id)
        name = member.display_name if member else f"User({user_id})"
        return f'<span class="mention">@{html.escape(name)}</span>'

    def replace_channel_mention(match):
        channel_id = int(match.group(1))
        channel = guild.get_channel(channel_id)
        name = channel.name if channel else f"channel({channel_id})"
        return f'<span class="mention">#{html.escape(name)}</span>'

    def replace_role_mention(match):
        role_id = int(match.group(1))
        role = guild.get_role(role_id)
        name = role.name if role else f"role({role_id})"
        return f'<span class="mention">@{html.escape(name)}</span>'

    content = re.sub(r"&lt;@!?(\d+)&gt;", replace_user_mention, content)
    content = re.sub(r"&lt;#(\d+)&gt;", replace_channel_mention, content)
    content = re.sub(r"&lt;@&amp;(\d+)&gt;", replace_role_mention, content)
    content = re.sub(r"&lt;a?:(\w+):\d+&gt;", r":\1:", content)
    content = re.sub(r"&lt;t:(\d{1,11})(?::\w)?&gt;", lambda m: f"{datetime.datetime.fromtimestamp(int(m.group(1)), datetime.timezone.utc):%B %d, %Y at %I:%M %p UTC}", content)
    content = re.sub(r"^(?:#{1,3}|-#) ", "", content, flags=re.MULTILINE)
    content = re.sub(r"```(\w+)?\n?(.*?)```", lambda m: f'<div class="code-block">{m.group(2)}</div>', content, flags=re.DOTALL)
    content = re.sub(r"`([^`]+)`", r'<span class="inline-code">\1</span>', content)
    content = re.sub(r"\*\*(.*?)\*\*", r"<strong>\1</strong>", content)
    content = re.sub(r"\*(.*?)\*", r"<em>\1</em>", content)
    content = re.sub(r"__(.*?)__", r"<u>\1</u>", content)
    content = re.sub(r"~~(.*?)~~", r"<del>\1</del>", content)
    content = re.sub(r"(https?://[^\s<>\"']+)", r'<a href="\1" target="_blank" style="color: #00b0f4; text-decoration: underline;">\1</a>', content)
    return content

def component_text(components) -> str:
    """Text of a Components V2 message, whose ``content`` is always empty."""
    parts = []
    for component in components:
        if isinstance(component, discord.TextDisplay):
            parts.append(component.content)
        else:
            parts.append(component_text(getattr(component, "children", ())))
    return "\n".join(part for part in parts if part)

def format_duration(duration: datetime.timedelta) -> str:
    total_seconds = int(duration.total_seconds())
    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    minutes = (total_seconds % 3600) // 60
    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    return " ".join(parts) if parts else "< 1m"

async def generate_transcript(bot, channel: discord.TextChannel, ticket_info: Dict[str, Any] = None) -> str:
    messages = []
    participants = {}
    staff_members = set()

    async for message in channel.history(limit=None, oldest_first=True):
        messages.append(message)
        if message.author.id not in participants:
            is_staff = await user_has_support_role(bot, message.author) if isinstance(message.author, discord.Member) else False
            if is_staff:
                staff_members.add(message.author.id)
            participants[message.author.id] = {
                "user": message.author,
                "message_count": 0,
                "first_message": message.created_at,
                "last_message": message.created_at,
                "is_staff": is_staff,
                "is_bot": message.author.bot,
            }
        participants[message.author.id]["message_count"] += 1
        participants[message.author.id]["last_message"] = message.created_at

    creator = channel.guild.get_member(ticket_info["creator_id"]) if ticket_info and ticket_info.get("creator_id") else None
    claimer = channel.guild.get_member(ticket_info["claimer_id"]) if ticket_info and ticket_info.get("claimer_id") else None
    closer = channel.guild.get_member(ticket_info["closer_id"]) if ticket_info and ticket_info.get("closer_id") else None
    created_time = datetime.datetime.fromisoformat(ticket_info["created_at"]) if ticket_info and ticket_info.get("created_at") else channel.created_at
    closed_time = datetime.datetime.utcnow()
    duration = closed_time - created_time.replace(tzinfo=None) if created_time else datetime.timedelta(0)
    ticket_num = ticket_info["ticket_number"] if ticket_info else "Unknown"
    category = html.escape(ticket_info["category"]) if ticket_info and ticket_info.get("category") else "General"
    reason = html.escape((ticket_info or {}).get("reason") or "No reason provided")
    creator_name = html.escape(creator.display_name) if creator else "Unknown"
    claimer_name = html.escape(claimer.display_name) if claimer else "Unclaimed"
    closer_name = html.escape(closer.display_name) if closer else "System"

    msg_rows = []
    for i, message in enumerate(messages, 1):
        author = message.author
        is_staff = author.id in staff_members
        role_badge = '<span class="badge bot">BOT</span>' if author.bot else ('<span class="badge staff">STAFF</span>' if is_staff else '<span class="badge user">USER</span>')
        content = format_message_content(message.content or component_text(message.components), channel.guild)
        atts = "".join(f'<div><a href="{a.url}" target="_blank">{html.escape(a.filename)} ({a.size // 1024} KB)</a></div>' for a in message.attachments)
        embeds_html = "".join(
            f'<div class="embed"><strong>{html.escape(e.title or "")}</strong><div>{html.escape(e.description or "")}</div></div>'
            for e in message.embeds
            if e.title or e.description
        )
        msg_rows.append(
            f'<div class="msg" id="message-{i}">'
            f'<img class="avatar" src="{author.display_avatar.url}" alt="avatar">'
            f'<div class="body"><div class="meta"><strong>{html.escape(author.display_name)}</strong> {role_badge} '
            f'<span class="ts">#{i} • {message.created_at.strftime("%B %d, %Y at %I:%M %p UTC")}</span></div>'
            f'<div class="text">{content}</div>{atts}{embeds_html}</div></div>'
        )

    return (
        f"<!DOCTYPE html><html lang='en'><head><meta charset='UTF-8'>"
        f"<meta name='viewport' content='width=device-width,initial-scale=1.0'>"
        f"<title>Ticket #{ticket_num} - {html.escape(channel.guild.name)} Transcript</title>"
        f"<style>body{{font-family:system-ui,sans-serif;background:#0f1419;color:#fff;margin:0;padding:24px}}"
        f".header{{background:#1a1f29;padding:20px;border-radius:12px;margin-bottom:20px}}"
        f".msg{{display:flex;gap:12px;padding:12px;border-bottom:1px solid #252b37}}"
        f".avatar{{width:40px;height:40px;border-radius:50%}}"
        f".badge{{font-size:11px;padding:2px 6px;border-radius:4px;background:#5865f2}}"
        f".badge.staff{{background:#57f287;color:#000}}.badge.user{{background:#fee75c;color:#000}}"
        f".text{{white-space:pre-wrap}}.ts{{color:#8e9297;font-size:12px}}.code-block{{background:#1a1f29;padding:8px;border-radius:6px;font-family:monospace}}"
        f".inline-code{{background:#1a1f29;padding:2px 4px;border-radius:4px;font-family:monospace}}"
        f".mention{{background:rgba(88,101,242,.3);padding:1px 4px;border-radius:4px}}</style></head><body>"
        f"<div class='header'><h1>Ticket #{ticket_num} Transcript</h1>"
        f"<p>Server: {html.escape(channel.guild.name)} | Channel: #{html.escape(channel.name)} | Category: {category}</p>"
        f"<p>Creator: {creator_name} | Claimed By: {claimer_name} | Closed By: {closer_name} | Duration: {format_duration(duration)} | Messages: {len(messages)}</p>"
        f"<p>Reason: {reason}</p></div>"
        f"<div class='messages'>{''.join(msg_rows)}</div></body></html>"
    )
