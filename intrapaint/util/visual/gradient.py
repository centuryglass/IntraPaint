"""The shared gradient value type: kind, color stops, angle and spread, stored in `Cache` as JSON.

A gradient has no geometry of its own. `Gradient.brush` fits it to a target's bounding rect, so a tool fills any shape
with one click and the panel's angle sets the direction.
"""
import json
import logging
import math
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Any, Optional

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QGradient, QLinearGradient, QRadialGradient, QTransform

logger = logging.getLogger(__name__)

MIN_STOPS = 2


class GradientKind(Enum):
    """The gradient's shape."""
    LINEAR = 'linear'
    RADIAL = 'radial'
    CONICAL = 'conical'


class GradientSpread(Enum):
    """What a linear or radial gradient does past its ends."""
    PAD = 'pad'
    REPEAT = 'repeat'
    REFLECT = 'reflect'

    def qt_spread(self) -> QGradient.Spread:
        """Returns the matching `QGradient.Spread`."""
        return {GradientSpread.PAD: QGradient.Spread.PadSpread,
                GradientSpread.REPEAT: QGradient.Spread.RepeatSpread,
                GradientSpread.REFLECT: QGradient.Spread.ReflectSpread}[self]


GradientStop = tuple[float, QColor]


def _default_stops() -> tuple[GradientStop, ...]:
    return (0.0, QColor(0, 0, 0)), (1.0, QColor(255, 255, 255))


@dataclass(frozen=True, eq=True)
class Gradient:
    """A gradient that tools fit to their target's bounds. Instances are immutable: change one with `replace`.

    - `stops` holds at least `MIN_STOPS` `(position, color)` pairs, positions 0.0-1.0, in the order the user added them.
      Two stops can share a position.
    - While `follows_color_pair` is true, the stops' colors are ignored: painting uses the foreground at 0 and the
      background at 1 (`resolved_stops`).
    - `angle` is in degrees, counterclockwise on screen, with 0 running left to right. A linear gradient runs along it,
      and a conical one starts at it. A radial gradient ignores it.
    - `spread` doesn't apply to conical gradients.
    """
    kind: GradientKind = GradientKind.LINEAR
    stops: tuple[GradientStop, ...] = field(default_factory=_default_stops)
    follows_color_pair: bool = True
    angle: float = 0.0
    spread: GradientSpread = GradientSpread.PAD

    def __post_init__(self) -> None:
        if len(self.stops) < MIN_STOPS:
            raise ValueError(f'A gradient needs at least {MIN_STOPS} stops, got {len(self.stops)}')
        for position, color in self.stops:
            if not 0.0 <= position <= 1.0:
                raise ValueError(f'Stop position {position} is outside 0.0-1.0')
            if not color.isValid():
                raise ValueError('Stop color is invalid')

    def resolved_stops(self, foreground: QColor, background: QColor) -> list[GradientStop]:
        """Returns the stops to paint, sorted by position, with the color pair's colors while `follows_color_pair` is
        set."""
        if self.follows_color_pair:
            return [(0.0, QColor(foreground)), (1.0, QColor(background))]
        return sorted(((position, QColor(color)) for position, color in self.stops), key=lambda stop: stop[0])

    def frozen(self, foreground: QColor, background: QColor) -> 'Gradient':
        """Returns this gradient with its painted colors fixed in its stops and `follows_color_pair` off."""
        if not self.follows_color_pair:
            return self
        return replace(self, stops=tuple(self.resolved_stops(foreground, background)), follows_color_pair=False)

    def color_at(self, position: float, foreground: QColor, background: QColor) -> QColor:
        """Returns the color the gradient paints at a position from 0.0 to 1.0, before spread applies."""
        stops = self.resolved_stops(foreground, background)
        if position <= stops[0][0]:
            return QColor(stops[0][1])
        for (left_position, left_color), (right_position, right_color) in zip(stops, stops[1:]):
            if position <= right_position:
                span = right_position - left_position
                fraction = 0.0 if span <= 0.0 else (position - left_position) / span
                return QColor.fromRgbF(*(left + (right - left) * fraction for left, right in
                                         zip(left_color.getRgbF(), right_color.getRgbF())))
        return QColor(stops[-1][1])

    def linear_endpoints(self, bounds: QRectF) -> tuple[QPointF, QPointF]:
        """Returns where a linear gradient starts and ends within `bounds`: on the line through its center at `angle`,
        as far apart as the rect's projection onto that line, so the gradient spans the whole rect."""
        radians = math.radians(self.angle)
        direction = QPointF(math.cos(radians), -math.sin(radians))
        half_length = (abs(direction.x()) * bounds.width() + abs(direction.y()) * bounds.height()) / 2
        center = bounds.center()
        return center - direction * half_length, center + direction * half_length

    def brush(self, bounds: QRectF, foreground: QColor, background: QColor) -> QBrush:
        """Returns a brush that paints the gradient fitted to `bounds`, in the same logical coordinates.

        A radial gradient fills the ellipse inscribed in `bounds`, and a conical one turns around its center.
        """
        gradient: QGradient
        transform = QTransform()
        if self.kind == GradientKind.LINEAR:
            start, end = self.linear_endpoints(bounds)
            if start == end:
                end = start + QPointF(1.0, 0.0)
            gradient = QLinearGradient(start, end)
        elif self.kind == GradientKind.RADIAL:
            # A unit circle, scaled to the rect's ellipse:
            gradient = QRadialGradient(QPointF(0.0, 0.0), 1.0)
            center = bounds.center()
            transform.translate(center.x(), center.y())
            transform.scale(max(bounds.width() / 2, 0.5), max(bounds.height() / 2, 0.5))
        else:
            gradient = QConicalGradient(bounds.center(), self.angle)
        gradient.setSpread(self.spread.qt_spread())
        gradient.setStops(self.resolved_stops(foreground, background))
        brush = QBrush(gradient)
        brush.setTransform(transform)
        return brush

    def serialize(self) -> str:
        """Returns the gradient as a JSON string, for a gradient key in `Cache`. Equal gradients give equal strings."""
        return json.dumps({
            'kind': self.kind.value,
            'stops': [[float(position), color.name(QColor.NameFormat.HexArgb)] for position, color in self.stops],
            'follows_color_pair': self.follows_color_pair,
            'angle': float(self.angle),
            'spread': self.spread.value
        })

    @staticmethod
    def deserialize(serialized: str) -> 'Gradient':
        """Returns the gradient a `serialize` string describes.

        An empty string is the default gradient. A malformed one logs a warning and also returns the default, because
        the value comes from a hand-editable cache file.
        """
        if serialized == '':
            return Gradient()
        gradient = Gradient.try_deserialize(serialized)
        if gradient is None:
            logger.warning(f'Using the default gradient, could not read "{serialized}"')
            return Gradient()
        return gradient

    @staticmethod
    def try_deserialize(serialized: str) -> Optional['Gradient']:
        """Returns the gradient a `serialize` string describes, or None without logging if it is malformed or empty.
        Callers that read many values, such as the saved gradients, skip the bad ones quietly."""
        try:
            data: Any = json.loads(serialized)
            stops = []
            for position, color_str in data['stops']:
                color = QColor(color_str) if isinstance(color_str, str) else QColor()
                stops.append((float(position), color))
            angle = float(data['angle'])
            if not math.isfinite(angle):
                raise ValueError(f'angle {angle} is not finite')
            return Gradient(GradientKind(data['kind']), tuple(stops), bool(data['follows_color_pair']), angle,
                            GradientSpread(data['spread']))
        except (ValueError, TypeError, KeyError):
            return None
