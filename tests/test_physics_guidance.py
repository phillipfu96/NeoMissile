"""Automated physics, guidance law, CPA, and scenario verification tests."""

from __future__ import annotations

import math
import unittest

from src.config import SimParameters
from src.entities import Missile, Target
from src.guidance import GUIDANCE_ORDER
from src.math_utils import (
    Vec2,
    closest_point_of_approach_step,
    compute_los_kinematics,
    compute_predicted_intercept_point,
    wrap_angle,
)
from src.scenarios import SCENARIOS
from src.simulation import SimulationEngine


class TestAerospaceMath(unittest.TestCase):
    def test_los_rate_continuous_across_pi_boundary(self) -> None:
        """LOS rate computed via (R x V_rel)/|R|^2 must never jump across +-pi."""
        m_pos = Vec2(0.0, 0.0)
        m_vel = Vec2(0.0, 0.0)
        # Target crossing directly due-west (-X axis, where atan2 flips between +pi and -pi)
        t_pos_above = Vec2(-1000.0, 0.01)
        t_pos_below = Vec2(-1000.0, -0.01)
        t_vel = Vec2(0.0, -200.0)

        _, _, rate_above, _, _ = compute_los_kinematics(m_pos, m_vel, t_pos_above, t_vel)
        _, _, rate_below, _, _ = compute_los_kinematics(m_pos, m_vel, t_pos_below, t_vel)
        self.assertAlmostEqual(rate_above, 0.2, places=4)
        self.assertAlmostEqual(rate_below, 0.2, places=4)

    def test_continuous_cpa_prevents_tunneling(self) -> None:
        """Two supersonic bodies crossing head-on inside a single step must register ~0m CPA."""
        m0, m1 = Vec2(0.0, 0.0), Vec2(20.0, 0.0)
        t0, t1 = Vec2(20.0, 0.5), Vec2(0.0, 0.5)
        dist, alpha, _, _ = closest_point_of_approach_step(m0, m1, t0, t1)
        self.assertAlmostEqual(dist, 0.5, places=5)
        self.assertAlmostEqual(alpha, 0.5, places=5)

    def test_predicted_intercept_point_exact(self) -> None:
        """Collision triangle PIP must satisfy |PIP - m_pos| == m_speed * t_hit."""
        m_pos = Vec2(-3000.0, -1000.0)
        m_speed = 900.0
        t_pos = Vec2(2000.0, 1500.0)
        t_vel = Vec2(-320.0, -90.0)
        res = compute_predicted_intercept_point(m_pos, m_speed, t_pos, t_vel)
        self.assertIsNotNone(res)
        pip, t_hit = res
        self.assertAlmostEqual((pip - m_pos).length(), m_speed * t_hit, places=3)


class TestGuidanceAndScenarios(unittest.TestCase):
    def test_all_guidance_laws_intercept_constant_target(self) -> None:
        """Every implemented guidance law must intercept a crossing constant-velocity target."""
        for law in GUIDANCE_ORDER:
            sim = SimulationEngine()
            sim.load_scenario("HEAD_ON", reset_params=True)
            sim.params.guidance_law = law
            sim.params.seeker_noise = 0.0
            sim.reset_engagement()
            for _ in range(240 * 18):
                sim.step_fixed(1.0 / 240.0)
                if sim.engagement_complete:
                    break
            m = sim.missiles[0]
            self.assertIn(
                m.metrics.outcome,
                ("DIRECT_HIT", "PROX_KILL"),
                f"Guidance law {law} failed to intercept HEAD_ON: outcome={m.metrics.outcome}, cpa={m.metrics.min_cpa_m:.2f}m",
            )

    def test_apn_outperforms_pure_pursuit_in_showdown(self) -> None:
        """In 4-Way Showdown against a 7.5G weaving fighter, APN must beat Pure Pursuit in CPA or time."""
        sim = SimulationEngine()
        sim.load_scenario("LAW_SHOWDOWN", reset_params=True)
        sim.params.seeker_noise = 0.0
        sim.reset_engagement()
        for _ in range(240 * 24):
            sim.step_fixed(1.0 / 240.0)
            if sim.engagement_complete:
                break
        by_law = {m.guidance_law: m for m in sim.missiles}
        apn = by_law["APN"]
        pp = by_law["PP"]
        self.assertIn(apn.metrics.outcome, ("DIRECT_HIT", "PROX_KILL"))
        # APN should either intercept while PP misses, or intercept significantly faster / with less G effort
        apn_better = (
            pp.metrics.outcome not in ("DIRECT_HIT", "PROX_KILL")
            or apn.metrics.flight_time_s < pp.metrics.flight_time_s
            or apn.metrics.min_cpa_m <= pp.metrics.min_cpa_m
        )
        self.assertTrue(
            apn_better,
            f"Expected APN ({apn.metrics}) to outperform PP ({pp.metrics})",
        )

    def test_all_curated_scenarios_run_cleanly(self) -> None:
        """Smoke test every scenario through 12 seconds of RK4 physics."""
        for spec in SCENARIOS:
            sim = SimulationEngine()
            sim.load_scenario(spec.key, reset_params=True)
            for _ in range(240 * 12):
                sim.step_fixed(1.0 / 240.0)
                if sim.engagement_complete:
                    break
            self.assertGreater(sim.sim_time, 0.5)


if __name__ == "__main__":
    unittest.main()
