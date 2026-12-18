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

from test.TestEmsService import EmsTest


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
    congestion_signal_kw : float = 0.0


class TestEmsWithoutOptimization(EmsTest):


    def test_without_ems(self):
        energy_system = self.load_esdl_file(str(Path(__file__).parent /'test-without-ems.esdl'))


if __name__ == '__main__':
    unittest.main()
