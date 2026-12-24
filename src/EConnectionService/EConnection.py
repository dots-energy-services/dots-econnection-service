# -*- coding: utf-8 -*-
from datetime import datetime, timedelta
from email.policy import default
import re
import highspy
import helics as h
from dots_infrastructure.EsdlProfileParsingClasses import ParsedDateTimeProfile, ParsedTimeSeriesProfile
from dots_infrastructure.DataClasses import EsdlId, HelicsCalculationInformation, PublicationDescription, SubscriptionDescription, TimeStepInformation
from dots_infrastructure.HelicsFederateHelpers import HelicsSimulationExecutor
from dots_infrastructure.Logger import LOGGER
from esdl import Battery, ElectricityDemand, ElectricityNetwork, HeatDemandTypeEnum, HeatPump, HeatingDemand, HybridHeatPump, OutPort, esdl, EnergySystem, WaterBuffer
from esdl.esdl_handler import EEnum

import json
import numpy as np
from typing import List
from EConnectionService.Constants import Constants
from EConnectionService.HelperMethods import calculate_cop
from EConnectionService.e_connection_dataclasses import EmsSchedule, NoEmsSchedule
from EConnectionService.esdl_entity_parameter_parser import EVParameters, EsdlEntityParameterParser, GeneralHeatpumpParameters, HeatPumpParameters
from EConnectionService.portfolio_optimization import PortfolioOptimizationProblem
from dots_infrastructure.CalculationServiceHelperFunctions import get_single_param_with_name
import math

class CalculationServiceEConnection(HelicsSimulationExecutor):

    def __init__(self):
        super().__init__()
        self.highspy_interface = highspy.Highs()

        subscriptions_values = [
            SubscriptionDescription(esdl_type="EnvironmentalProfiles",
                                    input_name="solar_irradiance",
                                    input_unit="Wm2",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="EnvironmentalProfiles",
                                    input_name="air_temperature",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="EnvironmentalProfiles",
                                    input_name="soil_temperature",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="ElectricityDemand",
                                    input_name="active_power",
                                    input_unit="W",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="ElectricityDemand",
                                    input_name="reactive_power",
                                    input_unit="VAr",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="PVInstallation",
                                    input_name="potential_active_power",
                                    input_unit="W",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="HeatPump",
                                    input_name="dhw_temperature",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.DOUBLE),
            SubscriptionDescription(esdl_type="HeatPump",
                                    input_name="buffer_temperature",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.DOUBLE),
            SubscriptionDescription(esdl_type="HeatPump",
                                    input_name="house_temperatures",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="HybridHeatPump",
                                    input_name="buffer_temperature",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.DOUBLE),
            SubscriptionDescription(esdl_type="HybridHeatPump",
                                    input_name="house_temperatures",
                                    input_unit="K",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="EnergyMarket",
                                    input_name="day_ahead_prices",
                                    input_unit="EURO/MWh",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="EnergySystem",
                                    input_name="redispatch_signal",
                                    input_unit="KW",
                                    input_type=h.HelicsDataType.VECTOR),
            SubscriptionDescription(esdl_type="EnergySystem",
                                    input_name="congestion_signal",
                                    input_unit="KW",
                                    input_type=h.HelicsDataType.VECTOR)
        ]

        publication_values = [
            PublicationDescription(global_flag=True, 
                                   esdl_type="EConnection", 
                                   output_name="aggregated_active_power",
                                   output_unit="W", 
                                   data_type=h.HelicsDataType.VECTOR),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="aggregated_reactive_power",
                                   output_unit="VAr",
                                   data_type=h.HelicsDataType.VECTOR),
            PublicationDescription(global_flag=True, 
                                   esdl_type="EConnection", 
                                   output_name="predicted_aggregated_active_power",
                                   output_unit="W", 
                                   data_type=h.HelicsDataType.VECTOR),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="predicted_aggregated_reactive_power",
                                   output_unit="VAr",
                                   data_type=h.HelicsDataType.VECTOR),
            PublicationDescription(global_flag=True, 
                                   esdl_type="EConnection", 
                                   output_name="prognosis_aggregated_active_power",
                                   output_unit="W", 
                                   data_type=h.HelicsDataType.JSON),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="prognosis_aggregated_reactive_power",
                                   output_unit="VAr",
                                   data_type=h.HelicsDataType.JSON),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="heat_power_to_tank_dhw",
                                   output_unit="W",
                                   data_type=h.HelicsDataType.DOUBLE),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="heat_power_to_buffer",
                                   output_unit="W",
                                   data_type=h.HelicsDataType.DOUBLE),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="heat_power_to_dhw",
                                   output_unit="W",
                                   data_type=h.HelicsDataType.DOUBLE),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="heat_power_to_house",
                                   output_unit="W",
                                   data_type=h.HelicsDataType.DOUBLE),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="heat_power_to_buffer_hhp",
                                   output_unit="W",
                                   data_type=h.HelicsDataType.DOUBLE),
            PublicationDescription(global_flag=True,
                                   esdl_type="EConnection",
                                   output_name="heat_power_to_house_hhp",
                                   output_unit="W",
                                   data_type=h.HelicsDataType.DOUBLE)
        ]

        e_connection_period_in_seconds = 900
        self.ems_time_step_seconds = e_connection_period_in_seconds

        calculation_information = HelicsCalculationInformation(
            time_period_in_seconds=e_connection_period_in_seconds,
            offset=0, 
            uninterruptible=False, 
            wait_for_current_time_update=False, 
            terminate_on_error=True, 
            calculation_name="calculate_dispatch",
            inputs=subscriptions_values, 
            outputs=publication_values, 
            calculation_function=self.calculate_dispatch
        )
        self.add_calculation(calculation_information)

    def init_calculation_service(self, energy_system: esdl.EnergySystem):
        LOGGER.info("init calculation service")

        # 1. Initialization
        # Containers for storing connection specific data
        self.esdl_objects: dict[EsdlId, esdl] = {}
        self.asset_portfolios: dict[EsdlId, List] = {}
        self.energy_contracts: dict[EsdlId, str] = {}
        self.got_ems: dict[EsdlId, bool] = {}
        self.static_prices: dict[EsdlId, float] = {}
        self.dynamic_flat_prices: dict[EsdlId, float] = {}
        self.esdl_entity_parser = EsdlEntityParameterParser()
        self.hw_heating_demand_profiles: dict[EsdlId, ParsedTimeSeriesProfile] = {}
        self.sh_heating_demand_profiles: dict[EsdlId, ParsedTimeSeriesProfile] = {}
        self.optimization_problems : dict[EsdlId, PortfolioOptimizationProblem] = {}
        self.no_ems_schedules : dict[EsdlId, NoEmsSchedule] = {}
        self.congestion_signals : dict[EsdlId, list[float]] = {}
        self.redispatch_signals : dict[EsdlId, list[float]] = {}

        # Fixed global data, the same for all econnections
        self.optimization_horizon = 48  # number of time steps
        self.round_decimals = 10
        self.amount_plan_time_steps = 4
        self.off_set_plan = 0

        # Set up econnection specific data
        for esdl_id in self.simulator_configuration.esdl_ids:
            for obj in energy_system.eAllContents():
                if hasattr(obj, "id") and obj.id == esdl_id:
                    self.esdl_objects[esdl_id] = obj
                    asset_portfolio = self.get_asset_portfolio_from_econnection(self.esdl_objects[esdl_id])
                    self.asset_portfolios[esdl_id] = asset_portfolio
                    self.set_got_ems(esdl_id)
                    self.set_energy_contract_data(esdl_id)

        self.set_tariff_data(energy_system)
        self.gass_price = self.get_gass_price(energy_system)

    def get_correct_scalar(self, param_key : str, scalars : dict):
        for key, value in scalars.items():
            if key in param_key:
                return value
        return 1

    def apply_scaling_to_input_params_calculate_dispatch(self, param_dict : dict):
        scalars = {
            "solar_irradiance" : 0.001,
            "active_power" : 0.001,
            "reactive_power" : 0.001,
            "potential_active_power" : 0.001
        }
        ret_val = {}
        for key, value in param_dict.items():
            if isinstance(value, list):
                ret_val[key] = [v * self.get_correct_scalar(key, scalars) for v in value]
            else:
                ret_val[key] = value * self.get_correct_scalar(key, scalars)
        return ret_val

    def get_gass_price(self, energy_system: esdl.EnergySystem, default = 1.0) -> float:
        for service in energy_system.services.service:
            if isinstance(service, esdl.EnergyMarket):
                if "gass price" in service.description.lower():
                    match = re.search(r"[-+]?(?:\d+\.\d+|\.\d+|\d+)", service.description)
                    if match:
                        value = float(match.group())
                        return value
        return default

    def get_asset_portfolio_from_econnection(self, econnection: esdl.EConnection) -> dict:
        """
        Get the esdl objects and their phases in the house of the econnection
        asset_portfolio = {'electricity_demand': {'esdl_object': ElectricityDemand, 'phases': [True, True, True]}, ...}
        The phases entry is always a list of length 3 with bools to indicate to which phase the asset is connected
        """
        asset_portfolio = dict()
        e_demand = None
        if not isinstance(econnection.eContainer(), esdl.Building):
            raise ValueError(f'Econnection {econnection.id} is not in a building')
        else:
            assets = ["ElectricityDemand", "PVInstallation", "Battery", "HeatPump", "HybridHeatPump", "EVChargingStation"]
            building = econnection.eContainer()
            e_demand_phases = [False, False, False]
            for asset in building.asset:
                asset_name = type(asset).__name__
                if asset_name in assets:
                    if asset_name in asset_portfolio:
                        raise ValueError(f'There was already a {asset_name} connected to Econnection {econnection.id}')
                    else:
                        asset_portfolio[asset_name] = {'esdl_object': asset, 'phases': self.get_phases_from_asset(asset)}
                        if asset_name == "HybridHeatPump":
                            self._store_heating_profile_in_cache(asset, HeatDemandTypeEnum.from_string('HOT_TAPWATER'), self.hw_heating_demand_profiles)
                if isinstance(asset, ElectricityNetwork):
                    for port in asset.port:
                        if isinstance(port, OutPort):
                            for out_asset in port.connectedTo:
                                if isinstance(out_asset.eContainer(), ElectricityDemand):
                                    e_demand = out_asset.eContainer()
                                    for i in range(1, 4):
                                        if f'ph{i}' in asset.name.lower():
                                            e_demand_phases[i - 1] = True

            for asset in building.asset:
                if isinstance(asset, WaterBuffer):
                    if "hw_buffer" in asset.name:
                        self._store_heating_profile_in_cache(asset, HeatDemandTypeEnum.from_string('HOT_TAPWATER'), self.hw_heating_demand_profiles)
                    if "sh_buffer" in asset.name:
                        self._store_heating_profile_in_cache(asset, HeatDemandTypeEnum.from_string('SPACE_HEATING'), self.sh_heating_demand_profiles)

        if e_demand is not None:
            asset_portfolio[type(e_demand).__name__] = {'esdl_object': e_demand, 'phases': e_demand_phases}

        return asset_portfolio

    def _store_heating_profile_in_cache(self, asset : HybridHeatPump | WaterBuffer, type : EEnum, cache : dict):
        demand = self.get_heating_demand_profile(asset, type)
        if demand is not None:
            dhw_profile = demand.port[1].profile[0]
            profile = ParsedTimeSeriesProfile(dhw_profile)
            if isinstance(asset, HybridHeatPump):
                self.hw_heating_demand_profiles[asset.id] = profile
            else:
                heat_pump = next(
                    connected_to.eContainer()
                    for port in asset.port
                    for connected_to in port.connectedTo
                    if isinstance(connected_to.eContainer(), esdl.HeatPump) or isinstance(connected_to.eContainer(), esdl.HybridHeatPump))
                cache[heat_pump.id] = profile


    @staticmethod
    def get_phases_from_asset(asset: esdl.EnergyAsset) -> list:
        """
        This function assumes that every asset is connected to 1 or more ElectricityNetwork objects
        Every ElectricityNetwork corresponds with 1 phase
        We assume that the last character of its name represents the phase (1, 2, or 3)
        """
        phases = [False, False, False]
        for port in asset.port:
            for connected_port in port.connectedTo:
                connected_asset = connected_port.eContainer()
                if isinstance(connected_asset, esdl.ElectricityNetwork):
                    phase_string = connected_asset.name[-1]
                    if not phase_string.isdigit():
                        raise ValueError(f'Electricity Grid name {connected_asset.name} does not end with an integer')
                    else:
                        phase = int(phase_string)
                        phases[phase - 1] = True
        assert phases != [False, False, False], 'Asset unconnected to Electricity Networks'

        return phases

    def get_ems_schedule(self, problem : PortfolioOptimizationProblem, esdl_id : EsdlId):
        portfolio = self.asset_portfolios[esdl_id]
        e_demand_schedule = [problem.get_model_parameter_value('p_edemand', i) * 1000 for i in range(self.optimization_horizon)]
        pv_schedule = [self.get_power_value_pv_at_index(problem, i) for i in range(self.optimization_horizon)]
        ev_schedule = [self.get_power_value_ev_at_index(problem, i) for i in range(self.optimization_horizon)]
        hp_schedule = [0.0 for _ in range(self.optimization_horizon)]
        if 'HeatPump' in portfolio:
            hp_schedule = [problem.get_value_from_component_at_time_index('p_hp', i) * 1000 for i in range(self.optimization_horizon)]
        if 'HybridHeatPump' in portfolio:
            hp_schedule = [problem.get_value_from_component_at_time_index('p_hhp', i) * 1000 for i in range(self.optimization_horizon)]

        battery_schedule = [self.get_power_value_battery_at_index_in_w(problem, i) for i in range(self.optimization_horizon)]
        return EmsSchedule(e_demand_schedule, pv_schedule, hp_schedule, ev_schedule, battery_schedule)


    def get_return_values_ems(self, esdl_id : EsdlId, simulation_time : datetime, problem : PortfolioOptimizationProblem, time_step_number : TimeStepInformation):
        index_to_get = (time_step_number.current_time_step_number - self.off_set_plan) % self.amount_plan_time_steps
        ret_val = self.store_and_get_current_state_variables_optimization_problem(problem, esdl_id, simulation_time, index_to_get)
        schedule = self.get_ems_schedule(problem, esdl_id)
        self.append_power_values(esdl_id, simulation_time, ret_val, schedule, index_to_get)
        if self.is_variable_peak_tariff:
            self.peak_costs[esdl_id] = problem.get_value_from_component_at_time_index('peak_costs', index_to_get)
        return ret_val

    def append_power_values(self, esdl_id : EsdlId, simulation_time : datetime, ret_val : dict, schedule : EmsSchedule, index_to_start : int):
        power_values_at_index = self.get_total_active_and_reactive_power_values_from_schedule(schedule, esdl_id, index_to_start)
        ret_val['aggregated_active_power'] = power_values_at_index['aggregated_active_power']
        ret_val['aggregated_reactive_power'] = power_values_at_index['aggregated_reactive_power']
        power_values_at_index = self.get_total_active_and_reactive_power_values_from_schedule(schedule, esdl_id, index_to_start + 1)
        ret_val['predicted_aggregated_active_power'] = power_values_at_index['aggregated_reactive_power']
        ret_val['predicted_aggregated_reactive_power'] = power_values_at_index['aggregated_reactive_power']
        prognosis_aggregated_active_power = []
        prognosis_aggregated_reactive_power = []
        if self._is_prognosis_time(simulation_time):
            prognosis_aggregated_active_power = [ret_val['aggregated_active_power'], ret_val['predicted_aggregated_active_power']]
            prognosis_aggregated_reactive_power = [ret_val['aggregated_reactive_power'], ret_val['predicted_aggregated_reactive_power']]
            for i in range(2, self.optimization_horizon):
                power_values_at_index = self.get_total_active_and_reactive_power_values_from_schedule(schedule, esdl_id, i)
                prognosis_aggregated_active_power.append(power_values_at_index['aggregated_reactive_power'])
                prognosis_aggregated_reactive_power.append(power_values_at_index['aggregated_reactive_power'])
        else:
            prognosis_aggregated_active_power = []
            prognosis_aggregated_reactive_power = []

        ret_val['prognosis_aggregated_active_power'] = json.dumps(prognosis_aggregated_active_power)
        ret_val['prognosis_aggregated_reactive_power'] = json.dumps(prognosis_aggregated_reactive_power)

    def _is_prognosis_time(self, simulation_time : datetime):
        return (simulation_time.hour == 0 or simulation_time.hour == 12) and simulation_time.minute == 0

    def calculate_dispatch(self,
                           param_dict: dict,
                           simulation_time: datetime,
                           time_step_number: TimeStepInformation,
                           esdl_id: EsdlId,
                           energy_system: EnergySystem):
        """
        This function calculates the dispatch of all assets in the portfolio of the Econnection. It does so by taking
        the following steps:
        - Create a portfolio optimization problem (single phase)
        - Solves the model for the dispatch of the assets
        - read the return values from the model
        - compute the (3 phase unbalanced) dispatch
        """
        LOGGER.debug(f"Params: {param_dict}")
        scaled_param_dict = self.apply_scaling_to_input_params_calculate_dispatch(param_dict)
        redispatch_signal = get_single_param_with_name(param_dict, 'redispatch_signal', [])
        congestion_signal = get_single_param_with_name(param_dict, 'congestion_signal', [])
        if len(congestion_signal) > 0:
            self.congestion_signals[esdl_id] = congestion_signal
        if len(redispatch_signal) > 0:
            self.redispatch_signals[esdl_id] = redispatch_signal

        # START user calc

        # Create problem if there is an EMS
        # If not: set load to the baseload and set all dispatch to 0
        if len(redispatch_signal) > 0 or self._is_prognosis_time(simulation_time) or esdl_id not in self.optimization_problems:
            self.off_set_plan = time_step_number.current_time_step_number % self.amount_plan_time_steps

        if self.got_ems[esdl_id] and time_step_number.current_time_step_number % self.amount_plan_time_steps == self.off_set_plan:
            problem = self.create_portfolio_optimization_problem(scaled_param_dict, time_step_number, esdl_id, redispatch_signal, simulation_time)

            # Solve problem
            time_to_solve, time_to_init = problem.solve(mip_gap=0.01)
            LOGGER.info(f"Time to solve: {time_to_solve} seconds")
            self.influx_connector.set_time_step_data_point(esdl_id, "optimization_solve_time", simulation_time, time_to_solve)
            self.influx_connector.set_time_step_data_point(esdl_id, "optimization_init_time", simulation_time, time_to_init)
            LOGGER.info("Optimization problem solved")


        if self.got_ems[esdl_id]:
            ret_val = self.get_return_values_ems(esdl_id, simulation_time, self.optimization_problems[esdl_id], time_step_number)
        else: 
            ret_val = self.get_return_values_no_ems(param_dict, esdl_id, simulation_time, time_step_number)
        # Store results
        self.store_power_values(ret_val, simulation_time, esdl_id)

        return ret_val

    def create_portfolio_optimization_problem(self,
                                              param_dict: dict,
                                              time_step_number: TimeStepInformation,
                                              esdl_id: EsdlId,
                                              redispatch_signal_kw : float,
                                              simulation_time : datetime):
        """
        Builds the optimization problem in the following steps:
        - Add index sets
        - Add assets based on the assets in the asset portfolio constructed in the setup
        - Create the energy balance in the house
        - Create the incentives for the house
            * costs from buying electricity
            * revenues from selling electricity
            * costs from grid tariffs, of which 3 are implemented
        """

        time_step_nr = time_step_number.current_time_step_number
        asset_portfolio = self.asset_portfolios[esdl_id]
        time_params = {'n_steps': self.optimization_horizon,
                       'dt': self.ems_time_step_seconds,
                       'time_step_nr': time_step_nr}

        if esdl_id not in self.optimization_problems:
            problem = PortfolioOptimizationProblem(self.esdl_entity_parser, self.optimization_horizon, time_params)
            self.optimization_problems[esdl_id] = problem

        # init problem
        problem = self.optimization_problems[esdl_id]

        # Add asset specific components
        if 'ElectricityDemand' in asset_portfolio:
            active_power = get_single_param_with_name(param_dict, "active_power")
            active_power = [round(p, self.round_decimals) for p in active_power]
            problem.create_electricity_demand(active_power)
        if 'PVInstallation' in asset_portfolio:
            potential_active_power = get_single_param_with_name(param_dict, "potential_active_power")
            potential_active_power = [round(p, self.round_decimals) for p in potential_active_power]
            problem.create_pv(potential_active_power)
        if 'Battery' in asset_portfolio:
            battery = asset_portfolio['Battery']['esdl_object']
            problem.create_battery(battery)
        if ('HeatPump' in asset_portfolio) or ('HybridHeatPump' in asset_portfolio):
            # Weather inputs
            air_temperature = get_single_param_with_name(param_dict, "air_temperature")
            air_temperature = [round(temp, self.round_decimals) for temp in air_temperature]

            soil_temperature = get_single_param_with_name(param_dict, "soil_temperature")
            soil_temperature = [round(temp, self.round_decimals) for temp in soil_temperature]

            solar_irradiance = get_single_param_with_name(param_dict, "solar_irradiance")
            solar_irradiance = [round(temp, self.round_decimals) for temp in solar_irradiance]

            # Inputs common to HeatPump and HybridHeatPump
            buffer_temperature = get_single_param_with_name(param_dict, "buffer_temperature")
            buffer_temperature = round(buffer_temperature, self.round_decimals)

            house_temperatures = get_single_param_with_name(param_dict, "house_temperatures")
            house_temperatures = [round(temp, self.round_decimals) for temp in house_temperatures]

            if 'HeatPump' in asset_portfolio:
                heat_pump = asset_portfolio['HeatPump']['esdl_object']
                # Heat pump specific inputs, related to domestic hot water (DHW)
                dhw_temperature = get_single_param_with_name(param_dict, "dhw_temperature")
                dhw_temperature = round(dhw_temperature, self.round_decimals)

                dhw_profile_slice = self._get_hot_water_demand_slice(simulation_time, heat_pump, esdl_id)

                problem.create_heat_pump(heat_pump,
                                         dhw_temperature,
                                         buffer_temperature,
                                         house_temperatures,
                                         air_temperature,
                                         soil_temperature,
                                         solar_irradiance,
                                         dhw_profile_slice)

            else:
                hybrid_heat_pump = asset_portfolio['HybridHeatPump']['esdl_object']
                dhw_profile_slice = self._get_hot_water_demand_slice(simulation_time, hybrid_heat_pump, esdl_id)
                problem.create_hybrid_heat_pump(hybrid_heat_pump,
                                                buffer_temperature,
                                                house_temperatures,
                                                air_temperature,
                                                soil_temperature,
                                                solar_irradiance,
                                                dhw_profile_slice)

        if 'EVChargingStation' in asset_portfolio:
            ev_charging_station = asset_portfolio['EVChargingStation']['esdl_object']
            ev_params = self.esdl_entity_parser.get_ev_parameters(ev_charging_station, self.simulator_configuration.start_time, self.simulator_configuration.simulation_duration_in_seconds, self.ems_time_step_seconds, time_step_number)
            problem.create_ev_charging_station(ev_params, time_step_number.current_time_step_number)

        # Create energy balance constraints, grid tariff constraints and the objective function
        da_slice = get_single_param_with_name(param_dict, 'day_ahead_prices')
        da_slice_rounded = [round(val, 2) for val in da_slice]
        da_slice_eur_mwh_buy = self.add_price_increase_to_equal_prices(da_slice_rounded)
        da_slice_eur_kwh_sell = [0.001 * price for price in da_slice_rounded]
        da_slice_eur_kwh_buy = [0.001 * price for price in da_slice_eur_mwh_buy]

        problem.create_energy_balance(asset_portfolio)
        problem.create_buy_costs(self.energy_contracts[esdl_id],
                                 self.dynamic_flat_prices.get(esdl_id),  # possibly None
                                 self.static_prices.get(esdl_id), 
                                 self.gass_price,
                                 da_slice_eur_kwh_buy)

        problem.create_sell_revenues(self.energy_contracts[esdl_id],
                                     self.dynamic_flat_prices.get(esdl_id),  # possibly None
                                     self.static_prices.get(esdl_id),  # possibly None
                                     da_slice_eur_kwh_sell,
                                     self.is_feed_in_tariff,
                                     self.feed_in_price)  # possibly None

        # Add constrains and terms to objective function, depending on the presence of the grid tariffs
        if self.is_static_bw_tariff:
            problem.create_static_bw_tariff_full_horizon(self.static_bw_price_low,
                                            self.static_bw_price_high,
                                            self.static_bw_powers[esdl_id])

        congestion_signal = self.congestion_signals.get(esdl_id, [])
        redispatch_signal = self.redispatch_signals.get(esdl_id, [])
        congestion_signal_to_set = self.create_combined_congestion_signal(congestion_signal, redispatch_signal)

        if len(congestion_signal_to_set) > 0 and self.congestion_management_active:
            LOGGER.debug(f"setting congestion signal: {congestion_signal_to_set} kW")
            problem.create_static_congestion_signal(congestion_signal_to_set)
            congestion_signal_to_write = 0.0
            redispatch_signal_to_write = 0.0
            if len(congestion_signal) > 0:
                congestion_signal_to_write = congestion_signal.pop(0)
            if len(redispatch_signal) > 0:
                redispatch_signal_to_write = redispatch_signal.pop(0)
            self.influx_connector.set_time_step_data_point(esdl_id, "congestion_signal", simulation_time, congestion_signal_to_write)
            self.influx_connector.set_time_step_data_point(esdl_id, "redispatch_signal", simulation_time, redispatch_signal_to_write)
        if self.is_variable_tariff:
            variable_peak_tariff_vals = self.get_variable_tariffs_in_quarterly_values(simulation_time, simulation_time + timedelta(seconds=self.optimization_horizon * self.ems_time_step_seconds), self.ems_time_step_seconds)
            problem.create_variable_tariff(variable_peak_tariff_vals, self.variable_tariff_rate)
        if self.is_variable_peak_tariff:
            problem.create_variable_peak_tariff(self.variable_peak_tariff[time_step_nr - 1:time_step_nr - 1 + self.optimization_horizon],
                                                self.peak_costs[esdl_id])

        problem.create_objective_function()

        return problem

    def create_combined_congestion_signal(self, congestion_signal : list[float], redispatch_signal : list[float]) -> list[float]:
        congestion_signal_to_set = []
        for con, re in zip(congestion_signal, redispatch_signal):
            if con > 0 and re > 0:
                congestion_signal_to_set.append(min(con, re))
            else:
                congestion_signal_to_set.append(max(con, re))

        if len(congestion_signal) > len(redispatch_signal):
            congestion_signal_to_set = congestion_signal_to_set + congestion_signal[len(congestion_signal_to_set):]
        if len(congestion_signal) <= len(redispatch_signal):
            congestion_signal_to_set = congestion_signal_to_set + redispatch_signal[len(congestion_signal_to_set):]
        return congestion_signal_to_set

    def add_price_increase_to_equal_prices(self, da_slice_eur_mwh : list[float]):
        i = 0
        while i < len(da_slice_eur_mwh) - 1:
            if da_slice_eur_mwh[i] == da_slice_eur_mwh[i + 1]:
                j = i + 1
                while j < len(da_slice_eur_mwh) and da_slice_eur_mwh[i] == da_slice_eur_mwh[j]:
                    j += 1
                for mul, j_p in enumerate(range(i+1, j)):
                    da_slice_eur_mwh[j_p] = da_slice_eur_mwh[j_p] + 0.1 * (mul + 1)
                i = j
            else:
                i += 1
        return da_slice_eur_mwh

    def _get_hot_water_demand_slice(self, simulation_time, heat_pump : HybridHeatPump | HeatPump, esdl_id : EsdlId):
        profile = self.hw_heating_demand_profiles.get(heat_pump.id, None)
        if profile is None:
            raise ValueError(f'No hot water demand profile found for HeatPump {heat_pump.id}')
        from_date = simulation_time
        to_date = simulation_time + timedelta(seconds=self.ems_time_step_seconds * self.optimization_horizon)
        dhw_profile_slice = profile.get_data_in_timeseries_format(from_date, to_date, self.ems_time_step_seconds)
        self.influx_connector.set_time_step_data_point(esdl_id, "dhw_demand", simulation_time, dhw_profile_slice[0])

        return dhw_profile_slice

    def get_heating_demand_profile(self, heat_pump : HybridHeatPump | WaterBuffer, heating_type : EEnum) -> HeatingDemand:
        connected_ports = [port for port in heat_pump.port if len(port.connectedTo) > 0]
        for connected_port in connected_ports:
            for entity in connected_port.connectedTo:
                if isinstance(entity.eContainer(), HeatingDemand) and entity.eContainer().type == heating_type:
                    return entity.eContainer()


    def store_and_get_current_state_variables_no_ems(self, param_dict : dict, esdl_id: EsdlId, simulation_time : datetime, schedule : NoEmsSchedule):

        ret_val = {'heat_power_to_tank_dhw': 0.0, 'heat_power_to_buffer': 0.0,
                   'heat_power_to_dhw': 0.0, 'heat_power_to_house': 0.0, 'heat_power_to_buffer_hhp': 0.0,
                   'heat_power_to_house_hhp': 0.0}
        asset_portfolio = self.asset_portfolios[esdl_id]
        index_to_store = schedule.index_to_pick

        if 'ElectricityDemand' in asset_portfolio:
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_baseload', simulation_time, schedule.e_demand_schedule[index_to_store])

        if 'PVInstallation' in asset_portfolio:
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_pv', simulation_time, schedule.pv_schedule[index_to_store])

        if ('HeatPump' in asset_portfolio or 'HybridHeatPump' in asset_portfolio):
            asset_name = 'HeatPump' if 'HeatPump' in asset_portfolio else 'HybridHeatPump'
            esdl_object : HeatPump | HybridHeatPump = asset_portfolio[asset_name]['esdl_object']

            heat_pump_params = self.esdl_entity_parser.get_heatpump_parameters(esdl_object) if asset_name == 'HeatPump' else self.esdl_entity_parser.get_hybridheatpump_parameters(esdl_object)

            profile_sh = self.sh_heating_demand_profiles[esdl_object.id]
            profile_hw = self.hw_heating_demand_profiles[esdl_object.id]
            current_sh_demand_kw = profile_sh.get_data(simulation_time, simulation_time + timedelta(seconds=self.ems_time_step_seconds))
            current_hw_demand_l_per_s = profile_hw.get_data(simulation_time, simulation_time + timedelta(seconds=self.ems_time_step_seconds))

            p_hp = schedule.hp_schedule[index_to_store]

            if isinstance(esdl_object, HeatPump):
                ret_val['heat_power_to_house'] = current_sh_demand_kw[0] * 1000
                ret_val['heat_power_to_buffer'] = current_sh_demand_kw[0] * 1000
                current_hw_demand = self._dhw_demand_kw(current_hw_demand_l_per_s[0], heat_pump_params)
                ret_val['heat_power_to_tank_dhw'] = current_hw_demand * 1000
                ret_val['heat_power_to_dhw'] = current_hw_demand * 1000
                self.influx_connector.set_time_step_data_point(esdl_id, 'heat_power_to_dhw', simulation_time, ret_val["heat_power_to_dhw"])
                self.influx_connector.set_time_step_data_point(esdl_id, 'heat_power_to_house', simulation_time, ret_val["heat_power_to_house"])
                self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_hp', simulation_time, p_hp)
            elif isinstance(esdl_object, HybridHeatPump):
                ret_val['heat_power_to_buffer_hhp'] = current_sh_demand_kw[0] * 1000
                ret_val['heat_power_to_house_hhp'] = current_sh_demand_kw[0] * 1000
                self.influx_connector.set_time_step_data_point(esdl_id, 'heat_power_to_house_hhp', simulation_time, ret_val["heat_power_to_house_hhp"])
                self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_hhp', simulation_time, p_hp)

        if 'EVChargingStation' in asset_portfolio:
            ev_charging_station = asset_portfolio['EVChargingStation']['esdl_object']

            self.influx_connector.set_time_step_data_point(esdl_id, 'soc_ev', simulation_time, schedule.soc_ev_schedule[index_to_store + 1])
            self.esdl_entity_parser.set_soc_ev(ev_charging_station, schedule.soc_ev_schedule[index_to_store + 1])
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_ev', simulation_time, schedule.ev_schedule[index_to_store])

        if 'Battery' in asset_portfolio:
            battery = asset_portfolio['Battery']['esdl_object']
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_battery', simulation_time, schedule.batt_schedule[index_to_store])
            self.influx_connector.set_time_step_data_point(esdl_id, 'soc_bat', simulation_time, schedule.batt_soc_schedule[index_to_store + 1])
            self.esdl_entity_parser.set_battery_soc(battery, schedule.batt_soc_schedule[index_to_store + 1])

        return ret_val

    def get_return_values_no_ems(self, param_dict: dict, esdl_id: str, current_time : datetime, time_step_number : TimeStepInformation):
        schedule = self.no_ems_schedules.get(esdl_id, None)
        if ((current_time.hour == 0 or current_time.hour == 12) and current_time.minute == 0) or schedule is None or schedule.index_to_pick == self.optimization_horizon - 1:
            schedule = self.get_schedule_no_ems(param_dict, esdl_id, current_time, time_step_number, self.optimization_horizon)
            self.no_ems_schedules[esdl_id] = schedule

        ret_val = self.store_and_get_current_state_variables_no_ems(param_dict, esdl_id, current_time, schedule)
        self.append_power_values(esdl_id, current_time, ret_val, schedule, schedule.index_to_pick)

        schedule.index_to_pick += 1
        return ret_val

    def get_schedule_no_ems(self, param_dict: dict, esdl_id: str, current_time : datetime, time_step_number : TimeStepInformation, schedule_length : int):

        asset_portfolio = self.asset_portfolios[esdl_id]
        e_demand_schedule = np.zeros(self.optimization_horizon)
        pv_schedule = np.zeros(self.optimization_horizon)
        ev_schedule = np.zeros(self.optimization_horizon)
        hp_schedule = np.zeros(self.optimization_horizon)
        battery_schedule = [0.0 for _ in range(self.optimization_horizon)]
        battery_soc_schedule = [0.0 for _ in range(self.optimization_horizon)]
        soc_ev_schedule = [0.0 for _ in range(self.optimization_horizon)]
        if 'ElectricityDemand' in asset_portfolio:
            active_power = get_single_param_with_name(param_dict, "active_power")
            e_demand_schedule = np.array([round(val, self.round_decimals) for val in active_power])

        if 'PVInstallation' in asset_portfolio:
            potential_active_power = get_single_param_with_name(param_dict, "potential_active_power")
            potential_active_power_rounded = [-round(val, self.round_decimals) for val in potential_active_power]
            pv_schedule = np.array(potential_active_power_rounded)

        if ('HeatPump' in asset_portfolio or 'HybridHeatPump' in asset_portfolio):
            asset_name = 'HeatPump' if 'HeatPump' in asset_portfolio else 'HybridHeatPump'
            esdl_object : HeatPump | HybridHeatPump = asset_portfolio[asset_name]['esdl_object']
    
            heat_pump_params = self.esdl_entity_parser.get_heatpump_parameters(esdl_object) if asset_name == 'HeatPump' else self.esdl_entity_parser.get_hybridheatpump_parameters(esdl_object)
    
            profile_sh = self.sh_heating_demand_profiles[esdl_object.id]
            profile_hw = self.hw_heating_demand_profiles[esdl_object.id]
            air_temperature = get_single_param_with_name(param_dict, "air_temperature")
            current_sh_demand_kw = profile_sh.get_data(current_time, current_time + timedelta(seconds=(self.optimization_horizon * self.ems_time_step_seconds)))
            current_hw_demand_l_per_s = profile_hw.get_data(current_time, current_time + timedelta(seconds=self.optimization_horizon * self.ems_time_step_seconds))

            p_hp_kw = self._calculate_p_hp_kw(esdl_object, heat_pump_params, air_temperature, current_sh_demand_kw, current_hw_demand_l_per_s)
            hp_schedule = 1000 * np.array(p_hp_kw)

        if 'EVChargingStation' in asset_portfolio:
            ev_charging_station = asset_portfolio['EVChargingStation']['esdl_object']
            ev_params = self.esdl_entity_parser.get_ev_parameters(ev_charging_station, self.simulator_configuration.start_time, self.simulator_configuration.simulation_duration_in_seconds, self.ems_time_step_seconds, time_step_number)
            p_ev_pred, soc_ev_schedule = self._determine_ev_schedule(time_step_number, ev_params, self.optimization_horizon )

            ev_schedule = 1000 * np.array(p_ev_pred)

        if 'Battery' in asset_portfolio:
            schedule_matrix = np.array([e_demand_schedule, pv_schedule, hp_schedule, ev_schedule])
            battery = asset_portfolio['Battery']['esdl_object']
            totals = [total.item() for total in np.sum(schedule_matrix, axis=0)]
            battery_schedule, battery_soc_schedule = self._calculate_p_bat_schedule(totals, battery) 

        ev_schedule = [val.item() for val in ev_schedule]
        hp_schedule = [val.item() for val in hp_schedule]
        pv_schedule = [val.item() for val in pv_schedule]
        e_demand_schedule = [val.item() for val in e_demand_schedule]
        return NoEmsSchedule(e_demand_schedule, pv_schedule, hp_schedule, ev_schedule, battery_schedule, soc_ev_schedule, battery_soc_schedule )

    def _calculate_p_hp_kw(self, esdl_object : HeatPump | HybridHeatPump, heat_pump_params : GeneralHeatpumpParameters, air_temperature : list[float], 
                           current_sh_demand_kw : list[float], current_hw_demand_l_per_s : list[float]) -> list[float]:
        ret_val = []
        for i in range(min(len(air_temperature), len(current_sh_demand_kw), len(current_sh_demand_kw))):
            p_hp_kw = self._calculate_p_sh_hp(air_temperature[i], heat_pump_params.buffer_temp_set, current_sh_demand_kw[i])
            if isinstance(esdl_object, HeatPump):
                p_hp_kw += self._calculate_p_hp_hw_kw(air_temperature[i], esdl_object, current_hw_demand_l_per_s[i])
            ret_val.append(p_hp_kw)
        return ret_val

    def _determine_ev_schedule(self, time_step_number: TimeStepInformation, ev_params : EVParameters, n_steps : int) -> tuple[list[float], list[float]]:
        p_ev_pred = []
        soc_pred = [ev_params.current_soc_kwh]
        fraction_of_hour_to_simulate = self.ems_time_step_seconds / 3600
        min_to_charge_kwh = ev_params.min_power_kw * ev_params.efficiency * fraction_of_hour_to_simulate 
        max_to_charge_kwh = ev_params.max_power_kw * ev_params.efficiency * fraction_of_hour_to_simulate 
        current_soc_kwh = ev_params.current_soc_kwh
        max_i = n_steps
        for i in range(max_i):
            ev_present = any(arr_ptu <= time_step_number.current_time_step_number + i <= dep_ptu for arr_ptu, dep_ptu in zip(ev_params.arrival_ptus.keys(), ev_params.departure_ptus.keys()))
            arr_ptu = time_step_number.current_time_step_number + i 
            current_soc_kwh = ev_params.arrival_ptus.get(arr_ptu) if arr_ptu in ev_params.arrival_ptus else current_soc_kwh
            if ev_present and current_soc_kwh <= ev_params.min_dep_soc_kwh:
                p_ev_kw = 0
                left_to_charge_kwh = ev_params.min_dep_soc_kwh - current_soc_kwh
                if min_to_charge_kwh <= left_to_charge_kwh <= max_to_charge_kwh:
                    p_ev_kw = left_to_charge_kwh / (ev_params.efficiency * fraction_of_hour_to_simulate )
                elif 0 < left_to_charge_kwh <= min_to_charge_kwh:
                    p_ev_kw = ev_params.min_power_kw
                elif left_to_charge_kwh >= max_to_charge_kwh:
                    p_ev_kw = ev_params.max_power_kw
                current_soc_kwh = current_soc_kwh + p_ev_kw * fraction_of_hour_to_simulate * ev_params.efficiency
                p_ev_pred.append(float(p_ev_kw))
                soc_pred.append(float(current_soc_kwh))
            elif ev_present and current_soc_kwh >= ev_params.min_dep_soc_kwh:
                p_ev_pred.append(float(0.0))
                soc_pred.append(float(current_soc_kwh))
            elif not ev_present:
                soc_to_append = ev_params.arrival_ptus.get(time_step_number.current_time_step_number + i + 1) if time_step_number.current_time_step_number + i + 1 in ev_params.arrival_ptus else 0.0
                p_ev_pred.append(float(0.0))
                soc_pred.append(float(soc_to_append))
                current_soc_kwh = 0.0
        return (p_ev_pred, soc_pred)

    def _calculate_p_bat_schedule(self, total_active_powers : list[float], battery : Battery) -> tuple[list[float], list[float]]:
        battery_params = self.esdl_entity_parser.get_battery_parameters(battery)
        franction_of_hour = self.ems_time_step_seconds/3600
        max_amount_to_charge_kwh = franction_of_hour * battery_params.charge_efficiency * battery_params.max_charge_rate_kw
        max_amount_to_discharge_kwh = franction_of_hour * battery_params.discharge_efficiency * battery_params.max_discharge_rate_kw
        current_soc = battery_params.current_soc_kwh
        p_bat_vals = []
        soc_bat = [current_soc]
        for total_active_power_w in total_active_powers:
            current_max_amount_to_charge_kwh = max_amount_to_charge_kwh
            current_max_amount_to_discharge_kwh = max_amount_to_discharge_kwh
            if current_soc + max_amount_to_charge_kwh > battery_params.capacity_kwh:
                current_max_amount_to_charge_kwh = battery_params.capacity_kwh - current_soc
            if current_soc - max_amount_to_discharge_kwh < 0:
                current_max_amount_to_discharge_kwh = current_soc

            max_amount_to_charge_w = (current_max_amount_to_charge_kwh / (franction_of_hour *  battery_params.charge_efficiency)) * 1000
            max_amount_to_discharge_w = (current_max_amount_to_discharge_kwh / (franction_of_hour *  battery_params.discharge_efficiency)) * 1000
            if total_active_power_w > 0:
                p_bat = -min(max_amount_to_discharge_w, total_active_power_w)
                current_soc += (p_bat * franction_of_hour * battery_params.charge_efficiency) / 1000
            if total_active_power_w < 0:
                p_bat = min(abs(total_active_power_w), max_amount_to_charge_w)
                current_soc += (p_bat * franction_of_hour * battery_params.discharge_efficiency) / 1000
            if total_active_power_w == 0:
                p_bat = 0.0

            p_bat_vals.append(float(p_bat))
            soc_bat.append(float(current_soc))

        return p_bat_vals, soc_bat

    def _calculate_p_sh_hp(self, air_temperature : float, buffer_temp_set : float, current_sh_demand_kw : float) -> float:
        cop_sh = calculate_cop(buffer_temp_set, air_temperature)
        p_sh = current_sh_demand_kw / cop_sh 
        return p_sh

    def _calculate_p_hp_hw_kw(self, air_temperature : float, esdl_object : HeatPump, current_hw_demand_l_per_s : float) -> float:
        heat_pump_params = self.esdl_entity_parser.get_heatpump_parameters(esdl_object)
        cop_dhw = calculate_cop(heat_pump_params.dhw_temp_set, air_temperature)
        dhw_demand_kws = self._dhw_demand_kw(current_hw_demand_l_per_s, heat_pump_params)
        p_hw = dhw_demand_kws / cop_dhw
        return p_hw

    def _dhw_demand_kw(self, current_hw_demand_l_per_s : float, heat_pump_params : HeatPumpParameters) -> float:
        heat_capacity_water = Constants.HEAT_CAPACITY_WATER
        dhw_demand_kws = current_hw_demand_l_per_s * heat_capacity_water * (heat_pump_params.dhw_temp_set - heat_pump_params.dhw_temp_tap)
        return dhw_demand_kws

    def store_and_get_current_state_variables_optimization_problem(self, problem: PortfolioOptimizationProblem, esdl_id: EsdlId, simulation_time : datetime, index_to_get : int):

        ret_val = { 'heat_power_to_tank_dhw': 0.0, 'heat_power_to_buffer': 0.0,
                   'heat_power_to_dhw': 0.0, 'heat_power_to_house': 0.0, 'heat_power_to_buffer_hhp': 0.0,
                   'heat_power_to_house_hhp': 0.0}
        asset_portfolio = self.asset_portfolios[esdl_id]

        index_to_get_prog = index_to_get + 1

        if 'ElectricityDemand' in asset_portfolio:
            p_edemand_w = problem.get_model_parameter_value('p_edemand', index_to_get) * 1000
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_baseload', simulation_time, p_edemand_w)

        if 'PVInstallation' in asset_portfolio:
            p_pv = self.get_power_value_pv_at_index(problem, index_to_get)
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_pv', simulation_time, p_pv)

        if 'Battery' in asset_portfolio:
            battery = asset_portfolio['Battery']['esdl_object']
            p_battery_w = self.get_power_value_battery_at_index_in_w(problem, index_to_get)
            soc_bat = problem.get_value_from_component_at_time_index('soc', index_to_get_prog)
            self.influx_connector.set_time_step_data_point(esdl_id, 'soc_bat', simulation_time, soc_bat)
            self.esdl_entity_parser.set_battery_soc(battery, soc_bat)
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_battery', simulation_time, p_battery_w)

        if 'HeatPump' in asset_portfolio:
            ret_val["heat_power_to_tank_dhw"] = problem.get_value_from_component_at_time_index('Q_to_dhw_tank', index_to_get) * 1000
            heat_element = problem.get_value_from_component_at_time_index('z_element_on', index_to_get) * problem.get_model_scalar_value('Q_element') * 1000
            ret_val["heat_power_to_tank_dhw"] += heat_element
            ret_val["heat_power_to_buffer"] = problem.get_value_from_component_at_time_index('Q_to_buffer', index_to_get) * 1000
            ret_val["heat_power_to_dhw"] = problem.get_model_parameter_value('Q_to_dhw', index_to_get) * 1000
            ret_val["heat_power_to_house"] = problem.get_value_from_component_at_time_index('Q_to_house', index_to_get) * 1000
            
            p_hp_w = problem.get_value_from_component_at_time_index('p_hp', index_to_get) * 1000
            self.influx_connector.set_time_step_data_point(esdl_id, 'heat_power_to_dhw', simulation_time, ret_val["heat_power_to_dhw"])
            self.influx_connector.set_time_step_data_point(esdl_id, 'heat_power_to_house', simulation_time, ret_val["heat_power_to_house"])
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_hp', simulation_time, p_hp_w)

            # t_buffer = problem.get_value_from_component_at_time_index('T_buffer', index_to_get_prog)
            # t_dhw = problem.get_value_from_component_at_time_index('T_dhw', index_to_get_prog)
            # T_in = problem.get_value_from_component_at_time_index('T_in', index_to_get_prog)
            # T_out = problem.get_value_from_component_at_time_index('T_out', index_to_get_prog)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_dhw', simulation_time, t_dhw)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_buffer', simulation_time, t_buffer)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_in', simulation_time, T_in)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_out', simulation_time, T_out)

        if 'HybridHeatPump' in asset_portfolio:
            p_hhp_w = problem.get_value_from_component_at_time_index('p_hhp', index_to_get) * 1000
            ret_val["heat_power_to_buffer_hhp"] = problem.get_value_from_component_at_time_index('Q_to_buffer', index_to_get) * 1000
            ret_val["heat_power_to_house_hhp"] = problem.get_value_from_component_at_time_index('Q_to_house', index_to_get) * 1000
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_hhp', simulation_time, p_hhp_w)
            v_gass_m3 = problem.get_value_from_component_at_time_index('v_gass_m3', index_to_get)
            LOGGER.debug(f"Gass burned: {v_gass_m3} m3")
            self.influx_connector.set_time_step_data_point(esdl_id, 'hhp_gass_consumption', simulation_time, v_gass_m3)

            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_dhw', simulation_time, t_dhw)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_buffer', simulation_time, t_buffer)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_in', simulation_time, T_in)
            # self.influx_connector.set_time_step_data_point(esdl_id, 'T_out', simulation_time, T_out)

        if 'EVChargingStation' in asset_portfolio:
            ev = asset_portfolio['EVChargingStation']['esdl_object']
            soc_ev = problem.get_value_from_component_at_time_index('soc_ev', index_to_get + 1)
            self.influx_connector.set_time_step_data_point(esdl_id, 'soc_ev', simulation_time, soc_ev)
            self.esdl_entity_parser.set_soc_ev(ev, soc_ev)
            p_ev_w = self.get_power_value_ev_at_index(problem, index_to_get)
            self.influx_connector.set_time_step_data_point(esdl_id, 'active_dispatch_ev', simulation_time, p_ev_w)

        buy_costs = problem.get_value_from_component_at_time_index('buy_costs', index_to_get)
        sell_rev = problem.get_value_from_component_at_time_index('sell_rev', index_to_get)
        LOGGER.info(f"Costs of buying: {buy_costs}")
        LOGGER.info(f"Profit from selling: {sell_rev}")
        total_costs_excluding_grid_tariffs = buy_costs - sell_rev
        self.influx_connector.set_time_step_data_point(esdl_id, 'total_costs_ex_grid_tariffs', simulation_time, total_costs_excluding_grid_tariffs)
        return ret_val


    def get_total_active_and_reactive_power_values_from_schedule(self, schedule: EmsSchedule, esdl_id: EsdlId, index_to_get : int):

        aggregated_active_power = np.array([0.0, 0.0, 0.0])
        aggregated_reactive_power = np.array([0.0, 0.0, 0.0])

        asset_portfolio = self.asset_portfolios[esdl_id]

        if 'ElectricityDemand' in asset_portfolio:
            # Only grab the first value. The other values in the horizon don't matter
            p_edemand_w = schedule.e_demand_schedule[index_to_get]
            p, q = self.get_p_q_3ph_from_asset(asset_portfolio, 'ElectricityDemand', p_edemand_w)
            aggregated_active_power += p
            aggregated_reactive_power += q

        if 'PVInstallation' in asset_portfolio:
            p_pv = schedule.pv_schedule[index_to_get]
            p, q = self.get_p_q_3ph_from_asset(asset_portfolio, 'PVInstallation', p_pv)
            aggregated_active_power += p
            aggregated_reactive_power += q

        if 'Battery' in asset_portfolio:
            p_battery = schedule.batt_schedule[index_to_get]
            p, q = self.get_p_q_3ph_from_asset(asset_portfolio, 'Battery', p_battery)
            aggregated_active_power += p
            aggregated_reactive_power += q

        if 'HeatPump' in asset_portfolio:
            p_hp_w = schedule.hp_schedule[index_to_get]
            p, q = self.get_p_q_3ph_from_asset(asset_portfolio, 'HeatPump', p_hp_w)
            aggregated_active_power += p
            aggregated_reactive_power += q

        if 'HybridHeatPump' in asset_portfolio:
            p_hhp_w = schedule.hp_schedule[index_to_get]
            p, q = self.get_p_q_3ph_from_asset(asset_portfolio, 'HybridHeatPump', p_hhp_w)
            aggregated_active_power += p
            aggregated_reactive_power += q

        if 'EVChargingStation' in asset_portfolio:
            p_ev_w = schedule.ev_schedule[index_to_get]
            p, q = self.get_p_q_3ph_from_asset(asset_portfolio, 'EVChargingStation', p_ev_w)
            aggregated_active_power += p
            aggregated_reactive_power += q


        ret_val = {}
        ret_val['aggregated_active_power'] = aggregated_active_power.tolist()
        ret_val['aggregated_reactive_power'] = aggregated_reactive_power.tolist()

        return ret_val

    def get_power_value_battery_at_index_in_w(self, problem : PortfolioOptimizationProblem, index : int):
        p_ch_w = problem.get_value_from_component_at_time_index('p_ch', index) * 1000
        p_bat_use_w = problem.get_value_from_component_at_time_index('p_bat_use', index) * 1000
        p_bat_sell_w = problem.get_value_from_component_at_time_index('p_bat_sell', index) * 1000
        p_battery = p_ch_w - (p_bat_use_w + p_bat_sell_w)
        return p_battery

    def get_power_value_ev_at_index(self, problem : PortfolioOptimizationProblem, index : int):
        p_ch_w = problem.get_value_from_component_at_time_index('p_ev', index) * 1000
        p_ev_use = problem.get_value_from_component_at_time_index('p_ev_use', index) * 1000
        p_ev_sell = problem.get_value_from_component_at_time_index('p_ev_sell', index) * 1000
        
        p_ev = p_ch_w - (p_ev_use + p_ev_sell)
        return p_ev

    def get_power_value_pv_at_index(self, problem : PortfolioOptimizationProblem, index : int):
        p_use_w = - problem.get_value_from_component_at_time_index('p_pv_use', index) * 1000
        p_sell_w = - problem.get_value_from_component_at_time_index('p_pv_sell', index) * 1000
        p_pv = p_use_w + p_sell_w
        return p_pv

    def store_power_values(self, ret_val: dict, simulation_time: datetime, esdl_id: EsdlId):
        active_powers = ret_val['aggregated_active_power']
        reactive_powers = ret_val['aggregated_reactive_power']

        for i in range(3):
            name_apparent_power = f'apparent_power_ph{i + 1}'
            name_active_power = f'active_power_ph{i + 1}'
            apparent_power = round(np.sqrt(active_powers[i] ** 2 + reactive_powers[i] ** 2), self.round_decimals)
            self.influx_connector.set_time_step_data_point(esdl_id, name_apparent_power, simulation_time, apparent_power)
            self.influx_connector.set_time_step_data_point(esdl_id, name_active_power, simulation_time, active_powers[i])


    def get_p_q_3ph_from_asset(self, asset_portfolio: dict, asset_name: str, total_p: float) -> np.array:
        # Distribute p evenly over the connected phases
        # Calculate q based on the power factor of the asset
        p = np.zeros(3)
        if asset_name not in asset_portfolio:
            raise KeyError(f'Asset {asset_name} is not in asset_portfolio {asset_portfolio}')
        else:
            p[asset_portfolio[asset_name]['phases']] = total_p / sum(asset_portfolio[asset_name]['phases'])
            q = self.calculate_q(p, asset_portfolio[asset_name]['esdl_object'].powerFactor)

        return p, q

    def set_tariff_data(self, energy_system):
        measures = energy_system.measures

        self.is_static_bw_tariff = False
        self.is_variable_tariff = False
        self.is_variable_peak_tariff = False
        self.congestion_management_active = False
        self.is_feed_in_tariff = True
        self.feed_in_price = 0.05
        for measure in measures.measure:
            if measure.name == 'static_bandwidth_tariff':
                LOGGER.info("Static Bandwidth tariff detected")
                self.is_static_bw_tariff = True
                self.static_bw_price_low = 0.0
                self.static_bw_price_high = measure.costInformation.variableOperationalCosts.value
                self.static_bw_powers = {esdl_id: self.esdl_entity_parser.get_capacity_from_econnection(self.esdl_objects[esdl_id]) for esdl_id
                                         in self.simulator_configuration.esdl_ids}

            if 'variable_tariff' in measure.name or 'time of use' in measure.name:
                LOGGER.info("Variable tariff detected")
                self.is_variable_tariff = True
                self.variable_tariff : ParsedDateTimeProfile = ParsedDateTimeProfile(measure.costInformation.variableOperationalCosts)
                match = re.search(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?", measure.costInformation.name)
                first_float = float(match.group()) if match else None
                self.variable_tariff_rate = first_float

            if measure.name == 'variable_peak_tariff':
                LOGGER.info("Variable peak tariff detected")
                self.is_variable_peak_tariff = True
                price_profile = measure.costInformation.variableOperationalCosts
                self.variable_peak_tariff = [el.value for el in price_profile.element]
                self.peak_costs = {esdl_id: 0.0 for esdl_id in self.simulator_configuration.esdl_ids}

            if measure.name == 'feed_in_tariff':
                LOGGER.info("Feed-in tariff detected")
                self.is_feed_in_tariff = True
                self.feed_in_price = measure.costInformation.variableOperationalCosts.value

            if measure.name == 'congestion_management_active':
                self.congestion_management_active = True


    def get_variable_tariffs_in_quarterly_values(self, from_date : datetime, to_date : datetime, timestep_in_seconds : int):
        values_date = datetime(from_date.year, from_date.month, 1, from_date.hour, from_date.minute)
        vals = []
        amount_of_vals = int((to_date - from_date).seconds / timestep_in_seconds)
        while len(vals) < amount_of_vals:
            data = self.variable_tariff.get_data(values_date, values_date + timedelta(seconds=timestep_in_seconds))
            vals.append(sum(data)/len(data))
            values_date = values_date + timedelta(seconds=timestep_in_seconds)
            if values_date.day > 1:
                values_date = datetime(values_date.year, to_date.month, 1, values_date.hour, values_date.minute)
        return vals


    def set_got_ems(self, esdl_id: str):
        try:
            description_dict = json.loads(self.esdl_objects[esdl_id].description)
            self.got_ems[esdl_id] = description_dict['got_ems']
        except json.JSONDecodeError:
            self.got_ems[esdl_id] = True

    def set_energy_contract_data(self, esdl_id: str):
        description_dict = json.loads(self.esdl_objects[esdl_id].description)
        if description_dict['got_ems']:  # only connections with an ems have a contract
            energy_contract = description_dict['energy_contract']
            self.energy_contracts[esdl_id] = description_dict['energy_contract']
            if energy_contract == 'dynamic_contract':
                self.dynamic_flat_prices[esdl_id] = description_dict['flat_price']
            elif energy_contract == 'fixed_contract':
                self.static_prices[esdl_id] = description_dict['price']
            else:
                raise ValueError(f'Detected contract type {energy_contract} for EMS {esdl_id} '
                                 f'which is neither dynamic or static ')

    @staticmethod
    def calculate_q(p: np.array, pf: float) -> np.array:
        return np.sqrt(1-pf**2)/pf * p


if __name__ == "__main__":
    helics_simulation_executor = CalculationServiceEConnection()
    helics_simulation_executor.start_simulation()
    helics_simulation_executor.stop_simulation()
