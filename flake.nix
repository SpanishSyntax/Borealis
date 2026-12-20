{
  description = "Borealis - Pluggable Atmospheric & Context-Aware Wallpaper Decision Engine";

  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
    prism = {
      url = "github:SpanishSyntax/Prism";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs = {
    self,
    nixpkgs,
    flake-utils,
    prism,
  }: let
    systems = flake-utils.lib.defaultSystems;
  in
    flake-utils.lib.eachSystem systems (system: let
      pkgs = import nixpkgs {
        inherit system;
        overlays = [prism.overlays.default];
      };
      lib = pkgs.lib;

      borealisPackage = pkgs.python3Packages.buildPythonApplication {
        pname = "borealis-wallpaper";
        version = "0.2.0";
        src = lib.cleanSource ./.;
        pyproject = true;

        build-system = [
          pkgs.python3Packages.setuptools
        ];

        propagatedBuildInputs = [
          pkgs.python3Packages.prism
          pkgs.python3Packages.pillow
        ];

        nativeBuildInputs = [
          pkgs.makeWrapper
        ];

        nativeCheckInputs = [
          pkgs.python3Packages.pytestCheckHook
        ];

        postFixup = ''
          wrapProgram $out/bin/borealis \
            --prefix PATH : ${lib.makeBinPath [pkgs.procps]}
        '';

        doCheck = true;

        meta = with lib; {
          description = "Pluggable atmospheric, astronomical, and context-aware wallpaper decision engine";
          homepage = "https://github.com/SpanishSyntax/Borealis";
          license = licenses.mit;
          mainProgram = "borealis";
        };
      };

      wallpapersPackage = pkgs.fetchzip {
        url = "https://github.com/SpanishSyntax/Borealis/releases/download/v0.1.0/wallpapers.tar.gz";
        hash = "sha256-S7mz5jrkJa2fF0B0zc/luO/c+rmRDLGzYfsrdamn040=";
        stripRoot = false;
      };
    in {
      packages = {
        default = borealisPackage;
        borealis = borealisPackage;
        wallpapers = wallpapersPackage;
      };

      checks = {
        borealis = borealisPackage;
      };

      apps = {
        default = {
          type = "app";
          program = "${borealisPackage}/bin/borealis";
        };
        borealis = {
          type = "app";
          program = "${borealisPackage}/bin/borealis";
        };
      };

      devShells.default = pkgs.mkShell {
        packages = with pkgs; [
          (python3.withPackages (ps: [
            ps.setuptools
            ps.pytest
            ps.prism
            ps.pillow
          ]))
          procps
          awww
        ];
      };
    })
    // {
      overlays = {
        default = final: prev: {
          borealis = self.packages.${prev.stdenv.hostPlatform.system}.default;
        };
        borealis = self.overlays.default;
      };

      nixosModules = {
        default = self.nixosModules.borealis;
        borealis = {
          config,
          lib,
          pkgs,
          ...
        }: let
          cfg = config.programs.borealis;
          system = pkgs.stdenv.hostPlatform.system;
        in {
          options.programs.borealis = {
            enable = lib.mkEnableOption "Borealis dynamic atmospheric wallpaper engine";
            package = lib.mkOption {
              type = lib.types.package;
              default = self.packages.${system}.default;
              description = "The Borealis package to install system-wide.";
            };
          };
          config = lib.mkIf cfg.enable {
            environment.systemPackages = [cfg.package];
          };
        };
      };

      homeManagerModules = {
        default = self.homeManagerModules.borealis;
        borealis = {
          config,
          lib,
          pkgs,
          ...
        }: let
          cfg = config.services.borealis;
          tomlFormat = pkgs.formats.toml {};

          system = pkgs.stdenv.hostPlatform.system;
          defaultBorealis = self.packages.${system}.default;
          defaultWallpapers = self.packages.${system}.wallpapers;

          finalSettings = lib.recursiveUpdate {
            general = {
              target = cfg.target;
              policy = cfg.policy;
              cooldown = cfg.cooldown;
            };
          } cfg.settings;

          resolvedDirs =
            (lib.optional cfg.includeDefaultWallpapers defaultWallpapers)
            ++ (lib.optional (cfg.wallpaperDir != null) cfg.wallpaperDir)
            ++ cfg.extraWallpaperDirs;

          dirArgs =
            if resolvedDirs == []
            then "-d ${config.home.homeDirectory}/.local/share/wallpapers"
            else lib.concatMapStringsSep " " (d: "-d ${toString d}") resolvedDirs;
        in {
          options.services.borealis = {
            enable = lib.mkEnableOption "Borealis atmospheric wallpaper engine";

            package = lib.mkOption {
              type = lib.types.package;
              default = defaultBorealis;
              description = "The Borealis package to use.";
            };

            includeDefaultWallpapers = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Whether to include bundled curated wallpapers.";
            };

            wallpaperDir = lib.mkOption {
              type = lib.types.nullOr (lib.types.either lib.types.path lib.types.str);
              default = null;
              description = "Primary directory containing wallpapers.";
            };

            extraWallpaperDirs = lib.mkOption {
              type = lib.types.listOf (lib.types.either lib.types.path lib.types.str);
              default = [];
              description = "Additional wallpaper directories to index.";
            };

            target = lib.mkOption {
              type = lib.types.enum ["auto" "caelestia" "awww" "swww" "hyprpaper" "command" "none"];
              default = "auto";
              description = "Output target preset.";
            };

            policy = lib.mkOption {
              type = lib.types.enum ["adaptive" "mirror" "contrary" "palette"];
              default = "adaptive";
              description = "Selection policy strategy.";
            };

            cooldown = lib.mkOption {
              type = lib.types.int;
              default = 120;
              description = "Minimum seconds between automatic switches.";
            };

            interval = lib.mkOption {
              type = lib.types.str;
              default = "10m";
              description = "Systemd timer cadence (e.g. '10m', '15m').";
            };

            settings = lib.mkOption {
              type = tomlFormat.type;
              default = {};
              description = "Extra settings merged into borealis.toml.";
            };
          };

          config = lib.mkIf cfg.enable {
            home.packages =
              [cfg.package]
              ++ lib.optional ((cfg.target == "awww" || cfg.target == "auto") && (pkgs ? awww)) pkgs.awww
              ++ lib.optional (cfg.target == "swww" && (pkgs ? swww)) pkgs.swww;

            xdg.configFile."borealis/borealis.toml" = lib.mkIf (cfg.settings != {}) {
              source = tomlFormat.generate "borealis.toml" finalSettings;
            };

            systemd.user.services.borealis = {
              Unit = {
                Description = "Borealis Atmospheric Wallpaper Apply";
                After = ["graphical-session.target" "caelestia.service"];
                ConditionEnvironment = "!XDG_CURRENT_DESKTOP=GNOME";
              };
              Service = {
                Type = "oneshot";
                EnvironmentFile = "-%t/uwsm/env_session.conf";
                ExecStart = "${cfg.package}/bin/borealis ${dirArgs} -t ${cfg.target} -p ${cfg.policy} apply";
              };
            };

            systemd.user.timers.borealis = {
              Unit = {
                Description = "Borealis Periodic Wallpaper Timer";
                PartOf = ["graphical-session.target"];
              };
              Timer = {
                OnStartupSec = "15s";
                OnUnitActiveSec = cfg.interval;
                Unit = "borealis.service";
              };
              Install = {
                WantedBy = ["graphical-session.target"];
              };
            };
          };
        };
      };
    };
}
