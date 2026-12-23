import time
import esdl
import highspy
import pyomo.environ as pyo
import numpy as np
from dots_infrastructure.Logger import LOGGER
from pyomo.core.base.var import ScalarVar
from pyomo.core.base.param import IndexedParam, ScalarParam
from typing import Optional

from EConnectionService.Constants import Constants
from EConnectionService.HelperMethods import calculate_cop
from EConnectionService.esdl_entity_parameter_parser import EVParameters, EsdlEntityParameterParser, HybridHeatPumpParameters


class PortfolioOptimizationProblem:
    def __init__(self, esdl_entity_parser: EsdlEntityParameterParser, n_steps: int):
        self.esdl_entity_parser = esdl_entity_parser
        self.n_steps = n_steps
        self.prev_solution: Optional[dict[str, dict[int, float]]] = None

    def init_problem(self):
        self.model = pyo.ConcreteModel()
        self.highspy_interface = highspy.Highs()
        self.connection_capacity = 17.0  # TODO: remove magic number
        self.has_grid_tariff = False
        self.has_heat_pump = False
        self.has_hybrid_heat_pump = False
        self.has_ev = False
        self.has_ev_v2g = False
        self.tax_rate = 0.21
        self._create_initial_grid_costs()

    def create_time(self, time_params: dict):
        amount_of_binary_time_steps = 6
        self.model.time_index_p = pyo.RangeSet(0, time_params['n_steps'] - 1)
        self.model.time_index_p1 = pyo.RangeSet(0, 0)
        self.model.time_index_soc = pyo.RangeSet(0, time_params['n_steps'])
        self.model.time_index_bin = pyo.RangeSet(0, amount_of_binary_time_steps - 1)
        self.model.time_index_no_bin = pyo.RangeSet(amount_of_binary_time_steps, time_params['n_steps'] - 1)
        self.model.time_index_no_bin_soc = pyo.RangeSet(amount_of_binary_time_steps, time_params['n_steps'])
        self.model.dt = pyo.Param(initialize=time_params['dt'] / 3600)
        self.model.time_step_nr = pyo.Param(initialize=time_params['time_step_nr'])
        self.model.time_index_last = pyo.RangeSet(time_params['n_steps'] - 1, time_params['n_steps'] - 1)

    def create_electricity_demand(self, active_power: list):
        # Parameters
        LOGGER.info("Creating electricity demand parameters")
        p_edemand_dict = self.it2dict(active_power)
        self.model.p_edemand = pyo.Param(self.model.time_index_p, within=pyo.Reals, initialize=p_edemand_dict)

    def get_previous_values_from_solution(self, variable_index_mapping : list[tuple[str, int]]) -> dict[str, list[float]]:
        var_dict: dict[str, dict[int, float]] = {name: {} for name, _ in variable_index_mapping}
        for name, index in variable_index_mapping:
            for i in range(1, index):
                if self.prev_solution is not None:
                    value = self.get_value_from_component_from_prev_solution_at_time_index(name, i)
                    var_dict[name][i-1] = round(value, 1)
                else:
                    var_dict[name][i-1] = 0.0
        for values in var_dict.values():
            values[len(values)] = 0.0
        return var_dict


    def create_ev_charging_station(self, ev_params: EVParameters):
        # change arrival/departure ptus based on current simulated time-step
        # e.g. we work in relative ptus from the current simulated ptu
        time_step_nr = pyo.value(self.model.time_step_nr)
        arrival_ptus = [ptu - time_step_nr for ptu in sorted(ev_params.arrival_ptus.keys())]  # first simulated time step is 1
        departure_ptus = [ptu - time_step_nr for ptu in sorted(ev_params.departure_ptus.keys())]
        departure_ptus_dict = {ptu - time_step_nr: val for ptu, val in ev_params.departure_ptus.items()}
        arrival_ptus_dict = {ptu - time_step_nr: val for ptu, val in ev_params.arrival_ptus.items()}
        prev_var_names = [
            ('p_ev', len(self.model.time_index_p)), 
            ('soc_ev', len(self.model.time_index_soc)),
            ('z_ch_ev', len(self.model.time_index_p))
        ]
        if ev_params.implements_v2g:
            prev_var_names.append(('z_dis_ch_ev', len(self.model.time_index_p)))
            prev_var_names.append(('p_ev_use', len(self.model.time_index_p)))
            prev_var_names.append(('p_ev_sell', len(self.model.time_index_p)))
            
        previous_values = self.get_previous_values_from_solution(prev_var_names)


        LOGGER.info(f"arrival ptus: {ev_params.arrival_ptus}")
        LOGGER.info(f"departure ptus: {ev_params.departure_ptus}")
        LOGGER.info(f"current soc kwh: {ev_params.current_soc_kwh}")
        LOGGER.info(f"max power kw: {ev_params.max_power_kw}")
        LOGGER.info(f"max soc kwh: {ev_params.max_soc_kwh}")
        LOGGER.info(f"efficiency: {ev_params.efficiency}")
        LOGGER.info(f"min power kw: {ev_params.min_power_kw}")
        LOGGER.info(f"min soc kwh: {ev_params.min_soc_kwh}")
        LOGGER.info(f"Implements V2G: {ev_params.implements_v2g}")

        # Parameters
        # Numbers
        self.model.init_soc_ev = pyo.Param(within=pyo.NonNegativeReals, initialize=ev_params.current_soc_kwh)

        self.model.ch_eff_ev = pyo.Param(within=pyo.NonNegativeReals, initialize=ev_params.efficiency)
        self.model.max_ch_rate_ev = pyo.Param(within=pyo.NonNegativeReals, initialize=ev_params.max_power_kw)
        self.model.min_ch_rate_ev = pyo.Param(within=pyo.NonNegativeReals, initialize=ev_params.min_power_kw)
        self.model.capacity_ev = pyo.Param(within=pyo.NonNegativeReals, initialize=ev_params.max_soc_kwh)

        # Arrays
        # Create availability list
        number_of_ptus = len(self.model.time_index_soc)
        availability_ev = number_of_ptus * [0]
        for arrival_ptu, departure_ptu in zip(arrival_ptus, departure_ptus):
            for ptu in range(max(0, arrival_ptu), max(0, min(departure_ptu + 1, number_of_ptus)) ):
                availability_ev[ptu] = 1

        self.model.availability_ev = pyo.Param(self.model.time_index_soc, within=pyo.Binary,
                                               initialize=self.it2dict(availability_ev))

        # Variables
        self.model.soc_ev = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                    initialize=previous_values['soc_ev'])
        self.model.p_ev = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=previous_values['p_ev'])
        self.model.z_ch_ev = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval, initialize=previous_values["z_ch_ev"])

        if ev_params.implements_v2g:
            self.model.p_ev_use = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=previous_values['p_ev_use'])
            self.model.p_ev_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=previous_values['p_ev_sell'])

            self.model.z_dis_ch_ev = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval, initialize=previous_values["z_dis_ch_ev"])
            self.model.con_exclusive_dis_and_ch_ev = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                m.z_ch_ev[t] + m.z_dis_ch_ev[t] <= 1
            )
            self.model.con_ev_dch_limit_upper = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                 1 / m.ch_eff_ev * (m.p_ev_use[t] + m.p_ev_sell[t]) <= m.z_dis_ch_ev[t] * m.max_ch_rate_ev * m.availability_ev[t]
            )

            self.model.con_ev_dch_limit_lower = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                 1 / m.ch_eff_ev * (m.p_ev_use[t] + m.p_ev_sell[t]) >= m.z_dis_ch_ev[t] * m.min_ch_rate_ev * m.availability_ev[t]
            )
            self.model.con_discharge_v2g_constraint_f = pyo.Constraint(
                self.model.time_index_p, rule=lambda model, t:
                model.soc_ev[t+1] >= ev_params.min_soc_kwh * model.z_dis_ch_ev[t] * model.availability_ev[t]
            )

        self.model.con_ev_ch_limit_upper = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.p_ev[t] <= m.z_ch_ev[t] * m.max_ch_rate_ev * m.availability_ev[t]
        )

        self.model.con_ev_ch_limit_lower = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.p_ev[t] >= m.z_ch_ev[t] * m.min_ch_rate_ev * m.availability_ev[t]
        )

        self.model.con_soc_ev_0_low = pyo.Constraint(
            self.model.time_index_p1, rule=lambda m, t:
            m.soc_ev[t] == ev_params.current_soc_kwh
        )

        self.model.con_soc_ev_max = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.soc_ev[t] <= m.capacity_ev
        )

        def arrival_constraint_f(model, t):
            if t in arrival_ptus and t > 0: # set ev soc to 0 when it arrives the time step before such that it can charge in its arrival ptu
                arrival_soc = arrival_ptus_dict[t]
                return model.soc_ev[t-1] == arrival_soc
            else:
                return pyo.Constraint.Skip

        self.model.con_soc_ev_arr = pyo.Constraint(self.model.time_index_soc, rule=arrival_constraint_f)

        def departure_constraint_f_low(model, t):
            if t in departure_ptus and t < model.time_index_soc.last():
                return model.soc_ev[t+1] >= departure_ptus_dict[t]
            else:
                return pyo.Constraint.Skip

        if all(1 == availability for availability in availability_ev):
            self.model.con_soc_hor_ev = pyo.Constraint(rule=lambda m:
                m.soc_ev[m.time_index_soc.last()] >= ev_params.min_dep_soc_kwh * m.availability_ev[m.time_index_soc.last()]
            )

        self.model.con_soc_ev_dep_low = pyo.Constraint(self.model.time_index_p, rule=departure_constraint_f_low)

        def soc_update_charge_v2g(model, t):
            if (any(arr_ptu <= t <= dep_ptu + 1 for arr_ptu, dep_ptu in
                    zip(arrival_ptus, departure_ptus))) and t > 0:
                return model.soc_ev[t] == model.soc_ev[t-1] + (model.ch_eff_ev * model.p_ev[t-1] - 1 / model.ch_eff_ev * (model.p_ev_use[t-1] + model.p_ev_sell[t-1])) * model.dt
            else:
                return pyo.Constraint.Skip

        def soc_update_charge(model, t):
            if (any(arr_ptu <= t <= dep_ptu + 1 for arr_ptu, dep_ptu in
                    zip(arrival_ptus, departure_ptus))) and t > 0:
                return model.soc_ev[t] == model.soc_ev[t-1] + (model.ch_eff_ev * model.p_ev[t-1]) * model.dt
            else:
                return pyo.Constraint.Skip

        if ev_params.implements_v2g:
            self.model.con_soc_ev_update_ch = pyo.Constraint(self.model.time_index_soc, rule=soc_update_charge_v2g)
        else:
            self.model.con_soc_ev_update_ch = pyo.Constraint(self.model.time_index_soc, rule=soc_update_charge)

        self.has_ev = True
        self.has_ev_v2g = ev_params.implements_v2g

    def create_pv(self, potential_active_power: list):
        # Parameters
        potential_p_pv_dict = self.it2dict(potential_active_power)
        LOGGER.debug(f"Potential PV dict: {potential_p_pv_dict}")
        self.model.p_pv_max = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=potential_p_pv_dict)

        # Variables
        self.model.p_pv_use = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.p_pv_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)

        # Constraints
        self.model.con_pv_limit = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.p_pv_use[t] + m.p_pv_sell[t] <= m.p_pv_max[t]
        )

    def create_battery(self, battery: esdl.Battery):

        parameters = self.esdl_entity_parser.get_battery_parameters(battery)

        LOGGER.debug(f"Battery current soc: {parameters.current_soc_kwh}")
        LOGGER.debug(f"Battery max charge rate: {parameters.max_charge_rate_kw}")
        LOGGER.debug(f"Battery max discharge rate: {parameters.max_discharge_rate_kw}")
        LOGGER.debug(f"Battery charge eff: {parameters.charge_efficiency}")
        LOGGER.debug(f"Battery discharge eff: {parameters.discharge_efficiency}")
        LOGGER.debug(f"Battery max soc: {parameters.capacity_kwh}")

        # Parameters
        self.model.capacity = pyo.Param(within=pyo.NonNegativeReals, initialize=parameters.capacity_kwh)
        self.model.init_soc = pyo.Param(within=pyo.NonNegativeReals, initialize=parameters.current_soc_kwh)

        self.model.hor_soc = pyo.Param(within=pyo.NonNegativeReals, initialize=0.5 * parameters.capacity_kwh)
        self.model.ch_eff = pyo.Param(within=pyo.NonNegativeReals, initialize=parameters.charge_efficiency)
        self.model.dis_ch_eff = pyo.Param(within=pyo.NonNegativeReals, initialize=parameters.discharge_efficiency)
        self.model.max_ch_rate = pyo.Param(within=pyo.NonNegativeReals, initialize=parameters.max_charge_rate_kw)
        self.model.max_dis_ch_rate = pyo.Param(within=pyo.NonNegativeReals, initialize=parameters.max_discharge_rate_kw)

        # Variables
        self.model.p_ch = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.p_bat_use = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.p_bat_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.z_ch_batt = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval)
        self.model.soc = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.model.init_soc)

        # When charging you lose depending on your charge efficiency
        self.model.con_bat_ch_limit = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.ch_eff * m.p_ch[t] <= m.z_ch_batt[t] * m.max_ch_rate
        )

        # When discharching you want to discharge such that m.p_bat_use[t] + m.p_bat_sell[t] make up the exact amount
        self.model.con_bat_dch_limit = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
             1 / m.dis_ch_eff * (m.p_bat_use[t] + m.p_bat_sell[t]) <= (1 - m.z_ch_batt[t]) * m.max_dis_ch_rate
        )

        self.model.con_soc_min = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.soc[t] >= 0.0
        )

        self.model.con_soc_max = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.soc[t] <= m.capacity
        )

        self.model.con_soc_init = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.soc[m.time_index_soc.first()] == m.init_soc
        )

        self.model.con_soc_hor = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.soc[m.time_index_soc.last()] >= m.hor_soc
        )

        self.model.con_soc_update = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.soc[t + 1] == m.soc[t] + (m.ch_eff * m.p_ch[t] - 1 / m.dis_ch_eff * (m.p_bat_use[t] + m.p_bat_sell[t])) * m.dt
            if t < m.time_index_soc.last() else pyo.Constraint.Skip
        )

    def _get_hw_profile_corrected(self, dhw_profile : list, hybrid_heat_pump_params : HybridHeatPumpParameters):
        heat_capacity_water = Constants.HEAT_CAPACITY_WATER
        dhw_heat_profile_kwh = np.array(dhw_profile) * heat_capacity_water * (hybrid_heat_pump_params.dhw_temp_set - hybrid_heat_pump_params.dhw_temp_tap)
        max_gass_consumption_15_min = hybrid_heat_pump_params.gass_heater_thermal_power_kw / Constants.CALORIFIC_VALUE_GASS_KWH_M3 * 0.25
        max_kwh_val = Constants.CALORIFIC_VALUE_GASS_KWH_M3 * max_gass_consumption_15_min * hybrid_heat_pump_params.gass_heater_efficiency
        for i in range(len(dhw_heat_profile_kwh) - 1):
            if dhw_heat_profile_kwh[i] > max_kwh_val:
                rest_val = dhw_heat_profile_kwh[i] - max_kwh_val
                dhw_heat_profile_kwh[i + 1] = dhw_heat_profile_kwh[i + 1] + rest_val
                dhw_heat_profile_kwh[i] = max_kwh_val
        if dhw_heat_profile_kwh[-1] > max_kwh_val:
            dhw_heat_profile_kwh[-1] = max_kwh_val
        return dhw_heat_profile_kwh

    def create_heat_pump(self,
                         heat_pump: esdl.HeatPump,
                         dhw_temperature: float,
                         buffer_temperature: float,
                         house_temperatures: list,
                         air_temperature: list,
                         soil_temperature: list,
                         solar_irradiance: list,
                         dhw_profile: list):

        air_temperature_dict = self.it2dict(air_temperature)
        soil_temperature_dict = self.it2dict(soil_temperature)
        solar_irradiance_dict = self.it2dict(solar_irradiance)

        # Parameters
        # Weather
        self.model.T_air = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=air_temperature_dict)
        self.model.T_soil = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=soil_temperature_dict)
        self.model.I_sol = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=solar_irradiance_dict)

        # House
        # Create capacitance and conductance matrices
        building_params = self.esdl_entity_parser.get_building_parameters(heat_pump.eContainer())
        heat_pump_params = self.esdl_entity_parser.get_heatpump_parameters(heat_pump)

        capacitance_matrix = np.diag(np.array([building_params.C_in_kwh, building_params.C_out_kwh]))

        k_exch = 1.0 / building_params.R_exch
        k_floor = 1.0 / building_params.R_floor
        k_vent = 1.0 / building_params.R_vent
        k_cond = 1.0 / building_params.R_cond

        conductance_matrix = np.array([[k_vent + k_exch + k_floor, -k_exch], [-k_exch, k_cond + k_exch]])
        conductance_matrix_amb = np.array([[k_vent, k_floor], [k_cond, 0]])

        # Convert L/s for dhw profile to power using the heat capacity of water and the temperature difference
        heat_capacity_water = Constants.HEAT_CAPACITY_WATER
        dhw_heat_profile = np.array(dhw_profile) * heat_capacity_water * (heat_pump_params.dhw_temp_set - heat_pump_params.dhw_temp_tap)
        dhw_heat_profile_dict = self.it2dict(dhw_heat_profile)

        # energy_to_buffer = (heat_in - heat_out) * time_step
        # temperature += energy_to_buffer/self.capacitance

        # Parameters
        # DHW
        self.model.Q_to_dhw = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=dhw_heat_profile_dict)

        mat_index = pyo.RangeSet(1, len(capacitance_matrix))
        self.model.C_house = pyo.Param(mat_index, mat_index, initialize=self.mat2dict(capacitance_matrix))
        self.model.K_house = pyo.Param(mat_index, mat_index, initialize=self.mat2dict(conductance_matrix))
        self.model.K_house_amb = pyo.Param(mat_index, mat_index, initialize=self.mat2dict(conductance_matrix_amb))
        self.model.window_area = pyo.Param(initialize=building_params.A_glass)

        # Heat pump
        self.model.Q_nom = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.power_kw)
        self.model.min_rel_heat = pyo.Param(within=pyo.NonNegativeReals, initialize=0.3)
        self.model.C_dhw = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.dhw_capacitance_kwh)
        self.model.C_buffer = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.buffer_capacitance_kwh)
        self.model.T_dhw_min = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.dhw_temp_min)
        self.model.T_dhw_max = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.dhw_temp_max)
        self.model.T_dhw_hor = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.dhw_temp_hor)
        self.model.T_buffer_min = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.buffer_temp_min)
        self.model.T_buffer_max = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.buffer_temp_max)
        self.model.T_buffer_hor = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.buffer_temp_hor)
        self.model.T_house_min = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.house_temp_min)
        self.model.T_house_max = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.house_temp_max)
        self.model.T_house_hor = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.house_temp_hor)
        self.model.Q_element = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.heat_element_kw)
        self.model.COP_element = pyo.Param(within=pyo.NonNegativeReals, initialize=heat_pump_params.cop_element)

        # Take simplified approach to cops
        cops_sh = [calculate_cop(heat_pump_params.buffer_temp_set, T_air) for T_air in air_temperature]
        cops_dhw = [calculate_cop(heat_pump_params.dhw_temp_set, T_air) for T_air in air_temperature]
        self.model.COP_sh = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.it2dict(cops_sh))
        self.model.COP_dhw = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.it2dict(cops_dhw))

        # initial values from input
        self.model.T_in_0 = pyo.Param(initialize=house_temperatures[0])
        self.model.T_out_0 = pyo.Param(initialize=house_temperatures[1])
        self.model.T_dhw_0 = pyo.Param(initialize=dhw_temperature)
        self.model.T_buffer_0 = pyo.Param(initialize=buffer_temperature)

        # Variables
        # Powers
        self.model.Q_to_dhw_tank = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.Q_to_buffer = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.Q_to_house = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.p_hp = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.z_on_sh = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval, initialize=0)
        self.model.z_on_dhw = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval, initialize=0)
        self.model.z_element_on = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval)

        # Temperatures
        self.model.T_dhw = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                   initialize=self.model.T_dhw_0)
        self.model.T_buffer = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                      initialize=self.model.T_buffer_0)
        self.model.T_in = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.model.T_in_0)
        self.model.T_out = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                   initialize=self.model.T_out_0)
        self.model.slack_soc_max = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=0)
        self.model.slack_soc_min = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=0)
        self.model.slack_temperature_dhw_buffer = pyo.Var(self.model.time_index_last, within=pyo.NonNegativeReals, initialize=0)

        # # Constraints
        self.model.con_hp_ch_min_dhw = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_dhw_tank[t] >= m.min_rel_heat * m.Q_nom * m.z_on_dhw[t]
        )

        self.model.con_hp_ch_min_dhw = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_buffer[t] >= m.min_rel_heat * m.Q_nom * m.z_on_sh[t]
        )

        self.model.con_hp_ch_max = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_buffer[t] + m.Q_to_dhw_tank[t] <= m.Q_nom
        )

        self.model.con_dhw_temp_min = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_dhw[t] >= m.T_dhw_min
        )

        self.model.con_buffer_temp_min = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_buffer[t] >= m.T_buffer_min
        )

        self.model.con_house_temp_min = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_in[t] >= m.T_house_min - m.slack_soc_min[t]
        )

        self.model.con_dhw_temp_max = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_dhw[t] <= m.T_dhw_max
        )

        self.model.con_buffer_temp_max = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_buffer[t] <= m.T_buffer_max
        )

        if not self.exceed_upper_temp_house_2(heat_pump, house_temperatures, air_temperature, soil_temperature,
                                              solar_irradiance, capacitance_matrix, conductance_matrix,
                                              conductance_matrix_amb):

            LOGGER.info("Upper temperature bound house imposed")
            self.model.con_house_temp_max = pyo.Constraint(
                self.model.time_index_soc, rule=lambda m, t:
                m.T_in[t] <= m.T_house_max + m.slack_soc_max[t]
            )
        else:
            LOGGER.info("Upper temperature bound house NOT imposed")
            # set slack_soc_max as an param to 0 to increase stability of the solver
            self.model.slack_soc_max = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=0)
        # '''

        # Initial Conditions
        self.model.con_dhw_temp_init = pyo.Constraint(rule=lambda m: m.T_dhw[m.time_index_soc.first()] == m.T_dhw_0)
        self.model.con_buffer_temp_init = pyo.Constraint(
            rule=lambda m: m.T_buffer[m.time_index_soc.first()] == m.T_buffer_0)
        self.model.cnstr_T_in0 = pyo.Constraint(rule=lambda m: m.T_in[self.model.time_index_soc.first()] == m.T_in_0)
        self.model.cnstr_T_out0 = pyo.Constraint(rule=lambda m: m.T_out[self.model.time_index_soc.first()] == m.T_out_0)

        # Final Conditions
        self.model.con_dhw_temp_hor = pyo.Constraint(self.model.time_index_last, rule=lambda m, t: m.T_dhw[t] >= m.T_dhw_hor - m.slack_temperature_dhw_buffer[t])
        self.model.con_buffer_temp_hor = pyo.Constraint(
            rule=lambda m: m.T_buffer[m.time_index_soc.last()] >= m.T_buffer_hor)
        self.model.con_house_temp_hor = pyo.Constraint(rule=lambda m: m.T_in[m.time_index_soc.last()] >= m.T_house_hor)

        # update temperatures
        self.model.con_dhw_temp_update = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.C_dhw * m.T_dhw[t + 1] == m.C_dhw * m.T_dhw[t] + (
                    m.Q_to_dhw_tank[t] - m.Q_to_dhw[t] + m.z_element_on[t] * m.Q_element) * m.dt
            if t < m.time_index_soc.last() else pyo.Constraint.Skip
        )

        self.model.con_buffer_temp_update = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.C_buffer * m.T_buffer[t + 1] == m.C_buffer * m.T_buffer[t] + (
                    m.Q_to_buffer[t] - m.Q_to_house[t]) * m.dt
            if t < m.time_index_soc.last() else pyo.Constraint.Skip
        )

        def constraint_update_T_in(m, t):
            KT = m.K_house[1, 1] * m.T_in[t] + m.K_house[1, 2] * m.T_out[t]
            KT_amb = m.K_house_amb[1, 1] * m.T_air[t] + m.K_house_amb[1, 2] * m.T_soil[t]
            solar = m.window_area * m.I_sol[t]
            hp = m.Q_to_house[t]

            return (m.C_house[1, 1] * m.T_in[t + 1] == m.C_house[1, 1] * m.T_in[t] + m.dt *
                    (-KT + KT_amb + solar + hp))

        def constraint_update_T_out(m, t):
            KT = m.K_house[2, 1] * m.T_in[t] + m.K_house[2, 2] * m.T_out[t]
            KT_amb = m.K_house_amb[2, 1] * m.T_air[t] + m.K_house_amb[2, 2] * m.T_soil[t]
            solar = 0.0
            hp = 0.0
            constraint = (m.C_house[2, 2] * m.T_out[t + 1] == m.C_house[2, 2] * m.T_out[t] + m.dt *
                          (-KT + KT_amb + solar + hp))
            return constraint

        self.model.con_update_T_in = pyo.Constraint(self.model.time_index_p, rule=constraint_update_T_in)
        self.model.con_update_T_out = pyo.Constraint(self.model.time_index_p, rule=constraint_update_T_out)

        # definition pyo.Constraint
        self.model.con_P = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_buffer[t] / m.COP_sh[t] + m.Q_to_dhw_tank[t] / m.COP_dhw[t] + m.z_element_on[
                t] * m.Q_element / m.COP_element == m.p_hp[t]
        )
        self.has_heat_pump = True

    def create_hybrid_heat_pump(self,
                                hybrid_heat_pump: esdl.HybridHeatPump,
                                buffer_temperature: float,
                                house_temperatures: list,
                                air_temperature: list,
                                soil_temperature: list,
                                solar_irradiance: list,
                                dhw_profile: list):

        air_temperature_dict = self.it2dict(air_temperature)
        soil_temperature_dict = self.it2dict(soil_temperature)
        solar_irradiance_dict = self.it2dict(solar_irradiance)
        # Constants
        calorific_value_gass_kw_m3 = Constants.CALORIFIC_VALUE_GASS_KWH_M3 / self.model.dt  # kWh/m3 to kW/m3

        # Parameters
        # Weather
        self.model.T_air = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=air_temperature_dict)
        self.model.T_soil = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=soil_temperature_dict)
        self.model.I_sol = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=solar_irradiance_dict)

        # House
        # Create capacitance and conductance matrices
        building_params = self.esdl_entity_parser.get_building_parameters(hybrid_heat_pump.eContainer())
        hybrid_heat_pump_params = self.esdl_entity_parser.get_hybridheatpump_parameters(hybrid_heat_pump)

        # dhw_profile is in L/s, convert to power using the heat capacity of water and the temperature difference
        capacitance_matrix = np.diag(np.array([building_params.C_in_kwh, building_params.C_out_kwh]))
        dhw_heat_profile = self._get_hw_profile_corrected(dhw_profile, hybrid_heat_pump_params)
        dhw_heat_profile_dict = self.it2dict(dhw_heat_profile)

        # DHW
        self.model.Q_to_dhw_hhp = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=dhw_heat_profile_dict)

        k_exch = 1.0 / building_params.R_exch
        k_floor = 1.0 / building_params.R_floor
        k_vent = 1.0 / building_params.R_vent
        k_cond = 1.0 / building_params.R_cond

        conductance_matrix = np.array([[k_vent + k_exch + k_floor, -k_exch], [-k_exch, k_cond + k_exch]])
        conductance_matrix_amb = np.array([[k_vent, k_floor], [k_cond, 0]])

        mat_index = pyo.RangeSet(1, len(capacitance_matrix))
        self.model.C_house = pyo.Param(mat_index, mat_index, initialize=self.mat2dict(capacitance_matrix))
        self.model.K_house = pyo.Param(mat_index, mat_index, initialize=self.mat2dict(conductance_matrix))
        self.model.K_house_amb = pyo.Param(mat_index, mat_index, initialize=self.mat2dict(conductance_matrix_amb))
        self.model.window_area = pyo.Param(initialize=building_params.A_glass)

        # Heat pump
        self.model.Q_nom = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.heat_thermal_power_kw)
        self.model.min_rel_heat = pyo.Param(within=pyo.NonNegativeReals, initialize=0.3)
        self.model.C_buffer = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.buffer_capacitance_kwh)
        self.model.T_buffer_min = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.buffer_temp_min)
        self.model.T_buffer_max = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.buffer_temp_max)
        self.model.T_buffer_hor = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.buffer_temp_hor)
        self.model.T_house_min = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.house_temp_min)
        self.model.T_house_max = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.house_temp_max)
        self.model.T_house_hor = pyo.Param(within=pyo.NonNegativeReals, initialize=hybrid_heat_pump_params.house_temp_hor)

        cops = [calculate_cop(hybrid_heat_pump_params.buffer_temp_set, T_air) for T_air in air_temperature]
        self.model.cop = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=self.it2dict(cops))

        # initial values from input
        self.model.T_in_0 = pyo.Param(initialize=house_temperatures[0])
        self.model.T_out_0 = pyo.Param(initialize=house_temperatures[1])
        self.model.T_buffer_0 = pyo.Param(initialize=buffer_temperature)

        # Variables
        # Powers
        self.model.Q_to_buffer = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.Q_to_house = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.p_hhp = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.v_gass_m3 = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.z_on = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval)

        # Temperatures
        self.model.T_buffer = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.model.T_buffer_0)
        self.model.T_in = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.model.T_in_0)
        self.model.T_out = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=self.model.T_out_0)
        # Temperature slack variables to ensure feasibility of the problem
        self.model.slack_soc_max = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=0)
        self.model.slack_soc_min = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=0)

        # Operational
        # Bounds
        self.model.con_hp_ch_min = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_buffer[t] >= m.z_on[t] * m.min_rel_heat * m.Q_nom
        )

        self.model.con_hp_ch_max = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_buffer[t] <= m.z_on[t] * m.Q_nom + (hybrid_heat_pump_params.gass_heater_efficiency * calorific_value_gass_kw_m3 * m.v_gass_m3[t] - m.Q_to_dhw_hhp[t])
        )

        self.model.con_buffer_temp_min = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_buffer[t] >= m.T_buffer_min
        )

        self.model.con_house_temp_min = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_in[t] >= m.T_house_min - m.slack_soc_min[t]
        )

        self.model.con_buffer_temp_max = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.T_buffer[t] <= m.T_buffer_max
        )

        # Enforce max temperature in house if it is not heated above the max naturally (due to the weather)
        if not self.exceed_upper_temp_house_2(hybrid_heat_pump, house_temperatures, air_temperature, soil_temperature,
                                            solar_irradiance, capacitance_matrix, conductance_matrix,
                                            conductance_matrix_amb):

            self.model.con_house_temp_max = pyo.Constraint(
                self.model.time_index_soc, rule=lambda m, t:
                m.T_in[t] <= m.T_house_max + m.slack_soc_max[t]
            )
        else:
            # set slack_soc_max as an param to 0 to increase stability of the solver
            self.model.slack_soc_max = pyo.Param(self.model.time_index_soc, within=pyo.NonNegativeReals, initialize=0)

        # Initial Conditions
        self.model.con_buffer_temp_init = pyo.Constraint(rule=lambda m: m.T_buffer[m.time_index_soc.first()] == m.T_buffer_0)
        self.model.cnstr_T_in0 = pyo.Constraint(rule=lambda m: m.T_in[self.model.time_index_soc.first()] == m.T_in_0)
        self.model.cnstr_T_out0 = pyo.Constraint(rule=lambda m: m.T_out[self.model.time_index_soc.first()] == m.T_out_0)

        # Final Conditions
        self.model.con_buffer_temp_hor = pyo.Constraint(rule=lambda m: m.T_buffer[m.time_index_soc.last()] >= m.T_buffer_hor)
        self.model.con_house_temp_hor = pyo.Constraint(rule=lambda m: m.T_in[m.time_index_soc.last()] >= m.T_house_hor)

        # update temperatures
        self.model.con_buffer_temp_update = pyo.Constraint(
            self.model.time_index_soc, rule=lambda m, t:
            m.C_buffer * m.T_buffer[t + 1] == m.C_buffer * m.T_buffer[t] + (
                    m.Q_to_buffer[t] - m.Q_to_house[t]) * m.dt
            if t < m.time_index_soc.last() else pyo.Constraint.Skip
        )

        def constraint_update_T_in(m, t):
            KT = m.K_house[1, 1] * m.T_in[t] + m.K_house[1, 2] * m.T_out[t]
            KT_amb = m.K_house_amb[1, 1] * m.T_air[t] + m.K_house_amb[1, 2] * m.T_soil[t]
            solar = m.window_area * m.I_sol[t]
            hp = m.Q_to_house[t]

            return (m.C_house[1, 1] * m.T_in[t + 1] == m.C_house[1, 1] * m.T_in[t] + m.dt *
                    (-KT + KT_amb + solar + hp))

        def constraint_update_T_out(m, t):
            KT = m.K_house[2, 1] * m.T_in[t] + m.K_house[2, 2] * m.T_out[t]
            KT_amb = m.K_house_amb[2, 1] * m.T_air[t] + m.K_house_amb[2, 2] * m.T_soil[t]
            solar = 0.0
            hp = 0.0
            constraint = (m.C_house[2, 2] * m.T_out[t + 1] == m.C_house[2, 2] * m.T_out[t] + m.dt *
                         (-KT + KT_amb + solar + hp))
            return constraint

        self.model.con_update_T_in = pyo.Constraint(self.model.time_index_p, rule=constraint_update_T_in)
        self.model.con_update_T_out = pyo.Constraint(self.model.time_index_p, rule=constraint_update_T_out)

        # definition pyo.Constraint
        
        # define max gass consumption in 15 minutes
        # check gass consumption for hot water profile
        max_gass_consumption_15_min = hybrid_heat_pump_params.gass_heater_thermal_power_kw / calorific_value_gass_kw_m3
        self.model.con_gass_limit = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.v_gass_m3[t] <= max_gass_consumption_15_min
        )
        self.model.con_gass_hw = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            calorific_value_gass_kw_m3 * m.v_gass_m3[t] * hybrid_heat_pump_params.gass_heater_efficiency >= m.Q_to_dhw_hhp[t]
        )
        self.model.con_P = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.Q_to_buffer[t] == m.p_hhp[t] * m.cop[t] + (hybrid_heat_pump_params.gass_heater_efficiency * calorific_value_gass_kw_m3 * m.v_gass_m3[t] - m.Q_to_dhw_hhp[t])
        )
        self.has_heat_pump = True
        self.has_hybrid_heat_pump = True

    def create_energy_balance(self, asset_portfolio: dict):
        self.model.e_buy = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        # self.model.e_sell_no_ev = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.e_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.z_buy = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval)

        self.model.con_energy_buy_ub = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.e_buy[t] <= m.z_buy[t] * self.connection_capacity * m.dt
        )

        self.model.con_energy_sell_ub = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.e_sell[t] <= (1 - m.z_buy[t]) * self.connection_capacity * m.dt
        )
        

        def con_energy_buy_f(m, t):
            e_buy = 0.0
            if 'ElectricityDemand' in asset_portfolio:
                e_buy += m.p_edemand[t] * m.dt
            if 'PVInstallation' in asset_portfolio:
                e_buy -= m.p_pv_use[t] * m.dt
            if 'Battery' in asset_portfolio:
                e_buy += (m.p_ch[t] - m.p_bat_use[t]) * m.dt
            if 'HeatPump' in asset_portfolio:
                e_buy += m.p_hp[t] * m.dt
            if 'HybridHeatPump' in asset_portfolio:
                e_buy += m.p_hhp[t] * m.dt
            if 'EVChargingStation' in asset_portfolio:
                e_buy += (m.p_ev[t] - m.p_ev_use[t]) * m.dt if self.has_ev_v2g else m.p_ev[t] * m.dt

            return m.e_buy[t] == e_buy

        self.model.con_energy_buy = pyo.Constraint(self.model.time_index_p, rule=con_energy_buy_f)

        def con_energy_sell_f(m, t):
            e_sell = 0.0
            if 'PVInstallation' in asset_portfolio:
                e_sell += m.p_pv_sell[t] * m.dt
            if 'Battery' in asset_portfolio:
                e_sell += m.p_bat_sell[t] * m.dt
            if 'EVChargingStation' in asset_portfolio and self.has_ev_v2g:
                e_sell += m.p_ev_sell[t] * m.dt
            return m.e_sell[t] == e_sell

        self.model.con_energy_sell = pyo.Constraint(self.model.time_index_p, rule=con_energy_sell_f)

    def get_first_value_from_component(self, name: str):
        component = self.model.find_component(name)
        return float(pyo.value(component[0])) if component is not None else 0.0

    def get_value_from_component_at_time_index(self, name : str, index : int):
        component = self.model.find_component(name)
        return float(pyo.value(component[index])) if component is not None else 0.0

    def get_value_from_component_from_prev_solution_at_time_index(self, name : str, index : int):
        if self.prev_solution is None:
            raise RuntimeError("No previous solution is available")
        return self.prev_solution[name][index]
    
    def get_model_parameter_value(self, name: str, at_time_index = 0):
        component = self.model.find_component(name)
        if isinstance(component, IndexedParam):
            for i, val in enumerate(component.values()):
                if i == at_time_index:
                    return pyo.value(val)
        else:
            raise TypeError(f'Component {name} should be IndexedVar or IndexedParam')
        
    def get_model_scalar_value(self, name: str):
        component = self.model.find_component(name)
        if isinstance(component, ScalarVar) or isinstance(component, ScalarParam):
            value_to_return = pyo.value(component)
            LOGGER.info(f"Scalar {name} from model has value: {value_to_return}")
            return value_to_return
        else:
            raise TypeError(f'Component {name} should be IndexedVar or IndexedParam')

    def get_value_from_component(self, name: str):
        component = self.model.find_component(name)
        return float(pyo.value(component))

    def create_objective_function(self):
        def total_costs(m):
            # minimize slack variables to minimize constraint violation
            if self.has_heat_pump:
                slack_costs = sum(1.0e3 * m.slack_soc_min[t] + 1.0e3 * m.slack_soc_max[t] for t in m.time_index_p)
                if not self.has_hybrid_heat_pump:
                    slack_costs += 1.0e3 * m.slack_temperature_dhw_buffer[ m.time_index_last.last()]
            else:
                slack_costs = 0.0
                
            costs = m.total_buy_costs - m.total_sell_rev + slack_costs + m.grid_costs + self.tax_rate * m.grid_costs

            return costs

        self.model.objective_function = pyo.Objective(sense=pyo.minimize, expr=total_costs)

        # Set model variables and parameters after constructing the problem
        # This allows for grabbing the
        self.model_variables = self.model.component_map(ctype=pyo.Var)
        self.model_parameters = self.model.component_map(ctype=pyo.Param)

    def create_sell_revenues(self,
                             energy_contract: str,
                             dynamic_flat_price: float,
                             static_price: float,
                             da_prices: list,
                             is_feed_in_tariff: bool,
                             feed_in_price: float):

        """
        Create costs for buying energy
        Prices depend on the nature of the energy contract (static/dynamic)
        And whether there is a feed-in tariff
        - dynamic: price = flat_price + da_price or da_price if feed-in
        - static: price = static_price or feed_in_price if feed-in
        """
        self.model.total_sell_rev = pyo.Var(within=pyo.Reals, initialize=0)
        self.model.sell_rev = pyo.Var(self.model.time_index_p, within=pyo.Reals, initialize=0)
        sell_prices_ev = []
        if energy_contract == 'dynamic_contract':
            if is_feed_in_tariff:
                sell_prices = da_prices
                sell_prices_ev = [price + dynamic_flat_price for price in da_prices]
            else:
                sell_prices = [price + dynamic_flat_price for price in da_prices]
                sell_prices_ev = sell_prices
        else:
            if is_feed_in_tariff:
                sell_prices = len(self.model.time_index_p) * [feed_in_price]
                sell_prices_ev = sell_prices
            else:
                sell_prices = len(self.model.time_index_p) * [static_price]
                sell_prices_ev = sell_prices

        # Convert e_buy from J to kWh to match the price unit Eur/kWh
        if self.has_ev_v2g:
            self.model.e_sell_ev = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.con_e_ev_sell = pyo.Constraint(self.model.time_index_p, rule=lambda m, t: m.e_sell_ev[t] == m.p_ev_sell[t] * m.dt)
            self.model.sell_rev_def = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                m.sell_rev[t] == sell_prices[t] * (m.e_sell[t] - m.e_sell_ev[t]) + sell_prices_ev[t] * m.e_sell_ev[t] + self.tax_rate * sell_prices_ev[t] * m.e_sell_ev[t]
            )
        else:
            self.model.sell_rev_def = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                m.sell_rev[t] == sell_prices[t] * m.e_sell[t])
        self.model.total_sell_rev_def = pyo.Constraint(
            rule=lambda m: m.total_sell_rev == sum(m.sell_rev[t] for t in m.time_index_p))

    def create_buy_costs(self,
                         energy_contract: str,
                         dynamic_flat_price: float,
                         static_price: float,
                         gass_price : float,
                         da_prices: list):
        """
        Create costs for buying energy
        Prices depend on the nature of the energy contract (static/dynamic)
        - dynamic: price = flat_price + da_price
        - static: price = static_price
        """
        self.model.total_buy_costs = pyo.Var(within=pyo.Reals, initialize=0)
        self.model.buy_costs = pyo.Var(self.model.time_index_p, within=pyo.Reals, initialize=0)
        # Determine costs from buying energy
        if energy_contract == 'dynamic_contract':
            buy_prices = [round(price + dynamic_flat_price, 4) for price in da_prices]
        else:
            buy_prices = len(self.model.time_index_p) * [static_price]


        gass_prices = len(self.model.time_index_p) * [gass_price]
        if self.has_hybrid_heat_pump:
            self.model.buy_costs_def = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                m.buy_costs[t] == m.v_gass_m3[t] * gass_prices[t] + buy_prices[t] * m.e_buy[t] + 
                    (self.tax_rate * buy_prices[t] * m.e_buy[t])
            )
        else:
            self.model.buy_costs_def = pyo.Constraint(
                            self.model.time_index_p, rule=lambda m, t:
                            m.buy_costs[t] == buy_prices[t] * m.e_buy[t] + (self.tax_rate * buy_prices[t] * m.e_buy[t]))

        self.model.total_buy_costs_def = pyo.Constraint(
            rule=lambda m: m.total_buy_costs == sum(m.buy_costs[t] for t in m.time_index_p))



    def solve(self, mip_gap):
        solver = pyo.SolverFactory("highs")
        if not solver.available(exception_flag=False):
            raise RuntimeError("Pyomo HiGHS solver is not available")

        solver.options["mip_rel_gap"] = mip_gap
        solver.options["mip_improving_solution_save"] = False
        solver.options["presolve"] = "on"
        solver.options["output_flag"] = False
        solver.options["log_to_console"] = False
        solver.options["parallel"] = "on"

        constraint_count = sum(
            1 for _ in self.model.component_data_objects(pyo.Constraint, active=True)
        )
        LOGGER.info(f"Loaded optimization model with {constraint_count} constraints")

        start = time.time()
        results = solver.solve(self.model, load_solutions=False)
        end = time.time()
        LOGGER.info(f"Time to solve: {end - start} seconds")

        termination_condition = results.solver.termination_condition
        if termination_condition != pyo.TerminationCondition.optimal:
            LOGGER.error(f"Status = {termination_condition}")
            raise ValueError(f"Status = {termination_condition}")

        self.model.solutions.load_from(results)

        self.prev_solution = {
            name: {
                index: float(pyo.value(variable))
                for index, variable in component.items()
            }
            for name, component in self.model.component_map(ctype=pyo.Var).items()
            if component.is_indexed()
        }


    def _create_initial_grid_costs(self):
        if not self.has_grid_tariff:
            self.model.grid_costs = pyo.Var(within=pyo.NonNegativeReals, initialize=0)
            self.model.total_static_bw_costs = pyo.Var(within=pyo.NonNegativeReals, initialize=0)
            self.model.variable_tariff_costs = pyo.Var(within=pyo.NonNegativeReals, initialize=0)
            self.model.variable_peak_tariff_costs = pyo.Var(within=pyo.NonNegativeReals, initialize=0)
            self.model.con_grid_costs = pyo.Constraint(
                rule=lambda m: m.grid_costs == m.total_static_bw_costs + m.variable_peak_tariff_costs + m.variable_tariff_costs
            )
            self.has_grid_tariff = True


    def _create_static_bw_tariff(self,
                                static_bw_price_low: float,
                                static_bw_price_high: float,
                                static_bw_power_kw: float,
                                time_index : pyo.RangeSet):

        self._create_initial_grid_costs()
        self.model.static_bw_price_low = pyo.Param(within=pyo.NonNegativeReals, initialize=static_bw_price_low)
        self.model.static_bw_price_high = pyo.Param(within=pyo.NonNegativeReals, initialize=static_bw_price_high)
        self.model.static_bw_power = pyo.Param(within=pyo.NonNegativeReals, initialize=static_bw_power_kw)
        self.model.static_bw_costs = pyo.Var(time_index, within=pyo.NonNegativeReals, initialize=0)

        self.model.con_bw_low = pyo.Constraint(
            time_index, rule=lambda m, t:
            # eur/kWh x kWh
            m.static_bw_price_low * (- (m.e_buy[t] + m.e_sell[t]) - m.static_bw_power * m.dt) <= m.static_bw_costs[t])

        self.model.con_bw_high = pyo.Constraint(
            time_index, rule=lambda m, t:
            # eur/kWh x kWh
            m.static_bw_price_high * ((m.e_buy[t] + m.e_sell[t]) - m.static_bw_power * m.dt) <= m.static_bw_costs[t])

        self.model.con_total_static_bw_costs = pyo.Constraint(
            rule=lambda m: m.total_static_bw_costs == sum(m.static_bw_costs[t] for t in time_index))


    def create_static_bw_tariff_full_horizon(self,
                                    static_bw_price_low: float,
                                    static_bw_price_high: float,
                                    static_bw_power: float):

        self._create_static_bw_tariff(static_bw_price_low, static_bw_price_high, static_bw_power, self.model.time_index_p)

    def create_static_bw_tariff_1_time_step(self,
                                        static_bw_power_kw: float):

        big_costs_constant = 5000
        self._create_static_bw_tariff(big_costs_constant, big_costs_constant, static_bw_power_kw, self.model.time_index_p1)


    def create_variable_tariff(self, variable_tariff: list, tariff_rate : float):
        self._create_initial_grid_costs()
        variable_tariff_dict = self.it2dict(variable_tariff)
        self.model.variable_tariff = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals,
                                               initialize=variable_tariff_dict)

        self.model.con_variable_tariff_costs = pyo.Constraint(
            rule=lambda m: m.variable_tariff_costs == sum(m.variable_tariff[t] * (m.e_buy[t] + m.e_sell[t]) * tariff_rate
                                               for t in m.time_index_p))

    def create_variable_peak_tariff(self,
                                    variable_peak_tariff: list,
                                    peak_costs: float):
        self._create_initial_grid_costs()
        if peak_costs < 0.0:
            peak_costs = 0.0

        LOGGER.debug(f"Amount of peak tarrifs: {len(variable_peak_tariff)}")
        # Params and variables
        variable_peak_tariff_dict = self.it2dict(variable_peak_tariff)
        LOGGER.debug(f"Amount of peak tarrifs_dict: {len(variable_peak_tariff_dict)}")
        LOGGER.debug(f"peak tarrifs_dict: {variable_peak_tariff_dict}")
        self.model.variable_peak_tariff = pyo.Param(self.model.time_index_p, within=pyo.NonNegativeReals,
                                                    initialize=variable_peak_tariff_dict)

        self.model.peak_costs_old = pyo.Param(within=pyo.NonNegativeReals, initialize=peak_costs)

        self.model.peak_costs = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
        self.model.peak_costs_max = pyo.Var(within=pyo.NonNegativeReals, initialize=0.0)

        # Constraints
        self.model.con_peak_costs = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.peak_costs[t] == (m.e_buy[t] + m.e_sell[t]) / (m.dt * 1000.0) * m.variable_peak_tariff[t]  # kW x eur/kW
        )

        self.model.con_peak_costs_max = pyo.Constraint(
            self.model.time_index_p, rule=lambda m, t:
            m.peak_costs_max >= m.peak_costs[t]
        )

        self.model.con_peak_costs_old = pyo.Constraint(
            rule=lambda m: m.peak_costs_max >= m.peak_costs_old
        )

        self.model.con_variable_peak_tariff_costs = pyo.Constraint(rule=lambda m: m.variable_peak_tariff_costs == m.peak_costs_max)

    def exceed_upper_temp_house_2(self,
                                heat_pump: esdl.EnergyAsset,
                                house_temperatures: list,
                                air_temperature: list,
                                soil_temperature: list,
                                solar_irradiance: list,
                                capacitance_matrix: np.array,
                                conductance_matrix: np.array,
                                conductance_matrix_amb: np.array):

        """
        Calculate whether the upper temperature limit is surpassed without using the (H)HP
        We calculate the house temperature induced by the weather by solving the heat transfer equations of the house
        , using Euler's method
        """

        T = np.array(house_temperatures)
        heat_pump_params = None
        if isinstance(heat_pump, esdl.HeatPump):
            heat_pump_params = self.esdl_entity_parser.get_heatpump_parameters(heat_pump)
        elif isinstance(heat_pump, esdl.HybridHeatPump):
            heat_pump_params = self.esdl_entity_parser.get_hybridheatpump_parameters(heat_pump)

        dt = pyo.value(self.model.dt)

        if T[0] > heat_pump_params.house_temp_max:
            return True
        for t in range(len(self.model.time_index_p)):
            # calculate right hand side (rhs) of the differential equation.
            T_amb = np.array([air_temperature[t], soil_temperature[t]])
            rhs = (-np.matmul(conductance_matrix, T) +
                   np.matmul(conductance_matrix_amb, T_amb) +
                   np.array([pyo.value(self.model.window_area) * solar_irradiance[t]]))
            T += dt * np.matmul(np.diag(1.0/np.diag(capacitance_matrix)), rhs)
            if T[0] < heat_pump_params.house_temp_min:
                T[0] = heat_pump_params.house_temp_min
            if T[0] > heat_pump_params.house_temp_max:
                return True
        return False

    @staticmethod
    def it2dict(iterator) -> dict:
        return {i: v for i, v in enumerate(iterator)}

    @staticmethod
    def mat2dict(matrix: np.array) -> dict:
        d = dict()
        for i in range(matrix.shape[0]):
            for j in range(matrix.shape[1]):
                d[(i + 1, j + 1)] = matrix[i, j]
        return d


