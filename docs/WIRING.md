# Wiring

```
 OBD-II socket (X290, under the dash)            CAN transceiver (3.3 V, e.g. SN65HVD230)     ESP32
 ┌──────────────────────────────┐
 │ pin 6  CAN-H  (body bus) ────┼──────────────── CANH
 │ pin 14 CAN-L  (body bus) ────┼──────────────── CANL
 │ pin 4/5 GND  ────────────────┼──────────────── GND ─────────────────────────────────────────── GND
 │ pin 16 +12 V (always live)   │                 3V3 ─────────────────────────────────────────── 3V3
 └──────────────────────────────┘                 CTX ──────────────── GPIO19 (ESP32) / GPIO1 (ESP32-S3)
                                                  CRX ──────────────── GPIO18 (ESP32) / GPIO2 (ESP32-S3)
```

- **Remove or open the transceiver's 120 Ω terminator** (often a jumper or solder bridge). The bus is
  already terminated; a third terminator is not needed.
- A 3.3 V transceiver connects straight to the ESP32. A 5 V module (TJA1050 / MCP2515 boards) needs
  level shifting and is not what this firmware is written for (it uses the ESP32's own TWAI controller).
- On the ESP32-S3 do not use GPIO43/44 for CAN: the boot ROM prints on GPIO43, which would reach the
  transceiver's TX input.
- An OBD Y-splitter keeps the socket free for a diagnostic tool or OBD dongle.
- Power the ESP32 from USB (a computer that records it, or a USB supply on switched power). If you use
  OBD pin 16, use a proper 12 V → 5 V converter and remember it is live with the van parked.
- The bus sleeps ~55 s after key-off and wakes with a door or the fob; no frames while it sleeps is normal.

The original logger was a diymore ESP32-S3 board + a SN65HVD230 module, plugged into a computer's USB
under the dash, on the free socket of an OBD splitter.
