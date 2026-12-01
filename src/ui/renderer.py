"""Flight-test tactical plot renderer with metric axis rulers, AWACS data blocks, and Terminal View."""

from __future__ import annotations

import math
from typing import Optional, Tuple

import pygame

from ..camera import TacticalCamera
from ..config import COLORS, OverlayFlags
from ..effects import EffectsManager
from ..entities import ChaffCloud, Missile, Target
from ..math_utils import Vec2, clamp, compute_predicted_intercept_point
from ..simulation import SimulationEngine
from .widgets import FontBank

RULER_LEFT_W = 46
RULER_TOP_H = 22


def _draw_dashed_line(
    surface: pygame.Surface,
    color: Tuple[int, int, int],
    start: Tuple[float, float],
    end: Tuple[float, float],
    dash_len: float = 6.0,
    gap_len: float = 5.0,
    width: int = 1,
) -> None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        seg_end = min(pos + dash_len, dist)
        p1 = (start[0] + ux * pos, start[1] + uy * pos)
        p2 = (start[0] + ux * seg_end, start[1] + uy * seg_end)
        if width == 1:
            pygame.draw.aaline(surface, color, p1, p2)
        else:
            pygame.draw.line(surface, color, p1, p2, width)
        pos += dash_len + gap_len


def _draw_arrow(
    surface: pygame.Surface,
    color: Tuple[int, int, int],
    start: Tuple[float, float],
    end: Tuple[float, float],
    width: int = 1,
    head_len: float = 7.0,
) -> None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    dist = math.hypot(dx, dy)
    if dist < 4.0:
        return
    if width == 1:
        pygame.draw.aaline(surface, color, start, end)
    else:
        pygame.draw.line(surface, color, start, end, width)
    ang = math.atan2(dy, dx)
    p1 = (end[0] - head_len * math.cos(ang - 0.42), end[1] - head_len * math.sin(ang - 0.42))
    p2 = (end[0] - head_len * math.cos(ang + 0.42), end[1] - head_len * math.sin(ang + 0.42))
    pygame.draw.polygon(surface, color, [end, p1, p2])


class TacticalScopeRenderer:
    """Renders an engineering-grade 2D tactical flight plot inspired by Tacview & AWACS displays."""

    def __init__(self) -> None:
        self._alpha_layer: Optional[pygame.Surface] = None
        self._alpha_size: Tuple[int, int] = (0, 0)
        self._placed_labels: list[pygame.Rect] = []

    def _ensure_alpha_layer(self, w: int, h: int) -> pygame.Surface:
        if self._alpha_layer is None or self._alpha_size != (w, h):
            self._alpha_layer = pygame.Surface((w, h), pygame.SRCALPHA)
            self._alpha_size = (w, h)
        self._alpha_layer.fill((0, 0, 0, 0))
        return self._alpha_layer

    def render(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        sim: SimulationEngine,
        camera: TacticalCamera,
        effects: EffectsManager,
        overlays: OverlayFlags,
        fonts: FontBank,
    ) -> None:
        prev_clip = surface.get_clip()
        surface.set_clip(viewport)
        pygame.draw.rect(surface, COLORS["bg_scope"], viewport)

        # Plot interior excluding coordinate rulers only when axis_rulers is explicitly enabled
        show_rulers = overlays.radar_grid and overlays.axis_rulers
        plot_rect = pygame.Rect(
            viewport.left + (RULER_LEFT_W if show_rulers else 0),
            viewport.top + (RULER_TOP_H if show_rulers else 0),
            viewport.w - (RULER_LEFT_W if show_rulers else 0),
            viewport.h - (RULER_TOP_H if show_rulers else 0),
        )

        alpha_surf = self._ensure_alpha_layer(viewport.w, viewport.h)

        # 1. Cartesian grid & concentric range rings (drawn inside plot_rect)
        grid_step = self._choose_grid_step(camera.zoom)
        if overlays.radar_grid:
            surface.set_clip(plot_rect)
            self._draw_grid_and_rings(surface, plot_rect, camera, grid_step, fonts)
        else:
            surface.set_clip(viewport)

        # 2. Waypoints
        for t in sim.targets:
            if t.alive and t.waypoint is not None and t.behavior == "WAYPOINT":
                wx, wy = camera.world_to_screen(t.waypoint)
                pygame.draw.circle(surface, COLORS["warn"], (int(wx), int(wy)), 7, 1)
                pygame.draw.line(surface, COLORS["warn"], (wx - 11, wy), (wx + 11, wy), 1)
                pygame.draw.line(surface, COLORS["warn"], (wx, wy - 11), (wx, wy + 11), 1)
                surface.blit(fonts.mono_xs.render("WPT", True, COLORS["warn"]), (wx + 9, wy - 11))

        # 3. Chaff & flare clouds
        for c in sim.chaff_clouds:
            self._draw_chaff(alpha_surf, viewport, camera, c)

        # 4. Trajectory trails
        if overlays.trails:
            for t in sim.targets:
                self._draw_target_trail(surface, camera, t)
            for m in sim.missiles:
                self._draw_missile_trail(surface, camera, m)

        # 5. Guidance geometry overlays (LOS, PIP, ZEM, Seeker cone)
        selected_m = sim.get_selected_missile()
        for m in sim.missiles:
            if not m.active:
                continue
            tgt = sim.get_target(m.target_id)
            is_primary = selected_m is not None and m.id == selected_m.id
            if overlays.seeker_fov and (is_primary or len(sim.missiles) <= 2):
                self._draw_seeker_fov(alpha_surf, viewport, camera, m, sim.params.seeker_gimbal_deg)
            if tgt is not None and tgt.alive and (is_primary or not sim.scenario.comparison_mode):
                self._draw_guidance_overlays(surface, camera, m, tgt, overlays, fonts, is_primary)

        # 6. CIWS tracer rounds
        for b in sim.ciws_rounds:
            p0 = camera.world_to_screen(b.prev_pos)
            p1 = camera.world_to_screen(b.pos)
            pygame.draw.line(surface, COLORS["warn"], p0, p1, 2)

        # 7. Shockwaves & sparks
        self._draw_effects(surface, alpha_surf, viewport, camera, effects)

        # Composite translucent layer clipped to plot area
        surface.blit(alpha_surf, viewport.topleft)

        # 8. Target & Missile symbology (data blocks shown only in multi-missile modes or if data_tags enabled)
        show_tags = overlays.data_tags or len(sim.missiles) > 1 or len(sim.targets) > 1
        self._placed_labels.clear()
        for t in sim.targets:
            if t.alive:
                self._draw_target(surface, camera, t, overlays, fonts, t.id == sim.selected_target_id, show_tags)

        for m in sim.missiles:
            if m.active:
                self._draw_missile(surface, camera, m, overlays, fonts, m.id == sim.selected_missile_id, show_tags)

        # 9. Coordinate rulers on top & left borders (only when explicitly enabled)
        surface.set_clip(viewport)
        if show_rulers:
            self._draw_axis_rulers(surface, viewport, plot_rect, camera, grid_step, fonts)

        # 10. Minimal corner annotations & scale bar
        self._draw_scope_hud_chrome(surface, plot_rect, sim, camera, fonts)

        # 11. Terminal Endgame Inset Magnifier
        if overlays.endgame_pip:
            self._draw_endgame_pip(surface, plot_rect, sim, fonts)

        surface.set_clip(prev_clip)

    @staticmethod
    def _choose_grid_step(zoom: float) -> float:
        raw_step = 115.0 / max(zoom, 1e-4)
        nice_steps = [100.0, 250.0, 500.0, 1000.0, 2000.0, 5000.0, 10000.0]
        return min(nice_steps, key=lambda s: abs(s - raw_step))

    def _draw_grid_and_rings(
        self,
        surface: pygame.Surface,
        plot_rect: pygame.Rect,
        camera: TacticalCamera,
        grid_step: float,
        fonts: FontBank,
    ) -> None:
        tl = camera.screen_to_world(plot_rect.left, plot_rect.top)
        br = camera.screen_to_world(plot_rect.right, plot_rect.bottom)

        wx = math.floor(tl.x / grid_step) * grid_step
        while wx <= math.ceil(br.x / grid_step) * grid_step:
            sx, _ = camera.world_to_screen(Vec2(wx, 0.0))
            col = COLORS["grid_major"] if abs(wx) < 1e-3 else COLORS["grid_minor"]
            pygame.draw.line(surface, col, (int(sx), plot_rect.top), (int(sx), plot_rect.bottom), 1)
            wx += grid_step

        wy = math.floor(br.y / grid_step) * grid_step
        while wy <= math.ceil(tl.y / grid_step) * grid_step:
            _, sy = camera.world_to_screen(Vec2(0.0, wy))
            col = COLORS["grid_major"] if abs(wy) < 1e-3 else COLORS["grid_minor"]
            pygame.draw.line(surface, col, (plot_rect.left, int(sy)), (plot_rect.right, int(sy)), 1)
            wy += grid_step

        # Subtle origin crosshair and faint metric range rings
        ox, oy = camera.world_to_screen(Vec2(0.0, 0.0))
        pygame.draw.line(surface, COLORS["ruler_tick"], (int(ox) - 6, int(oy)), (int(ox) + 6, int(oy)), 1)
        pygame.draw.line(surface, COLORS["ruler_tick"], (int(ox), int(oy) - 6), (int(ox), int(oy) + 6), 1)

        ring_step = max(grid_step * 2.0, 2000.0)
        for mult in range(1, 6):
            r_m = ring_step * mult
            r_px = int(r_m * camera.zoom)
            if 36 < r_px < max(plot_rect.w, plot_rect.h) * 1.35:
                pygame.draw.circle(surface, COLORS["radar_ring"], (int(ox), int(oy)), r_px, 1)
                lbl_str = f"{r_m / 1000.0:.0f} km" if r_m >= 1000 else f"{r_m:.0f} m"
                lbl = fonts.mono_xs.render(lbl_str, True, COLORS["text_muted"])
                surface.blit(lbl, (int(ox) + 5, int(oy) - r_px + 3))

    def _draw_axis_rulers(
        self,
        surface: pygame.Surface,
        viewport: pygame.Rect,
        plot_rect: pygame.Rect,
        camera: TacticalCamera,
        grid_step: float,
        fonts: FontBank,
    ) -> None:
        # Top X-axis ruler
        top_bar = pygame.Rect(viewport.left, viewport.top, viewport.w, RULER_TOP_H)
        left_bar = pygame.Rect(viewport.left, viewport.top, RULER_LEFT_W, viewport.h)
        pygame.draw.rect(surface, COLORS["ruler_bg"], top_bar)
        pygame.draw.rect(surface, COLORS["ruler_bg"], left_bar)

        tl = camera.screen_to_world(plot_rect.left, plot_rect.top)
        br = camera.screen_to_world(plot_rect.right, plot_rect.bottom)

        # X ticks
        wx = math.floor(tl.x / grid_step) * grid_step
        while wx <= math.ceil(br.x / grid_step) * grid_step:
            sx, _ = camera.world_to_screen(Vec2(wx, 0.0))
            if plot_rect.left + 10 <= sx <= plot_rect.right - 22:
                pygame.draw.line(surface, COLORS["ruler_tick"], (int(sx), plot_rect.top - 5), (int(sx), plot_rect.top), 1)
                txt = f"{wx / 1000.0:+.1f}" if grid_step >= 500 else f"{wx:.0f}m"
                if abs(wx) < 1e-3:
                    txt = "0"
                ts = fonts.mono_xs.render(txt, True, COLORS["text_muted"])
                surface.blit(ts, (int(sx) - ts.get_width() // 2, viewport.top + 4))
            wx += grid_step

        # Y ticks
        wy = math.floor(br.y / grid_step) * grid_step
        while wy <= math.ceil(tl.y / grid_step) * grid_step:
            _, sy = camera.world_to_screen(Vec2(0.0, wy))
            if plot_rect.top + 8 <= sy <= plot_rect.bottom - 10:
                pygame.draw.line(surface, COLORS["ruler_tick"], (plot_rect.left - 5, int(sy)), (plot_rect.left, int(sy)), 1)
                txt = f"{wy / 1000.0:+.1f}" if grid_step >= 500 else f"{wy:.0f}"
                if abs(wy) < 1e-3:
                    txt = "0"
                ts = fonts.mono_xs.render(txt, True, COLORS["text_muted"])
                surface.blit(ts, (plot_rect.left - ts.get_width() - 7, int(sy) - 6))
            wy += grid_step

        # Corner unit badge
        corner = pygame.Rect(viewport.left, viewport.top, RULER_LEFT_W, RULER_TOP_H)
        pygame.draw.rect(surface, COLORS["bg_panel"], corner)
        u_lbl = fonts.mono_xs.render("km" if grid_step >= 500 else "m", True, COLORS["text_muted"])
        surface.blit(u_lbl, (corner.centerx - u_lbl.get_width() // 2, corner.centery - u_lbl.get_height() // 2))

        pygame.draw.line(surface, COLORS["border"], (viewport.left, plot_rect.top), (viewport.right, plot_rect.top), 1)
        pygame.draw.line(surface, COLORS["border"], (plot_rect.left, viewport.top), (plot_rect.left, viewport.bottom), 1)

    def _draw_chaff(
        self,
        alpha_surf: pygame.Surface,
        viewport: pygame.Rect,
        camera: TacticalCamera,
        c: ChaffCloud,
    ) -> None:
        sx, sy = camera.world_to_screen(c.pos)
        lx, ly = int(sx - viewport.left), int(sy - viewport.top)
        rad = max(3, int(c.radius * camera.zoom))
        life_frac = clamp(1.0 - c.age / c.lifetime, 0.0, 1.0)
        if c.kind == "FLARE":
            fill = (214, 168, 76, int(72 * life_frac))
            ring = (232, 198, 120, int(135 * life_frac))
        else:
            fill = (140, 158, 178, int(60 * life_frac))
            ring = (176, 194, 212, int(115 * life_frac))
        pygame.draw.circle(alpha_surf, fill, (lx, ly), rad)
        pygame.draw.circle(alpha_surf, ring, (lx, ly), rad, 1)
        pygame.draw.circle(alpha_surf, ring, (lx, ly), 2)

    def _draw_target_trail(self, surface: pygame.Surface, camera: TacticalCamera, t: Target) -> None:
        pts = list(t.trail)
        n = len(pts)
        if n < 2:
            return
        base = t.color
        bg = COLORS["bg_scope"]
        for i in range(1, n):
            frac = (i / n) ** 1.3
            p0 = camera.world_to_screen(Vec2(pts[i - 1][0], pts[i - 1][1]))
            p1 = camera.world_to_screen(Vec2(pts[i][0], pts[i][1]))
            col = (
                int(bg[0] + (base[0] - bg[0]) * frac * 0.72),
                int(bg[1] + (base[1] - bg[1]) * frac * 0.72),
                int(bg[2] + (base[2] - bg[2]) * frac * 0.72),
            )
            pygame.draw.aaline(surface, col, p0, p1)

    def _draw_missile_trail(self, surface: pygame.Surface, camera: TacticalCamera, m: Missile) -> None:
        pts = list(m.trail)
        n = len(pts)
        if n < 2:
            return
        bg = COLORS["bg_scope"]
        for i in range(1, n):
            frac = (i / n) ** 1.2
            phase = pts[i][2]
            # Subtle warm smoke tint during boost, crisp trajectory color during sustain/coast
            if phase == 2:
                base = (
                    int(m.color[0] * 0.65 + 225 * 0.35),
                    int(m.color[1] * 0.65 + 210 * 0.35),
                    int(m.color[2] * 0.65 + 175 * 0.35),
                )
            else:
                base = m.color

            dim = 0.85 if m.active else 0.38
            p0 = camera.world_to_screen(Vec2(pts[i - 1][0], pts[i - 1][1]))
            p1 = camera.world_to_screen(Vec2(pts[i][0], pts[i][1]))
            col = (
                int(bg[0] + (base[0] - bg[0]) * frac * dim),
                int(bg[1] + (base[1] - bg[1]) * frac * dim),
                int(bg[2] + (base[2] - bg[2]) * frac * dim),
            )
            if phase == 2 and frac > 0.45 and m.active:
                pygame.draw.line(surface, col, p0, p1, 2)
            else:
                pygame.draw.aaline(surface, col, p0, p1)

    def _draw_seeker_fov(
        self,
        alpha_surf: pygame.Surface,
        viewport: pygame.Rect,
        camera: TacticalCamera,
        m: Missile,
        gimbal_deg: float,
    ) -> None:
        sx, sy = camera.world_to_screen(m.pos)
        lx, ly = sx - viewport.left, sy - viewport.top
        cone_m = 1600.0
        if m.last_guidance is not None:
            cone_m = clamp(m.last_guidance.range_m * 0.38, 350.0, 1800.0)
        cone_px = clamp(cone_m * camera.zoom, 38.0, 175.0)

        half_rad = math.radians(min(gimbal_deg * 0.32, 24.0))
        scr_heading = -m.heading

        if m.seeker_status == "SPOOFED":
            base_col = COLORS["fov_spoofed"]
            fill_a = 24
            line_a = 110
        elif m.seeker_status == "GIMBAL_LIM":
            base_col = COLORS["fov_searching"]
            fill_a = 14
            line_a = 75
        else:
            base_col = COLORS["fov_locked"]
            fill_a = 12
            line_a = 68

        pts = [(lx, ly)]
        steps = 12
        for i in range(steps + 1):
            a = scr_heading - half_rad + (2.0 * half_rad) * (i / steps)
            pts.append((lx + math.cos(a) * cone_px, ly + math.sin(a) * cone_px))
        pygame.draw.polygon(alpha_surf, (base_col[0], base_col[1], base_col[2], fill_a), pts)
        pygame.draw.aalines(alpha_surf, (base_col[0], base_col[1], base_col[2], line_a), False, pts[1:])
        pygame.draw.aaline(alpha_surf, (base_col[0], base_col[1], base_col[2], line_a), pts[0], pts[1])
        pygame.draw.aaline(alpha_surf, (base_col[0], base_col[1], base_col[2], line_a), pts[0], pts[-1])

    def _draw_guidance_overlays(
        self,
        surface: pygame.Surface,
        camera: TacticalCamera,
        m: Missile,
        t: Target,
        overlays: OverlayFlags,
        fonts: FontBank,
        is_primary: bool,
    ) -> None:
        ms = camera.world_to_screen(m.pos)
        ts = camera.world_to_screen(t.pos)

        if overlays.los:
            if m.seeker_status == "SPOOFED" and m.spoofed_chaff is not None:
                cs = camera.world_to_screen(m.spoofed_chaff.pos)
                _draw_dashed_line(surface, COLORS["alert"], ms, cs, dash_len=4, gap_len=4, width=1)
            _draw_dashed_line(surface, COLORS["los_line"], ms, ts, dash_len=5, gap_len=6, width=1)
            if is_primary and m.last_guidance is not None:
                mid = ((ms[0] + ts[0]) * 0.5, (ms[1] + ts[1]) * 0.5)
                r_m = m.last_guidance.range_m
                r_txt = f"{r_m / 1000.0:.2f} km" if r_m >= 1000 else f"{r_m:.0f} m"
                lbl = fonts.mono_xs.render(r_txt, True, COLORS["text_secondary"])
                pill = pygame.Rect(mid[0] + 4, mid[1] - 14, lbl.get_width() + 6, lbl.get_height() + 2)
                pygame.draw.rect(surface, COLORS["bg_scope"], pill)
                surface.blit(lbl, (pill.x + 3, pill.y + 1))

        if overlays.pip and is_primary:
            pip = compute_predicted_intercept_point(m.pos, max(m.speed, 100.0), t.pos, t.vel)
            if pip is not None:
                pip_pos, t_hit = pip
                ps = camera.world_to_screen(pip_pos)
                _draw_dashed_line(surface, COLORS["pip_line"], ms, ps, dash_len=3, gap_len=6, width=1)
                _draw_dashed_line(surface, (112, 96, 62), ts, ps, dash_len=2, gap_len=6, width=1)
                # Clean crosshair reticle at PIP
                pygame.draw.line(surface, COLORS["pip_line"], (ps[0] - 5, ps[1]), (ps[0] + 5, ps[1]), 1)
                pygame.draw.line(surface, COLORS["pip_line"], (ps[0], ps[1] - 5), (ps[0], ps[1] + 5), 1)
                lbl = fonts.mono_xs.render(f"PIP {t_hit:.1f}s", True, COLORS["pip_line"])
                pill = pygame.Rect(ps[0] + 7, ps[1] - 7, lbl.get_width() + 4, lbl.get_height() + 2)
                pygame.draw.rect(surface, COLORS["bg_scope"], pill)
                surface.blit(lbl, (pill.x + 2, pill.y + 1))

        if overlays.zem and is_primary and m.last_guidance is not None:
            zem_end = t.pos - m.last_guidance.zem_vec
            if 8.0 < m.last_guidance.zem_mag < 4500.0:
                zs = camera.world_to_screen(zem_end)
                _draw_dashed_line(surface, COLORS["zem_line"], ts, zs, dash_len=3, gap_len=4, width=1)
                pygame.draw.circle(surface, COLORS["zem_line"], (int(zs[0]), int(zs[1])), 2)

    def _draw_data_block(
        self,
        surface: pygame.Surface,
        anchor: Tuple[float, float],
        dx: int,
        dy: int,
        line1: str,
        line2: str,
        color: Tuple[int, int, int],
        fonts: FontBank,
    ) -> None:
        """AWACS / Tacview style offset leader-line data block with automatic overlap de-confliction."""
        s1 = fonts.mono_xs.render(line1, True, color)
        s2 = fonts.mono_xs.render(line2, True, COLORS["text_secondary"])
        bw = max(s1.get_width(), s2.get_width()) + 6
        bh = 25

        # Candidate offsets: preferred, then fanned vertically/horizontally to avoid overlapping existing blocks
        candidates = [
            (dx, dy),
            (dx, dy + bh + 6),
            (dx, dy - bh - 6),
            (dx + 22, dy + 2 * (bh + 6)),
            (dx + 22, dy - 2 * (bh + 6)),
            (-dx - 8, dy),
            (-dx - 8, dy + bh + 6),
            (-dx - 8, dy - bh - 6),
        ]
        chosen_rect = None
        chosen_pt = (int(anchor[0] + dx), int(anchor[1] + dy))
        for cdx, cdy in candidates:
            bx = int(anchor[0] + cdx)
            by = int(anchor[1] + cdy)
            rect = pygame.Rect(bx if cdx >= 0 else bx - bw, by - bh // 2, bw, bh)
            if not any(rect.inflate(4, 3).colliderect(prev) for prev in self._placed_labels):
                chosen_rect = rect
                chosen_pt = (rect.left if cdx >= 0 else rect.right, rect.centery)
                break

        if chosen_rect is None:
            bx = int(anchor[0] + dx)
            by = int(anchor[1] + dy)
            chosen_rect = pygame.Rect(bx if dx >= 0 else bx - bw, by - bh // 2, bw, bh)
            chosen_pt = (chosen_rect.left if dx >= 0 else chosen_rect.right, chosen_rect.centery)

        self._placed_labels.append(chosen_rect)
        pygame.draw.aaline(surface, COLORS["border_bright"], anchor, chosen_pt)
        pygame.draw.rect(surface, (18, 22, 28), chosen_rect)
        pygame.draw.line(surface, color, (chosen_rect.left, chosen_rect.top), (chosen_rect.left, chosen_rect.bottom - 1), 2)
        surface.blit(s1, (chosen_rect.x + 4, chosen_rect.y + 1))
        surface.blit(s2, (chosen_rect.x + 4, chosen_rect.y + 12))

    def _draw_target(
        self,
        surface: pygame.Surface,
        camera: TacticalCamera,
        t: Target,
        overlays: OverlayFlags,
        fonts: FontBank,
        selected: bool,
        show_tags: bool = False,
    ) -> None:
        sx, sy = camera.world_to_screen(t.pos)

        if overlays.vectors:
            v_end = camera.world_to_screen(t.pos + t.vel * 1.05)
            _draw_arrow(surface, COLORS["target_vel_vec"], (sx, sy), v_end, width=1, head_len=6)

        if t.aircraft_class == "CRUISE":
            shape = [(12, 0), (3, 2), (1, 9), (-2, 9), (-2, 2), (-10, 2), (-12, 4), (-12, -4), (-10, -2), (-2, -2), (-2, -9), (1, -9), (3, -2)]
        elif t.aircraft_class == "BALLISTIC":
            shape = [(12, 0), (-7, 4), (-10, 2), (-10, -2), (-7, -4)]
        elif t.aircraft_class == "SUPERSONIC":
            shape = [(13, 0), (3, 3), (-5, 11), (-10, 10), (-7, 3), (-11, 3), (-11, -3), (-7, -3), (-10, -10), (-5, -11), (3, -3)]
        else:
            shape = [(12, 0), (4, 2.5), (-3, 11), (-6, 10), (-4, 2.5), (-10, 5), (-11, 2.5), (-9, 0), (-11, -2.5), (-10, -5), (-4, -2.5), (-6, -10), (-3, -11), (4, -2.5)]

        c, s = math.cos(t.heading), math.sin(t.heading)
        poly = [(sx + px * c - py * s, sy - (px * s + py * c)) for px, py in shape]

        if selected and show_tags:
            b = 15
            for ox, oy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                cx, cy = int(sx + ox * b), int(sy + oy * b)
                pygame.draw.line(surface, COLORS["border_bright"], (cx, cy), (cx - ox * 5, cy), 1)
                pygame.draw.line(surface, COLORS["border_bright"], (cx, cy), (cx, cy - oy * 5), 1)

        pygame.draw.polygon(surface, t.color, poly)
        pygame.draw.polygon(surface, COLORS["white"], poly, 1)

        if show_tags:
            mach = t.speed / 340.29
            l2 = f"M{mach:.2f}"
            if abs(t.current_g) > 0.5:
                l2 += f"  {abs(t.current_g):.1f}G"
            self._draw_data_block(surface, (sx, sy), 18, -22, t.label, l2, t.color, fonts)

    def _draw_missile(
        self,
        surface: pygame.Surface,
        camera: TacticalCamera,
        m: Missile,
        overlays: OverlayFlags,
        fonts: FontBank,
        selected: bool,
        show_tags: bool = False,
    ) -> None:
        sx, sy = camera.world_to_screen(m.pos)

        if overlays.vectors:
            v_end = camera.world_to_screen(m.pos + m.vel * 0.58)
            _draw_arrow(surface, COLORS["vel_vec"], (sx, sy), v_end, width=1, head_len=5)
            if abs(m.accel_normal) > 6.0:
                a_dir = m.accel_vec.normalized()
                a_px = clamp(abs(m.current_g) * 1.9, 10.0, 64.0)
                ax = sx + a_dir.x * a_px
                ay = sy - a_dir.y * a_px
                _draw_arrow(surface, COLORS["accel_vec"], (sx, sy), (ax, ay), width=2, head_len=6)

        c, s = math.cos(m.heading), math.sin(m.heading)
        if m.motor_phase in ("BOOST", "SUSTAIN"):
            plume_len = 15.0 if m.motor_phase == "BOOST" else 8.0
            plume_w = 3.0 if m.motor_phase == "BOOST" else 1.8
            jitter = math.sin(m.age * 90.0) * 2.0
            outer = [(-8, plume_w), (-8 - plume_len - jitter, 0), (-8, -plume_w)]
            outer_pts = [(sx + px * c - py * s, sy - (px * s + py * c)) for px, py in outer]
            pygame.draw.polygon(surface, (235, 196, 128), outer_pts)

        body = [(11, 0), (5, 2.0), (-5, 2.0), (-9, 5), (-10, 4.2), (-8, 1.8), (-9, -1.8), (-10, -4.2), (-9, -5), (-5, -2.0), (5, -2.0)]
        poly = [(sx + px * c - py * s, sy - (px * s + py * c)) for px, py in body]

        if selected and show_tags:
            b = 13
            for ox, oy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                cx, cy = int(sx + ox * b), int(sy + oy * b)
                pygame.draw.line(surface, m.color, (cx, cy), (cx - ox * 4, cy), 1)
                pygame.draw.line(surface, m.color, (cx, cy), (cx, cy - oy * 4), 1)

        pygame.draw.polygon(surface, m.color, poly)
        pygame.draw.polygon(surface, COLORS["white"], poly, 1)

        if show_tags:
            l1 = m.label + (" [DECOY]" if m.seeker_status == "SPOOFED" else "")
            l2 = f"M{m.mach:.2f}  {abs(m.current_g):.1f}G"
            self._draw_data_block(surface, (sx, sy), 18, 22, l1, l2, m.color, fonts)
        elif m.seeker_status == "SPOOFED":
            lbl = fonts.mono_xs.render("DECOYED", True, COLORS["alert"])
            surface.blit(lbl, (sx + 12, sy + 6))

    def _draw_effects(
        self,
        surface: pygame.Surface,
        alpha_surf: pygame.Surface,
        viewport: pygame.Rect,
        camera: TacticalCamera,
        effects: EffectsManager,
    ) -> None:
        for w in effects.shockwaves:
            frac = clamp(w.age / w.duration, 0.0, 1.0)
            ease = 1.0 - (1.0 - frac) ** 3
            r_px = max(3, int(w.max_radius_m * ease * camera.zoom))
            sx, sy = camera.world_to_screen(w.pos)
            lx, ly = int(sx - viewport.left), int(sy - viewport.top)
            a_ring = int(170 * (1.0 - frac))
            a_fill = int(32 * (1.0 - frac) ** 2)
            if a_fill > 2:
                pygame.draw.circle(alpha_surf, (w.color[0], w.color[1], w.color[2], a_fill), (lx, ly), r_px)
            pygame.draw.circle(alpha_surf, (w.color[0], w.color[1], w.color[2], a_ring), (lx, ly), r_px, 1)

        for p in effects.sparks:
            frac = clamp(1.0 - p.age / p.lifetime, 0.0, 1.0)
            sx, sy = camera.world_to_screen(p.pos)
            col = (int(p.color[0] * frac), int(p.color[1] * frac), int(p.color[2] * frac))
            r = max(1, int(p.size * frac))
            pygame.draw.circle(surface, col, (int(sx), int(sy)), r)

    def _draw_scope_hud_chrome(
        self,
        surface: pygame.Surface,
        plot_rect: pygame.Rect,
        sim: SimulationEngine,
        camera: TacticalCamera,
        fonts: FontBank,
    ) -> None:
        # Quiet, unobtrusive 2-line HUD in top-left corner
        sel_m = sim.get_selected_missile()
        law_tag = f" · {sel_m.guidance_law}" if (sel_m and not sim.scenario.comparison_mode) else ""
        title_str = f"{sim.scenario.name}{law_tag}"
        if sim.paused:
            title_str += "  [PAUSED]"
        surface.blit(fonts.ui_md.render(title_str, True, COLORS["text_primary"]), (plot_rect.left + 16, plot_rect.top + 14))

        if sel_m is not None and sel_m.last_guidance is not None:
            g = sel_m.last_guidance
            r_str = f"{g.range_m / 1000.0:.2f} km" if g.range_m >= 1000 else f"{g.range_m:.0f} m"
            telem_line = f"Range {r_str}   Vc {g.closing_vel:+.0f} m/s   Mach {sel_m.mach:.2f}   Load {abs(sel_m.current_g):.1f} G"
            surface.blit(fonts.mono_xs.render(telem_line, True, COLORS["text_muted"]), (plot_rect.left + 16, plot_rect.top + 34))

        # Bottom-left minimal controls hint + subtle scale bar
        hint = "Arrows/WASD: Steer  ·  C: Chaff  ·  Space: Shoot  ·  Click: Launch  ·  R: Reset  ·  Tab: Options"
        surface.blit(fonts.ui_xs.render(hint, True, COLORS["text_muted"]), (plot_rect.left + 16, plot_rect.bottom - 24))

        # Subtle scale bar in bottom-right of canvas
        bar_target_px = 90.0
        raw_m = bar_target_px / max(camera.zoom, 1e-4)
        nice_bars = [50, 100, 200, 500, 1000, 2000, 5000, 10000]
        bar_m = min(nice_bars, key=lambda b: abs(b - raw_m))
        bar_px = int(bar_m * camera.zoom)
        b_lbl = f"{bar_m / 1000:.0f} km" if bar_m >= 1000 else f"{bar_m} m"
        lbl_surf = fonts.mono_xs.render(b_lbl, True, COLORS["text_muted"])
        bx = plot_rect.right - bar_px - lbl_surf.get_width() - 24
        by = plot_rect.bottom - 18
        pygame.draw.line(surface, COLORS["text_muted"], (bx, by), (bx + bar_px, by), 1)
        pygame.draw.line(surface, COLORS["text_muted"], (bx, by - 3), (bx, by + 2), 1)
        pygame.draw.line(surface, COLORS["text_muted"], (bx + bar_px, by - 3), (bx + bar_px, by + 2), 1)
        surface.blit(lbl_surf, (bx + bar_px + 6, by - 7))

    def _draw_endgame_pip(
        self,
        surface: pygame.Surface,
        plot_rect: pygame.Rect,
        sim: SimulationEngine,
        fonts: FontBank,
    ) -> None:
        """Render clean graphite-framed Terminal View magnifier when active range < 2.4 km."""
        m, t, rng = sim.get_closest_active_engagement()
        if m is None or t is None or rng > 2400.0:
            return

        size = 196
        box = pygame.Rect(plot_rect.right - size - 14, plot_rect.bottom - size - 14, size, size)
        pip_surf = pygame.Surface((size, size), pygame.SRCALPHA)
        pip_surf.fill((16, 20, 25, 240))

        mid_w = (m.pos + t.pos) * 0.5
        span_m = clamp(rng * 1.45, 160.0, 2200.0)
        pip_zoom = (size * 0.78) / span_m
        cx, cy = size * 0.5, size * 0.5

        def to_pip(wpos: Vec2) -> Tuple[float, float]:
            return (cx + (wpos.x - mid_w.x) * pip_zoom, cy - (wpos.y - mid_w.y) * pip_zoom)

        # Clean reticle
        pygame.draw.line(pip_surf, (38, 46, 56, 200), (0, int(cy)), (size, int(cy)), 1)
        pygame.draw.line(pip_surf, (38, 46, 56, 200), (int(cx), 0), (int(cx), size), 1)
        pygame.draw.circle(pip_surf, (42, 52, 64, 180), (int(cx), int(cy)), int(size * 0.34), 1)

        m_tail = list(m.trail)[-40:]
        if len(m_tail) >= 2:
            pygame.draw.lines(pip_surf, (m.color[0], m.color[1], m.color[2], 140), False, [to_pip(Vec2(px, py)) for px, py, _, _ in m_tail], 1)
        t_tail = list(t.trail)[-40:]
        if len(t_tail) >= 2:
            pygame.draw.lines(pip_surf, (t.color[0], t.color[1], t.color[2], 140), False, [to_pip(Vec2(px, py)) for px, py, _ in t_tail], 1)

        ms = to_pip(m.pos)
        ts = to_pip(t.pos)

        fuze_px = max(3, int(sim.params.proximity_fuze_m * pip_zoom))
        pygame.draw.circle(pip_surf, (96, 186, 134, 42), (int(ms[0]), int(ms[1])), fuze_px)
        pygame.draw.circle(pip_surf, (96, 186, 134, 160), (int(ms[0]), int(ms[1])), fuze_px, 1)

        pygame.draw.aaline(pip_surf, COLORS["los_line"], ms, ts)

        tc, ts_sin = math.cos(t.heading), math.sin(t.heading)
        t_pts = [(ts[0] + px * tc - py * ts_sin, ts[1] - (px * ts_sin + py * tc)) for px, py in [(8, 0), (-5, 5), (-3, 0), (-5, -5)]]
        pygame.draw.polygon(pip_surf, t.color, t_pts)

        mc, ms_sin = math.cos(m.heading), math.sin(m.heading)
        m_pts = [(ms[0] + px * mc - py * ms_sin, ms[1] - (px * ms_sin + py * mc)) for px, py in [(8, 0), (-5, 2.5), (-5, -2.5)]]
        pygame.draw.polygon(pip_surf, m.color, m_pts)

        surface.blit(pip_surf, box.topleft)
        # Header strip inside Terminal View
        hdr_bar = pygame.Rect(box.x, box.y, box.w, 22)
        pygame.draw.rect(surface, COLORS["bg_panel"], hdr_bar)
        pygame.draw.line(surface, COLORS["border"], (box.x, box.y + 22), (box.right, box.y + 22), 1)
        pygame.draw.rect(surface, COLORS["border_bright"], box, width=1)

        hdr = fonts.ui_xs.render("Terminal View", True, COLORS["text_secondary"])
        rng_lbl = fonts.mono_xs.render(f"{rng:5.1f} m", True, COLORS["text_primary"])
        surface.blit(hdr, (box.x + 8, box.y + 4))
        surface.blit(rng_lbl, (box.right - rng_lbl.get_width() - 8, box.y + 5))

        if m.last_guidance is not None:
            bot = fonts.mono_xs.render(f"ZEM {m.last_guidance.zem_mag:4.1f} m   {m.current_g:+.1f} G", True, COLORS["text_muted"])
            surface.blit(bot, (box.x + 8, box.bottom - 17))
