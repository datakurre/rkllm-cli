{ pkgs, ... }:
final: prev: {
  "hatchling" = prev."hatchling".overrideAttrs (old: {
    propagatedBuildInputs = (old.propagatedBuildInputs or [ ]) ++ [ final."editables" ];
  });
  "nvidia-cusparse-cu12" = prev."nvidia-cusparse-cu12".overrideAttrs (old: {
    buildInputs = (old.buildInputs or [ ]) ++ [
      pkgs.cudaPackages_12.libcusparse
    ];
  });
  "nvidia-cusolver-cu12" = prev."nvidia-cusolver-cu12".overrideAttrs (old: {
    buildInputs = (old.buildInputs or [ ]) ++ [
      pkgs.cudaPackages_12.libcusparse
      pkgs.cudaPackages_12.libcublas
    ];
  });
  "nvidia-cuda-cupti-cu12" = prev."nvidia-cuda-cupti-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-cuda-nvrtc-cu12" = prev."nvidia-cuda-nvrtc-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-cuda-runtime-cu12" = prev."nvidia-cuda-runtime-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-cudnn-cu12" = prev."nvidia-cudnn-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-cufft-cu12" = prev."nvidia-cufft-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-curand-cu12" = prev."nvidia-curand-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-cusparselt-cu12" = prev."nvidia-cusparselt-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-nccl-cu12" = prev."nvidia-nccl-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "nvidia-nvtx-cu12" = prev."nvidia-nvtx-cu12".overrideAttrs (old: {
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so.*" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "torch" = prev."torch".overrideAttrs (old: {
    buildInputs =
      (old.buildInputs or [ ])
      ++ [
        pkgs.zlib
      ]
      ++ pkgs.lib.optionals pkgs.stdenv.hostPlatform.isx86_64 [
        pkgs.cudaPackages_12.libcusolver
        pkgs.cudaPackages_12.cuda_cudart
        pkgs.cudaPackages_12.libcublas
        pkgs.cudaPackages_12.libcusparse
      ];
    postInstall = ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so" -print0|xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "auto-gptq" = prev."auto-gptq".overrideAttrs (old: {
    buildInputs = (old.buildInputs or [ ]) ++ [
      final."torch"
    ];
  });
  "torchvision" = prev."torchvision".overrideAttrs (old: {
    buildInputs = (old.buildInputs or [ ]) ++ [
      final."torch"
    ];
  });
  "transformers-stream-generator" = prev."transformers-stream-generator".overrideAttrs (old: {
    nativeBuildInputs =
      (old.nativeBuildInputs or [ ])
      ++ final.resolveBuildSystem ({
        "setuptools" = [ ];
      });
  });
  "sherpa-onnx-core" = prev."sherpa-onnx-core".overrideAttrs (old: {
    postInstall = (old.postInstall or "") + ''
      mkdir -p $out/lib
      find $out/lib/python* -name "*.so*" -print0 | xargs -0 -Ifoo ln -sf foo $out/lib
    '';
  });
  "sherpa-onnx" = prev."sherpa-onnx".overrideAttrs (old: {
    buildInputs = (old.buildInputs or [ ]) ++ [
      final."sherpa-onnx-core"
    ];
  });
  "ptts" = prev."ptts".overrideAttrs (old: {
    buildInputs = (old.buildInputs or [ ]) ++ [
      pkgs.stdenv.cc.cc.lib
    ];
  });
}
