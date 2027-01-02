module View.Modals exposing (viewArmedShortcutBar, viewBookmarkModal, viewChatActionSheet, viewComposerToolsSheet, viewLightbox, viewMessageActionSheet, viewModelPickerSheet, viewRenameChatModal, viewShortcutModal, viewToast)

import Dict
import Html exposing (Html, a, button, div, h2, img, input, label, option, select, span, text, textarea)
import Html.Attributes as Attr
import Html.Events as Events
import I18n
import Icons
import Json.Decode as Decode
import Msg exposing (Msg(..))
import Shortcuts exposing (armedShortcutBlockedReason, extractShortcutPlaceholders, isShortcutAttachmentSatisfied, isShortcutSatisfied, missingShortcutInputs, shortcutInputFields, shortcutRequirementToString)
import State exposing (activeConversation, activeLang, activeTranslations, allModelCapabilities, canSwitchChat, conversationById, conversationTitle, interactiveModelEntries, isAllowAllTools, isBatchesEnabled, isBusy, serverCaps)
import Tools exposing (isSafeDataImageUrl)
import Types exposing (..)
import View.Common exposing (conversationMessageMeta, onPlainEnter)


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
                        && not modal.saving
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
                        , if modal.mode == ShortcutCreateMode || modal.mode == ShortcutCompressMode || modal.editingShared then
                            div [ Attr.class "field" ]
                                [ label [ Attr.for "shortcut-tags-input" ] [ text t.shortcutTagsField ]
                                , input
                                    [ Attr.id "shortcut-tags-input"
                                    , Attr.type_ "text"
                                    , Attr.placeholder t.shortcutTagsPlaceholder
                                    , Attr.value modal.tagsText
                                    , Attr.disabled (modal.compressing || modal.saving)
                                    , Events.onInput UpdateShortcutModalTags
                                    ]
                                    []
                                ]

                          else
                            text ""
                        , if modal.mode == ShortcutCreateMode || modal.mode == ShortcutCompressMode || modal.editingShared then
                            label [ Attr.class "shortcut-bookmark-toggle" ]
                                [ input
                                    [ Attr.type_ "checkbox"
                                    , Attr.checked modal.pinToSpringboard
                                    , Attr.disabled (modal.compressing || modal.saving)
                                    , Events.onClick ToggleShortcutModalPin
                                    ]
                                    []
                                , Icons.pin 13
                                , span [] [ text t.shortcutPinOnSaveLabel ]
                                ]

                          else
                            text ""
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
                                let
                                    pmode =
                                        model.settings.privateMode

                                    pmodeHint =
                                        case pmode of
                                            "bookmarks" ->
                                                t.privateModeBookmarksHint

                                            "no_web" ->
                                                t.privateModeNoWebHint

                                            _ ->
                                                t.privateModeOffHint

                                    modeBtn modeId modeLbl extraCls =
                                        button
                                            [ Attr.type_ "button"
                                            , Attr.classList
                                                [ ( "private-mode-seg-btn", True )
                                                , ( "is-active", pmode == modeId )
                                                , ( extraCls, not (String.isEmpty extraCls) )
                                                ]
                                            , Attr.attribute "aria-pressed"
                                                (if pmode == modeId then
                                                    "true"

                                                 else
                                                    "false"
                                                )
                                            , Events.onClick (SetPrivateMode modeId)
                                            ]
                                            [ text modeLbl ]
                                in
                                [ viewToggleRow t.web t.webTooltip model.settings.enableWebFetch (Icons.globe 16) ToggleWebFetch
                                , div [ Attr.class "private-mode-picker" ]
                                    [ div [ Attr.class "private-mode-header" ]
                                        [ Icons.lock 16
                                        , span [ Attr.class "private-mode-title" ] [ text t.privateModeTitle ]
                                        ]
                                    , div [ Attr.class "private-mode-seg", Attr.attribute "role" "group", Attr.attribute "aria-label" t.privateModeTitle ]
                                        [ modeBtn "off" t.privateModeOffShort ""
                                        , modeBtn "bookmarks" t.privateModeBookmarksShort "is-bookmarks"
                                        , modeBtn "no_web" t.privateModeNoWebShort "is-noweb"
                                        ]
                                    , div [ Attr.class "private-mode-hint" ] [ text pmodeHint ]
                                    ]
                                ]

                            else
                                []
                           )
                        ++ (if caps.pyodide then
                                [ viewToggleRow t.pythonLabel t.pythonTooltip model.settings.enablePySandbox (Icons.terminal 16) TogglePySandbox ]

                            else
                                []
                           )
                        ++ [ let
                                curLang =
                                    model.settings.promptLanguage

                                langBtn langId langLbl =
                                    button
                                        [ Attr.type_ "button"
                                        , Attr.classList
                                            [ ( "private-mode-seg-btn", True )
                                            , ( "is-active", curLang == langId )
                                            ]
                                        , Attr.attribute "aria-pressed"
                                            (if curLang == langId then
                                                "true"

                                             else
                                                "false"
                                            )
                                        , Attr.disabled (model.switchingModel /= Nothing || model.batchForm.uploading)
                                        , Events.onClick (UpdatePromptLanguage langId)
                                        ]
                                        [ text langLbl ]
                             in
                             div [ Attr.id "composer-prompt-lang", Attr.class "private-mode-picker" ]
                                [ div [ Attr.class "private-mode-header" ]
                                    [ Icons.globe 16
                                    , span [ Attr.class "private-mode-title" ] [ text t.promptLangLabel ]
                                    ]
                                , div [ Attr.class "private-mode-seg", Attr.attribute "role" "group", Attr.attribute "aria-label" t.promptLangLabel ]
                                    [ langBtn "auto" t.promptLangAutoShort
                                    , langBtn "fi" "FI"
                                    , langBtn "en" "EN"
                                    ]
                                , div [ Attr.class "private-mode-hint" ] [ text t.promptLangTooltip ]
                                ]
                           ]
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

                        exportDisabled =
                            List.isEmpty conv.messages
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
                                    , Attr.class "sheet-action-btn"
                                    , Attr.title t.exportMarkdownTitle
                                    , Attr.attribute "aria-label" t.exportMarkdownAria
                                    , Attr.disabled exportDisabled
                                    , Events.onClick (DownloadTranscript conv.id "md")
                                    ]
                                    [ Icons.download 16
                                    , span [] [ text t.exportMarkdownAria ]
                                    ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "sheet-action-btn"
                                    , Attr.title t.exportJsonTitle
                                    , Attr.attribute "aria-label" t.exportJsonAria
                                    , Attr.disabled exportDisabled
                                    , Events.onClick (DownloadTranscript conv.id "json")
                                    ]
                                    [ Icons.braces 16
                                    , span [] [ text t.exportJsonAria ]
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
