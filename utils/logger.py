import sys
import datetime
from typing import Optional
from enum import Enum

class LogLevel(Enum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"
    SYSTEM = "SYSTEM"

class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    BLACK = "\033[30m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    BRIGHT_BLACK = "\033[90m"
    BRIGHT_RED = "\033[91m"
    BRIGHT_GREEN = "\033[92m"
    BRIGHT_YELLOW = "\033[93m"
    BRIGHT_BLUE = "\033[94m"
    BRIGHT_MAGENTA = "\033[95m"
    BRIGHT_CYAN = "\033[96m"
    BRIGHT_WHITE = "\033[97m"
    BG_BLACK = "\033[40m"
    BG_RED = "\033[41m"
    BG_GREEN = "\033[42m"
    BG_YELLOW = "\033[43m"
    BG_BLUE = "\033[44m"
    BG_MAGENTA = "\033[45m"
    BG_CYAN = "\033[46m"
    BG_WHITE = "\033[47m"

class Symbols:
    SUCCESS = "✓"
    ERROR = "✗"
    WARNING = "⚠"
    INFO = "●"
    DEBUG = "◆"
    SYSTEM = "★"
    CRITICAL = "⚡"
    ARROW = "→"
    BULLET = "•"
    LOADING = "⟳"
    CHECK = "✔"
    CROSS = "✖"
    TOP_LEFT = "╔"
    TOP_RIGHT = "╗"
    BOTTOM_LEFT = "╚"
    BOTTOM_RIGHT = "╝"
    HORIZONTAL = "═"
    VERTICAL = "║"
    T_DOWN = "╦"
    T_UP = "╩"
    T_RIGHT = "╠"
    T_LEFT = "╣"
    CROSS_BOX = "╬"
    LIGHT_TOP_LEFT = "┌"
    LIGHT_TOP_RIGHT = "┐"
    LIGHT_BOTTOM_LEFT = "└"
    LIGHT_BOTTOM_RIGHT = "┘"
    LIGHT_HORIZONTAL = "─"
    LIGHT_VERTICAL = "│"

class AdvancedLogger:
    def __init__(self, bot_name: str = "YUNA"):
        self.bot_name = bot_name
        self.use_colors = True
        self.show_timestamps = True
        self.min_level = LogLevel.INFO

    def _get_timestamp(self) -> str:
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
        return now.strftime("%H:%M:%S")

    def _get_date_timestamp(self) -> str:
        now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=5, minutes=30)))
        return now.strftime("%Y-%m-%d %H:%M:%S IST")

    def _colorize(self, text: str, color: str) -> str:
        if not self.use_colors:
            return text
        return f"{color}{text}{Colors.RESET}"

    def _format_message(self, level: LogLevel, category: str, message: str, symbol: Optional[str] = None) -> str:
        level_config = {
            LogLevel.DEBUG: (Colors.BRIGHT_BLACK, Symbols.DEBUG),
            LogLevel.INFO: (Colors.BRIGHT_CYAN, Symbols.INFO),
            LogLevel.SUCCESS: (Colors.BRIGHT_GREEN, Symbols.SUCCESS),
            LogLevel.WARNING: (Colors.BRIGHT_YELLOW, Symbols.WARNING),
            LogLevel.ERROR: (Colors.BRIGHT_RED, Symbols.ERROR),
            LogLevel.CRITICAL: (Colors.BG_RED + Colors.BRIGHT_WHITE + Colors.BOLD, Symbols.CRITICAL),
            LogLevel.SYSTEM: (Colors.BRIGHT_MAGENTA, Symbols.SYSTEM),
        }
        color, default_symbol = level_config.get(level, (Colors.WHITE, Symbols.BULLET))
        sym = symbol if symbol else default_symbol
        parts = []
        if self.show_timestamps:
            parts.append(self._colorize(f"[{self._get_timestamp()}]", Colors.BRIGHT_BLACK))
        parts.append(self._colorize(f"{sym}", color + Colors.BOLD))
        if category:
            parts.append(self._colorize(f"[{category.upper():^12}]", color + Colors.BOLD))
        msg_color = Colors.WHITE if level != LogLevel.DEBUG else Colors.BRIGHT_BLACK
        parts.append(self._colorize(message, msg_color))
        return " ".join(parts)

    def debug(self, category: str, message: str):
        print(self._format_message(LogLevel.DEBUG, category, message))

    def info(self, category: str, message: str):
        print(self._format_message(LogLevel.INFO, category, message))

    def success(self, category: str, message: str):
        print(self._format_message(LogLevel.SUCCESS, category, message))

    def warning(self, category: str, message: str):
        print(self._format_message(LogLevel.WARNING, category, message))

    def error(self, category: str, message: str):
        print(self._format_message(LogLevel.ERROR, category, message), file=sys.stderr)

    def critical(self, category: str, message: str):
        print(self._format_message(LogLevel.CRITICAL, category, message), file=sys.stderr)

    def system(self, message: str):
        print(self._format_message(LogLevel.SYSTEM, "SYSTEM", message))

    def separator(self, char: str = "─", length: int = 80, color: str = Colors.BRIGHT_BLACK):
        print(self._colorize(char * length, color))

    def box(self, title: str, lines: list[str], color: str = Colors.BRIGHT_CYAN, width: int = 80):
        inner_width = width - 4
        print(self._colorize(f"{Symbols.TOP_LEFT}{Symbols.HORIZONTAL * (width - 2)}{Symbols.TOP_RIGHT}", color + Colors.BOLD))
        if title:
            print(self._colorize(f"{Symbols.VERTICAL} {title:^{inner_width}} {Symbols.VERTICAL}", color + Colors.BOLD))
            print(self._colorize(f"{Symbols.T_RIGHT}{Symbols.HORIZONTAL * (width - 2)}{Symbols.T_LEFT}", color + Colors.BOLD))
        for line in lines:
            clean_line = self._strip_ansi(line)
            padding_needed = inner_width - len(clean_line)
            padded_line = line + (" " * max(0, padding_needed))
            print(f"{self._colorize(Symbols.VERTICAL, color + Colors.BOLD)} {padded_line} {self._colorize(Symbols.VERTICAL, color + Colors.BOLD)}")
        print(self._colorize(f"{Symbols.BOTTOM_LEFT}{Symbols.HORIZONTAL * (width - 2)}{Symbols.BOTTOM_RIGHT}", color + Colors.BOLD))

    def _strip_ansi(self, text: str) -> str:
        import re
        return re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])").sub("", text)

    def startup_banner(self, bot_name: str, version: str = "2.0", guilds: int = 0, users: int = 0, prefix: str = "&"):
        width = 80
        banner_lines = [
            "",
            self._colorize("██╗   ██╗██╗   ██╗███╗   ██╗ █████╗ ", Colors.BRIGHT_MAGENTA + Colors.BOLD),
            self._colorize("╚██╗ ██╔╝██║   ██║████╗  ██║██╔══██╗", Colors.BRIGHT_MAGENTA + Colors.BOLD),
            self._colorize(" ╚████╔╝ ██║   ██║██╔██╗ ██║███████║", Colors.BRIGHT_CYAN + Colors.BOLD),
            self._colorize("  ╚██╔╝  ██║   ██║██║╚██╗██║██╔══██║", Colors.BRIGHT_CYAN + Colors.BOLD),
            self._colorize("   ██║   ╚██████╔╝██║ ╚████║██║  ██║", Colors.BRIGHT_BLUE + Colors.BOLD),
            self._colorize("   ╚═╝    ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═╝", Colors.BRIGHT_BLUE + Colors.BOLD),
            "",
            self._colorize("Advanced Discord Bot Framework", Colors.BRIGHT_WHITE + Colors.DIM),
            self._colorize("Powered by AeroX Development", Colors.BRIGHT_YELLOW),
            "",
            self._colorize("─" * 76, Colors.BRIGHT_BLACK),
            f"{self._colorize('Bot Name:', Colors.BRIGHT_CYAN)} {self._colorize(bot_name, Colors.BRIGHT_WHITE + Colors.BOLD)}",
            f"{self._colorize('Version:', Colors.BRIGHT_CYAN)} {self._colorize(version, Colors.BRIGHT_GREEN)}",
            f"{self._colorize('Default Prefix:', Colors.BRIGHT_CYAN)} {self._colorize(prefix, Colors.BRIGHT_YELLOW + Colors.BOLD)}",
            f"{self._colorize('Started At:', Colors.BRIGHT_CYAN)} {self._colorize(self._get_date_timestamp(), Colors.BRIGHT_WHITE)}",
            "",
        ]
        print("\n")
        self.box("YUNA BOT SYSTEM", banner_lines, Colors.BRIGHT_MAGENTA, width)
        print()

    def phase_start(self, phase_name: str):
        print()
        self.separator("═", 80, Colors.BRIGHT_BLUE)
        print(self._colorize(f"  {Symbols.LOADING} {phase_name.upper()}", Colors.BRIGHT_BLUE + Colors.BOLD))
        self.separator("═", 80, Colors.BRIGHT_BLUE)

    def phase_end(self, phase_name: str, success: bool = True):
        color = Colors.BRIGHT_GREEN if success else Colors.BRIGHT_RED
        symbol = Symbols.CHECK if success else Symbols.CROSS
        status = "COMPLETED" if success else "FAILED"
        print(self._colorize(f"  {symbol} {phase_name.upper()} - {status}", color + Colors.BOLD))
        self.separator("─", 80, Colors.BRIGHT_BLACK)

    def cog_loaded(self, cog_name: str, category: str = "COG"):
        formatted_name = self._colorize(cog_name, Colors.BRIGHT_WHITE + Colors.BOLD)
        print(self._format_message(LogLevel.SUCCESS, category, f"Loaded {formatted_name}", Symbols.CHECK))

    def cog_failed(self, cog_name: str, error: str, category: str = "COG"):
        formatted_name = self._colorize(cog_name, Colors.BRIGHT_RED + Colors.BOLD)
        print(self._format_message(LogLevel.ERROR, category, f"Failed to load {formatted_name}: {error}", Symbols.CROSS), file=sys.stderr)

    def db_initialized(self, db_name: str):
        formatted_db = self._colorize(db_name, Colors.BRIGHT_GREEN + Colors.BOLD)
        print(self._format_message(LogLevel.SUCCESS, "DATABASE", f"Initialized {formatted_db}", Symbols.CHECK))

    def stats_box(self, title: str, stats: dict[str, any], color: str = Colors.BRIGHT_GREEN):
        lines = [f"{self._colorize(f'{k}:', Colors.BRIGHT_CYAN)} {self._colorize(str(v), Colors.BRIGHT_WHITE + Colors.BOLD)}" for k, v in stats.items()]
        print()
        self.box(title, lines, color, 80)
        print()

    def command_sync(self, count: int):
        formatted_count = self._colorize(str(count), Colors.BRIGHT_GREEN + Colors.BOLD)
        print(self._format_message(LogLevel.SUCCESS, "COMMANDS", f"Synced {formatted_count} slash commands", Symbols.CHECK))

    def shard_ready(self, shard_id: int, guild_count: int = 0):
        shard_str = self._colorize(f"Shard #{shard_id}", Colors.BRIGHT_CYAN + Colors.BOLD)
        guild_str = f" ({guild_count} guilds)" if guild_count > 0 else ""
        print(self._format_message(LogLevel.SUCCESS, "SHARD", f"{shard_str} is ready{guild_str}", Symbols.CHECK))

    def final_ready(self, bot_user: str):
        width = 80
        ready_lines = [
            "",
            self._colorize(f"✓ {bot_user} IS NOW ONLINE AND READY!", Colors.BRIGHT_GREEN + Colors.BOLD),
            "",
            self._colorize("All systems operational • Monitoring events • Ready to serve", Colors.BRIGHT_WHITE),
            "",
        ]
        print()
        self.box("SYSTEM STATUS", ready_lines, Colors.BRIGHT_GREEN, width)
        print()

logger = AdvancedLogger("YUNA")
