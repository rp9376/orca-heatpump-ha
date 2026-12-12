"""Tests for the timer programme calendars and the set_timer_range action.

On our pump, programme 1 runs 00:00-06:00 and 20:02-23:00 on weekdays and
07:00-23:00 at weekends; programme 2 runs 08:00-18:00 every day and is used by
the underfloor circuit; programme 5 runs 16:00-18:00 for the radiators.
"""

from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Any, cast

import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry, snapshot_platform
from pytest_homeassistant.typing import ClientSessionGenerator
from syrupy.assertion import SnapshotAssertion

from custom_components.orca_heatpump.client import catalog
from custom_components.orca_heatpump.const import DOMAIN
from custom_components.orca_heatpump.services import SERVICE_SET_TIMER_RANGE
from homeassistant.components.calendar import (
    DOMAIN as CALENDAR_DOMAIN,
    SERVICE_GET_EVENTS,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_ON, STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from tools.emulator import Emulator

PROGRAMME_1 = "calendar.heat_pump_timer_programme_1"
PROGRAMME_2 = "calendar.heat_pump_timer_programme_2"
# Monday 14 December 2026, 09:00 in the tests' time zone (US/Pacific).
MONDAY_9 = "2026-12-14 17:00:00+00:00"


@pytest.fixture
def platforms() -> list[Platform]:
    """Set up the calendars, and the selects they name."""
    return [Platform.CALENDAR, Platform.SELECT]


async def events(
    hass: HomeAssistant, entity_id: str, days: int = 1
) -> list[tuple[str, str]]:
    """Return the start and end of the calendar's events from today on."""
    start = dt_util.start_of_local_day()
    response = await hass.services.async_call(
        CALENDAR_DOMAIN,
        SERVICE_GET_EVENTS,
        {
            ATTR_ENTITY_ID: entity_id,
            "start_date_time": start,
            "end_date_time": start + timedelta(days=days),
        },
        blocking=True,
        return_response=True,
    )
    assert response is not None
    calendar = cast(dict[str, list[dict[str, str]]], response[entity_id])
    return [(event["start"], event["end"]) for event in calendar["events"]]


def local(day: int, hour: int, minute: int = 0) -> str:
    """Return a moment of December 2026 in the tests' time zone, as an event shows it."""
    zone = dt_util.get_default_time_zone()
    return datetime(2026, 12, day, hour, minute, tzinfo=zone).isoformat()


@pytest.mark.freeze_time(MONDAY_9)
@pytest.mark.parametrize("platforms", [[Platform.CALENDAR]])
@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    init_integration: MockConfigEntry,
) -> None:
    """Five calendars on the heat pump; programme 2 is running at 09:00."""
    await snapshot_platform(hass, entity_registry, snapshot, init_integration.entry_id)


@pytest.mark.freeze_time(MONDAY_9)
@pytest.mark.usefixtures("init_integration")
async def test_events(hass: HomeAssistant) -> None:
    """Every used range repeats weekly on its days."""
    assert await events(hass, PROGRAMME_1) == [
        (local(14, 0), local(14, 6)),
        (local(14, 20, 2), local(14, 23)),
    ]
    assert (await events(hass, PROGRAMME_1, days=7))[-4:] == [
        (local(18, 0), local(18, 6)),
        (local(18, 20, 2), local(18, 23)),
        (local(19, 7), local(19, 23)),
        (local(20, 7), local(20, 23)),
    ]


@pytest.mark.freeze_time(MONDAY_9)
@pytest.mark.parametrize(
    "values", [{"2_TIMER_2_Ponedeljek_1": "1", "2_TIMER_2_Nedelja_1": "1"}]
)
@pytest.mark.usefixtures("init_integration")
async def test_range_across_midnight(hass: HomeAssistant) -> None:
    """A range ending before it starts runs into the next day.

    Programme 2's first range, 23:00-06:00, gets Sunday and Monday.
    """
    assert await events(hass, PROGRAMME_2) == [
        (local(13, 23), local(14, 6)),
        (local(14, 8), local(14, 18)),
        (local(14, 23), local(15, 6)),
    ]


@pytest.mark.freeze_time(MONDAY_9)
@pytest.mark.usefixtures("init_integration")
async def test_events_repeat_weekly(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    """The calendar panel shows each range as repeating on its days."""
    client = await hass_client()
    response = await client.get(
        f"/api/calendars/{PROGRAMME_1}",
        params={"start": local(14, 0), "end": local(15, 0)},
    )

    assert response.status == HTTPStatus.OK
    assert [
        (event["summary"], event["uid"], event["rrule"])
        for event in await response.json()
    ] == [
        (
            "Timer programme 1",
            "01ORCAHEATPUMPTESTENTRY000_timer_programme_1_range_1",
            "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        ),
        (
            "Timer programme 1",
            "01ORCAHEATPUMPTESTENTRY000_timer_programme_1_range_2",
            "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR",
        ),
    ]


@pytest.mark.freeze_time(MONDAY_9)
@pytest.mark.parametrize(
    ("values", "used_by"),
    [
        pytest.param({}, ["select.underfloor_heating_timer_programme"], id="circuit"),
        pytest.param(
            {"2_Izbira_TIMERJA_SV": "2"},
            [
                "select.underfloor_heating_timer_programme",
                "select.hot_water_timer_programme",
            ],
            id="also_hot_water",
        ),
        pytest.param({"2_Izbira_TIMERJA_MK1": "0"}, [], id="nobody"),
    ],
)
@pytest.mark.usefixtures("init_integration")
async def test_used_by(hass: HomeAssistant, used_by: list[str]) -> None:
    """The calendar names the timer selects set to its programme."""
    assert (state := hass.states.get(PROGRAMME_2)) is not None
    assert state.state == STATE_ON
    assert state.attributes["used_by"] == used_by


@pytest.mark.freeze_time(MONDAY_9)
@pytest.mark.usefixtures("init_integration")
async def test_set_timer_range(hass: HomeAssistant, emulator: Emulator) -> None:
    """The action writes the range's changed tags and shows the result."""
    emulator.writable.update(catalog.timer_tags(1, 3))

    await hass.services.async_call(
        DOMAIN,
        SERVICE_SET_TIMER_RANGE,
        {
            ATTR_ENTITY_ID: PROGRAMME_1,
            "range": 3,
            "start": "06:30",
            "end": "10:00",
            "days": ["mon", "fri"],
        },
        blocking=True,
    )
    await hass.async_block_till_done()

    assert emulator.writes == [
        ("2_TIMER_1_Ura_ON_3", 6),
        ("2_TIMER_1_Minute_ON_3", 30),
        ("2_TIMER_1_Ura_OFF_3", 10),
        ("2_TIMER_1_Ponedeljek_3", 1),
        ("2_TIMER_1_Petek_3", 1),
        ("2_TIMER_1_Sobota_3", 0),
        ("2_TIMER_1_Nedelja_3", 0),
    ]
    assert (state := hass.states.get(PROGRAMME_1)) is not None
    assert state.state == STATE_ON
    assert state.attributes["schedule"][2] == {
        "number": 3,
        "start": "06:30",
        "end": "10:00",
        "days": ("monday", "friday"),
    }


@pytest.mark.parametrize(
    ("data", "error"),
    [
        pytest.param({"range": 3}, probatio.Invalid, id="nothing_to_change"),
        pytest.param({"range": 4, "days": []}, probatio.Invalid, id="no_range_4"),
        pytest.param({"range": 3, "days": ["funday"]}, probatio.Invalid, id="day"),
        pytest.param(
            {"range": 3, "start": "06:30:15"}, ServiceValidationError, id="seconds"
        ),
    ],
)
@pytest.mark.usefixtures("init_integration")
async def test_set_timer_range_invalid(
    hass: HomeAssistant,
    emulator: Emulator,
    data: dict[str, Any],
    error: type[Exception],
) -> None:
    """Invalid input is refused before anything is written."""
    emulator.writable.update(catalog.timer_tags(1, 3))

    with pytest.raises(error):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_TIMER_RANGE,
            {ATTR_ENTITY_ID: PROGRAMME_1, **data},
            blocking=True,
        )

    assert emulator.writes == []


@pytest.mark.usefixtures("init_integration")
async def test_set_timer_range_refused(hass: HomeAssistant) -> None:
    """A display that refuses the write fails the action."""
    with pytest.raises(HomeAssistantError, match="E_WRITEFORBIDDEN"):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SET_TIMER_RANGE,
            {ATTR_ENTITY_ID: PROGRAMME_1, "range": 3, "days": []},
            blocking=True,
        )

    assert (state := hass.states.get(PROGRAMME_1)) is not None
    assert len(state.attributes["schedule"]) == 3


@pytest.mark.parametrize("values", [{"2_TIMER_1_Ura_ON_1": "25"}])
@pytest.mark.usefixtures("init_integration")
async def test_unreadable_programme(hass: HomeAssistant) -> None:
    """A programme that doesn't decode makes only its own calendar unavailable."""
    assert (state := hass.states.get(PROGRAMME_1)) is not None
    assert state.state == STATE_UNAVAILABLE
    assert (state := hass.states.get(PROGRAMME_2)) is not None
    assert state.state != STATE_UNAVAILABLE
