from __future__ import annotations

import unittest

from hongqiao_sim.v2_hybrid_rl import (
    HybridV2GuidanceEnv,
    fast_guided_allocation,
    guidance_from_action,
    sample_shock_scenario_v2,
)
from hongqiao_sim.v2_milp import OracleMilpPolicyV2, RollingMilpPolicyV2
from hongqiao_sim.v2_policies import FixedPlanPolicyV2, GreedyPolicyV2
from hongqiao_sim.v2_scenario import built_in_v2_scenarios
from hongqiao_sim.v2_simulator import EvacuationSimulatorV2
import json
from pathlib import Path
import numpy as np


class SimulatorV2Tests(unittest.TestCase):
    def test_all_v2_policies_preserve_people_and_physical_constraints(self):
        scenarios = built_in_v2_scenarios()
        policies = [
            FixedPlanPolicyV2(),
            GreedyPolicyV2(),
            RollingMilpPolicyV2(mode="fixed_indicators_only", lookahead=6, seed=11),
            RollingMilpPolicyV2(mode="scenario_completed", lookahead=6, seed=11),
            OracleMilpPolicyV2(),
        ]
        for s in scenarios[:3]:
            for policy in policies:
                res = EvacuationSimulatorV2(s).run(policy)
                self.assertTrue(res.feasible)
                self.assertAlmostEqual(
                    res.total_demand,
                    res.served_people + res.remaining_people,
                    places=5,
                )
                self.assertGreaterEqual(res.remaining_people, 0.0)
                for rec in res.records:
                    self.assertLessEqual(sum(rec.buses_dispatched), s.bus_bay_hard_cap)
                    self.assertLessEqual(sum(rec.taxi_vehicles), s.taxi_available[rec.period])
                    self.assertGreaterEqual(rec.buses_available_after_dispatch, 0)
                    for c in range(s.num_corridors):
                        self.assertLessEqual(
                            rec.metro_people[c],
                            s.metro_capacity[rec.period][c] + 1e-6,
                        )
                        self.assertGreaterEqual(rec.queue_after_service[c], 0.0)

    def test_oracle_milp_beats_fixed_plan_on_representative_scenarios(self):
        scenarios = built_in_v2_scenarios()
        oracle_waits = []
        fixed_waits = []
        for s in scenarios:
            r_fixed = EvacuationSimulatorV2(s).run(FixedPlanPolicyV2())
            r_oracle = EvacuationSimulatorV2(s).run(OracleMilpPolicyV2())
            fixed_waits.append(r_fixed.mean_wait_minutes)
            oracle_waits.append(r_oracle.mean_wait_minutes)
        self.assertLess(sum(oracle_waits) / len(oracle_waits), sum(fixed_waits) / len(fixed_waits))

    def test_hybrid_v2_rl_env_runs_full_episode_without_error(self):
        env = HybridV2GuidanceEnv(seed=29)
        obs, _ = env.reset(seed=29)
        self.assertTrue(env.observation_space.contains(obs))
        done = False
        steps = 0
        while not done:
            obs, rew, done, trunc, info = env.step(np.zeros(5, dtype=np.float32))
            self.assertFalse(trunc)
            self.assertTrue(isinstance(rew, float))
            self.assertGreaterEqual(info["queue_total"], 0.0)
            steps += 1
        self.assertEqual(steps, 16)

    def test_v2_expanded_scenario_library_and_benchmark_schema(self):
        data_dir = Path(__file__).resolve().parents[1] / "data"
        mats = json.loads((data_dir / "scenario_materials_v2.json").read_text(encoding="utf-8"))["materials"]
        bench = json.loads((data_dir / "retrieval_benchmark_v2.json").read_text(encoding="utf-8"))["queries"]
        self.assertGreaterEqual(len(mats), 25)
        self.assertGreaterEqual(len(bench), 15)
        mat_ids = {m["id"] for m in mats}
        for q in bench:
            self.assertTrue(set(q["relevance"].keys()).issubset(mat_ids))
            self.assertGreater(len(q["expected_indicators"]), 0)


if __name__ == "__main__":
    unittest.main()
