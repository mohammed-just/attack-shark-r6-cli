# attack-shark-r6-cli

Reverse-engineered command-line utility for configuring Attack Shark R6/R8/R5 Ultra/M5 Ultra mouse settings on Windows/Linux.

## Features

- Interactive numbered menu (Copilot-CLI style)
- Full settings summary shown before selection
- Live battery/status refresh while waiting for input
- DPI, polling, sleep timeout, LOD, debounce, angle snap, motion sync, ripple control

## Requirements

- Python 3.10+
- `hidapi` Python wheel

## Install

```bash
python -m pip install -r requirements.txt
```

If you have multiple Python versions, run with the same interpreter you installed into.

## Run

```bash
python r6ctl.py
```

The app opens a numbered menu and shows current values (firmware/profile/battery/settings) before you choose anything.

## Supported devices

| Model | VID:PID |
|---|---|
| R6 (Wired) | 0x373E:0x0021 |
| R6 (Wireless / 8K dongle) | 0x373E:0x0022 |
| R8 (Wired) | 0x373E:0x003A |
| R8 (Wireless / 8K dongle) | 0x373E:0x003B |
| R5 Ultra (Wired) | 0x373E:0x0046 |
| R5 Ultra (Wireless / 8K dongle) | 0x373E:0x0047 |
| M5 Ultra (Wireless / 8K dongle) | 0x373E:0x0050 |
| M5 Ultra (Wired) | 0x373E:0x0051 |

## Linux permissions (optional)

If the mouse is not accessible without root:

```bash
# /etc/udev/rules.d/70-attack-shark.rules
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="373e", MODE="0666"
```

Then reload rules:

```bash
sudo udevadm control --reload && sudo udevadm trigger
```

## Notes

- Not affiliated with Attack Shark.
- Intended for interoperability / personal use.
- Tested by me on R6 only. Other listed models may work, but were not tested by me.
