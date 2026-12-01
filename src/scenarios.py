"""Curated aerospace interception scenarios and multi-law comparison setups."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Tuple

from .config import MISSILE_PALETTE, TARGET_PALETTE, SimParameters
from .entities import Missile, Target
from .math_utils import Vec2


@dataclass
class ScenarioSpec:
    """Metadata and default parameters for a curated mission scenario."""
    key: str
    name: str
    short_name: str
    subtitle: str
    comparison_mode: bool = False
    continuous_sandbox: bool = False
    default_guidance: str = "TPN"
    default_behavior: str = "WEAVE"
    default_nav_n: float = 3.8
    default_missile_g: float = 35.0
    default_tau: float = 0.14
    default_target_speed: float = 380.0
    default_target_g: float = 7.0
    default_noise: float = 0.06


SCENARIOS: List[ScenarioSpec] = [
    ScenarioSpec(
        key="MANUAL_SANDBOX",
        name="Classic Sandbox",
        short_name="1. Sandbox",
        subtitle="Arrows/WASD steer · C chaff · Space shoot · Click to launch",
        continuous_sandbox=True,
        default_guidance="TPN",
        default_behavior="MANUAL",
        default_nav_n=3.6,
        default_missile_g=32.0,
        default_tau=0.12,
        default_target_speed=370.0,
        default_target_g=8.5,
        default_noise=0.04,
    ),
    ScenarioSpec(
        key="TERMINAL_BREAK",
        name="Terminal Break + Chaff",
        short_name="2. Break",
        subtitle="9G orthogonal break & chaff release at t_go < 2.5 s",
        default_guidance="APN",
        default_behavior="TERMINAL_BREAK",
        default_nav_n=4.0,
        default_missile_g=35.0,
        default_tau=0.14,
        default_target_speed=390.0,
        default_target_g=9.0,
        default_noise=0.06,
    ),
    ScenarioSpec(
        key="LAW_SHOWDOWN",
        name="Guidance Law Comparison",
        short_name="3. Compare",
        subtitle="APN vs TPN vs PPN vs Pure Pursuit against 7.5G weave",
        comparison_mode=True,
        default_guidance="APN",
        default_behavior="WEAVE",
        default_nav_n=3.8,
        default_missile_g=32.0,
        default_tau=0.16,
        default_target_speed=410.0,
        default_target_g=7.5,
        default_noise=0.05,
    ),
    ScenarioSpec(
        key="HEAD_ON",
        name="BVR Crossing Intercept",
        short_name="4. BVR",
        subtitle="Constant-velocity crossing target & collision triangle",
        default_guidance="TPN",
        default_behavior="CONSTANT",
        default_nav_n=3.5,
        default_missile_g=35.0,
        default_tau=0.12,
        default_target_speed=420.0,
        default_target_g=0.0,
        default_noise=0.04,
    ),
    ScenarioSpec(
        key="S_WEAVE",
        name="Supersonic S-Turn Weave",
        short_name="5. Weave",
        subtitle="Mach 1.6 target executing sinusoidal evasive turns",
        default_guidance="OGL",
        default_behavior="WEAVE",
        default_nav_n=4.2,
        default_missile_g=38.0,
        default_tau=0.18,
        default_target_speed=550.0,
        default_target_g=8.5,
        default_noise=0.08,
    ),
    ScenarioSpec(
        key="ORBIT_BANK",
        name="Sustained High-G Orbit",
        short_name="6. Orbit",
        subtitle="Continuous 8G turn — tune N and autopilot lag tau",
        default_guidance="TPN",
        default_behavior="ORBIT",
        default_nav_n=3.5,
        default_missile_g=30.0,
        default_tau=0.15,
        default_target_speed=360.0,
        default_target_g=8.0,
        default_noise=0.05,
    ),
    ScenarioSpec(
        key="SALVO_DEFENSE",
        name="Multi-Target Salvo",
        short_name="7. Salvo",
        subtitle="4 interceptors engaging fighter, cruise & ballistic RV",
        default_guidance="APN",
        default_behavior="WEAVE",
        default_nav_n=4.0,
        default_missile_g=40.0,
        default_tau=0.12,
        default_target_speed=400.0,
        default_target_g=6.5,
        default_noise=0.06,
    ),
]

SCENARIO_BY_KEY: Dict[str, ScenarioSpec] = {s.key: s for s in SCENARIOS}


def apply_scenario_defaults(spec: ScenarioSpec, params: SimParameters) -> None:
    """Load recommended physical parameters for the selected scenario."""
    params.guidance_law = spec.default_guidance
    params.target_behavior = spec.default_behavior
    params.nav_constant = spec.default_nav_n
    params.missile_max_g = spec.default_missile_g
    params.autopilot_tau = spec.default_tau
    params.target_speed = spec.default_target_speed
    params.target_max_g = spec.default_target_g
    params.seeker_noise = spec.default_noise


def build_scenario_entities(
    spec: ScenarioSpec,
    params: SimParameters,
) -> Tuple[List[Target], List[Missile]]:
    """Instantiate initial targets and interceptors in world coordinates (meters, +Y up)."""
    targets: List[Target] = []
    missiles: List[Missile] = []

    law = params.guidance_law
    behavior = params.target_behavior
    t_spd = params.target_speed
    t_g = params.target_max_g

    if spec.key == "HEAD_ON":
        t = Target(
            target_id=1,
            pos=Vec2(4800.0, 1400.0),
            heading_rad=math.radians(196.0),
            speed=t_spd,
            behavior=behavior,
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="FIGHTER",
            label="TGT-1",
        )
        m = Missile(
            missile_id=1,
            pos=Vec2(-4400.0, -1100.0),
            heading_rad=math.radians(18.0),
            initial_speed=360.0,
            guidance_law=law,
            target_id=1,
            color=MISSILE_PALETTE[0],
            label=f"MSL-1 ({law})",
        )
        targets.append(t)
        missiles.append(m)

    elif spec.key == "TERMINAL_BREAK":
        t = Target(
            target_id=1,
            pos=Vec2(4300.0, 1500.0),
            heading_rad=math.radians(185.0),
            speed=t_spd,
            behavior=behavior,
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="FIGHTER",
            label="TGT-1",
        )
        m = Missile(
            missile_id=1,
            pos=Vec2(-4300.0, -1200.0),
            heading_rad=math.radians(14.0),
            initial_speed=350.0,
            guidance_law=law,
            target_id=1,
            color=MISSILE_PALETTE[0],
            label=f"MSL-1 ({law})",
        )
        targets.append(t)
        missiles.append(m)

    elif spec.key == "LAW_SHOWDOWN":
        t = Target(
            target_id=1,
            pos=Vec2(4400.0, 1900.0),
            heading_rad=math.radians(200.0),
            speed=t_spd,
            behavior=behavior,
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="FIGHTER",
            label="TGT-1",
        )
        targets.append(t)
        race_laws = [
            ("APN", MISSILE_PALETTE[0]),
            ("TPN", MISSILE_PALETTE[1]),
            ("PPN", MISSILE_PALETTE[2]),
            ("PP", MISSILE_PALETTE[3]),
        ]
        for idx, (r_law, col) in enumerate(race_laws):
            m = Missile(
                missile_id=idx + 1,
                pos=Vec2(-4400.0, -1400.0),
                heading_rad=math.radians(24.0),
                initial_speed=350.0,
                guidance_law=r_law,
                target_id=1,
                color=col,
                label=r_law,
            )
            missiles.append(m)

    elif spec.key == "S_WEAVE":
        t = Target(
            target_id=1,
            pos=Vec2(4800.0, 1200.0),
            heading_rad=math.radians(175.0),
            speed=t_spd,
            behavior=behavior,
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="SUPERSONIC",
            label="TGT-1",
        )
        m = Missile(
            missile_id=1,
            pos=Vec2(-4600.0, -1600.0),
            heading_rad=math.radians(22.0),
            initial_speed=380.0,
            guidance_law=law,
            target_id=1,
            color=MISSILE_PALETTE[0],
            label=f"MSL-1 ({law})",
        )
        targets.append(t)
        missiles.append(m)

    elif spec.key == "ORBIT_BANK":
        t = Target(
            target_id=1,
            pos=Vec2(2600.0, 600.0),
            heading_rad=math.radians(90.0),
            speed=t_spd,
            behavior=behavior,
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="FIGHTER",
            label="TGT-1",
        )
        m = Missile(
            missile_id=1,
            pos=Vec2(-4300.0, -1500.0),
            heading_rad=math.radians(25.0),
            initial_speed=340.0,
            guidance_law=law,
            target_id=1,
            color=MISSILE_PALETTE[0],
            label=f"MSL-1 ({law})",
        )
        targets.append(t)
        missiles.append(m)

    elif spec.key == "SALVO_DEFENSE":
        t1 = Target(
            target_id=1,
            pos=Vec2(5600.0, 2600.0),
            heading_rad=math.radians(198.0),
            speed=t_spd * 0.92,
            behavior="WEAVE",
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="FIGHTER",
            label="TGT-1",
        )
        t2 = Target(
            target_id=2,
            pos=Vec2(6100.0, -400.0),
            heading_rad=math.radians(174.0),
            speed=t_spd * 0.78,
            behavior="TERMINAL_BREAK",
            max_g=t_g * 1.1,
            color=TARGET_PALETTE[1],
            aircraft_class="CRUISE",
            label="CM-2",
        )
        t3 = Target(
            target_id=3,
            pos=Vec2(4900.0, 4100.0),
            heading_rad=math.radians(222.0),
            speed=t_spd * 1.38,
            behavior="BALLISTIC",
            max_g=0.0,
            color=TARGET_PALETTE[2],
            aircraft_class="BALLISTIC",
            label="RV-3",
        )
        targets.extend([t1, t2, t3])

        salvo_configs = [
            (1, Vec2(-4200.0, -2100.0), 42.0, "APN", 1, MISSILE_PALETTE[0], "SAM-1 (APN)"),
            (2, Vec2(-4200.0, -2100.0), 20.0, "TPN", 2, MISSILE_PALETTE[1], "SAM-2 (TPN)"),
            (3, Vec2(-3600.0, -2400.0), 58.0, "OGL", 3, MISSILE_PALETTE[2], "SAM-3 (OGL)"),
            (4, Vec2(-3600.0, -2400.0), 32.0, "ZEM", 1, MISSILE_PALETTE[4], "SAM-4 (ZEM)"),
        ]
        for mid, pos, deg, mlaw, tid, col, lbl in salvo_configs:
            missiles.append(
                Missile(
                    missile_id=mid,
                    pos=pos,
                    heading_rad=math.radians(deg),
                    initial_speed=330.0,
                    guidance_law=mlaw,
                    target_id=tid,
                    color=col,
                    label=lbl,
                )
            )

    elif spec.key == "MANUAL_SANDBOX":
        t = Target(
            target_id=1,
            pos=Vec2(1800.0, 600.0),
            heading_rad=math.radians(165.0),
            speed=t_spd,
            behavior=behavior,
            max_g=t_g,
            color=TARGET_PALETTE[0],
            aircraft_class="FIGHTER",
            label="TGT-1",
        )
        t.chaff_ammo = 999
        m = Missile(
            missile_id=1,
            pos=Vec2(-2600.0, -900.0),
            heading_rad=math.radians(20.0),
            initial_speed=350.0,
            guidance_law=law,
            target_id=1,
            color=MISSILE_PALETTE[0],
            label=f"MSL-1 ({law})",
        )
        targets.append(t)
        missiles.append(m)

    return targets, missiles
