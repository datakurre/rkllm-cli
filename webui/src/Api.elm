module Api exposing (..)

import Codec exposing (encodeConversation, encodeSettings, healthDecoder)
import Http
import Json.Decode as Decode
import Json.Encode as Encode
import Msg exposing (Msg(..))
import Ports exposing (attachJob, audioAction, saveState, scheduleToastDismiss, setThinkingTimer)
import Shortcuts exposing (encodeShortcut, serverBookmarkDecoder, serverShortcutDecoder, shortcutRequirementToString)
import State exposing (activeConversation, effectiveApiKey, optionalField, serverCaps, updateConvMessage)
import Types exposing (..)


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


updateSettings : (Settings -> Settings) -> Model -> ( Model, Cmd Msg )
updateSettings fn model =
    let
        updated =
            { model | settings = fn model.settings }
    in
    ( updated, persist updated )


showToast : String -> Model -> ( Model, Cmd Msg )
showToast msgText model =
    let
        tid =
            model.nextToastId
    in
    ( { model
        | toast = Just { id = tid, text = msgText }
        , nextToastId = tid + 1
      }
    , scheduleToastDismiss tid
    )


startThinkingIfNeeded : Int -> Model -> ( Model, Cmd Msg )
startThinkingIfNeeded msgId model =
    case model.thinkingStartMs of
        Just ( activeMsgId, _ ) ->
            if activeMsgId == msgId then
                ( model, Cmd.none )

            else
                ( { model | thinkingStartMs = Just ( msgId, model.nowMs ) }
                , setThinkingTimer True
                )

        Nothing ->
            ( { model | thinkingStartMs = Just ( msgId, model.nowMs ) }
            , setThinkingTimer True
            )


commitThinkingIfActive : String -> Int -> Model -> ( Model, Cmd Msg )
commitThinkingIfActive cid msgId model =
    case model.thinkingStartMs of
        Just ( activeMsgId, startMs ) ->
            if activeMsgId == msgId then
                let
                    elapsed =
                        max 0 (model.nowMs - startMs)

                    updated =
                        updateConvMessage cid msgId (\m -> { m | thinkingMs = max m.thinkingMs elapsed }) model
                in
                ( { updated | thinkingStartMs = Nothing }, setThinkingTimer False )

            else
                ( model, Cmd.none )

        Nothing ->
            ( model, Cmd.none )


clearThinkingTimer : Model -> ( Model, Cmd Msg )
clearThinkingTimer model =
    if model.thinkingStartMs /= Nothing then
        ( { model | thinkingStartMs = Nothing }, setThinkingTimer False )

    else
        ( model, Cmd.none )


fetchHealth : String -> Cmd Msg
fetchHealth apiKey =
    Http.request
        { method = "GET"
        , headers = authHttpHeaders apiKey
        , url = "/health"
        , body = Http.emptyBody
        , expect = Http.expectJson GotHealth healthDecoder
        , timeout = Just 15000
        , tracker = Nothing
        }


authHttpHeaders : String -> List Http.Header
authHttpHeaders apiKey =
    if String.isEmpty (String.trim apiKey) then
        []

    else
        [ Http.header "Authorization" ("Bearer " ++ String.trim apiKey) ]


harnessHttpHeaders : String -> String -> List Http.Header
harnessHttpHeaders harnessToken apiKey =
    let
        tok =
            String.trim harnessToken
    in
    authHttpHeaders apiKey
        ++ (if String.isEmpty tok then
                []

            else
                [ Http.header "X-RKLLM-Harness-Token" tok ]
           )


fetchBookmarksCmd : String -> Cmd Msg
fetchBookmarksCmd apiKey =
    Http.request
        { method = "GET"
        , headers = authHttpHeaders apiKey
        , url = "/v1/bookmarks?limit=200"
        , body = Http.emptyBody
        , expect = Http.expectJson GotBookmarks (optionalField "bookmarks" (Decode.list serverBookmarkDecoder) [])
        , timeout = Just 15000
        , tracker = Nothing
        }


postBookmarkCmd : String -> String -> Bool -> { url : String, title : String, description : String, tags : List String } -> Cmd Msg
postBookmarkCmd apiKey harnessToken closeModal payload =
    Http.request
        { method = "POST"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/bookmarks"
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "url", Encode.string payload.url )
                    , ( "title", Encode.string payload.title )
                    , ( "description", Encode.string payload.description )
                    , ( "tags", Encode.list Encode.string payload.tags )
                    ]
                )
        , expect = Http.expectJson (GotSavedBookmark closeModal) (Decode.field "bookmark" serverBookmarkDecoder)
        , timeout = Just 15000
        , tracker = Nothing
        }


putBookmarkCmd : String -> String -> String -> { url : String, title : String, description : String, tags : List String } -> Cmd Msg
putBookmarkCmd apiKey harnessToken bookmarkId payload =
    Http.request
        { method = "PUT"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/bookmarks/" ++ bookmarkId
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "url", Encode.string payload.url )
                    , ( "title", Encode.string payload.title )
                    , ( "description", Encode.string payload.description )
                    , ( "tags", Encode.list Encode.string payload.tags )
                    ]
                )
        , expect = Http.expectJson (GotSavedBookmark True) (Decode.field "bookmark" serverBookmarkDecoder)
        , timeout = Just 15000
        , tracker = Nothing
        }


deleteBookmarkCmd : String -> String -> String -> String -> Cmd Msg
deleteBookmarkCmd apiKey harnessToken bookmarkId bmTitle =
    Http.request
        { method = "DELETE"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/bookmarks/" ++ bookmarkId
        , body = Http.emptyBody
        , expect = Http.expectWhatever (GotDeletedBookmark bmTitle)
        , timeout = Just 15000
        , tracker = Nothing
        }


fetchSharedShortcutsCmd : String -> Cmd Msg
fetchSharedShortcutsCmd apiKey =
    Http.request
        { method = "GET"
        , headers = authHttpHeaders apiKey
        , url = "/v1/shortcuts?limit=200"
        , body = Http.emptyBody
        , expect = Http.expectJson GotSharedShortcuts (optionalField "shortcuts" (Decode.list serverShortcutDecoder) [])
        , timeout = Just 15000
        , tracker = Nothing
        }


postShortcutCmd : String -> String -> Bool -> { title : String, prompt : String, requirement : ShortcutRequirement, tags : List String } -> Cmd Msg
postShortcutCmd apiKey harnessToken pinOnSave payload =
    Http.request
        { method = "POST"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/shortcuts"
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "title", Encode.string payload.title )
                    , ( "prompt", Encode.string payload.prompt )
                    , ( "requirement", Encode.string (shortcutRequirementToString payload.requirement) )
                    , ( "tags", Encode.list Encode.string payload.tags )
                    ]
                )
        , expect = Http.expectJson (GotSavedShortcut pinOnSave) (Decode.field "shortcut" serverShortcutDecoder)
        , timeout = Just 15000
        , tracker = Nothing
        }


putShortcutCmd : String -> String -> String -> Bool -> { title : String, prompt : String, requirement : ShortcutRequirement, tags : List String } -> Cmd Msg
putShortcutCmd apiKey harnessToken shortcutId pinOnSave payload =
    Http.request
        { method = "PUT"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/shortcuts/" ++ shortcutId
        , body =
            Http.jsonBody
                (Encode.object
                    [ ( "title", Encode.string payload.title )
                    , ( "prompt", Encode.string payload.prompt )
                    , ( "requirement", Encode.string (shortcutRequirementToString payload.requirement) )
                    , ( "tags", Encode.list Encode.string payload.tags )
                    ]
                )
        , expect = Http.expectJson (GotSavedShortcut pinOnSave) (Decode.field "shortcut" serverShortcutDecoder)
        , timeout = Just 15000
        , tracker = Nothing
        }


deleteShortcutCmd : String -> String -> String -> String -> Cmd Msg
deleteShortcutCmd apiKey harnessToken shortcutId scTitle =
    Http.request
        { method = "DELETE"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/shortcuts/" ++ shortcutId
        , body = Http.emptyBody
        , expect = Http.expectWhatever (GotDeletedShortcut shortcutId scTitle)
        , timeout = Just 15000
        , tracker = Nothing
        }


postShortcutUseCmd : String -> String -> String -> Cmd Msg
postShortcutUseCmd apiKey harnessToken shortcutId =
    Http.request
        { method = "POST"
        , headers = harnessHttpHeaders harnessToken apiKey
        , url = "/v1/shortcuts/" ++ shortcutId ++ "/use"
        , body = Http.emptyBody
        , expect = Http.expectWhatever GotShortcutUseRecorded
        , timeout = Just 15000
        , tracker = Nothing
        }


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
            , ( "shortcuts", Encode.list encodeShortcut model.pinnedShortcuts )
            ]
        )


maybeAutoReadbackCmd : Model -> ( Model, Cmd Msg )
maybeAutoReadbackCmd model =
    if not model.settings.autoReadback || not (serverCaps model).tts then
        ( model, Cmd.none )

    else
        let
            lastMsg =
                (activeConversation model).messages
                    |> List.reverse
                    |> List.head
        in
        case lastMsg of
            Just m ->
                if m.role == AssistantRole && List.isEmpty m.toolCalls && not (String.isEmpty (String.trim m.content)) then
                    ( { model | speakingMessageId = Just m.id }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "speak" )
                            , ( "messageId", Encode.int m.id )
                            , ( "text", Encode.string m.content )
                            , ( "apiKey", Encode.string (effectiveApiKey model) )
                            , ( "language", Encode.string model.settings.promptLanguage )
                            ]
                        )
                    )

                else
                    ( model, Cmd.none )

            Nothing ->
                ( model, Cmd.none )
