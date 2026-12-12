"""Actions of the Orca heat pump."""

from typing import TYPE_CHECKING

import probatio

from homeassistant.components.calendar import DOMAIN as CALENDAR_DOMAIN
from homeassistant.const import WEEKDAYS
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv, service

from .client import catalog
from .const import DOMAIN

if TYPE_CHECKING:
    from .calendar import OrcaTimerCalendar

SERVICE_SET_TIMER_RANGE = "set_timer_range"
ATTR_RANGE = "range"
ATTR_START = "start"
ATTR_END = "end"
ATTR_DAYS = "days"

# Home Assistant's day keys, as in time conditions, to the client's.
DAYS = dict(zip(WEEKDAYS, catalog.DAYS, strict=True))

SET_TIMER_RANGE_SCHEMA = probatio.All(
    probatio.AtLeastOne(ATTR_START, ATTR_END, ATTR_DAYS),
    cv.make_entity_service_schema(
        {
            probatio.Required(ATTR_RANGE): probatio.All(
                probatio.Coerce(int),
                probatio.In(catalog.TIMER_RANGES),
            ),
            probatio.Optional(ATTR_START): cv.time,
            probatio.Optional(ATTR_END): cv.time,
            probatio.Optional(ATTR_DAYS): cv.weekdays,
        }
    ),
)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the integration's actions."""
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SET_TIMER_RANGE,
        entity_domain=CALENDAR_DOMAIN,
        schema=SET_TIMER_RANGE_SCHEMA,
        func=_async_set_timer_range,
    )


async def _async_set_timer_range(
    calendar: OrcaTimerCalendar, call: ServiceCall
) -> None:
    days = call.data.get(ATTR_DAYS)
    await calendar.async_set_timer_range(
        call.data[ATTR_RANGE],
        start=call.data.get(ATTR_START),
        end=call.data.get(ATTR_END),
        days=None if days is None else [DAYS[day] for day in days],
    )
