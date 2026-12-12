"""Tests for OrcaClient against the display emulator."""

import asyncio
from collections.abc import AsyncIterator
from datetime import time
import logging
import socket
from typing import Any

import aiohttp
from aiohttp import web
import pytest

from custom_components.orca_heatpump.client import catalog
from custom_components.orca_heatpump.client.catalog import CATALOG
from custom_components.orca_heatpump.client.client import OrcaClient
from custom_components.orca_heatpump.client.errors import (
    OrcaAuthError,
    OrcaConnectionError,
    OrcaProtocolError,
    OrcaTagError,
    OrcaTimeoutError,
    OrcaTooManyUsersError,
    OrcaValueError,
    OrcaWriteError,
)
from custom_components.orca_heatpump.client.models import (
    CircuitKind,
    Element,
    Kind,
    Reason,
    TagDef,
    TimerRange,
)
from tools.emulator import Emulator, Faults

from .helpers import DUMPS, OURS_HEATING

FLOW = catalog.MAX_FLOW_HEATING


@pytest.fixture
def emulator() -> Emulator:
    """Return an emulator serving our pump while it heats."""
    return Emulator.from_dump(
        DUMPS / OURS_HEATING, writable={"2_Max_VF_MK1", "2_Rezim_MK1"}
    )


@pytest.fixture
async def port(socket_enabled: None, emulator: Emulator) -> AsyncIterator[int]:
    """Serve the emulator on a free local port."""
    del socket_enabled
    runner = web.AppRunner(emulator.app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    yield runner.addresses[0][1]
    await runner.cleanup()


@pytest.fixture
async def client(port: int) -> AsyncIterator[OrcaClient]:
    """Return a client of the emulator."""
    async with aiohttp.ClientSession() as session:
        yield OrcaClient(session, "127.0.0.1", "admin", "admin", port=port, timeout=1)


def logins(emulator: Emulator) -> int:
    """Return how many times the client logged in."""
    return sum(path.startswith("/cgi/login") for path in emulator.requests)


async def test_read_everything(client: OrcaClient, emulator: Emulator) -> None:
    """One login, a few requests, a reading for every catalog tag."""
    snapshot = await client.async_read_definitions(CATALOG)

    assert snapshot.value(catalog.HP_TARGET_TEMPERATURE) == 28.0
    assert snapshot.value(catalog.CIRCUIT_MODE, 1) == "heating"
    assert snapshot.value(catalog.CIRCUIT_PUMP, 1) is True
    assert snapshot.reading(catalog.ROOM_TEMPERATURE, 1).reason is Reason.NOT_CONNECTED
    assert snapshot.reading(catalog.ALARM_ERROR).reason is Reason.UNKNOWN_TAG
    assert logins(emulator) == 1
    assert len(emulator.requests) == 3
    assert client.logged_in


async def test_read_timers(client: OrcaClient, emulator: Emulator) -> None:
    """The five timer programmes come in two requests."""
    before = len(emulator.requests)

    programmes = await client.async_read_timers()

    assert set(programmes) == {1, 2, 3, 4, 5}
    assert [r for r in emulator.requests[before:] if "readTags" in r][2:] == []


async def test_write_timer_range(client: OrcaClient, emulator: Emulator) -> None:
    """A range is written tag by tag, times before days; unchanged tags are skipped.

    On our pump programme 1, range 3 runs 07:00-23:00 on Saturday and Sunday.
    """
    emulator.writable.update(catalog.timer_tags(1, 3))

    await client.async_write_timer_range(
        1, 3, start=time(6, 30), end=time(22), days=("monday", "friday")
    )

    assert emulator.writes == [
        ("2_TIMER_1_Ura_ON_3", 6),
        ("2_TIMER_1_Minute_ON_3", 30),
        ("2_TIMER_1_Ura_OFF_3", 22),
        ("2_TIMER_1_Ponedeljek_3", 1),
        ("2_TIMER_1_Petek_3", 1),
        ("2_TIMER_1_Sobota_3", 0),
        ("2_TIMER_1_Nedelja_3", 0),
    ]
    programme = (await client.async_read_timers())[1]
    assert programme[2] == TimerRange(3, "06:30", "22:00", ("monday", "friday"))


async def test_switch_timer_range_off(client: OrcaClient, emulator: Emulator) -> None:
    """A range switched off loses its days before its times change."""
    emulator.writable.update(catalog.timer_tags(1, 1))

    await client.async_write_timer_range(1, 1, end=time(5), days=())

    assert emulator.writes == [
        *((f"2_TIMER_1_{day}_1", 0) for day in catalog.WEEKDAYS[:5]),
        ("2_TIMER_1_Ura_OFF_1", 5),
    ]
    assert [r.number for r in (await client.async_read_timers())[1]] == [2, 3]


async def test_write_only_given_parts(client: OrcaClient, emulator: Emulator) -> None:
    """Only the given parts of a range are written."""
    emulator.writable.update(catalog.timer_tags(1, 3))

    await client.async_write_timer_range(1, 3, start=time(7, 15))

    assert emulator.writes == [("2_TIMER_1_Minute_ON_3", 15)]


@pytest.mark.parametrize(
    ("programme", "time_range", "kwargs"),
    [
        pytest.param(6, 1, {"days": ()}, id="no_programme_6"),
        pytest.param(1, 0, {"days": ()}, id="no_range_0"),
        pytest.param(1, 3, {"days": ("monday", "funday")}, id="unknown_day"),
        pytest.param(1, 3, {"start": time(6, 30, 15)}, id="seconds"),
        pytest.param(
            1, 3, {"start": time(6), "end": time(7, 0, 0, 1)}, id="microseconds"
        ),
    ],
)
async def test_invalid_timer_range_sends_nothing(
    client: OrcaClient,
    emulator: Emulator,
    programme: int,
    time_range: int,
    kwargs: dict[str, Any],
) -> None:
    """An invalid range or value is refused before any request."""
    emulator.writable.update(catalog.timer_tags(1, 3))

    with pytest.raises(OrcaValueError):
        await client.async_write_timer_range(programme, time_range, **kwargs)

    assert emulator.requests == []


async def test_timer_range_not_writable(client: OrcaClient, emulator: Emulator) -> None:
    """A display that refuses a timer tag stops the write at that tag."""
    with pytest.raises(OrcaWriteError):
        await client.async_write_timer_range(1, 3, start=time(6), days=())

    assert emulator.writes == []


async def test_identity_and_topology(client: OrcaClient) -> None:
    """Firmware, outdoor unit and topology of our pump."""
    identity = await client.async_read_identity()
    topology = await client.async_detect_topology()

    assert identity.firmware == "61 (2016-12-12)"
    assert identity.outdoor_unit == "mitsubishi"
    assert topology.schema == 23
    assert [(c.slot, c.kind, c.room_sensor) for c in topology.circuits] == [
        (1, CircuitKind.DIRECT, False),
        (2, CircuitKind.MIXING, False),
    ]


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"2_Verzija_programa_MESEC": "13"}, id="month_13"),
        pytest.param({"2_Verzija_programa_LETO": ""}, id="year_empty"),
        pytest.param({"2_Verzija_programa_LETO": "2147483647"}, id="year_huge"),
    ],
)
async def test_identity_partial(
    client: OrcaClient, emulator: Emulator, overrides: dict[str, str]
) -> None:
    """Odd or missing firmware parts give a partial identity, not an error."""
    emulator.values |= overrides | {"2_Izbira_Mitsubishi_Fujitsu": ""}

    identity = await client.async_read_identity()

    assert (identity.firmware_build, identity.firmware_date, identity.outdoor_unit) == (
        61,
        None,
        None,
    )


async def test_relogin_when_session_expires(
    client: OrcaClient, emulator: Emulator
) -> None:
    """An expired session is renewed once, transparently."""
    await client.async_read(catalog.HP_TEMPERATURE.refs())
    emulator.expire_sessions()

    snapshot = await client.async_read(catalog.HP_TEMPERATURE.refs())

    assert snapshot.value(catalog.HP_TEMPERATURE) == 30.0
    assert logins(emulator) == 2


async def test_login_is_single_flight(client: OrcaClient, emulator: Emulator) -> None:
    """Concurrent reads share one login, one request at a time."""
    await asyncio.gather(
        *(client.async_read(catalog.HP_TEMPERATURE.refs()) for _ in range(5))
    )

    assert logins(emulator) == 1


@pytest.mark.parametrize(
    ("change", "error"),
    [
        pytest.param({"max_sessions": 0}, OrcaTooManyUsersError, id="too_many_users"),
        pytest.param({"password": "other"}, OrcaAuthError, id="wrong_password"),
    ],
)
async def test_login_errors(
    client: OrcaClient,
    emulator: Emulator,
    change: dict[str, object],
    error: type[Exception],
) -> None:
    """Login failures are typed; the client never sleeps or retries."""
    for name, value in change.items():
        setattr(emulator, name, value)

    with pytest.raises(error):
        await client.async_login()
    assert logins(emulator) == 1


async def test_logout(client: OrcaClient, emulator: Emulator) -> None:
    """Logout frees the session; calling it again is harmless."""
    await client.async_login()
    await client.async_login()
    assert len(emulator.sessions) == 1

    await client.async_logout()
    await client.async_logout()

    assert not emulator.sessions
    assert not client.logged_in
    assert sum(p.startswith("/cgi/logout") for p in emulator.requests) == 1


async def test_logout_never_raises(client: OrcaClient, emulator: Emulator) -> None:
    """A failing logout still forgets the token."""
    await client.async_login()
    emulator.faults = Faults(http_status=503)

    await client.async_logout()

    assert not client.logged_in


async def test_missing_records_are_requested_again(
    client: OrcaClient, emulator: Emulator
) -> None:
    """Records missing from a response are re-read in the same poll."""
    emulator.faults.drop_tags_once = {"2_Poti1", "2_Temp_Zunanja"}

    snapshot = await client.async_read_definitions(
        [catalog.HP_TEMPERATURE, catalog.OUTDOOR_TEMPERATURE, catalog.PUMP_P0]
    )

    assert snapshot.value(catalog.HP_TEMPERATURE) == 30.0
    assert snapshot.value(catalog.OUTDOOR_TEMPERATURE) == 7.8
    assert sum(p.startswith("/cgi/readTags") for p in emulator.requests) == 2


async def test_stale_values(client: OrcaClient, emulator: Emulator) -> None:
    """A lost record keeps its value for two polls, marked stale, then goes."""
    refs = catalog.HP_TEMPERATURE.refs() + catalog.ROOM_TEMPERATURE.refs()
    await client.async_read(refs)
    emulator.faults.drop_record_rate = 1.0

    readings = [
        (await client.async_read(refs)).reading(catalog.HP_TEMPERATURE)
        for _ in range(3)
    ]

    assert [(r.value, r.stale) for r in readings] == [
        (30.0, True),
        (30.0, True),
        (None, False),
    ]
    assert readings[2].reason is Reason.NO_RESPONSE


async def test_unknown_option_logged_once(
    client: OrcaClient, emulator: Emulator, caplog: pytest.LogCaptureFixture
) -> None:
    """An unknown enum value reads as None and is logged only once."""
    emulator.values["2_Rezim_MK1"] = "9"

    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            snapshot = await client.async_read(catalog.CIRCUIT_MODE.refs())

    assert snapshot.reading(catalog.CIRCUIT_MODE, 1).reason is Reason.UNKNOWN_OPTION
    assert caplog.text.count("Unknown value 9 of 2_Rezim_MK1") == 1


@pytest.mark.parametrize(
    ("faults", "error", "match"),
    [
        pytest.param(Faults(delay=2), OrcaTimeoutError, "no answer", id="timeout"),
        pytest.param(
            Faults(disconnect=True),
            OrcaConnectionError,
            "cannot reach",
            id="disconnect",
        ),
        pytest.param(
            Faults(http_status=408), OrcaProtocolError, "too large", id="http_408"
        ),
        pytest.param(
            Faults(http_status=503), OrcaProtocolError, "HTTP status 503", id="http_503"
        ),
        pytest.param(
            Faults(malformed_body=True), OrcaProtocolError, "malformed", id="malformed"
        ),
        pytest.param(
            Faults(whole_error="E_FAIL"), OrcaProtocolError, "E_FAIL", id="whole_error"
        ),
    ],
)
async def test_read_errors(
    client: OrcaClient,
    emulator: Emulator,
    faults: Faults,
    error: type[Exception],
    match: str,
) -> None:
    """Transport and protocol failures surface as typed errors."""
    await client.async_login()
    emulator.faults = faults

    with pytest.raises(error, match=match):
        await client.async_read(catalog.HP_TEMPERATURE.refs())


async def test_unreachable(socket_enabled: None) -> None:
    """A closed port is a connection error."""
    del socket_enabled
    async with aiohttp.ClientSession() as session:
        client = OrcaClient(session, "127.0.0.1", "admin", "admin", port=1, timeout=1)

        with pytest.raises(OrcaConnectionError):
            await client.async_login()


async def test_write(client: OrcaClient, emulator: Emulator) -> None:
    """A write is sent once and read back."""
    await client.async_write(FLOW, 1, 30.5)

    assert emulator.writes == [("2_Max_VF_MK1", 305)]
    assert (await client.async_read(FLOW.refs())).value(FLOW, 1) == 30.5


async def test_write_unchanged_is_skipped(
    client: OrcaClient, emulator: Emulator
) -> None:
    """Writing the current value sends nothing (flash wear, R10)."""
    await client.async_write(FLOW, 1, 28.0)

    assert emulator.writes == []
    assert not any(p.startswith("/cgi/writeTags") for p in emulator.requests)


async def test_invalid_write_sends_nothing(
    client: OrcaClient, emulator: Emulator
) -> None:
    """Validation happens before any request."""
    with pytest.raises(OrcaValueError):
        await client.async_write(FLOW, 1, 99.0)

    assert emulator.requests == []


@pytest.mark.parametrize(
    ("definition", "slot", "value", "error", "match"),
    [
        pytest.param(FLOW, 2, 30.0, OrcaWriteError, "E_WRITEFORBIDDEN", id="forbidden"),
        pytest.param(
            TagDef(
                key="gone",
                element=Element.SYSTEM,
                kind=Kind.BOOL,
                tag="2_Gone",
                writable=True,
            ),
            None,
            True,
            OrcaTagError,
            "not readable",
            id="unknown_tag",
        ),
    ],
)
async def test_write_rejected(
    client: OrcaClient,
    definition: TagDef,
    slot: int | None,
    value: float | bool,
    error: type[Exception],
    match: str,
) -> None:
    """Writes the display refuses raise and change nothing."""
    with pytest.raises(error, match=match):
        await client.async_write(definition, slot, value)


async def test_write_not_taking_effect(client: OrcaClient, emulator: Emulator) -> None:
    """A write the controller ignores is caught by the read-back."""
    emulator.faults.ignore_writes = True

    with pytest.raises(OrcaWriteError, match="reads '280' after writing 300"):
        await client.async_write(FLOW, 1, 30.0)


@pytest.mark.parametrize(
    "response",
    [
        pytest.param("#{tag}\tS_OK\n", id="status_only"),
        pytest.param("1\n#S_OK\n", id="login_style"),
        pytest.param("", id="empty"),
        pytest.param("something else entirely", id="unexpected"),
    ],
)
async def test_write_response_form_does_not_matter(
    client: OrcaClient, emulator: Emulator, response: str
) -> None:
    """The form of a write response isn't known yet; the read-back decides."""
    emulator.faults.write_response = response

    await client.async_write(FLOW, 1, 30.0)

    assert emulator.values["2_Max_VF_MK1"] == "300"


async def test_close_prevents_new_login(client: OrcaClient, emulator: Emulator) -> None:
    """After closing, a late refresh can't open a session nobody logs out."""
    await client.async_login()

    await client.async_close()
    logins = sum("login" in request for request in emulator.requests)

    with pytest.raises(OrcaConnectionError, match="closed"):
        await client.async_read(catalog.HP_TEMPERATURE.refs())
    assert sum("login" in request for request in emulator.requests) == logins
    assert emulator.sessions == {}


async def test_outage_clears_stale_values(
    client: OrcaClient, emulator: Emulator
) -> None:
    """A record missing right after an outage has no value from before it."""
    refs = list(catalog.HP_TEMPERATURE.refs())
    await client.async_read(refs)

    emulator.faults = Faults(http_status=503)
    with pytest.raises(OrcaProtocolError):
        await client.async_read(refs)

    emulator.faults = Faults(drop_record_rate=1.0)
    reading = (await client.async_read(refs)).reading(catalog.HP_TEMPERATURE)
    assert reading.value is None
    assert reading.reason is Reason.NO_RESPONSE


async def test_password_never_in_errors(socket_enabled: None) -> None:
    """Aiohttp's message holds the URL; the login URL holds the password."""
    del socket_enabled

    async def not_http(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(b"this is not http\r\n\r\n")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(not_http, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        async with aiohttp.ClientSession() as session:
            client = OrcaClient(session, "127.0.0.1", "admin", "S3cret-pw", port=port)
            with pytest.raises(OrcaConnectionError) as err:
                await client.async_login()
    finally:
        server.close()

    assert "S3cret-pw" not in str(err.value)
    assert err.value.__cause__ is None
    assert err.value.__suppress_context__


async def test_host_name_keeps_clients_apart(
    socket_enabled: None, emulator: Emulator
) -> None:
    """Without a cookie jar, one client's login doesn't take over another's."""
    del socket_enabled
    runner = web.AppRunner(emulator.app)
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", 0).start()
    port = runner.addresses[0][1]
    try:
        async with aiohttp.ClientSession(
            cookie_jar=aiohttp.DummyCookieJar(),
            connector=aiohttp.TCPConnector(family=socket.AF_INET),
        ) as session:
            first = OrcaClient(session, "localhost", "admin", "admin", port=port)
            await first.async_read(catalog.HP_TEMPERATURE.refs())
            logins = sum("login" in request for request in emulator.requests)

            second = OrcaClient(session, "localhost", "admin", "admin", port=port)
            await second.async_read(catalog.HP_TEMPERATURE.refs())
            await second.async_close()
            await first.async_read(catalog.HP_TEMPERATURE.refs())

            assert (
                sum("login" in request for request in emulator.requests) == logins + 1
            )
            assert len(emulator.sessions) == 1
            await first.async_close()
    finally:
        await runner.cleanup()
