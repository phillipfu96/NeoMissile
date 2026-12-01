"""Restrained industrial aerospace widgets: flat buttons, hairline sliders, tabs, and checkboxes."""

from __future__ import annotations

from typing import List, Optional, Tuple

import pygame

from ..config import COLORS
from ..math_utils import clamp


class FontBank:
    """Clean technical sans + crisp monospace font bank."""

    def __init__(self) -> None:
        mono_candidates = ["Consolas", "Cascadia Mono", "DejaVu Sans Mono", "Courier New"]
        ui_candidates = ["Segoe UI", "DejaVu Sans", "Arial"]

        self.mono_xs = self._load(mono_candidates, 11)
        self.mono_sm = self._load(mono_candidates, 12)
        self.mono_md = self._load(mono_candidates, 13)
        self.mono_lg = self._load(mono_candidates, 15, bold=True)

        self.ui_xs = self._load(ui_candidates, 11)
        self.ui_sm = self._load(ui_candidates, 12)
        self.ui_md = self._load(ui_candidates, 13, bold=True)
        self.ui_lg = self._load(ui_candidates, 14, bold=True)

    @staticmethod
    def _load(candidates: List[str], size: int, bold: bool = False) -> pygame.font.Font:
        for name in candidates:
            try:
                matched = pygame.font.match_font(name, bold=bold)
                if matched:
                    return pygame.font.Font(matched, size)
            except Exception:
                continue
        try:
            return pygame.font.SysFont("monospace", size, bold=bold)
        except Exception:
            return pygame.font.Font(None, size + 2)


class ActionButton:
    """Flat, utilitarian engineering toolbar button (single disciplined accent when active)."""

    def __init__(
        self,
        rect: pygame.Rect,
        label: str,
        active: bool = False,
        emphasize: bool = False,
    ) -> None:
        self.rect = rect
        self.label = label
        self.active = active
        self.emphasize = emphasize
        self.hovered = False

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEMOTION:
            self.hovered = self.rect.collidepoint(event.pos)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rect.collidepoint(event.pos):
                return True
        return False

    def draw(self, surface: pygame.Surface, fonts: FontBank) -> None:
        if self.active:
            bg = COLORS["accent_dim"]
            border = COLORS["accent"]
            txt_col = COLORS["white"]
        elif self.hovered:
            bg = COLORS["bg_input_hover"]
            border = COLORS["border_bright"]
            txt_col = COLORS["text_primary"]
        else:
            bg = COLORS["bg_input"] if self.emphasize else COLORS["bg_panel_alt"]
            border = COLORS["border"]
            txt_col = COLORS["text_primary"] if self.emphasize else COLORS["text_secondary"]

        pygame.draw.rect(surface, bg, self.rect, border_radius=2)
        pygame.draw.rect(surface, border, self.rect, width=1, border_radius=2)

        txt = fonts.ui_sm.render(self.label, True, txt_col)
        tx = self.rect.centerx - txt.get_width() // 2
        ty = self.rect.centery - txt.get_height() // 2
        surface.blit(txt, (tx, ty))


class TabStrip:
    """Clean horizontal underline tab strip for organizing inspector controls."""

    def __init__(self, items: List[Tuple[str, str]]) -> None:
        self.items = items
        self.active_key = items[0][0] if items else ""
        self.rects: List[Tuple[str, pygame.Rect]] = []
        self.hovered_key: Optional[str] = None

    def layout(self, x: int, y: int, width: int, height: int = 28) -> int:
        self.rects.clear()
        n = max(len(self.items), 1)
        tab_w = width // n
        for idx, (key, _) in enumerate(self.items):
            rx = x + idx * tab_w
            w = tab_w if idx < n - 1 else (width - tab_w * (n - 1))
            self.rects.append((key, pygame.Rect(rx, y, w, height)))
        return height

    def handle_event(self, event: pygame.event.Event) -> Optional[str]:
        if event.type == pygame.MOUSEMOTION:
            self.hovered_key = None
            for k, r in self.rects:
                if r.collidepoint(event.pos):
                    self.hovered_key = k
                    break
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for k, r in self.rects:
                if r.collidepoint(event.pos):
                    self.active_key = k
                    return k
        return None

    def draw(self, surface: pygame.Surface, fonts: FontBank) -> None:
        label_map = dict(self.items)
        if not self.rects:
            return
        full_x1 = self.rects[0][1].left
        full_x2 = self.rects[-1][1].right
        bot_y = self.rects[0][1].bottom
        pygame.draw.line(surface, COLORS["border"], (full_x1, bot_y - 1), (full_x2, bot_y - 1), 1)

        for key, rect in self.rects:
            is_act = key == self.active_key
            is_hov = key == self.hovered_key
            if is_act:
                pygame.draw.rect(surface, COLORS["bg_panel_alt"], rect)
                pygame.draw.line(surface, COLORS["accent"], (rect.left, rect.bottom - 2), (rect.right, rect.bottom - 2), 2)
                col = COLORS["text_primary"]
            elif is_hov:
                col = COLORS["text_primary"]
            else:
                col = COLORS["text_muted"]
            lbl = fonts.ui_sm.render(label_map[key], True, col)
            surface.blit(lbl, (rect.centerx - lbl.get_width() // 2, rect.centery - lbl.get_height() // 2 - 1))


class PrecisionSlider:
    """Clean CAD/engineering parameter slider with uniform steel-blue fill and rectangular thumb."""

    def __init__(
        self,
        key: str,
        label: str,
        min_val: float,
        max_val: float,
        value: float,
        fmt: str = "{:.2f}",
        unit: str = "",
    ) -> None:
        self.key = key
        self.label = label
        self.min_val = min_val
        self.max_val = max_val
        self.value = value
        self.fmt = fmt
        self.unit = unit
        self.rect = pygame.Rect(0, 0, 200, 34)
        self.dragging = False
        self.hovered = False

    def set_rect(self, rect: pygame.Rect) -> None:
        self.rect = rect

    def _track_rect(self) -> pygame.Rect:
        return pygame.Rect(self.rect.x, self.rect.y + 21, self.rect.w, 4)

    def _set_from_x(self, mx: float) -> bool:
        tr = self._track_rect()
        frac = clamp((mx - tr.x) / max(tr.w, 1), 0.0, 1.0)
        new_val = self.min_val + frac * (self.max_val - self.min_val)
        changed = abs(new_val - self.value) > 1e-6
        self.value = new_val
        return changed

    def handle_event(self, event: pygame.event.Event) -> bool:
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rect.inflate(4, 6).collidepoint(event.pos):
                self.dragging = True
                return self._set_from_x(event.pos[0])
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self.dragging = False
        elif event.type == pygame.MOUSEMOTION:
            self.hovered = self.rect.inflate(4, 4).collidepoint(event.pos)
            if self.dragging:
                return self._set_from_x(event.pos[0])
        return False

    def draw(self, surface: pygame.Surface, fonts: FontBank) -> None:
        lbl = fonts.ui_sm.render(self.label, True, COLORS["text_secondary"])
        surface.blit(lbl, (self.rect.x, self.rect.y))

        val_str = self.fmt.format(self.value) + (f" {self.unit}" if self.unit else "")
        val_col = COLORS["white"] if (self.dragging or self.hovered) else COLORS["text_primary"]
        val_surf = fonts.mono_sm.render(val_str, True, val_col)
        surface.blit(val_surf, (self.rect.right - val_surf.get_width(), self.rect.y + 1))

        tr = self._track_rect()
        pygame.draw.rect(surface, COLORS["bg_input"], tr)
        pygame.draw.rect(surface, COLORS["border"], tr, width=1)

        frac = clamp((self.value - self.min_val) / max(self.max_val - self.min_val, 1e-9), 0.0, 1.0)
        fill_w = max(1, int(tr.w * frac))
        pygame.draw.rect(surface, COLORS["accent"], pygame.Rect(tr.x, tr.y, fill_w, tr.h))

        # Crisp rectangular engineering slider thumb
        kx = tr.x + int(tr.w * frac)
        thumb = pygame.Rect(kx - 4, tr.centery - 6, 8, 12)
        t_bg = COLORS["white"] if self.dragging else (COLORS["text_primary"] if self.hovered else COLORS["text_secondary"])
        pygame.draw.rect(surface, t_bg, thumb, border_radius=1)
        pygame.draw.rect(surface, COLORS["bg_void"], thumb, width=1, border_radius=1)


class ChipGroup:
    """Clean neutral segmented selector or toggle grid (uniform steel-blue active state)."""

    def __init__(
        self,
        items: List[Tuple[str, str]],
        cols: int = 4,
        multi_toggle: bool = False,
    ) -> None:
        self.items = items
        self.cols = cols
        self.multi_toggle = multi_toggle
        self.selected_key: str = items[0][0] if items else ""
        self.toggles: dict[str, bool] = {k: True for k, _ in items}
        self.rects: List[Tuple[str, pygame.Rect]] = []
        self.hovered_key: Optional[str] = None

    def layout(self, x: int, y: int, width: int, chip_h: int = 25, gap: int = 4) -> int:
        self.rects.clear()
        col_w = (width - gap * (self.cols - 1)) // self.cols
        rows = (len(self.items) + self.cols - 1) // self.cols
        for idx, (key, _) in enumerate(self.items):
            r = idx // self.cols
            c = idx % self.cols
            rx = x + c * (col_w + gap)
            ry = y + r * (chip_h + gap)
            self.rects.append((key, pygame.Rect(rx, ry, col_w, chip_h)))
        return rows * chip_h + max(0, rows - 1) * gap

    def handle_event(self, event: pygame.event.Event) -> Optional[str]:
        if event.type == pygame.MOUSEMOTION:
            self.hovered_key = None
            for key, rect in self.rects:
                if rect.collidepoint(event.pos):
                    self.hovered_key = key
                    break
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for key, rect in self.rects:
                if rect.collidepoint(event.pos):
                    if self.multi_toggle:
                        self.toggles[key] = not self.toggles.get(key, False)
                    else:
                        self.selected_key = key
                    return key
        return None

    def draw(self, surface: pygame.Surface, fonts: FontBank) -> None:
        label_map = dict(self.items)
        for key, rect in self.rects:
            is_on = self.toggles.get(key, False) if self.multi_toggle else (key == self.selected_key)
            is_hov = key == self.hovered_key

            if is_on:
                bg = COLORS["accent_dim"]
                border = COLORS["accent"]
                txt_col = COLORS["white"]
            elif is_hov:
                bg = COLORS["bg_input_hover"]
                border = COLORS["border_bright"]
                txt_col = COLORS["text_primary"]
            else:
                bg = COLORS["bg_input"]
                border = COLORS["border_subtle"]
                txt_col = COLORS["text_secondary"]

            pygame.draw.rect(surface, bg, rect, border_radius=2)
            pygame.draw.rect(surface, border, rect, width=1, border_radius=2)

            lbl = label_map[key]
            txt = fonts.mono_xs.render(lbl, True, txt_col)
            surface.blit(txt, (rect.centerx - txt.get_width() // 2, rect.centery - txt.get_height() // 2))


class ListSelector:
    """Clean vertical scenario/profile list with crisp selection bar (replaces cramped chips)."""

    def __init__(self, items: List[Tuple[str, str, str]]) -> None:
        # items: (key, title, subtitle)
        self.items = items
        self.selected_key = items[0][0] if items else ""
        self.rects: List[Tuple[str, pygame.Rect]] = []
        self.hovered_key: Optional[str] = None

    def layout(self, x: int, y: int, width: int, row_h: int = 38, gap: int = 3) -> int:
        self.rects.clear()
        for idx, (key, _, _) in enumerate(self.items):
            self.rects.append((key, pygame.Rect(x, y + idx * (row_h + gap), width, row_h)))
        return len(self.items) * row_h + max(0, len(self.items) - 1) * gap

    def handle_event(self, event: pygame.event.Event) -> Optional[str]:
        if event.type == pygame.MOUSEMOTION:
            self.hovered_key = None
            for k, r in self.rects:
                if r.collidepoint(event.pos):
                    self.hovered_key = k
                    break
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            for k, r in self.rects:
                if r.collidepoint(event.pos):
                    self.selected_key = k
                    return k
        return None

    def draw(self, surface: pygame.Surface, fonts: FontBank) -> None:
        meta = {k: (t, s) for k, t, s in self.items}
        for key, rect in self.rects:
            is_sel = key == self.selected_key
            is_hov = key == self.hovered_key
            bg = COLORS["bg_input_hover"] if is_sel else (COLORS["bg_input"] if is_hov else COLORS["bg_card"])
            border = COLORS["border_bright"] if is_sel else COLORS["border_subtle"]
            pygame.draw.rect(surface, bg, rect, border_radius=2)
            pygame.draw.rect(surface, border, rect, width=1, border_radius=2)
            if is_sel:
                pygame.draw.rect(surface, COLORS["accent"], (rect.x, rect.y + 1, 3, rect.h - 2))

            title, sub = meta[key]
            t_surf = fonts.ui_sm.render(title, True, COLORS["white"] if is_sel else COLORS["text_primary"])
            s_surf = fonts.ui_xs.render(sub, True, COLORS["text_muted"])
            surface.blit(t_surf, (rect.x + 10, rect.y + 4))
            surface.blit(s_surf, (rect.x + 10, rect.y + 20))
