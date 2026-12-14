from datetime import datetime, timedelta
from pathlib import Path
import random
from typing import List
import unittest

import esdl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from dots_infrastructure.DataClasses import SimulatorConfiguration, TimeStepInformation
from dots_infrastructure.EsdlProfileParsingClasses import ParsedTimeSeriesProfile
import helics as h


from TestEmsService import EmsTest


BROKER_TEST_PORT = 23404
START_DATE_TIME = datetime(2024, 1, 14, 0, 0, 0)
SIMULATION_DURATION_IN_SECONDS = 86400*7

def simulator_environment_e_connection():
    return SimulatorConfiguration("EConnection", ["5c19dcff-b004-4644-99b9-f42d15a34f3a", "1412f71f-a9d2-4c66-a834-385cf91c3767"], "Mock-Econnection", "127.0.0.1", BROKER_TEST_PORT, "test-id", SIMULATION_DURATION_IN_SECONDS, START_DATE_TIME, "test-host", "test-port", "test-username", "test-password", "test-database-name", h.HelicsLogLevel.TRACE, ["PVInstallation", "EVChargingStation","EConnection"])


class TestEmsServicePerformance(EmsTest):

    def plot_simulation_and_store_dispatch_datapoints(self, service, congestion_signal_out):
        data_points = service.influx_connector.data_points
        data_points_dispatch = [
            data_point for data_point in data_points
            if "dispatch" in data_point.output_name.lower() 
        ]

        if not data_points_dispatch:
            raise ValueError("No simulation datapoints with 'dispatch' in their output name")

        data_points_temperature = [
            data_point for data_point in data_points
            if "T_" in data_point.output_name
        ]

        output_names = dict.fromkeys(data_point.output_name for data_point in data_points_dispatch)
        figure, axes = plt.subplots(len(output_names) + 2, 1, figsize=(10, 8))
        to_store_in_csv = {
        }
        for output_name, axis in zip(output_names, axes[:-1]):
            output_data_points = [
                data_point for data_point in data_points_dispatch
                if data_point.output_name == output_name
            ]
            for data_point in output_data_points:
                data_point.value = data_point.value/1000
            values = [data_point.value for data_point in output_data_points]
            to_store_in_csv[output_name] = values
            axis.plot(
                [data_point.datapoint_time for data_point in output_data_points],
                values,
                label=output_name,
            )
            axis.set_title(output_name)
            axis.set_xlabel("Time")
            axis.set_ylabel("Value")
            axis.legend()

        temperature_output_names = dict.fromkeys(
            data_point.output_name for data_point in data_points_temperature
        )
        temperature_axis = axes[-2]
        for output_name in temperature_output_names:
            output_data_points = [
                data_point for data_point in data_points_temperature
                if data_point.output_name == output_name
            ]
            values = [data_point.value - 273.15 for data_point in output_data_points]
            to_store_in_csv[output_name] = values
            temperature_axis.plot(
                [data_point.datapoint_time for data_point in output_data_points],
                values,
                label=output_name,
            )

        to_store_in_csv["congestion_signal"] = congestion_signal_out
        axes[-1].plot(
            [data_point.datapoint_time for data_point in output_data_points],
            congestion_signal_out,
            label=output_name),

        pd.DataFrame(to_store_in_csv).to_csv(Path(__file__).parent / "simulation_dispatch_values.csv", index=False)
        
        temperature_axis.set_title("Temperature")
        temperature_axis.set_xlabel("Time")
        temperature_axis.set_ylabel("Value")
        if data_points_temperature:
            temperature_axis.legend()
        figure.autofmt_xdate()
        figure.tight_layout()
        figure.savefig(Path(__file__).parent / "simulation_dispatch_values.png")
        plt.close(figure)

    def test_performance_of_optimization_with_all_assets(self):
        edemand_param = self.get_default_set_params()
        esdl_id_to_test = "5c19dcff-b004-4644-99b9-f42d15a34f3a"
        energy_system = self.load_esdl_file(str(Path(__file__).parent / 'all-assets.esdl'))

        e_demand_object = next(obj for obj in energy_system.eAllContents() if isinstance(obj, esdl.ElectricityDemand))
        e_demand_profile = ParsedTimeSeriesProfile(e_demand_object.port[1].profile[0])
        env_profiles = next(obj for obj in energy_system.eAllContents() if isinstance(obj, esdl.EnvironmentalProfiles))
        soil_temperature = ParsedTimeSeriesProfile(env_profiles.soilTemperatureProfile)
        solar_irradiation = ParsedTimeSeriesProfile(env_profiles.solarIrradianceProfile)
        outside_temperature = ParsedTimeSeriesProfile(env_profiles.outsideTemperatureProfile)
        energy_market = next(obj for obj in energy_system.eAllContents() if isinstance(obj, esdl.EnergyMarket))
        price_profile = ParsedTimeSeriesProfile(energy_market.marketPrice)
        service = self.init_e_connection_service(energy_system)
        start_date_time = datetime(2024,1,14, 0, 0, 0)
        congestion_signal_out = []
        random.seed(42)
        for i in range(0, 7*96):
            number = random.randint(1, 4)
            if number == 4:
                edemand_param["congestion_signal"] = 0.0
            else:
                edemand_param["congestion_signal"] = 0

            congestion_signal_out.append(edemand_param["congestion_signal"])
            date_time = start_date_time + timedelta(seconds=i*900)
            date_time_to = start_date_time + timedelta(seconds=(i+48)*900)
            e_demand_slice = e_demand_profile.get_data(date_time, date_time_to)
            soil_temperature_slice = soil_temperature.get_data_in_timeseries_format_interpolated(date_time, date_time_to, 900)
            solar_irradiation_slice = solar_irradiation.get_data_in_timeseries_format_interpolated(date_time, date_time_to, 900)
            outside_temperature_slice = outside_temperature.get_data_in_timeseries_format_interpolated(date_time, date_time_to, 900)
            price_slice = price_profile.get_data(date_time, date_time_to)
            time_step = TimeStepInformation(i,96*7)
            edemand_param['active_power'] = [val for val in e_demand_slice]
            edemand_param['reactive_power'] = [float(np.sqrt(1-0.95**2)/0.95 * (val)) for val in e_demand_slice]
            edemand_param['day_ahead_prices'] = price_slice
            edemand_param["solar_irradiance"] = [float(val) for val in solar_irradiation_slice]
            edemand_param["air_temperature"] = [float(val + 273.15) for val in outside_temperature_slice]
            edemand_param["soil_temperature"] = [float(val + 273.15) for val in soil_temperature_slice]
            edemand_param["potential_active_power"] = [0.2 * 7 * val for val in solar_irradiation_slice]

            ret_val = service.calculate_dispatch(edemand_param, date_time, time_step, esdl_id_to_test, energy_system)

            edemand_param["dhw_temperature"] = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "T_dhw"][-1]
            edemand_param["buffer_temperature"] = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "T_buffer"][-1]
            edemand_param["house_temperatures"] = ([dp.value for dp in service.influx_connector.data_points if dp.output_name == "T_in"][-1], [dp.value for dp in service.influx_connector.data_points if dp.output_name == "T_out"][-1])
            edemand_param["battery_soc"] = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "soc_bat"][-1]

        optimization_solve_time_datapoints = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "optimization_solve_time"]
        op_time_datapoints = sum(optimization_solve_time_datapoints) / len(optimization_solve_time_datapoints)
        print(f"Average optimization solve time: {op_time_datapoints} seconds")
        self.assertLess(op_time_datapoints, 1.0)

        optimization_init_time_datapoints = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "optimization_init_time"]
        init_time_datapoints = sum(optimization_init_time_datapoints) / len(optimization_init_time_datapoints)
        print(f"Average optimization init time: {init_time_datapoints} seconds")
        self.assertLess(init_time_datapoints, 1.0)

        print(f"Total optimization time: {init_time_datapoints + op_time_datapoints} seconds")
        self.plot_simulation_and_store_dispatch_datapoints(service, congestion_signal_out)



if __name__ == '__main__':
    unittest.main()
