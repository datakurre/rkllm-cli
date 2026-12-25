{ pkgs, ... }:
{
  config.outputs.airockchip = {
    librknnrt = pkgs.callPackage ./pkgs/librknnrt.nix { };
    librkllmrt = pkgs.callPackage ./pkgs/librkllmrt.nix { };
  };
}
