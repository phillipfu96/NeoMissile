"""Engineering telemetry readout tables, labeled strip charts, and debrief summary."""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

import pygame

from ..config import COLORS, GRAVITY
from ..entities import Missile, Target, TelemetrySample
from ..math_utils import clamp
from .widgets import FontBank


def draw_section_header(
    surface: pygame.Surface,
    fonts: FontBank,
    x: int,
    y: int,
    w: int,
    title: str,
    right_tag: str = "",
    tag_color: Tuple[int, int, int] = COLORS["text_muted"],
) -> int:
    """Clean utilitarian section label with subtle bottom rule."""
    lbl = fonts.ui_xs.render(title.upper(), True, COLORS["text_muted"])
    surface.blit(lbl, (x, y))
    if right_tag:
        rt = fonts.mono_xs.render(right_tag, True, tag_color)
        surface.blit(rt, (x + w - rt.get_width(), y + 1))
    pygame.draw.line(surface, COLORS["border_subtle"], (x, y + 15), (x + w, y + 15), 1)
    return y + 21


def draw_instrumentation_block(
    surface: pygame.Surface,
    fonts: FontBank,
    x: int,
    y: int,
    w: int,
    missile: Optional[Missile],
    target: Optional[Target],
    max_g: float,
) -> int:
    """Render clean tabular flight telemetry (2 columns x 3 rows) + hairline G-load bar."""
    status_tag = "IDLE"
    status_col = COLORS["text_muted"]
    if missile is not None:
        if missile.active:
            status_tag = f"{missile.motor_phase} · {missile.seeker_status}"
            if missile.seeker_status == "SPOOFED":
                status_col = COLORS["alert"]
            elif missile.seeker_status == "GIMBAL_LIM":
                status_col = COLORS["warn"]
            else:
                status_col = COLORS["ok"]
        else:
            status_tag = missile.metrics.outcome.replace("_", " ")
            status_col = COLORS["ok"] if ("HIT" in status_tag or "KILL" in status_tag) else COLORS["alert"]

    y = draw_section_header(surface, fonts, x, y, w, "Telemetry", status_tag, status_col)

    g_out = missile.last_guidance if missile is not None else None
    rng_str = (
        f"{g_out.range_m / 1000.0:.2f} km"
        if (g_out and g_out.range_m >= 1000.0)
        else (f"{g_out.range_m:.0f} m" if g_out else "--")
    )
    vc_str = f"{g_out.closing_vel:+.0f} m/s" if g_out else "--"
    tgo_str = f"{g_out.t_go:.2f} s" if (g_out and missile and missile.active) else "--"
    los_str = f"{math.degrees(g_out.los_rate):+.2f} °/s" if g_out else "--"
    zem_str = f"{g_out.zem_mag:.1f} m" if g_out else "--"
    mach_str = f"M {missile.mach:.2f}" if missile else "--"

    rows = [
        (("Range", rng_str, COLORS["text_primary"]), ("Closing Vc", vc_str, COLORS["text_primary"])),
        (("Time-to-Go", tgo_str, COLORS["text_primary"]), ("LOS Rate", los_str, COLORS["text_primary"])),
        (("ZEM", zem_str, COLORS["ok"] if (g_out and g_out.zem_mag < 20.0) else COLORS["text_primary"]), ("Mach", mach_str, COLORS["text_primary"])),
    ]

    col_gap = 14
    col_w = (w - col_gap) // 2
    row_h = 22
    for left_item, right_item in rows:
        for col_idx, (k_txt, v_txt, v_col) in enumerate((left_item, right_item)):
            cx = x + col_idx * (col_w + col_gap)
            ks = fonts.ui_xs.render(k_txt, True, COLORS["text_muted"])
            vs = fonts.mono_sm.render(v_txt, True, v_col)
            surface.blit(ks, (cx, y + 3))
            surface.blit(vs, (cx + col_w - vs.get_width(), y + 2))
        pygame.draw.line(surface, COLORS["border_subtle"], (x, y + row_h - 1), (x + w, y + row_h - 1), 1)
        y += row_h

    y += 7

    # Clean hairline Lateral G meter
    cur_g = abs(missile.current_g) if missile else 0.0
    cmd_g = abs(missile.accel_cmd / GRAVITY) if missile else 0.0
    g_frac = clamp(cur_g / max(max_g, 1.0), 0.0, 1.0)
    cmd_frac = clamp(cmd_g / max(max_g, 1.0), 0.0, 1.0)

    g_lbl = fonts.ui_xs.render("Lateral Load", True, COLORS["text_muted"])
    g_val = fonts.mono_xs.render(f"{cur_g:4.1f} / {max_g:.0f} G", True, COLORS["text_primary"])
    surface.blit(g_lbl, (x, y))
    surface.blit(g_val, (x + w - g_val.get_width(), y))
    y += 15

    bar = pygame.Rect(x, y, w, 6)
    pygame.draw.rect(surface, COLORS["bg_input"], bar)
    if g_frac > 0.005:
        bar_col = COLORS["alert"] if g_frac > 0.85 else (COLORS["warn"] if g_frac > 0.62 else COLORS["accent"])
        pygame.draw.rect(surface, bar_col, pygame.Rect(bar.x, bar.y, max(2, int(bar.w * g_frac)), bar.h))
    cmd_x = bar.x + int(bar.w * cmd_frac)
    pygame.draw.line(surface, COLORS["white"], (cmd_x, bar.y - 2), (cmd_x, bar.bottom + 1), 1)
    pygame.draw.rect(surface, COLORS["border"], bar, width=1)

    return y + 14


def draw_dual_oscilloscope(
    surface: pygame.Surface,
    fonts: FontBank,
    x: int,
    y: int,
    w: int,
    missile: Optional[Missile],
    max_g: float,
) -> int:
    """Render two clean flight-test strip charts with labeled Y-axes."""
    samples: List[TelemetrySample] = list(missile.telemetry) if missile else []

    # Chart 1: Lateral Acceleration (G)
    h1 = 74
    rect1 = pygame.Rect(x, y, w, h1)
    span_g = max(max_g * 1.05, 10.0)
    _draw_strip_chart(
        surface,
        fonts,
        rect1,
        title="Lateral Accel (G)",
        y_top=f"+{int(max_g)}",
        y_mid="0",
        y_bot=f"-{int(max_g)}",
        legend=[("Act", COLORS["accent"]), ("Cmd", COLORS["warn"])],
    )
    if len(samples) >= 2:
        _draw_trace(surface, rect1, [s.g_cmd for s in samples], -span_g, span_g, COLORS["warn"], width=1)
        _draw_trace(surface, rect1, [s.g_actual for s in samples], -span_g, span_g, COLORS["accent"], width=2)

    y += h1 + 8

    # Chart 2: LOS Rate (deg/s) & ZEM (m)
    h2 = 74
    rect2 = pygame.Rect(x, y, w, h2)
    los_vals = [clamp(s.los_rate_deg, -45.0, 45.0) for s in samples]
    los_peak = max(10.0, max((abs(v) for v in los_vals), default=10.0) * 1.15)
    _draw_strip_chart(
        surface,
        fonts,
        rect2,
        title="LOS Rate (°/s) & ZEM",
        y_top=f"+{los_peak:.0f}",
        y_mid="0",
        y_bot=f"-{los_peak:.0f}",
        legend=[("LOS", COLORS["secondary_trace"]), ("ZEM", COLORS["ok"])],
    )
    if len(samples) >= 2:
        zem_vals = [s.zem_m for s in samples]
        zem_max = max(50.0, max(zem_vals) * 1.1)
        _draw_trace(surface, rect2, zem_vals, 0.0, zem_max, COLORS["ok"], width=1)
        _draw_trace(surface, rect2, los_vals, -los_peak, los_peak, COLORS["secondary_trace"], width=2)

    return y + h2 + 10


def _draw_strip_chart(
    surface: pygame.Surface,
    fonts: FontBank,
    rect: pygame.Rect,
    title: str,
    y_top: str,
    y_mid: str,
    y_bot: str,
    legend: List[Tuple[str, Tuple[int, int, int]]],
) -> None:
    # Header line above plot area
    t_surf = fonts.ui_xs.render(title, True, COLORS["text_secondary"])
    surface.blit(t_surf, (rect.x, rect.y))

    lx = rect.right
    for l_txt, l_col in reversed(legend):
        ls = fonts.mono_xs.render(l_txt, True, COLORS["text_muted"])
        lx -= ls.get_width()
        surface.blit(ls, (lx, rect.y))
        lx -= 12
        pygame.draw.line(surface, l_col, (lx, rect.y + 6), (lx + 8, rect.y + 6), 2)
        lx -= 8

    plot = pygame.Rect(rect.x + 28, rect.y + 15, rect.w - 28, rect.h - 15)
    pygame.draw.rect(surface, COLORS["bg_void"], plot)

    # Grid lines
    mid_y = plot.y + plot.h // 2
    pygame.draw.line(surface, COLORS["grid_major"], (plot.left, mid_y), (plot.right, mid_y), 1)
    for frac in (0.25, 0.75):
        gy = plot.y + int(plot.h * frac)
        pygame.draw.line(surface, COLORS["grid_minor"], (plot.left, gy), (plot.right, gy), 1)
    for frac in (0.25, 0.5, 0.75):
        gx = plot.left + int(plot.w * frac)
        pygame.draw.line(surface, COLORS["grid_minor"], (gx, plot.top), (gx, plot.bottom), 1)

    pygame.draw.rect(surface, COLORS["border"], plot, width=1)

    # Numeric Y-axis ticks on left margin
    for txt, py in ((y_top, plot.top - 2), (y_mid, mid_y - 6), (y_bot, plot.bottom - 10)):
        ts = fonts.mono_xs.render(txt, True, COLORS["text_muted"])
        surface.blit(ts, (rect.x + 25 - ts.get_width(), py))


def _draw_trace(
    surface: pygame.Surface,
    rect: pygame.Rect,
    values: List[float],
    vmin: float,
    vmax: float,
    color: Tuple[int, int, int],
    width: int = 2,
) -> None:
    n = len(values)
    if n < 2:
        return
    plot_x = rect.x + 30
    plot_y = rect.y + 17
    plot_w = rect.w - 32
    plot_h = rect.h - 19
    span = max(vmax - vmin, 1e-6)

    pts: List[Tuple[float, float]] = []
    for idx, v in enumerate(values):
        fx = idx / (n - 1)
        fy = clamp((v - vmin) / span, 0.0, 1.0)
        px = plot_x + fx * plot_w
        py = plot_y + plot_h * (1.0 - fy)
        pts.append((px, py))

    if width == 1:
        pygame.draw.aalines(surface, color, False, pts)
    else:
        pygame.draw.lines(surface, color, False, pts, width)


def draw_debrief_overlay(
    surface: pygame.Surface,
    fonts: FontBank,
    viewport: pygame.Rect,
    missiles: List[Missile],
    comparison_mode: bool,
) -> pygame.Rect:
    """Render clean matte flight-test post-engagement report table."""
    is_table = comparison_mode or len(missiles) > 1
    card_w = min(548 if is_table else 400, viewport.w - 48)
    card_h = (74 + len(missiles) * 25) if is_table else 164
    card_x = viewport.x + (viewport.w - card_w) // 2
    card_y = viewport.bottom - card_h - 46
    card = pygame.Rect(card_x, card_y, card_w, card_h)

    overlay = pygame.Surface((card.w, card.h), pygame.SRCALPHA)
    overlay.fill((20, 24, 30, 240))
    surface.blit(overlay, card.topleft)

    pygame.draw.rect(surface, COLORS["border_bright"], card, width=1, border_radius=2)

    title = "Guidance Law Comparison" if is_table else "Engagement Summary"
    t_surf = fonts.ui_md.render(title, True, COLORS["text_primary"])
    surface.blit(t_surf, (card.x + 14, card.y + 10))

    hint = fonts.ui_xs.render("R: Reset   Esc: Close", True, COLORS["text_muted"])
    surface.blit(hint, (card.right - hint.get_width() - 36, card.y + 12))

    close_rect = pygame.Rect(card.right - 26, card.y + 9, 18, 18)
    pygame.draw.rect(surface, COLORS["bg_input"], close_rect, border_radius=2)
    x_surf = fonts.mono_xs.render("x", True, COLORS["text_secondary"])
    surface.blit(x_surf, (close_rect.centerx - x_surf.get_width() // 2, close_rect.centery - x_surf.get_height() // 2 - 1))

    pygame.draw.line(surface, COLORS["border"], (card.x, card.y + 34), (card.right, card.y + 34), 1)

    if is_table:
        ranked = sorted(
            missiles,
            key=lambda m: (
                0 if m.metrics.outcome in ("DIRECT_HIT", "PROX_KILL") else 1,
                m.metrics.min_cpa_m,
                m.metrics.flight_time_s,
            ),
        )
        headers = [("Law", 14), ("Result", 96), ("CPA Miss", 216), ("TOF", 304), ("Peak G", 374), ("Effort", 452)]
        hy = card.y + 42
        for h_txt, hx in headers:
            surface.blit(fonts.ui_xs.render(h_txt, True, COLORS["text_muted"]), (card.x + hx, hy))

        ry = hy + 20
        for rank_idx, m in enumerate(ranked):
            mt = m.metrics
            row_rect = pygame.Rect(card.x + 8, ry - 3, card.w - 16, 22)
            if rank_idx % 2 == 0:
                pygame.draw.rect(surface, (26, 31, 38), row_rect)

            pygame.draw.rect(surface, m.color, (card.x + 14, ry + 3, 6, 6))
            surface.blit(fonts.mono_xs.render(m.label[:9], True, COLORS["text_primary"]), (card.x + 26, ry))

            out_map = {
                "DIRECT_HIT": ("Direct Hit", COLORS["ok"]),
                "PROX_KILL": ("Proximity", COLORS["warn"]),
                "MISSED_GIMBAL": ("Gimbal Loss", COLORS["alert"]),
                "MISSED_CPA": ("Missed", COLORS["alert"]),
                "MISSED_ENERGY": ("Out of Energy", COLORS["alert"]),
                "INTERCEPTED_CIWS": ("CIWS Kill", COLORS["accent"]),
            }
            out_str, out_col = out_map.get(mt.outcome, (mt.outcome, COLORS["text_secondary"]))
            surface.blit(fonts.ui_xs.render(out_str, True, out_col), (card.x + 96, ry))

            cpa_str = f"{mt.min_cpa_m:6.2f} m" if mt.min_cpa_m < 9999 else "--"
            surface.blit(fonts.mono_xs.render(cpa_str, True, COLORS["text_primary"]), (card.x + 216, ry))
            surface.blit(fonts.mono_xs.render(f"{mt.flight_time_s:5.2f} s", True, COLORS["text_secondary"]), (card.x + 304, ry))
            surface.blit(fonts.mono_xs.render(f"{mt.peak_g:5.1f} G", True, COLORS["text_secondary"]), (card.x + 374, ry))
            surface.blit(fonts.mono_xs.render(f"{mt.control_effort / 1000.0:6.1f} k", True, COLORS["text_secondary"]), (card.x + 452, ry))
            ry += 25
    else:
        m = missiles[0]
        mt = m.metrics
        out_map = {
            "DIRECT_HIT": ("Direct Hit", COLORS["ok"]),
            "PROX_KILL": ("Proximity Intercept", COLORS["warn"]),
            "MISSED_GIMBAL": ("Missed (Gimbal Limit)", COLORS["alert"]),
            "MISSED_CPA": ("Missed Target", COLORS["alert"]),
            "MISSED_ENERGY": ("Missed (Low Energy)", COLORS["alert"]),
            "INTERCEPTED_CIWS": ("Destroyed by CIWS", COLORS["accent"]),
        }
        out_str, out_col = out_map.get(mt.outcome, (mt.outcome, COLORS["text_primary"]))
        surface.blit(fonts.ui_lg.render(out_str, True, out_col), (card.x + 14, card.y + 42))
        sub = fonts.mono_xs.render(f"{m.guidance_law}  ·  Aspect {mt.aspect_angle_deg:.0f}°", True, COLORS["text_muted"])
        surface.blit(sub, (card.right - sub.get_width() - 14, card.y + 46))

        stats = [
            ("CPA Miss", f"{mt.min_cpa_m:.2f} m"),
            ("Flight Time", f"{mt.flight_time_s:.2f} s"),
            ("Peak Load", f"{mt.peak_g:.1f} G"),
            ("Terminal Speed", f"M {mt.terminal_mach:.2f}"),
            ("Closing Vc", f"{mt.closing_speed_at_cpa:.0f} m/s"),
            ("Control Effort", f"{mt.control_effort / 1000.0:.1f} k"),
        ]
        sx0 = card.x + 14
        sy0 = card.y + 74
        col_w = (card.w - 28) // 3
        for idx, (k, v) in enumerate(stats):
            r = idx // 3
            c = idx % 3
            px = sx0 + c * col_w
            py = sy0 + r * 40
            surface.blit(fonts.ui_xs.render(k, True, COLORS["text_muted"]), (px, py))
            surface.blit(fonts.mono_md.render(v, True, COLORS["text_primary"]), (px, py + 15))

    return close_rect
