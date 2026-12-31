module I18n.En exposing (translations)

import I18n.Types exposing (SkippedFileReason(..), Translations)


plural : Int -> String -> String -> String
plural n one many =
    if n == 1 then
        String.fromInt n ++ " " ++ one

    else
        String.fromInt n ++ " " ++ many


translations : Translations
translations =
    { skipToMain = "Skip to main content"
    , dismiss = "Dismiss"
    , dismissError = "Dismiss error"
    , dismissNotice = "Dismiss notice"
    , dismissUndo = "Dismiss undo"
    , closeMenu = "Close menu"
    , menuAndSettings = "Menu and settings"
    , menuSections = "Menu sections"
    , openMenuAndSettings = "Open menu and settings"
    , chatsToolsSettings = "Chats, tools & settings"
    , newChat = "New chat"
    , chats = "Chats"
    , settings = "Settings"
    , delete = "Delete"
    , deleteChat = "Delete chat"
    , deleteNamed = \name -> "Delete " ++ name
    , undo = "Undo"
    , deletedChatNotice = \title -> "Deleted \"" ++ title ++ "\""
    , forkedChatNotice = "Forked chat into a new conversation"
    , forkChatName = \title -> title ++ " (fork)"
    , refresh = "Refresh"
    , refreshServerStatus = "Refresh server status"
    , thinking = "Think"
    , thinkingTooltip = "Send enable_thinking in requests (disable to skip reasoning tokens and save context)"
    , web = "Web"
    , webTooltip = "Enable SSRF-safe web_fetch tool (HTTP only)"
    , webTooltipBrowser = "Enable SSRF-safe web_fetch and interactive web_browse tools"
    , webTooltipSearch = "Enable SSRF-safe web_search and web_fetch tools"
    , webTooltipSearchBrowser = "Enable SSRF-safe web_search, web_fetch, and interactive web_browse tools"
    , privateModeShort = "Private"
    , privateModeTitle = "Privacy mode"
    , privateModeOffShort = "Off"
    , privateModeBookmarksShort = "Bookmarks"
    , privateModeNoWebShort = "No web"
    , privateModeOffHint = "Normal: web search and fetch follow the Web setting"
    , privateModeBookmarksHint = "Bookmarks only: disables web_search; web requests allowed only to saved bookmarks"
    , privateModeNoWebHint = "No web: disables all web search, fetch, and browse actions completely"
    , privateModeCycleHint = "Click to cycle: Off → Bookmarks → No web"
    , pythonLabel = "Code"
    , pythonTooltip = "Enable isolated Pyodide Python WASM sandbox"
    , docsChip = "Docs"
    , visionChip = "Vision"
    , exportMarkdownTitle = "Export transcript as Markdown"
    , exportMarkdownAria = "Export Markdown"
    , exportJsonTitle = "Export transcript + logs as JSON (API key redacted)"
    , exportJsonAria = "Export JSON"
    , clearKvTitle = "Clear NPU KV cache"
    , clearKvAria = "Clear NPU KV cache"
    , connectingToRkllm = "Connecting to RKLLM…"
    , ctxSummary =
        \maxCtx tmpl ckpt ->
            "Ctx "
                ++ String.fromInt maxCtx
                ++ " · "
                ++ tmpl
                ++ (if ckpt then
                        " · ckpt"

                    else
                        ""
                   )
    , healthDisconnected = "Disconnected"
    , healthOffline = "Offline"
    , connecting = "Connecting…"
    , serverUnreachableOffline = "Server unreachable (Offline mode) — click to retry"
    , switchingModelDot =
        \modelName offline ->
            modelName
                ++ " · Switching model (+10s reload)"
                ++ (if offline then
                        " · Internet offline"

                    else
                        ""
                   )
    , busyDot =
        \modelName offline ->
            modelName
                ++ " · Busy"
                ++ (if offline then
                        " · Internet offline"

                    else
                        ""
                   )
                ++ " (click to refresh)"
    , readyDot =
        \modelName offline ->
            modelName
                ++ " · Ready"
                ++ (if offline then
                        " · Internet offline"

                    else
                        ""
                   )
                ++ " (click to refresh)"
    , backgroundGenInProgress = "Background generation in progress"
    , openChatsAria = "Open chats"
    , generationInProgressTitle = "Generation or tool call in progress"
    , inProgressSr = " (in progress)"
    , closeTabTitle = "Close tab (keeps chat in sidebar)"
    , closeTabAria = \title -> "Close tab " ++ title
    , batchesNavLabel =
        \count ->
            if count > 0 then
                "Batches · " ++ String.fromInt count

            else
                "Batches"
    , batchesNavTooltip = "Offline server-side batch jobs"
    , estimatedContextTooltip =
        \used maxCtx pct ->
            "Estimated context usage: "
                ++ String.fromInt used
                ++ " / "
                ++ String.fromInt maxCtx
                ++ " tokens ("
                ++ String.fromInt pct
                ++ "%)"
    , queuePillTokens = \n -> String.fromInt n ++ " tok"
    , queuePillPrefill = \dur -> "Prefill " ++ dur
    , queuePillVision = "Vision"
    , queuePillLoading = "Loading…"
    , queuePillBusy = \dur -> "Busy " ++ dur
    , queuePillBusyShort = "Busy"
    , queuePillDepth = \depth activeShort -> "Q:" ++ String.fromInt depth ++ " · " ++ activeShort
    , queuePillEmpty = "Queue: 0"
    , showQueueTooltip = "Show live NPU queue details"
    , queuePanelAria = "NPU queue details"
    , queuePanelTitle = \waiting -> "NPU Queue (" ++ String.fromInt waiting ++ " waiting)"
    , refreshQueue = "Refresh queue"
    , closeQueuePanel = "Close queue panel"
    , queueIdle = "NPU is currently idle."
    , queueEmpty = "No requests waiting in queue."
    , queueWaitingItem = \kind modelName dur -> kind ++ " · " ++ modelName ++ " · waiting " ++ dur
    , queueSrcAsync = "async"
    , queueSrcClient = "client"
    , formatPhase =
        \phase ->
            case phase of
                "prefill" ->
                    "Prefill"

                "generate" ->
                    "Generating"

                "vision" ->
                    "Vision"

                "switching_model" ->
                    "Loading model"

                "model_switch" ->
                    "Model switch"

                "prompt_cache_save" ->
                    "Cache save"

                "kv_cache_clear" ->
                    "KV clear"

                _ ->
                    phase
    , formatQueueKind =
        \kind ->
            case kind of
                "chat" ->
                    "chat"

                "completions" ->
                    "completions"

                "batch" ->
                    "batch"

                _ ->
                    kind
    , activeChatModel = "Active Chat Model"
    , activeModel = "Active Model"
    , selectChatModelAria = "Select active interactive chat model"
    , switchChatModelTitle = "Switch active RKLLM model for interactive chat"
    , optionLoadingSuffix = " (loading…)"
    , optionBatchOnlySuffix = " (batch-only)"
    , hiddenBatchOnlyHint = \n -> plural n "batch-only model" "batch-only models" ++ " hidden in Chat — selectable in Batches."
    , allowAllTools = "Allow all tool calls"
    , allowAllToolsTooltip = "Run enabled tool calls automatically without confirmation (turn off to inspect web searches, URLs, and actions first)"
    , autoTrimContext = "Auto-trim near context limit"
    , autoTrimContextTooltip = "Automatically drop oldest turns from outgoing requests when approaching the model context limit"
    , systemPrompt = "System Prompt"
    , temperature = "Temperature"
    , maxTokens = "Max Tokens"
    , autoPlaceholder = "Auto"
    , settingsBasic = "Basic"
    , settingsAdvanced = "Advanced"
    , settingHelpAria = \lbl -> "More info: " ++ lbl
    , helpModel = "Chooses which local AI model runs on the NPU for chat. Switching unloads the current model and loads the selected one into memory. Larger models can give stronger answers, while smaller models respond faster."
    , helpSystemPrompt = "Persistent instructions sent at the start of every request to guide the assistant's role, tone, formatting, or rules. Changes apply to new messages you send."
    , helpLanguage = "Sets the language of menus, buttons, and labels in this app (Auto follows your browser). To steer the language of replies, use the Auto / FI / EN selector next to the message box."
    , helpTheme = "Switches the interface between light and dark color schemes, or Auto to follow your device setting. Visual only — does not affect model responses."
    , helpAllowAllTools = "When enabled (default), enabled tools such as web search and fetch run automatically. Turn off to ask for confirmation before running web searches or fetching/interacting with pages."
    , webSearchServicesLabel = "Search services"
    , helpWebSearchServices = "Enable, disable, or reorder the search backends tried when web_search runs. The server tries enabled services from top to bottom and skips blocked ones."
    , webSearchServicesReset = "Reset"
    , webSearchServiceMoveUp = "Move up"
    , webSearchServiceMoveDown = "Move down"
    , webSearchServicesAllDisabled = "All live search services are disabled; only saved bookmarks will be searched."
    , webSearchServiceKindBrowser = "Browser"
    , webSearchServiceKindApi = "API"
    , webSearchServiceKindHttp = "HTTP"
    , helpAutoTrimContext = "When a long conversation approaches the model's context limit, older tool outputs, thinking traces, and earliest turns are automatically compacted or omitted from outgoing requests so chat keeps working. Your full history remains visible locally."
    , helpTemperature = "Controls randomness of word choices (0 to 2). Lower values (e.g. 0.0–0.3) make answers more focused and repeatable; higher values (e.g. 0.8–1.2) increase variety and creativity. Leave empty for the model's default."
    , helpMaxTokens = "Caps the maximum number of tokens generated in a single reply, including thinking tokens. Lower values keep replies shorter and faster; higher values allow longer answers within the context limit. Leave empty for Auto."
    , thinkingBudget = "Think budget"
    , helpThinkingBudget = "Caps reasoning tokens per turn when Thinking is enabled. When reached, the model stops reasoning and immediately writes its answer or tool call. Select Unlimited to remove the cap."
    , thinkingBudgetAuto = "Unlimited"
    , helpApiKey = "Shared Bearer token required by this server to authorize chat, model switching, tools, voice, and batch requests. Stored locally in this browser."
    , themeLabel = "Theme"
    , themeAuto = "Auto"
    , themeLight = "Light"
    , themeDark = "Dark"
    , languageLabel = "Language"
    , languageAuto = "Auto"
    , languageEn = "English"
    , languageFi = "Suomi"
    , apiKey = "API Key"
    , apiKeyPlaceholder = "Bearer token"
    , rememberApiKey = "Remember API key across sessions"
    , helpRememberApiKey = "By default the API key is kept only for this browser tab session. Enable this to persist it in browser storage across restarts."
    , approvalHostLabel = "Host:"
    , approvalIdnWarning = "Internationalized domain (IDN / punycode) — verify host carefully"
    , contextBannerText =
        \pct usedStr maxStr autoTrim ->
            "Context "
                ++ String.fromInt pct
                ++ "% full ("
                ++ usedStr
                ++ " / "
                ++ maxStr
                ++ " tok)"
                ++ (if autoTrim then
                        " · auto-trim active"

                    else
                        ""
                   )
    , trimOldest = "Trim oldest"
    , chatMessagesAria = "Chat messages"
    , webFetchApprovalAria = "Web tool approval"
    , approveWebFetch = "Approve web_fetch?"
    , approveWebBrowse = "Approve web_browse?"
    , approveWebSearch = "Approve web_search?"
    , deny = "Deny"
    , allow = "Allow"
    , emptySubtitle = "On-device chat · open menu for tools & settings"
    , ctxChip = \maxCtx -> String.fromInt maxCtx ++ " ctx"
    , shortcutsHeading = "Shortcuts"
    , shortcutNewBtn = "New"
    , shortcutEditModeBtn = "Edit"
    , shortcutDoneEditingBtn = "Done"
    , shortcutBrowseCatalogBtn = "Catalog"
    , shortcutCatalogHeading = "Shared catalog"
    , shortcutCatalogSearchPlaceholder = "Search shared shortcuts to run or pin…"
    , shortcutCatalogEmpty = "The shared shortcut catalog is empty. Create a shortcut or save a chat to add one."
    , shortcutCatalogNoMatches = "No matching shortcuts found in the shared catalog."
    , shortcutCatalogPinAria = \title -> "Pin " ++ title ++ " to start screen"
    , shortcutCatalogUnpinAria = \title -> "Unpin " ++ title ++ " from start screen"
    , shortcutUnpinAria = \title -> "Unpin shortcut " ++ title
    , shortcutPinnedNotice = \title -> "Pinned \"" ++ title ++ "\" to start screen"
    , shortcutUnpinnedNotice = "Removed from pinned shortcuts"
    , shortcutDeletedNotice = \title -> "Deleted shortcut \"" ++ title ++ "\""
    , shortcutSaveFailed = "Failed to save shortcut to server catalog."
    , shortcutDeleteFailed = "Failed to delete shortcut from server catalog."
    , shortcutTagsField = "Tags"
    , shortcutTagsPlaceholder = "Comma-separated tags, e.g. travel, finance, summary"
    , shortcutPinOnSaveLabel = "Pin to start screen"
    , shortcutReqNone = "None"
    , shortcutReqText = "Text"
    , shortcutReqAttachment = "File"
    , shortcutReqImage = "Image"
    , shortcutInputsCount = \n -> String.fromInt n ++ " inputs"
    , shortcutDefaultInputLabel = "Input"
    , shortcutBadgeFile = "Requires file"
    , shortcutBadgeImage = "Requires image"
    , shortcutNeedsVisionHint = "Requires a vision model"
    , shortcutArmedTextHint = \title -> "Fill in inputs to run \"" ++ title ++ "\""
    , shortcutArmedFileHint = \title -> "Attach a file to run \"" ++ title ++ "\""
    , shortcutArmedImageHint = \title -> "Attach an image to run \"" ++ title ++ "\""
    , shortcutArmedReadyHint = \title -> "Ready to run \"" ++ title ++ "\""
    , shortcutAttachFileBtn = "Attach file"
    , shortcutAttachImageBtn = "Add image"
    , shortcutRunBtn = "Run"
    , shortcutDismissArmedAria = "Clear shortcut requirement"
    , shortcutSendBlockedText = \missing -> "Fill in " ++ String.join ", " missing ++ " to submit this shortcut"
    , shortcutSendBlockedFile = "Attach a file first to submit this shortcut"
    , shortcutSendBlockedImage = "Attach an image first to submit this shortcut"
    , shortcutMoveEarlier = "Move earlier"
    , shortcutMoveLater = "Move later"
    , shortcutEditTitle = "Edit shortcut"
    , shortcutCreateTitle = "New shortcut"
    , shortcutCompressTitle = "Save chat as shortcut"
    , shortcutTitleField = "Title"
    , shortcutTitlePlaceholder = "Short label, e.g. Live train schedule"
    , shortcutPromptField = "Prompt"
    , shortcutPromptPlaceholder = "Reusable instruction sent when this shortcut is run… e.g. Fetch live schedule for {{Train}}"
    , shortcutPlaceholdersHint = "Tip: use {{Name}} in the prompt for text inputs (e.g. {{Train}}, {{Station}})."
    , shortcutDetectedInputs = \fields -> "Text inputs: " ++ String.join ", " fields
    , shortcutInputPlaceholder = \field -> "Enter " ++ field ++ "…"
    , shortcutVoiceInputAria = \field -> "Dictate " ++ field
    , shortcutRequirementField = "Required input"
    , shortcutSaveBtn = "Save shortcut"
    , shortcutCancelBtn = "Cancel"
    , shortcutDeleteAria = \title -> "Delete shortcut " ++ title
    , shortcutEditAria = \title -> "Edit shortcut " ++ title
    , saveAsShortcutBtn = "Save as shortcut"
    , saveAsShortcutTitle = "Compress this completed chat into a reusable shortcut using the model"
    , shortcutCompressingNotice = "Compressing chat into a reusable shortcut…"
    , shortcutRefinePlaceholder = "Optional instruction to refine (e.g. output CSV instead)…"
    , shortcutRefineBtn = "Refine with LLM"
    , shortcutCompressFailed = "Could not generate shortcut automatically — you can edit and save it manually."
    , shortcutSavedNotice = \title -> "Saved shortcut \"" ++ title ++ "\""
    , shortcutEmptyListHint = "No pinned shortcuts yet. Search the shared catalog above to run or pin, or create a new shortcut."
    , shortcutBrowseEmptyBtn = "Browse catalog"
    , attachedPhotoAlt = "Attached photo"
    , chartOutputAlt = "Chart output"
    , toolFallbackName = "tool"
    , toolOkBadge = "ok"
    , toolErrorBadge = "error"
    , toolCallBadge = "call"
    , jobOfflineBanner = "Offline — continuing on server (auto-reconnecting…)"
    , jobSubmittingBanner = "Submitting to server…"
    , jobQueuedBanner =
        \maybePos depth ->
            let
                posText =
                    case maybePos of
                        Just pos ->
                            if pos > 0 then
                                "#"
                                    ++ String.fromInt pos
                                    ++ (if depth > 0 then
                                            " of " ++ String.fromInt (max pos depth)

                                        else
                                            ""
                                       )

                            else
                                "next"

                        Nothing ->
                            if depth > 0 then
                                String.fromInt depth ++ " in queue"

                            else
                                "waiting"
            in
            "Queued (" ++ posText ++ ") · Safe to go offline or close tab"
    , jobSwitchingModelBanner = "Loading model on NPU · Safe to go offline"
    , jobVisionBanner = "Encoding image(s) on NPU · Safe to go offline"
    , jobPrefillBanner = "Prefilling prompt on NPU · Safe to go offline"
    , thinkingNow = "Thinking…"
    , reasoningLabel = "Reasoning"
    , statsCached = \n -> " (" ++ String.fromInt n ++ " cached)"
    , statsTokens = \p cachedPart c tps -> String.fromInt p ++ cachedPart ++ "→" ++ String.fromInt c ++ " tok" ++ tps
    , statsTps = \v -> " · " ++ v ++ " tok/s"
    , statsPrefill = \v -> " · prefill " ++ v ++ "s"
    , statsQueue = \v -> " · queue " ++ v ++ "s"
    , codeBlockFallback = "code"
    , copied = "Copied"
    , copyCode = "Copy code"
    , removeFile = "Remove file"
    , removePhoto = "Remove photo"
    , removeNamed = \name -> "Remove " ++ name
    , attachFileTitle = "Attach PDF, Office (DOCX/PPTX/XLSX/ODT/ODS/ODP), CSV/JSON/text file"
    , attachFileAria = "Attach file"
    , attachPhotoTitle = "Take a photo or choose an image"
    , attachPhotoAria = "Attach photo"
    , voiceIdleTitle = "Record voice (or pick an audio file) to transcribe into chat"
    , voiceIdleAria = "Voice input"
    , voiceRecordingTitle = "Stop recording and transcribe"
    , voiceRecordingAria = "Stop voice recording"
    , voiceTranscribingTitle = "Transcribing audio…"
    , voiceTranscribingAria = "Transcribing audio"
    , messageInputAria = "Message input"
    , queueNextPlaceholder = "Queue next prompt…"
    , messagePlaceholder = "Message…"
    , promptLangAutoShort = "Auto"
    , promptLangLabel = "Prompt and reply language"
    , promptLangTooltip = "Prompt / reply language (Auto matches your message)"
    , contextHintSuffix = \usedStr maxStr pct -> " · Context: " ++ usedStr ++ " / " ++ maxStr ++ " tok (" ++ String.fromInt pct ++ "%)"
    , stopTitle = "Stop"
    , stopAria = "Stop generation"
    , sendTitle = "Send"
    , sendAria = "Send message"
    , queueNextTitle = "Queue next prompt (Enter)"
    , queueNextAria = "Queue next prompt"
    , defaultPhotoPrompt = "Describe this image."
    , queuedPromptsAria = "Queued prompts"
    , queuedNextBadge = "Next"
    , queuedPhotoCount = \n -> "[" ++ String.fromInt n ++ " img]"
    , editQueuedInputAria = "Edit queued prompt"
    , saveEditTitle = "Save edit"
    , saveQueuedAria = "Save queued prompt"
    , cancelEdit = "Cancel edit"
    , moveUpTitle = "Move up in queue"
    , moveUpAria = "Move queued prompt up"
    , moveDownTitle = "Move down in queue"
    , moveDownAria = "Move queued prompt down"
    , forceSendTitle = "Force send now (stop current & send)"
    , forceSendAria = "Force send queued prompt"
    , editQueuedLabel = "Edit queued prompt"
    , removeQueuedLabel = "Remove queued prompt"
    , loadingModelOnNpu = \m -> "Loading " ++ m ++ " on NPU…"
    , switchedToModel = \m -> "Switched to " ++ m ++ "."
    , failedSwitchModel = "Failed to switch NPU model. Check API key or server logs."
    , cancelled = "Cancelled."
    , cancellingJob = "Cancelling job…"
    , toolStopped = "Tool execution stopped."
    , generationStopped = "Generation stopped."
    , stoppingToSendQueued = "Stopping current generation to send queued prompt…"
    , maxToolRoundsReached = \n -> "Reached max tool rounds (" ++ String.fromInt n ++ ")."
    , stoppedRepeatedToolErrors = \n -> "Stopped after " ++ String.fromInt n ++ " identical tool errors."
    , runningToolName = \name -> "Running " ++ name ++ "…"
    , waitingWebFetchApproval = "Waiting for web_fetch approval…"
    , waitingWebBrowseApproval = "Waiting for web_browse approval…"
    , waitingWebSearchApproval = "Waiting for web_search approval…"
    , fetchingUrl = \u -> "Fetching " ++ u ++ "…"
    , browsingUrl = \u -> "Browsing " ++ u ++ "…"
    , searchingWeb = \q -> "Searching web for \"" ++ q ++ "\"…"
    , runningPythonSandbox = "Running Python WASM sandbox…"
    , creatingPdf = "Creating PDF…"
    , readingAttachedDoc = "Reading attached document…"
    , searchingAttachedDoc = "Searching attached document…"
    , runningGenericTool = \name -> "Running tool " ++ name ++ "…"
    , attachedLocalFiles = \n -> "Attached " ++ plural n "local file" "local files" ++ " for browser WASM analysis."
    , skippedAttachments =
        \items ->
            let
                prefix =
                    if List.length items == 1 then
                        "Skipped attachment: "

                    else
                        "Skipped attachments: "
            in
            prefix ++ String.join ", " items
    , formatSkippedFile =
        \fname reason ->
            case reason of
                SkippedLegacyExt ext ->
                    fname ++ " (legacy ." ++ ext ++ " — convert to ." ++ ext ++ "x or .pdf)"

                SkippedTooLargeMb mb ->
                    fname ++ " (> " ++ String.fromInt mb ++ " MB)"

                SkippedParseError detail ->
                    if String.isEmpty detail then
                        fname ++ " (parse error)"

                    else
                        fname ++ " (" ++ detail ++ ")"

                SkippedReadError ->
                    fname

                SkippedRaw raw ->
                    raw
    , visionUnavailableError = "Server is running without --vision-model; photo input is unavailable."
    , attachedPhotosNotice = \n -> "Attached " ++ plural n "photo" "photos" ++ " for multimodal vision."
    , nothingOlderToTrim = "Nothing older to trim — only the latest turn remains."
    , trimmedOlderMessages = \n -> "Trimmed " ++ plural n "older message" "older messages" ++ " to free context."
    , contextPackedCompacted = \n -> "Context packed: compacted " ++ plural n "message" "messages" ++ " to fit context window."
    , contextPackedTrimmed = \n -> "Context packed: trimmed " ++ plural n "older message" "older messages" ++ " to fit context window."
    , contextPackedBoth = \c d -> "Context packed: compacted " ++ String.fromInt c ++ " and trimmed " ++ plural d "older message" "older messages" ++ " to fit context window."
    , clearingKvCache = "Clearing NPU KV cache…"
    , kvCacheCleared = "NPU KV cache cleared."
    , failedClearKvCache = "Failed to clear NPU KV cache."
    , downloadedTranscript = \fmt -> "Downloaded transcript (." ++ fmt ++ ")."
    , backgroundChatFallback = "background chat"
    , toolCallReadyIn = \title -> "Tool call ready in \"" ++ title ++ "\"."
    , replyReadyIn = \title -> "Reply ready in \"" ++ title ++ "\"."
    , backgroundJobFailed = "Background job failed."
    , backgroundJobExpired = "Background job expired or server restarted before completion."
    , queuedNextPromptNotice = "Queued next prompt."
    , voiceTranscribingStart = "Transcribing voice input…"
    , voiceRecordingNotice = "Recording voice… click the stop icon when finished."
    , voiceTranscribingAudio = "Transcribing audio…"
    , voiceNoSpeech = "No speech detected in audio."
    , voiceTranscribedNotice = "Transcribed audio into message draft."
    , voiceFailedDefault = "Audio transcription failed."
    , errNetwork = "Network error"
    , errStreamUnavailable = "Streaming body unavailable"
    , errJobFailed = "Job failed"
    , errMissingJobId = "Server did not return a job ID."
    , errJobSubmitNetwork = "Network error submitting job"
    , errMicRequiresHttps = "Microphone recording requires HTTPS (Secure Context)."
    , errMicPermissionDenied = "Microphone permission denied."
    , errBatchListFailed = \status -> "Failed to load batches (HTTP " ++ String.fromInt status ++ ")"
    , errBatchUploadFailed = \idx detail -> "Upload failed on item " ++ String.fromInt idx ++ ": " ++ detail
    , errBatchStartFailed = \detail -> "Failed to start batch: " ++ detail
    , errBatchFailedDefault = "Batch operation failed."
    , batchFallbackTitle = "Batch"
    , batchStartedNotice = "Batch uploaded and started on server. You can close this page or go offline safely."
    , batchStartedShortNotice = "Batch started on server."
    , batchDeletedNotice = "Batch deleted from server."
    , batchExportedNotice = \fname -> "Exported " ++ fname
    , batchDownloadingExport = \fmt -> "Downloading batch export (" ++ fmt ++ ")…"
    , batchNeedUrlError = "Paste at least one URL (one per line) to start a URL Digest batch."
    , batchNeedFileError = "Select at least one file before starting the batch."
    , batchPresetLabel =
        \preset ->
            case preset of
                "describe_images" ->
                    "Describe Images (Vision)"

                "summarize_docs" ->
                    "Summarize Documents"

                "extract_table" ->
                    "Extract Structured Table"

                "url_digest" ->
                    "URL Digest (Web Fetch)"

                "transcribe_audio" ->
                    "Transcribe Audio (ASR)"

                "radio_program" ->
                    "Retro AM Radio Broadcast"

                _ ->
                    "Custom Prompt Batch"
    , batchPresetOption =
        \preset ->
            case preset of
                "describe_images" ->
                    "Describe Images (Vision → EXIF / XMP / CSV)"

                "summarize_docs" ->
                    "Summarize Documents (PDF / Office / Text)"

                "extract_table" ->
                    "Extract Structured Table (Receipts / Forms → CSV)"

                "url_digest" ->
                    "URL Digest (Fetch & Summarize Links)"

                "transcribe_audio" ->
                    "Transcribe Audio (ASR)"

                "radio_program" ->
                    "Retro AM Radio Broadcast (1950s–60s → Ogg)"

                _ ->
                    "Custom Prompt per File"
    , batchStatusLabel =
        \status ->
            case status of
                "queued" ->
                    "queued"

                "running" ->
                    "running"

                "paused" ->
                    "paused"

                "completed" ->
                    "completed"

                "failed" ->
                    "failed"

                "cancelled" ->
                    "cancelled"

                "uploading" ->
                    "uploading"

                _ ->
                    status
    , batchReduceStatusLabel =
        \status ->
            case status of
                "pending" ->
                    "pending"

                "running" ->
                    "running"

                "completed" ->
                    "completed"

                "failed" ->
                    "failed"

                "none" ->
                    "none"

                _ ->
                    status
    , batchTagBatchOnly = "batch-only"
    , batchTagVision = "vision"
    , batchTagAudio = "audio"
    , batchNewTitle = "New Offline Batch Job"
    , batchNewSubtitle = "Uploads to NVMe queue; runs even while you are offline"
    , batchPresetField = "Preset"
    , batchModelField = "Model (includes batch-only models)"
    , batchDefaultServerModel = "Default server model"
    , batchAsrParakeetReady = "ASR backend ready: Parakeet TDT 0.6B v3 (sherpa-onnx CPU + Silero VAD, auto language detection for Finnish, English & 23 European languages). Upload WAV/MP3/M4A/OGG/Opus/FLAC/WebM files."
    , batchAsrGenericReady = \backend -> "ASR backend ready: " ++ backend ++ ". Upload WAV/MP3/M4A/OGG/Opus/FLAC/WebM files."
    , batchAsrNotConfigured = "No ASR backend is active. Configure asr_model_dir (Parakeet TDT 0.6B v3), audio_model (.rknn), or asr_command in rkllm.toml."
    , batchTitleField = "Title (optional)"
    , batchTitlePlaceholder = "e.g. Holiday photos / Q3 invoices"
    , batchLanguageField = "Prompt language"
    , batchLanguageCustomOption = "Custom…"
    , batchLanguageCustomPlaceholder = "e.g. sv"
    , batchTtlField = "Auto-delete TTL"
    , batchTtl24h = "24 hours"
    , batchTtl3d = "3 days (72h)"
    , batchTtl7d = "7 days (168h)"
    , batchTtl14d = "14 days (336h)"
    , batchSchemaField = "JSON / CSV columns (comma-separated)"
    , batchPromptField = "Custom per-item instructions (optional)"
    , batchPromptPlaceholder = "Leave blank to use preset defaults"
    , batchReduceField = "Final Reduce synthesis prompt (optional)"
    , batchReducePlaceholder = "e.g. Combine all summaries into one executive brief with top 5 takeaways"
    , batchUrlsField = "URLs (one per line)"
    , batchFilesField = "Files"
    , batchChooseFiles = "Choose Files…"
    , batchClearFiles = \n -> "Clear (" ++ String.fromInt n ++ ")"
    , batchNoFilesSelected = "No files selected yet."
    , batchMoreFiles = \n -> "…and " ++ plural n "more file" "more files"
    , batchDeleteInputsLabel = "Delete uploaded input files from server as soon as each item finishes"
    , batchUploadingBtn = \done total -> "Uploading " ++ String.fromInt done ++ " / " ++ String.fromInt total ++ "…"
    , batchUploadStartBtn = "Upload & Start Batch"
    , batchQueueTitle = "Server Batch Queue"
    , batchNvmeCache = \used maxStr -> " · NVMe cache: " ++ used ++ " / " ++ maxStr
    , batchLoadingList = "Loading batches…"
    , batchEmptyList = "No batch jobs on server yet. Attach bare files in chat to start one."
    , batchFailedCountSuffix = \n -> " (" ++ String.fromInt n ++ " failed)"
    , batchCloseDetails = "Close details"
    , batchProgressSummary =
        \c ->
            String.fromInt c.completed
                ++ " completed, "
                ++ String.fromInt c.running
                ++ " running, "
                ++ String.fromInt c.queued
                ++ " queued, "
                ++ String.fromInt c.failed
                ++ " failed"
    , batchPause = "Pause"
    , batchResume = "Resume"
    , batchCancel = "Cancel"
    , batchRetryFailed = "Retry Failed"
    , batchExportPrefix = "Export:"
    , batchReduceHeading = "Reduce Synthesis"
    , batchReduceFailedHeading = "Reduce Synthesis Failed"
    , batchReduceStatusLine = \st -> "Reduce synthesis status: " ++ st
    , batchesTab = "Batches"
    , modeChat = "Chat"
    , modeBatch = "Batch"
    , modeChatDisabledReason = "Selected files require server-side batching"
    , batchMoreOptions = "More"
    , batchFewerOptions = "Less"
    , batchComposerPlaceholder = "Optional instructions per item…"
    , batchStartBtnTitle = "Upload files and start batch"
    , batchUrlHint = \n -> String.fromInt n ++ " URLs detected"
    , parallelChatQueueWarning =
        \n ->
            if n == 1 then
                "Another chat is running on the NPU — starting a parallel chat will queue and evict KV cache."

            else
                String.fromInt n ++ " other chats are running on the NPU — starting a parallel chat will queue and evict KV cache."
    , batchRunUrlsBtn = "Run URL batch"
    , batchImagesZipBtn = "Images ZIP"
    , batchImagesZipTitle = "Download original images with updated EXIF/XMP metadata"
    , downloadWithMetadataBtn = "Download with metadata"
    , downloadWithMetadataTitle = "Download original image with updated EXIF/XMP metadata"
    , metadataUnsupportedHint = \fmt -> "Format " ++ String.toUpper fmt ++ " does not support embedded metadata — use XMP ZIP"
    , metadataDeletedInputHint = "Source file was deleted on completion"
    , metadataExiftoolHint = "Install exiftool on server to embed metadata in this format"
    , batchDeleteInputsHint = "Disables downloading original images with updated metadata"
    , batchExpiredMissing = "This batch has expired (TTL) or was deleted from the server."
    , batchLoadingCard = "Loading batch status…"
    , batchItemsHeading = \n -> plural n "item" "items"
    , batchSubmittedSummary = \presetLabel count -> "Batch: " ++ presetLabel ++ " · " ++ plural count "item" "items"
    , copyMarkdown = "Copy Markdown"
    , copyRaw = "Copy"
    , downloadMarkdown = "Download .md"
    , stoppedBadge = "Stopped"
    , retry = "Retry"
    , retryTitle = "Rewind chat to this prompt and re-submit"
    , retryAssistantTitle = "Re-run this assistant turn from here"
    , retryToolTitle = "Re-run from this tool call"
    , fork = "Fork"
    , forkTitle = "Fork chat after this message into a new chat"
    , bookmarkServiceBtn = "Bookmark service"
    , bookmarkServiceTitle = "Save the main web service from this chat to shared server bookmarks"
    , bookmarksSectionTitle = "Shared Bookmarks"
    , bookmarksSectionHint = "Saved web services shared across all users and prioritized by web_search."
    , bookmarksAddBtn = "Add bookmark"
    , bookmarksSearchPlaceholder = "Search shared bookmarks…"
    , bookmarksEmpty = "No shared bookmarks yet."
    , bookmarkCreateTitle = "Add Shared Bookmark"
    , bookmarkEditTitle = "Edit Shared Bookmark"
    , bookmarkExtractTitle = "Bookmark Main Service"
    , bookmarkExtractingNotice = "Identifying main web service from chat…"
    , bookmarkExtractFailed = "Could not auto-extract service details; fill in manually."
    , bookmarkUrlField = "Service URL"
    , bookmarkUrlPlaceholder = "https://example.com"
    , bookmarkTitleField = "Service name"
    , bookmarkTitlePlaceholder = "e.g. VR Train Timetables"
    , bookmarkDescField = "Description (for search matching)"
    , bookmarkDescPlaceholder = "What this service does and when web_search should suggest it"
    , bookmarkTagsField = "Tags (comma-separated)"
    , bookmarkTagsPlaceholder = "trains, timetable, finland"
    , bookmarkSaveBtn = "Save bookmark"
    , bookmarkSavedNotice = \title -> "Saved shared bookmark \"" ++ title ++ "\""
    , bookmarkDeletedNotice = \title -> "Deleted bookmark \"" ++ title ++ "\""
    , bookmarkSaveFailed = "Failed to save bookmark. Check that the URL is a valid public http(s) address."
    , shortcutAlsoBookmarkLabel = "Also bookmark main service (shared)"
    , shortcutAlsoBookmarkHint = "Saves this URL to shared server bookmarks so web_search prioritizes it for everyone."
    , downloadRaw = "Download"
    , downloadImage = "Download image"
    , downloadOriginal = "Download original"
    , downloadCode = "Download code"
    , voicePttIdleTitle = "Hold to record voice & auto-send"
    , voicePttIdleAria = "Hold microphone to record voice and auto-send"
    , voicePttRecordingNotice = "Recording… release microphone to transcribe & send"
    , speakBtn = "Speak"
    , stopSpeakingBtn = "Stop"
    , speakingNotice = "Speaking…"
    , autoReadbackLabel = "Auto-readback replies"
    , helpAutoReadback = "Automatically synthesize and play assistant replies aloud once finished when server TTS is enabled."
    , retroRadioBtn = "Retro Radio"
    , retroRadioRendering = "Rendering AM broadcast…"
    , retroRadioDownload = "Download broadcast"
    , batchAudioZipBtn = "Audio ZIP"
    , downloadAudioBtn = "Download audio"
    , exportMdTitlePrefix = "RKLLM Chat Transcript"
    , exportMdUntitled = "Untitled"
    , exportMdExported = "Exported"
    , exportMdConversationId = "Conversation ID"
    , exportMdServer = "Server"
    , exportMdTemplate = "template"
    , exportMdCapabilities = "Server Capabilities"
    , exportMdNone = "(none)"
    , exportMdSettings = "Settings"
    , exportMdDefault = "default"
    , exportMdAuto = "auto"
    , exportMdConfirm = "confirm"
    , exportMdErrorBanner = "Active Error Banner"
    , exportMdSystemPrompt = "System Prompt"
    , exportMdAttachedFiles = "Attached Local Files"
    , exportMdBytes = "bytes"
    , exportMdMessages = "Messages"
    , exportMdUser = "User"
    , exportMdAssistant = "Assistant"
    , exportMdTool = "Tool"
    , exportMdPhotosAttached = "photo(s) attached"
    , exportMdChartsRendered = "rendered chart image(s)"
    , exportMdReasoning = "Reasoning"
    , exportMdToolCall = "Tool Call"
    , exportMdStats = "Stats"
    , exportMdPrompt = "prompt"
    , exportMdCached = "cached"
    , exportMdGen = "gen"
    , exportMdPrefill = "prefill"
    , exportMdQueue = "queue"
    , exportMdClientLog = "Client Event Log"
    , scrollToBottomLabel = "Scroll to bottom"
    , editMessage = "Edit"
    , editMessageTitle = "Edit and resend message"
    , saveAndSendBtn = "Save & send"
    , copyMessageTitle = "Copy message"
    , moreActionsTitle = "More actions"
    , messageActionsHeading = "Message actions"
    , zoomImageAria = "View full-size image"
    , closeImageAria = "Close image viewer"
    , chooseModelTitle = "Switch model"
    , modelsSheetHeading = "Models"
    , modelVisionBadge = "Vision"
    , modelAudioBadge = "Audio"
    , modelActiveBadge = "Active"
    , composerToolsTitle = "Attachments & tools"
    , composerToolsHeading = "Attachments & tools"
    , composerAttachFilesBtn = "Attach files"
    , composerAttachPhotosBtn = "Add photo"
    , composerToolsSection = "Tools"
    , toggleOn = "On"
    , toggleOff = "Off"
    , searchChatsPlaceholder = "Search chats…"
    , clearSearchAria = "Clear search"
    , noMatchingChats = "No matching chats"
    , chatGroupPinned = "Pinned"
    , chatGroupToday = "Today"
    , chatGroupYesterday = "Yesterday"
    , chatGroupLast7Days = "Previous 7 days"
    , chatGroupOlder = "Older"
    , chatActionsTitle = "Chat options"
    , pinChatBtn = "Pin chat"
    , unpinChatBtn = "Unpin chat"
    , renameChatBtn = "Rename"
    , renameChatHeading = "Rename chat"
    , renameChatPlaceholder = "Chat title"
    , chatPinnedToast = "Chat pinned"
    , chatUnpinnedToast = "Chat unpinned"
    , chatRenamedToast = "Chat renamed"
    , copiedToast = "Copied to clipboard"
    , thinkingForLabel = \secs -> "Thinking… " ++ String.fromInt secs ++ "s"
    , thoughtForLabel = \secs -> "Thought for " ++ String.fromInt secs ++ "s"
    }
