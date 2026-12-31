module View.Sidebar exposing (viewDrawerSettings, viewModelSettingField, viewSidebar, viewStatusDotButton, viewToggleChip)

import Html exposing (Html, a, aside, button, details, div, header, img, input, label, option, p, select, span, summary, text, textarea)
import Html.Attributes as Attr
import Html.Events as Events
import Html.Keyed
import I18n
import Icons
import Markdown exposing (isSafeMarkdownLinkUrl)
import Msg exposing (Msg(..))
import Set
import State exposing (activeConversation, activeLang, activeTranslations, allModelCapabilities, canSwitchChat, conversationTitle, effectiveSearchServices, interactiveModelEntries, isAllowAllTools, isAnyConvPending, isApiKeyRequired, isBatchesEnabled, isBusy, serverCaps, sidebarBrandTitle)
import Types exposing (..)
import View.Batch exposing (viewDrawerBatches)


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
            , if caps.webFetch || caps.webSearch then
                let
                    ( pmodeLabel, pmodeTip ) =
                        case model.settings.privateMode of
                            "bookmarks" ->
                                ( t.privateModeBookmarksShort, t.privateModeBookmarksHint )

                            "no_web" ->
                                ( t.privateModeNoWebShort, t.privateModeNoWebHint )

                            _ ->
                                ( t.privateModeShort, t.privateModeOffHint )
                in
                viewToggleChip
                    { label = pmodeLabel
                    , title = pmodeTip
                    , active = model.settings.privateMode /= "off"
                    , icon = Icons.lock 14
                    , msg = TogglePrivateMode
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
            caps.webFetch || caps.webSearch || caps.pyodide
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
                    , if caps.webSearch && not (List.isEmpty caps.webSearchServices) then
                        let
                            servicesList =
                                effectiveSearchServices model

                            totalSvcs =
                                List.length servicesList

                            anyEnabled =
                                List.any .enabled servicesList

                            hasCustomPrefs =
                                not (List.isEmpty model.settings.webSearchServices)

                            kindLabel kind =
                                case kind of
                                    "api" ->
                                        t.webSearchServiceKindApi

                                    "http" ->
                                        t.webSearchServiceKindHttp

                                    _ ->
                                        t.webSearchServiceKindBrowser

                            viewServiceRow idx svc =
                                div
                                    [ Attr.classList
                                        [ ( "search-service-row", True )
                                        , ( "is-disabled", not svc.enabled )
                                        ]
                                    ]
                                    [ label [ Attr.class "search-service-toggle" ]
                                        [ input
                                            [ Attr.type_ "checkbox"
                                            , Attr.checked svc.enabled
                                            , Events.onClick (ToggleSearchService svc.id)
                                            ]
                                            []
                                        , span [ Attr.class "search-service-name" ]
                                            [ text
                                                (if String.isEmpty svc.label then
                                                    svc.id

                                                 else
                                                    svc.label
                                                )
                                            ]
                                        , span [ Attr.class "search-service-badge" ] [ text (kindLabel svc.kind) ]
                                        ]
                                    , div [ Attr.class "search-service-actions" ]
                                        [ button
                                            [ Attr.type_ "button"
                                            , Attr.class "search-service-move-btn"
                                            , Attr.disabled (idx <= 0)
                                            , Attr.attribute "aria-label" t.webSearchServiceMoveUp
                                            , Attr.title t.webSearchServiceMoveUp
                                            , Events.onClick (MoveSearchService svc.id -1)
                                            ]
                                            [ Icons.arrowUp 13 ]
                                        , button
                                            [ Attr.type_ "button"
                                            , Attr.class "search-service-move-btn"
                                            , Attr.disabled (idx >= totalSvcs - 1)
                                            , Attr.attribute "aria-label" t.webSearchServiceMoveDown
                                            , Attr.title t.webSearchServiceMoveDown
                                            , Events.onClick (MoveSearchService svc.id 1)
                                            ]
                                            [ Icons.arrowDown 13 ]
                                        ]
                                    ]
                        in
                        div [ Attr.class "field" ]
                            [ div [ Attr.class "field-header" ]
                                [ span [ Attr.class "field-label" ] [ text t.webSearchServicesLabel ]
                                , if hasCustomPrefs then
                                    button
                                        [ Attr.type_ "button"
                                        , Attr.class "search-services-reset-btn"
                                        , Events.onClick ResetSearchServices
                                        ]
                                        [ text t.webSearchServicesReset ]

                                  else
                                    text ""
                                , viewSettingHelpButton model "webSearchServices" t.webSearchServicesLabel
                                ]
                            , viewSettingHelpBox model "webSearchServices" t.helpWebSearchServices
                            , div [ Attr.class "search-services-list" ]
                                (List.indexedMap viewServiceRow servicesList)
                            , if not anyEnabled then
                                div [ Attr.class "search-services-note" ] [ text t.webSearchServicesAllDisabled ]

                              else
                                text ""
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
                            ]
                        , viewSettingHelpBox model "temperature" t.helpTemperature
                        , viewSettingHelpBox model "maxTokens" t.helpMaxTokens
                        ]
                    , let
                        trimmedBudget =
                            String.trim model.settings.thinkingBudget

                        presetOptions =
                            [ ( "", t.thinkingBudgetAuto )
                            , ( "128", "128" )
                            , ( "256", "256" )
                            , ( "512", "512" )
                            , ( "1024", "1024" )
                            , ( "2048", "2048" )
                            , ( "4096", "4096" )
                            ]

                        budgetOptions =
                            if not (String.isEmpty trimmedBudget) && not (List.any (\( v, _ ) -> v == trimmedBudget) presetOptions) then
                                presetOptions ++ [ ( trimmedBudget, trimmedBudget ) ]

                            else
                                presetOptions
                      in
                      div [ Attr.class "field" ]
                        [ div [ Attr.class "field-header" ]
                            [ label [ Attr.for "setting-thinking-budget" ] [ text t.thinkingBudget ]
                            , viewSettingHelpButton model "thinkingBudget" t.thinkingBudget
                            ]
                        , select
                            [ Attr.id "setting-thinking-budget"
                            , Attr.value trimmedBudget
                            , Events.onInput UpdateThinkingBudget
                            ]
                            (List.map
                                (\( val, lbl ) ->
                                    option
                                        [ Attr.value val
                                        , Attr.selected (trimmedBudget == val)
                                        ]
                                        [ text lbl ]
                                )
                                budgetOptions
                            )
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
