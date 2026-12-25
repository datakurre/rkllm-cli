{
  lib,
  stdenv,
  elmPackages,
}:
stdenv.mkDerivation {
  pname = "rkllm-webui";
  version = "0.0.1";

  src = lib.fileset.toSource {
    root = ../webui;
    fileset = lib.fileset.unions [
      ../webui/elm.json
      ../webui/src
      ../webui/index.html
      ../webui/manifest.webmanifest
      ../webui/sw.js
      ../webui/icon.svg
    ];
  };

  nativeBuildInputs = [
    elmPackages.elm
  ];

  configurePhase = elmPackages.fetchElmDeps {
    elmPackages = import ../webui/elm-srcs.nix;
    elmVersion = elmPackages.elm.version;
    registryDat = ../webui/registry.dat;
  };

  buildPhase = ''
    runHook preBuild
    elm make src/Main.elm --optimize --output=elm.js
    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out
    cp index.html elm.js manifest.webmanifest sw.js icon.svg $out/
    runHook postInstall
  '';

  meta = {
    description = "Local-first Elm PWA web UI for rkllm serve";
    platforms = lib.platforms.unix;
  };
}
