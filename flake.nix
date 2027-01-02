{
  description = "rkllm-cli";
  inputs = {
    nixpkgs.url = "github:nixos/nixpkgs/nixos-26.11";
    pyproject-nix.url = "github:pyproject-nix/pyproject.nix";
    pyproject-nix.inputs.nixpkgs.follows = "nixpkgs";
    uv2nix.url = "github:pyproject-nix/uv2nix";
    uv2nix.inputs.nixpkgs.follows = "nixpkgs";
    uv2nix.inputs.pyproject-nix.follows = "pyproject-nix";
    pyproject-build-systems.url = "github:pyproject-nix/build-system-pkgs";
    pyproject-build-systems.inputs.nixpkgs.follows = "nixpkgs";
    pyproject-build-systems.inputs.pyproject-nix.follows = "pyproject-nix";
    pyproject-build-systems.inputs.uv2nix.follows = "uv2nix";
    gitignore.url = "github:hercules-ci/gitignore.nix";
    gitignore.inputs.nixpkgs.follows = "nixpkgs";
  };
  outputs =
    {
      self,
      nixpkgs,
      pyproject-nix,
      uv2nix,
      pyproject-build-systems,
      gitignore,
    }:
    let
      pkgsFor =
        system:
        import nixpkgs {
          config = {
            allowUnfree = true;
          };
          inherit system;
        };
      pkgsAarch64 = pkgsFor "aarch64-linux";
      pkgsX86_64 = pkgsFor "x86_64-linux";
      webuiAarch64 = pkgsAarch64.callPackage ./pkgs/webui.nix { };
      webuiX86_64 = pkgsX86_64.callPackage ./pkgs/webui.nix { };
      tonttuAarch64 = pkgsAarch64.callPackage ./pkgs/tonttu.nix { };
      tonttuX86_64 = pkgsX86_64.callPackage ./pkgs/tonttu.nix { };
      playwrightFetchAarch64 = pkgsAarch64.callPackage ./pkgs/playwright-fetch.nix { };
      playwrightFetchX86_64 = pkgsX86_64.callPackage ./pkgs/playwright-fetch.nix { };
      mkRkllmCli =
        {
          offline ? false,
        }:
        let
          workspace = uv2nix.lib.workspace.loadWorkspace {
            workspaceRoot = ./.;
          };
          overlay = workspace.mkPyprojectOverlay {
            sourcePreference = "wheel";
          };
          pythonSet =
            (pkgsAarch64.callPackage pyproject-nix.build.packages {
              python = pkgsAarch64.python312;
            }).overrideScope
              (
                pkgsAarch64.lib.composeManyExtensions [
                  pyproject-build-systems.overlays.wheel
                  overlay
                  (import ./overrides.nix { pkgs = pkgsAarch64; })
                ]
              );
          librkllmrt = pkgsAarch64.callPackage ./pkgs/librkllmrt.nix { };
          librknnrt = pkgsAarch64.callPackage ./pkgs/librknnrt.nix { };
          runtimeTools = [
            pkgsAarch64.bubblewrap
            pkgsAarch64.tini
            pkgsAarch64.ffmpeg-headless
            pkgsAarch64.poppler-utils
            pkgsAarch64.exiftool
            pkgsAarch64.imagemagick
            pkgsAarch64.libreoffice
            pkgsAarch64.libvoikko
            pkgsAarch64.voikko-fi
          ]
          ++ pkgsAarch64.lib.optionals (!offline) [ playwrightFetchAarch64 ];
          inherit (pkgsAarch64.callPackages pyproject-nix.build.util { }) mkApplication;
        in
        (mkApplication {
          venv = pythonSet.mkVirtualEnv "rkllm-cli" workspace.deps.default;
          package = pythonSet.rkllm-cli;
        }).overrideAttrs
          (old: {
            pname = if offline then "rkllm-cli-offline" else (old.pname or "rkllm-cli");
            nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ pkgsAarch64.makeWrapper ];
            propagatedBuildInputs = (old.propagatedBuildInputs or [ ]) ++ runtimeTools;
            postInstall = (old.postInstall or "") + ''
              wrapProgram $out/bin/rkllm \
                --prefix PATH : ${pkgsAarch64.lib.makeBinPath runtimeTools} \
                --set-default LIBRKLLMRT_PATH ${librkllmrt}/lib/librkllmrt.so \
                --set-default LIBRKNNRT_PATH ${librknnrt}/lib/librknnrt.so \
                --set-default LIBVOIKKO_PATH ${pkgsAarch64.libvoikko}/lib/libvoikko.so \
                --set-default VOIKKO_DICTIONARY_PATH ${pkgsAarch64.voikko-fi}/share/voikko-fi \
                --set-default RKLLM_WEBUI_DIR ${webuiAarch64} \
                ${pkgsAarch64.lib.optionalString offline "--set-default RKLLM_OFFLINE 1"}
            '';
            meta = (old.meta or { }) // {
              mainProgram = "rkllm";
            };
          });
    in
    {
      packages.x86_64-linux = {
        webui = webuiX86_64;
        tonttu = tonttuX86_64;
        playwright-fetch = playwrightFetchX86_64;
      };
      packages.aarch64-linux = {
        webui = webuiAarch64;
        tonttu = tonttuAarch64;
        playwright-fetch = playwrightFetchAarch64;
        rkllm-cli = mkRkllmCli { offline = false; };
        rkllm-cli-offline = mkRkllmCli { offline = true; };
        default = self.packages.aarch64-linux.rkllm-cli;
      };

      nixosModules.default =
        {
          config,
          lib,
          pkgs,
          ...
        }:
        let
          cfg = config.services.rkllm-serve;
        in
        {
          options.services.rkllm-serve = {
            enable = lib.mkEnableOption "rkllm serve local NPU inference server";
            package = lib.mkOption {
              type = lib.types.package;
              default = self.packages.${pkgs.stdenv.hostPlatform.system}.rkllm-cli;
              description = "rkllm-cli package to run.";
            };
            configFile = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Filesystem path to rkllm.toml serve configuration file (kept out of /nix/store).";
            };
            modelsDir = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Filesystem directory of .rkllm and *-vision*.rknn models to auto-discover.";
            };
            offline = lib.mkOption {
              type = lib.types.bool;
              default = true;
              description = "Run in air-gapped --offline mode.";
            };
            host = lib.mkOption {
              type = lib.types.str;
              default = "127.0.0.1";
              description = "Bind address.";
            };
            port = lib.mkOption {
              type = lib.types.port;
              default = 8080;
              description = "Listen port.";
            };
            trustedProxies = lib.mkOption {
              type = lib.types.listOf lib.types.str;
              default = [ ];
              description = "Trusted reverse-proxy IPs or CIDRs allowed to forward Host/X-Forwarded-Host/Proto (e.g. [ \"127.0.0.1\" \"::1\" ] for Tailscale Serve).";
            };
            tlsCert = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Optional filesystem path to TLS certificate PEM file for HTTPS.";
            };
            tlsKey = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Optional filesystem path to TLS private key PEM file for HTTPS.";
            };
            pyodideCacheDir = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Optional filesystem path to a pre-warmed Pyodide cache directory.";
            };
            environmentFile = lib.mkOption {
              type = lib.types.nullOr lib.types.str;
              default = null;
              description = "Optional systemd EnvironmentFile path for secrets such as RKLLM_API_KEY.";
            };
          };

          config = lib.mkIf cfg.enable {
            users.groups.rkllm = { };
            users.users.rkllm = {
              isSystemUser = true;
              group = "rkllm";
              extraGroups = [
                "video"
                "render"
              ];
              home = "/var/lib/rkllm";
            };

            systemd.services.rkllm-serve = {
              description = "RKLLM NPU OpenAI-compatible Server";
              after = [ "network.target" ];
              wantedBy = [ "multi-user.target" ];
              environment = {
                HOME = "/var/lib/rkllm";
                XDG_DATA_HOME = "/var/lib/rkllm";
                XDG_CACHE_HOME = "/var/cache/rkllm";
              }
              // lib.optionalAttrs cfg.offline {
                RKLLM_OFFLINE = "1";
                HF_HUB_OFFLINE = "1";
                TRANSFORMERS_OFFLINE = "1";
              }
              // lib.optionalAttrs (cfg.pyodideCacheDir != null) {
                RKLLM_PYODIDE_CACHE_DIR = cfg.pyodideCacheDir;
              };
              serviceConfig = {
                User = "rkllm";
                Group = "rkllm";
                SupplementaryGroups = [
                  "video"
                  "render"
                ];
                UMask = "0077";
                StateDirectory = "rkllm";
                CacheDirectory = "rkllm";
                ProtectSystem = "strict";
                ProtectHome = true;
                PrivateTmp = true;
                CapabilityBoundingSet = "";
                RestrictSUIDSGID = true;
                LockPersonality = true;
                # bwrap user-namespace sandboxes still work under NoNewPrivileges=true;
                # RestrictNamespaces is intentionally omitted so bwrap can create namespaces.
                NoNewPrivileges = true;
                RestrictAddressFamilies = [
                  "AF_UNIX"
                  "AF_INET"
                  "AF_INET6"
                ];
                DevicePolicy = "closed";
                DeviceAllow = [
                  "/dev/rknpu rw"
                  "/dev/dri rw"
                  "/dev/dma_heap rw"
                ];
                ExecStart = lib.escapeShellArgs (
                  [
                    "${lib.getExe cfg.package}"
                    "serve"
                    "--host"
                    cfg.host
                    "--port"
                    (toString cfg.port)
                  ]
                  ++ lib.concatMap (p: [
                    "--trusted-proxy"
                    p
                  ]) cfg.trustedProxies
                  ++ lib.optionals (cfg.configFile != null) [
                    "--config"
                    cfg.configFile
                  ]
                  ++ lib.optionals (cfg.modelsDir != null) [
                    "--models-dir"
                    cfg.modelsDir
                  ]
                  ++ lib.optionals cfg.offline [ "--offline" ]
                  ++ lib.optionals (cfg.tlsCert != null && cfg.tlsKey != null) [
                    "--tls-cert"
                    cfg.tlsCert
                    "--tls-key"
                    cfg.tlsKey
                  ]
                );
                Restart = "on-failure";
                RestartSec = "5s";
              }
              // lib.optionalAttrs (cfg.environmentFile != null) {
                EnvironmentFile = cfg.environmentFile;
              };
            };
          };
        };
    };
}
