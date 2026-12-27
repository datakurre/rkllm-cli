from collections.abc import Sequence
from rkllm.types import get_rkllm_lib
from rkllm.types import LLMGetEmbedCallback
from rkllm.types import LLMHandle
from rkllm.types import LLMResultCallback
from rkllm.types import LLMTokenizerCallback
from rkllm.types import RKLLMCallback
from rkllm.types import RKLLMCheckpointParam
from rkllm.types import RKLLMCrossAttnParam
from rkllm.types import RKLLMInferMode
from rkllm.types import RKLLMInferParam
from rkllm.types import RKLLMInput
from rkllm.types import RKLLMInputType
from rkllm.types import RKLLMLoraAdapter
from rkllm.types import RKLLMLoraParam
from rkllm.types import RKLLMParam
from rkllm.types import RKLLMPromptCacheParam
from rkllm.types import RKLLMSamplingParam
import ctypes


def configure_rkllm_lib(rkllm_lib: ctypes.CDLL) -> ctypes.CDLL:
    rkllm_lib.rkllm_createDefaultParam.argtypes = []
    rkllm_lib.rkllm_createDefaultParam.restype = RKLLMParam

    rkllm_lib.rkllm_init.argtypes = [
        ctypes.POINTER(LLMHandle),
        ctypes.POINTER(RKLLMParam),
        ctypes.POINTER(RKLLMCallback),
    ]
    rkllm_lib.rkllm_init.restype = ctypes.c_int

    rkllm_lib.rkllm_load_lora.argtypes = [
        LLMHandle,
        ctypes.POINTER(RKLLMLoraAdapter),
    ]
    rkllm_lib.rkllm_load_lora.restype = ctypes.c_int

    rkllm_lib.rkllm_load_prompt_cache.argtypes = [
        LLMHandle,
        ctypes.c_char_p,
    ]
    rkllm_lib.rkllm_load_prompt_cache.restype = ctypes.c_int

    rkllm_lib.rkllm_release_prompt_cache.argtypes = [LLMHandle]
    rkllm_lib.rkllm_release_prompt_cache.restype = ctypes.c_int

    rkllm_lib.rkllm_destroy.argtypes = [LLMHandle]
    rkllm_lib.rkllm_destroy.restype = ctypes.c_int

    rkllm_lib.rkllm_run.argtypes = [
        LLMHandle,
        ctypes.POINTER(RKLLMInput),
        ctypes.POINTER(RKLLMInferParam),
        ctypes.c_void_p,
    ]
    rkllm_lib.rkllm_run.restype = ctypes.c_int

    rkllm_lib.rkllm_run_async.argtypes = [
        LLMHandle,
        ctypes.POINTER(RKLLMInput),
        ctypes.POINTER(RKLLMInferParam),
        ctypes.c_void_p,
    ]
    rkllm_lib.rkllm_run_async.restype = ctypes.c_int

    rkllm_lib.rkllm_abort.argtypes = [LLMHandle]
    rkllm_lib.rkllm_abort.restype = ctypes.c_int

    rkllm_lib.rkllm_is_running.argtypes = [LLMHandle]
    rkllm_lib.rkllm_is_running.restype = ctypes.c_int

    rkllm_lib.rkllm_clear_kv_cache.argtypes = [
        LLMHandle,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_int),
        ctypes.POINTER(ctypes.c_int),
    ]
    rkllm_lib.rkllm_clear_kv_cache.restype = ctypes.c_int

    rkllm_lib.rkllm_get_kv_cache_size.argtypes = [
        LLMHandle,
        ctypes.POINTER(ctypes.c_int),
    ]
    rkllm_lib.rkllm_get_kv_cache_size.restype = ctypes.c_int

    rkllm_lib.rkllm_set_chat_template.argtypes = [
        LLMHandle,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
    ]
    rkllm_lib.rkllm_set_chat_template.restype = ctypes.c_int

    rkllm_lib.rkllm_set_function_tools.argtypes = [
        LLMHandle,
        ctypes.c_char_p,
        ctypes.c_char_p,
        ctypes.c_char_p,
    ]
    rkllm_lib.rkllm_set_function_tools.restype = ctypes.c_int

    rkllm_lib.rkllm_set_cross_attn_params.argtypes = [
        LLMHandle,
        ctypes.POINTER(RKLLMCrossAttnParam),
    ]
    rkllm_lib.rkllm_set_cross_attn_params.restype = ctypes.c_int

    return rkllm_lib


class RKLLM:
    def __init__(
        self,
        model_path: str,
        lora_model_path: str | None = None,
        prompt_cache_path: str | None = None,
        callback=None,
        callback_type=None,
        *,
        max_context_len: int = 4096,
        max_new_tokens: int = -1,
        n_keep: int = -1,
        top_k: int = 20,
        top_p: float = 0.95,
        temperature: float = 0.7,
        repeat_penalty: float = 1.0,
        frequency_penalty: float = 0.0,
        presence_penalty: float = 0.0,
        mirostat: int = 0,
        mirostat_tau: float = 5.0,
        mirostat_eta: float = 0.1,
        skip_special_token: bool = True,
        ignore_eos_token: bool = False,
        is_async: bool = False,
        base_domain_id: int = 0,
        embed_flash: int = 1,
        enabled_cpus_num: int | None = None,
        enabled_cpus_mask: int | None = None,
        enabled_cpus_order: Sequence[int] | None = None,
        n_batch: int = 1,
        use_cross_attn: int = 0,
        tokenizer_callback=None,
        embed_callback=None,
        rkllm_lib: ctypes.CDLL | None = None,
    ):
        self.lib = configure_rkllm_lib(rkllm_lib or get_rkllm_lib())
        self.n_batch = n_batch

        rkllm_param = self.lib.rkllm_createDefaultParam()
        self._model_path_bytes = model_path.encode("utf-8")
        rkllm_param.model_path = self._model_path_bytes

        rkllm_param.max_context_len = max_context_len
        rkllm_param.max_new_tokens = (
            max_context_len if max_new_tokens <= 0 else max_new_tokens
        )
        rkllm_param.n_keep = n_keep
        rkllm_param.skip_special_token = skip_special_token
        rkllm_param.ignore_eos_token = ignore_eos_token

        rkllm_param.top_k = top_k
        rkllm_param.top_p = top_p
        rkllm_param.temperature = temperature
        rkllm_param.repeat_penalty = repeat_penalty
        rkllm_param.frequency_penalty = frequency_penalty
        rkllm_param.presence_penalty = presence_penalty

        rkllm_param.mirostat = mirostat
        rkllm_param.mirostat_tau = mirostat_tau
        rkllm_param.mirostat_eta = mirostat_eta

        rkllm_param.is_async = is_async

        rkllm_param.extend_param.base_domain_id = base_domain_id
        rkllm_param.extend_param.embed_flash = embed_flash
        rkllm_param.extend_param.n_batch = n_batch
        rkllm_param.extend_param.use_cross_attn = use_cross_attn

        if enabled_cpus_order is not None:
            order = list(enabled_cpus_order)
            if len(order) > 8:
                raise ValueError("enabled_cpus_order supports at most 8 CPU IDs")
            if len(set(order)) != len(order):
                raise ValueError(
                    "enabled_cpus_order must not contain duplicate CPU IDs"
                )
            if any(cpu < 0 or cpu > 31 for cpu in order):
                raise ValueError("CPU IDs must be between 0 and 31")
            mask_from_order = 0
            for i, cpu in enumerate(order):
                rkllm_param.extend_param.enabled_cpus_order[i] = cpu
                mask_from_order |= 1 << cpu
            if enabled_cpus_num is None:
                enabled_cpus_num = len(order)
            if enabled_cpus_mask is None:
                enabled_cpus_mask = mask_from_order

        if enabled_cpus_num is not None:
            rkllm_param.extend_param.enabled_cpus_num = enabled_cpus_num
        if enabled_cpus_mask is not None:
            rkllm_param.extend_param.enabled_cpus_mask = enabled_cpus_mask

        self._active_result_callback = callback
        self._result_callback = (callback_type or LLMResultCallback)(
            self._dispatch_result
        )
        self._tokenizer_callback = (
            tokenizer_callback
            if tokenizer_callback is None
            or isinstance(tokenizer_callback, ctypes._CFuncPtr)
            else LLMTokenizerCallback(tokenizer_callback)
        )
        self._embed_callback = (
            embed_callback
            if embed_callback is None or isinstance(embed_callback, ctypes._CFuncPtr)
            else LLMGetEmbedCallback(embed_callback)
        )

        self._callback = RKLLMCallback()
        ctypes.memset(ctypes.byref(self._callback), 0, ctypes.sizeof(RKLLMCallback))
        self._callback.result_callback = self._result_callback
        if self._tokenizer_callback is not None:
            self._callback.tokenizer_callback = self._tokenizer_callback
        if self._embed_callback is not None:
            self._callback.embed_callback = self._embed_callback

        self.handle = LLMHandle()
        ret = self.lib.rkllm_init(
            ctypes.byref(self.handle),
            ctypes.byref(rkllm_param),
            ctypes.byref(self._callback),
        )
        if ret != 0:
            self.handle = None
            raise RuntimeError(f"rkllm_init failed with error code {ret}")

        self.lora_adapter_path = None
        self.lora_adapter_name = None
        if lora_model_path:
            self.load_lora(lora_model_path)

        self.prompt_cache_path = None
        self._prompt_cache_loaded = False
        if prompt_cache_path:
            self.load_prompt_cache(prompt_cache_path)

    def _dispatch_result(self, result, userdata, state) -> int:
        cb = self._active_result_callback
        if cb is None:
            return 0
        return int(cb(result, userdata, state) or 0)

    def set_result_callback(self, callback) -> None:
        self._active_result_callback = callback

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

    def load_lora(
        self,
        lora_model_path: str,
        lora_adapter_name: str = "default",
        scale: float = 1.0,
    ) -> None:
        self.lora_adapter_path = lora_model_path
        self.lora_adapter_name = lora_adapter_name

        lora_adapter = RKLLMLoraAdapter()
        ctypes.memset(ctypes.byref(lora_adapter), 0, ctypes.sizeof(RKLLMLoraAdapter))
        lora_adapter.lora_adapter_path = lora_model_path.encode("utf-8")
        lora_adapter.lora_adapter_name = lora_adapter_name.encode("utf-8")
        lora_adapter.scale = scale

        ret = self.lib.rkllm_load_lora(self.handle, ctypes.byref(lora_adapter))
        if ret != 0:
            raise RuntimeError(f"rkllm_load_lora failed with error code {ret}")

    def load_prompt_cache(self, prompt_cache_path: str) -> None:
        self.prompt_cache_path = prompt_cache_path
        ret = self.lib.rkllm_load_prompt_cache(
            self.handle, prompt_cache_path.encode("utf-8")
        )
        if ret != 0:
            raise RuntimeError(f"rkllm_load_prompt_cache failed with error code {ret}")
        self._prompt_cache_loaded = True

    def release_prompt_cache(self) -> None:
        ret = self.lib.rkllm_release_prompt_cache(self.handle)
        self._prompt_cache_loaded = False
        if ret != 0:
            raise RuntimeError(
                f"rkllm_release_prompt_cache failed with error code {ret}"
            )

    def set_chat_template(
        self,
        system_prompt: str,
        prompt_prefix: str,
        prompt_postfix: str,
    ) -> None:
        ret = self.lib.rkllm_set_chat_template(
            self.handle,
            system_prompt.encode("utf-8"),
            prompt_prefix.encode("utf-8"),
            prompt_postfix.encode("utf-8"),
        )
        if ret != 0:
            raise RuntimeError(f"rkllm_set_chat_template failed with error code {ret}")

    def set_function_tools(
        self,
        system_prompt: str,
        tools_json: str,
        tool_response_str: str,
    ) -> None:
        ret = self.lib.rkllm_set_function_tools(
            self.handle,
            system_prompt.encode("utf-8"),
            tools_json.encode("utf-8"),
            tool_response_str.encode("utf-8"),
        )
        if ret != 0:
            raise RuntimeError(f"rkllm_set_function_tools failed with error code {ret}")

    def clear_kv_cache(self, keep_system_prompt: bool = True) -> None:
        ret = self.lib.rkllm_clear_kv_cache(
            self.handle,
            1 if keep_system_prompt else 0,
            None,
            None,
        )
        if ret != 0:
            raise RuntimeError(f"rkllm_clear_kv_cache failed with error code {ret}")

    def get_kv_cache_size(self) -> list[int]:
        sizes = (ctypes.c_int * self.n_batch)()
        ret = self.lib.rkllm_get_kv_cache_size(self.handle, sizes)
        if ret != 0:
            raise RuntimeError(f"rkllm_get_kv_cache_size failed with error code {ret}")
        return list(sizes)

    def abort(self) -> None:
        ret = self.lib.rkllm_abort(self.handle)
        if ret != 0:
            raise RuntimeError(f"rkllm_abort failed with error code {ret}")

    def is_running(self) -> bool:
        return self.lib.rkllm_is_running(self.handle) == 1

    def run(
        self,
        prompt_or_tokens: str | Sequence[int],
        *,
        role: str = "user",
        enable_thinking: bool = False,
        keep_history: bool = True,
        max_new_tokens: int = 0,
        mode: int = RKLLMInferMode.RKLLM_INFER_GENERATE,
        sampling_params: RKLLMSamplingParam | None = None,
        checkpoint_params: RKLLMCheckpointParam | None = None,
        save_prompt_cache_path: str | None = None,
        position_ids: Sequence[int] | None = None,
        multimodal_image=None,
        multimodal_audio=None,
        run_async: bool = False,
        callback=None,
    ) -> None:
        rkllm_lora_params = None
        if self.lora_adapter_name:
            rkllm_lora_params = RKLLMLoraParam()
            rkllm_lora_params.lora_adapter_name = self.lora_adapter_name.encode("utf-8")

        rkllm_prompt_cache_params = None
        if save_prompt_cache_path is not None:
            rkllm_prompt_cache_params = RKLLMPromptCacheParam()
            rkllm_prompt_cache_params.save_prompt_cache = 1
            rkllm_prompt_cache_params.prompt_cache_path = save_prompt_cache_path.encode(
                "utf-8"
            )

        rkllm_infer_params = RKLLMInferParam()
        ctypes.memset(
            ctypes.byref(rkllm_infer_params), 0, ctypes.sizeof(RKLLMInferParam)
        )
        rkllm_infer_params.mode = mode
        rkllm_infer_params.lora_params = (
            ctypes.pointer(rkllm_lora_params) if rkllm_lora_params is not None else None
        )
        rkllm_infer_params.prompt_cache_params = (
            ctypes.pointer(rkllm_prompt_cache_params)
            if rkllm_prompt_cache_params is not None
            else None
        )
        rkllm_infer_params.sampling_params = (
            ctypes.pointer(sampling_params) if sampling_params is not None else None
        )
        rkllm_infer_params.save_checkpoint = (
            ctypes.pointer(checkpoint_params) if checkpoint_params is not None else None
        )
        rkllm_infer_params.keep_history = 1 if keep_history else 0
        rkllm_infer_params.max_new_tokens = max_new_tokens

        rkllm_input = RKLLMInput()
        ctypes.memset(ctypes.byref(rkllm_input), 0, ctypes.sizeof(RKLLMInput))
        role_bytes = role.encode("utf-8")
        rkllm_input.role = role_bytes
        rkllm_input.enable_thinking = enable_thinking

        # Keep buffers alive across the ctypes call.
        prompt_bytes = None
        token_array = None
        position_array = None
        mm_embed_buf = None
        mm_start_bytes = None
        mm_end_bytes = None
        mm_content_bytes = None
        mm_audio_embed_buf = None
        mm_audio_start_bytes = None
        mm_audio_end_bytes = None
        mm_audio_content_bytes = None

        if multimodal_image is not None or multimodal_audio is not None:
            if not isinstance(prompt_or_tokens, str):
                raise ValueError(
                    "RKLLM_INPUT_MULTIMODAL requires a string prompt (not pre-tokenized IDs)."
                )
            rkllm_input.input_type = RKLLMInputType.RKLLM_INPUT_MULTIMODAL
            prompt_bytes = prompt_or_tokens.encode("utf-8")
            mm = rkllm_input.multimodal_input
            mm.prompt = prompt_bytes

            if multimodal_image is not None:
                mm_embed_buf = ctypes.create_string_buffer(
                    multimodal_image.embed_bytes, len(multimodal_image.embed_bytes)
                )
                mm_start_bytes = multimodal_image.image_start.encode("utf-8")
                mm_end_bytes = multimodal_image.image_end.encode("utf-8")
                mm_content_bytes = multimodal_image.image_content.encode("utf-8")

                mm.image.image_embed = ctypes.cast(
                    mm_embed_buf, ctypes.POINTER(ctypes.c_float)
                )
                mm.image.n_image_tokens = multimodal_image.n_image_tokens
                mm.image.n_image = multimodal_image.n_image
                mm.image.image_start = mm_start_bytes
                mm.image.image_end = mm_end_bytes
                mm.image.image_content = mm_content_bytes
                mm.image.image_width = multimodal_image.image_width
                mm.image.image_height = multimodal_image.image_height

            if multimodal_audio is not None:
                mm_audio_embed_buf = ctypes.create_string_buffer(
                    multimodal_audio.embed_bytes, len(multimodal_audio.embed_bytes)
                )
                mm_audio_start_bytes = multimodal_audio.audio_start.encode("utf-8")
                mm_audio_end_bytes = multimodal_audio.audio_end.encode("utf-8")
                mm_audio_content_bytes = multimodal_audio.audio_content.encode("utf-8")

                mm.audio.audio_embed = ctypes.cast(
                    mm_audio_embed_buf, ctypes.POINTER(ctypes.c_float)
                )
                mm.audio.n_audio_tokens = multimodal_audio.n_audio_tokens
                mm.audio.n_audio = multimodal_audio.n_audio
                mm.audio.audio_start = mm_audio_start_bytes
                mm.audio.audio_end = mm_audio_end_bytes
                mm.audio.audio_content = mm_audio_content_bytes
        elif isinstance(prompt_or_tokens, str):
            rkllm_input.input_type = RKLLMInputType.RKLLM_INPUT_PROMPT
            prompt_bytes = prompt_or_tokens.encode("utf-8")
            rkllm_input.prompt_input = prompt_bytes
        else:
            tokens = list(prompt_or_tokens)
            rkllm_input.input_type = RKLLMInputType.RKLLM_INPUT_TOKEN
            token_array = (ctypes.c_int32 * len(tokens))(*tokens)
            rkllm_input.token_input.input_ids = token_array
            rkllm_input.token_input.n_tokens = len(tokens)

        if position_ids is not None:
            pos_list = list(position_ids)
            position_array = (ctypes.c_int32 * len(pos_list))(*pos_list)
            rkllm_input.position_ids = position_array
            rkllm_input.n_position_ids = len(pos_list)

        runner = self.lib.rkllm_run_async if run_async else self.lib.rkllm_run
        previous_callback = self._active_result_callback
        if callback is not None:
            self._active_result_callback = callback
        try:
            ret = runner(
                self.handle,
                ctypes.byref(rkllm_input),
                ctypes.byref(rkllm_infer_params),
                None,
            )
        finally:
            if callback is not None and not run_async:
                self._active_result_callback = previous_callback
        if ret != 0:
            fn_name = "rkllm_run_async" if run_async else "rkllm_run"
            raise RuntimeError(f"{fn_name} failed with error code {ret}")

    def release(self) -> None:
        if self.handle:
            handle = self.handle
            self.handle = None
            if self._prompt_cache_loaded:
                self._prompt_cache_loaded = False
                try:
                    self.lib.rkllm_release_prompt_cache(handle)
                except Exception:
                    pass
            self.lib.rkllm_destroy(handle)
