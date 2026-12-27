port module Main exposing (main)

import Browser
import Html exposing (Html, a, aside, button, code, details, div, footer, h1, header, img, input, label, li, main_, option, p, pre, select, span, strong, summary, text, textarea, ul)
import Html.Attributes as Attr
import Html.Events as Events
import Html.Keyed
import Http
import Icons
import Json.Decode as Decode exposing (Decoder)
import Json.Encode as Encode



-- PORTS


port saveState : Encode.Value -> Cmd msg


port startStream : Encode.Value -> Cmd msg


port abortStream : () -> Cmd msg


port submitAsyncJob : Encode.Value -> Cmd msg


port attachJob : Encode.Value -> Cmd msg


port cancelJob : Encode.Value -> Cmd msg


port abortTool : () -> Cmd msg


port resetPythonSandbox : () -> Cmd msg


port executeTool : Encode.Value -> Cmd msg


port pickFiles : () -> Cmd msg


port pickPhotos : () -> Cmd msg


port removeBinaryFile : String -> Cmd msg


port copyText : String -> Cmd msg


port downloadTranscript : Encode.Value -> Cmd msg


port scrollBottom : () -> Cmd msg


port fetchPyodideAvailable : String -> Cmd msg


port onStreamEvent : (Encode.Value -> msg) -> Sub msg


port onJobEvent : (Encode.Value -> msg) -> Sub msg


port onHealthUpdate : (Encode.Value -> msg) -> Sub msg


port onPyodideAvailable : (Encode.Value -> msg) -> Sub msg


port onReconnect : (() -> msg) -> Sub msg


port onToolResult : (Encode.Value -> msg) -> Sub msg


port onFilesAttached : (Encode.Value -> msg) -> Sub msg


port onPhotosAttached : (Encode.Value -> msg) -> Sub msg


port onFilesSkipped : (Encode.Value -> msg) -> Sub msg


port onSwipeDelete : (String -> msg) -> Sub msg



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


maxToolRounds : Int
maxToolRounds =
    5


type alias Flags =
    { savedState : Maybe PersistedState
    , nowMs : Int
    }


type alias PersistedState =
    { conversations : List Conversation
    , activeId : String
    , settings : Settings
    , openTabIds : List String
    }


type alias Settings =
    { systemPrompt : String
    , enableThinking : Bool
    , temperature : String
    , maxTokens : String
    , apiKey : String
    , enableWebFetch : Bool
    , enableJsSandbox : Bool
    , enablePySandbox : Bool
    , confirmWebFetch : Bool
    , autoTrimContext : Bool
    , theme : String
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
    }


type alias MessageStats =
    { promptTokens : Int
    , cachedTokens : Int
    , completionTokens : Int
    , elapsedMs : Int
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
    , images : List String
    , generatedFiles : List GeneratedFile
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


type alias HealthInfo =
    { status : String
    , model : String
    , models : List String
    , switchingTo : Maybe String
    , busy : Bool
    , queued : Int
    , queue : QueueInfo
    , asyncJobs : Bool
    , maxContextLen : Int
    , chatTemplate : String
    , checkpoint : Bool
    , offline : Bool
    , webFetch : Bool
    , quickjs : Bool
    , pyodide : Bool
    , pyodideCacheMode : String
    , docs : Bool
    , vision : Bool
    , webuiTitle : String
    }


type HealthState
    = HealthLoading
    | HealthOk HealthInfo
    | HealthError String


type alias PendingApproval =
    { call : ToolCall
    , url : String
    }


type DrawerTab
    = ChatsTab
    | SettingsTab


type alias DeletedChatUndo =
    { conversation : Conversation
    , index : Int
    , wasActive : Bool
    , replacedPlaceholderId : Maybe String
    }


type alias Model =
    { conversations : List Conversation
    , activeId : String
    , openTabIds : List String
    , nextMsgId : Int
    , nextConvSeq : Int
    , draft : String
    , settings : Settings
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
    , editingQueuedId : Maybe Int
    , editingQueuedText : String
    , forceNextPrompt : Bool
    , errorBanner : Maybe String
    , statusNotice : Maybe String
    , lastDeletedChat : Maybe DeletedChatUndo
    , sidebarOpen : Bool
    , queuePanelOpen : Bool
    , drawerTab : DrawerTab
    , copiedBlockId : Maybe String
    }


defaultSettings : Settings
defaultSettings =
    { systemPrompt = "You are a helpful, concise assistant."
    , enableThinking = False
    , temperature = ""
    , maxTokens = ""
    , apiKey = ""
    , enableWebFetch = False
    , enableJsSandbox = False
    , enablePySandbox = False
    , confirmWebFetch = True
    , autoTrimContext = True
    , theme = "auto"
    }


newConversation : String -> Conversation
newConversation convId =
    { id = convId
    , title = "New chat"
    , messages = []
    , pendingJob = Nothing
    , queuedPrompts = []
    }


init : Decode.Value -> ( Model, Cmd Msg )
init rawFlags =
    let
        flags =
            Decode.decodeValue flagsDecoder rawFlags
                |> Result.withDefault { savedState = Nothing, nowMs = 1 }

        initState =
            case flags.savedState of
                Just saved ->
                    if List.isEmpty saved.conversations then
                        let
                            first =
                                newConversation ("chat-" ++ String.fromInt flags.nowMs)
                        in
                        { conversations = [ first ], activeId = first.id, openTabIds = [ first.id ], settings = saved.settings }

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

                            existingIds =
                                List.map .id saved.conversations

                            validOpenTabs =
                                saved.openTabIds
                                    |> List.filter (\tid -> List.member tid existingIds)

                            finalOpenTabs =
                                if List.isEmpty validOpenTabs then
                                    [ validActive ]

                                else if List.member validActive validOpenTabs then
                                    validOpenTabs

                                else
                                    validOpenTabs ++ [ validActive ]
                        in
                        { conversations = saved.conversations, activeId = validActive, openTabIds = finalOpenTabs, settings = saved.settings }

                Nothing ->
                    let
                        first =
                            newConversation ("chat-" ++ String.fromInt flags.nowMs)
                    in
                    { conversations = [ first ], activeId = first.id, openTabIds = [ first.id ], settings = defaultSettings }

        maxMsgId =
            max
                (initState.conversations
                    |> List.concatMap .messages
                    |> List.map .id
                    |> List.maximum
                    |> Maybe.withDefault 0
                )
                (initState.conversations
                    |> List.concatMap .queuedPrompts
                    |> List.map .id
                    |> List.maximum
                    |> Maybe.withDefault 0
                )

        model =
            { conversations = initState.conversations
            , activeId = initState.activeId
            , openTabIds = initState.openTabIds
            , nextMsgId = maxMsgId + 1
            , nextConvSeq = flags.nowMs + 1
            , draft = ""
            , settings = initState.settings
            , health = HealthLoading
            , pyodidePackages = Nothing
            , switchingModel = Nothing
            , streaming = False
            , runningTool = Nothing
            , toolQueue = []
            , pendingApproval = Nothing
            , toolRound = 0
            , lastToolError = Nothing
            , consecutiveSameToolError = 0
            , lastUserPrompt = ""
            , attachedFiles = []
            , pendingPhotos = []
            , editingQueuedId = Nothing
            , editingQueuedText = ""
            , forceNextPrompt = False
            , errorBanner = Nothing
            , statusNotice = Nothing
            , lastDeletedChat = Nothing
            , sidebarOpen = False
            , queuePanelOpen = False
            , drawerTab = ChatsTab
            , copiedBlockId = Nothing
            }

        reattachCmds =
            attachPendingJobsCmd model
    in
    ( model, Cmd.batch (fetchHealth :: reattachCmds) )



-- MESSAGES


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
    | SendStarter String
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
    | NewChat
    | SelectChat String
    | CloseChatTab String
    | DeleteChat String
    | UndoDeleteChat
    | DismissUndoDelete
    | ToggleSidebar
    | CloseSidebar
    | SelectDrawerTab DrawerTab
    | ToggleThinking
    | ToggleWebFetch
    | ToggleJsSandbox
    | TogglePySandbox
    | ToggleConfirmWebFetch
    | ToggleAutoTrimContext
    | ToggleAllowAllTools
    | TrimConversationContext
    | UpdateSystemPrompt String
    | UpdateTemperature String
    | UpdateMaxTokens String
    | UpdateApiKey String
    | UpdateTheme String
    | ClearKvCache
    | GotClearKvCache (Result Http.Error ())
    | CopyCode String String
    | DownloadTranscript String
    | DismissError
    | DismissNotice
    | NoOp



-- UPDATE


activePendingJob : Model -> Maybe PendingJob
activePendingJob model =
    (activeConversation model).pendingJob


isBusy : Model -> Bool
isBusy model =
    model.streaming
        || activePendingJob model /= Nothing
        || model.runningTool /= Nothing
        || model.pendingApproval /= Nothing
        || model.switchingModel /= Nothing


canSwitchChat : Model -> Bool
canSwitchChat model =
    not model.streaming
        && model.runningTool == Nothing
        && model.pendingApproval == Nothing
        && model.switchingModel == Nothing


isAnyConvPending : Model -> Bool
isAnyConvPending model =
    List.any (\c -> c.pendingJob /= Nothing) model.conversations


attachPendingJobsCmd : Model -> List (Cmd Msg)
attachPendingJobsCmd model =
    model.conversations
        |> List.filterMap
            (\conv ->
                case conv.pendingJob of
                    Just pj ->
                        if String.isEmpty pj.jobId then
                            Nothing

                        else
                            Just
                                (attachJob
                                    (Encode.object
                                        [ ( "convId", Encode.string conv.id )
                                        , ( "messageId", Encode.int pj.messageId )
                                        , ( "jobId", Encode.string pj.jobId )
                                        , ( "afterSeq", Encode.int pj.seq )
                                        , ( "apiKey", Encode.string model.settings.apiKey )
                                        ]
                                    )
                                )

                    Nothing ->
                        Nothing
            )


update : Msg -> Model -> ( Model, Cmd Msg )
update msg model =
    case msg of
        GotHealth (Ok info) ->
            let
                pyCmd =
                    if info.pyodide && model.pyodidePackages == Nothing then
                        fetchPyodideAvailable model.settings.apiKey

                    else
                        Cmd.none
            in
            ( { model | health = HealthOk info }, pyCmd )

        GotHealth (Err _) ->
            ( { model | health = HealthError "Disconnected" }, Cmd.none )

        GotPyodideAvailable rawVal ->
            case Decode.decodeValue pyodideAvailableDecoder rawVal of
                Ok pkgs ->
                    ( { model | pyodidePackages = Just pkgs }, Cmd.none )

                Err _ ->
                    ( model, Cmd.none )

        HealthPolled rawVal ->
            case Decode.decodeValue healthPollDecoder rawVal of
                Ok (Just info) ->
                    let
                        pyCmd =
                            if info.pyodide && model.pyodidePackages == Nothing then
                                fetchPyodideAvailable model.settings.apiKey

                            else
                                Cmd.none
                    in
                    ( { model | health = HealthOk info }, pyCmd )

                Ok Nothing ->
                    ( { model | health = HealthError "Offline" }, Cmd.none )

                Err _ ->
                    ( model, Cmd.none )

        BrowserReconnected ->
            ( model, Cmd.batch (fetchHealth :: attachPendingJobsCmd model) )

        RefreshHealth ->
            ( model, Cmd.batch (fetchHealth :: attachPendingJobsCmd model) )

        ToggleQueuePanel ->
            ( { model | queuePanelOpen = not model.queuePanelOpen }, fetchHealth )

        CloseQueuePanel ->
            ( { model | queuePanelOpen = False }, Cmd.none )

        SelectModel targetModel ->
            let
                currentModel =
                    case model.health of
                        HealthOk h ->
                            h.model

                        _ ->
                            ""
            in
            if isBusy model || String.isEmpty (String.trim targetModel) || targetModel == currentModel then
                ( model, Cmd.none )

            else
                ( { model
                    | switchingModel = Just targetModel
                    , errorBanner = Nothing
                    , statusNotice = Just ("Loading " ++ targetModel ++ " on NPU…")
                  }
                , postSelectModel model.settings.apiKey targetModel
                )

        GotSwitchModel (Ok info) ->
            let
                nextPhotos =
                    if info.vision then
                        model.pendingPhotos

                    else
                        []
            in
            ( { model
                | health = HealthOk info
                , switchingModel = Nothing
                , pendingPhotos = nextPhotos
                , errorBanner = Nothing
                , statusNotice = Just ("Switched to " ++ info.model ++ ".")
              }
            , Cmd.none
            )

        GotSwitchModel (Err _) ->
            ( { model
                | switchingModel = Nothing
                , errorBanner = Just "Failed to switch NPU model. Check API key or server logs."
                , statusNotice = Nothing
              }
            , fetchHealth
            )

        UpdateDraft val ->
            ( { model | draft = val }, Cmd.none )

        SendStarter promptText ->
            sendUserMessage promptText { model | draft = "" }

        SendPrompt ->
            sendUserMessage model.draft model

        AbortGeneration ->
            let
                baseModel =
                    { model | forceNextPrompt = False }
            in
            case activePendingJob baseModel of
                Just pj ->
                    if String.isEmpty pj.jobId then
                        let
                            cleared =
                                setConvPendingJob baseModel.activeId Nothing baseModel
                                    |> (\m ->
                                            { m
                                                | toolQueue = []
                                                , pendingApproval = Nothing
                                                , statusNotice = Just "Cancelled."
                                            }
                                       )
                        in
                        ( cleared, persist cleared )

                    else
                        ( { baseModel
                            | toolQueue = []
                            , pendingApproval = Nothing
                            , statusNotice = Just "Cancelling job…"
                          }
                        , cancelJob
                            (Encode.object
                                [ ( "convId", Encode.string baseModel.activeId )
                                , ( "messageId", Encode.int pj.messageId )
                                , ( "jobId", Encode.string pj.jobId )
                                , ( "apiKey", Encode.string baseModel.settings.apiKey )
                                ]
                            )
                        )

                Nothing ->
                    if baseModel.streaming then
                        ( { baseModel
                            | toolQueue = []
                            , pendingApproval = Nothing
                          }
                        , abortStream ()
                        )

                    else if baseModel.runningTool /= Nothing then
                        ( { baseModel
                            | runningTool = Nothing
                            , toolQueue = []
                            , pendingApproval = Nothing
                            , statusNotice = Just "Tool execution stopped."
                          }
                        , abortTool ()
                        )

                    else
                        ( { baseModel
                            | runningTool = Nothing
                            , toolQueue = []
                            , pendingApproval = Nothing
                            , statusNotice = Just "Cancelled."
                          }
                        , Cmd.none
                        )

        RemoveQueuedPrompt qpId ->
            let
                updated =
                    updateActiveQueuedPrompts
                        (List.filter (\q -> q.id /= qpId))
                        model
                        |> (\m ->
                                if m.editingQueuedId == Just qpId then
                                    { m | editingQueuedId = Nothing, editingQueuedText = "" }

                                else
                                    m
                           )
            in
            ( updated, persist updated )

        StartEditQueuedPrompt qpId ->
            let
                maybeText =
                    (activeConversation model).queuedPrompts
                        |> List.filter (\q -> q.id == qpId)
                        |> List.head
                        |> Maybe.map .text
            in
            case maybeText of
                Just txt ->
                    ( { model | editingQueuedId = Just qpId, editingQueuedText = txt }, Cmd.none )

                Nothing ->
                    ( model, Cmd.none )

        UpdateEditQueuedText txt ->
            ( { model | editingQueuedText = txt }, Cmd.none )

        SaveEditQueuedPrompt ->
            case model.editingQueuedId of
                Just qpId ->
                    let
                        trimmed =
                            String.trim model.editingQueuedText

                        updated =
                            updateActiveQueuedPrompts
                                (\list ->
                                    if String.isEmpty trimmed then
                                        List.filter (\q -> q.id /= qpId) list

                                    else
                                        List.map
                                            (\q ->
                                                if q.id == qpId then
                                                    { q | text = trimmed }

                                                else
                                                    q
                                            )
                                            list
                                )
                                { model | editingQueuedId = Nothing, editingQueuedText = "" }
                    in
                    ( updated, persist updated )

                Nothing ->
                    ( model, Cmd.none )

        CancelEditQueuedPrompt ->
            ( { model | editingQueuedId = Nothing, editingQueuedText = "" }, Cmd.none )

        MoveQueuedPrompt qpId delta ->
            let
                reorder list =
                    let
                        indexed =
                            List.indexedMap Tuple.pair list

                        currentIdx =
                            indexed
                                |> List.filter (\( _, q ) -> q.id == qpId)
                                |> List.head
                                |> Maybe.map Tuple.first
                    in
                    case currentIdx of
                        Nothing ->
                            list

                        Just idx ->
                            let
                                targetIdx =
                                    clamp 0 (max 0 (List.length list - 1)) (idx + delta)
                            in
                            if targetIdx == idx then
                                list

                            else
                                case List.filter (\q -> q.id == qpId) list |> List.head of
                                    Nothing ->
                                        list

                                    Just target ->
                                        let
                                            without =
                                                List.filter (\q -> q.id /= qpId) list
                                        in
                                        List.take targetIdx without ++ [ target ] ++ List.drop targetIdx without

                updated =
                    updateActiveQueuedPrompts reorder model
            in
            ( updated, persist updated )

        ForceQueuedPrompt qpId ->
            let
                movedModel =
                    updateActiveQueuedPrompts (moveQueuedPromptToFront qpId)
                        { model | editingQueuedId = Nothing, editingQueuedText = "" }
            in
            if not (isBusy movedModel) then
                popAndSendNextQueued movedModel

            else
                case activePendingJob movedModel of
                    Just pj ->
                        if String.isEmpty pj.jobId then
                            setConvPendingJob movedModel.activeId Nothing movedModel
                                |> (\m -> { m | toolQueue = [], pendingApproval = Nothing, forceNextPrompt = False })
                                |> popAndSendNextQueued

                        else
                            ( { movedModel
                                | toolQueue = []
                                , pendingApproval = Nothing
                                , forceNextPrompt = True
                                , statusNotice = Just "Stopping current generation to send queued prompt…"
                              }
                            , cancelJob
                                (Encode.object
                                    [ ( "convId", Encode.string movedModel.activeId )
                                    , ( "messageId", Encode.int pj.messageId )
                                    , ( "jobId", Encode.string pj.jobId )
                                    , ( "apiKey", Encode.string movedModel.settings.apiKey )
                                    ]
                                )
                            )

                    Nothing ->
                        if movedModel.streaming then
                            ( { movedModel
                                | toolQueue = []
                                , pendingApproval = Nothing
                                , forceNextPrompt = True
                                , statusNotice = Just "Stopping current generation to send queued prompt…"
                              }
                            , abortStream ()
                            )

                        else if movedModel.runningTool /= Nothing || movedModel.pendingApproval /= Nothing then
                            let
                                stopped =
                                    { movedModel
                                        | runningTool = Nothing
                                        , toolQueue = []
                                        , pendingApproval = Nothing
                                        , forceNextPrompt = False
                                    }

                                ( sentModel, sentCmd ) =
                                    popAndSendNextQueued stopped
                            in
                            ( sentModel, Cmd.batch [ abortTool (), sentCmd ] )

                        else
                            ( movedModel, Cmd.none )

        JobEventReceived rawVal ->
            handleJobEvent rawVal model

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

                Ok (ToolCallChunk tc) ->
                    let
                        updated =
                            appendToLastAssistant
                                (\m -> { m | toolCalls = m.toolCalls ++ [ tc ] })
                                model
                    in
                    ( updated, scrollBottom () )

                Ok (StreamDone stats _) ->
                    let
                        updated =
                            model
                                |> appendToLastAssistant (\m -> { m | stats = Just stats })
                                |> (\m -> { m | streaming = False })

                        pendingCalls =
                            lastAssistantToolCalls updated
                    in
                    if not (List.isEmpty pendingCalls) && updated.toolRound < maxToolRounds then
                        processNextToolCall { updated | toolQueue = pendingCalls }

                    else
                        let
                            finalModel =
                                if not (List.isEmpty pendingCalls) then
                                    { updated | statusNotice = Just "Reached max tool rounds (5)." }

                                else
                                    updated
                        in
                        maybeRunNextQueued finalModel
                            (Cmd.batch [ persist finalModel, fetchHealth, scrollBottom () ])

                Ok (StreamAborted elapsedMs) ->
                    let
                        wasForced =
                            model.forceNextPrompt

                        updated =
                            model
                                |> appendToLastAssistant
                                    (\m ->
                                        let
                                            existing =
                                                m.stats
                                                    |> Maybe.withDefault
                                                        { promptTokens = 0
                                                        , cachedTokens = 0
                                                        , completionTokens = 0
                                                        , elapsedMs = elapsedMs
                                                        }
                                        in
                                        { m | stats = Just { existing | elapsedMs = elapsedMs } }
                                    )
                                |> (\m ->
                                        { m
                                            | streaming = False
                                            , toolQueue = []
                                            , pendingApproval = Nothing
                                            , forceNextPrompt = False
                                            , statusNotice =
                                                if wasForced then
                                                    Nothing

                                                else
                                                    Just "Generation stopped."
                                        }
                                   )
                    in
                    if wasForced then
                        let
                            ( nextModel, nextCmd ) =
                                popAndSendNextQueued updated
                        in
                        ( nextModel, Cmd.batch [ persist nextModel, fetchHealth, nextCmd ] )

                    else
                        ( updated
                        , Cmd.batch [ persist updated, fetchHealth ]
                        )

                Ok (StreamError errMsg) ->
                    let
                        updated =
                            { model
                                | streaming = False
                                , toolQueue = []
                                , pendingApproval = Nothing
                                , forceNextPrompt = False
                                , errorBanner = Just errMsg
                            }
                    in
                    ( updated, Cmd.batch [ persist updated, fetchHealth ] )

                Err _ ->
                    ( model, Cmd.none )

        ApprovePendingTool ->
            case model.pendingApproval of
                Just pending ->
                    let
                        nextModel =
                            { model
                                | pendingApproval = Nothing
                                , runningTool = Just pending.call
                                , statusNotice = Just ("Running " ++ pending.call.name ++ "…")
                            }
                    in
                    ( nextModel, dispatchToolCall nextModel pending.call )

                Nothing ->
                    ( model, Cmd.none )

        DenyPendingTool ->
            case model.pendingApproval of
                Just pending ->
                    let
                        deniedText =
                            "User denied web_fetch for URL: " ++ pending.url

                        withResult =
                            appendToolResultMessage
                                { callId = pending.call.id
                                , name = pending.call.name
                                , ok = False
                                , output = deniedText
                                , images = []
                                , generatedFiles = []
                                }
                                { model | pendingApproval = Nothing }
                    in
                    continueAfterToolResult withResult

                Nothing ->
                    ( model, Cmd.none )

        ToolResultReceived rawVal ->
            case ( model.runningTool, Decode.decodeValue toolResultDecoder rawVal ) of
                ( Just activeCall, Ok res ) ->
                    if activeCall.id /= res.callId then
                        -- Ignore stale/aborted tool results from previous runs
                        ( model, Cmd.none )

                    else
                        let
                            safeImages =
                                List.filter isSafePngDataUrl res.images

                            safeFiles =
                                List.filter (\f -> isSafeDataFileUrl f.dataUrl && not (String.isEmpty f.name)) res.generatedFiles

                            ( nextLastErr, nextErrCount, annotatedOutput ) =
                                if res.ok then
                                    ( Nothing, 0, res.output )

                                else
                                    let
                                        isSame =
                                            model.lastToolError == Just ( activeCall.name, res.output )

                                        cnt =
                                            if isSame then
                                                model.consecutiveSameToolError + 1

                                            else
                                                1

                                        out =
                                            if cnt == 2 then
                                                res.output ++ "\n\n[Note: This exact error repeated. Change your approach or library instead of retrying the same code.]"

                                            else
                                                res.output
                                    in
                                    ( Just ( activeCall.name, res.output ), cnt, out )

                            withResult =
                                appendToolResultMessage
                                    { callId = res.callId
                                    , name = activeCall.name
                                    , ok = res.ok
                                    , output = annotatedOutput
                                    , images = safeImages
                                    , generatedFiles = safeFiles
                                    }
                                    { model
                                        | runningTool = Nothing
                                        , lastToolError = nextLastErr
                                        , consecutiveSameToolError = nextErrCount
                                    }
                        in
                        if nextErrCount >= 3 then
                            let
                                stoppedModel =
                                    { withResult
                                        | toolQueue = []
                                        , statusNotice = Just "Stopped after 3 identical tool errors."
                                    }
                            in
                            maybeRunNextQueued stoppedModel
                                (Cmd.batch [ persist stoppedModel, fetchHealth, scrollBottom () ])

                        else
                            continueAfterToolResult withResult

                ( Just _, Err _ ) ->
                    ( { model | runningTool = Nothing }, Cmd.none )

                ( Nothing, _ ) ->
                    ( model, Cmd.none )

        PickFiles ->
            ( model, pickFiles () )

        FilesAttached rawVal ->
            case Decode.decodeValue (Decode.list attachedFileDecoder) rawVal of
                Ok newFiles ->
                    let
                        newNames =
                            List.map .name newFiles

                        kept =
                            List.filter (\f -> not (List.member f.name newNames)) model.attachedFiles

                        merged =
                            kept ++ newFiles
                    in
                    ( { model
                        | attachedFiles = merged
                        , statusNotice = Just ("Attached " ++ String.fromInt (List.length newFiles) ++ " local file(s) for browser WASM analysis.")
                      }
                    , Cmd.none
                    )

                Err _ ->
                    ( model, Cmd.none )

        FilesSkipped rawVal ->
            case Decode.decodeValue (Decode.list Decode.string) rawVal of
                Ok skippedNames ->
                    if List.isEmpty skippedNames then
                        ( model, Cmd.none )

                    else
                        ( { model
                            | errorBanner =
                                Just
                                    ("Skipped attachment(s): "
                                        ++ String.join ", " skippedNames
                                    )
                          }
                        , Cmd.none
                        )

                Err _ ->
                    ( model, Cmd.none )

        RemoveAttachedFile fname ->
            ( { model | attachedFiles = List.filter (\f -> f.name /= fname) model.attachedFiles }
            , removeBinaryFile fname
            )

        PickPhotos ->
            ( model, pickPhotos () )

        PhotosAttached rawVal ->
            case Decode.decodeValue (Decode.list attachedPhotoDecoder) rawVal of
                Ok newPhotos ->
                    let
                        visionReady =
                            case model.health of
                                HealthOk h ->
                                    h.vision

                                _ ->
                                    False

                        safePhotos =
                            List.filter (\p -> isSafeDataImageUrl p.dataUrl) newPhotos

                        merged =
                            List.take 4 (model.pendingPhotos ++ safePhotos)
                    in
                    if not visionReady then
                        ( { model
                            | errorBanner = Just "Server is running without --vision-model; photo input is unavailable."
                          }
                        , Cmd.none
                        )

                    else if List.isEmpty safePhotos then
                        ( model, Cmd.none )

                    else
                        ( { model
                            | pendingPhotos = merged
                            , statusNotice = Just ("Attached " ++ String.fromInt (List.length merged) ++ " photo(s) for multimodal vision.")
                          }
                        , Cmd.none
                        )

                Err _ ->
                    ( model, Cmd.none )

        RemovePendingPhoto idx ->
            let
                remaining =
                    model.pendingPhotos
                        |> List.indexedMap Tuple.pair
                        |> List.filter (\( i, _ ) -> i /= idx)
                        |> List.map Tuple.second
            in
            ( { model | pendingPhotos = remaining }, Cmd.none )

        NewChat ->
            if not (canSwitchChat model) then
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
                            , openTabIds = model.openTabIds ++ [ newId ]
                            , nextConvSeq = model.nextConvSeq + 1
                            , draft = ""
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                            , lastDeletedChat = Nothing
                            , sidebarOpen = False
                            , toolRound = 0
                        }
                in
                ( updated, Cmd.batch [ persist updated, resetPythonSandbox () ] )

        SelectChat cid ->
            if not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                let
                    nextTabs =
                        if List.member cid model.openTabIds then
                            model.openTabIds

                        else
                            model.openTabIds ++ [ cid ]

                    updated =
                        { model
                            | activeId = cid
                            , openTabIds = nextTabs
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                            , lastDeletedChat = Nothing
                            , sidebarOpen = False
                            , toolRound = 0
                        }

                    activeConv =
                        activeConversation updated
                in
                case activeConv.pendingJob of
                    Just pj ->
                        let
                            attachCmd =
                                if String.isEmpty pj.jobId then
                                    Cmd.none

                                else
                                    attachJob
                                        (Encode.object
                                            [ ( "convId", Encode.string cid )
                                            , ( "messageId", Encode.int pj.messageId )
                                            , ( "jobId", Encode.string pj.jobId )
                                            , ( "afterSeq", Encode.int pj.seq )
                                            , ( "apiKey", Encode.string updated.settings.apiKey )
                                            ]
                                        )
                        in
                        ( updated, Cmd.batch [ persist updated, resetPythonSandbox (), attachCmd, scrollBottom () ] )

                    Nothing ->
                        let
                            pendingCalls =
                                lastAssistantToolCalls updated
                        in
                        if not (isBusy updated) && not (List.isEmpty pendingCalls) then
                            let
                                ( toolModel, toolCmd ) =
                                    processNextToolCall { updated | toolQueue = pendingCalls }
                            in
                            ( toolModel, Cmd.batch [ resetPythonSandbox (), toolCmd ] )

                        else
                            ( updated, Cmd.batch [ persist updated, resetPythonSandbox (), scrollBottom () ] )

        CloseChatTab cid ->
            let
                closingActive =
                    cid == model.activeId
            in
            if closingActive && not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                let
                    remainingTabs =
                        List.filter (\tid -> tid /= cid) model.openTabIds
                in
                if not closingActive then
                    let
                        updated =
                            { model | openTabIds = remainingTabs }
                    in
                    ( updated, persist updated )

                else
                    case remainingTabs of
                        nextActive :: _ ->
                            let
                                updated =
                                    { model
                                        | activeId = nextActive
                                        , openTabIds = remainingTabs
                                        , errorBanner = Nothing
                                        , statusNotice = Nothing
                                        , toolRound = 0
                                    }

                                activeConv =
                                    activeConversation updated
                            in
                                case activeConv.pendingJob of
                                    Just pj ->
                                        let
                                            attachCmd =
                                                if String.isEmpty pj.jobId then
                                                    Cmd.none

                                                else
                                                    attachJob
                                                        (Encode.object
                                                            [ ( "convId", Encode.string nextActive )
                                                            , ( "messageId", Encode.int pj.messageId )
                                                            , ( "jobId", Encode.string pj.jobId )
                                                            , ( "afterSeq", Encode.int pj.seq )
                                                            , ( "apiKey", Encode.string updated.settings.apiKey )
                                                            ]
                                                        )
                                        in
                                        ( updated, Cmd.batch [ persist updated, resetPythonSandbox (), attachCmd, scrollBottom () ] )

                                    Nothing ->
                                        let
                                            pendingCalls =
                                                lastAssistantToolCalls updated
                                        in
                                        if not (isBusy updated) && not (List.isEmpty pendingCalls) then
                                            let
                                                ( toolModel, toolCmd ) =
                                                    processNextToolCall { updated | toolQueue = pendingCalls }
                                            in
                                            ( toolModel, Cmd.batch [ resetPythonSandbox (), toolCmd ] )

                                        else
                                            ( updated, Cmd.batch [ persist updated, resetPythonSandbox (), scrollBottom () ] )

                        [] ->
                            let
                                newId =
                                    "chat-" ++ String.fromInt model.nextConvSeq

                                fresh =
                                    newConversation newId

                                updated =
                                    { model
                                        | conversations = fresh :: model.conversations
                                        , activeId = newId
                                        , openTabIds = [ newId ]
                                        , nextConvSeq = model.nextConvSeq + 1
                                        , draft = ""
                                        , errorBanner = Nothing
                                        , statusNotice = Nothing
                                        , toolRound = 0
                                    }
                            in
                            ( updated, Cmd.batch [ persist updated, resetPythonSandbox () ] )

        DeleteChat cid ->
            let
                convPending =
                    model.conversations
                        |> List.filter (\c -> c.id == cid)
                        |> List.head
                        |> Maybe.andThen .pendingJob
                        |> (\p -> p /= Nothing)
            in
            if not (canSwitchChat model) || convPending then
                ( model, Cmd.none )

            else
                let
                    targetEntry =
                        model.conversations
                            |> List.indexedMap Tuple.pair
                            |> List.filter (\( _, c ) -> c.id == cid)
                            |> List.head

                    remaining =
                        List.filter (\c -> c.id /= cid) model.conversations

                    deleteOutcome =
                        case remaining of
                            [] ->
                                let
                                    fresh =
                                        newConversation ("chat-" ++ String.fromInt model.nextConvSeq)
                                in
                                { convs = [ fresh ]
                                , active = fresh.id
                                , seq = model.nextConvSeq + 1
                                , placeholderId = Just fresh.id
                                }

                            first :: _ ->
                                let
                                    chosen =
                                        if model.activeId == cid then
                                            first.id

                                        else
                                            model.activeId
                                in
                                { convs = remaining
                                , active = chosen
                                , seq = model.nextConvSeq
                                , placeholderId = Nothing
                                }

                    undoInfo =
                        targetEntry
                            |> Maybe.map
                                (\( idx, conv ) ->
                                    { conversation = conv
                                    , index = idx
                                    , wasActive = model.activeId == cid
                                    , replacedPlaceholderId = deleteOutcome.placeholderId
                                    }
                                )

                    nextTabsBase =
                        List.filter (\tid -> tid /= cid) model.openTabIds

                    nextTabs =
                        case deleteOutcome.placeholderId of
                            Just pid ->
                                if List.member pid nextTabsBase then
                                    nextTabsBase

                                else
                                    nextTabsBase ++ [ pid ]

                            Nothing ->
                                if List.member deleteOutcome.active nextTabsBase then
                                    nextTabsBase

                                else
                                    nextTabsBase ++ [ deleteOutcome.active ]

                    updated =
                        { model
                            | conversations = deleteOutcome.convs
                            , activeId = deleteOutcome.active
                            , openTabIds = nextTabs
                            , nextConvSeq = deleteOutcome.seq
                            , lastDeletedChat = undoInfo
                        }
                in
                ( updated, persist updated )

        UndoDeleteChat ->
            if not (canSwitchChat model) then
                ( model, Cmd.none )

            else
                case model.lastDeletedChat of
                    Nothing ->
                        ( model, Cmd.none )

                    Just undo ->
                        let
                            baseConvs =
                                case undo.replacedPlaceholderId of
                                    Just pid ->
                                        List.filter
                                            (\c -> not (c.id == pid && List.isEmpty c.messages))
                                            model.conversations

                                    Nothing ->
                                        model.conversations

                            cleaned =
                                List.filter (\c -> c.id /= undo.conversation.id) baseConvs

                            insertPos =
                                max 0 (min undo.index (List.length cleaned))

                            restored =
                                List.take insertPos cleaned
                                    ++ [ undo.conversation ]
                                    ++ List.drop insertPos cleaned

                            nextActive =
                                if undo.wasActive || not (List.any (\c -> c.id == model.activeId) restored) then
                                    undo.conversation.id

                                else
                                    model.activeId

                            updated =
                                { model
                                    | conversations = restored
                                    , activeId = nextActive
                                    , lastDeletedChat = Nothing
                                }
                        in
                        ( updated, persist updated )

        DismissUndoDelete ->
            ( { model | lastDeletedChat = Nothing }, Cmd.none )

        ToggleSidebar ->
            ( { model | sidebarOpen = not model.sidebarOpen }, Cmd.none )

        CloseSidebar ->
            ( { model | sidebarOpen = False }, Cmd.none )

        SelectDrawerTab tab ->
            ( { model | drawerTab = tab }, Cmd.none )

        ToggleThinking ->
            updateSettings (\s -> { s | enableThinking = not s.enableThinking }) model

        ToggleWebFetch ->
            updateSettings (\s -> { s | enableWebFetch = not s.enableWebFetch }) model

        ToggleJsSandbox ->
            updateSettings (\s -> { s | enableJsSandbox = not s.enableJsSandbox }) model

        TogglePySandbox ->
            updateSettings (\s -> { s | enablePySandbox = not s.enablePySandbox }) model

        ToggleConfirmWebFetch ->
            updateSettings (\s -> { s | confirmWebFetch = not s.confirmWebFetch }) model

        ToggleAutoTrimContext ->
            updateSettings (\s -> { s | autoTrimContext = not s.autoTrimContext }) model

        TrimConversationContext ->
            if isBusy model then
                ( model, Cmd.none )

            else
                let
                    conv =
                        activeConversation model

                    targetBudget =
                        case model.health of
                            HealthOk h ->
                                max 512 ((h.maxContextLen * 55) // 100)

                            _ ->
                                4096

                    ( trimmedMsgs, droppedCount ) =
                        trimConversationInPlace targetBudget conv.messages
                in
                if droppedCount <= 0 then
                    ( { model | statusNotice = Just "Nothing older to trim — only the latest turn remains." }, Cmd.none )

                else
                    let
                        updated =
                            { model
                                | conversations =
                                    List.map
                                        (\c ->
                                            if c.id == conv.id then
                                                { c | messages = trimmedMsgs }

                                            else
                                                c
                                        )
                                        model.conversations
                                , errorBanner = Nothing
                                , statusNotice =
                                    Just
                                        ("Trimmed "
                                            ++ String.fromInt droppedCount
                                            ++ " older message(s) to free context."
                                        )
                            }
                    in
                    ( updated, persist updated )

        ToggleAllowAllTools ->
            let
                enableAll =
                    not (isAllowAllTools model)

                ( updated, saveCmd ) =
                    updateSettings
                        (\s ->
                            if enableAll then
                                { s
                                    | enableWebFetch = True
                                    , enableJsSandbox = True
                                    , enablePySandbox = True
                                    , confirmWebFetch = False
                                }

                            else
                                { s
                                    | enableWebFetch = False
                                    , enableJsSandbox = False
                                    , enablePySandbox = False
                                    , confirmWebFetch = True
                                }
                        )
                        model
            in
            if enableAll then
                case updated.pendingApproval of
                    Just pending ->
                        let
                            running =
                                { updated
                                    | pendingApproval = Nothing
                                    , runningTool = Just pending.call
                                    , statusNotice = Just ("Running " ++ pending.call.name ++ "…")
                                }
                        in
                        ( running, Cmd.batch [ saveCmd, dispatchToolCall running pending.call ] )

                    Nothing ->
                        ( updated, saveCmd )

            else
                ( updated, saveCmd )

        UpdateSystemPrompt val ->
            updateSettings (\s -> { s | systemPrompt = val }) model

        UpdateTemperature val ->
            updateSettings (\s -> { s | temperature = val }) model

        UpdateMaxTokens val ->
            updateSettings (\s -> { s | maxTokens = val }) model

        UpdateApiKey val ->
            updateSettings (\s -> { s | apiKey = val }) model

        UpdateTheme val ->
            updateSettings (\s -> { s | theme = val }) model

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

        DownloadTranscript fmt ->
            let
                payload =
                    encodeTranscriptExport fmt model
            in
            ( { model | statusNotice = Just ("Downloaded transcript (." ++ fmt ++ ").") }
            , downloadTranscript payload
            )

        DismissError ->
            ( { model | errorBanner = Nothing }, Cmd.none )

        DismissNotice ->
            ( { model | statusNotice = Nothing }, Cmd.none )

        NoOp ->
            ( model, Cmd.none )


updateSettings : (Settings -> Settings) -> Model -> ( Model, Cmd Msg )
updateSettings fn model =
    let
        updated =
            { model | settings = fn model.settings }
    in
    ( updated, persist updated )


sendUserMessage : String -> Model -> ( Model, Cmd Msg )
sendUserMessage rawText model =
    let
        trimmed =
            String.trim rawText

        photos =
            model.pendingPhotos

        effectiveContent =
            if String.isEmpty trimmed && not (List.isEmpty photos) then
                "Describe this image."

            else
                trimmed
    in
    if String.isEmpty trimmed && List.isEmpty photos then
        ( model, Cmd.none )

    else if isBusy model then
        let
            queuedItem =
                { id = model.nextMsgId
                , text = effectiveContent
                , photos = photos
                }

            updated =
                updateActiveQueuedPrompts (\list -> list ++ [ queuedItem ])
                    { model
                        | nextMsgId = model.nextMsgId + 1
                        , draft = ""
                        , pendingPhotos = []
                        , statusNotice = Just "Queued next prompt."
                    }
        in
        ( updated, persist updated )

    else
        sendPreparedPrompt effectiveContent photos model


sendPreparedPrompt : String -> List AttachedPhoto -> Model -> ( Model, Cmd Msg )
sendPreparedPrompt effectiveContent photos model =
    let
        photoUrls =
            List.map .dataUrl photos

        userMsg =
            { id = model.nextMsgId
            , role = UserRole
            , content = effectiveContent
            , reasoning = ""
            , stats = Nothing
            , toolCalls = []
            , toolCallId = Nothing
            , toolName = Nothing
            , toolOk = True
            , images = photoUrls
            , generatedFiles = []
            }

        assistantMsg =
            emptyAssistantMessage (model.nextMsgId + 1)

        updatedConvs =
            List.map
                (\conv ->
                    if conv.id == model.activeId then
                        let
                            newTitle =
                                if List.isEmpty conv.messages then
                                    truncateTitle effectiveContent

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

        updatedModel =
            { model
                | conversations = updatedConvs
                , nextMsgId = model.nextMsgId + 2
                , draft = ""
                , pendingPhotos = []
                , streaming = True
                , runningTool = Nothing
                , toolQueue = []
                , pendingApproval = Nothing
                , toolRound = 0
                , lastUserPrompt = effectiveContent
                , errorBanner = Nothing
                , statusNotice = Nothing
                , lastDeletedChat = Nothing
                , copiedBlockId = Nothing
            }
    in
    launchAssistantStream assistantMsg.id updatedModel


updateActiveQueuedPrompts : (List QueuedPrompt -> List QueuedPrompt) -> Model -> Model
updateActiveQueuedPrompts fn model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == model.activeId then
                        { c | queuedPrompts = fn c.queuedPrompts }

                    else
                        c
                )
                model.conversations
    }


moveQueuedPromptToFront : Int -> List QueuedPrompt -> List QueuedPrompt
moveQueuedPromptToFront targetId list =
    case List.partition (\q -> q.id == targetId) list of
        ( matched, rest ) ->
            matched ++ rest


popAndSendNextQueued : Model -> ( Model, Cmd Msg )
popAndSendNextQueued model =
    case (activeConversation model).queuedPrompts of
        nextPrompt :: rest ->
            let
                dequeuedModel =
                    updateActiveQueuedPrompts (always rest) model
            in
            sendPreparedPrompt nextPrompt.text nextPrompt.photos dequeuedModel

        [] ->
            ( model, Cmd.none )


maybeRunNextQueued : Model -> Cmd Msg -> ( Model, Cmd Msg )
maybeRunNextQueued model baseCmd =
    if not (isBusy model) && not (List.isEmpty (activeConversation model).queuedPrompts) then
        let
            ( nextModel, nextCmd ) =
                popAndSendNextQueued model
        in
        ( nextModel, Cmd.batch [ baseCmd, nextCmd ] )

    else
        ( model, baseCmd )


emptyAssistantMessage : Int -> ChatMessage
emptyAssistantMessage msgId =
    { id = msgId
    , role = AssistantRole
    , content = ""
    , reasoning = ""
    , stats = Nothing
    , toolCalls = []
    , toolCallId = Nothing
    , toolName = Nothing
    , toolOk = True
    , images = []
    , generatedFiles = []
    }


launchAssistantStream : Int -> Model -> ( Model, Cmd Msg )
launchAssistantStream placeholderId model =
    let
        conv =
            activeConversation model

        rawActiveMessages =
            conv.messages
                |> List.filter (\m -> m.id /= placeholderId)

        healthCtx =
            case model.health of
                HealthOk h ->
                    { modelName = h.model
                    , useAsyncJobs = h.asyncJobs
                    , currentQDepth = h.queue.depth
                    , maybeMaxCtx = Just h.maxContextLen
                    }

                _ ->
                    { modelName = "rkllm"
                    , useAsyncJobs = False
                    , currentQDepth = 0
                    , maybeMaxCtx = Nothing
                    }

        modelName =
            healthCtx.modelName

        useAsyncJobs =
            healthCtx.useAsyncJobs

        currentQDepth =
            healthCtx.currentQDepth

        maybeMaxCtx =
            healthCtx.maybeMaxCtx

        enabledTools =
            buildEnabledTools model

        packedResult =
            case ( model.settings.autoTrimContext, maybeMaxCtx ) of
                ( True, Just maxCtx ) ->
                    if maxCtx > 0 then
                        let
                            explicitMaxTok =
                                String.toInt (String.trim model.settings.maxTokens)
                                    |> Maybe.andThen
                                        (\n ->
                                            if n > 0 then
                                                Just n

                                            else
                                                Nothing
                                        )

                            reserve =
                                Maybe.withDefault (maxCtx // 4) explicitMaxTok
                                    |> clamp 512 (maxCtx // 3)

                            sysEst =
                                estimatePromptOverhead model + 96

                            msgBudget =
                                max 512 (maxCtx - reserve - sysEst)
                        in
                        packMessagesToBudget msgBudget rawActiveMessages

                    else
                        { messages = rawActiveMessages, compactedCount = 0, droppedCount = 0 }

                _ ->
                    { messages = rawActiveMessages, compactedCount = 0, droppedCount = 0 }

        activeMessages =
            packedResult.messages

        trimNotice =
            case ( packedResult.compactedCount, packedResult.droppedCount ) of
                ( 0, 0 ) ->
                    model.statusNotice

                ( compacted, 0 ) ->
                    Just
                        ("Context packed: compacted "
                            ++ String.fromInt compacted
                            ++ " message(s) to fit context window."
                        )

                ( 0, dropped ) ->
                    Just
                        ("Context packed: trimmed "
                            ++ String.fromInt dropped
                            ++ " older message(s) to fit context window."
                        )

                ( compacted, dropped ) ->
                    Just
                        ("Context packed: compacted "
                            ++ String.fromInt compacted
                            ++ " and trimmed "
                            ++ String.fromInt dropped
                            ++ " older message(s) to fit context window."
                        )

        streamReq =
            encodeStreamRequest
                { model = modelName
                , promptCacheKey = conv.id
                , settings = model.settings
                , messages = activeMessages
                , tools = enabledTools
                , attachedFiles = model.attachedFiles
                }
    in
    if useAsyncJobs then
        let
            clientReqId =
                conv.id ++ "-" ++ String.fromInt placeholderId ++ "-" ++ String.fromInt model.nextConvSeq

            pending =
                { jobId = ""
                , messageId = placeholderId
                , status = "submitting"
                , queuePosition = Nothing
                , queueDepth = currentQDepth
                , seq = 0
                , clientRequestId = clientReqId
                , offline = False
                }

            updatedModel =
                { model
                    | streaming = False
                    , nextConvSeq = model.nextConvSeq + 1
                    , statusNotice = trimNotice
                }
                    |> setConvPendingJob conv.id (Just pending)

            jobPayload =
                Encode.object
                    [ ( "convId", Encode.string conv.id )
                    , ( "messageId", Encode.int placeholderId )
                    , ( "clientRequestId", Encode.string clientReqId )
                    , ( "request", streamReq )
                    ]
        in
        ( updatedModel
        , Cmd.batch [ persist updatedModel, submitAsyncJob jobPayload, scrollBottom () ]
        )

    else
        let
            updatedModel =
                { model | streaming = True, statusNotice = trimNotice }
        in
        ( updatedModel
        , Cmd.batch [ persist updatedModel, startStream streamReq, scrollBottom () ]
        )


estimateMessageTokens : ChatMessage -> Int
estimateMessageTokens m =
    let
        tcChars =
            List.foldl (\tc acc -> acc + String.length tc.name + String.length tc.arguments + 16) 0 m.toolCalls

        textChars =
            String.length m.content + String.length m.reasoning + tcChars

        imgTokens =
            List.length m.images * 256
    in
    8 + (textChars // 4) + imgTokens


groupTurns : List ChatMessage -> List (List ChatMessage)
groupTurns messages =
    let
        step m acc =
            case ( m.role, acc ) of
                ( UserRole, _ ) ->
                    [ m ] :: acc

                ( _, [] ) ->
                    [ [ m ] ]

                ( _, cur :: rest ) ->
                    (m :: cur) :: rest
    in
    List.foldl step [] messages
        |> List.map List.reverse
        |> List.reverse


estimatePromptOverhead : Model -> Int
estimatePromptOverhead model =
    let
        sysBase =
            String.trim model.settings.systemPrompt

        filesNote =
            attachedFilesSummary
                (model.settings.enableJsSandbox || model.settings.enablePySandbox)
                model.attachedFiles

        fullSys =
            String.trim (sysBase ++ filesNote)

        sysToks =
            if String.isEmpty fullSys then
                0

            else
                8 + (String.length fullSys // 4)

        toolToks =
            List.length (buildEnabledTools model) * 120
    in
    32 + sysToks + toolToks


estimateDraftTokens : Model -> Int
estimateDraftTokens model =
    if isBusy model then
        0

    else
        let
            draftChars =
                String.length (String.trim model.draft)

            photoCount =
                List.length model.pendingPhotos
        in
        if draftChars == 0 && photoCount == 0 then
            0

        else
            8 + (draftChars // 4) + (photoCount * 256)


estimateConversationTokens : Model -> Conversation -> Int
estimateConversationTokens model conv =
    let
        findLastWithStats msgs =
            case msgs of
                [] ->
                    Nothing

                m :: rest ->
                    case findLastWithStats rest of
                        Just found ->
                            Just found

                        Nothing ->
                            case m.stats of
                                Just st ->
                                    if st.promptTokens + st.completionTokens > 0 then
                                        Just ( st.promptTokens + st.completionTokens, rest )

                                    else
                                        Nothing

                                Nothing ->
                                    Nothing

        draftToks =
            estimateDraftTokens model
    in
    case findLastWithStats conv.messages of
        Just ( baseTokens, afterMsgs ) ->
            baseTokens + List.sum (List.map estimateMessageTokens afterMsgs) + draftToks

        Nothing ->
            estimatePromptOverhead model + List.sum (List.map estimateMessageTokens conv.messages) + draftToks


compactTextHeadTail : Int -> Int -> String -> String
compactTextHeadTail headChars tailChars text =
    let
        totalLen =
            String.length text

        minKeep =
            headChars + tailChars + 48
    in
    if totalLen <= minKeep then
        text

    else
        let
            omitted =
                totalLen - headChars - tailChars
        in
        String.left headChars text
            ++ "\n...[compacted "
            ++ String.fromInt omitted
            ++ " chars]...\n"
            ++ String.right tailChars text


packMessagesToBudget :
    Int
    -> List ChatMessage
    -> { messages : List ChatMessage, compactedCount : Int, droppedCount : Int }
packMessagesToBudget budget messages =
    let
        sumTokens msgs =
            List.sum (List.map estimateMessageTokens msgs)

        stripTurnReasoning turn =
            List.foldr
                (\m ( accMsgs, accCount ) ->
                    if m.role == AssistantRole && not (String.isEmpty m.reasoning) then
                        ( { m | reasoning = "" } :: accMsgs, accCount + 1 )

                    else
                        ( m :: accMsgs, accCount )
                )
                ( [], 0 )
                turn

        compactTurnTools headChars tailChars turn =
            List.foldr
                (\m ( accMsgs, accCount ) ->
                    if m.role == ToolRole && String.length m.content > (headChars + tailChars + 48) then
                        ( { m | content = compactTextHeadTail headChars tailChars m.content } :: accMsgs
                        , accCount + 1
                        )

                    else
                        ( m :: accMsgs, accCount )
                )
                ( [], 0 )
                turn

        mapOlderTurns fn turns =
            let
                total =
                    List.length turns
            in
            List.indexedMap
                (\idx turn ->
                    if idx + 1 < total then
                        fn turn

                    else
                        ( turn, 0 )
                )
                turns
                |> List.foldr
                    (\( t, c ) ( accT, accC ) -> ( t :: accT, c + accC ))
                    ( [], 0 )
    in
    if sumTokens messages <= budget then
        { messages = messages, compactedCount = 0, droppedCount = 0 }

    else
        let
            turns1 =
                groupTurns messages

            -- Pass 1: strip reasoning from older turns
            ( turns2, reasoningCompacted ) =
                mapOlderTurns stripTurnReasoning turns1

            msgs2 =
                List.concat turns2
        in
        if sumTokens msgs2 <= budget then
            { messages = msgs2, compactedCount = reasoningCompacted, droppedCount = 0 }

        else
            let
                -- Pass 2: compact bulky tool outputs in older turns
                ( turns3, toolsCompacted ) =
                    mapOlderTurns (compactTurnTools 240 120) turns2

                msgs3 =
                    List.concat turns3
            in
            if sumTokens msgs3 <= budget then
                { messages = msgs3
                , compactedCount = reasoningCompacted + toolsCompacted
                , droppedCount = 0
                }

            else
                let
                    -- Pass 3: drop whole oldest turns until within budget (keeping latest turn)
                    ( keptMsgs, droppedCount ) =
                        trimMessagesToBudget budget msgs3
                in
                if sumTokens keptMsgs <= budget then
                    { messages = keptMsgs
                    , compactedCount = reasoningCompacted + toolsCompacted
                    , droppedCount = droppedCount
                    }

                else
                    let
                        -- Pass 4: last-resort compaction of older tool outputs inside the latest turn
                        latestLen =
                            List.length keptMsgs

                        ( finalMsgs, latestCompacted ) =
                            List.indexedMap
                                (\idx m ->
                                    if idx + 1 < latestLen && m.role == ToolRole && String.length m.content > 648 then
                                        ( { m | content = compactTextHeadTail 400 200 m.content }, 1 )

                                    else if idx + 1 < latestLen && m.role == AssistantRole && not (String.isEmpty m.reasoning) then
                                        ( { m | reasoning = "" }, 1 )

                                    else
                                        ( m, 0 )
                                )
                                keptMsgs
                                |> List.foldr
                                    (\( m, c ) ( accM, accC ) -> ( m :: accM, c + accC ))
                                    ( [], 0 )
                    in
                    { messages = finalMsgs
                    , compactedCount = reasoningCompacted + toolsCompacted + latestCompacted
                    , droppedCount = droppedCount
                    }


trimMessagesToBudget : Int -> List ChatMessage -> ( List ChatMessage, Int )
trimMessagesToBudget budget messages =
    let
        turns =
            groupTurns messages

        turnTokens t =
            List.sum (List.map estimateMessageTokens t)

        dropLoop remaining dropped =
            case remaining of
                [] ->
                    ( [], dropped )

                [ only ] ->
                    ( only, dropped )

                oldest :: rest ->
                    let
                        totalToks =
                            List.sum (List.map turnTokens remaining)
                    in
                    if totalToks <= budget then
                        ( List.concat remaining, dropped )

                    else
                        dropLoop rest (dropped + List.length oldest)
    in
    dropLoop turns 0


trimConversationInPlace : Int -> List ChatMessage -> ( List ChatMessage, Int )
trimConversationInPlace budget messages =
    let
        turns =
            groupTurns messages
    in
    case turns of
        [] ->
            ( [], 0 )

        [ only ] ->
            ( only, 0 )

        oldest :: rest ->
            -- Always drop at least the oldest turn when user clicks Trim, then continue until <= budget
            let
                ( kept, moreDropped ) =
                    trimMessagesToBudget budget (List.concat rest)
            in
            ( kept, List.length oldest + moreDropped )


formatTokensCompact : Int -> String
formatTokensCompact n =
    if n >= 1000 then
        formatOneDecimal (toFloat n / 1000.0) ++ "k"

    else
        String.fromInt (max 0 n)


setConvPendingJob : String -> Maybe PendingJob -> Model -> Model
setConvPendingJob convId maybeJob model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == convId then
                        { c | pendingJob = maybeJob }

                    else
                        c
                )
                model.conversations
    }


updateConvPendingJob : String -> (PendingJob -> PendingJob) -> Model -> Model
updateConvPendingJob convId fn model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == convId then
                        { c | pendingJob = Maybe.map fn c.pendingJob }

                    else
                        c
                )
                model.conversations
    }


updateConvMessage : String -> Int -> (ChatMessage -> ChatMessage) -> Model -> Model
updateConvMessage convId msgId fn model =
    { model
        | conversations =
            List.map
                (\c ->
                    if c.id == convId then
                        { c
                            | messages =
                                List.map
                                    (\m ->
                                        if m.id == msgId then
                                            fn m

                                        else
                                            m
                                    )
                                    c.messages
                        }

                    else
                        c
                )
                model.conversations
    }


conversationById : String -> Model -> Maybe Conversation
conversationById convId model =
    model.conversations
        |> List.filter (\c -> c.id == convId)
        |> List.head


finishAsyncConversationTurn : String -> Int -> MessageStats -> Model -> ( Model, Cmd Msg )
finishAsyncConversationTurn convId msgId stats model =
    let
        updated =
            model
                |> updateConvMessage convId msgId (\m -> { m | stats = Just stats })
                |> setConvPendingJob convId Nothing

        isActive =
            convId == updated.activeId
    in
    if isActive then
        let
            pendingCalls =
                lastAssistantToolCalls updated
        in
        if not (List.isEmpty pendingCalls) && updated.toolRound < maxToolRounds then
            processNextToolCall { updated | toolQueue = pendingCalls }

        else
            let
                finalModel =
                    if not (List.isEmpty pendingCalls) then
                        { updated | statusNotice = Just "Reached max tool rounds (5)." }

                    else
                        { updated | statusNotice = Nothing }
            in
            maybeRunNextQueued finalModel
                (Cmd.batch [ persist finalModel, fetchHealth, scrollBottom () ])

    else
        let
            targetConv =
                conversationById convId updated

            title =
                targetConv
                    |> Maybe.map .title
                    |> Maybe.withDefault "background chat"

            hasTools =
                targetConv
                    |> Maybe.map hasPendingToolCalls
                    |> Maybe.withDefault False

            noticeText =
                if hasTools then
                    "Tool call ready in \"" ++ title ++ "\"."

                else
                    "Reply ready in \"" ++ title ++ "\"."

            finalModel =
                { updated | statusNotice = Just noticeText }
        in
        ( finalModel
        , Cmd.batch [ persist finalModel, fetchHealth ]
        )


handleJobEvent : Decode.Value -> Model -> ( Model, Cmd Msg )
handleJobEvent rawVal model =
    case Decode.decodeValue jobEventDecoder rawVal of
        Ok (JobCreated ev) ->
            let
                nextPending =
                    { jobId = ev.jobId
                    , messageId = ev.messageId
                    , status = ev.status
                    , queuePosition = ev.queuePosition
                    , queueDepth = ev.queueDepth
                    , seq = ev.seq
                    , clientRequestId = ev.clientRequestId
                    , offline = False
                    }

                updated =
                    setConvPendingJob ev.convId (Just nextPending) model
            in
            ( updated, Cmd.batch [ persist updated, fetchHealth ] )

        Ok (JobSnapshot ev) ->
            let
                withMsg =
                    updateConvMessage ev.convId
                        ev.messageId
                        (\m ->
                            { m
                                | content = ev.content
                                , reasoning = ev.reasoning
                                , toolCalls = ev.toolCalls
                            }
                        )
                        model
            in
            if ev.status == "completed" then
                finishAsyncConversationTurn ev.convId ev.messageId ev.stats withMsg

            else if ev.status == "failed" then
                let
                    updated =
                        setConvPendingJob ev.convId Nothing withMsg
                            |> (\m ->
                                    { m
                                        | errorBanner = Just (Maybe.withDefault "Background job failed." ev.errorMessage)
                                        , statusNotice = Nothing
                                    }
                               )
                in
                ( updated, Cmd.batch [ persist updated, fetchHealth ] )

            else if ev.status == "cancelled" then
                let
                    updated =
                        withMsg
                            |> updateConvMessage ev.convId ev.messageId (\m -> { m | stats = Just ev.stats })
                            |> setConvPendingJob ev.convId Nothing
                            |> (\m ->
                                    { m
                                        | toolQueue = []
                                        , pendingApproval = Nothing
                                        , statusNotice = Just "Generation stopped."
                                    }
                               )
                in
                ( updated, Cmd.batch [ persist updated, fetchHealth ] )

            else
                let
                    updated =
                        updateConvPendingJob ev.convId
                            (\pj ->
                                { pj
                                    | jobId = ev.jobId
                                    , status = ev.status
                                    , queuePosition = ev.queuePosition
                                    , queueDepth = ev.queueDepth
                                    , seq = max pj.seq ev.seq
                                    , offline = False
                                }
                            )
                            withMsg
                in
                ( updated
                , Cmd.batch
                    [ persist updated
                    , if ev.convId == updated.activeId then
                        scrollBottom ()

                      else
                        Cmd.none
                    ]
                )

        Ok (JobStatus ev) ->
            let
                updated =
                    updateConvPendingJob ev.convId
                        (\pj ->
                            { pj
                                | status = ev.status
                                , queuePosition = ev.queuePosition
                                , queueDepth = ev.queueDepth
                                , seq = max pj.seq ev.seq
                                , offline = False
                            }
                        )
                        model
            in
            ( updated, Cmd.none )

        Ok (JobDelta ev) ->
            let
                updated =
                    model
                        |> updateConvMessage ev.convId
                            ev.messageId
                            (\m ->
                                { m
                                    | content = m.content ++ ev.content
                                    , reasoning = m.reasoning ++ ev.reasoning
                                    , toolCalls = m.toolCalls ++ ev.toolCalls
                                }
                            )
                        |> updateConvPendingJob ev.convId
                            (\pj ->
                                { pj
                                    | status = "generating"
                                    , queuePosition = Just 0
                                    , seq = max pj.seq ev.seq
                                    , offline = False
                                }
                            )
            in
            ( updated
            , if ev.convId == updated.activeId then
                scrollBottom ()

              else
                Cmd.none
            )

        Ok (JobDone ev) ->
            finishAsyncConversationTurn ev.convId ev.messageId ev.stats model

        Ok (JobCancelled ev) ->
            let
                wasForced =
                    model.forceNextPrompt && ev.convId == model.activeId

                updated =
                    model
                        |> updateConvMessage ev.convId
                            ev.messageId
                            (\m ->
                                let
                                    existing =
                                        m.stats
                                            |> Maybe.withDefault
                                                { promptTokens = 0
                                                , cachedTokens = 0
                                                , completionTokens = 0
                                                , elapsedMs = ev.elapsedMs
                                                }
                                in
                                { m | stats = Just { existing | elapsedMs = ev.elapsedMs } }
                            )
                        |> setConvPendingJob ev.convId Nothing
                        |> (\m ->
                                { m
                                    | toolQueue = []
                                    , pendingApproval = Nothing
                                    , forceNextPrompt =
                                        if wasForced then
                                            False

                                        else
                                            m.forceNextPrompt
                                    , statusNotice =
                                        if wasForced then
                                            Nothing

                                        else
                                            Just "Generation stopped."
                                }
                           )
            in
            if wasForced then
                let
                    ( nextModel, nextCmd ) =
                        popAndSendNextQueued updated
                in
                ( nextModel, Cmd.batch [ persist nextModel, fetchHealth, nextCmd ] )

            else
                ( updated, Cmd.batch [ persist updated, fetchHealth ] )

        Ok (JobError ev) ->
            let
                updated =
                    setConvPendingJob ev.convId Nothing model
                        |> (\m ->
                                { m
                                    | toolQueue = []
                                    , pendingApproval = Nothing
                                    , forceNextPrompt = False
                                    , errorBanner = Just ev.message
                                    , statusNotice = Nothing
                                }
                           )
            in
            ( updated, Cmd.batch [ persist updated, fetchHealth ] )

        Ok (JobDisconnected ev) ->
            let
                updated =
                    updateConvPendingJob ev.convId
                        (\pj -> { pj | offline = True })
                        model
            in
            ( updated, Cmd.none )

        Ok (JobMissing ev) ->
            let
                updated =
                    setConvPendingJob ev.convId Nothing model
                        |> (\m ->
                                { m
                                    | errorBanner = Just "Background job expired or server restarted before completion."
                                    , statusNotice = Nothing
                                }
                           )
            in
            ( updated, Cmd.batch [ persist updated, fetchHealth ] )

        Err _ ->
            ( model, Cmd.none )


lastAssistantToolCallsFor : Conversation -> List ToolCall
lastAssistantToolCallsFor conv =
    conv.messages
        |> List.reverse
        |> List.head
        |> Maybe.andThen
            (\m ->
                if m.role == AssistantRole then
                    Just m.toolCalls

                else
                    Nothing
            )
        |> Maybe.withDefault []


hasPendingToolCalls : Conversation -> Bool
hasPendingToolCalls conv =
    conv.pendingJob == Nothing && not (List.isEmpty (lastAssistantToolCallsFor conv))


lastAssistantToolCalls : Model -> List ToolCall
lastAssistantToolCalls model =
    lastAssistantToolCallsFor (activeConversation model)


processNextToolCall : Model -> ( Model, Cmd Msg )
processNextToolCall model =
    case model.toolQueue of
        [] ->
            -- All tool calls for this round completed; send tool outputs back to the model
            let
                assistantMsg =
                    emptyAssistantMessage model.nextMsgId

                updatedConvs =
                    List.map
                        (\conv ->
                            if conv.id == model.activeId then
                                { conv | messages = conv.messages ++ [ assistantMsg ] }

                            else
                                conv
                        )
                        model.conversations

                nextModel =
                    { model
                        | conversations = updatedConvs
                        , nextMsgId = model.nextMsgId + 1
                        , streaming = True
                        , toolRound = model.toolRound + 1
                        , statusNotice = Nothing
                    }
            in
            launchAssistantStream assistantMsg.id nextModel

        nextCall :: rest ->
            let
                mRest =
                    { model | toolQueue = rest }
            in
            if nextCall.name == "web_fetch" then
                let
                    targetUrl =
                        extractUrlArg nextCall.arguments

                    userExplicitlyTypedUrl =
                        not (String.isEmpty targetUrl)
                            && promptContainsExactUrl targetUrl model.lastUserPrompt
                in
                if model.settings.confirmWebFetch && not userExplicitlyTypedUrl then
                    let
                        waiting =
                            { mRest
                                | pendingApproval = Just { call = nextCall, url = targetUrl }
                                , statusNotice = Just "Waiting for web_fetch approval…"
                            }
                    in
                    ( waiting, Cmd.batch [ persist waiting, scrollBottom () ] )

                else
                    let
                        running =
                            { mRest
                                | runningTool = Just nextCall
                                , statusNotice = Just ("Fetching " ++ targetUrl ++ "…")
                            }
                    in
                    ( running, Cmd.batch [ persist running, dispatchToolCall running nextCall, scrollBottom () ] )

            else
                let
                    label =
                        if nextCall.name == "run_python" then
                            "Running Python WASM sandbox…"

                        else if nextCall.name == "read_document" then
                            "Reading attached document…"

                        else if nextCall.name == "search_document" then
                            "Searching attached document…"

                        else if nextCall.name == "run_js" then
                            "Running JS WASM sandbox…"

                        else
                            "Running tool " ++ nextCall.name ++ "…"

                    running =
                        { mRest
                            | runningTool = Just nextCall
                            , statusNotice = Just label
                        }
                in
                ( running, Cmd.batch [ persist running, dispatchToolCall running nextCall, scrollBottom () ] )


continueAfterToolResult : Model -> ( Model, Cmd Msg )
continueAfterToolResult model =
    processNextToolCall model


appendToolResultMessage :
    { callId : String, name : String, ok : Bool, output : String, images : List String, generatedFiles : List GeneratedFile }
    -> Model
    -> Model
appendToolResultMessage res model =
    let
        toolMsg =
            { id = model.nextMsgId
            , role = ToolRole
            , content = res.output
            , reasoning = ""
            , stats = Nothing
            , toolCalls = []
            , toolCallId = Just res.callId
            , toolName = Just res.name
            , toolOk = res.ok
            , images = res.images
            , generatedFiles = res.generatedFiles
            }

        updatedConvs =
            List.map
                (\conv ->
                    if conv.id == model.activeId then
                        { conv | messages = conv.messages ++ [ toolMsg ] }

                    else
                        conv
                )
                model.conversations
    in
    { model
        | conversations = updatedConvs
        , nextMsgId = model.nextMsgId + 1
    }


maxToolOutputChars : Model -> Int
maxToolOutputChars model =
    case model.health of
        HealthOk h ->
            if h.maxContextLen > 0 && h.maxContextLen <= 4096 then
                3500

            else if h.maxContextLen > 0 && h.maxContextLen <= 8192 then
                6000

            else
                12000

        _ ->
            12000


dispatchToolCall : Model -> ToolCall -> Cmd Msg
dispatchToolCall model call =
    executeTool
        (Encode.object
            [ ( "callId", Encode.string call.id )
            , ( "name", Encode.string call.name )
            , ( "arguments", Encode.string call.arguments )
            , ( "apiKey", Encode.string model.settings.apiKey )
            , ( "maxOutputChars", Encode.int (maxToolOutputChars model) )
            , ( "availableTools", Encode.list Encode.string (buildEnabledToolNames model) )
            , ( "files"
              , Encode.object
                    (List.map (\f -> ( f.name, Encode.string f.content )) model.attachedFiles)
              )
            ]
        )


buildEnabledToolNames : Model -> List String
buildEnabledToolNames model =
    let
        ( srvFetch, srvQjs, srvPy ) =
            case model.health of
                HealthOk h ->
                    ( h.webFetch && not h.offline, h.quickjs, h.pyodide )

                _ ->
                    ( True, True, True )
    in
    (if model.settings.enableWebFetch && srvFetch then
        [ "web_fetch" ]

     else
        []
    )
        ++ (if model.settings.enableJsSandbox && srvQjs then
                [ "run_js" ]

            else
                []
           )
        ++ (if model.settings.enablePySandbox && srvPy then
                [ "run_python" ]

            else
                []
           )
        ++ (if not (List.isEmpty model.attachedFiles) then
                [ "read_document", "search_document" ]

            else
                []
           )


extractUrlArg : String -> String
extractUrlArg rawArgs =
    Decode.decodeString (Decode.field "url" Decode.string) rawArgs
        |> Result.withDefault rawArgs


isSafePngDataUrl : String -> Bool
isSafePngDataUrl url =
    String.startsWith "data:image/png;base64," url


isSafeDataImageUrl : String -> Bool
isSafeDataImageUrl url =
    String.startsWith "data:image/png;base64," url
        || String.startsWith "data:image/jpeg;base64," url
        || String.startsWith "data:image/webp;base64," url


isSafeDataFileUrl : String -> Bool
isSafeDataFileUrl url =
    String.startsWith "data:" url && String.contains ";base64," url


formatGeneratedFileSize : Int -> String
formatGeneratedFileSize bytes =
    if bytes < 1024 then
        String.fromInt bytes ++ " B"

    else if bytes < 1024 * 1024 then
        String.fromInt (bytes // 1024) ++ " KB"

    else
        String.fromFloat (toFloat ((bytes * 10) // (1024 * 1024)) / 10) ++ " MB"


promptContainsExactUrl : String -> String -> Bool
promptContainsExactUrl targetUrl prompt =
    let
        trimmedTarget =
            String.trim targetUrl

        stripLeading ch s =
            if String.startsWith ch s then
                stripLeading ch (String.dropLeft 1 s)

            else
                s

        stripTrailing ch s =
            if String.endsWith ch s then
                stripTrailing ch (String.dropRight 1 s)

            else
                s

        cleanToken tok =
            tok
                |> stripLeading "("
                |> stripLeading "["
                |> stripLeading "<"
                |> stripLeading "\""
                |> stripLeading "'"
                |> stripTrailing "."
                |> stripTrailing ","
                |> stripTrailing ";"
                |> stripTrailing ":"
                |> stripTrailing "!"
                |> stripTrailing "?"
                |> stripTrailing ")"
                |> stripTrailing "]"
                |> stripTrailing ">"
                |> stripTrailing "\""
                |> stripTrailing "'"
    in
    if String.isEmpty trimmedTarget then
        False

    else
        prompt
            |> String.words
            |> List.map cleanToken
            |> List.member trimmedTarget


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



-- TOOL DEFINITIONS


buildEnabledTools : Model -> List Encode.Value
buildEnabledTools model =
    let
        ( srvFetch, srvQjs, srvPy ) =
            case model.health of
                HealthOk h ->
                    ( h.webFetch && not h.offline, h.quickjs, h.pyodide )

                _ ->
                    ( True, True, True )

        webFetchTool =
            if model.settings.enableWebFetch && srvFetch then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_fetch" )
                            , ( "description", Encode.string "Fetch a public HTTP/HTTPS web page and return extracted readable text/Markdown." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "url"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Public http:// or https:// URL to fetch." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "url" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        jsTool =
            if model.settings.enableJsSandbox && srvQjs then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "run_js" )
                            , ( "description", Encode.string "Run JavaScript inside an isolated QuickJS WebAssembly sandbox (no network/DOM). Use console.log() or return a value. Any user-attached files are available read-only in global FILES[filename]." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "code"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "JavaScript code to execute." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "code" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        isCacheOnly =
            case model.health of
                HealthOk h ->
                    h.pyodideCacheMode == "cache-only"

                _ ->
                    False

        pyDesc =
            case model.pyodidePackages of
                Just pkgs ->
                    if isCacheOnly then
                        if List.isEmpty pkgs then
                            "Run Python inside an isolated Pyodide WebAssembly sandbox (no network, cache-only offline mode). Only Python standard library modules are currently cached (no third-party wheels). Attached files are available in FILES[filename] and /files/<filename>."

                        else
                            "Run Python inside an isolated Pyodide WebAssembly sandbox (no network, cache-only offline mode). Available pre-cached packages: " ++ String.join ", " pkgs ++ ". Attached files are available in FILES[filename] and /files/<filename>."

                    else if List.isEmpty pkgs then
                        "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile. For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

                    else
                        "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile; pre-cached packages: " ++ String.join ", " pkgs ++ ". For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

                Nothing ->
                    "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile. For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

        pyTool =
            if model.settings.enablePySandbox && srvPy then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "run_python" )
                            , ( "description", Encode.string pyDesc )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "code"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Python code to execute." )
                                                    ]
                                              )
                                            , ( "packages"
                                              , Encode.object
                                                    [ ( "type", Encode.string "array" )
                                                    , ( "items", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                    , ( "description", Encode.string "Optional Pyodide packages to load (e.g. ['numpy', 'pandas', 'matplotlib'])." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "code" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []
        docTools =
            if not (List.isEmpty model.attachedFiles) then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "read_document" )
                            , ( "description", Encode.string "Read a specific page, slide, sheet, or section of a user-attached PDF, Office document (DOCX/PPTX/XLSX/ODT/ODS/ODP), or text file. Prefer passing 'section' (e.g. '1') or using search_document first on large files." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "file"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Exact filename of the attached file." )
                                                    ]
                                              )
                                            , ( "section"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional page/slide/section number or range (e.g. '1', '1-3') or sheet name (e.g. 'Sheet1')." )
                                                    ]
                                              )
                                            , ( "start"
                                              , Encode.object
                                                    [ ( "type", Encode.string "integer" )
                                                    , ( "description", Encode.string "Optional character offset (default 0)." )
                                                    ]
                                              )
                                            , ( "limit"
                                              , Encode.object
                                                    [ ( "type", Encode.string "integer" )
                                                    , ( "description", Encode.string "Optional max characters to return (default 12000, max 16000)." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "file" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                , Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "search_document" )
                            , ( "description", Encode.string "Search for keywords across all pages, slides, sheets, or lines of an attached document and return matching snippets with locations." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "file"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Exact filename of the attached file." )
                                                    ]
                                              )
                                            , ( "query"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Case-insensitive search query." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "file", "query" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []
    in
    docTools ++ webFetchTool ++ jsTool ++ pyTool



-- HTTP & PERSISTENCE


fetchHealth : Cmd Msg
fetchHealth =
    Http.get
        { url = "/health"
        , expect = Http.expectJson GotHealth healthDecoder
        }


pyodideAvailableDecoder : Decoder (List String)
pyodideAvailableDecoder =
    optionalField "packages" (Decode.list Decode.string) []


postSelectModel : String -> String -> Cmd Msg
postSelectModel apiKey targetModel =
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
        , url = "/v1/models/select"
        , body = Http.jsonBody (Encode.object [ ( "model", Encode.string targetModel ) ])
        , expect = Http.expectJson GotSwitchModel healthDecoder
        , timeout = Just 180000
        , tracker = Nothing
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
            , ( "openTabIds", Encode.list Encode.string model.openTabIds )
            ]
        )



-- SUBSCRIPTIONS


subscriptions : Model -> Sub Msg
subscriptions _ =
    Sub.batch
        [ onStreamEvent StreamEventReceived
        , onJobEvent JobEventReceived
        , onHealthUpdate HealthPolled
        , onPyodideAvailable GotPyodideAvailable
        , onReconnect (\() -> BrowserReconnected)
        , onToolResult ToolResultReceived
        , onFilesAttached FilesAttached
        , onPhotosAttached PhotosAttached
        , onFilesSkipped FilesSkipped
        , onSwipeDelete DeleteChat
        ]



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
        [ a [ Attr.href "#main-content", Attr.class "skip-link" ] [ text "Skip to main content" ]
        , div
            [ Attr.classList [ ( "backdrop", True ), ( "open", model.sidebarOpen ) ]
            , Attr.attribute "aria-hidden" "true"
            , Events.onClick CloseSidebar
            ]
            []
        , viewSidebar model
        , main_ [ Attr.id "main-content", Attr.tabindex -1, Attr.class "main" ]
            [ viewTopbar model
            , viewQueuePanel model
            , viewMessages model conv
            , viewComposer model
            ]
        ]


type alias ServerCaps =
    { webFetch : Bool
    , quickjs : Bool
    , pyodide : Bool
    , pyodideCacheMode : String
    , docs : Bool
    , vision : Bool
    }


serverCaps : Model -> ServerCaps
serverCaps model =
    case model.health of
        HealthOk h ->
            { webFetch = h.webFetch
            , quickjs = h.quickjs
            , pyodide = h.pyodide
            , pyodideCacheMode = h.pyodideCacheMode
            , docs = h.docs
            , vision = h.vision
            }

        _ ->
            { webFetch = True
            , quickjs = True
            , pyodide = True
            , pyodideCacheMode = "disabled"
            , docs = False
            , vision = False
            }


hasActiveCapabilities : Model -> Bool
hasActiveCapabilities model =
    let
        caps =
            serverCaps model
    in
    model.settings.enableThinking
        || (model.settings.enableWebFetch && caps.webFetch)
        || (model.settings.enableJsSandbox && caps.quickjs)
        || (model.settings.enablePySandbox && caps.pyodide)


isAllowAllTools : Model -> Bool
isAllowAllTools model =
    let
        caps =
            serverCaps model

        s =
            model.settings

        hasAnyTool =
            caps.webFetch || caps.quickjs || caps.pyodide
    in
    hasAnyTool
        && (not caps.webFetch || (s.enableWebFetch && not s.confirmWebFetch))
        && (not caps.quickjs || s.enableJsSandbox)
        && (not caps.pyodide || s.enablePySandbox)


sidebarBrandTitle : Model -> String
sidebarBrandTitle model =
    case model.health of
        HealthOk h ->
            let
                t =
                    String.trim h.webuiTitle
            in
            if String.isEmpty t || t == "RKLLM Chat" then
                "RKLLM"

            else
                t

        _ ->
            "RKLLM"


viewSidebar : Model -> Html Msg
viewSidebar model =
    let
        caps =
            serverCaps model

        hasMessages =
            not (List.isEmpty (activeConversation model).messages)
    in
    aside
        ([ Attr.id "sidebar-drawer"
         , Attr.classList [ ( "sidebar", True ), ( "open", model.sidebarOpen ) ]
         , Attr.attribute "aria-label" "Menu and settings"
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
                ]
            , div [ Attr.class "sidebar-header-actions" ]
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon"
                    , Attr.title "New chat"
                    , Attr.attribute "aria-label" "New chat"
                    , Attr.disabled (isBusy model)
                    , Events.onClick NewChat
                    ]
                    [ Icons.squarePen 17 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon"
                    , Attr.title "Close menu"
                    , Attr.attribute "aria-label" "Close menu"
                    , Events.onClick CloseSidebar
                    ]
                    [ Icons.close 18 ]
                ]
            ]
        , div [ Attr.class "drawer-toggles" ]
            [ viewToggleChip
                { label = "Thinking"
                , title = "Send enable_thinking in requests (disable to skip reasoning tokens and save context)"
                , active = model.settings.enableThinking
                , icon = Icons.sparkles 14
                , msg = ToggleThinking
                }
            , if caps.webFetch then
                viewToggleChip
                    { label = "Web"
                    , title = "Enable SSRF-safe web_fetch tool"
                    , active = model.settings.enableWebFetch
                    , icon = Icons.globe 14
                    , msg = ToggleWebFetch
                    }

              else
                text ""
            , if caps.quickjs then
                viewToggleChip
                    { label = "JS"
                    , title = "Enable isolated QuickJS WASM sandbox"
                    , active = model.settings.enableJsSandbox
                    , icon = Icons.code 14
                    , msg = ToggleJsSandbox
                    }

              else
                text ""
            , if caps.pyodide then
                viewToggleChip
                    { label = "Python"
                    , title = "Enable isolated Pyodide WASM sandbox"
                    , active = model.settings.enablePySandbox
                    , icon = Icons.terminal 14
                    , msg = TogglePySandbox
                    }

              else
                text ""
            ]
        , div [ Attr.class "drawer-tabs", Attr.attribute "role" "tablist", Attr.attribute "aria-label" "Menu sections" ]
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
                , span [] [ text "Chats" ]
                ]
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
                , span [] [ text "Settings" ]
                ]
            ]
        , case model.drawerTab of
            ChatsTab ->
                Html.Keyed.node "div"
                    [ Attr.id "drawer-tabpanel-chats"
                    , Attr.class "chat-list"
                    , Attr.attribute "role" "tabpanel"
                    , Attr.attribute "aria-labelledby" "drawer-tab-chats"
                    ]
                    (List.map (\conv -> ( conv.id, viewChatItem model conv )) model.conversations)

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
                        [ text ("Deleted \"" ++ undo.conversation.title ++ "\"") ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn btn-sm chat-undo-btn"
                        , Attr.disabled (isBusy model)
                        , Events.onClick UndoDeleteChat
                        ]
                        [ Icons.rotateCcw 13
                        , span [] [ text "Undo" ]
                        ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.class "btn-icon btn-icon-xs"
                        , Attr.title "Dismiss"
                        , Attr.attribute "aria-label" "Dismiss undo"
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
                    , Attr.title "Export transcript as Markdown"
                    , Attr.attribute "aria-label" "Export Markdown"
                    , Attr.disabled (not hasMessages)
                    , Events.onClick (DownloadTranscript "md")
                    ]
                    [ Icons.download 14
                    , span [] [ text "MD" ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm drawer-action-btn"
                    , Attr.title "Export transcript + logs as JSON (API key redacted)"
                    , Attr.attribute "aria-label" "Export JSON"
                    , Attr.disabled (not hasMessages)
                    , Events.onClick (DownloadTranscript "json")
                    ]
                    [ Icons.braces 14
                    , span [] [ text "JSON" ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn btn-sm drawer-action-btn"
                    , Attr.title "Clear NPU KV cache"
                    , Attr.attribute "aria-label" "Clear NPU KV cache"
                    , Attr.disabled (isBusy model)
                    , Events.onClick ClearKvCache
                    ]
                    [ Icons.rotateCcw 14
                    , span [] [ text "KV" ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-sm"
                    , Attr.title "Refresh server status"
                    , Attr.attribute "aria-label" "Refresh server status"
                    , Events.onClick RefreshHealth
                    ]
                    [ Icons.refresh 14 ]
                ]
            , div [ Attr.class "drawer-status" ]
                [ case model.health of
                    HealthOk h ->
                        span []
                            [ text
                                ("Ctx "
                                    ++ String.fromInt h.maxContextLen
                                    ++ " · "
                                    ++ h.chatTemplate
                                    ++ (if h.checkpoint then
                                            " · ckpt"

                                        else
                                            ""
                                       )
                                )
                            ]

                    HealthLoading ->
                        span [] [ text "Connecting to RKLLM…" ]

                    HealthError err ->
                        span [] [ text err ]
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


viewDrawerSettings : Model -> ServerCaps -> Html Msg
viewDrawerSettings model caps =
    let
        hasAnyTool =
            caps.webFetch || caps.quickjs || caps.pyodide
    in
    div
        [ Attr.id "drawer-tabpanel-settings"
        , Attr.class "drawer-settings"
        , Attr.attribute "role" "tabpanel"
        , Attr.attribute "aria-labelledby" "drawer-tab-settings"
        ]
        [ viewModelSettingField model
        , if hasAnyTool then
            div [ Attr.class "field" ]
                [ label
                    [ Attr.class "toggle-pill"
                    , Attr.title "Enable all available tools and run all tool calls without confirmation"
                    ]
                    [ input
                        [ Attr.type_ "checkbox"
                        , Attr.checked (isAllowAllTools model)
                        , Events.onClick ToggleAllowAllTools
                        ]
                        []
                    , span [] [ text "Allow all tool calls" ]
                    ]
                ]

          else
            text ""
        , if caps.webFetch then
            div [ Attr.class "field" ]
                [ label [ Attr.class "toggle-pill" ]
                    [ input
                        [ Attr.type_ "checkbox"
                        , Attr.checked model.settings.confirmWebFetch
                        , Events.onClick ToggleConfirmWebFetch
                        ]
                        []
                    , span [] [ text "Confirm web_fetch URLs" ]
                    ]
                ]

          else
            text ""
        , div [ Attr.class "field" ]
            [ label
                [ Attr.class "toggle-pill"
                , Attr.title "Automatically drop oldest turns from outgoing requests when approaching the model context limit"
                ]
                [ input
                    [ Attr.type_ "checkbox"
                    , Attr.checked model.settings.autoTrimContext
                    , Events.onClick ToggleAutoTrimContext
                    ]
                    []
                , span [] [ text "Auto-trim near context limit" ]
                ]
            ]
        , div [ Attr.class "field" ]
            [ label [ Attr.for "setting-system-prompt" ] [ text "System Prompt" ]
            , textarea
                [ Attr.id "setting-system-prompt"
                , Attr.rows 3
                , Attr.value model.settings.systemPrompt
                , Events.onInput UpdateSystemPrompt
                ]
                []
            ]
        , div [ Attr.class "field-row" ]
            [ div [ Attr.class "field" ]
                [ label [ Attr.for "setting-temperature" ] [ text "Temperature" ]
                , input
                    [ Attr.id "setting-temperature"
                    , Attr.type_ "number"
                    , Attr.step "0.1"
                    , Attr.min "0"
                    , Attr.max "2"
                    , Attr.placeholder "Auto"
                    , Attr.value model.settings.temperature
                    , Events.onInput UpdateTemperature
                    ]
                    []
                ]
            , div [ Attr.class "field" ]
                [ label [ Attr.for "setting-max-tokens" ] [ text "Max Tokens" ]
                , input
                    [ Attr.id "setting-max-tokens"
                    , Attr.type_ "number"
                    , Attr.min "1"
                    , Attr.placeholder "Auto"
                    , Attr.value model.settings.maxTokens
                    , Events.onInput UpdateMaxTokens
                    ]
                    []
                ]
            ]
        , div [ Attr.class "field" ]
            [ span [ Attr.class "field-label", Attr.id "setting-theme-label" ] [ text "Theme" ]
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
                    [ ( "auto", "Auto" ), ( "light", "Light" ), ( "dark", "Dark" ) ]
                )
            ]
        , div [ Attr.class "field" ]
            [ label [ Attr.for "setting-api-key" ] [ text "API Key" ]
            , input
                [ Attr.id "setting-api-key"
                , Attr.type_ "password"
                , Attr.placeholder "Optional bearer token"
                , Attr.value model.settings.apiKey
                , Events.onInput UpdateApiKey
                ]
                []
            ]
        ]


viewModelSettingField : Model -> Html Msg
viewModelSettingField model =
    case model.health of
        HealthOk h ->
            let
                availableModels =
                    if List.isEmpty h.models then
                        [ h.model ]

                    else if List.member h.model h.models then
                        h.models

                    else
                        h.model :: h.models

                shownModel =
                    model.switchingModel
                        |> Maybe.withDefault
                            (h.switchingTo |> Maybe.withDefault h.model)
            in
            div [ Attr.class "field" ]
                [ if List.length availableModels > 1 then
                    label [ Attr.for "setting-active-model" ] [ text "Active Model" ]

                  else
                    span [ Attr.class "field-label" ] [ text "Active Model" ]
                , if List.length availableModels > 1 then
                    select
                        [ Attr.id "setting-active-model"
                        , Attr.class "settings-model-select"
                        , Attr.attribute "aria-label" "Select active NPU model"
                        , Attr.title "Switch active RKLLM model on NPU"
                        , Attr.disabled (isBusy model)
                        , Events.onInput SelectModel
                        ]
                        (List.map
                            (\mid ->
                                option
                                    [ Attr.value mid
                                    , Attr.selected (mid == shownModel)
                                    ]
                                    [ text
                                        (if model.switchingModel == Just mid || h.switchingTo == Just mid then
                                            mid ++ " (loading…)"

                                         else
                                            mid
                                        )
                                    ]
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
                        , span [ Attr.class "model-pill-name" ] [ text h.model ]
                        ]
                ]

        HealthLoading ->
            div [ Attr.class "field" ]
                [ span [ Attr.class "field-label" ] [ text "Active Model" ]
                , span [ Attr.style "font-size" "12.5px", Attr.style "color" "var(--text-muted)" ] [ text "Connecting…" ]
                ]

        HealthError _ ->
            div [ Attr.class "field" ]
                [ span [ Attr.class "field-label" ] [ text "Active Model" ]
                , span [ Attr.style "font-size" "12.5px", Attr.style "color" "var(--danger)" ] [ text "Offline" ]
                ]


viewChatItem : Model -> Conversation -> Html Msg
viewChatItem model conv =
    let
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
                , Attr.title "Delete chat"
                , Attr.attribute "aria-label" ("Delete " ++ conv.title)
                , Attr.tabindex -1
                , Attr.disabled deleteDisabled
                , Events.onClick (DeleteChat conv.id)
                ]
                [ Icons.trash 15
                , span [ Attr.class "chat-item-swipe-label" ] [ text "Delete" ]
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
                [ Icons.messageSquare 14
                , span [ Attr.class "chat-item-text" ] [ text conv.title ]
                , case conv.pendingJob of
                    Just _ ->
                        span
                            [ Attr.class "chat-pending-dot"
                            , Attr.title "Background generation in progress"
                            ]
                            []

                    Nothing ->
                        text ""
                ]
            , button
                [ Attr.type_ "button"
                , Attr.class "chat-item-del"
                , Attr.title "Delete chat"
                , Attr.attribute "aria-label" ("Delete " ++ conv.title)
                , Attr.disabled deleteDisabled
                , Events.onClick (DeleteChat conv.id)
                ]
                [ Icons.trash 14 ]
            ]
        ]


viewTopbar : Model -> Html Msg
viewTopbar model =
    let
        ( dotClass, dotTitle ) =
            case model.health of
                HealthLoading ->
                    ( "status-dot", "Connecting…" )

                HealthError _ ->
                    ( "status-dot err", "Server unreachable (Offline mode) — click to retry" )

                HealthOk h ->
                    let
                        isSwitching =
                            model.switchingModel /= Nothing || h.switchingTo /= Nothing

                        offlineSuffix =
                            if h.offline then
                                " · Internet offline"

                            else
                                ""
                    in
                    if isSwitching then
                        ( "status-dot busy", h.model ++ " · Switching model (+10s reload)" ++ offlineSuffix )

                    else if h.busy || isBusy model then
                        ( "status-dot busy", h.model ++ " · Busy" ++ offlineSuffix ++ " (click to refresh)" )

                    else
                        ( "status-dot ok", h.model ++ " · Ready" ++ offlineSuffix ++ " (click to refresh)" )

        openTabs =
            model.openTabIds
                |> List.filterMap (\tid -> conversationById tid model)

        tabBar =
            div [ Attr.class "chat-tabs", Attr.attribute "role" "tablist", Attr.attribute "aria-label" "Open chats" ]
                (List.map (viewTopbarTab model) openTabs)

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
                                        String.fromInt act.completionTokens ++ " tok"

                                    else if act.phase == "prefill" then
                                        "Prefill " ++ formatDurationShort act.elapsedMs

                                    else if act.phase == "vision" then
                                        "Vision"

                                    else if act.phase == "switching_model" then
                                        "Loading…"

                                    else
                                        "Busy " ++ formatDurationShort act.elapsedMs

                                Nothing ->
                                    if h.switchingTo /= Nothing then
                                        "Loading…"

                                    else
                                        "Busy"

                        pillLabel =
                            if qDepth > 0 then
                                "Q:" ++ String.fromInt qDepth ++ " · " ++ activeShort

                            else if h.busy || h.queue.busy then
                                activeShort

                            else
                                "Queue: 0"
                    in
                    if showPill then
                        button
                            [ Attr.type_ "button"
                            , Attr.classList
                                [ ( "queue-pill", True )
                                , ( "has-queue", qDepth > 0 )
                                , ( "open", model.queuePanelOpen )
                                ]
                            , Attr.title "Show live NPU queue details"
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
                , Attr.title "Chats, tools & settings"
                , Attr.attribute "aria-label" "Open menu and settings"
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
            , button
                [ Attr.type_ "button"
                , Attr.class "status-dot-btn"
                , Attr.title dotTitle
                , Attr.attribute "aria-label" dotTitle
                , Events.onClick RefreshHealth
                ]
                [ span [ Attr.class dotClass, Attr.attribute "aria-hidden" "true" ] [] ]
            , tabBar
            , queueBadge
            ]
        , div [ Attr.class "topbar-right" ]
            [ viewContextBadge model
            , button
                [ Attr.type_ "button"
                , Attr.class "btn-icon"
                , Attr.title "New chat"
                , Attr.attribute "aria-label" "New chat"
                , Attr.disabled (not (canSwitchChat model))
                , Events.onClick NewChat
                ]
                [ Icons.squarePen 18 ]
            ]
        ]


viewTopbarTab : Model -> Conversation -> Html Msg
viewTopbarTab model conv =
    let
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
            , Attr.title conv.title
            , Attr.disabled selectDisabled
            , Events.onClick (SelectChat conv.id)
            ]
            [ if conv.pendingJob /= Nothing || hasPendingToolCalls conv then
                span [ Attr.class "chat-tab-dot", Attr.attribute "aria-hidden" "true", Attr.title "Generation or tool call in progress" ] []

              else
                text ""
            , span [ Attr.class "chat-tab-title" ] [ text conv.title ]
            , if conv.pendingJob /= Nothing || hasPendingToolCalls conv then
                span [ Attr.class "sr-only" ] [ text " (in progress)" ]

              else
                text ""
            ]
        , button
            [ Attr.type_ "button"
            , Attr.class "chat-tab-close"
            , Attr.title "Close tab (keeps chat in sidebar)"
            , Attr.attribute "aria-label" ("Close tab " ++ conv.title)
            , Attr.disabled closeDisabled
            , Events.onClick (CloseChatTab conv.id)
            ]
            [ Icons.close 11 ]
        ]


viewContextBadge : Model -> Html Msg
viewContextBadge model =
    let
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
                        formatTokensCompact used ++ "/" ++ formatTokensCompact h.maxContextLen
                in
                span
                    [ Attr.classList
                        [ ( "ctx-pill", True )
                        , ( levelClass, not (String.isEmpty levelClass) )
                        ]
                    , Attr.title
                        ("Estimated context usage: "
                            ++ String.fromInt used
                            ++ " / "
                            ++ String.fromInt h.maxContextLen
                            ++ " tokens ("
                            ++ String.fromInt pct
                            ++ "%)"
                        )
                    ]
                    [ text labelText ]

            else
                text ""

        _ ->
            text ""


formatDurationShort : Float -> String
formatDurationShort ms =
    let
        totalSecs =
            round (ms / 1000.0)
    in
    if totalSecs < 60 then
        String.fromInt (max 0 totalSecs) ++ "s"

    else
        let
            mins =
                totalSecs // 60

            remSecs =
                modBy 60 totalSecs
        in
        String.fromInt mins ++ "m" ++ String.fromInt remSecs ++ "s"


formatPhaseLabel : String -> String
formatPhaseLabel phase =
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


viewQueuePanel : Model -> Html Msg
viewQueuePanel model =
    if not model.queuePanelOpen then
        text ""

    else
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
                                                    " · " ++ formatOneDecimal tps ++ " tok/s"

                                                else
                                                    ""

                                            Nothing ->
                                                ""

                                    tokPart =
                                        if act.completionTokens > 0 then
                                            " · " ++ String.fromInt act.completionTokens ++ " tok"

                                        else
                                            ""

                                    srcTag =
                                        if act.isAsync then
                                            "async"

                                        else
                                            "client"
                                in
                                div [ Attr.class "queue-panel-row active" ]
                                    [ span [ Attr.class "queue-tag active" ] [ text "NPU" ]
                                    , span [ Attr.class "queue-row-main" ]
                                        [ text
                                            (formatPhaseLabel act.phase
                                                ++ " · "
                                                ++ act.model
                                                ++ tokPart
                                                ++ tpsPart
                                                ++ " · "
                                                ++ formatDurationShort act.elapsedMs
                                            )
                                        ]
                                    , span [ Attr.class "queue-src-tag" ] [ text srcTag ]
                                    ]

                            Nothing ->
                                div [ Attr.class "queue-panel-empty" ]
                                    [ text "NPU is currently idle." ]

                    waitingRows =
                        if List.isEmpty q.items then
                            [ div [ Attr.class "queue-panel-empty" ]
                                [ text "No requests waiting in queue." ]
                            ]

                        else
                            List.map
                                (\item ->
                                    div [ Attr.class "queue-panel-row" ]
                                        [ span [ Attr.class "queue-tag" ] [ text ("#" ++ String.fromInt item.position) ]
                                        , span [ Attr.class "queue-row-main" ]
                                            [ text
                                                (item.kind
                                                    ++ " · "
                                                    ++ item.model
                                                    ++ " · waiting "
                                                    ++ formatDurationShort item.waitMs
                                                )
                                            ]
                                        , span [ Attr.class "queue-src-tag" ]
                                            [ text
                                                (if item.isAsync then
                                                    "async"

                                                 else
                                                    "client"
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
                    , Attr.attribute "aria-label" "NPU queue details"
                    ]
                    [ div [ Attr.class "queue-panel-inner" ]
                        [ div [ Attr.class "queue-panel-header" ]
                            [ span [ Attr.class "queue-panel-title" ]
                                [ text
                                    ("NPU Queue ("
                                        ++ String.fromInt (max h.queued q.depth)
                                        ++ " waiting)"
                                    )
                                ]
                            , div [ Attr.class "queue-panel-actions" ]
                                [ button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn-icon btn-icon-xs"
                                    , Attr.title "Refresh queue"
                                    , Attr.attribute "aria-label" "Refresh queue"
                                    , Events.onClick RefreshHealth
                                    ]
                                    [ Icons.refresh 13 ]
                                , button
                                    [ Attr.type_ "button"
                                    , Attr.class "btn-icon btn-icon-xs"
                                    , Attr.title "Close queue panel"
                                    , Attr.attribute "aria-label" "Close queue panel"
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
                                ("Context "
                                    ++ String.fromInt pct
                                    ++ "% full ("
                                    ++ formatTokensCompact used
                                    ++ " / "
                                    ++ formatTokensCompact h.maxContextLen
                                    ++ " tok)"
                                    ++ (if model.settings.autoTrimContext then
                                            " · auto-trim active"

                                        else
                                            ""
                                       )
                                )
                            ]
                        , if canTrim then
                            button
                                [ Attr.type_ "button"
                                , Attr.class "btn btn-sm"
                                , Attr.disabled (isBusy model)
                                , Events.onClick TrimConversationContext
                                ]
                                [ text "Trim oldest" ]

                          else
                            text ""
                        ]

                else
                    text ""

            else
                text ""

        _ ->
            text ""


viewMessages : Model -> Conversation -> Html Msg
viewMessages model conv =
    div
        [ Attr.class "messages"
        , Attr.id "messages-scroll"
        , Attr.attribute "role" "region"
        , Attr.attribute "aria-label" "Chat messages"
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
                        , Attr.title "Dismiss"
                        , Attr.attribute "aria-label" "Dismiss error"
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
            in
            div [ Attr.class "messages-inner" ]
                (h1 [ Attr.class "sr-only" ] [ text conv.title ]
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
                        in
                        viewMessage
                            model.copiedBlockId
                            isActiveStream
                            msgPendingJob
                            m
                    )
                    conv.messages
                )
        , case model.pendingApproval of
            Just pending ->
                viewApprovalCard pending

            Nothing ->
                text ""
        ]


viewApprovalCard : PendingApproval -> Html Msg
viewApprovalCard pending =
    let
        ( baseUrl, queryPart ) =
            case String.split "?" pending.url of
                base :: q :: rest ->
                    ( base, "?" ++ String.join "?" (q :: rest) )

                _ ->
                    ( pending.url, "" )
    in
    div
        [ Attr.class "approval-card"
        , Attr.attribute "role" "region"
        , Attr.attribute "aria-label" "Web fetch approval"
        ]
        [ div [ Attr.class "approval-title" ]
            [ Icons.shieldAlert 15
            , span [] [ text "Approve web_fetch?" ]
            ]
        , div [ Attr.class "approval-url" ]
            [ span [] [ text baseUrl ]
            , if String.isEmpty queryPart then
                text ""

              else
                span [ Attr.class "approval-query" ] [ text queryPart ]
            ]
        , div [ Attr.class "approval-actions" ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "btn btn-sm btn-danger"
                , Events.onClick DenyPendingTool
                ]
                [ Icons.close 13
                , span [] [ text "Deny" ]
                ]
            , button
                [ Attr.type_ "button"
                , Attr.class "btn btn-sm btn-primary"
                , Events.onClick ApprovePendingTool
                ]
                [ Icons.check 13
                , span [] [ text "Allow" ]
                ]
            ]
        ]


viewEmptyState : Model -> Html Msg
viewEmptyState model =
    let
        modelTitle =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "RKLLM"

        chips =
            case model.health of
                HealthOk h ->
                    [ span [ Attr.class "chip" ] [ text (String.fromInt h.maxContextLen ++ " ctx") ]
                    , if h.webFetch then
                        span [ Attr.class "chip" ] [ Icons.globe 12, text "Web" ]

                      else
                        text ""
                    , if h.quickjs then
                        span [ Attr.class "chip" ] [ Icons.code 12, text "JS" ]

                      else
                        text ""
                    , if h.pyodide then
                        span [ Attr.class "chip" ] [ Icons.terminal 12, text "Python" ]

                      else
                        text ""
                    , if h.docs then
                        span [ Attr.class "chip" ] [ Icons.fileText 12, text "Docs" ]

                      else
                        text ""
                    , if h.vision then
                        span [ Attr.class "chip" ] [ Icons.camera 12, text "Vision" ]

                      else
                        text ""
                    ]

                _ ->
                    []
    in
    div [ Attr.class "empty-state" ]
        [ img [ Attr.src "/icon.svg", Attr.alt "RKLLM", Attr.class "empty-logo" ] []
        , h1 [] [ text modelTitle ]
        , p [] [ text "On-device chat · open menu for tools & settings" ]
        , div [ Attr.class "meta-chips" ] chips
        , div [ Attr.class "starters" ]
            [ starterButton "Explain how RK3588 unified RAM works with the NPU."
            , starterButton "Write a concise bash script to check free RAM and NPU load."
            , starterButton "Calculate compound interest for 10,000 at 5.2% over 15 years using run_js."
            ]
        ]


starterButton : String -> Html Msg
starterButton promptText =
    button
        [ Attr.type_ "button"
        , Attr.class "starter"
        , Events.onClick (SendStarter promptText)
        ]
        [ text promptText ]


viewMessage : Maybe String -> Bool -> Maybe PendingJob -> ChatMessage -> Html Msg
viewMessage copiedBlockId isActiveStream maybePendingJob message =
    case message.role of
        UserRole ->
            let
                safePhotos =
                    List.filter isSafeDataImageUrl message.images
            in
            div [ Attr.class "msg user" ]
                [ div [ Attr.class "bubble" ]
                    [ if List.isEmpty safePhotos then
                        text ""

                      else
                        div [ Attr.class "user-images" ]
                            (List.map
                                (\srcUrl -> img [ Attr.src srcUrl, Attr.alt "Attached photo" ] [])
                                safePhotos
                            )
                    , text message.content
                    ]
                ]

        ToolRole ->
            let
                tName =
                    Maybe.withDefault "tool" message.toolName

                badgeClass =
                    if message.toolOk then
                        "tool-badge ok"

                    else
                        "tool-badge err"

                badgeText =
                    if message.toolOk then
                        "ok"

                    else
                        "error"
            in
            div [ Attr.class "msg assistant" ]
                [ div [ Attr.class "bubble bubble-tool" ]
                    [ details [ Attr.class "tool-card" ]
                        [ summary []
                            [ span [ Attr.class "summary-label" ]
                                [ Icons.wrench 13
                                , text tName
                                ]
                            , span [ Attr.class badgeClass ] [ text badgeText ]
                            ]
                        , div [ Attr.class "tool-body" ] [ text message.content ]
                        ]
                    , let
                        safeImgs =
                            List.filter isSafePngDataUrl message.images
                      in
                      if List.isEmpty safeImgs then
                        text ""

                      else
                        div [ Attr.class "tool-images" ]
                            (List.map
                                (\srcUrl -> img [ Attr.src srcUrl, Attr.alt "Chart output" ] [])
                                safeImgs
                            )
                    , let
                        safeOutFiles =
                            List.filter (\f -> isSafeDataFileUrl f.dataUrl && not (String.isEmpty f.name)) message.generatedFiles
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
                                        , text (f.name ++ " (" ++ formatGeneratedFileSize f.size ++ ")")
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
                                        "Offline — continuing on server (auto-reconnecting…)"

                                    else if pj.status == "submitting" then
                                        "Submitting to server…"

                                    else if pj.status == "queued" then
                                        let
                                            posText =
                                                case pj.queuePosition of
                                                    Just pos ->
                                                        if pos > 0 then
                                                            "#" ++ String.fromInt pos
                                                                ++ (if pj.queueDepth > 0 then
                                                                        " of " ++ String.fromInt (max pos pj.queueDepth)

                                                                    else
                                                                        ""
                                                                   )

                                                        else
                                                            "next"

                                                    Nothing ->
                                                        if pj.queueDepth > 0 then
                                                            String.fromInt pj.queueDepth ++ " in queue"

                                                        else
                                                            "waiting"
                                        in
                                        "Queued (" ++ posText ++ ") · Safe to go offline or close tab"

                                    else if pj.status == "switching_model" then
                                        "Loading model on NPU · Safe to go offline"

                                    else if pj.status == "vision" then
                                        "Encoding image(s) on NPU · Safe to go offline"

                                    else if pj.status == "prefill" then
                                        "Prefilling prompt on NPU · Safe to go offline"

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
                                    [ Attr.class "thinking-box", Attr.attribute "open" "open" ]

                                else
                                    [ Attr.class "thinking-box" ]
                        in
                        details detailsAttrs
                            [ summary []
                                [ span [ Attr.class "summary-label" ]
                                    [ Icons.sparkles 13
                                    , text
                                        (if thinkingOpen then
                                            "Thinking…"

                                         else
                                            "Reasoning"
                                        )
                                    ]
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
                                    [ span [ Attr.class "cursor", Attr.attribute "aria-hidden" "true" ] [] ]

                                else
                                    []
                               )
                        )
                    , if List.isEmpty message.toolCalls then
                        text ""

                      else
                        div [ Attr.style "margin-top" "8px" ]
                            (List.map viewToolCallCard message.toolCalls)
                    ]
                , case message.stats of
                    Just st ->
                        viewStats st

                    Nothing ->
                        text ""
                ]


viewToolCallCard : ToolCall -> Html Msg
viewToolCallCard tc =
    details [ Attr.class "tool-card" ]
        [ summary []
            [ span [ Attr.class "summary-label" ]
                [ Icons.wrench 13
                , text tc.name
                ]
            , span [ Attr.class "tool-badge" ] [ text "call" ]
            ]
        , div [ Attr.class "tool-body" ] [ text tc.arguments ]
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

        cachedPart =
            if st.cachedTokens > 0 then
                " (" ++ String.fromInt st.cachedTokens ++ " cached)"

            else
                ""

        toksText =
            if st.promptTokens > 0 || st.completionTokens > 0 then
                String.fromInt st.promptTokens
                    ++ cachedPart
                    ++ "→"
                    ++ String.fromInt st.completionTokens
                    ++ " tok"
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
    let
        caps =
            serverCaps model

        hasAttachments =
            not (List.isEmpty model.attachedFiles) || not (List.isEmpty model.pendingPhotos)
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
                            , Attr.title "Dismiss"
                            , Attr.attribute "aria-label" "Dismiss notice"
                            , Events.onClick DismissNotice
                            ]
                            [ Icons.close 12 ]

                      else
                        text ""
                    ]

            Nothing ->
                text ""
        , viewQueuedPromptsBar model
        , if not hasAttachments then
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
                                    " (" ++ String.fromInt (max 1 (f.size // 1024)) ++ " KB)"
                        in
                        span [ Attr.class "file-chip", Attr.title (f.name ++ meta) ]
                            [ Icons.fileText 13
                            , span [ Attr.class "file-chip-name" ] [ text f.name ]
                            , button
                                [ Attr.type_ "button"
                                , Attr.title "Remove file"
                                , Attr.attribute "aria-label" ("Remove " ++ f.name)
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
                                    , Attr.title "Remove photo"
                                    , Attr.attribute "aria-label" ("Remove " ++ photo.name)
                                    , Events.onClick (RemovePendingPhoto idx)
                                    ]
                                    [ Icons.close 12 ]
                                ]
                        )
                        model.pendingPhotos
                )
        , div [ Attr.class "composer" ]
            [ button
                [ Attr.type_ "button"
                , Attr.class "btn-icon composer-icon-btn"
                , Attr.title "Attach PDF, Office (DOCX/PPTX/XLSX/ODT/ODS/ODP), CSV/JSON/text file"
                , Attr.attribute "aria-label" "Attach file"
                , Attr.disabled (isBusy model)
                , Events.onClick PickFiles
                ]
                [ Icons.paperclip 18 ]
            , if caps.vision then
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon composer-icon-btn"
                    , Attr.title "Take a photo or choose an image"
                    , Attr.attribute "aria-label" "Attach photo"
                    , Attr.disabled (model.switchingModel /= Nothing)
                    , Events.onClick PickPhotos
                    ]
                    [ Icons.camera 18 ]

              else
                text ""
            , textarea
                [ Attr.id "composer-input"
                , Attr.attribute "aria-label" "Message input"
                , Attr.attribute "enterkeyhint" "enter"
                , Attr.placeholder
                    (if isBusy model then
                        "Queue next prompt…"

                     else
                        "Message…"
                    )
                , Attr.rows 1
                , Attr.value model.draft
                , Attr.disabled (model.switchingModel /= Nothing)
                , Events.onInput UpdateDraft
                , onEnterSend SendPrompt
                ]
                []
            , viewComposerSendButton model
            ]
        ]


viewComposerSendButton : Model -> Html Msg
viewComposerSendButton model =
    let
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
                                " · Context: "
                                    ++ formatTokensCompact used
                                    ++ " / "
                                    ++ formatTokensCompact h.maxContextLen
                                    ++ " tok ("
                                    ++ String.fromInt pct
                                    ++ "%)"
                        in
                        ( Icons.contextRing ratio levelClass, hint )

                    else
                        ( text "", "" )

                _ ->
                    ( text "", "" )

        hasDraftToQueue =
            not (String.isEmpty (String.trim model.draft)) || not (List.isEmpty model.pendingPhotos)

        actionBtn =
            if isBusy model then
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-danger composer-send-btn"
                    , Attr.title ("Stop" ++ ctxHint)
                    , Attr.attribute "aria-label" "Stop generation"
                    , Events.onClick AbortGeneration
                    ]
                    [ Icons.stopSquare 14 ]

            else
                button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-primary composer-send-btn"
                    , Attr.title ("Send" ++ ctxHint)
                    , Attr.attribute "aria-label" "Send message"
                    , Attr.disabled (not hasDraftToQueue)
                    , Events.onClick SendPrompt
                    ]
                    [ Icons.arrowUp 17 ]
    in
    div [ Attr.style "display" "inline-flex", Attr.style "align-items" "center" ]
        [ if isBusy model && hasDraftToQueue then
            button
                [ Attr.type_ "button"
                , Attr.class "btn-icon btn-primary composer-queue-btn"
                , Attr.title "Queue next prompt (Enter)"
                , Attr.attribute "aria-label" "Queue next prompt"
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
        conv =
            activeConversation model
    in
    if List.isEmpty conv.queuedPrompts then
        text ""

    else
        div [ Attr.class "queued-bar", Attr.attribute "role" "list", Attr.attribute "aria-label" "Queued prompts" ]
            (List.indexedMap (viewQueuedItem model) conv.queuedPrompts)


viewQueuedItem : Model -> Int -> QueuedPrompt -> Html Msg
viewQueuedItem model idx qp =
    let
        badgeLabel =
            if idx == 0 then
                "Next"

            else
                "#" ++ String.fromInt (idx + 1)

        photoLabel =
            if List.isEmpty qp.photos then
                text ""

            else
                span [ Attr.class "queued-photos" ]
                    [ text ("[" ++ String.fromInt (List.length qp.photos) ++ " img]") ]
    in
    if model.editingQueuedId == Just qp.id then
        div [ Attr.class "queued-item", Attr.attribute "role" "listitem" ]
            [ span [ Attr.class "queued-badge" ] [ text badgeLabel ]
            , input
                [ Attr.class "queued-edit-input"
                , Attr.attribute "aria-label" "Edit queued prompt"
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
                    , Attr.title "Save edit"
                    , Attr.attribute "aria-label" "Save queued prompt"
                    , Events.onClick SaveEditQueuedPrompt
                    ]
                    [ Icons.check 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title "Cancel edit"
                    , Attr.attribute "aria-label" "Cancel edit"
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
                    , Attr.title "Move up in queue"
                    , Attr.attribute "aria-label" "Move queued prompt up"
                    , Attr.disabled (idx == 0)
                    , Events.onClick (MoveQueuedPrompt qp.id -1)
                    ]
                    [ text "↑" ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title "Move down in queue"
                    , Attr.attribute "aria-label" "Move queued prompt down"
                    , Attr.disabled (idx >= List.length (activeConversation model).queuedPrompts - 1)
                    , Events.onClick (MoveQueuedPrompt qp.id 1)
                    ]
                    [ text "↓" ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title "Force send now (stop current & send)"
                    , Attr.attribute "aria-label" "Force send queued prompt"
                    , Events.onClick (ForceQueuedPrompt qp.id)
                    ]
                    [ Icons.arrowUp 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title "Edit queued prompt"
                    , Attr.attribute "aria-label" "Edit queued prompt"
                    , Events.onClick (StartEditQueuedPrompt qp.id)
                    ]
                    [ Icons.pencil 12 ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "btn-icon btn-icon-xs"
                    , Attr.title "Remove queued prompt"
                    , Attr.attribute "aria-label" "Remove queued prompt"
                    , Events.onClick (RemoveQueuedPrompt qp.id)
                    ]
                    [ Icons.close 12 ]
                ]
            ]


onQueuedEditKeyDown : Html.Attribute Msg
onQueuedEditKeyDown =
    Events.preventDefaultOn "keydown"
        (Decode.field "key" Decode.string
            |> Decode.map
                (\key ->
                    if key == "Enter" then
                        ( SaveEditQueuedPrompt, True )

                    else if key == "Escape" then
                        ( CancelEditQueuedPrompt, True )

                    else
                        ( NoOp, False )
                )
        )


onEnterSend : Msg -> Html.Attribute Msg
onEnterSend msg =
    Events.preventDefaultOn "keydown"
        (Decode.map5
            (\key shift ctrl meta alt ->
                if key == "Enter" && (shift || ctrl || meta || alt) then
                    ( msg, True )

                else
                    ( NoOp, False )
            )
            (Decode.field "key" Decode.string)
            (Decode.field "shiftKey" Decode.bool)
            (Decode.field "ctrlKey" Decode.bool)
            (Decode.field "metaKey" Decode.bool)
            (Decode.field "altKey" Decode.bool)
        )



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

                isCopied =
                    copiedBlockId == Just blockId
            in
            div [ Attr.class "code-block" ]
                [ div [ Attr.class "code-header" ]
                    [ span [] [ text labelText ]
                    , button
                        [ Attr.type_ "button"
                        , Attr.classList [ ( "code-copy", True ), ( "copied", isCopied ) ]
                        , Attr.title
                            (if isCopied then
                                "Copied"

                             else
                                "Copy code"
                            )
                        , Attr.attribute "aria-label"
                            (if isCopied then
                                "Copied"

                             else
                                "Copy code"
                            )
                        , Events.onClick (CopyCode blockId content)
                        ]
                        [ if isCopied then
                            Icons.check 13

                          else
                            Icons.copy 13
                        ]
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
    Decode.map4 PersistedState
        (Decode.field "conversations" (Decode.list conversationDecoder))
        (Decode.field "activeId" Decode.string)
        (Decode.field "settings" settingsDecoder)
        (optionalField "openTabIds" (Decode.list Decode.string) [])


optionalField : String -> Decoder a -> a -> Decoder a
optionalField name dec fallback =
    Decode.oneOf [ Decode.field name dec, Decode.succeed fallback ]


settingsDecoder : Decoder Settings
settingsDecoder =
    Decode.succeed Settings
        |> andMap (optionalField "systemPrompt" Decode.string defaultSettings.systemPrompt)
        |> andMap (optionalField "enableThinking" Decode.bool defaultSettings.enableThinking)
        |> andMap (optionalField "temperature" Decode.string defaultSettings.temperature)
        |> andMap (optionalField "maxTokens" Decode.string defaultSettings.maxTokens)
        |> andMap (optionalField "apiKey" Decode.string defaultSettings.apiKey)
        |> andMap (optionalField "enableWebFetch" Decode.bool defaultSettings.enableWebFetch)
        |> andMap (optionalField "enableJsSandbox" Decode.bool defaultSettings.enableJsSandbox)
        |> andMap (optionalField "enablePySandbox" Decode.bool defaultSettings.enablePySandbox)
        |> andMap (optionalField "confirmWebFetch" Decode.bool defaultSettings.confirmWebFetch)
        |> andMap (optionalField "autoTrimContext" Decode.bool defaultSettings.autoTrimContext)
        |> andMap (optionalField "theme" Decode.string defaultSettings.theme)


andMap : Decoder a -> Decoder (a -> b) -> Decoder b
andMap =
    Decode.map2 (|>)


pendingJobDecoder : Decoder PendingJob
pendingJobDecoder =
    Decode.succeed PendingJob
        |> andMap (optionalField "jobId" Decode.string "")
        |> andMap (Decode.field "messageId" Decode.int)
        |> andMap (optionalField "status" Decode.string "queued")
        |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
        |> andMap (optionalField "queueDepth" Decode.int 0)
        |> andMap (optionalField "seq" Decode.int 0)
        |> andMap (optionalField "clientRequestId" Decode.string "")
        |> andMap (optionalField "offline" Decode.bool False)


queuedPromptDecoder : Decoder QueuedPrompt
queuedPromptDecoder =
    Decode.map3 QueuedPrompt
        (Decode.field "id" Decode.int)
        (Decode.field "text" Decode.string)
        (optionalField "photos" (Decode.list attachedPhotoDecoder) [])


conversationDecoder : Decoder Conversation
conversationDecoder =
    Decode.succeed Conversation
        |> andMap (Decode.field "id" Decode.string)
        |> andMap (Decode.field "title" Decode.string)
        |> andMap (Decode.field "messages" (Decode.list messageDecoder))
        |> andMap (optionalField "pendingJob" (Decode.nullable pendingJobDecoder) Nothing)
        |> andMap (optionalField "queuedPrompts" (Decode.list queuedPromptDecoder) [])


toolCallDecoder : Decoder ToolCall
toolCallDecoder =
    Decode.map3 ToolCall
        (Decode.field "id" Decode.string)
        (Decode.field "name" Decode.string)
        (Decode.field "arguments" Decode.string)


messageDecoder : Decoder ChatMessage
messageDecoder =
    Decode.succeed ChatMessage
        |> andMap (Decode.field "id" Decode.int)
        |> andMap (Decode.field "role" roleDecoder)
        |> andMap (optionalField "content" Decode.string "")
        |> andMap (optionalField "reasoning" Decode.string "")
        |> andMap (optionalField "stats" (Decode.nullable statsDecoder) Nothing)
        |> andMap (optionalField "toolCalls" (Decode.list toolCallDecoder) [])
        |> andMap (optionalField "toolCallId" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "toolName" (Decode.nullable Decode.string) Nothing)
        |> andMap (optionalField "toolOk" Decode.bool True)
        |> andMap (optionalField "images" (Decode.list Decode.string) [])
        |> andMap (optionalField "generatedFiles" (Decode.list generatedFileDecoder) [])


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

                    "tool" ->
                        Decode.succeed ToolRole

                    _ ->
                        Decode.fail ("Unknown role: " ++ s)
            )


statsDecoder : Decoder MessageStats
statsDecoder =
    Decode.succeed MessageStats
        |> andMap (Decode.field "promptTokens" Decode.int)
        |> andMap (optionalField "cachedTokens" Decode.int 0)
        |> andMap (Decode.field "completionTokens" Decode.int)
        |> andMap (Decode.field "elapsedMs" Decode.int)


queueActiveDecoder : Decoder QueueActive
queueActiveDecoder =
    Decode.succeed QueueActive
        |> andMap (optionalField "kind" Decode.string "chat")
        |> andMap (optionalField "model" Decode.string "")
        |> andMap (optionalField "async" Decode.bool False)
        |> andMap (optionalField "phase" Decode.string "prefill")
        |> andMap (optionalField "elapsed_ms" Decode.float 0)
        |> andMap (optionalField "completion_tokens" Decode.int 0)
        |> andMap (optionalField "generate_tokens_per_sec" (Decode.nullable Decode.float) Nothing)


queueItemDecoder : Decoder QueueItem
queueItemDecoder =
    Decode.succeed QueueItem
        |> andMap (optionalField "position" Decode.int 0)
        |> andMap (optionalField "kind" Decode.string "chat")
        |> andMap (optionalField "model" Decode.string "")
        |> andMap (optionalField "wait_ms" Decode.float 0)
        |> andMap (optionalField "async" Decode.bool False)


queueInfoDecoder : Decoder QueueInfo
queueInfoDecoder =
    Decode.succeed QueueInfo
        |> andMap (optionalField "busy" Decode.bool False)
        |> andMap (optionalField "depth" Decode.int 0)
        |> andMap (optionalField "oldest_wait_ms" Decode.float 0)
        |> andMap (optionalField "async_active" Decode.int 0)
        |> andMap (optionalField "async_queued" Decode.int 0)
        |> andMap (optionalField "active" (Decode.nullable queueActiveDecoder) Nothing)
        |> andMap (optionalField "items" (Decode.list queueItemDecoder) [])


healthDecoder : Decoder HealthInfo
healthDecoder =
    Decode.succeed HealthInfo
        |> andMap (Decode.field "status" Decode.string)
        |> andMap (Decode.field "model" Decode.string)
        |> andMap (optionalField "models" (Decode.list Decode.string) [])
        |> andMap (optionalField "switching_to" (Decode.nullable Decode.string) Nothing)
        |> andMap (Decode.field "busy" Decode.bool)
        |> andMap (Decode.field "queued" Decode.int)
        |> andMap (optionalField "queue" queueInfoDecoder emptyQueueInfo)
        |> andMap (optionalField "async_jobs" Decode.bool False)
        |> andMap (Decode.field "max_context_len" Decode.int)
        |> andMap (Decode.field "chat_template" Decode.string)
        |> andMap (Decode.field "checkpoint" Decode.bool)
        |> andMap (optionalField "offline" Decode.bool False)
        |> andMap (optionalField "web_fetch" Decode.bool False)
        |> andMap (optionalField "quickjs" Decode.bool False)
        |> andMap (optionalField "pyodide" Decode.bool False)
        |> andMap (optionalField "pyodide_cache_mode" Decode.string "disabled")
        |> andMap (optionalField "docs" Decode.bool False)
        |> andMap (optionalField "vision" Decode.bool False)
        |> andMap (optionalField "webui_title" Decode.string "RKLLM Chat")


healthPollDecoder : Decoder (Maybe HealthInfo)
healthPollDecoder =
    Decode.field "ok" Decode.bool
        |> Decode.andThen
            (\ok ->
                if ok then
                    Decode.field "data" healthDecoder |> Decode.map Just

                else
                    Decode.succeed Nothing
            )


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
        , stats : MessageStats
        , errorMessage : Maybe String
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
        , message : String
        }
    | JobDisconnected { convId : String }
    | JobMissing { convId : String }


jobEventDecoder : Decoder JobEvent
jobEventDecoder =
    Decode.field "type" Decode.string
        |> Decode.andThen
            (\kind ->
                case kind of
                    "created" ->
                        Decode.succeed
                            (\convId messageId jobId status queuePosition queueDepth seq clientRequestId ->
                                JobCreated
                                    { convId = convId
                                    , messageId = messageId
                                    , jobId = jobId
                                    , status = status
                                    , queuePosition = queuePosition
                                    , queueDepth = queueDepth
                                    , seq = seq
                                    , clientRequestId = clientRequestId
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (Decode.field "jobId" Decode.string)
                            |> andMap (optionalField "status" Decode.string "queued")
                            |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
                            |> andMap (optionalField "queueDepth" Decode.int 0)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (optionalField "clientRequestId" Decode.string "")

                    "snapshot" ->
                        Decode.succeed
                            (\convId messageId jobId status queuePosition queueDepth seq content reasoning toolCalls stats errorMessage ->
                                JobSnapshot
                                    { convId = convId
                                    , messageId = messageId
                                    , jobId = jobId
                                    , status = status
                                    , queuePosition = queuePosition
                                    , queueDepth = queueDepth
                                    , seq = seq
                                    , content = content
                                    , reasoning = reasoning
                                    , toolCalls = toolCalls
                                    , stats = stats
                                    , errorMessage = errorMessage
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (Decode.field "jobId" Decode.string)
                            |> andMap (optionalField "status" Decode.string "queued")
                            |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
                            |> andMap (optionalField "queueDepth" Decode.int 0)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (optionalField "content" Decode.string "")
                            |> andMap (optionalField "reasoning" Decode.string "")
                            |> andMap (optionalField "toolCalls" (Decode.list toolCallDecoder) [])
                            |> andMap statsDecoder
                            |> andMap (optionalField "errorMessage" (Decode.nullable Decode.string) Nothing)

                    "status" ->
                        Decode.succeed
                            (\convId status queuePosition queueDepth seq ->
                                JobStatus
                                    { convId = convId
                                    , status = status
                                    , queuePosition = queuePosition
                                    , queueDepth = queueDepth
                                    , seq = seq
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (optionalField "status" Decode.string "queued")
                            |> andMap (optionalField "queuePosition" (Decode.nullable Decode.int) Nothing)
                            |> andMap (optionalField "queueDepth" Decode.int 0)
                            |> andMap (optionalField "seq" Decode.int 0)

                    "delta" ->
                        Decode.succeed
                            (\convId messageId seq content reasoning toolCalls ->
                                JobDelta
                                    { convId = convId
                                    , messageId = messageId
                                    , seq = seq
                                    , content = content
                                    , reasoning = reasoning
                                    , toolCalls = toolCalls
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap (optionalField "seq" Decode.int 0)
                            |> andMap (optionalField "content" Decode.string "")
                            |> andMap (optionalField "reasoning" Decode.string "")
                            |> andMap (optionalField "toolCalls" (Decode.list toolCallDecoder) [])

                    "done" ->
                        Decode.succeed
                            (\convId messageId stats finishReason ->
                                JobDone
                                    { convId = convId
                                    , messageId = messageId
                                    , stats = stats
                                    , finishReason = finishReason
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (Decode.field "messageId" Decode.int)
                            |> andMap statsDecoder
                            |> andMap (optionalField "finishReason" Decode.string "stop")

                    "cancelled" ->
                        Decode.succeed
                            (\convId messageId elapsedMs ->
                                JobCancelled
                                    { convId = convId
                                    , messageId = messageId
                                    , elapsedMs = elapsedMs
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (optionalField "messageId" Decode.int 0)
                            |> andMap (optionalField "elapsedMs" Decode.int 0)

                    "error" ->
                        Decode.succeed
                            (\convId messageId message ->
                                JobError
                                    { convId = convId
                                    , messageId = messageId
                                    , message = message
                                    }
                            )
                            |> andMap (Decode.field "convId" Decode.string)
                            |> andMap (optionalField "messageId" Decode.int 0)
                            |> andMap (Decode.field "message" Decode.string)

                    "disconnected" ->
                        Decode.map (\convId -> JobDisconnected { convId = convId })
                            (Decode.field "convId" Decode.string)

                    "missing" ->
                        Decode.map (\convId -> JobMissing { convId = convId })
                            (Decode.field "convId" Decode.string)

                    _ ->
                        Decode.fail ("Unknown job event: " ++ kind)
            )


type StreamEvent
    = ReasoningChunk String
    | ContentChunk String
    | ToolCallChunk ToolCall
    | StreamDone MessageStats String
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

                    "tool_call" ->
                        Decode.map ToolCallChunk toolCallDecoder

                    "done" ->
                        Decode.map2 StreamDone
                            statsDecoder
                            (optionalField "finishReason" Decode.string "stop")

                    "aborted" ->
                        Decode.map StreamAborted (Decode.field "elapsedMs" Decode.int)

                    "error" ->
                        Decode.map StreamError (Decode.field "message" Decode.string)

                    _ ->
                        Decode.fail ("Unknown stream event: " ++ kind)
            )


type alias ToolResultPayload =
    { callId : String
    , ok : Bool
    , output : String
    , images : List String
    , generatedFiles : List GeneratedFile
    }


generatedFileDecoder : Decoder GeneratedFile
generatedFileDecoder =
    Decode.map4 GeneratedFile
        (Decode.field "name" Decode.string)
        (optionalField "mime" Decode.string "application/octet-stream")
        (optionalField "size" Decode.int 0)
        (Decode.field "dataUrl" Decode.string)


toolResultDecoder : Decoder ToolResultPayload
toolResultDecoder =
    Decode.map5 ToolResultPayload
        (Decode.field "callId" Decode.string)
        (Decode.field "ok" Decode.bool)
        (Decode.field "output" Decode.string)
        (optionalField "images" (Decode.list Decode.string) [])
        (optionalField "files" (Decode.list generatedFileDecoder) [])


attachedFileDecoder : Decoder AttachedFile
attachedFileDecoder =
    Decode.succeed AttachedFile
        |> andMap (Decode.field "name" Decode.string)
        |> andMap (Decode.field "size" Decode.int)
        |> andMap (optionalField "content" Decode.string "")
        |> andMap (optionalField "kind" Decode.string "text")
        |> andMap (optionalField "summary" Decode.string "")
        |> andMap (optionalField "sectionCount" Decode.int 0)
        |> andMap (optionalField "sheetNames" (Decode.list Decode.string) [])
        |> andMap (optionalField "isBinary" Decode.bool False)
        |> andMap (optionalField "scanned" Decode.bool False)


attachedPhotoDecoder : Decoder AttachedPhoto
attachedPhotoDecoder =
    Decode.map2 AttachedPhoto
        (Decode.field "name" Decode.string)
        (Decode.field "dataUrl" Decode.string)


encodeSettings : Settings -> Encode.Value
encodeSettings s =
    Encode.object
        [ ( "systemPrompt", Encode.string s.systemPrompt )
        , ( "enableThinking", Encode.bool s.enableThinking )
        , ( "temperature", Encode.string s.temperature )
        , ( "maxTokens", Encode.string s.maxTokens )
        , ( "apiKey", Encode.string s.apiKey )
        , ( "enableWebFetch", Encode.bool s.enableWebFetch )
        , ( "enableJsSandbox", Encode.bool s.enableJsSandbox )
        , ( "enablePySandbox", Encode.bool s.enablePySandbox )
        , ( "confirmWebFetch", Encode.bool s.confirmWebFetch )
        , ( "autoTrimContext", Encode.bool s.autoTrimContext )
        , ( "theme", Encode.string s.theme )
        ]


encodeTranscriptExport : String -> Model -> Encode.Value
encodeTranscriptExport fmt model =
    let
        conv =
            activeConversation model

        s =
            model.settings

        encodeExportMsg m =
            Encode.object
                [ ( "id", Encode.int m.id )
                , ( "role"
                  , Encode.string
                        (case m.role of
                            UserRole ->
                                "user"

                            AssistantRole ->
                                "assistant"

                            ToolRole ->
                                "tool"
                        )
                  )
                , ( "content", Encode.string m.content )
                , ( "reasoning", Encode.string m.reasoning )
                , ( "toolCalls", Encode.list encodeToolCall m.toolCalls )
                , ( "toolCallId"
                  , Maybe.map Encode.string m.toolCallId |> Maybe.withDefault Encode.null
                  )
                , ( "toolName"
                  , Maybe.map Encode.string m.toolName |> Maybe.withDefault Encode.null
                  )
                , ( "toolOk", Encode.bool m.toolOk )
                , ( "imageCount", Encode.int (List.length m.images) )
                , ( "stats"
                  , case m.stats of
                        Just st ->
                            Encode.object
                                [ ( "promptTokens", Encode.int st.promptTokens )
                                , ( "cachedTokens", Encode.int st.cachedTokens )
                                , ( "completionTokens", Encode.int st.completionTokens )
                                , ( "elapsedMs", Encode.int st.elapsedMs )
                                ]

                        Nothing ->
                            Encode.null
                  )
                ]

        encodeHealthVal =
            case model.health of
                HealthOk h ->
                    Encode.object
                        [ ( "status", Encode.string h.status )
                        , ( "model", Encode.string h.model )
                        , ( "maxContextLen", Encode.int h.maxContextLen )
                        , ( "chatTemplate", Encode.string h.chatTemplate )
                        , ( "checkpoint", Encode.bool h.checkpoint )
                        , ( "webFetch", Encode.bool h.webFetch )
                        , ( "quickjs", Encode.bool h.quickjs )
                        , ( "pyodide", Encode.bool h.pyodide )
                        , ( "docs", Encode.bool h.docs )
                        , ( "vision", Encode.bool h.vision )
                        ]

                HealthError err ->
                    Encode.object [ ( "error", Encode.string err ) ]

                HealthLoading ->
                    Encode.null

        encodeFileMeta f =
            Encode.object
                [ ( "name", Encode.string f.name )
                , ( "kind", Encode.string f.kind )
                , ( "size", Encode.int f.size )
                , ( "summary", Encode.string f.summary )
                , ( "sectionCount", Encode.int f.sectionCount )
                , ( "sheetNames", Encode.list Encode.string f.sheetNames )
                , ( "isBinary", Encode.bool f.isBinary )
                , ( "scanned", Encode.bool f.scanned )
                ]
    in
    Encode.object
        [ ( "format", Encode.string fmt )
        , ( "conversation"
          , Encode.object
                [ ( "id", Encode.string conv.id )
                , ( "title", Encode.string conv.title )
                , ( "messages", Encode.list encodeExportMsg conv.messages )
                ]
          )
        , ( "settings"
          , Encode.object
                [ ( "systemPrompt", Encode.string s.systemPrompt )
                , ( "enableThinking", Encode.bool s.enableThinking )
                , ( "temperature", Encode.string s.temperature )
                , ( "maxTokens", Encode.string s.maxTokens )
                , ( "enableWebFetch", Encode.bool s.enableWebFetch )
                , ( "enableJsSandbox", Encode.bool s.enableJsSandbox )
                , ( "enablePySandbox", Encode.bool s.enablePySandbox )
                , ( "confirmWebFetch", Encode.bool s.confirmWebFetch )
                ]
          )
        , ( "health", encodeHealthVal )
        , ( "attachedFiles", Encode.list encodeFileMeta model.attachedFiles )
        , ( "errorBanner", Maybe.map Encode.string model.errorBanner |> Maybe.withDefault Encode.null )
        , ( "statusNotice", Maybe.map Encode.string model.statusNotice |> Maybe.withDefault Encode.null )
        ]


encodeToolCall : ToolCall -> Encode.Value
encodeToolCall tc =
    Encode.object
        [ ( "id", Encode.string tc.id )
        , ( "name", Encode.string tc.name )
        , ( "arguments", Encode.string tc.arguments )
        ]


encodePendingJob : PendingJob -> Encode.Value
encodePendingJob pj =
    Encode.object
        [ ( "jobId", Encode.string pj.jobId )
        , ( "messageId", Encode.int pj.messageId )
        , ( "status", Encode.string pj.status )
        , ( "queuePosition", Maybe.map Encode.int pj.queuePosition |> Maybe.withDefault Encode.null )
        , ( "queueDepth", Encode.int pj.queueDepth )
        , ( "seq", Encode.int pj.seq )
        , ( "clientRequestId", Encode.string pj.clientRequestId )
        , ( "offline", Encode.bool pj.offline )
        ]


encodeQueuedPrompt : QueuedPrompt -> Encode.Value
encodeQueuedPrompt qp =
    Encode.object
        [ ( "id", Encode.int qp.id )
        , ( "text", Encode.string qp.text )
        , ( "photos"
          , Encode.list
                (\p ->
                    Encode.object
                        [ ( "name", Encode.string p.name )
                        , ( "dataUrl", Encode.string p.dataUrl )
                        ]
                )
                qp.photos
          )
        ]


encodeConversation : Conversation -> Encode.Value
encodeConversation c =
    Encode.object
        [ ( "id", Encode.string c.id )
        , ( "title", Encode.string c.title )
        , ( "messages", Encode.list encodeMessage c.messages )
        , ( "pendingJob"
          , case c.pendingJob of
                Just pj ->
                    encodePendingJob pj

                Nothing ->
                    Encode.null
          )
        , ( "queuedPrompts", Encode.list encodeQueuedPrompt c.queuedPrompts )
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

                    ToolRole ->
                        "tool"
                )
          )
        , ( "content", Encode.string m.content )
        , ( "reasoning", Encode.string m.reasoning )
        , ( "toolCalls", Encode.list encodeToolCall m.toolCalls )
        , ( "toolCallId"
          , case m.toolCallId of
                Just cid ->
                    Encode.string cid

                Nothing ->
                    Encode.null
          )
        , ( "toolName"
          , case m.toolName of
                Just tn ->
                    Encode.string tn

                Nothing ->
                    Encode.null
          )
        , ( "toolOk", Encode.bool m.toolOk )
        -- Omit large base64 PNGs from localStorage so chats/settings never hit the 5 MB quota
        , ( "images", Encode.list Encode.string [] )
        , ( "generatedFiles", Encode.list Encode.string [] )
        , ( "stats"
          , case m.stats of
                Just st ->
                    Encode.object
                        [ ( "promptTokens", Encode.int st.promptTokens )
                        , ( "cachedTokens", Encode.int st.cachedTokens )
                        , ( "completionTokens", Encode.int st.completionTokens )
                        , ( "elapsedMs", Encode.int st.elapsedMs )
                        ]

                Nothing ->
                    Encode.null
          )
        ]


encodeOpenAiToolCall : ToolCall -> Encode.Value
encodeOpenAiToolCall tc =
    Encode.object
        [ ( "id", Encode.string tc.id )
        , ( "type", Encode.string "function" )
        , ( "function"
          , Encode.object
                [ ( "name", Encode.string tc.name )
                , ( "arguments", Encode.string tc.arguments )
                ]
          )
        ]


attachedFilesSummary : Bool -> List AttachedFile -> String
attachedFilesSummary hasSandbox files =
    if List.isEmpty files then
        ""

    else
        let
            describe f =
                let
                    infoPart =
                        if not (String.isEmpty f.summary) then
                            " [" ++ f.kind ++ ": " ++ f.summary ++ "]"

                        else
                            " (" ++ String.fromInt f.size ++ " bytes)"

                    firstLine =
                        if f.isBinary then
                            ""

                        else
                            let
                                preview =
                                    f.content
                                        |> String.split "\n"
                                        |> List.head
                                        |> Maybe.withDefault ""
                                        |> String.left 120
                            in
                            if String.isEmpty preview then
                                ""

                            else
                                ", first line: " ++ preview
                in
                "- " ++ f.name ++ infoPart ++ firstLine

            sandboxHint =
                if hasSandbox then
                    " Extracted text is also in FILES[filename], and raw files (including .xlsx/.xls/.ods for pandas engine='calamine') are mounted at /files/<filename> in Python."

                else
                    ""
        in
        "\n\nAttached local documents/files (prefer search_document for specific topics, or read_document with a section like '1' to inspect pages, slides, sheets, or sections):"
            ++ sandboxHint
            ++ "\n"
            ++ String.join "\n" (List.map describe files)


encodeStreamRequest :
    { model : String
    , promptCacheKey : String
    , settings : Settings
    , messages : List ChatMessage
    , tools : List Encode.Value
    , attachedFiles : List AttachedFile
    }
    -> Encode.Value
encodeStreamRequest req =
    let
        sysBase =
            String.trim req.settings.systemPrompt

        filesNote =
            attachedFilesSummary
                (req.settings.enableJsSandbox || req.settings.enablePySandbox)
                req.attachedFiles

        fullSystem =
            sysBase ++ filesNote

        systemMessages =
            if String.isEmpty (String.trim fullSystem) then
                []

            else
                [ Encode.object
                    [ ( "role", Encode.string "system" )
                    , ( "content", Encode.string (String.trim fullSystem) )
                    ]
                ]

        historyMessages =
            List.map
                (\m ->
                    case m.role of
                        UserRole ->
                            let
                                safeImgs =
                                    List.filter isSafeDataImageUrl m.images
                            in
                            if List.isEmpty safeImgs then
                                Encode.object
                                    [ ( "role", Encode.string "user" )
                                    , ( "content", Encode.string m.content )
                                    ]

                            else
                                let
                                    imgParts =
                                        List.map
                                            (\u ->
                                                Encode.object
                                                    [ ( "type", Encode.string "image_url" )
                                                    , ( "image_url"
                                                      , Encode.object [ ( "url", Encode.string u ) ]
                                                      )
                                                    ]
                                            )
                                            safeImgs

                                    textParts =
                                        if String.isEmpty m.content then
                                            []

                                        else
                                            [ Encode.object
                                                [ ( "type", Encode.string "text" )
                                                , ( "text", Encode.string m.content )
                                                ]
                                            ]
                                in
                                Encode.object
                                    [ ( "role", Encode.string "user" )
                                    , ( "content", Encode.list identity (imgParts ++ textParts) )
                                    ]

                        AssistantRole ->
                            let
                                baseFields =
                                    [ ( "role", Encode.string "assistant" )
                                    , ( "content"
                                      , if String.isEmpty m.content && not (List.isEmpty m.toolCalls) then
                                            Encode.null

                                        else
                                            Encode.string m.content
                                      )
                                    ]

                                reasoningField =
                                    if not req.settings.enableThinking || String.isEmpty m.reasoning then
                                        []

                                    else
                                        [ ( "reasoning_content", Encode.string m.reasoning ) ]

                                tcField =
                                    if List.isEmpty m.toolCalls then
                                        []

                                    else
                                        [ ( "tool_calls", Encode.list encodeOpenAiToolCall m.toolCalls ) ]
                            in
                            Encode.object (baseFields ++ reasoningField ++ tcField)

                        ToolRole ->
                            Encode.object
                                [ ( "role", Encode.string "tool" )
                                , ( "tool_call_id", Encode.string (Maybe.withDefault "call_0" m.toolCallId) )
                                , ( "content", Encode.string m.content )
                                ]
                )
                req.messages

        maybeTemp =
            if String.isEmpty (String.trim req.settings.temperature) then
                Nothing

            else
                String.toFloat (String.trim req.settings.temperature)

        maxToks =
            String.toInt (String.trim req.settings.maxTokens)
                |> Maybe.withDefault 0
    in
    Encode.object
        [ ( "model", Encode.string req.model )
        , ( "promptCacheKey", Encode.string req.promptCacheKey )
        , ( "apiKey", Encode.string req.settings.apiKey )
        , ( "temperature", Maybe.map Encode.float maybeTemp |> Maybe.withDefault Encode.null )
        , ( "maxTokens", Encode.int maxToks )
        , ( "enableThinking", Encode.bool req.settings.enableThinking )
        , ( "messages", Encode.list identity (systemMessages ++ historyMessages) )
        , ( "tools", Encode.list identity req.tools )
        ]
