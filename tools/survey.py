#!/usr/bin/env python3
"""Survey body-bus captures: every frame ID, every byte, every rarely-changing bit.

Read-only, offline. Reads captures/*.csv(.gz) (or the files given; record.py format) and prints a
Markdown map: per ID the rate, DLC and what each byte does (constant / counter / follows speed or rpm /
few values), and a list of "event bits" (bits that flip rarely) with their flip times in local time,
so a marked test ("I pressed X at 14:05") can be matched against them.

  survey.py [--since 2026-11-12T12:00] [--until ...] [--tz Europe/Berlin] [files...]

The best way to find a new signal: do the thing a few times, note the local times (or tap the logger's
mark page), then look for a bit in the "event bits" table that flips at exactly those times.
"""
import argparse, collections, datetime, glob, gzip, math, pathlib, sys
from zoneinfo import ZoneInfo

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import decode as cb

CAPTURES = pathlib.Path("captures")
SPEED_ID, RPM_ID = cb.SPEED_ID, cb.RPM_ID

# Known decodes (docs/CAN_SIGNALS.md); keyed by (id, byte).
KNOWN = {
    (0x6214000, 0): "0x20 handbrake on",
    (0x6214000, 1): "door flags (driver 0x04, passenger 0x08, sliding 0x30, rear 0x40)",
    (0x6214000, 5): "fuel level %",
    (0x8014000, 0): "0x40 ignition on",
    (0x2214000, 0): "0x80 brake pedal",
    (0x2214000, 1): "headlights (0x68 low, 0x10 high)",
    (0x2214000, 2): "0x60 indicators blinking",
    (0x2214000, 4): "0x08 number plate light fault",
    (0x621401A, 2): "0x01 driver seatbelt unbuckled",
    (0xC054003, 0): "instant consumption BCD (with byte1 high nibble)",
    (0xC054003, 1): "odometer (low nibble) + consumption digit",
    (0xC054003, 2): "odometer",
    (0xC054003, 3): "odometer",
    (0xC054003, 4): "range km (0x80 engine not running)",
    (0xC054003, 5): "range km",
    (0xC214003, 0): "dash clock BCD", (0xC214003, 1): "dash clock BCD", (0xC214003, 2): "dash clock BCD",
    (0xC214003, 3): "dash clock BCD", (0xC214003, 4): "dash clock BCD", (0xC214003, 5): "dash clock BCD",
    (0x6314018, 0): "rear parking sensors (0xC0 idle = not reverse)",
    (0x6314018, 3): "parking sensor obstacle step",
    (0x6314003, 0): "0x20 handbrake telltale (0xA2 = key-on lamp check)",
    (0x4394000, 0): "road speed hi", (0x4394000, 1): "road speed lo",
    (0x4214001, 6): "engine rpm /32",
    (0xA014003, 0): "cruise set speed (0xFF off)",
    (0xA014003, 1): "0x20 cruise engaged",
    (0x4294001, 3): "0x04 cruise engaged, 0x02 dash up-arrow?",
    (0x2294000, 5): "fob: 0x80 lock, 0x08 unlock front",
    (0x2294000, 6): "fob: 0x80 unlock rear",
}
KNOWN_IDS = {i for i, _ in KNOWN}


def lines(paths):
    for p in paths:
        op = gzip.open if str(p).endswith(".gz") else open
        with op(p, "rt", errors="replace") as f:
            yield from f


def corr(xs, ys):
    n = len(xs)
    if n < 50:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return None if sxx == 0 or syy == 0 else sxy / math.sqrt(sxx * syy)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--since")
    ap.add_argument("--until")
    ap.add_argument("--tz", default="UTC")
    ap.add_argument("--max-flips", type=int, default=40, help="bits flipping at most this often are event bits")
    a = ap.parse_args()
    tz = ZoneInfo(a.tz)
    paths = a.files or sorted(glob.glob(str(CAPTURES / "*.csv.gz"))) + sorted(glob.glob(str(CAPTURES / "*.csv")))

    count = collections.Counter()
    dlc = collections.defaultdict(collections.Counter)
    first, last = {}, {}
    values = collections.defaultdict(collections.Counter)          # (id, byte) -> value counts
    prev = {}
    deltas = collections.defaultdict(collections.Counter)          # (id, byte) -> (new - old) & 0xFF
    flips = collections.defaultdict(list)                          # (id, byte, bit) -> [(utc, new)]
    samples = collections.defaultdict(list)                        # (id, byte) -> [(value, speed, rpm)]
    speed = rpm = None
    t0 = t1 = None
    for line in lines(paths):
        r = line.rstrip("\n").split(",")
        if len(r) < 6 or r[1] != "F":
            continue
        ts = r[0]
        if a.since and ts < a.since or a.until and ts > a.until:
            continue
        try:
            fid, data = int(r[3].rstrip("Xx"), 16), bytes.fromhex(r[5])
        except ValueError:
            continue
        t0 = t0 or ts
        t1 = ts
        count[fid] += 1
        dlc[fid][len(data)] += 1
        first.setdefault(fid, ts)
        last[fid] = ts
        if fid == SPEED_ID and len(data) > 1:
            speed = (data[0] << 8 | data[1]) / 16
        elif fid == RPM_ID and len(data) > 6:
            rpm = data[6] * 32
        old = prev.get(fid)
        for i, v in enumerate(data):
            values[(fid, i)][v] += 1
            if old is not None and i < len(old) and old[i] != v:
                deltas[(fid, i)][(v - old[i]) & 0xFF] += 1
                x = old[i] ^ v
                for b in range(8):
                    if x >> b & 1:
                        fl = flips[(fid, i, b)]
                        if len(fl) <= a.max_flips:
                            fl.append((ts, v >> b & 1))
            if speed is not None and rpm is not None and count[fid] % 5 == 0:
                samples[(fid, i)].append((v, speed, rpm))
        prev[fid] = data

    def local(ts):
        return datetime.datetime.fromisoformat(ts).astimezone(tz).strftime("%m-%d %H:%M:%S")

    span = (datetime.datetime.fromisoformat(t1) - datetime.datetime.fromisoformat(t0)).total_seconds() or 1
    print(f"# Body CAN survey\n\n{local(t0)} – {local(t1)} ({a.tz}), {sum(count.values()):,} frames, "
          f"{len(count)} IDs. Rates are averages over the whole span (the bus sleeps when parked).\n")
    print("| ID | frames | /h | DLC | byte: behaviour |\n|---|---|---|---|---|")
    for fid in sorted(count):
        desc = []
        n_bytes = max(dlc[fid])
        for i in range(n_bytes):
            vc = values[(fid, i)]
            k = KNOWN.get((fid, i))
            if len(vc) == 1:
                d = "const %02X" % next(iter(vc))
            else:
                dc = deltas[(fid, i)]
                ch = sum(dc.values())
                top = dc.most_common(1)[0] if dc else (0, 0)
                s = samples[(fid, i)]
                cs = corr([x[0] for x in s], [x[1] for x in s]) if s else None
                cr = corr([x[0] for x in s], [x[2] for x in s]) if s else None
                if ch > 20 and top[0] in (1, 0x10, 0x40) and top[1] > 0.8 * ch:
                    d = "counter +%X" % top[0]
                elif cs is not None and abs(cs) > 0.8:
                    d = "speed r=%.2f" % cs
                elif cr is not None and abs(cr) > 0.8:
                    d = "rpm r=%.2f" % cr
                elif len(vc) <= 6:
                    d = "{" + " ".join("%02X" % v for v, _ in vc.most_common()) + "} %d ch" % ch
                else:
                    d = "%d values, %d ch" % (len(vc), ch)
            desc.append(f"b{i} " + (f"**{k}**" if k else d))
        print(f"| {fid:07X} | {count[fid]:,} | {count[fid] * 3600 / span:,.0f} | "
              f"{'/'.join(map(str, sorted(dlc[fid])))} | {'; '.join(desc)} |")

    print(f"\n## Event bits (flip ≤ {a.max_flips} times; unknown ones first)\n")
    print("| ID | byte | bit | flips | known | times (→ new value) |\n|---|---|---|---|---|---|")
    rows = [(k, v) for k, v in flips.items() if len(v) <= a.max_flips]
    rows.sort(key=lambda kv: ((kv[0][0], kv[0][1]) in KNOWN, kv[0]))
    for (fid, i, b), fl in rows:
        k = KNOWN.get((fid, i), "")
        times = ", ".join(f"{local(t)}→{v}" for t, v in fl[:12]) + (" …" if len(fl) > 12 else "")
        print(f"| {fid:07X} | {i} | 0x{1 << b:02X} | {len(fl)} | {k} | {times} |")


if __name__ == "__main__":
    main()
