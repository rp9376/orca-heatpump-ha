# Setting up the dashboard

Instructions for setting up the example dashboard on a Home Assistant that runs this
integration, by hand or by an AI agent. The dashboard is one YAML file with a live
system diagram, gauges, trends and every circuit; built-in cards only, nothing to
install.

## What you need

- The Orca Heat Pump integration installed and set up. The dashboard only shows it.
- An admin account on that Home Assistant.
- One of the files next to this one:
  - [`orca-heat-pump.yaml`](orca-heat-pump.yaml): English headings.
  - [`orca-heat-pump.sl.yaml`](orca-heat-pump.sl.yaml): Slovenian headings.

  On GitHub:
  `https://raw.githubusercontent.com/rp9376/orca-heatpump-ha/main/docs/dashboard/orca-heat-pump.yaml`
  (or `.sl.yaml`).

  Entity names on the cards follow Home Assistant's language either way.

## Rules for an agent

- The heat pump heats a real house. Only create the dashboard; change no settings.
- The mode buttons and dropdowns on the dashboard write to the heat pump at once. Don't
  press them to test anything.
- Don't overwrite an existing dashboard; create a new one.
- When something in these steps doesn't match what you find, stop and ask the owner.

## 1. Match the entity IDs

The file uses the entity IDs of an English Home Assistant whose circuit 1 is called
"Underfloor heating" and circuit 2 "Radiators". On another installation they can
differ:

- In some languages, Slovenian among them, Home Assistant builds entity IDs from the
  translated names, for example `sensor.toplotna_crpalka_temperatura`.
- Circuits take their name from the heat pump's display.
- A second installation of the same entity gets `_2` added.

Match by the unique ID instead; it doesn't change with language or names:

1. List the integration's entities from the entity registry: Settings → Devices &
   services → Entities with the Orca Heat Pump filter, or over the websocket API with
   `{"type": "config/entity_registry/list"}` and `platform == "orca_heatpump"`.
2. Each unique ID is `<config entry ID>_<suffix>`. Strip the config entry ID and the
   underscore, and look the suffix up in the table below.
3. Replace each entity ID in the file with the one found. Replace whole IDs only, never
   as plain text: `binary_sensor.heat_pump_alarm` contains `sensor.heat_pump_alarm`, and
   `climate.radiators` is the start of `climate.radiators_2`. IDs also appear inside the
   diagram's conditions.
4. An entity the table lists but the installation doesn't have is a part the heat pump
   doesn't have: no solar, no second circuit, a direct circuit without a mixing valve.
   Delete the cards that use it, and in the diagram the elements that refer to it.
5. If an entity exists but is disabled, ask the owner before enabling it.

The section headings are plain text, such as "Underfloor heating" and "Radiators".
Rename them to match the circuits if they differ.

| Entity ID in the file | Unique ID suffix | What it is |
|---|---|---|
| **Heat pump** | | |
| `sensor.heat_pump_outdoor_temperature` | `outdoor_temperature` | Outdoor temperature |
| `sensor.heat_pump_temperature` | `hp_temperature` | Temperature of the water leaving the heat pump |
| `sensor.heat_pump_target_temperature` | `hp_target_temperature` | Its target |
| `sensor.heat_pump_outdoor_unit_power` | `outdoor_unit_power` | Outdoor unit power, % |
| `sensor.heat_pump_outdoor_unit_state` | `outdoor_unit_state` | Outdoor unit state |
| `sensor.heat_pump_3_way_valve` | `valve_3way` | 3-way valve position |
| `sensor.heat_pump_active_alarm` | `alarm_code` | Active alarm |
| `binary_sensor.heat_pump_alarm` | `alarm_active` | Alarm on or off |
| `binary_sensor.heat_pump_circulation_pump` | `pump_p0` | Circulation pump |
| `binary_sensor.heat_pump_defrost` | `defrost_active` | Defrost |
| `select.heat_pump_operating_programme` | `operating_programme` | Operating programme |
| `event.heat_pump_alarm` | `alarm_event` | Alarm history |
| **Circuit 1 ("Underfloor heating" in the file)** | | |
| `climate.underfloor_heating` | `circuit1_climate` | Mode and state |
| `sensor.underfloor_heating_flow_temperature` | `circuit1_flow_temperature` | Flow temperature |
| `number.underfloor_heating_flow_temperature_setpoint` | `circuit1_max_flow_heating` | Flow temperature set point |
| `select.underfloor_heating_timer_programme` | `circuit1_timer_programme` | Timer programme |
| `binary_sensor.underfloor_heating_circuit_pump` | `circuit1_circuit_pump` | Circuit pump |
| **Circuit 2 ("Radiators" in the file)** | | |
| `climate.radiators` | `circuit2_climate` | Mode and state |
| `sensor.radiators_flow_temperature` | `circuit2_flow_temperature` | Flow temperature (unavailable without a flow sensor; the card leaves it empty) |
| `number.radiators_flow_temperature_setpoint` | `circuit2_max_flow_heating` | Flow temperature set point |
| `sensor.radiators_mixing_valve_opening` | `circuit2_mixing_valve_position` | Mixing valve opening (mixing circuits only) |
| `select.radiators_timer_programme` | `circuit2_timer_programme` | Timer programme |
| `binary_sensor.radiators_circuit_pump` | `circuit2_circuit_pump` | Circuit pump |
| **Hot water** | | |
| `water_heater.hot_water` | `water_heater` | Water heater |
| `sensor.hot_water_top_temperature` | `dhw_temp_top` | Top temperature |
| `sensor.hot_water_bottom_temperature` | `dhw_temp_bottom` | Bottom temperature |
| `number.hot_water_lower_temperature` | `dhw_setpoint_low` | Lower temperature |
| `select.hot_water_timer_programme` | `dhw_timer_programme` | Timer programme |
| **Solar** | | |
| `sensor.solar_collectors_collector_temperature` | `solar_collector_temperature` | Collector temperature |
| `binary_sensor.solar_collectors_solar_pump` | `solar_pump` | Solar pump |

## 2. Create the dashboard

In the UI: Settings → Dashboards → Add dashboard → New dashboard from scratch. Open it,
then Edit → ⋮ → Raw configuration editor, replace everything with the file, and save.

Over the websocket API, as an admin:

1. `{"type": "lovelace/dashboards/list"}`: pick a `url_path` that isn't taken, such as
   `orca-heat-pump`. It must contain a hyphen.
2. `{"type": "lovelace/dashboards/create", "url_path": "orca-heat-pump", "title":
   "Heat pump", "icon": "mdi:heat-pump-outline", "show_in_sidebar": true,
   "require_admin": false, "mode": "storage"}`
3. `{"type": "lovelace/config/save", "url_path": "orca-heat-pump", "config": <the
   file, parsed from YAML>}`. The comment block at the top of the file isn't part of
   the config.

## 3. Check it

- Every entity ID in the saved config exists: read it back with
  `{"type": "lovelace/config", "url_path": "orca-heat-pump"}` and compare the IDs with
  the states (`get_states`).
- Open the dashboard. No card shows "Entity not available" or a configuration error.
- The diagram shows values on every box that the heat pump has. A circuit without a flow
  sensor leaves its flow line empty, which is expected. Pipes animate only while the
  heat pump produces heat; still pipes when it's idle are correct.
