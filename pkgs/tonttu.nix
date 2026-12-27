{
  lib,
  stdenv,
  python312,
  makeWrapper,
  exiftool ? null,
}:
let
  pythonEnv = python312.withPackages (ps: [
    ps.pillow
  ]);
in
stdenv.mkDerivation {
  pname = "tonttu";
  version = "0.1.0";

  src = lib.fileset.toSource {
    root = ./..;
    fileset = lib.fileset.unions [
      ../src/tonttu
      ../src/rkllm/__init__.py
      ../src/rkllm/describe.py
    ];
  };

  nativeBuildInputs = [
    makeWrapper
  ];

  dontBuild = true;

  installPhase = ''
    runHook preInstall

    mkdir -p $out/lib/tonttu/rkllm $out/bin
    cp -r src/tonttu $out/lib/tonttu/tonttu
    cp src/rkllm/__init__.py src/rkllm/describe.py $out/lib/tonttu/rkllm/

    makeWrapper ${pythonEnv}/bin/python3 $out/bin/tonttu \
      --add-flags "-m tonttu" \
      --prefix PYTHONPATH : "$out/lib/tonttu" \
      ${lib.optionalString (exiftool != null) "--prefix PATH : ${lib.makeBinPath [ exiftool ]}"}

    runHook postInstall
  '';

  meta = {
    description = "tonttu — lightweight client CLI for rkllm serve";
    mainProgram = "tonttu";
    platforms = lib.platforms.linux;
  };
}
