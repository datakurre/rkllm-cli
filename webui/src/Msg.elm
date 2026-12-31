module Msg exposing (Msg(..))

import Http
import Json.Decode as Decode
import Json.Encode as Encode
import Types exposing (..)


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
    | OpenEditSharedShortcutModal ServerShortcut
    | PinCatalogShortcut ServerShortcut
    | UnpinShortcut String
    | MoveShortcut String Int
    | DeleteSharedShortcut ServerShortcut
    | RefreshSharedShortcuts
    | GotSharedShortcuts (Result Http.Error (List ServerShortcut))
    | GotSavedShortcut Bool (Result Http.Error ServerShortcut)
    | GotDeletedShortcut String String (Result Http.Error ())
    | GotShortcutUseRecorded (Result Http.Error ())
    | UpdateShortcutCatalogQuery String
    | ToggleShortcutCatalog
    | UpdateShortcutModalTitle String
    | UpdateShortcutModalPrompt String
    | UpdateShortcutModalReq ShortcutRequirement
    | UpdateShortcutModalTags String
    | ToggleShortcutModalPin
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
    | TogglePrivateMode
    | SetPrivateMode String
    | TogglePySandbox
    | ToggleAutoTrimContext
    | ToggleAllowAllTools
    | ToggleSearchService String
    | MoveSearchService String Int
    | ResetSearchServices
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
    | DownloadTranscript String String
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
