import asyncio
import random
import time
from typing import Iterable, Optional

import wavelink

from .filters import FILTERS, build_filters
from .settings import HISTORY_LIMIT

LOOP_LABELS = {"none": "Disabled", "track": "Track Loop", "queue": "Queue Loop"}

class TrackQueue:
    def __init__(self) -> None:
        self._items: list = []

    def __len__(self) -> int:
        return len(self._items)

    def __iter__(self):
        return iter(list(self._items))

    def __getitem__(self, index):
        return self._items[index]

    def __bool__(self) -> bool:
        return bool(self._items)

    def add(self, tracks) -> None:
        if isinstance(tracks, (list, tuple)):
            self._items.extend(tracks)
        else:
            self._items.append(tracks)

    def unshift(self, track) -> None:
        self._items.insert(0, track)

    def pop_next(self):
        return self._items.pop(0) if self._items else None

    def pop(self, index: int):
        return self._items.pop(index)

    def remove_many(self, indexes: Iterable[int]) -> list:
        removed = []
        for index in sorted(set(indexes), reverse=True):
            if 0 <= index < len(self._items):
                removed.append(self._items.pop(index))
        return removed

    def remove_items(self, tracks: Iterable) -> list:
        wanted = {id(track) for track in tracks}
        return self.remove_many([i for i, track in enumerate(self._items) if id(track) in wanted])

    def drop_first(self, count: int) -> None:
        del self._items[:max(count, 0)]

    def find(self, identifier: str) -> int:
        for index, track in enumerate(self._items):
            if track.identifier == identifier:
                return index
        return -1

    def move_to_front(self, index: int):
        track = self._items.pop(index)
        self._items.insert(0, track)
        return track

    def clear(self) -> int:
        count = len(self._items)
        self._items.clear()
        return count

    def shuffle(self) -> None:
        random.shuffle(self._items)

class PlayerState:
    def __init__(self) -> None:
        self.tracks = TrackQueue()
        self.text_channel_id: Optional[int] = None
        self.loop = "none"
        self.autoplay = False
        self.history: list = []
        self.np_message = None
        self.np_view = None
        self.np_token: Optional[object] = None
        self.speed = 1.0
        self.filter_name = "None"
        self.started = False
        self.closed = False
        self.recovery: Optional[asyncio.Future] = None
        self.empty_processed = False
        self.destroy_on_failure = False
        self.paused_by_alone = False
        # What the audio server last reported, used to rebuild the player after it restarts.
        self.now_playing = None
        self.server_position = 0
        self.stalled_track: Optional[str] = None
        self.going_back = False
        self.autoplay_owner: Optional[int] = None
        self.sleep_end: Optional[float] = None
        self.monitor_started = time.time()
        self.last_activity: Optional[float] = None
        self.last_position: Optional[int] = None
        self.last_position_at: Optional[float] = None
        self.tasks: dict = {}

    def touch(self) -> None:
        self.last_activity = time.time()

    def idle_for(self) -> float:
        return time.time() - (self.last_activity or self.monitor_started)

    def record_history(self, track) -> None:
        if self.history and self.history[-1]["uri"] == track.uri:
            return
        self.history.append({
            "title": track.title,
            "author": track.author,
            "uri": track.uri,
            "length": track.length,
            "identifier": track.identifier,
        })
        del self.history[:-HISTORY_LIMIT]

    def requeue(self, track, reason: str) -> None:
        if reason in ("loadFailed", "cleanup", "replaced"):
            return
        if self.loop == "track":
            if reason == "finished":  # a skip ("stopped") moves on instead of replaying
                self.tracks.unshift(track)
        elif self.loop == "queue":
            self.tracks.add(track)

    def schedule(self, name: str, coro) -> asyncio.Task:
        self.cancel(name)
        task = asyncio.create_task(coro)
        self.tasks[name] = task
        task.add_done_callback(lambda done: self.tasks.pop(name, None) if self.tasks.get(name) is done else None)
        return task

    def cancel(self, name: str) -> None:
        task = self.tasks.pop(name, None)
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()

    def has_task(self, name: str) -> bool:
        task = self.tasks.get(name)
        return bool(task and not task.done())

    def cancel_all(self) -> None:
        for name in list(self.tasks):
            self.cancel(name)

class MusicPlayer(wavelink.Player):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.data = PlayerState()
        self.autoplay = wavelink.AutoPlayMode.disabled
        self.inactive_timeout = None

    @property
    def tracks(self) -> TrackQueue:
        return self.data.tracks

    @property
    def active(self) -> bool:
        return self.current is not None

    async def apply_speed(self, speed: float) -> None:
        filters = self.filters
        filters.timescale.set(speed=speed)
        await self.set_filters(filters)
        self.data.speed = speed

    async def apply_filter(self, name: str) -> None:
        filters = build_filters(name) or wavelink.Filters()
        own_speed = filters.timescale.payload.get("speed")
        if name != "clear" and own_speed is None and self.data.speed != 1.0:
            own_speed = self.data.speed
            filters.timescale.set(speed=own_speed)
        await self.set_filters(filters)
        self.data.speed = own_speed or 1.0
        self.data.filter_name = "None" if name == "clear" else FILTERS[name][0]
