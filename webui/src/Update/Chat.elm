module Update.Chat exposing (handleChatMsg, launchAssistantStream, maybeRunNextQueued, processNextToolCall, sendPreparedPrompt, sendUserMessage, submitComposerPrompt)

import Api exposing (clearThinkingTimer, commitThinkingIfActive, fetchHealth, maybeAutoReadbackCmd, persist, showToast, startThinkingIfNeeded, updateSettings)
import Codec exposing (encodeOpenAiToolCall, encodeStreamRequest, jobEventDecoder, streamEventDecoder, toolResultDecoder)
import Context exposing (estimatePromptOverhead, packMessagesToBudget, trimConversationInPlace)
import Dict
import I18n
import Json.Decode as Decode
import Json.Encode as Encode
import Msg exposing (Msg(..))
import Ports exposing (abortStream, abortTool, cancelJob, removeBinaryFile, resetPythonSandbox, scrollBottom, smoothScrollBottom, stagedFileAction, startStream, submitAsyncJob)
import Shortcuts exposing (armedShortcutBlockedReason, isShortcutSatisfied, renderShortcutPrompt)
import State exposing (activeConversation, activePendingJob, activeTranslations, allModelCapabilities, appendToLastAssistant, canSwitchChat, conversationById, conversationTitle, countTurnsAfterLastUser, defaultPhotoPromptFor, detectBareUrls, effectiveApiKey, emptyAssistantMessage, enabledSearchServiceIds, hasPendingToolCalls, hydrateBatchMessageForPrompt, isAllowAllTools, isBatchModeActive, isBusy, isEmptyAbortedAssistant, lastAssistantId, lastAssistantToolCalls, lastAssistantToolCallsFor, localizePortError, moveQueuedPromptToFront, newConversation, preferredVisionModel, resolveJobMessageId, serverCaps, setConvPendingJob, touchConvUpdatedAt, truncateTitle, updateActiveQueuedPrompts, updateConvMessage, updateConvPendingJob)
import Tools exposing (buildEnabledToolNames, buildEnabledTools, dispatchToolCall, extractActionsSummary, extractQueryArg, extractUrlArg, hasDuplicateToolCallInTurn, isSafeDataFileUrl, isSafeDataImageUrl, isSafePngDataUrl, maxToolOutputChars, promptContainsExactUrl, sanitizeDownloadFilename, toolCallSignature)
import Types exposing (..)
import Update.Batch exposing (attachActiveConversationBatchesCmd, submitStagedBatch, submitUrlDigestBatch)


submitComposerPrompt : Model -> ( Model, Cmd Msg )
submitComposerPrompt model =
    if model.batchForm.uploading || model.preparingChatFiles then
        ( model, Cmd.none )

    else
        case armedShortcutBlockedReason model of
            Just reason ->
                ( { model | statusNotice = Just reason }, Cmd.none )

            Nothing ->
                let
                    clearedModel =
                        { model
                            | armedShortcut = Nothing
                            , armedShortcutInputs = Dict.empty
                            , voiceTargetShortcutField = Nothing
                        }
                in
                if isBatchModeActive clearedModel then
                    submitStagedBatch clearedModel

                else if not (List.isEmpty clearedModel.stagedFiles) then
                    ( { clearedModel | preparingChatFiles = True, errorBanner = Nothing }
                    , stagedFileAction
                        (Encode.object
                            [ ( "action", Encode.string "prepare_for_chat" )
                            , ( "ids", Encode.list (Encode.string << .id) clearedModel.stagedFiles )
                            , ( "draft", Encode.string clearedModel.draft )
                            ]
                        )
                    )

                else
                    let
                        ( nextModel, cmd ) =
                            sendUserMessage clearedModel.draft clearedModel
                    in
                    ( nextModel
                    , Cmd.batch
                        [ cmd
                        , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                        ]
                    )


sendUserMessage : String -> Model -> ( Model, Cmd Msg )
sendUserMessage rawText model =
    let
        t =
            activeTranslations model

        trimmed =
            String.trim rawText

        photos =
            model.pendingPhotos

        effectiveContent =
            if String.isEmpty trimmed && not (List.isEmpty photos) then
                defaultPhotoPromptFor model

            else
                trimmed
    in
    if String.isEmpty trimmed && List.isEmpty photos then
        ( model, Cmd.none )

    else if isBusy model then
        let
            queuedItem =
                { id = model.nextMsgId
                , text = effectiveContent
                , photos = photos
                }

            updated =
                updateActiveQueuedPrompts (\list -> list ++ [ queuedItem ])
                    { model
                        | nextMsgId = model.nextMsgId + 1
                        , draft = ""
                        , pendingPhotos = []
                        , statusNotice = Just t.queuedNextPromptNotice
                    }
        in
        ( updated, persist updated )

    else
        sendPreparedPrompt True effectiveContent photos model


sendPreparedPrompt : Bool -> String -> List AttachedPhoto -> Model -> ( Model, Cmd Msg )
sendPreparedPrompt forceScroll effectiveContent photos model =
    let
        photoUrls =
            List.map .dataUrl photos

        photoRefs =
            List.filterMap
                (\p ->
                    if String.isEmpty p.storageKey then
                        Nothing

                    else
                        Just { name = p.name, format = p.format, storageKey = p.storageKey }
                )
                photos

        userMsg =
            { id = model.nextMsgId
            , role = UserRole
            , content = effectiveContent
            , reasoning = ""
            , stats = Nothing
            , toolCalls = []
            , toolCallId = Nothing
            , toolName = Nothing
            , toolOk = True
            , toolRenderedWith = ""
            , toolElapsedMs = 0
            , images = photoUrls
            , generatedFiles = []
            , photoRefs = photoRefs
            , batchId = Nothing
            , cancelled = False
            , thinkingMs = 0
            , model = Nothing
            }

        assistantMsg =
            emptyAssistantMessage (model.nextMsgId + 1)

        updatedConvs =
            List.map
                (\conv ->
                    if conv.id == model.activeId then
                        let
                            newTitle =
                                if List.isEmpty conv.messages then
                                    truncateTitle effectiveContent

                                else
                                    conv.title
                        in
                        { conv
                            | title = newTitle
                            , messages = conv.messages ++ [ userMsg, assistantMsg ]
                            , updatedAt = model.nowMs
                        }

                    else
                        conv
                )
                model.conversations

        updatedModel =
            { model
                | conversations = updatedConvs
                , nextMsgId = model.nextMsgId + 2
                , draft = ""
                , pendingPhotos = []
                , streaming = True
                , runningTool = Nothing
                , toolQueue = []
                , pendingApproval = Nothing
                , toolRound = 0
                , lastUserPrompt = effectiveContent
                , errorBanner = Nothing
                , statusNotice = Nothing
                , lastDeletedChat = Nothing
                , copiedBlockId = Nothing
                , editingMessageId = Nothing
                , editingMessageText = ""
                , openMsgMenuId = Nothing
                , modelPickerOpen = False
                , showScrollToBottom =
                    if forceScroll then
                        False

                    else
                        model.showScrollToBottom
            }
    in
    launchAssistantStream forceScroll assistantMsg.id updatedModel


popAndSendNextQueued : Model -> ( Model, Cmd Msg )
popAndSendNextQueued model =
    case (activeConversation model).queuedPrompts of
        [] ->
            ( model, Cmd.none )

        queued ->
            let
                mergedText =
                    queued
                        |> List.map (.text >> String.trim)
                        |> List.filter (not << String.isEmpty)
                        |> String.join "\n\n"

                mergedPhotos =
                    List.concatMap .photos queued

                dequeuedModel =
                    updateActiveQueuedPrompts (always []) model
                        |> (\m -> { m | editingQueuedId = Nothing, editingQueuedText = "" })
            in
            sendPreparedPrompt False mergedText mergedPhotos dequeuedModel


maybeRunNextQueued : Model -> Cmd Msg -> ( Model, Cmd Msg )
maybeRunNextQueued model baseCmd =
    if not (isBusy model) && not (List.isEmpty (activeConversation model).queuedPrompts) then
        let
            ( nextModel, nextCmd ) =
                popAndSendNextQueued model
        in
        ( nextModel, Cmd.batch [ baseCmd, nextCmd ] )

    else
        ( model, baseCmd )


launchAssistantStream : Bool -> Int -> Model -> ( Model, Cmd Msg )
launchAssistantStream forceScroll placeholderId model =
    let
        conv =
            activeConversation model

        rawActiveMessages =
            conv.messages
                |> List.filter (\m -> m.id /= placeholderId && not (isEmptyAbortedAssistant m))
                |> List.map (hydrateBatchMessageForPrompt model.batchesById)

        healthCtx =
            case model.health of
                HealthOk h ->
                    { modelName = h.model
                    , hasVision = h.vision
                    , useAsyncJobs = h.asyncJobs
                    , currentQDepth = h.queue.depth
                    , maybeMaxCtx = Just h.maxContextLen
                    }

                _ ->
                    { modelName = "rkllm"
                    , hasVision = False
                    , useAsyncJobs = False
                    , currentQDepth = 0
                    , maybeMaxCtx = Nothing
                    }

        useAsyncJobs =
            healthCtx.useAsyncJobs

        currentQDepth =
            healthCtx.currentQDepth

        maybeMaxCtx =
            healthCtx.maybeMaxCtx

        forceSynthesis =
            model.toolRound >= maxToolRounds

        enabledTools =
            if forceSynthesis then
                []

            else
                buildEnabledTools model

        packedResult =
            case ( model.settings.autoTrimContext, maybeMaxCtx ) of
                ( True, Just maxCtx ) ->
                    if maxCtx > 0 then
                        let
                            explicitMaxTok =
                                String.toInt (String.trim model.settings.maxTokens)
                                    |> Maybe.andThen
                                        (\n ->
                                            if n > 0 then
                                                Just n

                                            else
                                                Nothing
                                        )

                            reserve =
                                Maybe.withDefault (maxCtx // 4) explicitMaxTok
                                    |> clamp 512 (maxCtx // 3)

                            sysEst =
                                estimatePromptOverhead model + 96

                            msgBudget =
                                max 512 (maxCtx - reserve - sysEst)
                        in
                        packMessagesToBudget msgBudget rawActiveMessages

                    else
                        { messages = rawActiveMessages, compactedCount = 0, droppedCount = 0 }

                _ ->
                    { messages = rawActiveMessages, compactedCount = 0, droppedCount = 0 }

        activeMessages =
            packedResult.messages

        latestUserMsg =
            activeMessages
                |> List.reverse
                |> List.filter (\m -> m.role == UserRole)
                |> List.head

        latestUserHasImages =
            case latestUserMsg of
                Just m ->
                    not (List.isEmpty (List.filter isSafeDataImageUrl m.images))

                Nothing ->
                    False

        modelName =
            if latestUserHasImages && not healthCtx.hasVision then
                Maybe.withDefault healthCtx.modelName (preferredVisionModel model)

            else
                healthCtx.modelName

        targetHasVision =
            case model.health of
                HealthOk h ->
                    if modelName == h.model then
                        h.vision

                    else
                        allModelCapabilities model
                            |> List.any (\c -> c.id == modelName && c.vision)

                _ ->
                    False

        t =
            activeTranslations model

        trimNotice =
            case ( packedResult.compactedCount, packedResult.droppedCount ) of
                ( 0, 0 ) ->
                    model.statusNotice

                ( compacted, 0 ) ->
                    Just (t.contextPackedCompacted compacted)

                ( 0, dropped ) ->
                    Just (t.contextPackedTrimmed dropped)

                ( compacted, dropped ) ->
                    Just (t.contextPackedBoth compacted dropped)

        streamReq =
            encodeStreamRequest
                { model = modelName
                , promptCacheKey = conv.id
                , apiKey = effectiveApiKey model
                , settings = model.settings
                , messages = activeMessages
                , tools = enabledTools
                , attachedFiles = model.attachedFiles
                , includeImages = targetHasVision
                , maxOutputChars = maxToolOutputChars model
                , currentDateLabel = model.currentDateLabel
                , forceSynthesis = forceSynthesis
                , webSearchServices = enabledSearchServiceIds model
                , bookmarks = model.bookmarks
                }
    in
    if useAsyncJobs then
        let
            clientReqId =
                conv.id ++ "-" ++ String.fromInt placeholderId ++ "-" ++ String.fromInt model.nextConvSeq

            pending =
                { jobId = ""
                , messageId = placeholderId
                , status = "submitting"
                , queuePosition = Nothing
                , queueDepth = currentQDepth
                , seq = 0
                , clientRequestId = clientReqId
                , offline = False
                }

            maybeModelName =
                if String.isEmpty modelName then
                    Nothing

                else
                    Just modelName

            updatedModel =
                { model
                    | streaming = False
                    , nextConvSeq = model.nextConvSeq + 1
                    , statusNotice = trimNotice
                }
                    |> updateConvMessage conv.id placeholderId (\m -> { m | model = maybeModelName })
                    |> setConvPendingJob conv.id (Just pending)

            jobPayload =
                Encode.object
                    [ ( "convId", Encode.string conv.id )
                    , ( "messageId", Encode.int placeholderId )
                    , ( "clientRequestId", Encode.string clientReqId )
                    , ( "request", streamReq )
                    ]
        in
        ( updatedModel
        , Cmd.batch [ persist updatedModel, submitAsyncJob jobPayload, scrollBottom forceScroll ]
        )

    else
        let
            maybeModelName =
                if String.isEmpty modelName then
                    Nothing

                else
                    Just modelName

            updatedModel =
                { model | streaming = True, statusNotice = trimNotice }
                    |> updateConvMessage conv.id placeholderId (\m -> { m | model = maybeModelName })
        in
        ( updatedModel
        , Cmd.batch [ persist updatedModel, startStream streamReq, scrollBottom forceScroll ]
        )


applyServerToolTurn : String -> Int -> JobTurn -> Model -> ( Model, Int )
applyServerToolTurn convId seq turn model =
    case conversationById convId model |> Maybe.andThen .pendingJob of
        Nothing ->
            ( model, 0 )

        Just pj ->
            let
                currentMsgId =
                    pj.messageId

                toolMsgs =
                    List.indexedMap
                        (\i res ->
                            { id = model.nextMsgId + i
                            , role = ToolRole
                            , content = res.output
                            , reasoning = ""
                            , stats = Nothing
                            , toolCalls = []
                            , toolCallId =
                                if String.isEmpty res.callId then
                                    Nothing

                                else
                                    Just res.callId
                            , toolName =
                                if String.isEmpty res.name then
                                    Nothing

                                else
                                    Just res.name
                            , toolOk = res.ok
                            , toolRenderedWith = res.renderedWith
                            , toolElapsedMs = res.elapsedMs
                            , images = List.filter isSafePngDataUrl res.images
                            , generatedFiles =
                                List.filter
                                    (\f ->
                                        isSafeDataFileUrl f.dataUrl
                                            && not (String.isEmpty (sanitizeDownloadFilename f.name))
                                    )
                                    res.generatedFiles
                            , photoRefs = []
                            , batchId = Nothing
                            , cancelled = False
                            , thinkingMs = 0
                            , model = Nothing
                            }
                        )
                        turn.toolResults

                nextAssistantId =
                    model.nextMsgId + List.length toolMsgs

                activeModelTag =
                    case model.health of
                        HealthOk h ->
                            if String.isEmpty h.model then
                                Nothing

                            else
                                Just h.model

                        _ ->
                            Nothing

                nextAssistantBase =
                    emptyAssistantMessage nextAssistantId

                nextAssistantMsg =
                    { nextAssistantBase | model = activeModelTag }

                updatedModel =
                    { model
                        | conversations =
                            List.map
                                (\c ->
                                    if c.id == convId then
                                        let
                                            updatedMsgs =
                                                List.map
                                                    (\m ->
                                                        if m.id == currentMsgId then
                                                            { m
                                                                | content = turn.content
                                                                , reasoning = turn.reasoning
                                                                , toolCalls = turn.toolCalls
                                                                , stats = Just turn.stats
                                                            }

                                                        else
                                                            m
                                                    )
                                                    c.messages
                                                    ++ toolMsgs
                                                    ++ [ nextAssistantMsg ]

                                            updatedPj =
                                                Maybe.map
                                                    (\p ->
                                                        { p
                                                            | messageId = nextAssistantId
                                                            , seq = max p.seq seq
                                                            , status = "generating"
                                                            , queuePosition = Just 0
                                                            , offline = False
                                                        }
                                                    )
                                                    c.pendingJob
                                        in
                                        { c | messages = updatedMsgs, pendingJob = updatedPj }

                                    else
                                        c
                                )
                                model.conversations
                        , nextMsgId = nextAssistantId + 1
                        , toolRound =
                            if convId == model.activeId then
                                model.toolRound + 1

                            else
                                model.toolRound
                    }
            in
            ( updatedModel, nextAssistantId )


finishAsyncConversationTurn : String -> Int -> MessageStats -> Model -> ( Model, Cmd Msg )
finishAsyncConversationTurn convId msgId stats model =
    let
        withStats =
            model
                |> updateConvMessage convId msgId (\m -> { m | stats = Just stats })
                |> setConvPendingJob convId Nothing
                |> touchConvUpdatedAt convId

        ( updated, timerCmd ) =
            commitThinkingIfActive convId msgId withStats

        isActive =
            convId == updated.activeId
        t =
            activeTranslations updated
    in
    if isActive then
        let
            pendingCalls =
                lastAssistantToolCalls updated
        in
        if not (List.isEmpty pendingCalls) && updated.toolRound < maxToolRounds then
            let
                ( nextM, nextC ) =
                    processNextToolCall { updated | toolQueue = pendingCalls }
            in
            ( nextM, Cmd.batch [ timerCmd, nextC ] )

        else if not (List.isEmpty pendingCalls) && updated.toolRound >= maxToolRounds then
            let
                synthAssistant =
                    emptyAssistantMessage updated.nextMsgId

                synthConvs =
                    List.map
                        (\c ->
                            if c.id == updated.activeId then
                                { c | messages = c.messages ++ [ synthAssistant ] }

                            else
                                c
                        )
                        updated.conversations

                synthModel =
                    { updated
                        | conversations = synthConvs
                        , nextMsgId = updated.nextMsgId + 1
                        , statusNotice = Just (t.maxToolRoundsReached maxToolRounds)
                    }

                ( launchM, launchC ) =
                    launchAssistantStream False synthAssistant.id synthModel
            in
            ( launchM, Cmd.batch [ timerCmd, launchC ] )

        else
            let
                ( rbModel, rbCmd ) =
                    maybeAutoReadbackCmd updated
            in
            maybeRunNextQueued rbModel
                (Cmd.batch [ timerCmd, persist rbModel, fetchHealth (effectiveApiKey rbModel), scrollBottom False, rbCmd ])

    else
        let
            targetConv =
                conversationById convId updated

            title =
                targetConv
                    |> Maybe.map (conversationTitle t)
                    |> Maybe.withDefault t.backgroundChatFallback

            hasTools =
                targetConv
                    |> Maybe.map hasPendingToolCalls
                    |> Maybe.withDefault False

            noticeText =
                if hasTools then
                    t.toolCallReadyIn title

                else
                    t.replyReadyIn title

            finalModel =
                { updated | statusNotice = Just noticeText }
        in
        ( finalModel
        , Cmd.batch [ timerCmd, persist finalModel, fetchHealth (effectiveApiKey finalModel) ]
        )


handleJobEvent : Decode.Value -> Model -> ( Model, Cmd Msg )
handleJobEvent rawVal model =
    let
        t =
            activeTranslations model
    in
    case Decode.decodeValue jobEventDecoder rawVal of
        Ok (JobCreated ev) ->
            let
                nextPending =
                    { jobId = ev.jobId
                    , messageId = ev.messageId
                    , status = ev.status
                    , queuePosition = ev.queuePosition
                    , queueDepth = ev.queueDepth
                    , seq = ev.seq
                    , clientRequestId = ev.clientRequestId
                    , offline = False
                    }

                updated =
                    setConvPendingJob ev.convId (Just nextPending) model
            in
            ( updated, Cmd.batch [ persist updated, fetchHealth (effectiveApiKey updated) ] )

        Ok (JobSnapshot ev) ->
            let
                baseMsgId =
                    resolveJobMessageId ev.convId ev.messageId model

                existingTurnCount =
                    conversationById ev.convId model
                        |> Maybe.map (.messages >> countTurnsAfterLastUser baseMsgId)
                        |> Maybe.withDefault 0

                missingTurns =
                    List.drop existingTurnCount ev.turns

                ( modelWithTurns, targetMsgId ) =
                    List.foldl
                        (\turn ( accModel, _ ) ->
                            applyServerToolTurn ev.convId ev.seq turn accModel
                        )
                        ( model, baseMsgId )
                        missingTurns

                withMsg =
                    updateConvMessage ev.convId
                        targetMsgId
                        (\m ->
                            { m
                                | content = ev.content
                                , reasoning = ev.reasoning
                                , toolCalls = ev.toolCalls
                            }
                        )
                        modelWithTurns
            in
            if ev.status == "completed" then
                finishAsyncConversationTurn ev.convId targetMsgId ev.stats withMsg

            else if ev.status == "failed" then
                let
                    updated =
                        setConvPendingJob ev.convId Nothing withMsg
                            |> (\m ->
                                    { m
                                        | errorBanner = Just (Maybe.withDefault t.backgroundJobFailed ev.errorMessage)
                                        , statusNotice = Nothing
                                    }
                               )
                in
                ( updated, Cmd.batch [ persist updated, fetchHealth (effectiveApiKey updated) ] )

            else if ev.status == "cancelled" then
                let
                    updated =
                        withMsg
                            |> updateConvMessage ev.convId targetMsgId (\m -> { m | stats = Just ev.stats, cancelled = True })
                            |> setConvPendingJob ev.convId Nothing
                            |> (\m ->
                                    { m
                                        | toolQueue = []
                                        , pendingApproval = Nothing
                                        , statusNotice = Just t.generationStopped
                                    }
                               )
                in
                ( updated, Cmd.batch [ persist updated, fetchHealth (effectiveApiKey updated) ] )

            else
                let
                    updated =
                        updateConvPendingJob ev.convId
                            (\pj ->
                                { pj
                                    | jobId = ev.jobId
                                    , status = ev.status
                                    , queuePosition = ev.queuePosition
                                    , queueDepth = ev.queueDepth
                                    , seq = max pj.seq ev.seq
                                    , offline = False
                                }
                            )
                            withMsg
                in
                ( updated
                , Cmd.batch
                    [ persist updated
                    , if ev.convId == updated.activeId then
                        scrollBottom False

                      else
                        Cmd.none
                    ]
                )

        Ok (JobToolTurn ev) ->
            let
                ( updated, _ ) =
                    applyServerToolTurn ev.convId ev.seq ev.turn model
            in
            ( updated
            , Cmd.batch
                [ persist updated
                , if ev.convId == updated.activeId then
                    scrollBottom False

                  else
                    Cmd.none
                ]
            )

        Ok (JobStatus ev) ->
            let
                updated =
                    updateConvPendingJob ev.convId
                        (\pj ->
                            { pj
                                | status = ev.status
                                , queuePosition = ev.queuePosition
                                , queueDepth = ev.queueDepth
                                , seq = max pj.seq ev.seq
                                , offline = False
                            }
                        )
                        model
            in
            ( updated, Cmd.none )

        Ok (JobDelta ev) ->
            let
                targetMsgId =
                    resolveJobMessageId ev.convId ev.messageId model

                withDelta =
                    model
                        |> updateConvMessage ev.convId
                            targetMsgId
                            (\m ->
                                { m
                                    | content = m.content ++ ev.content
                                    , reasoning = m.reasoning ++ ev.reasoning
                                    , toolCalls = m.toolCalls ++ ev.toolCalls
                                }
                            )
                        |> updateConvPendingJob ev.convId
                            (\pj ->
                                { pj
                                    | status = "generating"
                                    , queuePosition = Just 0
                                    , seq = max pj.seq ev.seq
                                    , offline = False
                                }
                            )

                ( timerModel, timerCmd ) =
                    if ev.convId == withDelta.activeId then
                        if not (String.isEmpty ev.content) || not (List.isEmpty ev.toolCalls) then
                            commitThinkingIfActive ev.convId targetMsgId withDelta

                        else if not (String.isEmpty ev.reasoning) then
                            startThinkingIfNeeded targetMsgId withDelta

                        else
                            ( withDelta, Cmd.none )

                    else
                        ( withDelta, Cmd.none )
            in
            ( timerModel
            , Cmd.batch
                [ timerCmd
                , if ev.convId == timerModel.activeId then
                    scrollBottom False

                  else
                    Cmd.none
                ]
            )

        Ok (JobDone ev) ->
            let
                targetMsgId =
                    resolveJobMessageId ev.convId ev.messageId model
            in
            finishAsyncConversationTurn ev.convId targetMsgId ev.stats model

        Ok (JobCancelled ev) ->
            let
                targetMsgId =
                    resolveJobMessageId ev.convId ev.messageId model

                wasForced =
                    model.forceNextPrompt && ev.convId == model.activeId

                baseCancelled =
                    model
                        |> updateConvMessage ev.convId
                            targetMsgId
                            (\m ->
                                let
                                    existing =
                                        m.stats
                                            |> Maybe.withDefault
                                                { promptTokens = 0
                                                , cachedTokens = 0
                                                , completionTokens = 0
                                                , elapsedMs = ev.elapsedMs
                                                , queueMs = 0
                                                , prefillMs = 0
                                                , decodeMs = 0
                                                }
                                in
                                { m | stats = Just { existing | elapsedMs = ev.elapsedMs }, cancelled = True }
                            )
                        |> setConvPendingJob ev.convId Nothing
                        |> (\m ->
                                { m
                                    | toolQueue = []
                                    , pendingApproval = Nothing
                                    , forceNextPrompt =
                                        if wasForced then
                                            False

                                        else
                                            m.forceNextPrompt
                                    , statusNotice =
                                        if wasForced then
                                            Nothing

                                        else
                                            Just t.generationStopped
                                }
                           )

                ( updated, timerCmd ) =
                    commitThinkingIfActive ev.convId targetMsgId baseCancelled
            in
            if wasForced then
                let
                    ( nextModel, nextCmd ) =
                        popAndSendNextQueued updated
                in
                ( nextModel, Cmd.batch [ timerCmd, persist nextModel, fetchHealth (effectiveApiKey nextModel), nextCmd ] )

            else
                ( updated, Cmd.batch [ timerCmd, persist updated, fetchHealth (effectiveApiKey updated) ] )

        Ok (JobError ev) ->
            let
                localizedMsg =
                    localizePortError t ev.code ev.message

                ( updated, timerCmd ) =
                    clearThinkingTimer
                        (setConvPendingJob ev.convId Nothing model
                            |> (\m ->
                                    { m
                                        | toolQueue = []
                                        , pendingApproval = Nothing
                                        , forceNextPrompt = False
                                        , errorBanner = Just localizedMsg
                                        , statusNotice = Nothing
                                    }
                               )
                        )
            in
            ( updated, Cmd.batch [ timerCmd, persist updated, fetchHealth (effectiveApiKey updated) ] )

        Ok (JobDisconnected ev) ->
            let
                updated =
                    updateConvPendingJob ev.convId
                        (\pj -> { pj | offline = True })
                        model
            in
            ( updated, Cmd.none )

        Ok (JobMissing ev) ->
            let
                updated =
                    setConvPendingJob ev.convId Nothing model
                        |> (\m ->
                                { m
                                    | errorBanner = Just t.backgroundJobExpired
                                    , statusNotice = Nothing
                                }
                           )
            in
            ( updated, Cmd.batch [ persist updated, fetchHealth (effectiveApiKey updated) ] )

        Err _ ->
            ( model, Cmd.none )


processNextToolCall : Model -> ( Model, Cmd Msg )
processNextToolCall model =
    case model.toolQueue of
        [] ->
            -- All tool calls for this round completed; send tool outputs back to the model
            let
                assistantMsg =
                    emptyAssistantMessage model.nextMsgId

                updatedConvs =
                    List.map
                        (\conv ->
                            if conv.id == model.activeId then
                                { conv | messages = conv.messages ++ [ assistantMsg ] }

                            else
                                conv
                        )
                        model.conversations

                nextModel =
                    { model
                        | conversations = updatedConvs
                        , nextMsgId = model.nextMsgId + 1
                        , streaming = True
                        , toolRound = model.toolRound + 1
                        , statusNotice = Nothing
                    }
            in
            launchAssistantStream False assistantMsg.id nextModel

        nextCall :: rest ->
            let
                t =
                    activeTranslations model

                mRest =
                    { model | toolQueue = rest }

                enabledNames =
                    buildEnabledToolNames model

                rejectImmediately errText =
                    let
                        isSame =
                            mRest.lastToolError == Just ( nextCall.name, errText )

                        cnt =
                            if isSame then
                                mRest.consecutiveSameToolError + 1

                            else
                                1

                        withResult =
                            appendToolResultMessage
                                { callId = nextCall.id
                                , name = nextCall.name
                                , ok = False
                                , output = errText
                                , renderedWith = ""
                                , elapsedMs = 0
                                , images = []
                                , generatedFiles = []
                                }
                                { mRest
                                    | runningTool = Nothing
                                    , lastToolError = Just ( nextCall.name, errText )
                                    , consecutiveSameToolError = cnt
                                }
                    in
                    if cnt >= 3 then
                        let
                            stoppedModel =
                                { withResult
                                    | toolQueue = []
                                    , statusNotice = Just (t.stoppedRepeatedToolErrors 3)
                                }
                        in
                        maybeRunNextQueued stoppedModel
                            (Cmd.batch [ persist stoppedModel, fetchHealth (effectiveApiKey stoppedModel), scrollBottom False ])

                    else
                        continueAfterToolResult withResult
            in
            if not (List.member nextCall.name enabledNames) then
                let
                    availSuffix =
                        if List.isEmpty enabledNames then
                            ". No tools are currently enabled."

                        else
                            ". Available tools: " ++ String.join ", " enabledNames
                in
                rejectImmediately ("Tool '" ++ nextCall.name ++ "' is disabled or unavailable" ++ availSuffix)

            else if hasDuplicateToolCallInTurn nextCall (activeConversation model) then
                let
                    dupMsg =
                        if nextCall.name == "web_fetch" then
                            "Duplicate web_fetch blocked: you already fetched '"
                                ++ extractUrlArg nextCall.arguments
                                ++ "' in this turn (see result above). Copy a different URL verbatim from web_search, use web_browse to interact with page elements, or answer with the data you already have."

                        else if nextCall.name == "web_browse" then
                            "Duplicate web_browse blocked: you already browsed '"
                                ++ extractUrlArg nextCall.arguments
                                ++ "' with the same actions in this turn (see result above). Add or change 'actions' (e.g. chain 'fill' + 'press' Enter or 'click') using [Interactive elements], or answer with the data you already have."

                        else if nextCall.name == "web_search" then
                            "Duplicate web_search blocked: you already searched for \""
                                ++ extractQueryArg nextCall.arguments
                                ++ "\" in this turn (see results above). Refine the query or call web_fetch on one of the returned URLs verbatim."

                        else
                            "Duplicate tool call blocked: you already ran '"
                                ++ nextCall.name
                                ++ "' with identical arguments in this turn. Change your approach or answer with the existing result."
                in
                rejectImmediately dupMsg

            else if nextCall.name == "web_search" then
                let
                    queryText =
                        extractQueryArg nextCall.arguments
                in
                if model.settings.confirmWebFetch then
                    let
                        waiting =
                            { mRest
                                | pendingApproval =
                                    Just
                                        { call = nextCall
                                        , url = ""
                                        , query = queryText
                                        , actions = []
                                        }
                                , statusNotice = Just t.waitingWebSearchApproval
                            }
                    in
                    ( waiting, Cmd.batch [ persist waiting, scrollBottom False ] )

                else
                    let
                        running =
                            { mRest
                                | runningTool = Just nextCall
                                , statusNotice = Just (t.searchingWeb queryText)
                            }
                    in
                    ( running, Cmd.batch [ persist running, dispatchToolCall running nextCall, scrollBottom False ] )

            else if nextCall.name == "web_fetch" || nextCall.name == "web_browse" then
                let
                    isBrowse =
                        nextCall.name == "web_browse"

                    targetUrl =
                        extractUrlArg nextCall.arguments

                    actionSummaries =
                        if isBrowse then
                            extractActionsSummary nextCall.arguments

                        else
                            []

                    latestUserPromptText =
                        (activeConversation model).messages
                            |> List.reverse
                            |> List.filter (\m -> m.role == UserRole)
                            |> List.head
                            |> Maybe.map .content
                            |> Maybe.withDefault model.lastUserPrompt

                    userExplicitlyTypedUrl =
                        not isBrowse
                            && List.isEmpty actionSummaries
                            && not (String.isEmpty targetUrl)
                            && promptContainsExactUrl targetUrl latestUserPromptText
                in
                if model.settings.confirmWebFetch && not userExplicitlyTypedUrl then
                    let
                        waiting =
                            { mRest
                                | pendingApproval =
                                    Just
                                        { call = nextCall
                                        , url = targetUrl
                                        , query = ""
                                        , actions = actionSummaries
                                        }
                                , statusNotice =
                                    Just
                                        (if isBrowse then
                                            t.waitingWebBrowseApproval

                                         else
                                            t.waitingWebFetchApproval
                                        )
                            }
                    in
                    ( waiting, Cmd.batch [ persist waiting, scrollBottom False ] )

                else
                    let
                        running =
                            { mRest
                                | runningTool = Just nextCall
                                , statusNotice =
                                    Just
                                        (if isBrowse then
                                            t.browsingUrl targetUrl

                                         else
                                            t.fetchingUrl targetUrl
                                        )
                            }
                    in
                    ( running, Cmd.batch [ persist running, dispatchToolCall running nextCall, scrollBottom False ] )

            else
                let
                    label =
                        if nextCall.name == "run_python" then
                            t.runningPythonSandbox

                        else if nextCall.name == "create_pdf" then
                            t.creatingPdf

                        else if nextCall.name == "read_document" then
                            t.readingAttachedDoc

                        else if nextCall.name == "search_document" then
                            t.searchingAttachedDoc

                        else
                            t.runningGenericTool nextCall.name

                    running =
                        { mRest
                            | runningTool = Just nextCall
                            , statusNotice = Just label
                        }
                in
                ( running, Cmd.batch [ persist running, dispatchToolCall running nextCall, scrollBottom False ] )


continueAfterToolResult : Model -> ( Model, Cmd Msg )
continueAfterToolResult model =
    processNextToolCall model


appendToolResultMessage :
    { callId : String, name : String, ok : Bool, output : String, renderedWith : String, elapsedMs : Int, images : List String, generatedFiles : List GeneratedFile }
    -> Model
    -> Model
appendToolResultMessage res model =
    let
        toolMsg =
            { id = model.nextMsgId
            , role = ToolRole
            , content = res.output
            , reasoning = ""
            , stats = Nothing
            , toolCalls = []
            , toolCallId = Just res.callId
            , toolName = Just res.name
            , toolOk = res.ok
            , toolRenderedWith = res.renderedWith
            , toolElapsedMs = res.elapsedMs
            , images = res.images
            , generatedFiles = res.generatedFiles
            , photoRefs = []
            , batchId = Nothing
            , cancelled = False
            , thinkingMs = 0
            , model = Nothing
            }

        updatedConvs =
            List.map
                (\conv ->
                    if conv.id == model.activeId then
                        { conv | messages = conv.messages ++ [ toolMsg ] }

                    else
                        conv
                )
                model.conversations
    in
    { model
        | conversations = updatedConvs
        , nextMsgId = model.nextMsgId + 1
    }


handleChatMsg : Msg -> Model -> ( Model, Cmd Msg )
handleChatMsg msg model =
    let
        t =
            activeTranslations model
    in
    case msg of
        SendPrompt ->
            submitComposerPrompt model

        AbortGeneration ->
            let
                baseModel =
                    { model | forceNextPrompt = False }
            in
            case activePendingJob baseModel of
                Just pj ->
                    if String.isEmpty pj.jobId then
                        let
                            cleared =
                                setConvPendingJob baseModel.activeId Nothing baseModel
                                    |> (\m ->
                                            { m
                                                | toolQueue = []
                                                , pendingApproval = Nothing
                                                , statusNotice = Just t.cancelled
                                            }
                                       )
                        in
                        ( cleared, persist cleared )

                    else
                        ( { baseModel
                            | toolQueue = []
                            , pendingApproval = Nothing
                            , statusNotice = Just t.cancellingJob
                          }
                        , cancelJob
                            (Encode.object
                                [ ( "convId", Encode.string baseModel.activeId )
                                , ( "messageId", Encode.int pj.messageId )
                                , ( "jobId", Encode.string pj.jobId )
                                , ( "apiKey", Encode.string baseModel.settings.apiKey )
                                ]
                            )
                        )

                Nothing ->
                    if baseModel.streaming then
                        ( { baseModel
                            | toolQueue = []
                            , pendingApproval = Nothing
                          }
                        , abortStream ()
                        )

                    else if baseModel.runningTool /= Nothing then
                        ( { baseModel
                            | runningTool = Nothing
                            , toolQueue = []
                            , pendingApproval = Nothing
                            , statusNotice = Just t.toolStopped
                          }
                        , abortTool ()
                        )

                    else
                        ( { baseModel
                            | runningTool = Nothing
                            , toolQueue = []
                            , pendingApproval = Nothing
                            , statusNotice = Just t.cancelled
                          }
                        , Cmd.none
                        )

        RemoveQueuedPrompt qpId ->
            let
                updated =
                    updateActiveQueuedPrompts
                        (List.filter (\q -> q.id /= qpId))
                        model
                        |> (\m ->
                                if m.editingQueuedId == Just qpId then
                                    { m | editingQueuedId = Nothing, editingQueuedText = "" }

                                else
                                    m
                           )
            in
            ( updated, persist updated )

        StartEditQueuedPrompt qpId ->
            let
                maybeText =
                    (activeConversation model).queuedPrompts
                        |> List.filter (\q -> q.id == qpId)
                        |> List.head
                        |> Maybe.map .text
            in
            case maybeText of
                Just txt ->
                    ( { model | editingQueuedId = Just qpId, editingQueuedText = txt }, Cmd.none )

                Nothing ->
                    ( model, Cmd.none )

        UpdateEditQueuedText txt ->
            ( { model | editingQueuedText = txt }, Cmd.none )

        SaveEditQueuedPrompt ->
            case model.editingQueuedId of
                Just qpId ->
                    let
                        trimmed =
                            String.trim model.editingQueuedText

                        updated =
                            updateActiveQueuedPrompts
                                (\list ->
                                    if String.isEmpty trimmed then
                                        List.filter (\q -> q.id /= qpId) list

                                    else
                                        List.map
                                            (\q ->
                                                if q.id == qpId then
                                                    { q | text = trimmed }

                                                else
                                                    q
                                            )
                                            list
                                )
                                { model | editingQueuedId = Nothing, editingQueuedText = "" }
                    in
                    ( updated, persist updated )

                Nothing ->
                    ( model, Cmd.none )

        CancelEditQueuedPrompt ->
            ( { model | editingQueuedId = Nothing, editingQueuedText = "" }, Cmd.none )

        MoveQueuedPrompt qpId delta ->
            let
                reorder list =
                    let
                        indexed =
                            List.indexedMap Tuple.pair list

                        currentIdx =
                            indexed
                                |> List.filter (\( _, q ) -> q.id == qpId)
                                |> List.head
                                |> Maybe.map Tuple.first
                    in
                    case currentIdx of
                        Nothing ->
                            list

                        Just idx ->
                            let
                                targetIdx =
                                    clamp 0 (max 0 (List.length list - 1)) (idx + delta)
                            in
                            if targetIdx == idx then
                                list

                            else
                                case List.filter (\q -> q.id == qpId) list |> List.head of
                                    Nothing ->
                                        list

                                    Just target ->
                                        let
                                            without =
                                                List.filter (\q -> q.id /= qpId) list
                                        in
                                        List.take targetIdx without ++ [ target ] ++ List.drop targetIdx without

                updated =
                    updateActiveQueuedPrompts reorder model
            in
            ( updated, persist updated )

        ForceQueuedPrompt qpId ->
            let
                movedModel =
                    updateActiveQueuedPrompts (moveQueuedPromptToFront qpId)
                        { model | editingQueuedId = Nothing, editingQueuedText = "" }
            in
            if not (isBusy movedModel) then
                popAndSendNextQueued movedModel

            else
                case activePendingJob movedModel of
                    Just pj ->
                        if String.isEmpty pj.jobId then
                            setConvPendingJob movedModel.activeId Nothing movedModel
                                |> (\m -> { m | toolQueue = [], pendingApproval = Nothing, forceNextPrompt = False })
                                |> popAndSendNextQueued

                        else
                            ( { movedModel
                                | toolQueue = []
                                , pendingApproval = Nothing
                                , forceNextPrompt = True
                                , statusNotice = Just t.stoppingToSendQueued
                              }
                            , cancelJob
                                (Encode.object
                                    [ ( "convId", Encode.string movedModel.activeId )
                                    , ( "messageId", Encode.int pj.messageId )
                                    , ( "jobId", Encode.string pj.jobId )
                                    , ( "apiKey", Encode.string movedModel.settings.apiKey )
                                    ]
                                )
                            )

                    Nothing ->
                        if movedModel.streaming then
                            ( { movedModel
                                | toolQueue = []
                                , pendingApproval = Nothing
                                , forceNextPrompt = True
                                , statusNotice = Just t.stoppingToSendQueued
                              }
                            , abortStream ()
                            )

                        else if movedModel.runningTool /= Nothing || movedModel.pendingApproval /= Nothing then
                            let
                                stopped =
                                    { movedModel
                                        | runningTool = Nothing
                                        , toolQueue = []
                                        , pendingApproval = Nothing
                                        , forceNextPrompt = False
                                    }

                                ( sentModel, sentCmd ) =
                                    popAndSendNextQueued stopped
                            in
                            ( sentModel, Cmd.batch [ abortTool (), sentCmd ] )

                        else
                            ( movedModel, Cmd.none )

        JobEventReceived rawVal ->
            handleJobEvent rawVal model

        StreamEventReceived rawVal ->
            case Decode.decodeValue streamEventDecoder rawVal of
                Ok (ReasoningChunk chunk) ->
                    let
                        withChunk =
                            appendToLastAssistant (\m -> { m | reasoning = m.reasoning ++ chunk }) model

                        ( timerModel, timerCmd ) =
                            case lastAssistantId withChunk of
                                Just aid ->
                                    startThinkingIfNeeded aid withChunk

                                Nothing ->
                                    ( withChunk, Cmd.none )
                    in
                    ( timerModel, Cmd.batch [ scrollBottom False, timerCmd ] )

                Ok (ContentChunk chunk) ->
                    let
                        withChunk =
                            appendToLastAssistant (\m -> { m | content = m.content ++ chunk }) model

                        ( timerModel, timerCmd ) =
                            case lastAssistantId withChunk of
                                Just aid ->
                                    commitThinkingIfActive withChunk.activeId aid withChunk

                                Nothing ->
                                    ( withChunk, Cmd.none )
                    in
                    ( timerModel, Cmd.batch [ scrollBottom False, timerCmd ] )

                Ok (ToolCallChunk tc) ->
                    let
                        withChunk =
                            appendToLastAssistant
                                (\m -> { m | toolCalls = m.toolCalls ++ [ tc ] })
                                model

                        ( timerModel, timerCmd ) =
                            case lastAssistantId withChunk of
                                Just aid ->
                                    commitThinkingIfActive withChunk.activeId aid withChunk

                                Nothing ->
                                    ( withChunk, Cmd.none )
                    in
                    ( timerModel, Cmd.batch [ scrollBottom False, timerCmd ] )

                Ok (StreamDone stats _) ->
                    let
                        withStats =
                            model
                                |> appendToLastAssistant (\m -> { m | stats = Just stats })
                                |> (\m -> { m | streaming = False })
                                |> touchConvUpdatedAt model.activeId

                        ( updated, timerCmd ) =
                            case lastAssistantId withStats of
                                Just aid ->
                                    commitThinkingIfActive withStats.activeId aid withStats

                                Nothing ->
                                    clearThinkingTimer withStats

                        pendingCalls =
                            lastAssistantToolCalls updated
                    in
                    if not (List.isEmpty pendingCalls) && updated.toolRound < maxToolRounds then
                        let
                            ( nextM, nextC ) =
                                processNextToolCall { updated | toolQueue = pendingCalls }
                        in
                        ( nextM, Cmd.batch [ timerCmd, nextC ] )

                    else if not (List.isEmpty pendingCalls) && updated.toolRound >= maxToolRounds then
                        let
                            synthAssistant =
                                emptyAssistantMessage updated.nextMsgId

                            synthConvs =
                                List.map
                                    (\c ->
                                        if c.id == updated.activeId then
                                            { c | messages = c.messages ++ [ synthAssistant ] }

                                        else
                                            c
                                    )
                                    updated.conversations

                            synthModel =
                                { updated
                                    | conversations = synthConvs
                                    , nextMsgId = updated.nextMsgId + 1
                                    , statusNotice = Just (t.maxToolRoundsReached maxToolRounds)
                                }

                            ( launchM, launchC ) =
                                launchAssistantStream False synthAssistant.id synthModel
                        in
                        ( launchM, Cmd.batch [ timerCmd, launchC ] )

                    else
                        let
                            ( rbModel, rbCmd ) =
                                maybeAutoReadbackCmd updated
                        in
                        maybeRunNextQueued rbModel
                            (Cmd.batch [ timerCmd, persist rbModel, fetchHealth (effectiveApiKey rbModel), scrollBottom False, rbCmd ])

                Ok (StreamAborted elapsedMs) ->
                    let
                        wasForced =
                            model.forceNextPrompt

                        baseAborted =
                            model
                                |> appendToLastAssistant
                                    (\m ->
                                        let
                                            existing =
                                                m.stats
                                                    |> Maybe.withDefault
                                                        { promptTokens = 0
                                                        , cachedTokens = 0
                                                        , completionTokens = 0
                                                        , elapsedMs = elapsedMs
                                                        , queueMs = 0
                                                        , prefillMs = 0
                                                        , decodeMs = 0
                                                        }
                                        in
                                        { m | stats = Just { existing | elapsedMs = elapsedMs }, cancelled = True }
                                    )
                                |> (\m ->
                                        { m
                                            | streaming = False
                                            , toolQueue = []
                                            , pendingApproval = Nothing
                                            , forceNextPrompt = False
                                            , statusNotice =
                                                if wasForced then
                                                    Nothing

                                                else
                                                    Just t.generationStopped
                                        }
                                   )

                        ( updated, timerCmd ) =
                            case lastAssistantId baseAborted of
                                Just aid ->
                                    commitThinkingIfActive baseAborted.activeId aid baseAborted

                                Nothing ->
                                    clearThinkingTimer baseAborted
                    in
                    if wasForced then
                        let
                            ( nextModel, nextCmd ) =
                                popAndSendNextQueued updated
                        in
                        ( nextModel, Cmd.batch [ timerCmd, persist nextModel, fetchHealth (effectiveApiKey nextModel), nextCmd ] )

                    else
                        ( updated
                        , Cmd.batch [ timerCmd, persist updated, fetchHealth (effectiveApiKey updated) ]
                        )

                Ok (StreamError errCode errMsg) ->
                    let
                        localizedErr =
                            localizePortError t errCode errMsg

                        ( updated, timerCmd ) =
                            clearThinkingTimer
                                { model
                                    | streaming = False
                                    , toolQueue = []
                                    , pendingApproval = Nothing
                                    , forceNextPrompt = False
                                    , errorBanner = Just localizedErr
                                }
                    in
                    ( updated, Cmd.batch [ timerCmd, persist updated, fetchHealth (effectiveApiKey updated) ] )

                Err _ ->
                    ( model, Cmd.none )

        ApprovePendingTool ->
            case model.pendingApproval of
                Just pending ->
                    let
                        nextModel =
                            { model
                                | pendingApproval = Nothing
                                , runningTool = Just pending.call
                                , statusNotice = Just (t.runningToolName pending.call.name)
                            }
                    in
                    ( nextModel, dispatchToolCall nextModel pending.call )

                Nothing ->
                    ( model, Cmd.none )

        DenyPendingTool ->
            case model.pendingApproval of
                Just pending ->
                    let
                        deniedText =
                            if pending.call.name == "web_search" then
                                "User denied web_search for query: " ++ pending.query

                            else
                                "User denied web_fetch for URL: " ++ pending.url

                        withResult =
                            appendToolResultMessage
                                { callId = pending.call.id
                                , name = pending.call.name
                                , ok = False
                                , output = deniedText
                                , renderedWith = ""
                                , elapsedMs = 0
                                , images = []
                                , generatedFiles = []
                                }
                                { model | pendingApproval = Nothing }
                    in
                    continueAfterToolResult withResult

                Nothing ->
                    ( model, Cmd.none )

        ToolResultReceived rawVal ->
            case ( model.runningTool, Decode.decodeValue toolResultDecoder rawVal ) of
                ( Just activeCall, Ok res ) ->
                    if activeCall.id /= res.callId then
                        -- Ignore stale/aborted tool results from previous runs
                        ( model, Cmd.none )

                    else
                        let
                            safeImages =
                                List.filter isSafePngDataUrl res.images

                            safeFiles =
                                List.filter (\f -> isSafeDataFileUrl f.dataUrl && not (String.isEmpty f.name)) res.generatedFiles

                            ( nextLastErr, nextErrCount, annotatedOutput ) =
                                if res.ok then
                                    ( Nothing, 0, res.output )

                                else
                                    let
                                        isSame =
                                            model.lastToolError == Just ( activeCall.name, res.output )

                                        cnt =
                                            if isSame then
                                                model.consecutiveSameToolError + 1

                                            else
                                                1

                                        out =
                                            if cnt == 2 then
                                                res.output ++ "\n\n[Note: This exact error repeated. Change your approach or library instead of retrying the same code.]"

                                            else
                                                res.output
                                    in
                                    ( Just ( activeCall.name, res.output ), cnt, out )

                            withResult =
                                appendToolResultMessage
                                    { callId = res.callId
                                    , name = activeCall.name
                                    , ok = res.ok
                                    , output = annotatedOutput
                                    , renderedWith = String.trim res.renderedWith
                                    , elapsedMs = res.elapsedMs
                                    , images = safeImages
                                    , generatedFiles = safeFiles
                                    }
                                    { model
                                        | runningTool = Nothing
                                        , lastToolError = nextLastErr
                                        , consecutiveSameToolError = nextErrCount
                                    }
                        in
                        if nextErrCount >= 3 then
                            let
                                stoppedModel =
                                    { withResult
                                        | toolQueue = []
                                        , statusNotice = Just (t.stoppedRepeatedToolErrors 3)
                                    }
                            in
                            maybeRunNextQueued stoppedModel
                                (Cmd.batch [ persist stoppedModel, fetchHealth (effectiveApiKey stoppedModel), scrollBottom False ])

                        else
                            continueAfterToolResult withResult

                ( Just _, Err _ ) ->
                    ( { model | runningTool = Nothing }, Cmd.none )

                ( Nothing, _ ) ->
                    ( model, Cmd.none )

        NewChat ->
            if not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                let
                    newId =
                        "chat-" ++ String.fromInt model.nextConvSeq

                    baseConv =
                        newConversation newId

                    conv =
                        { baseConv | updatedAt = model.nowMs }

                    ( clearedModel, timerCmd ) =
                        clearThinkingTimer
                            { model
                                | conversations = conv :: model.conversations
                                , activeId = newId
                                , openTabIds = model.openTabIds ++ [ newId ]
                                , nextConvSeq = model.nextConvSeq + 1
                                , draft = ""
                                , armedShortcut = Nothing
                                , armedShortcutInputs = Dict.empty
                                , errorBanner = Nothing
                                , statusNotice = Nothing
                                , lastDeletedChat = Nothing
                                , sidebarOpen = False
                                , showScrollToBottom = False
                                , editingMessageId = Nothing
                                , editingMessageText = ""
                                , openMsgMenuId = Nothing
                                , modelPickerOpen = False
                                , composerToolsOpen = False
                                , toolRound = 0
                            }
                in
                ( clearedModel, Cmd.batch [ timerCmd, persist clearedModel, resetPythonSandbox () ] )

        RetryFromMessage targetMsgId ->
            let
                conv =
                    activeConversation model
            in
            if isBusy model then
                ( model, Cmd.none )

            else
                let
                    baseModel =
                        { model
                            | openMsgMenuId = Nothing
                            , editingMessageId = Nothing
                            , editingMessageText = ""
                        }

                    takeBefore tId msgs =
                        case msgs of
                            [] ->
                                []

                            m :: rest ->
                                if m.id == tId then
                                    []

                                else
                                    m :: takeBefore tId rest

                    countAssistantTurnsSinceLastUser msgs =
                        let
                            step m acc =
                                if m.role == UserRole then
                                    0

                                else if m.role == AssistantRole then
                                    acc + 1

                                else
                                    acc
                        in
                        List.foldl step 0 msgs

                    latestUserText msgs =
                        msgs
                            |> List.reverse
                            |> List.filter (\m -> m.role == UserRole)
                            |> List.head
                            |> Maybe.map .content
                            |> Maybe.withDefault model.lastUserPrompt
                in
                case List.head (List.filter (\m -> m.id == targetMsgId) conv.messages) of
                    Nothing ->
                        ( model, Cmd.none )

                    Just targetMsg ->
                        case targetMsg.role of
                            UserRole ->
                                let
                                    prefixMsgs =
                                        takeBefore targetMsgId conv.messages

                                    newUserMsg =
                                        { targetMsg | id = model.nextMsgId }

                                    newAssistantMsg =
                                        emptyAssistantMessage (model.nextMsgId + 1)

                                    updatedConvs =
                                        List.map
                                            (\c ->
                                                if c.id == model.activeId then
                                                    { c
                                                        | messages = prefixMsgs ++ [ newUserMsg, newAssistantMsg ]
                                                        , queuedPrompts = []
                                                    }

                                                else
                                                    c
                                            )
                                            model.conversations

                                    updatedModel =
                                        { baseModel
                                            | conversations = updatedConvs
                                            , nextMsgId = baseModel.nextMsgId + 2
                                            , streaming = True
                                            , runningTool = Nothing
                                            , toolQueue = []
                                            , pendingApproval = Nothing
                                            , toolRound = 0
                                            , lastUserPrompt = targetMsg.content
                                            , errorBanner = Nothing
                                            , statusNotice = Nothing
                                            , lastDeletedChat = Nothing
                                            , copiedBlockId = Nothing
                                            , lastToolError = Nothing
                                            , consecutiveSameToolError = 0
                                        }
                                in
                                launchAssistantStream True newAssistantMsg.id updatedModel

                            AssistantRole ->
                                let
                                    prefixMsgs =
                                        takeBefore targetMsgId conv.messages

                                    priorRounds =
                                        countAssistantTurnsSinceLastUser prefixMsgs

                                    newAssistantMsg =
                                        emptyAssistantMessage model.nextMsgId

                                    updatedConvs =
                                        List.map
                                            (\c ->
                                                if c.id == model.activeId then
                                                    { c
                                                        | messages = prefixMsgs ++ [ newAssistantMsg ]
                                                        , queuedPrompts = []
                                                    }

                                                else
                                                    c
                                            )
                                            model.conversations

                                    updatedModel =
                                        { baseModel
                                            | conversations = updatedConvs
                                            , nextMsgId = baseModel.nextMsgId + 1
                                            , streaming = True
                                            , runningTool = Nothing
                                            , toolQueue = []
                                            , pendingApproval = Nothing
                                            , toolRound = min priorRounds (max 0 (maxToolRounds - 1))
                                            , lastUserPrompt = latestUserText prefixMsgs
                                            , errorBanner = Nothing
                                            , statusNotice = Nothing
                                            , lastDeletedChat = Nothing
                                            , copiedBlockId = Nothing
                                            , lastToolError = Nothing
                                            , consecutiveSameToolError = 0
                                        }
                                in
                                launchAssistantStream True newAssistantMsg.id updatedModel

                            ToolRole ->
                                let
                                    prefixMsgs =
                                        takeBefore targetMsgId conv.messages

                                    maybeIssuingAssistant =
                                        prefixMsgs
                                            |> List.reverse
                                            |> List.filter (\m -> m.role == AssistantRole)
                                            |> List.head

                                    dropUntilMatch calls =
                                        case calls of
                                            [] ->
                                                []

                                            tc :: rest ->
                                                let
                                                    matchesId =
                                                        case targetMsg.toolCallId of
                                                            Just cid ->
                                                                not (String.isEmpty cid) && tc.id == cid

                                                            Nothing ->
                                                                False

                                                    matchesName =
                                                        case targetMsg.toolName of
                                                            Just tn ->
                                                                tc.name == tn

                                                            Nothing ->
                                                                False
                                                in
                                                if matchesId || (targetMsg.toolCallId == Nothing && matchesName) then
                                                    tc :: rest

                                                else
                                                    dropUntilMatch rest

                                    remainingCalls =
                                        case maybeIssuingAssistant of
                                            Just am ->
                                                dropUntilMatch am.toolCalls

                                            Nothing ->
                                                []
                                in
                                if not (List.isEmpty remainingCalls) then
                                    let
                                        priorRounds =
                                            case maybeIssuingAssistant of
                                                Just am ->
                                                    countAssistantTurnsSinceLastUser (takeBefore am.id prefixMsgs)

                                                Nothing ->
                                                    0

                                        updatedConvs =
                                            List.map
                                                (\c ->
                                                    if c.id == model.activeId then
                                                        { c
                                                            | messages = prefixMsgs
                                                            , queuedPrompts = []
                                                        }

                                                    else
                                                        c
                                                )
                                                model.conversations

                                        updatedModel =
                                            { model
                                                | conversations = updatedConvs
                                                , streaming = False
                                                , runningTool = Nothing
                                                , toolQueue = remainingCalls
                                                , pendingApproval = Nothing
                                                , toolRound = min priorRounds (max 0 (maxToolRounds - 1))
                                                , lastUserPrompt = latestUserText prefixMsgs
                                                , errorBanner = Nothing
                                                , statusNotice = Nothing
                                                , lastDeletedChat = Nothing
                                                , copiedBlockId = Nothing
                                                , lastToolError = Nothing
                                                , consecutiveSameToolError = 0
                                            }
                                    in
                                    processNextToolCall updatedModel

                                else
                                    case maybeIssuingAssistant of
                                        Just am ->
                                            let
                                                asstPrefix =
                                                    takeBefore am.id conv.messages

                                                priorRounds =
                                                    countAssistantTurnsSinceLastUser asstPrefix

                                                newAssistantMsg =
                                                    emptyAssistantMessage model.nextMsgId

                                                updatedConvs =
                                                    List.map
                                                        (\c ->
                                                            if c.id == model.activeId then
                                                                { c
                                                                    | messages = asstPrefix ++ [ newAssistantMsg ]
                                                                    , queuedPrompts = []
                                                                    , updatedAt = model.nowMs
                                                                }

                                                            else
                                                                c
                                                        )
                                                        model.conversations

                                                updatedModel =
                                                    { baseModel
                                                        | conversations = updatedConvs
                                                        , nextMsgId = baseModel.nextMsgId + 1
                                                        , streaming = True
                                                        , runningTool = Nothing
                                                        , toolQueue = []
                                                        , pendingApproval = Nothing
                                                        , toolRound = min priorRounds (max 0 (maxToolRounds - 1))
                                                        , lastUserPrompt = latestUserText asstPrefix
                                                        , errorBanner = Nothing
                                                        , statusNotice = Nothing
                                                        , lastDeletedChat = Nothing
                                                        , copiedBlockId = Nothing
                                                        , lastToolError = Nothing
                                                        , consecutiveSameToolError = 0
                                                    }
                                            in
                                            launchAssistantStream True newAssistantMsg.id updatedModel

                                        Nothing ->
                                            ( model, Cmd.none )

        ForkAtMessage forkMsgId ->
            if not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                let
                    conv =
                        activeConversation model

                    takeThrough targetId msgs =
                        case msgs of
                            [] ->
                                []

                            m :: rest ->
                                if m.id == targetId then
                                    [ m ]

                                else
                                    m :: takeThrough targetId rest

                    sliced =
                        takeThrough forkMsgId conv.messages
                in
                if List.isEmpty sliced then
                    ( model, Cmd.none )

                else
                    let
                        forkedMsgs =
                            List.indexedMap (\i m -> { m | id = model.nextMsgId + i }) sliced

                        newId =
                            "chat-" ++ String.fromInt model.nextConvSeq

                        newTitle =
                            if String.isEmpty (String.trim conv.title) then
                                ""

                            else
                                t.forkChatName (conversationTitle t conv)

                        newConv =
                            { id = newId
                            , title = newTitle
                            , messages = forkedMsgs
                            , pendingJob = Nothing
                            , queuedPrompts = []
                            , pinned = False
                            , updatedAt = model.nowMs
                            }

                        updated =
                            { model
                                | conversations = newConv :: model.conversations
                                , activeId = newId
                                , openTabIds = model.openTabIds ++ [ newId ]
                                , nextConvSeq = model.nextConvSeq + 1
                                , nextMsgId = model.nextMsgId + List.length forkedMsgs
                                , draft = ""
                                , pendingPhotos = []
                                , armedShortcut = Nothing
                                , armedShortcutInputs = Dict.empty
                                , errorBanner = Nothing
                                , statusNotice = Just t.forkedChatNotice
                                , lastDeletedChat = Nothing
                                , sidebarOpen = False
                                , editingMessageId = Nothing
                                , editingMessageText = ""
                                , openMsgMenuId = Nothing
                                , modelPickerOpen = False
                                , toolRound = 0
                                , copiedBlockId = Nothing
                            }
                    in
                    ( updated, Cmd.batch [ persist updated, scrollBottom False ] )

        StartEditUserMessage msgId content ->
            if isBusy model then
                ( model, Cmd.none )

            else
                ( { model
                    | editingMessageId = Just msgId
                    , editingMessageText = content
                    , openMsgMenuId = Nothing
                  }
                , Cmd.none
                )

        UpdateEditUserMessage txt ->
            ( { model | editingMessageText = txt }, Cmd.none )

        CancelEditUserMessage ->
            ( { model | editingMessageId = Nothing, editingMessageText = "" }, Cmd.none )

        SubmitEditUserMessage ->
            if isBusy model then
                ( model, Cmd.none )

            else
                case model.editingMessageId of
                    Nothing ->
                        ( model, Cmd.none )

                    Just targetMsgId ->
                        let
                            conv =
                                activeConversation model

                            takeBefore tId msgs =
                                case msgs of
                                    [] ->
                                        []

                                    m :: rest ->
                                        if m.id == tId then
                                            []

                                        else
                                            m :: takeBefore tId rest
                        in
                        case List.head (List.filter (\m -> m.id == targetMsgId && m.role == UserRole) conv.messages) of
                            Nothing ->
                                ( { model | editingMessageId = Nothing, editingMessageText = "" }, Cmd.none )

                            Just targetMsg ->
                                let
                                    trimmed =
                                        String.trim model.editingMessageText
                                in
                                if String.isEmpty trimmed && List.isEmpty targetMsg.images then
                                    ( model, Cmd.none )

                                else
                                    let
                                        prefixMsgs =
                                            takeBefore targetMsgId conv.messages

                                        editedUserMsg =
                                            { targetMsg | id = model.nextMsgId, content = trimmed }

                                        newAssistantMsg =
                                            emptyAssistantMessage (model.nextMsgId + 1)

                                        updatedConvs =
                                            List.map
                                                (\c ->
                                                    if c.id == model.activeId then
                                                        let
                                                            nextTitle =
                                                                if List.isEmpty prefixMsgs && not (String.isEmpty trimmed) then
                                                                    truncateTitle trimmed

                                                                else
                                                                    c.title
                                                        in
                                                        { c
                                                            | title = nextTitle
                                                            , messages = prefixMsgs ++ [ editedUserMsg, newAssistantMsg ]
                                                            , queuedPrompts = []
                                                            , updatedAt = model.nowMs
                                                        }

                                                    else
                                                        c
                                                )
                                                model.conversations

                                        updatedModel =
                                            { model
                                                | conversations = updatedConvs
                                                , nextMsgId = model.nextMsgId + 2
                                                , editingMessageId = Nothing
                                                , editingMessageText = ""
                                                , openMsgMenuId = Nothing
                                                , showScrollToBottom = False
                                                , streaming = True
                                                , runningTool = Nothing
                                                , toolQueue = []
                                                , pendingApproval = Nothing
                                                , toolRound = 0
                                                , lastUserPrompt = trimmed
                                                , errorBanner = Nothing
                                                , statusNotice = Nothing
                                                , lastDeletedChat = Nothing
                                                , copiedBlockId = Nothing
                                                , lastToolError = Nothing
                                                , consecutiveSameToolError = 0
                                            }
                                    in
                                    launchAssistantStream True newAssistantMsg.id updatedModel

        TrimConversationContext ->
            if isBusy model then
                ( model, Cmd.none )

            else
                let
                    conv =
                        activeConversation model

                    targetBudget =
                        case model.health of
                            HealthOk h ->
                                max 512 ((h.maxContextLen * 55) // 100)

                            _ ->
                                4096

                    ( trimmedMsgs, droppedCount ) =
                        trimConversationInPlace targetBudget conv.messages
                in
                if droppedCount <= 0 then
                    ( { model | statusNotice = Just t.nothingOlderToTrim }, Cmd.none )

                else
                    let
                        updated =
                            { model
                                | conversations =
                                    List.map
                                        (\c ->
                                            if c.id == conv.id then
                                                { c | messages = trimmedMsgs }

                                            else
                                                c
                                        )
                                        model.conversations
                                , errorBanner = Nothing
                                , statusNotice = Just (t.trimmedOlderMessages droppedCount)
                            }
                    in
                    ( updated, persist updated )

        ToggleAllowAllTools ->
            let
                allowAll =
                    not (isAllowAllTools model)

                ( updated, saveCmd ) =
                    updateSettings
                        (\s -> { s | confirmWebFetch = not allowAll })
                        model
            in
            if allowAll then
                case updated.pendingApproval of
                    Just pending ->
                        let
                            running =
                                { updated
                                    | pendingApproval = Nothing
                                    , runningTool = Just pending.call
                                    , statusNotice = Just (t.runningToolName pending.call.name)
                                }
                        in
                        ( running, Cmd.batch [ saveCmd, dispatchToolCall running pending.call ] )

                    Nothing ->
                        ( updated, saveCmd )

            else
                ( updated, saveCmd )


        _ ->
            ( model, Cmd.none )
