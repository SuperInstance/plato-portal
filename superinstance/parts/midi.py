"""Numbers over time, as a MIDI file any music program can open.

A snapshot, not the rig: names, wires and exact values stay behind. Values are
squeezed into 0 to 127, and sound is only one way to look at them.
"""

from __future__ import annotations

from pathlib import Path

from ..rig import REQUIRED, Part, RigError

TICKS = 480  # to a quarter note
TEMPO = 500_000  # microseconds to a quarter note: 120 to the minute


class MidiFile(Part):
    """Writes each input as a controller curve on a track of its own.

    ``tracks`` gives the inputs and the range of each:
    ``{"shoulder": [-45, 45], "light": [0, 1]}``. The file is written when the
    rig stops.
    """

    settings = {"path": REQUIRED, "tracks": REQUIRED, "controller": 1}
    fresh = True

    def setup(self) -> None:
        if not self.tracks:
            raise RigError("tracks is empty")
        for name, span in self.tracks.items():
            if not (isinstance(span, (list, tuple)) and len(span) == 2 and span[0] < span[1]):
                raise RigError(f"the range of {name} should be [low, high]")
        self.optional = tuple(self.tracks)  # type: ignore[misc]
        self._events: dict[str, list[tuple[float, int]]] = {name: [] for name in self.tracks}

    def start(self) -> None:
        self._began = self.now

    def step(self, **values: float) -> None:
        for name, value in values.items():
            low, high = self.tracks[name]
            level = round(127 * (min(max(value, low), high) - low) / (high - low))
            events = self._events[name]
            if not events or events[-1][1] != level:
                events.append((self.now - self._began, level))

    def stop(self) -> None:
        tracks = [_track([(0, b"\xff\x51\x03" + TEMPO.to_bytes(3, "big"))])]
        for i, (name, events) in enumerate(self._events.items()):
            title = name.encode()
            # 16 channels, and more tracks than that share them: the tracks
            # stay apart, which is what a music program shows.
            control = bytes([0xB0 | i % 16, self.controller])
            tracks.append(
                _track(
                    [(0, b"\xff\x03" + _length(len(title)) + title)]
                    + [
                        (round(at * 1_000_000 / TEMPO * TICKS), control + bytes([level]))
                        for at, level in events
                    ]
                )
            )
        numbers = ((6, 4), (1, 2), (len(tracks), 2), (TICKS, 2))
        head = b"MThd" + b"".join(n.to_bytes(size, "big") for n, size in numbers)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.path).write_bytes(head + b"".join(tracks))


def _track(events: list[tuple[int, bytes]]) -> bytes:
    body, last = b"", 0
    for at, event in events:
        body += _length(at - last) + event
        last = at
    body += b"\x00\xff\x2f\x00"
    return b"MTrk" + len(body).to_bytes(4, "big") + body


def _length(n: int) -> bytes:
    """MIDI's own way to write a number: seven bits to a byte."""
    out = [n & 0x7F]
    while n := n >> 7:
        out.append(n & 0x7F | 0x80)
    return bytes(reversed(out))
