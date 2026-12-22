#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import NoReturn


# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

CONFIG_DIRECTORY = Path("/var/lib/fan")
RUNTIME_CONFIG = CONFIG_DIRECTORY / "config.json"
DEFAULT_CONFIG = Path("/etc/fan/default-config.json")

CPU_TEMP_FILE = Path("/sys/class/thermal/thermal_zone0/temp")

DEFAULTS = {
    "TEMP_MIN": 35.0,
    "TEMP_MAX": 70.0,
    "MIN_DUTY": 0.40,
    "PWM_PIN": 18,
    "PWM_FREQUENCY": 250,
    "CHECK_INTERVAL": 5.0,
    "MIN_CHANGE_INTERVAL": 60.0,
    "MODE": "auto",
    "MANUAL_DUTY": 0,
}

DUTY_STEP = 10


def load_config() -> dict:
    """Load defaults and persistent runtime settings."""

    config = DEFAULTS.copy()

    if DEFAULT_CONFIG.exists():
        config.update(json.loads(DEFAULT_CONFIG.read_text()))

    if RUNTIME_CONFIG.exists():
        runtime = json.loads(RUNTIME_CONFIG.read_text())

        config["MODE"] = runtime.get(
            "MODE", config["MODE"]
        )

        config["MANUAL_DUTY"] = runtime.get(
            "MANUAL_DUTY", config["MANUAL_DUTY"]
        )

    return config


def save_runtime_config(config: dict) -> None:
    """Persist manual/automatic mode and manual fan speed."""

    CONFIG_DIRECTORY.mkdir(parents=True, exist_ok=True)

    runtime = {
        "MODE": config["MODE"],
        "MANUAL_DUTY": config["MANUAL_DUTY"],
    }

    RUNTIME_CONFIG.write_text(json.dumps(runtime, indent=2))


# -----------------------------------------------------------------------------
# Temperature and fan speed
# -----------------------------------------------------------------------------

def cpu_temperature() -> float:
    return int(CPU_TEMP_FILE.read_text()) / 1000


def automatic_percentage(temperature: float, config: dict) -> int:
    """Calculate fan speed from the CPU temperature."""

    temp_min = config["TEMP_MIN"]
    temp_max = config["TEMP_MAX"]
    min_duty = config["MIN_DUTY"]

    if temperature < temp_min:
        return 0

    if temperature >= temp_max:
        return 100

    span = temp_max - temp_min
    progress = (temperature - temp_min) / span

    duty = min_duty + (1 - min_duty) * progress

    return round(duty * 100)


def requested_percentage(config: dict) -> int:
    if config["MODE"] == "manual":
        return config["MANUAL_DUTY"]

    return automatic_percentage(cpu_temperature(), config)


# -----------------------------------------------------------------------------
# Fan daemon
# -----------------------------------------------------------------------------

def daemon() -> NoReturn:
    import lgpio

    config = load_config()

    pwm_pin = int(config["PWM_PIN"])
    pwm_frequency = int(config["PWM_FREQUENCY"])

    chip = lgpio.gpiochip_open(0)
    lgpio.gpio_claim_output(chip, pwm_pin, 0)

    last_percentage = -1
    last_change = 0.0
    last_mode = "auto"
    force_update = False

    def set_fan(percentage: int) -> None:
        percentage = max(0, min(100, int(percentage)))

        lgpio.tx_pwm(
            chip,
            pwm_pin,
            pwm_frequency,
            percentage,
        )

    def stop(*_) -> NoReturn:
        sys.exit(0)

    def request_update(*_) -> None:
        nonlocal force_update
        force_update = True

    try:
        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        signal.signal(signal.SIGUSR1, request_update)

        while True:
            config = load_config()

            mode = config["MODE"]
            percentage = requested_percentage(config)
            now = time.time()

            # Mode changes and explicit updates bypass the delay.
            if mode != last_mode or force_update:
                set_fan(percentage)

                last_percentage = percentage
                last_change = now
                last_mode = mode
                force_update = False

            # Manual speed changes are applied without a settling delay.
            elif mode == "manual" and percentage != last_percentage:
                set_fan(percentage)
                last_percentage = percentage

            # Automatic mode avoids frequent or insignificant changes.
            elif (
                mode == "auto"
                and now - last_change >= config["MIN_CHANGE_INTERVAL"]
                and abs(percentage - last_percentage) >= DUTY_STEP
            ):
                set_fan(percentage)

                last_percentage = percentage
                last_change = now

            time.sleep(config["CHECK_INTERVAL"])

    finally:
        try:
            set_fan(0)
        finally:
            lgpio.gpiochip_close(chip)


# -----------------------------------------------------------------------------
# Status and daemon notification
# -----------------------------------------------------------------------------

def status(config: dict) -> None:
    temperature = cpu_temperature()

    percentage = (
        config["MANUAL_DUTY"]
        if config["MODE"] == "manual"
        else automatic_percentage(temperature, config)
    )

    print(
        f"CPU {temperature:.1f} °C | "
        f"Fan {percentage}% | "
        f"Mode {config['MODE']}"
    )


def notify() -> None:
    subprocess.run(
        ["pkill", "-SIGUSR1", "-f", "fan --daemon"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# -----------------------------------------------------------------------------
# Command-line interface
# -----------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )

    parser.add_argument(
        "percent",
        nargs="?",
        type=int,
        help="manual speed 0-100 %%",
    )

    parser.add_argument(
        "-r",
        "--reset",
        action="store_true",
        help="back to auto mode",
    )

    parser.add_argument("-m", metavar="TEMP_MIN", type=float)
    parser.add_argument("-x", metavar="TEMP_MAX", type=float)
    parser.add_argument("-d", metavar="MIN_DUTY", type=float)
    parser.add_argument("-i", metavar="SEC", type=float)
    parser.add_argument("-s", "--settle", metavar="SEC", type=float)

    parser.add_argument(
        "--daemon",
        action="store_true",
        help=argparse.SUPPRESS,
    )

    args = parser.parse_args()
    config = load_config()

    if args.daemon:
        daemon()

    changed = False

    # Manual mode.
    if args.percent is not None:
        if not 0 <= args.percent <= 100:
            parser.error("percent 0-100")

        config["MODE"] = "manual"
        config["MANUAL_DUTY"] = args.percent
        changed = True

    # Automatic mode.
    if args.reset:
        config["MODE"] = "auto"
        changed = True

    # Configuration parameters.
    if args.m is not None:
        config["TEMP_MIN"] = args.m
        changed = True

    if args.x is not None:
        config["TEMP_MAX"] = args.x
        changed = True

    if args.d is not None:
        if not 0 <= args.d <= 1:
            parser.error("MIN_DUTY 0-1")

        config["MIN_DUTY"] = args.d
        changed = True

    if args.i and args.i > 0:
        config["CHECK_INTERVAL"] = args.i
        changed = True

    if args.settle and args.settle > 0:
        config["MIN_CHANGE_INTERVAL"] = args.settle
        changed = True

    if changed:
        save_runtime_config(config)
        notify()
    else:
        status(config)


if __name__ == "__main__":
    main()
