module Update.Audio exposing (handleAudioMsg)

import Api exposing (persist, showToast)
import Dict
import Json.Decode as Decode
import Json.Encode as Encode
import Msg exposing (Msg(..))
import Ports exposing (audioAction, stagedFileAction)
import Shortcuts exposing (isShortcutSatisfied, missingShortcutInputs, renderShortcutPrompt, shortcutInputFields)
import State exposing (activeTranslations, effectiveApiKey, localizePortError)
import Types exposing (..)
import Update.Chat exposing (submitComposerPrompt)


handleAudioMsg : Msg -> Model -> ( Model, Cmd Msg )
handleAudioMsg msg model =
    let
        t =
            activeTranslations model
    in
    case msg of
        SpeakMessage msgId content ->
            if model.speakingMessageId == Just msgId then
                ( { model
                    | speakingMessageId = Nothing
                    , statusNotice = Nothing
                  }
                , audioAction (Encode.object [ ( "action", Encode.string "stop_speak" ) ])
                )

            else
                ( { model
                    | speakingMessageId = Just msgId
                    , statusNotice = Just t.speakingNotice
                    , errorBanner = Nothing
                  }
                , audioAction
                    (Encode.object
                        [ ( "action", Encode.string "speak" )
                        , ( "messageId", Encode.int msgId )
                        , ( "text", Encode.string content )
                        , ( "apiKey", Encode.string (effectiveApiKey model) )
                        , ( "language", Encode.string model.settings.promptLanguage )
                        ]
                    )
                )

        RenderRadioMessage msgId content ->
            ( { model
                | radioLoadingMessageId = Just msgId
                , statusNotice = Just t.retroRadioRendering
                , errorBanner = Nothing
              }
            , audioAction
                (Encode.object
                    [ ( "action", Encode.string "radio" )
                    , ( "messageId", Encode.int msgId )
                    , ( "text", Encode.string content )
                    , ( "apiKey", Encode.string (effectiveApiKey model) )
                    , ( "language", Encode.string model.settings.promptLanguage )
                    , ( "preset", Encode.string "am_night" )
                    , ( "format", Encode.string "ogg" )
                    ]
                )
            )

        ToggleVoiceInput ->
            case model.audioState of
                AudioIdle ->
                    ( { model | voiceTargetShortcutField = Nothing }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "start" )
                            , ( "apiKey", Encode.string model.settings.apiKey )
                            ]
                        )
                    )

                AudioRecording _ ->
                    ( { model | audioState = AudioTranscribing, statusNotice = Just t.voiceTranscribingStart }
                    , audioAction
                        (Encode.object
                            [ ( "action", Encode.string "stop" )
                            , ( "apiKey", Encode.string model.settings.apiKey )
                            ]
                        )
                    )

                AudioTranscribing ->
                    ( model, Cmd.none )

        AudioEventReceived rawVal ->
            case Decode.decodeValue (Decode.field "type" Decode.string) rawVal of
                Ok "recording" ->
                    let
                        isPtt =
                            Decode.decodeValue (Decode.field "autoSubmit" Decode.bool) rawVal
                                |> Result.withDefault False
                    in
                    ( { model
                        | audioState = AudioRecording isPtt
                        , statusNotice =
                            Just
                                (if isPtt then
                                    t.voicePttRecordingNotice

                                 else
                                    t.voiceRecordingNotice
                                )
                        , errorBanner = Nothing
                      }
                    , Cmd.none
                    )

                Ok "transcribing" ->
                    ( { model
                        | audioState = AudioTranscribing
                        , statusNotice = Just t.voiceTranscribingAudio
                        , errorBanner = Nothing
                      }
                    , Cmd.none
                    )

                Ok "transcript" ->
                    let
                        txt =
                            Decode.decodeValue (Decode.field "text" Decode.string) rawVal
                                |> Result.withDefault ""
                                |> String.trim

                        autoSubmitFlag =
                            Decode.decodeValue (Decode.field "autoSubmit" Decode.bool) rawVal
                                |> Result.withDefault False

                        shortcutTarget =
                            case model.armedShortcut of
                                Just sc ->
                                    case model.voiceTargetShortcutField of
                                        Just explicitField ->
                                            if List.member explicitField (shortcutInputFields t sc) then
                                                Just ( sc, explicitField )

                                            else
                                                Nothing

                                        Nothing ->
                                            case missingShortcutInputs t sc model.armedShortcutInputs of
                                                firstMissing :: _ ->
                                                    Just ( sc, firstMissing )

                                                [] ->
                                                    Nothing

                                Nothing ->
                                    Nothing
                    in
                    case shortcutTarget of
                        Just ( sc, targetField ) ->
                            if String.isEmpty txt then
                                ( { model
                                    | audioState = AudioIdle
                                    , voiceTargetShortcutField = Nothing
                                    , statusNotice = Just t.voiceNoSpeech
                                  }
                                , Cmd.none
                                )

                            else
                                let
                                    nextInputs =
                                        Dict.insert targetField txt model.armedShortcutInputs

                                    nextDraft =
                                        renderShortcutPrompt t sc nextInputs

                                    readyModel =
                                        { model
                                            | audioState = AudioIdle
                                            , voiceTargetShortcutField = Nothing
                                            , armedShortcutInputs = nextInputs
                                            , draft = nextDraft
                                            , statusNotice = Just t.voiceTranscribedNotice
                                        }

                                    stillMissing =
                                        missingShortcutInputs t sc nextInputs
                                in
                                if autoSubmitFlag && isShortcutSatisfied t sc readyModel then
                                    submitComposerPrompt readyModel

                                else
                                    let
                                        focusNextCmd =
                                            case stillMissing of
                                                nextField :: _ ->
                                                    let
                                                        nextIdx =
                                                            shortcutInputFields t sc
                                                                |> List.indexedMap Tuple.pair
                                                                |> List.filter (\( _, f ) -> f == nextField)
                                                                |> List.head
                                                                |> Maybe.map Tuple.first
                                                    in
                                                    case nextIdx of
                                                        Just idx ->
                                                            stagedFileAction
                                                                (Encode.object
                                                                    [ ( "action", Encode.string "focus_element" )
                                                                    , ( "id", Encode.string ("shortcut-input-" ++ String.fromInt idx) )
                                                                    ]
                                                                )

                                                        Nothing ->
                                                            Cmd.none

                                                [] ->
                                                    Cmd.none
                                    in
                                    ( readyModel
                                    , Cmd.batch
                                        [ focusNextCmd
                                        , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                                        ]
                                    )

                        Nothing ->
                            let
                                nextDraft =
                                    if String.isEmpty txt then
                                        model.draft

                                    else if String.isEmpty (String.trim model.draft) then
                                        txt

                                    else
                                        model.draft ++ " " ++ txt

                                readyModel =
                                    { model
                                        | audioState = AudioIdle
                                        , voiceTargetShortcutField = Nothing
                                        , draft = nextDraft
                                        , statusNotice =
                                            if String.isEmpty txt then
                                                Just t.voiceNoSpeech

                                            else
                                                Just t.voiceTranscribedNotice
                                    }
                            in
                            if autoSubmitFlag && not (String.isEmpty (String.trim nextDraft)) then
                                submitComposerPrompt readyModel

                            else
                                ( readyModel, Cmd.none )

                Ok "cancelled" ->
                    ( { model | audioState = AudioIdle, voiceTargetShortcutField = Nothing, statusNotice = Nothing }, Cmd.none )

                Ok "error" ->
                    let
                        errCode =
                            Decode.decodeValue (Decode.field "code" Decode.string) rawVal
                                |> Result.withDefault ""

                        rawErrMsg =
                            Decode.decodeValue (Decode.field "message" Decode.string) rawVal
                                |> Result.withDefault ""

                        errMsg =
                            if not (String.isEmpty errCode) then
                                localizePortError t errCode rawErrMsg

                            else if String.isEmpty rawErrMsg then
                                t.voiceFailedDefault

                            else
                                rawErrMsg
                    in
                    ( { model
                        | audioState = AudioIdle
                        , voiceTargetShortcutField = Nothing
                        , errorBanner = Just errMsg
                        , statusNotice = Nothing
                      }
                    , Cmd.none
                    )

                Ok "speak_started" ->
                    let
                        msgId =
                            Decode.decodeValue (Decode.field "messageId" Decode.int) rawVal
                                |> Result.toMaybe
                    in
                    ( { model
                        | speakingMessageId =
                            case msgId of
                                Just _ ->
                                    msgId

                                Nothing ->
                                    model.speakingMessageId
                        , statusNotice = Just t.speakingNotice
                      }
                    , Cmd.none
                    )

                Ok "speak_ended" ->
                    ( { model
                        | speakingMessageId = Nothing
                        , statusNotice =
                            if model.statusNotice == Just t.speakingNotice then
                                Nothing

                            else
                                model.statusNotice
                      }
                    , Cmd.none
                    )

                Ok "speak_error" ->
                    let
                        errMsg =
                            Decode.decodeValue (Decode.field "message" Decode.string) rawVal
                                |> Result.withDefault "Speech synthesis failed."
                    in
                    ( { model
                        | speakingMessageId = Nothing
                        , statusNotice = Nothing
                        , errorBanner = Just errMsg
                      }
                    , Cmd.none
                    )

                Ok "radio_ready" ->
                    let
                        maybeMsgId =
                            Decode.decodeValue (Decode.field "messageId" Decode.int) rawVal
                                |> Result.toMaybe

                        clipUrl =
                            Decode.decodeValue (Decode.field "url" Decode.string) rawVal
                                |> Result.withDefault ""

                        clipFmt =
                            Decode.decodeValue (Decode.field "format" Decode.string) rawVal
                                |> Result.withDefault "ogg"

                        clipTitle =
                            Decode.decodeValue (Decode.field "title" Decode.string) rawVal
                                |> Result.withDefault "AM Broadcast"

                        nextAudios =
                            case maybeMsgId of
                                Just mid ->
                                    if not (String.isEmpty clipUrl) then
                                        Dict.insert mid { url = clipUrl, format = clipFmt, title = clipTitle } model.radioAudios

                                    else
                                        model.radioAudios

                                Nothing ->
                                    model.radioAudios
                    in
                    ( { model
                        | radioLoadingMessageId = Nothing
                        , radioAudios = nextAudios
                        , statusNotice =
                            if model.statusNotice == Just t.retroRadioRendering then
                                Nothing

                            else
                                model.statusNotice
                      }
                    , Cmd.none
                    )

                Ok "radio_error" ->
                    let
                        errMsg =
                            Decode.decodeValue (Decode.field "message" Decode.string) rawVal
                                |> Result.withDefault "Radio broadcast rendering failed."
                    in
                    ( { model
                        | radioLoadingMessageId = Nothing
                        , statusNotice = Nothing
                        , errorBanner = Just errMsg
                      }
                    , Cmd.none
                    )

                _ ->
                    ( model, Cmd.none )


        _ ->
            ( model, Cmd.none )
