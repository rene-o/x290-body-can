# X290 body CAN — Fiat Ducato / Citroën Jumper / Peugeot Boxer

A decoded map of the **body CAN bus** of the X290 van platform (Ducato, Jumper and Boxer from 2014),
plus a **listen-only ESP32 logger** and the small Python tools used to find the signals.

Found on a 2018 Citroën Jumper campervan by logging the bus for weeks and doing marked tests
("I switched the fog light on at 17:34:18"). As far as we know, no one had published this map before.
The bus is easy to reach (OBD socket pins 6/14) and carries doors, ignition, key fob, lights,
indicators, handbrake, seatbelt, speed, rpm, coolant, outside temperature, fuel level, range,
odometer, cruise control, reverse/parking sensors and more. That's useful for camper automation,
Home Assistant, dash displays, alarms or trip logging. Combined with standard OBD, it even shows when
the **DPF regenerates** ([docs/OBD_AND_DPF.md](docs/OBD_AND_DPF.md)).

**→ The map: [docs/CAN_SIGNALS.md](docs/CAN_SIGNALS.md)**

## What's here

| Path | What |
|---|---|
| `docs/CAN_SIGNALS.md` | Decoded signals with scaling and evidence; undecoded candidates; X250 comparison |
| `docs/OBD_AND_DPF.md` | Which standard OBD PIDs the engine ECU answers (and which not), a DPF loading index, spotting regenerations from heat + extra fuel |
| `docs/WIRING.md` | How to connect an ESP32 + CAN transceiver to the OBD socket |
| `firmware/x290_can_logger/` | Arduino sketch for ESP32 / ESP32-S3; **listen-only**; USB serial and/or Wi-Fi TCP stream; phone page for marked tests |
| `tools/record.py` | Stream → daily CSV files |
| `tools/decode.py` | Frames → named signals (library + command line) |
| `tools/survey.py` | Every ID / byte / rarely-flipping bit in a capture, for finding new signals |
| `samples/` | 18 minutes of real bus traffic with marked tests (VIN, immobiliser and module-ID frames removed) |

## Quick start

Without hardware, try the decoder on the sample:

```sh
python3 tools/decode.py samples/2026-11-13-marked-tests.csv.gz | grep -E "fog|door|suspension"
python3 tools/survey.py samples/2026-11-13-marked-tests.csv.gz | less
```

With hardware:

1. Wire an ESP32 and a 3.3 V CAN transceiver to the OBD socket ([docs/WIRING.md](docs/WIRING.md)).
2. `cp firmware/x290_can_logger/secrets.example.h firmware/x290_can_logger/secrets.h`, fill in Wi-Fi
   (or leave it empty for USB only), then build with the Arduino IDE or `arduino-cli`
   (ESP32 Arduino core 3.x; boards `esp32:esp32:nodemcu-32s` or `esp32:esp32:esp32s3:CDCOnBoot=cdc`).
3. `python3 tools/record.py --serial /dev/ttyACM0` (or `--tcp x290-canlog.local:2323`).
4. `python3 tools/decode.py captures/<today>.csv`, or pipe the live stream into it.

## Safety

- The firmware puts the CAN controller in **listen-only mode**: it never transmits, not even ACK or
  error frames. Keep it that way on a vehicle you drive. Nothing in this project sends frames.
- The immobiliser handshake frames are deliberately not decoded and are removed from the sample.
- Don't power the logger from OBD pin 16 permanently without a proper supply: it is always live and
  will slowly drain the starter battery.
- Everything here is observation from one van. Use it at your own risk; don't build anything
  safety-relevant on it.

## Related work

- [danderik88/fiat-ducato-x250-wican](https://github.com/danderik88/fiat-ducato-x250-wican) — X250 (2009)
  body CAN, 11-bit IDs; several payloads match ours byte for byte (see the map).
- [tnsozcan/ducato-2023-can-dashboard](https://github.com/tnsozcan/ducato-2023-can-dashboard) — 2023
  Ducato instrument cluster on the bench (different buses and IDs).
- [rene-o/dynavision-pi-dash](https://github.com/rene-o/dynavision-pi-dash) — our dashboard and rear camera on the
  Dynavision reversing monitor with a Raspberry Pi, using reverse and other signals from this map.
- [iDoka/awesome-automotive-can-id](https://github.com/iDoka/awesome-automotive-can-id) — index of CAN ID
  collections for many vehicles.

## Contributing

Have an X290, an X250 or a newer Ducato/Jumper/Boxer? Confirmations, corrections and new signals are very
welcome, especially for the "not decoded yet" list. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Code: MIT ([LICENSE](LICENSE)). Signal map and documentation (`docs/`, `samples/`):
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
