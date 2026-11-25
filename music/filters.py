from typing import Callable, Optional

import wavelink

def _eq(*bands) -> Callable[[wavelink.Filters], None]:
    return lambda f: f.equalizer.set(bands=[{"band": band, "gain": gain} for band, gain in bands])

def _timescale(speed: float, pitch: float, rate: float = 1.0) -> Callable[[wavelink.Filters], None]:
    return lambda f: f.timescale.set(speed=speed, pitch=pitch, rate=rate)

def _combine(*steps) -> Callable[[wavelink.Filters], None]:
    def apply(f: wavelink.Filters) -> None:
        for step in steps:
            step(f)
    return apply

FILTERS = {
    "clear": ("Reset Filters", None),
    "8d": ("8D Audio", lambda f: f.rotation.set(rotation_hz=0.2)),
    "bass": ("BassBoost", _eq((0, 0.3), (1, 0.25), (2, 0.2), (3, 0.1))),
    "deepbass": ("Deep Bass", _eq((0, 0.6), (1, 0.5), (2, 0.4), (3, 0.3), (4, 0.2))),
    "treble": ("Treble Boost", _eq((10, 0.3), (11, 0.35), (12, 0.4), (13, 0.45))),
    "nightcore": ("NightCore", _timescale(1.15, 1.2)),
    "daycore": ("Daycore", _timescale(0.85, 0.85)),
    "slowed": ("Slowed + Reverb", _timescale(0.88, 0.9)),
    "vaporwave": ("Vaporwave", _combine(_timescale(0.8, 0.8), lambda f: f.tremolo.set(depth=0.3, frequency=10))),
    "chipmunk": ("Chipmunk", _timescale(1.3, 1.3)),
    "karaoke": ("Karaoke", lambda f: f.karaoke.set(level=1.0, mono_level=1.0, filter_band=220.0, filter_width=100.0)),
    "soft": ("Soft", lambda f: f.low_pass.set(smoothing=20.0)),
    "china": ("China", _timescale(0.75, 1.25, 1.25)),
    "vibrato": ("Vibrato", lambda f: f.vibrato.set(frequency=4.0, depth=0.75)),
}

def build_filters(name: str) -> Optional[wavelink.Filters]:
    _, apply = FILTERS[name]
    if apply is None:
        return None
    filters = wavelink.Filters()
    apply(filters)
    return filters
