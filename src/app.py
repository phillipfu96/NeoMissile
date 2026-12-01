"""Main Pygame application: uncluttered full-canvas ProNav view with collapsible Options drawer."""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

import pygame

from .camera import CAMERA_MODES, TacticalCamera
from .config import (
    COLORS,
    DEFAULT_HEIGHT,
    DEFAULT_WIDTH,
    MIN_HEIGHT,
    MIN_WIDTH,
    SIDE_PANEL_WIDTH,
    TARGET_FPS,
    OverlayFlags,
)
from .effects import EffectsManager
from .entities import TARGET_BEHAVIOR_ORDER
from .guidance import GUIDANCE_LAWS, GUIDANCE_ORDER
from .math_utils import Vec2, clamp
from .scenarios import SCENARIOS
from .simulation import SimulationEngine
from .ui.renderer import TacticalScopeRenderer
from .ui.telemetry import (
    draw_debrief_overlay,
    draw_dual_oscilloscope,
    draw_instrumentation_block,
    draw_section_header,
)
from .ui.widgets import ActionButton, ChipGroup, FontBank, ListSelector, PrecisionSlider, TabStrip

BEHAVIOR_SHORT = {
    "TERMINAL_BREAK": "Break",
    "WEAVE": "Weave",
    "ORBIT": "Orbit",
    "CONSTANT": "Const",
    "SKIM_JINK": "Jink",
    "BALLISTIC": "Ballist",
    "WAYPOINT": "Wpt",
    "MANUAL": "Manual",
}

TIME_SCALES = [0.25, 0.5, 1.0, 2.0, 4.0]


class AegisSimulatorApp:
    """Clean full-window 2D Proportional Navigation simulator with optional advanced drawer."""

    def __init__(
        self,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        fps: int = TARGET_FPS,
        headless: bool = False,
    ) -> None:
        pygame.init()
        pygame.display.set_caption("ProNav 2D")
        flags = pygame.RESIZABLE | pygame.DOUBLEBUF if not headless else 0
        self.screen = pygame.display.set_mode((width, height), flags)
        self.width = width
        self.height = height
        self.fps = fps
        self.clock = pygame.time.Clock()
        self.running = True

        self.fonts = FontBank()
        self.sim = SimulationEngine()
        self.camera = TacticalCamera()
        self.effects = EffectsManager()
        self.renderer = TacticalScopeRenderer()
        self.overlays = OverlayFlags()

        # Hidden by default so the simulator starts clean & focused like the original!
        self.drawer_open = False
        self.panel_scroll_y = 0
        self.panel_max_scroll = 0
        self.panning = False
        self.last_mouse_pos = (0, 0)
        self.cursor_world = Vec2(0.0, 0.0)
        self.debrief_close_rect: Optional[pygame.Rect] = None
        self.missile_tab_rects: List[Tuple[int, pygame.Rect]] = []

        self._init_widgets()
        self._layout_ui()
        self._sync_widgets_from_sim()
        self._snap_camera_to_scenario()

    def _init_widgets(self) -> None:
        # Minimal 3-button floating corner strip
        self.btn_reset = ActionButton(pygame.Rect(0, 0, 56, 24), "Reset")
        self.btn_play = ActionButton(pygame.Rect(0, 0, 58, 24), "Pause")
        self.btn_options = ActionButton(pygame.Rect(0, 0, 96, 24), "Options [Tab]", emphasize=True)

        # Controls inside the collapsible Options drawer
        self.btn_step = ActionButton(pygame.Rect(0, 0, 48, 22), "Step")
        self.btn_cam = ActionButton(pygame.Rect(0, 0, 84, 22), "Cam: Auto")
        self.speed_buttons: List[Tuple[float, ActionButton]] = [
            (s, ActionButton(pygame.Rect(0, 0, 36, 22), f"{s:g}x", active=(s == 1.0)))
            for s in TIME_SCALES
        ]

        self.inspector_tabs = TabStrip([
            ("SCENARIOS", "Scenarios"),
            ("PARAMS", "Guidance & Physics"),
            ("DISPLAY", "Overlays"),
        ])

        self.scenario_list = ListSelector(
            [(s.key, f"{idx + 1}. {s.name}", s.subtitle) for idx, s in enumerate(SCENARIOS)]
        )
        self.guidance_chips = ChipGroup([(k, k) for k in GUIDANCE_ORDER], cols=4)
        self.behavior_chips = ChipGroup([(k, BEHAVIOR_SHORT[k]) for k in TARGET_BEHAVIOR_ORDER], cols=4)
        self.overlay_chips = ChipGroup(
            [
                ("los", "LOS Line"),
                ("vectors", "Vectors"),
                ("trails", "Trails"),
                ("radar_grid", "Grid"),
                ("pip", "PIP Lead"),
                ("seeker_fov", "Seeker Cone"),
                ("zem", "ZEM Vector"),
                ("endgame_pip", "Terminal Zoom"),
                ("data_tags", "Data Blocks"),
                ("axis_rulers", "Axis Rulers"),
            ],
            cols=2,
            multi_toggle=True,
        )

        self.sliders: List[PrecisionSlider] = [
            PrecisionSlider("nav_constant", "Navigation Constant (N)", 1.5, 7.0, 3.6, "{:.2f}", ""),
            PrecisionSlider("missile_max_g", "Missile Max Lateral Load", 10.0, 60.0, 32.0, "{:.0f}", "G"),
            PrecisionSlider("autopilot_tau", "Autopilot Lag (tau)", 0.01, 0.55, 0.12, "{:.2f}", "s"),
            PrecisionSlider("target_speed", "Target Speed", 160.0, 850.0, 370.0, "{:.0f}", "m/s"),
            PrecisionSlider("target_max_g", "Target Max G-Load", 0.0, 12.0, 8.5, "{:.1f}", "G"),
            PrecisionSlider("seeker_noise", "Seeker Glint Noise", 0.0, 1.0, 0.04, "{:.2f}", ""),
        ]

    def _viewport_rect(self) -> pygame.Rect:
        w = self.width - (SIDE_PANEL_WIDTH if self.drawer_open else 0)
        return pygame.Rect(0, 0, max(400, w), max(300, self.height))

    def _panel_rect(self) -> pygame.Rect:
        return pygame.Rect(self.width - SIDE_PANEL_WIDTH, 0, SIDE_PANEL_WIDTH, self.height)

    def _layout_ui(self) -> None:
        vp = self._viewport_rect()
        self.camera.set_viewport(vp.x, vp.y, vp.w, vp.h)

        # Position minimal 3-button strip in top-right of active canvas
        top_y = 12 + (22 if (self.overlays.radar_grid and self.overlays.axis_rulers) else 0)
        rx = vp.right - 14
        self.btn_options.rect = pygame.Rect(rx - 98, top_y, 98, 24)
        rx -= 104
        self.btn_play.rect = pygame.Rect(rx - 58, top_y, 58, 24)
        rx -= 64
        self.btn_reset.rect = pygame.Rect(rx - 56, top_y, 56, 24)

    def _toggle_drawer(self) -> None:
        self.drawer_open = not self.drawer_open
        self._layout_ui()

    def _sync_widgets_from_sim(self) -> None:
        p = self.sim.params
        self.scenario_list.selected_key = self.sim.scenario.key
        self.guidance_chips.selected_key = p.guidance_law
        self.behavior_chips.selected_key = p.target_behavior
        for sl in self.sliders:
            sl.value = float(getattr(p, sl.key))
        for k in self.overlay_chips.toggles:
            self.overlay_chips.toggles[k] = bool(getattr(self.overlays, k))

    def _snap_camera_to_scenario(self) -> None:
        pts: List[Vec2] = [t.pos for t in self.sim.targets] + [m.pos for m in self.sim.missiles]
        if pts:
            self.camera.snap_to_points(pts, padding_frac=0.32)

    def _fit_points(self) -> List[Vec2]:
        pts: List[Vec2] = [t.pos for t in self.sim.targets if t.alive]
        pts.extend(m.pos for m in self.sim.missiles if m.active)
        if not pts:
            pts = [t.pos for t in self.sim.targets] + [m.pos for m in self.sim.missiles]
        return pts

    def _reset_and_snap(self, scenario_key: Optional[str] = None, reset_params: bool = False) -> None:
        self.effects.clear()
        self.sim.paused = False
        if scenario_key is not None:
            self.sim.load_scenario(scenario_key, reset_params=reset_params)
        else:
            self.sim.reset_engagement()
        self._sync_widgets_from_sim()
        self.camera.mode = "AUTO"
        self._snap_camera_to_scenario()
        for m in self.sim.missiles:
            self.effects.spawn_launch_flash(m.pos, m.heading)

    def _handle_scope_click(self, pos: Tuple[int, int]) -> None:
        if self.debrief_close_rect is not None and self.debrief_close_rect.collidepoint(pos):
            self.sim.debrief_dismissed = True
            return

        for m in self.sim.missiles:
            sx, sy = self.camera.world_to_screen(m.pos)
            if math.hypot(pos[0] - sx, pos[1] - sy) <= 20.0:
                self.sim.selected_missile_id = m.id
                return
        for t in self.sim.targets:
            if not t.alive:
                continue
            sx, sy = self.camera.world_to_screen(t.pos)
            if math.hypot(pos[0] - sx, pos[1] - sy) <= 22.0:
                self.sim.selected_target_id = t.id
                return

        world_pt = self.camera.screen_to_world(pos[0], pos[1])
        sel_t = self.sim.get_selected_target()
        if sel_t is not None and sel_t.alive and sel_t.behavior == "WAYPOINT":
            sel_t.waypoint = world_pt
            return

        m = self.sim.launch_interceptor_at(world_pt)
        if m is not None:
            self.effects.spawn_launch_flash(m.pos, m.heading)

    def _handle_events(self) -> None:
        vp = self._viewport_rect()
        panel = self._panel_rect()

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
                return

            if event.type == pygame.VIDEORESIZE:
                self.width = max(MIN_WIDTH, event.w)
                self.height = max(MIN_HEIGHT, event.h)
                self.screen = pygame.display.set_mode((self.width, self.height), pygame.RESIZABLE | pygame.DOUBLEBUF)
                self._layout_ui()
                continue

            if event.type == pygame.MOUSEMOTION:
                self.last_mouse_pos = event.pos
                if vp.collidepoint(event.pos):
                    self.cursor_world = self.camera.screen_to_world(event.pos[0], event.pos[1])
                if self.panning:
                    self.camera.pan_by_screen_delta(event.rel[0], event.rel[1])

            if event.type == pygame.MOUSEBUTTONUP and event.button in (2, 3):
                self.panning = False

            if event.type == pygame.KEYDOWN:
                self._handle_keydown(event.key)
                continue

            if event.type == pygame.MOUSEWHEEL:
                mx, my = pygame.mouse.get_pos()
                if self.drawer_open and panel.collidepoint((mx, my)):
                    self.panel_scroll_y = int(clamp(self.panel_scroll_y - event.y * 28, 0, self.panel_max_scroll))
                elif vp.collidepoint((mx, my)):
                    factor = 1.15 if event.y > 0 else (1.0 / 1.15)
                    self.camera.zoom_at_screen_point(mx, my, factor)
                continue

            # Minimal floating top-right buttons
            if self.btn_options.handle_event(event):
                self._toggle_drawer()
                continue
            if self.btn_play.handle_event(event):
                self.sim.paused = not self.sim.paused
                continue
            if self.btn_reset.handle_event(event):
                self._reset_and_snap(reset_params=False)
                continue

            # Collapsible Options drawer events
            if self.drawer_open and event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP, pygame.MOUSEMOTION):
                if self.btn_step.handle_event(event):
                    self.sim.paused = True
                    self.sim.step_single_frame()
                    continue
                if self.btn_cam.handle_event(event):
                    idx = (CAMERA_MODES.index(self.camera.mode) + 1) % len(CAMERA_MODES)
                    self.camera.mode = CAMERA_MODES[idx]
                    continue
                speed_clicked = False
                for scale, sbtn in self.speed_buttons:
                    if sbtn.handle_event(event):
                        self.sim.time_scale = scale
                        speed_clicked = True
                if speed_clicked:
                    continue

                if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    tab_hit = False
                    for mid, trect in self.missile_tab_rects:
                        if trect.collidepoint(event.pos):
                            self.sim.selected_missile_id = mid
                            tab_hit = True
                            break
                    if tab_hit:
                        continue

                if self.inspector_tabs.handle_event(event) is not None:
                    self.panel_scroll_y = 0
                    continue

                active_tab = self.inspector_tabs.active_key
                if active_tab == "SCENARIOS":
                    sc_hit = self.scenario_list.handle_event(event)
                    if sc_hit is not None:
                        self._reset_and_snap(sc_hit, reset_params=True)
                        continue
                elif active_tab == "DISPLAY":
                    ov_hit = self.overlay_chips.handle_event(event)
                    if ov_hit is not None:
                        setattr(self.overlays, ov_hit, self.overlay_chips.toggles[ov_hit])
                        self._layout_ui()
                        continue
                else:  # PARAMS
                    gl_hit = self.guidance_chips.handle_event(event)
                    if gl_hit is not None:
                        self.sim.params.guidance_law = gl_hit
                        self.sim.apply_live_param_changes()
                        continue

                    bh_hit = self.behavior_chips.handle_event(event)
                    if bh_hit is not None:
                        self.sim.params.target_behavior = bh_hit
                        self.sim.apply_live_param_changes()
                        continue

                    slider_changed = False
                    for sl in self.sliders:
                        if sl.handle_event(event):
                            setattr(self.sim.params, sl.key, sl.value)
                            slider_changed = True
                    if slider_changed:
                        self.sim.apply_live_param_changes()
                        continue

                # Absorb clicks inside the drawer so they don't launch missiles on the canvas
                if event.type == pygame.MOUSEBUTTONDOWN and panel.collidepoint(event.pos):
                    continue

            if event.type == pygame.MOUSEBUTTONDOWN and vp.collidepoint(event.pos):
                if event.button in (2, 3):
                    self.panning = True
                elif event.button == 1:
                    self._handle_scope_click(event.pos)

    def _handle_keydown(self, key: int) -> None:
        in_manual = any(t.behavior == "MANUAL" and t.alive for t in self.sim.targets)

        if key == pygame.K_TAB:
            self._toggle_drawer()
        elif key == pygame.K_r:
            self._reset_and_snap(reset_params=False)
        elif key == pygame.K_p or (key == pygame.K_SPACE and not in_manual):
            self.sim.paused = not self.sim.paused
        elif key == pygame.K_PERIOD:
            self.sim.paused = True
            self.sim.step_single_frame()
        elif key == pygame.K_ESCAPE:
            if not self.sim.debrief_dismissed and self.sim.engagement_complete:
                self.sim.debrief_dismissed = True
            elif self.drawer_open:
                self._toggle_drawer()
        elif key == pygame.K_v:
            idx = (CAMERA_MODES.index(self.camera.mode) + 1) % len(CAMERA_MODES)
            self.camera.mode = CAMERA_MODES[idx]
        elif key == pygame.K_c:
            for t in self.sim.targets:
                if t.alive:
                    t.request_chaff()
        elif key == pygame.K_l:
            vp = self._viewport_rect()
            wpos = self.camera.screen_to_world(vp.left + vp.w * 0.15, vp.bottom - vp.h * 0.22)
            m = self.sim.launch_interceptor_at(wpos)
            if m is not None:
                self.effects.spawn_launch_flash(m.pos, m.heading)
        elif pygame.K_1 <= key <= pygame.K_7:
            idx = key - pygame.K_1
            if idx < len(SCENARIOS):
                self._reset_and_snap(SCENARIOS[idx].key, reset_params=True)

    def _update_manual_pilot_input(self) -> None:
        keys = pygame.key.get_pressed()
        for t in self.sim.targets:
            if not t.alive or t.behavior != "MANUAL":
                continue
            turn = 0.0
            if keys[pygame.K_LEFT] or keys[pygame.K_a]:
                turn += 1.0
            if keys[pygame.K_RIGHT] or keys[pygame.K_d]:
                turn -= 1.0
            t.manual_turn = turn
            t.afterburner = bool(keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT] or keys[pygame.K_UP] or keys[pygame.K_w])
            t.manual_throttle = -1.0 if (keys[pygame.K_DOWN] or keys[pygame.K_s]) else 0.0
            if keys[pygame.K_SPACE]:
                t.request_ciws()
            if keys[pygame.K_c]:
                t.request_chaff()

    def step_frame(self, real_dt: float) -> None:
        self._update_manual_pilot_input()
        self.sim.update(real_dt)

        for ev in self.sim.consume_events():
            if ev.kind in ("EXPLOSION_DIRECT", "EXPLOSION_PROX", "CIWS_KILL"):
                is_dir = ev.kind == "EXPLOSION_DIRECT"
                self.effects.spawn_explosion(ev.pos, ev.color, scale=ev.scale, is_direct=is_dir)
                self.camera.trigger_shake(7.0 if is_dir else 4.5)

        eff_dt = real_dt * (
            0.2
            if self.sim.paused
            else max(self.sim.time_scale * (0.35 if self.sim.endgame_slowmo_active else 1.0), 0.25)
        )
        self.effects.update(eff_dt)

        sel_m = self.sim.get_selected_missile()
        sel_t = self.sim.get_selected_target()
        self.camera.update(
            real_dt,
            self._fit_points(),
            focus_missile=sel_m.pos if sel_m else None,
            focus_target=sel_t.pos if sel_t else None,
        )

    def render(self) -> None:
        self.screen.fill(COLORS["bg_void"])
        vp = self._viewport_rect()

        self.renderer.render(self.screen, vp, self.sim, self.camera, self.effects, self.overlays, self.fonts)

        self.debrief_close_rect = None
        if (
            not self.sim.scenario.continuous_sandbox
            and self.sim.engagement_complete
            and not self.sim.debrief_dismissed
            and self.sim.missiles
        ):
            self.debrief_close_rect = draw_debrief_overlay(
                self.screen,
                self.fonts,
                vp,
                self.sim.missiles,
                self.sim.scenario.comparison_mode,
            )

        # Draw minimal 3-button corner strip
        self.btn_play.label = "Play" if self.sim.paused else "Pause"
        self.btn_play.active = self.sim.paused
        self.btn_options.label = "Close [Tab]" if self.drawer_open else "Options [Tab]"
        self.btn_options.active = self.drawer_open
        for btn in (self.btn_reset, self.btn_play, self.btn_options):
            btn.draw(self.screen, self.fonts)

        if self.drawer_open:
            self._draw_side_panel(self._panel_rect())

        pygame.display.flip()

    def _draw_side_panel(self, panel: pygame.Rect) -> None:
        pygame.draw.rect(self.screen, COLORS["bg_panel"], panel)
        pygame.draw.line(self.screen, COLORS["border"], (panel.left, panel.top), (panel.left, panel.bottom), 1)

        prev_clip = self.screen.get_clip()
        self.screen.set_clip(panel)

        pad = 14
        x = panel.x + pad
        w = panel.w - pad * 2
        y = panel.y + 12 - self.panel_scroll_y

        # Compact Time-Scale & Camera row inside drawer
        sx = x
        for scale, sbtn in self.speed_buttons:
            sbtn.rect = pygame.Rect(sx, y, 33, 22)
            sbtn.active = abs(self.sim.time_scale - scale) < 1e-3
            sbtn.draw(self.screen, self.fonts)
            sx += 35
        self.btn_step.rect = pygame.Rect(sx + 4, y, 42, 22)
        self.btn_step.draw(self.screen, self.fonts)

        cam_labels = {"AUTO": "Cam: Auto", "TRACK_MSL": "Cam: Msl", "TRACK_TGT": "Cam: Tgt", "FREE": "Cam: Free"}
        self.btn_cam.label = cam_labels.get(self.camera.mode, "Cam: Auto")
        self.btn_cam.active = self.camera.mode != "AUTO"
        self.btn_cam.rect = pygame.Rect(x + w - 72, y, 72, 22)
        self.btn_cam.draw(self.screen, self.fonts)
        y += 32

        # Track selector when multiple interceptors exist
        self.missile_tab_rects.clear()
        if len(self.sim.missiles) > 1:
            n_m = min(len(self.sim.missiles), 5)
            gap = 4
            tw = (w - gap * (n_m - 1)) // n_m
            for idx, m in enumerate(self.sim.missiles[:n_m]):
                tr = pygame.Rect(x + idx * (tw + gap), y, tw, 22)
                self.missile_tab_rects.append((m.id, tr))
                is_sel = m.id == self.sim.selected_missile_id
                bg = COLORS["bg_input_hover"] if is_sel else COLORS["bg_input"]
                pygame.draw.rect(self.screen, bg, tr, border_radius=2)
                pygame.draw.rect(self.screen, m.color if is_sel else COLORS["border_subtle"], tr, width=1, border_radius=2)
                pygame.draw.rect(self.screen, m.color, (tr.x + 4, tr.centery - 3, 5, 5))
                tab_txt = m.label.split()[0] if len(m.label) > 7 else m.label
                lbl = self.fonts.mono_xs.render(tab_txt, True, COLORS["white"] if is_sel else COLORS["text_secondary"])
                self.screen.blit(lbl, (tr.x + 13, tr.centery - lbl.get_height() // 2))
            y += 30

        sel_m = self.sim.get_selected_missile()
        sel_t = self.sim.get_selected_target()

        # Telemetry readout + strip charts
        y = draw_instrumentation_block(self.screen, self.fonts, x, y, w, sel_m, sel_t, self.sim.params.missile_max_g)
        y = draw_dual_oscilloscope(self.screen, self.fonts, x, y, w, sel_m, self.sim.params.missile_max_g)

        # 3-tab section
        th = self.inspector_tabs.layout(x, y, w, height=28)
        self.inspector_tabs.draw(self.screen, self.fonts)
        y += th + 12

        active_tab = self.inspector_tabs.active_key
        if active_tab == "SCENARIOS":
            h = self.scenario_list.layout(x, y, w, row_h=40, gap=4)
            self.scenario_list.draw(self.screen, self.fonts)
            y += h + 12
        elif active_tab == "DISPLAY":
            y = draw_section_header(self.screen, self.fonts, x, y, w, "Canvas Overlays")
            h = self.overlay_chips.layout(x, y, w, chip_h=26, gap=5)
            self.overlay_chips.draw(self.screen, self.fonts)
            y += h + 16
        else:  # PARAMS
            active_law = sel_m.guidance_law if sel_m else self.sim.params.guidance_law
            law_meta = GUIDANCE_LAWS.get(active_law, GUIDANCE_LAWS["TPN"])
            y = draw_section_header(self.screen, self.fonts, x, y, w, "Guidance Law", law_meta["name"], COLORS["text_secondary"])
            h = self.guidance_chips.layout(x, y, w, chip_h=24, gap=4)
            self.guidance_chips.draw(self.screen, self.fonts)
            y += h + 5
            self.screen.blit(self.fonts.mono_xs.render(law_meta["formula"], True, COLORS["text_muted"]), (x, y))
            y += 20

            y = draw_section_header(self.screen, self.fonts, x, y, w, "Target Profile")
            h = self.behavior_chips.layout(x, y, w, chip_h=24, gap=4)
            self.behavior_chips.draw(self.screen, self.fonts)
            y += h + 14

            y = draw_section_header(self.screen, self.fonts, x, y, w, "Physics & Seeker")
            for sl in self.sliders:
                sl.set_rect(pygame.Rect(x, y, w, 32))
                sl.draw(self.screen, self.fonts)
                y += 35

        content_h = (y + self.panel_scroll_y) - panel.y
        self.panel_max_scroll = max(0, content_h - panel.h)
        self.panel_scroll_y = int(clamp(self.panel_scroll_y, 0, self.panel_max_scroll))

        if self.panel_max_scroll > 0:
            sb_h = max(28, int(panel.h * (panel.h / max(content_h, 1))))
            sb_y = panel.y + int((panel.h - sb_h) * (self.panel_scroll_y / self.panel_max_scroll))
            pygame.draw.rect(self.screen, COLORS["border_bright"], (panel.right - 4, sb_y, 3, sb_h))

        self.screen.set_clip(prev_clip)

    def run(self) -> None:
        while self.running:
            real_dt = min(self.clock.tick(self.fps) / 1000.0, 0.05)
            self._handle_events()
            self.step_frame(real_dt)
            self.render()
        pygame.quit()
