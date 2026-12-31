module Update exposing (update)

import Api exposing (attachPendingJobsCmd, clearThinkingTimer, fetchBookmarksCmd, fetchHealth, fetchSharedShortcutsCmd, persist, postClearKvCache, postSelectModel, showToast, updateSettings)
import Codec exposing (attachedFileDecoder, attachedPhotoDecoder, encodeTranscriptExport, healthPollDecoder, persistedStateDecoder, preparedChatFilesDecoder, pyodideAvailableDecoder, skippedFileDecoder, stagedFileDecoder)
import Dict
import I18n
import Json.Decode as Decode
import Json.Encode as Encode
import Msg exposing (Msg(..))
import Ports exposing (attachJob, audioAction, batchAction, copyText, downloadContent, downloadTranscript, fetchPyodideAvailable, pickFiles, pickPhotos, removeBinaryFile, resetPythonSandbox, scrollBottom, smoothScrollBottom, stagedFileAction)
import Set
import State exposing (activeConversation, activeLang, activeTranslations, allModelCapabilities, canSwitchChat, conversationById, conversationTitle, defaultBatchLanguageFor, effectiveApiKey, effectiveSearchServices, inferPresetForStaged, isAnyConvPending, isBusy, lastAssistantToolCalls, newConversation, preferredVisionModel, serverCaps, touchConvUpdatedAt)
import Tools exposing (isSafeDataImageUrl, sanitizeDownloadFilename)
import Types exposing (..)
import Update.Audio
import Update.Batch exposing (attachActiveConversationBatchesCmd, submitUrlDigestBatch)
import Update.Chat exposing (maybeRunNextQueued, processNextToolCall, sendUserMessage)
import Update.Shortcuts


applyPrivateMode : String -> Model -> ( Model, Cmd Msg )
applyPrivateMode rawMode m =
    let
        norm =
            if rawMode == "bookmarks" || rawMode == "no_web" then
                rawMode

            else
                "off"

        ( updated, saveCmd ) =
            updateSettings (\s -> { s | privateMode = norm }) m

        bmCmd =
            if norm == "bookmarks" && List.isEmpty updated.bookmarks && not updated.bookmarksLoading then
                fetchBookmarksCmd (effectiveApiKey updated)

            else
                Cmd.none
    in
    ( updated, Cmd.batch [ saveCmd, bmCmd ] )


update : Msg -> Model -> ( Model, Cmd Msg )
update msg model =
    let
        t =
            activeTranslations model
    in
    case msg of
        GotHealth (Ok info) ->
            let
                nextModel =
                    { model | health = HealthOk info }

                pyCmd =
                    if info.pyodide && model.pyodidePackages == Nothing then
                        fetchPyodideAvailable (effectiveApiKey nextModel)

                    else
                        Cmd.none

                bmCmd =
                    if info.bookmarks && not model.bookmarksLoading && (List.isEmpty model.bookmarks || info.bookmarksCount /= List.length model.bookmarks) then
                        fetchBookmarksCmd (effectiveApiKey nextModel)

                    else
                        Cmd.none

                scCmd =
                    if info.shortcuts && not model.sharedShortcutsLoading && (List.isEmpty model.sharedShortcuts || info.shortcutsCount /= List.length model.sharedShortcuts) then
                        fetchSharedShortcutsCmd (effectiveApiKey nextModel)

                    else
                        Cmd.none
            in
            ( nextModel, Cmd.batch [ pyCmd, bmCmd, scCmd ] )

        GotHealth (Err _) ->
            ( { model | health = HealthError HealthDisconnected }, Cmd.none )

        GotPyodideAvailable rawVal ->
            case Decode.decodeValue pyodideAvailableDecoder rawVal of
                Ok pkgs ->
                    ( { model | pyodidePackages = Just pkgs }, Cmd.none )

                Err _ ->
                    ( model, Cmd.none )

        HealthPolled rawVal ->
            case Decode.decodeValue healthPollDecoder rawVal of
                Ok (Just info) ->
                    let
                        nextModel =
                            { model | health = HealthOk info }

                        pyCmd =
                            if info.pyodide && model.pyodidePackages == Nothing then
                                fetchPyodideAvailable (effectiveApiKey nextModel)

                            else
                                Cmd.none

                        bmCmd =
                            if info.bookmarks && not model.bookmarksLoading && info.bookmarksCount /= List.length model.bookmarks then
                                fetchBookmarksCmd (effectiveApiKey nextModel)

                            else
                                Cmd.none

                        scCmd =
                            if info.shortcuts && not model.sharedShortcutsLoading && info.shortcutsCount /= List.length model.sharedShortcuts then
                                fetchSharedShortcutsCmd (effectiveApiKey nextModel)

                            else
                                Cmd.none
                    in
                    ( nextModel, Cmd.batch [ pyCmd, bmCmd, scCmd ] )

                Ok Nothing ->
                    ( { model | health = HealthError HealthOffline }, Cmd.none )

                Err _ ->
                    ( model, Cmd.none )

        BrowserReconnected ->
            ( model, Cmd.batch (fetchHealth (effectiveApiKey model) :: attachPendingJobsCmd model ++ attachActiveConversationBatchesCmd model) )

        RefreshHealth ->
            ( model, Cmd.batch (fetchHealth (effectiveApiKey model) :: attachPendingJobsCmd model ++ attachActiveConversationBatchesCmd model) )

        ToggleQueuePanel ->
            let
                opening =
                    not model.queuePanelOpen
            in
            ( { model
                | queuePanelOpen = opening
                , sidebarOpen =
                    if opening then
                        False

                    else
                        model.sidebarOpen
                , modelPickerOpen = False
                , openMsgMenuId = Nothing
              }
            , fetchHealth (effectiveApiKey model)
            )

        CloseQueuePanel ->
            ( { model | queuePanelOpen = False }, Cmd.none )

        SelectModel targetModel ->
            let
                currentModel =
                    case model.health of
                        HealthOk h ->
                            h.model

                        _ ->
                            ""
            in
            if isBusy model || String.isEmpty (String.trim targetModel) || targetModel == currentModel then
                ( { model | modelPickerOpen = False }, Cmd.none )

            else
                ( { model
                    | switchingModel = Just targetModel
                    , modelPickerOpen = False
                    , errorBanner = Nothing
                    , statusNotice = Just (t.loadingModelOnNpu targetModel)
                  }
                , postSelectModel (effectiveApiKey model) targetModel
                )

        GotSwitchModel (Ok info) ->
            let
                nextPhotos =
                    if info.vision then
                        model.pendingPhotos

                    else
                        []

                ( toastModel, toastCmd ) =
                    showToast (t.switchedToModel info.model)
                        { model
                            | health = HealthOk info
                            , switchingModel = Nothing
                            , pendingPhotos = nextPhotos
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                        }
            in
            ( toastModel, toastCmd )

        GotSwitchModel (Err _) ->
            ( { model
                | switchingModel = Nothing
                , errorBanner = Just t.failedSwitchModel
                , statusNotice = Nothing
              }
            , fetchHealth (effectiveApiKey model)
            )

        UpdateDraft val ->
            let
                ( nextArmed, nextInputs ) =
                    if String.isEmpty (String.trim val) then
                        ( Nothing, Dict.empty )

                    else
                        ( model.armedShortcut, model.armedShortcutInputs )
            in
            ( { model | draft = val, armedShortcut = nextArmed, armedShortcutInputs = nextInputs }, Cmd.none )

        ClickShortcut _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        ClearArmedShortcut ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateArmedShortcutInput _ _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        ToggleShortcutVoiceInput _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        SubmitArmedShortcut ->
            Update.Shortcuts.handleShortcutMsg msg model

        ToggleShortcutsEditMode ->
            Update.Shortcuts.handleShortcutMsg msg model

        OpenCreateShortcutModal ->
            Update.Shortcuts.handleShortcutMsg msg model

        OpenEditShortcutModal _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        OpenEditSharedShortcutModal _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        PinCatalogShortcut _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UnpinShortcut _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        MoveShortcut _ _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        DeleteSharedShortcut _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        RefreshSharedShortcuts ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotSharedShortcuts _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotSavedShortcut _ _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotDeletedShortcut _ _ _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotShortcutUseRecorded _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutCatalogQuery _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        ToggleShortcutCatalog ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalTitle _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalPrompt _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalReq _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalTags _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        ToggleShortcutModalPin ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutRefineText _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        CloseShortcutModal ->
            Update.Shortcuts.handleShortcutMsg msg model

        SaveShortcutModal ->
            Update.Shortcuts.handleShortcutMsg msg model

        StartCompressShortcut ->
            Update.Shortcuts.handleShortcutMsg msg model

        RefineCompressShortcut ->
            Update.Shortcuts.handleShortcutMsg msg model

        ShortcutCompressedReceived _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        ToggleShortcutModalBookmark ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalBookmarkUrl _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalBookmarkTitle _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalBookmarkDesc _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateShortcutModalBookmarkTags _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        RefreshBookmarks ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotBookmarks _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateBookmarkSearchQuery _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        OpenCreateBookmarkModal ->
            Update.Shortcuts.handleShortcutMsg msg model

        OpenEditBookmarkModal _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        StartBookmarkService ->
            Update.Shortcuts.handleShortcutMsg msg model

        CloseBookmarkModal ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateBookmarkModalUrl _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateBookmarkModalTitle _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateBookmarkModalDesc _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        UpdateBookmarkModalTags _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        SaveBookmarkModal ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotSavedBookmark _ _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        DeleteBookmark _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        GotDeletedBookmark _ _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        BookmarkExtractedReceived _ ->
            Update.Shortcuts.handleShortcutMsg msg model

        SendPrompt ->
            Update.Chat.handleChatMsg msg model

        AbortGeneration ->
            Update.Chat.handleChatMsg msg model

        RemoveQueuedPrompt _ ->
            Update.Chat.handleChatMsg msg model

        StartEditQueuedPrompt _ ->
            Update.Chat.handleChatMsg msg model

        UpdateEditQueuedText _ ->
            Update.Chat.handleChatMsg msg model

        SaveEditQueuedPrompt ->
            Update.Chat.handleChatMsg msg model

        CancelEditQueuedPrompt ->
            Update.Chat.handleChatMsg msg model

        MoveQueuedPrompt _ _ ->
            Update.Chat.handleChatMsg msg model

        ForceQueuedPrompt _ ->
            Update.Chat.handleChatMsg msg model

        JobEventReceived _ ->
            Update.Chat.handleChatMsg msg model

        StreamEventReceived _ ->
            Update.Chat.handleChatMsg msg model

        ApprovePendingTool ->
            Update.Chat.handleChatMsg msg model

        DenyPendingTool ->
            Update.Chat.handleChatMsg msg model

        ToolResultReceived _ ->
            Update.Chat.handleChatMsg msg model

        PickFiles ->
            ( { model | composerToolsOpen = False }, pickFiles () )

        FilesAttached rawVal ->
            case Decode.decodeValue (Decode.list attachedFileDecoder) rawVal of
                Ok newFiles ->
                    let
                        newNames =
                            List.map .name newFiles

                        kept =
                            List.filter (\f -> not (List.member f.name newNames)) model.attachedFiles

                        merged =
                            kept ++ newFiles
                    in
                    ( { model
                        | attachedFiles = merged
                        , statusNotice = Just (t.attachedLocalFiles (List.length newFiles))
                      }
                    , Cmd.none
                    )

                Err _ ->
                    ( model, Cmd.none )

        FilesSkipped rawVal ->
            case Decode.decodeValue (Decode.list skippedFileDecoder) rawVal of
                Ok skippedItems ->
                    if List.isEmpty skippedItems then
                        ( model, Cmd.none )

                    else
                        let
                            formatted =
                                List.map (\( fname, reason ) -> t.formatSkippedFile fname reason) skippedItems
                        in
                        ( { model
                            | errorBanner = Just (t.skippedAttachments formatted)
                          }
                        , Cmd.none
                        )

                Err _ ->
                    ( model, Cmd.none )

        RemoveAttachedFile fname ->
            ( { model | attachedFiles = List.filter (\f -> f.name /= fname) model.attachedFiles }
            , removeBinaryFile fname
            )

        PickPhotos ->
            ( { model | composerToolsOpen = False }, pickPhotos () )

        PhotosAttached rawVal ->
            case Decode.decodeValue (Decode.list attachedPhotoDecoder) rawVal of
                Ok newPhotos ->
                    let
                        activeModel =
                            case model.health of
                                HealthOk h ->
                                    h.model

                                _ ->
                                    ""

                        maybeVisionModel =
                            preferredVisionModel model

                        safePhotos =
                            List.filter (\p -> isSafeDataImageUrl p.dataUrl) newPhotos

                        merged =
                            List.take 4 (model.pendingPhotos ++ safePhotos)
                    in
                    case maybeVisionModel of
                        Nothing ->
                            ( { model
                                | errorBanner = Just t.visionUnavailableError
                              }
                            , Cmd.none
                            )

                        Just visionModelId ->
                            if List.isEmpty safePhotos then
                                ( model, Cmd.none )

                            else if visionModelId /= activeModel && not (isBusy model) && model.switchingModel == Nothing then
                                ( { model
                                    | pendingPhotos = merged
                                    , switchingModel = Just visionModelId
                                    , errorBanner = Nothing
                                    , statusNotice = Just (t.loadingModelOnNpu visionModelId)
                                  }
                                , postSelectModel (effectiveApiKey model) visionModelId
                                )

                            else
                                ( { model
                                    | pendingPhotos = merged
                                    , errorBanner = Nothing
                                    , statusNotice = Just (t.attachedPhotosNotice (List.length merged))
                                  }
                                , Cmd.none
                                )

                Err _ ->
                    ( model, Cmd.none )

        RemovePendingPhoto idx ->
            let
                remaining =
                    model.pendingPhotos
                        |> List.indexedMap Tuple.pair
                        |> List.filter (\( i, _ ) -> i /= idx)
                        |> List.map Tuple.second
            in
            ( { model | pendingPhotos = remaining }, Cmd.none )

        StagedFilesAdded rawVal ->
            case Decode.decodeValue (Decode.list stagedFileDecoder) rawVal of
                Ok newFiles ->
                    if List.isEmpty newFiles then
                        ( model, Cmd.none )

                    else
                        let
                            merged =
                                model.stagedFiles ++ newFiles

                            bf =
                                model.batchForm

                            inferredPreset =
                                if bf.presetTouched then
                                    bf.preset

                                else
                                    inferPresetForStaged merged

                            nextBf =
                                { bf
                                    | preset = inferredPreset
                                }
                        in
                        ( { model
                            | stagedFiles = merged
                            , batchForm = nextBf
                            , errorBanner = Nothing
                          }
                        , Cmd.none
                        )

                Err _ ->
                    ( model, Cmd.none )

        ChatFilesPrepared rawVal ->
            case Decode.decodeValue preparedChatFilesDecoder rawVal of
                Ok res ->
                    let
                        visionReady =
                            preferredVisionModel model /= Nothing

                        safePhotos =
                            if visionReady then
                                List.filter (\p -> isSafeDataImageUrl p.dataUrl) res.photos

                            else
                                []

                        newFileNames =
                            List.map .name res.files

                        keptFiles =
                            List.filter (\f -> not (List.member f.name newFileNames)) model.attachedFiles

                        mergedFiles =
                            keptFiles ++ res.files

                        skipErr =
                            if not (List.isEmpty res.photos) && not visionReady then
                                Just t.visionUnavailableError

                            else if not (List.isEmpty res.skipped) then
                                Just (t.skippedAttachments (List.map (\( fname, reason ) -> t.formatSkippedFile fname reason) res.skipped))

                            else
                                Nothing

                        bf =
                            model.batchForm

                        clearedModel =
                            { model
                                | stagedFiles = []
                                , preparingChatFiles = False
                                , attachedFiles = mergedFiles
                                , pendingPhotos = List.take 4 (model.pendingPhotos ++ safePhotos)
                                , batchForm = { bf | modeOverride = Nothing, presetTouched = False, moreOpen = False }
                                , errorBanner = skipErr
                            }

                        hasDraftOrPhoto =
                            not (String.isEmpty (String.trim res.draft)) || not (List.isEmpty clearedModel.pendingPhotos)
                    in
                    if hasDraftOrPhoto then
                        sendUserMessage res.draft clearedModel

                    else
                        let
                            notice =
                                if not (List.isEmpty res.files) then
                                    Just (t.attachedLocalFiles (List.length res.files))

                                else
                                    clearedModel.statusNotice
                        in
                        ( { clearedModel | statusNotice = notice }, Cmd.none )

                Err _ ->
                    ( { model | preparingChatFiles = False }, Cmd.none )

        RemoveStagedFile fid ->
            let
                remaining =
                    List.filter (\f -> f.id /= fid) model.stagedFiles

                bf =
                    model.batchForm

                nextBf =
                    if List.isEmpty remaining then
                        { bf | modeOverride = Nothing, presetTouched = False, moreOpen = False }

                    else if bf.presetTouched then
                        bf

                    else
                        { bf | preset = inferPresetForStaged remaining }
            in
            ( { model | stagedFiles = remaining, batchForm = nextBf }
            , stagedFileAction
                (Encode.object
                    [ ( "action", Encode.string "remove" )
                    , ( "id", Encode.string fid )
                    ]
                )
            )

        ClearStagedFiles ->
            let
                bf =
                    model.batchForm
            in
            ( { model
                | stagedFiles = []
                , batchForm = { bf | modeOverride = Nothing, presetTouched = False, moreOpen = False }
              }
            , stagedFileAction (Encode.object [ ( "action", Encode.string "clear" ) ])
            )

        SetComposerBatchMode _ ->
            Update.Batch.handleBatchMsg msg model

        ToggleBatchMoreOptions ->
            Update.Batch.handleBatchMsg msg model

        SubmitUrlBatch ->
            Update.Batch.handleBatchMsg msg model

        OpenBatchInChat _ ->
            Update.Batch.handleBatchMsg msg model

        ToggleBatchItemsExpanded _ ->
            Update.Batch.handleBatchMsg msg model

        DownloadBatchItemMetadata _ _ _ ->
            Update.Batch.handleBatchMsg msg model

        DownloadBatchItemInput _ _ _ ->
            Update.Batch.handleBatchMsg msg model

        DownloadChatPhotoMetadata storageKey description ->
            ( { model | statusNotice = Just (t.batchDownloadingExport "image"), openMsgMenuId = Nothing }
            , stagedFileAction
                (Encode.object
                    [ ( "action", Encode.string "embed_chat_image_metadata" )
                    , ( "storageKey", Encode.string storageKey )
                    , ( "description", Encode.string description )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        DownloadRawOutput filename mime content ->
            ( { model | statusNotice = Just (t.batchExportedNotice filename), openMsgMenuId = Nothing }
            , downloadContent
                (Encode.object
                    [ ( "filename", Encode.string filename )
                    , ( "mime", Encode.string mime )
                    , ( "content", Encode.string content )
                    ]
                )
            )

        NewChat ->
            Update.Chat.handleChatMsg msg model

        RetryFromMessage _ ->
            Update.Chat.handleChatMsg msg model

        ForkAtMessage _ ->
            Update.Chat.handleChatMsg msg model

        StartEditUserMessage _ _ ->
            Update.Chat.handleChatMsg msg model

        UpdateEditUserMessage _ ->
            Update.Chat.handleChatMsg msg model

        CancelEditUserMessage ->
            Update.Chat.handleChatMsg msg model

        SubmitEditUserMessage ->
            Update.Chat.handleChatMsg msg model

        ToggleMsgMenu msgId ->
            let
                nextId =
                    if model.openMsgMenuId == Just msgId then
                        Nothing

                    else
                        Just msgId
            in
            ( { model | openMsgMenuId = nextId, modelPickerOpen = False }, Cmd.none )

        CloseMsgMenu ->
            ( { model | openMsgMenuId = Nothing }, Cmd.none )

        OpenLightbox src alt dlName ->
            if isSafeDataImageUrl src then
                ( { model
                    | lightboxImage = Just { src = src, alt = alt, downloadName = dlName }
                    , openMsgMenuId = Nothing
                  }
                , Cmd.none
                )

            else
                ( model, Cmd.none )

        CloseLightbox ->
            ( { model | lightboxImage = Nothing }, Cmd.none )

        ToggleModelPicker ->
            ( { model
                | modelPickerOpen = not model.modelPickerOpen
                , openMsgMenuId = Nothing
                , queuePanelOpen = False
              }
            , Cmd.none
            )

        CloseModelPicker ->
            ( { model | modelPickerOpen = False }, Cmd.none )

        SelectChat cid ->
            if not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                let
                    nextTabs =
                        if List.member cid model.openTabIds then
                            model.openTabIds

                        else
                            model.openTabIds ++ [ cid ]

                    ( updated, timerCmd ) =
                        clearThinkingTimer
                            { model
                                | activeId = cid
                                , openTabIds = nextTabs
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

                    activeConv =
                        activeConversation updated
                in
                case activeConv.pendingJob of
                    Just pj ->
                        let
                            attachCmd =
                                if String.isEmpty pj.jobId then
                                    Cmd.none

                                else
                                    attachJob
                                        (Encode.object
                                            [ ( "convId", Encode.string cid )
                                            , ( "messageId", Encode.int pj.messageId )
                                            , ( "jobId", Encode.string pj.jobId )
                                            , ( "afterSeq", Encode.int pj.seq )
                                            , ( "apiKey", Encode.string updated.settings.apiKey )
                                            ]
                                        )
                        in
                        ( updated
                        , Cmd.batch ([ timerCmd, persist updated, resetPythonSandbox (), attachCmd, scrollBottom True ] ++ attachActiveConversationBatchesCmd updated)
                        )

                    Nothing ->
                        let
                            pendingCalls =
                                lastAssistantToolCalls updated
                        in
                        if not (isBusy updated) && not (List.isEmpty pendingCalls) then
                            let
                                ( toolModel, toolCmd ) =
                                    processNextToolCall { updated | toolQueue = pendingCalls }
                            in
                            ( toolModel, Cmd.batch ([ timerCmd, resetPythonSandbox (), toolCmd ] ++ attachActiveConversationBatchesCmd toolModel) )

                        else
                            ( updated
                            , Cmd.batch ([ timerCmd, persist updated, resetPythonSandbox (), scrollBottom True ] ++ attachActiveConversationBatchesCmd updated)
                            )

        CloseChatTab cid ->
            let
                closingActive =
                    cid == model.activeId
            in
            if closingActive && not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                let
                    remainingTabs =
                        List.filter (\tid -> tid /= cid) model.openTabIds
                in
                if not closingActive then
                    let
                        updated =
                            { model | openTabIds = remainingTabs }
                    in
                    ( updated, persist updated )

                else
                    case remainingTabs of
                        nextActive :: _ ->
                            let
                                ( updated, timerCmd ) =
                                    clearThinkingTimer
                                        { model
                                            | activeId = nextActive
                                            , openTabIds = remainingTabs
                                            , armedShortcut = Nothing
                                            , armedShortcutInputs = Dict.empty
                                            , errorBanner = Nothing
                                            , statusNotice = Nothing
                                            , showScrollToBottom = False
                                            , editingMessageId = Nothing
                                            , editingMessageText = ""
                                            , openMsgMenuId = Nothing
                                            , modelPickerOpen = False
                                            , composerToolsOpen = False
                                            , toolRound = 0
                                        }

                                activeConv =
                                    activeConversation updated
                            in
                                case activeConv.pendingJob of
                                    Just pj ->
                                        let
                                            attachCmd =
                                                if String.isEmpty pj.jobId then
                                                    Cmd.none

                                                else
                                                    attachJob
                                                        (Encode.object
                                                            [ ( "convId", Encode.string nextActive )
                                                            , ( "messageId", Encode.int pj.messageId )
                                                            , ( "jobId", Encode.string pj.jobId )
                                                            , ( "afterSeq", Encode.int pj.seq )
                                                            , ( "apiKey", Encode.string updated.settings.apiKey )
                                                            ]
                                                        )
                                        in
                                        ( updated, Cmd.batch [ timerCmd, persist updated, resetPythonSandbox (), attachCmd, scrollBottom True ] )

                                    Nothing ->
                                        let
                                            pendingCalls =
                                                lastAssistantToolCalls updated
                                        in
                                        if not (isBusy updated) && not (List.isEmpty pendingCalls) then
                                            let
                                                ( toolModel, toolCmd ) =
                                                    processNextToolCall { updated | toolQueue = pendingCalls }
                                            in
                                            ( toolModel, Cmd.batch [ timerCmd, resetPythonSandbox (), toolCmd ] )

                                        else
                                            ( updated, Cmd.batch [ timerCmd, persist updated, resetPythonSandbox (), scrollBottom True ] )

                        [] ->
                            let
                                newId =
                                    "chat-" ++ String.fromInt model.nextConvSeq

                                baseFresh =
                                    newConversation newId

                                fresh =
                                    { baseFresh | updatedAt = model.nowMs }

                                ( updated, timerCmd ) =
                                    clearThinkingTimer
                                        { model
                                            | conversations = fresh :: model.conversations
                                            , activeId = newId
                                            , openTabIds = [ newId ]
                                            , nextConvSeq = model.nextConvSeq + 1
                                            , draft = ""
                                            , errorBanner = Nothing
                                            , statusNotice = Nothing
                                            , showScrollToBottom = False
                                            , editingMessageId = Nothing
                                            , editingMessageText = ""
                                            , openMsgMenuId = Nothing
                                            , modelPickerOpen = False
                                            , composerToolsOpen = False
                                            , toolRound = 0
                                        }
                            in
                            ( updated, Cmd.batch [ timerCmd, persist updated, resetPythonSandbox () ] )

        DeleteChat cid ->
            let
                convPending =
                    model.conversations
                        |> List.filter (\c -> c.id == cid)
                        |> List.head
                        |> Maybe.andThen .pendingJob
                        |> (\p -> p /= Nothing)
            in
            if not (canSwitchChat model) || convPending then
                ( model, Cmd.none )

            else
                let
                    targetEntry =
                        model.conversations
                            |> List.indexedMap Tuple.pair
                            |> List.filter (\( _, c ) -> c.id == cid)
                            |> List.head

                    remaining =
                        List.filter (\c -> c.id /= cid) model.conversations

                    deleteOutcome =
                        case remaining of
                            [] ->
                                let
                                    fresh =
                                        newConversation ("chat-" ++ String.fromInt model.nextConvSeq)
                                in
                                { convs = [ fresh ]
                                , active = fresh.id
                                , seq = model.nextConvSeq + 1
                                , placeholderId = Just fresh.id
                                }

                            first :: _ ->
                                let
                                    chosen =
                                        if model.activeId == cid then
                                            first.id

                                        else
                                            model.activeId
                                in
                                { convs = remaining
                                , active = chosen
                                , seq = model.nextConvSeq
                                , placeholderId = Nothing
                                }

                    undoInfo =
                        targetEntry
                            |> Maybe.map
                                (\( idx, conv ) ->
                                    { conversation = conv
                                    , index = idx
                                    , wasActive = model.activeId == cid
                                    , replacedPlaceholderId = deleteOutcome.placeholderId
                                    }
                                )

                    nextTabsBase =
                        List.filter (\tid -> tid /= cid) model.openTabIds

                    nextTabs =
                        case deleteOutcome.placeholderId of
                            Just pid ->
                                if List.member pid nextTabsBase then
                                    nextTabsBase

                                else
                                    nextTabsBase ++ [ pid ]

                            Nothing ->
                                if List.member deleteOutcome.active nextTabsBase then
                                    nextTabsBase

                                else
                                    nextTabsBase ++ [ deleteOutcome.active ]

                    updated =
                        { model
                            | conversations = deleteOutcome.convs
                            , activeId = deleteOutcome.active
                            , openTabIds = nextTabs
                            , nextConvSeq = deleteOutcome.seq
                            , lastDeletedChat = undoInfo
                            , editingMessageId = Nothing
                            , editingMessageText = ""
                            , openMsgMenuId = Nothing
                            , openChatMenuId = Nothing
                            , renamingChat = Nothing
                            , modelPickerOpen = False
                        }
                in
                ( updated, persist updated )

        UndoDeleteChat ->
            if not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                case model.lastDeletedChat of
                    Nothing ->
                        ( model, Cmd.none )

                    Just undo ->
                        let
                            baseConvs =
                                case undo.replacedPlaceholderId of
                                    Just pid ->
                                        List.filter
                                            (\c -> not (c.id == pid && List.isEmpty c.messages))
                                            model.conversations

                                    Nothing ->
                                        model.conversations

                            cleaned =
                                List.filter (\c -> c.id /= undo.conversation.id) baseConvs

                            insertPos =
                                max 0 (min undo.index (List.length cleaned))

                            restored =
                                List.take insertPos cleaned
                                    ++ [ undo.conversation ]
                                    ++ List.drop insertPos cleaned

                            nextActive =
                                if undo.wasActive || not (List.any (\c -> c.id == model.activeId) restored) then
                                    undo.conversation.id

                                else
                                    model.activeId

                            updated =
                                { model
                                    | conversations = restored
                                    , activeId = nextActive
                                    , lastDeletedChat = Nothing
                                }
                        in
                        ( updated, persist updated )

        DismissUndoDelete ->
            ( { model | lastDeletedChat = Nothing }, Cmd.none )

        ToggleSidebar ->
            ( { model
                | sidebarOpen = not model.sidebarOpen
                , openSettingHelp = Nothing
                , modelPickerOpen = False
                , openMsgMenuId = Nothing
              }
            , Cmd.none
            )

        CloseSidebar ->
            ( { model | sidebarOpen = False, openSettingHelp = Nothing }, Cmd.none )

        SetSidebarOpen isOpen ->
            ( { model | sidebarOpen = isOpen, openSettingHelp = Nothing }, Cmd.none )

        SetScrollBottomVisible visible ->
            ( { model | showScrollToBottom = visible }, Cmd.none )

        ScrollToBottom ->
            ( { model | showScrollToBottom = False }, smoothScrollBottom () )

        SelectDrawerTab tab ->
            if tab == BatchesTab then
                ( { model | drawerTab = tab, openSettingHelp = Nothing, batchLoading = True }
                , batchAction
                    (Encode.object
                        [ ( "action", Encode.string "list" )
                        , ( "apiKey", Encode.string model.settings.apiKey )
                        ]
                    )
                )

            else
                ( { model | drawerTab = tab, openSettingHelp = Nothing }, Cmd.none )

        ToggleAdvancedSettings ->
            ( { model | advancedSettingsOpen = not model.advancedSettingsOpen }, Cmd.none )

        ToggleSettingHelp key ->
            let
                nextHelp =
                    if model.openSettingHelp == Just key then
                        Nothing

                    else
                        Just key
            in
            ( { model | openSettingHelp = nextHelp }, Cmd.none )

        ToggleThinking ->
            updateSettings (\s -> { s | enableThinking = not s.enableThinking }) model

        ToggleWebFetch ->
            updateSettings (\s -> { s | enableWebFetch = not s.enableWebFetch }) model

        TogglePrivateMode ->
            let
                nextMode =
                    case model.settings.privateMode of
                        "off" ->
                            "bookmarks"

                        "bookmarks" ->
                            "no_web"

                        _ ->
                            "off"
            in
            applyPrivateMode nextMode model

        SetPrivateMode rawMode ->
            applyPrivateMode rawMode model

        TogglePySandbox ->
            updateSettings (\s -> { s | enablePySandbox = not s.enablePySandbox }) model

        ToggleAutoTrimContext ->
            updateSettings (\s -> { s | autoTrimContext = not s.autoTrimContext }) model

        ToggleAutoReadback ->
            updateSettings (\s -> { s | autoReadback = not s.autoReadback }) model

        TrimConversationContext ->
            Update.Chat.handleChatMsg msg model

        ToggleAllowAllTools ->
            Update.Chat.handleChatMsg msg model

        ToggleSearchService sid ->
            let
                updatedList =
                    effectiveSearchServices model
                        |> List.map
                            (\svc ->
                                { id = svc.id
                                , enabled =
                                    if svc.id == sid then
                                        not svc.enabled

                                    else
                                        svc.enabled
                                }
                            )
            in
            updateSettings (\s -> { s | webSearchServices = updatedList }) model

        MoveSearchService sid delta ->
            let
                currentList =
                    effectiveSearchServices model
                        |> List.map (\svc -> { id = svc.id, enabled = svc.enabled })

                indexed =
                    List.indexedMap Tuple.pair currentList

                maybeIdx =
                    indexed
                        |> List.filter (\( _, item ) -> item.id == sid)
                        |> List.head
                        |> Maybe.map Tuple.first
            in
            case maybeIdx of
                Nothing ->
                    ( model, Cmd.none )

                Just idx ->
                    let
                        targetIdx =
                            idx + delta
                    in
                    if targetIdx < 0 || targetIdx >= List.length currentList then
                        ( model, Cmd.none )

                    else
                        let
                            lo =
                                min idx targetIdx

                            hi =
                                max idx targetIdx

                            atPos pos =
                                List.drop pos currentList |> List.head

                            reordered =
                                case ( atPos lo, atPos hi ) of
                                    ( Just itemLo, Just itemHi ) ->
                                        List.indexedMap
                                            (\i item ->
                                                if i == lo then
                                                    itemHi

                                                else if i == hi then
                                                    itemLo

                                                else
                                                    item
                                            )
                                            currentList

                                    _ ->
                                        currentList
                        in
                        updateSettings (\s -> { s | webSearchServices = reordered }) model

        ResetSearchServices ->
            updateSettings (\s -> { s | webSearchServices = [] }) model

        UpdateSystemPrompt val ->
            updateSettings (\s -> { s | systemPrompt = val }) model

        UpdateTemperature val ->
            updateSettings (\s -> { s | temperature = val }) model

        UpdateMaxTokens val ->
            updateSettings (\s -> { s | maxTokens = val }) model

        UpdateThinkingBudget val ->
            updateSettings (\s -> { s | thinkingBudget = val }) model

        UpdateApiKey val ->
            let
                ( updated, saveCmd ) =
                    updateSettings (\s -> { s | apiKey = val }) model
            in
            ( updated, Cmd.batch [ saveCmd, fetchHealth (String.trim val) ] )

        ToggleRememberApiKey ->
            updateSettings (\s -> { s | rememberApiKey = not s.rememberApiKey }) model

        HarnessTokenUpdated tok ->
            ( { model | harnessToken = tok }, Cmd.none )

        ExternalStateSynced rawVal ->
            if model.streaming || model.runningTool /= Nothing then
                ( model, Cmd.none )

            else
                case Decode.decodeValue persistedStateDecoder rawVal of
                    Ok synced ->
                        let
                            validIds =
                                List.map .id synced.conversations

                            safeActive =
                                if List.member model.activeId validIds then
                                    model.activeId

                                else if List.member synced.activeId validIds then
                                    synced.activeId

                                else
                                    validIds |> List.head |> Maybe.withDefault model.activeId

                            mergedSettings =
                                let
                                    s =
                                        synced.settings
                                in
                                if String.isEmpty (String.trim s.apiKey) then
                                    { s | apiKey = model.settings.apiKey }

                                else
                                    s
                        in
                        ( { model
                            | conversations =
                                if List.isEmpty synced.conversations then
                                    model.conversations

                                else
                                    synced.conversations
                            , activeId = safeActive
                            , openTabIds = synced.openTabIds
                            , settings = mergedSettings
                            , pinnedShortcuts = Maybe.withDefault model.pinnedShortcuts synced.shortcuts
                          }
                        , Cmd.none
                        )

                    Err _ ->
                        ( model, Cmd.none )

        UpdateTheme val ->
            updateSettings (\s -> { s | theme = val }) model

        UpdateLanguage val ->
            let
                ( updated, saveCmd ) =
                    updateSettings (\s -> { s | language = val }) model

                bf =
                    updated.batchForm

                nextBf =
                    if bf.languageTouched then
                        bf

                    else
                        { bf | language = defaultBatchLanguageFor updated.browserLanguages updated.settings, customLanguage = False }
            in
            ( { updated | batchForm = nextBf }, saveCmd )

        UpdatePromptLanguage val ->
            let
                normalized =
                    if val == "fi" || val == "en" then
                        val

                    else
                        "auto"

                ( updated, saveCmd ) =
                    updateSettings (\s -> { s | promptLanguage = normalized }) model

                bf =
                    updated.batchForm

                nextBf =
                    if bf.languageTouched then
                        bf

                    else
                        { bf | language = defaultBatchLanguageFor updated.browserLanguages updated.settings, customLanguage = False }
            in
            ( { updated | batchForm = nextBf }, saveCmd )

        ClearKvCache ->
            ( { model | statusNotice = Just t.clearingKvCache }
            , postClearKvCache (effectiveApiKey model)
            )

        GotClearKvCache (Ok ()) ->
            let
                ( toastModel, toastCmd ) =
                    showToast t.kvCacheCleared { model | statusNotice = Nothing }
            in
            ( toastModel, Cmd.batch [ fetchHealth (effectiveApiKey toastModel), toastCmd ] )

        GotClearKvCache (Err _) ->
            ( { model | errorBanner = Just t.failedClearKvCache }, Cmd.none )

        CopyCode blockId content ->
            let
                ( toastModel, toastCmd ) =
                    showToast t.copiedToast { model | copiedBlockId = Just blockId }
            in
            ( toastModel, Cmd.batch [ copyText content, toastCmd ] )

        DownloadTranscript convId fmt ->
            case conversationById convId model of
                Just conv ->
                    let
                        payload =
                            encodeTranscriptExport fmt conv model
                    in
                    ( { model
                        | openChatMenuId = Nothing
                        , statusNotice = Just (t.downloadedTranscript fmt)
                      }
                    , downloadTranscript payload
                    )

                Nothing ->
                    ( { model | openChatMenuId = Nothing }, Cmd.none )

        DismissError ->
            ( { model | errorBanner = Nothing }, Cmd.none )

        DismissNotice ->
            ( { model | statusNotice = Nothing }, Cmd.none )

        RefreshBatches ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchPreset _ ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchModel _ ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchTitle _ ->
            Update.Batch.handleBatchMsg msg model

        SelectBatchLanguageMode _ ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchLanguage _ ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchSchemaFields _ ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchReducePrompt _ ->
            Update.Batch.handleBatchMsg msg model

        UpdateBatchTtlHours _ ->
            Update.Batch.handleBatchMsg msg model

        ToggleBatchDeleteInputs ->
            Update.Batch.handleBatchMsg msg model

        TriggerBatchAction _ _ ->
            Update.Batch.handleBatchMsg msg model

        ExportBatch _ _ ->
            Update.Batch.handleBatchMsg msg model

        DownloadBatchItemAudio _ _ _ ->
            Update.Batch.handleBatchMsg msg model

        SpeakMessage _ _ ->
            Update.Audio.handleAudioMsg msg model

        RenderRadioMessage _ _ ->
            Update.Audio.handleAudioMsg msg model

        BatchEventReceived _ ->
            Update.Batch.handleBatchMsg msg model

        ToggleVoiceInput ->
            Update.Audio.handleAudioMsg msg model

        AudioEventReceived _ ->
            Update.Audio.handleAudioMsg msg model

        ClockTicked rawVal ->
            let
                nextNow =
                    Decode.decodeValue (Decode.field "nowMs" Decode.int) rawVal
                        |> Result.withDefault model.nowMs

                nextToday =
                    Decode.decodeValue (Decode.field "todayStartMs" Decode.int) rawVal
                        |> Result.withDefault model.todayStartMs
            in
            ( { model
                | nowMs = nextNow
                , todayStartMs =
                    if nextToday > 0 then
                        nextToday

                    else
                        model.todayStartMs
              }
            , Cmd.none
            )

        ToastExpired tid ->
            case model.toast of
                Just activeToast ->
                    if activeToast.id == tid then
                        ( { model | toast = Nothing }, Cmd.none )

                    else
                        ( model, Cmd.none )

                Nothing ->
                    ( model, Cmd.none )

        ToggleComposerTools ->
            ( { model
                | composerToolsOpen = not model.composerToolsOpen
                , modelPickerOpen = False
                , openMsgMenuId = Nothing
                , queuePanelOpen = False
              }
            , Cmd.none
            )

        CloseComposerTools ->
            ( { model | composerToolsOpen = False }, Cmd.none )

        UpdateChatSearch q ->
            ( { model | chatSearchQuery = q }, Cmd.none )

        OpenChatMenu cid ->
            ( { model
                | openChatMenuId = Just cid
                , modelPickerOpen = False
                , openMsgMenuId = Nothing
                , composerToolsOpen = False
              }
            , Cmd.none
            )

        CloseChatMenu ->
            ( { model | openChatMenuId = Nothing }, Cmd.none )

        TogglePinChat cid ->
            let
                wasPinned =
                    conversationById cid model
                        |> Maybe.map .pinned
                        |> Maybe.withDefault False

                updatedConvs =
                    List.map
                        (\c ->
                            if c.id == cid then
                                { c | pinned = not c.pinned }

                            else
                                c
                        )
                        model.conversations

                msgText =
                    if wasPinned then
                        t.chatUnpinnedToast

                    else
                        t.chatPinnedToast

                ( toastModel, toastCmd ) =
                    showToast msgText
                        { model
                            | conversations = updatedConvs
                            , openChatMenuId = Nothing
                        }
            in
            ( toastModel, Cmd.batch [ persist toastModel, toastCmd ] )

        StartRenameChat cid ->
            case conversationById cid model of
                Just conv ->
                    ( { model
                        | openChatMenuId = Nothing
                        , renamingChat = Just { id = cid, title = conversationTitle t conv }
                      }
                    , Cmd.none
                    )

                Nothing ->
                    ( { model | openChatMenuId = Nothing }, Cmd.none )

        UpdateRenameChatTitle val ->
            case model.renamingChat of
                Just rc ->
                    ( { model | renamingChat = Just { rc | title = val } }, Cmd.none )

                Nothing ->
                    ( model, Cmd.none )

        SubmitRenameChat ->
            case model.renamingChat of
                Just rc ->
                    let
                        trimmed =
                            String.trim rc.title

                        updatedConvs =
                            List.map
                                (\c ->
                                    if c.id == rc.id then
                                        { c | title = trimmed }

                                    else
                                        c
                                )
                                model.conversations

                        ( toastModel, toastCmd ) =
                            showToast t.chatRenamedToast
                                { model
                                    | conversations = updatedConvs
                                    , renamingChat = Nothing
                                }
                    in
                    ( toastModel, Cmd.batch [ persist toastModel, toastCmd ] )

                Nothing ->
                    ( model, Cmd.none )

        CloseRenameChat ->
            ( { model | renamingChat = Nothing }, Cmd.none )

        NoOp ->
            ( model, Cmd.none )
