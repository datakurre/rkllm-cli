"""Finnish language validator backed by libvoikko via lazy ctypes.

Runs 100% locally on CPU (leaving the RK3588 NPU free for RKLLM) and degrades
gracefully when `libvoikko.so` or the `voikko-fi` dictionary is absent.
"""

from __future__ import annotations

from typing import Any
from typing import Callable
import atexit
import ctypes
import logging
import os
import re
import threading


logger = logging.getLogger("rkllm.voikko")

MAX_VOIKKO_TEXT_CHARS = 32_000

_FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`[^`]+`")
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_WORD_RE = re.compile(r"[A-Za-zÅÄÖåäöŠšŽž]+(?:-[A-Za-zÅÄÖåäöŠšŽž]+)*")


class VoikkoError(Exception):
    """Structured error raised by the libvoikko validator."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _extract_prose_for_spelling(text: str) -> str:
    cleaned = _FENCED_CODE_RE.sub(" ", str(text or ""))
    cleaned = _INLINE_CODE_RE.sub(" ", cleaned)
    cleaned = _URL_RE.sub(" ", cleaned)
    cleaned = _EMAIL_RE.sub(" ", cleaned)
    return cleaned


def _strip_fenced_code_preserving_lines(text: str) -> str:
    return _FENCED_CODE_RE.sub(
        lambda m: "\n" * m.group(0).count("\n"), str(text or "")
    )


def _read_cstr_array(ptr: Any, *, max_items: int = 16) -> list[str]:
    if not ptr:
        return []
    out: list[str] = []
    idx = 0
    while idx < max_items:
        raw = ptr[idx]
        if not raw:
            break
        if isinstance(raw, bytes):
            val = raw.decode("utf-8", errors="replace").strip()
        else:
            val = str(raw).strip()
        if val:
            out.append(val)
        idx += 1
    return out


class VoikkoValidator:
    """Thread-safe lazy ctypes wrapper around `libvoikko`."""

    def __init__(
        self,
        *,
        lib_path: str | None = None,
        dict_path: str | None = None,
        lang: str = "fi",
        cdll_loader: Callable[[str], Any] | None = None,
    ):
        self._lib_path = (
            lib_path.strip()
            if isinstance(lib_path, str) and lib_path.strip()
            else None
        )
        self._dict_path = (
            dict_path.strip()
            if isinstance(dict_path, str) and dict_path.strip()
            else None
        )
        self.lang = (lang or "fi").strip() or "fi"
        self._cdll_loader = cdll_loader or ctypes.CDLL

        self._lock = threading.Lock()
        self._lib: Any = None
        self._handle: Any = None
        self._init_attempted: bool = False
        self._init_error: str | None = None

    def _configure_lib_signatures(self, lib: Any) -> None:
        if not isinstance(lib, ctypes.CDLL):
            return
        lib.voikkoInit.argtypes = [
            ctypes.POINTER(ctypes.c_char_p),
            ctypes.c_char_p,
            ctypes.c_char_p,
        ]
        lib.voikkoInit.restype = ctypes.c_void_p

        lib.voikkoTerminate.argtypes = [ctypes.c_void_p]
        lib.voikkoTerminate.restype = None

        lib.voikkoSpellCstr.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.voikkoSpellCstr.restype = ctypes.c_int

        lib.voikkoSuggestCstr.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        lib.voikkoSuggestCstr.restype = ctypes.POINTER(ctypes.c_char_p)

        lib.voikkoFreeCstrArray.argtypes = [ctypes.POINTER(ctypes.c_char_p)]
        lib.voikkoFreeCstrArray.restype = None

        lib.voikkoNextGrammarErrorCstr.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.c_int,
        ]
        lib.voikkoNextGrammarErrorCstr.restype = ctypes.c_void_p

        lib.voikkoGetGrammarErrorCode.argtypes = [ctypes.c_void_p]
        lib.voikkoGetGrammarErrorCode.restype = ctypes.c_int

        lib.voikkoGetGrammarErrorStartPos.argtypes = [ctypes.c_void_p]
        lib.voikkoGetGrammarErrorStartPos.restype = ctypes.c_size_t

        lib.voikkoGetGrammarErrorLength.argtypes = [ctypes.c_void_p]
        lib.voikkoGetGrammarErrorLength.restype = ctypes.c_size_t

        lib.voikkoGetGrammarErrorSuggestions.argtypes = [ctypes.c_void_p]
        lib.voikkoGetGrammarErrorSuggestions.restype = ctypes.POINTER(
            ctypes.c_char_p
        )

        lib.voikkoFreeGrammarError.argtypes = [ctypes.c_void_p]
        lib.voikkoFreeGrammarError.restype = None

        lib.voikkoGetGrammarErrorShortDescription.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
        ]
        lib.voikkoGetGrammarErrorShortDescription.restype = ctypes.c_void_p

        lib.voikkoFreeErrorMessageCstr.argtypes = [ctypes.c_void_p]
        lib.voikkoFreeErrorMessageCstr.restype = None

    def _ensure_handle_locked(self) -> tuple[Any, Any] | None:
        if self._handle is not None and self._lib is not None:
            return self._lib, self._handle
        if self._init_attempted:
            return None
        self._init_attempted = True

        candidates: list[str] = []
        if self._lib_path:
            candidates.append(self._lib_path)
        else:
            env_lib = (os.environ.get("LIBVOIKKO_PATH") or "").strip()
            if env_lib:
                candidates.append(env_lib)
            candidates.extend(["libvoikko.so.1", "libvoikko.so"])

        loaded_lib = None
        last_exc: Exception | None = None
        for cand in candidates:
            try:
                loaded_lib = self._cdll_loader(cand)
                break
            except OSError as exc:
                last_exc = exc

        if loaded_lib is None:
            self._init_error = f"Could not load libvoikko ({last_exc})"
            logger.debug("libvoikko unavailable: %s", self._init_error)
            return None

        self._configure_lib_signatures(loaded_lib)

        eff_dict = (
            self._dict_path
            if self._dict_path is not None
            else (os.environ.get("VOIKKO_DICTIONARY_PATH") or "").strip() or None
        )
        err_ptr = ctypes.c_char_p()
        handle = loaded_lib.voikkoInit(
            ctypes.byref(err_ptr),
            self.lang.encode("utf-8"),
            eff_dict.encode("utf-8") if eff_dict else None,
        )
        if not handle:
            err_msg = (
                err_ptr.value.decode("utf-8", errors="replace")
                if err_ptr.value
                else "voikkoInit returned NULL"
            )
            self._init_error = err_msg
            logger.warning("voikkoInit failed: %s", err_msg)
            return None

        self._lib = loaded_lib
        self._handle = handle
        self._init_error = None
        return self._lib, self._handle

    @property
    def is_available(self) -> bool:
        with self._lock:
            return self._ensure_handle_locked() is not None

    @property
    def init_error(self) -> str | None:
        with self._lock:
            self._ensure_handle_locked()
            return self._init_error

    def close(self) -> None:
        with self._lock:
            if self._handle is not None and self._lib is not None:
                try:
                    self._lib.voikkoTerminate(self._handle)
                except Exception:
                    pass
            self._handle = None
            self._lib = None
            self._init_attempted = False

    def spell(self, word: str) -> bool:
        clean = str(word or "").strip()
        if not clean:
            return False
        with self._lock:
            ready = self._ensure_handle_locked()
            if ready is None:
                raise VoikkoError(
                    "libvoikko Finnish validator is unavailable on this host.",
                    status_code=503,
                )
            lib, handle = ready
            return bool(lib.voikkoSpellCstr(handle, clean.encode("utf-8")))

    def suggest(self, word: str, *, max_suggestions: int = 5) -> list[str]:
        clean = str(word or "").strip()
        if not clean:
            return []
        limit = max(0, min(20, int(max_suggestions)))
        if limit == 0:
            return []
        with self._lock:
            ready = self._ensure_handle_locked()
            if ready is None:
                raise VoikkoError(
                    "libvoikko Finnish validator is unavailable on this host.",
                    status_code=503,
                )
            lib, handle = ready
            arr_ptr = lib.voikkoSuggestCstr(handle, clean.encode("utf-8"))
            if not arr_ptr:
                return []
            try:
                return _read_cstr_array(arr_ptr, max_items=limit)
            finally:
                lib.voikkoFreeCstrArray(arr_ptr)

    def _check_grammar_locked(
        self,
        lib: Any,
        handle: Any,
        text: str,
        *,
        description_lang: str = "fi",
        max_errors: int = 20,
        max_suggestions: int = 5,
    ) -> list[dict[str, Any]]:
        limit = max(0, min(100, int(max_errors)))
        if limit == 0:
            return []
        desc_lang_bytes = (
            (description_lang or "fi").strip().lower() or "fi"
        ).encode("utf-8")
        cleaned = _strip_fenced_code_preserving_lines(text)
        errors: list[dict[str, Any]] = []
        offset = 0

        for line in cleaned.splitlines(keepends=True):
            para = line.rstrip("\r\n")
            if para.strip() and len(errors) < limit:
                para_bytes = para.encode("utf-8")
                skip = 0
                while len(errors) < limit:
                    err_ptr = lib.voikkoNextGrammarErrorCstr(
                        handle,
                        para_bytes,
                        len(para_bytes),
                        0,
                        skip,
                    )
                    if not err_ptr:
                        break
                    try:
                        code = int(lib.voikkoGetGrammarErrorCode(err_ptr))
                        rel_start = int(
                            lib.voikkoGetGrammarErrorStartPos(err_ptr)
                        )
                        length = int(lib.voikkoGetGrammarErrorLength(err_ptr))
                        sugg_ptr = lib.voikkoGetGrammarErrorSuggestions(err_ptr)
                        suggestions = _read_cstr_array(
                            sugg_ptr, max_items=max(0, min(10, int(max_suggestions)))
                        )
                        desc_ptr = lib.voikkoGetGrammarErrorShortDescription(
                            err_ptr, desc_lang_bytes
                        )
                        description = ""
                        if desc_ptr:
                            try:
                                if isinstance(desc_ptr, bytes):
                                    description = desc_ptr.decode(
                                        "utf-8", errors="replace"
                                    )
                                elif isinstance(desc_ptr, str):
                                    description = desc_ptr
                                else:
                                    raw_desc = ctypes.cast(
                                        desc_ptr, ctypes.c_char_p
                                    ).value
                                    if raw_desc:
                                        description = raw_desc.decode(
                                            "utf-8", errors="replace"
                                        )
                            finally:
                                lib.voikkoFreeErrorMessageCstr(desc_ptr)

                        excerpt = para[rel_start : rel_start + length]
                        errors.append(
                            {
                                "code": code,
                                "start": offset + rel_start,
                                "length": length,
                                "excerpt": excerpt,
                                "description": description,
                                "suggestions": suggestions,
                            }
                        )
                    finally:
                        lib.voikkoFreeGrammarError(err_ptr)
                    skip += 1
            offset += len(line)
        return errors

    def check_grammar(
        self,
        text: str,
        *,
        description_lang: str = "fi",
        max_errors: int = 20,
        max_suggestions: int = 5,
    ) -> list[dict[str, Any]]:
        with self._lock:
            ready = self._ensure_handle_locked()
            if ready is None:
                raise VoikkoError(
                    "libvoikko Finnish validator is unavailable on this host.",
                    status_code=503,
                )
            lib, handle = ready
            return self._check_grammar_locked(
                lib,
                handle,
                text,
                description_lang=description_lang,
                max_errors=max_errors,
                max_suggestions=max_suggestions,
            )

    def finnish_word_ratio(
        self,
        text: str,
        *,
        max_words: int = 24,
    ) -> float | None:
        """Return fraction of sampled words recognized as valid Finnish, or None if unavailable."""
        prose = _extract_prose_for_spelling(text)
        tokens = [w for w in _WORD_RE.findall(prose) if len(w) >= 2][: max(1, int(max_words))]
        if len(tokens) < 2:
            return None
        with self._lock:
            ready = self._ensure_handle_locked()
            if ready is None:
                return None
            lib, handle = ready
            recognized = sum(
                1
                for tok in tokens
                if lib.voikkoSpellCstr(handle, tok.encode("utf-8"))
            )
            return recognized / float(len(tokens))

    def validate_text(
        self,
        text: str,
        *,
        check_grammar: bool = True,
        description_lang: str = "fi",
        max_misspelled: int = 30,
        max_grammar_errors: int = 20,
        max_suggestions: int = 5,
    ) -> dict[str, Any]:
        """Validate Finnish spelling and grammar in `text`."""
        if not isinstance(text, str) or not text.strip():
            raise VoikkoError("Input 'text' cannot be empty.", status_code=400)
        if len(text) > MAX_VOIKKO_TEXT_CHARS:
            raise VoikkoError(
                f"Input 'text' exceeds maximum length of {MAX_VOIKKO_TEXT_CHARS} characters.",
                status_code=400,
            )

        sugg_limit = max(0, min(10, int(max_suggestions)))
        misspelled_limit = max(1, min(100, int(max_misspelled)))

        with self._lock:
            ready = self._ensure_handle_locked()
            if ready is None:
                raise VoikkoError(
                    "libvoikko Finnish validator is unavailable on this host.",
                    status_code=503,
                )
            lib, handle = ready

            prose = _extract_prose_for_spelling(text)
            tokens = [w for w in _WORD_RE.findall(prose) if len(w) >= 2]
            word_count = len(tokens)
            recognized_count = 0
            seen_bad: set[str] = set()
            misspelled: list[dict[str, Any]] = []

            for tok in tokens:
                if lib.voikkoSpellCstr(handle, tok.encode("utf-8")):
                    recognized_count += 1
                    continue
                key = tok.lower()
                if key in seen_bad or len(misspelled) >= misspelled_limit:
                    continue
                seen_bad.add(key)
                suggestions: list[str] = []
                if sugg_limit > 0:
                    arr_ptr = lib.voikkoSuggestCstr(handle, tok.encode("utf-8"))
                    if arr_ptr:
                        try:
                            suggestions = _read_cstr_array(
                                arr_ptr, max_items=sugg_limit
                            )
                        finally:
                            lib.voikkoFreeCstrArray(arr_ptr)
                misspelled.append({"word": tok, "suggestions": suggestions})

            grammar_errors: list[dict[str, Any]] = []
            if check_grammar:
                grammar_errors = self._check_grammar_locked(
                    lib,
                    handle,
                    text,
                    description_lang=description_lang,
                    max_errors=max_grammar_errors,
                    max_suggestions=sugg_limit,
                )

        ratio = round(recognized_count / float(word_count), 4) if word_count else 0.0
        return {
            "available": True,
            "language": self.lang,
            "valid": len(misspelled) == 0 and len(grammar_errors) == 0,
            "word_count": word_count,
            "recognized_count": recognized_count,
            "finnish_word_ratio": ratio,
            "misspelled": misspelled,
            "grammar_errors": grammar_errors,
        }


_DEFAULT_VALIDATOR_LOCK = threading.Lock()
_DEFAULT_VALIDATOR: VoikkoValidator | None = None


def get_voikko_validator() -> VoikkoValidator:
    """Return the process-wide lazy `VoikkoValidator` singleton."""
    global _DEFAULT_VALIDATOR
    with _DEFAULT_VALIDATOR_LOCK:
        if _DEFAULT_VALIDATOR is None:
            _DEFAULT_VALIDATOR = VoikkoValidator()
        return _DEFAULT_VALIDATOR


def reset_voikko_validator(validator: VoikkoValidator | None = None) -> None:
    """Replace or clear the process-wide `VoikkoValidator` (primarily for tests)."""
    global _DEFAULT_VALIDATOR
    with _DEFAULT_VALIDATOR_LOCK:
        if _DEFAULT_VALIDATOR is not None and _DEFAULT_VALIDATOR is not validator:
            _DEFAULT_VALIDATOR.close()
        _DEFAULT_VALIDATOR = validator


def _cleanup_default_validator() -> None:
    reset_voikko_validator(None)


atexit.register(_cleanup_default_validator)
