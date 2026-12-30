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

  fflateTarball = fetchurl {
    url = "https://registry.npmjs.org/fflate/-/fflate-0.8.4.tgz";
    hash = "sha256-+3QqK7vWpor+gUpgrhCeGEM+L+5KakmA897AFBMGyVI=";
  };

  txmlTarball = fetchurl {
    url = "https://registry.npmjs.org/txml/-/txml-6.0.4.tgz";
    hash = "sha256-54IXLORRDU+x2OLCdSZonY/2taPzkGzw7jf+rsQkjMI=";
  };

  unpdfTarball = fetchurl {
    url = "https://registry.npmjs.org/unpdf/-/unpdf-3.1.0.tgz";
    hash = "sha256-6tw5rkwgDZ+IVyykhio5JxHZtaFmokJoHHBHAC09d60=";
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
      ../webui/app.js
      ../webui/sandbox.html
      ../webui/quickjs-entry.mjs
      ../webui/docs-entry.mjs
      ../webui/manifest.webmanifest
      ../webui/sw.js
      ../webui/icon.svg
      ../webui/icon-maskable.svg
      ../webui/favicon.ico
      ../webui/apple-touch-icon.png
      ../webui/icon-192.png
      ../webui/icon-512.png
      ../webui/icon-maskable-512.png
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

    mkdir -p node_modules/quickjs-emscripten-core node_modules/@jitl/quickjs-ffi-types node_modules/@jitl/quickjs-wasmfile-release-sync node_modules/fflate node_modules/txml node_modules/unpdf
    tar -xzf ${quickjsCoreTarball} --strip-components=1 -C node_modules/quickjs-emscripten-core
    tar -xzf ${quickjsFfiTypesTarball} --strip-components=1 -C node_modules/@jitl/quickjs-ffi-types
    tar -xzf ${quickjsWasmTarball} --strip-components=1 -C node_modules/@jitl/quickjs-wasmfile-release-sync
    tar -xzf ${fflateTarball} --strip-components=1 -C node_modules/fflate
    tar -xzf ${txmlTarball} --strip-components=1 -C node_modules/txml
    tar -xzf ${unpdfTarball} --strip-components=1 -C node_modules/unpdf

    mkdir -p vendor/quickjs vendor/pyodide vendor/docs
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

    esbuild docs-entry.mjs \
      --bundle \
      --format=iife \
      --global-name=DocsParserBundle \
      --minify \
      --platform=browser \
      --define:import.meta.url=\"https://sandbox.invalid/docs-parser.js\" \
      --outfile=vendor/docs/docs-parser.js

    runHook postBuild
  '';

  installPhase = ''
    runHook preInstall
    mkdir -p $out/vendor/quickjs $out/vendor/pyodide $out/vendor/docs
    cp index.html app.js sandbox.html elm.js manifest.webmanifest sw.js icon.svg icon-maskable.svg favicon.ico apple-touch-icon.png icon-192.png icon-512.png icon-maskable-512.png $out/
    cp vendor/quickjs/quickjs.js vendor/quickjs/emscripten-module.wasm $out/vendor/quickjs/
    cp vendor/pyodide/pyodide-lock.json $out/vendor/pyodide/
    cp vendor/docs/docs-parser.js $out/vendor/docs/
    runHook postInstall
  '';

  meta = {
    description = "Local-first Elm PWA web UI with browser WASM sandboxes for rkllm serve";
    platforms = lib.platforms.unix;
  };
}
