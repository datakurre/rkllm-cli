module View.Topbar exposing (viewContextBadge, viewContextWarningBanner, viewQueuePanel, viewScrollToBottomButton, viewTopbar, viewTopbarTab)

import Context exposing (estimateConversationTokens, groupTurns)
import Html exposing (Html, button, div, header, span, text)
import Html.Attributes as Attr
import Html.Events as Events
import I18n
import Icons
import Msg exposing (Msg(..))
import State exposing (activeConversation, activeLang, activeTranslations, allModelCapabilities, canSwitchChat, conversationById, conversationTitle, hasActiveCapabilities, hasPendingToolCalls, isBatchesEnabled, isBusy, serverCaps)
import Types exposing (..)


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
