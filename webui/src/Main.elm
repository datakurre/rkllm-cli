module Main exposing (main)

import Api exposing (attachPendingJobsCmd, fetchHealth)
import Browser
import Codec exposing (flagsDecoder)
import Dict
import Json.Decode as Decode
import Msg exposing (Msg(..))
import Ports exposing (onAudioEvent, onBatchEvent, onBookmarkExtracted, onChatFilesPrepared, onClockTick, onExternalStateSync, onFilesAttached, onFilesSkipped, onHarnessToken, onHealthUpdate, onJobEvent, onPhotosAttached, onPyodideAvailable, onReconnect, onScrollBottomVisibility, onShortcutCompressed, onSidebarSwipe, onStagedFiles, onStreamEvent, onSwipeDelete, onToastExpired, onToolResult)
import Set
import State exposing (defaultBatchLanguageFor, effectiveApiKey, newConversation)
import Types exposing (..)
import Update exposing (update)
import Update.Batch exposing (attachActiveConversationBatchesCmd)
import View exposing (view)


main : Program Decode.Value Model Msg
main =
    Browser.element
        { init = init
        , view = view
        , update = update
        , subscriptions = subscriptions
        }


init : Decode.Value -> ( Model, Cmd Msg )
init rawFlags =
    let
        flags =
            Decode.decodeValue flagsDecoder rawFlags
                |> Result.withDefault
                    { savedState = Nothing
                    , nowMs = 1
                    , todayStartMs = 0
                    , currentDateLabel = ""
                    , browserLanguages = [ "en" ]
                    , harnessToken = ""
                    , sessionApiKey = ""
                    }

        overlaySessionKey s =
            if String.isEmpty (String.trim s.apiKey) && not (String.isEmpty (String.trim flags.sessionApiKey)) then
                { s | apiKey = flags.sessionApiKey }

            else
                s

        initState =
            case flags.savedState of
                Just saved ->
                    if List.isEmpty saved.conversations then
                        let
                            first =
                                newConversation ("chat-" ++ String.fromInt flags.nowMs)
                        in
                        { conversations = [ first ], activeId = first.id, openTabIds = [ first.id ], settings = overlaySessionKey saved.settings, shortcuts = saved.shortcuts }

                    else
                        let
                            validActive =
                                if List.any (\c -> c.id == saved.activeId) saved.conversations then
                                    saved.activeId

                                else
                                    saved.conversations
                                        |> List.head
                                        |> Maybe.map .id
                                        |> Maybe.withDefault "chat-1"

                            existingIds =
                                List.map .id saved.conversations

                            validOpenTabs =
                                saved.openTabIds
                                    |> List.filter (\tid -> List.member tid existingIds)

                            finalOpenTabs =
                                if List.isEmpty validOpenTabs then
                                    [ validActive ]

                                else if List.member validActive validOpenTabs then
                                    validOpenTabs

                                else
                                    validOpenTabs ++ [ validActive ]
                        in
                        { conversations = saved.conversations, activeId = validActive, openTabIds = finalOpenTabs, settings = overlaySessionKey saved.settings, shortcuts = saved.shortcuts }

                Nothing ->
                    let
                        first =
                            newConversation ("chat-" ++ String.fromInt flags.nowMs)
                    in
                    { conversations = [ first ], activeId = first.id, openTabIds = [ first.id ], settings = overlaySessionKey defaultSettings, shortcuts = Nothing }

        maxMsgId =
            max
                (initState.conversations
                    |> List.concatMap .messages
                    |> List.map .id
                    |> List.maximum
                    |> Maybe.withDefault 0
                )
                (initState.conversations
                    |> List.concatMap .queuedPrompts
                    |> List.map .id
                    |> List.maximum
                    |> Maybe.withDefault 0
                )

        model =
            { conversations = initState.conversations
            , activeId = initState.activeId
            , openTabIds = initState.openTabIds
            , nextMsgId = maxMsgId + 1
            , nextConvSeq = flags.nowMs + 1
            , draft = ""
            , settings = initState.settings
            , browserLanguages = flags.browserLanguages
            , currentDateLabel = flags.currentDateLabel
            , health = HealthLoading
            , pyodidePackages = Nothing
            , switchingModel = Nothing
            , streaming = False
            , runningTool = Nothing
            , toolQueue = []
            , pendingApproval = Nothing
            , toolRound = 0
            , lastToolError = Nothing
            , consecutiveSameToolError = 0
            , lastUserPrompt = ""
            , attachedFiles = []
            , pendingPhotos = []
            , stagedFiles = []
            , preparingChatFiles = False
            , editingQueuedId = Nothing
            , editingQueuedText = ""
            , forceNextPrompt = False
            , errorBanner = Nothing
            , statusNotice = Nothing
            , lastDeletedChat = Nothing
            , sidebarOpen = False
            , showScrollToBottom = False
            , queuePanelOpen = False
            , drawerTab = ChatsTab
            , advancedSettingsOpen = False
            , openSettingHelp = Nothing
            , copiedBlockId = Nothing
            , editingMessageId = Nothing
            , editingMessageText = ""
            , openMsgMenuId = Nothing
            , lightboxImage = Nothing
            , modelPickerOpen = False
            , nowMs = flags.nowMs
            , todayStartMs = flags.todayStartMs
            , composerToolsOpen = False
            , chatSearchQuery = ""
            , openChatMenuId = Nothing
            , renamingChat = Nothing
            , thinkingStartMs = Nothing
            , toast = Nothing
            , nextToastId = 1
            , batchForm = defaultBatchForm (defaultBatchLanguageFor flags.browserLanguages initState.settings)
            , batchList = []
            , batchesById = Dict.empty
            , missingBatchIds = Set.empty
            , expandedBatchIds = Set.empty
            , batchLoading = False
            , audioState = AudioIdle
            , speakingMessageId = Nothing
            , radioLoadingMessageId = Nothing
            , radioAudios = Dict.empty
            , pinnedShortcuts = Maybe.withDefault [] initState.shortcuts
            , sharedShortcuts = []
            , sharedShortcutsLoading = False
            , shortcutCatalogQuery = ""
            , shortcutCatalogOpen = False
            , shortcutsEditMode = False
            , armedShortcut = Nothing
            , armedShortcutInputs = Dict.empty
            , voiceTargetShortcutField = Nothing
            , shortcutModal = Nothing
            , bookmarks = []
            , bookmarksLoading = False
            , bookmarkSearchQuery = ""
            , bookmarkModal = Nothing
            , harnessToken = flags.harnessToken
            }

        reattachCmds =
            attachPendingJobsCmd model ++ attachActiveConversationBatchesCmd model
    in
    ( model, Cmd.batch (fetchHealth (effectiveApiKey model) :: reattachCmds) )


subscriptions : Model -> Sub Msg
subscriptions _ =
    Sub.batch
        [ onStreamEvent StreamEventReceived
        , onJobEvent JobEventReceived
        , onHealthUpdate HealthPolled
        , onPyodideAvailable GotPyodideAvailable
        , onReconnect (\() -> BrowserReconnected)
        , onToolResult ToolResultReceived
        , onFilesAttached FilesAttached
        , onPhotosAttached PhotosAttached
        , onStagedFiles StagedFilesAdded
        , onChatFilesPrepared ChatFilesPrepared
        , onFilesSkipped FilesSkipped
        , onSwipeDelete DeleteChat
        , onSidebarSwipe SetSidebarOpen
        , onScrollBottomVisibility SetScrollBottomVisible
        , onClockTick ClockTicked
        , onToastExpired ToastExpired
        , onBatchEvent BatchEventReceived
        , onAudioEvent AudioEventReceived
        , onShortcutCompressed ShortcutCompressedReceived
        , onBookmarkExtracted BookmarkExtractedReceived
        , onHarnessToken HarnessTokenUpdated
        , onExternalStateSync ExternalStateSynced
        ]
