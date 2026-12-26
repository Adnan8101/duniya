import re
from typing import Any, Optional

_TOPIC = re.compile(r"\s*-\s*Topic\s*$", re.IGNORECASE)
_YT_THUMB = re.compile(r"vi/([^/]+)/")
_SLEEP = re.compile(r"^(\d+)(m|h)$", re.IGNORECASE)
# Lavalink reports live streams with the largest 64-bit integer as their length.
_LIVE = 1 << 53
_CORE_NOISE = re.compile(r"official|video|audio|lyric|lyrics|music|song|full|hd|4k|8k|version|remix|edit|remaster", re.IGNORECASE)

def convert_time(duration: Optional[int]) -> str:
    duration = int(duration or 0)
    if duration >= _LIVE:
        return "LIVE"
    seconds = (duration // 1000) % 60
    minutes = (duration // 60000) % 60
    hours = duration // 3600000
    if duration < 3600000:
        return f"{minutes:02d}:{seconds:02d}"
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"

def format_duration(ms: Optional[int]) -> str:
    if not ms:
        return "Unknown"
    if ms >= _LIVE:
        return "LIVE"
    seconds = int(ms) // 1000
    minutes = seconds // 60
    hours = minutes // 60
    if hours > 0:
        return f"{hours}:{minutes % 60:02d}:{seconds % 60:02d}"
    return f"{minutes}:{seconds % 60:02d}"

def format_saved_duration(value: Any) -> str:
    if not value or value == "Unknown":
        return "Unknown"
    if isinstance(value, str) and ":" in value:
        return value
    try:
        duration = int(value)
    except (TypeError, ValueError):
        return "Unknown"
    if duration >= _LIVE:
        return "LIVE"
    seconds = (duration // 1000) % 60
    minutes = (duration // 60000) % 60
    hours = duration // 3600000
    if hours > 0:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"

def format_clock(ms: int) -> str:
    total = int(ms) // 1000
    return f"{total // 60}:{total % 60:02d}"

def clean_author(author: Optional[str], max_length: Optional[int] = None, default: str = "Unknown Artist") -> str:
    if not author:
        return default
    cleaned = _TOPIC.sub("", author).strip()
    if max_length and len(cleaned) > max_length:
        return cleaned[:max_length] + "..."
    return cleaned

def truncate(text: Optional[str], max_length: int, default: str = "Unknown Title") -> str:
    if not text:
        return default
    return text if len(text) <= max_length else text[:max_length] + "..."

def clean_thumbnail(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    if "i.ytimg.com" in url or "img.youtube.com" in url:
        match = _YT_THUMB.search(url)
        if match:
            return f"https://i.ytimg.com/vi/{match.group(1)}/maxresdefault.jpg"
    return url

def link(text: str, url: Optional[str]) -> str:
    return f"[{text}]({url})" if url else text

_MS = re.compile(
    r"^(-?(?:\d+)?\.?\d+) *(milliseconds?|msecs?|ms|seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h|days?|d|weeks?|w|years?|yrs?|y)?$",
    re.IGNORECASE,
)
_MS_UNITS = {"y": 31557600000, "w": 604800000, "d": 86400000, "h": 3600000, "m": 60000, "s": 1000}

def ms(value: str) -> Optional[float]:
    if not value or len(value) > 100:
        return None
    match = _MS.match(value)
    if not match:
        return None
    amount = float(match.group(1))
    unit = (match.group(2) or "ms").lower()
    if unit.startswith(("ms", "msec", "millisecond")):
        return amount
    return amount * _MS_UNITS[unit[0]]

def parse_seek(value: str) -> Optional[float]:
    value = value or ""
    if re.fullmatch(r"\d+", value):
        return int(value) * 1000
    if re.fullmatch(r"\d+:\d+", value):
        minutes, seconds = map(int, value.split(":"))
        return (minutes * 60 + seconds) * 1000
    if re.fullmatch(r"\d+:\d+:\d+", value):
        hours, minutes, seconds = map(int, value.split(":"))
        return (hours * 3600 + minutes * 60 + seconds) * 1000
    return ms(value)

def js_parse_int(value) -> Optional[int]:
    match = re.match(r"^\s*([+-]?\d+)", str(value))
    return int(match.group(1)) if match else None

def js_parse_float(value) -> Optional[float]:
    match = re.match(r"^\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)", str(value))
    return float(match.group(1)) if match else None

def js_number(value) -> Optional[float]:
    text_value = str(value).strip()
    if text_value == "":
        return 0.0
    if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", text_value):
        return float(text_value)
    if re.fullmatch(r"0[xX][0-9a-fA-F]+", text_value):
        return float(int(text_value, 16))
    if re.fullmatch(r"0[bB][01]+", text_value):
        return float(int(text_value, 2))
    if re.fullmatch(r"0[oO][0-7]+", text_value):
        return float(int(text_value, 8))
    return None

def js_str(number) -> str:
    if isinstance(number, float) and number.is_integer():
        return str(int(number))
    return str(number)

def parse_sleep(value: str) -> Optional[int]:
    match = _SLEEP.match((value or "").strip())
    if not match:
        return None
    amount = int(match.group(1))
    return amount if match.group(2).lower() == "m" else amount * 60

def progress_bar(position: int, duration: int, length: int = 30) -> str:
    ratio = min(max(position / duration, 0), 1) if duration else 0
    filled = int(length * ratio)
    return "─" * filled + "○" + "─" * (length - filled)

def percent(position: int, duration: int) -> int:
    return int(min(max(position / duration, 0), 1) * 100) if duration else 0

def core_name(title: str) -> str:
    core = (title or "").lower()
    core = re.sub(r"\(.*?\)", "", core)
    core = re.sub(r"\[.*?\]", "", core)
    core = _CORE_NOISE.sub("", core)
    core = re.sub(r"[^a-z0-9\s]", "", core)
    return re.sub(r"\s+", " ", core).strip()

def is_similar_title(first: str, second: str) -> bool:
    a, b = core_name(first), core_name(second)
    if a == b:
        return True
    if len(a) > 3 and len(b) > 3 and (a in b or b in a):
        return True
    words_a = [w for w in a.split(" ") if len(w) > 2]
    words_b = [w for w in b.split(" ") if len(w) > 2]
    if not words_a or not words_b:
        return a == b
    common = [w for w in words_a if w in words_b]
    return len(common) / max(len(words_a), len(words_b)) > 0.6

def strip_brackets(title: str) -> str:
    return re.sub(r"\[.*?\]", "", re.sub(r"\(.*?\)", "", title or "")).strip()

def pages(total: int, per_page: int) -> int:
    return max((total + per_page - 1) // per_page, 1)

def plural(count: int, word: str) -> str:
    return f"{word}{'' if count == 1 else 's'}"
