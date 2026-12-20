"""Pure time labels used by API and history projections."""

from world.scenario_contract import SECONDS_PER_DAY


def clock_label(simulation_time):
    _, seconds = divmod(simulation_time, SECONDS_PER_DAY)
    hour, seconds = divmod(seconds, 3_600)
    minute, second = divmod(seconds, 60)
    return f"{hour:02}:{minute:02}:{second:02}"
