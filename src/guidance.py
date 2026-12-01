"""Aerospace missile guidance laws.

Implements 7 classical and modern tactical guidance laws:
- PPN: Pure Proportional Navigation (a_n = N * V_m * lambda_dot, normal to missile velocity)
- TPN: True Proportional Navigation (a_n = N * V_c * lambda_dot, normal to LOS)
- APN: Augmented Proportional Navigation (TPN + 0.5 * N * a_t_perp)
- OGL: Optimal Guidance Law (lag-compensated ZEM with first-order autopilot tau)
- ZEM: Zero-Effort Miss Proportional Navigation (a_n = N * ZEM_perp / t_go^2)
- PP:  Pure Pursuit (aligns velocity toward instantaneous target position)
- LP:  Lead Pursuit (steers toward analytical Predicted Intercept Point)
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict

from .math_utils import (
    Vec2,
    clamp,
    compute_los_kinematics,
    compute_predicted_intercept_point,
    compute_zem,
    wrap_angle,
)

GUIDANCE_LAWS: Dict[str, Dict[str, str]] = {
    "PPN": {
        "name": "Pure PN",
        "formula": "a_c = N * Vm * d(LOS)/dt",
        "desc": "Classic aerodynamic PN; acceleration perpendicular to missile velocity.",
    },
    "TPN": {
        "name": "True PN",
        "formula": "a_c = N * Vc * d(LOS)/dt",
        "desc": "Acceleration proportional to closing velocity & LOS rate, normal to LOS.",
    },
    "APN": {
        "name": "Augmented PN",
        "formula": "a_c = N*Vc*d(LOS)/dt + 0.5*N*a_t",
        "desc": "Feed-forwards target lateral acceleration to defeat high-G evasive breaks.",
    },
    "OGL": {
        "name": "Optimal (OGL)",
        "formula": "a_c = N'(t_go/tau) * ZEM_lag / t_go^2",
        "desc": "Compensates for autopilot lag tau using optimal time-varying gain N'.",
    },
    "ZEM": {
        "name": "Zero-Effort Miss",
        "formula": "a_c = N * ZEM_perp / t_go^2",
        "desc": "Explicitly nulls predicted unaccelerated miss distance over time-to-go.",
    },
    "PP": {
        "name": "Pure Pursuit",
        "formula": "heading -> target position",
        "desc": "Naive nose-on chase; falls into high-G tail-chase against crossing targets.",
    },
    "LP": {
        "name": "Lead Pursuit",
        "formula": "heading -> collision PIP",
        "desc": "Steers directly onto the analytical constant-velocity collision triangle.",
    },
}

GUIDANCE_ORDER = ["TPN", "APN", "PPN", "OGL", "ZEM", "LP", "PP"]


@dataclass
class GuidanceOutput:
    """Detailed telemetry output from a single guidance law evaluation."""
    accel_cmd_normal: float     # Commanded lateral acceleration normal to missile vel (m/s^2)
    accel_vector: Vec2          # 2D commanded acceleration vector (m/s^2)
    los_angle: float            # Instantaneous LOS angle (rad)
    los_rate: float             # Measured/filtered LOS rate (rad/s)
    closing_vel: float          # Closing velocity V_c (m/s)
    range_m: float              # Slant range (m)
    t_go: float                 # Estimated time-to-go (s)
    zem_vec: Vec2               # Zero-Effort Miss vector (m)
    zem_mag: float              # |ZEM| (m)
    effective_n: float          # Effective navigation ratio (useful for OGL)


def compute_guidance(
    law: str,
    m_pos: Vec2,
    m_vel: Vec2,
    m_accel_normal: float,
    t_pos: Vec2,
    t_vel: Vec2,
    t_accel: Vec2,
    nav_constant: float,
    autopilot_tau: float,
    max_accel: float,
    measured_los_rate: float | None = None,
) -> GuidanceOutput:
    """Evaluate the selected aerospace guidance law and return commanded lateral accel."""
    rng, los_angle, true_los_rate, v_c, los_unit = compute_los_kinematics(
        m_pos, m_vel, t_pos, t_vel
    )
    los_rate = true_los_rate if measured_los_rate is None else measured_los_rate

    m_speed = m_vel.length()
    m_dir = m_vel.normalized() if m_speed > 1e-3 else los_unit
    m_perp = m_dir.perp_left()  # Positive normal accel turns missile CCW
    los_perp = los_unit.perp_left()

    # Robust closing velocity & time-to-go estimation
    v_c_eff = max(v_c, 0.35 * m_speed, 25.0)
    t_go = clamp(rng / v_c_eff, 0.02, 60.0)

    # Zero-Effort Miss vector
    zem_vec, zem_perp = compute_zem(m_pos, m_vel, t_pos, t_vel, t_go)
    zem_mag = zem_vec.length()

    # Cosine of lead angle between missile velocity and LOS (used to project LOS-normal onto missile-normal)
    cos_lead = m_dir.dot(los_unit)
    # Projection factor from LOS-normal vector onto missile-velocity-normal vector:
    # los_perp . m_perp == los_unit . m_dir == cos_lead
    proj_scale = 1.0 / max(abs(cos_lead), 0.35) if cos_lead > 0.0 else 1.0

    effective_n = nav_constant
    a_cmd = 0.0

    # Target acceleration component perpendicular to LOS
    a_t_perp = t_accel.dot(los_perp)

    # Angle error between missile velocity and LOS (for re-acquisition if pointed away)
    heading_err_to_los = wrap_angle(los_angle - m_dir.angle())

    if abs(heading_err_to_los) > math.radians(105.0) and law in ("TPN", "APN", "OGL", "ZEM"):
        # Hard turn-around acquisition phase if launched off-axis / tail-out
        a_cmd = math.copysign(max_accel, heading_err_to_los)
    elif law == "PPN":
        # Pure Proportional Navigation: a_n = N * V_m * lambda_dot (directly normal to V_m)
        a_cmd = nav_constant * m_speed * los_rate

    elif law == "TPN":
        # True Proportional Navigation: a_los_perp = N * V_c * lambda_dot
        # Project onto aerodynamic normal direction (m_perp)
        a_los = nav_constant * v_c_eff * los_rate
        a_cmd = a_los * proj_scale

    elif law == "APN":
        # Augmented Proportional Navigation: compensates for target maneuver a_t_perp
        a_los = nav_constant * v_c_eff * los_rate + 0.5 * nav_constant * a_t_perp
        a_cmd = a_los * proj_scale

    elif law == "ZEM":
        # Zero-Effort Miss Proportional Navigation: a_los = N * ZEM_perp / t_go^2
        # Add target maneuver anticipation term for crisp tracking
        zem_aug = zem_perp + 0.5 * a_t_perp * t_go * t_go
        a_los = nav_constant * zem_aug / max(t_go * t_go, 0.0025)
        a_cmd = a_los * proj_scale

    elif law == "OGL":
        # Optimal Guidance Law with First-Order Autopilot Lag Compensation (Zarchan Ch. 8)
        tau = max(autopilot_tau, 0.02)
        x = clamp(t_go / tau, 0.15, 40.0)
        exp_neg_x = math.exp(-x)
        # Optimal time-varying navigation gain N'(x)
        denom = 3.0 + 6.0 * x - 6.0 * x * x + 2.0 * (x ** 3) - 3.0 * math.exp(-2.0 * x) - 12.0 * x * exp_neg_x
        if abs(denom) > 1e-5:
            n_prime = (6.0 * x * x * (exp_neg_x - 1.0 + x)) / denom
            n_prime = clamp(n_prime, nav_constant * 0.85, 14.0)
        else:
            n_prime = nav_constant
        effective_n = n_prime

        # Current achieved missile accel normal to LOS
        m_accel_vec = m_perp * m_accel_normal
        a_m_los = m_accel_vec.dot(los_perp)

        # Lag-compensated Zero-Effort Miss
        zem_lag = (
            zem_perp
            + 0.5 * a_t_perp * t_go * t_go
            - a_m_los * (tau * tau) * (exp_neg_x + x - 1.0)
        )
        a_los = n_prime * zem_lag / max(t_go * t_go, 0.0025)
        a_cmd = a_los * proj_scale

    elif law == "PP":
        # Pure Pursuit: proportional steering to drive velocity heading toward LOS
        # Gains chosen for realistic proportional rudder response
        turn_rate_cmd = clamp(heading_err_to_los * 4.5, -6.0, 6.0)
        a_cmd = m_speed * turn_rate_cmd

    elif law == "LP":
        # Lead Pursuit: steer directly toward analytical Predicted Intercept Point
        pip = compute_predicted_intercept_point(m_pos, max(m_speed, 50.0), t_pos, t_vel)
        if pip is not None:
            pip_pos, _ = pip
            desired_angle = (pip_pos - m_pos).angle()
        else:
            desired_angle = los_angle
        err = wrap_angle(desired_angle - m_dir.angle())
        turn_rate_cmd = clamp(err * 5.0, -7.0, 7.0)
        a_cmd = m_speed * turn_rate_cmd

    else:
        a_cmd = nav_constant * v_c_eff * los_rate

    a_cmd = clamp(a_cmd, -max_accel, max_accel)
    accel_vec = m_perp * a_cmd

    return GuidanceOutput(
        accel_cmd_normal=a_cmd,
        accel_vector=accel_vec,
        los_angle=los_angle,
        los_rate=los_rate,
        closing_vel=v_c,
        range_m=rng,
        t_go=t_go,
        zem_vec=zem_vec,
        zem_mag=zem_mag,
        effective_n=effective_n,
    )
