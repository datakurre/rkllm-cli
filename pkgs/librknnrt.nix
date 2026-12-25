{
  stdenv,
  fetchurl,
  libgcc,
  autoPatchelfHook,
}:
stdenv.mkDerivation {
  pname = "librknnrt";
  version = "2.0.0";
  src = fetchurl {
    url = "https://github.com/airockchip/rknn-llm/raw/fb810a5e1233222602a9e54611b9897cfb98de5b/examples/3rdparty/rknn/Linux/librknn_api/aarch64/librknnrt.so";
    sha256 = "sha256:1s1qqyx95v02ci9zn2s19r52dmb2v7wnl3xxna8n0pxqhnfc27yk";
  };
  nativeBuildInputs = [
    autoPatchelfHook
  ];
  buildInputs = [
    libgcc
    stdenv.cc.cc.lib
  ];
  phases = [
    "installPhase"
    "fixupPhase"
  ];
  installPhase = ''
    mkdir -p $out/lib
    cp -a $src $out/lib/librknnrt.so
  '';
}
