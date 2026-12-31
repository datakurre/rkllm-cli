{
  lib,
  stdenv,
  nodejs,
  playwright-driver,
  makeWrapper,
  makeFontsConf,
}:

let
  playwrightBrowsers = playwright-driver.selectBrowsers {
    withChromium = false;
    withChromiumHeadlessShell = true;
    withFirefox = false;
    withWebkit = false;
    withFfmpeg = false;
  };
  fontconfigFile = makeFontsConf {
    fontDirectories = [ ];
  };
in
stdenv.mkDerivation {
  pname = "rkllm-playwright-fetch";
  version = playwright-driver.version;

  dontUnpack = true;
  dontBuild = true;

  nativeBuildInputs = [ makeWrapper ];

  propagatedBuildInputs = [
    nodejs
    playwright-driver
    playwrightBrowsers
  ];

  installPhase = ''
    runHook preInstall

    mkdir -p $out/libexec $out/bin
    cp ${../scripts/playwright-fetch.mjs} $out/libexec/playwright-fetch.mjs
    cp ${../scripts/playwright-sandbox.mjs} $out/libexec/playwright-sandbox.mjs

    makeWrapper ${lib.getExe nodejs} $out/bin/rkllm-playwright-fetch \
      --add-flags "$out/libexec/playwright-fetch.mjs" \
      --set RKLLM_PLAYWRIGHT_CORE_PATH "${playwright-driver}" \
      --set PLAYWRIGHT_BROWSERS_PATH "${playwrightBrowsers}" \
      --set PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD "1" \
      --set-default FONTCONFIG_FILE "${fontconfigFile}"

    makeWrapper ${lib.getExe nodejs} $out/bin/rkllm-playwright-sandbox \
      --add-flags "$out/libexec/playwright-sandbox.mjs" \
      --set RKLLM_PLAYWRIGHT_CORE_PATH "${playwright-driver}" \
      --set PLAYWRIGHT_BROWSERS_PATH "${playwrightBrowsers}" \
      --set PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD "1" \
      --set-default FONTCONFIG_FILE "${fontconfigFile}"

    runHook postInstall
  '';

  meta = {
    description = "Headless Chromium Playwright fetcher helper for rkllm-cli web_fetch";
    mainProgram = "rkllm-playwright-fetch";
    platforms = [
      "x86_64-linux"
      "aarch64-linux"
    ];
  };
}
