{
  description = "Raspberry Pi PWM fan controller";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { nixpkgs, ... }:

    let
      systems = [
        "aarch64-linux"
        "x86_64-linux"
      ];

      # -----------------------------------------------------------------------
      # Package
      # -----------------------------------------------------------------------

      mkFanPackage = pkgs:
        let
          python = pkgs.python3.withPackages (ps: [
            ps.lgpio
          ]);
        in
        pkgs.runCommand "fan-0.1.0" {
          meta = {
            description = "PWM fan controller for Raspberry Pi";
            mainProgram = "fan";
          };
        } ''
          install -Dm755 ${./fan.py} "$out/bin/fan"

          substituteInPlace "$out/bin/fan" \
            --replace-fail \
              '#!/usr/bin/env python3' \
              '#!${python}/bin/python3' \
            --replace-fail \
              '"pkill"' \
              '"${pkgs.procps}/bin/pkill"'
        '';
    in
    {
      # -----------------------------------------------------------------------
      # Standalone packages
      # -----------------------------------------------------------------------

      packages = nixpkgs.lib.genAttrs systems (system: {
        default = mkFanPackage nixpkgs.legacyPackages.${system};
      });

      # -----------------------------------------------------------------------
      # NixOS module
      # -----------------------------------------------------------------------

      nixosModules.default = { config, lib, pkgs, ... }:

        let
          cfg = config.services.fan;

          defaultConfig = {
            TEMP_MIN = cfg.tempMin;
            TEMP_MAX = cfg.tempMax;
            MIN_DUTY = cfg.minDuty;
            PWM_PIN = cfg.gpioPin;
            PWM_FREQUENCY = cfg.pwmFrequency;
            CHECK_INTERVAL = cfg.checkInterval;
            MIN_CHANGE_INTERVAL = cfg.minChangeInterval;
            MODE = "auto";
            MANUAL_DUTY = 0;
          };
        in
        {
          # -------------------------------------------------------------------
          # Options
          # -------------------------------------------------------------------

          options.services.fan = {
            enable = lib.mkEnableOption "PWM fan controller";

            package = lib.mkOption {
              type = lib.types.package;
              default = mkFanPackage pkgs;
              description = "Fan controller package.";
            };

            user = lib.mkOption {
              type = lib.types.str;
              default = "pi";
            };

            gpioPin = lib.mkOption {
              type = lib.types.int;
              default = 18;
            };

            pwmFrequency = lib.mkOption {
              type = lib.types.int;
              default = 250;
            };

            tempMin = lib.mkOption {
              type = lib.types.float;
              default = 35.0;
            };

            tempMax = lib.mkOption {
              type = lib.types.float;
              default = 70.0;
            };

            minDuty = lib.mkOption {
              type = lib.types.float;
              default = 0.40;
            };

            checkInterval = lib.mkOption {
              type = lib.types.float;
              default = 5.0;
            };

            minChangeInterval = lib.mkOption {
              type = lib.types.float;
              default = 60.0;
            };
          };

          config = lib.mkIf cfg.enable {

            # -----------------------------------------------------------------
            # GPIO permissions
            # -----------------------------------------------------------------

            users.groups.gpio = { };

            users.users.${cfg.user}.extraGroups = [
              "gpio"
            ];

            services.udev.extraRules = ''
              KERNEL=="gpiochip*", GROUP="gpio", MODE="0660"
              KERNEL=="gpiomem", GROUP="gpio", MODE="0660"
            '';

            # -----------------------------------------------------------------
            # Installation and configuration
            # -----------------------------------------------------------------

            environment.systemPackages = [
              cfg.package
            ];

            environment.etc."fan/default-config.json".text =
              builtins.toJSON defaultConfig;

            # -----------------------------------------------------------------
            # Systemd service
            # -----------------------------------------------------------------

            systemd.services.fan = {
              description = "PWM Fan Controller";

              wantedBy = [
                "multi-user.target"
              ];

              preStart = ''
                if [ ! -e /var/lib/fan/config.json ]; then
                  ${pkgs.coreutils}/bin/install \
                    -m 0640 \
                    /etc/fan/default-config.json \
                    /var/lib/fan/config.json
                fi
              '';

              serviceConfig = {
                Type = "simple";

                User = cfg.user;
                Group = "gpio";

                StateDirectory = "fan";
                StateDirectoryMode = "0750";
                WorkingDirectory = "/var/lib/fan";

                ExecStart = "${cfg.package}/bin/fan --daemon";

                Restart = "always";
              };
            };
          };
        };
    };
}
