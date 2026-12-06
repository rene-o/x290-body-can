# X290 body CAN map — Citroën Jumper 2018 (Ducato / Boxer platform)

**Bus:** body CAN on the OBD socket, pin 6 (CAN-H) / pin 14 (CAN-L), **50 kbit/s, 29-bit extended IDs**.
42 frame IDs seen. The bus wakes with a door or the key fob and sleeps about 55 s after key-off.

**Vehicle:** 2018 Citroën Jumper L4 (X290 platform, shared with the Fiat Ducato and Peugeot Boxer),
manual gearbox, cruise control, Start&Stop, rear air suspension. Other model years, trims and the
Fiat/Peugeot versions may differ. Please report what you see on yours (see CONTRIBUTING.md).

**Method:** listen-only logger (`firmware/`), daily captures, `tools/survey.py` to list every bit that
flips rarely, then *marked tests*: do something in the van at a noted time and find the bit that
flipped at that moment. Analog values were checked against OBD-II PIDs from the same drives.

Byte numbering: `b0` is the first data byte. IDs are written without the `0x` and without the
extended-ID flag (`2214000` = 29-bit `0x02214000`).

**Status:** **confirmed** = marked test on the vehicle, or exact match against OBD / the dash;
**likely** = strong, consistent pattern but no dedicated test yet.

## Decoded

| Signal | Frame / bytes | Scaling | Status |
|---|---|---|---|
| Ignition | 8014000 b0 | 0x40 = on | confirmed |
| Doors | 6214000 b1 | driver 0x04, passenger 0x08, sliding 0x30, rear 0x40; 0x00 = all closed | confirmed |
| Handbrake | 6214000 b0 | 0x20 = on (meaningful with ignition on only) | confirmed |
| Handbrake telltale | 6314003 b0 | 0x20 = on; 0xA2 for ~4 s at key-on (lamp check) | confirmed |
| Driver seatbelt | 621401A b2 | 0x01 = unbuckled | confirmed |
| Brake pedal | 2214000 b0 | 0x80 = pressed | likely (only while slowing or held at a stop) |
| Brake pedal (copy) | 6264000 b4 | 0x01, same timing as 2214000 b0 | likely |
| Key fob | 2294000 b5/b6 | short pulse per press: b5 0x80 lock, b5 0x08 unlock (cab), b6 0x80 unlock (rear/sliding, 2nd press) | confirmed |
| Headlights | 2214000 b1 | 0x68 low beams, 0x10 high beam | confirmed |
| Rear fog light | 2214000 b1 | 0x02 (0x6A together with low beams) | confirmed |
| Indicators / hazards | 2214000 b2 | 0x40 left, 0x20 right, 0x60 hazards; blink ~0.34 s; hazards also with key off | confirmed |
| Heated rear window | 2214000 b2 | 0x08 = on | confirmed |
| Number-plate lamp fault | 2214000 b4 | 0x08, set ~8 s after the lights switch on (dash shows "Check number plate light") | confirmed |
| Reverse / rear parking sensors | 6314018 b0, b3 | b0 ≠ 0xC0 = sensors active (reverse; appears ~1–1.5 s after selecting it); b3 obstacle step 0x0F far … 0x05 near | confirmed |
| Road speed | 4394000 b0–1 | (b0 << 8 \| b1) / 16 km/h (~0.5 % above OBD speed) | confirmed vs OBD (r 0.999) |
| Road speed (copy) | 4214006 b2–3 | /16 km/h; b4, b6 counters | confirmed vs OBD |
| Engine rpm | 4214001 b6 | × 32 (resolution 32 rpm; b5 is **not** the low byte here, unlike the X250) | confirmed vs OBD (r 0.95–0.99) |
| Coolant temperature | 4214001 b3 | b3 − 40 °C | confirmed vs OBD (r 0.999, 20–102 °C) |
| Engine load / torque | 4214001 b4 | 0–45, follows boost, load and airflow (r 0.92–0.97) | likely, scale unknown |
| Outside temperature | 63D4000 b0 | b0 / 2 − 40 °C | confirmed vs OBD ambient (±0.7 °C) |
| Supply voltage | 63D4000 b1 | ~75–78 engine off, 85–87 charging (≈ × 0.16 V?); dips for ~1 s on washer and horn | likely, scale unproven |
| Cruise set speed | A014003 b0 | km/h in true-speed units (the dash shows 6–7 km/h more); 0xFF = off | confirmed |
| Cruise engaged | A014003 b1 0x20 / 4294001 b3 0x04 | cleared while paused (brake/cancel), set again on resume | confirmed |
| Shift-up arrow on dash | 4294001 b3 | 0x02 | likely |
| Start&Stop enabled | 6314000 b6 | 0x04 = switched on | confirmed |
| Rear air suspension level | 631401B b0 | high nibble: 0 nominal, 1/2/3 = +1…+3, 6/7/8 = −1…−3; b1 0x80 pulses on each step; low nibble 0x08 unknown | confirmed |
| Odometer | C054003 b1–3 | (b1 & 0x0F) << 16 \| b2 << 8 \| b3 km | confirmed vs dash |
| Instant consumption | C054003 b0 + b1 high nibble | 3 BCD digits, L/100 km × 10 ("133" = 13.3); floor 2.0 when coasting | confirmed vs dash |
| Range | C054003 b4–5 | (b4 & 0x7F) << 8 \| b5 km; b4 0x80 = engine not running | confirmed (before/after a fill) |
| Fuel level | 6214000 b5 | % of tank (90 L here); 0 for ~1 s after key-on = not ready | confirmed (fill: 45 % → 100 % for 50.5 L) |
| Dash clock | C214003 b0–5 | BCD HH MM DD MM YY YY — the clock as set on the dash, not UTC | confirmed |
| km countdown | 6254000 b1–2 | −1 per km; 0xFFFF until ready | likely the service indicator |
| VIN | 3254000 | b0 = part 0…2, b1–7 ASCII (3 frames give the 17 characters) | confirmed |
| Radio / infotainment | 6314024 b2 (+ E094024 wake) | 0x30 ignition on, 0x10 key-off standby, 0x20 radio on with key off | likely; radio-off not seen |

## Gear (computed — not on the bus)

The bus carries **no gear number** (manual gearbox). Compute it from road speed (`4394000`) and rpm
(`4214001` b6 × 32): **ratio = rpm ÷ km/h**, then take the nearest gear below if it is within ~5 %.
Medians from 651,000 CAN samples (10–13 Nov 2026, mixed mountain, country and motorway driving):

| Gear | rpm per km/h | km/h per 1000 rpm | spread (1 σ) | samples |
|---|---|---|---|---|
| 1 | 151.7 | 6.6 | 1.6 % | 19,077 |
| 2 | 79.1 | 12.6 | 1.3 % | 57,767 |
| 3 | 48.2 | 20.8 | 0.8 % | 110,659 |
| 4 | 32.1 | 31.2 | 0.6 % | 196,220 |
| 5 | 24.5 | 40.8 | 0.5 % | 145,968 |
| 6 | 21.6 | 46.3 | 0.5 % | 110,977 |

Ignore samples below ~15 km/h or ~900 rpm, and expect a few wrong values during gear changes and with the
clutch down. Against an OBD-based gear estimate this agreed 97–98 % of the time (~9,400 samples). These are
our van's ratios (2018 Jumper, 6-speed manual, 225/75 R16C tyres): another engine, gearbox or tyre size
shifts them. The table above was measured with rpm as b6 × 32 + 16 (middle of the 32 rpm step).

## Not decoded yet (good candidates for marked tests)

| Frame / bits | What was seen |
|---|---|
| 6284000 b0 0x10 | Two short blips while driving ~88 km/h around a windscreen-washer use; 3 washer + 2 horn presses when parked did NOT set it (wiper after-wash sweep?) |
| 63D4000 b3 0x08/0x10/0x40 | Changes a few times a day, at key-on/off and sometimes while parked |
| 6314000 b0 0x40 | ~2 s at engine start (starter?) |
| 6314024 b1 0x40, b2 | Changes at key-on and occasionally |
| 621401A b0 0x80 | A few times per drive. Not the passenger belt (not wired on this van) |
| 6254000 b0 | 0x80 / 0x04 / 0x40 flags at key-on |
| 4394100 b0–6 | Busy; b0 centred on 0x80 (lateral acceleration / steering angle?) |
| 4214001 b5, 4214006 b5/b7 | Busy, no OBD match yet |
| A354003, A3D4003 | Slow counters (module running time?) |
| A094005, A114000 | Random-looking 2 bytes at each wake — probably the immobiliser handshake (deliberately not decoded) |
| E094xxx, 1E114xxx | Network management / module identification (constant) |

## Not on this bus (tested)

Washer and horn (only a supply-voltage dip), the Trip button on the wiper stalk, Trip A/B figures,
the dash central-lock button and the driver-door lock button, interior lock state, bonnet, door
windows, gear number (manual box; see "Gear (computed)" above). Clutch pedal: nothing with the engine
off — retry with it running.

## Same layout as the 2009 X250

The X250 body CAN (11-bit IDs, also 50 kbit/s on OBD 6/14) documented in
[danderik88/fiat-ducato-x250-wican](https://github.com/danderik88/fiat-ducato-x250-wican) uses the
**same byte layout** for several frames, so Fiat seems to have kept the payloads and moved to 29-bit IDs:

| X250 (11-bit) | X290 (29-bit) | Shared content |
|---|---|---|
| `0x180` | `2214000` | b0 0x80 brake, b1 lights (fog 0x02), b2 0x40/0x20 indicators |
| `0x281` | `4214001` | b3 coolant − 40 °C, b6 rpm high byte (X250: (b6·256 + b5) / 8; on the X290 b5 is something else, so use b6 × 32) |
| `0x286` | `4394000` | speed / 16 km/h (X250 uses b2–3, X290 b0–1) |

If you have an X250 or a newer (2021+) Ducato, comparing IDs against this table is a quick start.

## Sample capture

`samples/2026-11-13-marked-tests.csv.gz` — 18 minutes, parked, ~102,000 frames (VIN, immobiliser and
module-identification frames removed). Marked tests in it (UTC): hazards from the start; ignition on 15:25:36; heated rear
window 15:26:17–15:26:58; sliding and passenger doors 15:29:57–15:30:42; rear fog light
15:34:18–15:34:48; Start&Stop on 15:34:57, off 15:36:07; rear suspension up/down steps
15:37:57–15:40:43. Try `python3 tools/decode.py samples/2026-11-13-marked-tests.csv.gz`.
