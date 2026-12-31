module I18n.Types exposing (SkippedFileReason(..), Translations)


type SkippedFileReason
    = SkippedLegacyExt String
    | SkippedTooLargeMb Int
    | SkippedParseError String
    | SkippedReadError
    | SkippedRaw String


type alias Translations =
    { -- Common / Accessibility
      skipToMain : String
    , dismiss : String
    , dismissError : String
    , dismissNotice : String
    , dismissUndo : String
    , closeMenu : String
    , menuAndSettings : String
    , menuSections : String
    , openMenuAndSettings : String
    , chatsToolsSettings : String
    , newChat : String
    , chats : String
    , settings : String
    , delete : String
    , deleteChat : String
    , deleteNamed : String -> String
    , undo : String
    , deletedChatNotice : String -> String
    , forkedChatNotice : String
    , forkChatName : String -> String
    , refresh : String
    , refreshServerStatus : String

    -- Capability chips & drawer actions
    , thinking : String
    , thinkingTooltip : String
    , web : String
    , webTooltip : String
    , webTooltipBrowser : String
    , webTooltipSearch : String
    , webTooltipSearchBrowser : String
    , privateModeShort : String
    , privateModeTitle : String
    , privateModeOffShort : String
    , privateModeBookmarksShort : String
    , privateModeNoWebShort : String
    , privateModeOffHint : String
    , privateModeBookmarksHint : String
    , privateModeNoWebHint : String
    , privateModeCycleHint : String
    , pythonLabel : String
    , pythonTooltip : String
    , docsChip : String
    , visionChip : String
    , exportMarkdownTitle : String
    , exportMarkdownAria : String
    , exportJsonTitle : String
    , exportJsonAria : String
    , clearKvTitle : String
    , clearKvAria : String
    , connectingToRkllm : String
    , ctxSummary : Int -> String -> Bool -> String

    -- Health & status
    , healthDisconnected : String
    , healthOffline : String
    , connecting : String
    , serverUnreachableOffline : String
    , switchingModelDot : String -> Bool -> String
    , busyDot : String -> Bool -> String
    , readyDot : String -> Bool -> String
    , backgroundGenInProgress : String

    -- Topbar & tabs
    , openChatsAria : String
    , generationInProgressTitle : String
    , inProgressSr : String
    , closeTabTitle : String
    , closeTabAria : String -> String
    , batchesNavLabel : Int -> String
    , batchesNavTooltip : String
    , estimatedContextTooltip : Int -> Int -> Int -> String

    -- Queue pill & queue panel
    , queuePillTokens : Int -> String
    , queuePillPrefill : String -> String
    , queuePillVision : String
    , queuePillLoading : String
    , queuePillBusy : String -> String
    , queuePillBusyShort : String
    , queuePillDepth : Int -> String -> String
    , queuePillEmpty : String
    , showQueueTooltip : String
    , queuePanelAria : String
    , queuePanelTitle : Int -> String
    , refreshQueue : String
    , closeQueuePanel : String
    , queueIdle : String
    , queueEmpty : String
    , queueWaitingItem : String -> String -> String -> String
    , queueSrcAsync : String
    , queueSrcClient : String
    , formatPhase : String -> String
    , formatQueueKind : String -> String

    -- Settings tab
    , activeChatModel : String
    , activeModel : String
    , selectChatModelAria : String
    , switchChatModelTitle : String
    , optionLoadingSuffix : String
    , optionBatchOnlySuffix : String
    , hiddenBatchOnlyHint : Int -> String
    , allowAllTools : String
    , allowAllToolsTooltip : String
    , autoTrimContext : String
    , autoTrimContextTooltip : String
    , systemPrompt : String
    , temperature : String
    , maxTokens : String
    , autoPlaceholder : String
    , settingsBasic : String
    , settingsAdvanced : String
    , settingHelpAria : String -> String
    , helpModel : String
    , helpSystemPrompt : String
    , helpLanguage : String
    , helpTheme : String
    , helpAllowAllTools : String
    , webSearchServicesLabel : String
    , helpWebSearchServices : String
    , webSearchServicesReset : String
    , webSearchServiceMoveUp : String
    , webSearchServiceMoveDown : String
    , webSearchServicesAllDisabled : String
    , webSearchServiceKindBrowser : String
    , webSearchServiceKindApi : String
    , webSearchServiceKindHttp : String
    , helpAutoTrimContext : String
    , helpTemperature : String
    , helpMaxTokens : String
    , thinkingBudget : String
    , helpThinkingBudget : String
    , thinkingBudgetAuto : String
    , helpApiKey : String
    , themeLabel : String
    , themeAuto : String
    , themeLight : String
    , themeDark : String
    , languageLabel : String
    , languageAuto : String
    , languageEn : String
    , languageFi : String
    , apiKey : String
    , apiKeyPlaceholder : String
    , rememberApiKey : String
    , helpRememberApiKey : String
    , approvalHostLabel : String
    , approvalIdnWarning : String

    -- Context banner & approval card
    , contextBannerText : Int -> String -> String -> Bool -> String
    , trimOldest : String
    , chatMessagesAria : String
    , webFetchApprovalAria : String
    , approveWebFetch : String
    , approveWebBrowse : String
    , approveWebSearch : String
    , deny : String
    , allow : String

    -- Empty state & shortcuts
    , emptySubtitle : String
    , ctxChip : Int -> String
    , shortcutsHeading : String
    , shortcutNewBtn : String
    , shortcutEditModeBtn : String
    , shortcutDoneEditingBtn : String
    , shortcutBrowseCatalogBtn : String
    , shortcutCatalogHeading : String
    , shortcutCatalogSearchPlaceholder : String
    , shortcutCatalogEmpty : String
    , shortcutCatalogNoMatches : String
    , shortcutCatalogPinAria : String -> String
    , shortcutCatalogUnpinAria : String -> String
    , shortcutUnpinAria : String -> String
    , shortcutPinnedNotice : String -> String
    , shortcutUnpinnedNotice : String
    , shortcutDeletedNotice : String -> String
    , shortcutSaveFailed : String
    , shortcutDeleteFailed : String
    , shortcutTagsField : String
    , shortcutTagsPlaceholder : String
    , shortcutPinOnSaveLabel : String
    , shortcutReqNone : String
    , shortcutReqText : String
    , shortcutReqAttachment : String
    , shortcutReqImage : String
    , shortcutInputsCount : Int -> String
    , shortcutDefaultInputLabel : String
    , shortcutBadgeFile : String
    , shortcutBadgeImage : String
    , shortcutNeedsVisionHint : String
    , shortcutArmedTextHint : String -> String
    , shortcutArmedFileHint : String -> String
    , shortcutArmedImageHint : String -> String
    , shortcutArmedReadyHint : String -> String
    , shortcutAttachFileBtn : String
    , shortcutAttachImageBtn : String
    , shortcutRunBtn : String
    , shortcutDismissArmedAria : String
    , shortcutSendBlockedText : List String -> String
    , shortcutSendBlockedFile : String
    , shortcutSendBlockedImage : String
    , shortcutMoveEarlier : String
    , shortcutMoveLater : String
    , shortcutEditTitle : String
    , shortcutCreateTitle : String
    , shortcutCompressTitle : String
    , shortcutTitleField : String
    , shortcutTitlePlaceholder : String
    , shortcutPromptField : String
    , shortcutPromptPlaceholder : String
    , shortcutPlaceholdersHint : String
    , shortcutDetectedInputs : List String -> String
    , shortcutInputPlaceholder : String -> String
    , shortcutVoiceInputAria : String -> String
    , shortcutRequirementField : String
    , shortcutSaveBtn : String
    , shortcutCancelBtn : String
    , shortcutDeleteAria : String -> String
    , shortcutEditAria : String -> String
    , saveAsShortcutBtn : String
    , saveAsShortcutTitle : String
    , shortcutCompressingNotice : String
    , shortcutRefinePlaceholder : String
    , shortcutRefineBtn : String
    , shortcutCompressFailed : String
    , shortcutSavedNotice : String -> String
    , shortcutEmptyListHint : String
    , shortcutBrowseEmptyBtn : String

    -- Message view
    , attachedPhotoAlt : String
    , chartOutputAlt : String
    , toolFallbackName : String
    , toolOkBadge : String
    , toolErrorBadge : String
    , toolCallBadge : String
    , jobOfflineBanner : String
    , jobSubmittingBanner : String
    , jobQueuedBanner : Maybe Int -> Int -> String
    , jobSwitchingModelBanner : String
    , jobVisionBanner : String
    , jobPrefillBanner : String
    , thinkingNow : String
    , reasoningLabel : String
    , statsCached : Int -> String
    , statsTokens : Int -> String -> Int -> String -> String
    , statsTps : String -> String
    , statsPrefill : String -> String
    , statsQueue : String -> String
    , codeBlockFallback : String
    , copied : String
    , copyCode : String

    -- Composer & attachments & voice
    , removeFile : String
    , removePhoto : String
    , removeNamed : String -> String
    , attachFileTitle : String
    , attachFileAria : String
    , attachPhotoTitle : String
    , attachPhotoAria : String
    , voiceIdleTitle : String
    , voiceIdleAria : String
    , voiceRecordingTitle : String
    , voiceRecordingAria : String
    , voiceTranscribingTitle : String
    , voiceTranscribingAria : String
    , messageInputAria : String
    , queueNextPlaceholder : String
    , messagePlaceholder : String
    , promptLangAutoShort : String
    , promptLangLabel : String
    , promptLangTooltip : String
    , contextHintSuffix : String -> String -> Int -> String
    , stopTitle : String
    , stopAria : String
    , sendTitle : String
    , sendAria : String
    , queueNextTitle : String
    , queueNextAria : String
    , defaultPhotoPrompt : String

    -- Queued prompts bar
    , queuedPromptsAria : String
    , queuedNextBadge : String
    , queuedPhotoCount : Int -> String
    , editQueuedInputAria : String
    , saveEditTitle : String
    , saveQueuedAria : String
    , cancelEdit : String
    , moveUpTitle : String
    , moveUpAria : String
    , moveDownTitle : String
    , moveDownAria : String
    , forceSendTitle : String
    , forceSendAria : String
    , editQueuedLabel : String
    , removeQueuedLabel : String

    -- Update notices & errors
    , loadingModelOnNpu : String -> String
    , switchedToModel : String -> String
    , failedSwitchModel : String
    , cancelled : String
    , cancellingJob : String
    , toolStopped : String
    , generationStopped : String
    , stoppingToSendQueued : String
    , maxToolRoundsReached : Int -> String
    , stoppedRepeatedToolErrors : Int -> String
    , runningToolName : String -> String
    , waitingWebFetchApproval : String
    , waitingWebBrowseApproval : String
    , waitingWebSearchApproval : String
    , fetchingUrl : String -> String
    , browsingUrl : String -> String
    , searchingWeb : String -> String
    , runningPythonSandbox : String
    , creatingPdf : String
    , readingAttachedDoc : String
    , searchingAttachedDoc : String
    , runningGenericTool : String -> String
    , attachedLocalFiles : Int -> String
    , skippedAttachments : List String -> String
    , formatSkippedFile : String -> SkippedFileReason -> String
    , visionUnavailableError : String
    , attachedPhotosNotice : Int -> String
    , nothingOlderToTrim : String
    , trimmedOlderMessages : Int -> String
    , contextPackedCompacted : Int -> String
    , contextPackedTrimmed : Int -> String
    , contextPackedBoth : Int -> Int -> String
    , clearingKvCache : String
    , kvCacheCleared : String
    , failedClearKvCache : String
    , downloadedTranscript : String -> String
    , backgroundChatFallback : String
    , toolCallReadyIn : String -> String
    , replyReadyIn : String -> String
    , backgroundJobFailed : String
    , backgroundJobExpired : String
    , queuedNextPromptNotice : String
    , voiceTranscribingStart : String
    , voiceRecordingNotice : String
    , voiceTranscribingAudio : String
    , voiceNoSpeech : String
    , voiceTranscribedNotice : String
    , voiceFailedDefault : String

    -- Structured JS port errors
    , errNetwork : String
    , errStreamUnavailable : String
    , errJobFailed : String
    , errMissingJobId : String
    , errJobSubmitNetwork : String
    , errMicRequiresHttps : String
    , errMicPermissionDenied : String
    , errBatchListFailed : Int -> String
    , errBatchUploadFailed : Int -> String -> String
    , errBatchStartFailed : String -> String
    , errBatchFailedDefault : String

    -- Batches workspace
    , batchFallbackTitle : String
    , batchStartedNotice : String
    , batchStartedShortNotice : String
    , batchDeletedNotice : String
    , batchExportedNotice : String -> String
    , batchDownloadingExport : String -> String
    , batchNeedUrlError : String
    , batchNeedFileError : String
    , batchPresetLabel : String -> String
    , batchPresetOption : String -> String
    , batchStatusLabel : String -> String
    , batchReduceStatusLabel : String -> String
    , batchTagBatchOnly : String
    , batchTagVision : String
    , batchTagAudio : String
    , batchNewTitle : String
    , batchNewSubtitle : String
    , batchPresetField : String
    , batchModelField : String
    , batchDefaultServerModel : String
    , batchAsrParakeetReady : String
    , batchAsrGenericReady : String -> String
    , batchAsrNotConfigured : String
    , batchTitleField : String
    , batchTitlePlaceholder : String
    , batchLanguageField : String
    , batchLanguageCustomOption : String
    , batchLanguageCustomPlaceholder : String
    , batchTtlField : String
    , batchTtl24h : String
    , batchTtl3d : String
    , batchTtl7d : String
    , batchTtl14d : String
    , batchSchemaField : String
    , batchPromptField : String
    , batchPromptPlaceholder : String
    , batchReduceField : String
    , batchReducePlaceholder : String
    , batchUrlsField : String
    , batchFilesField : String
    , batchChooseFiles : String
    , batchClearFiles : Int -> String
    , batchNoFilesSelected : String
    , batchMoreFiles : Int -> String
    , batchDeleteInputsLabel : String
    , batchUploadingBtn : Int -> Int -> String
    , batchUploadStartBtn : String
    , batchQueueTitle : String
    , batchNvmeCache : String -> String -> String
    , batchLoadingList : String
    , batchEmptyList : String
    , batchFailedCountSuffix : Int -> String
    , batchCloseDetails : String
    , batchProgressSummary : { completed : Int, running : Int, queued : Int, failed : Int } -> String
    , batchPause : String
    , batchResume : String
    , batchCancel : String
    , batchRetryFailed : String
    , batchExportPrefix : String
    , batchReduceHeading : String
    , batchReduceFailedHeading : String
    , batchReduceStatusLine : String -> String
    , batchesTab : String
    , modeChat : String
    , modeBatch : String
    , modeChatDisabledReason : String
    , batchMoreOptions : String
    , batchFewerOptions : String
    , batchComposerPlaceholder : String
    , batchStartBtnTitle : String
    , batchUrlHint : Int -> String
    , parallelChatQueueWarning : Int -> String
    , batchRunUrlsBtn : String
    , batchImagesZipBtn : String
    , batchImagesZipTitle : String
    , downloadWithMetadataBtn : String
    , downloadWithMetadataTitle : String
    , metadataUnsupportedHint : String -> String
    , metadataDeletedInputHint : String
    , metadataExiftoolHint : String
    , batchDeleteInputsHint : String
    , batchExpiredMissing : String
    , batchLoadingCard : String
    , batchItemsHeading : Int -> String
    , batchSubmittedSummary : String -> Int -> String
    , copyMarkdown : String
    , copyRaw : String
    , downloadMarkdown : String
    , stoppedBadge : String
    , retry : String
    , retryTitle : String
    , retryAssistantTitle : String
    , retryToolTitle : String
    , fork : String
    , forkTitle : String
    , bookmarkServiceBtn : String
    , bookmarkServiceTitle : String
    , bookmarksSectionTitle : String
    , bookmarksSectionHint : String
    , bookmarksAddBtn : String
    , bookmarksSearchPlaceholder : String
    , bookmarksEmpty : String
    , bookmarkCreateTitle : String
    , bookmarkEditTitle : String
    , bookmarkExtractTitle : String
    , bookmarkExtractingNotice : String
    , bookmarkExtractFailed : String
    , bookmarkUrlField : String
    , bookmarkUrlPlaceholder : String
    , bookmarkTitleField : String
    , bookmarkTitlePlaceholder : String
    , bookmarkDescField : String
    , bookmarkDescPlaceholder : String
    , bookmarkTagsField : String
    , bookmarkTagsPlaceholder : String
    , bookmarkSaveBtn : String
    , bookmarkSavedNotice : String -> String
    , bookmarkDeletedNotice : String -> String
    , bookmarkSaveFailed : String
    , shortcutAlsoBookmarkLabel : String
    , shortcutAlsoBookmarkHint : String
    , downloadRaw : String
    , downloadImage : String
    , downloadOriginal : String
    , downloadCode : String
    , voicePttIdleTitle : String
    , voicePttIdleAria : String
    , voicePttRecordingNotice : String
    , speakBtn : String
    , stopSpeakingBtn : String
    , speakingNotice : String
    , autoReadbackLabel : String
    , helpAutoReadback : String
    , retroRadioBtn : String
    , retroRadioRendering : String
    , retroRadioDownload : String
    , batchAudioZipBtn : String
    , downloadAudioBtn : String

    -- Transcript Markdown export labels
    , exportMdTitlePrefix : String
    , exportMdUntitled : String
    , exportMdExported : String
    , exportMdConversationId : String
    , exportMdServer : String
    , exportMdTemplate : String
    , exportMdCapabilities : String
    , exportMdNone : String
    , exportMdSettings : String
    , exportMdDefault : String
    , exportMdAuto : String
    , exportMdConfirm : String
    , exportMdErrorBanner : String
    , exportMdSystemPrompt : String
    , exportMdAttachedFiles : String
    , exportMdBytes : String
    , exportMdMessages : String
    , exportMdUser : String
    , exportMdAssistant : String
    , exportMdTool : String
    , exportMdPhotosAttached : String
    , exportMdChartsRendered : String
    , exportMdReasoning : String
    , exportMdToolCall : String
    , exportMdStats : String
    , exportMdPrompt : String
    , exportMdCached : String
    , exportMdGen : String
    , exportMdPrefill : String
    , exportMdQueue : String
    , exportMdClientLog : String
    , scrollToBottomLabel : String
    , editMessage : String
    , editMessageTitle : String
    , saveAndSendBtn : String
    , copyMessageTitle : String
    , moreActionsTitle : String
    , messageActionsHeading : String
    , zoomImageAria : String
    , closeImageAria : String
    , chooseModelTitle : String
    , modelsSheetHeading : String
    , modelVisionBadge : String
    , modelAudioBadge : String
    , modelActiveBadge : String
    , composerToolsTitle : String
    , composerToolsHeading : String
    , composerAttachFilesBtn : String
    , composerAttachPhotosBtn : String
    , composerToolsSection : String
    , toggleOn : String
    , toggleOff : String
    , searchChatsPlaceholder : String
    , clearSearchAria : String
    , noMatchingChats : String
    , chatGroupPinned : String
    , chatGroupToday : String
    , chatGroupYesterday : String
    , chatGroupLast7Days : String
    , chatGroupOlder : String
    , chatActionsTitle : String
    , pinChatBtn : String
    , unpinChatBtn : String
    , renameChatBtn : String
    , renameChatHeading : String
    , renameChatPlaceholder : String
    , chatPinnedToast : String
    , chatUnpinnedToast : String
    , chatRenamedToast : String
    , copiedToast : String
    , thinkingForLabel : Int -> String
    , thoughtForLabel : Int -> String
    }
