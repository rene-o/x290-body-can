#!/usr/bin/env python3
"""Decode X290 body-CAN frames (50 kbit/s, 29-bit IDs) into named signals. Read-only, no dependencies.

As a library:
    import decode
    decode.decode_frame(0x2214000, bytes.fromhex("8068..."))   -> {"brake_pedal": True, "low_beam": True, ...}

As a command: print each change of a decoded signal from a capture or a live stream.
    decode.py samples/marked-test.csv        # CSV from record.py (or a sample)
    decode.py --json < /dev/ttyACM0          # raw logger lines (F,<ms>,<id>X,<dlc>,<hex>) on stdin

Every signal here is documented with its evidence in docs/CAN_SIGNALS.md. Only "confirmed" and "likely"
signals are decoded; see the map for which is which.
"""
import argparse, gzip, json, sys


def _bit(d, i, mask):
    return len(d) > i and bool(d[i] & mask)


def _byte(d, i):
    return d[i] if len(d) > i else None


def _bcd(v):
    return (v >> 4) * 10 + (v & 0x0F)


def _ign(d):
    return {"ignition": _bit(d, 0, 0x40)}


def _body(d):  # 0x6214000
    out = {}
    if len(d) > 1:
        out.update(door_driver=_bit(d, 1, 0x04), door_passenger=_bit(d, 1, 0x08),
                   door_sliding=_bit(d, 1, 0x30), door_rear=_bit(d, 1, 0x40),
                   handbrake=_bit(d, 0, 0x20))
    if len(d) > 5 and d[5]:
        out["fuel_level_pct"] = d[5]          # 0 = not ready yet just after key-on
    return out


def _lights(d):  # 0x2214000
    if len(d) < 3:
        return {}
    out = {"brake_pedal": _bit(d, 0, 0x80),
           "low_beam": (d[1] & 0x68) == 0x68, "high_beam": _bit(d, 1, 0x10), "rear_fog": _bit(d, 1, 0x02),
           "indicator_left": _bit(d, 2, 0x40), "indicator_right": _bit(d, 2, 0x20),
           "heated_rear_window": _bit(d, 2, 0x08)}
    if len(d) > 4:
        out["number_plate_lamp_fault"] = _bit(d, 4, 0x08)
    return out


def _fob(d):  # 0x2294000 — a short pulse on each press, None between presses
    if len(d) < 7:
        return {}
    if d[5] & 0x80:
        return {"fob": "lock"}
    if d[5] & 0x08:
        return {"fob": "unlock_front"}
    if d[6] & 0x80:
        return {"fob": "unlock_rear"}
    return {"fob": None}


def _seatbelt(d):  # 0x621401A
    return {"driver_seatbelt_unbuckled": _bit(d, 2, 0x01)} if len(d) > 2 else {}


def _engine(d):  # 0x4214001
    if len(d) < 7:
        return {}
    return {"coolant_c": d[3] - 40, "rpm": d[6] * 32 + 16}   # middle of the 32 rpm step


def _speed(d):  # 0x4394000
    return {"speed_kmh": round((d[0] << 8 | d[1]) / 16, 1)} if len(d) > 1 else {}


def _ambient(d):  # 0x63D4000
    return {"outside_temp_c": d[0] / 2 - 40} if d else {}


def _cruise(d):  # 0xA014003
    if len(d) < 2:
        return {}
    return {"cruise_set_kmh": None if d[0] == 0xFF else d[0], "cruise_engaged": _bit(d, 1, 0x20)}


def _trip(d):  # 0xC054003
    if len(d) < 6:
        return {}
    digits = f"{d[0]:02X}{d[1] >> 4:X}"
    out = {"odometer_km": (d[1] & 0x0F) << 16 | d[2] << 8 | d[3],
           "range_km": (d[4] & 0x7F) << 8 | d[5], "engine_running": not d[4] & 0x80}
    if digits.isdigit():
        out["instant_l_100km"] = int(digits) / 10
    return out


def _clock(d):  # 0xC214003 — the dash clock as set by the driver, not UTC
    if len(d) < 6:
        return {}
    hh, mm, dd, mo, y1, y2 = (_bcd(x) for x in d[:6])
    return {"dash_clock": f"{y1:02d}{y2:02d}-{mo:02d}-{dd:02d} {hh:02d}:{mm:02d}"}


def _park(d):  # 0x6314018
    if len(d) < 4:
        return {}
    active = d[0] != 0xC0
    return {"reverse": active, "park_sensor_step": d[3] if active else None}


def _suspension(d):  # 0x631401B — rear air suspension (only on vans that have it)
    if not d:
        return {}
    levels = {0: 0, 1: 1, 2: 2, 3: 3, 6: -1, 7: -2, 8: -3}
    return {"rear_suspension_level": levels.get(d[0] >> 4)}


def _startstop(d):  # 0x6314000
    return {"start_stop_enabled": _bit(d, 6, 0x04)} if len(d) > 6 else {}


# rpm per km/h by gear, 2018 Jumper 6-speed manual (docs/CAN_SIGNALS.md "Gear (computed)")
GEAR_RATIOS = {1: 151.7, 2: 79.1, 3: 48.2, 4: 32.1, 5: 24.5, 6: 21.6}


def infer_gear(speed_kmh, rpm, tolerance=0.055):
    """Gear from speed and rpm, or None when slow, idling, clutching or between gears."""
    if speed_kmh is None or rpm is None or speed_kmh < 15 or rpm < 900:
        return None
    ratio = rpm / speed_kmh
    gear = min(GEAR_RATIOS, key=lambda g: abs(ratio / GEAR_RATIOS[g] - 1))
    return gear if abs(ratio / GEAR_RATIOS[gear] - 1) <= tolerance else None


DECODERS = {
    0x8014000: _ign, 0x6214000: _body, 0x2214000: _lights, 0x2294000: _fob, 0x621401A: _seatbelt,
    0x4214001: _engine, 0x4394000: _speed, 0x63D4000: _ambient, 0xA014003: _cruise, 0xC054003: _trip,
    0xC214003: _clock, 0x6314018: _park, 0x631401B: _suspension, 0x6314000: _startstop,
}
SPEED_ID, RPM_ID = 0x4394000, 0x4214001


def decode_frame(can_id, data):
    """Signals carried by one frame, or {} for an ID that is not decoded."""
    f = DECODERS.get(can_id)
    return f(bytes(data)) if f else {}


def parse_line(line):
    """(time, can_id, data) from a record.py CSV line (<utc>,F,...) or a raw logger line (F,...); else None."""
    r = line.strip().split(",")
    if len(r) >= 6 and r[1] == "F":
        t, r = r[0], r[1:]
    elif len(r) >= 5 and r[0] == "F":
        t = r[1]
    else:
        return None
    try:
        return t, int(r[2].rstrip("Xx"), 16), bytes.fromhex(r[4])
    except ValueError:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file", nargs="?", help="CSV / .csv.gz capture; stdin if omitted")
    ap.add_argument("--json", action="store_true", help="one JSON object per change")
    a = ap.parse_args()
    if a.file:
        src = (gzip.open if a.file.endswith(".gz") else open)(a.file, "rt", errors="replace")
    else:
        src = sys.stdin
    state, live = {}, {}
    for line in src:
        p = parse_line(line)
        if not p:
            continue
        t, cid, data = p
        sig = decode_frame(cid, data)
        if "rpm" in sig or "speed_kmh" in sig:
            live.update({k: sig[k] for k in ("rpm", "speed_kmh") if k in sig})
            sig["gear"] = infer_gear(live.get("speed_kmh"), live.get("rpm"))
        for k, v in sig.items():
            if state.get(k, object()) != v:
                state[k] = v
                print(json.dumps({"t": t, k: v}) if a.json else f"{t}  {k} = {v}", flush=True)


if __name__ == "__main__":
    main()
