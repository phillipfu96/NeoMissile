"""Core sub-stepped RK4 simulation engine, CPA hit resolution, and engagement analytics."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .config import MISSILE_PALETTE, PHYSICS_DT, SimParameters
from .entities import ChaffCloud, CIWSRound, Missile, Target
from .math_utils import Vec2, closest_point_of_approach_step, compute_los_kinematics, wrap_angle
from .scenarios import SCENARIOS, SCENARIO_BY_KEY, ScenarioSpec, apply_scenario_defaults, build_scenario_entities


@dataclass
class SimEvent:
    """Discrete tactical event emitted by the simulation for visual effects & event log."""
    sim_time: float
    kind: str       # EXPLOSION_DIRECT, EXPLOSION_PROX, CIWS_KILL, CHAFF_SPOOF, LAUNCH, MISS
    pos: Vec2
    message: str
    color: Tuple[int, int, int] = (56, 189, 248)
    scale: float = 1.0


class SimulationEngine:
    """Manages all physics entities, fixed-timestep RK4 updates, CPA checks, and scenario state."""

    def __init__(self) -> None:
        self.params = SimParameters()
        self.scenario: ScenarioSpec = SCENARIOS[0]
        self.sim_time = 0.0
        self.time_scale = 1.0
        self.paused = False
        self.auto_slowmo_endgame = True
        self._accumulator = 0.0

        self.targets: List[Target] = []
        self.missiles: List[Missile] = []
        self.chaff_clouds: List[ChaffCloud] = []
        self.ciws_rounds: List[CIWSRound] = []

        self.selected_missile_id: Optional[int] = None
        self.selected_target_id: Optional[int] = None
        self.next_missile_id = 10
        self.next_target_id = 10

        self.pending_events: List[SimEvent] = []
        self.event_log: List[SimEvent] = []
        self.engagement_complete = False
        self.debrief_dismissed = False
        self.endgame_slowmo_active = False
        self._respawn_timer = 0.0
        self.intercept_count = 0
        self._respawn_timer = 0.0
        self.intercept_count = 0

        self.load_scenario(self.scenario.key, reset_params=True)

    def load_scenario(self, scenario_key: str, reset_params: bool = True) -> None:
        spec = SCENARIO_BY_KEY.get(scenario_key, SCENARIOS[0])
        self.scenario = spec
        if reset_params:
            apply_scenario_defaults(spec, self.params)
        self.reset_engagement()

    def reset_engagement(self) -> None:
        self.sim_time = 0.0
        self._accumulator = 0.0
        self.chaff_clouds.clear()
        self.ciws_rounds.clear()
        self.pending_events.clear()
        self.event_log.clear()
        self.engagement_complete = False
        self.debrief_dismissed = False
        self.endgame_slowmo_active = False
        self._respawn_timer = 0.0
        self.intercept_count = 0

        self.targets, self.missiles = build_scenario_entities(self.scenario, self.params)
        self.next_missile_id = len(self.missiles) + 1
        self.next_target_id = len(self.targets) + 1
        self.selected_missile_id = self.missiles[0].id if self.missiles else None
        self.selected_target_id = self.targets[0].id if self.targets else None

        self._emit(
            "LAUNCH",
            self.missiles[0].pos if self.missiles else Vec2(),
            f"Loaded: {self.scenario.name}",
            (150, 160, 174),
        )

    def apply_live_param_changes(self) -> None:
        """Propagate live slider/dropdown changes to active entities immediately."""
        for t in self.targets:
            t.base_speed = self.params.target_speed
            t.max_g = self.params.target_max_g
            if not self.scenario.comparison_mode and len(self.targets) == 1:
                t.behavior = self.params.target_behavior
        if not self.scenario.comparison_mode and len(self.missiles) == 1:
            m = self.missiles[0]
            if m.active:
                m.guidance_law = self.params.guidance_law
                m.label = f"INT-{m.id} ({m.guidance_law})"

    def launch_interceptor_at(
        self,
        launch_pos: Vec2,
        guidance_law: Optional[str] = None,
        target_id: Optional[int] = None,
    ) -> Optional[Missile]:
        """Launch a new interceptor from any clicked point on the tactical scope."""
        alive_targets = [t for t in self.targets if t.alive]
        if not alive_targets:
            return None
        tgt = None
        if target_id is not None:
            tgt = self.get_target(target_id)
        if tgt is None or not tgt.alive:
            # Pick nearest alive target
            tgt = min(alive_targets, key=lambda item: (item.pos - launch_pos).length_sq())

        heading = (tgt.pos - launch_pos).angle()
        law = guidance_law or self.params.guidance_law
        mid = self.next_missile_id
        self.next_missile_id += 1
        col = MISSILE_PALETTE[(mid - 1) % len(MISSILE_PALETTE)]
        m = Missile(
            missile_id=mid,
            pos=launch_pos,
            heading_rad=heading,
            initial_speed=350.0,
            guidance_law=law,
            target_id=tgt.id,
            color=col,
            label=f"INT-{mid} ({law})",
        )
        self.missiles.append(m)
        self.selected_missile_id = m.id
        self.engagement_complete = False
        self.debrief_dismissed = False
        self._emit("LAUNCH", launch_pos, f"Launched {m.label} -> {tgt.label}", (150, 160, 174), scale=0.8)
        return m

    def launch_comparison_salvo(self, launch_pos: Vec2) -> None:
        """Spawn a 4-way guidance law race salvo from launch_pos against primary target."""
        tgt = self.get_selected_target()
        if tgt is None or not tgt.alive:
            return
        heading = (tgt.pos - launch_pos).angle()
        for idx, r_law in enumerate(("APN", "TPN", "PPN", "PP")):
            mid = self.next_missile_id
            self.next_missile_id += 1
            col = MISSILE_PALETTE[idx % len(MISSILE_PALETTE)]
            m = Missile(
                missile_id=mid,
                pos=launch_pos,
                heading_rad=heading,
                initial_speed=350.0,
                guidance_law=r_law,
                target_id=tgt.id,
                color=col,
                label=f"{r_law}-{mid}",
            )
            self.missiles.append(m)
        self.engagement_complete = False
        self.debrief_dismissed = False
        self._emit("LAUNCH", launch_pos, "4-LAW COMPARISON SALVO AWAY", (251, 191, 36), scale=1.0)

    def get_target(self, target_id: Optional[int]) -> Optional[Target]:
        if target_id is None:
            return None
        for t in self.targets:
            if t.id == target_id:
                return t
        return None

    def get_selected_missile(self) -> Optional[Missile]:
        for m in self.missiles:
            if m.id == self.selected_missile_id:
                return m
        return self.missiles[0] if self.missiles else None

    def get_selected_target(self) -> Optional[Target]:
        for t in self.targets:
            if t.id == self.selected_target_id:
                return t
        return self.targets[0] if self.targets else None

    def _emit(
        self,
        kind: str,
        pos: Vec2,
        message: str,
        color: Tuple[int, int, int],
        scale: float = 1.0,
    ) -> None:
        ev = SimEvent(self.sim_time, kind, pos.copy(), message, color, scale)
        self.pending_events.append(ev)
        self.event_log.append(ev)
        if len(self.event_log) > 12:
            self.event_log = self.event_log[-12:]

    def consume_events(self) -> List[SimEvent]:
        events = list(self.pending_events)
        self.pending_events.clear()
        return events

    def get_closest_active_engagement(self) -> Tuple[Optional[Missile], Optional[Target], float]:
        """Return (missile, target, range_m) for the closest active interceptor pair."""
        best_pair: Tuple[Optional[Missile], Optional[Target], float] = (None, None, float("inf"))
        for m in self.missiles:
            if not m.active:
                continue
            t = self.get_target(m.target_id)
            if t is None or not t.alive:
                continue
            d = (t.pos - m.pos).length()
            if d < best_pair[2]:
                best_pair = (m, t, d)
        return best_pair

    def update(self, real_dt: float) -> None:
        """Advance simulation using fixed-step RK4 sub-stepping."""
        if self.paused:
            return

        # Optional dramatic tactical slow-motion in final 350m approach (only in non-sandbox curated scenarios)
        _, _, min_range = self.get_closest_active_engagement()
        effective_scale = self.time_scale
        if (
            not self.scenario.continuous_sandbox
            and self.auto_slowmo_endgame
            and min_range < 320.0
            and self.time_scale >= 0.8
        ):
            effective_scale = self.time_scale * 0.35
            self.endgame_slowmo_active = True
        else:
            self.endgame_slowmo_active = False

        sim_dt = min(real_dt, 0.05) * effective_scale
        self._accumulator += sim_dt
        max_steps = 40
        steps = 0
        while self._accumulator >= PHYSICS_DT and steps < max_steps:
            self.step_fixed(PHYSICS_DT)
            self._accumulator -= PHYSICS_DT
            steps += 1

    def step_single_frame(self) -> None:
        """Advance exactly 1/60s of simulation time (4 physics substeps) while paused."""
        for _ in range(4):
            self.step_fixed(PHYSICS_DT)

    def step_fixed(self, dt: float) -> None:
        """Execute a single fixed-dt physics substep."""
        self.sim_time += dt

        # 1. Update countermeasures & CIWS rounds
        for c in self.chaff_clouds:
            c.update(dt)
        self.chaff_clouds = [c for c in self.chaff_clouds if c.alive]

        for b in self.ciws_rounds:
            b.update(dt)
        self.ciws_rounds = [b for b in self.ciws_rounds if b.alive]

        # 2. Update targets (aware of closest active missile for smart evasion)
        for t in self.targets:
            if not t.alive:
                continue
            closest_m_pos: Optional[Vec2] = None
            closest_m_vel: Optional[Vec2] = None
            closest_tgo = 999.0
            for m in self.missiles:
                if not m.active or m.target_id != t.id:
                    continue
                rng, _, _, vc, _ = compute_los_kinematics(m.pos, m.vel, t.pos, t.vel)
                tgo = rng / max(vc, 60.0)
                if tgo < closest_tgo:
                    closest_tgo = tgo
                    closest_m_pos = m.pos
                    closest_m_vel = m.vel

            new_chaff, new_ciws = t.update(dt, closest_m_pos, closest_m_vel, closest_tgo)
            if new_chaff:
                self.chaff_clouds.extend(new_chaff)
                self._emit("CHAFF", t.pos, f"{t.label} chaff/flare release", (214, 168, 76), scale=0.5)
            if new_ciws:
                self.ciws_rounds.extend(new_ciws)

        # 3. Update missiles & resolve continuous CPA intercepts
        for m in self.missiles:
            if not m.active:
                continue
            prev_status = m.seeker_status
            tgt = self.get_target(m.target_id)
            m.update(dt, tgt, self.chaff_clouds, self.params)

            if prev_status != "SPOOFED" and m.seeker_status == "SPOOFED":
                self._emit("CHAFF_SPOOF", m.pos, f"{m.label} seeker decoyed by chaff", (216, 92, 92), scale=0.6)

            if tgt is None or not tgt.alive:
                continue

            # Continuous segment-segment CPA check (prevents supersonic tunneling)
            cpa_dist, _, m_cpa, t_cpa = closest_point_of_approach_step(
                m.prev_pos, m.pos, tgt.prev_pos, tgt.pos
            )
            _, _, _, v_c, _ = compute_los_kinematics(m.pos, m.vel, tgt.pos, tgt.vel)

            if cpa_dist < m.metrics.min_cpa_m:
                m.metrics.min_cpa_m = cpa_dist
                m.metrics.cpa_time_s = self.sim_time
                m.metrics.closing_speed_at_cpa = v_c
                # Aspect angle between missile heading and target tail
                m.metrics.aspect_angle_deg = abs(math.degrees(wrap_angle(m.heading - tgt.heading)))

            if cpa_dist < 420.0:
                m.ever_closed_under_400m = True

            # Realistic Direct-Hit & CPA-Triggered Proximity Fuze:
            # 1) Direct hit-to-kill immediately if within direct_hit_m
            # 2) Inside proximity_fuze_m, arm the fuze and fire at true Closest Point of Approach (when V_c <= 0 or exiting)
            detonate = False
            is_direct = False
            det_m_pos = m_cpa
            det_t_pos = t_cpa

            if cpa_dist <= self.params.direct_hit_m:
                detonate = True
                is_direct = True
            elif cpa_dist <= self.params.proximity_fuze_m:
                if not m.fuze_armed or cpa_dist <= m.metrics.min_cpa_m + 1e-6:
                    m.fuze_armed = True
                    m.fuze_best_pos = m_cpa.copy()
                    m.fuze_best_tpos = t_cpa.copy()
                if v_c <= 0.0:
                    detonate = True
                    is_direct = m.metrics.min_cpa_m <= self.params.direct_hit_m
                    det_m_pos = m.fuze_best_pos
                    det_t_pos = m.fuze_best_tpos
            elif m.fuze_armed:
                # Exited lethal sphere after passing CPA inside it -> detonate at recorded CPA!
                detonate = True
                is_direct = m.metrics.min_cpa_m <= self.params.direct_hit_m
                det_m_pos = m.fuze_best_pos
                det_t_pos = m.fuze_best_tpos

            if detonate:
                m.pos = det_m_pos
                m.active = False
                m.metrics.outcome = "DIRECT_HIT" if is_direct else "PROX_KILL"
                m.metrics.terminal_mach = m.mach

                # In comparison race or continuous sandbox mode, keep target flying!
                if not (self.scenario.comparison_mode or self.scenario.continuous_sandbox):
                    tgt.alive = False
                if self.scenario.continuous_sandbox:
                    self.intercept_count += 1

                kind = "EXPLOSION_DIRECT" if is_direct else "EXPLOSION_PROX"
                tag = "Direct hit" if is_direct else "Proximity intercept"
                self._emit(
                    kind,
                    det_t_pos,
                    f"{tag}: {m.label} -> {tgt.label} ({m.metrics.min_cpa_m:.2f} m)",
                    (96, 186, 134) if is_direct else (214, 168, 76),
                    scale=1.25 if is_direct else 0.95,
                )
                continue

            # Detect fly-by miss: passed close and now diverging rapidly with negative closing velocity
            if m.ever_closed_under_400m and v_c < -60.0 and cpa_dist > max(m.metrics.min_cpa_m + 140.0, 220.0):
                m.cpa_passed_timer += dt
                if m.cpa_passed_timer > 0.65:
                    m.active = False
                    if m.seeker_status == "GIMBAL_LIM":
                        m.metrics.outcome = "MISSED_GIMBAL"
                    else:
                        m.metrics.outcome = "MISSED_CPA"
                    self._emit(
                        "MISS",
                        m.pos,
                        f"Missed: {m.label} passed CPA {m.metrics.min_cpa_m:.1f} m",
                        (216, 92, 92),
                        scale=0.6,
                    )

        # 4. Resolve defensive CIWS rounds against active missiles
        for b in self.ciws_rounds:
            if not b.alive:
                continue
            for m in self.missiles:
                if not m.active:
                    continue
                d_hit, _, b_cpa, _ = closest_point_of_approach_step(b.prev_pos, b.pos, m.prev_pos, m.pos)
                if d_hit <= 24.0:
                    b.alive = False
                    m.active = False
                    m.metrics.outcome = "INTERCEPTED_CIWS"
                    self._emit(
                        "CIWS_KILL",
                        b_cpa,
                        f"CIWS destroyed {m.label}",
                        (88, 166, 216),
                        scale=0.9,
                    )
                    break

        # 5. Check whether all missiles have resolved (or auto-respawn in continuous sandbox!)
        if self.scenario.continuous_sandbox:
            active_msls = [m for m in self.missiles if m.active]
            if not active_msls and self.targets and self.targets[0].alive:
                self._respawn_timer += dt
                if self._respawn_timer >= 1.1:
                    self._respawn_timer = 0.0
                    import random
                    tgt = self.targets[0]
                    # Keep only recent inactive trail so screen stays clean
                    if len(self.missiles) > 2:
                        self.missiles = self.missiles[-1:]
                    ang = random.uniform(0.0, math.tau)
                    dist = random.uniform(3800.0, 5200.0)
                    spawn_pos = tgt.pos + Vec2.from_polar(dist, ang)
                    # Launch slightly off-axis so ProNav curve is clearly visible!
                    lead_offset = random.choice([-0.45, 0.45])
                    m = self.launch_interceptor_at(spawn_pos)
                    if m is not None:
                        m.heading = (tgt.pos - spawn_pos).angle() + lead_offset
                        m.vel = Vec2.from_polar(350.0, m.heading)
        elif self.missiles and not any(m.active for m in self.missiles):
            if not self.engagement_complete:
                self.engagement_complete = True
                if self.scenario.comparison_mode:
                    self.paused = True
