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
      pkgs = import nixpkgs {
        config = {
          allowUnfree = true;
        };
        system = "aarch64-linux";
      };
    in
    {
      packages.aarch64-linux.rkllm-cli =
        let
          workspace = uv2nix.lib.workspace.loadWorkspace {
            workspaceRoot = ./.;
          };
          overlay = workspace.mkPyprojectOverlay {
            sourcePreference = "wheel";
          };
          pythonSet =
            (pkgs.callPackage pyproject-nix.build.packages {
              python = pkgs.python312;
            }).overrideScope
              (
                pkgs.lib.composeManyExtensions [
                  pyproject-build-systems.overlays.wheel
                  overlay
                  (import ./overrides.nix { pkgs = pkgs; })
                ]
              );
          librkllmrt = pkgs.callPackage ./pkgs/librkllmrt.nix { };
          inherit (pkgs.callPackages pyproject-nix.build.util { }) mkApplication;
        in
        (mkApplication {
          venv = pythonSet.mkVirtualEnv "rkllm-cli" workspace.deps.default;
          package = pythonSet.rkllm-cli;
        }).overrideAttrs
          (old: {
            nativeBuildInputs = (old.nativeBuildInputs or [ ]) ++ [ pkgs.makeWrapper ];
            postInstall = (old.postInstall or "") + ''
              wrapProgram $out/bin/rkllm --set-default LIBRKLLMRT_PATH ${librkllmrt}/lib/librkllmrt.so
            '';
            meta = (old.meta or { }) // {
              mainProgram = "rkllm";
            };
          });
      packages.aarch64-linux.default = self.packages.aarch64-linux.rkllm-cli;
    };
}
