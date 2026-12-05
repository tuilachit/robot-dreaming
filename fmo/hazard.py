"""Causal fall warning for the 50 Hz balance sensor. Create one detector per walk."""

from collections import deque

import numpy as np

SIGNALS = ("side_speed", "v_forward", "tilt", "tilt_rate")
RATE_HZ = 50
WINDOW = 10
HIDDEN = 8
HORIZON_S = 1.0
SPEC = {
    "kind": "sensed_fall_v1",
    "signals": list(SIGNALS),
    "rate_hz": RATE_HZ,
    "window": WINDOW,
    "horizon_s": HORIZON_S,
}


class SensorWindow:
    """Flatten the last ten real readings, oldest first. A missing tick clears history."""

    def __init__(self):
        self.values = deque(maxlen=WINDOW)
        self.last_t = None

    def update(self, t_s, sensed):
        row = tuple(float(sensed[key]) for key in SIGNALS)
        if not np.isfinite(t_s) or t_s < 0 or not np.isfinite(row).all():
            raise ValueError("Invalid sensor reading or timestamp")
        if self.last_t is not None:
            dt = t_s - self.last_t
            if dt <= 0:
                raise ValueError("Sensor timestamps must increase")
            if abs(dt - 1 / RATE_HZ) > 0.003:
                self.values.clear()
        self.last_t = t_s
        self.values.append(row)
        if len(self.values) == WINDOW:
            return np.asarray(self.values).ravel()
        return None


def probability(x, mean, scale, w1, b1, w2, b2):
    hidden = np.tanh(((x - mean) / scale) @ w1 + b1)
    return 1 / (1 + np.exp(-np.clip(hidden @ w2 + b2, -60, 60)))


class FallDetector:
    def __init__(self, weights):
        if any(weights.get(key) != value for key, value in SPEC.items()):
            raise ValueError("Unsupported fall detector specification")
        width = WINDOW * len(SIGNALS)
        self.params = []
        for key, shape in (
            ("mean", (width,)),
            ("scale", (width,)),
            ("w1", (width, HIDDEN)),
            ("b1", (HIDDEN,)),
            ("w2", (HIDDEN,)),
            ("b2", ()),
        ):
            value = np.asarray(weights[key], dtype=float)
            if (
                value.shape != shape
                or not np.isfinite(value).all()
                or (key == "scale" and (value <= 0).any())
            ):
                raise ValueError(f"Invalid detector parameter {key}")
            self.params.append(value)
        self.threshold = float(weights["threshold"])
        if not 0 <= self.threshold <= 1:
            raise ValueError("Invalid alarm threshold")
        self.history = SensorWindow()

    def update(self, t_s, sensed):
        """Return a risk score, or None during warm-up. A score > threshold fires."""
        x = self.history.update(t_s, sensed)
        return None if x is None else float(probability(x, *self.params))
