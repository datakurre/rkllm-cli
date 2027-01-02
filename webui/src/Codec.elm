module Codec exposing (..)

import Dict exposing (Dict)
import I18n
import I18n.Types exposing (SkippedFileReason(..))
import Json.Decode as Decode exposing (Decoder)
import Json.Encode as Encode
import Shortcuts exposing (shortcutDecoder)
import State exposing (activeConversation, activeTranslations, andMap, conversationTitle, isEmptyAbortedAssistant, optionalField)
import Tools exposing (isSafeDataImageUrl)
import Types exposing (..)


pyodideAvailableDecoder : Decoder (List String)
pyodideAvailableDecoder =
    optionalField "packages" (Decode.list Decode.string) []


flagsDecoder : Decoder Flags
flagsDecoder =
    Decode.succeed Flags
        |> andMap (Decode.field "savedState" (Decode.nullable persistedStateDecoder))
        |> andMap (Decode.field "nowMs" Decode.int)
        |> andMap (optionalField "todayStartMs" Decode.int 0)
        |> andMap (optionalField "currentDateLabel" Decode.string "")
        |> andMap (optionalField "browserLanguages" (Decode.list Decode.string) [ "en" ])
        |> andMap (optionalField "harnessToken" Decode.string "")
        |> andMap (optionalField "sessionApiKey" Decode.string "")


persistedStateDecoder : Decoder PersistedState
persistedStateDecoder =
    Decode.map5 PersistedState
        (Decode.field "conversations" (Decode.list conversationDecoder))
        (Decode.field "activeId" Decode.string)
        (Decode.field "settings" settingsDecoder)
        (optionalField "openTabIds" (Decode.list Decode.string) [])
        (optionalField "shortcuts" (Decode.nullable (Decode.list shortcutDecoder)) Nothing)


searchServicePrefDecoder : Decoder SearchServicePref
searchServicePrefDecoder =
    Decode.map2 SearchServicePref
        (Decode.field "id" Decode.string)
        (optionalField "enabled" Decode.bool True)


searchServiceInfoDecoder : Decoder SearchServiceInfo
searchServiceInfoDecoder =
    Decode.map4 SearchServiceInfo
        (Decode.field "id" Decode.string)
        (optionalField "label" Decode.string "")
        (optionalField "kind" Decode.string "browser")
        (optionalField "enabled" Decode.bool True)


encodeSearchServicePref : SearchServicePref -> Encode.Value
encodeSearchServicePref pref =
    Encode.object
        [ ( "id", Encode.string pref.id )
        , ( "enabled", Encode.bool pref.enabled )
        ]


normalizePrivateModeStr : String -> String
normalizePrivateModeStr raw =
    let
        low =
            String.toLower (String.trim raw)
    in
    if low == "bookmarks" || low == "bookmarks_only" || low == "true" || low == "1" then
        "bookmarks"

    else if low == "no_web" || low == "noweb" || low == "offline" || low == "strict" then
        "no_web"

    else
        "off"


privateModeDecoder : Decoder String
privateModeDecoder =
    Decode.oneOf
        [ Decode.string |> Decode.map normalizePrivateModeStr
        , Decode.bool
            |> Decode.map
                (\b ->
                    if b then
                        "bookmarks"

                    else
                        "off"
                )
        ]


settingsDecoder : Decoder Settings
settingsDecoder =
    Decode.succeed Settings
        |> andMap (optionalField "systemPrompt" Decode.string defaultSettings.systemPrompt)
        |> andMap (optionalField "enableThinking" Decode.bool defaultSettings.enableThinking)
        |> andMap (optionalField "temperature" Decode.string defaultSettings.temperature)
        |> andMap (optionalField "maxTokens" Decode.string defaultSettings.maxTokens)
        |> andMap (optionalField "thinkingBudget" Decode.string defaultSettings.thinkingBudget)
        |> andMap (optionalField "apiKey" Decode.string defaultSettings.apiKey)
        |> andMap (optionalField "rememberApiKey" Decode.bool defaultSettings.rememberApiKey)
        |> andMap (optionalField "enableWebFetch" Decode.bool defaultSettings.enableWebFetch)
        |> andMap (optionalField "enablePySandbox" Decode.bool defaultSettings.enablePySandbox)
        |> andMap (optionalField "confirmWebFetch" Decode.bool defaultSettings.confirmWebFetch)
        |> andMap (optionalField "autoTrimContext" Decode.bool defaultSettings.autoTrimContext)
        |> andMap (optionalField "theme" Decode.string defaultSettings.theme)
        |> andMap (optionalField "language" Decode.string defaultSettings.language)
        |> andMap (optionalField "promptLanguage" Decode.string defaultSettings.promptLanguage)
        |> andMap (optionalField "autoReadback" Decode.bool defaultSettings.autoReadback)
        |> andMap (optionalField "webSearchServices" (Decode.list searchServicePrefDecoder) defaultSettings.webSearchServices)
        |> andMap (optionalField "privateMode" privateModeDecoder defaultSettings.privateMode)


skippedFileDecoder : Decoder ( String, SkippedFileReason )
skippedFileDecoder =
    Decode.oneOf
        [ Decode.map3
            (\name code detail ->
                let
                    reason =
                        case code of
                            "legacy_ext" ->
                                SkippedLegacyExt detail

                            "too_large_mb" ->
                                SkippedTooLargeMb (String.toInt detail |> Maybe.withDefault 15)

                            "parse_error" ->
                                SkippedParseError detail

                            "read_error" ->
                                SkippedReadError

                            _ ->
                                SkippedRaw
                                    (if String.isEmpty detail then
                                        name

                                     else
                                        name ++ " (" ++ detail ++ ")"
                                    )
                in
                ( name, reason )
            )
            (Decode.field "name" Decode.string)
            (optionalField "code" Decode.string "")
            (optionalField "detail" Decode.string "")
        , Decode.map (\raw -> ( raw, SkippedRaw raw )) Decode.string
        ]


pendingJobDecoder : Decoder PendingJob
pendingJobDecoder =
    Decode.succeed PendingJob
        |> andMap (optionalField "jobId" Decode.string "")
        |> andMap (Decode.field "messageId" Decode.int)
        |> andMap (optionalField "status" Decode.string "queued")
        |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
        |> andMap (optionalField "queueDepth" Decode.int 0)
        |> andMap (optionalField "seq" Decode.int 0)
        |> andMap (optionalField "clientRequestId" Decode.string "")
        |> andMap (optionalField "offline" Decode.bool False)


queuedPromptDecoder : Decoder QueuedPrompt
queuedPromptDecoder =
    Decode.map3 QueuedPrompt
        (Decode.field "id" Decode.int)
        (Decode.field "text" Decode.string)
        (optionalField "photos" (Decode.list attachedPhotoDecoder) [])


conversationDecoder : Decoder Conversation
conversationDecoder =
    Decode.succeed Conversation
        |> andMap (Decode.field "id" Decode.string)
        |> andMap (Decode.field "title" Decode.string)
        |> andMap (Decode.field "messages" (Decode.list messageDecoder))
        |> andMap (optionalField "pendingJob" (Decode.nullable pendingJobDecoder) Nothing)
        |> andMap (optionalField "queuedPrompts" (Decode.list queuedPromptDecoder) [])
        |> andMap (optionalField "pinned" Decode.bool False)
        |> andMap (optionalField "updatedAt" Decode.int 0)


toolCallDecoder : Decoder ToolCall
toolCallDecoder =
    Decode.map3 ToolCall
        (Decode.field "id" Decode.string)
        (Decode.field "name" Decode.string)
        (Decode.field "arguments" Decode.string)


messageDecoder : Decoder ChatMessage
messageDecoder =
    Decode.succeed ChatMessage
        |> andMap (Decode.field "id" Decode.int)
        |> andMap (Decode.field "role" roleDecoder)
        |> andMap (optionalField "content" Decode.string "")
        |> andMap (optionalField "reasoning" Decode.string "")
        |> andMap (optionalField "stats" (Decode.nullable statsDecoder) Nothing)
        |> andMap (optionalField "toolCalls" (Decode.list toolCallDecoder) [])
        |> andMap (optionalField "toolCallId" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "toolName" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "toolOk" Decode.bool True)
        |> andMap (optionalField "toolRenderedWith" Decode.string "")
        |> andMap (optionalField "toolElapsedMs" Decode.int 0)
        |> andMap (optionalField "images" (Decode.list Decode.string) [])
        |> andMap (optionalField "generatedFiles" (Decode.list generatedFileDecoder) [])
        |> andMap (Decode.succeed [])
        |> andMap (optionalField "batchId" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "cancelled" Decode.bool False)
        |> andMap (optionalField "thinkingMs" Decode.int 0)
        |> andMap (optionalField "model" (Decode.nullable Decode.string) Nothing)


roleDecoder : Decoder Role
roleDecoder =
    Decode.string
        |> Decode.andThen
            (\s ->
                case s of
                    "user" ->
                        Decode.succeed UserRole

                    "assistant" ->
                        Decode.succeed AssistantRole

                    "tool" ->
                        Decode.succeed ToolRole

                    _ ->
                        Decode.fail ("Unknown role: " ++ s)
            )


statsDecoder : Decoder MessageStats
statsDecoder =
    Decode.succeed MessageStats
        |> andMap (Decode.field "promptTokens" Decode.int)
        |> andMap (optionalField "cachedTokens" Decode.int 0)
        |> andMap (Decode.field "completionTokens" Decode.int)
        |> andMap (Decode.field "elapsedMs" Decode.int)
        |> andMap (optionalField "queueMs" Decode.int 0)
        |> andMap (optionalField "prefillMs" Decode.int 0)
        |> andMap (optionalField "decodeMs" Decode.int 0)


queueActiveDecoder : Decoder QueueActive
queueActiveDecoder =
    Decode.succeed QueueActive
        |> andMap (optionalField "kind" Decode.string "chat")
        |> andMap (optionalField "model" Decode.string "")
        |> andMap (optionalField "async" Decode.bool False)
        |> andMap (optionalField "phase" Decode.string "prefill")
        |> andMap (optionalField "elapsed_ms" Decode.float 0)
        |> andMap (optionalField "completion_tokens" Decode.int 0)
        |> andMap (optionalField "generate_tokens_per_sec" (Decode.nullable Decode.float) Nothing)


queueItemDecoder : Decoder QueueItem
queueItemDecoder =
    Decode.succeed QueueItem
        |> andMap (optionalField "position" Decode.int 0)
        |> andMap (optionalField "kind" Decode.string "chat")
        |> andMap (optionalField "model" Decode.string "")
        |> andMap (optionalField "wait_ms" Decode.float 0)
        |> andMap (optionalField "async" Decode.bool False)


queueInfoDecoder : Decoder QueueInfo
queueInfoDecoder =
    Decode.succeed QueueInfo
        |> andMap (optionalField "busy" Decode.bool False)
        |> andMap (optionalField "depth" Decode.int 0)
        |> andMap (optionalField "oldest_wait_ms" Decode.float 0)
        |> andMap (optionalField "async_active" Decode.int 0)
        |> andMap (optionalField "async_queued" Decode.int 0)
        |> andMap (optionalField "active" (Decode.nullable queueActiveDecoder) Nothing)
        |> andMap (optionalField "items" (Decode.list queueItemDecoder) [])


modelCapabilityDecoder : Decoder ModelCapability
modelCapabilityDecoder =
    Decode.succeed ModelCapability
        |> andMap (Decode.field "id" Decode.string)
        |> andMap (optionalField "active" Decode.bool False)
        |> andMap (optionalField "interactive" Decode.bool True)
        |> andMap (optionalField "vision" Decode.bool False)
        |> andMap (optionalField "audio" Decode.bool False)
        |> andMap (optionalField "asr" Decode.bool False)


batchesHealthDecoder : Decoder BatchesHealth
batchesHealthDecoder =
    Decode.succeed BatchesHealth
        |> andMap (optionalField "batches" Decode.int 0)
        |> andMap (optionalField "active_batches" Decode.int 0)
        |> andMap (optionalField "queued_items" Decode.int 0)
        |> andMap (optionalField "size_bytes" Decode.int 0)
        |> andMap (optionalField "max_bytes" Decode.int 0)
        |> andMap (optionalField "ttl_hours" Decode.float 72)


imageMetadataCapsDecoder : Decoder ImageMetadataCaps
imageMetadataCapsDecoder =
    Decode.succeed ImageMetadataCaps
        |> andMap (optionalField "backend" Decode.string "builtin")
        |> andMap (optionalField "writable_formats" (Decode.list Decode.string) [ "jpeg", "png", "webp" ])


healthDecoder : Decoder HealthInfo
healthDecoder =
    Decode.succeed HealthInfo
        |> andMap (Decode.field "status" Decode.string)
        |> andMap (optionalField "model" Decode.string "")
        |> andMap (optionalField "models" (Decode.list Decode.string) [])
        |> andMap (optionalField "models_info" (Decode.list modelCapabilityDecoder) [])
        |> andMap (optionalField "switching_to" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "busy" Decode.bool False)
        |> andMap (optionalField "queued" Decode.int 0)
        |> andMap (optionalField "queue" queueInfoDecoder emptyQueueInfo)
        |> andMap (optionalField "async_jobs" Decode.bool False)
        |> andMap (optionalField "batches" (Decode.nullable batchesHealthDecoder) Nothing)
        |> andMap (optionalField "image_metadata" imageMetadataCapsDecoder defaultImageMetadataCaps)
        |> andMap (optionalField "max_context_len" Decode.int 0)
        |> andMap (optionalField "chat_template" Decode.string "auto")
        |> andMap (optionalField "checkpoint" Decode.bool False)
        |> andMap (optionalField "offline" Decode.bool False)
        |> andMap (optionalField "web_fetch" Decode.bool False)
        |> andMap (optionalField "web_fetch_backend" Decode.string "auto")
        |> andMap (optionalField "web_fetch_browser" Decode.bool False)
        |> andMap (optionalField "web_search" Decode.bool False)
        |> andMap (optionalField "web_search_backend" Decode.string "ddg")
        |> andMap (optionalField "web_search_services" (Decode.list searchServiceInfoDecoder) [])
        |> andMap (optionalField "web_search_region" Decode.string "")
        |> andMap (optionalField "bookmarks" Decode.bool False)
        |> andMap (optionalField "bookmarks_count" Decode.int 0)
        |> andMap (optionalField "shortcuts" Decode.bool False)
        |> andMap (optionalField "shortcuts_count" Decode.int 0)
        |> andMap (optionalField "pyodide" Decode.bool False)
        |> andMap (optionalField "pyodide_cache_mode" Decode.string "disabled")
        |> andMap (optionalField "server_pyodide" Decode.bool False)
        |> andMap (optionalField "docs" Decode.bool False)
        |> andMap (optionalField "vision" Decode.bool False)
        |> andMap (optionalField "audio" Decode.bool False)
        |> andMap (optionalField "asr" Decode.bool False)
        |> andMap (optionalField "asr_backend" Decode.string "none")
        |> andMap (optionalField "tts" Decode.bool False)
        |> andMap (optionalField "tts_backend" Decode.string "none")
        |> andMap (optionalField "tts_languages" (Decode.list Decode.string) [])
        |> andMap
            (optionalField "tts_voices"
                (Decode.oneOf
                    [ Decode.list Decode.string
                    , Decode.dict (Decode.list Decode.string)
                        |> Decode.map (Dict.values >> List.concat)
                    ]
                )
                []
            )
        |> andMap (optionalField "radio" Decode.bool False)
        |> andMap (optionalField "voikko" Decode.bool False)
        |> andMap (optionalField "api_key_required" Decode.bool False)
        |> andMap (optionalField "webui_title" Decode.string "RKLLM Chat")


healthPollDecoder : Decoder (Maybe HealthInfo)
healthPollDecoder =
    Decode.field "ok" Decode.bool
        |> Decode.andThen
            (\ok ->
                if ok then
                    Decode.field "data" healthDecoder |> Decode.map Just

                else
                    Decode.succeed Nothing
            )


jobToolResultDecoder : Decoder JobToolResult
jobToolResultDecoder =
    Decode.succeed JobToolResult
        |> andMap (optionalField "callId" Decode.string "")
        |> andMap (optionalField "name" Decode.string "")
        |> andMap (optionalField "ok" Decode.bool True)
        |> andMap (optionalField "output" Decode.string "")
        |> andMap (optionalField "renderedWith" Decode.string "")
        |> andMap (optionalField "elapsedMs" Decode.int 0)
        |> andMap (optionalField "images" (Decode.list Decode.string) [])
        |> andMap (optionalField "files" (Decode.list generatedFileDecoder) [])


jobTurnDecoder : Decoder JobTurn
jobTurnDecoder =
    Decode.map5
        (\content reasoning toolCalls stats toolResults ->
            { content = content
            , reasoning = reasoning
            , toolCalls = toolCalls
            , stats = stats
            , toolResults = toolResults
            }
        )
        (optionalField "content" Decode.string "")
        (optionalField "reasoning" Decode.string "")
        (optionalField "toolCalls" (Decode.list toolCallDecoder) [])
        statsDecoder
        (optionalField "toolResults" (Decode.list jobToolResultDecoder) [])


jobEventDecoder : Decoder JobEvent
jobEventDecoder =
    Decode.field "type" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "created" ->
                        Decode.succeed
                            (\convId messageId jobId status queuePosition queueDepth seq clientRequestId ->
                                JobCreated
                                    { convId = convId
                                    , messageId = messageId
                                    , jobId = jobId
                                    , status = status
                                    , queuePosition = queuePosition
                                    , queueDepth = queueDepth
                                    , seq = seq
                                    , clientRequestId = clientRequestId
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (Decode.field "jobId" Decode.string)
                            |> andMap (optionalField "status" Decode.string "queued")
                            |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
                            |> andMap (optionalField "queueDepth" Decode.int 0)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (optionalField "clientRequestId" Decode.string "")

                    "snapshot" ->
                        Decode.succeed
                            (\convId messageId jobId status queuePosition queueDepth seq content reasoning toolCalls turns stats errorMessage ->
                                JobSnapshot
                                    { convId = convId
                                    , messageId = messageId
                                    , jobId = jobId
                                    , status = status
                                    , queuePosition = queuePosition
                                    , queueDepth = queueDepth
                                    , seq = seq
                                    , content = content
                                    , reasoning = reasoning
                                    , toolCalls = toolCalls
                                    , turns = turns
                                    , stats = stats
                                    , errorMessage = errorMessage
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (Decode.field "jobId" Decode.string)
                            |> andMap (optionalField "status" Decode.string "queued")
                            |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
                            |> andMap (optionalField "queueDepth" Decode.int 0)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (optionalField "content" Decode.string "")
                            |> andMap (optionalField "reasoning" Decode.string "")
                            |> andMap (optionalField "toolCalls" (Decode.list toolCallDecoder) [])
                            |> andMap (optionalField "turns" (Decode.list jobTurnDecoder) [])
                            |> andMap statsDecoder
                            |> andMap (optionalField "errorMessage" (Decode.nullable Decode.string) Nothing)

                    "tool_turn" ->
                        Decode.succeed
                            (\convId messageId seq turn ->
                                JobToolTurn
                                    { convId = convId
                                    , messageId = messageId
                                    , seq = seq
                                    , turn = turn
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (Decode.field "turn" jobTurnDecoder)

                    "status" ->
                        Decode.succeed
                            (\convId status queuePosition queueDepth seq ->
                                JobStatus
                                    { convId = convId
                                    , status = status
                                    , queuePosition = queuePosition
                                    , queueDepth = queueDepth
                                    , seq = seq
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (optionalField "status" Decode.string "queued")
                            |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
                            |> andMap (optionalField "queueDepth" Decode.int 0)
                            |> andMap (optionalField "seq" Decode.int 0)

                    "delta" ->
                        Decode.succeed
                            (\convId messageId seq content reasoning toolCalls ->
                                JobDelta
                                    { convId = convId
                                    , messageId = messageId
                                    , seq = seq
                                    , content = content
                                    , reasoning = reasoning
                                    , toolCalls = toolCalls
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (optionalField "content" Decode.string "")
                            |> andMap (optionalField "reasoning" Decode.string "")
                            |> andMap (optionalField "toolCalls" (Decode.list toolCallDecoder) [])

                    "done" ->
                        Decode.succeed
                            (\convId messageId stats finishReason ->
                                JobDone
                                    { convId = convId
                                    , messageId = messageId
                                    , stats = stats
                                    , finishReason = finishReason
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap statsDecoder
                            |> andMap (optionalField "finishReason" Decode.string "stop")

                    "cancelled" ->
                        Decode.succeed
                            (\convId messageId elapsedMs ->
                                JobCancelled
                                    { convId = convId
                                    , messageId = messageId
                                    , elapsedMs = elapsedMs
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (optionalField "messageId" Decode.int 0)
                            |> andMap (optionalField "elapsedMs" Decode.int 0)

                    "error" ->
                        Decode.succeed
                            (\convId messageId code message ->
                                JobError
                                    { convId = convId
                                    , messageId = messageId
                                    , code = code
                                    , message = message
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (optionalField "messageId" Decode.int 0)
                            |> andMap (optionalField "code" Decode.string "")
                            |> andMap (Decode.field "message" Decode.string)

                    "disconnected" ->
                        Decode.map (\convId -> JobDisconnected { convId = convId })
                            (Decode.field "convId" Decode.string)

                    "missing" ->
                        Decode.map (\convId -> JobMissing { convId = convId })
                            (Decode.field "convId" Decode.string)

                    _ ->
                        Decode.fail ("Unknown job event: " ++ kind)
            )


streamEventDecoder : Decoder StreamEvent
streamEventDecoder =
    Decode.field "type" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "reasoning" ->
                        Decode.map ReasoningChunk (Decode.field "text" Decode.string)

                    "content" ->
                        Decode.map ContentChunk (Decode.field "text" Decode.string)

                    "tool_call" ->
                        Decode.map ToolCallChunk toolCallDecoder

                    "done" ->
                        Decode.map2 StreamDone
                            statsDecoder
                            (optionalField "finishReason" Decode.string "stop")

                    "aborted" ->
                        Decode.map StreamAborted (Decode.field "elapsedMs" Decode.int)

                    "error" ->
                        Decode.map2 StreamError
                            (optionalField "code" Decode.string "")
                            (Decode.field "message" Decode.string)

                    _ ->
                        Decode.fail ("Unknown stream event: " ++ kind)
            )


generatedFileDecoder : Decoder GeneratedFile
generatedFileDecoder =
    Decode.map4 GeneratedFile
        (Decode.field "name" Decode.string)
        (optionalField "mime" Decode.string "application/octet-stream")
        (optionalField "size" Decode.int 0)
        (Decode.field "dataUrl" Decode.string)


toolResultDecoder : Decoder ToolResultPayload
toolResultDecoder =
    Decode.succeed ToolResultPayload
        |> andMap (Decode.field "callId" Decode.string)
        |> andMap (Decode.field "ok" Decode.bool)
        |> andMap (Decode.field "output" Decode.string)
        |> andMap (optionalField "images" (Decode.list Decode.string) [])
        |> andMap (optionalField "files" (Decode.list generatedFileDecoder) [])
        |> andMap (optionalField "renderedWith" Decode.string "")
        |> andMap (optionalField "elapsedMs" Decode.int 0)


attachedFileDecoder : Decoder AttachedFile
attachedFileDecoder =
    Decode.succeed AttachedFile
        |> andMap (Decode.field "name" Decode.string)
        |> andMap (Decode.field "size" Decode.int)
        |> andMap (optionalField "content" Decode.string "")
        |> andMap (optionalField "kind" Decode.string "text")
        |> andMap (optionalField "summary" Decode.string "")
        |> andMap (optionalField "sectionCount" Decode.int 0)
        |> andMap (optionalField "sheetNames" (Decode.list Decode.string) [])
        |> andMap (optionalField "isBinary" Decode.bool False)
        |> andMap (optionalField "scanned" Decode.bool False)


attachedPhotoDecoder : Decoder AttachedPhoto
attachedPhotoDecoder =
    Decode.succeed AttachedPhoto
        |> andMap (Decode.field "name" Decode.string)
        |> andMap (Decode.field "dataUrl" Decode.string)
        |> andMap (optionalField "format" Decode.string "")
        |> andMap (optionalField "storageKey" Decode.string "")


stagedFileDecoder : Decoder StagedFile
stagedFileDecoder =
    Decode.succeed StagedFile
        |> andMap (Decode.field "id" Decode.string)
        |> andMap (Decode.field "name" Decode.string)
        |> andMap (optionalField "size" Decode.int 0)
        |> andMap (optionalField "category" Decode.string "text")
        |> andMap (optionalField "format" Decode.string "")
        |> andMap (optionalField "chatCompatible" Decode.bool True)
        |> andMap (optionalField "previewUrl" Decode.string "")


preparedChatFilesDecoder : Decoder PreparedChatFiles
preparedChatFilesDecoder =
    Decode.succeed PreparedChatFiles
        |> andMap (optionalField "draft" Decode.string "")
        |> andMap (optionalField "files" (Decode.list attachedFileDecoder) [])
        |> andMap (optionalField "photos" (Decode.list attachedPhotoDecoder) [])
        |> andMap (optionalField "skipped" (Decode.list skippedFileDecoder) [])


encodeSettings : Settings -> Encode.Value
encodeSettings s =
    Encode.object
        [ ( "systemPrompt", Encode.string s.systemPrompt )
        , ( "enableThinking", Encode.bool s.enableThinking )
        , ( "temperature", Encode.string s.temperature )
        , ( "maxTokens", Encode.string s.maxTokens )
        , ( "thinkingBudget", Encode.string s.thinkingBudget )
        , ( "apiKey", Encode.string s.apiKey )
        , ( "rememberApiKey", Encode.bool s.rememberApiKey )
        , ( "enableWebFetch", Encode.bool s.enableWebFetch )
        , ( "enablePySandbox", Encode.bool s.enablePySandbox )
        , ( "confirmWebFetch", Encode.bool s.confirmWebFetch )
        , ( "autoTrimContext", Encode.bool s.autoTrimContext )
        , ( "theme", Encode.string s.theme )
        , ( "language", Encode.string s.language )
        , ( "promptLanguage", Encode.string s.promptLanguage )
        , ( "autoReadback", Encode.bool s.autoReadback )
        , ( "webSearchServices", Encode.list encodeSearchServicePref s.webSearchServices )
        , ( "privateMode", Encode.string s.privateMode )
        ]


encodeTranscriptExport : String -> Conversation -> Model -> Encode.Value
encodeTranscriptExport fmt conv model =
    let
        t =
            activeTranslations model

        s =
            model.settings

        encodeExportMsg m =
            Encode.object
                [ ( "id", Encode.int m.id )
                , ( "role"
                  , Encode.string
                        (case m.role of
                            UserRole ->
                                "user"

                            AssistantRole ->
                                "assistant"

                            ToolRole ->
                                "tool"
                        )
                  )
                , ( "content", Encode.string m.content )
                , ( "reasoning", Encode.string m.reasoning )
                , ( "toolCalls", Encode.list encodeToolCall m.toolCalls )
                , ( "toolCallId"
                  , Maybe.map Encode.string m.toolCallId |> Maybe.withDefault Encode.null
                  )
                , ( "toolName"
                  , Maybe.map Encode.string m.toolName |> Maybe.withDefault Encode.null
                  )
                , ( "toolOk", Encode.bool m.toolOk )
                , ( "toolRenderedWith", Encode.string m.toolRenderedWith )
                , ( "toolElapsedMs", Encode.int m.toolElapsedMs )
                , ( "cancelled", Encode.bool m.cancelled )
                , ( "thinkingMs", Encode.int m.thinkingMs )
                , ( "model", Maybe.map Encode.string m.model |> Maybe.withDefault Encode.null )
                , ( "imageCount", Encode.int (List.length m.images) )
                , ( "stats"
                  , case m.stats of
                        Just st ->
                            Encode.object
                                [ ( "promptTokens", Encode.int st.promptTokens )
                                , ( "cachedTokens", Encode.int st.cachedTokens )
                                , ( "completionTokens", Encode.int st.completionTokens )
                                , ( "elapsedMs", Encode.int st.elapsedMs )
                                , ( "queueMs", Encode.int st.queueMs )
                                , ( "prefillMs", Encode.int st.prefillMs )
                                , ( "decodeMs", Encode.int st.decodeMs )
                                ]

                        Nothing ->
                            Encode.null
                  )
                ]

        encodeHealthVal =
            case model.health of
                HealthOk h ->
                    Encode.object
                        [ ( "status", Encode.string h.status )
                        , ( "model", Encode.string h.model )
                        , ( "maxContextLen", Encode.int h.maxContextLen )
                        , ( "chatTemplate", Encode.string h.chatTemplate )
                        , ( "checkpoint", Encode.bool h.checkpoint )
                        , ( "webFetch", Encode.bool h.webFetch )
                        , ( "webFetchBrowser", Encode.bool h.webFetchBrowser )
                        , ( "webSearch", Encode.bool h.webSearch )
                        , ( "webSearchBackend", Encode.string h.webSearchBackend )
                        , ( "pyodide", Encode.bool h.pyodide )
                        , ( "docs", Encode.bool h.docs )
                        , ( "vision", Encode.bool h.vision )
                        ]

                HealthError errKind ->
                    Encode.object
                        [ ( "error"
                          , Encode.string
                                (case errKind of
                                    HealthDisconnected ->
                                        t.healthDisconnected

                                    HealthOffline ->
                                        t.healthOffline
                                )
                          )
                        ]

                HealthLoading ->
                    Encode.null

        encodeFileMeta f =
            Encode.object
                [ ( "name", Encode.string f.name )
                , ( "kind", Encode.string f.kind )
                , ( "size", Encode.int f.size )
                , ( "summary", Encode.string f.summary )
                , ( "sectionCount", Encode.int f.sectionCount )
                , ( "sheetNames", Encode.list Encode.string f.sheetNames )
                , ( "isBinary", Encode.bool f.isBinary )
                , ( "scanned", Encode.bool f.scanned )
                ]
    in
    Encode.object
        [ ( "format", Encode.string fmt )
        , ( "conversation"
          , Encode.object
                [ ( "id", Encode.string conv.id )
                , ( "title", Encode.string (conversationTitle t conv) )
                , ( "messages", Encode.list encodeExportMsg conv.messages )
                ]
          )
        , ( "labels"
          , Encode.object
                [ ( "titlePrefix", Encode.string t.exportMdTitlePrefix )
                , ( "untitled", Encode.string t.exportMdUntitled )
                , ( "exported", Encode.string t.exportMdExported )
                , ( "conversationId", Encode.string t.exportMdConversationId )
                , ( "server", Encode.string t.exportMdServer )
                , ( "template", Encode.string t.exportMdTemplate )
                , ( "capabilities", Encode.string t.exportMdCapabilities )
                , ( "none", Encode.string t.exportMdNone )
                , ( "settings", Encode.string t.exportMdSettings )
                , ( "defaultVal", Encode.string t.exportMdDefault )
                , ( "auto", Encode.string t.exportMdAuto )
                , ( "confirm", Encode.string t.exportMdConfirm )
                , ( "errorBanner", Encode.string t.exportMdErrorBanner )
                , ( "systemPrompt", Encode.string t.exportMdSystemPrompt )
                , ( "attachedFiles", Encode.string t.exportMdAttachedFiles )
                , ( "bytes", Encode.string t.exportMdBytes )
                , ( "messages", Encode.string t.exportMdMessages )
                , ( "user", Encode.string t.exportMdUser )
                , ( "assistant", Encode.string t.exportMdAssistant )
                , ( "tool", Encode.string t.exportMdTool )
                , ( "toolOk", Encode.string t.toolOkBadge )
                , ( "toolError", Encode.string t.toolErrorBadge )
                , ( "photosAttached", Encode.string t.exportMdPhotosAttached )
                , ( "chartsRendered", Encode.string t.exportMdChartsRendered )
                , ( "reasoning", Encode.string t.exportMdReasoning )
                , ( "toolCall", Encode.string t.exportMdToolCall )
                , ( "stats", Encode.string t.exportMdStats )
                , ( "prompt", Encode.string t.exportMdPrompt )
                , ( "cached", Encode.string t.exportMdCached )
                , ( "gen", Encode.string t.exportMdGen )
                , ( "prefill", Encode.string t.exportMdPrefill )
                , ( "queue", Encode.string t.exportMdQueue )
                , ( "stopped", Encode.string t.stoppedBadge )
                , ( "clientLog", Encode.string t.exportMdClientLog )
                ]
          )
        , ( "currentDateLabel", Encode.string model.currentDateLabel )
        , ( "settings"
          , Encode.object
                [ ( "systemPrompt", Encode.string s.systemPrompt )
                , ( "enableThinking", Encode.bool s.enableThinking )
                , ( "thinkingBudget", Encode.string s.thinkingBudget )
                , ( "temperature", Encode.string s.temperature )
                , ( "maxTokens", Encode.string s.maxTokens )
                , ( "promptLanguage", Encode.string s.promptLanguage )
                , ( "enableWebFetch", Encode.bool s.enableWebFetch )
                , ( "enablePySandbox", Encode.bool s.enablePySandbox )
                , ( "confirmWebFetch", Encode.bool s.confirmWebFetch )
                , ( "webSearchServices", Encode.list encodeSearchServicePref s.webSearchServices )
                , ( "privateMode", Encode.string s.privateMode )
                ]
          )
        , ( "health", encodeHealthVal )
        , ( "attachedFiles", Encode.list encodeFileMeta model.attachedFiles )
        , ( "errorBanner", Maybe.map Encode.string model.errorBanner |> Maybe.withDefault Encode.null )
        , ( "statusNotice", Maybe.map Encode.string model.statusNotice |> Maybe.withDefault Encode.null )
        ]


encodeToolCall : ToolCall -> Encode.Value
encodeToolCall tc =
    Encode.object
        [ ( "id", Encode.string tc.id )
        , ( "name", Encode.string tc.name )
        , ( "arguments", Encode.string tc.arguments )
        ]


encodePendingJob : PendingJob -> Encode.Value
encodePendingJob pj =
    Encode.object
        [ ( "jobId", Encode.string pj.jobId )
        , ( "messageId", Encode.int pj.messageId )
        , ( "status", Encode.string pj.status )
        , ( "queuePosition", Maybe.map Encode.int pj.queuePosition |> Maybe.withDefault Encode.null )
        , ( "queueDepth", Encode.int pj.queueDepth )
        , ( "seq", Encode.int pj.seq )
        , ( "clientRequestId", Encode.string pj.clientRequestId )
        , ( "offline", Encode.bool pj.offline )
        ]


encodeQueuedPrompt : QueuedPrompt -> Encode.Value
encodeQueuedPrompt qp =
    Encode.object
        [ ( "id", Encode.int qp.id )
        , ( "text", Encode.string qp.text )
        , ( "photos"
          , Encode.list
                (\p ->
                    Encode.object
                        [ ( "name", Encode.string p.name )
                        , ( "dataUrl", Encode.string p.dataUrl )
                        ]
                )
                qp.photos
          )
        ]


encodeConversation : Conversation -> Encode.Value
encodeConversation c =
    Encode.object
        [ ( "id", Encode.string c.id )
        , ( "title", Encode.string c.title )
        , ( "messages", Encode.list encodeMessage c.messages )
        , ( "pendingJob"
          , case c.pendingJob of
                Just pj ->
                    encodePendingJob pj

                Nothing ->
                    Encode.null
          )
        , ( "queuedPrompts", Encode.list encodeQueuedPrompt c.queuedPrompts )
        , ( "pinned", Encode.bool c.pinned )
        , ( "updatedAt", Encode.int c.updatedAt )
        ]


encodeMessage : ChatMessage -> Encode.Value
encodeMessage m =
    Encode.object
        [ ( "id", Encode.int m.id )
        , ( "role"
          , Encode.string
                (case m.role of
                    UserRole ->
                        "user"

                    AssistantRole ->
                        "assistant"

                    ToolRole ->
                        "tool"
                )
          )
        , ( "content", Encode.string m.content )
        , ( "reasoning", Encode.string m.reasoning )
        , ( "toolCalls", Encode.list encodeToolCall m.toolCalls )
        , ( "toolCallId"
          , case m.toolCallId of
                Just cid ->
                    Encode.string cid

                Nothing ->
                    Encode.null
          )
        , ( "toolName"
          , case m.toolName of
                Just tn ->
                    Encode.string tn

                Nothing ->
                    Encode.null
          )
        , ( "toolOk", Encode.bool m.toolOk )
        , ( "toolRenderedWith", Encode.string m.toolRenderedWith )
        , ( "toolElapsedMs", Encode.int m.toolElapsedMs )
        -- Omit large base64 PNGs from localStorage so chats/settings never hit the 5 MB quota
        , ( "images", Encode.list Encode.string [] )
        , ( "generatedFiles", Encode.list Encode.string [] )
        , ( "batchId"
          , case m.batchId of
                Just bid ->
                    Encode.string bid

                Nothing ->
                    Encode.null
          )
        , ( "cancelled", Encode.bool m.cancelled )
        , ( "thinkingMs", Encode.int m.thinkingMs )
        , ( "model", Maybe.map Encode.string m.model |> Maybe.withDefault Encode.null )
        , ( "stats"
          , case m.stats of
                Just st ->
                    Encode.object
                        [ ( "promptTokens", Encode.int st.promptTokens )
                        , ( "cachedTokens", Encode.int st.cachedTokens )
                        , ( "completionTokens", Encode.int st.completionTokens )
                        , ( "elapsedMs", Encode.int st.elapsedMs )
                        , ( "queueMs", Encode.int st.queueMs )
                        , ( "prefillMs", Encode.int st.prefillMs )
                        , ( "decodeMs", Encode.int st.decodeMs )
                        ]

                Nothing ->
                    Encode.null
          )
        ]


encodeOpenAiToolCall : ToolCall -> Encode.Value
encodeOpenAiToolCall tc =
    Encode.object
        [ ( "id", Encode.string tc.id )
        , ( "type", Encode.string "function" )
        , ( "function"
          , Encode.object
                [ ( "name", Encode.string tc.name )
                , ( "arguments", Encode.string tc.arguments )
                ]
          )
        ]


attachedFilesSummary : Bool -> List AttachedFile -> String
attachedFilesSummary hasSandbox files =
    if List.isEmpty files then
        ""

    else
        let
            describe f =
                let
                    infoPart =
                        if not (String.isEmpty f.summary) then
                            " [" ++ f.kind ++ ": " ++ f.summary ++ "]"

                        else
                            " (" ++ String.fromInt f.size ++ " bytes)"

                    firstLine =
                        if f.isBinary then
                            ""

                        else
                            let
                                preview =
                                    f.content
                                        |> String.split "\n"
                                        |> List.head
                                        |> Maybe.withDefault ""
                                        |> String.left 120
                            in
                            if String.isEmpty preview then
                                ""

                            else
                                ", first line: " ++ preview
                in
                "- " ++ f.name ++ infoPart ++ firstLine

            sandboxHint =
                if hasSandbox then
                    " Extracted text is also in FILES[filename], and raw files (including .xlsx/.xls/.ods for pandas engine='calamine') are mounted at /files/<filename> in Python."

                else
                    ""
        in
        "\n\nAttached local documents/files (prefer search_document for specific topics, or read_document with a section like '1' to inspect pages, slides, sheets, or sections):"
            ++ sandboxHint
            ++ "\n"
            ++ String.join "\n" (List.map describe files)


encodeStreamRequest :
    { model : String
    , promptCacheKey : String
    , apiKey : String
    , settings : Settings
    , messages : List ChatMessage
    , tools : List Encode.Value
    , attachedFiles : List AttachedFile
    , includeImages : Bool
    , maxOutputChars : Int
    , currentDateLabel : String
    , forceSynthesis : Bool
    , webSearchServices : Maybe (List String)
    , bookmarks : List ServerBookmark
    }
    -> Encode.Value
encodeStreamRequest req =
    let
        sysBase =
            String.trim req.settings.systemPrompt

        dateNote =
            if String.isEmpty (String.trim req.currentDateLabel) then
                ""

            else
                "Current date: " ++ String.trim req.currentDateLabel ++ "."

        langInstruction =
            case req.settings.promptLanguage of
                "fi" ->
                    "Always respond in Finnish."

                "en" ->
                    "Always respond in English."

                _ ->
                    "Always respond in the same language as the user's message, even if fetched web pages are in another language."

        webGroundingNote =
            if req.settings.privateMode == "off" && req.settings.enableWebFetch && not req.forceSynthesis && not (List.isEmpty req.tools) then
                "When answering from web results, verify official sources with web_fetch rather than relying only on search snippets, cite source URLs, and preserve original local terms/codes (such as dish names or dietary labels like L, G, M) accurately."

            else
                ""

        privateModeNote =
            if req.settings.privateMode == "no_web" then
                "Private mode (no web) is active: all web_search, web_fetch, and web_browse tools are disabled. Answer using only local context and attached files."

            else if req.settings.privateMode /= "bookmarks" then
                ""

            else if not req.settings.enableWebFetch then
                "Private mode is active: web_search and external web requests are disabled."

            else if List.isEmpty req.bookmarks then
                "Private mode is active: web_search is disabled, and no bookmarked addresses are currently saved on this server, so external web requests are blocked."

            else
                let
                    formatBm bm =
                        let
                            desc =
                                String.trim bm.description
                                    |> String.left 120
                        in
                        "- "
                            ++ bm.title
                            ++ ": "
                            ++ bm.url
                            ++ (if String.isEmpty desc then
                                    ""

                                else
                                    " — " ++ desc
                               )

                    bmLines =
                        req.bookmarks
                            |> List.take 30
                            |> List.map formatBm
                            |> String.join "\n"
                in
                "Private mode is active: web_search is disabled. You may only fetch or browse these saved bookmarked addresses (and pages on their hosts); do not request any other URLs:\n"
                    ++ bmLines

        synthesisNote =
            if req.forceSynthesis then
                "Tool call limit reached. Do not call any more tools; provide your best final answer now summarizing what you found and noting any missing data or blockers."

            else
                ""

        filesNote =
            attachedFilesSummary
                req.settings.enablePySandbox
                req.attachedFiles

        fullSystem =
            [ sysBase, dateNote, langInstruction, webGroundingNote, privateModeNote, synthesisNote ]
                |> List.filter (not << String.isEmpty)
                |> String.join "\n\n"
                |> (\s -> s ++ filesNote)

        systemMessages =
            if String.isEmpty (String.trim fullSystem) then
                []

            else
                [ Encode.object
                    [ ( "role", Encode.string "system" )
                    , ( "content", Encode.string (String.trim fullSystem) )
                    ]
                ]

        historyMessages =
            req.messages
                |> List.filter (not << isEmptyAbortedAssistant)
                |> List.map
                    (\m ->
                    case m.role of
                        UserRole ->
                            let
                                safeImgs =
                                    List.filter isSafeDataImageUrl m.images
                            in
                            if List.isEmpty safeImgs then
                                Encode.object
                                    [ ( "role", Encode.string "user" )
                                    , ( "content", Encode.string m.content )
                                    ]

                            else if not req.includeImages then
                                let
                                    trimmedContent =
                                        String.trim m.content

                                    fallbackText =
                                        if String.isEmpty trimmedContent then
                                            "[Attached image]"

                                        else
                                            "[Attached image]\n" ++ trimmedContent
                                in
                                Encode.object
                                    [ ( "role", Encode.string "user" )
                                    , ( "content", Encode.string fallbackText )
                                    ]

                            else
                                let
                                    imgParts =
                                        List.map
                                            (\u ->
                                                Encode.object
                                                    [ ( "type", Encode.string "image_url" )
                                                    , ( "image_url"
                                                      , Encode.object [ ( "url", Encode.string u ) ]
                                                      )
                                                    ]
                                            )
                                            safeImgs

                                    textParts =
                                        if String.isEmpty m.content then
                                            []

                                        else
                                            [ Encode.object
                                                [ ( "type", Encode.string "text" )
                                                , ( "text", Encode.string m.content )
                                                ]
                                            ]
                                in
                                Encode.object
                                    [ ( "role", Encode.string "user" )
                                    , ( "content", Encode.list identity (imgParts ++ textParts) )
                                    ]

                        AssistantRole ->
                            let
                                baseFields =
                                    [ ( "role", Encode.string "assistant" )
                                    , ( "content"
                                      , if String.isEmpty m.content && not (List.isEmpty m.toolCalls) then
                                            Encode.null

                                        else
                                            Encode.string m.content
                                      )
                                    ]

                                reasoningField =
                                    if not req.settings.enableThinking || String.isEmpty m.reasoning then
                                        []

                                    else
                                        [ ( "reasoning_content", Encode.string m.reasoning ) ]

                                tcField =
                                    if List.isEmpty m.toolCalls then
                                        []

                                    else
                                        [ ( "tool_calls", Encode.list encodeOpenAiToolCall m.toolCalls ) ]
                            in
                            Encode.object (baseFields ++ reasoningField ++ tcField)

                        ToolRole ->
                            Encode.object
                                [ ( "role", Encode.string "tool" )
                                , ( "tool_call_id", Encode.string (Maybe.withDefault "call_0" m.toolCallId) )
                                , ( "content", Encode.string m.content )
                                ]
                    )

        maybeTemp =
            if String.isEmpty (String.trim req.settings.temperature) then
                Nothing

            else
                String.toFloat (String.trim req.settings.temperature)

        maxToks =
            String.toInt (String.trim req.settings.maxTokens)
                |> Maybe.withDefault 0

        maxThinkToks =
            String.toInt (String.trim req.settings.thinkingBudget)
                |> Maybe.withDefault 0
    in
    Encode.object
        [ ( "model", Encode.string req.model )
        , ( "promptCacheKey", Encode.string req.promptCacheKey )
        , ( "apiKey", Encode.string req.apiKey )
        , ( "temperature", Maybe.map Encode.float maybeTemp |> Maybe.withDefault Encode.null )
        , ( "maxTokens", Encode.int maxToks )
        , ( "maxThinkingTokens", Encode.int maxThinkToks )
        , ( "enableThinking", Encode.bool req.settings.enableThinking )
        , ( "confirmWebTools", Encode.bool req.settings.confirmWebFetch )
        , ( "privateMode", Encode.string req.settings.privateMode )
        , ( "maxOutputChars", Encode.int req.maxOutputChars )
        , ( "promptLanguage", Encode.string req.settings.promptLanguage )
        , ( "webSearchServices"
          , req.webSearchServices
                |> Maybe.map (Encode.list Encode.string)
                |> Maybe.withDefault Encode.null
          )
        , ( "messages", Encode.list identity (systemMessages ++ historyMessages) )
        , ( "tools", Encode.list identity req.tools )
        , ( "attachedTextFiles"
          , Encode.list
                (\f ->
                    Encode.object
                        [ ( "name", Encode.string f.name )
                        , ( "content", Encode.string f.content )
                        ]
                )
                (List.filter (\f -> not f.isBinary && not (String.isEmpty f.content)) req.attachedFiles)
          )
        , ( "attachedFileNames"
          , Encode.list (\f -> Encode.string f.name) req.attachedFiles
          )
        ]


batchCountsDecoder : Decoder BatchCounts
batchCountsDecoder =
    Decode.succeed BatchCounts
        |> andMap (optionalField "total" Decode.int 0)
        |> andMap (optionalField "queued" Decode.int 0)
        |> andMap (optionalField "running" Decode.int 0)
        |> andMap (optionalField "completed" Decode.int 0)
        |> andMap (optionalField "failed" Decode.int 0)
        |> andMap (optionalField "cancelled" Decode.int 0)


batchSummaryDecoder : Decoder BatchSummary
batchSummaryDecoder =
    Decode.succeed BatchSummary
        |> andMap (Decode.field "batch_id" Decode.string)
        |> andMap (optionalField "title" Decode.string "Batch")
        |> andMap (optionalField "preset" Decode.string "custom")
        |> andMap (optionalField "model" Decode.string "")
        |> andMap (optionalField "language" Decode.string "en")
        |> andMap (optionalField "status" Decode.string "queued")
        |> andMap (optionalField "reduce_status" Decode.string "none")
        |> andMap (optionalField "counts" batchCountsDecoder { total = 0, queued = 0, running = 0, completed = 0, failed = 0, cancelled = 0 })
        |> andMap (optionalField "size_bytes" Decode.int 0)
        |> andMap (optionalField "created_at" Decode.float 0)
        |> andMap (optionalField "expires_at" (Decode.nullable Decode.float) Nothing)
        |> andMap (optionalField "error" (Decode.nullable Decode.string) Nothing)


jsonValueAsStringDecoder : Decoder String
jsonValueAsStringDecoder =
    Decode.oneOf
        [ Decode.string
        , Decode.int |> Decode.map String.fromInt
        , Decode.float |> Decode.map String.fromFloat
        , Decode.bool
            |> Decode.map
                (\b ->
                    if b then
                        "true"

                    else
                        "false"
                )
        , Decode.list Decode.string |> Decode.map (String.join ", ")
        , Decode.null ""
        , Decode.value |> Decode.map (Encode.encode 0)
        ]


batchItemViewDecoder : Decoder BatchItemView
batchItemViewDecoder =
    let
        rawTextDec =
            Decode.oneOf
                [ Decode.at [ "result", "raw_text" ] Decode.string
                , Decode.succeed ""
                ]

        parsedFieldsDec =
            Decode.oneOf
                [ Decode.at [ "result", "parsed" ] (Decode.keyValuePairs jsonValueAsStringDecoder)
                , Decode.succeed []
                ]
    in
    Decode.succeed BatchItemView
        |> andMap (Decode.field "item_id" Decode.string)
        |> andMap (optionalField "filename" Decode.string "")
        |> andMap (optionalField "status" Decode.string "queued")
        |> andMap (optionalField "source_url" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "error" (Decode.nullable Decode.string) Nothing)
        |> andMap rawTextDec
        |> andMap parsedFieldsDec
        |> andMap (optionalField "detected_kind" Decode.string "")
        |> andMap (optionalField "detected_format" Decode.string "")
        |> andMap (optionalField "metadata_download_supported" Decode.bool False)
        |> andMap (optionalField "metadata_download_reason" (Decode.nullable Decode.string) Nothing)


batchDetailDecoder : Decoder BatchDetail
batchDetailDecoder =
    let
        reduceTextDec =
            Decode.oneOf
                [ Decode.at [ "reduce_result", "raw_text" ] (Decode.nullable Decode.string)
                , Decode.at [ "reduce_result", "text" ] (Decode.nullable Decode.string)
                , Decode.succeed Nothing
                ]

        reduceErrorDec =
            Decode.oneOf
                [ Decode.at [ "reduce_result", "error" ] (Decode.nullable Decode.string)
                , Decode.succeed Nothing
                ]
    in
    Decode.map4 BatchDetail
        batchSummaryDecoder
        (optionalField "items" (Decode.list batchItemViewDecoder) [])
        reduceTextDec
        reduceErrorDec
