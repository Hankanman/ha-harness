"""Synthetic sensor history for a throwaway instance.

Who was where comes from the household (or, without one, from each area's
routine); each sensor then reports it as that kind of sensor would, faults
and all (``sensors``), and the room's air follows (``environment``).
``generate`` puts it together.
"""

from .build import generate, run_states
from .model import SAMPLE_INTERVAL, SLOTS_PER_DAY, STEP, AreaHistory, Run, SensorHistory
from .sensors.appliances import _appliance_runs, _switched_on
from .sensors.fixtures import _door_runs
from .sensors.furniture import (
    DESK_MIN_AWAY,
    DESK_MIN_SEATED,
    DESK_MISSED_MIN,
    DESK_ONSET_LAG_SECONDS,
    _desk_runs,
    _pad_runs,
    _seat_runs,
)
from .sensors.numeric import _wifi_samples
from .sensors.presence import (
    PET_MMWAVE_CHANCE,
    PET_PIR_CHANCE,
    PET_TRIGGERS_PER_SECOND,
    PIR_ENTRY_LATENCY_SECONDS,
)
from .signals import _overlap_seconds, _presence_at

__all__ = [
    "DESK_MIN_AWAY",
    "DESK_MIN_SEATED",
    "DESK_MISSED_MIN",
    "DESK_ONSET_LAG_SECONDS",
    "PET_MMWAVE_CHANCE",
    "PET_PIR_CHANCE",
    "PET_TRIGGERS_PER_SECOND",
    "PIR_ENTRY_LATENCY_SECONDS",
    "SAMPLE_INTERVAL",
    "SLOTS_PER_DAY",
    "STEP",
    "AreaHistory",
    "Run",
    "SensorHistory",
    "_appliance_runs",
    "_desk_runs",
    "_door_runs",
    "_overlap_seconds",
    "_pad_runs",
    "_presence_at",
    "_seat_runs",
    "_switched_on",
    "_wifi_samples",
    "generate",
    "run_states",
]
