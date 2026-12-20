"""
Brush implementing smudge tool operations.

A smudge stroke is a chain of one-pixel steps. Each step samples the layer under the last step, at its own brush
size so the sample matches its mask when pressure changes the size, and mixes that sample into the layer as
dest * (1 - mask) + sample * mask, so every step depends on the one before it.
Mixing a color with itself changes neither its color nor its alpha. Input is buffered and drawn in batches
from a timer, so the cost of a stroke is the number of steps times the cost of the compositing operations.

Steps composite in a 16-bit-per-channel copy of the layer that lasts for the whole stroke, and each batch copies its
changes back to the 8-bit layer image. Rounding every step to 8 bits shifts the color of paint picked up from nearly
transparent pixels.

With a `sample_source`, steps sample from a second 16-bit working image, the stroke's composite, and mix that sample
into both the composite and the layer copy. The composite is loaded from the sample source only where a batch reaches,
and it extends past the layer to the source's bounds, so a stroke carries merged content across areas the layer
doesn't cover. It matches the visible image only while the layer has normal blending at full opacity and nothing
above it covers the stroke.
"""
from typing import Optional

from PySide6.QtCore import Qt, QPoint, QPointF, QTimer, QRect
from PySide6.QtGui import QPainter, QImage, QColor, QRegion

from intrapaint.image.brush.layer_brush import LayerBrush, draw_buffered_input
from intrapaint.image.brush.qt_paint_brush import QtPaintBrush
from intrapaint.image.brush.sample_source import SampleSource
from intrapaint.image.layers.image_layer import ImageLayer
from intrapaint.util.math_utils import clamp
from intrapaint.util.visual.image_utils import create_transparent_image

PAINT_BUFFER_DELAY_MS = 50
INITIAL_POINTS_PER_DRAW = 64

# Format of the stroke's working copy of the layer, and of the samples carried between steps:
SMUDGE_FORMAT = QImage.Format.Format_RGBA64_Premultiplied


class SmudgeBrush(LayerBrush):
    """Smudges image layer content along brush strokes."""

    def __init__(self, layer: Optional[ImageLayer] = None) -> None:
        super().__init__(layer)
        self._opacity = 1.0
        self._hardness = 1.0
        self._last_point: Optional[QPointF] = None
        # Bounds of the last smudge point drawn this stroke, where the next point takes its sample:
        self._last_point_rect: Optional[QRect] = None
        # SMUDGE_FORMAT copy of the layer image, kept for the whole stroke so that how input is split into draws
        # can't change the result. Other changes to the layer image mid-stroke are overwritten wherever the stroke
        # draws next.
        self._smudge_image = QImage()
        # SMUDGE_FORMAT image each step samples from and mixes into, in layer-local coordinates offset by
        # _composite_bounds.topLeft(). Without a sample source it is _smudge_image itself.
        self._composite_image = QImage()
        self._composite_bounds = QRect()
        # Layer-local area of _composite_image loaded from the sample source. Steps only read and write inside it.
        self._composite_loaded = QRegion()
        self._input_buffer: list['_SmudgePoint'] = []
        self._buffer_timer = QTimer()
        self._buffer_timer.setSingleShot(True)
        self._buffer_timer.timeout.connect(self._draw_buffered_events)
        self._points_per_draw = INITIAL_POINTS_PER_DRAW
        self._mask_cache = QImage()
        self._mask_cache_key: Optional[tuple[int, float, float, bool]] = None
        self._pressure_size = True
        self._pressure_opacity = False
        self._pressure_hardness = False
        self._antialiasing = True

    @property
    def opacity(self) -> float:
        """Access the brush opacity fraction."""
        return self._opacity

    @opacity.setter
    def opacity(self, opacity: float) -> None:
        self._opacity = float(clamp(opacity, 0.0, 1.0))

    @property
    def hardness(self) -> float:
        """Access the brush hardness fraction."""
        return self._hardness

    @hardness.setter
    def hardness(self, hardness: float) -> None:
        self._hardness = float(clamp(hardness, 0.0, 1.0))

    @property
    def pressure_size(self) -> bool:
        """Access whether pressure data controls brush size."""
        return self._pressure_size

    @pressure_size.setter
    def pressure_size(self, pressure_sets_size: bool) -> None:
        self._pressure_size = pressure_sets_size

    @property
    def pressure_opacity(self) -> bool:
        """Access whether pressure data controls brush opacity."""
        return self._pressure_opacity

    @pressure_opacity.setter
    def pressure_opacity(self, pressure_sets_opacity: bool) -> None:
        self._pressure_opacity = pressure_sets_opacity

    @property
    def pressure_hardness(self) -> bool:
        """Access whether pressure data controls brush hardness."""
        return self._pressure_hardness

    @pressure_hardness.setter
    def pressure_hardness(self, pressure_sets_hardness: bool) -> None:
        self._pressure_hardness = pressure_sets_hardness

    @property
    def antialiasing(self) -> bool:
        """Access whether antialiasing is applied to brush strokes."""
        return self._antialiasing

    @antialiasing.setter
    def antialiasing(self, antialias: bool) -> None:
        self._antialiasing = antialias

    def start_stroke(self) -> None:
        """Finish any stroke in progress, then clear tracked stroke data before starting a new stroke."""
        if self.drawing:
            self.end_stroke()
        self._last_point = None
        self._last_point_rect = None
        self._clear_working_images()
        super().start_stroke()

    def end_stroke(self) -> None:
        """Finishes a brush stroke, drawing all buffered points to the layer."""
        super().end_stroke()
        self._last_point = None
        self._draw_buffered_events()
        self._clear_working_images()

    def _clear_working_images(self) -> None:
        self._smudge_image = QImage()
        self._composite_image = QImage()
        self._composite_bounds = QRect()
        self._composite_loaded = QRegion()

    def _brush_mask(self, smudge_point: '_SmudgePoint') -> QImage:
        """Returns the brush mask for a smudge point: a black circle with diameter equal to the brush size, highest
           opacity set to the smudge point opacity, and edges faded out based on hardness.

        The mask is cached until a point needs one with different parameters. Callers must not change it.
        """
        cache_key = (smudge_point.rect.width(), smudge_point.opacity, smudge_point.hardness, self._antialiasing)
        if cache_key != self._mask_cache_key:
            self._mask_cache = smudge_point.draw_mask(self._antialiasing)
            self._mask_cache_key = cache_key
        return self._mask_cache

    def _draw_buffered_events(self) -> None:
        """Draws buffered smudge points to the layer, within the time limit draw_buffered_input sets mid-stroke."""
        self._buffer_timer.stop()
        layer = self.layer
        if len(self._input_buffer) == 0 or layer is None:
            return
        self._points_per_draw = draw_buffered_input(self._input_buffer, self._points_per_draw, not self.drawing,
                                                    lambda points: self._draw_points(layer, points), self._buffer_timer)

    def _draw_points(self, layer: ImageLayer, points: list['_SmudgePoint']) -> None:
        """Draws a sequence of smudge points to the layer, continuing from the last point drawn."""
        sample_source = self.sample_source
        if self._smudge_image.size() != layer.size:  # A new stroke, or the layer was resized mid-stroke.
            self._smudge_image = layer.image.convertToFormat(SMUDGE_FORMAT)
            if sample_source is None:
                self._composite_image = self._smudge_image
                self._composite_bounds = layer.bounds
                self._composite_loaded = QRegion(layer.bounds)
            else:
                self._composite_bounds = layer.bounds.united(sample_source.bounds())
                self._composite_image = QImage(self._composite_bounds.size(), SMUDGE_FORMAT)
                self._composite_loaded = QRegion()
        # Each point's rect, and the rect of the last point's content it mixes in, or None if it has no last point:
        steps: list[tuple['_SmudgePoint', Optional[QRect]]] = []
        reach_bounds = QRect()
        for smudge_point in points:
            last_rect = self._last_point_rect
            self._last_point_rect = smudge_point.rect
            reach_bounds = reach_bounds.united(smudge_point.rect)
            if last_rect is None:
                steps.append((smudge_point, None))
                continue
            # QRect.center() rounds toward zero, so centering goes through the corner to stay exact off-layer:
            size_change = last_rect.size() - smudge_point.rect.size()
            sample_bounds = QRect(last_rect.topLeft() + QPoint(size_change.width() // 2, size_change.height() // 2),
                                  smudge_point.rect.size())
            reach_bounds = reach_bounds.united(sample_bounds)
            steps.append((smudge_point, sample_bounds))
        reach_bounds = reach_bounds.intersected(self._composite_bounds)
        if reach_bounds.isEmpty():  # Every point is outside the composite, so none has a sample to carry.
            self._last_point_rect = None
            return
        if sample_source is not None:
            self._load_composite(sample_source, reach_bounds)
        change_bounds = reach_bounds.intersected(layer.bounds)
        offset = self._composite_bounds.topLeft()
        mask_image = self.input_mask
        composite_painter = QPainter(self._composite_image)
        layer_copy_painter = None if self._composite_image is self._smudge_image else QPainter(self._smudge_image)
        for smudge_point, sample_bounds in steps:
            if sample_bounds is None or not sample_bounds.intersects(self._composite_bounds):
                continue
            paint_bounds = smudge_point.rect
            # Pixels outside the composite are transparent:
            sample = self._composite_image.copy(sample_bounds.translated(-offset))
            step_mask = self._brush_mask(smudge_point)
            if mask_image is not None:
                source_bounds = paint_bounds.intersected(QRect(QPoint(), mask_image.size()))
                if source_bounds.isEmpty():
                    continue
                destination_bounds = source_bounds.translated(-paint_bounds.x(), -paint_bounds.y())
                step_mask = step_mask.copy()
                mask_painter = QPainter(step_mask)
                mask_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                mask_painter.drawImage(destination_bounds, mask_image, source_bounds)
                mask_painter.end()
            sample_painter = QPainter(sample)
            sample_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            sample_painter.drawImage(0, 0, step_mask)
            sample_painter.end()
            # dest * (1 - mask) + sample * mask. Mixing a color with itself leaves its color and alpha alone.
            for painter, bounds in ((composite_painter, paint_bounds.translated(-offset)),
                                    (layer_copy_painter, paint_bounds)):
                if painter is None:
                    continue
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
                painter.drawImage(bounds, step_mask)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
                painter.drawImage(bounds, sample)
        composite_painter.end()
        if layer_copy_painter is not None:
            layer_copy_painter.end()
        if change_bounds.isEmpty():
            return
        with layer.borrow_image(change_bounds) as layer_image:
            assert isinstance(layer_image, QImage)
            layer_painter = QPainter(layer_image)
            layer_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            layer_painter.drawImage(change_bounds, self._smudge_image, change_bounds)
            layer_painter.end()

    def _load_composite(self, sample_source: SampleSource, bounds: QRect) -> None:
        """Copies the sample source's content into the parts of the composite within bounds that aren't loaded yet."""
        unloaded = QRegion(bounds).subtracted(self._composite_loaded)
        if unloaded.isEmpty():
            return
        painter = QPainter(self._composite_image)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        for rect in unloaded:
            painter.drawImage(rect.translated(-self._composite_bounds.topLeft()),
                              sample_source.sample(rect).convertToFormat(SMUDGE_FORMAT))
        painter.end()
        self._composite_loaded = self._composite_loaded.united(unloaded)

    def _draw(self, x: float, y: float, pressure: Optional[float], x_tilt: Optional[float],
              y_tilt: Optional[float]) -> None:
        """Buffers smudge points along the line from the last input point to this one."""
        if self._last_point is not None and self._last_point.x() == round(x) and self._last_point.y() == round(y):
            return
        size = self.brush_size
        opacity = self.opacity
        hardness = self.hardness
        if pressure is not None:
            if self._pressure_size:
                size = max(round(size * pressure), 1)
            if self._pressure_opacity:
                opacity *= pressure
            if self._pressure_hardness:
                hardness *= pressure
        if self._last_point is None:
            self._input_buffer.append(_SmudgePoint(x, y, size, opacity, hardness))
        else:
            x0 = round(self._last_point.x())
            y0 = round(self._last_point.y())
            dx = round(x) - x0
            dy = round(y) - y0
            if abs(dx) < 2 and abs(dy) < 2:
                self._input_buffer.append(_SmudgePoint(x, y, size, opacity, hardness))
            else:
                step_count = max(abs(dx), abs(dy))
                x_step = dx / step_count
                y_step = dy / step_count
                for i in range(1, step_count + 1):
                    self._input_buffer.append(_SmudgePoint(round(x0 + x_step * i), round(y0 + y_step * i), size,
                                                           opacity, hardness))
        self._last_point = QPointF(x, y)
        if not self._buffer_timer.isActive():
            self._buffer_timer.start(PAINT_BUFFER_DELAY_MS)


class _SmudgePoint:
    """A single point of smudge input data, storing position and size (as rect), opacity, and hardness."""

    def __init__(self, x: float, y: float, size: int, opacity: float, hardness: float):
        self.rect = QRect(0, 0, size, size)
        self.rect.moveCenter(QPoint(round(x), round(y)))
        self.opacity = opacity
        self.hardness = hardness

    def draw_mask(self, antialiasing: bool = False) -> QImage:
        """Creates a mask image for this input point."""
        image = create_transparent_image(self.rect.size())
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, antialiasing)
        image_center = QPointF(self.rect.width() / 2, self.rect.height() / 2)
        QtPaintBrush.paint_segment(painter, self.rect.width(), self.opacity, self.hardness,
                                   QColor(Qt.GlobalColor.black), image_center, None)
        painter.end()
        return image
