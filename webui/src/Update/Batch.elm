module Update.Batch exposing (attachActiveConversationBatchesCmd, handleBatchEvent, handleBatchMsg, openBatchInChat, submitStagedBatch, submitUrlDigestBatch)

import Api exposing (commitThinkingIfActive, fetchHealth, maybeAutoReadbackCmd, persist, showToast)
import Codec exposing (batchDetailDecoder, batchSummaryDecoder)
import Dict exposing (Dict)
import I18n
import Json.Decode as Decode
import Json.Encode as Encode
import Msg exposing (Msg(..))
import Ports exposing (batchAction, downloadContent, scrollBottom)
import Set
import State exposing (activeConversation, activeTranslations, canUseChatForStaged, defaultBatchLanguageFor, detectBareUrls, effectiveApiKey, effectiveBatchLanguage, hydrateBatchMessageForPrompt, inferPresetForStaged, isBatchesEnabled, localizePortError, preferredModelForBatch, serverCaps, touchConvUpdatedAt, truncateTitle, upsertBatchSummary)
import Types exposing (..)


submitStagedBatch : Model -> ( Model, Cmd Msg )
submitStagedBatch model =
    let
        t =
            activeTranslations model

        bf =
            model.batchForm

        files =
            model.stagedFiles

        chosenModel =
            preferredModelForBatch bf.preset model

        schemaList =
            if bf.preset == "extract_table" || (bf.preset == "custom" && not (String.isEmpty (String.trim bf.schemaFields))) then
                bf.schemaFields
                    |> String.split ","
                    |> List.map String.trim
                    |> List.filter (not << String.isEmpty)

            else
                []

        ttlNum =
            String.toFloat (String.trim bf.ttlHours) |> Maybe.withDefault 72

        promptStr =
            String.trim model.draft

        autoTitle =
            if not (String.isEmpty (String.trim bf.title)) then
                String.trim bf.title

            else
                t.batchPresetLabel bf.preset ++ " (" ++ String.fromInt (List.length files) ++ ")"
    in
    if List.isEmpty files then
        ( { model | errorBanner = Just t.batchNeedFileError }, Cmd.none )

    else
        ( { model
            | batchForm = { bf | uploading = True, uploadDone = 0, uploadTotal = List.length files }
            , errorBanner = Nothing
          }
        , batchAction
            (Encode.object
                [ ( "action", Encode.string "create_and_start" )
                , ( "convId", Encode.string model.activeId )
                , ( "apiKey", Encode.string model.settings.apiKey )
                , ( "preset", Encode.string bf.preset )
                , ( "model", Encode.string chosenModel )
                , ( "title", Encode.string autoTitle )
                , ( "language", Encode.string (effectiveBatchLanguage model) )
                , ( "prompt", Encode.string promptStr )
                , ( "schemaFields", Encode.list Encode.string schemaList )
                , ( "reducePrompt", Encode.string (String.trim bf.reducePrompt) )
                , ( "fileIds", Encode.list (Encode.string << .id) files )
                , ( "ttlHours", Encode.float ttlNum )
                , ( "deleteInputsOnComplete", Encode.bool bf.deleteInputsOnComplete )
                ]
            )
        )


submitUrlDigestBatch : List String -> Model -> ( Model, Cmd Msg )
submitUrlDigestBatch urls model =
    let
        t =
            activeTranslations model

        bf =
            model.batchForm

        chosenModel =
            preferredModelForBatch "url_digest" model

        ttlNum =
            String.toFloat (String.trim bf.ttlHours) |> Maybe.withDefault 72

        autoTitle =
            t.batchPresetLabel "url_digest" ++ " (" ++ String.fromInt (List.length urls) ++ ")"
    in
    ( { model
        | batchForm = { bf | uploading = True, uploadDone = 0, uploadTotal = List.length urls }
        , errorBanner = Nothing
      }
    , batchAction
        (Encode.object
            [ ( "action", Encode.string "create_and_start" )
            , ( "convId", Encode.string model.activeId )
            , ( "apiKey", Encode.string model.settings.apiKey )
            , ( "preset", Encode.string "url_digest" )
            , ( "model", Encode.string chosenModel )
            , ( "title", Encode.string autoTitle )
            , ( "language", Encode.string (effectiveBatchLanguage model) )
            , ( "prompt", Encode.string "" )
            , ( "schemaFields", Encode.list Encode.string [] )
            , ( "reducePrompt", Encode.string (String.trim bf.reducePrompt) )
            , ( "urls", Encode.list Encode.string urls )
            , ( "ttlHours", Encode.float ttlNum )
            , ( "deleteInputsOnComplete", Encode.bool False )
            ]
        )
    )


attachActiveConversationBatchesCmd : Model -> List (Cmd Msg)
attachActiveConversationBatchesCmd model =
    let
        conv =
            activeConversation model

        batchIds =
            conv.messages
                |> List.filterMap .batchId
    in
    List.map
        (\bid ->
            batchAction
                (Encode.object
                    [ ( "action", Encode.string "get" )
                    , ( "batchId", Encode.string bid )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
        )
        batchIds


openBatchInChat : String -> Model -> ( Model, Cmd Msg )
openBatchInChat batchId model =
    let
        existingConv =
            model.conversations
                |> List.filter (\c -> List.any (\m -> m.batchId == Just batchId) c.messages)
                |> List.head

        fetchCmd =
            batchAction
                (Encode.object
                    [ ( "action", Encode.string "get" )
                    , ( "batchId", Encode.string batchId )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
    in
    case existingConv of
        Just conv ->
            let
                nextTabs =
                    if List.member conv.id model.openTabIds then
                        model.openTabIds

                    else
                        model.openTabIds ++ [ conv.id ]

                updated =
                    { model
                        | activeId = conv.id
                        , openTabIds = nextTabs
                        , sidebarOpen = False
                        , errorBanner = Nothing
                    }
            in
            ( updated, Cmd.batch [ persist updated, fetchCmd, scrollBottom True ] )

        Nothing ->
            let
                summaryTitle =
                    model.batchList
                        |> List.filter (\b -> b.batchId == batchId)
                        |> List.head
                        |> Maybe.map .title
                        |> Maybe.withDefault batchId

                newId =
                    "chat-" ++ String.fromInt model.nextConvSeq

                batchMsg =
                    { id = model.nextMsgId
                    , role = AssistantRole
                    , content = ""
                    , reasoning = ""
                    , stats = Nothing
                    , toolCalls = []
                    , toolCallId = Nothing
                    , toolName = Nothing
                    , toolOk = True
                    , toolRenderedWith = ""
                    , toolElapsedMs = 0
                    , images = []
                    , generatedFiles = []
                    , photoRefs = []
                    , batchId = Just batchId
                    , cancelled = False
                    , thinkingMs = 0
                    , model = Nothing
                    }

                newConv =
                    { id = newId
                    , title = truncateTitle summaryTitle
                    , messages = [ batchMsg ]
                    , pendingJob = Nothing
                    , queuedPrompts = []
                    , pinned = False
                    , updatedAt = model.nowMs
                    }

                updated =
                    { model
                        | conversations = newConv :: model.conversations
                        , activeId = newId
                        , openTabIds = model.openTabIds ++ [ newId ]
                        , nextConvSeq = model.nextConvSeq + 1
                        , nextMsgId = model.nextMsgId + 1
                        , sidebarOpen = False
                        , errorBanner = Nothing
                    }
            in
            ( updated, Cmd.batch [ persist updated, fetchCmd, scrollBottom True ] )


handleBatchEvent : Encode.Value -> Model -> ( Model, Cmd Msg )
handleBatchEvent rawVal model =
    let
        t =
            activeTranslations model
    in
    case Decode.decodeValue (Decode.field "type" Decode.string) rawVal of
        Ok "upload_progress" ->
            let
                done =
                    Decode.decodeValue (Decode.field "done" Decode.int) rawVal |> Result.withDefault model.batchForm.uploadDone

                total =
                    Decode.decodeValue (Decode.field "total" Decode.int) rawVal |> Result.withDefault model.batchForm.uploadTotal

                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | uploading = True, uploadDone = done, uploadTotal = total } }
            , Cmd.none
            )

        Ok "batch_started" ->
            let
                bf =
                    model.batchForm

                resetForm =
                    { bf
                        | uploading = False
                        , uploadDone = 0
                        , uploadTotal = 0
                        , title = ""
                        , reducePrompt = ""
                        , moreOpen = False
                        , modeOverride = Nothing
                        , presetTouched = False
                    }

                targetConvId =
                    Decode.decodeValue (Decode.field "convId" Decode.string) rawVal
                        |> Result.withDefault model.activeId
                        |> (\cid ->
                                if String.isEmpty cid then
                                    model.activeId

                                else
                                    cid
                           )

                promptText =
                    Decode.decodeValue (Decode.field "promptText" Decode.string) rawVal
                        |> Result.withDefault ""
                        |> String.trim

                fileNames =
                    Decode.decodeValue (Decode.field "fileNames" (Decode.list Decode.string)) rawVal
                        |> Result.withDefault []
            in
            case Decode.decodeValue (Decode.field "batch" batchDetailDecoder) rawVal of
                Ok detail ->
                    let
                        summaryLine =
                            t.batchSubmittedSummary (t.batchPresetLabel detail.summary.preset) (max (List.length fileNames) detail.summary.counts.total)

                        previewFiles =
                            if List.isEmpty fileNames then
                                ""

                            else
                                "\n"
                                    ++ String.join ", " (List.take 5 fileNames)
                                    ++ (if List.length fileNames > 5 then
                                            " " ++ t.batchMoreFiles (List.length fileNames - 5)

                                        else
                                            ""
                                       )

                        userContent =
                            summaryLine
                                ++ previewFiles
                                ++ (if String.isEmpty promptText then
                                        ""

                                    else
                                        "\n\n" ++ promptText
                                   )

                        userMsg =
                            { id = model.nextMsgId
                            , role = UserRole
                            , content = userContent
                            , reasoning = ""
                            , stats = Nothing
                            , toolCalls = []
                            , toolCallId = Nothing
                            , toolName = Nothing
                            , toolOk = True
                            , toolRenderedWith = ""
                            , toolElapsedMs = 0
                            , images = []
                            , generatedFiles = []
                            , photoRefs = []
                            , batchId = Nothing
                            , cancelled = False
                            , thinkingMs = 0
                            , model = Nothing
                            }

                        batchMsg =
                            { id = model.nextMsgId + 1
                            , role = AssistantRole
                            , content = ""
                            , reasoning = ""
                            , stats = Nothing
                            , toolCalls = []
                            , toolCallId = Nothing
                            , toolName = Nothing
                            , toolOk = True
                            , toolRenderedWith = ""
                            , toolElapsedMs = 0
                            , images = []
                            , generatedFiles = []
                            , photoRefs = []
                            , batchId = Just detail.summary.batchId
                            , cancelled = False
                            , thinkingMs = 0
                            , model = Nothing
                            }

                        updatedConvs =
                            List.map
                                (\c ->
                                    if c.id == targetConvId then
                                        let
                                            newTitle =
                                                if List.isEmpty c.messages then
                                                    truncateTitle detail.summary.title

                                                else
                                                    c.title
                                        in
                                        { c | title = newTitle, messages = c.messages ++ [ userMsg, batchMsg ] }

                                    else
                                        c
                                )
                                model.conversations

                        updatedModel =
                            { model
                                | conversations = updatedConvs
                                , nextMsgId = model.nextMsgId + 2
                                , draft = ""
                                , stagedFiles = []
                                , batchForm = resetForm
                                , batchList = upsertBatchSummary detail.summary model.batchList
                                , batchesById = Dict.insert detail.summary.batchId detail model.batchesById
                                , missingBatchIds = Set.remove detail.summary.batchId model.missingBatchIds
                                , batchLoading = False
                                , statusNotice = Just t.batchStartedNotice
                                , errorBanner = Nothing
                            }
                    in
                    ( updatedModel, Cmd.batch [ persist updatedModel, fetchHealth (effectiveApiKey updatedModel), scrollBottom True ] )

                Err _ ->
                    ( { model
                        | stagedFiles = []
                        , draft = ""
                        , batchForm = resetForm
                        , batchLoading = False
                        , statusNotice = Just t.batchStartedShortNotice
                      }
                    , fetchHealth (effectiveApiKey model)
                    )

        Ok "list_loaded" ->
            case Decode.decodeValue (Decode.field "batches" (Decode.list batchSummaryDecoder)) rawVal of
                Ok list ->
                    ( { model
                        | batchList = list
                        , batchLoading = False
                      }
                    , Cmd.none
                    )

                Err _ ->
                    ( { model | batchLoading = False }, Cmd.none )

        Ok "detail_loaded" ->
            case Decode.decodeValue (Decode.field "batch" batchDetailDecoder) rawVal of
                Ok detail ->
                    ( { model
                        | batchesById = Dict.insert detail.summary.batchId detail model.batchesById
                        , missingBatchIds = Set.remove detail.summary.batchId model.missingBatchIds
                        , batchList = upsertBatchSummary detail.summary model.batchList
                        , batchLoading = False
                      }
                    , Cmd.none
                    )

                Err _ ->
                    ( { model | batchLoading = False }, Cmd.none )

        Ok "batch_missing" ->
            let
                missingId =
                    Decode.decodeValue (Decode.field "batchId" Decode.string) rawVal |> Result.withDefault ""
            in
            ( { model
                | missingBatchIds = Set.insert missingId model.missingBatchIds
                , batchesById = Dict.remove missingId model.batchesById
                , batchList = List.filter (\b -> b.batchId /= missingId) model.batchList
                , batchLoading = False
              }
            , Cmd.none
            )

        Ok "batch_deleted" ->
            let
                deletedId =
                    Decode.decodeValue (Decode.field "batchId" Decode.string) rawVal |> Result.withDefault ""
            in
            ( { model
                | batchList = List.filter (\b -> b.batchId /= deletedId) model.batchList
                , batchesById = Dict.remove deletedId model.batchesById
                , missingBatchIds = Set.insert deletedId model.missingBatchIds
                , statusNotice = Just t.batchDeletedNotice
              }
            , fetchHealth (effectiveApiKey model)
            )

        Ok "export_done" ->
            let
                fname =
                    Decode.decodeValue (Decode.field "filename" Decode.string) rawVal |> Result.withDefault "batch-export"
            in
            ( { model | statusNotice = Just (t.batchExportedNotice fname) }, Cmd.none )

        Ok "error" ->
            let
                errCode =
                    Decode.decodeValue (Decode.field "code" Decode.string) rawVal |> Result.withDefault ""

                httpStatus =
                    Decode.decodeValue (Decode.field "status" Decode.int) rawVal |> Result.withDefault 0

                itemIndex =
                    Decode.decodeValue (Decode.field "index" Decode.int) rawVal |> Result.withDefault 0

                detail =
                    Decode.decodeValue (Decode.field "detail" Decode.string) rawVal |> Result.withDefault ""

                rawMsg =
                    Decode.decodeValue (Decode.field "message" Decode.string) rawVal |> Result.withDefault ""

                errMsg =
                    case errCode of
                        "list_failed" ->
                            t.errBatchListFailed httpStatus

                        "upload_failed" ->
                            t.errBatchUploadFailed itemIndex detail

                        "start_failed" ->
                            t.errBatchStartFailed detail

                        _ ->
                            if String.isEmpty rawMsg then
                                t.errBatchFailedDefault

                            else
                                rawMsg

                bf =
                    model.batchForm
            in
            ( { model
                | batchForm = { bf | uploading = False }
                , batchLoading = False
                , errorBanner = Just errMsg
              }
            , Cmd.none
            )

        _ ->
            ( model, Cmd.none )


handleBatchMsg : Msg -> Model -> ( Model, Cmd Msg )
handleBatchMsg msg model =
    let
        t =
            activeTranslations model
    in
    case msg of
        SetComposerBatchMode wantBatch ->
            let
                bf =
                    model.batchForm

                canChat =
                    canUseChatForStaged model.stagedFiles model
            in
            if not wantBatch && not canChat then
                ( model, Cmd.none )

            else
                let
                    nextPreset =
                        if wantBatch && not bf.presetTouched && not (List.isEmpty model.stagedFiles) then
                            inferPresetForStaged model.stagedFiles

                        else
                            bf.preset
                in
                ( { model | batchForm = { bf | modeOverride = Just wantBatch, preset = nextPreset } }, Cmd.none )

        ToggleBatchMoreOptions ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | moreOpen = not bf.moreOpen } }, Cmd.none )

        SubmitUrlBatch ->
            let
                urls =
                    detectBareUrls model.draft
            in
            if List.isEmpty urls || model.batchForm.uploading then
                ( model, Cmd.none )

            else
                submitUrlDigestBatch urls model

        OpenBatchInChat batchId ->
            openBatchInChat batchId model

        ToggleBatchItemsExpanded batchId ->
            let
                nextSet =
                    if Set.member batchId model.expandedBatchIds then
                        Set.remove batchId model.expandedBatchIds

                    else
                        Set.insert batchId model.expandedBatchIds
            in
            ( { model | expandedBatchIds = nextSet }, Cmd.none )

        DownloadBatchItemMetadata batchId itemId filename ->
            ( { model | statusNotice = Just (t.batchDownloadingExport filename) }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "download_item_metadata" )
                    , ( "batchId", Encode.string batchId )
                    , ( "itemId", Encode.string itemId )
                    , ( "filename", Encode.string filename )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        DownloadBatchItemInput batchId itemId filename ->
            ( { model | statusNotice = Just (t.batchDownloadingExport filename) }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "download_item_input" )
                    , ( "batchId", Encode.string batchId )
                    , ( "itemId", Encode.string itemId )
                    , ( "filename", Encode.string filename )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        RefreshBatches ->
            ( { model | batchLoading = True }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "list" )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        UpdateBatchPreset val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | preset = val, presetTouched = True } }, Cmd.none )

        UpdateBatchModel val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | model = val } }, Cmd.none )

        UpdateBatchTitle val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | title = val } }, Cmd.none )

        SelectBatchLanguageMode mode ->
            let
                bf =
                    model.batchForm
            in
            if mode == "custom" then
                ( { model
                    | batchForm =
                        { bf
                            | customLanguage = True
                            , languageTouched = True
                            , language =
                                if bf.language == "en" || bf.language == "fi" then
                                    ""

                                else
                                    bf.language
                        }
                  }
                , Cmd.none
                )

            else
                ( { model
                    | batchForm =
                        { bf
                            | customLanguage = False
                            , languageTouched = True
                            , language = mode
                        }
                  }
                , Cmd.none
                )

        UpdateBatchLanguage val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | language = val, languageTouched = True } }, Cmd.none )

        UpdateBatchSchemaFields val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | schemaFields = val } }, Cmd.none )

        UpdateBatchReducePrompt val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | reducePrompt = val } }, Cmd.none )

        UpdateBatchTtlHours val ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | ttlHours = val } }, Cmd.none )

        ToggleBatchDeleteInputs ->
            let
                bf =
                    model.batchForm
            in
            ( { model | batchForm = { bf | deleteInputsOnComplete = not bf.deleteInputsOnComplete } }
            , Cmd.none
            )

        TriggerBatchAction actionName batchId ->
            ( model
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string actionName )
                    , ( "batchId", Encode.string batchId )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        ExportBatch batchId fmt ->
            ( { model | statusNotice = Just (t.batchDownloadingExport fmt) }
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "export" )
                    , ( "batchId", Encode.string batchId )
                    , ( "format", Encode.string fmt )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        DownloadBatchItemAudio batchId itemId filename ->
            ( model
            , batchAction
                (Encode.object
                    [ ( "action", Encode.string "download_item_audio" )
                    , ( "batchId", Encode.string batchId )
                    , ( "itemId", Encode.string itemId )
                    , ( "filename", Encode.string filename )
                    , ( "apiKey", Encode.string model.settings.apiKey )
                    ]
                )
            )

        BatchEventReceived rawVal ->
            handleBatchEvent rawVal model


        _ ->
            ( model, Cmd.none )
