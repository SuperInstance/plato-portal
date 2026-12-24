"""Numbers over time: a setpoint, a stand-in sensor, an average, an alarm, a controller."""

from __future__ import annotations

import math
from collections import deque
from typing import Any

from ..rig import REQUIRED, Part, RigError


class Value(Part):
    """Holds something, and says it again when it changes: a setpoint, a name."""

    outputs = ("out",)
    settings = {"value": REQUIRED}

    def setup(self) -> None:
        self._said = False

    def set(self, value: Any) -> None:
        self.value, self._said = value, False

    def step(self) -> dict[str, Any] | None:
        if self._said:
            return None
        self._said = True
        return {"out": self.value}


class Wave(Part):
    """Goes up and down between two numbers. It stands in for a sensor you do not have yet."""

    outputs = ("out",)
    settings = {"low": 0.0, "high": 1.0, "period": 10.0}

    def setup(self) -> None:
        if self.period <= 0:
            raise RigError("period must be more than 0 seconds")

    def start(self) -> None:
        self._began = self.now

    def step(self) -> dict[str, float]:
        turn = 2 * math.pi * (self.now - self._began) / self.period
        return {"out": self.low + (self.high - self.low) * (1 - math.cos(turn)) / 2}


class Mean(Part):
    """The average of the last few values."""

    inputs = ("value",)
    outputs = ("out",)
    settings = {"window": 5}

    def setup(self) -> None:
        if not isinstance(self.window, int) or self.window < 1:
            raise RigError("window must be a whole number from 1")
        self._last: deque[float] = deque(maxlen=self.window)

    def step(self, value: float) -> dict[str, float]:
        self._last.append(float(value))
        return {"out": sum(self._last) / len(self._last)}


class Threshold(Part):
    """Speaks up when a number crosses a line, and again when it is back.

    ``back`` is where it counts as back. A little away from the line, so that a
    number that trembles on it does not ring all day.
    """

    inputs = ("value",)
    outputs = ("crossed", "back")
    settings = {"above": None, "below": None, "back": None}

    def setup(self) -> None:
        if (self.above is None) == (self.below is None):
            raise RigError("set above or below, one of the two")
        line = self.above if self.above is not None else self.below
        home = line if self.back is None else self.back
        if (home > line) if self.above is not None else (home < line):
            raise RigError("back must not be beyond the line")
        self._line, self._home, self._over = line, home, False

    def step(self, value: float) -> dict[str, float] | None:
        up = self.above is not None
        if not self._over and (value > self._line if up else value < self._line):
            self._over = True
            return {"crossed": value}
        # Up to and with the home mark; when that is the line itself, the
        # value is on the good side of it by not being over.
        if self._over and (value <= self._home if up else value >= self._home):
            self._over = False
            return {"back": value}
        return None


class Pid(Part):
    """Steers something towards a target: how far off, for how long, how fast it changes.

    The output stays between ``low`` and ``high``. While it is held there the
    sum of past errors is not added to, or it would overshoot for a long time.
    """

    inputs = ("value", "target")
    outputs = ("out",)
    settings = {"kp": 1.0, "ki": 0.0, "kd": 0.0, "low": 0.0, "high": 1.0}

    def setup(self) -> None:
        if self.low >= self.high:
            raise RigError("low must be less than high")
        self._sum = 0.0
        self._last: tuple[float, float] | None = None

    def step(self, value: float, target: float) -> dict[str, float]:
        error = target - value
        elapsed = self.now - self._last[0] if self._last else 0.0
        # From the value and not the error, so that a new target gives no kick.
        rate = (value - self._last[1]) / elapsed if self._last and elapsed > 0 else 0.0
        total = self._sum + self.ki * error * elapsed
        out = self.kp * error + total - self.kd * rate
        held = min(max(out, self.low), self.high)
        if out == held or (out > held) != (error > 0):
            self._sum = total
        self._last = (self.now, value)
        return {"out": held}
