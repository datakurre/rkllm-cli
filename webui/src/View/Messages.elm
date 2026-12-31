module View.Messages exposing (viewApprovalCard, viewEmptyState, viewMessage, viewMessages, viewShortcutCard, viewStats, viewToolCallCard)

import Dict
import Html exposing (Html, a, audio, button, details, div, h1, img, input, li, ol, p, span, summary, text, textarea)
import Html.Attributes as Attr
import Html.Events as Events
import Html.Keyed
import I18n
import Icons
import Markdown exposing (renderMarkdown)
import Msg exposing (Msg(..))
import Shortcuts exposing (extractShortcutPlaceholders, filterSharedShortcuts, isShortcutPinned, serverShortcutToShortcut, visibleEmptyStateShortcuts)
import State exposing (activeLang, activeTranslations, conversationTitle, isBatchesEnabled, isBusy, isEmptyAbortedAssistant, serverCaps)
import Tools exposing (extractActionsSummary, extractQueryArg, extractUrlArg, imageExtFromDataUrl, isSafeDataFileUrl, isSafeDataImageUrl, isSafePngDataUrl, sanitizeDownloadFilename)
import Types exposing (..)
import View.Batch exposing (viewInlineBatchCard)
import View.Common exposing (conversationMessageMeta, onEnterSend)
import View.Topbar exposing (viewContextWarningBanner)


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

        shortcutCount =
            List.length shortcuts

        catalogQueryTrimmed =
            String.trim model.shortcutCatalogQuery

        showCatalog =
            model.shortcutCatalogOpen || not (String.isEmpty catalogQueryTrimmed)

        filteredCatalog =
            filterSharedShortcuts model.shortcutCatalogQuery model.sharedShortcuts

        hasChips =
            case model.health of
                HealthOk _ ->
                    True

                _ ->
                    False

        shortcutBadgesFor sc =
            let
                visionMissing =
                    sc.requirement == RequireImage && not caps.anyVision && not (isBatchesEnabled model)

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
            in
            textBadge ++ attachBadge

        viewCatalogItem ss =
            let
                sc =
                    serverShortcutToShortcut ss

                visionMissing =
                    sc.requirement == RequireImage && not caps.anyVision && not (isBatchesEnabled model)

                pinned =
                    isShortcutPinned ss.id model

                badges =
                    shortcutBadgesFor sc
            in
            div [ Attr.class "shortcut-catalog-item" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.classList [ ( "shortcut-catalog-run", True ), ( "is-disabled", visionMissing ) ]
                    , Attr.disabled visionMissing
                    , Attr.title
                        (if visionMissing then
                            t.shortcutNeedsVisionHint

                         else
                            ss.prompt
                        )
                    , Events.onClick (ClickShortcut sc)
                    ]
                    [ div [ Attr.class "starter-head" ]
                        [ span [ Attr.class "starter-title" ] [ text ss.title ]
                        , if List.isEmpty badges then
                            text ""

                          else
                            span [ Attr.class "shortcut-req-badges" ] badges
                        ]
                    , div [ Attr.class "shortcut-catalog-preview" ] [ text ss.prompt ]
                    , if List.isEmpty ss.tags then
                        text ""

                      else
                        div [ Attr.class "shortcut-catalog-tags" ]
                            (List.map (\tag -> span [ Attr.class "shortcut-catalog-tag" ] [ text tag ]) ss.tags)
                    ]
                , div [ Attr.class "shortcut-catalog-actions" ]
                    [ button
                        [ Attr.type_ "button"
                        , Attr.classList [ ( "btn-icon btn-icon-xs shortcut-pin-btn", True ), ( "is-pinned", pinned ) ]
                        , Attr.title
                            (if pinned then
                                t.shortcutCatalogUnpinAria ss.title

                             else
                                t.shortcutCatalogPinAria ss.title
                            )
                        , Attr.attribute "aria-label"
                            (if pinned then
                                t.shortcutCatalogUnpinAria ss.title

                             else
                                t.shortcutCatalogPinAria ss.title
                            )
                        , Attr.attribute "aria-pressed"
                            (if pinned then
                                "true"

                             else
                                "false"
                            )
                        , Events.onClick
                            (if pinned then
                                UnpinShortcut ss.id

                             else
                                PinCatalogShortcut ss
                            )
                        ]
                        [ Icons.pin 13 ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs"
                        , Attr.title (t.shortcutEditAria ss.title)
                        , Attr.attribute "aria-label" (t.shortcutEditAria ss.title)
                        , Events.onClick (OpenEditSharedShortcutModal ss)
                        ]
                        [ Icons.pencil 12 ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs starter-del-btn"
                        , Attr.title (t.shortcutDeleteAria ss.title)
                        , Attr.attribute "aria-label" (t.shortcutDeleteAria ss.title)
                        , Events.onClick (DeleteSharedShortcut ss)
                        ]
                        [ Icons.trash 12 ]
                    ]
                ]
    in
    div [ Attr.class "empty-state" ]
        [ div [ Attr.class "empty-hero" ]
            [ div [ Attr.class "empty-hero-head" ]
                [ img [ Attr.src "/icon.svg", Attr.alt "RKLLM", Attr.class "empty-logo" ] []
                , h1 [] [ text modelTitle ]
                ]
            , if hasChips then
                div [ Attr.class "meta-chips" ] chips

              else
                p [ Attr.class "empty-subtitle" ] [ text t.emptySubtitle ]
            ]
        , div [ Attr.class "shortcuts-bar" ]
            [ span [ Attr.class "shortcuts-heading" ] [ text t.shortcutsHeading ]
            , div [ Attr.class "shortcuts-bar-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm"
                    , Events.onClick OpenCreateShortcutModal
                    ]
                    [ Icons.plus 13
                    , span [] [ text t.shortcutNewBtn ]
                    ]
                , if not (List.isEmpty shortcuts) then
                    button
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

                  else
                    text ""
                ]
            ]
        , div [ Attr.class "shortcuts-search-row" ]
            [ div [ Attr.class "shortcuts-search-wrap" ]
                [ span [ Attr.class "shortcuts-search-icon", Attr.attribute "aria-hidden" "true" ] [ Icons.search 13 ]
                , input
                    [ Attr.id "shortcut-catalog-search"
                    , Attr.type_ "search"
                    , Attr.class "shortcuts-search-input"
                    , Attr.placeholder t.shortcutCatalogSearchPlaceholder
                    , Attr.attribute "aria-label" t.shortcutCatalogSearchPlaceholder
                    , Attr.value model.shortcutCatalogQuery
                    , Events.onInput UpdateShortcutCatalogQuery
                    ]
                    []
                , if not (String.isEmpty model.shortcutCatalogQuery) then
                    button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs shortcuts-search-clear"
                        , Attr.title t.clearSearchAria
                        , Attr.attribute "aria-label" t.clearSearchAria
                        , Events.onClick (UpdateShortcutCatalogQuery "")
                        ]
                        [ Icons.close 12 ]

                  else
                    text ""
                ]
            , button
                [ Attr.type_ "button"
                , Attr.classList [ ( "btn btn-sm", True ), ( "btn-primary", model.shortcutCatalogOpen ) ]
                , Attr.attribute "aria-expanded"
                    (if showCatalog then
                        "true"

                     else
                        "false"
                    )
                , Events.onClick ToggleShortcutCatalog
                ]
                [ Icons.search 12
                , span [] [ text t.shortcutBrowseCatalogBtn ]
                ]
            ]
        , if showCatalog then
            div [ Attr.class "shortcut-catalog-panel" ]
                [ div [ Attr.class "shortcut-catalog-header" ]
                    [ span [ Attr.class "shortcuts-heading" ] [ text t.shortcutCatalogHeading ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs"
                        , Attr.title t.refresh
                        , Attr.attribute "aria-label" t.refresh
                        , Attr.disabled model.sharedShortcutsLoading
                        , Events.onClick RefreshSharedShortcuts
                        ]
                        [ Icons.refresh 12 ]
                    ]
                , if List.isEmpty model.sharedShortcuts then
                    p [ Attr.class "shortcuts-empty-hint" ] [ text t.shortcutCatalogEmpty ]

                  else if List.isEmpty filteredCatalog then
                    p [ Attr.class "shortcuts-empty-hint" ] [ text t.shortcutCatalogNoMatches ]

                  else
                    div [ Attr.class "shortcut-catalog-list" ]
                        (List.map viewCatalogItem filteredCatalog)
                ]

          else
            text ""
        , if List.isEmpty shortcuts then
            if showCatalog then
                text ""

            else
                div [ Attr.class "shortcuts-empty-wrap" ]
                    [ p [ Attr.class "shortcuts-empty-hint" ] [ text t.shortcutEmptyListHint ]
                    , if not (List.isEmpty model.sharedShortcuts) then
                        button
                            [ Attr.type_ "button"
                            , Attr.class "btn btn-sm"
                            , Events.onClick ToggleShortcutCatalog
                            ]
                            [ Icons.search 12
                            , span [] [ text t.shortcutBrowseEmptyBtn ]
                            ]

                      else
                        text ""
                    ]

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
                    , Attr.title (t.shortcutUnpinAria sc.title)
                    , Attr.attribute "aria-label" (t.shortcutUnpinAria sc.title)
                    , Events.onClick (UnpinShortcut sc.id)
                    ]
                    [ Icons.close 12 ]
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
