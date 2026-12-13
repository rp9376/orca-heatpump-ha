# Weekly timers: what the pump has, and what the branch does (branch `timers`, experimental)

**Status: parked (2026-12-13).** It works and is tested against the emulator, and
reading works on the real pump. The user found editing confusing: the calendars only
show the timers, and changing a range means a YAML action with programme and range
numbers. No timer was ever written to the real pump. To pick it up again: see
"Where to go next" at the end.

## What the pump stores

Five timer programmes, shared by everything that uses a timer. Each has three ranges.
A range is a start time, an end time and seven day flags, all plain integers:

| Tag | Meaning | Values |
|---|---|---|
| `2_TIMER_<p>_Ura_ON_<r>`, `2_TIMER_<p>_Minute_ON_<r>` | start | 0–23, 0–59 |
| `2_TIMER_<p>_Ura_OFF_<r>`, `2_TIMER_<p>_Minute_OFF_<r>` | end | 0–23, 0–59 |
| `2_TIMER_<p>_<Ponedeljek…Nedelja>_<r>` | on Monday … Sunday | 0 or 1 |

`p` is 1–5 and `r` is 1–3: 15 ranges, 165 tags. A range with no day ticked is unused,
whatever its times say; the display shows unused ranges as 00:00–00:00.

Each consumer picks one programme, or "24 hours" (0):

| Consumer | Tag | Inside a range | Outside |
|---|---|---|---|
| Circuit 1, 2, 3 | `2_Izbira_TIMERJA_MK1`, `_MK2`, `_MK3` | higher regime | lower regime: lower setpoints, or off |
| Hot water | `2_Izbira_TIMERJA_SV` | higher temperature | lower temperature |
| Buffer tank | `2_Izbira_TIMERJA_ZALOG` | not in the manuals | |
| Quiet mode | `2_Izbira_TIMERJA_TISJE` | not in the manuals | |

So "the timers are organised weirdly" mostly means the programmes are a shared pool:
editing programme 2 changes every consumer that uses programme 2.

On the tested pump (dump of 2026-10-31, may have changed since): circuit 1 uses
programme 2 (08:00–18:00 every day), circuit 2 programme 5 (16:00–18:00 every day), hot
water programme 4 (11:00–23:00 every day); programmes 1 and 3 have ranges but nobody
uses them.

## What the branch does

### Show: one calendar per programme

Five calendar entities on the Heat pump device, "Timer programme 1" … "5"
(`calendar.py`):

- Each used range is a weekly repeating event (with an `rrule`, so the calendar panel
  says "repeats weekly on …"). Event summary: the calendar's name.
- A range whose end is not after its start runs into the next day: 22:00–06:00 on
  Monday is Monday 22:00 to Tuesday 06:00, and start = end is a whole day. That is the
  usual controller logic but not verified (question 2).
- The calendar is on while one of its ranges runs, so automations can follow it.
- Attributes: `schedule` (the used ranges, each with its number 1–3) and `used_by`
  (entity IDs of the timer selects set to this programme). The calendars are set up
  after the other platforms, so the selects are registered when `used_by` is built.
- Unavailable when the programme didn't decode or the last poll failed.
- The pump's clock is taken to be in Home Assistant's time zone.

The timer coordinator now reads every 10 minutes instead of every hour, so changes
made on the display show sooner; it is still two requests.

### Edit: one action

`orca_heatpump.set_timer_range` (`services.py`), an entity action on these calendars:

- `range` (1–3, required)
- `start`, `end` (times, whole minutes), `days` (`mon` … `sun`, as in Home
  Assistant's time condition); at least one of them. Left out = unchanged; `days: []`
  switches the range off.

`OrcaClient.async_write_timer_range` checks every value first (hours 0–23, minutes
0–59, days on/off: catalog entries in `TIMER_RANGE_TAGS`), then writes tag by tag
through `async_write`: unchanged tags are skipped, each write is read back. Times go
before days, so a range that gets days runs with its new times at once; a range that
loses all its days loses them first. A refused write stops at that tag and the
programmes are read again either way.

Editing in the calendar itself (drag an event, the event dialog) is left out: the
dialog offers dates, end dates, monthly and yearly repeats and "this event only",
which the pump can't store and would each need refusing.

### Not done

One entity per range field: 15 ranges × (2 times + 7 days) = 135 entities. Too many to
be usable.

## Open questions, to check on the real pump

1. **Does writing the `2_TIMER_*` tags take effect?** The display edits through its own
   scratch tags and copies them into the controller tags on confirm; the programme
   selection page does exactly that, and writing `2_Izbira_TIMERJA_*` directly works
   (Phase 6). The range editor is probably the same. Test on a programme no consumer
   uses, then put it back.
2. **Ranges that cross midnight** (start after end, such as 22:00–06:00): does Monday
   mean Monday 22:00 to Tuesday 06:00? The display allows them; three exist on the tested
   pump, all with no days ticked. Needs a test where the result is visible without
   heating anything that matters.
3. **Does the display show a change made from Home Assistant** at once, or only after
   leaving the menu?
4. **The pump's clock** is separate from Home Assistant's. The calendar assumes they
   agree; a drift shows as ranges starting early or late.

## Where to go next

- The reading side (calendars) is the easy part and could ship on its own.
- Editing needs a UI people understand, not an action. Ideas: a dashboard card with a
  time picker and day boxes per range, or entities only for the programmes in use.
  Either way, test the first write on a programme nothing uses (questions 1 and 3)
  with the user present.
