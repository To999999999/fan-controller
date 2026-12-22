# Raspberry Pi Fan Controller

A small Python daemon and command-line utility for controlling a PWM fan on a Raspberry Pi using CPU temperature. It uses `lgpio` for GPIO access and supports both automatic and manual fan control.

Designed for the Raspberry Pi 4 on Linux, with native NixOS integration and standalone installation on Raspberry Pi OS.

## Features

- Automatic fan speed based on CPU temperature.
- Manual fan control from the command line.
- Configurable GPIO pin, PWM frequency, temperature range and minimum duty cycle.
- Configurable update intervals to avoid frequent speed changes.
- Persistent manual/automatic mode across restarts.
- Systemd service integration, including automatic startup and restart on NixOS.
- No Python dependencies other than `lgpio`.

## Usage

Once the daemon is running, use the `fan` command as the same user running the daemon:

```sh
fan       # Show CPU temperature, requested fan speed and mode
fan 50    # Set manual speed to 50%
fan 100   # Set manual speed to 100%
fan -r    # Return to automatic mode
```

Manual speeds are percentages from 0 to 100. Settings are retained until changed, including across service restarts. Return to automatic mode when manual control is no longer needed.

The displayed fan speed is the requested PWM duty cycle, not measured fan RPM or necessarily the duty currently applied by the daemon.

## NixOS installation

Add the controller to your system flake inputs:

```nix
inputs.fan-controller = {
  url = "github:To999999999/fan-controller";
  inputs.nixpkgs.follows = "nixpkgs";
};
```

Include the module in your `nixosSystem` module list:

```nix
fan-controller.nixosModules.default
```

The `fan-controller` input needs to be available in the flake's `outputs` arguments. Enable the service in your NixOS configuration:

```nix
services.fan = {
  enable = true;
  user = "pi";  # An existing system user

  gpioPin = 18;
  pwmFrequency = 250;

  tempMin = 45.0;
  tempMax = 75.0;
  minDuty = 0.35;
};
```

The module installs the executable, configures GPIO permissions, generates the default configuration, and manages the `fan.service` systemd unit. No overlay or extra Python environment is required.

Rebuild your system (replace `pi` with your configuration name if necessary):

```sh
sudo nixos-rebuild switch --flake .#pi
```

If GPIO group membership has just changed, log out and reconnect before using the command as that user.

### NixOS options

All options are under `services.fan`.

| Option | Default | Description |
| --- | --- | --- |
| `enable` | `false` | Enable the controller service. |
| `package` | Built-in fan package | Override the package used by the service. |
| `user` | `"pi"` | Existing user that runs the daemon. |
| `gpioPin` | `18` | BCM GPIO line number. |
| `pwmFrequency` | `250` | PWM frequency in Hz. |
| `tempMin` | `35.0` | Temperature at which automatic cooling begins, in °C. |
| `tempMax` | `70.0` | Temperature at which the requested fan duty reaches 100%, in °C. |
| `minDuty` | `0.40` | Duty cycle at `tempMin`, expressed as a fraction from 0 to 1. |
| `checkInterval` | `5.0` | Seconds between temperature/configuration checks. |
| `minChangeInterval` | `60.0` | Minimum seconds between ordinary automatic speed changes. |

Use a maximum temperature greater than the minimum, positive intervals and PWM frequency, and a minimum duty suitable for your fan.

### Standalone Nix package

On a supported Linux system (`aarch64-linux` or `x86_64-linux`):

```sh
nix run github:To999999999/fan-controller -- --help
```

Alternatively, from a local checkout:

```sh
nix build
./result/bin/fan --help
```

These commands build or run the executable only. They do not configure GPIO permissions, persistent state or a systemd service. Actual fan control requires compatible Raspberry Pi hardware and permissions.

## Installation without Nix

On Raspberry Pi OS with `python3-lgpio` available:

```sh
sudo apt install git python3-lgpio procps

git clone https://github.com/To999999999/fan-controller.git
cd fan-controller

sudo install -m 755 fan.py /usr/local/bin/fan
```

The controller expects access to `/dev/gpiochip0` and the CPU thermal sensor. On Raspberry Pi OS with its usual GPIO permissions, ensure your account belongs to the `gpio` group:

```sh
sudo usermod -aG gpio "$USER"
sudo install -d -o "$USER" -g gpio -m 0750 /var/lib/fan
```

Log out and reconnect after adding the group. Adjust GPIO permissions for other distributions if necessary; the controller does not need to run as root when permissions are configured correctly.

Start the daemon in the foreground:

```sh
fan --daemon
```

From another terminal, under the same user, use the commands in [Usage](#usage).

### Optional systemd service

To start the daemon automatically on boot, create `/etc/systemd/system/fan.service` on a non-NixOS system:

```ini
[Unit]
Description=PWM Fan Controller

[Service]
Type=simple
User=pi
Group=gpio
StateDirectory=fan
StateDirectoryMode=0750
WorkingDirectory=/var/lib/fan
ExecStart=/usr/local/bin/fan --daemon
Restart=always

[Install]
WantedBy=multi-user.target
```

Replace `pi` with the account you configured above. Stop any foreground instance before starting the service; only one daemon should control the GPIO line.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now fan.service
```

## Configuration

On NixOS, manage the default configuration through `services.fan` options. On other distributions, the built-in defaults work without a configuration file. To override them, create `/etc/fan/default-config.json` with the desired settings.

Example with a 45–75 °C operating range:

```json
{
  "TEMP_MIN": 45.0,
  "TEMP_MAX": 75.0,
  "MIN_DUTY": 0.35,
  "PWM_PIN": 18,
  "PWM_FREQUENCY": 250,
  "CHECK_INTERVAL": 5.0,
  "MIN_CHANGE_INTERVAL": 60.0,
  "MODE": "auto",
  "MANUAL_DUTY": 0
}
```

Configuration is loaded in the following order:

1. Built-in defaults in `fan.py`.
2. Default configuration at `/etc/fan/default-config.json`, if present.
3. Persistent runtime settings at `/var/lib/fan/config.json`, if present.

Only `MODE` and `MANUAL_DUTY` are read from the runtime file. Other settings come from the default configuration. GPIO pin and PWM frequency changes require a daemon restart.

The legacy command-line tuning flags (`-m`, `-x`, `-d`, `-i`, `-s`) do not persist configuration changes in the current implementation. Use the configuration file or NixOS options instead.

## Automatic mode

The requested fan duty follows a linear curve:

| CPU temperature | Requested fan duty |
| --- | --- |
| Below `TEMP_MIN` | 0% |
| At `TEMP_MIN` | `MIN_DUTY × 100%` |
| Between `TEMP_MIN` and `TEMP_MAX` | Linear increase to 100% |
| At or above `TEMP_MAX` | 100% |

For example, with a temperature range of 45–75 °C and a minimum duty of 35%, the requested duty at 60 °C is approximately 68%.

The daemon checks the temperature every `CHECK_INTERVAL` seconds. Ordinary automatic changes are applied only after `MIN_CHANGE_INTERVAL` seconds and when the requested duty differs from the last applied duty by at least 10 percentage points. Mode changes and explicit CLI update notifications bypass the settling delay, and manual duty changes are also applied without that delay.

**Important:** The settling delay and duty threshold also apply when the requested speed reaches 100%. Manual mode overrides the temperature curve, and the daemon requests 0% duty on shutdown. This is a fan controller, not an independent thermal safety system. Verify that the hardware, PWM polarity, GPIO chip and pin, fan starting duty and cooling behavior are appropriate for your setup before unattended use.

## Service management and troubleshooting

```sh
systemctl status fan.service
journalctl -u fan.service -n 50
sudo systemctl restart fan.service
```

These commands apply to the NixOS service and the optional standalone systemd service.

If GPIO access fails, check the device permissions and service user:

```sh
ls -l /dev/gpiochip*
id
```

If the fan does not react as expected, verify the GPIO line, PWM wiring and configuration, and make sure no other process is controlling the same GPIO line.

## Updating

With NixOS, update the controller's flake input from your system configuration directory and rebuild:

```sh
nix flake update fan-controller
sudo nixos-rebuild switch --flake .#pi
```

Without Nix, update your local checkout, reinstall the script and restart the daemon:

```sh
git pull
sudo install -m 755 fan.py /usr/local/bin/fan
sudo systemctl restart fan.service
```

If you run the controller in a terminal rather than as a service, stop and relaunch the daemon instead.

## Repository structure

```text
fan-controller/
├── fan.py       # Python daemon and CLI
├── flake.nix    # Standalone Nix package and NixOS module
├── flake.lock   # Pinned Nix dependencies
└── README.md
```

The lock file pins the standalone flake's nixpkgs input. NixOS configurations can override that input with `follows`, and the NixOS module builds the package using the system's own package set.

To create or update the standalone lock file:

```sh
nix flake lock
nix flake update nixpkgs  # Update the pinned revision when desired
```

Commit `flake.lock` alongside `flake.nix` so standalone builds use the recorded dependency revision.
