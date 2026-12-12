# Weekly timers: what the pump has, and a proposal (branch `timers`, experimental)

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

## What the integration does today

A second coordinator reads the 165 tags once an hour. Each timer-programme select shows
the selected programme's ranges in a `schedule` attribute; diagnostics hold all five.
Nothing is editable.

## Proposal

### Show: one calendar per programme

Five calendar entities on the Heat pump device, "Timer programme 1" … "5":

- Each used range is a weekly repeating event, such as "08:00–18:00" on Mon–Fri.
- The calendar is on while one of its ranges is running, so automations can follow it.
- An attribute lists who uses it: "Underfloor heating, Hot water".
- Home Assistant's calendar panel and the built-in calendar card show the week at a
  glance, with no custom card.

### Edit: one action

`orca_heatpump.set_timer_range`, with:

- programme (1–5)
- range (1–3)
- start and end (times)
- days (Monday … Sunday; none makes the range unused)

It maps one to one onto what the pump stores, so there is nothing to translate and
little to get wrong. It works from the action editor, scripts, automations and a
dashboard button. It writes the range's 11 tags in one request through
`OrcaClient.async_write` (catalog-declared, range-checked, read back), then refreshes
the timers.

Editing in the calendar itself (drag an event, the event dialog) is possible later. It
is left out at first: the dialog offers dates, end dates, monthly and yearly repeats and
"this event only", which the pump can't store and would each need refusing.

### Not proposed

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
