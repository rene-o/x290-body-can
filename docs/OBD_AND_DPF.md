# Standard OBD on the X290 — and watching the DPF without a dealer tool

Observed on the same 2018 Citroën Jumper (Euro 6 diesel with AdBlue/SCR) through a cheap Bluetooth
ELM327 adapter (v2.2 clone), standard **Mode 01 only**: no proprietary requests, no clearing, no
actuator tests. Other engines and model years will differ. Please report yours.

## What the engine ECU answers

One ECU answers, at **29-bit address `18DAF110`** (replies `18DAF110 …`; tools that expect 11-bit
`7E8` need to show headers or accept 29-bit). Advertised Mode 01 PIDs:

```
01 04 05 0B 0C 0D 0F 10 11 1C 1F 21 23 2C 2D 30 31 33 3C 42 46 49 4A 4C 4D 4E 5D 71 7A 83 88 8C
```

Support bitmaps: `00`=983B8013, `20`=A019A011, `40`=44DC0009, `60`=00008041, `80`=21100000 (no `A0`).

Useful ones for DPF/SCR watching:

| PID | What | Notes |
|---|---|---|
| `7A` | DPF differential pressure, bank 1 | signed 16-bit B/C ÷ 100 = kPa; inlet/outlet absolute subfields **not** supported |
| `3C` | Catalyst temperature bank 1 sensor 1 | the best exhaust-temperature proxy available; its position relative to the DPF is not documented |
| `10` | Mass airflow | g/s |
| `33` | Barometric pressure | kPa (matters at altitude) |
| `83` | NOx sensor | only bank 1 sensor 1, so no SCR efficiency calculation |
| `88` | SCR inducement system | current state + history (low-reagent km per 10,000 km block). **Not** the AdBlue level |
| `23` | Fuel rail pressure | |
| `01` | MIL, DTC count, monitor readiness | PM filter and NOx/SCR monitors reported |

**Not available over standard OBD here** (save yourself the search): fuel rate (`5E`), AdBlue tank level
(`85`), aftertreatment / regeneration status (`8B`), exhaust gas temperatures (`78`/`79`), DPF temperatures
(`7C`), soot mass, distance since last regeneration. They may exist in manufacturer diagnostics; we didn't
go there.

The missing fuel rate is why the method below takes fuel consumption from the **body CAN** (dash instant
consumption, `C054003`, see CAN_SIGNALS.md) instead.

## 1. A DPF loading trend from standard PIDs

ΔP across the filter rises with soot, but also with exhaust flow and temperature. Divide those out:

```
exhaust_flow = MAF[g/s] × (T_cat[°C] + 273.15) / 273.15 × 101.325 / baro[kPa]
index        = ΔP[kPa] / exhaust_flow × 1000
```

Only use samples with the engine warm (coolant ≥ 80 °C), moving ≥ 40 km/h and MAF ≥ 30 g/s, and judge on
the **median of many samples** (we use the last ~150), never single readings: individual values scatter
±30 %.

On our van:
- **~30** after weeks of motorway driving (our "clean" reference; median of 2,312 samples). That's clean
  for this van, not a new filter.
- It rose to **~44** after a week of country roads at 58–72 km/h median speed.
- One 39-minute fast motorway drive (6th gear, 103–112 km/h, catalyst median 432 °C, peak 592 °C) brought
  it from **38.2 to 29.7**.
- After hot events ≥ 15 min the index fell by a median of 14 % (6 of 9 events).
- Our own thresholds: **> +25 %** over the reference = "loading, give it a long fast drive";
  still **> +50 % after a long hot drive** = "mention at a workshop". These are this van's first
  calibration, not manufacturer limits.

Check: in 30-minute windows the raw ΔP/MAF correlated with catalyst temperature (r = 0.51); the corrected
index hardly did (r = 0.09). The fitted ΔP intercept was slightly negative (−0.6 … −0.1 kPa), so there is
no sensor offset inflating it at low flow.

## 2. Spotting a regeneration: heat **and** extra fuel

The catalyst temperature alone isn't enough: ordinary motorway cruising in 6th already runs at
~430–450 °C. A regeneration, however, burns **extra fuel that gives no torque**. So:

1. **Fuel now:** dash instant consumption from the body CAN (L/100 km) × OBD speed ÷ 100 = L/h.
   Only while moving > 30 km/h, not coasting (the dash's floor of 2.0 L/100 km), engine load 10–80 %.
2. **Normal fuel:** the median L/h of earlier samples **with a cool catalyst (< 400 °C)** in the same
   bin of load (10 % steps) × rpm (250 rpm steps), at least 8 samples per bin, and keep learning.
3. **Excess** = 3-minute median of (fuel now ÷ normal fuel).
4. **Regeneration (fuel-confirmed):** catalyst hot (≥ 350 °C for 10 min, or ≥ 420 °C for 4 min) **and**
   excess **≥ 1.15 for ≥ 3 minutes**.

Evidence from three days of driving: median excess by catalyst temperature: < 300 °C **0.93**,
300–400 °C **1.01**, 400–450 °C **1.12**, 450–500 °C **1.18**, > 500 °C **1.26**. One clear event
lasted ~43 minutes. In its hottest 10 minutes (90 km/h, ~50 % load, catalyst 520–557 °C) it burned
**+20–29 % fuel every minute**, while the same speed and load at 390 °C earlier that day gave +0–4 %. Raw ΔP/MAF dropped from 10–11.5 to 5.9 over the
same stretch. A 3-minute excess ≥ 1.15 never happened with a cool catalyst.

**Limits:** above 80 % load there is too little "normal" data to compare with, and a hard climb alone
burns more, so a regeneration during a long climb can't be confirmed by fuel. That's still "probably" on
temperature alone. This is evidence, not the ECU's own regeneration flag.

## What we learned for driving (this van)

- Regenerations happen by themselves in 5th at ~95 km/h and even in 4th at ~63 km/h (catalyst 445–588 °C):
  you don't need 6th or the motorway for the ECU to start one.
- Slow country roads load the filter faster than it cleans. When the index reads "loading", 20–30 minutes
  steady at 110–115 km/h (6th, > 2000 rpm) brought it back to the reference.

## Bluetooth ELM327 notes

- Our BLE clone needed a forced LE connection (BlueZ `gatttool`), and a disconnect could leave it in a
  state that broke the next reads. We re-send the setup on every connect: `ATZ`, `ATE0`, `ATL0`, `ATS0`, `ATH1` (headers on), `ATCAF1`, `ATSP0`.
- Only one client at a time: use a lock if more than one program polls the adapter.
- The adapter handles CAN flow control for multi-frame replies (`71`, `7A`, `83`, `88`, `8C` are multi-frame
  here).
