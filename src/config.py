"""Configuration, physical constants, and restrained aerospace engineering palette."""

from dataclasses import dataclass

# Physical constants (SI units)
GRAVITY = 9.80665  # m/s^2
SPEED_OF_SOUND = 340.29  # m/s (ISA sea level)
AIR_DENSITY = 1.225  # kg/m^3

# Simulation timing
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 840
MIN_WIDTH = 960
MIN_HEIGHT = 640
TARGET_FPS = 60
PHYSICS_HZ = 240
PHYSICS_DT = 1.0 / PHYSICS_HZ

# Layout dimensions (full-canvas by default; side drawer only when toggled open)
TOP_BAR_HEIGHT = 0
SIDE_PANEL_WIDTH = 336
BOTTOM_STATUS_HEIGHT = 0

# Restrained Aerospace / Flight-Test Engineering Palette (Matte Graphite + Avionics Steel)
# Intentionally avoids neon-rainbow dark-mode clichés in favor of calm instrument clarity.
COLORS = {
    # Matte Neutral Surfaces
    "bg_void": (15, 18, 22),
    "bg_scope": (16, 20, 25),
    "bg_panel": (22, 26, 32),
    "bg_panel_alt": (27, 32, 39),
    "bg_card": (25, 30, 37),
    "bg_input": (31, 37, 45),
    "bg_input_hover": (39, 46, 56),
    "border": (46, 54, 65),
    "border_subtle": (35, 41, 50),
    "border_bright": (76, 88, 104),

    # Plot Grid & Rulers
    "grid_minor": (23, 28, 35),
    "grid_major": (34, 41, 51),
    "radar_ring": (34, 42, 53),
    "ruler_bg": (19, 23, 29),
    "ruler_tick": (86, 98, 114),

    # Typography
    "text_primary": (224, 230, 237),
    "text_secondary": (150, 160, 174),
    "text_muted": (96, 107, 122),
    "text_accent": (104, 174, 218),

    # Disciplined Functional Accents (Aviation Steel, Muted Emerald, Instrument Amber, Hostile Red)
    "accent": (88, 166, 216),         # Primary UI control & friendly interceptor accent
    "accent_dim": (42, 74, 98),
    "ok": (96, 186, 134),             # Nominal / Direct Hit / Locked
    "warn": (214, 168, 76),           # Caution / PIP / Chaff / Proximity
    "alert": (216, 92, 92),           # Hostile target / Spoofed / Missed
    "secondary_trace": (156, 144, 204),  # Subtle muted lavender for secondary oscilloscope trace
    "white": (236, 240, 244),

    # Legacy alias keys for clean compatibility
    "cyan": (88, 166, 216),
    "sky": (88, 166, 216),
    "emerald": (96, 186, 134),
    "amber": (214, 168, 76),
    "orange": (214, 140, 76),
    "rose": (216, 92, 92),
    "crimson": (196, 72, 76),
    "violet": (156, 144, 204),
    "magenta": (182, 132, 186),

    # Tactical Plot Overlays (understated, legible over dark graphite)
    "los_line": (84, 148, 120),
    "pip_line": (196, 158, 82),
    "zem_line": (150, 136, 194),
    "accel_vec": (214, 142, 78),
    "vel_vec": (98, 162, 206),
    "target_vel_vec": (198, 102, 102),
    "fov_locked": (94, 168, 132),
    "fov_searching": (196, 158, 82),
    "fov_spoofed": (216, 92, 92),
}

# Tasteful scientific/engineering plot palette (inspired by Tableau/Matplotlib muted tones)
MISSILE_PALETTE = [
    (88, 166, 216),   # Steel Blue (Primary / APN)
    (96, 186, 134),   # Sage Green (TPN)
    (214, 168, 76),   # Ochre Amber (PPN)
    (168, 138, 198),  # Muted Lavender (PP / OGL)
    (214, 132, 86),   # Muted Terracotta (ZEM)
    (118, 178, 186),  # Slate Teal (LP)
]

TARGET_PALETTE = [
    (216, 92, 92),    # Aviation Hostile Red
    (214, 140, 76),   # Muted Burnt Orange
    (204, 172, 86),   # Muted Gold
]


@dataclass
class SimParameters:
    """User-configurable live simulation parameters."""
    nav_constant: float = 3.8          # Proportional Navigation gain N (1.5 - 7.0)
    missile_max_g: float = 35.0        # Lateral G limit (10 - 60 G)
    autopilot_tau: float = 0.14        # First-order autopilot time constant (s)
    target_speed: float = 380.0        # Target speed (m/s)
    target_max_g: float = 7.0          # Target lateral G capability
    seeker_noise: float = 0.08         # Seeker LOS angular noise scale (0.0 - 1.0)
    proximity_fuze_m: float = 14.0     # Warhead lethal radius (m)
    direct_hit_m: float = 4.0          # Direct hit-to-kill radius (m)
    missile_drag_enabled: bool = True  # Realistic aerodynamic + induced drag
    seeker_gimbal_deg: float = 68.0    # Max off-boresight seeker angle (deg)
    guidance_law: str = "TPN"          # Active default guidance law
    target_behavior: str = "WEAVE"     # Active default target behavior


@dataclass
class OverlayFlags:
    """Tactical visual overlay toggles (minimal & clean by default)."""
    los: bool = True
    pip: bool = False
    vectors: bool = True
    seeker_fov: bool = False
    zem: bool = False
    radar_grid: bool = True
    axis_rulers: bool = False
    endgame_pip: bool = False
    trails: bool = True
    data_tags: bool = False
