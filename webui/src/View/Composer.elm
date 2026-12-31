module View.Composer exposing (viewComposer, viewComposerSendButton, viewComposerStagedArea, viewQueuedItem, viewQueuedPromptsBar)

import Context exposing (estimateConversationTokens, estimateDraftTokens)
import Dict
import Html exposing (Html, button, div, footer, img, input, label, option, select, span, text, textarea)
import Html.Attributes as Attr
import Html.Events as Events
import I18n
import Icons
import Msg exposing (Msg(..))
import Shortcuts exposing (armedShortcutBlockedReason)
import State exposing (activeConversation, activeLang, activeTranslations, activePendingJob, allModelCapabilities, canUseChatForStaged, detectBareUrls, effectiveBatchLanguage, hasActiveCapabilities, inferPresetForStaged, isBatchModeActive, isBatchesEnabled, isBusy, otherPendingChatCount, preferredModelForBatch, preferredVisionModel, serverCaps)
import Types exposing (..)
import View.Common exposing (onEnterSend, onQueuedEditKeyDown)
import View.Modals exposing (viewArmedShortcutBar)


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

        otherPendingCount =
            otherPendingChatCount model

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
        , if not (isBusy model) && otherPendingCount > 0 then
            div
                [ Attr.class "status-notice"
                , Attr.attribute "role" "status"
                , Attr.attribute "aria-live" "polite"
                ]
                [ Icons.info 13
                , span [ Attr.class "status-notice-text" ] [ text (t.parallelChatQueueWarning otherPendingCount) ]
                ]

          else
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
        , div
            [ Attr.classList
                [ ( "composer", True )
                , ( "is-private-bookmarks", model.settings.privateMode == "bookmarks" )
                , ( "is-private-noweb", model.settings.privateMode == "no_web" )
                ]
            ]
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
                    [ if caps.webFetch || caps.webSearch then
                        let
                            pmode =
                                model.settings.privateMode

                            pmodeActive =
                                pmode /= "off"

                            ( pmodeLabel, pmodeTip ) =
                                case pmode of
                                    "bookmarks" ->
                                        ( t.privateModeBookmarksShort, t.privateModeBookmarksHint )

                                    "no_web" ->
                                        ( t.privateModeNoWebShort, t.privateModeNoWebHint )

                                    _ ->
                                        ( t.privateModeShort, t.privateModeOffHint )
                        in
                        button
                            [ Attr.id "composer-private-toggle"
                            , Attr.type_ "button"
                            , Attr.classList
                                [ ( "composer-private-btn", True )
                                , ( "is-active", pmodeActive )
                                , ( "is-bookmarks", pmode == "bookmarks" )
                                , ( "is-noweb", pmode == "no_web" )
                                ]
                            , Attr.attribute "aria-pressed"
                                (if pmodeActive then
                                    "true"

                                 else
                                    "false"
                                )
                            , Attr.title (pmodeTip ++ " (" ++ t.privateModeCycleHint ++ ")")
                            , Attr.attribute "aria-label" (t.privateModeTitle ++ ": " ++ pmodeLabel)
                            , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                            , Events.onClick TogglePrivateMode
                            ]
                            [ Icons.lock 13
                            , span [ Attr.class "composer-private-label" ] [ text pmodeLabel ]
                            ]

                      else
                        text ""
                    , select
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
