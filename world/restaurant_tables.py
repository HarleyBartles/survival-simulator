"""Validated fixed dining-table inventories for a simulation run."""

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr


DEFAULT_RESTAURANT_TABLE_CAPACITIES = (2, 4)


class RestaurantTableDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: StrictStr = Field(min_length=1, max_length=80)
    seat_capacity: StrictInt = Field(ge=1, le=100)


def restaurant_table_definitions(capacities=DEFAULT_RESTAURANT_TABLE_CAPACITIES):
    if not isinstance(capacities, (list, tuple)) or not capacities:
        raise ValueError("restaurant table capacities must be a nonempty list or tuple")
    if len(capacities) > 100:
        raise ValueError("restaurant table inventory cannot exceed 100 tables")
    definitions = [RestaurantTableDefinition(code=f"table-{index:03}", seat_capacity=capacity)
                   for index, capacity in enumerate(capacities, start=1)]
    if len({table.code for table in definitions}) != len(definitions):
        raise ValueError("restaurant table codes must be unique")
    return definitions
