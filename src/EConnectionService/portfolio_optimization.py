import math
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
    def __init__(self, esdl_entity_parser: EsdlEntityParameterParser, n_steps: int, time_params : dict):
        self.esdl_entity_parser = esdl_entity_parser
        self.n_steps = n_steps
        self.prev_solution: Optional[dict[str, dict[int, float]]] = None
        self.model = pyo.ConcreteModel()
        self.variables_initialized = False
        self.init_pv = False
        self.init_edemand = False
        self.init_ev = False
        self.init_ev_v2g = False
        self.init_heat_pump = False
        self.init_hybrid_heat_pump = False
        self.connection_capacity = 17.0
        self.init_battery = False
        self.has_grid_tariff = False
        self.init_balance = False
        self.init_sell_rev = False
        self.init_buy_costs = False
        self.init_energy_balance = False
        self.init_var_peak_tariff = False
        self.init_var_tariff = False
        self._create_time(time_params)
        self.solver = pyo.SolverFactory("highs")
        self.tax_rate = 0.21
        self._create_initial_grid_costs()

    def _create_time(self, time_params: dict):

        amount_of_binary_time_steps = 6
        self.model.time_index_p = pyo.RangeSet(0, time_params['n_steps'] - 1)
        self.model.time_index_p1 = pyo.RangeSet(0, 0)
        time_steps_1_hour = math.floor(3600/time_params['dt'])
        self.model.time_index_1_hour = pyo.RangeSet(0, time_steps_1_hour - 1)
        self.model.time_index_soc = pyo.RangeSet(0, time_params['n_steps'])
        self.model.time_index_bin = pyo.RangeSet(0, amount_of_binary_time_steps - 1)
        self.model.time_index_no_bin = pyo.RangeSet(amount_of_binary_time_steps, time_params['n_steps'] - 1)
        self.model.time_index_no_bin_soc = pyo.RangeSet(amount_of_binary_time_steps, time_params['n_steps'])
        self.model.time_index_last = pyo.RangeSet(time_params['n_steps'] - 1, time_params['n_steps'] - 1)
        self.model.house_matrix_index = pyo.RangeSet(1, 2)

        self._set_or_add_model_parameter("dt", time_params['dt'] / 3600, domain=pyo.Reals)
        self._set_or_add_model_parameter("time_step_nr", time_params['time_step_nr'], domain=pyo.Reals)
        self.time_initialized = True

    def _set_or_add_model_parameter(self, name: str, values, domain, time_index=None):
        parameter = self.model.find_component(name)
        if parameter is None:
            if time_index is None:
                index_sets = ()
            elif isinstance(time_index, tuple):
                index_sets = time_index
            else:
                index_sets = (time_index,)
            parameter = pyo.Param(
                *index_sets,
                within=domain,
                initialize=0,
                mutable=True,
            )
            self.model.add_component(name, parameter)

        if isinstance(parameter, IndexedParam):
            parameter.store_values(values)
        elif isinstance(parameter, ScalarParam):
            parameter.set_value(values)
        else:
            raise TypeError(f"Component {name} should be an indexed or scalar parameter")

    def create_electricity_demand(self, active_power: list):
        # Parameters
        LOGGER.info("Creating electricity demand parameters")
        p_edemand_dict = self.it2dict(active_power)
        self._set_or_add_model_parameter("p_edemand", p_edemand_dict, domain=pyo.Reals, time_index=self.model.time_index_p)


    def clear_ev_soc_and_arrival_constraints(self):
        components = (
            "con_soc_ev_arr",
            "con_soc_ev_dep_low",
            "con_soc_hor_ev",
            "con_soc_ev_update_ch"
        )
        for name in components:
            if self.model.find_component(name) is not None:
                self.model.del_component(name)


    def create_ev_charging_station(self, ev_params: EVParameters, time_step_nr : int):
        # change arrival/departure ptus based on current simulated time-step
        # e.g. we work in relative ptus from the current simulated ptu
        arrival_ptus = [ptu - time_step_nr for ptu in sorted(ev_params.arrival_ptus.keys())]  # first simulated time step is 1
        departure_ptus = [ptu - time_step_nr for ptu in sorted(ev_params.departure_ptus.keys())]
        departure_ptus_dict = {ptu - time_step_nr: val for ptu, val in ev_params.departure_ptus.items()}
        arrival_ptus_dict = {ptu - time_step_nr: val for ptu, val in ev_params.arrival_ptus.items()}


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
        self._set_or_add_model_parameter("ch_eff_ev", ev_params.efficiency, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("max_ch_rate_ev", ev_params.max_power_kw, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("min_ch_rate_ev", ev_params.min_power_kw, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("capacity_ev", ev_params.max_soc_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("min_soc_kwh", ev_params.min_soc_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("current_soc_kwh", ev_params.current_soc_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("min_dep_soc_kwh", ev_params.min_dep_soc_kwh, domain=pyo.NonNegativeReals)

        # Arrays
        # Create availability list
        number_of_ptus = len(self.model.time_index_soc)
        availability_ev = number_of_ptus * [0]
        for arrival_ptu, departure_ptu in zip(arrival_ptus, departure_ptus):
            for ptu in range(max(0, arrival_ptu), max(0, min(departure_ptu + 1, number_of_ptus)) ):
                availability_ev[ptu] = 1

        self._set_or_add_model_parameter("availability_ev", self.it2dict(availability_ev), domain=pyo.Binary, time_index=self.model.time_index_soc)

        # Variables
        if not self.init_ev:
            self.model.soc_ev = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                        initialize=0)
            self.model.p_ev = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.z_ch_ev = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval, initialize=0)

            if ev_params.implements_v2g:
                self.model.p_ev_use = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
                self.model.p_ev_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
    
                self.model.z_dis_ch_ev = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval, initialize=0)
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
                    model.soc_ev[t+1] >= model.min_soc_kwh * model.z_dis_ch_ev[t] * model.availability_ev[t]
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
                m.soc_ev[t] == m.current_soc_kwh
            )

            self.model.con_soc_ev_max = pyo.Constraint(
                self.model.time_index_soc, rule=lambda m, t:
                m.soc_ev[t] <= m.capacity_ev
            )

            self.init_ev = True
            self.init_ev_v2g = ev_params.implements_v2g

        self.clear_ev_soc_and_arrival_constraints()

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
                m.soc_ev[m.time_index_soc.last()] >= m.min_dep_soc_kwh * m.availability_ev[m.time_index_soc.last()]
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

    def create_pv(self, potential_active_power: list):

        # Parameters
        potential_p_pv_dict = self.it2dict(potential_active_power)
        LOGGER.debug(f"Potential PV dict: {potential_p_pv_dict}")
        self._set_or_add_model_parameter("p_pv_max", potential_p_pv_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        # Variables
        if not self.init_pv:
            self.model.p_pv_use = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals,
                                          initialize=0)
            self.model.p_pv_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals,
                                           initialize=0)

            # Constraints
            self.model.con_pv_limit = pyo.Constraint(
                self.model.time_index_p, rule=lambda m, t:
                m.p_pv_use[t] + m.p_pv_sell[t] <= m.p_pv_max[t]
            )
            self.init_pv = True

    def create_battery(self, battery: esdl.Battery):

        parameters = self.esdl_entity_parser.get_battery_parameters(battery)

        LOGGER.debug(f"Battery current soc: {parameters.current_soc_kwh}")
        LOGGER.debug(f"Battery max charge rate: {parameters.max_charge_rate_kw}")
        LOGGER.debug(f"Battery max discharge rate: {parameters.max_discharge_rate_kw}")
        LOGGER.debug(f"Battery charge eff: {parameters.charge_efficiency}")
        LOGGER.debug(f"Battery discharge eff: {parameters.discharge_efficiency}")
        LOGGER.debug(f"Battery max soc: {parameters.capacity_kwh}")

        # Parameters
        self._set_or_add_model_parameter("capacity", parameters.capacity_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("init_soc", parameters.current_soc_kwh, domain=pyo.NonNegativeReals)

        self._set_or_add_model_parameter("hor_soc", 0.5 * parameters.capacity_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("ch_eff", parameters.charge_efficiency, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("dis_ch_eff", parameters.discharge_efficiency, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("max_ch_rate", parameters.max_charge_rate_kw, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("max_dis_ch_rate", parameters.max_discharge_rate_kw, domain=pyo.NonNegativeReals)

        # Variables
        if not self.init_battery:
            self.model.p_ch = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.p_bat_use = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.p_bat_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.z_ch_batt = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval,
                                           initialize=0)
            self.model.soc = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                     initialize=0)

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
        self.init_battery = True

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
        self._set_or_add_model_parameter("T_air", air_temperature_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("T_soil", soil_temperature_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("I_sol", solar_irradiance_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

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
        self._set_or_add_model_parameter("Q_to_dhw", dhw_heat_profile_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        self._set_or_add_model_parameter("C_house", self.mat2dict(capacitance_matrix), domain=pyo.Reals, time_index=(self.model.house_matrix_index, self.model.house_matrix_index))
        self._set_or_add_model_parameter("K_house", self.mat2dict(conductance_matrix), domain=pyo.Reals, time_index=(self.model.house_matrix_index, self.model.house_matrix_index))
        self._set_or_add_model_parameter("K_house_amb", self.mat2dict(conductance_matrix_amb), domain=pyo.Reals, time_index=(self.model.house_matrix_index, self.model.house_matrix_index))
        self._set_or_add_model_parameter("window_area", building_params.A_glass, domain=pyo.NonNegativeReals)

        # Heat pump
        self._set_or_add_model_parameter("Q_nom", heat_pump_params.power_kw, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("min_rel_heat", 0.3, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("C_dhw", heat_pump_params.dhw_capacitance_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("C_buffer", heat_pump_params.buffer_capacitance_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_dhw_min", heat_pump_params.dhw_temp_min, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_dhw_max", heat_pump_params.dhw_temp_max, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_dhw_hor", heat_pump_params.dhw_temp_hor, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_min", heat_pump_params.buffer_temp_min, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_max", heat_pump_params.buffer_temp_max, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_hor", heat_pump_params.buffer_temp_hor, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_house_min", heat_pump_params.house_temp_min, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_house_max", heat_pump_params.house_temp_max, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_house_hor", heat_pump_params.house_temp_hor, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("Q_element", heat_pump_params.heat_element_kw, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("COP_element", heat_pump_params.cop_element, domain=pyo.NonNegativeReals)

        # Take simplified approach to cops
        cops_sh = [calculate_cop(heat_pump_params.buffer_temp_set, T_air) for T_air in air_temperature]
        cops_dhw = [calculate_cop(heat_pump_params.dhw_temp_set, T_air) for T_air in air_temperature]
        self._set_or_add_model_parameter("COP_sh", self.it2dict(cops_sh), domain=pyo.NonNegativeReals, time_index=self.model.time_index_soc)
        self._set_or_add_model_parameter("COP_dhw", self.it2dict(cops_dhw), domain=pyo.NonNegativeReals, time_index=self.model.time_index_soc)

        # initial values from input
        self._set_or_add_model_parameter("T_in_0", house_temperatures[0], domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_out_0", house_temperatures[1], domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_dhw_0", dhw_temperature, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_0", buffer_temperature, domain=pyo.NonNegativeReals)

        # Variables
        # Powers
        if not self.init_heat_pump:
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
            self.model.T_in = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                      initialize=self.model.T_in_0)
            self.model.T_out = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                       initialize=self.model.T_out_0)


            self.model.slack_temperature_dhw_buffer = pyo.Var(
                self.model.time_index_last, within=pyo.NonNegativeReals,
                initialize=0)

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
                m.T_in[t] >= m.T_house_min
            )
    
            self.model.con_dhw_temp_max = pyo.Constraint(
                self.model.time_index_soc, rule=lambda m, t:
                m.T_dhw[t] <= m.T_dhw_max
            )

            self.model.con_buffer_temp_max = pyo.Constraint(
                self.model.time_index_soc, rule=lambda m, t:
                m.T_buffer[t] <= m.T_buffer_max
            )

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

            self.init_heat_pump = True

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
        self._set_or_add_model_parameter("T_air", air_temperature_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("T_soil", soil_temperature_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("I_sol", solar_irradiance_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        # House
        # Create capacitance and conductance matrices
        building_params = self.esdl_entity_parser.get_building_parameters(hybrid_heat_pump.eContainer())
        hybrid_heat_pump_params = self.esdl_entity_parser.get_hybridheatpump_parameters(hybrid_heat_pump)

        # dhw_profile is in L/s, convert to power using the heat capacity of water and the temperature difference
        capacitance_matrix = np.diag(np.array([building_params.C_in_kwh, building_params.C_out_kwh]))
        dhw_heat_profile = self._get_hw_profile_corrected(dhw_profile, hybrid_heat_pump_params)
        dhw_heat_profile_dict = self.it2dict(dhw_heat_profile)

        # DHW
        self._set_or_add_model_parameter("Q_to_dhw_hhp", dhw_heat_profile_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        k_exch = 1.0 / building_params.R_exch
        k_floor = 1.0 / building_params.R_floor
        k_vent = 1.0 / building_params.R_vent
        k_cond = 1.0 / building_params.R_cond

        conductance_matrix = np.array([[k_vent + k_exch + k_floor, -k_exch], [-k_exch, k_cond + k_exch]])
        conductance_matrix_amb = np.array([[k_vent, k_floor], [k_cond, 0]])

        self._set_or_add_model_parameter("C_house", self.mat2dict(capacitance_matrix), domain=pyo.Reals, time_index=(self.model.house_matrix_index, self.model.house_matrix_index))
        self._set_or_add_model_parameter("K_house", self.mat2dict(conductance_matrix), domain=pyo.Reals, time_index=(self.model.house_matrix_index, self.model.house_matrix_index))
        self._set_or_add_model_parameter("K_house_amb", self.mat2dict(conductance_matrix_amb), domain=pyo.Reals, time_index=(self.model.house_matrix_index, self.model.house_matrix_index))
        self._set_or_add_model_parameter("window_area", building_params.A_glass, domain=pyo.NonNegativeReals)

        # Heat pump
        self._set_or_add_model_parameter("Q_nom", hybrid_heat_pump_params.heat_thermal_power_kw, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("min_rel_heat", 0.3, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("C_buffer", hybrid_heat_pump_params.buffer_capacitance_kwh, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_min", hybrid_heat_pump_params.buffer_temp_min, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_max", hybrid_heat_pump_params.buffer_temp_max, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_hor", hybrid_heat_pump_params.buffer_temp_hor, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_house_min", hybrid_heat_pump_params.house_temp_min, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_house_max", hybrid_heat_pump_params.house_temp_max, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_house_hor", hybrid_heat_pump_params.house_temp_hor, domain=pyo.NonNegativeReals)

        cops = [calculate_cop(hybrid_heat_pump_params.buffer_temp_set, T_air) for T_air in air_temperature]
        self._set_or_add_model_parameter("cop", self.it2dict(cops), domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        # initial values from input
        self._set_or_add_model_parameter("T_in_0", house_temperatures[0], domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_out_0", house_temperatures[1], domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("T_buffer_0", buffer_temperature, domain=pyo.NonNegativeReals)

        if not self.init_hybrid_heat_pump:
            # Variables
            # Powers
            self.model.Q_to_buffer = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.Q_to_house = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.p_hhp = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.v_gass_m3 = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
            self.model.z_on = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval,
                                      initialize=0)

            # Temperatures
            self.model.T_buffer = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                          initialize=0)
            self.model.T_in = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                      initialize=self.model.T_in_0)
            self.model.T_out = pyo.Var(self.model.time_index_soc, within=pyo.NonNegativeReals,
                                       initialize=self.model.T_out_0)
            # Temperature slack variables to ensure feasibility of the problem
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
                m.T_in[t] >= m.T_house_min
            )

            self.model.con_buffer_temp_max = pyo.Constraint(
                self.model.time_index_soc, rule=lambda m, t:
                m.T_buffer[t] <= m.T_buffer_max
            )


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
            self.init_heat_pump = True
            self.init_hybrid_heat_pump = True

    def create_energy_balance(self, asset_portfolio: dict):
        if not self.init_energy_balance:

            self.model.e_buy = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals,
                                       initialize=0)
            self.model.e_sell = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals,
                                        initialize=0)
            self.model.z_buy = pyo.Var(self.model.time_index_p, domain=lambda m, t: pyo.Binary if t in m.time_index_bin else pyo.UnitInterval,
                                       initialize=0)
    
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
                    e_buy += (m.p_ev[t] - m.p_ev_use[t]) * m.dt if self.init_ev_v2g else m.p_ev[t] * m.dt

                return m.e_buy[t] == e_buy

            self.model.con_energy_buy = pyo.Constraint(self.model.time_index_p, rule=con_energy_buy_f)

            def con_energy_sell_f(m, t):
                e_sell = 0.0
                if 'PVInstallation' in asset_portfolio:
                    e_sell += m.p_pv_sell[t] * m.dt
                if 'Battery' in asset_portfolio:
                    e_sell += m.p_bat_sell[t] * m.dt
                if 'EVChargingStation' in asset_portfolio and self.init_ev_v2g:
                    e_sell += m.p_ev_sell[t] * m.dt
                return m.e_sell[t] == e_sell

            self.model.con_energy_sell = pyo.Constraint(self.model.time_index_p, rule=con_energy_sell_f)
            self.init_energy_balance = True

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
                    return float(pyo.value(val))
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
            if self.init_heat_pump and not self.init_hybrid_heat_pump:
                    slack_costs = 1.0e3 * m.slack_temperature_dhw_buffer[ m.time_index_last.last()]
            else:
                slack_costs = 0.0
                
            costs = m.total_buy_costs - m.total_sell_rev + slack_costs + m.grid_costs + self.tax_rate * m.grid_costs

            return costs

        if self.model.find_component("objective_function") is not None:
            self.model.del_component("objective_function")

        self.model.objective_function = pyo.Objective(sense=pyo.minimize, expr=total_costs)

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
        sell_prices_ev = []
        sell_prices = []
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

        self._set_or_add_model_parameter("sell_prices", self.it2dict(sell_prices), domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("sell_prices_ev", self.it2dict(sell_prices_ev), domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        if not self.init_sell_rev:
            self.model.total_sell_rev = pyo.Var(within=pyo.Reals, initialize=0)
            self.model.sell_rev = pyo.Var(self.model.time_index_p, within=pyo.Reals, initialize=0)
            # Convert e_buy from J to kWh to match the price unit Eur/kWh
            if self.init_ev_v2g:
                self.model.e_sell_ev = pyo.Var(self.model.time_index_p, within=pyo.NonNegativeReals, initialize=0)
                self.model.con_e_ev_sell = pyo.Constraint(self.model.time_index_p, rule=lambda m, t: m.e_sell_ev[t] == m.p_ev_sell[t] * m.dt)
                self.model.sell_rev_def = pyo.Constraint(
                    self.model.time_index_p, rule=lambda m, t:
                    m.sell_rev[t] == m.sell_prices[t] * (m.e_sell[t] - m.e_sell_ev[t]) + m.sell_prices_ev[t] * m.e_sell_ev[t] + self.tax_rate * sell_prices_ev[t] * m.e_sell_ev[t]
                )
            else:
                self.model.sell_rev_def = pyo.Constraint(
                    self.model.time_index_p, rule=lambda m, t:
                    m.sell_rev[t] == m.sell_prices[t] * m.e_sell[t])
            self.model.total_sell_rev_def = pyo.Constraint(
                rule=lambda m: m.total_sell_rev == sum(m.sell_rev[t] for t in m.time_index_p))
            self.init_sell_rev = True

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
        # Determine costs from buying energy
        if energy_contract == 'dynamic_contract':
            buy_prices = [round(price + dynamic_flat_price, 4) for price in da_prices]
        else:
            buy_prices = len(self.model.time_index_p) * [static_price]

        self._set_or_add_model_parameter("buy_prices", self.it2dict(buy_prices), domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("gass_price", gass_price, domain=pyo.NonNegativeReals)

        if not self.init_buy_costs:
            self.model.total_buy_costs = pyo.Var(within=pyo.Reals, initialize=0)
            self.model.buy_costs = pyo.Var(self.model.time_index_p, within=pyo.Reals, initialize=0)
            if self.init_hybrid_heat_pump:
                self.model.buy_costs_def = pyo.Constraint(
                    self.model.time_index_p, rule=lambda m, t:
                    m.buy_costs[t] == m.v_gass_m3[t] * m.gass_price + m.buy_prices[t] * m.e_buy[t] + 
                        (self.tax_rate * buy_prices[t] * m.e_buy[t]))
            else:
                self.model.buy_costs_def = pyo.Constraint(
                                self.model.time_index_p, rule=lambda m, t:
                                m.buy_costs[t] == m.buy_prices[t] * m.e_buy[t] + 
                                (self.tax_rate * buy_prices[t] * m.e_buy[t]))

            self.model.total_buy_costs_def = pyo.Constraint(
                rule=lambda m: m.total_buy_costs == sum(m.buy_costs[t] for t in m.time_index_p))
            self.init_buy_costs = True


    def solve(self, mip_gap):
        
        start = time.time()
        if not self.solver.available(exception_flag=False):
            raise RuntimeError("Pyomo HiGHS solver is not available")

        self.solver.options["mip_rel_gap"] = mip_gap
        self.solver.options["mip_improving_solution_save"] = False
        self.solver.options["presolve"] = "on"
        self.solver.options["output_flag"] = False
        self.solver.options["log_to_console"] = False
        self.solver.options["parallel"] = "on"

        constraint_count = sum(
            1 for _ in self.model.component_data_objects(pyo.Constraint, active=True)
        )
        LOGGER.info(f"Loaded optimization model with {constraint_count} constraints")
        end = time.time()
        time_to_init = end - start
        start = time.time()
        results = self.solver.solve(self.model, load_solutions=False)
        end = time.time()
        time_to_solve = end - start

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
        self._clear_bw_costs()
        return time_to_solve, time_to_init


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


    def _clear_bw_costs(self):
        components = (
            "con_bw_low",
            "con_bw_high",
            "con_total_static_bw_costs",
            "static_bw_costs",
            "static_bw_price_low",
            "static_bw_price_high",
            "static_bw_power",
        )
        for name in components:
            if self.model.find_component(name) is not None:
                self.model.del_component(name)

    def _create_static_bw_tariff(self,
                                static_bw_price_low: float,
                                static_bw_price_high: float,
                                static_bw_powers_kw: dict,
                                time_index : pyo.Set):

        self._create_initial_grid_costs()
        self._set_or_add_model_parameter("static_bw_price_low", static_bw_price_low, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("static_bw_price_high", static_bw_price_high, domain=pyo.NonNegativeReals)
        self._set_or_add_model_parameter("static_bw_power", static_bw_powers_kw, domain=pyo.NonNegativeReals, time_index=time_index)
        self.model.static_bw_costs = pyo.Var(time_index, within=pyo.NonNegativeReals, initialize=0)

        self.model.con_bw_low = pyo.Constraint(
            time_index, rule=lambda m, t:
            # eur/kWh x kWh
            m.static_bw_price_low * (- (m.e_buy[t] + m.e_sell[t]) - m.static_bw_power[t] * m.dt) <= m.static_bw_costs[t])

        self.model.con_bw_high = pyo.Constraint(
            time_index, rule=lambda m, t:
            # eur/kWh x kWh
            m.static_bw_price_high * ((m.e_buy[t] + m.e_sell[t]) - m.static_bw_power[t] * m.dt) <= m.static_bw_costs[t])

        self.model.con_total_static_bw_costs = pyo.Constraint(
            rule=lambda m: m.total_static_bw_costs == sum(m.static_bw_costs[t] for t in time_index))


    def create_static_bw_tariff_full_horizon(self,
                                    static_bw_price_low: float,
                                    static_bw_price_high: float,
                                    static_bw_power: float):

        bw_powers = [static_bw_power for _ in self.model.time_index_p]
        self._create_static_bw_tariff(static_bw_price_low, static_bw_price_high, self.it2dict(bw_powers), self.model.time_index_p)

    def create_static_congestion_signal(self, static_bw_power_kw: list[float]):

        big_costs_constant = 5000
        static_bw_powers_dict = {i : val for i, val in enumerate(static_bw_power_kw) if val > 0.0}

        if self.model.find_component('index_con_signal') is not None:
            self.model.del_component('index_con_signal')

        self.model.index_con_signal = pyo.Set(initialize=static_bw_powers_dict.keys(), ordered=True)
        self._create_static_bw_tariff(big_costs_constant, big_costs_constant, static_bw_powers_dict, self.model.index_con_signal )


    def create_variable_tariff(self, variable_tariff: list, tariff_rate : float):
        self._create_initial_grid_costs()
        variable_tariff_dict = self.it2dict(variable_tariff)
        self._set_or_add_model_parameter("variable_tariff", variable_tariff_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)

        if not self.init_var_tariff:

            self.model.con_variable_tariff_costs = pyo.Constraint(
                rule=lambda m: m.variable_tariff_costs == sum(m.variable_tariff[t] * (m.e_buy[t] + m.e_sell[t]) * tariff_rate
                                               for t in m.time_index_p))
            self.init_var_tariff = True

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
        self._set_or_add_model_parameter("variable_peak_tariff", variable_peak_tariff_dict, domain=pyo.NonNegativeReals, time_index=self.model.time_index_p)
        self._set_or_add_model_parameter("peak_costs_old", peak_costs, domain=pyo.NonNegativeReals)

        if not self.init_var_peak_tariff:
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
            self.init_var_peak_tariff = True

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


