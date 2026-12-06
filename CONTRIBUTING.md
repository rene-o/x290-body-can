# Contributing

All kinds of findings are welcome, also "same on my 2016 Boxer" or "different on my Ducato".

**To report a signal**, open an issue (template "New or changed CAN signal") with:

- vehicle: make, model year, body/length, gearbox, relevant options (cruise, air suspension, …);
- frame ID, byte(s), bit mask or scaling;
- how you found it: the marked test (what you did and at which times) or what you compared it with
  (OBD value, dash reading, GPS speed);
- ideally a short capture around the test (remove frames `3254000` (VIN), `A094005` and `A114000`
  (immobiliser) and `1E114xxx` (module identification) before sharing).

**Status levels:** "confirmed" needs a marked test on the vehicle or an exact match with OBD / the dash;
otherwise it's "likely".

**Pull requests:** keep the firmware listen-only. PRs that add frame transmission will not be merged.
