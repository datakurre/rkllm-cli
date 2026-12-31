module Update.Shortcuts exposing (handleShortcutMsg)

import Api exposing (deleteBookmarkCmd, deleteShortcutCmd, fetchBookmarksCmd, fetchHealth, fetchSharedShortcutsCmd, persist, postBookmarkCmd, postShortcutCmd, postShortcutUseCmd, putBookmarkCmd, putShortcutCmd, showToast)
import Dict
import I18n
import Json.Decode as Decode
import Json.Encode as Encode
import Msg exposing (Msg(..))
import Ports exposing (abortCompressShortcut, abortExtractBookmark, audioAction, compressShortcut, extractBookmark, pickFiles, pickPhotos, stagedFileAction)
import Shortcuts exposing (bookmarkExtractResultDecoder, canBookmarkConversation, canCompressConversation, dedupeStrings, encodeBookmarkExtractRequest, encodeShortcutCompressRequest, extractConversationServiceUrls, extractUrlsFromText, inferConversationShortcutRequirement, isShortcutPinned, isShortcutSatisfied, moveShortcutById, renderShortcutPrompt, serverShortcutToShortcut, shortcutCompressResultDecoder, shortcutInputFields, splitCommaTags, updateBookmarkModal, updateShortcutModal)
import State exposing (activeConversation, activeTranslations, conversationById, conversationTitle, effectiveApiKey, isBatchesEnabled, isBusy, localizePortError, serverCaps, truncateTitle)
import Types exposing (..)
import Update.Chat exposing (submitComposerPrompt)


handleShortcutMsg : Msg -> Model -> ( Model, Cmd Msg )
handleShortcutMsg msg model =
    let
        t =
            activeTranslations model
    in
    case msg of
        ClickShortcut sc ->
            let
                caps =
                    serverCaps model

                visionBlocked =
                    sc.requirement == RequireImage && not caps.anyVision && not (isBatchesEnabled model)

                inputFields =
                    shortcutInputFields t sc

                freshModel =
                    { model | armedShortcutInputs = Dict.empty }

                useCmd =
                    if List.any (\ss -> ss.id == sc.id) model.sharedShortcuts then
                        postShortcutUseCmd (effectiveApiKey model) model.harnessToken sc.id

                    else
                        Cmd.none
            in
            if visionBlocked then
                ( { model | errorBanner = Just t.shortcutNeedsVisionHint }, Cmd.none )

            else if isShortcutSatisfied t sc freshModel then
                let
                    ( nextM, sendCmd ) =
                        submitComposerPrompt
                            { freshModel
                                | draft = sc.prompt
                                , armedShortcut = Nothing
                                , errorBanner = Nothing
                            }
                in
                ( nextM, Cmd.batch [ sendCmd, useCmd ] )

            else
                let
                    armedModel =
                        { freshModel
                            | draft = sc.prompt
                            , armedShortcut = Just sc
                            , errorBanner = Nothing
                            , statusNotice = Nothing
                        }

                    actionCmd =
                        if not (List.isEmpty inputFields) then
                            stagedFileAction
                                (Encode.object
                                    [ ( "action", Encode.string "focus_element" )
                                    , ( "id", Encode.string "shortcut-input-0" )
                                    ]
                                )

                        else
                            case sc.requirement of
                                RequireImage ->
                                    pickPhotos ()

                                RequireAttachment ->
                                    pickFiles ()

                                _ ->
                                    Cmd.none
                in
                ( armedModel
                , Cmd.batch
                    [ actionCmd
                    , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                    , useCmd
                    ]
                )

        ClearArmedShortcut ->
            ( { model
                | armedShortcut = Nothing
                , armedShortcutInputs = Dict.empty
                , voiceTargetShortcutField = Nothing
              }
            , Cmd.none
            )

        UpdateArmedShortcutInput key val ->
            case model.armedShortcut of
                Nothing ->
                    ( model, Cmd.none )

                Just sc ->
                    let
                        nextInputs =
                            Dict.insert key val model.armedShortcutInputs

                        nextDraft =
                            renderShortcutPrompt t sc nextInputs
                    in
                    ( { model
                        | armedShortcutInputs = nextInputs
                        , draft = nextDraft
                        , statusNotice = Nothing
                      }
                    , stagedFileAction (Encode.object [ ( "action", Encode.string "reset_composer_height" ) ])
                    )

        ToggleShortcutVoiceInput fieldName ->
            case model.audioState of
                AudioIdle ->
                    ( { model | voiceTargetShortcutField = Just fieldName }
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

        SubmitArmedShortcut ->
            submitComposerPrompt model

        ToggleShortcutsEditMode ->
            ( { model | shortcutsEditMode = not model.shortcutsEditMode }, Cmd.none )

        OpenCreateShortcutModal ->
            ( { model
                | shortcutModal =
                    Just
                        { mode = ShortcutCreateMode
                        , title = ""
                        , prompt = ""
                        , requirement = RequireNone
                        , tagsText = ""
                        , pinToSpringboard = True
                        , editingShared = False
                        , saving = False
                        , error = Nothing
                        , compressing = False
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Nothing
                        , bookmarkEnabled = False
                        , bookmarkUrl = ""
                        , bookmarkTitle = ""
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }
              }
            , Cmd.none
            )

        OpenEditShortcutModal sc ->
            let
                sharedMatch =
                    model.sharedShortcuts
                        |> List.filter (\ss -> ss.id == sc.id)
                        |> List.head

                detectedUrl =
                    extractUrlsFromText sc.prompt
                        |> List.head
                        |> Maybe.withDefault ""
            in
            ( { model
                | shortcutModal =
                    Just
                        { mode = ShortcutEditMode sc.id
                        , title = sc.title
                        , prompt = sc.prompt
                        , requirement = sc.requirement
                        , tagsText =
                            sharedMatch
                                |> Maybe.map (.tags >> String.join ", ")
                                |> Maybe.withDefault ""
                        , pinToSpringboard = isShortcutPinned sc.id model
                        , editingShared = sharedMatch /= Nothing
                        , saving = False
                        , error = Nothing
                        , compressing = False
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Nothing
                        , bookmarkEnabled = False
                        , bookmarkUrl = detectedUrl
                        , bookmarkTitle = sc.title
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }
              }
            , Cmd.none
            )

        OpenEditSharedShortcutModal ss ->
            let
                detectedUrl =
                    extractUrlsFromText ss.prompt
                        |> List.head
                        |> Maybe.withDefault ""
            in
            ( { model
                | shortcutModal =
                    Just
                        { mode = ShortcutEditMode ss.id
                        , title = ss.title
                        , prompt = ss.prompt
                        , requirement = ss.requirement
                        , tagsText = String.join ", " ss.tags
                        , pinToSpringboard = isShortcutPinned ss.id model
                        , editingShared = True
                        , saving = False
                        , error = Nothing
                        , compressing = False
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Nothing
                        , bookmarkEnabled = False
                        , bookmarkUrl = detectedUrl
                        , bookmarkTitle = ss.title
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }
              }
            , Cmd.none
            )

        PinCatalogShortcut ss ->
            if isShortcutPinned ss.id model then
                ( model, Cmd.none )

            else
                let
                    updated =
                        { model | pinnedShortcuts = model.pinnedShortcuts ++ [ serverShortcutToShortcut ss ] }

                    ( toastModel, toastCmd ) =
                        showToast (t.shortcutPinnedNotice ss.title) updated
                in
                ( toastModel, Cmd.batch [ persist toastModel, toastCmd ] )

        UnpinShortcut targetId ->
            let
                nextList =
                    List.filter (\s -> s.id /= targetId) model.pinnedShortcuts

                ( nextArmed, nextInputs ) =
                    case model.armedShortcut of
                        Just sc ->
                            if sc.id == targetId then
                                ( Nothing, Dict.empty )

                            else
                                ( Just sc, model.armedShortcutInputs )

                        Nothing ->
                            ( Nothing, Dict.empty )

                updated =
                    { model
                        | pinnedShortcuts = nextList
                        , shortcutsEditMode =
                            if List.isEmpty nextList then
                                False

                            else
                                model.shortcutsEditMode
                        , armedShortcut = nextArmed
                        , armedShortcutInputs = nextInputs
                    }

                ( toastModel, toastCmd ) =
                    showToast t.shortcutUnpinnedNotice updated
            in
            ( toastModel, Cmd.batch [ persist toastModel, toastCmd ] )

        MoveShortcut targetId delta ->
            let
                nextList =
                    moveShortcutById targetId delta model.pinnedShortcuts

                updated =
                    { model | pinnedShortcuts = nextList }
            in
            ( updated, persist updated )

        DeleteSharedShortcut ss ->
            ( model
            , deleteShortcutCmd (effectiveApiKey model) model.harnessToken ss.id ss.title
            )

        RefreshSharedShortcuts ->
            ( { model | sharedShortcutsLoading = True }
            , fetchSharedShortcutsCmd (effectiveApiKey model)
            )

        GotSharedShortcuts (Ok items) ->
            ( { model | sharedShortcuts = items, sharedShortcutsLoading = False }, Cmd.none )

        GotSharedShortcuts (Err _) ->
            ( { model | sharedShortcutsLoading = False }, Cmd.none )

        GotSavedShortcut pinOnSave (Ok saved) ->
            let
                existingWithout =
                    List.filter (\s -> s.id /= saved.id) model.sharedShortcuts

                nextShared =
                    saved :: existingWithout

                alreadyPinned =
                    isShortcutPinned saved.id model

                savedAsShortcut =
                    serverShortcutToShortcut saved

                nextPinned =
                    if alreadyPinned then
                        if pinOnSave then
                            List.map
                                (\s ->
                                    if s.id == saved.id then
                                        savedAsShortcut

                                    else
                                        s
                                )
                                model.pinnedShortcuts

                        else
                            List.filter (\s -> s.id /= saved.id) model.pinnedShortcuts

                    else if pinOnSave then
                        model.pinnedShortcuts ++ [ savedAsShortcut ]

                    else
                        model.pinnedShortcuts

                updated =
                    { model
                        | sharedShortcuts = nextShared
                        , pinnedShortcuts = nextPinned
                        , shortcutModal = Nothing
                        , statusNotice = Just (t.shortcutSavedNotice saved.title)
                    }
            in
            ( updated, Cmd.batch [ persist updated, fetchHealth (effectiveApiKey updated) ] )

        GotSavedShortcut _ (Err _) ->
            ( updateShortcutModal (\m -> { m | saving = False, error = Just t.shortcutSaveFailed }) model
            , Cmd.none
            )

        GotDeletedShortcut deletedId scTitle (Ok ()) ->
            let
                nextPinned =
                    List.filter (\s -> s.id /= deletedId) model.pinnedShortcuts

                ( nextArmed, nextInputs ) =
                    case model.armedShortcut of
                        Just sc ->
                            if sc.id == deletedId then
                                ( Nothing, Dict.empty )

                            else
                                ( Just sc, model.armedShortcutInputs )

                        Nothing ->
                            ( Nothing, Dict.empty )

                updated =
                    { model
                        | sharedShortcuts = List.filter (\s -> s.id /= deletedId) model.sharedShortcuts
                        , pinnedShortcuts = nextPinned
                        , shortcutsEditMode =
                            if List.isEmpty nextPinned then
                                False

                            else
                                model.shortcutsEditMode
                        , armedShortcut = nextArmed
                        , armedShortcutInputs = nextInputs
                    }

                ( toastModel, toastCmd ) =
                    showToast (t.shortcutDeletedNotice scTitle) updated
            in
            ( toastModel, Cmd.batch [ persist toastModel, fetchHealth (effectiveApiKey toastModel), toastCmd ] )

        GotDeletedShortcut _ _ (Err _) ->
            let
                ( toastModel, toastCmd ) =
                    showToast t.shortcutDeleteFailed model
            in
            ( toastModel, Cmd.batch [ fetchSharedShortcutsCmd (effectiveApiKey toastModel), toastCmd ] )

        GotShortcutUseRecorded _ ->
            ( model, Cmd.none )

        UpdateShortcutCatalogQuery q ->
            ( { model | shortcutCatalogQuery = q }, Cmd.none )

        ToggleShortcutCatalog ->
            let
                opening =
                    not model.shortcutCatalogOpen

                fetchCmd =
                    if opening && List.isEmpty model.sharedShortcuts && not model.sharedShortcutsLoading then
                        fetchSharedShortcutsCmd (effectiveApiKey model)

                    else
                        Cmd.none
            in
            ( { model | shortcutCatalogOpen = opening }, fetchCmd )

        UpdateShortcutModalTitle val ->
            ( updateShortcutModal (\m -> { m | title = val, error = Nothing }) model, Cmd.none )

        UpdateShortcutModalPrompt val ->
            ( updateShortcutModal (\m -> { m | prompt = val, error = Nothing }) model, Cmd.none )

        UpdateShortcutModalReq req ->
            ( updateShortcutModal (\m -> { m | requirement = req }) model, Cmd.none )

        UpdateShortcutModalTags val ->
            ( updateShortcutModal (\m -> { m | tagsText = val }) model, Cmd.none )

        ToggleShortcutModalPin ->
            ( updateShortcutModal (\m -> { m | pinToSpringboard = not m.pinToSpringboard }) model, Cmd.none )

        UpdateShortcutRefineText val ->
            ( updateShortcutModal (\m -> { m | refineInstruction = val }) model, Cmd.none )

        CloseShortcutModal ->
            let
                wasCompressing =
                    model.shortcutModal
                        |> Maybe.map .compressing
                        |> Maybe.withDefault False
            in
            ( { model | shortcutModal = Nothing }
            , if wasCompressing then
                abortCompressShortcut ()

              else
                Cmd.none
            )

        SaveShortcutModal ->
            case model.shortcutModal of
                Just modal ->
                    let
                        cleanTitle =
                            String.trim modal.title

                        cleanPrompt =
                            String.trim modal.prompt
                    in
                    if String.isEmpty cleanTitle || String.isEmpty cleanPrompt || modal.compressing || modal.saving then
                        ( model, Cmd.none )

                    else
                        let
                            bmUrl =
                                String.trim modal.bookmarkUrl

                            bmCmd =
                                if modal.bookmarkEnabled && not (String.isEmpty bmUrl) then
                                    postBookmarkCmd
                                        (effectiveApiKey model)
                                        model.harnessToken
                                        False
                                        { url = bmUrl
                                        , title =
                                            if String.isEmpty (String.trim modal.bookmarkTitle) then
                                                cleanTitle

                                            else
                                                String.trim modal.bookmarkTitle
                                        , description = String.trim modal.bookmarkDescription
                                        , tags = splitCommaTags modal.bookmarkTagsText
                                        }

                                else
                                    Cmd.none

                            payload =
                                { title = cleanTitle
                                , prompt = cleanPrompt
                                , requirement = modal.requirement
                                , tags = splitCommaTags modal.tagsText
                                }
                        in
                        case modal.mode of
                            ShortcutEditMode targetId ->
                                if modal.editingShared then
                                    ( updateShortcutModal (\m -> { m | saving = True, error = Nothing }) model
                                    , Cmd.batch [ putShortcutCmd (effectiveApiKey model) model.harnessToken targetId modal.pinToSpringboard payload, bmCmd ]
                                    )

                                else
                                    let
                                        nextPinned =
                                            List.map
                                                (\sc ->
                                                    if sc.id == targetId then
                                                        { sc
                                                            | title = cleanTitle
                                                            , prompt = cleanPrompt
                                                            , requirement = modal.requirement
                                                            , capability = Nothing
                                                        }

                                                    else
                                                        sc
                                                )
                                                model.pinnedShortcuts

                                        updated =
                                            { model
                                                | pinnedShortcuts = nextPinned
                                                , shortcutModal = Nothing
                                                , statusNotice = Just (t.shortcutSavedNotice cleanTitle)
                                            }
                                    in
                                    ( updated, Cmd.batch [ persist updated, bmCmd ] )

                            _ ->
                                ( updateShortcutModal (\m -> { m | saving = True, error = Nothing }) model
                                , Cmd.batch [ postShortcutCmd (effectiveApiKey model) model.harnessToken modal.pinToSpringboard payload, bmCmd ]
                                )

                Nothing ->
                    ( model, Cmd.none )

        StartCompressShortcut ->
            let
                conv =
                    activeConversation model
            in
            if not (canCompressConversation model conv) then
                ( model, Cmd.none )

            else
                let
                    detectedReq =
                        inferConversationShortcutRequirement model conv

                    fallbackTitle =
                        truncateTitle (conversationTitle t conv)

                    detectedUrl =
                        extractConversationServiceUrls conv
                            |> List.head
                            |> Maybe.withDefault ""

                    modalState =
                        { mode = ShortcutCompressMode
                        , title = fallbackTitle
                        , prompt = ""
                        , requirement = detectedReq
                        , tagsText = ""
                        , pinToSpringboard = True
                        , editingShared = False
                        , saving = False
                        , error = Nothing
                        , compressing = True
                        , compressError = Nothing
                        , refineInstruction = ""
                        , sourceConvId = Just conv.id
                        , bookmarkEnabled = not (String.isEmpty detectedUrl)
                        , bookmarkUrl = detectedUrl
                        , bookmarkTitle = fallbackTitle
                        , bookmarkDescription = ""
                        , bookmarkTagsText = ""
                        }

                    payload =
                        encodeShortcutCompressRequest model conv detectedReq "" "" ""
                in
                ( { model | shortcutModal = Just modalState, openMsgMenuId = Nothing }
                , compressShortcut payload
                )

        RefineCompressShortcut ->
            case model.shortcutModal of
                Just modal ->
                    if modal.compressing then
                        ( model, Cmd.none )

                    else
                        let
                            conv =
                                modal.sourceConvId
                                    |> Maybe.andThen (\cid -> conversationById cid model)
                                    |> Maybe.withDefault (activeConversation model)

                            payload =
                                encodeShortcutCompressRequest
                                    model
                                    conv
                                    modal.requirement
                                    modal.title
                                    modal.prompt
                                    (String.trim modal.refineInstruction)
                        in
                        ( { model
                            | shortcutModal =
                                Just
                                    { modal
                                        | compressing = True
                                        , compressError = Nothing
                                    }
                          }
                        , compressShortcut payload
                        )

                Nothing ->
                    ( model, Cmd.none )

        ShortcutCompressedReceived rawVal ->
            case model.shortcutModal of
                Just modal ->
                    case Decode.decodeValue shortcutCompressResultDecoder rawVal of
                        Ok res ->
                            if res.ok then
                                let
                                    nextTitle =
                                        if String.isEmpty (String.trim res.title) then
                                            modal.title

                                        else
                                            String.trim res.title

                                    nextPrompt =
                                        if String.isEmpty (String.trim res.prompt) then
                                            modal.prompt

                                        else
                                            String.trim res.prompt

                                    nextReq =
                                        res.requirement
                                            |> Maybe.withDefault modal.requirement

                                    nextBmUrl =
                                        if String.isEmpty (String.trim res.bookmarkUrl) then
                                            modal.bookmarkUrl

                                        else
                                            String.trim res.bookmarkUrl

                                    nextBmTitle =
                                        if String.isEmpty (String.trim res.bookmarkTitle) then
                                            if String.isEmpty (String.trim modal.bookmarkTitle) then
                                                nextTitle

                                            else
                                                modal.bookmarkTitle

                                        else
                                            String.trim res.bookmarkTitle

                                    nextBmDesc =
                                        if String.isEmpty (String.trim res.bookmarkDescription) then
                                            modal.bookmarkDescription

                                        else
                                            String.trim res.bookmarkDescription

                                    nextBmTags =
                                        if List.isEmpty res.bookmarkTags then
                                            modal.bookmarkTagsText

                                        else
                                            String.join ", " res.bookmarkTags
                                in
                                ( { model
                                    | shortcutModal =
                                        Just
                                            { modal
                                                | title = nextTitle
                                                , prompt = nextPrompt
                                                , requirement = nextReq
                                                , compressing = False
                                                , compressError = Nothing
                                                , refineInstruction = ""
                                                , bookmarkEnabled = modal.bookmarkEnabled || not (String.isEmpty nextBmUrl)
                                                , bookmarkUrl = nextBmUrl
                                                , bookmarkTitle = nextBmTitle
                                                , bookmarkDescription = nextBmDesc
                                                , bookmarkTagsText = nextBmTags
                                            }
                                  }
                                , Cmd.none
                                )

                            else
                                ( { model
                                    | shortcutModal =
                                        Just
                                            { modal
                                                | compressing = False
                                                , compressError = Just (Maybe.withDefault t.shortcutCompressFailed res.error)
                                            }
                                  }
                                , Cmd.none
                                )

                        Err _ ->
                            ( { model
                                | shortcutModal =
                                    Just
                                        { modal
                                            | compressing = False
                                            , compressError = Just t.shortcutCompressFailed
                                        }
                              }
                            , Cmd.none
                            )

                Nothing ->
                    ( model, Cmd.none )

        ToggleShortcutModalBookmark ->
            ( updateShortcutModal (\m -> { m | bookmarkEnabled = not m.bookmarkEnabled }) model, Cmd.none )

        UpdateShortcutModalBookmarkUrl val ->
            ( updateShortcutModal (\m -> { m | bookmarkUrl = val }) model, Cmd.none )

        UpdateShortcutModalBookmarkTitle val ->
            ( updateShortcutModal (\m -> { m | bookmarkTitle = val }) model, Cmd.none )

        UpdateShortcutModalBookmarkDesc val ->
            ( updateShortcutModal (\m -> { m | bookmarkDescription = val }) model, Cmd.none )

        UpdateShortcutModalBookmarkTags val ->
            ( updateShortcutModal (\m -> { m | bookmarkTagsText = val }) model, Cmd.none )

        RefreshBookmarks ->
            ( { model | bookmarksLoading = True }
            , fetchBookmarksCmd (effectiveApiKey model)
            )

        GotBookmarks (Ok items) ->
            ( { model | bookmarks = items, bookmarksLoading = False }, Cmd.none )

        GotBookmarks (Err _) ->
            ( { model | bookmarksLoading = False }, Cmd.none )

        UpdateBookmarkSearchQuery q ->
            ( { model | bookmarkSearchQuery = q }, Cmd.none )

        OpenCreateBookmarkModal ->
            ( { model
                | bookmarkModal =
                    Just
                        { mode = BookmarkCreateMode
                        , url = ""
                        , title = ""
                        , description = ""
                        , tagsText = ""
                        , extracting = False
                        , saving = False
                        , error = Nothing
                        }
              }
            , Cmd.none
            )

        OpenEditBookmarkModal bm ->
            ( { model
                | bookmarkModal =
                    Just
                        { mode = BookmarkEditMode bm.id
                        , url = bm.url
                        , title = bm.title
                        , description = bm.description
                        , tagsText = String.join ", " bm.tags
                        , extracting = False
                        , saving = False
                        , error = Nothing
                        }
              }
            , Cmd.none
            )

        StartBookmarkService ->
            let
                conv =
                    activeConversation model

                detectedUrl =
                    extractConversationServiceUrls conv
                        |> List.head
                        |> Maybe.withDefault ""

                fallbackTitle =
                    truncateTitle (conversationTitle t conv)

                modalState =
                    { mode = BookmarkExtractMode
                    , url = detectedUrl
                    , title = fallbackTitle
                    , description = ""
                    , tagsText = ""
                    , extracting = True
                    , saving = False
                    , error = Nothing
                    }

                payload =
                    encodeBookmarkExtractRequest model conv detectedUrl
            in
            ( { model | bookmarkModal = Just modalState, openMsgMenuId = Nothing }
            , extractBookmark payload
            )

        CloseBookmarkModal ->
            ( { model | bookmarkModal = Nothing }
            , abortExtractBookmark ()
            )

        UpdateBookmarkModalUrl val ->
            ( updateBookmarkModal (\m -> { m | url = val, error = Nothing }) model, Cmd.none )

        UpdateBookmarkModalTitle val ->
            ( updateBookmarkModal (\m -> { m | title = val, error = Nothing }) model, Cmd.none )

        UpdateBookmarkModalDesc val ->
            ( updateBookmarkModal (\m -> { m | description = val }) model, Cmd.none )

        UpdateBookmarkModalTags val ->
            ( updateBookmarkModal (\m -> { m | tagsText = val }) model, Cmd.none )

        SaveBookmarkModal ->
            case model.bookmarkModal of
                Just modal ->
                    let
                        cleanUrl =
                            String.trim modal.url
                    in
                    if modal.saving || String.isEmpty cleanUrl then
                        ( model, Cmd.none )

                    else
                        let
                            payload =
                                { url = cleanUrl
                                , title = String.trim modal.title
                                , description = String.trim modal.description
                                , tags = splitCommaTags modal.tagsText
                                }

                            cmd =
                                case modal.mode of
                                    BookmarkEditMode bmId ->
                                        putBookmarkCmd (effectiveApiKey model) model.harnessToken bmId payload

                                    _ ->
                                        postBookmarkCmd (effectiveApiKey model) model.harnessToken True payload
                        in
                        ( updateBookmarkModal (\m -> { m | saving = True, error = Nothing }) model
                        , cmd
                        )

                Nothing ->
                    ( model, Cmd.none )

        GotSavedBookmark closeModal (Ok saved) ->
            let
                updatedList =
                    saved :: List.filter (\b -> b.id /= saved.id && b.url /= saved.url) model.bookmarks

                nextModal =
                    if closeModal then
                        Nothing

                    else
                        model.bookmarkModal
            in
            ( { model
                | bookmarks = updatedList
                , bookmarkModal = nextModal
                , statusNotice = Just (t.bookmarkSavedNotice saved.title)
              }
            , fetchHealth (effectiveApiKey model)
            )

        GotSavedBookmark closeModal (Err _) ->
            if closeModal then
                ( updateBookmarkModal (\m -> { m | saving = False, error = Just t.bookmarkSaveFailed }) model
                , Cmd.none
                )

            else
                ( { model | errorBanner = Just t.bookmarkSaveFailed }, Cmd.none )

        DeleteBookmark bm ->
            ( { model | bookmarks = List.filter (\b -> b.id /= bm.id) model.bookmarks }
            , deleteBookmarkCmd (effectiveApiKey model) model.harnessToken bm.id bm.title
            )

        GotDeletedBookmark bmTitle (Ok ()) ->
            ( { model | statusNotice = Just (t.bookmarkDeletedNotice bmTitle) }, fetchHealth (effectiveApiKey model) )

        GotDeletedBookmark _ (Err _) ->
            ( model, fetchBookmarksCmd (effectiveApiKey model) )

        BookmarkExtractedReceived rawVal ->
            case model.bookmarkModal of
                Just modal ->
                    case Decode.decodeValue bookmarkExtractResultDecoder rawVal of
                        Ok res ->
                            let
                                nextUrl =
                                    if String.isEmpty (String.trim res.url) then
                                        modal.url

                                    else
                                        String.trim res.url

                                nextTitle =
                                    if String.isEmpty (String.trim res.title) then
                                        modal.title

                                    else
                                        String.trim res.title

                                nextDesc =
                                    if String.isEmpty (String.trim res.description) then
                                        modal.description

                                    else
                                        String.trim res.description

                                nextTags =
                                    if List.isEmpty res.tags then
                                        modal.tagsText

                                    else
                                        String.join ", " res.tags

                                nextErr =
                                    if res.ok then
                                        Nothing

                                    else
                                        Just (Maybe.withDefault t.bookmarkExtractFailed res.error)
                            in
                            ( { model
                                | bookmarkModal =
                                    Just
                                        { modal
                                            | url = nextUrl
                                            , title = nextTitle
                                            , description = nextDesc
                                            , tagsText = nextTags
                                            , extracting = False
                                            , error = nextErr
                                        }
                              }
                            , Cmd.none
                            )

                        Err _ ->
                            ( updateBookmarkModal
                                (\m -> { m | extracting = False, error = Just t.bookmarkExtractFailed })
                                model
                            , Cmd.none
                            )

                Nothing ->
                    ( model, Cmd.none )


        _ ->
            ( model, Cmd.none )
