"""Smooth aerospace tactical scope camera with auto-fit, tracking, and pan/zoom."""

from __future__ import annotations

import math
from typing import Iterable, Tuple

from .math_utils import Vec2, clamp

CAMERA_MODES = ["AUTO", "TRACK_MSL", "TRACK_TGT", "FREE"]


class TacticalCamera:
    """Maps world metric coordinates (meters, +Y up) to screen pixels (+Y down)."""

    def __init__(self) -> None:
        self.center = Vec2(0.0, 0.0)
        self.target_center = Vec2(0.0, 0.0)
        # Zoom in pixels per meter (e.g. 0.08 px/m => 12.5 m/px => 1000 px = 12.5 km)
        self.zoom = 0.085
        self.target_zoom = 0.085
        self.min_zoom = 0.018
        self.max_zoom = 1.6
        self.mode = "AUTO"
        self.viewport_rect = (0, 0, 1000, 800)  # (x, y, w, h)
        self.shake_intensity = 0.0
        self._shake_offset = Vec2(0.0, 0.0)

    def set_viewport(self, x: int, y: int, w: int, h: int) -> None:
        self.viewport_rect = (x, y, max(w, 100), max(h, 100))

    def trigger_shake(self, intensity_px: float = 10.0) -> None:
        self.shake_intensity = max(self.shake_intensity, intensity_px)

    def world_to_screen(self, world_pos: Vec2) -> Tuple[float, float]:
        vx, vy, vw, vh = self.viewport_rect
        cx = vx + vw * 0.5 + self._shake_offset.x
        cy = vy + vh * 0.5 + self._shake_offset.y
        sx = cx + (world_pos.x - self.center.x) * self.zoom
        sy = cy - (world_pos.y - self.center.y) * self.zoom
        return (sx, sy)

    def screen_to_world(self, sx: float, sy: float) -> Vec2:
        vx, vy, vw, vh = self.viewport_rect
        cx = vx + vw * 0.5
        cy = vy + vh * 0.5
        wx = self.center.x + (sx - cx) / self.zoom
        wy = self.center.y - (sy - cy) / self.zoom
        return Vec2(wx, wy)

    def zoom_at_screen_point(self, sx: float, sy: float, factor: float) -> None:
        """Zoom smoothly anchored around the mouse cursor."""
        self.mode = "FREE"
        before = self.screen_to_world(sx, sy)
        self.target_zoom = clamp(self.target_zoom * factor, self.min_zoom, self.max_zoom)
        self.zoom = self.target_zoom
        after = self.screen_to_world(sx, sy)
        self.center = self.center + (before - after)
        self.target_center = self.center.copy()

    def pan_by_screen_delta(self, dx_px: float, dy_px: float) -> None:
        self.mode = "FREE"
        self.center.x -= dx_px / self.zoom
        self.center.y += dy_px / self.zoom
        self.target_center = self.center.copy()

    def snap_to_points(self, points: Iterable[Vec2], padding_frac: float = 0.28) -> None:
        pts = list(points)
        if not pts:
            return
        self._compute_fit(pts, padding_frac)
        self.center = self.target_center.copy()
        self.zoom = self.target_zoom

    def _compute_fit(self, pts: list[Vec2], padding_frac: float = 0.28) -> None:
        min_x = min(p.x for p in pts)
        max_x = max(p.x for p in pts)
        min_y = min(p.y for p in pts)
        max_y = max(p.y for p in pts)

        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        span_x = max(max_x - min_x, 1200.0)
        span_y = max(max_y - min_y, 900.0)

        _, _, vw, vh = self.viewport_rect
        usable_w = vw * (1.0 - padding_frac)
        usable_h = vh * (1.0 - padding_frac)
        desired_zoom = min(usable_w / span_x, usable_h / span_y)
        self.target_center = Vec2(cx, cy)
        self.target_zoom = clamp(desired_zoom, self.min_zoom, 0.42)

    def update(
        self,
        real_dt: float,
        fit_points: list[Vec2],
        focus_missile: Vec2 | None = None,
        focus_target: Vec2 | None = None,
    ) -> None:
        if self.mode == "AUTO" and fit_points:
            self._compute_fit(fit_points, padding_frac=0.30)
        elif self.mode == "TRACK_MSL" and focus_missile is not None:
            self.target_center = focus_missile.copy()
        elif self.mode == "TRACK_TGT" and focus_target is not None:
            self.target_center = focus_target.copy()

        # Exponentially damped smooth follow
        alpha_pos = 1.0 - math.exp(-real_dt * 5.5)
        alpha_zoom = 1.0 - math.exp(-real_dt * 4.2)
        self.center.x += (self.target_center.x - self.center.x) * alpha_pos
        self.center.y += (self.target_center.y - self.center.y) * alpha_pos
        self.zoom += (self.target_zoom - self.zoom) * alpha_zoom

        # Impact screen-shake decay
        if self.shake_intensity > 0.1:
            import random
            self._shake_offset = Vec2(
                random.uniform(-self.shake_intensity, self.shake_intensity),
                random.uniform(-self.shake_intensity, self.shake_intensity),
            )
            self.shake_intensity *= math.exp(-real_dt * 9.0)
        else:
            self.shake_intensity = 0.0
            self._shake_offset = Vec2(0.0, 0.0)
