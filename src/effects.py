"""Aerospace visual effects: exhaust plumes, blast shockwaves, sparks, and radar sweep."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import List, Tuple

from .math_utils import Vec2


@dataclass
class SparkParticle:
    pos: Vec2
    vel: Vec2
    age: float
    lifetime: float
    color: Tuple[int, int, int]
    size: float


@dataclass
class Shockwave:
    pos: Vec2
    age: float
    duration: float
    max_radius_m: float
    color: Tuple[int, int, int]
    is_direct: bool = False


class EffectsManager:
    """Manages transient particle bursts, blast shockwaves, and radar sweep animation."""

    def __init__(self) -> None:
        self.sparks: List[SparkParticle] = []
        self.shockwaves: List[Shockwave] = []
        self.radar_angle_rad: float = 0.0

    def clear(self) -> None:
        self.sparks.clear()
        self.shockwaves.clear()

    def spawn_explosion(
        self,
        pos: Vec2,
        color: Tuple[int, int, int] = (251, 191, 36),
        scale: float = 1.0,
        is_direct: bool = False,
    ) -> None:
        self.shockwaves.append(
            Shockwave(
                pos=pos.copy(),
                age=0.0,
                duration=1.15 * scale,
                max_radius_m=240.0 * scale,
                color=color,
                is_direct=is_direct,
            )
        )
        if is_direct:
            self.shockwaves.append(
                Shockwave(
                    pos=pos.copy(),
                    age=0.0,
                    duration=0.65,
                    max_radius_m=120.0 * scale,
                    color=(255, 250, 230),
                    is_direct=True,
                )
            )

        count = int(42 * scale)
        palette = [
            (255, 248, 220),
            (251, 191, 36),
            (249, 115, 22),
            (244, 63, 94),
            color,
        ]
        for _ in range(count):
            ang = random.uniform(0.0, math.tau)
            spd = random.uniform(45.0, 390.0) * scale
            self.sparks.append(
                SparkParticle(
                    pos=pos.copy(),
                    vel=Vec2.from_polar(spd, ang),
                    age=0.0,
                    lifetime=random.uniform(0.45, 1.35),
                    color=random.choice(palette),
                    size=random.uniform(1.6, 4.0) * min(scale, 1.3),
                )
            )

    def spawn_launch_flash(self, pos: Vec2, heading_rad: float) -> None:
        self.shockwaves.append(
            Shockwave(
                pos=pos.copy(),
                age=0.0,
                duration=0.55,
                max_radius_m=110.0,
                color=(56, 189, 248),
            )
        )
        back = heading_rad + math.pi
        for _ in range(14):
            ang = back + random.uniform(-0.45, 0.45)
            spd = random.uniform(60.0, 220.0)
            self.sparks.append(
                SparkParticle(
                    pos=pos.copy(),
                    vel=Vec2.from_polar(spd, ang),
                    age=0.0,
                    lifetime=random.uniform(0.25, 0.65),
                    color=random.choice([(255, 245, 200), (251, 191, 36), (180, 200, 220)]),
                    size=random.uniform(1.5, 3.0),
                )
            )

    def update(self, dt: float) -> None:
        self.radar_angle_rad = (self.radar_angle_rad + dt * 0.75) % math.tau

        alive_waves: List[Shockwave] = []
        for w in self.shockwaves:
            w.age += dt
            if w.age < w.duration:
                alive_waves.append(w)
        self.shockwaves = alive_waves

        alive_sparks: List[SparkParticle] = []
        drag = math.exp(-2.1 * dt)
        for p in self.sparks:
            p.age += dt
            if p.age < p.lifetime:
                p.vel = p.vel * drag
                p.pos = p.pos + p.vel * dt
                alive_sparks.append(p)
        self.sparks = alive_sparks
