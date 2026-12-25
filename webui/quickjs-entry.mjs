import { newQuickJSWASMModuleFromVariant } from "quickjs-emscripten-core";
import { QuickJSFFI } from "@jitl/quickjs-wasmfile-release-sync/ffi";
import EmscriptenModuleLoader from "@jitl/quickjs-wasmfile-release-sync/emscripten-module";

export async function createQuickJSFromWasmBytes(wasmBytes) {
  const variant = {
    type: "sync",
    importFFI: async () => QuickJSFFI,
    importModuleLoader: async () => (opts) =>
      EmscriptenModuleLoader({
        ...opts,
        locateFile: (p) => "https://sandbox.invalid/" + p,
        wasmBinary: new Uint8Array(wasmBytes),
      }),
  };
  return await newQuickJSWASMModuleFromVariant(variant);
}
