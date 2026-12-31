from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from rkllm.file_convert import convert_image_bytes_to_png
from rkllm.file_convert import FileConvertError
import base64
import ctypes
import hashlib
import io
import os
import re
import threading


RKNN_SUCC = 0
RKNN_MAX_DIMS = 16
RKNN_MAX_NAME_LEN = 256

# rknn_query_cmd
RKNN_QUERY_IN_OUT_NUM = 0
RKNN_QUERY_INPUT_ATTR = 1
RKNN_QUERY_OUTPUT_ATTR = 2

# rknn_tensor_type
RKNN_TENSOR_FLOAT32 = 0
RKNN_TENSOR_FLOAT16 = 1
RKNN_TENSOR_INT8 = 2
RKNN_TENSOR_UINT8 = 3

# rknn_tensor_format
RKNN_TENSOR_NCHW = 0
RKNN_TENSOR_NHWC = 1

# rknn_core_mask
RKNN_NPU_CORE_AUTO = 0
RKNN_NPU_CORE_0 = 1
RKNN_NPU_CORE_1 = 2
RKNN_NPU_CORE_2 = 4
RKNN_NPU_CORE_0_1 = RKNN_NPU_CORE_0 | RKNN_NPU_CORE_1
RKNN_NPU_CORE_0_1_2 = RKNN_NPU_CORE_0_1 | RKNN_NPU_CORE_2

RknnContext = (
    ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32
)

DEFAULT_MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB decoded
DEFAULT_MAX_IMAGE_PIXELS = 40_000_000  # 40 MP decompression-bomb limit
DEFAULT_MAX_IMAGE_DIMENSION = 16384  # Single-axis cap against aspect-ratio OOM bombs
DEFAULT_MAX_IMAGES_PER_REQUEST = 4

_PIL_LIMIT_LOCK = threading.Lock()

_DATA_IMAGE_URL_RE = re.compile(
    r"^data:image/(jpeg|jpg|png|webp|gif|avif|heic|heif|jxl|bmp|tiff);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)

_rknn_lib = None


def get_rknn_lib(lib_path: str | None = None) -> ctypes.CDLL:
    global _rknn_lib
    if lib_path is not None:
        return ctypes.CDLL(lib_path)
    if _rknn_lib is None:
        path = os.environ.get("LIBRKNNRT_PATH") or "/lib/librknnrt.so"
        _rknn_lib = ctypes.CDLL(path)
    return _rknn_lib


class RknnInputOutputNum(ctypes.Structure):
    _fields_ = [
        ("n_input", ctypes.c_uint32),
        ("n_output", ctypes.c_uint32),
    ]


class RknnTensorAttr(ctypes.Structure):
    _fields_ = [
        ("index", ctypes.c_uint32),
        ("n_dims", ctypes.c_uint32),
        ("dims", ctypes.c_uint32 * RKNN_MAX_DIMS),
        ("name", ctypes.c_char * RKNN_MAX_NAME_LEN),
        ("n_elems", ctypes.c_uint32),
        ("size", ctypes.c_uint32),
        ("fmt", ctypes.c_int),
        ("type", ctypes.c_int),
        ("qnt_type", ctypes.c_int),
        ("fl", ctypes.c_int8),
        ("zp", ctypes.c_int32),
        ("scale", ctypes.c_float),
        ("w_stride", ctypes.c_uint32),
        ("size_with_stride", ctypes.c_uint32),
        ("pass_through", ctypes.c_uint8),
        ("h_stride", ctypes.c_uint32),
    ]


class RknnInput(ctypes.Structure):
    _fields_ = [
        ("index", ctypes.c_uint32),
        ("buf", ctypes.c_void_p),
        ("size", ctypes.c_uint32),
        ("pass_through", ctypes.c_uint8),
        ("type", ctypes.c_int),
        ("fmt", ctypes.c_int),
    ]


class RknnOutput(ctypes.Structure):
    _fields_ = [
        ("want_float", ctypes.c_uint8),
        ("is_prealloc", ctypes.c_uint8),
        ("index", ctypes.c_uint32),
        ("buf", ctypes.c_void_p),
        ("size", ctypes.c_uint32),
    ]


def configure_rknn_lib(rknn_lib: ctypes.CDLL) -> ctypes.CDLL:
    specs = (
        (
            "rknn_init",
            [
                ctypes.POINTER(RknnContext),
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
            ],
            ctypes.c_int,
        ),
        ("rknn_destroy", [RknnContext], ctypes.c_int),
        ("rknn_set_core_mask", [RknnContext, ctypes.c_int], ctypes.c_int),
        (
            "rknn_query",
            [RknnContext, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32],
            ctypes.c_int,
        ),
        (
            "rknn_inputs_set",
            [RknnContext, ctypes.c_uint32, ctypes.POINTER(RknnInput)],
            ctypes.c_int,
        ),
        ("rknn_run", [RknnContext, ctypes.c_void_p], ctypes.c_int),
        (
            "rknn_outputs_get",
            [RknnContext, ctypes.c_uint32, ctypes.POINTER(RknnOutput), ctypes.c_void_p],
            ctypes.c_int,
        ),
        (
            "rknn_outputs_release",
            [RknnContext, ctypes.c_uint32, ctypes.POINTER(RknnOutput)],
            ctypes.c_int,
        ),
    )
    for fn_name, argtypes, restype in specs:
        fn = getattr(rknn_lib, fn_name)
        try:
            fn.argtypes = argtypes
            fn.restype = restype
        except AttributeError:
            # Allow pure-Python mock objects with bound methods in tests.
            pass
    return rknn_lib


class VisionError(Exception):
    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class EncodedImage:
    """Float32 visual embedding buffer ready for RKLLMMultiModalImageInput."""

    embed_bytes: bytes  # raw little-endian float32 bytes
    n_image_tokens: int
    embed_size: int
    n_outputs: int
    width: int
    height: int

    @property
    def float_count(self) -> int:
        return self.n_image_tokens * self.embed_size * self.n_outputs


@dataclass(frozen=True)
class RKNNVisionModelSpec:
    """Configuration for a single RKNN vision encoder in a multi-size pool."""

    model_path: str
    width: int | None = None
    height: int | None = None
    core_num: int = 3


@dataclass(frozen=True)
class MultiModalImageBatch:
    """One or more encoded images packaged for RKLLM_INPUT_MULTIMODAL."""

    embed_bytes: bytes
    n_image_tokens: int
    n_image: int
    image_start: str
    image_end: str
    image_content: str
    image_width: int
    image_height: int


def default_image_tags(model_hint: str) -> tuple[str, str, str]:
    lower = (model_hint or "").lower()
    if "gemma-4" in lower or "gemma4" in lower or "gemma_4" in lower:
        return ("<|image>", "<image|>", "<|image|>")
    return ("<|vision_start|>", "<|vision_end|>", "<|image_pad|>")


def decode_data_image_url(
    url: str,
    *,
    max_bytes: int = DEFAULT_MAX_IMAGE_BYTES,
) -> bytes:
    """Decode a base64 data:image/... URI strictly (rejects remote URLs to prevent SSRF)."""
    if not isinstance(url, str) or not url.strip():
        raise VisionError("Empty image URL.", status_code=400)
    stripped = url.strip()
    m = _DATA_IMAGE_URL_RE.match(stripped)
    if not m:
        raise VisionError(
            "Only base64 data:image/(jpeg|png|webp|gif|avif|heic|heif|jxl|bmp|tiff) URLs are accepted; remote image URLs and SVG are blocked.",
            status_code=400,
        )
    b64_data = re.sub(r"\s+", "", m.group(2))
    # Fast upper-bound length check before allocating decoded bytes
    if (len(b64_data) * 3) // 4 > max_bytes + 4:
        raise VisionError(
            f"Image exceeds maximum decoded size ({max_bytes} bytes).",
            status_code=413,
        )
    try:
        raw = base64.b64decode(b64_data, validate=True)
    except Exception as exc:
        raise VisionError(f"Invalid base64 image data: {exc}", status_code=400) from exc
    if not raw:
        raise VisionError("Decoded image is empty.", status_code=400)
    if len(raw) > max_bytes:
        raise VisionError(
            f"Image exceeds maximum decoded size ({max_bytes} bytes).",
            status_code=413,
        )
    return raw


def preprocess_image_bytes(
    image_bytes: bytes,
    width: int,
    height: int,
    *,
    background_rgb: tuple[int, int, int] = (127, 127, 127),
) -> bytes:
    """Decode image, apply EXIF orientation, expand2square with gray padding, and resize to RGB NHWC uint8.

    Falls back to hardened ImageMagick transcoding when Pillow cannot identify
    modern or misnamed raster formats (e.g. JPEG XL, AVIF, HEIC, TIFF, RAW).
    """
    from PIL import Image
    from PIL import ImageOps

    def _decode_pil(raw_data: bytes) -> bytes:
        with Image.open(io.BytesIO(raw_data)) as img:
            raw_w, raw_h = img.size
            if raw_w <= 0 or raw_h <= 0:
                raise VisionError("Invalid image dimensions.", status_code=400)
            if (
                raw_w * raw_h > DEFAULT_MAX_IMAGE_PIXELS
                or max(raw_w, raw_h) > DEFAULT_MAX_IMAGE_DIMENSION
            ):
                raise VisionError(
                    f"Image dimensions {raw_w}x{raw_h} exceed safety limits "
                    f"(max {DEFAULT_MAX_IMAGE_PIXELS} pixels, max axis {DEFAULT_MAX_IMAGE_DIMENSION}).",
                    status_code=413,
                )
            img = ImageOps.exif_transpose(img)
            rgb = img.convert("RGB")
            w, h = rgb.size
            if w <= 0 or h <= 0:
                raise VisionError("Invalid image dimensions.", status_code=400)
            resample = (
                Image.Resampling.BILINEAR
                if hasattr(Image, "Resampling")
                else Image.BILINEAR
            )
            # Resize proportionally FIRST into target bounds, then pad onto (width, height)
            # canvas so extreme aspect ratios (e.g. 1x16000) allocate O(width*height) RAM
            # instead of O(max(w, h)^2).
            scale = min(width / float(w), height / float(h))
            new_w = max(1, min(width, int(round(w * scale))))
            new_h = max(1, min(height, int(round(h * scale))))
            resized = rgb.resize((new_w, new_h), resample)
            if new_w != width or new_h != height:
                canvas = Image.new("RGB", (width, height), background_rgb)
                canvas.paste(resized, ((width - new_w) // 2, (height - new_h) // 2))
                resized = canvas
            raw = resized.tobytes()
            expected = width * height * 3
            if len(raw) != expected:
                raise VisionError(
                    f"Unexpected preprocessed RGB byte length: {len(raw)} != {expected}",
                    status_code=500,
                )
            return raw

    with _PIL_LIMIT_LOCK:
        Image.MAX_IMAGE_PIXELS = DEFAULT_MAX_IMAGE_PIXELS
    try:
        try:
            return _decode_pil(image_bytes)
        except Image.DecompressionBombError:
            raise
        except VisionError:
            raise
        except OSError as pil_exc:
            try:
                transcoded_png = convert_image_bytes_to_png(
                    image_bytes,
                    max_dim=max(width, height, 448) * 2,
                )
            except FileConvertError as conv_exc:
                raise VisionError(
                    f"Failed to decode image: {pil_exc} ({conv_exc.message})",
                    status_code=conv_exc.status_code,
                ) from conv_exc
            return _decode_pil(transcoded_png)
    except VisionError:
        raise
    except Image.DecompressionBombError as exc:
        raise VisionError(
            f"Image exceeds pixel safety limit: {exc}", status_code=413
        ) from exc
    except Exception as exc:
        raise VisionError(f"Failed to decode image: {exc}", status_code=400) from exc


def get_image_dimensions(image_bytes: bytes) -> tuple[int, int]:
    """Return EXIF-oriented (width, height) of an image without full pixel decode when possible."""
    from PIL import Image

    def _inspect_pil(raw_data: bytes) -> tuple[int, int]:
        with Image.open(io.BytesIO(raw_data)) as img:
            w, h = img.size
            if w <= 0 or h <= 0:
                raise VisionError("Invalid image dimensions.", status_code=400)
            if (
                w * h > DEFAULT_MAX_IMAGE_PIXELS
                or max(w, h) > DEFAULT_MAX_IMAGE_DIMENSION
            ):
                raise VisionError(
                    f"Image dimensions {w}x{h} exceed safety limits "
                    f"(max {DEFAULT_MAX_IMAGE_PIXELS} pixels, max axis {DEFAULT_MAX_IMAGE_DIMENSION}).",
                    status_code=413,
                )
            orientation = 1
            try:
                exif = img.getexif()
                if exif:
                    orientation = int(exif.get(274, 1) or 1)
            except Exception:
                orientation = 1
            if orientation in (5, 6, 7, 8):
                return (h, w)
            return (w, h)

    with _PIL_LIMIT_LOCK:
        Image.MAX_IMAGE_PIXELS = DEFAULT_MAX_IMAGE_PIXELS
    try:
        try:
            return _inspect_pil(image_bytes)
        except Image.DecompressionBombError:
            raise
        except VisionError:
            raise
        except OSError as pil_exc:
            try:
                transcoded_png = convert_image_bytes_to_png(image_bytes, max_dim=2048)
            except FileConvertError as conv_exc:
                raise VisionError(
                    f"Failed to decode image: {pil_exc} ({conv_exc.message})",
                    status_code=conv_exc.status_code,
                ) from conv_exc
            return _inspect_pil(transcoded_png)
    except VisionError:
        raise
    except Image.DecompressionBombError as exc:
        raise VisionError(
            f"Image exceeds pixel safety limit: {exc}", status_code=413
        ) from exc
    except Exception as exc:
        raise VisionError(f"Failed to decode image: {exc}", status_code=400) from exc


def select_best_fit_dimensions(
    target_sizes: list[tuple[int, int]],
    image_sizes: list[tuple[int, int]],
) -> int:
    """Select the best-fit encoder index from `target_sizes` for `image_sizes`.

    If one or more encoders are >= `max(image_sizes)` on both axes, picks the
    smallest one (minimizing wasted padding and tokens). Otherwise, picks the
    largest encoder to minimize downscaling loss.
    """
    if not target_sizes:
        raise ValueError("target_sizes must not be empty")
    if len(target_sizes) == 1 or not image_sizes:
        return 0
    req_w = max(max(1, int(w)) for w, _ in image_sizes)
    req_h = max(max(1, int(h)) for _, h in image_sizes)
    fitting = [
        idx
        for idx, (mw, mh) in enumerate(target_sizes)
        if mw >= req_w and mh >= req_h
    ]
    if fitting:
        return min(
            fitting,
            key=lambda i: (
                target_sizes[i][0] * target_sizes[i][1],
                max(target_sizes[i][0], target_sizes[i][1]),
                i,
            ),
        )
    return max(
        range(len(target_sizes)),
        key=lambda i: (
            min(target_sizes[i][0] / req_w, target_sizes[i][1] / req_h),
            target_sizes[i][0] * target_sizes[i][1],
            -i,
        ),
    )


def _encoder_output_shape(attrs: list[RknnTensorAttr]) -> tuple[int, int]:
    """Match rknn-llm encoder_output_shape(): return (n_tokens, embed_channels)."""
    if not attrs or attrs[0].n_elems == 0:
        raise RuntimeError("Invalid RKNN vision encoder output tensor attributes.")
    first_elems = attrs[0].n_elems
    channels = 0
    tokens = 0
    for idx, attr in enumerate(attrs):
        n_dims = attr.n_dims
        if n_dims < 2 or n_dims > RKNN_MAX_DIMS or attr.n_elems != first_elems:
            raise RuntimeError(
                f"Unexpected RKNN vision output tensor {idx} shape/n_elems."
            )
        while n_dims > 2 and attr.dims[n_dims - 1] == 1:
            n_dims -= 1
        width = int(attr.dims[n_dims - 1])
        if width <= 0 or attr.n_elems % width != 0 or (idx and width != channels):
            raise RuntimeError(
                f"Inconsistent RKNN vision output channel width at tensor {idx}."
            )
        channels = width
        tokens = int(attr.n_elems // width)
    return tokens, channels


def _interleave_float_outputs(
    raw_outputs: list[bytes],
    tokens: int,
    channels: int,
) -> bytes:
    """Interleave DeepStack multi-output float32 tensors in token order."""
    count = len(raw_outputs)
    if count == 1:
        return raw_outputs[0]
    row_bytes = channels * 4
    out = bytearray(tokens * count * row_bytes)
    for i, buf in enumerate(raw_outputs):
        for t in range(tokens):
            src_off = t * row_bytes
            dst_off = (t * count + i) * row_bytes
            out[dst_off : dst_off + row_bytes] = buf[src_off : src_off + row_bytes]
    return bytes(out)


class RKNNImageEncoder:
    """RKNN v2.0.0 vision encoder wrapper with SHA-256 LRU embedding cache."""

    def __init__(
        self,
        model_path: str,
        *,
        core_num: int = 3,
        keep_loaded: bool = True,
        cache_size: int = 8,
        rknn_lib: ctypes.CDLL | None = None,
    ):
        self.model_path = model_path
        self.core_num = core_num
        self.keep_loaded = keep_loaded
        self.cache_size = max(0, int(cache_size))
        self._rknn_lib_override = rknn_lib
        self._lib: ctypes.CDLL | None = None

        self._ctx: int = 0
        self._n_outputs: int = 0
        self.model_width: int = 0
        self.model_height: int = 0
        self.model_channel: int = 3
        self.model_image_tokens: int = 0
        self.model_embed_size: int = 0

        self._lock = threading.Lock()
        self._cache: OrderedDict[str, EncodedImage] = OrderedDict()

    def _get_lib(self) -> ctypes.CDLL:
        if self._lib is None:
            self._lib = configure_rknn_lib(self._rknn_lib_override or get_rknn_lib())
        return self._lib

    def _init_ctx(self) -> None:
        if self._ctx != 0:
            return
        if self._rknn_lib_override is None and not Path(self.model_path).is_file():
            raise FileNotFoundError(
                f"Vision encoder model file not found: '{self.model_path}'"
            )
        lib = self._get_lib()
        ctx = RknnContext(0)
        path_bytes = self.model_path.encode("utf-8")
        ret = lib.rknn_init(
            ctypes.byref(ctx),
            ctypes.c_char_p(path_bytes),
            0,
            0,
            None,
        )
        if ret < 0:
            err_names = {
                -1: "RKNN_ERR_FAIL",
                -2: "RKNN_ERR_TIMEOUT",
                -3: "RKNN_ERR_DEVICE_UNAVAILABLE",
                -4: "RKNN_ERR_MALLOC_FAIL",
                -5: "RKNN_ERR_PARAM_INVALID",
                -6: "RKNN_ERR_MODEL_INVALID",
                -10: "RKNN_ERR_DEVICE_UNMATCH",
                -13: "RKNN_ERR_TARGET_PLATFORM_UNMATCH",
            }
            hint = f" ({err_names[ret]})" if ret in err_names else ""
            raise RuntimeError(
                f"rknn_init failed for '{self.model_path}' with code {ret}{hint}"
            )
        self._ctx = int(ctx.value)
        try:
            if self.core_num == 2:
                ret = lib.rknn_set_core_mask(RknnContext(self._ctx), RKNN_NPU_CORE_0_1)
            elif self.core_num >= 3:
                ret = lib.rknn_set_core_mask(
                    RknnContext(self._ctx), RKNN_NPU_CORE_0_1_2
                )
            else:
                ret = RKNN_SUCC
            if ret < 0:
                raise RuntimeError(f"rknn_set_core_mask failed with code {ret}")

            io_num = RknnInputOutputNum()
            ret = lib.rknn_query(
                RknnContext(self._ctx),
                RKNN_QUERY_IN_OUT_NUM,
                ctypes.byref(io_num),
                ctypes.sizeof(io_num),
            )
            if ret != RKNN_SUCC:
                raise RuntimeError(f"rknn_query(IN_OUT_NUM) failed with code {ret}")
            if io_num.n_input != 1 or io_num.n_output == 0:
                raise RuntimeError(
                    f"Unexpected vision encoder I/O count: {io_num.n_input} in, {io_num.n_output} out"
                )

            in_attr = RknnTensorAttr()
            in_attr.index = 0
            ret = lib.rknn_query(
                RknnContext(self._ctx),
                RKNN_QUERY_INPUT_ATTR,
                ctypes.byref(in_attr),
                ctypes.sizeof(in_attr),
            )
            if ret != RKNN_SUCC:
                raise RuntimeError(f"rknn_query(INPUT_ATTR) failed with code {ret}")

            out_attrs: list[RknnTensorAttr] = []
            for i in range(io_num.n_output):
                attr = RknnTensorAttr()
                attr.index = i
                ret = lib.rknn_query(
                    RknnContext(self._ctx),
                    RKNN_QUERY_OUTPUT_ATTR,
                    ctypes.byref(attr),
                    ctypes.sizeof(attr),
                )
                if ret != RKNN_SUCC:
                    raise RuntimeError(
                        f"rknn_query(OUTPUT_ATTR {i}) failed with code {ret}"
                    )
                out_attrs.append(attr)

            tokens, channels = _encoder_output_shape(out_attrs)
            if in_attr.fmt == RKNN_TENSOR_NCHW:
                c, h, w = (
                    int(in_attr.dims[1]),
                    int(in_attr.dims[2]),
                    int(in_attr.dims[3]),
                )
            else:
                h, w, c = (
                    int(in_attr.dims[1]),
                    int(in_attr.dims[2]),
                    int(in_attr.dims[3]),
                )
            if (
                in_attr.n_dims != 4
                or in_attr.dims[0] != 1
                or h <= 0
                or w <= 0
                or c != 3
            ):
                raise RuntimeError(
                    f"Expected single RGB image input [1,H,W,3]/[1,3,H,W], got n_dims={in_attr.n_dims}, dims={list(in_attr.dims[:4])}"
                )

            self._n_outputs = int(io_num.n_output)
            self.model_width = w
            self.model_height = h
            self.model_channel = c
            self.model_image_tokens = tokens
            self.model_embed_size = channels
        except Exception:
            self._destroy_ctx()
            raise

    def _destroy_ctx(self) -> None:
        if self._ctx != 0 and self._lib is not None:
            ctx = self._ctx
            self._ctx = 0
            try:
                self._lib.rknn_destroy(RknnContext(ctx))
            except Exception:
                pass

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._ctx != 0

    def start(self) -> None:
        with self._lock:
            if self.keep_loaded:
                self._init_ctx()

    def unload_context(self) -> None:
        """Release the RKNN NPU/RAM context while preserving discovered dimensions and embedding cache."""
        with self._lock:
            self._destroy_ctx()

    def probe_dimensions(self) -> tuple[int, int]:
        """Return (width, height), initializing the RKNN context briefly if needed."""
        with self._lock:
            if self.model_width > 0 and self.model_height > 0:
                return (self.model_width, self.model_height)
            self._init_ctx()
            dims = (self.model_width, self.model_height)
            if not self.keep_loaded:
                self._destroy_ctx()
            return dims

    def stop(self) -> None:
        with self._lock:
            self._destroy_ctx()
            self._cache.clear()

    def encode_image_bytes(self, image_bytes: bytes) -> EncodedImage:
        digest = hashlib.sha256(image_bytes).hexdigest()
        with self._lock:
            cached = self._cache.get(digest)
            if cached is not None:
                self._cache.move_to_end(digest)
                return cached

            self._init_ctx()
            try:
                rgb_bytes = preprocess_image_bytes(
                    image_bytes, self.model_width, self.model_height
                )
                lib = self._get_lib()
                in_buf = ctypes.create_string_buffer(rgb_bytes, len(rgb_bytes))
                inp = RknnInput()
                ctypes.memset(ctypes.byref(inp), 0, ctypes.sizeof(inp))
                inp.index = 0
                inp.type = RKNN_TENSOR_UINT8
                inp.fmt = RKNN_TENSOR_NHWC
                inp.size = len(rgb_bytes)
                inp.buf = ctypes.addressof(in_buf)

                ret = lib.rknn_inputs_set(RknnContext(self._ctx), 1, ctypes.byref(inp))
                if ret < 0:
                    raise RuntimeError(f"rknn_inputs_set failed with code {ret}")

                ret = lib.rknn_run(RknnContext(self._ctx), None)
                if ret < 0:
                    raise RuntimeError(f"rknn_run failed with code {ret}")

                out_arr = (RknnOutput * self._n_outputs)()
                for i in range(self._n_outputs):
                    out_arr[i].index = i
                    out_arr[i].want_float = 1
                    out_arr[i].is_prealloc = 0

                ret = lib.rknn_outputs_get(
                    RknnContext(self._ctx), self._n_outputs, out_arr, None
                )
                if ret != RKNN_SUCC:
                    raise RuntimeError(f"rknn_outputs_get failed with code {ret}")

                expected_bytes = self.model_image_tokens * self.model_embed_size * 4
                raw_outputs: list[bytes] = []
                try:
                    for i in range(self._n_outputs):
                        if not out_arr[i].buf or out_arr[i].size < expected_bytes:
                            raise RuntimeError(
                                f"Incomplete RKNN vision output {i}: size={out_arr[i].size} < {expected_bytes}"
                            )
                        raw_outputs.append(
                            ctypes.string_at(out_arr[i].buf, expected_bytes)
                        )
                finally:
                    lib.rknn_outputs_release(
                        RknnContext(self._ctx), self._n_outputs, out_arr
                    )

                embed_bytes = _interleave_float_outputs(
                    raw_outputs, self.model_image_tokens, self.model_embed_size
                )
                encoded = EncodedImage(
                    embed_bytes=embed_bytes,
                    n_image_tokens=self.model_image_tokens,
                    embed_size=self.model_embed_size,
                    n_outputs=self._n_outputs,
                    width=self.model_width,
                    height=self.model_height,
                )
                if self.cache_size > 0:
                    self._cache[digest] = encoded
                    while len(self._cache) > self.cache_size:
                        self._cache.popitem(last=False)
                return encoded
            finally:
                if not self.keep_loaded:
                    self._destroy_ctx()

    def encode_data_urls(
        self,
        image_urls: list[str],
        *,
        image_start: str,
        image_end: str,
        image_content: str,
        max_images: int = DEFAULT_MAX_IMAGES_PER_REQUEST,
    ) -> MultiModalImageBatch:
        if len(image_urls) > max_images:
            raise VisionError(
                f"Too many images ({len(image_urls)}); maximum is {max_images} per request.",
                status_code=400,
            )
        encoded_list = [
            self.encode_image_bytes(decode_data_image_url(u)) for u in image_urls
        ]
        first = encoded_list[0]
        combined = b"".join(e.embed_bytes for e in encoded_list)
        return MultiModalImageBatch(
            embed_bytes=combined,
            n_image_tokens=first.n_image_tokens,
            n_image=len(encoded_list),
            image_start=image_start,
            image_end=image_end,
            image_content=image_content,
            image_width=first.width,
            image_height=first.height,
        )


def estimate_rknn_mem_mb(model_path: str) -> int:
    """Estimate RAM needed for an RKNN encoder from its file size (fallback 1024 MiB)."""
    try:
        if model_path and os.path.isfile(model_path):
            size = os.path.getsize(model_path)
            if size > 0:
                return max(256, int((size / (1024 * 1024)) * 1.5) + 128)
    except OSError:
        pass
    return 1024


class RKNNVisionPool:
    """Manages one or more RKNNImageEncoder instances with best-fit resolution selection.

    Supports keeping multiple RKNN encoders loaded simultaneously during a vision
    phase (with automatic LRU eviction if RKNN memory allocation fails or
    MemAvailable approaches `memory_reserve_mb`) and unloading all RKNN contexts
    together when returning to LLM inference.
    """

    def __init__(
        self,
        models: list[str | RKNNVisionModelSpec] | None = None,
        *,
        encoders: list[RKNNImageEncoder] | None = None,
        core_num: int = 3,
        keep_loaded: bool = True,
        cache_size: int = 16,
        rknn_lib: ctypes.CDLL | None = None,
        preload: bool = True,
        memory_reserve_mb: int = 0,
        mem_available_mb_fn: Callable[[], int | None] | None = None,
    ):
        self.keep_loaded = keep_loaded
        self.preload = bool(preload)
        self.memory_reserve_mb = max(0, int(memory_reserve_mb or 0))
        self._mem_available_mb_fn = mem_available_mb_fn
        self._lock = threading.Lock()
        self._loaded_order: list[int] = []
        self._measured_mem_mb: dict[str, int] = {}
        self._encoders: list[RKNNImageEncoder] = []

        if encoders is not None:
            self._encoders = list(encoders)
        elif models:
            for item in models:
                spec = (
                    item
                    if isinstance(item, RKNNVisionModelSpec)
                    else RKNNVisionModelSpec(model_path=str(item), core_num=core_num)
                )
                enc = RKNNImageEncoder(
                    spec.model_path,
                    core_num=spec.core_num or core_num,
                    keep_loaded=keep_loaded,
                    cache_size=cache_size,
                    rknn_lib=rknn_lib,
                )
                if spec.width and spec.height:
                    enc.model_width = int(spec.width)
                    enc.model_height = int(spec.height)
                self._encoders.append(enc)

        if not self._encoders:
            raise ValueError("RKNNVisionPool requires at least one vision model.")

    @property
    def encoders(self) -> list[RKNNImageEncoder]:
        return list(self._encoders)

    @property
    def model_paths(self) -> list[str]:
        return [enc.model_path for enc in self._encoders]

    @property
    def loaded_paths(self) -> list[str]:
        with self._lock:
            seen: set[int] = set()
            paths: list[str] = []
            for idx in self._loaded_order:
                if 0 <= idx < len(self._encoders) and self._encoders[idx].is_loaded:
                    paths.append(self._encoders[idx].model_path)
                    seen.add(idx)
            for idx, enc in enumerate(self._encoders):
                if idx not in seen and enc.is_loaded:
                    paths.append(enc.model_path)
            return paths

    def estimate_encoder_mem_mb(self, idx: int) -> int:
        enc = self._encoders[idx]
        measured = self._measured_mem_mb.get(enc.model_path)
        if measured is not None and measured > 0:
            return measured
        return estimate_rknn_mem_mb(enc.model_path)

    def min_encoder_mem_mb(self) -> int:
        if not self._encoders:
            return 1024
        return min(self.estimate_encoder_mem_mb(i) for i in range(len(self._encoders)))

    def evict_one_lru(self) -> bool:
        with self._lock:
            return self._evict_lru_loaded(-1)

    def configure_memory_policy(
        self,
        *,
        memory_reserve_mb: int | None = None,
        mem_available_mb_fn: Callable[[], int | None] | None = None,
        preload: bool | None = None,
    ) -> None:
        with self._lock:
            if memory_reserve_mb is not None:
                self.memory_reserve_mb = max(0, int(memory_reserve_mb))
            if mem_available_mb_fn is not None:
                self._mem_available_mb_fn = mem_available_mb_fn
            if preload is not None:
                self.preload = bool(preload)

    def _touch_loaded(self, idx: int) -> None:
        if idx in self._loaded_order:
            self._loaded_order.remove(idx)
        if self._encoders[idx].is_loaded:
            self._loaded_order.append(idx)

    def _evict_lru_loaded(self, exclude_idx: int) -> bool:
        for idx in list(self._loaded_order):
            if idx == exclude_idx:
                continue
            enc = self._encoders[idx]
            if enc.is_loaded:
                enc.unload_context()
                self._loaded_order.remove(idx)
                return True
        for idx, enc in enumerate(self._encoders):
            if idx != exclude_idx and enc.is_loaded:
                enc.unload_context()
                if idx in self._loaded_order:
                    self._loaded_order.remove(idx)
                return True
        return False

    def _run_with_lru_eviction(self, idx: int, fn):
        enc = self._encoders[idx]
        if (
            not enc.is_loaded
            and self.memory_reserve_mb > 0
            and self._mem_available_mb_fn is not None
        ):
            needed = self.estimate_encoder_mem_mb(idx)
            while True:
                avail = self._mem_available_mb_fn()
                if avail is None or (avail - needed) >= self.memory_reserve_mb:
                    break
                if not self._evict_lru_loaded(idx):
                    break

        was_loaded = enc.is_loaded
        before_avail = (
            self._mem_available_mb_fn()
            if (not was_loaded and self._mem_available_mb_fn is not None)
            else None
        )
        while True:
            try:
                res = fn(enc)
                self._touch_loaded(idx)
                if not was_loaded and enc.is_loaded and before_avail is not None:
                    after_avail = self._mem_available_mb_fn()
                    if after_avail is not None and (before_avail - after_avail) > 64:
                        self._measured_mem_mb[enc.model_path] = (
                            before_avail - after_avail
                        )
                return res
            except RuntimeError as exc:
                if "rknn_init failed" in str(exc) and self._evict_lru_loaded(idx):
                    continue
                raise

    def _ensure_dimensions_known(self) -> list[tuple[int, int]]:
        dims: list[tuple[int, int]] = []
        for idx, enc in enumerate(self._encoders):
            if enc.model_width > 0 and enc.model_height > 0:
                dims.append((enc.model_width, enc.model_height))
            else:
                dims.append(
                    self._run_with_lru_eviction(idx, lambda e: e.probe_dimensions())
                )
        return dims

    def start(self) -> None:
        with self._lock:
            if not self.keep_loaded or not self.preload:
                return
            for idx, _enc in enumerate(self._encoders):
                if (
                    self.memory_reserve_mb > 0
                    and self._mem_available_mb_fn is not None
                ):
                    avail = self._mem_available_mb_fn()
                    if (
                        avail is not None
                        and (avail - self.estimate_encoder_mem_mb(idx))
                        < self.memory_reserve_mb
                    ):
                        break
                self._run_with_lru_eviction(idx, lambda e: e.start())

    def unload_all(self) -> None:
        """Unload all RKNN contexts while preserving discovered dimensions and embedding caches."""
        with self._lock:
            for enc in self._encoders:
                enc.unload_context()
            self._loaded_order.clear()

    def stop(self) -> None:
        with self._lock:
            for enc in self._encoders:
                enc.stop()
            self._loaded_order.clear()

    def encode_raw_images(
        self,
        raw_images: list[bytes],
        *,
        image_start: str,
        image_end: str,
        image_content: str,
        max_images: int = DEFAULT_MAX_IMAGES_PER_REQUEST,
    ) -> MultiModalImageBatch:
        if not raw_images:
            raise VisionError("No images provided.", status_code=400)
        if len(raw_images) > max_images:
            raise VisionError(
                f"Too many images ({len(raw_images)}); maximum is {max_images} per request.",
                status_code=400,
            )
        with self._lock:
            if len(self._encoders) == 1:
                chosen_idx = 0
            else:
                image_sizes = [get_image_dimensions(raw) for raw in raw_images]
                target_sizes = self._ensure_dimensions_known()
                chosen_idx = select_best_fit_dimensions(target_sizes, image_sizes)

            encoded_list = [
                self._run_with_lru_eviction(
                    chosen_idx, lambda e, data=raw: e.encode_image_bytes(data)
                )
                for raw in raw_images
            ]

        first = encoded_list[0]
        combined = b"".join(e.embed_bytes for e in encoded_list)
        return MultiModalImageBatch(
            embed_bytes=combined,
            n_image_tokens=first.n_image_tokens,
            n_image=len(encoded_list),
            image_start=image_start,
            image_end=image_end,
            image_content=image_content,
            image_width=first.width,
            image_height=first.height,
        )

    def encode_data_urls(
        self,
        image_urls: list[str],
        *,
        image_start: str,
        image_end: str,
        image_content: str,
        max_images: int = DEFAULT_MAX_IMAGES_PER_REQUEST,
    ) -> MultiModalImageBatch:
        raw_images = [decode_data_image_url(u) for u in image_urls]
        return self.encode_raw_images(
            raw_images,
            image_start=image_start,
            image_end=image_end,
            image_content=image_content,
            max_images=max_images,
        )
