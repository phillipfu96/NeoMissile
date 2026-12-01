"""Aerospace simulation entities: Missile, Target, ChaffCloud, and CIWSRound."""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Tuple

from .config import AIR_DENSITY, GRAVITY, SPEED_OF_SOUND, SimParameters
from .guidance import GuidanceOutput, compute_guidance
from .math_utils import Vec2, clamp, compute_los_kinematics, wrap_angle

TARGET_BEHAVIORS: Dict[str, str] = {
    "CONSTANT": "Constant Velocity",
    "ORBIT": "High-G Orbit",
    "WEAVE": "Sinusoidal S-Weave",
    "TERMINAL_BREAK": "Smart Terminal Break",
    "SKIM_JINK": "Erratic Evade + Chaff",
    "BALLISTIC": "Supersonic Ballistic",
    "WAYPOINT": "Click Waypoint",
    "MANUAL": "Manual Pilot (Keys)",
}

TARGET_BEHAVIOR_ORDER = [
    "TERMINAL_BREAK",
    "WEAVE",
    "ORBIT",
    "CONSTANT",
    "SKIM_JINK",
    "BALLISTIC",
    "WAYPOINT",
    "MANUAL",
]


@dataclass
class TelemetrySample:
    """Single timestamped telemetry point for oscilloscope graphs."""
    t: float
    g_cmd: float
    g_actual: float
    los_rate_deg: float
    zem_m: float
    closing_vel: float
    speed_mach: float
    range_m: float


class ChaffCloud:
    """Expanding RF chaff / IR flare countermeasure cloud capable of spoofing seekers."""

    def __init__(
        self,
        pos: Vec2,
        vel: Vec2,
        initial_rcs: float = 1.65,
        lifetime: float = 6.5,
        kind: str = "CHAFF",
    ) -> None:
        self.pos = pos.copy()
        self.vel = vel.copy()
        self.age = 0.0
        self.lifetime = lifetime
        self.radius = 6.0
        self.initial_rcs = initial_rcs
        self.kind = kind  # "CHAFF" or "FLARE"
        self.alive = True
        self.seed = random.uniform(0.0, 100.0)

    @property
    def effective_signature(self) -> float:
        """RCS/IR bloom peaks rapidly after deployment then decays as cloud disperses."""
        if not self.alive:
            return 0.0
        bloom = 1.0 - math.exp(-self.age / 0.18)
        decay = math.exp(-self.age / 2.2)
        return self.initial_rcs * bloom * decay

    def update(self, dt: float) -> None:
        self.age += dt
        if self.age >= self.lifetime:
            self.alive = False
            return
        # Rapid aerodynamic deceleration in ambient air
        drag_k = 1.45 if self.kind == "CHAFF" else 0.75
        speed = self.vel.length()
        if speed > 0.5:
            factor = math.exp(-drag_k * dt)
            self.vel = self.vel * factor
        self.pos = self.pos + self.vel * dt
        self.radius = min(95.0, 6.0 + self.age * 16.0)


class CIWSRound:
    """High-velocity defensive autocannon / CIWS round."""

    def __init__(self, pos: Vec2, vel: Vec2, lifetime: float = 1.8) -> None:
        self.pos = pos.copy()
        self.prev_pos = pos.copy()
        self.vel = vel.copy()
        self.age = 0.0
        self.lifetime = lifetime
        self.alive = True

    def update(self, dt: float) -> None:
        self.prev_pos = self.pos.copy()
        self.age += dt
        if self.age >= self.lifetime:
            self.alive = False
            return
        self.pos = self.pos + self.vel * dt


class Target:
    """Maneuvering aerial target supporting AI evasion profiles and manual piloting."""

    def __init__(
        self,
        target_id: int,
        pos: Vec2,
        heading_rad: float,
        speed: float,
        behavior: str = "WEAVE",
        max_g: float = 7.0,
        color: Tuple[int, int, int] = (244, 63, 94),
        aircraft_class: str = "FIGHTER",
        label: str = "TGT-1",
    ) -> None:
        self.id = target_id
        self.label = label
        self.color = color
        self.aircraft_class = aircraft_class  # FIGHTER, CRUISE, SUPERSONIC, BALLISTIC
        self.pos = pos.copy()
        self.prev_pos = pos.copy()
        self.vel = Vec2.from_polar(speed, heading_rad)
        self.accel = Vec2(0.0, 0.0)
        self.base_speed = speed
        self.speed = speed
        self.heading = heading_rad
        self.behavior = behavior
        self.max_g = max_g
        self.current_g = 0.0
        self.alive = True
        self.age = 0.0
        self.rcs_signature = 1.0  # Baseline radar/IR signature

        # Trail (stores (x, y, g_load))
        self.trail: Deque[Tuple[float, float, float]] = deque(maxlen=650)
        self._trail_accum = 0.0

        # Behavior internal state
        self.waypoint: Optional[Vec2] = None
        self.break_triggered = False
        self.break_dir = 1.0
        self.chaff_cooldown = 0.0
        self.ciws_cooldown = 0.0
        self.chaff_ammo = 16
        self.pending_chaff = False
        self.pending_ciws = False
        self.jink_timer = 0.0
        self.jink_cmd_g = 0.0
        self.afterburner = False

        # Manual control state
        self.manual_turn = 0.0  # -1..+1
        self.manual_throttle = 0.0  # -1..+1

    def request_chaff(self) -> None:
        if self.alive and self.chaff_cooldown <= 0.0 and self.chaff_ammo > 0:
            self.pending_chaff = True

    def request_ciws(self) -> None:
        if self.alive and self.ciws_cooldown <= 0.0:
            self.pending_ciws = True

    def _compute_commanded_g(
        self,
        dt: float,
        closest_missile_pos: Optional[Vec2],
        closest_missile_vel: Optional[Vec2],
        closest_tgo: float,
    ) -> float:
        max_g = self.max_g
        if self.behavior == "CONSTANT":
            return 0.0

        if self.behavior == "ORBIT":
            return max_g

        if self.behavior == "WEAVE":
            # Smooth sinusoidal S-turn weave
            freq = 0.58  # rad/s
            return max_g * math.sin(self.age * freq * 2.0)

        if self.behavior == "TERMINAL_BREAK":
            # Fly steady until missile gets close, then snap into orthogonal max-G break + chaff!
            if not self.break_triggered and closest_missile_pos is not None and closest_tgo < 2.45:
                self.break_triggered = True
                # Break perpendicular to incoming missile LOS (choose side away from missile lead)
                r_to_m = (closest_missile_pos - self.pos).normalized()
                t_dir = self.vel.normalized()
                cross = t_dir.cross(r_to_m)
                self.break_dir = -1.0 if cross >= 0.0 else 1.0
                self.request_chaff()
            if self.break_triggered:
                if self.chaff_cooldown <= 0.0 and closest_tgo < 1.5 and self.chaff_ammo > 0:
                    self.request_chaff()
                return self.break_dir * max_g
            # Gentle pre-break weave
            return 0.18 * max_g * math.sin(self.age * 0.7)

        if self.behavior == "SKIM_JINK":
            self.jink_timer -= dt
            if self.jink_timer <= 0.0:
                self.jink_timer = random.uniform(0.9, 2.2)
                self.jink_cmd_g = random.choice([-1.0, 1.0]) * random.uniform(0.55, 1.0) * max_g
                if closest_tgo < 3.5 and random.random() < 0.55:
                    self.request_chaff()
            return self.jink_cmd_g

        if self.behavior == "BALLISTIC":
            # Gravity-curved parabolic arc (in 2D screen-space where +y is up in world coords)
            # We represent ballistic curve as slight downward gravity pull
            return 0.0

        if self.behavior == "WAYPOINT":
            if self.waypoint is None:
                return 0.0
            to_wp = self.waypoint - self.pos
            if to_wp.length() < 90.0:
                return 0.0
            desired = to_wp.angle()
            err = wrap_angle(desired - self.heading)
            desired_turn_rate = clamp(err * 2.6, -3.5, 3.5)
            cmd_g = (self.speed * desired_turn_rate) / GRAVITY
            return clamp(cmd_g, -max_g, max_g)

        if self.behavior == "MANUAL":
            # Gentle autonomous bank when idle, instant response when steering keys pressed!
            if abs(self.manual_turn) > 0.01:
                return self.manual_turn * max_g
            return 0.28 * max_g * math.sin(self.age * 0.55)

        return 0.0

    def update(
        self,
        dt: float,
        closest_missile_pos: Optional[Vec2] = None,
        closest_missile_vel: Optional[Vec2] = None,
        closest_tgo: float = 999.0,
    ) -> Tuple[List[ChaffCloud], List[CIWSRound]]:
        """Advance target kinematics using sub-stepped integration. Returns spawned countermeasures."""
        spawned_chaff: List[ChaffCloud] = []
        spawned_ciws: List[CIWSRound] = []
        if not self.alive:
            return spawned_chaff, spawned_ciws

        self.prev_pos = self.pos.copy()
        self.age += dt
        self.chaff_cooldown = max(0.0, self.chaff_cooldown - dt)
        self.ciws_cooldown = max(0.0, self.ciws_cooldown - dt)

        cmd_g = self._compute_commanded_g(dt, closest_missile_pos, closest_missile_vel, closest_tgo)

        # Target airframe roll/G lag (~0.18 s)
        tau_t = 0.16 if self.behavior != "MANUAL" else 0.10
        self.current_g += (cmd_g - self.current_g) * min(1.0, dt / tau_t)

        # Speed management (afterburner in manual mode, induced drag recovery)
        target_spd = self.base_speed
        if self.behavior == "MANUAL":
            if self.afterburner:
                target_spd = self.base_speed * 1.45
            elif self.manual_throttle < 0.0:
                target_spd = max(140.0, self.base_speed * 0.65)
        # Mild energy bleed during sustained max-G turns
        g_bleed = 1.0 - 0.012 * (abs(self.current_g) / max(self.max_g, 1.0)) ** 2
        desired_spd = target_spd * g_bleed

        if self.behavior == "BALLISTIC":
            # True ballistic gravity pull (-y in world coordinates = downward)
            grav_acc = Vec2(0.0, -GRAVITY * 2.8)
            self.vel = self.vel + grav_acc * dt
            self.accel = grav_acc
            self.pos = self.pos + self.vel * dt
            self.speed = self.vel.length()
            self.heading = self.vel.angle()
        else:
            # Smooth speed relaxation
            self.speed += (desired_spd - self.speed) * min(1.0, dt * 1.8)
            self.speed = max(90.0, self.speed)

            a_n = self.current_g * GRAVITY
            omega = a_n / max(self.speed, 10.0)
            # Midpoint heading integration (2nd-order accurate)
            mid_heading = self.heading + 0.5 * omega * dt
            self.heading = wrap_angle(self.heading + omega * dt)
            self.vel = Vec2.from_polar(self.speed, self.heading)
            mid_vel = Vec2.from_polar(self.speed, mid_heading)
            self.pos = self.pos + mid_vel * dt
            self.accel = Vec2.from_polar(1.0, self.heading).perp_left() * a_n

        # Record trail point every ~0.04s
        self._trail_accum += dt
        if self._trail_accum >= 0.035:
            self._trail_accum = 0.0
            self.trail.append((self.pos.x, self.pos.y, abs(self.current_g)))

        # Spawn countermeasures if triggered
        if self.pending_chaff:
            self.pending_chaff = False
            self.chaff_cooldown = 0.85
            self.chaff_ammo = max(0, self.chaff_ammo - 1)
            back_dir = -self.vel.normalized()
            side_dir = back_dir.perp_left()
            for side in (-1.0, 1.0):
                eject_vel = self.vel * 0.62 + back_dir * 65.0 + side_dir * (side * random.uniform(35.0, 75.0))
                spawned_chaff.append(
                    ChaffCloud(
                        pos=self.pos + back_dir * 18.0 + side_dir * (side * 6.0),
                        vel=eject_vel,
                        initial_rcs=random.uniform(1.55, 2.05),
                        lifetime=6.2,
                        kind="CHAFF" if side < 0 else "FLARE",
                    )
                )

        if self.pending_ciws:
            self.pending_ciws = False
            self.ciws_cooldown = 0.09
            aim_dir = self.vel.normalized()
            # In manual mode, fire forward along nose (or defensively toward nearest missile if close behind? Let's fire forward like original + slight spread!)
            if closest_missile_pos is not None and self.behavior != "MANUAL":
                aim_dir = (closest_missile_pos - self.pos).normalized()
            spread = random.uniform(-0.045, 0.045)
            fire_dir = aim_dir.rotated(spread)
            bullet_vel = self.vel * 0.4 + fire_dir * 1250.0
            spawned_ciws.append(CIWSRound(self.pos + fire_dir * 22.0, bullet_vel, lifetime=1.7))

        return spawned_chaff, spawned_ciws


@dataclass
class EngagementMetrics:
    """Comprehensive post-engagement performance analytics."""
    outcome: str = "ACTIVE"  # ACTIVE, DIRECT_HIT, PROX_KILL, MISSED_ENERGY, MISSED_CPA, MISSED_GIMBAL, INTERCEPTED_CIWS
    min_cpa_m: float = float("inf")
    cpa_time_s: float = 0.0
    flight_time_s: float = 0.0
    peak_g: float = 0.0
    control_effort: float = 0.0  # Integral of a_n^2 dt (m^2/s^3)
    terminal_mach: float = 0.0
    closing_speed_at_cpa: float = 0.0
    aspect_angle_deg: float = 0.0
    spoofed_time_s: float = 0.0


class Missile:
    """Physically modeled supersonic interceptor missile with RK4 dynamics, motor stages, drag, and seeker."""

    def __init__(
        self,
        missile_id: int,
        pos: Vec2,
        heading_rad: float,
        initial_speed: float,
        guidance_law: str = "TPN",
        target_id: int = 0,
        color: Tuple[int, int, int] = (52, 211, 153),
        label: str = "MSL-1",
        nav_constant_override: Optional[float] = None,
    ) -> None:
        self.id = missile_id
        self.label = label
        self.guidance_law = guidance_law
        self.target_id = target_id
        self.color = color
        self.nav_constant_override = nav_constant_override

        # Kinematics
        self.pos = pos.copy()
        self.prev_pos = pos.copy()
        self.vel = Vec2.from_polar(initial_speed, heading_rad)
        self.heading = heading_rad
        self.speed = initial_speed
        self.accel_normal = 0.0      # Achieved lateral acceleration (m/s^2)
        self.accel_cmd = 0.0         # Commanded lateral acceleration (m/s^2)
        self.accel_vec = Vec2(0.0, 0.0)

        # Propulsion & Aerodynamics (AIM-120 / modern medium-range AAM inspired)
        self.dry_mass = 92.0         # kg
        self.fuel_mass = 64.0        # kg
        self.boost_duration = 2.4    # s
        self.sustain_duration = 6.8  # s (cumulative end of burn)
        self.boost_thrust = 42000.0  # N
        self.sustain_thrust = 11500.0  # N
        self.ref_area = 0.026        # m^2 cross-sectional area
        self.cd0 = 0.24              # Zero-lift parasitic drag coefficient
        self.induced_k = 0.042       # Induced drag factor from lift/maneuvering
        self.min_control_speed = 135.0  # m/s aerodynamic stall threshold
        self.max_flight_time = 38.0  # Self-destruct battery limit

        # Seeker state
        self.seeker_status = "LOCKED"  # LOCKED, SPOOFED, GIMBAL_LIM, NO_TARGET
        self.tracked_pos = pos.copy()
        self.tracked_vel = Vec2(0.0, 0.0)
        self.filtered_los_rate = 0.0
        self.spoofed_chaff: Optional[ChaffCloud] = None
        self.off_boresight_rad = 0.0
        self.last_guidance: Optional[GuidanceOutput] = None

        # Lifecycle & Telemetry
        self.active = True
        self.age = 0.0
        self.metrics = EngagementMetrics()
        self.cpa_passed_timer = 0.0
        self.ever_closed_under_400m = False
        self.fuze_armed = False
        self.fuze_best_pos = pos.copy()
        self.fuze_best_tpos = pos.copy()

        # Trail: (x, y, motor_phase_int, g_load)  phase: 2=boost, 1=sustain, 0=coast
        self.trail: Deque[Tuple[float, float, int, float]] = deque(maxlen=900)
        self._trail_accum = 0.0
        self.telemetry: Deque[TelemetrySample] = deque(maxlen=360)
        self._telem_accum = 0.0

    @property
    def motor_phase(self) -> str:
        if not self.active:
            return "INACTIVE"
        if self.age < self.boost_duration:
            return "BOOST"
        if self.age < self.sustain_duration:
            return "SUSTAIN"
        return "COAST"

    @property
    def motor_phase_int(self) -> int:
        if self.age < self.boost_duration:
            return 2
        if self.age < self.sustain_duration:
            return 1
        return 0

    @property
    def current_mass(self) -> float:
        if self.age >= self.sustain_duration:
            return self.dry_mass
        burn_frac = clamp(self.age / self.sustain_duration, 0.0, 1.0)
        return self.dry_mass + self.fuel_mass * (1.0 - burn_frac)

    @property
    def current_thrust(self) -> float:
        if self.age < self.boost_duration:
            return self.boost_thrust
        if self.age < self.sustain_duration:
            return self.sustain_thrust
        return 0.0

    @property
    def mach(self) -> float:
        return self.speed / SPEED_OF_SOUND

    @property
    def current_g(self) -> float:
        return self.accel_normal / GRAVITY

    def _effective_max_accel(self, params: SimParameters) -> float:
        """Dynamic pressure scales available aerodynamic G below ~Mach 1.4."""
        q_factor = clamp((self.speed / 460.0) ** 2, 0.15, 1.0)
        return params.missile_max_g * GRAVITY * q_factor

    def _acquire_seeker_target(
        self,
        dt: float,
        real_target: Optional[Target],
        chaff_clouds: List[ChaffCloud],
        params: SimParameters,
    ) -> Tuple[Optional[Vec2], Optional[Vec2], Vec2]:
        """Simulate gimbaled RF/IR seeker with FOV gate, angular noise, and chaff spoofing."""
        if real_target is None or not real_target.alive:
            self.seeker_status = "NO_TARGET"
            return None, None, Vec2(0.0, 0.0)

        gimbal_lim = math.radians(params.seeker_gimbal_deg)
        to_real = real_target.pos - self.pos
        real_dist = to_real.length()
        real_angle = to_real.angle()
        self.off_boresight_rad = abs(wrap_angle(real_angle - self.heading))

        if self.off_boresight_rad > gimbal_lim:
            self.seeker_status = "GIMBAL_LIM"
            return None, None, Vec2(0.0, 0.0)

        # Evaluate chaff decoy capture inside seeker resolution cell
        best_chaff: Optional[ChaffCloud] = None
        best_score = real_target.rcs_signature
        # APN and OGL represent modern digital monopulse seekers with better ECCM rejection
        eccm_resistance = 1.25 if self.guidance_law in ("APN", "OGL") else 0.92

        for c in chaff_clouds:
            if not c.alive:
                continue
            to_c = c.pos - self.pos
            c_dist = to_c.length()
            if c_dist < 15.0 or c_dist > real_dist + 450.0:
                continue
            # Must be within seeker beam near target (~14 deg beamwidth)
            angle_sep = abs(wrap_angle(to_c.angle() - real_angle))
            if angle_sep < math.radians(15.0) and abs(c_dist - real_dist) < 550.0:
                sig = c.effective_signature / eccm_resistance
                if sig > best_score:
                    best_score = sig
                    best_chaff = c

        if best_chaff is not None:
            self.seeker_status = "SPOOFED"
            self.spoofed_chaff = best_chaff
            self.metrics.spoofed_time_s += dt
            return best_chaff.pos, best_chaff.vel, Vec2(0.0, 0.0)

        self.seeker_status = "LOCKED"
        self.spoofed_chaff = None
        return real_target.pos, real_target.vel, real_target.accel

    def _derivatives(
        self,
        vel: Vec2,
        a_n: float,
        a_cmd: float,
        mass: float,
        thrust: float,
        tau: float,
        drag_enabled: bool,
    ) -> Tuple[Vec2, Vec2, float]:
        """State derivatives (dp/dt, dv/dt, da_n/dt) for RK4 integration."""
        spd = vel.length()
        if spd < 1e-3:
            v_hat = Vec2.from_polar(1.0, self.heading)
        else:
            v_hat = Vec2(vel.x / spd, vel.y / spd)
        v_perp = v_hat.perp_left()

        # Thrust + Drag along velocity axis
        a_axial = thrust / mass
        if drag_enabled and spd > 1.0:
            q = 0.5 * AIR_DENSITY * spd * spd
            # Transonic wave drag bump near Mach 1
            m_num = spd / SPEED_OF_SOUND
            wave_cd = 0.22 * math.exp(-((m_num - 1.05) / 0.22) ** 2)
            # Induced drag proportional to lift^2 (high-G maneuvers bleed kinetic energy!)
            lift_force = mass * abs(a_n)
            cl_sq = (lift_force / max(q * self.ref_area * 8.0, 1.0)) ** 2
            cd_total = self.cd0 + wave_cd + self.induced_k * min(cl_sq, 18.0)
            drag_force = q * self.ref_area * cd_total
            a_axial -= drag_force / mass

        dv_dt = v_hat * a_axial + v_perp * a_n
        if tau <= 1e-3:
            dan_dt = (a_cmd - a_n) / 0.005
        else:
            dan_dt = (a_cmd - a_n) / tau
        return vel, dv_dt, dan_dt

    def update(
        self,
        dt: float,
        target: Optional[Target],
        chaff_clouds: List[ChaffCloud],
        params: SimParameters,
    ) -> None:
        """Advance missile guidance, seeker filtering, and RK4 flight dynamics by dt."""
        if not self.active:
            return

        self.prev_pos = self.pos.copy()
        self.age += dt
        self.metrics.flight_time_s = self.age

        # 1. Seeker acquisition
        t_pos, t_vel, t_acc = self._acquire_seeker_target(dt, target, chaff_clouds, params)

        max_a = self._effective_max_accel(params)
        nav_n = self.nav_constant_override if self.nav_constant_override is not None else params.nav_constant

        # 2. Guidance computation
        if t_pos is not None and t_vel is not None:
            self.tracked_pos = t_pos.copy()
            self.tracked_vel = t_vel.copy()
            rng, _, true_los_rate, _, _ = compute_los_kinematics(
                self.pos, self.vel, t_pos, t_vel
            )
            # Realistic thermal/glint angular noise (increases at very short/long extremes)
            if params.seeker_noise > 0.001:
                noise_sigma = params.seeker_noise * (0.015 + 1.8 / max(rng, 25.0))
                noisy_rate = true_los_rate + random.gauss(0.0, noise_sigma)
            else:
                noisy_rate = true_los_rate

            # First-order alpha-beta / low-pass LOS rate tracker filter
            filter_tau = 0.045 + 0.05 * params.seeker_noise
            alpha_f = min(1.0, dt / max(filter_tau, dt))
            self.filtered_los_rate += alpha_f * (noisy_rate - self.filtered_los_rate)

            g_out = compute_guidance(
                law=self.guidance_law,
                m_pos=self.pos,
                m_vel=self.vel,
                m_accel_normal=self.accel_normal,
                t_pos=t_pos,
                t_vel=t_vel,
                t_accel=t_acc,
                nav_constant=nav_n,
                autopilot_tau=params.autopilot_tau,
                max_accel=max_a,
                measured_los_rate=self.filtered_los_rate,
            )
            self.last_guidance = g_out
            self.accel_cmd = g_out.accel_cmd_normal
        else:
            # No seeker lock: command gentle zero-G coast
            self.accel_cmd = 0.0
            if target is not None:
                rng, los_ang, los_r, vc, _ = compute_los_kinematics(
                    self.pos, self.vel, target.pos, target.vel
                )
                self.last_guidance = GuidanceOutput(
                    accel_cmd_normal=0.0,
                    accel_vector=Vec2(0.0, 0.0),
                    los_angle=los_ang,
                    los_rate=los_r,
                    closing_vel=vc,
                    range_m=rng,
                    t_go=clamp(rng / max(vc, 50.0), 0.05, 60.0),
                    zem_vec=Vec2(0.0, 0.0),
                    zem_mag=0.0,
                    effective_n=nav_n,
                )

        # 3. 4th-Order Runge-Kutta (RK4) integration of (pos, vel, accel_normal)
        mass = self.current_mass
        thrust = self.current_thrust
        tau = params.autopilot_tau
        drag_on = params.missile_drag_enabled

        p0 = self.pos
        v0 = self.vel
        a0 = self.accel_normal

        dp1, dv1, da1 = self._derivatives(v0, a0, self.accel_cmd, mass, thrust, tau, drag_on)
        dp2, dv2, da2 = self._derivatives(
            v0 + dv1 * (0.5 * dt), a0 + da1 * (0.5 * dt), self.accel_cmd, mass, thrust, tau, drag_on
        )
        dp3, dv3, da3 = self._derivatives(
            v0 + dv2 * (0.5 * dt), a0 + da2 * (0.5 * dt), self.accel_cmd, mass, thrust, tau, drag_on
        )
        dp4, dv4, da4 = self._derivatives(
            v0 + dv3 * dt, a0 + da3 * dt, self.accel_cmd, mass, thrust, tau, drag_on
        )

        self.pos = p0 + (dp1 + dp2 * 2.0 + dp3 * 2.0 + dp4) * (dt / 6.0)
        self.vel = v0 + (dv1 + dv2 * 2.0 + dv3 * 2.0 + dv4) * (dt / 6.0)
        self.accel_normal = clamp(
            a0 + (da1 + 2.0 * da2 + 2.0 * da3 + da4) * (dt / 6.0),
            -max_a,
            max_a,
        )

        self.speed = self.vel.length()
        if self.speed > 1e-3:
            self.heading = self.vel.angle()
        self.accel_vec = Vec2.from_polar(1.0, self.heading).perp_left() * self.accel_normal

        # 4. Update performance metrics
        g_now = abs(self.accel_normal) / GRAVITY
        if g_now > self.metrics.peak_g:
            self.metrics.peak_g = g_now
        self.metrics.control_effort += (self.accel_normal * self.accel_normal) * dt
        self.metrics.terminal_mach = self.mach

        # 5. Trail & Telemetry ring buffers
        self._trail_accum += dt
        if self._trail_accum >= 0.028:
            self._trail_accum = 0.0
            self.trail.append((self.pos.x, self.pos.y, self.motor_phase_int, g_now))

        self._telem_accum += dt
        if self._telem_accum >= 0.05 and self.last_guidance is not None:
            self._telem_accum = 0.0
            self.telemetry.append(
                TelemetrySample(
                    t=self.age,
                    g_cmd=self.accel_cmd / GRAVITY,
                    g_actual=self.accel_normal / GRAVITY,
                    los_rate_deg=math.degrees(self.last_guidance.los_rate),
                    zem_m=min(self.last_guidance.zem_mag, 2500.0),
                    closing_vel=self.last_guidance.closing_vel,
                    speed_mach=self.mach,
                    range_m=self.last_guidance.range_m,
                )
            )

        # 6. Energy / battery / stall termination checks
        if self.age > self.sustain_duration and self.speed < self.min_control_speed:
            self.active = False
            self.metrics.outcome = "MISSED_ENERGY"
        elif self.age >= self.max_flight_time:
            self.active = False
            self.metrics.outcome = "MISSED_ENERGY"
