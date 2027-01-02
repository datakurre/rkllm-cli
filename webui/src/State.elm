module State exposing (..)

import Dict exposing (Dict)
import I18n
import Json.Decode as Decode exposing (Decoder)
import Set exposing (Set)
import Types exposing (..)


optionalField : String -> Decoder a -> a -> Decoder a
optionalField name dec fallback =
    Decode.oneOf [ Decode.field name dec, Decode.succeed fallback ]


andMap : Decoder a -> Decoder (a -> b) -> Decoder b
andMap =
    Decode.map2 (|>)


localizePortError : I18n.Translations -> String -> String -> String
localizePortError t code fallback =
    case code of
        "network_error" ->
            t.errNetwork

        "stream_unavailable" ->
            t.errStreamUnavailable

        "job_failed" ->
            t.errJobFailed

        "missing_job_id" ->
            t.errMissingJobId

        "job_submit_network" ->
            t.errJobSubmitNetwork

        "mic_requires_https" ->
            t.errMicRequiresHttps

        "mic_permission_denied" ->
            t.errMicPermissionDenied

        _ ->
            fallback


isApiKeyRequired : Model -> Bool
isApiKeyRequired model =
    case model.health of
        HealthOk h ->
            h.apiKeyRequired

        _ ->
            False


effectiveApiKey : Model -> String
effectiveApiKey model =
    case model.health of
        HealthOk h ->
            if h.apiKeyRequired then
                model.settings.apiKey

            else
                ""

        _ ->
            model.settings.apiKey


activeLang : Model -> I18n.Lang
activeLang model =
    I18n.resolveLang model.browserLanguages model.settings.language


activeTranslations : Model -> I18n.Translations
activeTranslations model =
    I18n.translations (activeLang model)


defaultBatchLanguageFor : List String -> Settings -> String
defaultBatchLanguageFor browserLangs settings =
    if settings.promptLanguage == "fi" || settings.promptLanguage == "en" then
        settings.promptLanguage

    else
        I18n.langCode (I18n.resolveLang browserLangs settings.language)


conversationTitle : I18n.Translations -> Conversation -> String
conversationTitle t conv =
    let
        trimmed =
            String.trim conv.title
    in
    if List.isEmpty conv.messages && (String.isEmpty trimmed || trimmed == "New chat" || trimmed == "Uusi keskustelu") then
        t.newChat

    else if String.isEmpty trimmed then
        t.newChat

    else
        conv.title


newConversation : String -> Conversation
newConversation convId =
    { id = convId
    , title = ""
    , messages = []
    , pendingJob = Nothing
    , queuedPrompts = []
    , pinned = False
    , updatedAt = 0
    }


activeConversation : Model -> Conversation
activeConversation model =
    model.conversations
        |> List.filter (\c -> c.id == model.activeId)
        |> List.head
        |> Maybe.withDefault (newConversation model.activeId)


activePendingJob : Model -> Maybe PendingJob
activePendingJob model =
    (activeConversation model).pendingJob


isBusy : Model -> Bool
isBusy model =
    model.streaming
        || activePendingJob model /= Nothing
        || model.runningTool /= Nothing
        || model.pendingApproval /= Nothing
        || model.switchingModel /= Nothing


canSwitchChat : Model -> Bool
canSwitchChat model =
    not model.streaming
        && model.runningTool == Nothing
        && model.pendingApproval == Nothing
        && model.switchingModel == Nothing


isAnyConvPending : Model -> Bool
isAnyConvPending model =
    List.any (\c -> c.pendingJob /= Nothing) model.conversations


otherPendingChatCount : Model -> Int
otherPendingChatCount model =
    model.conversations
        |> List.filter (\c -> c.id /= model.activeId && c.pendingJob /= Nothing)
        |> List.length


defaultPhotoPromptFor : Model -> String
defaultPhotoPromptFor model =
    case model.settings.promptLanguage of
        "fi" ->
            (I18n.translations I18n.Fi).defaultPhotoPrompt

        "en" ->
            (I18n.translations I18n.En).defaultPhotoPrompt

        _ ->
            (activeTranslations model).defaultPhotoPrompt


updateActiveQueuedPrompts : (List QueuedPrompt -> List QueuedPrompt) -> Model -> Model
updateActiveQueuedPrompts fn model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == model.activeId then
                        { c | queuedPrompts = fn c.queuedPrompts }

                    else
                        c
                )
                model.conversations
    }


moveQueuedPromptToFront : Int -> List QueuedPrompt -> List QueuedPrompt
moveQueuedPromptToFront targetId list =
    case List.partition (\q -> q.id == targetId) list of
        ( matched, rest ) ->
            matched ++ rest


emptyAssistantMessage : Int -> ChatMessage
emptyAssistantMessage msgId =
    { id = msgId
    , role = AssistantRole
    , content = ""
    , reasoning = ""
    , stats = Nothing
    , toolCalls = []
    , toolCallId = Nothing
    , toolName = Nothing
    , toolOk = True
    , toolRenderedWith = ""
    , toolElapsedMs = 0
    , images = []
    , generatedFiles = []
    , photoRefs = []
    , batchId = Nothing
    , cancelled = False
    , thinkingMs = 0
    , model = Nothing
    }


setConvPendingJob : String -> Maybe PendingJob -> Model -> Model
setConvPendingJob convId maybeJob model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == convId then
                        { c | pendingJob = maybeJob }

                    else
                        c
                )
                model.conversations
    }


updateConvPendingJob : String -> (PendingJob -> PendingJob) -> Model -> Model
updateConvPendingJob convId fn model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == convId then
                        { c | pendingJob = Maybe.map fn c.pendingJob }

                    else
                        c
                )
                model.conversations
    }


updateConvMessage : String -> Int -> (ChatMessage -> ChatMessage) -> Model -> Model
updateConvMessage convId msgId fn model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == convId then
                        { c
                            | messages =
                                List.map
                                    (\m ->
                                        if m.id == msgId then
                                            fn m

                                        else
                                            m
                                    )
                                    c.messages
                        }

                    else
                        c
                )
                model.conversations
    }


countTurnsAfterLastUser : Int -> List ChatMessage -> Int
countTurnsAfterLastUser activeMsgId msgs =
    let
        afterLastUser =
            msgs
                |> List.reverse
                |> takeWhileNotUser []

        takeWhileNotUser acc list =
            case list of
                [] ->
                    acc

                m :: rest ->
                    if m.role == UserRole then
                        acc

                    else
                        takeWhileNotUser (m :: acc) rest
    in
    afterLastUser
        |> List.filter (\m -> m.role == AssistantRole && m.id /= activeMsgId)
        |> List.length


conversationById : String -> Model -> Maybe Conversation
conversationById convId model =
    model.conversations
        |> List.filter (\c -> c.id == convId)
        |> List.head


resolveJobMessageId : String -> Int -> Model -> Int
resolveJobMessageId convId fallbackId model =
    conversationById convId model
        |> Maybe.andThen .pendingJob
        |> Maybe.map .messageId
        |> Maybe.withDefault fallbackId


lastAssistantToolCallsFor : Conversation -> List ToolCall
lastAssistantToolCallsFor conv =
    conv.messages
        |> List.reverse
        |> List.head
        |> Maybe.andThen
            (\m ->
                if m.role == AssistantRole then
                    Just m.toolCalls

                else
                    Nothing
            )
        |> Maybe.withDefault []


hasPendingToolCalls : Conversation -> Bool
hasPendingToolCalls conv =
    conv.pendingJob == Nothing && not (List.isEmpty (lastAssistantToolCallsFor conv))


lastAssistantToolCalls : Model -> List ToolCall
lastAssistantToolCalls model =
    lastAssistantToolCallsFor (activeConversation model)


isEmptyAbortedAssistant : ChatMessage -> Bool
isEmptyAbortedAssistant m =
    m.role
        == AssistantRole
        && String.isEmpty (String.trim m.content)
        && List.isEmpty m.toolCalls


truncateTitle : String -> String
truncateTitle str =
    let
        oneLine =
            str
                |> String.replace "\n" " "
                |> String.trim
    in
    if String.length oneLine > 40 then
        String.left 39 oneLine ++ "…"

    else
        oneLine


appendToLastAssistant : (ChatMessage -> ChatMessage) -> Model -> Model
appendToLastAssistant fn model =
    let
        updateMsgs msgs =
            case List.reverse msgs of
                last :: rest ->
                    if last.role == AssistantRole then
                        List.reverse (fn last :: rest)

                    else
                        msgs

                [] ->
                    []

        updatedConvs =
            List.map
                (\conv ->
                    if conv.id == model.activeId then
                        { conv | messages = updateMsgs conv.messages }

                    else
                        conv
                )
                model.conversations
    in
    { model | conversations = updatedConvs }


lastAssistantId : Model -> Maybe Int
lastAssistantId model =
    case List.reverse (activeConversation model).messages of
        last :: _ ->
            if last.role == AssistantRole then
                Just last.id

            else
                Nothing

        [] ->
            Nothing


touchConvUpdatedAt : String -> Model -> Model
touchConvUpdatedAt cid model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == cid then
                        { c | updatedAt = model.nowMs }

                    else
                        c
                )
                model.conversations
    }


serverCaps : Model -> ServerCaps
serverCaps model =
    case model.health of
        HealthOk h ->
            { webFetch = h.webFetch
            , webFetchBackend = h.webFetchBackend
            , webFetchBrowser = h.webFetchBrowser
            , webSearch = h.webSearch
            , webSearchBackend = h.webSearchBackend
            , webSearchServices = h.webSearchServices
            , pyodide = h.pyodide
            , pyodideCacheMode = h.pyodideCacheMode
            , serverPyodide = h.serverPyodide
            , docs = h.docs
            , vision = h.vision
            , anyVision = preferredVisionModel model /= Nothing
            , asr = h.asr
            , tts = h.tts
            , radio = h.radio
            , voikko = h.voikko
            }

        _ ->
            { webFetch = True
            , webFetchBackend = "auto"
            , webFetchBrowser = False
            , webSearch = True
            , webSearchBackend = "ddg"
            , webSearchServices = []
            , pyodide = True
            , pyodideCacheMode = "disabled"
            , serverPyodide = False
            , docs = False
            , vision = False
            , anyVision = False
            , asr = False
            , tts = False
            , radio = False
            , voikko = False
            }


hasActiveCapabilities : Model -> Bool
hasActiveCapabilities model =
    let
        caps =
            serverCaps model
    in
    model.settings.enableThinking
        || (model.settings.enableWebFetch && (caps.webFetch || caps.webSearch) && model.settings.privateMode /= "no_web")
        || (model.settings.privateMode /= "off")
        || (model.settings.promptLanguage /= "auto")
        || (model.settings.enablePySandbox && caps.pyodide)


isAllowAllTools : Model -> Bool
isAllowAllTools model =
    not model.settings.confirmWebFetch


effectiveSearchServices : Model -> List SearchServiceInfo
effectiveSearchServices model =
    let
        serverList =
            (serverCaps model).webSearchServices

        prefs =
            model.settings.webSearchServices
    in
    if List.isEmpty serverList then
        []

    else if List.isEmpty prefs then
        serverList

    else
        let
            findServer sid =
                List.filter (\s -> s.id == sid) serverList |> List.head

            orderedSaved =
                List.filterMap
                    (\pref ->
                        findServer pref.id
                            |> Maybe.map (\srv -> { srv | enabled = pref.enabled })
                    )
                    prefs

            savedIds =
                List.map .id orderedSaved

            remaining =
                List.filter (\srv -> not (List.member srv.id savedIds)) serverList
        in
        orderedSaved ++ remaining


enabledSearchServiceIds : Model -> Maybe (List String)
enabledSearchServiceIds model =
    if List.isEmpty model.settings.webSearchServices then
        Nothing

    else
        Just
            (effectiveSearchServices model
                |> List.filter .enabled
                |> List.map .id
            )


sidebarBrandTitle : Model -> String
sidebarBrandTitle model =
    case model.health of
        HealthOk h ->
            let
                t =
                    String.trim h.webuiTitle
            in
            if String.isEmpty t || t == "RKLLM Chat" then
                "RKLLM"

            else
                t

        _ ->
            "RKLLM"


interactiveModelEntries : HealthInfo -> List ModelCapability
interactiveModelEntries h =
    if List.isEmpty h.modelsInfo then
        let
            ids =
                if List.isEmpty h.models then
                    [ h.model ]

                else
                    h.models
        in
        List.map
            (\mid ->
                { id = mid
                , active = mid == h.model
                , interactive = True
                , vision = False
                , audio = False
                , asr = False
                }
            )
            ids

    else
        let
            interactiveEntries =
                List.filter .interactive h.modelsInfo

            activeNonInteractive =
                h.modelsInfo
                    |> List.filter (\m -> m.id == h.model && not m.interactive)
        in
        if List.isEmpty interactiveEntries then
            case activeNonInteractive of
                [] ->
                    [ { id = h.model
                      , active = True
                      , interactive = True
                      , vision = h.vision
                      , audio = h.audio
                      , asr = h.asr
                      }
                    ]

                entries ->
                    entries

        else if List.any (\m -> m.id == h.model) interactiveEntries then
            interactiveEntries

        else
            activeNonInteractive ++ interactiveEntries


isBatchesEnabled : Model -> Bool
isBatchesEnabled model =
    case model.health of
        HealthOk h ->
            h.batches /= Nothing

        _ ->
            False


allModelCapabilities : Model -> List ModelCapability
allModelCapabilities model =
    case model.health of
        HealthOk h ->
            if not (List.isEmpty h.modelsInfo) then
                h.modelsInfo

            else
                List.map
                    (\id ->
                        { id = id
                        , active = id == h.model
                        , interactive = True
                        , vision = h.vision && id == h.model
                        , audio = h.audio && id == h.model
                        , asr = h.asr && id == h.model
                        }
                    )
                    (if List.isEmpty h.models then
                        [ h.model ]

                     else
                        h.models
                    )

        _ ->
            []


preferredVisionModel : Model -> Maybe String
preferredVisionModel model =
    case model.health of
        HealthOk h ->
            if h.vision then
                Just h.model

            else
                let
                    caps =
                        allModelCapabilities model

                    interactiveVision =
                        caps
                            |> List.filter (\m -> m.interactive && m.vision)
                            |> List.head
                            |> Maybe.map .id
                in
                case interactiveVision of
                    Just mid ->
                        Just mid

                    Nothing ->
                        caps
                            |> List.filter .vision
                            |> List.head
                            |> Maybe.map .id

        _ ->
            Nothing


canUseChatForStaged : List StagedFile -> Model -> Bool
canUseChatForStaged files model =
    let
        hasIncompatible =
            List.any (\f -> not f.chatCompatible) files

        imageCount =
            files |> List.filter (\f -> f.category == "image") |> List.length

        visionReady =
            preferredVisionModel model /= Nothing
    in
    not hasIncompatible
        && imageCount <= 4
        && (imageCount == 0 || visionReady)


isBatchModeActive : Model -> Bool
isBatchModeActive model =
    if not (isBatchesEnabled model) || List.isEmpty model.stagedFiles then
        False

    else if not (canUseChatForStaged model.stagedFiles model) then
        True

    else
        case model.batchForm.modeOverride of
            Just override ->
                override

            Nothing ->
                let
                    imageCount =
                        model.stagedFiles |> List.filter (\f -> f.category == "image") |> List.length

                    docCount =
                        model.stagedFiles |> List.filter (\f -> f.category == "document" || f.category == "text") |> List.length
                in
                imageCount >= 2 || docCount >= 2


inferPresetForStaged : List StagedFile -> String
inferPresetForStaged files =
    if List.isEmpty files then
        "describe_images"

    else if List.all (\f -> f.category == "image") files then
        "describe_images"

    else if List.all (\f -> f.category == "audio") files then
        "transcribe_audio"

    else if List.all (\f -> f.category == "document" || f.category == "text") files then
        "summarize_docs"

    else
        "custom"


preferredModelForBatch : String -> Model -> String
preferredModelForBatch preset model =
    let
        explicit =
            String.trim model.batchForm.model

        caps =
            allModelCapabilities model

        activeModel =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    ""

        activeHasVision =
            case model.health of
                HealthOk h ->
                    h.vision

                _ ->
                    False

        needsVision =
            preset == "describe_images"
                || ((preset == "extract_table" || preset == "custom")
                        && List.any (\f -> f.category == "image") model.stagedFiles
                   )
    in
    if not (String.isEmpty explicit) then
        explicit

    else if needsVision && not activeHasVision then
        caps
            |> List.filter .vision
            |> List.head
            |> Maybe.map .id
            |> Maybe.withDefault activeModel

    else
        activeModel


detectBareUrls : String -> List String
detectBareUrls raw =
    let
        lines =
            raw
                |> String.lines
                |> List.map String.trim
                |> List.filter (not << String.isEmpty)

        isHttpUrl line =
            (String.startsWith "http://" line || String.startsWith "https://" line)
                && not (String.contains " " line)
    in
    if List.length lines >= 2 && List.all isHttpUrl lines then
        lines

    else
        []


effectiveBatchLanguage : Model -> String
effectiveBatchLanguage model =
    let
        bf =
            model.batchForm

        trimmedCustom =
            String.trim bf.language
    in
    if bf.customLanguage && not (String.isEmpty trimmedCustom) then
        trimmedCustom

    else if bf.preset == "radio_program" && model.settings.promptLanguage == "auto" then
        "auto"

    else
        defaultBatchLanguageFor model.browserLanguages model.settings


hydrateBatchMessageForPrompt : Dict String BatchDetail -> ChatMessage -> ChatMessage
hydrateBatchMessageForPrompt batchesById msg =
    case msg.batchId of
        Just bid ->
            if String.isEmpty (String.trim msg.content) then
                case Dict.get bid batchesById of
                    Just detail ->
                        let
                            summaryText =
                                case detail.reduceText of
                                    Just rt ->
                                        "Batch '" ++ detail.summary.title ++ "' (" ++ detail.summary.status ++ ") synthesis:\n" ++ String.left 2500 rt

                                    Nothing ->
                                        let
                                            itemSnippets =
                                                detail.items
                                                    |> List.filter (\it -> it.status == "completed")
                                                    |> List.take 12
                                                    |> List.map
                                                        (\it ->
                                                            let
                                                                body =
                                                                    if not (List.isEmpty it.parsedFields) then
                                                                        it.parsedFields
                                                                            |> List.map (\( k, v ) -> k ++ ": " ++ v)
                                                                            |> String.join "; "

                                                                    else
                                                                        it.rawText
                                                            in
                                                            "- " ++ it.filename ++ ": " ++ String.left 240 body
                                                        )
                                                    |> String.join "\n"
                                        in
                                        "Batch '" ++ detail.summary.title ++ "' (" ++ detail.summary.status ++ "):\n" ++ itemSnippets
                        in
                        { msg | content = summaryText }

                    Nothing ->
                        { msg | content = "[Batch " ++ bid ++ "]" }

            else
                msg

        Nothing ->
            msg


upsertBatchSummary : BatchSummary -> List BatchSummary -> List BatchSummary
upsertBatchSummary summary list =
    if List.any (\b -> b.batchId == summary.batchId) list then
        List.map
            (\b ->
                if b.batchId == summary.batchId then
                    summary

                else
                    b
            )
            list

    else
        summary :: list
