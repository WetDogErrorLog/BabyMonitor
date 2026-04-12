"""
Lighting control stub for Mother Duck.

Future implementation: GPIO-driven night lights with PWM fading,
multiple channels (transistor/resistor circuits), configurable modes.
"""

from enum import Enum


class LightMode(Enum):
    OFF  = "off"
    DIM  = "dim"
    FULL = "full"
    FADE = "fade"


_current_mode = LightMode.OFF


def set_mode(mode: LightMode):
    global _current_mode
    _current_mode = mode
    # TODO: GPIO PWM implementation


def get_mode() -> LightMode:
    return _current_mode
