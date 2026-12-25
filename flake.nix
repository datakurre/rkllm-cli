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
    in
    {
      packages.x86_64-linux = {
        webui = webuiX86_64;
      };
      packages.aarch64-linux = {
        webui = webuiAarch64;
        rkllm-cli =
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
            inherit (pkgsAarch64.callPackages pyproject-nix.build.util { }) mkApplication;
          in
          (mkApplication {
            venv = pythonSet.mkVirtualEnv "rkllm-cli" workspace.deps.default;
            package = pythonSet.rkllm-cli;
          }).overrideAttrs
            (old: {
              nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ pkgsAarch64.makeWrapper ];
              postInstall = (old.postInstall or "") + ''
                wrapProgram $out/bin/rkllm \
                  --set-default LIBRKLLMRT_PATH ${librkllmrt}/lib/librkllmrt.so \
                  --set-default LIBRKNNRT_PATH ${librknnrt}/lib/librknnrt.so \
                  --set-default RKLLM_WEBUI_DIR ${webuiAarch64}
              '';
              meta = (old.meta or { }) // {
                mainProgram = "rkllm";
              };
            });
        default = self.packages.aarch64-linux.rkllm-cli;
      };
    };
}
