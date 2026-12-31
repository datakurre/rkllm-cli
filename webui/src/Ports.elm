port module Ports exposing (..)

import Json.Encode as Encode


port saveState : Encode.Value -> Cmd msg


port startStream : Encode.Value -> Cmd msg


port abortStream : () -> Cmd msg


port submitAsyncJob : Encode.Value -> Cmd msg


port attachJob : Encode.Value -> Cmd msg


port cancelJob : Encode.Value -> Cmd msg


port abortTool : () -> Cmd msg


port resetPythonSandbox : () -> Cmd msg


port executeTool : Encode.Value -> Cmd msg


port pickFiles : () -> Cmd msg


port pickPhotos : () -> Cmd msg


port stagedFileAction : Encode.Value -> Cmd msg


port removeBinaryFile : String -> Cmd msg


port copyText : String -> Cmd msg


port downloadContent : Encode.Value -> Cmd msg


port downloadTranscript : Encode.Value -> Cmd msg


port scrollBottom : Bool -> Cmd msg


port smoothScrollBottom : () -> Cmd msg


port setThinkingTimer : Bool -> Cmd msg


port scheduleToastDismiss : Int -> Cmd msg


port fetchPyodideAvailable : String -> Cmd msg


port batchAction : Encode.Value -> Cmd msg


port audioAction : Encode.Value -> Cmd msg


port compressShortcut : Encode.Value -> Cmd msg


port abortCompressShortcut : () -> Cmd msg


port extractBookmark : Encode.Value -> Cmd msg


port abortExtractBookmark : () -> Cmd msg


port onStreamEvent : (Encode.Value -> msg) -> Sub msg


port onJobEvent : (Encode.Value -> msg) -> Sub msg


port onHealthUpdate : (Encode.Value -> msg) -> Sub msg


port onPyodideAvailable : (Encode.Value -> msg) -> Sub msg


port onReconnect : (() -> msg) -> Sub msg


port onToolResult : (Encode.Value -> msg) -> Sub msg


port onFilesAttached : (Encode.Value -> msg) -> Sub msg


port onPhotosAttached : (Encode.Value -> msg) -> Sub msg


port onStagedFiles : (Encode.Value -> msg) -> Sub msg


port onChatFilesPrepared : (Encode.Value -> msg) -> Sub msg


port onFilesSkipped : (Encode.Value -> msg) -> Sub msg


port onSwipeDelete : (String -> msg) -> Sub msg


port onSidebarSwipe : (Bool -> msg) -> Sub msg


port onScrollBottomVisibility : (Bool -> msg) -> Sub msg


port onClockTick : (Encode.Value -> msg) -> Sub msg


port onToastExpired : (Int -> msg) -> Sub msg


port onBatchEvent : (Encode.Value -> msg) -> Sub msg


port onAudioEvent : (Encode.Value -> msg) -> Sub msg


port onShortcutCompressed : (Encode.Value -> msg) -> Sub msg


port onBookmarkExtracted : (Encode.Value -> msg) -> Sub msg


port onHarnessToken : (String -> msg) -> Sub msg


port onExternalStateSync : (Encode.Value -> msg) -> Sub msg
