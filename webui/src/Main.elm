port module Main exposing (main)

import Browser
import Dict exposing (Dict)
import Html exposing (Html, a, aside, audio, blockquote, br, button, code, del, details, div, em, footer, h1, h2, h3, h4, header, hr, img, input, label, li, main_, ol, option, p, pre, select, span, strong, summary, table, tbody, td, text, textarea, th, thead, tr, ul)
import Html.Attributes as Attr
import Html.Events as Events
import Html.Keyed
import Http
import I18n
import I18n.Types exposing (SkippedFileReason(..))
import Icons
import Json.Decode as Decode exposing (Decoder)
import Json.Encode as Encode
import Set exposing (Set)



-- PORTS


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



-- MAIN


main : Program Decode.Value Model Msg
main =
    Browser.element
        { init = init
        , view = view
        , update = update
        , subscriptions = subscriptions
        }



-- MODEL


maxToolRounds : Int
maxToolRounds =
    5


type alias Flags =
    { savedState : Maybe PersistedState
    , nowMs : Int
    , todayStartMs : Int
    , currentDateLabel : String
    , browserLanguages : List String
    , harnessToken : String
    , sessionApiKey : String
    }


type ShortcutRequirement
    = RequireNone
    | RequireText
    | RequireAttachment
    | RequireImage


type alias Shortcut =
    { id : String
    , title : String
    , prompt : String
    , requirement : ShortcutRequirement
    , capability : Maybe String
    }


type alias ServerBookmark =
    { id : String
    , url : String
    , title : String
    , description : String
    , tags : List String
    , useCount : Int
    }


type BookmarkModalMode
    = BookmarkCreateMode
    | BookmarkEditMode String
    | BookmarkExtractMode


type alias BookmarkModalState =
    { mode : BookmarkModalMode
    , url : String
    , title : String
    , description : String
    , tagsText : String
    , extracting : Bool
    , saving : Bool
    , error : Maybe String
    }


type ShortcutModalMode
    = ShortcutCreateMode
    | ShortcutEditMode String
    | ShortcutCompressMode


type alias ShortcutModalState =
    { mode : ShortcutModalMode
    , title : String
    , prompt : String
    , requirement : ShortcutRequirement
    , compressing : Bool
    , compressError : Maybe String
    , refineInstruction : String
    , sourceConvId : Maybe String
    , bookmarkEnabled : Bool
    , bookmarkUrl : String
    , bookmarkTitle : String
    , bookmarkDescription : String
    , bookmarkTagsText : String
    }


type alias PersistedState =
    { conversations : List Conversation
    , activeId : String
    , settings : Settings
    , openTabIds : List String
    , shortcuts : Maybe (List Shortcut)
    }


type alias Settings =
    { systemPrompt : String
    , enableThinking : Bool
    , temperature : String
    , maxTokens : String
    , thinkingBudget : String
    , apiKey : String
    , rememberApiKey : Bool
    , enableWebFetch : Bool
    , enableJsSandbox : Bool
    , enablePySandbox : Bool
    , confirmWebFetch : Bool
    , autoTrimContext : Bool
    , theme : String
    , language : String
    , promptLanguage : String
    , autoReadback : Bool
    }


type alias AttachedFile =
    { name : String
    , size : Int
    , content : String
    , kind : String
    , summary : String
    , sectionCount : Int
    , sheetNames : List String
    , isBinary : Bool
    , scanned : Bool
    }


type alias AttachedPhoto =
    { name : String
    , dataUrl : String
    , format : String
    , storageKey : String
    }


type alias ChatPhotoRef =
    { name : String
    , format : String
    , storageKey : String
    }


type alias StagedFile =
    { id : String
    , name : String
    , size : Int
    , category : String
    , format : String
    , chatCompatible : Bool
    , previewUrl : String
    }


type alias MessageStats =
    { promptTokens : Int
    , cachedTokens : Int
    , completionTokens : Int
    , elapsedMs : Int
    , queueMs : Int
    , prefillMs : Int
    , decodeMs : Int
    }


type alias ToolCall =
    { id : String
    , name : String
    , arguments : String
    }


type Role
    = UserRole
    | AssistantRole
    | ToolRole


type alias GeneratedFile =
    { name : String
    , mime : String
    , size : Int
    , dataUrl : String
    }


type alias ChatMessage =
    { id : Int
    , role : Role
    , content : String
    , reasoning : String
    , stats : Maybe MessageStats
    , toolCalls : List ToolCall
    , toolCallId : Maybe String
    , toolName : Maybe String
    , toolOk : Bool
    , toolRenderedWith : String
    , toolElapsedMs : Int
    , images : List String
    , generatedFiles : List GeneratedFile
    , photoRefs : List ChatPhotoRef
    , batchId : Maybe String
    , cancelled : Bool
    , thinkingMs : Int
    }


type alias PendingJob =
    { jobId : String
    , messageId : Int
    , status : String
    , queuePosition : Maybe Int
    , queueDepth : Int
    , seq : Int
    , clientRequestId : String
    , offline : Bool
    }


type alias QueuedPrompt =
    { id : Int
    , text : String
    , photos : List AttachedPhoto
    }


type alias Conversation =
    { id : String
    , title : String
    , messages : List ChatMessage
    , pendingJob : Maybe PendingJob
    , queuedPrompts : List QueuedPrompt
    , pinned : Bool
    , updatedAt : Int
    }


type alias QueueActive =
    { kind : String
    , model : String
    , isAsync : Bool
    , phase : String
    , elapsedMs : Float
    , completionTokens : Int
    , generateTokensPerSec : Maybe Float
    }


type alias QueueItem =
    { position : Int
    , kind : String
    , model : String
    , waitMs : Float
    , isAsync : Bool
    }


type alias QueueInfo =
    { busy : Bool
    , depth : Int
    , oldestWaitMs : Float
    , asyncActive : Int
    , asyncQueued : Int
    , active : Maybe QueueActive
    , items : List QueueItem
    }


emptyQueueInfo : QueueInfo
emptyQueueInfo =
    { busy = False
    , depth = 0
    , oldestWaitMs = 0
    , asyncActive = 0
    , asyncQueued = 0
    , active = Nothing
    , items = []
    }


type alias ModelCapability =
    { id : String
    , active : Bool
    , interactive : Bool
    , vision : Bool
    , audio : Bool
    , asr : Bool
    }


type alias BatchesHealth =
    { batches : Int
    , activeBatches : Int
    , queuedItems : Int
    , sizeBytes : Int
    , maxBytes : Int
    , ttlHours : Float
    }


type alias BatchCounts =
    { total : Int
    , queued : Int
    , running : Int
    , completed : Int
    , failed : Int
    , cancelled : Int
    }


type alias BatchSummary =
    { batchId : String
    , title : String
    , preset : String
    , model : String
    , language : String
    , status : String
    , reduceStatus : String
    , counts : BatchCounts
    , sizeBytes : Int
    , createdAt : Float
    , expiresAt : Maybe Float
    , error : Maybe String
    }


type alias BatchItemView =
    { itemId : String
    , filename : String
    , status : String
    , sourceUrl : Maybe String
    , error : Maybe String
    , rawText : String
    , parsedFields : List ( String, String )
    , detectedKind : String
    , detectedFormat : String
    , metadataDownloadSupported : Bool
    , metadataDownloadReason : Maybe String
    }


type alias BatchDetail =
    { summary : BatchSummary
    , items : List BatchItemView
    , reduceText : Maybe String
    , reduceError : Maybe String
    }


type alias BatchForm =
    { preset : String
    , presetTouched : Bool
    , model : String
    , title : String
    , language : String
    , customLanguage : Bool
    , languageTouched : Bool
    , schemaFields : String
    , reducePrompt : String
    , ttlHours : String
    , deleteInputsOnComplete : Bool
    , moreOpen : Bool
    , modeOverride : Maybe Bool
    , uploading : Bool
    , uploadDone : Int
    , uploadTotal : Int
    }


defaultBatchForm : String -> BatchForm
defaultBatchForm defaultLang =
    { preset = "describe_images"
    , presetTouched = False
    , model = ""
    , title = ""
    , language = defaultLang
    , customLanguage = False
    , languageTouched = False
    , schemaFields = "date, vendor, total, vat, currency, category, notes"
    , reducePrompt = ""
    , ttlHours = "72"
    , deleteInputsOnComplete = False
    , moreOpen = False
    , modeOverride = Nothing
    , uploading = False
    , uploadDone = 0
    , uploadTotal = 0
    }


type alias ImageMetadataCaps =
    { backend : String
    , writableFormats : List String
    }


defaultImageMetadataCaps : ImageMetadataCaps
defaultImageMetadataCaps =
    { backend = "builtin"
    , writableFormats = [ "jpeg", "png", "webp" ]
    }


type AudioInputState
    = AudioIdle
    | AudioRecording Bool
    | AudioTranscribing


type alias HealthInfo =
    { status : String
    , model : String
    , models : List String
    , modelsInfo : List ModelCapability
    , switchingTo : Maybe String
    , busy : Bool
    , queued : Int
    , queue : QueueInfo
    , asyncJobs : Bool
    , batches : Maybe BatchesHealth
    , imageMetadata : ImageMetadataCaps
    , maxContextLen : Int
    , chatTemplate : String
    , checkpoint : Bool
    , offline : Bool
    , webFetch : Bool
    , webFetchBackend : String
    , webFetchBrowser : Bool
    , webSearch : Bool
    , webSearchBackend : String
    , bookmarks : Bool
    , bookmarksCount : Int
    , quickjs : Bool
    , pyodide : Bool
    , pyodideCacheMode : String
    , docs : Bool
    , vision : Bool
    , audio : Bool
    , asr : Bool
    , asrBackend : String
    , tts : Bool
    , ttsBackend : String
    , ttsLanguages : List String
    , ttsVoices : List String
    , radio : Bool
    , apiKeyRequired : Bool
    , webuiTitle : String
    }


type HealthErrorKind
    = HealthDisconnected
    | HealthOffline


type HealthState
    = HealthLoading
    | HealthOk HealthInfo
    | HealthError HealthErrorKind


type alias PendingApproval =
    { call : ToolCall
    , url : String
    , query : String
    , actions : List String
    }


type DrawerTab
    = ChatsTab
    | BatchesTab
    | SettingsTab


type alias DeletedChatUndo =
    { conversation : Conversation
    , index : Int
    , wasActive : Bool
    , replacedPlaceholderId : Maybe String
    }


type alias RadioAudioClip =
    { url : String
    , format : String
    , title : String
    }


type alias LightboxImage =
    { src : String
    , alt : String
    , downloadName : String
    }


type alias Model =
    { conversations : List Conversation
    , activeId : String
    , openTabIds : List String
    , nextMsgId : Int
    , nextConvSeq : Int
    , draft : String
    , settings : Settings
    , browserLanguages : List String
    , health : HealthState
    , pyodidePackages : Maybe (List String)
    , switchingModel : Maybe String
    , streaming : Bool
    , runningTool : Maybe ToolCall
    , toolQueue : List ToolCall
    , pendingApproval : Maybe PendingApproval
    , toolRound : Int
    , lastToolError : Maybe ( String, String )
    , consecutiveSameToolError : Int
    , lastUserPrompt : String
    , attachedFiles : List AttachedFile
    , pendingPhotos : List AttachedPhoto
    , stagedFiles : List StagedFile
    , preparingChatFiles : Bool
    , editingQueuedId : Maybe Int
    , editingQueuedText : String
    , forceNextPrompt : Bool
    , errorBanner : Maybe String
    , statusNotice : Maybe String
    , lastDeletedChat : Maybe DeletedChatUndo
    , sidebarOpen : Bool
    , showScrollToBottom : Bool
    , queuePanelOpen : Bool
    , drawerTab : DrawerTab
    , advancedSettingsOpen : Bool
    , openSettingHelp : Maybe String
    , copiedBlockId : Maybe String
    , editingMessageId : Maybe Int
    , editingMessageText : String
    , openMsgMenuId : Maybe Int
    , lightboxImage : Maybe LightboxImage
    , modelPickerOpen : Bool
    , nowMs : Int
    , todayStartMs : Int
    , composerToolsOpen : Bool
    , chatSearchQuery : String
    , openChatMenuId : Maybe String
    , renamingChat : Maybe { id : String, title : String }
    , thinkingStartMs : Maybe ( Int, Int )
    , toast : Maybe { id : Int, text : String }
    , nextToastId : Int
    , batchForm : BatchForm
    , batchList : List BatchSummary
    , batchesById : Dict String BatchDetail
    , missingBatchIds : Set String
    , expandedBatchIds : Set String
    , batchLoading : Bool
    , audioState : AudioInputState
    , speakingMessageId : Maybe Int
    , radioLoadingMessageId : Maybe Int
    , radioAudios : Dict Int RadioAudioClip
    , customShortcuts : Maybe (List Shortcut)
    , shortcutsEditMode : Bool
    , armedShortcut : Maybe Shortcut
    , armedShortcutInputs : Dict String String
    , voiceTargetShortcutField : Maybe String
    , shortcutModal : Maybe ShortcutModalState
    , bookmarks : List ServerBookmark
    , bookmarksLoading : Bool
    , bookmarkSearchQuery : String
    , bookmarkModal : Maybe BookmarkModalState
    , harnessToken : String
    , currentDateLabel : String
    }


defaultSettings : Settings
defaultSettings =
    { systemPrompt = "You are a helpful, concise assistant."
    , enableThinking = True
    , temperature = ""
    , maxTokens = ""
    , thinkingBudget = "512"
    , apiKey = ""
    , rememberApiKey = False
    , enableWebFetch = True
    , enableJsSandbox = False
    , enablePySandbox = True
    , confirmWebFetch = True
    , autoTrimContext = True
    , theme = "auto"
    , language = "auto"
    , promptLanguage = "auto"
    , autoReadback = False
    }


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
            , customShortcuts = initState.shortcuts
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



-- MESSAGES


type Msg
    = GotHealth (Result Http.Error HealthInfo)
    | GotPyodideAvailable Encode.Value
    | HealthPolled Decode.Value
    | BrowserReconnected
    | RefreshHealth
    | ToggleQueuePanel
    | CloseQueuePanel
    | SelectModel String
    | GotSwitchModel (Result Http.Error HealthInfo)
    | UpdateDraft String
    | SendPrompt
    | ClickShortcut Shortcut
    | ClearArmedShortcut
    | UpdateArmedShortcutInput String String
    | ToggleShortcutVoiceInput String
    | SubmitArmedShortcut
    | ToggleShortcutsEditMode
    | OpenCreateShortcutModal
    | OpenEditShortcutModal Shortcut
    | DeleteShortcut String
    | MoveShortcut String Int
    | ResetDefaultShortcuts
    | UpdateShortcutModalTitle String
    | UpdateShortcutModalPrompt String
    | UpdateShortcutModalReq ShortcutRequirement
    | UpdateShortcutRefineText String
    | SaveShortcutModal
    | CloseShortcutModal
    | StartCompressShortcut
    | RefineCompressShortcut
    | ShortcutCompressedReceived Encode.Value
    | ToggleShortcutModalBookmark
    | UpdateShortcutModalBookmarkUrl String
    | UpdateShortcutModalBookmarkTitle String
    | UpdateShortcutModalBookmarkDesc String
    | UpdateShortcutModalBookmarkTags String
    | RefreshBookmarks
    | GotBookmarks (Result Http.Error (List ServerBookmark))
    | UpdateBookmarkSearchQuery String
    | OpenCreateBookmarkModal
    | OpenEditBookmarkModal ServerBookmark
    | StartBookmarkService
    | CloseBookmarkModal
    | UpdateBookmarkModalUrl String
    | UpdateBookmarkModalTitle String
    | UpdateBookmarkModalDesc String
    | UpdateBookmarkModalTags String
    | SaveBookmarkModal
    | GotSavedBookmark Bool (Result Http.Error ServerBookmark)
    | DeleteBookmark ServerBookmark
    | GotDeletedBookmark String (Result Http.Error ())
    | BookmarkExtractedReceived Encode.Value
    | AbortGeneration
    | RemoveQueuedPrompt Int
    | StartEditQueuedPrompt Int
    | UpdateEditQueuedText String
    | SaveEditQueuedPrompt
    | CancelEditQueuedPrompt
    | MoveQueuedPrompt Int Int
    | ForceQueuedPrompt Int
    | StreamEventReceived Decode.Value
    | JobEventReceived Decode.Value
    | ToolResultReceived Decode.Value
    | ApprovePendingTool
    | DenyPendingTool
    | PickFiles
    | FilesAttached Decode.Value
    | FilesSkipped Decode.Value
    | RemoveAttachedFile String
    | PickPhotos
    | PhotosAttached Decode.Value
    | RemovePendingPhoto Int
    | StagedFilesAdded Decode.Value
    | ChatFilesPrepared Decode.Value
    | RemoveStagedFile String
    | ClearStagedFiles
    | SetComposerBatchMode Bool
    | ToggleBatchMoreOptions
    | SubmitUrlBatch
    | OpenBatchInChat String
    | ToggleBatchItemsExpanded String
    | DownloadBatchItemMetadata String String String
    | DownloadBatchItemInput String String String
    | DownloadChatPhotoMetadata String String
    | DownloadRawOutput String String String
    | NewChat
    | RetryFromMessage Int
    | ForkAtMessage Int
    | StartEditUserMessage Int String
    | UpdateEditUserMessage String
    | CancelEditUserMessage
    | SubmitEditUserMessage
    | ToggleMsgMenu Int
    | CloseMsgMenu
    | OpenLightbox String String String
    | CloseLightbox
    | ToggleModelPicker
    | CloseModelPicker
    | SelectChat String
    | CloseChatTab String
    | DeleteChat String
    | UndoDeleteChat
    | DismissUndoDelete
    | ToggleSidebar
    | CloseSidebar
    | SetSidebarOpen Bool
    | SetScrollBottomVisible Bool
    | ScrollToBottom
    | SelectDrawerTab DrawerTab
    | ToggleAdvancedSettings
    | ToggleSettingHelp String
    | ToggleThinking
    | ToggleWebFetch
    | ToggleJsSandbox
    | TogglePySandbox
    | ToggleConfirmWebFetch
    | ToggleAutoTrimContext
    | ToggleAllowAllTools
    | TrimConversationContext
    | UpdateSystemPrompt String
    | UpdateTemperature String
    | UpdateMaxTokens String
    | UpdateThinkingBudget String
    | UpdateApiKey String
    | ToggleRememberApiKey
    | HarnessTokenUpdated String
    | ExternalStateSynced Encode.Value
    | UpdateTheme String
    | UpdateLanguage String
    | UpdatePromptLanguage String
    | ClearKvCache
    | GotClearKvCache (Result Http.Error ())
    | CopyCode String String
    | DownloadTranscript String
    | DismissError
    | DismissNotice
    | BatchEventReceived Encode.Value
    | RefreshBatches
    | UpdateBatchPreset String
    | UpdateBatchModel String
    | UpdateBatchTitle String
    | SelectBatchLanguageMode String
    | UpdateBatchLanguage String
    | UpdateBatchSchemaFields String
    | UpdateBatchReducePrompt String
    | UpdateBatchTtlHours String
    | ToggleBatchDeleteInputs
    | TriggerBatchAction String String
    | ExportBatch String String
    | DownloadBatchItemAudio String String String
    | ToggleAutoReadback
    | SpeakMessage Int String
    | RenderRadioMessage Int String
    | ToggleVoiceInput
    | AudioEventReceived Encode.Value
    | ClockTicked Decode.Value
    | ToastExpired Int
    | ToggleComposerTools
    | CloseComposerTools
    | UpdateChatSearch String
    | OpenChatMenu String
    | CloseChatMenu
    | TogglePinChat String
    | StartRenameChat String
    | UpdateRenameChatTitle String
    | SubmitRenameChat
    | CloseRenameChat
    | NoOp



-- UPDATE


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


attachPendingJobsCmd : Model -> List (Cmd Msg)
attachPendingJobsCmd model =
    model.conversations
        |> List.filterMap
            (\conv ->
                case conv.pendingJob of
                    Just pj ->
                        if String.isEmpty pj.jobId then
                            Nothing

                        else
                            Just
                                (attachJob
                                    (Encode.object
                                        [ ( "convId", Encode.string conv.id )
                                        , ( "messageId", Encode.int pj.messageId )
                                        , ( "jobId", Encode.string pj.jobId )
                                        , ( "afterSeq", Encode.int pj.seq )
                                        , ( "apiKey", Encode.string model.settings.apiKey )
                                        ]
                                    )
                                )

                    Nothing ->
                        Nothing
            )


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
            in
            ( nextModel, Cmd.batch [ pyCmd, bmCmd ] )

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
                    in
                    ( nextModel, Cmd.batch [ pyCmd, bmCmd ] )

                Ok Nothing ->
                    ( { model | health = HealthError HealthOffline }, Cmd.none )

                Err _ ->
                    ( model, Cmd.none )

        BrowserReconnected ->
            ( model, Cmd.batch (fetchHealth (effectiveApiKey model) :: attachPendingJobsCmd model ++ attachActiveConversationBatchesCmd model) )

        RefreshHealth ->
            ( model, Cmd.batch (fetchHealth (effectiveApiKey model) :: attachPendingJobsCmd model ++ attachActiveConversationBatchesCmd model) )

        ToggleQueuePanel ->
            ( { model | queuePanelOpen = not model.queuePanelOpen, modelPickerOpen = False, openMsgMenuId = Nothing }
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

        ClickShortcut sc ->
            let
                caps =
                    serverCaps model

                visionBlocked =
                    sc.requirement == RequireImage && not caps.anyVision && not (isBatchesEnabled model)

                inputFields =
                    shortcutInputFields t sc

                freshModel =
                    { model | armedShortcutInputs = Dict.empty }
            in
            if visionBlocked then
                ( { model | errorBanner = Just t.shortcutNeedsVisionHint }, Cmd.none )

            else if isShortcutSatisfied t sc freshModel then
                submitComposerPrompt
                    { freshModel
                        | draft = sc.prompt
                        , armedShortcut = Nothing
                        , errorBanner = Nothing
                    }

            else
                let
                    armedModel =
                        { freshModel
                            | draft = sc.prompt
                            , armedShortcut = Just sc
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                        }

                    actionCmd =
                        if not (List.isEmpty inputFields) then
                            stagedFileAction
                                (Encode.object
                                    [ ( "action", Encode.string "focus_element" )
                                    , ( "id", Encode.string "shortcut-input-0" )
                                    ]
                                )

                        else
                            case sc.requirement of
                                RequireImage ->
                                    pickPhotos ()

                                RequireAttachment ->
                                    pickFiles ()

                                _ ->
                                    Cmd.none
                in
                ( armedModel
                , Cmd.batch
                    [ actionCmd
                    , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                    ]
                )

        ClearArmedShortcut ->
            ( { model
                | armedShortcut = Nothing
                , armedShortcutInputs = Dict.empty
                , voiceTargetShortcutField = Nothing
              }
            , Cmd.none
            )

        UpdateArmedShortcutInput key val ->
            case model.armedShortcut of
                Nothing ->
                    ( model, Cmd.none )

                Just sc ->
                    let
                        nextInputs =
                            Dict.insert key val model.armedShortcutInputs

                        nextDraft =
                            renderShortcutPrompt t sc nextInputs
                    in
                    ( { model
                        | armedShortcutInputs = nextInputs
                        , draft = nextDraft
                        , statusNotice = Nothing
                      }
                    , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                    )

        ToggleShortcutVoiceInput fieldName ->
            case model.audioState of
                AudioIdle ->
                    ( { model | voiceTargetShortcutField = Just fieldName }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "start" )
                            , ( "apiKey", Encode.string model.settings.apiKey )
                            ]
                        )
                    )

                AudioRecording _ ->
                    ( { model | audioState = AudioTranscribing, statusNotice = Just t.voiceTranscribingStart }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "stop" )
                            , ( "apiKey", Encode.string model.settings.apiKey )
                            ]
                        )
                    )

                AudioTranscribing ->
                    ( model, Cmd.none )

        SubmitArmedShortcut ->
            submitComposerPrompt model

        ToggleShortcutsEditMode ->
            ( { model | shortcutsEditMode = not model.shortcutsEditMode }, Cmd.none )

        OpenCreateShortcutModal ->
            ( { model
                | shortcutModal =
                    Just
                        { mode = ShortcutCreateMode
                        , title = ""
                        , prompt = ""
                        , requirement = RequireNone
                        , compressing = False
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Nothing
                        , bookmarkEnabled = False
                        , bookmarkUrl = ""
                        , bookmarkTitle = ""
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }
              }
            , Cmd.none
            )

        OpenEditShortcutModal sc ->
            let
                detectedUrl =
                    extractUrlsFromText sc.prompt
                        |> List.head
                        |> Maybe.withDefault ""
            in
            ( { model
                | shortcutModal =
                    Just
                        { mode = ShortcutEditMode sc.id
                        , title = sc.title
                        , prompt = sc.prompt
                        , requirement = sc.requirement
                        , compressing = False
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Nothing
                        , bookmarkEnabled = False
                        , bookmarkUrl = detectedUrl
                        , bookmarkTitle = sc.title
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }
              }
            , Cmd.none
            )

        DeleteShortcut targetId ->
            let
                nextList =
                    visibleOrCustomShortcutsForMutation model
                        |> List.filter (\s -> s.id /= targetId)

                ( nextArmed, nextInputs ) =
                    case model.armedShortcut of
                        Just sc ->
                            if sc.id == targetId then
                                ( Nothing, Dict.empty )

                            else
                                ( Just sc, model.armedShortcutInputs )

                        Nothing ->
                            ( Nothing, Dict.empty )

                updated =
                    { model
                        | customShortcuts = Just nextList
                        , armedShortcut = nextArmed
                        , armedShortcutInputs = nextInputs
                    }
            in
            ( updated, persist updated )

        MoveShortcut targetId delta ->
            let
                currentList =
                    visibleOrCustomShortcutsForMutation model

                nextList =
                    moveShortcutById targetId delta currentList

                updated =
                    { model | customShortcuts = Just nextList }
            in
            ( updated, persist updated )

        ResetDefaultShortcuts ->
            let
                updated =
                    { model
                        | customShortcuts = Nothing
                        , shortcutsEditMode = False
                        , armedShortcut = Nothing
                        , armedShortcutInputs = Dict.empty
                    }
            in
            ( updated, persist updated )

        UpdateShortcutModalTitle val ->
            ( updateShortcutModal (\m -> { m | title = val }) model, Cmd.none )

        UpdateShortcutModalPrompt val ->
            ( updateShortcutModal (\m -> { m | prompt = val }) model, Cmd.none )

        UpdateShortcutModalReq req ->
            ( updateShortcutModal (\m -> { m | requirement = req }) model, Cmd.none )

        UpdateShortcutRefineText val ->
            ( updateShortcutModal (\m -> { m | refineInstruction = val }) model, Cmd.none )

        CloseShortcutModal ->
            let
                wasCompressing =
                    model.shortcutModal
                        |> Maybe.map .compressing
                        |> Maybe.withDefault False
            in
            ( { model | shortcutModal = Nothing }
            , if wasCompressing then
                abortCompressShortcut ()

              else
                Cmd.none
            )

        SaveShortcutModal ->
            case model.shortcutModal of
                Just modal ->
                    let
                        cleanTitle =
                            String.trim modal.title

                        cleanPrompt =
                            String.trim modal.prompt
                    in
                    if String.isEmpty cleanTitle || String.isEmpty cleanPrompt || modal.compressing then
                        ( model, Cmd.none )

                    else
                        let
                            baseList =
                                visibleOrCustomShortcutsForMutation model

                            ( nextList, nextSeq ) =
                                case modal.mode of
                                    ShortcutEditMode targetId ->
                                        ( List.map
                                            (\sc ->
                                                if sc.id == targetId then
                                                    { sc
                                                        | title = cleanTitle
                                                        , prompt = cleanPrompt
                                                        , requirement = modal.requirement
                                                        , capability = Nothing
                                                    }

                                                else
                                                    sc
                                            )
                                            baseList
                                        , model.nextConvSeq
                                        )

                                    _ ->
                                        let
                                            newShortcut =
                                                { id = "sc-" ++ String.fromInt model.nextConvSeq
                                                , title = cleanTitle
                                                , prompt = cleanPrompt
                                                , requirement = modal.requirement
                                                , capability = Nothing
                                                }
                                        in
                                        ( baseList ++ [ newShortcut ], model.nextConvSeq + 1 )

                            updated =
                                { model
                                    | customShortcuts = Just nextList
                                    , nextConvSeq = nextSeq
                                    , shortcutModal = Nothing
                                    , statusNotice = Just (t.shortcutSavedNotice cleanTitle)
                                }

                            bmUrl =
                                String.trim modal.bookmarkUrl

                            bmCmd =
                                if modal.bookmarkEnabled && not (String.isEmpty bmUrl) then
                                    postBookmarkCmd
                                        (effectiveApiKey updated)
                                        updated.harnessToken
                                        False
                                        { url = bmUrl
                                        , title =
                                            if String.isEmpty (String.trim modal.bookmarkTitle) then
                                                cleanTitle

                                            else
                                                String.trim modal.bookmarkTitle
                                        , description = String.trim modal.bookmarkDescription
                                        , tags = splitCommaTags modal.bookmarkTagsText
                                        }

                                else
                                    Cmd.none
                        in
                        ( updated, Cmd.batch [ persist updated, bmCmd ] )

                Nothing ->
                    ( model, Cmd.none )

        StartCompressShortcut ->
            let
                conv =
                    activeConversation model
            in
            if not (canCompressConversation model conv) then
                ( model, Cmd.none )

            else
                let
                    detectedReq =
                        inferConversationShortcutRequirement model conv

                    fallbackTitle =
                        truncateTitle (conversationTitle t conv)

                    detectedUrl =
                        extractConversationServiceUrls conv
                            |> List.head
                            |> Maybe.withDefault ""

                    modalState =
                        { mode = ShortcutCompressMode
                        , title = fallbackTitle
                        , prompt = ""
                        , requirement = detectedReq
                        , compressing = True
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Just conv.id
                        , bookmarkEnabled = not (String.isEmpty detectedUrl)
                        , bookmarkUrl = detectedUrl
                        , bookmarkTitle = fallbackTitle
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }

                    payload =
                        encodeShortcutCompressRequest model conv detectedReq "" "" ""
                in
                ( { model | shortcutModal = Just modalState, openMsgMenuId = Nothing }
                , compressShortcut payload
                )

        RefineCompressShortcut ->
            case model.shortcutModal of
                Just modal ->
                    if modal.compressing then
                        ( model, Cmd.none )

                    else
                        let
                            conv =
                                modal.sourceConvId
                                    |> Maybe.andThen (\cid -> conversationById cid model)
                                    |> Maybe.withDefault (activeConversation model)

                            payload =
                                encodeShortcutCompressRequest
                                    model
                                    conv
                                    modal.requirement
                                    modal.title
                                    modal.prompt
                                    (String.trim modal.refineInstruction)
                        in
                        ( { model
                            | shortcutModal =
                                Just
                                    { modal
                                        | compressing = True
                                        , compressError = Nothing
                                    }
                          }
                        , compressShortcut payload
                        )

                Nothing ->
                    ( model, Cmd.none )

        ShortcutCompressedReceived rawVal ->
            case model.shortcutModal of
                Just modal ->
                    case Decode.decodeValue shortcutCompressResultDecoder rawVal of
                        Ok res ->
                            if res.ok then
                                let
                                    nextTitle =
                                        if String.isEmpty (String.trim res.title) then
                                            modal.title

                                        else
                                            String.trim res.title

                                    nextPrompt =
                                        if String.isEmpty (String.trim res.prompt) then
                                            modal.prompt

                                        else
                                            String.trim res.prompt

                                    nextReq =
                                        res.requirement
                                            |> Maybe.withDefault modal.requirement

                                    nextBmUrl =
                                        if String.isEmpty (String.trim res.bookmarkUrl) then
                                            modal.bookmarkUrl

                                        else
                                            String.trim res.bookmarkUrl

                                    nextBmTitle =
                                        if String.isEmpty (String.trim res.bookmarkTitle) then
                                            if String.isEmpty (String.trim modal.bookmarkTitle) then
                                                nextTitle

                                            else
                                                modal.bookmarkTitle

                                        else
                                            String.trim res.bookmarkTitle

                                    nextBmDesc =
                                        if String.isEmpty (String.trim res.bookmarkDescription) then
                                            modal.bookmarkDescription

                                        else
                                            String.trim res.bookmarkDescription

                                    nextBmTags =
                                        if List.isEmpty res.bookmarkTags then
                                            modal.bookmarkTagsText

                                        else
                                            String.join ", " res.bookmarkTags
                                in
                                ( { model
                                    | shortcutModal =
                                        Just
                                            { modal
                                                | title = nextTitle
                                                , prompt = nextPrompt
                                                , requirement = nextReq
                                                , compressing = False
                                                , compressError = Nothing
                                                , refineInstruction = ""
                                                , bookmarkEnabled = modal.bookmarkEnabled || not (String.isEmpty nextBmUrl)
                                                , bookmarkUrl = nextBmUrl
                                                , bookmarkTitle = nextBmTitle
                                                , bookmarkDescription = nextBmDesc
                                                , bookmarkTagsText = nextBmTags
                                            }
                                  }
                                , Cmd.none
                                )

                            else
                                ( { model
                                    | shortcutModal =
                                        Just
                                            { modal
                                                | compressing = False
                                                , compressError = Just (Maybe.withDefault t.shortcutCompressFailed res.error)
                                            }
                                  }
                                , Cmd.none
                                )

                        Err _ ->
                            ( { model
                                | shortcutModal =
                                    Just
                                        { modal
                                            | compressing = False
                                            , compressError = Just t.shortcutCompressFailed
                                        }
                              }
                            , Cmd.none
                            )

                Nothing ->
                    ( model, Cmd.none )

        ToggleShortcutModalBookmark ->
            ( updateShortcutModal (\m -> { m | bookmarkEnabled = not m.bookmarkEnabled }) model, Cmd.none )

        UpdateShortcutModalBookmarkUrl val ->
            ( updateShortcutModal (\m -> { m | bookmarkUrl = val }) model, Cmd.none )

        UpdateShortcutModalBookmarkTitle val ->
            ( updateShortcutModal (\m -> { m | bookmarkTitle = val }) model, Cmd.none )

        UpdateShortcutModalBookmarkDesc val ->
            ( updateShortcutModal (\m -> { m | bookmarkDescription = val }) model, Cmd.none )

        UpdateShortcutModalBookmarkTags val ->
            ( updateShortcutModal (\m -> { m | bookmarkTagsText = val }) model, Cmd.none )

        RefreshBookmarks ->
            ( { model | bookmarksLoading = True }
            , fetchBookmarksCmd (effectiveApiKey model)
            )

        GotBookmarks (Ok items) ->
            ( { model | bookmarks = items, bookmarksLoading = False }, Cmd.none )

        GotBookmarks (Err _) ->
            ( { model | bookmarksLoading = False }, Cmd.none )

        UpdateBookmarkSearchQuery q ->
            ( { model | bookmarkSearchQuery = q }, Cmd.none )

        OpenCreateBookmarkModal ->
            ( { model
                | bookmarkModal =
                    Just
                        { mode = BookmarkCreateMode
                        , url = ""
                        , title = ""
                        , description = ""
                        , tagsText = ""
                        , extracting = False
                        , saving = False
                        , error = Nothing
                        }
              }
            , Cmd.none
            )

        OpenEditBookmarkModal bm ->
            ( { model
                | bookmarkModal =
                    Just
                        { mode = BookmarkEditMode bm.id
                        , url = bm.url
                        , title = bm.title
                        , description = bm.description
                        , tagsText = String.join ", " bm.tags
                        , extracting = False
                        , saving = False
                        , error = Nothing
                        }
              }
            , Cmd.none
            )

        StartBookmarkService ->
            let
                conv =
                    activeConversation model

                detectedUrl =
                    extractConversationServiceUrls conv
                        |> List.head
                        |> Maybe.withDefault ""

                fallbackTitle =
                    truncateTitle (conversationTitle t conv)

                modalState =
                    { mode = BookmarkExtractMode
                    , url = detectedUrl
                    , title = fallbackTitle
                    , description = ""
                    , tagsText = ""
                    , extracting = True
                    , saving = False
                    , error = Nothing
                    }

                payload =
                    encodeBookmarkExtractRequest model conv detectedUrl
            in
            ( { model | bookmarkModal = Just modalState, openMsgMenuId = Nothing }
            , extractBookmark payload
            )

        CloseBookmarkModal ->
            ( { model | bookmarkModal = Nothing }
            , abortExtractBookmark ()
            )

        UpdateBookmarkModalUrl val ->
            ( updateBookmarkModal (\m -> { m | url = val, error = Nothing }) model, Cmd.none )

        UpdateBookmarkModalTitle val ->
            ( updateBookmarkModal (\m -> { m | title = val, error = Nothing }) model, Cmd.none )

        UpdateBookmarkModalDesc val ->
            ( updateBookmarkModal (\m -> { m | description = val }) model, Cmd.none )

        UpdateBookmarkModalTags val ->
            ( updateBookmarkModal (\m -> { m | tagsText = val }) model, Cmd.none )

        SaveBookmarkModal ->
            case model.bookmarkModal of
                Just modal ->
                    let
                        cleanUrl =
                            String.trim modal.url
                    in
                    if modal.saving || String.isEmpty cleanUrl then
                        ( model, Cmd.none )

                    else
                        let
                            payload =
                                { url = cleanUrl
                                , title = String.trim modal.title
                                , description = String.trim modal.description
                                , tags = splitCommaTags modal.tagsText
                                }

                            cmd =
                                case modal.mode of
                                    BookmarkEditMode bmId ->
                                        putBookmarkCmd (effectiveApiKey model) model.harnessToken bmId payload

                                    _ ->
                                        postBookmarkCmd (effectiveApiKey model) model.harnessToken True payload
                        in
                        ( updateBookmarkModal (\m -> { m | saving = True, error = Nothing }) model
                        , cmd
                        )

                Nothing ->
                    ( model, Cmd.none )

        GotSavedBookmark closeModal (Ok saved) ->
            let
                updatedList =
                    saved :: List.filter (\b -> b.id /= saved.id && b.url /= saved.url) model.bookmarks

                nextModal =
                    if closeModal then
                        Nothing

                    else
                        model.bookmarkModal
            in
            ( { model
                | bookmarks = updatedList
                , bookmarkModal = nextModal
                , statusNotice = Just (t.bookmarkSavedNotice saved.title)
              }
            , fetchHealth (effectiveApiKey model)
            )

        GotSavedBookmark closeModal (Err _) ->
            if closeModal then
                ( updateBookmarkModal (\m -> { m | saving = False, error = Just t.bookmarkSaveFailed }) model
                , Cmd.none
                )

            else
                ( { model | errorBanner = Just t.bookmarkSaveFailed }, Cmd.none )

        DeleteBookmark bm ->
            ( { model | bookmarks = List.filter (\b -> b.id /= bm.id) model.bookmarks }
            , deleteBookmarkCmd (effectiveApiKey model) model.harnessToken bm.id bm.title
            )

        GotDeletedBookmark bmTitle (Ok ()) ->
            ( { model | statusNotice = Just (t.bookmarkDeletedNotice bmTitle) }, fetchHealth (effectiveApiKey model) )

        GotDeletedBookmark _ (Err _) ->
            ( model, fetchBookmarksCmd (effectiveApiKey model) )

        BookmarkExtractedReceived rawVal ->
            case model.bookmarkModal of
                Just modal ->
                    case Decode.decodeValue bookmarkExtractResultDecoder rawVal of
                        Ok res ->
                            let
                                nextUrl =
                                    if String.isEmpty (String.trim res.url) then
                                        modal.url

                                    else
                                        String.trim res.url

                                nextTitle =
                                    if String.isEmpty (String.trim res.title) then
                                        modal.title

                                    else
                                        String.trim res.title

                                nextDesc =
                                    if String.isEmpty (String.trim res.description) then
                                        modal.description

                                    else
                                        String.trim res.description

                                nextTags =
                                    if List.isEmpty res.tags then
                                        modal.tagsText

                                    else
                                        String.join ", " res.tags

                                nextErr =
                                    if res.ok then
                                        Nothing

                                    else
                                        Just (Maybe.withDefault t.bookmarkExtractFailed res.error)
                            in
                            ( { model
                                | bookmarkModal =
                                    Just
                                        { modal
                                            | url = nextUrl
                                            , title = nextTitle
                                            , description = nextDesc
                                            , tagsText = nextTags
                                            , extracting = False
                                            , error = nextErr
                                        }
                              }
                            , Cmd.none
                            )

                        Err _ ->
                            ( updateBookmarkModal
                                (\m -> { m | extracting = False, error = Just t.bookmarkExtractFailed })
                                model
                            , Cmd.none
                            )

                Nothing ->
                    ( model, Cmd.none )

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

        SetComposerBatchMode wantBatch ->
            let
                bf =
                    model.batchForm

                canChat =
                    canUseChatForStaged model.stagedFiles model
            in
            if not wantBatch && not canChat then
                ( model, Cmd.none )

            else
                let
                    nextPreset =
                        if wantBatch && not bf.presetTouched && not (List.isEmpty model.stagedFiles) then
                            inferPresetForStaged model.stagedFiles

                        else
                            bf.preset
                in
                ( { model | batchForm = { bf | modeOverride = Just wantBatch, preset = nextPreset } }, Cmd.none )

        ToggleBatchMoreOptions ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | moreOpen = not bf.moreOpen } }, Cmd.none )

        SubmitUrlBatch ->
            let
                urls =
                    detectBareUrls model.draft
            in
            if List.isEmpty urls || model.batchForm.uploading then
                ( model, Cmd.none )

            else
                submitUrlDigestBatch urls model

        OpenBatchInChat batchId ->
            openBatchInChat batchId model

        ToggleBatchItemsExpanded batchId ->
            let
                nextSet =
                    if Set.member batchId model.expandedBatchIds then
                        Set.remove batchId model.expandedBatchIds

                    else
                        Set.insert batchId model.expandedBatchIds
            in
            ( { model | expandedBatchIds = nextSet }, Cmd.none )

        DownloadBatchItemMetadata batchId itemId filename ->
            ( { model | statusNotice = Just (t.batchDownloadingExport filename) }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "download_item_metadata" )
                    , ( "batchId", Encode.string batchId )
                    , ( "itemId", Encode.string itemId )
                    , ( "filename", Encode.string filename )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        DownloadBatchItemInput batchId itemId filename ->
            ( { model | statusNotice = Just (t.batchDownloadingExport filename) }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "download_item_input" )
                    , ( "batchId", Encode.string batchId )
                    , ( "itemId", Encode.string itemId )
                    , ( "filename", Encode.string filename )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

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

        ToggleJsSandbox ->
            updateSettings (\s -> { s | enableJsSandbox = not s.enableJsSandbox }) model

        TogglePySandbox ->
            updateSettings (\s -> { s | enablePySandbox = not s.enablePySandbox }) model

        ToggleConfirmWebFetch ->
            updateSettings (\s -> { s | confirmWebFetch = not s.confirmWebFetch }) model

        ToggleAutoTrimContext ->
            updateSettings (\s -> { s | autoTrimContext = not s.autoTrimContext }) model

        ToggleAutoReadback ->
            updateSettings (\s -> { s | autoReadback = not s.autoReadback }) model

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
                caps =
                    serverCaps model

                enableAll =
                    not (isAllowAllTools model)

                ( updated, saveCmd ) =
                    updateSettings
                        (\s ->
                            if enableAll then
                                { s
                                    | enableWebFetch = True
                                    , enableJsSandbox = s.enableJsSandbox || not caps.pyodide
                                    , enablePySandbox = True
                                    , confirmWebFetch = False
                                }

                            else
                                { s
                                    | enableWebFetch = False
                                    , enableJsSandbox = False
                                    , enablePySandbox = False
                                    , confirmWebFetch = True
                                }
                        )
                        model
            in
            if enableAll then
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

        DownloadTranscript fmt ->
            let
                payload =
                    encodeTranscriptExport fmt model
            in
            ( { model | statusNotice = Just (t.downloadedTranscript fmt) }
            , downloadTranscript payload
            )

        DismissError ->
            ( { model | errorBanner = Nothing }, Cmd.none )

        DismissNotice ->
            ( { model | statusNotice = Nothing }, Cmd.none )

        RefreshBatches ->
            ( { model | batchLoading = True }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "list" )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        UpdateBatchPreset val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | preset = val, presetTouched = True } }, Cmd.none )

        UpdateBatchModel val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | model = val } }, Cmd.none )

        UpdateBatchTitle val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | title = val } }, Cmd.none )

        SelectBatchLanguageMode mode ->
            let
                bf =
                    model.batchForm
            in
            if mode == "custom" then
                ( { model
                    | batchForm =
                        { bf
                            | customLanguage = True
                            , languageTouched = True
                            , language =
                                if bf.language == "en" || bf.language == "fi" then
                                    ""

                                else
                                    bf.language
                        }
                  }
                , Cmd.none
                )

            else
                ( { model
                    | batchForm =
                        { bf
                            | customLanguage = False
                            , languageTouched = True
                            , language = mode
                        }
                  }
                , Cmd.none
                )

        UpdateBatchLanguage val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | language = val, languageTouched = True } }, Cmd.none )

        UpdateBatchSchemaFields val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | schemaFields = val } }, Cmd.none )

        UpdateBatchReducePrompt val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | reducePrompt = val } }, Cmd.none )

        UpdateBatchTtlHours val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | ttlHours = val } }, Cmd.none )

        ToggleBatchDeleteInputs ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | deleteInputsOnComplete = not bf.deleteInputsOnComplete } }
            , Cmd.none
            )

        TriggerBatchAction actionName batchId ->
            ( model
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string actionName )
                    , ( "batchId", Encode.string batchId )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        ExportBatch batchId fmt ->
            ( { model | statusNotice = Just (t.batchDownloadingExport fmt) }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "export" )
                    , ( "batchId", Encode.string batchId )
                    , ( "format", Encode.string fmt )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        DownloadBatchItemAudio batchId itemId filename ->
            ( model
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "download_item_audio" )
                    , ( "batchId", Encode.string batchId )
                    , ( "itemId", Encode.string itemId )
                    , ( "filename", Encode.string filename )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        SpeakMessage msgId content ->
            if model.speakingMessageId == Just msgId then
                ( { model
                    | speakingMessageId = Nothing
                    , statusNotice = Nothing
                  }
                , audioAction (Encode.object [ ( "action", Encode.string "stop_speak" ) ])
                )

            else
                ( { model
                    | speakingMessageId = Just msgId
                    , statusNotice = Just t.speakingNotice
                    , errorBanner = Nothing
                  }
                , audioAction
                    (Encode.object
                        [ ( "action", Encode.string "speak" )
                        , ( "messageId", Encode.int msgId )
                        , ( "text", Encode.string content )
                        , ( "apiKey", Encode.string (effectiveApiKey model) )
                        , ( "language", Encode.string model.settings.promptLanguage )
                        ]
                    )
                )

        RenderRadioMessage msgId content ->
            ( { model
                | radioLoadingMessageId = Just msgId
                , statusNotice = Just t.retroRadioRendering
                , errorBanner = Nothing
              }
            , audioAction
                (Encode.object
                    [ ( "action", Encode.string "radio" )
                    , ( "messageId", Encode.int msgId )
                    , ( "text", Encode.string content )
                    , ( "apiKey", Encode.string (effectiveApiKey model) )
                    , ( "language", Encode.string model.settings.promptLanguage )
                    , ( "preset", Encode.string "am_night" )
                    , ( "format", Encode.string "ogg" )
                    ]
                )
            )

        BatchEventReceived rawVal ->
            handleBatchEvent rawVal model

        ToggleVoiceInput ->
            case model.audioState of
                AudioIdle ->
                    ( { model | voiceTargetShortcutField = Nothing }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "start" )
                            , ( "apiKey", Encode.string model.settings.apiKey )
                            ]
                        )
                    )

                AudioRecording _ ->
                    ( { model | audioState = AudioTranscribing, statusNotice = Just t.voiceTranscribingStart }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "stop" )
                            , ( "apiKey", Encode.string model.settings.apiKey )
                            ]
                        )
                    )

                AudioTranscribing ->
                    ( model, Cmd.none )

        AudioEventReceived rawVal ->
            case Decode.decodeValue (Decode.field "type" Decode.string) rawVal of
                Ok "recording" ->
                    let
                        isPtt =
                            Decode.decodeValue (Decode.field "autoSubmit" Decode.bool) rawVal
                                |> Result.withDefault False
                    in
                    ( { model
                        | audioState = AudioRecording isPtt
                        , statusNotice =
                            Just
                                (if isPtt then
                                    t.voicePttRecordingNotice

                                 else
                                    t.voiceRecordingNotice
                                )
                        , errorBanner = Nothing
                      }
                    , Cmd.none
                    )

                Ok "transcribing" ->
                    ( { model
                        | audioState = AudioTranscribing
                        , statusNotice = Just t.voiceTranscribingAudio
                        , errorBanner = Nothing
                      }
                    , Cmd.none
                    )

                Ok "transcript" ->
                    let
                        txt =
                            Decode.decodeValue (Decode.field "text" Decode.string) rawVal
                                |> Result.withDefault ""
                                |> String.trim

                        autoSubmitFlag =
                            Decode.decodeValue (Decode.field "autoSubmit" Decode.bool) rawVal
                                |> Result.withDefault False

                        shortcutTarget =
                            case model.armedShortcut of
                                Just sc ->
                                    case model.voiceTargetShortcutField of
                                        Just explicitField ->
                                            if List.member explicitField (shortcutInputFields t sc) then
                                                Just ( sc, explicitField )

                                            else
                                                Nothing

                                        Nothing ->
                                            case missingShortcutInputs t sc model.armedShortcutInputs of
                                                firstMissing :: _ ->
                                                    Just ( sc, firstMissing )

                                                [] ->
                                                    Nothing

                                Nothing ->
                                    Nothing
                    in
                    case shortcutTarget of
                        Just ( sc, targetField ) ->
                            if String.isEmpty txt then
                                ( { model
                                    | audioState = AudioIdle
                                    , voiceTargetShortcutField = Nothing
                                    , statusNotice = Just t.voiceNoSpeech
                                  }
                                , Cmd.none
                                )

                            else
                                let
                                    nextInputs =
                                        Dict.insert targetField txt model.armedShortcutInputs

                                    nextDraft =
                                        renderShortcutPrompt t sc nextInputs

                                    readyModel =
                                        { model
                                            | audioState = AudioIdle
                                            , voiceTargetShortcutField = Nothing
                                            , armedShortcutInputs = nextInputs
                                            , draft = nextDraft
                                            , statusNotice = Just t.voiceTranscribedNotice
                                        }

                                    stillMissing =
                                        missingShortcutInputs t sc nextInputs
                                in
                                if autoSubmitFlag && isShortcutSatisfied t sc readyModel then
                                    submitComposerPrompt readyModel

                                else
                                    let
                                        focusNextCmd =
                                            case stillMissing of
                                                nextField :: _ ->
                                                    let
                                                        nextIdx =
                                                            shortcutInputFields t sc
                                                                |> List.indexedMap Tuple.pair
                                                                |> List.filter (\( _, f ) -> f == nextField)
                                                                |> List.head
                                                                |> Maybe.map Tuple.first
                                                    in
                                                    case nextIdx of
                                                        Just idx ->
                                                            stagedFileAction
                                                                (Encode.object
                                                                    [ ( "action", Encode.string "focus_element" )
                                                                    , ( "id", Encode.string ("shortcut-input-" ++ String.fromInt idx) )
                                                                    ]
                                                                )

                                                        Nothing ->
                                                            Cmd.none

                                                [] ->
                                                    Cmd.none
                                    in
                                    ( readyModel
                                    , Cmd.batch
                                        [ focusNextCmd
                                        , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                                        ]
                                    )

                        Nothing ->
                            let
                                nextDraft =
                                    if String.isEmpty txt then
                                        model.draft

                                    else if String.isEmpty (String.trim model.draft) then
                                        txt

                                    else
                                        model.draft ++ " " ++ txt

                                readyModel =
                                    { model
                                        | audioState = AudioIdle
                                        , voiceTargetShortcutField = Nothing
                                        , draft = nextDraft
                                        , statusNotice =
                                            if String.isEmpty txt then
                                                Just t.voiceNoSpeech

                                            else
                                                Just t.voiceTranscribedNotice
                                    }
                            in
                            if autoSubmitFlag && not (String.isEmpty (String.trim nextDraft)) then
                                submitComposerPrompt readyModel

                            else
                                ( readyModel, Cmd.none )

                Ok "cancelled" ->
                    ( { model | audioState = AudioIdle, voiceTargetShortcutField = Nothing, statusNotice = Nothing }, Cmd.none )

                Ok "error" ->
                    let
                        errCode =
                            Decode.decodeValue (Decode.field "code" Decode.string) rawVal
                                |> Result.withDefault ""

                        rawErrMsg =
                            Decode.decodeValue (Decode.field "message" Decode.string) rawVal
                                |> Result.withDefault ""

                        errMsg =
                            if not (String.isEmpty errCode) then
                                localizePortError t errCode rawErrMsg

                            else if String.isEmpty rawErrMsg then
                                t.voiceFailedDefault

                            else
                                rawErrMsg
                    in
                    ( { model
                        | audioState = AudioIdle
                        , voiceTargetShortcutField = Nothing
                        , errorBanner = Just errMsg
                        , statusNotice = Nothing
                      }
                    , Cmd.none
                    )

                Ok "speak_started" ->
                    let
                        msgId =
                            Decode.decodeValue (Decode.field "messageId" Decode.int) rawVal
                                |> Result.toMaybe
                    in
                    ( { model
                        | speakingMessageId =
                            case msgId of
                                Just _ ->
                                    msgId

                                Nothing ->
                                    model.speakingMessageId
                        , statusNotice = Just t.speakingNotice
                      }
                    , Cmd.none
                    )

                Ok "speak_ended" ->
                    ( { model
                        | speakingMessageId = Nothing
                        , statusNotice =
                            if model.statusNotice == Just t.speakingNotice then
                                Nothing

                            else
                                model.statusNotice
                      }
                    , Cmd.none
                    )

                Ok "speak_error" ->
                    let
                        errMsg =
                            Decode.decodeValue (Decode.field "message" Decode.string) rawVal
                                |> Result.withDefault "Speech synthesis failed."
                    in
                    ( { model
                        | speakingMessageId = Nothing
                        , statusNotice = Nothing
                        , errorBanner = Just errMsg
                      }
                    , Cmd.none
                    )

                Ok "radio_ready" ->
                    let
                        maybeMsgId =
                            Decode.decodeValue (Decode.field "messageId" Decode.int) rawVal
                                |> Result.toMaybe

                        clipUrl =
                            Decode.decodeValue (Decode.field "url" Decode.string) rawVal
                                |> Result.withDefault ""

                        clipFmt =
                            Decode.decodeValue (Decode.field "format" Decode.string) rawVal
                                |> Result.withDefault "ogg"

                        clipTitle =
                            Decode.decodeValue (Decode.field "title" Decode.string) rawVal
                                |> Result.withDefault "AM Broadcast"

                        nextAudios =
                            case maybeMsgId of
                                Just mid ->
                                    if not (String.isEmpty clipUrl) then
                                        Dict.insert mid { url = clipUrl, format = clipFmt, title = clipTitle } model.radioAudios

                                    else
                                        model.radioAudios

                                Nothing ->
                                    model.radioAudios
                    in
                    ( { model
                        | radioLoadingMessageId = Nothing
                        , radioAudios = nextAudios
                        , statusNotice =
                            if model.statusNotice == Just t.retroRadioRendering then
                                Nothing

                            else
                                model.statusNotice
                      }
                    , Cmd.none
                    )

                Ok "radio_error" ->
                    let
                        errMsg =
                            Decode.decodeValue (Decode.field "message" Decode.string) rawVal
                                |> Result.withDefault "Radio broadcast rendering failed."
                    in
                    ( { model
                        | radioLoadingMessageId = Nothing
                        , statusNotice = Nothing
                        , errorBanner = Just errMsg
                      }
                    , Cmd.none
                    )

                _ ->
                    ( model, Cmd.none )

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


updateSettings : (Settings -> Settings) -> Model -> ( Model, Cmd Msg )
updateSettings fn model =
    let
        updated =
            { model | settings = fn model.settings }
    in
    ( updated, persist updated )


defaultPhotoPromptFor : Model -> String
defaultPhotoPromptFor model =
    case model.settings.promptLanguage of
        "fi" ->
            (I18n.translations I18n.Fi).defaultPhotoPrompt

        "en" ->
            (I18n.translations I18n.En).defaultPhotoPrompt

        _ ->
            (activeTranslations model).defaultPhotoPrompt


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
    }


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

            updatedModel =
                { model
                    | streaming = False
                    , nextConvSeq = model.nextConvSeq + 1
                    , statusNotice = trimNotice
                }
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
            updatedModel =
                { model | streaming = True, statusNotice = trimNotice }
        in
        ( updatedModel
        , Cmd.batch [ persist updatedModel, startStream streamReq, scrollBottom forceScroll ]
        )


estimateMessageTokens : ChatMessage -> Int
estimateMessageTokens m =
    let
        tcChars =
            List.foldl (\tc acc -> acc + String.length tc.name + String.length tc.arguments + 16) 0 m.toolCalls

        textChars =
            String.length m.content + String.length m.reasoning + tcChars

        imgTokens =
            List.length m.images * 256
    in
    8 + (textChars // 4) + imgTokens


groupTurns : List ChatMessage -> List (List ChatMessage)
groupTurns messages =
    let
        step m acc =
            case ( m.role, acc ) of
                ( UserRole, _ ) ->
                    [ m ] :: acc

                ( _, [] ) ->
                    [ [ m ] ]

                ( _, cur :: rest ) ->
                    (m :: cur) :: rest
    in
    List.foldl step [] messages
        |> List.map List.reverse
        |> List.reverse


estimatePromptOverhead : Model -> Int
estimatePromptOverhead model =
    let
        sysBase =
            String.trim model.settings.systemPrompt

        dateNote =
            if String.isEmpty (String.trim model.currentDateLabel) then
                ""

            else
                "\n\nCurrent date: " ++ String.trim model.currentDateLabel ++ "."

        filesNote =
            attachedFilesSummary
                (model.settings.enableJsSandbox || model.settings.enablePySandbox)
                model.attachedFiles

        fullSys =
            String.trim (sysBase ++ dateNote ++ filesNote)

        sysToks =
            if String.isEmpty fullSys then
                0

            else
                8 + (String.length fullSys // 4)

        toolToks =
            List.length (buildEnabledTools model) * 120
    in
    32 + sysToks + toolToks


estimateDraftTokens : Model -> Int
estimateDraftTokens model =
    if isBusy model then
        0

    else
        let
            draftChars =
                String.length (String.trim model.draft)

            photoCount =
                List.length model.pendingPhotos
        in
        if draftChars == 0 && photoCount == 0 then
            0

        else
            8 + (draftChars // 4) + (photoCount * 256)


estimateConversationTokens : Model -> Conversation -> Int
estimateConversationTokens model conv =
    let
        findLastWithStats msgs =
            case msgs of
                [] ->
                    Nothing

                m :: rest ->
                    case findLastWithStats rest of
                        Just found ->
                            Just found

                        Nothing ->
                            case m.stats of
                                Just st ->
                                    if st.promptTokens + st.completionTokens > 0 then
                                        Just ( st.promptTokens + st.completionTokens, rest )

                                    else
                                        Nothing

                                Nothing ->
                                    Nothing

        draftToks =
            estimateDraftTokens model
    in
    case findLastWithStats conv.messages of
        Just ( baseTokens, afterMsgs ) ->
            baseTokens + List.sum (List.map estimateMessageTokens afterMsgs) + draftToks

        Nothing ->
            estimatePromptOverhead model + List.sum (List.map estimateMessageTokens conv.messages) + draftToks


compactTextHeadTail : Int -> Int -> String -> String
compactTextHeadTail headChars tailChars text =
    let
        totalLen =
            String.length text

        minKeep =
            headChars + tailChars + 48
    in
    if totalLen <= minKeep then
        text

    else
        let
            omitted =
                totalLen - headChars - tailChars
        in
        String.left headChars text
            ++ "\n...[compacted "
            ++ String.fromInt omitted
            ++ " chars]...\n"
            ++ String.right tailChars text


packMessagesToBudget :
    Int
    -> List ChatMessage
    -> { messages : List ChatMessage, compactedCount : Int, droppedCount : Int }
packMessagesToBudget budget messages =
    let
        sumTokens msgs =
            List.sum (List.map estimateMessageTokens msgs)

        stripTurnReasoning turn =
            List.foldr
                (\m ( accMsgs, accCount ) ->
                    if m.role == AssistantRole && not (String.isEmpty m.reasoning) then
                        ( { m | reasoning = "" } :: accMsgs, accCount + 1 )

                    else
                        ( m :: accMsgs, accCount )
                )
                ( [], 0 )
                turn

        compactTurnTools headChars tailChars turn =
            List.foldr
                (\m ( accMsgs, accCount ) ->
                    if m.role == ToolRole && String.length m.content > (headChars + tailChars + 48) then
                        ( { m | content = compactTextHeadTail headChars tailChars m.content } :: accMsgs
                        , accCount + 1
                        )

                    else
                        ( m :: accMsgs, accCount )
                )
                ( [], 0 )
                turn

        mapOlderTurns fn turns =
            let
                total =
                    List.length turns
            in
            List.indexedMap
                (\idx turn ->
                    if idx + 1 < total then
                        fn turn

                    else
                        ( turn, 0 )
                )
                turns
                |> List.foldr
                    (\( t, c ) ( accT, accC ) -> ( t :: accT, c + accC ))
                    ( [], 0 )
    in
    if sumTokens messages <= budget then
        { messages = messages, compactedCount = 0, droppedCount = 0 }

    else
        let
            turns1 =
                groupTurns messages

            -- Pass 1: strip reasoning from older turns
            ( turns2, reasoningCompacted ) =
                mapOlderTurns stripTurnReasoning turns1

            msgs2 =
                List.concat turns2
        in
        if sumTokens msgs2 <= budget then
            { messages = msgs2, compactedCount = reasoningCompacted, droppedCount = 0 }

        else
            let
                -- Pass 2: compact bulky tool outputs in older turns
                ( turns3, toolsCompacted ) =
                    mapOlderTurns (compactTurnTools 240 120) turns2

                msgs3 =
                    List.concat turns3
            in
            if sumTokens msgs3 <= budget then
                { messages = msgs3
                , compactedCount = reasoningCompacted + toolsCompacted
                , droppedCount = 0
                }

            else
                let
                    -- Pass 3: drop whole oldest turns until within budget (keeping latest turn)
                    ( keptMsgs, droppedCount ) =
                        trimMessagesToBudget budget msgs3
                in
                if sumTokens keptMsgs <= budget then
                    { messages = keptMsgs
                    , compactedCount = reasoningCompacted + toolsCompacted
                    , droppedCount = droppedCount
                    }

                else
                    let
                        -- Pass 4: last-resort compaction of older tool outputs inside the latest turn
                        latestLen =
                            List.length keptMsgs

                        ( finalMsgs, latestCompacted ) =
                            List.indexedMap
                                (\idx m ->
                                    if idx + 1 < latestLen && m.role == ToolRole && String.length m.content > 648 then
                                        ( { m | content = compactTextHeadTail 400 200 m.content }, 1 )

                                    else if idx + 1 < latestLen && m.role == AssistantRole && not (String.isEmpty m.reasoning) then
                                        ( { m | reasoning = "" }, 1 )

                                    else
                                        ( m, 0 )
                                )
                                keptMsgs
                                |> List.foldr
                                    (\( m, c ) ( accM, accC ) -> ( m :: accM, c + accC ))
                                    ( [], 0 )
                    in
                    { messages = finalMsgs
                    , compactedCount = reasoningCompacted + toolsCompacted + latestCompacted
                    , droppedCount = droppedCount
                    }


trimMessagesToBudget : Int -> List ChatMessage -> ( List ChatMessage, Int )
trimMessagesToBudget budget messages =
    let
        turns =
            groupTurns messages

        turnTokens t =
            List.sum (List.map estimateMessageTokens t)

        dropLoop remaining dropped =
            case remaining of
                [] ->
                    ( [], dropped )

                [ only ] ->
                    ( only, dropped )

                oldest :: rest ->
                    let
                        totalToks =
                            List.sum (List.map turnTokens remaining)
                    in
                    if totalToks <= budget then
                        ( List.concat remaining, dropped )

                    else
                        dropLoop rest (dropped + List.length oldest)
    in
    dropLoop turns 0


trimConversationInPlace : Int -> List ChatMessage -> ( List ChatMessage, Int )
trimConversationInPlace budget messages =
    let
        turns =
            groupTurns messages
    in
    case turns of
        [] ->
            ( [], 0 )

        [ only ] ->
            ( only, 0 )

        oldest :: rest ->
            -- Always drop at least the oldest turn when user clicks Trim, then continue until <= budget
            let
                ( kept, moreDropped ) =
                    trimMessagesToBudget budget (List.concat rest)
            in
            ( kept, List.length oldest + moreDropped )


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
                            , images = []
                            , generatedFiles = []
                            , photoRefs = []
                            , batchId = Nothing
                            , cancelled = False
                            , thinkingMs = 0
                            }
                        )
                        turn.toolResults

                nextAssistantId =
                    model.nextMsgId + List.length toolMsgs

                nextAssistantMsg =
                    emptyAssistantMessage nextAssistantId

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


toolCallSignature : ToolCall -> String
toolCallSignature tc =
    let
        normName =
            String.toLower (String.trim tc.name)
    in
    if normName == "web_fetch" then
        "web_fetch:" ++ String.trim (extractUrlArg tc.arguments)

    else if normName == "web_browse" then
        let
            u =
                String.trim (extractUrlArg tc.arguments)

            acts =
                String.join "|" (extractActionsSummary tc.arguments)
        in
        "web_browse:" ++ u ++ "::" ++ acts

    else if normName == "web_search" then
        "web_search:" ++ String.toLower (String.trim (extractQueryArg tc.arguments))

    else
        normName ++ ":" ++ String.trim tc.arguments


hasDuplicateToolCallInTurn : ToolCall -> Conversation -> Bool
hasDuplicateToolCallInTurn target conv =
    let
        targetSig =
            toolCallSignature target

        collectPriorCalls msgs acc =
            case msgs of
                [] ->
                    acc

                m :: rest ->
                    if m.role == UserRole then
                        acc

                    else if m.role == AssistantRole then
                        let
                            earlierCalls =
                                List.filter (\tc -> tc.id /= target.id) m.toolCalls
                        in
                        collectPriorCalls rest (earlierCalls ++ acc)

                    else
                        collectPriorCalls rest acc

        priorCalls =
            collectPriorCalls (List.reverse conv.messages) []
    in
    List.any (\tc -> toolCallSignature tc == targetSig) priorCalls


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

                        else if nextCall.name == "run_js" then
                            t.runningJsSandbox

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


maxToolOutputChars : Model -> Int
maxToolOutputChars model =
    case model.health of
        HealthOk h ->
            if h.maxContextLen > 0 && h.maxContextLen <= 4096 then
                3500

            else if h.maxContextLen > 0 && h.maxContextLen <= 8192 then
                6000

            else
                8000

        _ ->
            8000


dispatchToolCall : Model -> ToolCall -> Cmd Msg
dispatchToolCall model call =
    executeTool
        (Encode.object
            [ ( "callId", Encode.string call.id )
            , ( "name", Encode.string call.name )
            , ( "arguments", Encode.string call.arguments )
            , ( "apiKey", Encode.string model.settings.apiKey )
            , ( "maxOutputChars", Encode.int (maxToolOutputChars model) )
            , ( "availableTools", Encode.list Encode.string (buildEnabledToolNames model) )
            , ( "promptLanguage", Encode.string model.settings.promptLanguage )
            , ( "files"
              , Encode.object
                    (List.map (\f -> ( f.name, Encode.string f.content )) model.attachedFiles)
              )
            ]
        )


buildEnabledToolNames : Model -> List String
buildEnabledToolNames model =
    let
        srv =
            case model.health of
                HealthOk h ->
                    { fetch = h.webFetch && not h.offline
                    , browser = h.webFetchBrowser && not h.offline
                    , search = h.webSearch && not h.offline
                    , qjs = h.quickjs
                    , py = h.pyodide
                    }

                _ ->
                    { fetch = True
                    , browser = False
                    , search = True
                    , qjs = True
                    , py = True
                    }
    in
    (if model.settings.enableWebFetch && srv.search then
        [ "web_search" ]

     else
        []
    )
        ++ (if model.settings.enableWebFetch && srv.fetch then
                [ "web_fetch" ]

            else
                []
           )
        ++ (if model.settings.enableWebFetch && srv.fetch && srv.browser then
                [ "web_browse" ]

            else
                []
           )
        ++ (if model.settings.enableJsSandbox && srv.qjs then
                [ "run_js" ]

            else
                []
           )
        ++ (if model.settings.enablePySandbox && srv.py then
                [ "run_python", "create_pdf" ]

            else
                []
           )
        ++ (if not (List.isEmpty model.attachedFiles) then
                [ "read_document", "search_document" ]

            else
                []
           )


extractUrlArg : String -> String
extractUrlArg rawArgs =
    Decode.decodeString (Decode.field "url" Decode.string) rawArgs
        |> Result.withDefault rawArgs


extractQueryArg : String -> String
extractQueryArg rawArgs =
    Decode.decodeString (Decode.field "query" Decode.string) rawArgs
        |> Result.withDefault rawArgs


extractActionsSummary : String -> List String
extractActionsSummary rawArgs =
    let
        scalarStringDecoder : Decoder String
        scalarStringDecoder =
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
                ]

        actionLineDecoder : Decoder String
        actionLineDecoder =
            Decode.map5
                (\atype target val key ms ->
                    let
                        t =
                            String.toLower (String.trim atype)

                        effectiveKey =
                            if String.isEmpty (String.trim key) then
                                val

                            else
                                key
                    in
                    case t of
                        "fill" ->
                            "fill \"" ++ target ++ "\" = \"" ++ val ++ "\""

                        "select" ->
                            "select \"" ++ target ++ "\" = \"" ++ val ++ "\""

                        "click" ->
                            "click \"" ++ target ++ "\""

                        "press" ->
                            if String.isEmpty target then
                                "press " ++ effectiveKey

                            else
                                "press " ++ effectiveKey ++ " on \"" ++ target ++ "\""

                        "wait" ->
                            "wait " ++ String.fromInt ms ++ "ms"

                        _ ->
                            t
                )
                (optionalField "type" Decode.string "")
                (optionalField "target" Decode.string "")
                (optionalField "value" scalarStringDecoder "")
                (optionalField "key" scalarStringDecoder "")
                (optionalField "ms" Decode.int 1000)
    in
    Decode.decodeString (Decode.field "actions" (Decode.list actionLineDecoder)) rawArgs
        |> Result.withDefault []


isSafePngDataUrl : String -> Bool
isSafePngDataUrl url =
    String.startsWith "data:image/png;base64," url


isSafeDataImageUrl : String -> Bool
isSafeDataImageUrl url =
    String.startsWith "data:image/png;base64," url
        || String.startsWith "data:image/jpeg;base64," url
        || String.startsWith "data:image/webp;base64," url


safeDataFileMimePrefixes : List String
safeDataFileMimePrefixes =
    [ "data:image/png;base64,"
    , "data:image/jpeg;base64,"
    , "data:image/webp;base64,"
    , "data:image/gif;base64,"
    , "data:text/csv;base64,"
    , "data:text/tab-separated-values;base64,"
    , "data:text/plain;base64,"
    , "data:application/json;base64,"
    , "data:application/pdf;base64,"
    , "data:application/vnd.openxmlformats-officedocument."
    , "data:application/vnd.oasis.opendocument."
    , "data:application/zip;base64,"
    , "data:application/octet-stream;base64,"
    ]


safeDownloadExtensions : List String
safeDownloadExtensions =
    [ ".png", ".jpg", ".jpeg", ".webp", ".gif", ".csv", ".tsv", ".txt", ".json", ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".zip" ]


sanitizeDownloadFilename : String -> String
sanitizeDownloadFilename rawName =
    let
        isBidiOrControl c =
            let
                code =
                    Char.toCode c
            in
            code < 32
                || code == 127
                || (code >= 0x202A && code <= 0x202E)
                || (code >= 0x2066 && code <= 0x2069)
                || code == 0x200E
                || code == 0x200F

        cleaned =
            rawName
                |> String.trim
                |> String.filter (\c -> not (isBidiOrControl c) && c /= '/' && c /= '\\')

        lower =
            String.toLower cleaned
    in
    if List.any (\ext -> String.endsWith ext lower) safeDownloadExtensions then
        cleaned

    else
        ""


isSafeDataFileUrl : String -> Bool
isSafeDataFileUrl url =
    let
        lower =
            String.toLower (String.trim url)
    in
    String.contains ";base64," lower
        && List.any (\prefix -> String.startsWith prefix lower) safeDataFileMimePrefixes


promptContainsExactUrl : String -> String -> Bool
promptContainsExactUrl targetUrl prompt =
    let
        trimmedTarget =
            String.trim targetUrl

        stripLeading ch s =
            if String.startsWith ch s then
                stripLeading ch (String.dropLeft 1 s)

            else
                s

        stripTrailing ch s =
            if String.endsWith ch s then
                stripTrailing ch (String.dropRight 1 s)

            else
                s

        cleanToken tok =
            tok
                |> stripLeading "("
                |> stripLeading "["
                |> stripLeading "<"
                |> stripLeading "\""
                |> stripLeading "'"
                |> stripTrailing "."
                |> stripTrailing ","
                |> stripTrailing ";"
                |> stripTrailing ":"
                |> stripTrailing "!"
                |> stripTrailing "?"
                |> stripTrailing ")"
                |> stripTrailing "]"
                |> stripTrailing ">"
                |> stripTrailing "\""
                |> stripTrailing "'"
    in
    if String.isEmpty trimmedTarget then
        False

    else
        prompt
            |> String.words
            |> List.map cleanToken
            |> List.member trimmedTarget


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


showToast : String -> Model -> ( Model, Cmd Msg )
showToast msgText model =
    let
        tid =
            model.nextToastId
    in
    ( { model
        | toast = Just { id = tid, text = msgText }
        , nextToastId = tid + 1
      }
    , scheduleToastDismiss tid
    )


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


startThinkingIfNeeded : Int -> Model -> ( Model, Cmd Msg )
startThinkingIfNeeded msgId model =
    case model.thinkingStartMs of
        Just ( activeMsgId, _ ) ->
            if activeMsgId == msgId then
                ( model, Cmd.none )

            else
                ( { model | thinkingStartMs = Just ( msgId, model.nowMs ) }
                , setThinkingTimer True
                )

        Nothing ->
            ( { model | thinkingStartMs = Just ( msgId, model.nowMs ) }
            , setThinkingTimer True
            )


commitThinkingIfActive : String -> Int -> Model -> ( Model, Cmd Msg )
commitThinkingIfActive cid msgId model =
    case model.thinkingStartMs of
        Just ( activeMsgId, startMs ) ->
            if activeMsgId == msgId then
                let
                    elapsed =
                        max 0 (model.nowMs - startMs)

                    updated =
                        updateConvMessage cid msgId (\m -> { m | thinkingMs = max m.thinkingMs elapsed }) model
                in
                ( { updated | thinkingStartMs = Nothing }, setThinkingTimer False )

            else
                ( model, Cmd.none )

        Nothing ->
            ( model, Cmd.none )


clearThinkingTimer : Model -> ( Model, Cmd Msg )
clearThinkingTimer model =
    if model.thinkingStartMs /= Nothing then
        ( { model | thinkingStartMs = Nothing }, setThinkingTimer False )

    else
        ( model, Cmd.none )



-- TOOL DEFINITIONS


buildEnabledTools : Model -> List Encode.Value
buildEnabledTools model =
    let
        srv =
            case model.health of
                HealthOk h ->
                    { fetch = h.webFetch && not h.offline
                    , browser = h.webFetchBrowser && not h.offline
                    , search = h.webSearch && not h.offline
                    , qjs = h.quickjs
                    , py = h.pyodide
                    }

                _ ->
                    { fetch = True
                    , browser = False
                    , search = True
                    , qjs = True
                    , py = True
                    }

        webSearchTool =
            if model.settings.enableWebFetch && srv.search then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_search" )
                            , ( "description", Encode.string "Search shared server service bookmarks first and then the public web, returning ranked titles, URLs, and snippets. Results marked [Bookmark] are saved preferred service URLs on this server—prefer them when interacting with that service. Use concise queries in the site/region's native language (and site:<domain> when targeting a specific domain). Search snippets are incomplete previews: for opening hours, menus, schedules, holiday exceptions, or prices, fetch the official primary URL with web_fetch and cite source URLs. Skip search and call web_fetch or web_browse directly if the user already named a specific domain or URL." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "query"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Concise search query." )
                                                    ]
                                              )
                                            , ( "max_results"
                                              , Encode.object
                                                    [ ( "type", Encode.string "integer" )
                                                    , ( "description", Encode.string "Number of results to return (1-10, default 5)." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "query" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        webFetchDesc =
            if srv.browser then
                "Fetch a public HTTP/HTTPS web page and return readable Markdown with preserved inline links [text](url) and [Navigation links] (automatically renders JS/SPA pages when needed). Use optional 'query' keywords to focus extraction on relevant sections of long pages. Always copy URLs verbatim from web_search results or page links. For interactive pages requiring clicking, typing, or form/timetable lookup, use web_browse instead."

            else
                "Fetch a public HTTP/HTTPS web page and return extracted readable text/Markdown with preserved links. Use optional 'query' keywords to focus extraction on relevant sections of long pages. Always copy URLs verbatim from web_search results or page links."

        webFetchTool =
            if model.settings.enableWebFetch && srv.fetch then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_fetch" )
                            , ( "description", Encode.string webFetchDesc )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "url"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Public http:// or https:// URL to fetch." )
                                                    ]
                                              )
                                            , ( "query"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional topic keywords from the user's question (not generic words like 'article text') to focus extraction on long pages." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "url" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        webBrowseTool =
            if model.settings.enableWebFetch && srv.fetch && srv.browser then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_browse" )
                            , ( "description", Encode.string "Open a public HTTP/HTTPS web page in headless Chromium, optionally run UI actions, and return readable Markdown plus [Interactive elements]. Each call starts a fresh page from url (stateless)—always include prior fill/click steps in the same actions array when clicking dropdown results. For autocomplete/dropdown search inputs (such as station or timetable lookups), run fill alone first to inspect dropdown options in [Interactive elements], then chain fill + click on the exact option text. Match target to the label/placeholder shown in [Interactive elements]." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "url"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Public http:// or https:// URL to open in headless Chromium." )
                                                    ]
                                              )
                                            , ( "actions"
                                              , Encode.object
                                                    [ ( "type", Encode.string "array" )
                                                    , ( "description", Encode.string "Optional ordered UI steps (max 6) executed in headless Chromium after loading url: fill {type:'fill', target, value}, click {type:'click', target}, press {type:'press', key, target?}, select {type:'select', target, value}, wait {type:'wait', ms}. Match target to the label, placeholder, or link text shown in [Interactive elements]." )
                                                    , ( "items"
                                                      , Encode.object
                                                            [ ( "type", Encode.string "object" )
                                                            , ( "properties"
                                                              , Encode.object
                                                                    [ ( "type"
                                                                      , Encode.object
                                                                            [ ( "type", Encode.string "string" )
                                                                            , ( "enum", Encode.list Encode.string [ "fill", "click", "press", "select", "wait" ] )
                                                                            ]
                                                                      )
                                                                    , ( "target", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                                    , ( "value", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                                    , ( "key", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                                    , ( "ms", Encode.object [ ( "type", Encode.string "integer" ) ] )
                                                                    ]
                                                              )
                                                            , ( "required", Encode.list Encode.string [ "type" ] )
                                                            ]
                                                      )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "url" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        jsTool =
            if model.settings.enableJsSandbox && srv.qjs then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "run_js" )
                            , ( "description", Encode.string "Run JavaScript inside an isolated QuickJS WebAssembly sandbox (no network/DOM). Use console.log() or return a value. Any user-attached files are available read-only in global FILES[filename]." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "code"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "JavaScript code to execute." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "code" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        isCacheOnly =
            case model.health of
                HealthOk h ->
                    h.pyodideCacheMode == "cache-only"

                _ ->
                    False

        pyDesc =
            case model.pyodidePackages of
                Just pkgs ->
                    if isCacheOnly then
                        if List.isEmpty pkgs then
                            "Run Python inside an isolated Pyodide WebAssembly sandbox (no network, cache-only offline mode). Only Python standard library modules are currently cached (no third-party wheels). Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). Attached files are available in FILES[filename] and /files/<filename>."

                        else
                            "Run Python inside an isolated Pyodide WebAssembly sandbox (no network, cache-only offline mode). Available pre-cached packages: " ++ String.join ", " pkgs ++ ". Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). Attached files are available in FILES[filename] and /files/<filename>."

                    else if List.isEmpty pkgs then
                        "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile. Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

                    else
                        "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile; already cached for instant startup: " ++ String.join ", " pkgs ++ " (all other listed packages install automatically on demand). Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

                Nothing ->
                    "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile. Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

        pyTool =
            if model.settings.enablePySandbox && srv.py then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "run_python" )
                            , ( "description", Encode.string pyDesc )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "code"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Python code to execute." )
                                                    ]
                                              )
                                            , ( "packages"
                                              , Encode.object
                                                    [ ( "type", Encode.string "array" )
                                                    , ( "items", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                    , ( "description", Encode.string "Optional Pyodide packages to load (e.g. ['numpy', 'pandas', 'matplotlib'])." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "code" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                , Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "create_pdf" )
                            , ( "description", Encode.string "Convert Markdown, plain text, articles, summaries, or tables into a downloadable PDF file. Prefer this tool whenever the user asks to create, export, save, or print content as a PDF (fast, reliable, handles Unicode/Finnish text, headings, lists, tables, and code blocks automatically). For custom matplotlib charts embedded in a PDF, use run_python." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "content"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Markdown or plain text content to render into the PDF document." )
                                                    ]
                                              )
                                            , ( "filename"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional output filename ending in .pdf (default 'document.pdf')." )
                                                    ]
                                              )
                                            , ( "title"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional document title heading." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "content" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []
        docTools =
            if not (List.isEmpty model.attachedFiles) then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "read_document" )
                            , ( "description", Encode.string "Read a specific page, slide, sheet, or section of a user-attached PDF, Office document (DOCX/PPTX/XLSX/ODT/ODS/ODP), or text file. Prefer passing 'section' (e.g. '1') or using search_document first on large files." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "file"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Exact filename of the attached file." )
                                                    ]
                                              )
                                            , ( "section"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional page/slide/section number or range (e.g. '1', '1-3') or sheet name (e.g. 'Sheet1')." )
                                                    ]
                                              )
                                            , ( "start"
                                              , Encode.object
                                                    [ ( "type", Encode.string "integer" )
                                                    , ( "description", Encode.string "Optional character offset (default 0)." )
                                                    ]
                                              )
                                            , ( "limit"
                                              , Encode.object
                                                    [ ( "type", Encode.string "integer" )
                                                    , ( "description", Encode.string "Optional max characters to return (default 12000, max 16000)." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "file" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                , Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "search_document" )
                            , ( "description", Encode.string "Search for keywords across all pages, slides, sheets, or lines of an attached document and return matching snippets with locations." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "file"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Exact filename of the attached file." )
                                                    ]
                                              )
                                            , ( "query"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Case-insensitive search query." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "file", "query" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []
    in
    docTools ++ webSearchTool ++ webFetchTool ++ webBrowseTool ++ jsTool ++ pyTool



-- HTTP & PERSISTENCE


fetchHealth : String -> Cmd Msg
fetchHealth apiKey =
    Http.request
        { method = "GET"
        , headers = authHttpHeaders apiKey
        , url = "/health"
        , body = Http.emptyBody
        , expect = Http.expectJson GotHealth healthDecoder
        , timeout = Just 15000
        , tracker = Nothing
        }


authHttpHeaders : String -> List Http.Header
authHttpHeaders apiKey =
    if String.isEmpty (String.trim apiKey) then
        []

    else
        [ Http.header "Authorization" ("Bearer " ++ String.trim apiKey) ]


harnessHttpHeaders : String -> String -> List Http.Header
harnessHttpHeaders harnessToken apiKey =
    let
        tok =
            String.trim harnessToken
    in
    authHttpHeaders apiKey
        ++ (if String.isEmpty tok then
                []

            else
                [ Http.header "X-RKLLM-Harness-Token" tok ]
           )


fetchBookmarksCmd : String -> Cmd Msg
fetchBookmarksCmd apiKey =
    Http.request
        { method = "GET"
        , headers = authHttpHeaders apiKey
        , url = "/v1/bookmarks?limit=200"
        , body = Http.emptyBody
        , expect = Http.expectJson GotBookmarks (optionalField "bookmarks" (Decode.list serverBookmarkDecoder) [])
        , timeout = Just 15000
        , tracker = Nothing
        }


postBookmarkCmd : String -> String -> Bool -> { url : String, title : String, description : String, tags : List String } -> Cmd Msg
postBookmarkCmd apiKey harnessToken closeModal payload =
    Http.request
        { method = "POST"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/bookmarks"
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "url", Encode.string payload.url )
                    , ( "title", Encode.string payload.title )
                    , ( "description", Encode.string payload.description )
                    , ( "tags", Encode.list Encode.string payload.tags )
                    ]
                )
        , expect = Http.expectJson (GotSavedBookmark closeModal) (Decode.field "bookmark" serverBookmarkDecoder)
        , timeout = Just 15000
        , tracker = Nothing
        }


putBookmarkCmd : String -> String -> String -> { url : String, title : String, description : String, tags : List String } -> Cmd Msg
putBookmarkCmd apiKey harnessToken bookmarkId payload =
    Http.request
        { method = "PUT"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/bookmarks/" ++ bookmarkId
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "url", Encode.string payload.url )
                    , ( "title", Encode.string payload.title )
                    , ( "description", Encode.string payload.description )
                    , ( "tags", Encode.list Encode.string payload.tags )
                    ]
                )
        , expect = Http.expectJson (GotSavedBookmark True) (Decode.field "bookmark" serverBookmarkDecoder)
        , timeout = Just 15000
        , tracker = Nothing
        }


deleteBookmarkCmd : String -> String -> String -> String -> Cmd Msg
deleteBookmarkCmd apiKey harnessToken bookmarkId bmTitle =
    Http.request
        { method = "DELETE"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/bookmarks/" ++ bookmarkId
        , body = Http.emptyBody
        , expect = Http.expectWhatever (GotDeletedBookmark bmTitle)
        , timeout = Just 15000
        , tracker = Nothing
        }


pyodideAvailableDecoder : Decoder (List String)
pyodideAvailableDecoder =
    optionalField "packages" (Decode.list Decode.string) []


postSelectModel : String -> String -> Cmd Msg
postSelectModel apiKey targetModel =
    let
        headers =
            if String.isEmpty (String.trim apiKey) then
                []

            else
                [ Http.header "Authorization" ("Bearer " ++ String.trim apiKey) ]
    in
    Http.request
        { method = "POST"
        , headers = headers
        , url = "/v1/models/select"
        , body = Http.jsonBody (Encode.object [ ( "model", Encode.string targetModel ) ])
        , expect = Http.expectJson GotSwitchModel healthDecoder
        , timeout = Just 180000
        , tracker = Nothing
        }


postClearKvCache : String -> Cmd Msg
postClearKvCache apiKey =
    let
        headers =
            if String.isEmpty (String.trim apiKey) then
                []

            else
                [ Http.header "Authorization" ("Bearer " ++ String.trim apiKey) ]
    in
    Http.request
        { method = "POST"
        , headers = headers
        , url = "/v1/kv_cache/clear"
        , body = Http.emptyBody
        , expect = Http.expectWhatever GotClearKvCache
        , timeout = Just 15000
        , tracker = Nothing
        }


persist : Model -> Cmd Msg
persist model =
    saveState
        (Encode.object
            ([ ( "conversations", Encode.list encodeConversation model.conversations )
             , ( "activeId", Encode.string model.activeId )
             , ( "settings", encodeSettings model.settings )
             , ( "openTabIds", Encode.list Encode.string model.openTabIds )
             ]
                ++ (case model.customShortcuts of
                        Just list ->
                            [ ( "shortcuts", Encode.list encodeShortcut list ) ]

                        Nothing ->
                            [ ( "shortcuts", Encode.null ) ]
                   )
            )
        )



-- SUBSCRIPTIONS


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



-- VIEW


activeConversation : Model -> Conversation
activeConversation model =
    model.conversations
        |> List.filter (\c -> c.id == model.activeId)
        |> List.head
        |> Maybe.withDefault (newConversation model.activeId)


view : Model -> Html Msg
view model =
    let
        t =
            activeTranslations model

        conv =
            activeConversation model
    in
    div [ Attr.class "app" ]
        [ a [ Attr.href "#main-content", Attr.class "skip-link" ] [ text t.skipToMain ]
        , div
            [ Attr.id "sidebar-backdrop"
            , Attr.classList [ ( "backdrop", True ), ( "open", model.sidebarOpen ) ]
            , Attr.attribute "aria-hidden" "true"
            , Events.onClick CloseSidebar
            ]
            []
        , viewSidebar model
        , main_ [ Attr.id "main-content", Attr.tabindex -1, Attr.class "main" ]
            [ viewTopbar model
            , viewQueuePanel model
            , div [ Attr.class "messages-stage" ]
                [ viewMessages model conv
                , viewScrollToBottomButton model conv
                ]
            , viewComposer model
            ]
        , viewShortcutModal model
        , viewBookmarkModal model
        , viewModelPickerSheet model
        , viewMessageActionSheet model
        , viewLightbox model
        , viewComposerToolsSheet model
        , viewChatActionSheet model
        , viewRenameChatModal model
        , viewToast model
        ]


type alias ServerCaps =
    { webFetch : Bool
    , webFetchBackend : String
    , webFetchBrowser : Bool
    , webSearch : Bool
    , webSearchBackend : String
    , quickjs : Bool
    , pyodide : Bool
    , pyodideCacheMode : String
    , docs : Bool
    , vision : Bool
    , anyVision : Bool
    , asr : Bool
    , tts : Bool
    , radio : Bool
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
            , quickjs = h.quickjs
            , pyodide = h.pyodide
            , pyodideCacheMode = h.pyodideCacheMode
            , docs = h.docs
            , vision = h.vision
            , anyVision = preferredVisionModel model /= Nothing
            , asr = h.asr
            , tts = h.tts
            , radio = h.radio
            }

        _ ->
            { webFetch = True
            , webFetchBackend = "auto"
            , webFetchBrowser = False
            , webSearch = True
            , webSearchBackend = "ddg"
            , quickjs = True
            , pyodide = True
            , pyodideCacheMode = "disabled"
            , docs = False
            , vision = False
            , anyVision = False
            , asr = False
            , tts = False
            , radio = False
            }


hasActiveCapabilities : Model -> Bool
hasActiveCapabilities model =
    let
        caps =
            serverCaps model
    in
    model.settings.enableThinking
        || (model.settings.enableWebFetch && (caps.webFetch || caps.webSearch))
        || (model.settings.enableJsSandbox && caps.quickjs)
        || (model.settings.enablePySandbox && caps.pyodide)


isAllowAllTools : Model -> Bool
isAllowAllTools model =
    let
        caps =
            serverCaps model

        s =
            model.settings

        hasWeb =
            caps.webFetch || caps.webSearch

        hasAnyTool =
            hasWeb || caps.quickjs || caps.pyodide
    in
    hasAnyTool
        && (not hasWeb || (s.enableWebFetch && not s.confirmWebFetch))
        && (caps.pyodide || not caps.quickjs || s.enableJsSandbox)
        && (not caps.pyodide || s.enablePySandbox)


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


viewStatusDotButton : Model -> Html Msg
viewStatusDotButton model =
    let
        t =
            activeTranslations model

        ( dotClass, dotTitle ) =
            case model.health of
                HealthLoading ->
                    ( "status-dot", t.connecting )

                HealthError _ ->
                    ( "status-dot err", t.serverUnreachableOffline )

                HealthOk h ->
                    let
                        isSwitching =
                            model.switchingModel /= Nothing || h.switchingTo /= Nothing
                    in
                    if isSwitching then
                        ( "status-dot busy", t.switchingModelDot h.model h.offline )

                    else if h.busy || isBusy model then
                        ( "status-dot busy", t.busyDot h.model h.offline )

                    else
                        ( "status-dot ok", t.readyDot h.model h.offline )
    in
    button
        [ Attr.type_ "button"
        , Attr.class "status-dot-btn"
        , Attr.title dotTitle
        , Attr.attribute "aria-label" dotTitle
        , Events.onClick RefreshHealth
        ]
        [ span [ Attr.class dotClass, Attr.attribute "aria-hidden" "true" ] [] ]


viewSidebar : Model -> Html Msg
viewSidebar model =
    let
        t =
            activeTranslations model

        caps =
            serverCaps model

        hasMessages =
            not (List.isEmpty (activeConversation model).messages)
    in
    aside
        ([ Attr.id "sidebar-drawer"
         , Attr.classList [ ( "sidebar", True ), ( "open", model.sidebarOpen ) ]
         , Attr.attribute "aria-label" t.menuAndSettings
         , Attr.attribute "aria-hidden"
            (if model.sidebarOpen then
                "false"

             else
                "true"
            )
         ]
            ++ (if model.sidebarOpen then
                    []

                else
                    [ Attr.attribute "inert" "" ]
               )
        )
        [ div [ Attr.class "sidebar-header" ]
            [ div [ Attr.class "brand" ]
                [ img [ Attr.src "/icon.svg", Attr.alt (sidebarBrandTitle model) ] []
                , span [] [ text (sidebarBrandTitle model) ]
                , viewStatusDotButton model
                ]
            , div [ Attr.class "sidebar-header-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon"
                    , Attr.title t.newChat
                    , Attr.attribute "aria-label" t.newChat
                    , Attr.disabled (isBusy model)
                    , Events.onClick NewChat
                    ]
                    [ Icons.squarePen 17 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon"
                    , Attr.attribute "data-drawer-close" "true"
                    , Attr.title t.closeMenu
                    , Attr.attribute "aria-label" t.closeMenu
                    , Events.onClick CloseSidebar
                    ]
                    [ Icons.close 18 ]
                ]
            ]
        , div [ Attr.class "drawer-toggles" ]
            [ if caps.webFetch || caps.webSearch then
                let
                    webTip =
                        if caps.webSearch && caps.webFetchBrowser then
                            t.webTooltipSearchBrowser

                        else if caps.webSearch then
                            t.webTooltipSearch

                        else if caps.webFetchBrowser then
                            t.webTooltipBrowser

                        else
                            t.webTooltip
                in
                viewToggleChip
                    { label = t.web
                    , title = webTip
                    , active = model.settings.enableWebFetch
                    , icon = Icons.globe 14
                    , msg = ToggleWebFetch
                    }

              else
                text ""
            , if caps.pyodide then
                viewToggleChip
                    { label = t.pythonLabel
                    , title = t.pythonTooltip
                    , active = model.settings.enablePySandbox
                    , icon = Icons.terminal 14
                    , msg = TogglePySandbox
                    }

              else
                text ""
            , viewToggleChip
                { label =
                    let
                        trimmedBudget =
                            String.trim model.settings.thinkingBudget
                    in
                    if model.settings.enableThinking && (String.toInt trimmedBudget |> Maybe.withDefault 0) > 0 then
                        t.thinking ++ " (" ++ trimmedBudget ++ ")"

                    else
                        t.thinking
                , title = t.thinkingTooltip
                , active = model.settings.enableThinking
                , icon = Icons.sparkles 14
                , msg = ToggleThinking
                }
            ]
        , div [ Attr.class "drawer-tabs", Attr.attribute "role" "tablist", Attr.attribute "aria-label" t.menuSections ]
            [ button
                [ Attr.type_ "button"
                , Attr.id "drawer-tab-chats"
                , Attr.classList [ ( "drawer-tab", True ), ( "active", model.drawerTab == ChatsTab ) ]
                , Attr.attribute "role" "tab"
                , Attr.attribute "aria-controls" "drawer-tabpanel-chats"
                , Attr.tabindex
                    (if model.drawerTab == ChatsTab then
                        0

                     else
                        -1
                    )
                , Attr.attribute "aria-selected"
                    (if model.drawerTab == ChatsTab then
                        "true"

                     else
                        "false"
                    )
                , Events.onClick (SelectDrawerTab ChatsTab)
                ]
                [ Icons.messageSquare 14
                , span [] [ text t.chats ]
                ]
            , if isBatchesEnabled model then
                let
                    activeBatchCount =
                        case model.health of
                            HealthOk h ->
                                h.batches |> Maybe.map .activeBatches |> Maybe.withDefault 0

                            _ ->
                                0
                in
                button
                    [ Attr.type_ "button"
                    , Attr.id "drawer-tab-batches"
                    , Attr.classList [ ( "drawer-tab", True ), ( "active", model.drawerTab == BatchesTab ) ]
                    , Attr.attribute "role" "tab"
                    , Attr.attribute "aria-controls" "drawer-tabpanel-batches"
                    , Attr.tabindex
                        (if model.drawerTab == BatchesTab then
                            0

                         else
                            -1
                        )
                    , Attr.attribute "aria-selected"
                        (if model.drawerTab == BatchesTab then
                            "true"

                         else
                            "false"
                        )
                    , Events.onClick (SelectDrawerTab BatchesTab)
                    ]
                    [ Icons.fileText 14
                    , span [] [ text t.batchesTab ]
                    , if activeBatchCount > 0 then
                        span [ Attr.class "drawer-tab-badge" ] [ text (String.fromInt activeBatchCount) ]

                      else
                        text ""
                    ]

              else
                text ""
            , button
                [ Attr.type_ "button"
                , Attr.id "drawer-tab-settings"
                , Attr.classList [ ( "drawer-tab", True ), ( "active", model.drawerTab == SettingsTab ) ]
                , Attr.attribute "role" "tab"
                , Attr.attribute "aria-controls" "drawer-tabpanel-settings"
                , Attr.tabindex
                    (if model.drawerTab == SettingsTab then
                        0

                     else
                        -1
                    )
                , Attr.attribute "aria-selected"
                    (if model.drawerTab == SettingsTab then
                        "true"

                     else
                        "false"
                    )
                , Events.onClick (SelectDrawerTab SettingsTab)
                ]
                [ Icons.sliders 14
                , span [] [ text t.settings ]
                ]
            ]
        , case model.drawerTab of
            ChatsTab ->
                viewSidebarChatsPanel model

            BatchesTab ->
                viewDrawerBatches model

            SettingsTab ->
                viewDrawerSettings model caps
        , case ( model.drawerTab, model.lastDeletedChat ) of
            ( ChatsTab, Just undo ) ->
                div
                    [ Attr.class "chat-undo-bar"
                    , Attr.attribute "role" "status"
                    , Attr.attribute "aria-live" "polite"
                    ]
                    [ span [ Attr.class "chat-undo-text" ]
                        [ text (t.deletedChatNotice (conversationTitle t undo.conversation)) ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn btn-sm chat-undo-btn"
                        , Attr.disabled (isBusy model)
                        , Events.onClick UndoDeleteChat
                        ]
                        [ Icons.rotateCcw 13
                        , span [] [ text t.undo ]
                        ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs"
                        , Attr.title t.dismiss
                        , Attr.attribute "aria-label" t.dismissUndo
                        , Events.onClick DismissUndoDelete
                        ]
                        [ Icons.close 12 ]
                    ]

            _ ->
                text ""
        , div [ Attr.class "sidebar-footer" ]
            [ div [ Attr.class "drawer-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm drawer-action-btn"
                    , Attr.title t.exportMarkdownTitle
                    , Attr.attribute "aria-label" t.exportMarkdownAria
                    , Attr.disabled (not hasMessages)
                    , Events.onClick (DownloadTranscript "md")
                    ]
                    [ Icons.download 14
                    , span [] [ text "MD" ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm drawer-action-btn"
                    , Attr.title t.exportJsonTitle
                    , Attr.attribute "aria-label" t.exportJsonAria
                    , Attr.disabled (not hasMessages)
                    , Events.onClick (DownloadTranscript "json")
                    ]
                    [ Icons.braces 14
                    , span [] [ text "JSON" ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm drawer-action-btn"
                    , Attr.title t.clearKvTitle
                    , Attr.attribute "aria-label" t.clearKvAria
                    , Attr.disabled (isBusy model)
                    , Events.onClick ClearKvCache
                    ]
                    [ Icons.rotateCcw 14
                    , span [] [ text "KV" ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-sm"
                    , Attr.title t.refreshServerStatus
                    , Attr.attribute "aria-label" t.refreshServerStatus
                    , Events.onClick RefreshHealth
                    ]
                    [ Icons.refresh 14 ]
                ]
            , div [ Attr.class "drawer-status" ]
                [ case model.health of
                    HealthOk h ->
                        span []
                            [ text (t.ctxSummary h.maxContextLen h.chatTemplate h.checkpoint) ]

                    HealthLoading ->
                        span [] [ text t.connectingToRkllm ]

                    HealthError errKind ->
                        span []
                            [ text
                                (case errKind of
                                    HealthDisconnected ->
                                        t.healthDisconnected

                                    HealthOffline ->
                                        t.healthOffline
                                )
                            ]
                ]
            ]
        ]


viewToggleChip : { label : String, title : String, active : Bool, icon : Html Msg, msg : Msg } -> Html Msg
viewToggleChip cfg =
    button
        [ Attr.type_ "button"
        , Attr.classList [ ( "toggle-chip", True ), ( "active", cfg.active ) ]
        , Attr.title cfg.title
        , Attr.attribute "aria-pressed"
            (if cfg.active then
                "true"

             else
                "false"
            )
        , Events.onClick cfg.msg
        ]
        [ cfg.icon
        , span [] [ text cfg.label ]
        ]


viewSettingHelpButton : Model -> String -> String -> Html Msg
viewSettingHelpButton model key labelText =
    let
        t =
            activeTranslations model

        isOpen =
            model.openSettingHelp == Just key

        ariaText =
            t.settingHelpAria labelText
    in
    button
        [ Attr.type_ "button"
        , Attr.classList [ ( "setting-help-btn", True ), ( "active", isOpen ) ]
        , Attr.title ariaText
        , Attr.attribute "aria-label" ariaText
        , Attr.attribute "aria-expanded"
            (if isOpen then
                "true"

             else
                "false"
            )
        , Events.onClick (ToggleSettingHelp key)
        ]
        [ Icons.helpCircle 14 ]


viewSettingHelpBox : Model -> String -> String -> Html Msg
viewSettingHelpBox model key bodyText =
    if model.openSettingHelp == Just key then
        div
            [ Attr.class "setting-help-box"
            , Attr.attribute "role" "note"
            ]
            [ text bodyText ]

    else
        text ""


viewDrawerSettings : Model -> ServerCaps -> Html Msg
viewDrawerSettings model caps =
    let
        t =
            activeTranslations model

        hasAnyTool =
            caps.webFetch || caps.quickjs || caps.pyodide
    in
    div
        [ Attr.id "drawer-tabpanel-settings"
        , Attr.class "drawer-settings"
        , Attr.attribute "role" "tabpanel"
        , Attr.attribute "aria-labelledby" "drawer-tab-settings"
        ]
        [ div [ Attr.class "settings-group" ]
            [ span [ Attr.class "settings-group-title" ] [ text t.settingsBasic ]
            , viewModelSettingField model
            , div [ Attr.class "field" ]
                [ div [ Attr.class "field-header" ]
                    [ label [ Attr.for "setting-system-prompt" ] [ text t.systemPrompt ]
                    , viewSettingHelpButton model "systemPrompt" t.systemPrompt
                    ]
                , viewSettingHelpBox model "systemPrompt" t.helpSystemPrompt
                , textarea
                    [ Attr.id "setting-system-prompt"
                    , Attr.rows 3
                    , Attr.value model.settings.systemPrompt
                    , Events.onInput UpdateSystemPrompt
                    ]
                    []
                ]
            , div [ Attr.class "field" ]
                [ div [ Attr.class "field-header" ]
                    [ span [ Attr.class "field-label", Attr.id "setting-language-label" ] [ text t.languageLabel ]
                    , viewSettingHelpButton model "language" t.languageLabel
                    ]
                , viewSettingHelpBox model "language" t.helpLanguage
                , div
                    [ Attr.class "theme-seg"
                    , Attr.attribute "role" "radiogroup"
                    , Attr.attribute "aria-labelledby" "setting-language-label"
                    ]
                    (List.map
                        (\( val, lbl ) ->
                            button
                                [ Attr.type_ "button"
                                , Attr.classList
                                    [ ( "theme-seg-btn", True )
                                    , ( "active", model.settings.language == val )
                                    ]
                                , Attr.attribute "role" "radio"
                                , Attr.tabindex
                                    (if model.settings.language == val then
                                        0

                                     else
                                        -1
                                    )
                                , Attr.attribute "aria-checked"
                                    (if model.settings.language == val then
                                        "true"

                                     else
                                        "false"
                                    )
                                , Events.onClick (UpdateLanguage val)
                                ]
                                [ text lbl ]
                        )
                        [ ( "auto", t.languageAuto ), ( "en", t.languageEn ), ( "fi", t.languageFi ) ]
                    )
                ]
            , div [ Attr.class "field" ]
                [ div [ Attr.class "field-header" ]
                    [ span [ Attr.class "field-label", Attr.id "setting-theme-label" ] [ text t.themeLabel ]
                    , viewSettingHelpButton model "theme" t.themeLabel
                    ]
                , viewSettingHelpBox model "theme" t.helpTheme
                , div
                    [ Attr.class "theme-seg"
                    , Attr.attribute "role" "radiogroup"
                    , Attr.attribute "aria-labelledby" "setting-theme-label"
                    ]
                    (List.map
                        (\( val, lbl ) ->
                            button
                                [ Attr.type_ "button"
                                , Attr.classList
                                    [ ( "theme-seg-btn", True )
                                    , ( "active", model.settings.theme == val )
                                    ]
                                , Attr.attribute "role" "radio"
                                , Attr.tabindex
                                    (if model.settings.theme == val then
                                        0

                                     else
                                        -1
                                    )
                                , Attr.attribute "aria-checked"
                                    (if model.settings.theme == val then
                                        "true"

                                     else
                                        "false"
                                    )
                                , Events.onClick (UpdateTheme val)
                                ]
                                [ text lbl ]
                        )
                        [ ( "auto", t.themeAuto ), ( "light", t.themeLight ), ( "dark", t.themeDark ) ]
                    )
                ]
            ]
        , div [ Attr.class "settings-advanced" ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "settings-advanced-toggle"
                , Attr.attribute "aria-expanded"
                    (if model.advancedSettingsOpen then
                        "true"

                     else
                        "false"
                    )
                , Attr.attribute "aria-controls" "settings-advanced-body"
                , Events.onClick ToggleAdvancedSettings
                ]
                [ span [] [ text t.settingsAdvanced ]
                , span [ Attr.class "chevron-icon" ] [ Icons.chevronDown 15 ]
                ]
            , if model.advancedSettingsOpen then
                div [ Attr.id "settings-advanced-body", Attr.class "settings-advanced-body" ]
                    [ if hasAnyTool then
                        div [ Attr.class "field" ]
                            [ div [ Attr.class "field-header" ]
                                [ label
                                    [ Attr.class "toggle-pill"
                                    , Attr.title t.allowAllToolsTooltip
                                    ]
                                    [ input
                                        [ Attr.type_ "checkbox"
                                        , Attr.checked (isAllowAllTools model)
                                        , Events.onClick ToggleAllowAllTools
                                        ]
                                        []
                                    , span [] [ text t.allowAllTools ]
                                    ]
                                , viewSettingHelpButton model "allowAllTools" t.allowAllTools
                                ]
                            , viewSettingHelpBox model "allowAllTools" t.helpAllowAllTools
                            ]

                      else
                        text ""
                    , if caps.webFetch || caps.webSearch then
                        div [ Attr.class "field" ]
                            [ div [ Attr.class "field-header" ]
                                [ label [ Attr.class "toggle-pill" ]
                                    [ input
                                        [ Attr.type_ "checkbox"
                                        , Attr.checked model.settings.confirmWebFetch
                                        , Events.onClick ToggleConfirmWebFetch
                                        ]
                                        []
                                    , span [] [ text t.confirmWebFetch ]
                                    ]
                                , viewSettingHelpButton model "confirmWebFetch" t.confirmWebFetch
                                ]
                            , viewSettingHelpBox model "confirmWebFetch" t.helpConfirmWebFetch
                            ]

                      else
                        text ""
                    , if caps.quickjs then
                        div [ Attr.class "field" ]
                            [ div [ Attr.class "field-header" ]
                                [ label
                                    [ Attr.class "toggle-pill"
                                    , Attr.title t.jsTooltip
                                    ]
                                    [ input
                                        [ Attr.type_ "checkbox"
                                        , Attr.checked model.settings.enableJsSandbox
                                        , Events.onClick ToggleJsSandbox
                                        ]
                                        []
                                    , span [] [ text t.enableJsSandboxLabel ]
                                    ]
                                , viewSettingHelpButton model "enableJsSandbox" t.enableJsSandboxLabel
                                ]
                            , viewSettingHelpBox model "enableJsSandbox" t.helpEnableJsSandbox
                            ]

                      else
                        text ""
                    , if caps.tts then
                        div [ Attr.class "field" ]
                            [ div [ Attr.class "field-header" ]
                                [ label [ Attr.class "toggle-pill" ]
                                    [ input
                                        [ Attr.type_ "checkbox"
                                        , Attr.checked model.settings.autoReadback
                                        , Events.onClick ToggleAutoReadback
                                        ]
                                        []
                                    , span [] [ text t.autoReadbackLabel ]
                                    ]
                                , viewSettingHelpButton model "autoReadback" t.autoReadbackLabel
                                ]
                            , viewSettingHelpBox model "autoReadback" t.helpAutoReadback
                            ]

                      else
                        text ""
                    , div [ Attr.class "field" ]
                        [ div [ Attr.class "field-header" ]
                            [ label
                                [ Attr.class "toggle-pill"
                                , Attr.title t.autoTrimContextTooltip
                                ]
                                [ input
                                    [ Attr.type_ "checkbox"
                                    , Attr.checked model.settings.autoTrimContext
                                    , Events.onClick ToggleAutoTrimContext
                                    ]
                                    []
                                , span [] [ text t.autoTrimContext ]
                                ]
                            , viewSettingHelpButton model "autoTrimContext" t.autoTrimContext
                            ]
                        , viewSettingHelpBox model "autoTrimContext" t.helpAutoTrimContext
                        ]
                    , div [ Attr.class "field" ]
                        [ div [ Attr.class "field-row" ]
                            [ div [ Attr.class "field" ]
                                [ div [ Attr.class "field-header" ]
                                    [ label [ Attr.for "setting-temperature" ] [ text t.temperature ]
                                    , viewSettingHelpButton model "temperature" t.temperature
                                    ]
                                , input
                                    [ Attr.id "setting-temperature"
                                    , Attr.type_ "number"
                                    , Attr.step "0.1"
                                    , Attr.min "0"
                                    , Attr.max "2"
                                    , Attr.placeholder t.autoPlaceholder
                                    , Attr.value model.settings.temperature
                                    , Events.onInput UpdateTemperature
                                    ]
                                    []
                                ]
                            , div [ Attr.class "field" ]
                                [ div [ Attr.class "field-header" ]
                                    [ label [ Attr.for "setting-max-tokens" ] [ text t.maxTokens ]
                                    , viewSettingHelpButton model "maxTokens" t.maxTokens
                                    ]
                                , input
                                    [ Attr.id "setting-max-tokens"
                                    , Attr.type_ "number"
                                    , Attr.min "1"
                                    , Attr.placeholder t.autoPlaceholder
                                    , Attr.value model.settings.maxTokens
                                    , Events.onInput UpdateMaxTokens
                                    ]
                                    []
                                ]
                            , div [ Attr.class "field" ]
                                [ div [ Attr.class "field-header" ]
                                    [ label [ Attr.for "setting-thinking-budget" ] [ text t.thinkingBudget ]
                                    , viewSettingHelpButton model "thinkingBudget" t.thinkingBudget
                                    ]
                                , input
                                    [ Attr.id "setting-thinking-budget"
                                    , Attr.type_ "number"
                                    , Attr.min "32"
                                    , Attr.max "8192"
                                    , Attr.placeholder t.autoPlaceholder
                                    , Attr.value model.settings.thinkingBudget
                                    , Events.onInput UpdateThinkingBudget
                                    ]
                                    []
                                , div [ Attr.class "think-budget-presets" ]
                                    (List.map
                                        (\( val, lbl ) ->
                                            button
                                                [ Attr.type_ "button"
                                                , Attr.classList
                                                    [ ( "think-budget-pill", True )
                                                    , ( "active", String.trim model.settings.thinkingBudget == val )
                                                    ]
                                                , Events.onClick (UpdateThinkingBudget val)
                                                ]
                                                [ text lbl ]
                                        )
                                        [ ( "", t.thinkingBudgetAuto ), ( "256", "256" ), ( "512", "512" ), ( "1024", "1024" ) ]
                                    )
                                ]
                            ]
                        , viewSettingHelpBox model "temperature" t.helpTemperature
                        , viewSettingHelpBox model "maxTokens" t.helpMaxTokens
                        , viewSettingHelpBox model "thinkingBudget" t.helpThinkingBudget
                        ]
                    , if isApiKeyRequired model then
                        div [ Attr.class "field" ]
                            [ div [ Attr.class "field-header" ]
                                [ label [ Attr.for "setting-api-key" ] [ text t.apiKey ]
                                , viewSettingHelpButton model "apiKey" t.apiKey
                                ]
                            , viewSettingHelpBox model "apiKey" t.helpApiKey
                            , input
                                [ Attr.id "setting-api-key"
                                , Attr.type_ "password"
                                , Attr.placeholder t.apiKeyPlaceholder
                                , Attr.value model.settings.apiKey
                                , Events.onInput UpdateApiKey
                                ]
                                []
                            , div [ Attr.class "field-header" ]
                                [ label [ Attr.class "toggle" ]
                                    [ input
                                        [ Attr.type_ "checkbox"
                                        , Attr.checked model.settings.rememberApiKey
                                        , Events.onCheck (\_ -> ToggleRememberApiKey)
                                        ]
                                        []
                                    , span [] [ text t.rememberApiKey ]
                                    ]
                                , viewSettingHelpButton model "rememberApiKey" t.rememberApiKey
                                ]
                            , viewSettingHelpBox model "rememberApiKey" t.helpRememberApiKey
                            ]

                      else
                        text ""
                    ]

              else
                text ""
            ]
        , viewBookmarksSettingsGroup model
        ]


viewBookmarksSettingsGroup : Model -> Html Msg
viewBookmarksSettingsGroup model =
    let
        t =
            activeTranslations model

        q =
            String.toLower (String.trim model.bookmarkSearchQuery)

        matchesQuery bm =
            if String.isEmpty q then
                True

            else
                String.contains q (String.toLower bm.title)
                    || String.contains q (String.toLower bm.url)
                    || String.contains q (String.toLower bm.description)
                    || List.any (\tag -> String.contains q (String.toLower tag)) bm.tags

        filtered =
            List.filter matchesQuery model.bookmarks
    in
    div [ Attr.class "settings-group" ]
        [ div [ Attr.class "field-header" ]
            [ span [ Attr.class "settings-group-title" ] [ text t.bookmarksSectionTitle ]
            , span [ Attr.class "muted-hint" ] [ text (t.bookmarkCountBadge (List.length model.bookmarks)) ]
            ]
        , div [ Attr.class "shortcut-modal-hint" ] [ text t.bookmarksSectionHint ]
        , div [ Attr.class "bookmarks-toolbar" ]
            [ input
                [ Attr.type_ "search"
                , Attr.placeholder t.bookmarksSearchPlaceholder
                , Attr.value model.bookmarkSearchQuery
                , Events.onInput UpdateBookmarkSearchQuery
                ]
                []
            , button
                [ Attr.type_ "button"
                , Attr.class "btn btn-sm"
                , Attr.title t.bookmarksAddBtn
                , Events.onClick OpenCreateBookmarkModal
                ]
                [ Icons.plus 13 ]
            , button
                [ Attr.type_ "button"
                , Attr.class "btn btn-sm"
                , Attr.title t.refresh
                , Attr.disabled model.bookmarksLoading
                , Events.onClick RefreshBookmarks
                ]
                [ Icons.refresh 13 ]
            ]
        , if List.isEmpty filtered then
            div [ Attr.class "shortcut-modal-hint" ] [ text t.bookmarksEmpty ]

          else
            div [ Attr.class "bookmarks-list" ]
                (List.map
                    (\bm ->
                        div [ Attr.class "bookmark-card" ]
                            [ div [ Attr.class "bookmark-card-header" ]
                                [ span [ Attr.class "bookmark-card-title" ] [ text bm.title ]
                                , div [ Attr.class "bookmark-card-actions" ]
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn-icon btn-icon-xs"
                                        , Attr.title t.bookmarkEditTitle
                                        , Events.onClick (OpenEditBookmarkModal bm)
                                        ]
                                        [ Icons.pencil 12 ]
                                    , button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn-icon btn-icon-xs"
                                        , Attr.title t.delete
                                        , Events.onClick (DeleteBookmark bm)
                                        ]
                                        [ Icons.trash 12 ]
                                    ]
                                ]
                            , if isSafeMarkdownLinkUrl bm.url then
                                a
                                    [ Attr.class "bookmark-card-url"
                                    , Attr.href bm.url
                                    , Attr.target "_blank"
                                    , Attr.rel "noopener noreferrer"
                                    ]
                                    [ text bm.url ]

                              else
                                span [ Attr.class "bookmark-card-url" ] [ text bm.url ]
                            , if String.isEmpty bm.description then
                                text ""

                              else
                                div [ Attr.class "bookmark-card-desc" ] [ text bm.description ]
                            , if List.isEmpty bm.tags then
                                text ""

                              else
                                div [ Attr.class "bookmark-tags" ]
                                    (List.map (\tag -> span [ Attr.class "bookmark-tag" ] [ text tag ]) bm.tags)
                            ]
                    )
                    filtered
                )
        ]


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


viewModelSettingField : Model -> Html Msg
viewModelSettingField model =
    let
        t =
            activeTranslations model
    in
    case model.health of
        HealthOk h ->
            let
                interactiveIds =
                    if List.isEmpty h.modelsInfo then
                        h.models

                    else
                        h.modelsInfo
                            |> List.filter .interactive
                            |> List.map .id

                hiddenNonInteractiveCount =
                    h.modelsInfo
                        |> List.filter (\m -> not m.interactive)
                        |> List.length

                isActiveNonInteractive =
                    h.modelsInfo
                        |> List.any (\m -> m.id == h.model && not m.interactive)

                availableModels =
                    if List.isEmpty interactiveIds then
                        [ h.model ]

                    else if List.member h.model interactiveIds then
                        interactiveIds

                    else
                        h.model :: interactiveIds

                shownModel =
                    model.switchingModel
                        |> Maybe.withDefault
                            (h.switchingTo |> Maybe.withDefault h.model)
            in
            div [ Attr.class "field" ]
                [ div [ Attr.class "field-header" ]
                    [ if List.length availableModels > 1 then
                        label [ Attr.for "setting-active-model" ] [ text t.activeChatModel ]

                      else
                        span [ Attr.class "field-label" ] [ text t.activeChatModel ]
                    , viewSettingHelpButton model "model" t.activeChatModel
                    ]
                , viewSettingHelpBox model "model" t.helpModel
                , if List.length availableModels > 1 then
                    select
                        [ Attr.id "setting-active-model"
                        , Attr.class "settings-model-select"
                        , Attr.attribute "aria-label" t.selectChatModelAria
                        , Attr.title t.switchChatModelTitle
                        , Attr.disabled (isBusy model)
                        , Events.onInput SelectModel
                        ]
                        (List.map
                            (\mid ->
                                let
                                    suffix =
                                        if model.switchingModel == Just mid || h.switchingTo == Just mid then
                                            t.optionLoadingSuffix

                                        else if mid == h.model && isActiveNonInteractive then
                                            t.optionBatchOnlySuffix

                                        else
                                            ""
                                in
                                option
                                    [ Attr.value mid
                                    , Attr.selected (mid == shownModel)
                                    ]
                                    [ text (mid ++ suffix) ]
                            )
                            availableModels
                        )

                  else
                    div
                        [ Attr.class "model-pill"
                        , Attr.style "width" "100%"
                        , Attr.style "justify-content" "flex-start"
                        ]
                        [ span [ Attr.class "status-dot ok", Attr.attribute "aria-hidden" "true" ] []
                        , span [ Attr.class "model-pill-name" ]
                            [ text
                                (h.model
                                    ++ (if isActiveNonInteractive then
                                            t.optionBatchOnlySuffix

                                        else
                                            ""
                                       )
                                )
                            ]
                        ]
                , if hiddenNonInteractiveCount > 0 then
                    span
                        [ Attr.style "font-size" "11.5px"
                        , Attr.style "color" "var(--text-muted)"
                        ]
                        [ text (t.hiddenBatchOnlyHint hiddenNonInteractiveCount) ]

                  else
                    text ""
                ]

        HealthLoading ->
            div [ Attr.class "field" ]
                [ div [ Attr.class "field-header" ]
                    [ span [ Attr.class "field-label" ] [ text t.activeModel ]
                    , viewSettingHelpButton model "model" t.activeModel
                    ]
                , viewSettingHelpBox model "model" t.helpModel
                , span [ Attr.style "font-size" "12.5px", Attr.style "color" "var(--text-muted)" ] [ text t.connecting ]
                ]

        HealthError _ ->
            div [ Attr.class "field" ]
                [ div [ Attr.class "field-header" ]
                    [ span [ Attr.class "field-label" ] [ text t.activeModel ]
                    , viewSettingHelpButton model "model" t.activeModel
                    ]
                , viewSettingHelpBox model "model" t.helpModel
                , span [ Attr.style "font-size" "12.5px", Attr.style "color" "var(--danger)" ] [ text t.healthOffline ]
                ]


viewSidebarChatsPanel : Model -> Html Msg
viewSidebarChatsPanel model =
    let
        t =
            activeTranslations model

        query =
            String.trim model.chatSearchQuery |> String.toLower

        matchesConv conv =
            if String.isEmpty query then
                True

            else
                String.contains query (String.toLower (conversationTitle t conv))
                    || List.any (\m -> String.contains query (String.toLower m.content)) conv.messages

        filtered =
            List.filter matchesConv model.conversations

        sortByRecent list =
            List.sortWith (\a b -> compare b.updatedAt a.updatedAt) list

        pinnedList =
            filtered |> List.filter .pinned |> sortByRecent

        unpinnedList =
            filtered |> List.filter (not << .pinned)

        dayMs =
            86400000

        todayStart =
            model.todayStartMs

        effectiveTs conv =
            if conv.updatedAt > 0 then
                conv.updatedAt

            else if conv.id == model.activeId then
                model.nowMs

            else
                0

        buckets =
            if todayStart > 0 then
                { today = unpinnedList |> List.filter (\c -> effectiveTs c >= todayStart) |> sortByRecent
                , yesterday = unpinnedList |> List.filter (\c -> let ts = effectiveTs c in ts < todayStart && ts >= todayStart - dayMs) |> sortByRecent
                , last7 = unpinnedList |> List.filter (\c -> let ts = effectiveTs c in ts < todayStart - dayMs && ts >= todayStart - 7 * dayMs) |> sortByRecent
                , older = unpinnedList |> List.filter (\c -> effectiveTs c < todayStart - 7 * dayMs) |> sortByRecent
                }

            else
                { today = [], yesterday = [], last7 = [], older = sortByRecent unpinnedList }

        renderGroup key heading list =
            if List.isEmpty list then
                []

            else
                ( "group-" ++ key, div [ Attr.class "chat-group-heading" ] [ text heading ] )
                    :: List.map (\conv -> ( conv.id, viewChatItem model conv )) list

        keyedRows =
            if List.isEmpty filtered then
                [ ( "empty", div [ Attr.class "chat-search-empty" ] [ text t.noMatchingChats ] ) ]

            else if todayStart <= 0 && List.isEmpty pinnedList then
                List.map (\conv -> ( conv.id, viewChatItem model conv )) buckets.older

            else
                renderGroup "pinned" t.chatGroupPinned pinnedList
                    ++ renderGroup "today" t.chatGroupToday buckets.today
                    ++ renderGroup "yesterday" t.chatGroupYesterday buckets.yesterday
                    ++ renderGroup "last7" t.chatGroupLast7Days buckets.last7
                    ++ renderGroup "older" t.chatGroupOlder buckets.older
    in
    div
        [ Attr.id "drawer-tabpanel-chats"
        , Attr.class "chat-panel"
        , Attr.attribute "role" "tabpanel"
        , Attr.attribute "aria-labelledby" "drawer-tab-chats"
        ]
        [ div [ Attr.class "chat-search-wrap" ]
            [ span [ Attr.class "chat-search-icon", Attr.attribute "aria-hidden" "true" ] [ Icons.search 14 ]
            , input
                [ Attr.id "chat-search-input"
                , Attr.type_ "search"
                , Attr.class "chat-search-input"
                , Attr.placeholder t.searchChatsPlaceholder
                , Attr.attribute "aria-label" t.searchChatsPlaceholder
                , Attr.value model.chatSearchQuery
                , Events.onInput UpdateChatSearch
                ]
                []
            , if not (String.isEmpty model.chatSearchQuery) then
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs chat-search-clear"
                    , Attr.title t.clearSearchAria
                    , Attr.attribute "aria-label" t.clearSearchAria
                    , Events.onClick (UpdateChatSearch "")
                    ]
                    [ Icons.close 12 ]

              else
                text ""
            ]
        , Html.Keyed.node "div"
            [ Attr.class "chat-list" ]
            keyedRows
        ]


viewChatItem : Model -> Conversation -> Html Msg
viewChatItem model conv =
    let
        t =
            activeTranslations model

        title =
            conversationTitle t conv

        deleteDisabled =
            not (canSwitchChat model) || conv.pendingJob /= Nothing

        selectDisabled =
            not (canSwitchChat model)
    in
    div
        [ Attr.class "chat-item-swipe"
        , Attr.attribute "data-chat-id" conv.id
        , Attr.attribute "data-swipe-disabled"
            (if deleteDisabled then
                "true"

             else
                "false"
            )
        ]
        [ div [ Attr.class "chat-item-swipe-bg", Attr.attribute "aria-hidden" "true" ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "chat-item-swipe-action"
                , Attr.title t.deleteChat
                , Attr.attribute "aria-label" (t.deleteNamed title)
                , Attr.tabindex -1
                , Attr.disabled deleteDisabled
                , Events.onClick (DeleteChat conv.id)
                ]
                [ Icons.trash 15
                , span [ Attr.class "chat-item-swipe-label" ] [ text t.delete ]
                ]
            ]
        , div
            [ Attr.classList
                [ ( "chat-item", True )
                , ( "active", conv.id == model.activeId )
                ]
            ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "chat-item-title"
                , Attr.disabled selectDisabled
                , Events.onClick (SelectChat conv.id)
                ]
                [ if conv.pinned then
                    span [ Attr.class "chat-item-pin", Attr.attribute "aria-hidden" "true" ] [ Icons.pin 12 ]

                  else
                    Icons.messageSquare 14
                , span [ Attr.class "chat-item-text" ] [ text title ]
                , case conv.pendingJob of
                    Just _ ->
                        span
                            [ Attr.class "chat-pending-dot"
                            , Attr.title t.backgroundGenInProgress
                            ]
                            []

                    Nothing ->
                        text ""
                ]
            , button
                [ Attr.type_ "button"
                , Attr.class "chat-item-more"
                , Attr.title t.chatActionsTitle
                , Attr.attribute "aria-label" (t.chatActionsTitle ++ ": " ++ title)
                , Attr.attribute "aria-haspopup" "dialog"
                , Events.onClick (OpenChatMenu conv.id)
                ]
                [ Icons.moreHorizontal 15 ]
            ]
        ]


viewTopbar : Model -> Html Msg
viewTopbar model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        openTabs =
            model.openTabIds
                |> List.filterMap (\tid -> conversationById tid model)

        tabBar =
            div [ Attr.class "chat-tabs", Attr.attribute "role" "tablist", Attr.attribute "aria-label" t.openChatsAria ]
                (List.map (viewTopbarTab model) openTabs)

        modelPill =
            case model.health of
                HealthOk h ->
                    let
                        shownModel =
                            model.switchingModel
                                |> Maybe.withDefault
                                    (h.switchingTo |> Maybe.withDefault h.model)

                        isSwitching =
                            model.switchingModel /= Nothing || h.switchingTo /= Nothing
                    in
                    button
                        [ Attr.type_ "button"
                        , Attr.class "topbar-model-pill"
                        , Attr.title t.chooseModelTitle
                        , Attr.attribute "aria-label" (t.chooseModelTitle ++ ": " ++ shownModel)
                        , Attr.attribute "aria-haspopup" "dialog"
                        , Attr.attribute "aria-expanded"
                            (if model.modelPickerOpen then
                                "true"

                             else
                                "false"
                            )
                        , Events.onClick ToggleModelPicker
                        ]
                        [ if isSwitching then
                            span [ Attr.class "model-pill-switching-dot", Attr.attribute "aria-hidden" "true" ] []

                          else
                            text ""
                        , span [ Attr.class "topbar-model-name" ] [ text shownModel ]
                        , Icons.chevronDown 13
                        ]

                _ ->
                    text ""

        queueBadge =
            case model.health of
                HealthOk h ->
                    let
                        qDepth =
                            max h.queued h.queue.depth

                        showPill =
                            qDepth > 0 || h.busy || h.queue.busy || model.queuePanelOpen

                        activeShort =
                            case h.queue.active of
                                Just act ->
                                    if act.phase == "generate" && act.completionTokens > 0 then
                                        t.queuePillTokens act.completionTokens

                                    else if act.phase == "prefill" then
                                        t.queuePillPrefill (I18n.formatDurationShort lang act.elapsedMs)

                                    else if act.phase == "vision" then
                                        t.queuePillVision

                                    else if act.phase == "switching_model" then
                                        t.queuePillLoading

                                    else
                                        t.queuePillBusy (I18n.formatDurationShort lang act.elapsedMs)

                                Nothing ->
                                    if h.switchingTo /= Nothing then
                                        t.queuePillLoading

                                    else
                                        t.queuePillBusyShort

                        pillLabel =
                            if qDepth > 0 then
                                t.queuePillDepth qDepth activeShort

                            else if h.busy || h.queue.busy then
                                activeShort

                            else
                                t.queuePillEmpty
                    in
                    if showPill then
                        button
                            [ Attr.type_ "button"
                            , Attr.classList
                                [ ( "queue-pill", True )
                                , ( "has-queue", qDepth > 0 )
                                , ( "open", model.queuePanelOpen )
                                ]
                            , Attr.title t.showQueueTooltip
                            , Attr.attribute "aria-controls" "queue-panel"
                            , Attr.attribute "aria-expanded"
                                (if model.queuePanelOpen then
                                    "true"

                                 else
                                    "false"
                                )
                            , Events.onClick ToggleQueuePanel
                            ]
                            [ span [ Attr.class "queue-pill-text" ] [ text pillLabel ] ]

                    else
                        text ""

                _ ->
                    text ""
    in
    header [ Attr.class "topbar" ]
        [ div [ Attr.class "topbar-left" ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "btn-icon menu-btn"
                , Attr.title t.chatsToolsSettings
                , Attr.attribute "aria-label" t.openMenuAndSettings
                , Attr.attribute "aria-controls" "sidebar-drawer"
                , Attr.attribute "aria-expanded"
                    (if model.sidebarOpen then
                        "true"

                     else
                        "false"
                    )
                , Events.onClick ToggleSidebar
                ]
                [ Icons.menu 19
                , if hasActiveCapabilities model then
                    span [ Attr.class "menu-active-dot", Attr.attribute "aria-hidden" "true" ] []

                  else
                    text ""
                ]
            , modelPill
            , tabBar
            , queueBadge
            ]
        , div [ Attr.class "topbar-right" ]
            [ viewContextBadge model
            , button
                [ Attr.type_ "button"
                , Attr.class "btn-icon"
                , Attr.title t.newChat
                , Attr.attribute "aria-label" t.newChat
                , Attr.disabled (not (canSwitchChat model))
                , Events.onClick NewChat
                ]
                [ Icons.squarePen 18 ]
            ]
        ]


viewTopbarTab : Model -> Conversation -> Html Msg
viewTopbarTab model conv =
    let
        t =
            activeTranslations model

        title =
            conversationTitle t conv

        isActive =
            conv.id == model.activeId

        closeDisabled =
            isActive && not (canSwitchChat model)

        selectDisabled =
            not (canSwitchChat model)
    in
    div
        [ Attr.classList
            [ ( "chat-tab", True )
            , ( "active", isActive )
            ]
        , Attr.attribute "role" "presentation"
        ]
        [ button
            [ Attr.type_ "button"
            , Attr.class "chat-tab-btn"
            , Attr.attribute "role" "tab"
            , Attr.tabindex
                (if isActive then
                    0

                 else
                    -1
                )
            , Attr.attribute "aria-selected"
                (if isActive then
                    "true"

                 else
                    "false"
                )
            , Attr.title title
            , Attr.disabled selectDisabled
            , Events.onClick (SelectChat conv.id)
            ]
            [ if conv.pendingJob /= Nothing || hasPendingToolCalls conv then
                span [ Attr.class "chat-tab-dot", Attr.attribute "aria-hidden" "true", Attr.title t.generationInProgressTitle ] []

              else
                text ""
            , span [ Attr.class "chat-tab-title" ] [ text title ]
            , if conv.pendingJob /= Nothing || hasPendingToolCalls conv then
                span [ Attr.class "sr-only" ] [ text t.inProgressSr ]

              else
                text ""
            ]
        , button
            [ Attr.type_ "button"
            , Attr.class "chat-tab-close"
            , Attr.title t.closeTabTitle
            , Attr.attribute "aria-label" (t.closeTabAria title)
            , Attr.disabled closeDisabled
            , Events.onClick (CloseChatTab conv.id)
            ]
            [ Icons.close 11 ]
        ]


viewContextBadge : Model -> Html Msg
viewContextBadge model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        conv =
            activeConversation model
    in
    case ( model.health, List.isEmpty conv.messages ) of
        ( HealthOk h, False ) ->
            if h.maxContextLen > 0 then
                let
                    used =
                        estimateConversationTokens model conv

                    pct =
                        (used * 100) // h.maxContextLen

                    levelClass =
                        if pct >= 90 then
                            "crit"

                        else if pct >= 75 then
                            "warn"

                        else
                            ""

                    labelText =
                        I18n.formatTokensCompact lang used ++ "/" ++ I18n.formatTokensCompact lang h.maxContextLen
                in
                span
                    [ Attr.classList
                        [ ( "ctx-pill", True )
                        , ( levelClass, not (String.isEmpty levelClass) )
                        ]
                    , Attr.title (t.estimatedContextTooltip used h.maxContextLen pct)
                    ]
                    [ text labelText ]

            else
                text ""

        _ ->
            text ""


viewQueuePanel : Model -> Html Msg
viewQueuePanel model =
    if not model.queuePanelOpen then
        text ""

    else
        let
            lang =
                activeLang model

            t =
                I18n.translations lang
        in
        case model.health of
            HealthOk h ->
                let
                    q =
                        h.queue

                    activeRow =
                        case q.active of
                            Just act ->
                                let
                                    tpsPart =
                                        case act.generateTokensPerSec of
                                            Just tps ->
                                                if tps > 0 then
                                                    t.statsTps (I18n.formatOneDecimal lang tps)

                                                else
                                                    ""

                                            Nothing ->
                                                ""

                                    tokPart =
                                        if act.completionTokens > 0 then
                                            " · " ++ t.queuePillTokens act.completionTokens

                                        else
                                            ""

                                    srcTag =
                                        if act.isAsync then
                                            t.queueSrcAsync

                                        else
                                            t.queueSrcClient
                                in
                                div [ Attr.class "queue-panel-row active" ]
                                    [ span [ Attr.class "queue-tag active" ] [ text "NPU" ]
                                    , span [ Attr.class "queue-row-main" ]
                                        [ text
                                            (t.formatPhase act.phase
                                                ++ " · "
                                                ++ act.model
                                                ++ tokPart
                                                ++ tpsPart
                                                ++ " · "
                                                ++ I18n.formatDurationShort lang act.elapsedMs
                                            )
                                        ]
                                    , span [ Attr.class "queue-src-tag" ] [ text srcTag ]
                                    ]

                            Nothing ->
                                div [ Attr.class "queue-panel-empty" ]
                                    [ text t.queueIdle ]

                    waitingRows =
                        if List.isEmpty q.items then
                            [ div [ Attr.class "queue-panel-empty" ]
                                [ text t.queueEmpty ]
                            ]

                        else
                            List.map
                                (\item ->
                                    div [ Attr.class "queue-panel-row" ]
                                        [ span [ Attr.class "queue-tag" ] [ text ("#" ++ String.fromInt item.position) ]
                                        , span [ Attr.class "queue-row-main" ]
                                            [ text
                                                (t.queueWaitingItem
                                                    (t.formatQueueKind item.kind)
                                                    item.model
                                                    (I18n.formatDurationShort lang item.waitMs)
                                                )
                                            ]
                                        , span [ Attr.class "queue-src-tag" ]
                                            [ text
                                                (if item.isAsync then
                                                    t.queueSrcAsync

                                                 else
                                                    t.queueSrcClient
                                                )
                                            ]
                                        ]
                                )
                                q.items
                in
                div
                    [ Attr.id "queue-panel"
                    , Attr.class "queue-panel"
                    , Attr.attribute "role" "region"
                    , Attr.attribute "aria-label" t.queuePanelAria
                    ]
                    [ div [ Attr.class "queue-panel-inner" ]
                        [ div [ Attr.class "queue-panel-header" ]
                            [ span [ Attr.class "queue-panel-title" ]
                                [ text (t.queuePanelTitle (max h.queued q.depth)) ]
                            , div [ Attr.class "queue-panel-actions" ]
                                [ button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn-icon btn-icon-xs"
                                    , Attr.title t.refreshQueue
                                    , Attr.attribute "aria-label" t.refreshQueue
                                    , Events.onClick RefreshHealth
                                    ]
                                    [ Icons.refresh 13 ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn-icon btn-icon-xs"
                                    , Attr.attribute "data-queue-close" "true"
                                    , Attr.title t.closeQueuePanel
                                    , Attr.attribute "aria-label" t.closeQueuePanel
                                    , Events.onClick CloseQueuePanel
                                    ]
                                    [ Icons.close 13 ]
                                ]
                            ]
                        , activeRow
                        , div [ Attr.class "queue-panel-list" ] waitingRows
                        ]
                    ]

            _ ->
                text ""


viewContextWarningBanner : Model -> Conversation -> Html Msg
viewContextWarningBanner model conv =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang
    in
    case model.health of
        HealthOk h ->
            if h.maxContextLen > 0 && not (List.isEmpty conv.messages) then
                let
                    used =
                        estimateConversationTokens model conv

                    pct =
                        (used * 100) // h.maxContextLen

                    canTrim =
                        List.length (groupTurns conv.messages) > 1
                in
                if pct >= 75 then
                    div
                        [ Attr.classList
                            [ ( "ctx-banner", True )
                            , ( "crit", pct >= 90 )
                            ]
                        , Attr.attribute "role"
                            (if pct >= 90 then
                                "alert"

                             else
                                "status"
                            )
                        ]
                        [ Icons.alertCircle 15
                        , span [ Attr.class "banner-text" ]
                            [ text
                                (t.contextBannerText
                                    pct
                                    (I18n.formatTokensCompact lang used)
                                    (I18n.formatTokensCompact lang h.maxContextLen)
                                    model.settings.autoTrimContext
                                )
                            ]
                        , if canTrim then
                            button
                                [ Attr.type_ "button"
                                , Attr.class "btn btn-sm"
                                , Attr.disabled (isBusy model)
                                , Events.onClick TrimConversationContext
                                ]
                                [ text t.trimOldest ]

                          else
                            text ""
                        ]

                else
                    text ""

            else
                text ""

        _ ->
            text ""


viewScrollToBottomButton : Model -> Conversation -> Html Msg
viewScrollToBottomButton model conv =
    let
        t =
            activeTranslations model

        visible =
            model.showScrollToBottom && not (List.isEmpty conv.messages)

        isActive =
            model.streaming || conv.pendingJob /= Nothing
    in
    button
        [ Attr.id "scroll-to-bottom-btn"
        , Attr.type_ "button"
        , Attr.classList
            [ ( "scroll-bottom-btn", True )
            , ( "visible", visible )
            , ( "is-streaming", isActive )
            ]
        , Attr.title t.scrollToBottomLabel
        , Attr.attribute "aria-label" t.scrollToBottomLabel
        , Attr.attribute "aria-hidden"
            (if visible then
                "false"

             else
                "true"
            )
        , Attr.tabindex
            (if visible then
                0

             else
                -1
            )
        , Events.onClick ScrollToBottom
        ]
        [ Icons.arrowDown 18
        , if isActive then
            span [ Attr.class "scroll-bottom-dot", Attr.attribute "aria-hidden" "true" ] []

          else
            text ""
        ]


conversationMessageMeta : Model -> Conversation -> { canInteract : Bool, canSaveShortcut : Bool, canBookmarkService : Bool, lastCompletedAssistantId : Maybe Int, prevWritablePhotosAt : Int -> List ChatPhotoRef }
conversationMessageMeta model conv =
    let
        writableFormats =
            case model.health of
                HealthOk h ->
                    h.imageMetadata.writableFormats

                _ ->
                    defaultImageMetadataCaps.writableFormats

        canInteract =
            canSwitchChat model
                && conv.pendingJob == Nothing
                && model.runningTool == Nothing
                && model.pendingApproval == Nothing

        msgList =
            conv.messages

        lastCompletedAssistantId =
            msgList
                |> List.filter (\msg -> msg.role == AssistantRole && msg.batchId == Nothing && not (String.isEmpty (String.trim msg.content)))
                |> List.reverse
                |> List.head
                |> Maybe.map .id

        prevMsgAt i =
            if i <= 0 then
                Nothing

            else
                msgList |> List.drop (i - 1) |> List.head

        prevWritablePhotosAt idx =
            case prevMsgAt idx of
                Just prevM ->
                    if prevM.role == UserRole && not (List.isEmpty prevM.photoRefs) then
                        List.filter (\pr -> List.member (String.toLower pr.format) writableFormats) prevM.photoRefs

                    else
                        []

                Nothing ->
                    []
    in
    { canInteract = canInteract
    , canSaveShortcut = canCompressConversation model conv
    , canBookmarkService = canBookmarkConversation model conv
    , lastCompletedAssistantId = lastCompletedAssistantId
    , prevWritablePhotosAt = prevWritablePhotosAt
    }


viewMessages : Model -> Conversation -> Html Msg
viewMessages model conv =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang
    in
    div
        [ Attr.class "messages"
        , Attr.id "messages-scroll"
        , Attr.attribute "role" "region"
        , Attr.attribute "aria-label" t.chatMessagesAria
        , Attr.attribute "aria-busy"
            (if model.streaming then
                "true"

             else
                "false"
            )
        ]
        [ case model.errorBanner of
            Just err ->
                div [ Attr.class "error-banner", Attr.attribute "role" "alert" ]
                    [ Icons.alertCircle 15
                    , span [ Attr.class "banner-text" ] [ text err ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs"
                        , Attr.title t.dismiss
                        , Attr.attribute "aria-label" t.dismissError
                        , Events.onClick DismissError
                        ]
                        [ Icons.close 14 ]
                    ]

            Nothing ->
                text ""
        , viewContextWarningBanner model conv
        , if List.isEmpty conv.messages then
            viewEmptyState model

          else
            let
                total =
                    List.length conv.messages

                meta =
                    conversationMessageMeta model conv

                msgList =
                    conv.messages

                canRetryToolAt i msg =
                    if msg.role /= ToolRole then
                        False

                    else
                        msgList
                            |> List.take i
                            |> List.reverse
                            |> List.filter (\m -> m.role == AssistantRole)
                            |> List.head
                            |> Maybe.map (\am -> not (List.isEmpty am.toolCalls))
                            |> Maybe.withDefault False
            in
            div [ Attr.class "messages-inner" ]
                (h1 [ Attr.class "sr-only" ] [ text (conversationTitle t conv) ]
                    :: List.indexedMap
                        (\idx m ->
                            let
                                msgPendingJob =
                                    case conv.pendingJob of
                                        Just pj ->
                                            if pj.messageId == m.id then
                                                Just pj

                                            else
                                                Nothing

                                        Nothing ->
                                            Nothing

                                isActiveStream =
                                    (model.streaming && idx == total - 1) || (msgPendingJob /= Nothing)

                                prevWritablePhotos =
                                    case ( m.role, m.batchId ) of
                                        ( AssistantRole, Nothing ) ->
                                            meta.prevWritablePhotosAt idx

                                        _ ->
                                            []

                                editingText =
                                    if model.editingMessageId == Just m.id then
                                        Just model.editingMessageText

                                    else
                                        Nothing

                                liveThinkingElapsedMs =
                                    case model.thinkingStartMs of
                                        Just ( activeMsgId, startMs ) ->
                                            if activeMsgId == m.id then
                                                Just (max 0 (model.nowMs - startMs))

                                            else
                                                Nothing

                                        Nothing ->
                                            Nothing
                            in
                            case m.batchId of
                                Just bid ->
                                    div [ Attr.class "msg assistant" ]
                                        [ viewInlineBatchCard model bid ]

                                Nothing ->
                                    viewMessage
                                        lang
                                        model.copiedBlockId
                                        editingText
                                        liveThinkingElapsedMs
                                        isActiveStream
                                        (meta.canSaveShortcut && Just m.id == meta.lastCompletedAssistantId)
                                        (meta.canBookmarkService && Just m.id == meta.lastCompletedAssistantId)
                                        meta.canInteract
                                        (canRetryToolAt idx m)
                                        msgPendingJob
                                        prevWritablePhotos
                                        { ttsEnabled = (serverCaps model).tts
                                        , isSpeaking = model.speakingMessageId == Just m.id
                                        , isRadioLoading = model.radioLoadingMessageId == Just m.id
                                        , radioClip = Dict.get m.id model.radioAudios
                                        }
                                        m
                        )
                        msgList
                )
        , case model.pendingApproval of
            Just pending ->
                viewApprovalCard model t pending

            Nothing ->
                text ""
        ]


viewApprovalCard : Model -> I18n.Translations -> PendingApproval -> Html Msg
viewApprovalCard model t pending =
    let
        isSearch =
            pending.call.name == "web_search"

        isBrowse =
            pending.call.name == "web_browse"

        extractUrlHost : String -> String
        extractUrlHost raw =
            let
                trimmed =
                    String.trim raw

                afterScheme =
                    case String.indexes "://" trimmed of
                        idx :: _ ->
                            String.dropLeft (idx + 3) trimmed

                        [] ->
                            trimmed

                authority =
                    afterScheme
                        |> String.split "/"
                        |> List.head
                        |> Maybe.withDefault ""
                        |> String.split "?"
                        |> List.head
                        |> Maybe.withDefault ""
                        |> String.split "#"
                        |> List.head
                        |> Maybe.withDefault ""

                hostPort =
                    authority
                        |> String.split "@"
                        |> List.reverse
                        |> List.head
                        |> Maybe.withDefault ""
            in
            if String.startsWith "[" hostPort then
                hostPort

            else
                hostPort
                    |> String.split ":"
                    |> List.head
                    |> Maybe.withDefault ""

        targetHost =
            extractUrlHost pending.url

        hasIdnOrPunycode =
            String.contains "xn--" (String.toLower targetHost)
                || String.any (\c -> Char.toCode c > 127) targetHost

        ( baseUrl, queryPart ) =
            case String.split "?" pending.url of
                base :: q :: rest ->
                    ( base, "?" ++ String.join "?" (q :: rest) )

                _ ->
                    ( pending.url, "" )

        effModeBadge =
            if isBrowse then
                "browser"

            else
                ""
    in
    div
        [ Attr.class "approval-card"
        , Attr.attribute "role" "region"
        , Attr.attribute "aria-label" t.webFetchApprovalAria
        ]
        [ div [ Attr.class "approval-title" ]
            [ Icons.shieldAlert 15
            , span []
                [ text
                    (if isSearch then
                        t.approveWebSearch

                     else if isBrowse then
                        t.approveWebBrowse

                     else
                        t.approveWebFetch
                    )
                ]
            , if String.isEmpty effModeBadge then
                text ""

              else
                span [ Attr.class "approval-mode-badge" ] [ text effModeBadge ]
            ]
        , if isSearch then
            div [ Attr.class "approval-url" ]
                [ span [] [ text pending.query ] ]

          else
            div [ Attr.class "approval-url" ]
                [ if String.isEmpty targetHost then
                    text ""

                  else
                    div [ Attr.class "approval-host" ]
                        [ text (t.approvalHostLabel ++ " " ++ targetHost)
                        , if hasIdnOrPunycode then
                            span [ Attr.class "approval-idn-warn" ] [ text (" — " ++ t.approvalIdnWarning) ]

                          else
                            text ""
                        ]
                , span [] [ text baseUrl ]
                , if String.isEmpty queryPart then
                    text ""

                  else
                    span [ Attr.class "approval-query" ] [ text queryPart ]
                ]
        , if List.isEmpty pending.actions then
            text ""

          else
            ol [ Attr.class "approval-steps" ]
                (List.map (\stepStr -> li [] [ text stepStr ]) pending.actions)
        , div [ Attr.class "approval-actions" ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "btn btn-sm btn-danger"
                , Events.onClick DenyPendingTool
                ]
                [ Icons.close 13
                , span [] [ text t.deny ]
                ]
            , button
                [ Attr.type_ "button"
                , Attr.class "btn btn-sm btn-primary"
                , Events.onClick ApprovePendingTool
                ]
                [ Icons.check 13
                , span [] [ text t.allow ]
                ]
            ]
        ]


viewEmptyState : Model -> Html Msg
viewEmptyState model =
    let
        t =
            activeTranslations model

        modelTitle =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "RKLLM"

        chips =
            case model.health of
                HealthOk h ->
                    [ span [ Attr.class "chip" ] [ text (t.ctxChip h.maxContextLen) ]
                    , if h.webFetch then
                        span [ Attr.class "chip" ] [ Icons.globe 12, text t.web ]

                      else
                        text ""
                    , if h.quickjs then
                        span [ Attr.class "chip" ] [ Icons.code 12, text t.jsLabel ]

                      else
                        text ""
                    , if h.pyodide then
                        span [ Attr.class "chip" ] [ Icons.terminal 12, text t.pythonLabel ]

                      else
                        text ""
                    , if h.docs then
                        span [ Attr.class "chip" ] [ Icons.fileText 12, text t.docsChip ]

                      else
                        text ""
                    , if h.vision || List.any .vision h.modelsInfo then
                        span [ Attr.class "chip" ] [ Icons.camera 12, text t.visionChip ]

                      else
                        text ""
                    ]

                _ ->
                    []
        shortcuts =
            visibleEmptyStateShortcuts model

        caps =
            serverCaps model

        hasCustomized =
            model.customShortcuts /= Nothing

        shortcutCount =
            List.length shortcuts
    in
    div [ Attr.class "empty-state" ]
        [ img [ Attr.src "/icon.svg", Attr.alt "RKLLM", Attr.class "empty-logo" ] []
        , h1 [] [ text modelTitle ]
        , p [] [ text t.emptySubtitle ]
        , div [ Attr.class "meta-chips" ] chips
        , div [ Attr.class "shortcuts-bar" ]
            [ span [ Attr.class "shortcuts-heading" ] [ text t.shortcutsHeading ]
            , div [ Attr.class "shortcuts-bar-actions" ]
                [ if hasCustomized && model.shortcutsEditMode then
                    button
                        [ Attr.type_ "button"
                        , Attr.class "btn btn-sm"
                        , Events.onClick ResetDefaultShortcuts
                        ]
                        [ Icons.rotateCcw 12
                        , span [] [ text t.shortcutResetDefaultsBtn ]
                        ]

                  else
                    text ""
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm"
                    , Events.onClick OpenCreateShortcutModal
                    ]
                    [ Icons.plus 13
                    , span [] [ text t.shortcutNewBtn ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.classList [ ( "btn btn-sm", True ), ( "btn-primary", model.shortcutsEditMode ) ]
                    , Events.onClick ToggleShortcutsEditMode
                    ]
                    [ if model.shortcutsEditMode then
                        Icons.check 13

                      else
                        Icons.pencil 12
                    , span []
                        [ text
                            (if model.shortcutsEditMode then
                                t.shortcutDoneEditingBtn

                             else
                                t.shortcutEditModeBtn
                            )
                        ]
                    ]
                ]
            ]
        , if List.isEmpty shortcuts then
            p [ Attr.class "shortcuts-empty-hint" ] [ text t.shortcutEmptyListHint ]

          else
            div [ Attr.class "starters" ]
                (List.indexedMap
                    (\idx sc ->
                        viewShortcutCard t caps (isBatchesEnabled model) model.shortcutsEditMode idx shortcutCount sc
                    )
                    shortcuts
                )
        ]


viewShortcutCard : I18n.Translations -> ServerCaps -> Bool -> Bool -> Int -> Int -> Shortcut -> Html Msg
viewShortcutCard t caps batchesEnabled editMode idx total sc =
    let
        visionMissing =
            sc.requirement == RequireImage && not caps.anyVision && not batchesEnabled

        placeholders =
            extractShortcutPlaceholders sc.prompt

        textBadge =
            if not (List.isEmpty placeholders) then
                let
                    labelText =
                        case placeholders of
                            [ single ] ->
                                single

                            many ->
                                t.shortcutInputsCount (List.length many)
                in
                [ span [ Attr.class "shortcut-req-badge" ]
                    [ Icons.pencil 11
                    , span [] [ text labelText ]
                    ]
                ]

            else if sc.requirement == RequireText then
                [ span [ Attr.class "shortcut-req-badge" ]
                    [ Icons.pencil 11
                    , span [] [ text t.shortcutReqText ]
                    ]
                ]

            else
                []

        attachBadge =
            case sc.requirement of
                RequireAttachment ->
                    [ span [ Attr.class "shortcut-req-badge" ]
                        [ Icons.paperclip 11
                        , span [] [ text t.shortcutReqAttachment ]
                        ]
                    ]

                RequireImage ->
                    [ span [ Attr.classList [ ( "shortcut-req-badge", True ), ( "is-warn", visionMissing ) ] ]
                        [ Icons.camera 11
                        , span []
                            [ text
                                (if visionMissing then
                                    t.shortcutNeedsVisionHint

                                 else
                                    t.shortcutReqImage
                                )
                            ]
                        ]
                    ]

                _ ->
                    []

        allBadges =
            textBadge ++ attachBadge

        reqBadge =
            if List.isEmpty allBadges then
                text ""

            else
                span [ Attr.class "shortcut-req-badges" ] allBadges
    in
    if editMode then
        div [ Attr.class "starter starter-editing" ]
            [ div [ Attr.class "starter-head" ]
                [ span [ Attr.class "starter-title" ] [ text sc.title ]
                , reqBadge
                ]
            , div [ Attr.class "starter-preview" ] [ text sc.prompt ]
            , div [ Attr.class "starter-edit-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.shortcutMoveEarlier
                    , Attr.attribute "aria-label" t.shortcutMoveEarlier
                    , Attr.disabled (idx <= 0)
                    , Events.onClick (MoveShortcut sc.id -1)
                    ]
                    [ Icons.chevronLeft 13 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.shortcutMoveLater
                    , Attr.attribute "aria-label" t.shortcutMoveLater
                    , Attr.disabled (idx >= total - 1)
                    , Events.onClick (MoveShortcut sc.id 1)
                    ]
                    [ Icons.chevronRight 13 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title (t.shortcutEditAria sc.title)
                    , Attr.attribute "aria-label" (t.shortcutEditAria sc.title)
                    , Events.onClick (OpenEditShortcutModal sc)
                    ]
                    [ Icons.pencil 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs starter-del-btn"
                    , Attr.title (t.shortcutDeleteAria sc.title)
                    , Attr.attribute "aria-label" (t.shortcutDeleteAria sc.title)
                    , Events.onClick (DeleteShortcut sc.id)
                    ]
                    [ Icons.trash 12 ]
                ]
            ]

    else
        button
            [ Attr.type_ "button"
            , Attr.classList [ ( "starter", True ), ( "is-disabled", visionMissing ) ]
            , Attr.disabled visionMissing
            , Attr.title
                (if visionMissing then
                    t.shortcutNeedsVisionHint

                 else
                    sc.prompt
                )
            , Events.onClick (ClickShortcut sc)
            ]
            [ div [ Attr.class "starter-head" ]
                [ span [ Attr.class "starter-title" ] [ text sc.title ]
                , reqBadge
                ]
            , div [ Attr.class "starter-preview" ] [ text sc.prompt ]
            ]


type alias MessageAudioMeta =
    { ttsEnabled : Bool
    , isSpeaking : Bool
    , isRadioLoading : Bool
    , radioClip : Maybe RadioAudioClip
    }


maybeAutoReadbackCmd : Model -> ( Model, Cmd Msg )
maybeAutoReadbackCmd model =
    if not model.settings.autoReadback || not (serverCaps model).tts then
        ( model, Cmd.none )

    else
        let
            lastMsg =
                (activeConversation model).messages
                    |> List.reverse
                    |> List.head
        in
        case lastMsg of
            Just m ->
                if m.role == AssistantRole && List.isEmpty m.toolCalls && not (String.isEmpty (String.trim m.content)) then
                    ( { model | speakingMessageId = Just m.id }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "speak" )
                            , ( "messageId", Encode.int m.id )
                            , ( "text", Encode.string m.content )
                            , ( "apiKey", Encode.string (effectiveApiKey model) )
                            , ( "language", Encode.string model.settings.promptLanguage )
                            ]
                        )
                    )

                else
                    ( model, Cmd.none )

            Nothing ->
                ( model, Cmd.none )


imageExtFromDataUrl : String -> String
imageExtFromDataUrl url =
    let
        lower =
            String.toLower url
    in
    if String.startsWith "data:image/png" lower then
        ".png"

    else if String.startsWith "data:image/webp" lower then
        ".webp"

    else
        ".jpg"


viewMessage : I18n.Lang -> Maybe String -> Maybe String -> Maybe Int -> Bool -> Bool -> Bool -> Bool -> Bool -> Maybe PendingJob -> List ChatPhotoRef -> MessageAudioMeta -> ChatMessage -> Html Msg
viewMessage lang copiedBlockId editingText liveThinkingElapsedMs isActiveStream canSaveAsShortcut canBookmarkService canInteract canRetryTool maybePendingJob prevWritablePhotos audioMeta message =
    let
        t =
            I18n.translations lang
    in
    case message.role of
        UserRole ->
            let
                safePhotos =
                    List.filter isSafeDataImageUrl message.images

                photosView =
                    if List.isEmpty safePhotos then
                        text ""

                    else
                        div [ Attr.class "user-images" ]
                            (List.indexedMap
                                (\imgIdx srcUrl ->
                                    let
                                        dlName =
                                            "photo-" ++ String.fromInt message.id ++ "-" ++ String.fromInt (imgIdx + 1) ++ imageExtFromDataUrl srcUrl
                                    in
                                    button
                                        [ Attr.type_ "button"
                                        , Attr.class "img-zoom-btn"
                                        , Attr.title t.zoomImageAria
                                        , Attr.attribute "aria-label" t.zoomImageAria
                                        , Events.onClick (OpenLightbox srcUrl t.attachedPhotoAlt dlName)
                                        ]
                                        [ img [ Attr.src srcUrl, Attr.alt t.attachedPhotoAlt ] [] ]
                                )
                                safePhotos
                            )

                userCopyId =
                    "user-" ++ String.fromInt message.id

                userCopied =
                    copiedBlockId == Just userCopyId
            in
            div [ Attr.class "msg user" ]
                (case editingText of
                    Just draftVal ->
                        let
                            canSaveEdit =
                                canInteract && (not (String.isEmpty (String.trim draftVal)) || not (List.isEmpty safePhotos))
                        in
                        [ div [ Attr.class "user-edit-box" ]
                            [ photosView
                            , textarea
                                [ Attr.id "edit-user-msg-input"
                                , Attr.class "user-edit-textarea"
                                , Attr.attribute "aria-label" t.editMessageTitle
                                , Attr.rows (clamp 2 8 (List.length (String.lines draftVal)))
                                , Attr.value draftVal
                                , Attr.autofocus True
                                , Events.onInput UpdateEditUserMessage
                                , onEnterSend SubmitEditUserMessage
                                ]
                                []
                            , div [ Attr.class "user-edit-actions" ]
                                [ button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn btn-sm"
                                    , Attr.attribute "data-edit-msg-cancel" "true"
                                    , Events.onClick CancelEditUserMessage
                                    ]
                                    [ text t.shortcutCancelBtn ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn btn-sm btn-primary"
                                    , Attr.disabled (not canSaveEdit)
                                    , Events.onClick SubmitEditUserMessage
                                    ]
                                    [ Icons.arrowUp 13
                                    , span [] [ text t.saveAndSendBtn ]
                                    ]
                                ]
                            ]
                        ]

                    Nothing ->
                        [ div [ Attr.class "bubble" ]
                            [ photosView
                            , text message.content
                            ]
                        , div [ Attr.class "user-msg-actions" ]
                            [ if not (String.isEmpty (String.trim message.content)) then
                                button
                                    [ Attr.type_ "button"
                                    , Attr.classList [ ( "output-action-btn", True ), ( "icon-action-btn", True ), ( "copied", userCopied ) ]
                                    , Attr.title t.copyMessageTitle
                                    , Attr.attribute "aria-label" t.copyMessageTitle
                                    , Events.onClick (CopyCode userCopyId message.content)
                                    ]
                                    [ if userCopied then
                                        Icons.check 14

                                      else
                                        Icons.copy 14
                                    ]

                              else
                                text ""
                            , button
                                [ Attr.type_ "button"
                                , Attr.class "output-action-btn icon-action-btn"
                                , Attr.title t.editMessageTitle
                                , Attr.attribute "aria-label" t.editMessageTitle
                                , Attr.disabled (not canInteract)
                                , Events.onClick (StartEditUserMessage message.id message.content)
                                ]
                                [ Icons.pencil 14 ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.class "output-action-btn icon-action-btn"
                                , Attr.title t.retryTitle
                                , Attr.attribute "aria-label" t.retryTitle
                                , Attr.disabled (not canInteract)
                                , Events.onClick (RetryFromMessage message.id)
                                ]
                                [ Icons.rotateCcw 14 ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.class "output-action-btn icon-action-btn"
                                , Attr.title t.forkTitle
                                , Attr.attribute "aria-label" t.forkTitle
                                , Attr.disabled (not canInteract)
                                , Events.onClick (ForkAtMessage message.id)
                                ]
                                [ Icons.gitBranch 14 ]
                            ]
                        ]
                )

        ToolRole ->
            let
                tName =
                    Maybe.withDefault t.toolFallbackName message.toolName

                badgeClass =
                    if message.toolOk then
                        "tool-badge ok"

                    else
                        "tool-badge err"

                badgeText =
                    if message.toolOk then
                        t.toolOkBadge

                    else
                        t.toolErrorBadge

                toolCopyId =
                    "tool-" ++ String.fromInt message.id

                toolCopied =
                    copiedBlockId == Just toolCopyId

                trimmedOut =
                    String.trim message.content

                ( toolDlExt, toolDlMime ) =
                    if String.startsWith "{" trimmedOut || String.startsWith "[" trimmedOut then
                        ( ".json", "application/json;charset=utf-8" )

                    else
                        ( ".txt", "text/plain;charset=utf-8" )

                toolDlName =
                    tName ++ "-" ++ String.fromInt message.id ++ toolDlExt

                toolMetaLabel =
                    let
                        metaParts =
                            (if not (String.isEmpty (String.trim message.toolRenderedWith)) then
                                [ String.trim message.toolRenderedWith ]

                             else
                                []
                            )
                                ++ (if message.toolElapsedMs > 0 then
                                        [ I18n.formatOneDecimal lang (toFloat message.toolElapsedMs / 1000.0) ++ "s" ]

                                    else
                                        []
                                   )
                    in
                    String.join " · " metaParts
            in
            div [ Attr.class "msg assistant" ]
                [ div [ Attr.class "bubble bubble-tool" ]
                    [ details [ Attr.class "tool-card" ]
                        [ summary []
                            ([ span [ Attr.class "summary-label" ]
                                [ Icons.wrench 13
                                , text tName
                                ]
                             ]
                                ++ (if String.isEmpty toolMetaLabel then
                                        []

                                    else
                                        [ span [ Attr.class "tool-meta" ] [ text toolMetaLabel ] ]
                                   )
                                ++ [ span [ Attr.class badgeClass ] [ text badgeText ] ]
                            )
                        , div [ Attr.class "tool-body" ] [ text message.content ]
                        , if not (String.isEmpty trimmedOut) || canRetryTool then
                            div [ Attr.class "output-actions" ]
                                ((if not (String.isEmpty trimmedOut) then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.classList [ ( "output-action-btn", True ), ( "copied", toolCopied ) ]
                                        , Events.onClick (CopyCode toolCopyId message.content)
                                        ]
                                        [ if toolCopied then
                                            Icons.check 13

                                          else
                                            Icons.copy 13
                                        , span []
                                            [ text
                                                (if toolCopied then
                                                    t.copied

                                                 else
                                                    t.copyRaw
                                                )
                                            ]
                                        ]
                                    , button
                                        [ Attr.type_ "button"
                                        , Attr.class "output-action-btn"
                                        , Events.onClick (DownloadRawOutput toolDlName toolDlMime message.content)
                                        ]
                                        [ Icons.download 13
                                        , span [] [ text t.downloadRaw ]
                                        ]
                                    ]

                                  else
                                    []
                                 )
                                    ++ (if canRetryTool then
                                            [ button
                                                [ Attr.type_ "button"
                                                , Attr.class "output-action-btn"
                                                , Attr.title t.retryToolTitle
                                                , Attr.disabled (not canInteract)
                                                , Events.onClick (RetryFromMessage message.id)
                                                ]
                                                [ Icons.rotateCcw 13
                                                , span [] [ text t.retry ]
                                                ]
                                            ]

                                        else
                                            []
                                       )
                                )

                          else
                            text ""
                        ]
                    , let
                        safeImgs =
                            List.filter isSafePngDataUrl message.images
                      in
                      if List.isEmpty safeImgs then
                        text ""

                      else
                        div [ Attr.class "tool-images" ]
                            (List.indexedMap
                                (\imgIdx srcUrl ->
                                    let
                                        imgName =
                                            "image-" ++ String.fromInt message.id ++ "-" ++ String.fromInt (imgIdx + 1) ++ ".png"
                                    in
                                    div [ Attr.class "tool-image-item" ]
                                        [ button
                                            [ Attr.type_ "button"
                                            , Attr.class "img-zoom-btn"
                                            , Attr.title t.zoomImageAria
                                            , Attr.attribute "aria-label" t.zoomImageAria
                                            , Events.onClick (OpenLightbox srcUrl t.chartOutputAlt imgName)
                                            ]
                                            [ img [ Attr.src srcUrl, Attr.alt t.chartOutputAlt ] [] ]
                                        , div []
                                            [ a
                                                [ Attr.class "output-action-btn"
                                                , Attr.href srcUrl
                                                , Attr.download imgName
                                                ]
                                                [ Icons.download 13
                                                , span [] [ text (t.downloadImage ++ " (" ++ imgName ++ ")") ]
                                                ]
                                            ]
                                        ]
                                )
                                safeImgs
                            )
                    , let
                        safeOutFiles =
                            message.generatedFiles
                                |> List.filterMap
                                    (\f ->
                                        let
                                            safeName =
                                                sanitizeDownloadFilename f.name
                                        in
                                        if isSafeDataFileUrl f.dataUrl && not (String.isEmpty safeName) then
                                            Just { f | name = safeName }

                                        else
                                            Nothing
                                    )
                      in
                      if List.isEmpty safeOutFiles then
                        text ""

                      else
                        div [ Attr.class "tool-files" ]
                            (List.map
                                (\f ->
                                    a
                                        [ Attr.class "tool-file-link"
                                        , Attr.href f.dataUrl
                                        , Attr.download f.name
                                        ]
                                        [ Icons.download 14
                                        , text (f.name ++ " (" ++ I18n.formatBytes lang f.size ++ ")")
                                        ]
                                )
                                safeOutFiles
                            )
                    ]
                ]

        AssistantRole ->
            let
                pendingBanner =
                    case maybePendingJob of
                        Just pj ->
                            let
                                bannerText =
                                    if pj.offline then
                                        t.jobOfflineBanner

                                    else if pj.status == "submitting" then
                                        t.jobSubmittingBanner

                                    else if pj.status == "queued" then
                                        t.jobQueuedBanner pj.queuePosition pj.queueDepth

                                    else if pj.status == "switching_model" then
                                        t.jobSwitchingModelBanner

                                    else if pj.status == "vision" then
                                        t.jobVisionBanner

                                    else if pj.status == "prefill" then
                                        t.jobPrefillBanner

                                    else
                                        ""
                            in
                            if String.isEmpty bannerText then
                                text ""

                            else
                                div
                                    [ Attr.classList
                                        [ ( "job-status-banner", True )
                                        , ( "offline", pj.offline )
                                        ]
                                    , Attr.attribute "role" "status"
                                    , Attr.attribute "aria-live" "polite"
                                    ]
                                    [ span [ Attr.class "job-status-dot", Attr.attribute "aria-hidden" "true" ] []
                                    , span [] [ text bannerText ]
                                    ]

                        Nothing ->
                            text ""

                hasBodyContent =
                    not (String.isEmpty (String.trim message.content))

                msgCopyId =
                    "msg-" ++ String.fromInt message.id

                msgCopied =
                    copiedBlockId == Just msgCopyId

                thinkCopyId =
                    "think-" ++ String.fromInt message.id

                thinkCopied =
                    copiedBlockId == Just thinkCopyId
            in
            div [ Attr.class "msg assistant" ]
                [ div [ Attr.class "bubble" ]
                    [ pendingBanner
                    , if not (String.isEmpty message.reasoning) then
                        let
                            thinkingOpen =
                                isActiveStream && String.isEmpty message.content

                            detailsAttrs =
                                if thinkingOpen then
                                    [ Attr.class "thinking-box is-thinking", Attr.attribute "open" "open" ]

                                else
                                    [ Attr.class "thinking-box" ]

                            summaryLabelText =
                                if thinkingOpen then
                                    case liveThinkingElapsedMs of
                                        Just ms ->
                                            if ms >= 1000 then
                                                t.thinkingForLabel (max 1 (ms // 1000))

                                            else
                                                t.thinkingNow

                                        Nothing ->
                                            t.thinkingNow

                                else if message.thinkingMs >= 1000 then
                                    t.thoughtForLabel (max 1 (round (toFloat message.thinkingMs / 1000.0)))

                                else
                                    t.reasoningLabel
                        in
                        details detailsAttrs
                            [ summary []
                                [ span [ Attr.class "summary-label" ]
                                    [ Icons.sparkles 13
                                    , text summaryLabelText
                                    ]
                                ]
                            , div [ Attr.class "thinking-content" ] [ text message.reasoning ]
                            , if not isActiveStream then
                                div [ Attr.class "output-actions" ]
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.classList [ ( "output-action-btn", True ), ( "copied", thinkCopied ) ]
                                        , Events.onClick (CopyCode thinkCopyId message.reasoning)
                                        ]
                                        [ if thinkCopied then
                                            Icons.check 13

                                          else
                                            Icons.copy 13
                                        , span []
                                            [ text
                                                (if thinkCopied then
                                                    t.copied

                                                 else
                                                    t.copyRaw
                                                )
                                            ]
                                        ]
                                    ]

                              else
                                text ""
                            ]

                      else
                        text ""
                    , if hasBodyContent || isActiveStream then
                        div [ Attr.class "md-body" ]
                            (renderMarkdown
                                t
                                ("m" ++ String.fromInt message.id)
                                copiedBlockId
                                message.content
                                ++ (if isActiveStream then
                                        [ span [ Attr.class "cursor", Attr.attribute "aria-hidden" "true" ] [] ]

                                    else
                                        []
                                   )
                            )

                      else
                        text ""
                    , if List.isEmpty message.toolCalls then
                        text ""

                      else
                        div []
                            (List.indexedMap (\tcIdx tc -> viewToolCallCard t copiedBlockId ("tc-" ++ String.fromInt message.id ++ "-" ++ String.fromInt tcIdx) tc) message.toolCalls)
                    , if not isActiveStream && (hasBodyContent || not (List.isEmpty message.toolCalls)) then
                        div [ Attr.class "output-actions assistant-actions" ]
                            ((if hasBodyContent then
                                [ button
                                    [ Attr.type_ "button"
                                    , Attr.classList [ ( "output-action-btn", True ), ( "icon-action-btn", True ), ( "copied", msgCopied ) ]
                                    , Attr.title t.copyMarkdown
                                    , Attr.attribute "aria-label" t.copyMarkdown
                                    , Events.onClick (CopyCode msgCopyId message.content)
                                    ]
                                    [ if msgCopied then
                                        Icons.check 15

                                      else
                                        Icons.copy 15
                                    ]
                                ]
                                    ++ (if audioMeta.ttsEnabled then
                                            [ button
                                                [ Attr.type_ "button"
                                                , Attr.classList [ ( "output-action-btn", True ), ( "icon-action-btn", True ), ( "copied", audioMeta.isSpeaking ) ]
                                                , Attr.title
                                                    (if audioMeta.isSpeaking then
                                                        t.stopSpeakingBtn

                                                     else
                                                        t.speakBtn
                                                    )
                                                , Attr.attribute "aria-label"
                                                    (if audioMeta.isSpeaking then
                                                        t.stopSpeakingBtn

                                                     else
                                                        t.speakBtn
                                                    )
                                                , Events.onClick (SpeakMessage message.id message.content)
                                                ]
                                                [ if audioMeta.isSpeaking then
                                                    Icons.stopSquare 14

                                                  else
                                                    Icons.volume2 15
                                                ]
                                            ]

                                        else
                                            []
                                       )

                              else
                                []
                             )
                                ++ [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "output-action-btn icon-action-btn"
                                        , Attr.title t.retryAssistantTitle
                                        , Attr.attribute "aria-label" t.retryAssistantTitle
                                        , Attr.disabled (not canInteract)
                                        , Events.onClick (RetryFromMessage message.id)
                                        ]
                                        [ Icons.rotateCcw 15 ]
                                   , button
                                        [ Attr.type_ "button"
                                        , Attr.class "output-action-btn icon-action-btn"
                                        , Attr.title t.moreActionsTitle
                                        , Attr.attribute "aria-label" t.moreActionsTitle
                                        , Attr.attribute "aria-haspopup" "dialog"
                                        , Events.onClick (ToggleMsgMenu message.id)
                                        ]
                                        [ Icons.moreHorizontal 16 ]
                                   ]
                            )

                      else
                        text ""
                    , case audioMeta.radioClip of
                        Just clip ->
                            div [ Attr.class "radio-player-card" ]
                                [ div [ Attr.class "radio-player-head" ]
                                    [ span [ Attr.class "radio-player-title" ]
                                        [ Icons.radio 13
                                        , span [] [ text clip.title ]
                                        ]
                                    , a
                                        [ Attr.class "output-action-btn"
                                        , Attr.href clip.url
                                        , Attr.download ("broadcast-" ++ String.fromInt message.id ++ "." ++ clip.format)
                                        ]
                                        [ Icons.download 13
                                        , span [] [ text t.retroRadioDownload ]
                                        ]
                                    ]
                                , audio
                                    [ Attr.controls True
                                    , Attr.src clip.url
                                    ]
                                    []
                                ]

                        Nothing ->
                            text ""
                    ]
                , case ( message.stats, message.cancelled ) of
                    ( Just st, True ) ->
                        div [ Attr.class "msg-stats-row" ]
                            [ viewStats lang st
                            , span [ Attr.class "msg-cancelled-badge" ] [ text t.stoppedBadge ]
                            ]

                    ( Just st, False ) ->
                        viewStats lang st

                    ( Nothing, True ) ->
                        div [ Attr.class "msg-stats-row" ]
                            [ span [ Attr.class "msg-cancelled-badge" ] [ text t.stoppedBadge ] ]

                    ( Nothing, False ) ->
                        text ""
                ]


viewToolCallCard : I18n.Translations -> Maybe String -> String -> ToolCall -> Html Msg
viewToolCallCard t copiedBlockId copyId tc =
    let
        isCopied =
            copiedBlockId == Just copyId
    in
    details [ Attr.class "tool-card" ]
        [ summary []
            [ span [ Attr.class "summary-label" ]
                [ Icons.wrench 13
                , text tc.name
                ]
            , span [ Attr.class "tool-badge" ] [ text t.toolCallBadge ]
            ]
        , div [ Attr.class "tool-body" ] [ text tc.arguments ]
        , if not (String.isEmpty (String.trim tc.arguments)) then
            div [ Attr.class "output-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.classList [ ( "output-action-btn", True ), ( "copied", isCopied ) ]
                    , Events.onClick (CopyCode copyId tc.arguments)
                    ]
                    [ if isCopied then
                        Icons.check 13

                      else
                        Icons.copy 13
                    , span []
                        [ text
                            (if isCopied then
                                t.copied

                             else
                                t.copyRaw
                            )
                        ]
                    ]
                ]

          else
            text ""
        ]


viewStats : I18n.Lang -> MessageStats -> Html Msg
viewStats lang st =
    let
        t =
            I18n.translations lang

        secs =
            toFloat st.elapsedMs / 1000.0

        decodeSecs =
            if st.decodeMs > 0 then
                toFloat st.decodeMs / 1000.0

            else
                secs

        tpsText =
            if st.completionTokens > 0 && decodeSecs > 0 then
                t.statsTps (I18n.formatOneDecimal lang (toFloat st.completionTokens / decodeSecs))

            else
                ""

        cachedPart =
            if st.cachedTokens > 0 then
                t.statsCached st.cachedTokens

            else
                ""

        prefillPart =
            if st.prefillMs > 0 then
                t.statsPrefill (I18n.formatOneDecimal lang (toFloat st.prefillMs / 1000.0))

            else
                ""

        queuePart =
            if st.queueMs > 0 then
                t.statsQueue (I18n.formatOneDecimal lang (toFloat st.queueMs / 1000.0))

            else
                ""

        toksText =
            if st.promptTokens > 0 || st.completionTokens > 0 then
                t.statsTokens st.promptTokens cachedPart st.completionTokens tpsText ++ prefillPart ++ queuePart

            else
                I18n.formatOneDecimal lang secs
                    ++ (case lang of
                            I18n.En ->
                                "s"

                            I18n.Fi ->
                                " s"
                       )
                    ++ queuePart
    in
    div [ Attr.class "msg-stats" ]
        [ span [] [ text toksText ] ]


viewComposer : Model -> Html Msg
viewComposer model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        caps =
            serverCaps model

        hasWorkspaceFiles =
            not (List.isEmpty model.attachedFiles) || not (List.isEmpty model.pendingPhotos)

        hasStagedFiles =
            not (List.isEmpty model.stagedFiles)

        batchMode =
            isBatchModeActive model

        detectedUrls =
            if not hasStagedFiles && isBatchesEnabled model && caps.webFetch then
                detectBareUrls model.draft

            else
                []

        composerPlaceholder =
            if batchMode then
                t.batchComposerPlaceholder

            else if isBusy model then
                t.queueNextPlaceholder

            else
                t.messagePlaceholder
    in
    footer [ Attr.class "composer-wrap" ]
        [ case model.statusNotice of
            Just note ->
                div
                    [ Attr.class "status-notice"
                    , Attr.attribute "role" "status"
                    , Attr.attribute "aria-live" "polite"
                    ]
                    [ Icons.info 13
                    , span [ Attr.class "status-notice-text" ] [ text note ]
                    , if not (isBusy model) then
                        button
                            [ Attr.type_ "button"
                            , Attr.class "btn-icon btn-icon-xs"
                            , Attr.title t.dismiss
                            , Attr.attribute "aria-label" t.dismissNotice
                            , Events.onClick DismissNotice
                            ]
                            [ Icons.close 12 ]

                      else
                        text ""
                    ]

            Nothing ->
                text ""
        , viewQueuedPromptsBar model
        , viewArmedShortcutBar model
        , if not (List.isEmpty detectedUrls) then
            div [ Attr.class "url-batch-hint" ]
                [ span [] [ text (t.batchUrlHint (List.length detectedUrls)) ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm btn-primary"
                    , Attr.disabled model.batchForm.uploading
                    , Events.onClick SubmitUrlBatch
                    ]
                    [ Icons.globe 13
                    , span [] [ text t.batchRunUrlsBtn ]
                    ]
                ]

          else
            text ""
        , if not hasWorkspaceFiles then
            text ""

          else
            div [ Attr.class "attached-bar" ]
                (List.map
                    (\f ->
                        let
                            meta =
                                if not (String.isEmpty f.summary) then
                                    " · " ++ f.summary

                                else
                                    " (" ++ I18n.formatBytes lang f.size ++ ")"
                        in
                        span [ Attr.class "file-chip", Attr.title (f.name ++ meta) ]
                            [ Icons.fileText 13
                            , span [ Attr.class "file-chip-name" ] [ text f.name ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.title t.removeFile
                                , Attr.attribute "aria-label" (t.removeNamed f.name)
                                , Events.onClick (RemoveAttachedFile f.name)
                                ]
                                [ Icons.close 12 ]
                            ]
                    )
                    model.attachedFiles
                    ++ List.indexedMap
                        (\idx photo ->
                            span [ Attr.class "photo-chip", Attr.title photo.name ]
                                [ img [ Attr.src photo.dataUrl, Attr.alt photo.name ] []
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.title t.removePhoto
                                    , Attr.attribute "aria-label" (t.removeNamed photo.name)
                                    , Events.onClick (RemovePendingPhoto idx)
                                    ]
                                    [ Icons.close 12 ]
                                ]
                        )
                        model.pendingPhotos
                )
        , div [ Attr.class "composer" ]
            [ if hasStagedFiles || model.batchForm.uploading then
                viewComposerStagedArea model

              else
                text ""
            , div [ Attr.class "composer-main" ]
                [ div [ Attr.class "composer-toolbar-left" ]
                    [ button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon composer-icon-btn composer-plus-btn"
                        , Attr.title t.composerToolsTitle
                        , Attr.attribute "aria-label" t.composerToolsTitle
                        , Attr.attribute "aria-haspopup" "dialog"
                        , Attr.attribute "aria-expanded"
                            (if model.composerToolsOpen then
                                "true"

                             else
                                "false"
                            )
                        , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                        , Events.onClick ToggleComposerTools
                        ]
                        [ Icons.plus 18
                        , if hasActiveCapabilities model then
                            span [ Attr.class "menu-active-dot", Attr.attribute "aria-hidden" "true" ] []

                          else
                            text ""
                        ]
                    , if caps.anyVision || isBatchesEnabled model then
                        button
                            [ Attr.type_ "button"
                            , Attr.class "btn-icon composer-icon-btn"
                            , Attr.title t.attachPhotoTitle
                            , Attr.attribute "aria-label" t.attachPhotoAria
                            , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                            , Events.onClick PickPhotos
                            ]
                            [ Icons.camera 18 ]

                      else
                        text ""
                    , if caps.asr then
                        let
                            isDictating =
                                model.audioState == AudioRecording False
                        in
                        button
                            [ Attr.id "composer-mic-btn"
                            , Attr.type_ "button"
                            , Attr.classList
                                [ ( "btn-icon", True )
                                , ( "composer-icon-btn", True )
                                , ( "composer-mic-btn", True )
                                , ( "recording", isDictating )
                                , ( "transcribing", model.audioState == AudioTranscribing )
                                ]
                            , Attr.title
                                (if isDictating then
                                    t.voiceRecordingTitle

                                 else if model.audioState == AudioTranscribing then
                                    t.voiceTranscribingTitle

                                 else
                                    t.voiceIdleTitle
                                )
                            , Attr.attribute "aria-label"
                                (if isDictating then
                                    t.voiceRecordingAria

                                 else if model.audioState == AudioTranscribing then
                                    t.voiceTranscribingAria

                                 else
                                    t.voiceIdleAria
                                )
                            , Attr.disabled
                                (model.switchingModel
                                    /= Nothing
                                    || model.audioState
                                    == AudioRecording True
                                    || model.audioState
                                    == AudioTranscribing
                                    || model.batchForm.uploading
                                )
                            , Events.onClick ToggleVoiceInput
                            ]
                            [ if isDictating then
                                Icons.stopSquare 15

                              else
                                Icons.mic 18
                            ]

                      else
                        text ""
                    ]
                , div [ Attr.class "composer-input-row" ]
                    [ textarea
                        [ Attr.id "composer-input"
                        , Attr.attribute "aria-label" t.messageInputAria
                        , Attr.attribute "enterkeyhint" "enter"
                        , Attr.placeholder composerPlaceholder
                        , Attr.rows (clamp 1 8 (List.length (String.lines model.draft)))
                        , Attr.value model.draft
                        , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                        , Events.onInput UpdateDraft
                        , onEnterSend SendPrompt
                        ]
                        []
                    ]
                , div [ Attr.class "composer-toolbar-right" ]
                    [ select
                        [ Attr.id "composer-prompt-lang"
                        , Attr.classList
                            [ ( "composer-lang-select", True )
                            , ( "is-fixed", model.settings.promptLanguage /= "auto" )
                            ]
                        , Attr.title t.promptLangTooltip
                        , Attr.attribute "aria-label" t.promptLangLabel
                        , Attr.value model.settings.promptLanguage
                        , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                        , Events.onInput UpdatePromptLanguage
                        ]
                        [ option [ Attr.value "auto", Attr.selected (model.settings.promptLanguage == "auto") ] [ text t.promptLangAutoShort ]
                        , option [ Attr.value "fi", Attr.selected (model.settings.promptLanguage == "fi") ] [ text "FI" ]
                        , option [ Attr.value "en", Attr.selected (model.settings.promptLanguage == "en") ] [ text "EN" ]
                        ]
                    , viewComposerSendButton model
                    ]
                ]
            ]
        ]


viewComposerStagedArea : Model -> Html Msg
viewComposerStagedArea model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        bf =
            model.batchForm

        batchesAvailable =
            isBatchesEnabled model

        batchMode =
            isBatchModeActive model

        canChat =
            canUseChatForStaged model.stagedFiles model

        totalStaged =
            List.length model.stagedFiles

        visibleStaged =
            List.take 6 model.stagedFiles

        allModels =
            allModelCapabilities model

        selectedModel =
            preferredModelForBatch bf.preset model

        modelOptionLabel m =
            let
                tags =
                    (if not m.interactive then
                        [ t.batchTagBatchOnly ]

                     else
                        []
                    )
                        ++ (if m.vision then
                                [ t.batchTagVision ]

                            else
                                []
                           )
                        ++ (if m.audio then
                                [ t.batchTagAudio ]

                            else
                                []
                           )
            in
            if List.isEmpty tags then
                m.id

            else
                m.id ++ " (" ++ String.join ", " tags ++ ")"

        showSchema =
            bf.preset == "extract_table" || (bf.preset == "custom" && bf.moreOpen)
    in
    div [ Attr.class "composer-staged-area" ]
        [ if bf.uploading then
            div [ Attr.class "composer-batch-progress", Attr.attribute "role" "status" ]
                [ span [] [ text (t.batchUploadingBtn bf.uploadDone bf.uploadTotal) ] ]

          else
            text ""
        , if List.isEmpty model.stagedFiles then
            text ""

          else
            div [ Attr.class "composer-staged-chips" ]
                (List.map
                    (\sf ->
                        span [ Attr.class "staged-chip", Attr.title (sf.name ++ " (" ++ I18n.formatBytes lang sf.size ++ ")") ]
                            [ if sf.category == "image" && not (String.isEmpty sf.previewUrl) then
                                img [ Attr.class "staged-chip-thumb", Attr.src sf.previewUrl, Attr.alt sf.name ] []

                              else if sf.category == "audio" then
                                Icons.mic 13

                              else if sf.category == "image" then
                                Icons.camera 13

                              else
                                Icons.fileText 13
                            , span [ Attr.class "staged-chip-name" ] [ text sf.name ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.title t.removeFile
                                , Attr.attribute "aria-label" (t.removeNamed sf.name)
                                , Attr.disabled bf.uploading
                                , Events.onClick (RemoveStagedFile sf.id)
                                ]
                                [ Icons.close 12 ]
                            ]
                    )
                    visibleStaged
                    ++ (if totalStaged > 6 then
                            [ span [ Attr.class "staged-chip-more" ] [ text (t.batchMoreFiles (totalStaged - 6)) ] ]

                        else
                            []
                       )
                    ++ (if totalStaged > 1 then
                            [ button
                                [ Attr.type_ "button"
                                , Attr.class "btn btn-sm"
                                , Attr.disabled bf.uploading
                                , Events.onClick ClearStagedFiles
                                ]
                                [ text (t.batchClearFiles totalStaged) ]
                            ]

                        else
                            []
                       )
                )
        , if batchesAvailable && not (List.isEmpty model.stagedFiles) then
            div [ Attr.class "composer-batch-strip" ]
                ([ div [ Attr.class "mode-seg", Attr.attribute "role" "group" ]
                    [ button
                        [ Attr.type_ "button"
                        , Attr.classList [ ( "mode-seg-btn", True ), ( "active", not batchMode ) ]
                        , Attr.disabled (not canChat || bf.uploading)
                        , Attr.title
                            (if canChat then
                                t.modeChat

                             else
                                t.modeChatDisabledReason
                            )
                        , Events.onClick (SetComposerBatchMode False)
                        ]
                        [ text t.modeChat ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.classList [ ( "mode-seg-btn", True ), ( "active", batchMode ) ]
                        , Attr.disabled bf.uploading
                        , Events.onClick (SetComposerBatchMode True)
                        ]
                        [ text t.modeBatch ]
                    ]
                 ]
                    ++ (if batchMode then
                            [ select
                                [ Attr.id "composer-batch-preset"
                                , Attr.class "composer-batch-select"
                                , Attr.attribute "aria-label" t.batchPresetField
                                , Attr.value bf.preset
                                , Attr.disabled bf.uploading
                                , Events.onInput UpdateBatchPreset
                                ]
                                [ option [ Attr.value "describe_images" ] [ text (t.batchPresetOption "describe_images") ]
                                , option [ Attr.value "summarize_docs" ] [ text (t.batchPresetOption "summarize_docs") ]
                                , option [ Attr.value "extract_table" ] [ text (t.batchPresetOption "extract_table") ]
                                , option [ Attr.value "transcribe_audio" ] [ text (t.batchPresetOption "transcribe_audio") ]
                                , option [ Attr.value "radio_program" ] [ text (t.batchPresetOption "radio_program") ]
                                , option [ Attr.value "custom" ] [ text (t.batchPresetOption "custom") ]
                                ]
                            , select
                                [ Attr.id "composer-batch-model"
                                , Attr.class "composer-batch-select"
                                , Attr.attribute "aria-label" t.batchModelField
                                , Attr.value selectedModel
                                , Attr.disabled bf.uploading
                                , Events.onInput UpdateBatchModel
                                ]
                                (if List.isEmpty allModels then
                                    [ option [ Attr.value selectedModel ] [ text (if String.isEmpty selectedModel then t.batchDefaultServerModel else selectedModel) ] ]

                                 else
                                    List.map
                                        (\m ->
                                            option [ Attr.value m.id, Attr.selected (m.id == selectedModel) ]
                                                [ text (modelOptionLabel m) ]
                                        )
                                        allModels
                                )
                            , if showSchema then
                                input
                                    [ Attr.id "composer-batch-schema"
                                    , Attr.type_ "text"
                                    , Attr.class "composer-batch-input"
                                    , Attr.placeholder t.batchSchemaField
                                    , Attr.attribute "aria-label" t.batchSchemaField
                                    , Attr.value bf.schemaFields
                                    , Attr.disabled bf.uploading
                                    , Events.onInput UpdateBatchSchemaFields
                                    ]
                                    []

                              else
                                text ""
                            , button
                                [ Attr.type_ "button"
                                , Attr.class "btn btn-sm"
                                , Attr.disabled bf.uploading
                                , Events.onClick ToggleBatchMoreOptions
                                ]
                                [ text
                                    (if bf.moreOpen then
                                        t.batchFewerOptions

                                     else
                                        t.batchMoreOptions
                                    )
                                ]
                            ]

                        else
                            []
                       )
                )

          else
            text ""
        , if batchesAvailable && batchMode && bf.moreOpen then
            div [ Attr.class "composer-batch-more" ]
                [ div [ Attr.class "field" ]
                    [ label [ Attr.for "composer-batch-title" ] [ text t.batchTitleField ]
                    , input
                        [ Attr.id "composer-batch-title"
                        , Attr.type_ "text"
                        , Attr.placeholder t.batchTitlePlaceholder
                        , Attr.value bf.title
                        , Attr.disabled bf.uploading
                        , Events.onInput UpdateBatchTitle
                        ]
                        []
                    ]
                , div [ Attr.class "field" ]
                    [ label [ Attr.for "composer-batch-ttl" ] [ text t.batchTtlField ]
                    , select
                        [ Attr.id "composer-batch-ttl"
                        , Attr.class "model-select"
                        , Attr.value bf.ttlHours
                        , Attr.disabled bf.uploading
                        , Events.onInput UpdateBatchTtlHours
                        ]
                        [ option [ Attr.value "24" ] [ text t.batchTtl24h ]
                        , option [ Attr.value "72" ] [ text t.batchTtl3d ]
                        , option [ Attr.value "168" ] [ text t.batchTtl7d ]
                        , option [ Attr.value "336" ] [ text t.batchTtl14d ]
                        ]
                    ]
                , div [ Attr.class "field field-full" ]
                    [ label [ Attr.for "composer-batch-reduce" ] [ text t.batchReduceField ]
                    , input
                        [ Attr.id "composer-batch-reduce"
                        , Attr.type_ "text"
                        , Attr.placeholder t.batchReducePlaceholder
                        , Attr.value bf.reducePrompt
                        , Attr.disabled bf.uploading
                        , Events.onInput UpdateBatchReducePrompt
                        ]
                        []
                    ]
                , div [ Attr.class "field field-full" ]
                    [ label [ Attr.class "toggle-pill" ]
                        [ input
                            [ Attr.type_ "checkbox"
                            , Attr.checked bf.deleteInputsOnComplete
                            , Attr.disabled bf.uploading
                            , Events.onClick ToggleBatchDeleteInputs
                            ]
                            []
                        , span [] [ text t.batchDeleteInputsLabel ]
                        ]
                    , if bf.deleteInputsOnComplete then
                        span [ Attr.class "batch-item-meta-hint" ] [ text t.batchDeleteInputsHint ]

                      else
                        text ""
                    ]
                ]

          else
            text ""
        ]


viewComposerSendButton : Model -> Html Msg
viewComposerSendButton model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        conv =
            activeConversation model

        ( ringHtml, ctxHint ) =
            case model.health of
                HealthOk h ->
                    if h.maxContextLen > 0 then
                        let
                            used =
                                estimateConversationTokens model conv

                            pct =
                                (used * 100) // h.maxContextLen

                            ratio =
                                toFloat used / toFloat h.maxContextLen

                            levelClass =
                                if pct >= 90 then
                                    "crit"

                                else if pct >= 75 then
                                    "warn"

                                else
                                    ""

                            hint =
                                t.contextHintSuffix
                                    (I18n.formatTokensCompact lang used)
                                    (I18n.formatTokensCompact lang h.maxContextLen)
                                    pct
                        in
                        ( Icons.contextRing ratio levelClass, hint )

                    else
                        ( text "", "" )

                _ ->
                    ( text "", "" )

        batchMode =
            isBatchModeActive model

        caps =
            serverCaps model

        hasDraftOrFiles =
            not (String.isEmpty (String.trim model.draft))
                || not (List.isEmpty model.pendingPhotos)
                || not (List.isEmpty model.stagedFiles)

        isPttRecording =
            model.audioState == AudioRecording True

        actionBtn =
            if batchMode then
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-primary composer-send-btn"
                    , Attr.title t.batchStartBtnTitle
                    , Attr.attribute "aria-label" t.batchStartBtnTitle
                    , Attr.disabled (List.isEmpty model.stagedFiles || model.batchForm.uploading)
                    , Events.onClick SendPrompt
                    ]
                    [ Icons.arrowUp 17 ]

            else if isBusy model then
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-danger composer-send-btn"
                    , Attr.title (t.stopTitle ++ ctxHint)
                    , Attr.attribute "aria-label" t.stopAria
                    , Events.onClick AbortGeneration
                    ]
                    [ Icons.stopSquare 14 ]

            else if not hasDraftOrFiles && caps.asr then
                button
                    [ Attr.id "composer-ptt-btn"
                    , Attr.type_ "button"
                    , Attr.attribute "data-ptt" "true"
                    , Attr.classList
                        [ ( "btn-icon", True )
                        , ( "btn-primary", not isPttRecording )
                        , ( "btn-danger", isPttRecording )
                        , ( "composer-send-btn", True )
                        , ( "composer-mic-btn", True )
                        , ( "recording", isPttRecording )
                        , ( "transcribing", model.audioState == AudioTranscribing )
                        ]
                    , Attr.title
                        ((if isPttRecording then
                            t.voicePttRecordingNotice

                          else if model.audioState == AudioTranscribing then
                            t.voiceTranscribingTitle

                          else
                            t.voicePttIdleTitle
                         )
                            ++ ctxHint
                        )
                    , Attr.attribute "aria-label"
                        (if isPttRecording then
                            t.voicePttRecordingNotice

                         else if model.audioState == AudioTranscribing then
                            t.voiceTranscribingAria

                         else
                            t.voicePttIdleAria
                        )
                    , Attr.disabled
                        (model.switchingModel
                            /= Nothing
                            || model.audioState
                            == AudioRecording False
                            || model.audioState
                            == AudioTranscribing
                            || model.batchForm.uploading
                            || model.preparingChatFiles
                        )
                    ]
                    [ if isPttRecording then
                        Icons.stopSquare 13

                      else
                        Icons.mic 16
                    ]

            else
                let
                    blockedReason =
                        armedShortcutBlockedReason model

                    isBlocked =
                        blockedReason /= Nothing

                    sendTitleText =
                        case blockedReason of
                            Just reason ->
                                reason

                            Nothing ->
                                t.sendTitle ++ ctxHint
                in
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-primary composer-send-btn"
                    , Attr.title sendTitleText
                    , Attr.attribute "aria-label" sendTitleText
                    , Attr.disabled (not hasDraftOrFiles || model.preparingChatFiles || isBlocked)
                    , Events.onClick SendPrompt
                    ]
                    [ Icons.arrowUp 17 ]
    in
    div [ Attr.style "display" "inline-flex", Attr.style "align-items" "center" ]
        [ if not batchMode && isBusy model && hasDraftOrFiles then
            button
                [ Attr.type_ "button"
                , Attr.class "btn-icon btn-primary composer-queue-btn"
                , Attr.title t.queueNextTitle
                , Attr.attribute "aria-label" t.queueNextAria
                , Events.onClick SendPrompt
                ]
                [ Icons.arrowUp 15 ]

          else
            text ""
        , div [ Attr.class "composer-send-wrap" ]
            [ ringHtml
            , actionBtn
            ]
        ]


viewQueuedPromptsBar : Model -> Html Msg
viewQueuedPromptsBar model =
    let
        t =
            activeTranslations model

        conv =
            activeConversation model
    in
    if List.isEmpty conv.queuedPrompts then
        text ""

    else
        div [ Attr.class "queued-bar", Attr.attribute "role" "list", Attr.attribute "aria-label" t.queuedPromptsAria ]
            (List.indexedMap (viewQueuedItem model) conv.queuedPrompts)


viewQueuedItem : Model -> Int -> QueuedPrompt -> Html Msg
viewQueuedItem model idx qp =
    let
        t =
            activeTranslations model

        badgeLabel =
            if idx == 0 then
                t.queuedNextBadge

            else
                "#" ++ String.fromInt (idx + 1)

        photoLabel =
            if List.isEmpty qp.photos then
                text ""

            else
                span [ Attr.class "queued-photos" ]
                    [ text (t.queuedPhotoCount (List.length qp.photos)) ]
    in
    if model.editingQueuedId == Just qp.id then
        div [ Attr.class "queued-item", Attr.attribute "role" "listitem" ]
            [ span [ Attr.class "queued-badge" ] [ text badgeLabel ]
            , input
                [ Attr.class "queued-edit-input"
                , Attr.attribute "aria-label" t.editQueuedInputAria
                , Attr.value model.editingQueuedText
                , Events.onInput UpdateEditQueuedText
                , onQueuedEditKeyDown
                ]
                []
            , photoLabel
            , div [ Attr.class "queued-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.saveEditTitle
                    , Attr.attribute "aria-label" t.saveQueuedAria
                    , Events.onClick SaveEditQueuedPrompt
                    ]
                    [ Icons.check 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.cancelEdit
                    , Attr.attribute "aria-label" t.cancelEdit
                    , Events.onClick CancelEditQueuedPrompt
                    ]
                    [ Icons.close 12 ]
                ]
            ]

    else
        div [ Attr.class "queued-item", Attr.attribute "role" "listitem" ]
            [ span [ Attr.class "queued-badge" ] [ text badgeLabel ]
            , span [ Attr.class "queued-text", Attr.title qp.text ] [ text qp.text ]
            , photoLabel
            , div [ Attr.class "queued-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.moveUpTitle
                    , Attr.attribute "aria-label" t.moveUpAria
                    , Attr.disabled (idx == 0)
                    , Events.onClick (MoveQueuedPrompt qp.id -1)
                    ]
                    [ text "↑" ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.moveDownTitle
                    , Attr.attribute "aria-label" t.moveDownAria
                    , Attr.disabled (idx >= List.length (activeConversation model).queuedPrompts - 1)
                    , Events.onClick (MoveQueuedPrompt qp.id 1)
                    ]
                    [ text "↓" ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.forceSendTitle
                    , Attr.attribute "aria-label" t.forceSendAria
                    , Events.onClick (ForceQueuedPrompt qp.id)
                    ]
                    [ Icons.arrowUp 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.editQueuedLabel
                    , Attr.attribute "aria-label" t.editQueuedLabel
                    , Events.onClick (StartEditQueuedPrompt qp.id)
                    ]
                    [ Icons.pencil 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title t.removeQueuedLabel
                    , Attr.attribute "aria-label" t.removeQueuedLabel
                    , Events.onClick (RemoveQueuedPrompt qp.id)
                    ]
                    [ Icons.close 12 ]
                ]
            ]


onQueuedEditKeyDown : Html.Attribute Msg
onQueuedEditKeyDown =
    Events.preventDefaultOn "keydown"
        (Decode.field "key" Decode.string
            |> Decode.map
                (\key ->
                    if key == "Enter" then
                        ( SaveEditQueuedPrompt, True )

                    else if key == "Escape" then
                        ( CancelEditQueuedPrompt, True )

                    else
                        ( NoOp, False )
                )
        )


onPlainEnter : Msg -> Html.Attribute Msg
onPlainEnter msg =
    Events.preventDefaultOn "keydown"
        (Decode.map5
            (\key shift ctrl meta alt ->
                if key == "Enter" && not shift && not ctrl && not meta && not alt then
                    ( msg, True )

                else
                    ( NoOp, False )
            )
            (Decode.field "key" Decode.string)
            (Decode.field "shiftKey" Decode.bool)
            (Decode.field "ctrlKey" Decode.bool)
            (Decode.field "metaKey" Decode.bool)
            (Decode.field "altKey" Decode.bool)
        )


onEnterSend : Msg -> Html.Attribute Msg
onEnterSend msg =
    Events.preventDefaultOn "keydown"
        (Decode.map5
            (\key shift ctrl meta alt ->
                if key == "Enter" && (shift || ctrl || meta || alt) then
                    ( msg, True )

                else
                    ( NoOp, False )
            )
            (Decode.field "key" Decode.string)
            (Decode.field "shiftKey" Decode.bool)
            (Decode.field "ctrlKey" Decode.bool)
            (Decode.field "metaKey" Decode.bool)
            (Decode.field "altKey" Decode.bool)
        )



-- PURE-ELM MARKDOWN RENDERER (headings, GFM tables, lists, quotes, code, inline formatting & safe links)


type Block
    = CodeBlock String String
    | Heading Int String
    | TableBlock (List String) (List (List String))
    | BulletList (List String)
    | OrderedList (List String)
    | BlockQuote (List String)
    | HorizontalRule
    | Paragraph (List String)


renderMarkdown : I18n.Translations -> String -> Maybe String -> String -> List (Html Msg)
renderMarkdown t prefix copiedBlockId raw =
    if String.isEmpty raw then
        []

    else
        raw
            |> parseBlocks
            |> List.indexedMap (viewBlock t prefix copiedBlockId)


parseBlocks : String -> List Block
parseBlocks raw =
    raw
        |> String.replace "\r\n" "\n"
        |> String.split "\n"
        |> parseBlockLines []


parseBlockLines : List Block -> List String -> List Block
parseBlockLines acc remaining =
    case remaining of
        [] ->
            List.reverse acc

        line :: rest ->
            let
                trimmed =
                    String.trim line
            in
            if String.isEmpty trimmed then
                parseBlockLines acc rest

            else if String.startsWith "```" trimmed then
                let
                    lang =
                        String.dropLeft 3 trimmed |> String.trim

                    ( codeLines, afterFence ) =
                        takeUntilFence [] rest
                in
                parseBlockLines (CodeBlock lang (String.join "\n" codeLines) :: acc) afterFence

            else if isHorizontalRuleLine trimmed then
                parseBlockLines (HorizontalRule :: acc) rest

            else
                case parseHeadingLine trimmed of
                    Just ( level, headingText ) ->
                        parseBlockLines (Heading level headingText :: acc) rest

                    Nothing ->
                        case parseTableStart line rest of
                            Just ( headers, bodyRows, afterTable ) ->
                                parseBlockLines (TableBlock headers bodyRows :: acc) afterTable

                            Nothing ->
                                case stripBulletPrefix line of
                                    Just firstItem ->
                                        let
                                            ( moreItems, afterBullets ) =
                                                takeMatching stripBulletPrefix [] rest
                                        in
                                        parseBlockLines (BulletList (firstItem :: moreItems) :: acc) afterBullets

                                    Nothing ->
                                        case stripOrderedPrefix line of
                                            Just firstItem ->
                                                let
                                                    ( moreItems, afterOrdered ) =
                                                        takeMatching stripOrderedPrefix [] rest
                                                in
                                                parseBlockLines (OrderedList (firstItem :: moreItems) :: acc) afterOrdered

                                            Nothing ->
                                                case stripQuotePrefix line of
                                                    Just firstQuote ->
                                                        let
                                                            ( moreQuotes, afterQuotes ) =
                                                                takeMatching stripQuotePrefix [] rest
                                                        in
                                                        parseBlockLines (BlockQuote (firstQuote :: moreQuotes) :: acc) afterQuotes

                                                    Nothing ->
                                                        let
                                                            ( morePara, afterPara ) =
                                                                takeParagraphLines [] rest
                                                        in
                                                        parseBlockLines (Paragraph (line :: morePara) :: acc) afterPara


takeUntilFence : List String -> List String -> ( List String, List String )
takeUntilFence acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            if String.startsWith "```" (String.trim l) then
                ( List.reverse acc, rest )

            else
                takeUntilFence (l :: acc) rest


takeMatching : (String -> Maybe a) -> List a -> List String -> ( List a, List String )
takeMatching matcher acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            case matcher l of
                Just v ->
                    takeMatching matcher (v :: acc) rest

                Nothing ->
                    ( List.reverse acc, lines )


takeParagraphLines : List String -> List String -> ( List String, List String )
takeParagraphLines acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            let
                trimmed =
                    String.trim l
            in
            if
                String.isEmpty trimmed
                    || String.startsWith "```" trimmed
                    || isHorizontalRuleLine trimmed
                    || (parseHeadingLine trimmed /= Nothing)
                    || (parseTableStart l rest /= Nothing)
                    || (stripBulletPrefix l /= Nothing)
                    || (stripOrderedPrefix l /= Nothing)
                    || (stripQuotePrefix l /= Nothing)
            then
                ( List.reverse acc, lines )

            else
                takeParagraphLines (l :: acc) rest


isHorizontalRuleLine : String -> Bool
isHorizontalRuleLine trimmed =
    let
        compact =
            String.replace " " "" trimmed

        len =
            String.length compact
    in
    len >= 3
        && (String.all (\c -> c == '-') compact
                || String.all (\c -> c == '*') compact
                || String.all (\c -> c == '_') compact
           )


parseHeadingLine : String -> Maybe ( Int, String )
parseHeadingLine trimmed =
    let
        countHashes s n =
            if String.startsWith "#" s && n < 6 then
                countHashes (String.dropLeft 1 s) (n + 1)

            else
                ( n, s )

        ( level, afterHashes ) =
            countHashes trimmed 0
    in
    if level >= 1 && String.startsWith " " afterHashes then
        let
            titleText =
                String.trim afterHashes
        in
        if String.isEmpty titleText then
            Nothing

        else
            Just ( level, titleText )

    else
        Nothing


stripBulletPrefix : String -> Maybe String
stripBulletPrefix line =
    let
        t =
            String.trimLeft line
    in
    if String.startsWith "- " t || String.startsWith "* " t || String.startsWith "+ " t then
        Just (String.dropLeft 2 t)

    else
        Nothing


stripOrderedPrefix : String -> Maybe String
stripOrderedPrefix line =
    let
        t =
            String.trimLeft line

        digits =
            takeDigits t

        dLen =
            String.length digits
    in
    if dLen >= 1 && dLen <= 4 then
        let
            afterDigits =
                String.dropLeft dLen t
        in
        if String.startsWith ". " afterDigits || String.startsWith ") " afterDigits then
            Just (String.dropLeft 2 afterDigits)

        else
            Nothing

    else
        Nothing


takeDigits : String -> String
takeDigits s =
    s
        |> String.toList
        |> takeWhileList Char.isDigit
        |> String.fromList


takeWhileList : (a -> Bool) -> List a -> List a
takeWhileList pred xs =
    case xs of
        [] ->
            []

        x :: rest ->
            if pred x then
                x :: takeWhileList pred rest

            else
                []


stripQuotePrefix : String -> Maybe String
stripQuotePrefix line =
    let
        t =
            String.trimLeft line
    in
    if String.startsWith "> " t then
        Just (String.dropLeft 2 t)

    else if t == ">" then
        Just ""

    else
        Nothing


splitTableRow : String -> List String
splitTableRow line =
    let
        trimmed =
            String.trim line

        withoutLead =
            if String.startsWith "|" trimmed then
                String.dropLeft 1 trimmed

            else
                trimmed

        withoutTrail =
            if String.endsWith "|" withoutLead then
                String.dropRight 1 withoutLead

            else
                withoutLead
    in
    withoutTrail
        |> String.split "|"
        |> List.map String.trim


isTableSeparatorCell : String -> Bool
isTableSeparatorCell cell =
    let
        c =
            String.trim cell

        stripped =
            c
                |> (\s ->
                        if String.startsWith ":" s then
                            String.dropLeft 1 s

                        else
                            s
                   )
                |> (\s ->
                        if String.endsWith ":" s then
                            String.dropRight 1 s

                        else
                            s
                   )
    in
    String.length stripped >= 2 && String.all (\ch -> ch == '-') stripped


isTableSeparatorLine : String -> Bool
isTableSeparatorLine line =
    if not (String.contains "|" line) then
        False

    else
        let
            cells =
                splitTableRow line
        in
        not (List.isEmpty cells) && List.all isTableSeparatorCell cells


parseTableStart : String -> List String -> Maybe ( List String, List (List String), List String )
parseTableStart headerLine rest =
    if not (String.contains "|" headerLine) then
        Nothing

    else
        case rest of
            sepLine :: afterSep ->
                if isTableSeparatorLine sepLine then
                    let
                        headers =
                            splitTableRow headerLine

                        colCount =
                            List.length headers

                        ( bodyRows, remaining ) =
                            takeTableRows colCount [] afterSep
                    in
                    if colCount >= 1 then
                        Just ( headers, bodyRows, remaining )

                    else
                        Nothing

                else
                    Nothing

            [] ->
                Nothing


takeTableRows : Int -> List (List String) -> List String -> ( List (List String), List String )
takeTableRows colCount acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            let
                trimmed =
                    String.trim l
            in
            if String.isEmpty trimmed || not (String.contains "|" trimmed) || String.startsWith "```" trimmed then
                ( List.reverse acc, lines )

            else
                let
                    cells =
                        splitTableRow trimmed

                    padded =
                        if List.length cells >= colCount then
                            List.take colCount cells

                        else
                            cells ++ List.repeat (colCount - List.length cells) ""
                in
                takeTableRows colCount (padded :: acc) rest


viewBlock : I18n.Translations -> String -> Maybe String -> Int -> Block -> Html Msg
viewBlock t prefix copiedBlockId idx block =
    case block of
        CodeBlock lang content ->
            let
                blockId =
                    prefix ++ "-c" ++ String.fromInt idx

                labelText =
                    if String.isEmpty lang then
                        t.codeBlockFallback

                    else
                        lang

                isCopied =
                    copiedBlockId == Just blockId

                dlExt =
                    case String.toLower (String.trim lang) of
                        "python" ->
                            ".py"

                        "py" ->
                            ".py"

                        "javascript" ->
                            ".js"

                        "js" ->
                            ".js"

                        "typescript" ->
                            ".ts"

                        "ts" ->
                            ".ts"

                        "json" ->
                            ".json"

                        "csv" ->
                            ".csv"

                        "html" ->
                            ".html"

                        "css" ->
                            ".css"

                        "bash" ->
                            ".sh"

                        "sh" ->
                            ".sh"

                        "sql" ->
                            ".sql"

                        "markdown" ->
                            ".md"

                        "md" ->
                            ".md"

                        "yaml" ->
                            ".yaml"

                        "yml" ->
                            ".yml"

                        "toml" ->
                            ".toml"

                        "xml" ->
                            ".xml"

                        _ ->
                            ".txt"

                dlName =
                    "snippet-" ++ String.fromInt (idx + 1) ++ dlExt
            in
            div [ Attr.class "code-block" ]
                [ div [ Attr.class "code-header" ]
                    [ span [] [ text labelText ]
                    , div [ Attr.class "code-header-actions" ]
                        [ button
                            [ Attr.type_ "button"
                            , Attr.class "code-copy"
                            , Attr.title t.downloadCode
                            , Attr.attribute "aria-label" t.downloadCode
                            , Events.onClick (DownloadRawOutput dlName "text/plain;charset=utf-8" content)
                            ]
                            [ Icons.download 13 ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.classList [ ( "code-copy", True ), ( "copied", isCopied ) ]
                            , Attr.title
                                (if isCopied then
                                    t.copied

                                 else
                                    t.copyCode
                                )
                            , Attr.attribute "aria-label"
                                (if isCopied then
                                    t.copied

                                 else
                                    t.copyCode
                                )
                            , Events.onClick (CopyCode blockId content)
                            ]
                            [ if isCopied then
                                Icons.check 13

                              else
                                Icons.copy 13
                            ]
                        ]
                    ]
                , pre [] [ code [] [ text content ] ]
                ]

        Heading level headingText ->
            case level of
                1 ->
                    h2 [ Attr.class "md-h1" ] (renderInline headingText)

                2 ->
                    h2 [ Attr.class "md-h2" ] (renderInline headingText)

                3 ->
                    h3 [ Attr.class "md-h3" ] (renderInline headingText)

                _ ->
                    h4 [ Attr.class "md-h4" ] (renderInline headingText)

        TableBlock headers rows ->
            div [ Attr.class "md-table-wrap" ]
                [ table [ Attr.class "md-table" ]
                    [ thead []
                        [ tr [] (List.map (\h -> th [] (renderInline h)) headers) ]
                    , tbody []
                        (List.map
                            (\r -> tr [] (List.map (\cell -> td [] (renderInline cell)) r))
                            rows
                        )
                    ]
                ]

        BulletList items ->
            ul [ Attr.class "md-ul" ]
                (List.map (\item -> li [] (renderInline item)) items)

        OrderedList items ->
            ol [ Attr.class "md-ol" ]
                (List.map (\item -> li [] (renderInline item)) items)

        BlockQuote lines ->
            blockquote [ Attr.class "md-quote" ]
                (renderMultilineInline lines)

        HorizontalRule ->
            hr [ Attr.class "md-hr" ] []

        Paragraph lines ->
            p [ Attr.class "md-p" ] (renderMultilineInline lines)


renderMultilineInline : List String -> List (Html Msg)
renderMultilineInline lines =
    lines
        |> List.map renderInline
        |> List.intersperse [ br [] [] ]
        |> List.concat


renderInline : String -> List (Html Msg)
renderInline str =
    str
        |> String.split "`"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ code [ Attr.class "inline-code" ] [ text segment ] ]

                else
                    renderLinks segment
            )
        |> List.concat


isSafeMarkdownLinkUrl : String -> Bool
isSafeMarkdownLinkUrl url =
    let
        trimmed =
            String.trim url

        lower =
            String.toLower trimmed

        hasControlOrSpace =
            String.any (\c -> Char.toCode c <= 32 || Char.toCode c == 127) trimmed
    in
    not hasControlOrSpace
        && (String.startsWith "https://" lower
                || String.startsWith "http://" lower
                || String.startsWith "mailto:" lower
           )


renderLinks : String -> List (Html Msg)
renderLinks str =
    case String.indexes "[" str of
        [] ->
            renderBold str

        openIdx :: _ ->
            let
                before =
                    String.left openIdx str

                afterOpen =
                    String.dropLeft (openIdx + 1) str
            in
            case String.indexes "](" afterOpen of
                [] ->
                    renderBold str

                midIdx :: _ ->
                    let
                        labelStr =
                            String.left midIdx afterOpen

                        afterMid =
                            String.dropLeft (midIdx + 2) afterOpen
                    in
                    case String.indexes ")" afterMid of
                        [] ->
                            renderBold str

                        closeIdx :: _ ->
                            let
                                urlStr =
                                    String.left closeIdx afterMid |> String.trim

                                restStr =
                                    String.dropLeft (closeIdx + 1) afterMid
                            in
                            if not (String.isEmpty labelStr) && isSafeMarkdownLinkUrl urlStr then
                                renderBold before
                                    ++ [ a
                                            [ Attr.class "md-link"
                                            , Attr.href urlStr
                                            , Attr.target "_blank"
                                            , Attr.rel "noopener noreferrer"
                                            ]
                                            (renderBold labelStr)
                                       ]
                                    ++ renderLinks restStr

                            else
                                renderBold (String.left (openIdx + 1) str) ++ renderLinks afterOpen


renderBold : String -> List (Html Msg)
renderBold str =
    str
        |> String.split "**"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ strong [] (renderStrike segment) ]

                else
                    renderStrike segment
            )
        |> List.concat


renderStrike : String -> List (Html Msg)
renderStrike str =
    str
        |> String.split "~~"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ del [] (renderItalic segment) ]

                else
                    renderItalic segment
            )
        |> List.concat


renderItalic : String -> List (Html Msg)
renderItalic str =
    let
        parts =
            String.split "*" str

        total =
            List.length parts
    in
    if total < 3 then
        [ text str ]

    else
        parts
            |> List.indexedMap
                (\idx segment ->
                    if modBy 2 idx == 1 && idx < total - 1 && not (String.isEmpty (String.trim segment)) && not (String.startsWith " " segment) && not (String.endsWith " " segment) then
                        em [] [ text segment ]

                    else if modBy 2 idx == 1 then
                        text ("*" ++ segment ++ (if idx < total - 1 then "*" else ""))

                    else
                        text segment
                )



-- JSON ENCODERS & DECODERS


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


optionalField : String -> Decoder a -> a -> Decoder a
optionalField name dec fallback =
    Decode.oneOf [ Decode.field name dec, Decode.succeed fallback ]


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
        |> andMap (optionalField "enableJsSandbox" Decode.bool defaultSettings.enableJsSandbox)
        |> andMap (optionalField "enablePySandbox" Decode.bool defaultSettings.enablePySandbox)
        |> andMap (optionalField "confirmWebFetch" Decode.bool defaultSettings.confirmWebFetch)
        |> andMap (optionalField "autoTrimContext" Decode.bool defaultSettings.autoTrimContext)
        |> andMap (optionalField "theme" Decode.string defaultSettings.theme)
        |> andMap (optionalField "language" Decode.string defaultSettings.language)
        |> andMap (optionalField "promptLanguage" Decode.string defaultSettings.promptLanguage)
        |> andMap (optionalField "autoReadback" Decode.bool defaultSettings.autoReadback)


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


andMap : Decoder a -> Decoder (a -> b) -> Decoder b
andMap =
    Decode.map2 (|>)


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
        |> andMap (optionalField "bookmarks" Decode.bool False)
        |> andMap (optionalField "bookmarks_count" Decode.int 0)
        |> andMap (optionalField "quickjs" Decode.bool False)
        |> andMap (optionalField "pyodide" Decode.bool False)
        |> andMap (optionalField "pyodide_cache_mode" Decode.string "disabled")
        |> andMap (optionalField "docs" Decode.bool False)
        |> andMap (optionalField "vision" Decode.bool False)
        |> andMap (optionalField "audio" Decode.bool False)
        |> andMap (optionalField "asr" Decode.bool False)
        |> andMap (optionalField "asr_backend" Decode.string "none")
        |> andMap (optionalField "tts" Decode.bool False)
        |> andMap (optionalField "tts_backend" Decode.string "none")
        |> andMap (optionalField "tts_languages" (Decode.list Decode.string) [])
        |> andMap (optionalField "tts_voices" (Decode.list Decode.string) [])
        |> andMap (optionalField "radio" Decode.bool False)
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


type alias JobToolResult =
    { callId : String
    , name : String
    , ok : Bool
    , output : String
    , renderedWith : String
    , elapsedMs : Int
    }


type alias JobTurn =
    { content : String
    , reasoning : String
    , toolCalls : List ToolCall
    , stats : MessageStats
    , toolResults : List JobToolResult
    }


type JobEvent
    = JobCreated
        { convId : String
        , messageId : Int
        , jobId : String
        , status : String
        , queuePosition : Maybe Int
        , queueDepth : Int
        , seq : Int
        , clientRequestId : String
        }
    | JobSnapshot
        { convId : String
        , messageId : Int
        , jobId : String
        , status : String
        , queuePosition : Maybe Int
        , queueDepth : Int
        , seq : Int
        , content : String
        , reasoning : String
        , toolCalls : List ToolCall
        , turns : List JobTurn
        , stats : MessageStats
        , errorMessage : Maybe String
        }
    | JobToolTurn
        { convId : String
        , messageId : Int
        , seq : Int
        , turn : JobTurn
        }
    | JobStatus
        { convId : String
        , status : String
        , queuePosition : Maybe Int
        , queueDepth : Int
        , seq : Int
        }
    | JobDelta
        { convId : String
        , messageId : Int
        , seq : Int
        , content : String
        , reasoning : String
        , toolCalls : List ToolCall
        }
    | JobDone
        { convId : String
        , messageId : Int
        , stats : MessageStats
        , finishReason : String
        }
    | JobCancelled
        { convId : String
        , messageId : Int
        , elapsedMs : Int
        }
    | JobError
        { convId : String
        , messageId : Int
        , code : String
        , message : String
        }
    | JobDisconnected { convId : String }
    | JobMissing { convId : String }


jobToolResultDecoder : Decoder JobToolResult
jobToolResultDecoder =
    Decode.map6
        (\callId name ok output renderedWith elapsedMs ->
            { callId = callId
            , name = name
            , ok = ok
            , output = output
            , renderedWith = renderedWith
            , elapsedMs = elapsedMs
            }
        )
        (optionalField "callId" Decode.string "")
        (optionalField "name" Decode.string "")
        (optionalField "ok" Decode.bool True)
        (optionalField "output" Decode.string "")
        (optionalField "renderedWith" Decode.string "")
        (optionalField "elapsedMs" Decode.int 0)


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


type StreamEvent
    = ReasoningChunk String
    | ContentChunk String
    | ToolCallChunk ToolCall
    | StreamDone MessageStats String
    | StreamAborted Int
    | StreamError String String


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


type alias ToolResultPayload =
    { callId : String
    , ok : Bool
    , output : String
    , images : List String
    , generatedFiles : List GeneratedFile
    , renderedWith : String
    , elapsedMs : Int
    }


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


type alias PreparedChatFiles =
    { draft : String
    , files : List AttachedFile
    , photos : List AttachedPhoto
    , skipped : List ( String, SkippedFileReason )
    }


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
        , ( "enableJsSandbox", Encode.bool s.enableJsSandbox )
        , ( "enablePySandbox", Encode.bool s.enablePySandbox )
        , ( "confirmWebFetch", Encode.bool s.confirmWebFetch )
        , ( "autoTrimContext", Encode.bool s.autoTrimContext )
        , ( "theme", Encode.string s.theme )
        , ( "language", Encode.string s.language )
        , ( "promptLanguage", Encode.string s.promptLanguage )
        , ( "autoReadback", Encode.bool s.autoReadback )
        ]


encodeTranscriptExport : String -> Model -> Encode.Value
encodeTranscriptExport fmt model =
    let
        t =
            activeTranslations model

        conv =
            activeConversation model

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
                        , ( "quickjs", Encode.bool h.quickjs )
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
                , ( "enableJsSandbox", Encode.bool s.enableJsSandbox )
                , ( "enablePySandbox", Encode.bool s.enablePySandbox )
                , ( "confirmWebFetch", Encode.bool s.confirmWebFetch )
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
            if req.settings.enableWebFetch && not req.forceSynthesis && not (List.isEmpty req.tools) then
                "When answering from web results, verify official sources with web_fetch rather than relying only on search snippets, cite source URLs, and preserve original local terms/codes (such as dish names or dietary labels like L, G, M) accurately."

            else
                ""

        synthesisNote =
            if req.forceSynthesis then
                "Tool call limit reached. Do not call any more tools; provide your best final answer now summarizing what you found and noting any missing data or blockers."

            else
                ""

        filesNote =
            attachedFilesSummary
                (req.settings.enableJsSandbox || req.settings.enablePySandbox)
                req.attachedFiles

        fullSystem =
            [ sysBase, dateNote, langInstruction, webGroundingNote, synthesisNote ]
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
        , ( "maxOutputChars", Encode.int req.maxOutputChars )
        , ( "promptLanguage", Encode.string req.settings.promptLanguage )
        , ( "messages", Encode.list identity (systemMessages ++ historyMessages) )
        , ( "tools", Encode.list identity req.tools )
        ]



-- BATCH QUEUE DECODERS & WORKSPACE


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

    else
        defaultBatchLanguageFor model.browserLanguages model.settings


submitStagedBatch : Model -> ( Model, Cmd Msg )
submitStagedBatch model =
    let
        t =
            activeTranslations model

        bf =
            model.batchForm

        files =
            model.stagedFiles

        chosenModel =
            preferredModelForBatch bf.preset model

        schemaList =
            if bf.preset == "extract_table" || (bf.preset == "custom" && not (String.isEmpty (String.trim bf.schemaFields))) then
                bf.schemaFields
                    |> String.split ","
                    |> List.map String.trim
                    |> List.filter (not << String.isEmpty)

            else
                []

        ttlNum =
            String.toFloat (String.trim bf.ttlHours) |> Maybe.withDefault 72

        promptStr =
            String.trim model.draft

        autoTitle =
            if not (String.isEmpty (String.trim bf.title)) then
                String.trim bf.title

            else
                t.batchPresetLabel bf.preset ++ " (" ++ String.fromInt (List.length files) ++ ")"
    in
    if List.isEmpty files then
        ( { model | errorBanner = Just t.batchNeedFileError }, Cmd.none )

    else
        ( { model
            | batchForm = { bf | uploading = True, uploadDone = 0, uploadTotal = List.length files }
            , errorBanner = Nothing
          }
        , batchAction
            (Encode.object
                [ ( "action", Encode.string "create_and_start" )
                , ( "convId", Encode.string model.activeId )
                , ( "apiKey", Encode.string model.settings.apiKey )
                , ( "preset", Encode.string bf.preset )
                , ( "model", Encode.string chosenModel )
                , ( "title", Encode.string autoTitle )
                , ( "language", Encode.string (effectiveBatchLanguage model) )
                , ( "prompt", Encode.string promptStr )
                , ( "schemaFields", Encode.list Encode.string schemaList )
                , ( "reducePrompt", Encode.string (String.trim bf.reducePrompt) )
                , ( "fileIds", Encode.list (Encode.string << .id) files )
                , ( "ttlHours", Encode.float ttlNum )
                , ( "deleteInputsOnComplete", Encode.bool bf.deleteInputsOnComplete )
                ]
            )
        )


submitUrlDigestBatch : List String -> Model -> ( Model, Cmd Msg )
submitUrlDigestBatch urls model =
    let
        t =
            activeTranslations model

        bf =
            model.batchForm

        chosenModel =
            preferredModelForBatch "url_digest" model

        ttlNum =
            String.toFloat (String.trim bf.ttlHours) |> Maybe.withDefault 72

        autoTitle =
            t.batchPresetLabel "url_digest" ++ " (" ++ String.fromInt (List.length urls) ++ ")"
    in
    ( { model
        | batchForm = { bf | uploading = True, uploadDone = 0, uploadTotal = List.length urls }
        , errorBanner = Nothing
      }
    , batchAction
        (Encode.object
            [ ( "action", Encode.string "create_and_start" )
            , ( "convId", Encode.string model.activeId )
            , ( "apiKey", Encode.string model.settings.apiKey )
            , ( "preset", Encode.string "url_digest" )
            , ( "model", Encode.string chosenModel )
            , ( "title", Encode.string autoTitle )
            , ( "language", Encode.string (effectiveBatchLanguage model) )
            , ( "prompt", Encode.string "" )
            , ( "schemaFields", Encode.list Encode.string [] )
            , ( "reducePrompt", Encode.string (String.trim bf.reducePrompt) )
            , ( "urls", Encode.list Encode.string urls )
            , ( "ttlHours", Encode.float ttlNum )
            , ( "deleteInputsOnComplete", Encode.bool False )
            ]
        )
    )


attachActiveConversationBatchesCmd : Model -> List (Cmd Msg)
attachActiveConversationBatchesCmd model =
    let
        conv =
            activeConversation model

        batchIds =
            conv.messages
                |> List.filterMap .batchId
    in
    List.map
        (\bid ->
            batchAction
                (Encode.object
                    [ ( "action", Encode.string "get" )
                    , ( "batchId", Encode.string bid )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
        )
        batchIds


openBatchInChat : String -> Model -> ( Model, Cmd Msg )
openBatchInChat batchId model =
    let
        existingConv =
            model.conversations
                |> List.filter (\c -> List.any (\m -> m.batchId == Just batchId) c.messages)
                |> List.head

        fetchCmd =
            batchAction
                (Encode.object
                    [ ( "action", Encode.string "get" )
                    , ( "batchId", Encode.string batchId )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
    in
    case existingConv of
        Just conv ->
            let
                nextTabs =
                    if List.member conv.id model.openTabIds then
                        model.openTabIds

                    else
                        model.openTabIds ++ [ conv.id ]

                updated =
                    { model
                        | activeId = conv.id
                        , openTabIds = nextTabs
                        , sidebarOpen = False
                        , errorBanner = Nothing
                    }
            in
            ( updated, Cmd.batch [ persist updated, fetchCmd, scrollBottom True ] )

        Nothing ->
            let
                summaryTitle =
                    model.batchList
                        |> List.filter (\b -> b.batchId == batchId)
                        |> List.head
                        |> Maybe.map .title
                        |> Maybe.withDefault batchId

                newId =
                    "chat-" ++ String.fromInt model.nextConvSeq

                batchMsg =
                    { id = model.nextMsgId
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
                    , batchId = Just batchId
                    , cancelled = False
                    , thinkingMs = 0
                    }

                newConv =
                    { id = newId
                    , title = truncateTitle summaryTitle
                    , messages = [ batchMsg ]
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
                        , nextMsgId = model.nextMsgId + 1
                        , sidebarOpen = False
                        , errorBanner = Nothing
                    }
            in
            ( updated, Cmd.batch [ persist updated, fetchCmd, scrollBottom True ] )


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


handleBatchEvent : Encode.Value -> Model -> ( Model, Cmd Msg )
handleBatchEvent rawVal model =
    let
        t =
            activeTranslations model
    in
    case Decode.decodeValue (Decode.field "type" Decode.string) rawVal of
        Ok "upload_progress" ->
            let
                done =
                    Decode.decodeValue (Decode.field "done" Decode.int) rawVal |> Result.withDefault model.batchForm.uploadDone

                total =
                    Decode.decodeValue (Decode.field "total" Decode.int) rawVal |> Result.withDefault model.batchForm.uploadTotal

                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | uploading = True, uploadDone = done, uploadTotal = total } }
            , Cmd.none
            )

        Ok "batch_started" ->
            let
                bf =
                    model.batchForm

                resetForm =
                    { bf
                        | uploading = False
                        , uploadDone = 0
                        , uploadTotal = 0
                        , title = ""
                        , reducePrompt = ""
                        , moreOpen = False
                        , modeOverride = Nothing
                        , presetTouched = False
                    }

                targetConvId =
                    Decode.decodeValue (Decode.field "convId" Decode.string) rawVal
                        |> Result.withDefault model.activeId
                        |> (\cid ->
                                if String.isEmpty cid then
                                    model.activeId

                                else
                                    cid
                           )

                promptText =
                    Decode.decodeValue (Decode.field "promptText" Decode.string) rawVal
                        |> Result.withDefault ""
                        |> String.trim

                fileNames =
                    Decode.decodeValue (Decode.field "fileNames" (Decode.list Decode.string)) rawVal
                        |> Result.withDefault []
            in
            case Decode.decodeValue (Decode.field "batch" batchDetailDecoder) rawVal of
                Ok detail ->
                    let
                        summaryLine =
                            t.batchSubmittedSummary (t.batchPresetLabel detail.summary.preset) (max (List.length fileNames) detail.summary.counts.total)

                        previewFiles =
                            if List.isEmpty fileNames then
                                ""

                            else
                                "\n"
                                    ++ String.join ", " (List.take 5 fileNames)
                                    ++ (if List.length fileNames > 5 then
                                            " " ++ t.batchMoreFiles (List.length fileNames - 5)

                                        else
                                            ""
                                       )

                        userContent =
                            summaryLine
                                ++ previewFiles
                                ++ (if String.isEmpty promptText then
                                        ""

                                    else
                                        "\n\n" ++ promptText
                                   )

                        userMsg =
                            { id = model.nextMsgId
                            , role = UserRole
                            , content = userContent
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
                            }

                        batchMsg =
                            { id = model.nextMsgId + 1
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
                            , batchId = Just detail.summary.batchId
                            , cancelled = False
                            , thinkingMs = 0
                            }

                        updatedConvs =
                            List.map
                                (\c ->
                                    if c.id == targetConvId then
                                        let
                                            newTitle =
                                                if List.isEmpty c.messages then
                                                    truncateTitle detail.summary.title

                                                else
                                                    c.title
                                        in
                                        { c | title = newTitle, messages = c.messages ++ [ userMsg, batchMsg ] }

                                    else
                                        c
                                )
                                model.conversations

                        updatedModel =
                            { model
                                | conversations = updatedConvs
                                , nextMsgId = model.nextMsgId + 2
                                , draft = ""
                                , stagedFiles = []
                                , batchForm = resetForm
                                , batchList = upsertBatchSummary detail.summary model.batchList
                                , batchesById = Dict.insert detail.summary.batchId detail model.batchesById
                                , missingBatchIds = Set.remove detail.summary.batchId model.missingBatchIds
                                , batchLoading = False
                                , statusNotice = Just t.batchStartedNotice
                                , errorBanner = Nothing
                            }
                    in
                    ( updatedModel, Cmd.batch [ persist updatedModel, fetchHealth (effectiveApiKey updatedModel), scrollBottom True ] )

                Err _ ->
                    ( { model
                        | stagedFiles = []
                        , draft = ""
                        , batchForm = resetForm
                        , batchLoading = False
                        , statusNotice = Just t.batchStartedShortNotice
                      }
                    , fetchHealth (effectiveApiKey model)
                    )

        Ok "list_loaded" ->
            case Decode.decodeValue (Decode.field "batches" (Decode.list batchSummaryDecoder)) rawVal of
                Ok list ->
                    ( { model
                        | batchList = list
                        , batchLoading = False
                      }
                    , Cmd.none
                    )

                Err _ ->
                    ( { model | batchLoading = False }, Cmd.none )

        Ok "detail_loaded" ->
            case Decode.decodeValue (Decode.field "batch" batchDetailDecoder) rawVal of
                Ok detail ->
                    ( { model
                        | batchesById = Dict.insert detail.summary.batchId detail model.batchesById
                        , missingBatchIds = Set.remove detail.summary.batchId model.missingBatchIds
                        , batchList = upsertBatchSummary detail.summary model.batchList
                        , batchLoading = False
                      }
                    , Cmd.none
                    )

                Err _ ->
                    ( { model | batchLoading = False }, Cmd.none )

        Ok "batch_missing" ->
            let
                missingId =
                    Decode.decodeValue (Decode.field "batchId" Decode.string) rawVal |> Result.withDefault ""
            in
            ( { model
                | missingBatchIds = Set.insert missingId model.missingBatchIds
                , batchesById = Dict.remove missingId model.batchesById
                , batchList = List.filter (\b -> b.batchId /= missingId) model.batchList
                , batchLoading = False
              }
            , Cmd.none
            )

        Ok "batch_deleted" ->
            let
                deletedId =
                    Decode.decodeValue (Decode.field "batchId" Decode.string) rawVal |> Result.withDefault ""
            in
            ( { model
                | batchList = List.filter (\b -> b.batchId /= deletedId) model.batchList
                , batchesById = Dict.remove deletedId model.batchesById
                , missingBatchIds = Set.insert deletedId model.missingBatchIds
                , statusNotice = Just t.batchDeletedNotice
              }
            , fetchHealth (effectiveApiKey model)
            )

        Ok "export_done" ->
            let
                fname =
                    Decode.decodeValue (Decode.field "filename" Decode.string) rawVal |> Result.withDefault "batch-export"
            in
            ( { model | statusNotice = Just (t.batchExportedNotice fname) }, Cmd.none )

        Ok "error" ->
            let
                errCode =
                    Decode.decodeValue (Decode.field "code" Decode.string) rawVal |> Result.withDefault ""

                httpStatus =
                    Decode.decodeValue (Decode.field "status" Decode.int) rawVal |> Result.withDefault 0

                itemIndex =
                    Decode.decodeValue (Decode.field "index" Decode.int) rawVal |> Result.withDefault 0

                detail =
                    Decode.decodeValue (Decode.field "detail" Decode.string) rawVal |> Result.withDefault ""

                rawMsg =
                    Decode.decodeValue (Decode.field "message" Decode.string) rawVal |> Result.withDefault ""

                errMsg =
                    case errCode of
                        "list_failed" ->
                            t.errBatchListFailed httpStatus

                        "upload_failed" ->
                            t.errBatchUploadFailed itemIndex detail

                        "start_failed" ->
                            t.errBatchStartFailed detail

                        _ ->
                            if String.isEmpty rawMsg then
                                t.errBatchFailedDefault

                            else
                                rawMsg

                bf =
                    model.batchForm
            in
            ( { model
                | batchForm = { bf | uploading = False }
                , batchLoading = False
                , errorBanner = Just errMsg
              }
            , Cmd.none
            )

        _ ->
            ( model, Cmd.none )


batchStatusClass : String -> String
batchStatusClass status =
    case status of
        "completed" ->
            "batch-status-pill is-ok"

        "running" ->
            "batch-status-pill is-running"

        "queued" ->
            "batch-status-pill is-queued"

        "paused" ->
            "batch-status-pill is-warn"

        "failed" ->
            "batch-status-pill is-err"

        "cancelled" ->
            "batch-status-pill is-muted"

        _ ->
            "batch-status-pill"


viewDrawerBatches : Model -> Html Msg
viewDrawerBatches model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        storageNote =
            case model.health of
                HealthOk h ->
                    case h.batches of
                        Just b ->
                            I18n.formatBytes lang b.sizeBytes ++ " / " ++ I18n.formatBytes lang b.maxBytes

                        Nothing ->
                            ""

                _ ->
                    ""
    in
    div
        [ Attr.id "drawer-tabpanel-batches"
        , Attr.class "drawer-batches"
        , Attr.attribute "role" "tabpanel"
        , Attr.attribute "aria-labelledby" "drawer-tab-batches"
        ]
        [ div [ Attr.class "drawer-batches-head" ]
            [ span []
                [ text
                    (if String.isEmpty storageNote then
                        t.batchQueueTitle

                     else
                        "NVMe: " ++ storageNote
                    )
                ]
            , button
                [ Attr.type_ "button"
                , Attr.class "btn-icon btn-icon-xs"
                , Attr.title t.refresh
                , Attr.attribute "aria-label" t.refresh
                , Attr.disabled model.batchLoading
                , Events.onClick RefreshBatches
                ]
                [ Icons.refresh 13 ]
            ]
        , if List.isEmpty model.batchList then
            div [ Attr.class "batch-empty" ]
                [ text
                    (if model.batchLoading then
                        t.batchLoadingList

                     else
                        t.batchEmptyList
                    )
                ]

          else
            div [ Attr.class "batch-list" ]
                (List.map
                    (\b ->
                        let
                            doneCount =
                                b.counts.completed + b.counts.failed + b.counts.cancelled

                            displayTitle =
                                if String.isEmpty (String.trim b.title) || b.title == "Batch" then
                                    t.batchFallbackTitle

                                else
                                    b.title
                        in
                        button
                            [ Attr.type_ "button"
                            , Attr.class "batch-row"
                            , Events.onClick (OpenBatchInChat b.batchId)
                            ]
                            [ div [ Attr.class "batch-row-top" ]
                                [ strong [ Attr.class "batch-row-title" ] [ text displayTitle ]
                                , span [ Attr.class (batchStatusClass b.status) ] [ text (t.batchStatusLabel b.status) ]
                                ]
                            , div [ Attr.class "batch-row-meta" ]
                                [ span [] [ text (t.batchPresetLabel b.preset) ]
                                , span [] [ text (" · " ++ String.fromInt doneCount ++ "/" ++ String.fromInt b.counts.total) ]
                                , span [] [ text (" · " ++ I18n.formatBytes lang b.sizeBytes) ]
                                ]
                            ]
                    )
                    model.batchList
                )
        ]


viewInlineBatchCard : Model -> String -> Html Msg
viewInlineBatchCard model batchId =
    let
        t =
            activeTranslations model

        apiKeyRequired =
            isApiKeyRequired model
    in
    if Set.member batchId model.missingBatchIds then
        div [ Attr.class "batch-inline-card" ]
            [ div [ Attr.class "batch-card-header" ]
                [ strong [] [ text batchId ]
                , span [ Attr.class "batch-status-pill is-muted" ] [ text "TTL" ]
                ]
            , div [ Attr.class "batch-info-box" ] [ text t.batchExpiredMissing ]
            ]

    else
        case Dict.get batchId model.batchesById of
            Nothing ->
                div [ Attr.class "batch-inline-card" ]
                    [ div [ Attr.class "batch-card-header" ]
                        [ strong [] [ text batchId ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn btn-sm"
                            , Events.onClick (OpenBatchInChat batchId)
                            ]
                            [ Icons.refresh 13, span [] [ text t.refresh ] ]
                        ]
                    , div [ Attr.class "batch-info-box" ] [ text t.batchLoadingCard ]
                    ]

            Just detail ->
                let
                    s =
                        detail.summary

                    total =
                        max 1 s.counts.total

                    doneCount =
                        s.counts.completed + s.counts.failed + s.counts.cancelled

                    pct =
                        min 100 ((doneCount * 100) // total)

                    isActive =
                        s.status == "queued" || s.status == "running"

                    isPaused =
                        s.status == "paused"

                    hasFailedOrCancelled =
                        s.counts.failed > 0 || s.counts.cancelled > 0 || s.reduceStatus == "failed"

                    hasAnyImageItems =
                        s.preset == "describe_images" || List.any (\it -> it.detectedKind == "image") detail.items

                    hasWritableImage =
                        List.any .metadataDownloadSupported detail.items

                    displayTitle =
                        if String.isEmpty (String.trim s.title) || s.title == "Batch" then
                            t.batchFallbackTitle

                        else
                            s.title

                    itemCount =
                        List.length detail.items

                    itemsExpanded =
                        itemCount <= 8 || Set.member s.batchId model.expandedBatchIds

                    visibleItems =
                        if itemsExpanded then
                            detail.items

                        else
                            List.take 5 detail.items
                in
                div [ Attr.class "batch-inline-card" ]
                    [ div [ Attr.class "batch-card-header" ]
                        [ div []
                            [ strong [] [ text displayTitle ]
                            , span [ Attr.class "batch-subtitle" ]
                                [ text (" · " ++ t.batchPresetLabel s.preset ++ " · " ++ s.model) ]
                            ]
                        , span [ Attr.class (batchStatusClass s.status) ] [ text (t.batchStatusLabel s.status) ]
                        ]
                    , div [ Attr.class "batch-progress-wrap" ]
                        [ div [ Attr.class "batch-progress-bar" ]
                            [ div [ Attr.class "batch-progress-fill", Attr.style "width" (String.fromInt pct ++ "%") ] [] ]
                        , span [ Attr.class "batch-progress-label" ]
                            [ text
                                (t.batchProgressSummary
                                    { completed = s.counts.completed
                                    , running = s.counts.running
                                    , queued = s.counts.queued
                                    , failed = s.counts.failed
                                    }
                                )
                            ]
                        ]
                    , div [ Attr.class "batch-actions-bar" ]
                        [ if isActive then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (TriggerBatchAction "pause" s.batchId) ]
                                [ text t.batchPause ]

                          else
                            text ""
                        , if isPaused then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm btn-primary", Events.onClick (TriggerBatchAction "resume" s.batchId) ]
                                [ text t.batchResume ]

                          else
                            text ""
                        , if isActive || isPaused then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (TriggerBatchAction "cancel" s.batchId) ]
                                [ text t.batchCancel ]

                          else
                            text ""
                        , if hasFailedOrCancelled && not isActive then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (TriggerBatchAction "retry-failed" s.batchId) ]
                                [ Icons.rotateCcw 13, span [] [ text t.batchRetryFailed ] ]

                          else
                            text ""
                        , button [ Attr.type_ "button", Attr.class "btn btn-sm btn-danger", Events.onClick (TriggerBatchAction "delete" s.batchId) ]
                            [ Icons.trash 13, span [] [ text t.delete ] ]
                        ]
                    , div [ Attr.class "batch-exports" ]
                        ([ span [ Attr.class "batch-export-label" ] [ text t.batchExportPrefix ] ]
                            ++ (if hasWritableImage then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm btn-primary"
                                        , Attr.title t.batchImagesZipTitle
                                        , Events.onClick (ExportBatch s.batchId "images-zip")
                                        ]
                                        [ Icons.download 13, span [] [ text t.batchImagesZipBtn ] ]
                                    ]

                                else
                                    []
                               )
                            ++ (if s.preset == "radio_program" && s.counts.completed > 0 then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm btn-primary"
                                        , Events.onClick (ExportBatch s.batchId "audio-zip")
                                        ]
                                        [ Icons.download 13, span [] [ text t.batchAudioZipBtn ] ]
                                    ]

                                else
                                    []
                               )
                            ++ (if hasAnyImageItems then
                                    [ button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "xmp-zip") ]
                                        [ Icons.download 13, span [] [ text "XMP ZIP" ] ]
                                    ]

                                else
                                    []
                               )
                            ++ [ button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "markdown") ] [ Icons.download 13, span [] [ text "MD" ] ]
                               , button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "csv") ] [ Icons.download 13, span [] [ text "CSV" ] ]
                               , button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "json") ] [ Icons.download 13, span [] [ text "JSON" ] ]
                               , button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "jsonl") ] [ Icons.download 13, span [] [ text "JSONL" ] ]
                               ]
                        )
                    , case detail.reduceText of
                        Just rtxt ->
                            let
                                redCopyId =
                                    "reduce-" ++ s.batchId

                                redCopied =
                                    model.copiedBlockId == Just redCopyId
                            in
                            div [ Attr.class "batch-reduce-box" ]
                                [ strong [] [ text t.batchReduceHeading ]
                                , div [] (renderMarkdown t redCopyId model.copiedBlockId rtxt)
                                , div [ Attr.class "output-actions" ]
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.classList [ ( "output-action-btn", True ), ( "copied", redCopied ) ]
                                        , Events.onClick (CopyCode redCopyId rtxt)
                                        ]
                                        [ if redCopied then
                                            Icons.check 13

                                          else
                                            Icons.copy 13
                                        , span []
                                            [ text
                                                (if redCopied then
                                                    t.copied

                                                 else
                                                    t.copyMarkdown
                                                )
                                            ]
                                        ]
                                    , button
                                        [ Attr.type_ "button"
                                        , Attr.class "output-action-btn"
                                        , Events.onClick (DownloadRawOutput (s.batchId ++ "-synthesis.md") "text/markdown;charset=utf-8" rtxt)
                                        ]
                                        [ Icons.download 13
                                        , span [] [ text t.downloadMarkdown ]
                                        ]
                                    ]
                                ]

                        Nothing ->
                            case detail.reduceError of
                                Just rerr ->
                                    div [ Attr.class "batch-reduce-box is-err" ]
                                        [ strong [] [ text t.batchReduceFailedHeading ]
                                        , p [] [ text rerr ]
                                        ]

                                Nothing ->
                                    if s.reduceStatus == "running" || s.reduceStatus == "pending" then
                                        div [ Attr.class "batch-info-box" ]
                                            [ text (t.batchReduceStatusLine (t.batchReduceStatusLabel s.reduceStatus)) ]

                                    else
                                        text ""
                    , div [ Attr.class "batch-items" ]
                        (List.map (viewBatchInlineItem t model.copiedBlockId s.batchId s.preset apiKeyRequired) visibleItems
                            ++ (if itemCount > 8 then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm"
                                        , Events.onClick (ToggleBatchItemsExpanded s.batchId)
                                        ]
                                        [ text
                                            (if itemsExpanded then
                                                t.batchFewerOptions

                                             else
                                                t.batchMoreFiles (itemCount - 5)
                                            )
                                        ]
                                    ]

                                else
                                    []
                               )
                        )
                    ]


viewBatchInlineItem : I18n.Translations -> Maybe String -> String -> String -> Bool -> BatchItemView -> Html Msg
viewBatchInlineItem t copiedBlockId batchId preset apiKeyRequired it =
    let
        showThumb =
            it.detectedKind == "image"
                && not apiKeyRequired
                && List.member it.detectedFormat [ "jpeg", "png", "webp", "gif", "avif", "jxl" ]
                && it.metadataDownloadReason /= Just "input_deleted"

        thumbUrl =
            "/v1/batches/" ++ batchId ++ "/items/" ++ it.itemId ++ "/input"

        itemCopyId =
            "bitem-" ++ batchId ++ "-" ++ it.itemId

        itemCopied =
            copiedBlockId == Just itemCopyId

        rawOut =
            String.trim it.rawText

        ( outExt, outMime, copyLabel ) =
            if preset == "extract_table" || String.startsWith "{" rawOut || String.startsWith "[" rawOut then
                ( ".json", "application/json;charset=utf-8", t.copyRaw )

            else if preset == "transcribe_audio" then
                ( ".txt", "text/plain;charset=utf-8", t.copyRaw )

            else
                ( ".md", "text/markdown;charset=utf-8", t.copyMarkdown )

        outDlName =
            (if String.isEmpty it.filename then
                it.itemId

             else
                it.filename
            )
                ++ outExt

        rawActions =
            if it.status /= "completed" || String.isEmpty rawOut then
                []

            else
                [ button
                    [ Attr.type_ "button"
                    , Attr.classList [ ( "output-action-btn", True ), ( "copied", itemCopied ) ]
                    , Events.onClick (CopyCode itemCopyId it.rawText)
                    ]
                    [ if itemCopied then
                        Icons.check 13

                      else
                        Icons.copy 13
                    , span []
                        [ text
                            (if itemCopied then
                                t.copied

                             else
                                copyLabel
                            )
                        ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "output-action-btn"
                    , Events.onClick (DownloadRawOutput outDlName outMime it.rawText)
                    ]
                    [ Icons.download 13
                    , span [] [ text (t.downloadRaw ++ " (" ++ outExt ++ ")") ]
                    ]
                ]

        imageActions =
            if it.detectedKind /= "image" || it.status /= "completed" then
                []

            else if it.metadataDownloadSupported then
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "output-action-btn"
                    , Attr.title t.downloadWithMetadataTitle
                    , Events.onClick (DownloadBatchItemMetadata batchId it.itemId it.filename)
                    ]
                    [ Icons.download 13
                    , span [] [ text t.downloadWithMetadataBtn ]
                    ]
                ]

            else
                let
                    origBtn =
                        if it.metadataDownloadReason /= Just "input_deleted" then
                            [ button
                                [ Attr.type_ "button"
                                , Attr.class "output-action-btn"
                                , Events.onClick (DownloadBatchItemInput batchId it.itemId it.filename)
                                ]
                                [ Icons.download 13
                                , span [] [ text t.downloadOriginal ]
                                ]
                            ]

                        else
                            []

                    hintText =
                        case it.metadataDownloadReason of
                            Just "input_deleted" ->
                                t.metadataDeletedInputHint

                            Just "exiftool_required" ->
                                t.metadataExiftoolHint

                            Just "format_unsupported" ->
                                t.metadataUnsupportedHint it.detectedFormat

                            _ ->
                                ""
                in
                origBtn
                    ++ (if String.isEmpty hintText then
                            []

                        else
                            [ span [ Attr.class "batch-item-meta-hint" ] [ text hintText ] ]
                       )

        radioAudioActions =
            if preset == "radio_program" && it.status == "completed" then
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "output-action-btn"
                    , Events.onClick (DownloadBatchItemAudio batchId it.itemId it.filename)
                    ]
                    [ Icons.download 13
                    , span [] [ text t.downloadAudioBtn ]
                    ]
                ]

            else
                []

        allActions =
            rawActions ++ imageActions ++ radioAudioActions
    in
    details [ Attr.class "batch-item-card", Attr.attribute "open" "" ]
        [ summary [ Attr.class "batch-item-summary" ]
            [ span [ Attr.class "batch-item-summary-left" ]
                [ if showThumb then
                    img [ Attr.class "batch-item-thumb", Attr.src thumbUrl, Attr.alt it.filename, Attr.attribute "loading" "lazy" ] []

                  else
                    text ""
                , span [ Attr.class "batch-item-name" ]
                    [ text
                        (case it.sourceUrl of
                            Just u ->
                                u

                            Nothing ->
                                it.filename
                        )
                    ]
                ]
            , span [ Attr.class (batchStatusClass it.status) ] [ text (t.batchStatusLabel it.status) ]
            ]
        , case it.error of
            Just e ->
                div [ Attr.class "batch-item-err" ] [ text e ]

            Nothing ->
                text ""
        , if not (List.isEmpty it.parsedFields) then
            div [ Attr.class "batch-kv-grid" ]
                (List.map
                    (\( k, v ) ->
                        div [ Attr.class "batch-kv-row" ]
                            [ span [ Attr.class "batch-kv-key" ] [ text k ]
                            , span [ Attr.class "batch-kv-val" ] [ text v ]
                            ]
                    )
                    it.parsedFields
                )

          else if not (String.isEmpty it.rawText) then
            div [ Attr.style "margin-top" "8px" ]
                (renderMarkdown t itemCopyId copiedBlockId it.rawText)

          else
            text ""
        , if List.isEmpty allActions then
            text ""

          else
            div [ Attr.class "batch-item-actions" ] allActions
        ]



-- SHORTCUTS & CHAT COMPRESSION


shortcutRequirementFromString : String -> ShortcutRequirement
shortcutRequirementFromString raw =
    case String.toLower (String.trim raw) of
        "text" ->
            RequireText

        "input" ->
            RequireText

        "attachment" ->
            RequireAttachment

        "file" ->
            RequireAttachment

        "image" ->
            RequireImage

        "photo" ->
            RequireImage

        _ ->
            RequireNone


shortcutRequirementToString : ShortcutRequirement -> String
shortcutRequirementToString req =
    case req of
        RequireNone ->
            "none"

        RequireText ->
            "text"

        RequireAttachment ->
            "attachment"

        RequireImage ->
            "image"


shortcutFromDefaultSpec : I18n.DefaultShortcutSpec -> Shortcut
shortcutFromDefaultSpec spec =
    { id = spec.id
    , title = spec.title
    , prompt = spec.prompt
    , requirement = shortcutRequirementFromString spec.requirement
    , capability = spec.capability
    }


shortcutCapabilitySupported : ServerCaps -> Maybe String -> Bool
shortcutCapabilitySupported caps maybeCap =
    case maybeCap of
        Nothing ->
            True

        Just "pyodide" ->
            caps.pyodide

        Just "quickjs" ->
            caps.quickjs

        Just "docs" ->
            caps.docs

        Just "vision" ->
            caps.anyVision

        Just "web_fetch" ->
            caps.webFetch

        _ ->
            True


visibleEmptyStateShortcuts : Model -> List Shortcut
visibleEmptyStateShortcuts model =
    case model.customShortcuts of
        Just customList ->
            customList

        Nothing ->
            let
                defaults =
                    (activeTranslations model).defaultShortcuts
                        |> List.map shortcutFromDefaultSpec
            in
            case model.health of
                HealthOk _ ->
                    let
                        caps =
                            serverCaps model

                        supported =
                            List.filter (\sc -> shortcutCapabilitySupported caps sc.capability) defaults

                        nonWebFetch =
                            List.filter (\sc -> sc.capability /= Just "web_fetch") supported

                        webFetchOnly =
                            List.filter (\sc -> sc.capability == Just "web_fetch") supported
                    in
                    if List.length nonWebFetch >= 4 then
                        List.take 4 nonWebFetch

                    else
                        List.take 4 (nonWebFetch ++ webFetchOnly)

                _ ->
                    List.take 4 defaults


visibleOrCustomShortcutsForMutation : Model -> List Shortcut
visibleOrCustomShortcutsForMutation model =
    case model.customShortcuts of
        Just customList ->
            customList

        Nothing ->
            visibleEmptyStateShortcuts model


moveShortcutById : String -> Int -> List Shortcut -> List Shortcut
moveShortcutById targetId delta list =
    let
        indexed =
            List.indexedMap Tuple.pair list

        currentIdx =
            indexed
                |> List.filter (\( _, s ) -> s.id == targetId)
                |> List.head
                |> Maybe.map Tuple.first
    in
    case currentIdx of
        Just idx ->
            let
                targetIdx =
                    clamp 0 (List.length list - 1) (idx + delta)
            in
            if targetIdx == idx then
                list

            else
                case List.filter (\s -> s.id == targetId) list of
                    item :: _ ->
                        let
                            without =
                                List.filter (\s -> s.id /= targetId) list
                        in
                        List.take targetIdx without ++ (item :: List.drop targetIdx without)

                    [] ->
                        list

        Nothing ->
            list


hasAnyAttachment : Model -> Bool
hasAnyAttachment model =
    not (List.isEmpty model.stagedFiles)
        || not (List.isEmpty model.attachedFiles)
        || not (List.isEmpty model.pendingPhotos)


hasAnyImageAttachment : Model -> Bool
hasAnyImageAttachment model =
    not (List.isEmpty model.pendingPhotos)
        || List.any (\f -> f.category == "image") model.stagedFiles


extractShortcutPlaceholders : String -> List String
extractShortcutPlaceholders prompt =
    let
        go remaining seen acc =
            case String.indexes "{{" remaining of
                [] ->
                    List.reverse acc

                openIdx :: _ ->
                    let
                        afterOpen =
                            String.dropLeft (openIdx + 2) remaining
                    in
                    case String.indexes "}}" afterOpen of
                        [] ->
                            List.reverse acc

                        closeIdx :: _ ->
                            let
                                inner =
                                    String.left closeIdx afterOpen

                                rest =
                                    String.dropLeft (closeIdx + 2) afterOpen

                                cleanName =
                                    String.trim inner

                                isValid =
                                    not (String.isEmpty cleanName)
                                        && String.length cleanName
                                        <= 60
                                        && not (String.contains "{" inner)
                                        && not (String.contains "}" inner)
                                        && not (String.contains "\n" inner)

                                normKey =
                                    String.toLower cleanName
                            in
                            if isValid && not (Set.member normKey seen) then
                                go rest (Set.insert normKey seen) (cleanName :: acc)

                            else
                                go rest seen acc
    in
    go prompt Set.empty []


shortcutInputFields : I18n.Translations -> Shortcut -> List String
shortcutInputFields t sc =
    let
        placeholders =
            extractShortcutPlaceholders sc.prompt
    in
    if not (List.isEmpty placeholders) then
        placeholders

    else if sc.requirement == RequireText then
        [ t.shortcutDefaultInputLabel ]

    else
        []


renderShortcutPrompt : I18n.Translations -> Shortcut -> Dict String String -> String
renderShortcutPrompt t sc inputs =
    let
        placeholders =
            extractShortcutPlaceholders sc.prompt
    in
    if not (List.isEmpty placeholders) then
        let
            lookupValue name =
                let
                    norm =
                        String.toLower (String.trim name)
                in
                Dict.toList inputs
                    |> List.filter (\( k, _ ) -> String.toLower (String.trim k) == norm)
                    |> List.head
                    |> Maybe.map (Tuple.second >> String.trim)
                    |> Maybe.withDefault ""

            replaceAll remaining acc =
                case String.indexes "{{" remaining of
                    [] ->
                        acc ++ remaining

                    openIdx :: _ ->
                        let
                            prefix =
                                String.left openIdx remaining

                            afterOpen =
                                String.dropLeft (openIdx + 2) remaining
                        in
                        case String.indexes "}}" afterOpen of
                            [] ->
                                acc ++ remaining

                            closeIdx :: _ ->
                                let
                                    inner =
                                        String.left closeIdx afterOpen

                                    rest =
                                        String.dropLeft (closeIdx + 2) afterOpen

                                    cleanName =
                                        String.trim inner

                                    isValid =
                                        not (String.isEmpty cleanName)
                                            && String.length cleanName
                                            <= 60
                                            && not (String.contains "{" inner)
                                            && not (String.contains "}" inner)
                                            && not (String.contains "\n" inner)

                                    val =
                                        if isValid then
                                            lookupValue cleanName

                                        else
                                            ""
                                in
                                if not (String.isEmpty val) then
                                    replaceAll rest (acc ++ prefix ++ val)

                                else
                                    replaceAll rest (acc ++ prefix ++ "{{" ++ inner ++ "}}")
        in
        replaceAll sc.prompt ""

    else if sc.requirement == RequireText then
        let
            val =
                Dict.get t.shortcutDefaultInputLabel inputs
                    |> Maybe.withDefault ""
                    |> String.trim

            base =
                String.trim sc.prompt
        in
        if String.isEmpty val then
            sc.prompt

        else if String.endsWith ":" base || String.endsWith "?" base then
            base ++ " " ++ val

        else
            base ++ "\n" ++ val

    else
        sc.prompt


missingShortcutInputs : I18n.Translations -> Shortcut -> Dict String String -> List String
missingShortcutInputs t sc inputs =
    shortcutInputFields t sc
        |> List.filter
            (\field ->
                Dict.get field inputs
                    |> Maybe.withDefault ""
                    |> String.trim
                    |> String.isEmpty
            )


isShortcutAttachmentSatisfied : ShortcutRequirement -> Model -> Bool
isShortcutAttachmentSatisfied req model =
    case req of
        RequireNone ->
            True

        RequireText ->
            True

        RequireAttachment ->
            hasAnyAttachment model

        RequireImage ->
            hasAnyImageAttachment model


isShortcutSatisfied : I18n.Translations -> Shortcut -> Model -> Bool
isShortcutSatisfied t sc model =
    isShortcutAttachmentSatisfied sc.requirement model
        && List.isEmpty (missingShortcutInputs t sc model.armedShortcutInputs)


armedShortcutBlockedReason : Model -> Maybe String
armedShortcutBlockedReason model =
    case model.armedShortcut of
        Nothing ->
            Nothing

        Just sc ->
            let
                t =
                    activeTranslations model

                missingInputs =
                    missingShortcutInputs t sc model.armedShortcutInputs
            in
            if not (List.isEmpty missingInputs) then
                Just (t.shortcutSendBlockedText missingInputs)

            else if not (isShortcutAttachmentSatisfied sc.requirement model) then
                case sc.requirement of
                    RequireAttachment ->
                        Just t.shortcutSendBlockedFile

                    RequireImage ->
                        Just t.shortcutSendBlockedImage

                    _ ->
                        Nothing

            else
                Nothing


updateShortcutModal : (ShortcutModalState -> ShortcutModalState) -> Model -> Model
updateShortcutModal fn model =
    { model | shortcutModal = Maybe.map fn model.shortcutModal }


updateBookmarkModal : (BookmarkModalState -> BookmarkModalState) -> Model -> Model
updateBookmarkModal fn model =
    { model | bookmarkModal = Maybe.map fn model.bookmarkModal }


splitCommaTags : String -> List String
splitCommaTags raw =
    raw
        |> String.split ","
        |> List.map String.trim
        |> List.filter (not << String.isEmpty)


extractUrlsFromText : String -> List String
extractUrlsFromText txt =
    let
        stripTrail ch s =
            if String.endsWith ch s then
                stripTrail ch (String.dropRight 1 s)

            else
                s

        stripLead ch s =
            if String.startsWith ch s then
                stripLead ch (String.dropLeft 1 s)

            else
                s

        clean tok =
            tok
                |> stripLead "("
                |> stripLead "["
                |> stripLead "<"
                |> stripLead "\""
                |> stripLead "'"
                |> stripTrail "."
                |> stripTrail ","
                |> stripTrail ";"
                |> stripTrail ")"
                |> stripTrail "]"
                |> stripTrail ">"
                |> stripTrail "\""
                |> stripTrail "'"
    in
    txt
        |> String.words
        |> List.map clean
        |> List.filter (\w -> String.startsWith "https://" w || String.startsWith "http://" w)


dedupeStrings : List String -> List String
dedupeStrings items =
    List.foldl
        (\item acc ->
            if List.member item acc then
                acc

            else
                acc ++ [ item ]
        )
        []
        items


extractConversationServiceUrls : Conversation -> List String
extractConversationServiceUrls conv =
    let
        toolUrls =
            conv.messages
                |> List.concatMap .toolCalls
                |> List.filter (\tc -> tc.name == "web_browse" || tc.name == "web_fetch")
                |> List.map (\tc -> String.trim (extractUrlArg tc.arguments))
                |> List.filter (\u -> String.startsWith "https://" u || String.startsWith "http://" u)

        msgUrls =
            conv.messages
                |> List.filter (\m -> m.role == UserRole || m.role == AssistantRole)
                |> List.concatMap (\m -> extractUrlsFromText m.content)
    in
    dedupeStrings (toolUrls ++ msgUrls)


canBookmarkConversation : Model -> Conversation -> Bool
canBookmarkConversation model conv =
    not (isBusy model)
        && not (List.isEmpty (extractConversationServiceUrls conv))


encodeBookmarkExtractRequest : Model -> Conversation -> String -> Encode.Value
encodeBookmarkExtractRequest model conv detectedUrl =
    let
        modelName =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "rkllm"

        targetLang =
            if model.settings.promptLanguage == "fi" then
                "Finnish"

            else if model.settings.promptLanguage == "en" then
                "English"

            else
                case activeLang model of
                    I18n.Fi ->
                        "Finnish (or match the chat language)"

                    I18n.En ->
                        "match the chat language"
    in
    Encode.object
        [ ( "model", Encode.string modelName )
        , ( "apiKey", Encode.string (effectiveApiKey model) )
        , ( "languageHint", Encode.string targetLang )
        , ( "detectedUrl", Encode.string detectedUrl )
        , ( "transcript", Encode.string (buildConversationSummaryForShortcut model conv) )
        ]


canCompressConversation : Model -> Conversation -> Bool
canCompressConversation model conv =
    not (isBusy model)
        && List.any (\m -> m.role == UserRole && not (String.isEmpty (String.trim m.content))) conv.messages
        && List.any (\m -> m.role == AssistantRole && m.batchId == Nothing && not (String.isEmpty (String.trim m.content))) conv.messages


inferConversationShortcutRequirement : Model -> Conversation -> ShortcutRequirement
inferConversationShortcutRequirement model conv =
    let
        hasImages =
            List.any (\m -> m.role == UserRole && (not (List.isEmpty m.images) || not (List.isEmpty m.photoRefs))) conv.messages

        usedDocTools =
            List.any
                (\m ->
                    List.any
                        (\tc -> tc.name == "read_document" || tc.name == "search_document")
                        m.toolCalls
                )
                conv.messages
    in
    if hasImages then
        RequireImage

    else if usedDocTools || not (List.isEmpty model.attachedFiles) then
        RequireAttachment

    else
        RequireNone


buildConversationSummaryForShortcut : Model -> Conversation -> String
buildConversationSummaryForShortcut model conv =
    let
        formatMsg m =
            case m.role of
                UserRole ->
                    let
                        imgNote =
                            if not (List.isEmpty m.images) || not (List.isEmpty m.photoRefs) then
                                " [attached " ++ String.fromInt (max (List.length m.images) (List.length m.photoRefs)) ++ " image(s)]"

                            else
                                ""
                    in
                    Just ("USER" ++ imgNote ++ ": " ++ String.left 1200 (String.trim m.content))

                AssistantRole ->
                    if m.batchId /= Nothing then
                        Nothing

                    else
                        let
                            toolsNote =
                                if List.isEmpty m.toolCalls then
                                    ""

                                else
                                    " [tools: " ++ String.join ", " (List.map .name m.toolCalls) ++ "]"

                            body =
                                String.left 1400 (String.trim m.content)
                        in
                        if String.isEmpty body && String.isEmpty toolsNote then
                            Nothing

                        else
                            Just ("ASSISTANT" ++ toolsNote ++ ": " ++ body)

                ToolRole ->
                    Nothing

        fileHeader =
            if List.isEmpty model.attachedFiles then
                ""

            else
                "ATTACHED FILES: "
                    ++ String.join ", " (List.map .name model.attachedFiles)
                    ++ "\n\n"

        serviceUrls =
            extractConversationServiceUrls conv

        serviceHeader =
            if List.isEmpty serviceUrls then
                ""

            else
                "VISITED SERVICE URLS: "
                    ++ String.join ", " (List.take 8 serviceUrls)
                    ++ "\n\n"

        transcript =
            conv.messages
                |> List.filterMap formatMsg
                |> String.join "\n\n"
    in
    String.left 6500 (fileHeader ++ serviceHeader ++ transcript)


encodeShortcutCompressRequest :
    Model
    -> Conversation
    -> ShortcutRequirement
    -> String
    -> String
    -> String
    -> Encode.Value
encodeShortcutCompressRequest model conv detectedReq currentTitle currentPrompt refineInstruction =
    let
        modelName =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "rkllm"

        targetLang =
            if model.settings.promptLanguage == "fi" then
                "Finnish"

            else if model.settings.promptLanguage == "en" then
                "English"

            else
                case activeLang model of
                    I18n.Fi ->
                        "Finnish (or match the chat language)"

                    I18n.En ->
                        "match the chat language"

        summaryText =
            buildConversationSummaryForShortcut model conv

        refineSection =
            if String.isEmpty refineInstruction then
                ""

            else
                "\n\nCURRENT DRAFT SHORTCUT:\nTitle: "
                    ++ currentTitle
                    ++ "\nPrompt: "
                    ++ currentPrompt
                    ++ "\nRequirement: "
                    ++ shortcutRequirementToString detectedReq
                    ++ "\n\nUSER REFINEMENT REQUEST:\n"
                    ++ refineInstruction
    in
    let
        detectedServiceUrl =
            extractConversationServiceUrls conv
                |> List.head
                |> Maybe.withDefault ""
    in
    Encode.object
        [ ( "model", Encode.string modelName )
        , ( "apiKey", Encode.string (effectiveApiKey model) )
        , ( "languageHint", Encode.string targetLang )
        , ( "detectedRequirement", Encode.string (shortcutRequirementToString detectedReq) )
        , ( "detectedServiceUrl", Encode.string detectedServiceUrl )
        , ( "transcript", Encode.string (summaryText ++ refineSection) )
        ]


encodeShortcut : Shortcut -> Encode.Value
encodeShortcut sc =
    Encode.object
        ([ ( "id", Encode.string sc.id )
         , ( "title", Encode.string sc.title )
         , ( "prompt", Encode.string sc.prompt )
         , ( "requirement", Encode.string (shortcutRequirementToString sc.requirement) )
         ]
            ++ (case sc.capability of
                    Just cap ->
                        [ ( "capability", Encode.string cap ) ]

                    Nothing ->
                        []
               )
        )


shortcutDecoder : Decoder Shortcut
shortcutDecoder =
    Decode.map5 Shortcut
        (Decode.field "id" Decode.string)
        (Decode.field "title" Decode.string)
        (Decode.field "prompt" Decode.string)
        (optionalField "requirement" (Decode.map shortcutRequirementFromString Decode.string) RequireNone)
        (optionalField "capability" (Decode.nullable Decode.string) Nothing)


serverBookmarkDecoder : Decoder ServerBookmark
serverBookmarkDecoder =
    Decode.map6 ServerBookmark
        (Decode.field "id" Decode.string)
        (Decode.field "url" Decode.string)
        (Decode.field "title" Decode.string)
        (optionalField "description" Decode.string "")
        (optionalField "tags" (Decode.list Decode.string) [])
        (optionalField "use_count" Decode.int 0)


bookmarkExtractResultDecoder :
    Decoder
        { ok : Bool
        , url : String
        , title : String
        , description : String
        , tags : List String
        , error : Maybe String
        }
bookmarkExtractResultDecoder =
    Decode.map6
        (\ok url title description tags error ->
            { ok = ok
            , url = url
            , title = title
            , description = description
            , tags = tags
            , error = error
            }
        )
        (optionalField "ok" Decode.bool False)
        (optionalField "url" Decode.string "")
        (optionalField "title" Decode.string "")
        (optionalField "description" Decode.string "")
        (optionalField "tags" (Decode.list Decode.string) [])
        (optionalField "error" (Decode.nullable Decode.string) Nothing)


shortcutCompressResultDecoder :
    Decoder
        { ok : Bool
        , title : String
        , prompt : String
        , requirement : Maybe ShortcutRequirement
        , bookmarkUrl : String
        , bookmarkTitle : String
        , bookmarkDescription : String
        , bookmarkTags : List String
        , error : Maybe String
        }
shortcutCompressResultDecoder =
    Decode.succeed
        (\ok title prompt req bmUrl bmTitle bmDesc bmTags error ->
            { ok = ok
            , title = title
            , prompt = prompt
            , requirement = req
            , bookmarkUrl = bmUrl
            , bookmarkTitle = bmTitle
            , bookmarkDescription = bmDesc
            , bookmarkTags = bmTags
            , error = error
            }
        )
        |> andMap (optionalField "ok" Decode.bool False)
        |> andMap (optionalField "title" Decode.string "")
        |> andMap (optionalField "prompt" Decode.string "")
        |> andMap
            (optionalField "requirement"
                (Decode.nullable (Decode.map shortcutRequirementFromString Decode.string))
                Nothing
            )
        |> andMap (optionalField "bookmarkUrl" Decode.string "")
        |> andMap (optionalField "bookmarkTitle" Decode.string "")
        |> andMap (optionalField "bookmarkDescription" Decode.string "")
        |> andMap (optionalField "bookmarkTags" (Decode.list Decode.string) [])
        |> andMap (optionalField "error" (Decode.nullable Decode.string) Nothing)


viewArmedShortcutBar : Model -> Html Msg
viewArmedShortcutBar model =
    case model.armedShortcut of
        Nothing ->
            text ""

        Just sc ->
            let
                t =
                    activeTranslations model

                inputFields =
                    shortcutInputFields t sc

                missingInputs =
                    missingShortcutInputs t sc model.armedShortcutInputs

                attachSatisfied =
                    isShortcutAttachmentSatisfied sc.requirement model

                satisfied =
                    attachSatisfied && List.isEmpty missingInputs

                attachBtn =
                    if attachSatisfied then
                        text ""

                    else
                        case sc.requirement of
                            RequireImage ->
                                button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn btn-sm btn-primary"
                                    , Events.onClick PickPhotos
                                    ]
                                    [ Icons.camera 13
                                    , span [] [ text t.shortcutAttachImageBtn ]
                                    ]

                            RequireAttachment ->
                                button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn btn-sm btn-primary"
                                    , Events.onClick PickFiles
                                    ]
                                    [ Icons.paperclip 13
                                    , span [] [ text t.shortcutAttachFileBtn ]
                                    ]

                            _ ->
                                text ""

                ( iconEl, msgText ) =
                    if satisfied then
                        ( Icons.check 14, t.shortcutArmedReadyHint sc.title )

                    else if not (List.isEmpty missingInputs) then
                        ( Icons.pencil 14, t.shortcutArmedTextHint sc.title )

                    else
                        case sc.requirement of
                            RequireImage ->
                                ( Icons.camera 14, t.shortcutArmedImageHint sc.title )

                            RequireAttachment ->
                                ( Icons.paperclip 14, t.shortcutArmedFileHint sc.title )

                            _ ->
                                ( Icons.check 14, t.shortcutArmedReadyHint sc.title )

                onEnterSubmit =
                    Events.preventDefaultOn "keydown"
                        (Decode.field "key" Decode.string
                            |> Decode.andThen
                                (\k ->
                                    if k == "Enter" then
                                        Decode.succeed ( SubmitArmedShortcut, True )

                                    else
                                        Decode.fail "not enter"
                                )
                        )

                inputsRow =
                    if List.isEmpty inputFields then
                        text ""

                    else
                        let
                            asrAvailable =
                                (serverCaps model).asr

                            isAudioBusy =
                                model.audioState /= AudioIdle
                        in
                        div [ Attr.class "armed-shortcut-inputs" ]
                            (List.indexedMap
                                (\idx fieldName ->
                                    let
                                        fieldId =
                                            "shortcut-input-" ++ String.fromInt idx

                                        curVal =
                                            Dict.get fieldName model.armedShortcutInputs
                                                |> Maybe.withDefault ""

                                        isTarget =
                                            model.voiceTargetShortcutField == Just fieldName

                                        isRecThis =
                                            isTarget && (model.audioState == AudioRecording False || model.audioState == AudioRecording True)

                                        isTransThis =
                                            isTarget && model.audioState == AudioTranscribing

                                        micTitle =
                                            if isRecThis then
                                                t.voiceRecordingTitle

                                            else if isTransThis then
                                                t.voiceTranscribingTitle

                                            else
                                                t.shortcutVoiceInputAria fieldName

                                        micBtn =
                                            if not asrAvailable then
                                                text ""

                                            else
                                                button
                                                    [ Attr.type_ "button"
                                                    , Attr.classList
                                                        [ ( "armed-shortcut-mic-btn", True )
                                                        , ( "composer-mic-btn", True )
                                                        , ( "recording", isRecThis )
                                                        , ( "transcribing", isTransThis )
                                                        ]
                                                    , Attr.title micTitle
                                                    , Attr.attribute "aria-label" micTitle
                                                    , Attr.disabled ((isAudioBusy && not isRecThis) || model.preparingChatFiles)
                                                    , Events.onClick (ToggleShortcutVoiceInput fieldName)
                                                    ]
                                                    [ if isRecThis then
                                                        Icons.stopSquare 12

                                                      else
                                                        Icons.mic 14
                                                    ]
                                    in
                                    div [ Attr.class "armed-shortcut-input-field" ]
                                        [ label [ Attr.for fieldId ] [ text fieldName ]
                                        , div [ Attr.class "armed-shortcut-input-wrap" ]
                                            [ input
                                                [ Attr.id fieldId
                                                , Attr.type_ "text"
                                                , Attr.placeholder (t.shortcutInputPlaceholder fieldName)
                                                , Attr.value curVal
                                                , Events.onInput (UpdateArmedShortcutInput fieldName)
                                                , onEnterSubmit
                                                ]
                                                []
                                            , micBtn
                                            ]
                                        ]
                                )
                                inputFields
                                ++ [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm btn-primary"
                                        , Attr.disabled (not satisfied || model.preparingChatFiles || model.batchForm.uploading)
                                        , Events.onClick SubmitArmedShortcut
                                        ]
                                        [ Icons.arrowUp 13
                                        , span [] [ text t.shortcutRunBtn ]
                                        ]
                                   ]
                            )
            in
            div [ Attr.classList [ ( "armed-shortcut-bar", True ), ( "is-ready", satisfied ) ] ]
                [ div [ Attr.class "armed-shortcut-top" ]
                    [ span [ Attr.class "armed-shortcut-text" ]
                        [ iconEl
                        , span [] [ text msgText ]
                        ]
                    , div [ Attr.class "armed-shortcut-actions" ]
                        [ attachBtn
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn-icon btn-icon-xs"
                            , Attr.title t.shortcutDismissArmedAria
                            , Attr.attribute "aria-label" t.shortcutDismissArmedAria
                            , Events.onClick ClearArmedShortcut
                            ]
                            [ Icons.close 13 ]
                        ]
                    ]
                , inputsRow
                ]


viewShortcutModal : Model -> Html Msg
viewShortcutModal model =
    case model.shortcutModal of
        Nothing ->
            text ""

        Just modal ->
            let
                t =
                    activeTranslations model

                heading =
                    case modal.mode of
                        ShortcutCreateMode ->
                            t.shortcutCreateTitle

                        ShortcutEditMode _ ->
                            t.shortcutEditTitle

                        ShortcutCompressMode ->
                            t.shortcutCompressTitle

                canSave =
                    not modal.compressing
                        && not (String.isEmpty (String.trim modal.title))
                        && not (String.isEmpty (String.trim modal.prompt))

                reqBtn req labelText =
                    button
                        [ Attr.type_ "button"
                        , Attr.classList [ ( "theme-seg-btn", True ), ( "active", modal.requirement == req ) ]
                        , Attr.disabled modal.compressing
                        , Events.onClick (UpdateShortcutModalReq req)
                        ]
                        [ text labelText ]
            in
            div [ Attr.class "shortcut-modal-backdrop", Events.onClick CloseShortcutModal ]
                [ div
                    [ Attr.class "shortcut-modal"
                    , Attr.attribute "role" "dialog"
                    , Attr.attribute "aria-modal" "true"
                    , Attr.attribute "aria-labelledby" "shortcut-modal-title"
                    , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                    ]
                    [ div [ Attr.class "shortcut-modal-header" ]
                        [ h2 [ Attr.id "shortcut-modal-title" ] [ text heading ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn-icon btn-icon-sm"
                            , Attr.attribute "data-shortcut-modal-close" "true"
                            , Attr.title t.shortcutCancelBtn
                            , Attr.attribute "aria-label" t.shortcutCancelBtn
                            , Events.onClick CloseShortcutModal
                            ]
                            [ Icons.close 16 ]
                        ]
                    , if modal.compressing then
                        div [ Attr.class "shortcut-compress-banner" ]
                            [ Icons.sparkles 14
                            , span [] [ text t.shortcutCompressingNotice ]
                            ]

                      else
                        text ""
                    , case modal.compressError of
                        Just err ->
                            div [ Attr.class "shortcut-compress-error" ]
                                [ Icons.alertCircle 14
                                , span [] [ text err ]
                                ]

                        Nothing ->
                            text ""
                    , div [ Attr.class "shortcut-modal-body" ]
                        [ div [ Attr.class "field" ]
                            [ label [ Attr.for "shortcut-title-input" ] [ text t.shortcutTitleField ]
                            , input
                                [ Attr.id "shortcut-title-input"
                                , Attr.type_ "text"
                                , Attr.placeholder t.shortcutTitlePlaceholder
                                , Attr.value modal.title
                                , Attr.disabled modal.compressing
                                , Events.onInput UpdateShortcutModalTitle
                                ]
                                []
                            ]
                        , div [ Attr.class "field" ]
                            [ label [ Attr.for "shortcut-prompt-input" ] [ text t.shortcutPromptField ]
                            , textarea
                                [ Attr.id "shortcut-prompt-input"
                                , Attr.rows 5
                                , Attr.placeholder t.shortcutPromptPlaceholder
                                , Attr.value modal.prompt
                                , Attr.disabled modal.compressing
                                , Events.onInput UpdateShortcutModalPrompt
                                ]
                                []
                            , div [ Attr.class "shortcut-modal-hint" ] [ text t.shortcutPlaceholdersHint ]
                            , let
                                detected =
                                    extractShortcutPlaceholders modal.prompt
                              in
                              if List.isEmpty detected then
                                text ""

                              else
                                div [ Attr.class "shortcut-detected-inputs" ]
                                    [ Icons.pencil 12
                                    , span [] [ text (t.shortcutDetectedInputs detected) ]
                                    ]
                            ]
                        , div [ Attr.class "field" ]
                            [ label [] [ text t.shortcutRequirementField ]
                            , div [ Attr.class "theme-seg" ]
                                [ reqBtn RequireNone t.shortcutReqNone
                                , reqBtn RequireText t.shortcutReqText
                                , reqBtn RequireAttachment t.shortcutReqAttachment
                                , reqBtn RequireImage t.shortcutReqImage
                                ]
                            ]
                        , div [ Attr.class "shortcut-bookmark-box" ]
                            [ label [ Attr.class "shortcut-bookmark-toggle" ]
                                [ input
                                    [ Attr.type_ "checkbox"
                                    , Attr.checked modal.bookmarkEnabled
                                    , Attr.disabled modal.compressing
                                    , Events.onClick ToggleShortcutModalBookmark
                                    ]
                                    []
                                , Icons.bookmark 13
                                , span [] [ text t.shortcutAlsoBookmarkLabel ]
                                ]
                            , div [ Attr.class "shortcut-modal-hint" ] [ text t.shortcutAlsoBookmarkHint ]
                            , if modal.bookmarkEnabled then
                                div [ Attr.class "field" ]
                                    [ label [ Attr.for "shortcut-bm-url" ] [ text t.bookmarkUrlField ]
                                    , input
                                        [ Attr.id "shortcut-bm-url"
                                        , Attr.type_ "url"
                                        , Attr.placeholder t.bookmarkUrlPlaceholder
                                        , Attr.value modal.bookmarkUrl
                                        , Attr.disabled modal.compressing
                                        , Events.onInput UpdateShortcutModalBookmarkUrl
                                        ]
                                        []
                                    , label [ Attr.for "shortcut-bm-title" ] [ text t.bookmarkTitleField ]
                                    , input
                                        [ Attr.id "shortcut-bm-title"
                                        , Attr.type_ "text"
                                        , Attr.placeholder t.bookmarkTitlePlaceholder
                                        , Attr.value modal.bookmarkTitle
                                        , Attr.disabled modal.compressing
                                        , Events.onInput UpdateShortcutModalBookmarkTitle
                                        ]
                                        []
                                    , label [ Attr.for "shortcut-bm-desc" ] [ text t.bookmarkDescField ]
                                    , input
                                        [ Attr.id "shortcut-bm-desc"
                                        , Attr.type_ "text"
                                        , Attr.placeholder t.bookmarkDescPlaceholder
                                        , Attr.value modal.bookmarkDescription
                                        , Attr.disabled modal.compressing
                                        , Events.onInput UpdateShortcutModalBookmarkDesc
                                        ]
                                        []
                                    , label [ Attr.for "shortcut-bm-tags" ] [ text t.bookmarkTagsField ]
                                    , input
                                        [ Attr.id "shortcut-bm-tags"
                                        , Attr.type_ "text"
                                        , Attr.placeholder t.bookmarkTagsPlaceholder
                                        , Attr.value modal.bookmarkTagsText
                                        , Attr.disabled modal.compressing
                                        , Events.onInput UpdateShortcutModalBookmarkTags
                                        ]
                                        []
                                    ]

                              else
                                text ""
                            ]
                        , if modal.mode == ShortcutCompressMode then
                            div [ Attr.class "shortcut-refine-row" ]
                                [ input
                                    [ Attr.id "shortcut-refine-input"
                                    , Attr.type_ "text"
                                    , Attr.placeholder t.shortcutRefinePlaceholder
                                    , Attr.value modal.refineInstruction
                                    , Attr.disabled modal.compressing
                                    , Events.onInput UpdateShortcutRefineText
                                    ]
                                    []
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn btn-sm"
                                    , Attr.disabled modal.compressing
                                    , Events.onClick RefineCompressShortcut
                                    ]
                                    [ Icons.sparkles 13
                                    , span [] [ text t.shortcutRefineBtn ]
                                    ]
                                ]

                          else
                            text ""
                        ]
                    , div [ Attr.class "shortcut-modal-footer" ]
                        [ button
                            [ Attr.type_ "button"
                            , Attr.class "btn"
                            , Events.onClick CloseShortcutModal
                            ]
                            [ text t.shortcutCancelBtn ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn btn-primary"
                            , Attr.disabled (not canSave)
                            , Events.onClick SaveShortcutModal
                            ]
                            [ text t.shortcutSaveBtn ]
                        ]
                    ]
                ]


viewBookmarkModal : Model -> Html Msg
viewBookmarkModal model =
    case model.bookmarkModal of
        Nothing ->
            text ""

        Just modal ->
            let
                t =
                    activeTranslations model

                heading =
                    case modal.mode of
                        BookmarkCreateMode ->
                            t.bookmarkCreateTitle

                        BookmarkEditMode _ ->
                            t.bookmarkEditTitle

                        BookmarkExtractMode ->
                            t.bookmarkExtractTitle

                busy =
                    modal.extracting || modal.saving

                canSave =
                    not busy && not (String.isEmpty (String.trim modal.url))
            in
            div [ Attr.class "shortcut-modal-backdrop", Events.onClick CloseBookmarkModal ]
                [ div
                    [ Attr.class "shortcut-modal"
                    , Attr.attribute "role" "dialog"
                    , Attr.attribute "aria-modal" "true"
                    , Attr.attribute "aria-labelledby" "bookmark-modal-title"
                    , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                    ]
                    [ div [ Attr.class "shortcut-modal-header" ]
                        [ h2 [ Attr.id "bookmark-modal-title" ] [ text heading ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn-icon btn-icon-sm"
                            , Attr.attribute "data-bookmark-modal-close" "true"
                            , Attr.title t.shortcutCancelBtn
                            , Attr.attribute "aria-label" t.shortcutCancelBtn
                            , Events.onClick CloseBookmarkModal
                            ]
                            [ Icons.close 16 ]
                        ]
                    , if modal.extracting then
                        div [ Attr.class "shortcut-compress-banner" ]
                            [ Icons.sparkles 14
                            , span [] [ text t.bookmarkExtractingNotice ]
                            ]

                      else
                        text ""
                    , case modal.error of
                        Just err ->
                            div [ Attr.class "shortcut-compress-error" ]
                                [ Icons.alertCircle 14
                                , span [] [ text err ]
                                ]

                        Nothing ->
                            text ""
                    , div [ Attr.class "shortcut-modal-body" ]
                        [ div [ Attr.class "field" ]
                            [ label [ Attr.for "bookmark-url-input" ] [ text t.bookmarkUrlField ]
                            , input
                                [ Attr.id "bookmark-url-input"
                                , Attr.type_ "url"
                                , Attr.placeholder t.bookmarkUrlPlaceholder
                                , Attr.value modal.url
                                , Attr.disabled busy
                                , Events.onInput UpdateBookmarkModalUrl
                                ]
                                []
                            ]
                        , div [ Attr.class "field" ]
                            [ label [ Attr.for "bookmark-title-input" ] [ text t.bookmarkTitleField ]
                            , input
                                [ Attr.id "bookmark-title-input"
                                , Attr.type_ "text"
                                , Attr.placeholder t.bookmarkTitlePlaceholder
                                , Attr.value modal.title
                                , Attr.disabled busy
                                , Events.onInput UpdateBookmarkModalTitle
                                ]
                                []
                            ]
                        , div [ Attr.class "field" ]
                            [ label [ Attr.for "bookmark-desc-input" ] [ text t.bookmarkDescField ]
                            , textarea
                                [ Attr.id "bookmark-desc-input"
                                , Attr.rows 3
                                , Attr.placeholder t.bookmarkDescPlaceholder
                                , Attr.value modal.description
                                , Attr.disabled busy
                                , Events.onInput UpdateBookmarkModalDesc
                                ]
                                []
                            ]
                        , div [ Attr.class "field" ]
                            [ label [ Attr.for "bookmark-tags-input" ] [ text t.bookmarkTagsField ]
                            , input
                                [ Attr.id "bookmark-tags-input"
                                , Attr.type_ "text"
                                , Attr.placeholder t.bookmarkTagsPlaceholder
                                , Attr.value modal.tagsText
                                , Attr.disabled busy
                                , Events.onInput UpdateBookmarkModalTags
                                ]
                                []
                            ]
                        ]
                    , div [ Attr.class "shortcut-modal-footer" ]
                        [ button
                            [ Attr.type_ "button"
                            , Attr.class "btn"
                            , Events.onClick CloseBookmarkModal
                            ]
                            [ text t.shortcutCancelBtn ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn btn-primary"
                            , Attr.disabled (not canSave)
                            , Events.onClick SaveBookmarkModal
                            ]
                            [ text t.bookmarkSaveBtn ]
                        ]
                    ]
                ]


viewModelPickerSheet : Model -> Html Msg
viewModelPickerSheet model =
    if not model.modelPickerOpen then
        text ""

    else
        case model.health of
            HealthOk h ->
                let
                    t =
                        activeTranslations model

                    entries =
                        interactiveModelEntries h

                    busy =
                        isBusy model
                in
                div [ Attr.class "sheet-backdrop", Events.onClick CloseModelPicker ]
                    [ div
                        [ Attr.class "sheet-panel"
                        , Attr.attribute "role" "dialog"
                        , Attr.attribute "aria-modal" "true"
                        , Attr.attribute "aria-labelledby" "model-picker-title"
                        , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                        ]
                        [ div [ Attr.class "sheet-grabber", Attr.attribute "aria-hidden" "true" ] []
                        , div [ Attr.class "sheet-header" ]
                            [ h2 [ Attr.id "model-picker-title" ] [ text t.modelsSheetHeading ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.class "btn-icon btn-icon-sm"
                                , Attr.attribute "data-sheet-close" "true"
                                , Attr.title t.closeMenu
                                , Attr.attribute "aria-label" t.closeMenu
                                , Events.onClick CloseModelPicker
                                ]
                                [ Icons.close 16 ]
                            ]
                        , div [ Attr.class "sheet-body" ]
                            (List.map
                                (\entry ->
                                    let
                                        isActive =
                                            entry.id == h.model

                                        isSwitchingTarget =
                                            model.switchingModel == Just entry.id || h.switchingTo == Just entry.id
                                    in
                                    button
                                        [ Attr.type_ "button"
                                        , Attr.classList [ ( "sheet-model-row", True ), ( "active", isActive ) ]
                                        , Attr.disabled (busy && not isActive)
                                        , Events.onClick (SelectModel entry.id)
                                        ]
                                        [ div [ Attr.class "sheet-model-main" ]
                                            [ span [ Attr.class "sheet-model-id" ] [ text entry.id ]
                                            , div [ Attr.class "sheet-model-badges" ]
                                                [ if isSwitchingTarget then
                                                    span [ Attr.class "sheet-badge is-accent" ] [ text (String.trim t.optionLoadingSuffix) ]

                                                  else if isActive then
                                                    span [ Attr.class "sheet-badge is-accent" ] [ text t.modelActiveBadge ]

                                                  else
                                                    text ""
                                                , if not entry.interactive then
                                                    span [ Attr.class "sheet-badge" ] [ text (String.trim t.optionBatchOnlySuffix) ]

                                                  else
                                                    text ""
                                                , if entry.vision then
                                                    span [ Attr.class "sheet-badge" ] [ text t.modelVisionBadge ]

                                                  else
                                                    text ""
                                                , if entry.audio then
                                                    span [ Attr.class "sheet-badge" ] [ text t.modelAudioBadge ]

                                                  else
                                                    text ""
                                                ]
                                            ]
                                        , if isActive then
                                            span [ Attr.class "sheet-model-check", Attr.attribute "aria-hidden" "true" ] [ Icons.check 16 ]

                                          else
                                            text ""
                                        ]
                                )
                                entries
                            )
                        , div [ Attr.class "sheet-footer" ]
                            [ text (t.ctxSummary h.maxContextLen h.chatTemplate h.checkpoint) ]
                        ]
                    ]

            _ ->
                text ""


viewMessageActionSheet : Model -> Html Msg
viewMessageActionSheet model =
    case model.openMsgMenuId of
        Nothing ->
            text ""

        Just targetId ->
            let
                t =
                    activeTranslations model

                conv =
                    activeConversation model

                indexedMatch =
                    conv.messages
                        |> List.indexedMap Tuple.pair
                        |> List.filter (\( _, m ) -> m.id == targetId && m.role == AssistantRole)
                        |> List.head
            in
            case indexedMatch of
                Nothing ->
                    text ""

                Just ( idx, message ) ->
                    let
                        meta =
                            conversationMessageMeta model conv

                        hasBodyContent =
                            not (String.isEmpty (String.trim message.content))

                        canSaveAsShortcut =
                            meta.canSaveShortcut && Just message.id == meta.lastCompletedAssistantId

                        canBookmarkService =
                            meta.canBookmarkService && Just message.id == meta.lastCompletedAssistantId

                        prevWritablePhotos =
                            meta.prevWritablePhotosAt idx

                        ttsEnabled =
                            (serverCaps model).tts

                        isRadioLoading =
                            model.radioLoadingMessageId == Just message.id
                    in
                    div [ Attr.class "sheet-backdrop", Events.onClick CloseMsgMenu ]
                        [ div
                            [ Attr.class "sheet-panel"
                            , Attr.attribute "role" "dialog"
                            , Attr.attribute "aria-modal" "true"
                            , Attr.attribute "aria-labelledby" "msg-actions-title"
                            , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                            ]
                            [ div [ Attr.class "sheet-grabber", Attr.attribute "aria-hidden" "true" ] []
                            , div [ Attr.class "sheet-header" ]
                                [ h2 [ Attr.id "msg-actions-title" ] [ text t.messageActionsHeading ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn-icon btn-icon-sm"
                                    , Attr.attribute "data-sheet-close" "true"
                                    , Attr.title t.closeMenu
                                    , Attr.attribute "aria-label" t.closeMenu
                                    , Events.onClick CloseMsgMenu
                                    ]
                                    [ Icons.close 16 ]
                                ]
                            , div [ Attr.class "sheet-body" ]
                                ((if hasBodyContent then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "sheet-action-btn"
                                        , Events.onClick (DownloadRawOutput ("reply-" ++ String.fromInt message.id ++ ".md") "text/markdown;charset=utf-8" message.content)
                                        ]
                                        [ Icons.download 16
                                        , span [] [ text t.downloadMarkdown ]
                                        ]
                                    ]
                                        ++ (if ttsEnabled then
                                                [ button
                                                    [ Attr.type_ "button"
                                                    , Attr.class "sheet-action-btn"
                                                    , Attr.disabled isRadioLoading
                                                    , Events.onClick (RenderRadioMessage message.id message.content)
                                                    ]
                                                    [ Icons.radio 16
                                                    , span [] [ text t.retroRadioBtn ]
                                                    ]
                                                ]

                                            else
                                                []
                                           )

                                  else
                                    []
                                 )
                                    ++ [ button
                                            [ Attr.type_ "button"
                                            , Attr.class "sheet-action-btn"
                                            , Attr.disabled (not meta.canInteract)
                                            , Events.onClick (ForkAtMessage message.id)
                                            ]
                                            [ Icons.gitBranch 16
                                            , span [] [ text t.fork ]
                                            ]
                                       ]
                                    ++ (if canSaveAsShortcut && hasBodyContent then
                                            [ button
                                                [ Attr.type_ "button"
                                                , Attr.class "sheet-action-btn"
                                                , Events.onClick StartCompressShortcut
                                                ]
                                                [ Icons.sparkles 16
                                                , span [] [ text t.saveAsShortcutBtn ]
                                                ]
                                            ]

                                        else
                                            []
                                       )
                                    ++ (if canBookmarkService && hasBodyContent then
                                            [ button
                                                [ Attr.type_ "button"
                                                , Attr.class "sheet-action-btn"
                                                , Events.onClick StartBookmarkService
                                                ]
                                                [ Icons.bookmark 16
                                                , span [] [ text t.bookmarkServiceBtn ]
                                                ]
                                            ]

                                        else
                                            []
                                       )
                                    ++ List.map
                                        (\pr ->
                                            button
                                                [ Attr.type_ "button"
                                                , Attr.class "sheet-action-btn"
                                                , Events.onClick (DownloadChatPhotoMetadata pr.storageKey message.content)
                                                ]
                                                [ Icons.download 16
                                                , span []
                                                    [ text
                                                        (if List.length prevWritablePhotos > 1 then
                                                            t.downloadWithMetadataBtn ++ " (" ++ pr.name ++ ")"

                                                         else
                                                            t.downloadWithMetadataBtn
                                                        )
                                                    ]
                                                ]
                                        )
                                        prevWritablePhotos
                                )
                            ]
                        ]


viewLightbox : Model -> Html Msg
viewLightbox model =
    case model.lightboxImage of
        Nothing ->
            text ""

        Just imgInfo ->
            if not (isSafeDataImageUrl imgInfo.src) then
                text ""

            else
                let
                    t =
                        activeTranslations model
                in
                div
                    [ Attr.class "lightbox-backdrop"
                    , Attr.attribute "role" "dialog"
                    , Attr.attribute "aria-modal" "true"
                    , Attr.attribute "aria-label" imgInfo.alt
                    , Events.onClick CloseLightbox
                    ]
                    [ div
                        [ Attr.class "lightbox-toolbar"
                        , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                        ]
                        [ span [ Attr.class "lightbox-caption" ] [ text imgInfo.alt ]
                        , div [ Attr.class "lightbox-actions" ]
                            [ a
                                [ Attr.class "btn btn-sm"
                                , Attr.href imgInfo.src
                                , Attr.download imgInfo.downloadName
                                ]
                                [ Icons.download 14
                                , span [] [ text t.downloadImage ]
                                ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.class "btn-icon btn-icon-sm"
                                , Attr.attribute "data-lightbox-close" "true"
                                , Attr.title t.closeImageAria
                                , Attr.attribute "aria-label" t.closeImageAria
                                , Events.onClick CloseLightbox
                                ]
                                [ Icons.close 18 ]
                            ]
                        ]
                    , div [ Attr.class "lightbox-img-wrap" ]
                        [ img
                            [ Attr.class "lightbox-img"
                            , Attr.src imgInfo.src
                            , Attr.alt imgInfo.alt
                            , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                            ]
                            []
                        ]
                    ]


viewComposerToolsSheet : Model -> Html Msg
viewComposerToolsSheet model =
    if not model.composerToolsOpen then
        text ""

    else
        let
            t =
                activeTranslations model

            caps =
                serverCaps model

            thinkLabel =
                let
                    trimmedBudget =
                        String.trim model.settings.thinkingBudget
                in
                if model.settings.enableThinking && (String.toInt trimmedBudget |> Maybe.withDefault 0) > 0 then
                    t.thinking ++ " (" ++ trimmedBudget ++ ")"

                else
                    t.thinking

            viewToggleRow labelStr tipStr active iconHtml msg =
                button
                    [ Attr.type_ "button"
                    , Attr.classList [ ( "sheet-toggle-row", True ), ( "active", active ) ]
                    , Attr.title tipStr
                    , Attr.attribute "role" "switch"
                    , Attr.attribute "aria-checked"
                        (if active then
                            "true"

                         else
                            "false"
                        )
                    , Events.onClick msg
                    ]
                    [ span [ Attr.class "sheet-toggle-label" ]
                        [ iconHtml
                        , span [] [ text labelStr ]
                        ]
                    , span [ Attr.classList [ ( "sheet-switch-pill", True ), ( "is-on", active ) ] ]
                        [ text
                            (if active then
                                t.toggleOn

                             else
                                t.toggleOff
                            )
                        ]
                    ]
        in
        div [ Attr.class "sheet-backdrop", Events.onClick CloseComposerTools ]
            [ div
                [ Attr.class "sheet-panel"
                , Attr.attribute "role" "dialog"
                , Attr.attribute "aria-modal" "true"
                , Attr.attribute "aria-labelledby" "composer-tools-title"
                , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                ]
                [ div [ Attr.class "sheet-grabber", Attr.attribute "aria-hidden" "true" ] []
                , div [ Attr.class "sheet-header" ]
                    [ h2 [ Attr.id "composer-tools-title" ] [ text t.composerToolsHeading ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-sm"
                        , Attr.attribute "data-sheet-close" "true"
                        , Attr.title t.closeMenu
                        , Attr.attribute "aria-label" t.closeMenu
                        , Events.onClick CloseComposerTools
                        ]
                        [ Icons.close 16 ]
                    ]
                , div [ Attr.class "sheet-body" ]
                    ([ button
                        [ Attr.type_ "button"
                        , Attr.class "sheet-action-btn"
                        , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                        , Events.onClick PickFiles
                        ]
                        [ Icons.paperclip 16
                        , span [] [ text t.composerAttachFilesBtn ]
                        ]
                     ]
                        ++ (if caps.anyVision || isBatchesEnabled model then
                                [ button
                                    [ Attr.type_ "button"
                                    , Attr.class "sheet-action-btn"
                                    , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                                    , Events.onClick PickPhotos
                                    ]
                                    [ Icons.camera 16
                                    , span [] [ text t.composerAttachPhotosBtn ]
                                    ]
                                ]

                            else
                                []
                           )
                        ++ [ div [ Attr.class "sheet-divider" ] []
                           , div [ Attr.class "sheet-section-label" ] [ text t.composerToolsSection ]
                           , viewToggleRow thinkLabel t.thinkingTooltip model.settings.enableThinking (Icons.sparkles 16) ToggleThinking
                           ]
                        ++ (if caps.webFetch || caps.webSearch then
                                [ viewToggleRow t.web t.webTooltip model.settings.enableWebFetch (Icons.globe 16) ToggleWebFetch ]

                            else
                                []
                           )
                        ++ (if caps.pyodide then
                                [ viewToggleRow t.pythonLabel t.pythonTooltip model.settings.enablePySandbox (Icons.terminal 16) TogglePySandbox ]

                            else
                                []
                           )
                    )
                ]
            ]


viewChatActionSheet : Model -> Html Msg
viewChatActionSheet model =
    case model.openChatMenuId of
        Nothing ->
            text ""

        Just cid ->
            case conversationById cid model of
                Nothing ->
                    text ""

                Just conv ->
                    let
                        t =
                            activeTranslations model

                        title =
                            conversationTitle t conv

                        deleteDisabled =
                            not (canSwitchChat model) || conv.pendingJob /= Nothing
                    in
                    div [ Attr.class "sheet-backdrop", Events.onClick CloseChatMenu ]
                        [ div
                            [ Attr.class "sheet-panel"
                            , Attr.attribute "role" "dialog"
                            , Attr.attribute "aria-modal" "true"
                            , Attr.attribute "aria-labelledby" "chat-actions-title"
                            , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                            ]
                            [ div [ Attr.class "sheet-grabber", Attr.attribute "aria-hidden" "true" ] []
                            , div [ Attr.class "sheet-header" ]
                                [ h2 [ Attr.id "chat-actions-title" ] [ text title ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn-icon btn-icon-sm"
                                    , Attr.attribute "data-sheet-close" "true"
                                    , Attr.title t.closeMenu
                                    , Attr.attribute "aria-label" t.closeMenu
                                    , Events.onClick CloseChatMenu
                                    ]
                                    [ Icons.close 16 ]
                                ]
                            , div [ Attr.class "sheet-body" ]
                                [ button
                                    [ Attr.type_ "button"
                                    , Attr.class "sheet-action-btn"
                                    , Events.onClick (TogglePinChat conv.id)
                                    ]
                                    [ Icons.pin 16
                                    , span []
                                        [ text
                                            (if conv.pinned then
                                                t.unpinChatBtn

                                             else
                                                t.pinChatBtn
                                            )
                                        ]
                                    ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "sheet-action-btn"
                                    , Events.onClick (StartRenameChat conv.id)
                                    ]
                                    [ Icons.pencil 16
                                    , span [] [ text t.renameChatBtn ]
                                    ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "sheet-action-btn is-danger"
                                    , Attr.disabled deleteDisabled
                                    , Events.onClick (DeleteChat conv.id)
                                    ]
                                    [ Icons.trash 16
                                    , span [] [ text t.delete ]
                                    ]
                                ]
                            ]
                        ]


viewRenameChatModal : Model -> Html Msg
viewRenameChatModal model =
    case model.renamingChat of
        Nothing ->
            text ""

        Just rc ->
            let
                t =
                    activeTranslations model
            in
            div [ Attr.class "sheet-backdrop", Events.onClick CloseRenameChat ]
                [ div
                    [ Attr.class "sheet-panel"
                    , Attr.attribute "role" "dialog"
                    , Attr.attribute "aria-modal" "true"
                    , Attr.attribute "aria-labelledby" "rename-chat-title"
                    , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
                    ]
                    [ div [ Attr.class "sheet-grabber", Attr.attribute "aria-hidden" "true" ] []
                    , div [ Attr.class "sheet-header" ]
                        [ h2 [ Attr.id "rename-chat-title" ] [ text t.renameChatHeading ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn-icon btn-icon-sm"
                            , Attr.attribute "data-sheet-close" "true"
                            , Attr.title t.shortcutCancelBtn
                            , Attr.attribute "aria-label" t.shortcutCancelBtn
                            , Events.onClick CloseRenameChat
                            ]
                            [ Icons.close 16 ]
                        ]
                    , div [ Attr.class "sheet-rename-body" ]
                        [ input
                            [ Attr.id "rename-chat-input"
                            , Attr.type_ "text"
                            , Attr.class "sheet-rename-input"
                            , Attr.placeholder t.renameChatPlaceholder
                            , Attr.attribute "aria-label" t.renameChatPlaceholder
                            , Attr.value rc.title
                            , Attr.autofocus True
                            , Events.onInput UpdateRenameChatTitle
                            , onPlainEnter SubmitRenameChat
                            ]
                            []
                        ]
                    , div [ Attr.class "sheet-rename-footer" ]
                        [ button
                            [ Attr.type_ "button"
                            , Attr.class "btn"
                            , Events.onClick CloseRenameChat
                            ]
                            [ text t.shortcutCancelBtn ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn btn-primary"
                            , Events.onClick SubmitRenameChat
                            ]
                            [ text t.bookmarkSaveBtn ]
                        ]
                    ]
                ]


viewToast : Model -> Html Msg
viewToast model =
    case model.toast of
        Nothing ->
            text ""

        Just item ->
            div
                [ Attr.class "toast-wrap"
                , Attr.attribute "role" "status"
                , Attr.attribute "aria-live" "polite"
                ]
                [ div [ Attr.class "toast-pill" ] [ text item.text ] ]

