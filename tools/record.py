#!/usr/bin/env python3
"""Record the logger's stream to daily CSV files (UTC date), one line per frame / mark / status:

    <utc iso>,F,<node ms>,<id>[X],<dlc>,<hex>
    <utc iso>,M,<node ms>,<label>
    <utc iso>,S,<node ms>,key=value,...

    record.py --serial /dev/ttyACM0            # ESP32-S3 native USB (or a USB-UART for a classic ESP32)
    record.py --tcp x290-canlog.local:2323      # over Wi-Fi
    record.py --serial /dev/ttyACM0 --out ~/captures

Finished days are gzipped. A busy bus is roughly 200 MB/h raw (~25 MB/h gzipped), so watch the disk.
Reconnects by itself: the logger may be unpowered or the bus asleep. --serial needs pyserial.
"""
import argparse, datetime, gzip, pathlib, re, shutil, socket, sys, time

DAILY = re.compile(r"^(\d{4}-\d{2}-\d{2})\.csv$")


def gzip_finished(out, today):
    for p in sorted(out.iterdir()):
        m = DAILY.match(p.name)
        if m and m.group(1) < today:
            tmp = p.with_name(p.name + ".gz.tmp")
            with open(p, "rb") as src, gzip.open(tmp, "wb", compresslevel=6) as dst:
                shutil.copyfileobj(src, dst)
            tmp.replace(p.with_name(p.name + ".gz"))
            p.unlink()


def lines_serial(dev):
    import serial  # pyserial
    with serial.Serial(dev, 115200, timeout=2) as s:
        while True:
            b = s.readline()
            if b:
                yield b.decode("ascii", "replace")


def lines_tcp(hostport):
    host, port = hostport.rsplit(":", 1)
    with socket.create_connection((host, int(port)), timeout=15) as s:
        s.settimeout(60)
        buf = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                return
            buf += chunk
            *done, buf = buf.split(b"\n")
            for b in done:
                yield b.decode("ascii", "replace")


def main():
    ap = argparse.ArgumentParser(description="Record the X290 CAN logger stream to daily CSV files.")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial")
    src.add_argument("--tcp")
    ap.add_argument("--out", default="captures")
    a = ap.parse_args()
    out = pathlib.Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    day, f = None, None
    while True:
        try:
            for line in (lines_serial(a.serial) if a.serial else lines_tcp(a.tcp)):
                line = line.strip()
                if not line or line[0] not in "FMS" or line[1:2] != ",":
                    continue
                now = datetime.datetime.now(datetime.timezone.utc)
                d = now.date().isoformat()
                if d != day:
                    if f:
                        f.close()
                    day, f = d, open(out / f"{d}.csv", "a", buffering=1 << 16)
                    gzip_finished(out, d)
                f.write(now.isoformat(timespec="milliseconds") + "," + line + "\n")
        except KeyboardInterrupt:
            break
        except Exception as e:  # logger away, cable out, Wi-Fi down: wait and retry
            print(f"source lost ({e}); retrying in 10 s", file=sys.stderr)
            if f:
                f.flush()
            time.sleep(10)
    if f:
        f.close()


if __name__ == "__main__":
    main()
