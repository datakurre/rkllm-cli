module View.Batch exposing (batchStatusClass, viewBatchInlineItem, viewDrawerBatches, viewInlineBatchCard)

import Dict
import Html exposing (Html, audio, br, button, details, div, img, label, p, span, strong, summary, text)
import Html.Attributes as Attr
import Html.Events as Events
import I18n
import Icons
import Markdown exposing (renderMarkdown)
import Msg exposing (Msg(..))
import Set
import State exposing (activeLang, activeTranslations, isApiKeyRequired, isBatchesEnabled)
import Tools exposing (isSafeDataImageUrl)
import Types exposing (..)


batchStatusClass : String -> String
batchStatusClass status =
    case status of
        "completed" ->
            "batch-status-pill is-ok"

        "running" ->
            "batch-status-pill is-running"

        "queued" ->
            "batch-status-pill is-queued"

        "paused" ->
            "batch-status-pill is-warn"

        "failed" ->
            "batch-status-pill is-err"

        "cancelled" ->
            "batch-status-pill is-muted"

        _ ->
            "batch-status-pill"


viewDrawerBatches : Model -> Html Msg
viewDrawerBatches model =
    let
        lang =
            activeLang model

        t =
            I18n.translations lang

        storageNote =
            case model.health of
                HealthOk h ->
                    case h.batches of
                        Just b ->
                            I18n.formatBytes lang b.sizeBytes ++ " / " ++ I18n.formatBytes lang b.maxBytes

                        Nothing ->
                            ""

                _ ->
                    ""
    in
    div
        [ Attr.id "drawer-tabpanel-batches"
        , Attr.class "drawer-batches"
        , Attr.attribute "role" "tabpanel"
        , Attr.attribute "aria-labelledby" "drawer-tab-batches"
        ]
        [ div [ Attr.class "drawer-batches-head" ]
            [ span []
                [ text
                    (if String.isEmpty storageNote then
                        t.batchQueueTitle

                     else
                        "NVMe: " ++ storageNote
                    )
                ]
            , button
                [ Attr.type_ "button"
                , Attr.class "btn-icon btn-icon-xs"
                , Attr.title t.refresh
                , Attr.attribute "aria-label" t.refresh
                , Attr.disabled model.batchLoading
                , Events.onClick RefreshBatches
                ]
                [ Icons.refresh 13 ]
            ]
        , if List.isEmpty model.batchList then
            div [ Attr.class "batch-empty" ]
                [ text
                    (if model.batchLoading then
                        t.batchLoadingList

                     else
                        t.batchEmptyList
                    )
                ]

          else
            div [ Attr.class "batch-list" ]
                (List.map
                    (\b ->
                        let
                            doneCount =
                                b.counts.completed + b.counts.failed + b.counts.cancelled

                            displayTitle =
                                if String.isEmpty (String.trim b.title) || b.title == "Batch" then
                                    t.batchFallbackTitle

                                else
                                    b.title
                        in
                        button
                            [ Attr.type_ "button"
                            , Attr.class "batch-row"
                            , Events.onClick (OpenBatchInChat b.batchId)
                            ]
                            [ div [ Attr.class "batch-row-top" ]
                                [ strong [ Attr.class "batch-row-title" ] [ text displayTitle ]
                                , span [ Attr.class (batchStatusClass b.status) ] [ text (t.batchStatusLabel b.status) ]
                                ]
                            , div [ Attr.class "batch-row-meta" ]
                                [ span [] [ text (t.batchPresetLabel b.preset) ]
                                , span [] [ text (" · " ++ String.fromInt doneCount ++ "/" ++ String.fromInt b.counts.total) ]
                                , span [] [ text (" · " ++ I18n.formatBytes lang b.sizeBytes) ]
                                ]
                            ]
                    )
                    model.batchList
                )
        ]


viewInlineBatchCard : Model -> String -> Html Msg
viewInlineBatchCard model batchId =
    let
        t =
            activeTranslations model

        apiKeyRequired =
            isApiKeyRequired model
    in
    if Set.member batchId model.missingBatchIds then
        div [ Attr.class "batch-inline-card" ]
            [ div [ Attr.class "batch-card-header" ]
                [ strong [] [ text batchId ]
                , span [ Attr.class "batch-status-pill is-muted" ] [ text "TTL" ]
                ]
            , div [ Attr.class "batch-info-box" ] [ text t.batchExpiredMissing ]
            ]

    else
        case Dict.get batchId model.batchesById of
            Nothing ->
                div [ Attr.class "batch-inline-card" ]
                    [ div [ Attr.class "batch-card-header" ]
                        [ strong [] [ text batchId ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.class "btn btn-sm"
                            , Events.onClick (OpenBatchInChat batchId)
                            ]
                            [ Icons.refresh 13, span [] [ text t.refresh ] ]
                        ]
                    , div [ Attr.class "batch-info-box" ] [ text t.batchLoadingCard ]
                    ]

            Just detail ->
                let
                    s =
                        detail.summary

                    total =
                        max 1 s.counts.total

                    doneCount =
                        s.counts.completed + s.counts.failed + s.counts.cancelled

                    pct =
                        min 100 ((doneCount * 100) // total)

                    isActive =
                        s.status == "queued" || s.status == "running"

                    isPaused =
                        s.status == "paused"

                    hasFailedOrCancelled =
                        s.counts.failed > 0 || s.counts.cancelled > 0 || s.reduceStatus == "failed"

                    hasAnyImageItems =
                        s.preset == "describe_images" || List.any (\it -> it.detectedKind == "image") detail.items

                    hasWritableImage =
                        List.any .metadataDownloadSupported detail.items

                    displayTitle =
                        if String.isEmpty (String.trim s.title) || s.title == "Batch" then
                            t.batchFallbackTitle

                        else
                            s.title

                    itemCount =
                        List.length detail.items

                    itemsExpanded =
                        itemCount <= 8 || Set.member s.batchId model.expandedBatchIds

                    visibleItems =
                        if itemsExpanded then
                            detail.items

                        else
                            List.take 5 detail.items
                in
                div [ Attr.class "batch-inline-card" ]
                    [ div [ Attr.class "batch-card-header" ]
                        [ div []
                            [ strong [] [ text displayTitle ]
                            , span [ Attr.class "batch-subtitle" ]
                                [ text (" · " ++ t.batchPresetLabel s.preset ++ " · " ++ s.model) ]
                            ]
                        , span [ Attr.class (batchStatusClass s.status) ] [ text (t.batchStatusLabel s.status) ]
                        ]
                    , div [ Attr.class "batch-progress-wrap" ]
                        [ div [ Attr.class "batch-progress-bar" ]
                            [ div [ Attr.class "batch-progress-fill", Attr.style "width" (String.fromInt pct ++ "%") ] [] ]
                        , span [ Attr.class "batch-progress-label" ]
                            [ text
                                (t.batchProgressSummary
                                    { completed = s.counts.completed
                                    , running = s.counts.running
                                    , queued = s.counts.queued
                                    , failed = s.counts.failed
                                    }
                                )
                            ]
                        ]
                    , div [ Attr.class "batch-actions-bar" ]
                        [ if isActive then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (TriggerBatchAction "pause" s.batchId) ]
                                [ text t.batchPause ]

                          else
                            text ""
                        , if isPaused then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm btn-primary", Events.onClick (TriggerBatchAction "resume" s.batchId) ]
                                [ text t.batchResume ]

                          else
                            text ""
                        , if isActive || isPaused then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (TriggerBatchAction "cancel" s.batchId) ]
                                [ text t.batchCancel ]

                          else
                            text ""
                        , if hasFailedOrCancelled && not isActive then
                            button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (TriggerBatchAction "retry-failed" s.batchId) ]
                                [ Icons.rotateCcw 13, span [] [ text t.batchRetryFailed ] ]

                          else
                            text ""
                        , button [ Attr.type_ "button", Attr.class "btn btn-sm btn-danger", Events.onClick (TriggerBatchAction "delete" s.batchId) ]
                            [ Icons.trash 13, span [] [ text t.delete ] ]
                        ]
                    , div [ Attr.class "batch-exports" ]
                        ([ span [ Attr.class "batch-export-label" ] [ text t.batchExportPrefix ] ]
                            ++ (if hasWritableImage then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm btn-primary"
                                        , Attr.title t.batchImagesZipTitle
                                        , Events.onClick (ExportBatch s.batchId "images-zip")
                                        ]
                                        [ Icons.download 13, span [] [ text t.batchImagesZipBtn ] ]
                                    ]

                                else
                                    []
                               )
                            ++ (if s.preset == "radio_program" && s.counts.completed > 0 then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm btn-primary"
                                        , Events.onClick (ExportBatch s.batchId "audio-zip")
                                        ]
                                        [ Icons.download 13, span [] [ text t.batchAudioZipBtn ] ]
                                    ]

                                else
                                    []
                               )
                            ++ (if hasAnyImageItems then
                                    [ button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "xmp-zip") ]
                                        [ Icons.download 13, span [] [ text "XMP ZIP" ] ]
                                    ]

                                else
                                    []
                               )
                            ++ [ button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "markdown") ] [ Icons.download 13, span [] [ text "MD" ] ]
                               , button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "csv") ] [ Icons.download 13, span [] [ text "CSV" ] ]
                               , button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "json") ] [ Icons.download 13, span [] [ text "JSON" ] ]
                               , button [ Attr.type_ "button", Attr.class "btn btn-sm", Events.onClick (ExportBatch s.batchId "jsonl") ] [ Icons.download 13, span [] [ text "JSONL" ] ]
                               ]
                        )
                    , case detail.reduceText of
                        Just rtxt ->
                            let
                                redCopyId =
                                    "reduce-" ++ s.batchId

                                redCopied =
                                    model.copiedBlockId == Just redCopyId
                            in
                            div [ Attr.class "batch-reduce-box" ]
                                [ strong [] [ text t.batchReduceHeading ]
                                , div [] (renderMarkdown t redCopyId model.copiedBlockId rtxt)
                                , div [ Attr.class "output-actions" ]
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.classList [ ( "output-action-btn", True ), ( "copied", redCopied ) ]
                                        , Events.onClick (CopyCode redCopyId rtxt)
                                        ]
                                        [ if redCopied then
                                            Icons.check 13

                                          else
                                            Icons.copy 13
                                        , span []
                                            [ text
                                                (if redCopied then
                                                    t.copied

                                                 else
                                                    t.copyMarkdown
                                                )
                                            ]
                                        ]
                                    , button
                                        [ Attr.type_ "button"
                                        , Attr.class "output-action-btn"
                                        , Events.onClick (DownloadRawOutput (s.batchId ++ "-synthesis.md") "text/markdown;charset=utf-8" rtxt)
                                        ]
                                        [ Icons.download 13
                                        , span [] [ text t.downloadMarkdown ]
                                        ]
                                    ]
                                ]

                        Nothing ->
                            case detail.reduceError of
                                Just rerr ->
                                    div [ Attr.class "batch-reduce-box is-err" ]
                                        [ strong [] [ text t.batchReduceFailedHeading ]
                                        , p [] [ text rerr ]
                                        ]

                                Nothing ->
                                    if s.reduceStatus == "running" || s.reduceStatus == "pending" then
                                        div [ Attr.class "batch-info-box" ]
                                            [ text (t.batchReduceStatusLine (t.batchReduceStatusLabel s.reduceStatus)) ]

                                    else
                                        text ""
                    , div [ Attr.class "batch-items" ]
                        (List.map (viewBatchInlineItem t model.copiedBlockId s.batchId s.preset apiKeyRequired) visibleItems
                            ++ (if itemCount > 8 then
                                    [ button
                                        [ Attr.type_ "button"
                                        , Attr.class "btn btn-sm"
                                        , Events.onClick (ToggleBatchItemsExpanded s.batchId)
                                        ]
                                        [ text
                                            (if itemsExpanded then
                                                t.batchFewerOptions

                                             else
                                                t.batchMoreFiles (itemCount - 5)
                                            )
                                        ]
                                    ]

                                else
                                    []
                               )
                        )
                    ]


viewBatchInlineItem : I18n.Translations -> Maybe String -> String -> String -> Bool -> BatchItemView -> Html Msg
viewBatchInlineItem t copiedBlockId batchId preset apiKeyRequired it =
    let
        showThumb =
            it.detectedKind == "image"
                && not apiKeyRequired
                && List.member it.detectedFormat [ "jpeg", "png", "webp", "gif", "avif", "jxl" ]
                && it.metadataDownloadReason /= Just "input_deleted"

        thumbUrl =
            "/v1/batches/" ++ batchId ++ "/items/" ++ it.itemId ++ "/input"

        itemCopyId =
            "bitem-" ++ batchId ++ "-" ++ it.itemId

        itemCopied =
            copiedBlockId == Just itemCopyId

        rawOut =
            String.trim it.rawText

        ( outExt, outMime, copyLabel ) =
            if preset == "extract_table" || String.startsWith "{" rawOut || String.startsWith "[" rawOut then
                ( ".json", "application/json;charset=utf-8", t.copyRaw )

            else if preset == "transcribe_audio" then
                ( ".txt", "text/plain;charset=utf-8", t.copyRaw )

            else
                ( ".md", "text/markdown;charset=utf-8", t.copyMarkdown )

        outDlName =
            (if String.isEmpty it.filename then
                it.itemId

             else
                it.filename
            )
                ++ outExt

        rawActions =
            if it.status /= "completed" || String.isEmpty rawOut then
                []

            else
                [ button
                    [ Attr.type_ "button"
                    , Attr.classList [ ( "output-action-btn", True ), ( "copied", itemCopied ) ]
                    , Events.onClick (CopyCode itemCopyId it.rawText)
                    ]
                    [ if itemCopied then
                        Icons.check 13

                      else
                        Icons.copy 13
                    , span []
                        [ text
                            (if itemCopied then
                                t.copied

                             else
                                copyLabel
                            )
                        ]
                    ]
                , button
                    [ Attr.type_ "button"
                    , Attr.class "output-action-btn"
                    , Events.onClick (DownloadRawOutput outDlName outMime it.rawText)
                    ]
                    [ Icons.download 13
                    , span [] [ text (t.downloadRaw ++ " (" ++ outExt ++ ")") ]
                    ]
                ]

        imageActions =
            if it.detectedKind /= "image" || it.status /= "completed" then
                []

            else if it.metadataDownloadSupported then
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "output-action-btn"
                    , Attr.title t.downloadWithMetadataTitle
                    , Events.onClick (DownloadBatchItemMetadata batchId it.itemId it.filename)
                    ]
                    [ Icons.download 13
                    , span [] [ text t.downloadWithMetadataBtn ]
                    ]
                ]

            else
                let
                    origBtn =
                        if it.metadataDownloadReason /= Just "input_deleted" then
                            [ button
                                [ Attr.type_ "button"
                                , Attr.class "output-action-btn"
                                , Events.onClick (DownloadBatchItemInput batchId it.itemId it.filename)
                                ]
                                [ Icons.download 13
                                , span [] [ text t.downloadOriginal ]
                                ]
                            ]

                        else
                            []

                    hintText =
                        case it.metadataDownloadReason of
                            Just "input_deleted" ->
                                t.metadataDeletedInputHint

                            Just "exiftool_required" ->
                                t.metadataExiftoolHint

                            Just "format_unsupported" ->
                                t.metadataUnsupportedHint it.detectedFormat

                            _ ->
                                ""
                in
                origBtn
                    ++ (if String.isEmpty hintText then
                            []

                        else
                            [ span [ Attr.class "batch-item-meta-hint" ] [ text hintText ] ]
                       )

        radioAudioActions =
            if preset == "radio_program" && it.status == "completed" then
                [ button
                    [ Attr.type_ "button"
                    , Attr.class "output-action-btn"
                    , Events.onClick (DownloadBatchItemAudio batchId it.itemId it.filename)
                    ]
                    [ Icons.download 13
                    , span [] [ text t.downloadAudioBtn ]
                    ]
                ]

            else
                []

        allActions =
            rawActions ++ imageActions ++ radioAudioActions
    in
    details [ Attr.class "batch-item-card", Attr.attribute "open" "" ]
        [ summary [ Attr.class "batch-item-summary" ]
            [ span [ Attr.class "batch-item-summary-left" ]
                [ if showThumb then
                    img [ Attr.class "batch-item-thumb", Attr.src thumbUrl, Attr.alt it.filename, Attr.attribute "loading" "lazy" ] []

                  else
                    text ""
                , span [ Attr.class "batch-item-name" ]
                    [ text
                        (case it.sourceUrl of
                            Just u ->
                                u

                            Nothing ->
                                it.filename
                        )
                    ]
                ]
            , span [ Attr.class (batchStatusClass it.status) ] [ text (t.batchStatusLabel it.status) ]
            ]
        , case it.error of
            Just e ->
                div [ Attr.class "batch-item-err" ] [ text e ]

            Nothing ->
                text ""
        , if not (List.isEmpty it.parsedFields) then
            div [ Attr.class "batch-kv-grid" ]
                (List.map
                    (\( k, v ) ->
                        div [ Attr.class "batch-kv-row" ]
                            [ span [ Attr.class "batch-kv-key" ] [ text k ]
                            , span [ Attr.class "batch-kv-val" ] [ text v ]
                            ]
                    )
                    it.parsedFields
                )

          else if not (String.isEmpty it.rawText) then
            div [ Attr.style "margin-top" "8px" ]
                (renderMarkdown t itemCopyId copiedBlockId it.rawText)

          else
            text ""
        , if List.isEmpty allActions then
            text ""

          else
            div [ Attr.class "batch-item-actions" ] allActions
        ]
