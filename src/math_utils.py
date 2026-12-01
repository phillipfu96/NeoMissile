"""Aerospace 2D vector mathematics, angle wrapping, CPA, PIP, and ZEM geometry."""

from __future__ import annotations

import math
from typing import Optional, Tuple


class Vec2:
    """Lightweight high-speed mutable/immutable-friendly 2D vector (SI meters)."""

    __slots__ = ("x", "y")

    def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
        self.x = float(x)
        self.y = float(y)

    def copy(self) -> "Vec2":
        return Vec2(self.x, self.y)

    def __add__(self, other: "Vec2") -> "Vec2":
        return Vec2(self.x + other.x, self.y + other.y)

    def __sub__(self, other: "Vec2") -> "Vec2":
        return Vec2(self.x - other.x, self.y - other.y)

    def __mul__(self, scalar: float) -> "Vec2":
        return Vec2(self.x * scalar, self.y * scalar)

    def __rmul__(self, scalar: float) -> "Vec2":
        return Vec2(self.x * scalar, self.y * scalar)

    def __truediv__(self, scalar: float) -> "Vec2":
        return Vec2(self.x / scalar, self.y / scalar)

    def __neg__(self) -> "Vec2":
        return Vec2(-self.x, -self.y)

    def __repr__(self) -> str:
        return f"Vec2({self.x:.3f}, {self.y:.3f})"

    def dot(self, other: "Vec2") -> float:
        return self.x * other.x + self.y * other.y

    def cross(self, other: "Vec2") -> float:
        """2D scalar cross product (z-component): positive = CCW in math coords."""
        return self.x * other.y - self.y * other.x

    def length_sq(self) -> float:
        return self.x * self.x + self.y * self.y

    def length(self) -> float:
        return math.hypot(self.x, self.y)

    def normalized(self) -> "Vec2":
        mag = math.hypot(self.x, self.y)
        if mag < 1e-12:
            return Vec2(0.0, 0.0)
        return Vec2(self.x / mag, self.y / mag)

    def perp_left(self) -> "Vec2":
        """90-degree counter-clockwise rotation (-y, x)."""
        return Vec2(-self.y, self.x)

    def perp_right(self) -> "Vec2":
        """90-degree clockwise rotation (y, -x)."""
        return Vec2(self.y, -self.x)

    def angle(self) -> float:
        """Angle in radians in [-pi, pi]."""
        return math.atan2(self.y, self.x)

    def rotated(self, radians: float) -> "Vec2":
        c = math.cos(radians)
        s = math.sin(radians)
        return Vec2(self.x * c - self.y * s, self.x * s + self.y * c)

    def as_tuple(self) -> Tuple[float, float]:
        return (self.x, self.y)

    @staticmethod
    def from_polar(magnitude: float, angle_rad: float) -> "Vec2":
        return Vec2(magnitude * math.cos(angle_rad), magnitude * math.sin(angle_rad))


def wrap_angle(angle_rad: float) -> float:
    """Wrap any angle in radians strictly into (-pi, pi]."""
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


def clamp(value: float, low: float, high: float) -> float:
    if value < low:
        return low
    if value > high:
        return high
    return value


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def compute_los_kinematics(
    m_pos: Vec2,
    m_vel: Vec2,
    t_pos: Vec2,
    t_vel: Vec2,
) -> Tuple[float, float, float, float, Vec2]:
    """Compute exact instantaneous LOS geometry without finite-difference wrap bugs.

    Returns:
        (range_m, los_angle_rad, los_rate_rad_s, closing_vel_m_s, los_unit_vec)
    """
    r_vec = t_pos - m_pos
    r_sq = r_vec.length_sq()
    rng = math.sqrt(r_sq)
    if rng < 1e-6:
        return 0.0, 0.0, 0.0, 0.0, Vec2(1.0, 0.0)

    los_unit = Vec2(r_vec.x / rng, r_vec.y / rng)
    los_angle = math.atan2(r_vec.y, r_vec.x)

    # Relative velocity of target wrt missile: v_rel = v_t - v_m
    v_rel = t_vel - m_vel

    # Closing velocity: Vc = -dR/dt = -(r_hat . v_rel)
    v_c = -los_unit.dot(v_rel)

    # Exact instantaneous LOS angular rate: lambda_dot = (R x V_rel) / |R|^2
    # Zero wrap discontinuities!
    los_rate = (r_vec.x * v_rel.y - r_vec.y * v_rel.x) / max(r_sq, 1e-6)

    return rng, los_angle, los_rate, v_c, los_unit


def compute_predicted_intercept_point(
    m_pos: Vec2,
    m_speed: float,
    t_pos: Vec2,
    t_vel: Vec2,
) -> Optional[Tuple[Vec2, float]]:
    """Solve the analytical collision triangle for Predicted Intercept Point (PIP).

    Finds smallest t > 0 such that |t_pos + t_vel * t - m_pos| = m_speed * t.
    Returns (pip_pos, time_to_intercept) or None if geometrically unreachable.
    """
    if m_speed <= 1.0:
        return None
    r = t_pos - m_pos
    a = t_vel.length_sq() - m_speed * m_speed
    b = 2.0 * r.dot(t_vel)
    c = r.length_sq()

    if abs(a) < 1e-6:
        # Equal speed case: linear equation b*t + c = 0
        if abs(b) < 1e-6:
            return None
        t = -c / b
        if t > 0.0:
            return (t_pos + t_vel * t, t)
        return None

    disc = b * b - 4.0 * a * c
    if disc < 0.0:
        return None
    sqrt_disc = math.sqrt(disc)
    t1 = (-b - sqrt_disc) / (2.0 * a)
    t2 = (-b + sqrt_disc) / (2.0 * a)

    candidates = [t for t in (t1, t2) if t > 0.0]
    if not candidates:
        return None
    t_hit = min(candidates)
    if t_hit > 120.0:
        return None
    return (t_pos + t_vel * t_hit, t_hit)


def compute_zem(
    m_pos: Vec2,
    m_vel: Vec2,
    t_pos: Vec2,
    t_vel: Vec2,
    t_go: float,
) -> Tuple[Vec2, float]:
    """Compute the Zero-Effort Miss (ZEM) vector and scalar perpendicular component.

    ZEM = R + V_rel * t_go (predicted separation at t_go with zero future acceleration).
    Returns (zem_vector, zem_perp_signed).
    """
    r = t_pos - m_pos
    v_rel = t_vel - m_vel
    zem_vec = r + v_rel * max(t_go, 0.0)
    los_unit = r.normalized()
    los_perp = los_unit.perp_left()
    zem_perp = zem_vec.dot(los_perp)
    return zem_vec, zem_perp


def closest_point_of_approach_step(
    m0: Vec2,
    m1: Vec2,
    t0: Vec2,
    t1: Vec2,
) -> Tuple[float, float, Vec2, Vec2]:
    """Continuous Closest Point of Approach (CPA) between two moving entities over a timestep.

    Prevents high-speed tunneling and gives exact sub-step miss distance.
    Returns (min_dist_m, alpha_in_0_1, m_cpa_pos, t_cpa_pos).
    """
    r0 = t0 - m0
    r1 = t1 - m1
    dr = r1 - r0
    denom = dr.length_sq()
    if denom < 1e-12:
        alpha = 0.0
    else:
        alpha = clamp(-r0.dot(dr) / denom, 0.0, 1.0)
    m_cpa = m0 + (m1 - m0) * alpha
    t_cpa = t0 + (t1 - t0) * alpha
    dist = (t_cpa - m_cpa).length()
    return dist, alpha, m_cpa, t_cpa
