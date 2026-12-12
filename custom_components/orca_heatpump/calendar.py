"""Calendars of the Orca heat pump: one per weekly timer programme.

Each used range of a programme repeats weekly on its days. A range whose end
is not after its start runs into the next day; that reading is not yet
verified on a real pump (docs/timers.md).
"""

from collections.abc import Collection, Iterator
from dataclasses import asdict
from datetime import datetime, time, timedelta
from typing import Any, override

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .client import catalog
from .client.errors import OrcaError, OrcaValueError
from .client.models import TagRef, TimerProgramme
from .const import DOMAIN
from .coordinator import OrcaConfigEntry, OrcaTimerCoordinator
from .entity import entity_targets, entity_unique_id
from .select import ATTR_SCHEDULE, DESCRIPTIONS as SELECTS

# The pump takes one write at a time.
PARALLEL_UPDATES = 1

ATTR_USED_BY = "used_by"
COLORS = ("#2196f3", "#ff9800", "#4caf50", "#9c27b0", "#e91e63")
# Far enough to find the next range of any programme.
LOOKAHEAD = timedelta(days=8)
RRULE_DAYS = dict(
    zip(catalog.DAYS, ("MO", "TU", "WE", "TH", "FR", "SA", "SU"), strict=True)
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OrcaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one calendar per timer programme."""
    consumers = tuple(
        (description.definition, slot)
        for description, slot in entity_targets(entry, SELECTS)
        if description.timer
    )
    async_add_entities(
        OrcaTimerCalendar(entry, programme, consumers)
        for programme in catalog.TIMER_PROGRAMMES
    )


class OrcaTimerCalendar(CoordinatorEntity[OrcaTimerCoordinator], CalendarEntity):
    """A weekly timer programme, shared by every consumer that selects it."""

    _attr_has_entity_name = True
    _attr_translation_key = "timer_programme"
    _unrecorded_attributes = frozenset({ATTR_SCHEDULE, ATTR_USED_BY})

    def __init__(
        self, entry: OrcaConfigEntry, programme: int, consumers: Collection[TagRef]
    ) -> None:
        """Initialize the calendar of one programme."""
        super().__init__(entry.runtime_data.timers)
        self.programme = programme
        self._consumers = consumers
        self._attr_unique_id = f"{entry.entry_id}_timer_programme_{programme}"
        entry.runtime_data.unique_ids.add(self._attr_unique_id)
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, entry.entry_id)})
        self._attr_translation_placeholders = {"programme": str(programme)}
        self._attr_initial_color = COLORS[programme - 1]

    @override
    async def async_added_to_hass(self) -> None:
        """Also follow the selections, for who uses the programme."""
        await super().async_added_to_hass()
        main = self.coordinator.config_entry.runtime_data.coordinator
        self.async_on_remove(main.async_add_listener(self._handle_coordinator_update))

    @property
    def ranges(self) -> TimerProgramme:
        """Return the programme's used ranges."""
        return (self.coordinator.data or {}).get(self.programme, ())

    @property
    @override
    def available(self) -> bool:
        """Return whether the programme was read and the pump still answers."""
        main = self.coordinator.config_entry.runtime_data.coordinator
        return (
            super().available
            and main.last_update_success
            and self.programme in (self.coordinator.data or {})
        )

    @property
    @override
    def event(self) -> CalendarEvent | None:
        """Return the range running now, or the next one."""
        now = dt_util.now()
        return next(self._events(now, now + LOOKAHEAD), None)

    @property
    @override
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the ranges, and the timer selects that use this programme."""
        return {
            ATTR_SCHEDULE: [asdict(time_range) for time_range in self.ranges],
            ATTR_USED_BY: self._used_by(),
        }

    @override
    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Return the ranges running between two moments."""
        return list(self._events(start_date, end_date))

    async def async_set_timer_range(
        self,
        time_range: int,
        *,
        start: time | None = None,
        end: time | None = None,
        days: Collection[str] | None = None,
    ) -> None:
        """Change one range of the programme, then read the programmes again."""
        try:
            await self.coordinator.client.async_write_timer_range(
                self.programme, time_range, start=start, end=end, days=days
            )
        except OrcaValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_value",
                translation_placeholders={"error": str(err)},
            ) from err
        except OrcaError as err:
            # Some tags may have changed before the error.
            await self.coordinator.async_request_refresh()
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="write_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        await self.coordinator.async_request_refresh()

    def _events(self, start: datetime, end: datetime) -> Iterator[CalendarEvent]:
        """Yield the ranges overlapping start to end, in order.

        The pump's clock is taken to run in Home Assistant's time zone.
        """
        ranges = sorted(self.ranges, key=lambda time_range: time_range.start)
        summary = self.name if isinstance(self.name, str) else self.unique_id or ""
        zone = dt_util.get_default_time_zone()
        # A range of the day before may run past midnight.
        day = start.astimezone(zone).date() - timedelta(days=1)
        while day <= end.astimezone(zone).date():
            midnight = datetime.combine(day, time(), zone)
            for time_range in ranges:
                if catalog.DAYS[day.weekday()] not in time_range.days:
                    continue
                begins = midnight + _offset(time_range.start)
                ends = midnight + _offset(time_range.end)
                if ends <= begins:
                    ends += timedelta(days=1)
                if begins < end and ends > start:
                    yield CalendarEvent(
                        begins,
                        ends,
                        summary,
                        uid=f"{self.unique_id}_range_{time_range.number}",
                        recurrence_id=begins.strftime("%Y%m%dT%H%M%S"),
                        rrule="FREQ=WEEKLY;BYDAY="
                        + ",".join(RRULE_DAYS[weekday] for weekday in time_range.days),
                    )
            day += timedelta(days=1)

    def _used_by(self) -> list[str]:
        """Return the entity IDs of the timer selects set to this programme."""
        registry = er.async_get(self.hass)
        snapshot = self.coordinator.config_entry.runtime_data.coordinator.data
        entry_id = self.coordinator.config_entry.entry_id
        return [
            entity_id
            for definition, slot in self._consumers
            if snapshot.reading(definition, slot).raw == str(self.programme)
            and (
                entity_id := registry.async_get_entity_id(
                    SELECT_DOMAIN,
                    DOMAIN,
                    entity_unique_id(entry_id, definition.key, slot),
                )
            )
        ]


def _offset(clock: str) -> timedelta:
    """Return the time since midnight of "HH:MM"; "24:00" is the next midnight."""
    hours, minutes = clock.split(":")
    return timedelta(hours=int(hours), minutes=int(minutes))
