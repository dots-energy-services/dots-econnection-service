from types import SimpleNamespace
import unittest

import pyomo.environ as pyo

from EConnectionService.portfolio_optimization import PortfolioOptimizationProblem


class BatteryParameterParser:
    def get_battery_parameters(self, battery):
        return SimpleNamespace(
            capacity_kw=10.0,
            charge_efficiency=0.9,
            discharge_efficiency=0.9,
            max_charge_rate_kw=2.0,
            max_discharge_rate_kw=2.0,
        )


class TestPortfolioOptimizationWarmStart(unittest.TestCase):
    def test_clear_bw_costs_removes_static_bandwidth_components(self):
        time_params = {'n_steps': 8, 'dt': 900, 'time_step_nr': 1}
        problem = PortfolioOptimizationProblem(None, n_steps=8, time_params=time_params)
        problem.model.e_buy = pyo.Var(problem.model.time_index_p, within=pyo.NonNegativeReals)
        problem.model.e_sell = pyo.Var(problem.model.time_index_p, within=pyo.NonNegativeReals)
        problem._create_static_bw_tariff(
            1.0,
            2.0,
            3.0,
            problem.model.time_index_p,
        )

        tariff_components = (
            "con_bw_low",
            "con_bw_high",
            "con_total_static_bw_costs",
            "static_bw_costs",
            "static_bw_price_low",
            "static_bw_price_high",
            "static_bw_power",
        )
        self.assertTrue(all(problem.model.find_component(name) is not None for name in tariff_components))

        problem._clear_bw_costs()
        problem._clear_bw_costs()

        self.assertTrue(all(problem.model.find_component(name) is None for name in tariff_components))
        self.assertIsNotNone(problem.model.find_component("total_static_bw_costs"))

    def test_model_parameters_are_added_when_missing_and_reused_on_updates(self):
        problem = PortfolioOptimizationProblem(None, n_steps=8)
        problem._create_time({'n_steps': 8, 'dt': 900, 'time_step_nr': 1})
        problem.create_electricity_demand([1.0] * 8)
        original_demand_parameter = problem.model.p_edemand
        problem.model.del_component("p_edemand")
        problem.create_electricity_demand([2.0] * 8)
        self.assertIsNot(problem.model.p_edemand, original_demand_parameter)
        self.assertTrue(problem.model.p_edemand.mutable)

        original_dt_parameter = problem.model.dt
        problem.model.del_component("dt")
        problem._create_time({'n_steps': 8, 'dt': 900, 'time_step_nr': 2})
        self.assertIsNot(problem.model.dt, original_dt_parameter)
        self.assertTrue(problem.model.dt.mutable)
        matrix_values = {
            (1, 1): 1.0,
            (1, 2): 2.0,
            (2, 1): 3.0,
            (2, 2): 4.0,
        }
        matrix_index = problem.model.house_matrix_index
        problem._set_or_add_model_parameter(
            "C_house",
            matrix_values,
            domain=pyo.Reals,
            time_index=(matrix_index, matrix_index),
        )
        matrix_parameter = problem.model.C_house
        problem._set_or_add_model_parameter(
            "C_house",
            {(1, 1): 5.0},
            domain=pyo.Reals,
            time_index=(matrix_index, matrix_index),
        )
        self.assertIs(problem.model.C_house, matrix_parameter)
        self.assertEqual(pyo.value(problem.model.C_house[1, 1]), 5.0)
        parameters = {
            name: id(component)
            for name, component in problem.model.component_map(pyo.Param).items()
        }

        problem._create_time({'n_steps': 8, 'dt': 1800, 'time_step_nr': 2})
        problem.create_electricity_demand([3.0] * 8)

        self.assertEqual(
            parameters,
            {
                name: id(component)
                for name, component in problem.model.component_map(pyo.Param).items()
            },
        )
        self.assertEqual(pyo.value(problem.model.dt), 0.5)
        self.assertEqual(pyo.value(problem.model.time_step_nr), 2)
        self.assertEqual(
            [pyo.value(problem.model.p_edemand[index]) for index in range(8)],
            [3.0] * 8,
        )

    def create_problem(self, parser=None):
        problem = PortfolioOptimizationProblem(parser, n_steps=8)
        problem.init_problem()
        problem._create_time({'n_steps': 8, 'dt': 900, 'time_step_nr': 1})
        return problem

    def test_pv_variables_shift_previous_values_forward(self):
        problem = self.create_problem()
        problem.prev_solution = {
            'p_pv_use': {i: float(i + 10) for i in range(8)},
            'p_pv_sell': {i: float(i + 20) for i in range(8)},
        }

        problem.create_pv([1.0] * 8)

        self.assertEqual(
            [problem.model.p_pv_use[i].value for i in range(8)],
            [11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 0.0],
        )
        self.assertEqual(
            [problem.model.p_pv_sell[i].value for i in range(8)],
            [21.0, 22.0, 23.0, 24.0, 25.0, 26.0, 27.0, 0.0],
        )

    def test_battery_variables_shift_previous_values_forward(self):
        problem = self.create_problem(BatteryParameterParser())
        problem.prev_solution = {
            'p_ch': {
                i: -1e-15 if i == 1 else float(i + 10)
                for i in range(8)
            },
            **{
                name: {i: float(i + 10) for i in range(8)}
                for name in ('p_bat_use', 'p_bat_sell')
            },
            'z_ch_batt': {
                i: 0.25 if i == 6 else float(i % 2)
                for i in range(8)
            },
            'soc': {i: float(i + 30) for i in range(9)},
        }

        problem.create_battery(object(), state_of_charge=25.0)

        self.assertEqual(
            [problem.model.p_ch[i].value for i in range(8)],
            [0.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 0.0],
        )
        self.assertEqual(
            [problem.model.z_ch_batt[i].value for i in range(8)],
            [1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0],
        )
        self.assertEqual(
            [problem.model.soc[i].value for i in range(9)],
            [31.0, 32.0, 33.0, 34.0, 35.0, 36.0, 37.0, 38.0, 0.0],
        )

    def test_battery_initial_soc_is_preserved_without_previous_solution(self):
        problem = self.create_problem(BatteryParameterParser())

        problem.create_battery(object(), state_of_charge=25.0)

        self.assertEqual([problem.model.soc[i].value for i in range(9)], [25.0] * 9)

    def test_energy_balance_variables_shift_previous_values_forward(self):
        problem = self.create_problem()
        problem.prev_solution = {
            'e_buy': {i: float(i + 10) for i in range(8)},
            'e_sell': {i: float(i + 20) for i in range(8)},
            'z_buy': {i: float(i % 2) for i in range(8)},
        }

        problem.create_energy_balance({})

        self.assertEqual(
            [problem.model.e_buy[i].value for i in range(8)],
            [11.0, 12.0, 13.0, 14.0, 15.0, 16.0, 17.0, 0.0],
        )
        self.assertEqual(
            [problem.model.e_sell[i].value for i in range(8)],
            [21.0, 22.0, 23.0, 24.0, 25.0, 26.0, 27.0, 0.0],
        )
        self.assertEqual(
            [problem.model.z_buy[i].value for i in range(8)],
            [1.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 0.0],
        )

    def test_previous_values_are_submitted_to_highs(self):
        problem = PortfolioOptimizationProblem(None, n_steps=1)
        problem.model = pyo.ConcreteModel()
        problem.model.x = pyo.Var(domain=pyo.Binary, initialize=1)
        problem.model.y = pyo.Var(bounds=(0, 1), initialize=1)
        problem.model.con = pyo.Constraint(expr=problem.model.x + problem.model.y >= 1)
        problem.model.obj = pyo.Objective(
            expr=2 * problem.model.x + problem.model.y,
            sense=pyo.maximize,
        )
        problem.model.x.set_value(0.2, skip_validation=True)
        problem.prev_solution = {'x': {None: 1.0}, 'y': {None: 0.0}}
        solver = pyo.SolverFactory('highs')

        problem._set_highs_warm_start(solver)

        self.assertEqual(solver._solver_model.getSolution().col_value, [0.0, 1.0])
        results = solver.solve(problem.model)
        self.assertEqual(results.solver.termination_condition, pyo.TerminationCondition.optimal)

    def test_solver_backend_is_reused_after_rebuilding_problem(self):
        problem = PortfolioOptimizationProblem(None, n_steps=1)

        def add_simple_problem():
            problem.model.x = pyo.Var([0], domain=pyo.Binary, initialize=1)
            problem.model.y = pyo.Var([0], bounds=(0, 1), initialize=1)
            problem.model.con = pyo.Constraint(
                expr=problem.model.x[0] + problem.model.y[0] >= 1)
            problem.model.obj = pyo.Objective(
                expr=2 * problem.model.x[0] + problem.model.y[0],
                sense=pyo.maximize,
            )

        problem.init_problem()
        model_id = id(problem.model)
        add_simple_problem()
        problem.solve(mip_gap=0.01)
        solver_model_id = id(problem.solver._solver_model)

        problem.init_problem()
        add_simple_problem()
        problem.solve(mip_gap=0.01)

        self.assertEqual(id(problem.model), model_id)
        self.assertEqual(id(problem.solver._solver_model), solver_model_id)
