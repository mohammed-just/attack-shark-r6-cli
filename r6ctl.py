#!/usr/bin/env python3
"""
r6ctl — Attack Shark R6 Mouse Control CLI
Reverse-engineered from the official R6 WebHID driver (VID 0x373E).

USB HID protocol notes (new protocol, IsNewProtocol=1):
  Send:    64-byte feature report (report ID 0 prepended)
  Receive: 65-byte response (byte[0]=report ID, byte[1..64]=data)
  New-protocol response layout (hidIndex=0):
    [1]  = 0xA1  (valid-response marker)
    [4]  = command group
    [6]  = sub-command echo
    [7+] = return values

Usage:
  python r6ctl.py

  An interactive numbered menu is shown. Type the number next to any option
  and press Enter to select it. Type 'q' or press Enter on a blank line to
  go back / exit.
"""

import sys
import time
import logging

try:
    import msvcrt  # Windows-only live key polling
except Exception:
    msvcrt = None  # type: ignore[assignment]

# Lazy import so startup can show a clear install hint when HID is missing.
# Try the 'hid' package first (module exposed by the 'hidapi' wheel).
# Optional fallback: legacy 'hidapi' module API (if available).
_hid_import_error = None
try:
    import hid
    _import_error = None
except Exception as _e:
    hid = None  # type: ignore[assignment]
    _hid_import_error = _e
    _import_error = _e

if hid is None:
    try:
        import hidapi as _hidapi

        class _Device:
            """Thin shim so hidapi looks like the hid package."""
            def __init__(self):
                self._d = None
            def open_path(self, path):
                if isinstance(path, str):
                    path = path.encode()
                self._d = _hidapi.Device(path=path)
            def set_nonblocking(self, flag):
                pass  # hidapi handles this internally
            def send_feature_report(self, data):
                self._d.send_feature_report(bytes(data))
            def get_feature_report(self, report_id, length):
                return list(self._d.get_feature_report(report_id, length))
            def close(self):
                if self._d:
                    self._d.close()
                    self._d = None

        class _HIDModule:
            """Wraps hidapi to expose the same API as the hid package."""
            def enumerate(self, vendor_id=0, product_id=0):
                return [
                    {
                        "vendor_id": d.vendor_id,
                        "product_id": d.product_id,
                        "manufacturer_string": d.manufacturer_string or "",
                        "product_string": d.product_string or "",
                        "path": d.path,
                    }
                    for d in _hidapi.enumerate(vendor_id, product_id)
                ]
            def device(self):
                return _Device()

        hid = _HIDModule()  # type: ignore[assignment]
        _import_error = None
    except Exception as _e2:
        hid = None  # type: ignore[assignment]
        _import_error = RuntimeError(
            f"hid import failed: {_hid_import_error}; hidapi fallback failed: {_e2}"
        )

# ---------------------------------------------------------------------------
# Enable ANSI escape codes on Windows 10+
# ---------------------------------------------------------------------------
if sys.platform == "win32":
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        stdout_handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(stdout_handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(stdout_handle, mode.value | 0x0004)
    except Exception:
        pass

# ---------------------------------------------------------------------------
# ANSI color codes
# ---------------------------------------------------------------------------
class C:
    RESET   = "\033[0m"
    RED     = "\033[91m"
    GREEN   = "\033[92m"
    YELLOW  = "\033[93m"
    BLUE    = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN    = "\033[96m"
    WHITE   = "\033[97m"
    BOLD    = "\033[1m"
    DIM     = "\033[2m"

# ---------------------------------------------------------------------------
# ASCII art — Attack Shark R6
# ---------------------------------------------------------------------------
MOUSE_ART_LINES = [
    '-.........:.........            ',
    '        :.............:.............        ',
    '     +................:................     ',
    '    :.................:.................    ',
    '    =..............@@%#@@................   ',
    '   ................@#@** ...............+   ',
    '    ...............@###% ...............@+  ',
    '   ................@@@#* ...............%:  ',
    '   ................#@%%%................-.  ',
    '   ................@@%%#..................  ',
    '   :...............@@%%@-.................  ',
    '   =...............+......................  ',
    '   -...............+......................  ',
    '  *-...............+......................  ',
    '  *................+......................  ',
    '  *................:-...*...............:.  ',
    '  *...................*.................+.  ',
    '  * *.................*................*:.  ',
    '   .....................................:.  ',
    '  *....................................::.  ',
    '  *. ..................................::.  ',
    '  *. ..................................::.  ',
    '  *...................................:::.  ',
    '  #%.................................::::.  ',
    '  :..................................::::.  ',
    '  ...........:::::::...............::::::.  ',
    '  ...........::::::::::::::.......:::::::.  ',
    '  ..........:::::::::::::::::...:::::::::.  ',
    '  ..........:::::::::::::::::::::::::::::.+ ',
    '  ..........:::::::::::::::::::::::::::::.= ',
    '  ..........:::::::::::::::::::::::::::::.- ',
    '  ..........:::::::::::::::::::::::::::::.- ',
    '  .........::::::::::::::::::::::::::::::.  ',
    '  =........::::::::::::::::::::::::::::::.  ',
    '   ......::::::::::::::::::::::::::::::::=  ',
    '    :....::::::::::::::::::::::::::::::::   ',
    '     :::::::::::::::::::::::::::::::::::    ',
    '      :::::::::::::::::::::::::::::::::     ',
    '       ::::::::::::::::::::::::::::::       ',
    '         ::::::::::::::::::::::::::         ',
    '            ::::::::::::::::::::-           ',
    '               +::::::::::::-               ',
]

def print_mouse_art():
    for line in MOUSE_ART_LINES:
        print("\033[96m" + line + "\033[0m")

# ---------------------------------------------------------------------------
# Device identifiers
# ---------------------------------------------------------------------------
VID = 0x373E
PIDS = {
    0x0021: "R6 (Wired)",
    0x0022: "R6 (Wireless / 8K dongle)",
    0x003A: "R8 (Wired)",
    0x003B: "R8 (Wireless / 8K dongle)",
    0x0046: "R5 Ultra (Wired)",
    0x0047: "R5 Ultra (Wireless / 8K dongle)",
    0x0050: "M5 Ultra (Wireless / 8K dongle)",
    0x0051: "M5 Ultra (Wired)",
}

# Protocol constants
COMMON_DELAY = 0.05   # 50 ms — matches JS commonDelay
REPORT_ID    = 0
HID_INDEX    = 0      # new protocol (IsNewProtocol=1)

# ---------------------------------------------------------------------------
# Polling rate: bit-field encoding used by Pixart / Attack Shark firmware.
# ---------------------------------------------------------------------------
POLL_HZ_TO_VAL = {
    125:  8,
    250:  4,
    500:  2,
    1000: 1,
    2000: 32,
    4000: 64,
    8000: 128,
}
POLL_VAL_TO_HZ = {v: k for k, v in POLL_HZ_TO_VAL.items()}
POLL_VAL_TO_HZ[16] = 1000   # legacy firmware alias (driver normalizes 16 -> 1)

# ---------------------------------------------------------------------------
# LOD encoding
# ---------------------------------------------------------------------------
LOD_MM_TO_VAL = {0.7: 135, 1: 1, 2: 2}
LOD_VAL_TO_MM = {135: 0.7, 7: 0.7, 1: 1.0, 2: 2.0}

# Sleep time options in seconds
SLEEP_GRADES = [15, 60, 180, 300, 600, 1800]

# ---------------------------------------------------------------------------
# Battery display helpers
# ---------------------------------------------------------------------------

def battery_bar(pct: int, width: int = 20) -> str:
    """Return a colored Unicode block progress bar string."""
    filled = max(0, min(width, int(width * pct / 100)))
    bar = "\u2588" * filled + "\u2591" * (width - filled)
    if pct >= 70:
        color = C.GREEN
    elif pct >= 35:
        color = C.YELLOW
    else:
        color = C.RED
    return f"{color}[{bar}]{C.RESET} {C.BOLD}{pct}%{C.RESET}"


def battery_line(pct, chg) -> str:
    """Format the full battery status line."""
    if pct is None:
        return f"  Battery  : {C.DIM}N/A (wired or read error){C.RESET}"
    bar   = battery_bar(pct)
    chg_s = f"  {C.CYAN}\u26a1 charging{C.RESET}" if chg else ""
    return f"  Battery  : {bar}{chg_s}"


# ---------------------------------------------------------------------------
# Low-level HID helpers
# ---------------------------------------------------------------------------

def open_device():
    """Find and open the first matching R6 (or supported) mouse with a working feature-report interface."""
    candidates = [i for i in hid.enumerate(VID, 0) if i["product_id"] in PIDS]

    def _score(info):
        usage_page = info.get("usage_page", 0)
        usage = info.get("usage", 0)
        interface_number = info.get("interface_number", 999)
        score = 0
        if usage_page == 0xFF00:
            score += 100
        if usage == 0x01:
            score += 50
        if isinstance(interface_number, int):
            score += max(0, 10 - min(interface_number, 10))
        return -score

    candidates.sort(key=_score)

    for info in candidates:
        pid = info["product_id"]
        try:
            dev = hid.device()
            dev.open_path(info["path"])
            dev.set_nonblocking(False)
            if _probe_feature_channel(dev):
                return dev, pid, info
            dev.close()
        except Exception as exc:
            logging.debug("Failed to open/probe HID path %r: %s", info.get("path"), exc)
            continue
    return None, None, None


def send_cmd(dev, buf: bytearray):
    """Send 64-byte command buffer as HID feature report (report ID = 0)."""
    if len(buf) != 64:
        raise ValueError("Command buffer must be exactly 64 bytes")
    payload = bytes([REPORT_ID]) + bytes(buf)
    dev.send_feature_report(payload)
    time.sleep(COMMON_DELAY)


def recv_resp(dev) -> list:
    """Read back a 65-byte HID feature report; returns the full list."""
    return list(dev.get_feature_report(REPORT_ID, 65))


def _probe_feature_channel(dev) -> bool:
    """Return True if this HID interface accepts our feature reports."""
    try:
        # Profile read command (safe, read-only)
        probe = bytearray(64)
        probe[2] = 2
        probe[3] = 1
        probe[4] = 0
        probe[5] = 133
        send_cmd(dev, probe)
        resp = recv_resp(dev)
        if len(resp) < 9:
            return False
        return (resp[1] == 0xA1) or (resp[0] == 0xA1)
    except Exception:
        return False


def transact(dev, buf: bytearray, retries: int = 3) -> list:
    """Send command, read response; retry if the 0xA1 marker is missing."""
    send_cmd(dev, buf)
    resp = []
    for _ in range(max(1, retries)):
        resp = recv_resp(dev)
        if len(resp) > 1 and resp[1] == 0xA1:
            return resp
        time.sleep(COMMON_DELAY)
    return resp


def cmd(dev, b2, b3, b4=0, b5=0, b6=0, b7=0, b8=0, extra: bytes = b"") -> list:
    """Build a command buf, transact, and return the response."""
    buf = bytearray(64)
    buf[2] = b2
    buf[3] = b3
    buf[4] = b4
    buf[5] = b5
    buf[6] = b6
    buf[7] = b7
    buf[8] = b8
    for i, v in enumerate(extra):
        if 9 + i < 64:
            buf[9 + i] = v
    return transact(dev, buf)


# ---------------------------------------------------------------------------
# Protocol commands
# ---------------------------------------------------------------------------

def get_firmware_version(dev) -> str:
    r = cmd(dev, 2, 16, 0, 129)
    if r[6] == 129:
        return f"{r[7]}.{r[8]}.{r[9]}.{r[10]}"
    if r[5] == 129:
        return f"{r[6]}.{r[7]}.{r[8]}.{r[9]}"
    return "unknown"


def get_battery(dev):
    """Returns (percent, charging_flag) or (None, None)."""
    def _normalize(a: int, b: int):
        # Some firmware/layouts return (pct, chg), others return (chg, pct).
        if a in (0, 1) and 0 <= b <= 100:
            return b, a
        if b in (0, 1) and 0 <= a <= 100:
            return a, b
        if 0 <= a <= 100:
            return a, b
        if 0 <= b <= 100:
            return b, a
        return None, None

    r = cmd(dev, 2, 2, 0, 131)
    if r[1] == 0xA1 and r[4] == 2 and r[6] == 131:
        return _normalize(r[7], r[8])
    if r[0] == 0xA1 and r[3] == 2 and r[5] == 131:
        return _normalize(r[6], r[7])
    return None, None


def get_profile_id(dev) -> int:
    r = cmd(dev, 2, 1, 0, 133)
    idx = 7 - HID_INDEX
    if idx < 0 or idx >= len(r):
        raise IOError(f"Invalid response length from device: expected index {idx}, got {len(r)}")
    return r[idx]


def set_profile_id(dev, profile: int):
    r = cmd(dev, 2, 1, 0, 5, profile)
    return r[7 - HID_INDEX]


# ---- DPI -------------------------------------------------------------------

def get_dpi_stages(dev, profile: int):
    r = cmd(dev, 2, 10, 1, 129, profile, 0)
    if r[1 - HID_INDEX] == 0xA1 and r[6 - HID_INDEX] == 129:
        num = r[8 - HID_INDEX]
        xs, ys = [], []
        u = 0
        for _ in range(num):
            x = (r[9  + u - HID_INDEX] << 8) | r[10 + u - HID_INDEX]
            y = (r[11 + u - HID_INDEX] << 8) | r[12 + u - HID_INDEX]
            xs.append(x)
            ys.append(y)
            u += 4
        return num, xs, ys
    return 0, [], []


def set_dpi_stages(dev, profile: int, dpi_values: list):
    num = min(len(dpi_values), 6)
    data = []
    for v in dpi_values[:num]:
        v = max(50, min(v, 42000))
        data += [v >> 8, v & 0xFF, v >> 8, v & 0xFF]
    buf = bytearray(64)
    buf[2] = 2
    buf[3] = 26
    buf[4] = 1
    buf[5] = 1
    buf[6] = profile
    buf[7] = num
    for i, b in enumerate(data):
        buf[8 + i] = b
    r = transact(dev, buf)
    return r[8 - HID_INDEX]


def get_active_dpi(dev, profile: int) -> int:
    r = cmd(dev, 2, 2, 1, 130, profile)
    return r[8 - HID_INDEX]


def set_active_dpi(dev, profile: int, stage: int) -> int:
    r = cmd(dev, 2, 2, 1, 2, profile, stage)
    return r[8 - HID_INDEX]


# ---- Polling rate ----------------------------------------------------------

def get_polling_rate(dev, profile: int):
    r = cmd(dev, 2, 2, 1, 128, profile)
    raw = r[8 - HID_INDEX]
    if raw == 16:
        raw = 1
    hz = POLL_VAL_TO_HZ.get(raw, f"unknown(raw={raw})")
    return raw, hz


def set_polling_rate(dev, profile: int, hz: int):
    val = POLL_HZ_TO_VAL.get(hz)
    if val is None:
        raise ValueError(f"Unsupported polling rate: {hz} Hz. "
                         f"Choose from: {sorted(POLL_HZ_TO_VAL)}")
    r = cmd(dev, 2, 2, 1, 0, profile, val)
    return r


# ---- Sleep time ------------------------------------------------------------

def get_sleep_time(dev, profile: int) -> int:
    r = cmd(dev, 2, 3, 0, 135, profile)
    return (r[8 - HID_INDEX] << 8) | r[9 - HID_INDEX]


def set_sleep_time(dev, profile: int, seconds: int):
    buf = bytearray(64)
    buf[2] = 2
    buf[3] = 3
    buf[5] = 7
    buf[6] = profile
    buf[7] = (seconds >> 8) & 0xFF
    buf[8] = seconds & 0xFF
    transact(dev, buf)


# ---- LOD -------------------------------------------------------------------

def get_lod(dev, profile: int):
    r = cmd(dev, 2, 2, 1, 136, profile)
    raw = r[8 - HID_INDEX]
    mm = LOD_VAL_TO_MM.get(raw, f"unknown(raw={raw})")
    return raw, mm


def set_lod(dev, profile: int, mm: float):
    val = LOD_MM_TO_VAL.get(mm)
    if val is None:
        raise ValueError(f"Unsupported LOD: {mm} mm. Choose from: 0.7, 1, 2")
    r = cmd(dev, 2, 2, 1, 8, profile, val)
    return r


# ---- Debounce --------------------------------------------------------------

def get_debounce(dev, profile: int) -> int:
    r = cmd(dev, 2, 2, 0, 136, profile)
    return r[8 - HID_INDEX]


def set_debounce(dev, profile: int, ms: int):
    r = cmd(dev, 2, 2, 0, 8, profile, ms)
    return r[8 - HID_INDEX]


# ---- Toggle settings -------------------------------------------------------

def _get_toggle(dev, profile: int, b4: int, b5_get: int) -> bool:
    r = cmd(dev, 2, 2, b4, b5_get, profile)
    return r[8 - HID_INDEX] == 1


def _set_toggle(dev, profile: int, b4: int, b5_set: int, value: bool):
    return cmd(dev, 2, 2, b4, b5_set, profile, 1 if value else 0)


def get_angle_snap(dev, profile: int) -> bool:
    return _get_toggle(dev, profile, 1, 132)

def set_angle_snap(dev, profile: int, enabled: bool):
    _set_toggle(dev, profile, 1, 4, enabled)

def get_motion_sync(dev, profile: int) -> bool:
    return _get_toggle(dev, profile, 1, 137)

def set_motion_sync(dev, profile: int, enabled: bool):
    _set_toggle(dev, profile, 1, 9, enabled)

def get_ripple_control(dev, profile: int) -> bool:
    return _get_toggle(dev, profile, 1, 138)

def set_ripple_control(dev, profile: int, enabled: bool):
    _set_toggle(dev, profile, 1, 10, enabled)


# ---------------------------------------------------------------------------
# Live battery dashboard (default entrypoint when no command given)
# ---------------------------------------------------------------------------

REFRESH_INTERVAL = 5  # seconds between battery polls

def run_dashboard(dev, pid, devinfo):
    """Print ASCII art + device info, then live-update the battery line."""
    name = PIDS.get(pid, f"PID 0x{pid:04X}")
    fw   = get_firmware_version(dev)
    profile = get_profile_id(dev)
    path = (devinfo["path"].decode(errors="replace")
            if isinstance(devinfo["path"], bytes)
            else devinfo["path"])

    # ---- Static header ----
    print_mouse_art()
    print(f"  {C.BOLD}{C.CYAN}Attack Shark Mouse Controller{C.RESET}")
    print(f"  {'─' * 40}")
    print(f"  Device   : {C.WHITE}{name}{C.RESET}")
    print(f"  Firmware : {C.DIM}{fw}{C.RESET}")
    print(f"  Profile  : {profile}")
    print(f"  Path     : {C.DIM}{path}{C.RESET}")
    print(f"  {'─' * 40}")

    # ---- Battery line (will be rewritten in-place) ----
    pct, chg = get_battery(dev)
    print(battery_line(pct, chg))

    # ---- Status hint (one line below battery) ----
    hint = (f"  {C.DIM}Auto-refreshing every {REFRESH_INTERVAL}s "
            f"| Ctrl+C to exit{C.RESET}")
    print(hint)

    # ---- Live refresh loop ----
    # After printing battery + hint line we move the cursor up 2 lines
    # to overwrite only the battery line, then back down for the hint.
    UP2   = "\033[2A"   # move cursor up 2 lines
    ELINE = "\033[2K"   # erase current line

    try:
        while True:
            time.sleep(REFRESH_INTERVAL)
            pct, chg = get_battery(dev)
            # Go up past hint line + battery line, rewrite battery, reprint hint
            sys.stdout.write(UP2)
            sys.stdout.write(f"\r{ELINE}{battery_line(pct, chg)}\n")
            sys.stdout.write(f"\r{ELINE}{hint}\n")
            sys.stdout.flush()
    except KeyboardInterrupt:
        print(f"\n\n  {C.DIM}Exited.{C.RESET}")


# ---------------------------------------------------------------------------
# Individual CLI command handlers
# ---------------------------------------------------------------------------

def fmt_seconds(s: int) -> str:
    if s == 0:
        return "disabled"
    if s < 60:
        return f"{s}s"
    if s % 60 == 0:
        return f"{s // 60}min"
    return f"{s}s ({s/60:.1f}min)"


def cmd_info(dev, pid, devinfo, args):
    name = PIDS.get(pid, f"PID 0x{pid:04X}")
    fw   = get_firmware_version(dev)
    batt_pct, batt_chg = get_battery(dev)
    profile = get_profile_id(dev)
    path = (devinfo["path"].decode(errors="replace")
            if isinstance(devinfo["path"], bytes)
            else devinfo["path"])

    print(f"Device   : {name}")
    print(f"VID:PID  : 0x{VID:04X}:0x{pid:04X}")
    print(f"Firmware : {fw}")
    if batt_pct is not None:
        chg = " (charging)" if batt_chg else ""
        print(f"Battery  : {batt_pct}%{chg}")
    print(f"Profile  : {profile}")
    print(f"Path     : {path}")


def cmd_dpi(dev, args):
    profile = args.profile
    sub     = args.sub

    if sub == "get":
        num, xs, ys = get_dpi_stages(dev, profile)
        active = get_active_dpi(dev, profile)
        if num == 0:
            print("Could not read DPI stages from device.")
            return
        print(f"Profile {profile} — {num} DPI stage(s), active: {active}")
        for i, (x, y) in enumerate(zip(xs, ys), 1):
            marker = " \u25c0 active" if i == active else ""
            if x == y:
                print(f"  Stage {i}: {x} DPI{marker}")
            else:
                print(f"  Stage {i}: X={x} Y={y} DPI{marker}")

    elif sub == "set":
        if not args.values:
            print("Error: provide at least one DPI value.", file=sys.stderr)
            sys.exit(1)
        set_dpi_stages(dev, profile, args.values)
        print(f"DPI stages set to: {args.values}")

    elif sub == "active":
        if args.action == "get":
            print(f"Active DPI stage: {get_active_dpi(dev, profile)}")
        elif args.action == "set":
            set_active_dpi(dev, profile, args.stage)
            print(f"Active DPI stage set to: {args.stage}")


def cmd_poll(dev, args):
    profile = args.profile
    if args.sub == "get":
        raw, hz = get_polling_rate(dev, profile)
        print(f"Polling rate: {hz} Hz  (raw device value: {raw})")
    elif args.sub == "set":
        set_polling_rate(dev, profile, args.hz)
        print(f"Polling rate set to {args.hz} Hz")


def cmd_sleep(dev, args):
    profile = args.profile
    if args.sub == "get":
        print(f"Sleep timeout: {fmt_seconds(get_sleep_time(dev, profile))}")
    elif args.sub == "set":
        s = args.seconds
        if s != 0 and s not in SLEEP_GRADES:
            nearest = min(SLEEP_GRADES, key=lambda g: abs(g - s))
            print(f"Warning: {s}s not in standard grades {SLEEP_GRADES}. "
                  f"Sending anyway (nearest standard is {nearest}s).")
        set_sleep_time(dev, profile, s)
        print(f"Sleep timeout set to {fmt_seconds(s)}")


def cmd_lod(dev, args):
    profile = args.profile
    if args.sub == "get":
        raw, mm = get_lod(dev, profile)
        print(f"LOD (lift-off distance): {mm} mm  (raw: {raw})")
    elif args.sub == "set":
        set_lod(dev, profile, args.mm)
        print(f"LOD set to {args.mm} mm")


def cmd_debounce(dev, args):
    profile = args.profile
    if args.sub == "get":
        print(f"Debounce time: {get_debounce(dev, profile)} ms")
    elif args.sub == "set":
        set_debounce(dev, profile, args.ms)
        print(f"Debounce time set to {args.ms} ms")


def cmd_toggle(dev, args, get_fn, set_fn, name: str):
    profile = args.profile
    if args.sub == "get":
        val = get_fn(dev, profile)
        print(f"{name}: {'on' if val else 'off'}")
    elif args.sub == "set":
        v = args.value
        enabled = v in (1, "1", "on", "enable", "true")
        set_fn(dev, profile, enabled)
        print(f"{name} set to {'on' if enabled else 'off'}")


# ---------------------------------------------------------------------------
# Interactive numbered menu helpers
# ---------------------------------------------------------------------------

def _prompt(question: str, default: str = "") -> str:
    """Show a styled prompt and return stripped input."""
    hint = f" [{C.DIM}{default}{C.RESET}]" if default else ""
    try:
        return input(f"  {C.BOLD}{C.CYAN}>{C.RESET} {question}{hint}: ").strip()
    except (KeyboardInterrupt, EOFError):
        print()
        return ""


def _pick(question: str, options: list) -> str:
    """
    Display a numbered list of options (Copilot-CLI style) and return the
    label of the chosen item, or empty string if the user cancels.

    options: list of (label, description) tuples.
    """
    print(f"\n  {C.BOLD}{question}{C.RESET}")
    print(f"  {C.DIM}" + "─" * 44 + C.RESET)
    for i, (label, desc) in enumerate(options, 1):
        num   = f"{C.CYAN}{i}{C.RESET}"
        lab   = f"{C.WHITE}{C.BOLD}{label}{C.RESET}"
        dsc   = f"  {C.DIM}{desc}{C.RESET}" if desc else ""
        print(f"  {num}  {lab}{dsc}")
    print(f"  {C.DIM}" + "─" * 44 + C.RESET)
    raw = _prompt("Enter number", "q to go back")
    if raw.lower() in ("", "q", "b", "back"):
        return ""
    try:
        idx = int(raw) - 1
        if 0 <= idx < len(options):
            return options[idx][0]
    except ValueError:
        pass
    print(f"  {C.RED}Invalid choice.{C.RESET}")
    return ""


def _safe_call(label: str, fn, *args):
    """Run a getter safely and return (ok, value_or_error_text)."""
    try:
        return True, fn(*args)
    except Exception as exc:
        return False, f"{label} read error: {exc}"


def _on_off_text(value: bool) -> str:
    return f"{C.GREEN}on{C.RESET}" if value else f"{C.RED}off{C.RESET}"


def _read_menu_snapshot(dev, profile: int) -> dict:
    """Read full current device settings for the top status panel."""
    snapshot = {
        "profile": profile,
        "firmware": "N/A",
        "battery": (None, None),
        "dpi": "N/A",
        "poll": "N/A",
        "sleep": "N/A",
        "lod": "N/A",
        "debounce": "N/A",
        "angle": "N/A",
        "motion": "N/A",
        "ripple": "N/A",
    }

    ok, fw = _safe_call("Firmware", get_firmware_version, dev)
    if ok:
        snapshot["firmware"] = str(fw)

    ok, batt = _safe_call("Battery", get_battery, dev)
    if ok:
        snapshot["battery"] = batt

    ok, dpi_bundle = _safe_call("DPI", get_dpi_stages, dev, profile)
    if ok:
        num, xs, ys = dpi_bundle
        ok_active, active = _safe_call("Active DPI", get_active_dpi, dev, profile)
        if num > 0:
            vals = ", ".join(str(v) for v in xs[:num])
            if ok_active:
                snapshot["dpi"] = f"active {active} | [{vals}]"
            else:
                snapshot["dpi"] = f"[{vals}]"

    ok, poll_bundle = _safe_call("Polling", get_polling_rate, dev, profile)
    if ok:
        _raw, hz = poll_bundle
        snapshot["poll"] = f"{hz} Hz"

    ok, sleep_s = _safe_call("Sleep", get_sleep_time, dev, profile)
    if ok:
        snapshot["sleep"] = fmt_seconds(int(sleep_s))

    ok, lod_bundle = _safe_call("LOD", get_lod, dev, profile)
    if ok:
        _raw, mm = lod_bundle
        snapshot["lod"] = f"{mm} mm"

    ok, db = _safe_call("Debounce", get_debounce, dev, profile)
    if ok:
        snapshot["debounce"] = f"{db} ms"

    ok, angle = _safe_call("Angle snap", get_angle_snap, dev, profile)
    if ok:
        snapshot["angle"] = _on_off_text(bool(angle))

    ok, motion = _safe_call("Motion sync", get_motion_sync, dev, profile)
    if ok:
        snapshot["motion"] = _on_off_text(bool(motion))

    ok, ripple = _safe_call("Ripple", get_ripple_control, dev, profile)
    if ok:
        snapshot["ripple"] = _on_off_text(bool(ripple))

    return snapshot


def _refresh_battery_only(dev, snapshot: dict):
    """Update only battery in an existing snapshot (used for live refresh)."""
    ok, batt = _safe_call("Battery", get_battery, dev)
    if ok:
        snapshot["battery"] = batt


def _draw_main_menu(name: str, snapshot: dict, typed: str):
    """Render the full main menu screen with current status values."""
    battery_pct, battery_chg = snapshot.get("battery", (None, None))

    sys.stdout.write("\033[2J\033[H")
    print_mouse_art()
    print(f"  {C.BOLD}{C.CYAN}Attack Shark Mouse Controller{C.RESET}")
    print(f"  {C.DIM}{'─' * 58}{C.RESET}")
    print(f"  Device   : {C.WHITE}{name}{C.RESET}")
    print(f"  Firmware : {C.DIM}{snapshot['firmware']}{C.RESET}")
    print(f"  Profile  : {snapshot['profile']}")
    print(f"  Polling  : {snapshot['poll']}")
    print(f"  DPI      : {snapshot['dpi']}")
    print(f"  Sleep    : {snapshot['sleep']}")
    print(f"  LOD      : {snapshot['lod']}")
    print(f"  Debounce : {snapshot['debounce']}")
    print(f"  Angle    : {snapshot['angle']}    Motion: {snapshot['motion']}    Ripple: {snapshot['ripple']}")
    print(f"  {C.DIM}{'─' * 58}{C.RESET}")
    print(f"\n  {C.BOLD}What would you like to do?{C.RESET}")
    print(f"  {C.DIM}" + "─" * 44 + C.RESET)
    for i, (label, desc) in enumerate(MAIN_MENU, 1):
        num = f"{C.CYAN}{i}{C.RESET}"
        lab = f"{C.WHITE}{C.BOLD}{label}{C.RESET}"
        dsc = f"  {C.DIM}{desc}{C.RESET}" if desc else ""
        print(f"  {num}  {lab}{dsc}")
    print(f"  {C.DIM}" + "─" * 44 + C.RESET)
    print(f"  {C.DIM}Choose a number and press Enter. (q to exit){C.RESET}")
    print(battery_line(battery_pct, battery_chg))
    print(f"  {C.BOLD}{C.CYAN}>{C.RESET} Enter number [q to exit]: {typed}", end="", flush=True)


def _update_battery_in_place(dev):
    """Refresh dedicated Battery line directly above prompt (no full redraw)."""
    ok, batt = _safe_call("Battery", get_battery, dev)
    if not ok:
        return
    pct, chg = batt
    line = battery_line(pct, chg)
    sys.stdout.write("\033[s")
    sys.stdout.write("\033[1A")
    sys.stdout.write("\r\033[2K")
    sys.stdout.write(line)
    sys.stdout.write("\033[u")
    sys.stdout.flush()


def _pick_main_live(dev, name: str, profile: int) -> str:
    """Main menu picker with live status refresh while waiting for a number."""
    typed = ""
    snapshot = _read_menu_snapshot(dev, profile)
    last_status_refresh = 0.0

    # Best experience on Windows with msvcrt; fallback to regular prompt elsewhere.
    if msvcrt is None or sys.platform != "win32":
        _draw_main_menu(name, snapshot, typed)
        raw = _prompt("Enter number", "q to exit")
        if raw.lower() in ("", "q", "b", "back"):
            return ""
        try:
            idx = int(raw) - 1
            if 0 <= idx < len(MAIN_MENU):
                return MAIN_MENU[idx][0]
        except ValueError:
            pass
        print(f"\n  {C.RED}Invalid choice.{C.RESET}")
        return ""

    _draw_main_menu(name, snapshot, typed)

    while True:
        now = time.time()
        if now - last_status_refresh >= 2.0:
            _update_battery_in_place(dev)
            last_status_refresh = now

        if msvcrt.kbhit():
            ch = msvcrt.getwch()

            if ch in ("\r", "\n"):
                print()
                raw = typed.strip()
                if raw.lower() in ("", "q", "b", "back"):
                    return ""
                try:
                    idx = int(raw) - 1
                    if 0 <= idx < len(MAIN_MENU):
                        return MAIN_MENU[idx][0]
                except ValueError:
                    pass
                print(f"  {C.RED}Invalid choice.{C.RESET}")
                time.sleep(0.8)
                typed = ""

            elif ch in ("\x08", "\x7f"):
                typed = typed[:-1]
                sys.stdout.write("\b \b")
                sys.stdout.flush()

            elif ch.lower() == "q":
                print()
                return ""

            elif ch.isdigit():
                typed += ch
                sys.stdout.write(ch)
                sys.stdout.flush()

        time.sleep(0.05)


def _get_set_menu(dev, profile: int, name: str,
                  get_fn, set_fn,
                  set_prompt: str, set_parse,
                  format_fn=None):
    """Generic Get / Set sub-menu for simple settings."""
    choice = _pick(f"{name}  (profile {profile})", [
        ("Get", f"Read current {name.lower()}"),
        ("Set", f"Write new {name.lower()}"),
    ])
    if choice == "Get":
        val = get_fn(dev, profile)
        display = format_fn(val) if format_fn else str(val)
        print(f"\n  {C.GREEN}{name}:{C.RESET} {display}")
    elif choice == "Set":
        raw = _prompt(set_prompt)
        if raw:
            try:
                set_fn(dev, profile, set_parse(raw))
                print(f"  {C.GREEN}✓ Done.{C.RESET}")
            except Exception as exc:
                print(f"  {C.RED}Error: {exc}{C.RESET}")


# ---------------------------------------------------------------------------
# Menu sections
# ---------------------------------------------------------------------------

def _menu_dpi(dev, profile: int):
    while True:
        choice = _pick("DPI settings", [
            ("Get stages",    "Show all DPI stages and the active one"),
            ("Set stages",    "Write 1–6 DPI values (space-separated)"),
            ("Get active",    "Show active DPI stage index"),
            ("Set active",    "Change active DPI stage index"),
        ])
        if not choice:
            return
        if choice == "Get stages":
            num, xs, ys = get_dpi_stages(dev, profile)
            active = get_active_dpi(dev, profile)
            if num == 0:
                print(f"  {C.RED}Could not read DPI stages.{C.RESET}")
                continue
            print(f"\n  Profile {profile} — {num} stage(s), active: {C.CYAN}{active}{C.RESET}")
            for i, (x, y) in enumerate(zip(xs, ys), 1):
                marker = f"  {C.YELLOW}\u25c0 active{C.RESET}" if i == active else ""
                if x == y:
                    print(f"    Stage {i}: {C.WHITE}{x}{C.RESET} DPI{marker}")
                else:
                    print(f"    Stage {i}: X={C.WHITE}{x}{C.RESET} Y={C.WHITE}{y}{C.RESET} DPI{marker}")
        elif choice == "Set stages":
            raw = _prompt("DPI values (space-separated, e.g. 400 800 1600)")
            if raw:
                try:
                    vals = [int(v) for v in raw.split()]
                    set_dpi_stages(dev, profile, vals)
                    print(f"  {C.GREEN}\u2713 DPI stages set to: {vals}{C.RESET}")
                except Exception as exc:
                    print(f"  {C.RED}Error: {exc}{C.RESET}")
        elif choice == "Get active":
            print(f"\n  Active DPI stage: {C.CYAN}{get_active_dpi(dev, profile)}{C.RESET}")
        elif choice == "Set active":
            raw = _prompt("Stage index (1-based)")
            if raw:
                try:
                    set_active_dpi(dev, profile, int(raw))
                    print(f"  {C.GREEN}\u2713 Done.{C.RESET}")
                except Exception as exc:
                    print(f"  {C.RED}Error: {exc}{C.RESET}")


def _menu_poll(dev, profile: int):
    valid = sorted(POLL_HZ_TO_VAL)
    while True:
        choice = _pick("Polling rate", [
            ("Get", "Show current polling rate"),
            ("Set", f"Set rate in Hz — options: {valid}"),
        ])
        if not choice:
            return
        if choice == "Get":
            raw, hz = get_polling_rate(dev, profile)
            print(f"\n  Polling rate: {C.CYAN}{hz} Hz{C.RESET}  (raw: {raw})")
        elif choice == "Set":
            raw = _prompt(f"Hz {valid}")
            if raw:
                try:
                    set_polling_rate(dev, profile, int(raw))
                    print(f"  {C.GREEN}\u2713 Done.{C.RESET}")
                except Exception as exc:
                    print(f"  {C.RED}Error: {exc}{C.RESET}")


def _menu_sleep(dev, profile: int):
    while True:
        choice = _pick("Sleep / idle timeout", [
            ("Get", "Show current sleep timeout"),
            ("Set", f"Set timeout in seconds — grades: {SLEEP_GRADES}, 0=off"),
        ])
        if not choice:
            return
        if choice == "Get":
            s = get_sleep_time(dev, profile)
            print(f"\n  Sleep timeout: {C.CYAN}{fmt_seconds(s)}{C.RESET}")
        elif choice == "Set":
            raw = _prompt(f"Seconds (grades: {SLEEP_GRADES}, 0=off)")
            if raw:
                try:
                    s = int(raw)
                    if s != 0 and s not in SLEEP_GRADES:
                        nearest = min(SLEEP_GRADES, key=lambda g: abs(g - s))
                        print(f"  {C.YELLOW}Warning: {s}s not a standard grade; "
                              f"nearest is {nearest}s. Sending anyway.{C.RESET}")
                    set_sleep_time(dev, profile, s)
                    print(f"  {C.GREEN}\u2713 Set to {fmt_seconds(s)}.{C.RESET}")
                except Exception as exc:
                    print(f"  {C.RED}Error: {exc}{C.RESET}")


def _menu_lod(dev, profile: int):
    while True:
        choice = _pick("Lift-off distance (LOD)", [
            ("Get", "Show current LOD"),
            ("Set", "Set LOD in mm — options: 0.7, 1, 2"),
        ])
        if not choice:
            return
        if choice == "Get":
            raw, mm = get_lod(dev, profile)
            print(f"\n  LOD: {C.CYAN}{mm} mm{C.RESET}  (raw: {raw})")
        elif choice == "Set":
            raw = _prompt("mm (0.7 / 1 / 2)")
            if raw:
                try:
                    set_lod(dev, profile, float(raw))
                    print(f"  {C.GREEN}\u2713 Done.{C.RESET}")
                except Exception as exc:
                    print(f"  {C.RED}Error: {exc}{C.RESET}")


def _menu_debounce(dev, profile: int):
    while True:
        choice = _pick("Debounce time", [
            ("Get", "Show current debounce time"),
            ("Set", "Set debounce time in ms"),
        ])
        if not choice:
            return
        if choice == "Get":
            print(f"\n  Debounce: {C.CYAN}{get_debounce(dev, profile)} ms{C.RESET}")
        elif choice == "Set":
            raw = _prompt("Milliseconds")
            if raw:
                try:
                    set_debounce(dev, profile, int(raw))
                    print(f"  {C.GREEN}\u2713 Done.{C.RESET}")
                except Exception as exc:
                    print(f"  {C.RED}Error: {exc}{C.RESET}")


def _menu_toggle(dev, profile: int, label: str, get_fn, set_fn):
    while True:
        choice = _pick(label, [
            ("Get", f"Show whether {label.lower()} is on or off"),
            ("Enable",  f"Turn {label.lower()} on"),
            ("Disable", f"Turn {label.lower()} off"),
        ])
        if not choice:
            return
        if choice == "Get":
            val = get_fn(dev, profile)
            state = f"{C.GREEN}on{C.RESET}" if val else f"{C.RED}off{C.RESET}"
            print(f"\n  {label}: {state}")
        elif choice == "Enable":
            set_fn(dev, profile, True)
            print(f"  {C.GREEN}\u2713 {label} enabled.{C.RESET}")
        elif choice == "Disable":
            set_fn(dev, profile, False)
            print(f"  {C.YELLOW}\u2713 {label} disabled.{C.RESET}")


# ---------------------------------------------------------------------------
# Main interactive menu
# ---------------------------------------------------------------------------

MAIN_MENU = [
    ("Device info",   "Firmware, battery, profile"),
    ("DPI",           "Stages and active stage"),
    ("Polling rate",  "125 / 250 / 500 / 1000 / 2000 / 4000 / 8000 Hz"),
    ("Sleep timeout", "Idle auto-sleep timer"),
    ("LOD",           "Lift-off distance  (0.7 / 1 / 2 mm)"),
    ("Debounce",      "Click debounce time (ms)"),
    ("Angle snap",    "Straight-line prediction"),
    ("Motion sync",   "Sensor motion sync"),
    ("Ripple control","Anti-ripple filter"),
    ("Live dashboard","Battery dashboard with auto-refresh"),
    ("Exit",          ""),
]


def run_menu(dev, pid, devinfo):
    profile = get_profile_id(dev)
    name = PIDS.get(pid, f"PID 0x{pid:04X}")

    while True:
        choice = _pick_main_live(dev, name, profile)

        if not choice or choice == "Exit":
            print(f"\n  {C.DIM}Goodbye.{C.RESET}\n")
            break

        elif choice == "Device info":
            fw  = get_firmware_version(dev)
            pct, chg = get_battery(dev)
            path = (devinfo["path"].decode(errors="replace")
                    if isinstance(devinfo["path"], bytes)
                    else devinfo["path"])
            print(f"\n  {C.BOLD}Device info{C.RESET}")
            print(f"  Device   : {name}")
            print(f"  VID:PID  : 0x{VID:04X}:0x{pid:04X}")
            print(f"  Firmware : {fw}")
            if pct is not None:
                chg_s = "  \u26a1 charging" if chg else ""
                print(f"  Battery  : {battery_bar(pct)}{chg_s}")
            print(f"  Profile  : {profile}")
            print(f"  Path     : {C.DIM}{path}{C.RESET}")

        elif choice == "DPI":
            _menu_dpi(dev, profile)

        elif choice == "Polling rate":
            _menu_poll(dev, profile)

        elif choice == "Sleep timeout":
            _menu_sleep(dev, profile)

        elif choice == "LOD":
            _menu_lod(dev, profile)

        elif choice == "Debounce":
            _menu_debounce(dev, profile)

        elif choice == "Angle snap":
            _menu_toggle(dev, profile, "Angle snap",
                         get_angle_snap, set_angle_snap)

        elif choice == "Motion sync":
            _menu_toggle(dev, profile, "Motion sync",
                         get_motion_sync, set_motion_sync)

        elif choice == "Ripple control":
            _menu_toggle(dev, profile, "Ripple control",
                         get_ripple_control, set_ripple_control)

        elif choice == "Live dashboard":
            run_dashboard(dev, pid, devinfo)

        print()  # blank line between interactions


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    if hid is None:
        print(
            "Error: HID library not available.\n"
            f"  Python: {sys.executable}\n"
            "  Run:  python -m pip install hidapi\n"
            f"  Details: {_import_error}",
            file=sys.stderr,
        )
        sys.exit(1)

    dev, pid, devinfo = open_device()
    if dev is None:
        print("Error: no supported Attack Shark mouse found.", file=sys.stderr)
        print("Make sure the mouse is plugged in and you have permissions.", file=sys.stderr)
        print("On Linux you may need a udev rule or run as root.", file=sys.stderr)
        sys.exit(1)

    try:
        run_menu(dev, pid, devinfo)
    except KeyboardInterrupt:
        print(f"\n\n  {C.DIM}Interrupted.{C.RESET}\n")
    finally:
        dev.close()


if __name__ == "__main__":
    main()
