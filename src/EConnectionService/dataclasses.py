from dataclasses import dataclass

@dataclass
class EmsSchedule:
    e_demand_schedule : list[float]
    pv_schedule : list[float]
    hp_schedule : list[float]
    ev_schedule : list[float]
    batt_schedule : list[float]

@dataclass
class NoEmsSchedule(EmsSchedule):
    e_demand_schedule : list[float]
    pv_schedule : list[float]
    hp_schedule : list[float]
    ev_schedule : list[float]
    soc_ev_schedule : list[float]
    batt_schedule : list[float]
    batt_soc_schedule : list[float]
    index_to_pick : int = 0