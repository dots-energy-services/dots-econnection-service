from dataclasses import dataclass
from datetime import datetime, timedelta
import math
from pathlib import Path
import random
from typing import List
import unittest

import esdl
from EConnectionService.EConnection import CalculationServiceEConnection
from dots_infrastructure.DataClasses import SimulaitonDataPoint, SimulatorConfiguration, TimeStepInformation
from dots_infrastructure.test_infra.InfluxDBMock import InfluxDBMock
import helics as h
from esdl.esdl_handler import EnergySystemHandler

from dots_infrastructure import CalculationServiceHelperFunctions


BROKER_TEST_PORT = 23404
START_DATE_TIME = datetime(2024, 1, 14, 0, 0, 0)
SIMULATION_DURATION_IN_SECONDS = 86400*7

def simulator_environment_e_connection():
    return SimulatorConfiguration("EConnection", ["76f1cb71-0d06-4475-9421-250e4d74ca80"], "Mock-Econnection", "127.0.0.1", BROKER_TEST_PORT, "test-id", SIMULATION_DURATION_IN_SECONDS, START_DATE_TIME, "test-host", "test-port", "test-username", "test-password", "test-database-name", h.HelicsLogLevel.TRACE, ["PVInstallation", "EVChargingStation","EConnection"])

@dataclass
class EmsTestParam:
    esdl_id : str
    expected_outcomes : List[str]
    esdl_file : str
    congestion_signal_kw : float = 0.0

class EmsTest(unittest.TestCase):

    def setUp(self):
        CalculationServiceHelperFunctions.get_simulator_configuration_from_environment = simulator_environment_e_connection

    def load_esdl_file(self, file_path):
        esh = EnergySystemHandler()
        esh.load_file(file_path)
        return esh.get_energy_system()
    
    def init_e_connection_service(self, energy_system : esdl.EnergySystem):
        service = CalculationServiceEConnection()
        service.influx_connector = InfluxDBMock()
        service.init_calculation_service(energy_system)
        return service

    def get_default_set_params(self):
        edemand_param = {}
        edemand_param['active_power'] = [52.0, 48.0, 152.0, 55.9999999999999, 48.0, 52.0, 444.0, 284.0, 327.9999999999999, 348.0, 316.0, 572.0000000000001, 276.0, 272.0, 272.0, 272.0, 100.0, 72.0, 72.0, 72.0, 68.0, 72.0, 68.0, 76.0, 72.0, 68.0, 72.0, 72.0, 68.0, 92.0, 148.0, 140.0, 140.0, 136.0, 132.0, 132.0, 163.9999999999999, 288.0, 360.0, 387.9999999999999, 384.0, 392.0, 387.9999999999999, 436.0, 392.0, 387.9999999999999, 468.0, 452.0]
        edemand_param['reactive_power'] = [17.091573469300883, 15.776837048585431, 49.9599839871872, 18.406309890016303, 15.776837048585431, 17.091573469300883, 145.93574269941524, 93.34628587079713, 107.80838649866708, 114.38206860224437, 103.86417723652076, 188.00730816230976, 90.71681302936624, 89.40207660865077, 89.40207660865077, 89.40207660865077, 32.86841051788632, 23.665255572878145, 23.665255572878145, 23.665255572878145, 22.350519152162693, 23.665255572878145, 22.350519152162693, 24.9799919935936, 23.665255572878145, 22.350519152162693, 23.665255572878145, 23.665255572878145, 22.350519152162693, 30.23893767645541, 48.645247566471745, 46.01577472504084, 46.01577472504084, 44.70103830432539, 43.38630188360994, 43.38630188360994, 53.90419324933352, 94.66102229151258, 118.32627786439073, 127.52943280939887, 126.21469638868345, 128.84416923011435, 127.52943280939887, 143.30626985798435, 128.84416923011435, 127.52943280939887, 153.82416122370796, 148.56521554084614]
        edemand_param['day_ahead_prices'] = [920.23, 422.1, 153.79, 291.76, 457.0, 731.33, 553.59, 434.58, 800.85, 664.14, 241.39, 94.78, 732.2, 980.45, 235.4, 36.99, 67.3, 402.98, 650.85, 673.75, 87.93, 840.2, 335.75, 703.71, 222.41, 542.59, 419.94, 863.11, 182.91, 627.8, 666.93, 702.67, 562.09, 275.02, 468.02, 893.98, 731.37, 732.65, 667.9, 13.93, 546.42, 327.63, 389.7, 621.82, 369.75, 911.0, 669.27, 332.02]
    
        # EV
        edemand_param['battery_soc'] = 31193640.2626
    
        # Weather
        edemand_param["solar_irradiance"] = [152.77777777777777, 170.13888888888889, 187.5, 204.86111111111111, 222.22222222222223, 227.7777777777778, 233.3333333333333, 238.8888888888889, 244.44444444444449, 247.22222222222223, 250.0, 252.7777777777778, 255.5555555555556, 241.66666666666669, 227.7777777777778, 213.88888888888889, 200.0, 180.5555555555556, 161.11111111111111, 141.66666666666669, 122.22222222222224, 97.91666666666669, 73.61111111111111, 49.30555555555557, 25.0, 18.75, 12.5, 6.250000000000001, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
        edemand_param["air_temperature"] = [279.25, 279.54999999999995, 279.85, 280.15, 280.45, 280.7, 280.95, 281.2, 281.45, 281.775, 282.1, 282.42499999999995, 282.75, 282.85, 282.95, 283.04999999999995, 283.15, 283.15, 283.15, 283.15, 283.15, 282.95, 282.75, 282.54999999999995, 282.35, 282.275, 282.2, 282.125, 282.04999999999995, 282.125, 282.2, 282.275, 282.35, 282.375, 282.4, 282.42499999999995, 282.45, 282.375, 282.29999999999995, 282.225, 282.15, 282.025, 281.9, 281.775, 281.65, 281.625, 281.6, 281.575]
        edemand_param["soil_temperature"] = [281.3833333333333, 281.37916666666666, 281.375, 281.37083333333334, 281.3666666666666, 281.36249999999995, 281.3583333333333, 281.35416666666663, 281.35, 281.3458333333333, 281.34166666666664, 281.3375, 281.3333333333333, 281.32916666666665, 281.325, 281.3208333333333, 281.31666666666666, 281.3125, 281.30833333333334, 281.3041666666666, 281.29999999999995, 281.2958333333333, 281.29166666666663, 281.2875, 281.2833333333333, 281.27916666666664, 281.275, 281.2708333333333, 281.26666666666665, 281.2625, 281.2583333333333, 281.25416666666666, 281.25, 281.24583333333334, 281.2416666666666, 281.23749999999995, 281.2333333333333, 281.22916666666663, 281.225, 281.2208333333333, 281.21666666666664, 281.2125, 281.2083333333333, 281.20416666666665, 281.2, 281.1958333333333, 281.19166666666666, 281.1875]
        
        # PV
        edemand_param["potential_active_power"] = [977.7777777777778, 1088.888888888889, 1200.0, 1311.1111111111113, 1422.2222222222224, 1457.777777777778, 1493.333333333333, 1528.8888888888891, 1564.4444444444448, 1582.2222222222224, 1600.0, 1617.777777777778, 1635.5555555555559, 1546.666666666667, 1457.777777777778, 1368.888888888889, 1280.0, 1155.5555555555559, 1031.111111111111, 906.6666666666669, 782.2222222222224, 626.6666666666669, 471.11111111111114, 315.55555555555566, 160.0, 120.0, 80.0, 40.00000000000001, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    
        # heatpump
        edemand_param["dhw_temperature"] = 328.1499987884123
        edemand_param["buffer_temperature"] = 319.72477588114043
        edemand_param["house_temperatures"] = [292.25009999999994, 288.3497627218783]
        return edemand_param

class TestEmsHelperFunctions(EmsTest):
    
    def test_given_tou_active_correct_weights_are_put_in_horizon(self):
        test_examples = [
            (datetime(2024, 3, 31, 22, 0, 0), 4 * [1.0] + 4 * [0.7] + 12 * [0.5] + 28 * [0.3] ),
            (datetime(2024, 1, 1, 0, 0, 0), 4 * [0.7] + 24 * [0.5] + 12 * [0.7] + 8 * [0.5] )
        ]
        for i in range(0, len(test_examples)):
            with self.subTest(i=i, params = test_examples[i]):
                energy_system = self.load_esdl_file(str(Path(__file__).parent / 'test-peak-tariff.esdl'))
                service = self.init_e_connection_service(energy_system)
                from_date = test_examples[i][0]
                weight_vals = service.get_variable_tariffs_in_quarterly_values(from_date, from_date + timedelta(seconds=900*48), 900)
                expected_weight_vals = test_examples[i][1]
                self.assertListEqual(weight_vals, expected_weight_vals)

class TestEmsOptimization(EmsTest):

    def test_different_tariff_instruments(self):
        test_examples = [
            EmsTestParam("76f1cb71-0d06-4475-9421-250e4d74ca80", ["dispatch_pv",  "heat_power_to_tank_dhw", "heat_power_to_buffer", "heat_power_to_dhw", "heat_power_to_house", "aggregated_active_power", "aggregated_reactive_power", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-bandwidth.esdl')),
            # EmsTestParam("1412f71f-a9d2-4c66-a834-385cf91c3767", ["aggregated_active_power", "aggregated_reactive_power", "dispatch_pv", "heat_power_to_buffer_hhp", "heat_power_to_house_hhp", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-bandwidth.esdl')),
            # EmsTestParam("5c19dcff-b004-4644-99b9-f42d15a34f3a", ["dispatch_pv",  "heat_power_to_tank_dhw", "heat_power_to_buffer", "heat_power_to_dhw", "heat_power_to_house", "aggregated_active_power", "aggregated_reactive_power", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-variable-peak-tariff.esdl')),
            # EmsTestParam("1412f71f-a9d2-4c66-a834-385cf91c3767", ["aggregated_active_power", "aggregated_reactive_power", "dispatch_pv", "heat_power_to_buffer_hhp", "heat_power_to_house_hhp", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-variable-peak-tariff.esdl')),
            # EmsTestParam("5c19dcff-b004-4644-99b9-f42d15a34f3a", ["dispatch_pv",  "heat_power_to_tank_dhw", "heat_power_to_buffer", "heat_power_to_dhw", "heat_power_to_house", "aggregated_active_power", "aggregated_reactive_power", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-peak-tariff.esdl')),
            # EmsTestParam("1412f71f-a9d2-4c66-a834-385cf91c3767", ["aggregated_active_power", "aggregated_reactive_power", "dispatch_pv", "heat_power_to_buffer_hhp", "heat_power_to_house_hhp", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-peak-tariff.esdl')),
            # EmsTestParam("5c19dcff-b004-4644-99b9-f42d15a34f3a", ["dispatch_pv",  "heat_power_to_tank_dhw", "heat_power_to_buffer", "heat_power_to_dhw", "heat_power_to_house", "aggregated_active_power", "aggregated_reactive_power", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-no-tariff.esdl'), 0),
            # EmsTestParam("5c19dcff-b004-4644-99b9-f42d15a34f3a", ["dispatch_pv",  "heat_power_to_tank_dhw", "heat_power_to_buffer", "heat_power_to_dhw", "heat_power_to_house", "aggregated_active_power", "aggregated_reactive_power", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-no-tariff.esdl'), 2*1.0e-6)
        ]

        for i in range(0, len(test_examples)):
            with self.subTest(i=i, params = test_examples[i]):

                test_param = test_examples[i]
                energy_system = self.load_esdl_file(test_param.esdl_file)
                service = self.init_e_connection_service(energy_system)

                edemand_param = {'HeatPump/dhw_temperature/14ed0c22-877d-4837-a7f0-ed3e228242e0': 313.76775563130184, 'HeatPump/buffer_temperature/14ed0c22-877d-4837-a7f0-ed3e228242e0': 318.14999999997764, 'HeatPump/house_temperatures/14ed0c22-877d-4837-a7f0-ed3e228242e0': [309.03338198892493, 301.68263663212315], 'ElectricityDemand/active_power/b75d9db3-8c8e-41aa-90b3-8fc19dcf5474': [115.99222300000001, 111.992492, 187.987397, 139.99061400000002, 115.99222300000001, 119.991955, 175.988201, 143.990346, 115.99222300000001, 111.992492, 167.988737, 163.989006, 131.991151, 111.992492, 151.98981, 179.987933, 119.991955, 111.992492, 143.990346, 199.986592, 119.991955, 111.992492, 131.991151, 195.98686, 119.991955, 115.99222300000001, 131.991151, 203.986324, 123.991687, 111.992492, 123.991687, 207.986056, 119.991955, 111.992492, 135.990883, 207.986056, 119.991955, 107.99275999999999, 123.991687, 207.986056, 119.991955, 119.991955, 123.991687, 207.986056, 119.991955, 107.99275999999999, 195.98686, 127.991419], 'ElectricityDemand/reactive_power/b75d9db3-8c8e-41aa-90b3-8fc19dcf5474': [38.124800024462154, 36.81015201977099, 61.7884693678487, 46.01268969602964, 38.124800024462154, 39.43944835783741, 57.84452436772291, 47.32733802940489, 38.124800024462154, 36.81015201977099, 55.21522770097238, 53.90057969628122, 43.38339335796321, 36.81015201977099, 49.956634696155426, 59.15917270109817, 39.43944835783741, 36.81015201977099, 47.32733802940489, 65.73241403929039, 39.43944835783741, 36.81015201977099, 43.38339335796321, 64.41776570591513, 39.43944835783741, 38.124800024462154, 43.38339335796321, 67.04706237266565, 40.75409669121268, 36.81015201977099, 40.75409669121268, 68.36171070604092, 39.43944835783741, 36.81015201977099, 44.698041691338474, 68.36171070604092, 39.43944835783741, 35.49550368639572, 40.75409669121268, 68.36171070604092, 39.43944835783741, 39.43944835783741, 40.75409669121268, 68.36171070604092, 39.43944835783741, 35.49550368639572, 64.41776570591513, 42.06874502458794], 'EnergyMarket/day_ahead_prices/8d0488ea-0141-44c6-8409-0f44f0884544': [26.50267801593216, 26.50267782466162, 26.502677633391087, 26.50267744212055, 26.502677250850013, 26.502677285540607, 26.5026773202312, 26.50267735492179, 26.502677389612384, 26.502677399213727, 26.502677408815067, 26.50267741841641, 26.502677428017755, 26.50267748278122, 26.502677537544685, 26.50267759230815, 26.50267764707161, 26.50267770879153, 26.50267777051145, 26.50267783223137, 26.502677893951294, 26.502677915580858, 26.50267793721042, 26.502677958839985, 26.502677980469542, 26.502680643037323, 26.502683305605096, 26.50268596817287, 26.502688630740646, 26.78412365561336, 27.06555868048608, 27.34699370535879, 27.628428730231505, 27.6284861535492, 27.628543576866893, 27.628601000184585, 27.62865842350228, 27.628658711648665, 27.628658999795054, 27.62865928794144, 27.62865957608783, 27.628659631838733, 27.62865968758964, 27.62865974334054, 27.62865979909144, 27.62865981063625, 27.628659822181056, 27.628659833725862], 'EnvironmentalProfiles/solar_irradiance/25b55851-704c-4bdf-8067-11d97b497c94': [348.6666666666667, 385.6666666666667, 414.6666666666667, 431.0, 391.0, 384.3333333333333, 456.3333333333333, 468.3333333333333, 526.6666666666666, 555.0, 583.0, 594.3333333333334, 624.3333333333334, 674.3333333333334, 689.6666666666666, 651.3333333333334, 676.3333333333334, 702.3333333333334, 644.3333333333334, 644.0, 632.0, 657.3333333333334, 599.0, 576.0, 584.3333333333334, 604.6666666666666, 593.0, 589.0, 508.3333333333333, 467.6666666666667, 336.0, 348.6666666666667, 308.0, 291.3333333333333, 223.66666666666666, 199.33333333333334, 160.33333333333334, 151.33333333333334, 146.66666666666666, 145.66666666666666, 147.0, 142.0, 121.0, 93.0, 51.666666666666664, 44.0, 21.666666666666668, 12.666666666666666], 'EnvironmentalProfiles/air_temperature/25b55851-704c-4bdf-8067-11d97b497c94': [293.8833333333333, 294.0833333333333, 294.65, 294.71666666666664, 295.1833333333333, 295.04999999999995, 295.45, 295.65, 295.9833333333333, 296.0833333333333, 296.54999999999995, 296.5833333333333, 297.15, 297.41666666666663, 297.65, 297.65, 297.6166666666667, 297.75, 298.25, 298.41666666666663, 298.41666666666663, 298.51666666666665, 298.75, 298.71666666666664, 298.65, 298.75, 298.6166666666667, 298.4833333333333, 298.31666666666666, 298.25, 297.91666666666663, 297.81666666666666, 297.65, 297.5833333333333, 297.31666666666666, 297.1833333333333, 296.91666666666663, 296.81666666666666, 296.75, 296.81666666666666, 296.84999999999997, 296.8833333333333, 296.84999999999997, 296.81666666666666, 296.31666666666666, 296.0833333333333, 295.6166666666667, 295.51666666666665], 'EnvironmentalProfiles/soil_temperature/25b55851-704c-4bdf-8067-11d97b497c94': [292.21666666666664, 292.3833333333333, 292.71666666666664, 292.91666666666663, 293.31666666666666, 293.4833333333333, 293.68333333333334, 293.81666666666666, 294.0833333333333, 294.21666666666664, 294.6166666666667, 294.81666666666666, 295.1833333333333, 295.31666666666666, 295.81666666666666, 295.9833333333333, 296.25, 296.2833333333333, 296.4833333333333, 296.5833333333333, 296.7833333333333, 296.84999999999997, 296.95, 296.91666666666663, 296.84999999999997, 296.84999999999997, 296.84999999999997, 296.81666666666666, 296.71666666666664, 296.6166666666667, 296.51666666666665, 296.41666666666663, 296.1833333333333, 296.01666666666665, 295.81666666666666, 295.6833333333333, 295.41666666666663, 295.2833333333333, 295.01666666666665, 294.91666666666663, 294.71666666666664, 294.6166666666667, 294.45, 294.41666666666663, 294.21666666666664, 294.1166666666666, 293.8833333333333, 293.71666666666664], 'EnergySystem/congestion_signal/06a58d35-8b10-484b-9777-e29887e58f02': 0.0}
                edemand_param["congestion_signal"] = test_param.congestion_signal_kw

                # Execute
                ret_val = service.calculate_dispatch(edemand_param, datetime(2050,7,11, 0, 0, 0)+ timedelta(seconds=201600), TimeStepInformation(224,96*7), test_param.esdl_id, energy_system)
                for expected_outcome in test_param.expected_outcomes:
                    self.assertIn(expected_outcome, ret_val.keys())

    # def test_given_congestion_signal_active_and_hybrid_heat_pump_is_present_and_gass_is_cheapest_then_gass_consumption_is_at_least_hot_water_demand(self):
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent / 'test-hhp-gass-consumption.esdl'))
    #     service = self.init_e_connection_service(energy_system)

    #     edemand_param = self.get_default_set_params()
    #     edemand_param["house_temperatures"] = [292.85, 278.3497627218783]
    #     edemand_param["buffer_temperature"] = 298.15
    #     edemand_param["congestion_signal"] = 2*1.0e-6
    #     edemand_param["potential_active_power"] = [0.0] * 48

    #     # Execute
    #     q_hot_water = 6.597931790933333e-05 * 4183/3.6e6 * (328.15 - 288.15)
    #     ret_val = service.calculate_dispatch(edemand_param, datetime(2024,1,1, 1, 45, 0), TimeStepInformation(24,96), "1412f71f-a9d2-4c66-a834-385cf91c3767", energy_system)
    #     gass_consumption_datapoint : SimulaitonDataPoint = next(dp for dp in service.influx_connector.data_points if dp.output_name == "hhp_gass_consumption")
    #     self.assertGreater(gass_consumption_datapoint.value, q_hot_water / 10 )

    # def test_given_hybrid_heat_pump_is_present_then_gass_consumption_for_hot_water_is_calculated(self):
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent / 'test-hhp-gass-consumption.esdl'))
    #     service = self.init_e_connection_service(energy_system)
    
    #     edemand_param = self.get_default_set_params()
    #     edemand_param["house_temperatures"] = [292.85, 278.3497627218783]
    #     edemand_param["buffer_temperature"] = 298.15
    #     edemand_param["congestion_signal"] = 0.0
    
    #     # Execute
    #     ret_val = service.calculate_dispatch(edemand_param, datetime(2024,1,1, 1, 45, 0), TimeStepInformation(24,96), "1412f71f-a9d2-4c66-a834-385cf91c3767", energy_system)
    #     gass_consumption_datapoint : SimulaitonDataPoint = next(dp for dp in service.influx_connector.data_points if dp.output_name == "hhp_gass_consumption")
    #     self.assertGreater(gass_consumption_datapoint.value, 0.0)

    # def test_different_assets(self):
    #     test_examples = [
    #         EmsTestParam("5c19dcff-b004-4644-99b9-f42d15a34f3a", ["dispatch_pv", "active_power_to_charge", "aggregated_active_power", "aggregated_reactive_power", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-battery.esdl')),
    #         EmsTestParam("1412f71f-a9d2-4c66-a834-385cf91c3767", ["aggregated_active_power", "aggregated_reactive_power", "dispatch_pv", "active_power_to_charge", "predicted_aggregated_active_power", "predicted_aggregated_reactive_power"], str(Path(__file__).parent / 'test-battery.esdl')),
    #     ]
    #     for i in range(0, len(test_examples)):
    #         with self.subTest(i=i, params = test_examples[i]):

    #             test_param = test_examples[i]
    #             energy_system = self.load_esdl_file(test_param.esdl_file)
    #             service = self.init_e_connection_service(energy_system)

    #             edemand_param = {}
    #             # Electricity demand
    #             edemand_param['active_power'] = [52.0, 48.0, 152.0, 55.9999999999999, 48.0, 52.0, 444.0, 284.0, 327.9999999999999, 348.0, 316.0, 572.0000000000001, 276.0, 272.0, 272.0, 272.0, 100.0, 72.0, 72.0, 72.0, 68.0, 72.0, 68.0, 76.0, 72.0, 68.0, 72.0, 72.0, 68.0, 92.0, 148.0, 140.0, 140.0, 136.0, 132.0, 132.0, 163.9999999999999, 288.0, 360.0, 387.9999999999999, 384.0, 392.0, 387.9999999999999, 436.0, 392.0, 387.9999999999999, 468.0, 452.0]
    #             edemand_param['reactive_power'] = [17.091573469300883, 15.776837048585431, 49.9599839871872, 18.406309890016303, 15.776837048585431, 17.091573469300883, 145.93574269941524, 93.34628587079713, 107.80838649866708, 114.38206860224437, 103.86417723652076, 188.00730816230976, 90.71681302936624, 89.40207660865077, 89.40207660865077, 89.40207660865077, 32.86841051788632, 23.665255572878145, 23.665255572878145, 23.665255572878145, 22.350519152162693, 23.665255572878145, 22.350519152162693, 24.9799919935936, 23.665255572878145, 22.350519152162693, 23.665255572878145, 23.665255572878145, 22.350519152162693, 30.23893767645541, 48.645247566471745, 46.01577472504084, 46.01577472504084, 44.70103830432539, 43.38630188360994, 43.38630188360994, 53.90419324933352, 94.66102229151258, 118.32627786439073, 127.52943280939887, 126.21469638868345, 128.84416923011435, 127.52943280939887, 143.30626985798435, 128.84416923011435, 127.52943280939887, 153.82416122370796, 148.56521554084614]
    #             edemand_param['day_ahead_prices'] = [920.23, 422.1, 153.79, 291.76, 457.0, 731.33, 553.59, 434.58, 800.85, 664.14, 241.39, 94.78, 732.2, 980.45, 235.4, 36.99, 67.3, 402.98, 650.85, 673.75, 87.93, 840.2, 335.75, 703.71, 222.41, 542.59, 419.94, 863.11, 182.91, 627.8, 666.93, 702.67, 562.09, 275.02, 468.02, 893.98, 731.37, 732.65, 667.9, 13.93, 546.42, 327.63, 389.7, 621.82, 369.75, 911.0, 669.27, 332.02]

    #             # EV
    #             edemand_param['battery_soc'] = 31193640.2626

    #             # Weather
    #             edemand_param["solar_irradiance"] = [152.77777777777777, 170.13888888888889, 187.5, 204.86111111111111, 222.22222222222223, 227.7777777777778, 233.3333333333333, 238.8888888888889, 244.44444444444449, 247.22222222222223, 250.0, 252.7777777777778, 255.5555555555556, 241.66666666666669, 227.7777777777778, 213.88888888888889, 200.0, 180.5555555555556, 161.11111111111111, 141.66666666666669, 122.22222222222224, 97.91666666666669, 73.61111111111111, 49.30555555555557, 25.0, 18.75, 12.5, 6.250000000000001, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    #             edemand_param["air_temperature"] = [279.25, 279.54999999999995, 279.85, 280.15, 280.45, 280.7, 280.95, 281.2, 281.45, 281.775, 282.1, 282.42499999999995, 282.75, 282.85, 282.95, 283.04999999999995, 283.15, 283.15, 283.15, 283.15, 283.15, 282.95, 282.75, 282.54999999999995, 282.35, 282.275, 282.2, 282.125, 282.04999999999995, 282.125, 282.2, 282.275, 282.35, 282.375, 282.4, 282.42499999999995, 282.45, 282.375, 282.29999999999995, 282.225, 282.15, 282.025, 281.9, 281.775, 281.65, 281.625, 281.6, 281.575]
    #             edemand_param["soil_temperature"] = [281.3833333333333, 281.37916666666666, 281.375, 281.37083333333334, 281.3666666666666, 281.36249999999995, 281.3583333333333, 281.35416666666663, 281.35, 281.3458333333333, 281.34166666666664, 281.3375, 281.3333333333333, 281.32916666666665, 281.325, 281.3208333333333, 281.31666666666666, 281.3125, 281.30833333333334, 281.3041666666666, 281.29999999999995, 281.2958333333333, 281.29166666666663, 281.2875, 281.2833333333333, 281.27916666666664, 281.275, 281.2708333333333, 281.26666666666665, 281.2625, 281.2583333333333, 281.25416666666666, 281.25, 281.24583333333334, 281.2416666666666, 281.23749999999995, 281.2333333333333, 281.22916666666663, 281.225, 281.2208333333333, 281.21666666666664, 281.2125, 281.2083333333333, 281.20416666666665, 281.2, 281.1958333333333, 281.19166666666666, 281.1875]
                
    #             # PV
    #             edemand_param["potential_active_power"] = [977.7777777777778, 1088.888888888889, 1200.0, 1311.1111111111113, 1422.2222222222224, 1457.777777777778, 1493.333333333333, 1528.8888888888891, 1564.4444444444448, 1582.2222222222224, 1600.0, 1617.777777777778, 1635.5555555555559, 1546.666666666667, 1457.777777777778, 1368.888888888889, 1280.0, 1155.5555555555559, 1031.111111111111, 906.6666666666669, 782.2222222222224, 626.6666666666669, 471.11111111111114, 315.55555555555566, 160.0, 120.0, 80.0, 40.00000000000001, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]

    #             # Execute
    #             ret_val = service.calculate_dispatch(edemand_param, datetime(2024,1,14, 0, 15, 0), TimeStepInformation(1,96), test_param.esdl_id, energy_system)

    #             for expected_outcome in test_param.expected_outcomes:
    #                 self.assertIn(expected_outcome, ret_val.keys())


    # def test_without_ems(self):
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent /'test-without-ems.esdl'))
    #     service = self.init_e_connection_service(energy_system)

    #      # Electricity demand
    #     edemand_param= {}
    #     edemand_param['active_power'] = [104.0, 60.0, 24.0, 24.0, 27.9999999999999, 36.0, 24.0, 108.0, 72.0, 27.9999999999999, 24.0, 27.9999999999999, 27.9999999999999, 27.9999999999999, 104.0, 76.0, 24.0, 24.0, 27.9999999999999, 24.0, 24.0, 72.0, 104.0, 36.0, 24.0, 24.0, 27.9999999999999, 24.0, 32.0, 104.0, 68.0, 48.0, 55.9999999999999, 53.916666666666565, 47.83333333333333, 61.75, 119.66666666666666, 64.72222222222223, 21.77777777777778, 18.833333333333336, 7.888888888888893, -0.44444444444444287, -4.777777777777779, 30.888888888888893, 54.55555555555556, 239.94444444444446, -18.666666666666657, -21.277777777777786]
    #     edemand_param['reactive_power'] =  [34.183146938601766, 19.72104631073179, 7.888418524292716, 7.888418524292716, 9.203154945008135, 11.832627786439073, 7.888418524292716, 35.49788335931722, 23.665255572878145, 9.203154945008135, 7.888418524292716, 9.203154945008135, 9.203154945008135, 9.203154945008135, 34.183146938601766, 24.9799919935936, 7.888418524292716, 7.888418524292716, 9.203154945008135, 7.888418524292716, 7.888418524292716, 23.665255572878145, 34.183146938601766, 11.832627786439073, 7.888418524292716, 7.888418524292716, 9.203154945008135, 7.888418524292716, 10.51789136572362, 34.183146938601766, 22.350519152162693, 15.776837048585431, 18.406309890016303, 17.72155133756034, 15.722056364388953, 20.2962434947948, 39.33253125307062, 21.273165696298644, 7.15800940167302, 6.190217314201924, 2.5929523852999217, -0.14608182452393867, -1.5703796136323465, 10.152686804413774, 17.931543960313533, 78.86592501486167, -6.135436630005442, -6.993667349083591]

    #     edemand_param["solar_irradiance"] = [152.77777777777777, 170.13888888888889, 187.5, 204.86111111111111, 222.22222222222223, 227.7777777777778, 233.3333333333333, 238.8888888888889, 244.44444444444449, 247.22222222222223, 250.0, 252.7777777777778, 255.5555555555556, 241.66666666666669, 227.7777777777778, 213.88888888888889, 200.0, 180.5555555555556, 161.11111111111111, 141.66666666666669, 122.22222222222224, 97.91666666666669, 73.61111111111111, 49.30555555555557, 25.0, 18.75, 12.5, 6.250000000000001, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    #     edemand_param["air_temperature"] = [279.25, 279.54999999999995, 279.85, 280.15, 280.45, 280.7, 280.95, 281.2, 281.45, 281.775, 282.1, 282.42499999999995, 282.75, 282.85, 282.95, 283.04999999999995, 283.15, 283.15, 283.15, 283.15, 283.15, 282.95, 282.75, 282.54999999999995, 282.35, 282.275, 282.2, 282.125, 282.04999999999995, 282.125, 282.2, 282.275, 282.35, 282.375, 282.4, 282.42499999999995, 282.45, 282.375, 282.29999999999995, 282.225, 282.15, 282.025, 281.9, 281.775, 281.65, 281.625, 281.6, 281.575]
    #     edemand_param["soil_temperature"] = [281.3833333333333, 281.37916666666666, 281.375, 281.37083333333334, 281.3666666666666, 281.36249999999995, 281.3583333333333, 281.35416666666663, 281.35, 281.3458333333333, 281.34166666666664, 281.3375, 281.3333333333333, 281.32916666666665, 281.325, 281.3208333333333, 281.31666666666666, 281.3125, 281.30833333333334, 281.3041666666666, 281.29999999999995, 281.2958333333333, 281.29166666666663, 281.2875, 281.2833333333333, 281.27916666666664, 281.275, 281.2708333333333, 281.26666666666665, 281.2625, 281.2583333333333, 281.25416666666666, 281.25, 281.24583333333334, 281.2416666666666, 281.23749999999995, 281.2333333333333, 281.22916666666663, 281.225, 281.2208333333333, 281.21666666666664, 281.2125, 281.2083333333333, 281.20416666666665, 281.2, 281.1958333333333, 281.19166666666666, 281.1875]

    #     esdl_id_to_test = "5c19dcff-b004-4644-99b9-f42d15a34f3a"
    #     ret_val = service.calculate_dispatch(edemand_param, datetime(2024,1,14, 0, 15, 0), TimeStepInformation(1,96), esdl_id_to_test, energy_system)

    #     expected_active_power_single_phase = edemand_param['active_power'][0] / 3
    #     expected_reactive_power_single_phase = edemand_param['reactive_power'][0] / 3
    #     expected_predicted_active_power_single_phase = edemand_param['active_power'][1] / 3
    #     expected_predicted_reactive_power_single_phase = edemand_param['reactive_power'][1] / 3
    #     expected_active_power = [expected_active_power_single_phase, expected_active_power_single_phase, expected_active_power_single_phase]
    #     expected_reactive_power = [expected_reactive_power_single_phase, expected_reactive_power_single_phase, expected_reactive_power_single_phase]
    #     expected_predicted_active_power = [expected_predicted_active_power_single_phase, expected_predicted_active_power_single_phase, expected_predicted_active_power_single_phase]
    #     expected_predicted_reactive_power = [expected_predicted_reactive_power_single_phase, expected_predicted_reactive_power_single_phase, expected_predicted_reactive_power_single_phase]

    #     for key in ret_val.keys():
    #         if key == "aggregated_active_power":
    #             self.assertListEqual(ret_val[key], expected_active_power)
    #         elif key == "aggregated_reactive_power":
    #             self.assertListEqual(ret_val[key], expected_reactive_power)
    #         elif key == "predicted_aggregated_active_power":
    #             self.assertListEqual(ret_val[key], expected_predicted_active_power)
    #         elif key == "predicted_aggregated_reactive_power":
    #             self.assertListEqual(ret_val[key], expected_predicted_reactive_power)
    #         else:
    #             self.assertEqual(ret_val[key], 0.0)


    # def test_with_ems_and_static_contract(self):
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent / 'test-no-tariff-static-contract.esdl'))
    #     service = self.init_e_connection_service(energy_system)

    #     params = self.get_default_set_params()
    #     esdl_id_to_test = "5c19dcff-b004-4644-99b9-f42d15a34f3a"
    #     ret_val = service.calculate_dispatch(params, datetime(2024,1,14, 0, 15, 0), TimeStepInformation(1,96), esdl_id_to_test, energy_system)

    #     cost_data_point : SimulaitonDataPoint = next(dp for dp in service.influx_connector.data_points if dp.output_name == "total_costs_ex_grid_tariffs")
    #     self.assertNotEqual(cost_data_point.value, 0.0)


    # def test_ev_model(self):
    #     # Arrange
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent /'test-ev-model.esdl'))
    #     service = self.init_e_connection_service(energy_system)
    #     edemand_param = self.get_default_set_params()
    #     esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
    #     last_simulated_time = START_DATE_TIME

    #     # Execute
    #     for i in range(0,4):

    #         time_step = TimeStepInformation(i,96)
    #         last_simulated_time = START_DATE_TIME + timedelta(seconds=i*900)
    #         ret_val = service.calculate_dispatch(edemand_param, last_simulated_time, time_step, esdl_id_to_test, energy_system)

    #     # Assert
    #     soc_data_points : SimulaitonDataPoint = [dp for dp in service.influx_connector.data_points if dp.output_name == "soc_ev"]
    #     prev_value = soc_data_points[0]
    #     for dp in soc_data_points[1:]:
    #         self.assertGreaterEqual(dp.value, prev_value.value )
    #         self.assertLess(dp.value - prev_value.value, 11*0.25)
    #         prev_value = dp
    #     self.assertGreaterEqual(soc_data_points[-1].value, 60)

    # def test_given_consecutive_ev_sessions_one_is_ignored(self):
    #     # Arrange
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent /'test-ev-model-consecutive-sessions-ignored.esdl'))
    #     service = self.init_e_connection_service(energy_system)
    #     edemand_param = self.get_default_set_params()
    #     esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
    #     last_simulated_time = START_DATE_TIME
    
    #     # Execute
    #     for i in range(0,12):
    
    #         time_step = TimeStepInformation(i,96)
    #         last_simulated_time = START_DATE_TIME + timedelta(seconds=i*900)
    #         ret_val = service.calculate_dispatch(edemand_param, last_simulated_time, time_step, esdl_id_to_test, energy_system)
    
    #     # Assert
    #     soc_data_points : SimulaitonDataPoint = [dp for dp in service.influx_connector.data_points if dp.output_name == "soc_ev"]
    #     for dp in soc_data_points[0:4]:
    #         self.assertGreater(dp.value, 0.0 )
    #     for dp in soc_data_points[4:6]:
    #         self.assertEqual(dp.value, 0.0 )
    #     for dp in soc_data_points[6:]:
    #         self.assertGreater(dp.value, 0.0 )

    # def test_given_mobility_demand_to_much_for_time_frame_session_is_ignored(self):
    #     # Arrange
    #     energy_system = self.load_esdl_file(str(Path(__file__).parent /'test-ev-model-to-much-charge.esdl'))
    #     service = self.init_e_connection_service(energy_system)
    #     edemand_param = self.get_default_set_params()
    #     esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"
    #     last_simulated_time = START_DATE_TIME

    #     # Execute
    #     for i in range(0,4):
    #         time_step = TimeStepInformation(i,96)
    #         last_simulated_time = START_DATE_TIME + timedelta(seconds=i*900)
    #         ret_val = service.calculate_dispatch(edemand_param, last_simulated_time, time_step, esdl_id_to_test, energy_system)

    #     # Assert
    #     soc_data_points : SimulaitonDataPoint = [dp for dp in service.influx_connector.data_points if dp.output_name == "soc_ev"]
    #     prev_value = soc_data_points[0]
    #     for dp in soc_data_points:
    #         self.assertEqual(dp.value, 0.0 )

    # def test_ev_model_v2g_force_charge(self):
    #     subtest_files = [
    #         ('test-ev-model-v2g-force_charge.esdl', True),
    #         ('test-ev-model-v2g-disabled.esdl', False)
    #     ]
    #     for subtest_file, v2g_enabled in subtest_files:
    #         with self.subTest(subtest_file=subtest_file, v2g_enabled=v2g_enabled):
    #             energy_system = self.load_esdl_file(str(Path(__file__).parent / f'{subtest_file}'))
    #             service = self.init_e_connection_service(energy_system)

    #             # Electricity demand
    #             edemand_param = self.get_default_set_params()
    #             edemand_param["potential_active_power"] = [0.0 for _ in range(48)]
    #             edemand_param["active_power"] = [0.0 for _ in range(48)]
    #             edemand_param["reactive_power"] = [0.0 for _ in range(48)]

    #             max_to_charge = 15 - (0.8 * 15 - 4.58)
    #             n_time_steps_possible_charge = int(math.floor(max_to_charge / (0.25*11)))
    #             esdl_id_to_test = "1412f71f-a9d2-4c66-a834-385cf91c3767"

    #             ev_charging_station = service.asset_portfolios[esdl_id_to_test]['EVChargingStation']['esdl_object']
    #             soc_when_leaving = 0.8*15
    #             initial_soc = soc_when_leaving - 1.0
    #             prev_soc = initial_soc
    #             start_date_time = datetime(2024,1,14, 0, 0, 0)
    #             for i in range(0, n_time_steps_possible_charge):
    #                 time_steps_to_charge_remaining = n_time_steps_possible_charge - i
    #                 edemand_param['day_ahead_prices'] = [1.23 for _ in range(time_steps_to_charge_remaining)] + [800.0 for _ in range(48 - time_steps_to_charge_remaining)]
    #                 date_time = start_date_time + timedelta(seconds=i*900)
    #                 time_step = TimeStepInformation(i,96)
    #                 # TODO: fix testcase logic seems to work
    #                 ret_val = service.calculate_dispatch(edemand_param, date_time, time_step, esdl_id_to_test, energy_system)
    #                 time_step_2 = TimeStepInformation(i + 1,96)
    #                 ev_params = service.esdl_entity_parser.get_ev_parameters(ev_charging_station, date_time, SIMULATION_DURATION_IN_SECONDS, 900, time_step_2)
    #                 self.assertGreaterEqual(ev_params.current_soc_kwh, prev_soc)
    #                 prev_soc = ev_params.current_soc_kwh

    #             self.assertEqual(prev_soc - soc_when_leaving > 1.0e-4, v2g_enabled)

    def test_ev_arrives_soc_is_zero(self):
        pass

    def test_ev_with_multiple_sessions_in_horizon(self):
        pass

    def test_consecutive_ev_sessions(self):
        pass


if __name__ == '__main__':
    unittest.main()
