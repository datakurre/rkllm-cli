{
  stdenv,
  fetchurl,
  libgcc,
  autoPatchelfHook,
}:
stdenv.mkDerivation {
  pname = "librkllmrt";
  version = "2.0.0";
  src = fetchurl {
    url = "https://github.com/airockchip/rknn-llm/raw/fb810a5e1233222602a9e54611b9897cfb98de5b/rkllm-runtime/Linux/librkllm_api/aarch64/librkllmrt.so";
    sha256 = "sha256:189admkir4qb6y3var0dpxsxj98sq0lkc65fdr202rj2icmpxjs4";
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
    cp -a $src $out/lib/librkllmrt.so
  '';
}
