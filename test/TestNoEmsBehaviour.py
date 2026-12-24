from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import List
import unittest

from dots_infrastructure.DataClasses import SimulatorConfiguration, TimeStepInformation
from dots_infrastructure.test_infra.InfluxDBMock import InfluxDBMock, SimulaitonDataPoint
import helics as h

from TestEmsService import EmsTest


BROKER_TEST_PORT = 23404
START_DATE_TIME = datetime(2024, 1, 14, 0, 0, 0)
SIMULATION_DURATION_IN_SECONDS = 86400

def simulator_environment_e_connection():
    return SimulatorConfiguration("EConnection", ["5c19dcff-b004-4644-99b9-f42d15a34f3a", "1412f71f-a9d2-4c66-a834-385cf91c3767"], "Mock-Econnection", "127.0.0.1", BROKER_TEST_PORT, "test-id", SIMULATION_DURATION_IN_SECONDS, START_DATE_TIME, "test-host", "test-port", "test-username", "test-password", "test-database-name", h.HelicsLogLevel.TRACE, ["PVInstallation", "EVChargingStation","EConnection"])

@dataclass
class EmsTestParam:
    esdl_id : str
    expected_outcomes : List[str]
    esdl_file : str
    redispatch_signal_kw : float = 0.0


class TestEmsWithoutOptimization(EmsTest):


    def test_without_ems(self):
        energy_system = self.load_esdl_file(str(Path(__file__).parent / 'without_ems' / 'test-without-ems.esdl'))
        service = self.init_e_connection_service(energy_system)

        edemand_param = self.get_default_set_params()

        esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
        ret_val = service.calculate_dispatch(
            edemand_param,
            datetime(2024, 1, 14, 0, 15, 0),
            TimeStepInformation(1, 96),
            esdl_id_to_test,
            energy_system,
        )

        expected_outputs = {
            "aggregated_active_power": [3358, 3358, 4935],
            "aggregated_reactive_power": [1211, 1211, 1531],
        }
        for output_name, expected_values in expected_outputs.items():
            actual_values = ret_val[output_name]
            self.assertEqual(len(actual_values), len(expected_values))
            for actual, expected in zip(actual_values, expected_values):
                self.assertAlmostEqual(round(actual ,0), expected, places=6)


    def test_ev_without_ems(self):
        energy_system = self.load_esdl_file(str(Path(__file__).parent / 'without_ems' / 'test-without-ems-ev.esdl'))
        service = self.init_e_connection_service(energy_system)
        edemand_param = {}
        esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
        ret_val = service.calculate_dispatch(
            edemand_param,
            datetime(2024, 1, 14, 0, 15, 0),
            TimeStepInformation(1, 96),
            esdl_id_to_test,
            energy_system,
        )
        expected_outputs = {
            "aggregated_active_power": [3667, 3667, 3667],
            "aggregated_reactive_power": [1205, 1205, 1205],
        }
        for output_name, expected_values in expected_outputs.items():
            actual_values = ret_val[output_name]
            for actual, expected in zip(actual_values, expected_values):
                self.assertAlmostEqual(round(actual ,0), expected)

    def test_ev_charging_without_ems(self):
        energy_system = self.load_esdl_file(str(Path(__file__).parent / 'without_ems' / 'test-without-ems-ev.esdl'))
        service = self.init_e_connection_service(energy_system)
        edemand_param = {}
        esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
        for i in range(96):
            ret_val = service.calculate_dispatch(
                edemand_param,
                datetime(2024, 1, 14, 0, 0, 0) + timedelta(i*900),
                TimeStepInformation(0 + i, 96),
                esdl_id_to_test,
                energy_system,
            )
        acitve_dispatch_ev_points = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "active_dispatch_ev"]
        total_energy_charged_kwh = sum(acitve_dispatch_ev_points) / 4000 * 0.95
        self.assertAlmostEqual(total_energy_charged_kwh, 5.0825)

    def test_heatpump_without_ems(self):
        energy_system = self.load_esdl_file(str(Path(__file__).parent / 'without_ems' / 'test-without-ems-heatpump.esdl'))
        service = self.init_e_connection_service(energy_system)
        edemand_param = self.get_default_set_params()
        esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
        ret_val = service.calculate_dispatch(
            edemand_param,
            datetime(2024, 1, 14, 0, 15, 0),
            TimeStepInformation(1, 96),
            esdl_id_to_test,
            energy_system,
        )
        expected_outputs = {
            "aggregated_active_power": [0, 0, 1499],
            "aggregated_reactive_power": [0, 0, 304],
            "heat_power_to_buffer" : 3017,
            "heat_power_to_house" : 3017,
            "heat_power_to_tank_dhw" : 1405,
            "heat_power_to_dhw" : 1405,

        }
        for output_name, expected_values in expected_outputs.items():
            actual_values = ret_val[output_name]
            if isinstance(expected_values, list):
                for actual, expected in zip(actual_values, expected_values):
                    self.assertAlmostEqual(round(actual , 0), expected)
            else:
                self.assertAlmostEqual(round(actual_values, 0), expected_values)

    def test_hybridheatpump_without_ems(self):
        energy_system = self.load_esdl_file(str(Path(__file__).parent / 'without_ems' / 'test-without-ems-hybridheatpump.esdl'))
        service = self.init_e_connection_service(energy_system)
        edemand_param = self.get_default_set_params()
        esdl_id_to_test = "5c19dcff-b004-4644-99b9-f42d15a34f3a"
        ret_val = service.calculate_dispatch(
            edemand_param,
            datetime(2024, 1, 14, 0, 15, 0),
            TimeStepInformation(1, 96),
            esdl_id_to_test,
            energy_system,
        )
        expected_outputs = {
            "aggregated_active_power": [120, 0, 0],
            "aggregated_reactive_power": [24, 0, 0],
            "heat_power_to_buffer_hhp" : 390,
            "heat_power_to_house_hhp" : 390
        }
        for output_name, expected_values in expected_outputs.items():
            actual_values = ret_val[output_name]
            if isinstance(expected_values, list):
                for actual, expected in zip(actual_values, expected_values):
                    self.assertAlmostEqual(round(actual , 0), expected)
            else:
                self.assertAlmostEqual(round(actual_values, 0), expected_values)

    def test_battery_without_ems(self):
        test_cases = [
            52.0,
            -52.0
        ]
        for i in range(0, len(test_cases)):
            with self.subTest(i=i, params = test_cases[i]):
                energy_system = self.load_esdl_file(str(Path(__file__).parent / 'without_ems' / 'test-without-ems-battery.esdl'))
                service = self.init_e_connection_service(energy_system)
                edemand_param = self.get_default_set_params()
                edemand_param["active_power"][0] = test_cases[i]
                esdl_id_to_test = "5c19dcff-b004-4644-99b9-f42d15a34f3a"
                ret_val = service.calculate_dispatch(
                    edemand_param,
                    datetime(2024, 1, 14, 0, 15, 0),
                    TimeStepInformation(1, 96),
                    esdl_id_to_test,
                    energy_system,
                )
                expected_outputs = {
                    "aggregated_active_power": [0.0, 0.0, 0.0],
                }
                acitve_dispatch_battery_points = [dp.value for dp in service.influx_connector.data_points if dp.output_name == "active_dispatch_battery"]
                for output_name, expected_values in expected_outputs.items():
                    actual_values = ret_val[output_name]
                    for actual, expected in zip(actual_values, expected_values):
                        self.assertAlmostEqual(round(actual , 0), expected)
                self.assertEqual(-1 * acitve_dispatch_battery_points[0], test_cases[i])





if __name__ == '__main__':
    unittest.main()
