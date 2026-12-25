port module Main exposing (main)

import Browser
import Html exposing (Html, aside, button, code, details, div, footer, h1, h2, header, img, input, label, li, main_, p, pre, span, strong, summary, text, textarea, ul)
import Html.Attributes as Attr
import Html.Events as Events
import Http
import Json.Decode as Decode exposing (Decoder)
import Json.Encode as Encode



-- PORTS


port saveState : Encode.Value -> Cmd msg


port startStream : Encode.Value -> Cmd msg


port abortStream : () -> Cmd msg


port copyText : String -> Cmd msg


port scrollBottom : () -> Cmd msg


port onStreamEvent : (Encode.Value -> msg) -> Sub msg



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


type alias Flags =
    { savedState : Maybe PersistedState
    , nowMs : Int
    }


type alias PersistedState =
    { conversations : List Conversation
    , activeId : String
    , settings : Settings
    }


type alias Settings =
    { systemPrompt : String
    , enableThinking : Bool
    , temperature : String
    , maxTokens : String
    , apiKey : String
    }


type alias MessageStats =
    { promptTokens : Int
    , completionTokens : Int
    , elapsedMs : Int
    }


type Role
    = UserRole
    | AssistantRole


type alias ChatMessage =
    { id : Int
    , role : Role
    , content : String
    , reasoning : String
    , stats : Maybe MessageStats
    }


type alias Conversation =
    { id : String
    , title : String
    , messages : List ChatMessage
    }


type alias HealthInfo =
    { status : String
    , model : String
    , busy : Bool
    , queued : Int
    , maxContextLen : Int
    , chatTemplate : String
    , checkpoint : Bool
    }


type HealthState
    = HealthLoading
    | HealthOk HealthInfo
    | HealthError String


type alias Model =
    { conversations : List Conversation
    , activeId : String
    , nextMsgId : Int
    , nextConvSeq : Int
    , draft : String
    , settings : Settings
    , health : HealthState
    , streaming : Bool
    , errorBanner : Maybe String
    , statusNotice : Maybe String
    , sidebarOpen : Bool
    , settingsOpen : Bool
    , copiedBlockId : Maybe String
    }


defaultSettings : Settings
defaultSettings =
    { systemPrompt = "You are a helpful, concise assistant."
    , enableThinking = False
    , temperature = "0.7"
    , maxTokens = ""
    , apiKey = ""
    }


newConversation : String -> Conversation
newConversation convId =
    { id = convId
    , title = "New chat"
    , messages = []
    }


init : Decode.Value -> ( Model, Cmd Msg )
init rawFlags =
    let
        flags =
            Decode.decodeValue flagsDecoder rawFlags
                |> Result.withDefault { savedState = Nothing, nowMs = 1 }

        ( convs, activeId, settings ) =
            case flags.savedState of
                Just saved ->
                    if List.isEmpty saved.conversations then
                        let
                            first =
                                newConversation ("chat-" ++ String.fromInt flags.nowMs)
                        in
                        ( [ first ], first.id, saved.settings )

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
                        in
                        ( saved.conversations, validActive, saved.settings )

                Nothing ->
                    let
                        first =
                            newConversation ("chat-" ++ String.fromInt flags.nowMs)
                    in
                    ( [ first ], first.id, defaultSettings )

        maxMsgId =
            convs
                |> List.concatMap .messages
                |> List.map .id
                |> List.maximum
                |> Maybe.withDefault 0

        model =
            { conversations = convs
            , activeId = activeId
            , nextMsgId = maxMsgId + 1
            , nextConvSeq = flags.nowMs + 1
            , draft = ""
            , settings = settings
            , health = HealthLoading
            , streaming = False
            , errorBanner = Nothing
            , statusNotice = Nothing
            , sidebarOpen = False
            , settingsOpen = False
            , copiedBlockId = Nothing
            }
    in
    ( model, fetchHealth )



-- MESSAGES


type Msg
    = GotHealth (Result Http.Error HealthInfo)
    | RefreshHealth
    | UpdateDraft String
    | SendPrompt
    | SendStarter String
    | AbortGeneration
    | StreamEventReceived Decode.Value
    | NewChat
    | SelectChat String
    | DeleteChat String
    | ToggleSidebar
    | CloseSidebar
    | ToggleSettings
    | ToggleThinking
    | UpdateSystemPrompt String
    | UpdateTemperature String
    | UpdateMaxTokens String
    | UpdateApiKey String
    | ClearKvCache
    | GotClearKvCache (Result Http.Error ())
    | CopyCode String String
    | DismissError
    | NoOp



-- UPDATE


update : Msg -> Model -> ( Model, Cmd Msg )
update msg model =
    case msg of
        GotHealth (Ok info) ->
            ( { model | health = HealthOk info }, Cmd.none )

        GotHealth (Err _) ->
            ( { model | health = HealthError "Disconnected" }, Cmd.none )

        RefreshHealth ->
            ( model, fetchHealth )

        UpdateDraft val ->
            ( { model | draft = val }, Cmd.none )

        SendStarter promptText ->
            sendUserMessage promptText { model | draft = "" }

        SendPrompt ->
            sendUserMessage model.draft model

        AbortGeneration ->
            if model.streaming then
                ( model, abortStream () )

            else
                ( model, Cmd.none )

        StreamEventReceived rawVal ->
            case Decode.decodeValue streamEventDecoder rawVal of
                Ok (ReasoningChunk chunk) ->
                    let
                        updated =
                            appendToLastAssistant (\m -> { m | reasoning = m.reasoning ++ chunk }) model
                    in
                    ( updated, scrollBottom () )

                Ok (ContentChunk chunk) ->
                    let
                        updated =
                            appendToLastAssistant (\m -> { m | content = m.content ++ chunk }) model
                    in
                    ( updated, scrollBottom () )

                Ok (StreamDone stats) ->
                    let
                        updated =
                            model
                                |> appendToLastAssistant (\m -> { m | stats = Just stats })
                                |> (\m -> { m | streaming = False })
                    in
                    ( updated
                    , Cmd.batch [ persist updated, fetchHealth, scrollBottom () ]
                    )

                Ok (StreamAborted elapsedMs) ->
                    let
                        updated =
                            model
                                |> appendToLastAssistant
                                    (\m ->
                                        let
                                            existing =
                                                m.stats
                                                    |> Maybe.withDefault
                                                        { promptTokens = 0
                                                        , completionTokens = 0
                                                        , elapsedMs = elapsedMs
                                                        }
                                        in
                                        { m | stats = Just { existing | elapsedMs = elapsedMs } }
                                    )
                                |> (\m -> { m | streaming = False, statusNotice = Just "Generation stopped." })
                    in
                    ( updated
                    , Cmd.batch [ persist updated, fetchHealth ]
                    )

                Ok (StreamError errMsg) ->
                    let
                        updated =
                            { model
                                | streaming = False
                                , errorBanner = Just errMsg
                            }
                    in
                    ( updated, Cmd.batch [ persist updated, fetchHealth ] )

                Err _ ->
                    ( model, Cmd.none )

        NewChat ->
            if model.streaming then
                ( model, Cmd.none )

            else
                let
                    newId =
                        "chat-" ++ String.fromInt model.nextConvSeq

                    conv =
                        newConversation newId

                    updated =
                        { model
                            | conversations = conv :: model.conversations
                            , activeId = newId
                            , nextConvSeq = model.nextConvSeq + 1
                            , draft = ""
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                            , sidebarOpen = False
                        }
                in
                ( updated, persist updated )

        SelectChat cid ->
            if model.streaming then
                ( model, Cmd.none )

            else
                let
                    updated =
                        { model
                            | activeId = cid
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                            , sidebarOpen = False
                        }
                in
                ( updated, Cmd.batch [ persist updated, scrollBottom () ] )

        DeleteChat cid ->
            if model.streaming then
                ( model, Cmd.none )

            else
                let
                    remaining =
                        List.filter (\c -> c.id /= cid) model.conversations

                    ( nextConvs, nextActive, nextSeq ) =
                        case remaining of
                            [] ->
                                let
                                    fresh =
                                        newConversation ("chat-" ++ String.fromInt model.nextConvSeq)
                                in
                                ( [ fresh ], fresh.id, model.nextConvSeq + 1 )

                            first :: _ ->
                                let
                                    chosen =
                                        if model.activeId == cid then
                                            first.id

                                        else
                                            model.activeId
                                in
                                ( remaining, chosen, model.nextConvSeq )

                    updated =
                        { model
                            | conversations = nextConvs
                            , activeId = nextActive
                            , nextConvSeq = nextSeq
                        }
                in
                ( updated, persist updated )

        ToggleSidebar ->
            ( { model | sidebarOpen = not model.sidebarOpen }, Cmd.none )

        CloseSidebar ->
            ( { model | sidebarOpen = False }, Cmd.none )

        ToggleSettings ->
            ( { model | settingsOpen = not model.settingsOpen, statusNotice = Nothing }, Cmd.none )

        ToggleThinking ->
            let
                s =
                    model.settings

                updated =
                    { model | settings = { s | enableThinking = not s.enableThinking } }
            in
            ( updated, persist updated )

        UpdateSystemPrompt val ->
            let
                s =
                    model.settings

                updated =
                    { model | settings = { s | systemPrompt = val } }
            in
            ( updated, persist updated )

        UpdateTemperature val ->
            let
                s =
                    model.settings

                updated =
                    { model | settings = { s | temperature = val } }
            in
            ( updated, persist updated )

        UpdateMaxTokens val ->
            let
                s =
                    model.settings

                updated =
                    { model | settings = { s | maxTokens = val } }
            in
            ( updated, persist updated )

        UpdateApiKey val ->
            let
                s =
                    model.settings

                updated =
                    { model | settings = { s | apiKey = val } }
            in
            ( updated, persist updated )

        ClearKvCache ->
            ( { model | statusNotice = Just "Clearing NPU KV cache..." }
            , postClearKvCache model.settings.apiKey
            )

        GotClearKvCache (Ok ()) ->
            ( { model | statusNotice = Just "NPU KV cache cleared." }, fetchHealth )

        GotClearKvCache (Err _) ->
            ( { model | errorBanner = Just "Failed to clear NPU KV cache." }, Cmd.none )

        CopyCode blockId content ->
            ( { model | copiedBlockId = Just blockId }, copyText content )

        DismissError ->
            ( { model | errorBanner = Nothing }, Cmd.none )

        NoOp ->
            ( model, Cmd.none )


sendUserMessage : String -> Model -> ( Model, Cmd Msg )
sendUserMessage rawText model =
    let
        trimmed =
            String.trim rawText
    in
    if model.streaming || String.isEmpty trimmed then
        ( model, Cmd.none )

    else
        let
            userMsg =
                { id = model.nextMsgId
                , role = UserRole
                , content = trimmed
                , reasoning = ""
                , stats = Nothing
                }

            assistantMsg =
                { id = model.nextMsgId + 1
                , role = AssistantRole
                , content = ""
                , reasoning = ""
                , stats = Nothing
                }

            updatedConvs =
                List.map
                    (\conv ->
                        if conv.id == model.activeId then
                            let
                                newTitle =
                                    if List.isEmpty conv.messages then
                                        truncateTitle trimmed

                                    else
                                        conv.title
                            in
                            { conv
                                | title = newTitle
                                , messages = conv.messages ++ [ userMsg, assistantMsg ]
                            }

                        else
                            conv
                    )
                    model.conversations

            activeMessages =
                updatedConvs
                    |> List.filter (\c -> c.id == model.activeId)
                    |> List.head
                    |> Maybe.map .messages
                    |> Maybe.withDefault []
                    -- Exclude the empty assistant placeholder we just appended
                    |> List.filter (\m -> m.id /= assistantMsg.id)

            modelName =
                case model.health of
                    HealthOk h ->
                        h.model

                    _ ->
                        "rkllm"

            payload =
                encodeStreamRequest
                    { model = modelName
                    , settings = model.settings
                    , messages = activeMessages
                    }

            updatedModel =
                { model
                    | conversations = updatedConvs
                    , nextMsgId = model.nextMsgId + 2
                    , draft = ""
                    , streaming = True
                    , errorBanner = Nothing
                    , statusNotice = Nothing
                    , copiedBlockId = Nothing
                }
        in
        ( updatedModel
        , Cmd.batch [ persist updatedModel, startStream payload, scrollBottom () ]
        )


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



-- HTTP & PERSISTENCE


fetchHealth : Cmd Msg
fetchHealth =
    Http.get
        { url = "/health"
        , expect = Http.expectJson GotHealth healthDecoder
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
            [ ( "conversations", Encode.list encodeConversation model.conversations )
            , ( "activeId", Encode.string model.activeId )
            , ( "settings", encodeSettings model.settings )
            ]
        )



-- SUBSCRIPTIONS


subscriptions : Model -> Sub Msg
subscriptions _ =
    onStreamEvent StreamEventReceived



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
        conv =
            activeConversation model
    in
    div [ Attr.class "app" ]
        [ div
            [ Attr.classList [ ( "backdrop", True ), ( "open", model.sidebarOpen ) ]
            , Events.onClick CloseSidebar
            ]
            []
        , viewSidebar model
        , main_ [ Attr.class "main" ]
            [ viewTopbar model
            , viewMessages model conv
            , viewComposer model
            ]
        , if model.settingsOpen then
            viewSettingsModal model

          else
            text ""
        ]


viewSidebar : Model -> Html Msg
viewSidebar model =
    aside
        [ Attr.classList [ ( "sidebar", True ), ( "open", model.sidebarOpen ) ] ]
        [ div [ Attr.class "sidebar-header" ]
            [ div [ Attr.class "brand" ]
                [ img [ Attr.src "/icon.svg", Attr.alt "RKLLM" ] []
                , span [] [ text "RKLLM Chat" ]
                ]
            , button
                [ Attr.class "btn btn-primary"
                , Attr.disabled model.streaming
                , Events.onClick NewChat
                ]
                [ text "+ New" ]
            ]
        , div [ Attr.class "chat-list" ]
            (List.map (viewChatItem model) model.conversations)
        , div [ Attr.class "sidebar-footer" ]
            [ span [] [ text "Local-first PWA · History stays in browser" ]
            , case model.health of
                HealthOk h ->
                    span []
                        [ text
                            ("Ctx "
                                ++ String.fromInt h.maxContextLen
                                ++ " · "
                                ++ h.chatTemplate
                                ++ (if h.checkpoint then
                                        " · checkpoint"

                                    else
                                        ""
                                   )
                            )
                        ]

                HealthLoading ->
                    span [] [ text "Connecting to RKLLM..." ]

                HealthError err ->
                    span [] [ text err ]
            ]
        ]


viewChatItem : Model -> Conversation -> Html Msg
viewChatItem model conv =
    div
        [ Attr.classList
            [ ( "chat-item", True )
            , ( "active", conv.id == model.activeId )
            ]
        ]
        [ button
            [ Attr.class "chat-item-title"
            , Attr.style "background" "transparent"
            , Attr.style "border" "none"
            , Attr.style "color" "inherit"
            , Attr.style "text-align" "left"
            , Attr.style "padding" "0"
            , Attr.style "cursor" "pointer"
            , Attr.style "font" "inherit"
            , Attr.disabled model.streaming
            , Events.onClick (SelectChat conv.id)
            ]
            [ text conv.title ]
        , button
            [ Attr.class "chat-item-del"
            , Attr.title "Delete chat"
            , Attr.disabled model.streaming
            , Events.onClick (DeleteChat conv.id)
            ]
            [ text "×" ]
        ]


viewTopbar : Model -> Html Msg
viewTopbar model =
    let
        ( dotClass, pillLabel ) =
            case model.health of
                HealthLoading ->
                    ( "status-dot", "Connecting..." )

                HealthError _ ->
                    ( "status-dot err", "Server offline" )

                HealthOk h ->
                    let
                        busySuffix =
                            if h.queued > 0 then
                                " (" ++ String.fromInt h.queued ++ " queued)"

                            else if h.busy || model.streaming then
                                " · busy"

                            else
                                ""
                    in
                    ( if h.busy || model.streaming then
                        "status-dot busy"

                      else
                        "status-dot ok"
                    , h.model ++ busySuffix
                    )
    in
    header [ Attr.class "topbar" ]
        [ div [ Attr.class "topbar-left" ]
            [ button
                [ Attr.class "btn menu-btn"
                , Attr.attribute "aria-label" "Open chats"
                , Events.onClick ToggleSidebar
                ]
                [ text "☰" ]
            , div
                [ Attr.class "model-pill"
                , Attr.title "Click to refresh server status"
                , Events.onClick RefreshHealth
                , Attr.style "cursor" "pointer"
                ]
                [ span [ Attr.class dotClass ] []
                , span [ Attr.class "model-pill-name" ] [ text pillLabel ]
                ]
            ]
        , div [ Attr.class "topbar-right" ]
            [ button
                [ Attr.class "btn"
                , Attr.disabled model.streaming
                , Events.onClick NewChat
                ]
                [ text "New" ]
            , button
                [ Attr.class "btn"
                , Events.onClick ToggleSettings
                ]
                [ text "Settings" ]
            ]
        ]


viewMessages : Model -> Conversation -> Html Msg
viewMessages model conv =
    div [ Attr.class "messages", Attr.id "messages-scroll" ]
        [ case model.errorBanner of
            Just err ->
                div [ Attr.class "error-banner" ]
                    [ text ("Error: " ++ err ++ " ")
                    , button
                        [ Attr.class "code-copy"
                        , Attr.style "margin-left" "8px"
                        , Events.onClick DismissError
                        ]
                        [ text "Dismiss" ]
                    ]

            Nothing ->
                text ""
        , if List.isEmpty conv.messages then
            viewEmptyState model

          else
            let
                total =
                    List.length conv.messages
            in
            div [ Attr.class "messages-inner" ]
                (List.indexedMap
                    (\idx m ->
                        viewMessage
                            model.copiedBlockId
                            (model.streaming && idx == total - 1)
                            m
                    )
                    conv.messages
                )
        ]


viewEmptyState : Model -> Html Msg
viewEmptyState model =
    let
        modelTitle =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "RKLLM Runtime v2.0.0"

        chips =
            case model.health of
                HealthOk h ->
                    [ span [ Attr.class "chip" ] [ text ("Context: " ++ String.fromInt h.maxContextLen) ]
                    , span [ Attr.class "chip" ] [ text ("Template: " ++ h.chatTemplate) ]
                    , span [ Attr.class "chip" ]
                        [ text
                            (if h.checkpoint then
                                "Prefix checkpoints: ON"

                             else
                                "Stateless KV clear"
                            )
                        ]
                    ]

                _ ->
                    []
    in
    div [ Attr.class "empty-state" ]
        [ img [ Attr.src "/icon.svg", Attr.alt "RKLLM", Attr.style "width" "56px", Attr.style "height" "56px" ] []
        , h1 [] [ text modelTitle ]
        , p [] [ text "Private on-device chat running over your tailnet. Conversations are stored only in this browser." ]
        , div [ Attr.class "meta-chips" ] chips
        , div [ Attr.class "starters" ]
            [ starterButton "Explain how RK3588 unified RAM works with the NPU."
            , starterButton "Write a concise bash script to check free RAM and NPU load."
            , starterButton "Review a Python function for edge cases and bugs."
            ]
        ]


starterButton : String -> Html Msg
starterButton promptText =
    button
        [ Attr.class "starter"
        , Events.onClick (SendStarter promptText)
        ]
        [ text promptText ]


viewMessage : Maybe String -> Bool -> ChatMessage -> Html Msg
viewMessage copiedBlockId isActiveStream message =
    case message.role of
        UserRole ->
            div [ Attr.class "msg user" ]
                [ span [ Attr.class "msg-role" ] [ text "You" ]
                , div [ Attr.class "bubble" ] [ text message.content ]
                ]

        AssistantRole ->
            div [ Attr.class "msg assistant" ]
                [ span [ Attr.class "msg-role" ] [ text "Assistant" ]
                , div [ Attr.class "bubble" ]
                    [ if not (String.isEmpty message.reasoning) then
                        let
                            thinkingOpen =
                                isActiveStream && String.isEmpty message.content

                            detailsAttrs =
                                if thinkingOpen then
                                    [ Attr.class "thinking-box", Attr.attribute "open" "open" ]

                                else
                                    [ Attr.class "thinking-box" ]
                        in
                        details detailsAttrs
                            [ summary []
                                [ text
                                    (if thinkingOpen then
                                        "Thinking…"

                                     else
                                        "Reasoning"
                                    )
                                ]
                            , div [ Attr.class "thinking-content" ] [ text message.reasoning ]
                            ]

                      else
                        text ""
                    , div []
                        (renderMarkdown
                            ("m" ++ String.fromInt message.id)
                            copiedBlockId
                            message.content
                            ++ (if isActiveStream then
                                    [ span [ Attr.class "cursor" ] [] ]

                                else
                                    []
                               )
                        )
                    ]
                , case message.stats of
                    Just st ->
                        viewStats st

                    Nothing ->
                        text ""
                ]


viewStats : MessageStats -> Html Msg
viewStats st =
    let
        secs =
            toFloat st.elapsedMs / 1000.0

        tpsText =
            if st.completionTokens > 0 && secs > 0 then
                " · " ++ formatOneDecimal (toFloat st.completionTokens / secs) ++ " tok/s"

            else
                ""

        toksText =
            if st.promptTokens > 0 || st.completionTokens > 0 then
                String.fromInt st.promptTokens
                    ++ " prompt · "
                    ++ String.fromInt st.completionTokens
                    ++ " gen"
                    ++ tpsText

            else
                formatOneDecimal secs ++ "s"
    in
    div [ Attr.class "msg-stats" ]
        [ span [] [ text toksText ] ]


formatOneDecimal : Float -> String
formatOneDecimal value =
    let
        tenths =
            round (value * 10)

        whole =
            tenths // 10

        frac =
            modBy 10 (abs tenths)
    in
    String.fromInt whole ++ "." ++ String.fromInt frac


viewComposer : Model -> Html Msg
viewComposer model =
    footer [ Attr.class "composer-wrap" ]
        [ div [ Attr.class "composer" ]
            [ textarea
                [ Attr.placeholder "Message RKLLM… (Enter to send, Shift+Enter for newline)"
                , Attr.rows 1
                , Attr.value model.draft
                , Attr.disabled model.streaming
                , Events.onInput UpdateDraft
                , onEnterSend SendPrompt
                ]
                []
            , if model.streaming then
                button
                    [ Attr.class "btn btn-danger"
                    , Events.onClick AbortGeneration
                    ]
                    [ text "Stop" ]

              else
                button
                    [ Attr.class "btn btn-primary"
                    , Attr.disabled (String.isEmpty (String.trim model.draft))
                    , Events.onClick SendPrompt
                    ]
                    [ text "Send" ]
            ]
        , div [ Attr.class "composer-meta" ]
            [ label [ Attr.class "toggle-pill" ]
                [ input
                    [ Attr.type_ "checkbox"
                    , Attr.checked model.settings.enableThinking
                    , Events.onClick ToggleThinking
                    ]
                    []
                , span [] [ text "Thinking mode" ]
                ]
            , span []
                [ text
                    (case model.statusNotice of
                        Just note ->
                            note

                        Nothing ->
                            if model.streaming then
                                "Streaming from NPU…"

                            else
                                "Single-worker FIFO NPU queue"
                    )
                ]
            ]
        ]


onEnterSend : Msg -> Html.Attribute Msg
onEnterSend msg =
    Events.preventDefaultOn "keydown"
        (Decode.map2
            (\key shift ->
                if key == "Enter" && not shift then
                    ( msg, True )

                else
                    ( NoOp, False )
            )
            (Decode.field "key" Decode.string)
            (Decode.field "shiftKey" Decode.bool)
        )


viewSettingsModal : Model -> Html Msg
viewSettingsModal model =
    div
        [ Attr.class "modal-overlay"
        , Events.onClick ToggleSettings
        ]
        [ div
            [ Attr.class "modal"
            , Events.stopPropagationOn "click" (Decode.succeed ( NoOp, True ))
            ]
            [ div [ Attr.class "modal-header" ]
                [ h2 [] [ text "Settings" ]
                , button [ Attr.class "btn", Events.onClick ToggleSettings ] [ text "Close" ]
                ]
            , div [ Attr.class "field" ]
                [ label [] [ text "System Prompt" ]
                , textarea
                    [ Attr.rows 3
                    , Attr.value model.settings.systemPrompt
                    , Events.onInput UpdateSystemPrompt
                    ]
                    []
                ]
            , div [ Attr.class "field-row" ]
                [ div [ Attr.class "field" ]
                    [ label [] [ text "Temperature" ]
                    , input
                        [ Attr.type_ "number"
                        , Attr.step "0.1"
                        , Attr.min "0"
                        , Attr.max "2"
                        , Attr.value model.settings.temperature
                        , Events.onInput UpdateTemperature
                        ]
                        []
                    ]
                , div [ Attr.class "field" ]
                    [ label [] [ text "Max Tokens (blank = auto)" ]
                    , input
                        [ Attr.type_ "number"
                        , Attr.min "1"
                        , Attr.placeholder "Auto"
                        , Attr.value model.settings.maxTokens
                        , Events.onInput UpdateMaxTokens
                        ]
                        []
                    ]
                ]
            , div [ Attr.class "field" ]
                [ label [] [ text "Bearer API Key (optional)" ]
                , input
                    [ Attr.type_ "password"
                    , Attr.placeholder "Leave blank unless --api-key is set"
                    , Attr.value model.settings.apiKey
                    , Events.onInput UpdateApiKey
                    ]
                    []
                ]
            , div [ Attr.class "modal-actions" ]
                [ button
                    [ Attr.class "btn"
                    , Attr.disabled model.streaming
                    , Events.onClick ClearKvCache
                    ]
                    [ text "Clear NPU KV Cache" ]
                , button
                    [ Attr.class "btn btn-primary"
                    , Events.onClick ToggleSettings
                    ]
                    [ text "Done" ]
                ]
            ]
        ]



-- LIGHTWEIGHT PURE-ELM MARKDOWN RENDERER


type Block
    = CodeBlock String String
    | BulletList (List String)
    | Paragraph String


renderMarkdown : String -> Maybe String -> String -> List (Html Msg)
renderMarkdown prefix copiedBlockId raw =
    if String.isEmpty raw then
        []

    else
        raw
            |> parseBlocks
            |> List.indexedMap (viewBlock prefix copiedBlockId)


parseBlocks : String -> List Block
parseBlocks raw =
    let
        lines =
            String.split "\n" raw
    in
    parseLines lines Nothing [] []


parseLines : List String -> Maybe ( String, List String ) -> List String -> List Block -> List Block
parseLines remaining inCode accLines accBlocks =
    case remaining of
        [] ->
            case inCode of
                Just ( lang, codeLines ) ->
                    List.reverse (CodeBlock lang (String.join "\n" (List.reverse codeLines)) :: flushText accLines accBlocks)

                Nothing ->
                    List.reverse (flushText accLines accBlocks)

        line :: rest ->
            let
                trimmed =
                    String.trim line
            in
            case inCode of
                Just ( lang, codeLines ) ->
                    if String.startsWith "```" trimmed then
                        let
                            block =
                                CodeBlock lang (String.join "\n" (List.reverse codeLines))
                        in
                        parseLines rest Nothing [] (block :: accBlocks)

                    else
                        parseLines rest (Just ( lang, line :: codeLines )) accLines accBlocks

                Nothing ->
                    if String.startsWith "```" trimmed then
                        let
                            lang =
                                String.dropLeft 3 trimmed |> String.trim

                            flushed =
                                flushText accLines accBlocks
                        in
                        parseLines rest (Just ( lang, [] )) [] flushed

                    else if String.isEmpty trimmed then
                        parseLines rest Nothing [] (flushText accLines accBlocks)

                    else
                        parseLines rest Nothing (line :: accLines) accBlocks


flushText : List String -> List Block -> List Block
flushText revLines accBlocks =
    case List.reverse revLines of
        [] ->
            accBlocks

        lines ->
            let
                isBullet l =
                    let
                        t =
                            String.trimLeft l
                    in
                    String.startsWith "- " t || String.startsWith "* " t
            in
            if List.all isBullet lines then
                let
                    items =
                        List.map
                            (\l -> String.trimLeft l |> String.dropLeft 2)
                            lines
                in
                BulletList items :: accBlocks

            else
                Paragraph (String.join "\n" lines) :: accBlocks


viewBlock : String -> Maybe String -> Int -> Block -> Html Msg
viewBlock prefix copiedBlockId idx block =
    case block of
        CodeBlock lang content ->
            let
                blockId =
                    prefix ++ "-c" ++ String.fromInt idx

                labelText =
                    if String.isEmpty lang then
                        "code"

                    else
                        lang

                btnLabel =
                    if copiedBlockId == Just blockId then
                        "Copied"

                    else
                        "Copy"
            in
            div [ Attr.class "code-block" ]
                [ div [ Attr.class "code-header" ]
                    [ span [] [ text labelText ]
                    , button
                        [ Attr.class "code-copy"
                        , Events.onClick (CopyCode blockId content)
                        ]
                        [ text btnLabel ]
                    ]
                , pre [] [ code [] [ text content ] ]
                ]

        BulletList items ->
            ul [ Attr.class "md-ul" ]
                (List.map (\item -> li [] (renderInline item)) items)

        Paragraph content ->
            p [ Attr.class "md-p" ] (renderInline content)


renderInline : String -> List (Html Msg)
renderInline str =
    -- Split by inline code backticks first, then bold **text** outside code spans.
    str
        |> String.split "`"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ code [ Attr.class "inline-code" ] [ text segment ] ]

                else
                    renderBold segment
            )
        |> List.concat


renderBold : String -> List (Html Msg)
renderBold str =
    str
        |> String.split "**"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    strong [] [ text segment ]

                else
                    text segment
            )



-- JSON ENCODERS & DECODERS


flagsDecoder : Decoder Flags
flagsDecoder =
    Decode.map2 Flags
        (Decode.field "savedState" (Decode.nullable persistedStateDecoder))
        (Decode.field "nowMs" Decode.int)


persistedStateDecoder : Decoder PersistedState
persistedStateDecoder =
    Decode.map3 PersistedState
        (Decode.field "conversations" (Decode.list conversationDecoder))
        (Decode.field "activeId" Decode.string)
        (Decode.field "settings" settingsDecoder)


settingsDecoder : Decoder Settings
settingsDecoder =
    Decode.map5 Settings
        (Decode.field "systemPrompt" Decode.string)
        (Decode.field "enableThinking" Decode.bool)
        (Decode.field "temperature" Decode.string)
        (Decode.field "maxTokens" Decode.string)
        (Decode.field "apiKey" Decode.string)


conversationDecoder : Decoder Conversation
conversationDecoder =
    Decode.map3 Conversation
        (Decode.field "id" Decode.string)
        (Decode.field "title" Decode.string)
        (Decode.field "messages" (Decode.list messageDecoder))


messageDecoder : Decoder ChatMessage
messageDecoder =
    Decode.map5 ChatMessage
        (Decode.field "id" Decode.int)
        (Decode.field "role" roleDecoder)
        (Decode.field "content" Decode.string)
        (Decode.field "reasoning" Decode.string)
        (Decode.field "stats" (Decode.nullable statsDecoder))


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

                    _ ->
                        Decode.fail ("Unknown role: " ++ s)
            )


statsDecoder : Decoder MessageStats
statsDecoder =
    Decode.map3 MessageStats
        (Decode.field "promptTokens" Decode.int)
        (Decode.field "completionTokens" Decode.int)
        (Decode.field "elapsedMs" Decode.int)


healthDecoder : Decoder HealthInfo
healthDecoder =
    Decode.map7 HealthInfo
        (Decode.field "status" Decode.string)
        (Decode.field "model" Decode.string)
        (Decode.field "busy" Decode.bool)
        (Decode.field "queued" Decode.int)
        (Decode.field "max_context_len" Decode.int)
        (Decode.field "chat_template" Decode.string)
        (Decode.field "checkpoint" Decode.bool)


type StreamEvent
    = ReasoningChunk String
    | ContentChunk String
    | StreamDone MessageStats
    | StreamAborted Int
    | StreamError String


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

                    "done" ->
                        Decode.map StreamDone statsDecoder

                    "aborted" ->
                        Decode.map StreamAborted (Decode.field "elapsedMs" Decode.int)

                    "error" ->
                        Decode.map StreamError (Decode.field "message" Decode.string)

                    _ ->
                        Decode.fail ("Unknown stream event: " ++ kind)
            )


encodeSettings : Settings -> Encode.Value
encodeSettings s =
    Encode.object
        [ ( "systemPrompt", Encode.string s.systemPrompt )
        , ( "enableThinking", Encode.bool s.enableThinking )
        , ( "temperature", Encode.string s.temperature )
        , ( "maxTokens", Encode.string s.maxTokens )
        , ( "apiKey", Encode.string s.apiKey )
        ]


encodeConversation : Conversation -> Encode.Value
encodeConversation c =
    Encode.object
        [ ( "id", Encode.string c.id )
        , ( "title", Encode.string c.title )
        , ( "messages", Encode.list encodeMessage c.messages )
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
                )
          )
        , ( "content", Encode.string m.content )
        , ( "reasoning", Encode.string m.reasoning )
        , ( "stats"
          , case m.stats of
                Just st ->
                    Encode.object
                        [ ( "promptTokens", Encode.int st.promptTokens )
                        , ( "completionTokens", Encode.int st.completionTokens )
                        , ( "elapsedMs", Encode.int st.elapsedMs )
                        ]

                Nothing ->
                    Encode.null
          )
        ]


encodeStreamRequest :
    { model : String
    , settings : Settings
    , messages : List ChatMessage
    }
    -> Encode.Value
encodeStreamRequest req =
    let
        systemMessages =
            if String.isEmpty (String.trim req.settings.systemPrompt) then
                []

            else
                [ Encode.object
                    [ ( "role", Encode.string "system" )
                    , ( "content", Encode.string (String.trim req.settings.systemPrompt) )
                    ]
                ]

        historyMessages =
            List.map
                (\m ->
                    Encode.object
                        [ ( "role"
                          , Encode.string
                                (case m.role of
                                    UserRole ->
                                        "user"

                                    AssistantRole ->
                                        "assistant"
                                )
                          )
                        , ( "content", Encode.string m.content )
                        ]
                )
                req.messages

        temp =
            String.toFloat req.settings.temperature
                |> Maybe.withDefault 0.7

        maxToks =
            String.toInt (String.trim req.settings.maxTokens)
                |> Maybe.withDefault 0
    in
    Encode.object
        [ ( "model", Encode.string req.model )
        , ( "apiKey", Encode.string req.settings.apiKey )
        , ( "temperature", Encode.float temp )
        , ( "maxTokens", Encode.int maxToks )
        , ( "enableThinking", Encode.bool req.settings.enableThinking )
        , ( "messages", Encode.list identity (systemMessages ++ historyMessages) )
        ]
