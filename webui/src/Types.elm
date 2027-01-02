module Types exposing (..)

import Dict exposing (Dict)
import I18n
import I18n.Types exposing (SkippedFileReason(..))
import Set exposing (Set)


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


type alias ServerShortcut =
    { id : String
    , title : String
    , prompt : String
    , requirement : ShortcutRequirement
    , capability : Maybe String
    , tags : List String
    , useCount : Int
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
    , tagsText : String
    , pinToSpringboard : Bool
    , editingShared : Bool
    , saving : Bool
    , error : Maybe String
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


type alias SearchServiceInfo =
    { id : String
    , label : String
    , kind : String
    , enabled : Bool
    }


type alias SearchServicePref =
    { id : String
    , enabled : Bool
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
    , enablePySandbox : Bool
    , confirmWebFetch : Bool
    , autoTrimContext : Bool
    , theme : String
    , language : String
    , promptLanguage : String
    , autoReadback : Bool
    , webSearchServices : List SearchServicePref
    , privateMode : String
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
    , model : Maybe String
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
    , webSearchServices : List SearchServiceInfo
    , webSearchRegion : String
    , bookmarks : Bool
    , bookmarksCount : Int
    , shortcuts : Bool
    , shortcutsCount : Int
    , pyodide : Bool
    , pyodideCacheMode : String
    , serverPyodide : Bool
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
    , voikko : Bool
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
    , pinnedShortcuts : List Shortcut
    , sharedShortcuts : List ServerShortcut
    , sharedShortcutsLoading : Bool
    , shortcutCatalogQuery : String
    , shortcutCatalogOpen : Bool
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
    , thinkingBudget = ""
    , apiKey = ""
    , rememberApiKey = False
    , enableWebFetch = True
    , enablePySandbox = True
    , confirmWebFetch = False
    , autoTrimContext = True
    , theme = "auto"
    , language = "auto"
    , promptLanguage = "auto"
    , autoReadback = False
    , webSearchServices = []
    , privateMode = "off"
    }

type alias ServerCaps =
    { webFetch : Bool
    , webFetchBackend : String
    , webFetchBrowser : Bool
    , webSearch : Bool
    , webSearchBackend : String
    , webSearchServices : List SearchServiceInfo
    , pyodide : Bool
    , pyodideCacheMode : String
    , serverPyodide : Bool
    , docs : Bool
    , vision : Bool
    , anyVision : Bool
    , asr : Bool
    , tts : Bool
    , radio : Bool
    , voikko : Bool
    }

type alias MessageAudioMeta =
    { ttsEnabled : Bool
    , isSpeaking : Bool
    , isRadioLoading : Bool
    , radioClip : Maybe RadioAudioClip
    }

type alias JobToolResult =
    { callId : String
    , name : String
    , ok : Bool
    , output : String
    , renderedWith : String
    , elapsedMs : Int
    , images : List String
    , generatedFiles : List GeneratedFile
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

type StreamEvent
    = ReasoningChunk String
    | ContentChunk String
    | ToolCallChunk ToolCall
    | StreamDone MessageStats String
    | StreamAborted Int
    | StreamError String String

type alias ToolResultPayload =
    { callId : String
    , ok : Bool
    , output : String
    , images : List String
    , generatedFiles : List GeneratedFile
    , renderedWith : String
    , elapsedMs : Int
    }

type alias PreparedChatFiles =
    { draft : String
    , files : List AttachedFile
    , photos : List AttachedPhoto
    , skipped : List ( String, SkippedFileReason )
    }
