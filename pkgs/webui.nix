{
  lib,
  stdenv,
  fetchurl,
  elmPackages,
  esbuild,
}:
let
  quickjsCoreTarball = fetchurl {
    url = "https://registry.npmjs.org/quickjs-emscripten-core/-/quickjs-emscripten-core-0.32.0.tgz";
    hash = "sha256-LqRGGlTochet8/KzJ8Ew2PawNOM0+efYfAWA0EBqIG4=";
  };

  quickjsFfiTypesTarball = fetchurl {
    url = "https://registry.npmjs.org/@jitl/quickjs-ffi-types/-/quickjs-ffi-types-0.32.0.tgz";
    hash = "sha256-178YdF2PshRFh/z9FZgqGoc0f2Z1U4YVYjwyZ8UZZbE=";
  };

  quickjsWasmTarball = fetchurl {
    url = "https://registry.npmjs.org/@jitl/quickjs-wasmfile-release-sync/-/quickjs-wasmfile-release-sync-0.32.0.tgz";
    hash = "sha256-hFkFOEHWsFMge3Aoe1ptdi/VYIo5CLQJVsWqMXjc+cg=";
  };

  pyodideLockJson = fetchurl {
    url = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/pyodide-lock.json";
    hash = "sha256-XcL8EZEIvBSMdFfchudnW1yH4cr9QgucNMHq73s2wBA=";
  };
in
stdenv.mkDerivation {
  pname = "rkllm-webui";
  version = "0.0.1";

  src = lib.fileset.toSource {
    root = ../webui;
    fileset = lib.fileset.unions [
      ../webui/elm.json
      ../webui/src
      ../webui/index.html
      ../webui/sandbox.html
      ../webui/quickjs-entry.mjs
      ../webui/manifest.webmanifest
      ../webui/sw.js
      ../webui/icon.svg
    ];
  };

  nativeBuildInputs = [
    elmPackages.elm
    esbuild
  ];

  configurePhase = elmPackages.fetchElmDeps {
    elmPackages = import ../webui/elm-srcs.nix;
    elmVersion = elmPackages.elm.version;
    registryDat = ../webui/registry.dat;
  };

  buildPhase = ''
    runHook preBuild

    elm make src/Main.elm --optimize --output=elm.js

    mkdir -p node_modules/quickjs-emscripten-core node_modules/@jitl/quickjs-ffi-types node_modules/@jitl/quickjs-wasmfile-release-sync
    tar -xzf ${quickjsCoreTarball} --strip-components=1 -C node_modules/quickjs-emscripten-core
    tar -xzf ${quickjsFfiTypesTarball} --strip-components=1 -C node_modules/@jitl/quickjs-ffi-types
    tar -xzf ${quickjsWasmTarball} --strip-components=1 -C node_modules/@jitl/quickjs-wasmfile-release-sync

    mkdir -p vendor/quickjs vendor/pyodide
    esbuild quickjs-entry.mjs \
      --bundle \
      --format=iife \
      --global-name=QuickJSBundle \
      --minify \
      --platform=browser \
      --define:import.meta.url=\"https://sandbox.invalid/quickjs.js\" \
      --outfile=vendor/quickjs/quickjs.js
    cp node_modules/@jitl/quickjs-wasmfile-release-sync/dist/emscripten-module.wasm vendor/quickjs/
    cp ${pyodideLockJson} vendor/pyodide/pyodide-lock.json

    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out/vendor/quickjs $out/vendor/pyodide
    cp index.html sandbox.html elm.js manifest.webmanifest sw.js icon.svg $out/
    cp vendor/quickjs/quickjs.js vendor/quickjs/emscripten-module.wasm $out/vendor/quickjs/
    cp vendor/pyodide/pyodide-lock.json $out/vendor/pyodide/
    runHook postInstall
  '';

  meta = {
    description = "Local-first Elm PWA web UI with browser WASM sandboxes for rkllm serve";
    platforms = lib.platforms.unix;
  };
}
