module Shortcuts exposing (..)

import Dict exposing (Dict)
import I18n
import Json.Decode as Decode exposing (Decoder)
import Json.Encode as Encode
import Set
import State exposing (activeLang, activeTranslations, andMap, effectiveApiKey, isBusy, optionalField, serverCaps)
import Tools exposing (extractUrlArg)
import Types exposing (..)


shortcutRequirementFromString : String -> ShortcutRequirement
shortcutRequirementFromString raw =
    case String.toLower (String.trim raw) of
        "text" ->
            RequireText

        "input" ->
            RequireText

        "attachment" ->
            RequireAttachment

        "file" ->
            RequireAttachment

        "image" ->
            RequireImage

        "photo" ->
            RequireImage

        _ ->
            RequireNone


shortcutRequirementToString : ShortcutRequirement -> String
shortcutRequirementToString req =
    case req of
        RequireNone ->
            "none"

        RequireText ->
            "text"

        RequireAttachment ->
            "attachment"

        RequireImage ->
            "image"


serverShortcutToShortcut : ServerShortcut -> Shortcut
serverShortcutToShortcut ss =
    { id = ss.id
    , title = ss.title
    , prompt = ss.prompt
    , requirement = ss.requirement
    , capability = ss.capability
    }


isShortcutPinned : String -> Model -> Bool
isShortcutPinned targetId model =
    List.any (\sc -> sc.id == targetId) model.pinnedShortcuts


visibleEmptyStateShortcuts : Model -> List Shortcut
visibleEmptyStateShortcuts model =
    let
        hydrate sc =
            case List.filter (\ss -> ss.id == sc.id) model.sharedShortcuts of
                ss :: _ ->
                    serverShortcutToShortcut ss

                [] ->
                    sc
    in
    List.map hydrate model.pinnedShortcuts


filterSharedShortcuts : String -> List ServerShortcut -> List ServerShortcut
filterSharedShortcuts rawQuery list =
    let
        tokens =
            rawQuery
                |> String.trim
                |> String.toLower
                |> String.words
                |> List.filter (not << String.isEmpty)
    in
    if List.isEmpty tokens then
        list

    else
        let
            scoreItem ss =
                let
                    titleLower =
                        String.toLower ss.title

                    tagsLower =
                        String.toLower (String.join " " ss.tags)

                    promptLower =
                        String.toLower ss.prompt

                    blob =
                        titleLower ++ " " ++ tagsLower ++ " " ++ promptLower

                    allMatch =
                        List.all (\tok -> String.contains tok blob) tokens
                in
                if not allMatch then
                    Nothing

                else
                    let
                        titleHits =
                            List.length (List.filter (\tok -> String.contains tok titleLower) tokens)

                        tagHits =
                            List.length (List.filter (\tok -> String.contains tok tagsLower) tokens)

                        rank =
                            titleHits * 3 + tagHits * 2
                    in
                    Just ( rank, ss )
        in
        list
            |> List.filterMap scoreItem
            |> List.sortBy (\( r, _ ) -> -r)
            |> List.map Tuple.second


moveShortcutById : String -> Int -> List Shortcut -> List Shortcut
moveShortcutById targetId delta list =
    let
        indexed =
            List.indexedMap Tuple.pair list

        currentIdx =
            indexed
                |> List.filter (\( _, s ) -> s.id == targetId)
                |> List.head
                |> Maybe.map Tuple.first
    in
    case currentIdx of
        Just idx ->
            let
                targetIdx =
                    clamp 0 (List.length list - 1) (idx + delta)
            in
            if targetIdx == idx then
                list

            else
                case List.filter (\s -> s.id == targetId) list of
                    item :: _ ->
                        let
                            without =
                                List.filter (\s -> s.id /= targetId) list
                        in
                        List.take targetIdx without ++ (item :: List.drop targetIdx without)

                    [] ->
                        list

        Nothing ->
            list


hasAnyAttachment : Model -> Bool
hasAnyAttachment model =
    not (List.isEmpty model.stagedFiles)
        || not (List.isEmpty model.attachedFiles)
        || not (List.isEmpty model.pendingPhotos)


hasAnyImageAttachment : Model -> Bool
hasAnyImageAttachment model =
    not (List.isEmpty model.pendingPhotos)
        || List.any (\f -> f.category == "image") model.stagedFiles


extractShortcutPlaceholders : String -> List String
extractShortcutPlaceholders prompt =
    let
        go remaining seen acc =
            case String.indexes "{{" remaining of
                [] ->
                    List.reverse acc

                openIdx :: _ ->
                    let
                        afterOpen =
                            String.dropLeft (openIdx + 2) remaining
                    in
                    case String.indexes "}}" afterOpen of
                        [] ->
                            List.reverse acc

                        closeIdx :: _ ->
                            let
                                inner =
                                    String.left closeIdx afterOpen

                                rest =
                                    String.dropLeft (closeIdx + 2) afterOpen

                                cleanName =
                                    String.trim inner

                                isValid =
                                    not (String.isEmpty cleanName)
                                        && String.length cleanName
                                        <= 60
                                        && not (String.contains "{" inner)
                                        && not (String.contains "}" inner)
                                        && not (String.contains "\n" inner)

                                normKey =
                                    String.toLower cleanName
                            in
                            if isValid && not (Set.member normKey seen) then
                                go rest (Set.insert normKey seen) (cleanName :: acc)

                            else
                                go rest seen acc
    in
    go prompt Set.empty []


shortcutInputFields : I18n.Translations -> Shortcut -> List String
shortcutInputFields t sc =
    let
        placeholders =
            extractShortcutPlaceholders sc.prompt
    in
    if not (List.isEmpty placeholders) then
        placeholders

    else if sc.requirement == RequireText then
        [ t.shortcutDefaultInputLabel ]

    else
        []


renderShortcutPrompt : I18n.Translations -> Shortcut -> Dict String String -> String
renderShortcutPrompt t sc inputs =
    let
        placeholders =
            extractShortcutPlaceholders sc.prompt
    in
    if not (List.isEmpty placeholders) then
        let
            lookupValue name =
                let
                    norm =
                        String.toLower (String.trim name)
                in
                Dict.toList inputs
                    |> List.filter (\( k, _ ) -> String.toLower (String.trim k) == norm)
                    |> List.head
                    |> Maybe.map (Tuple.second >> String.trim)
                    |> Maybe.withDefault ""

            replaceAll remaining acc =
                case String.indexes "{{" remaining of
                    [] ->
                        acc ++ remaining

                    openIdx :: _ ->
                        let
                            prefix =
                                String.left openIdx remaining

                            afterOpen =
                                String.dropLeft (openIdx + 2) remaining
                        in
                        case String.indexes "}}" afterOpen of
                            [] ->
                                acc ++ remaining

                            closeIdx :: _ ->
                                let
                                    inner =
                                        String.left closeIdx afterOpen

                                    rest =
                                        String.dropLeft (closeIdx + 2) afterOpen

                                    cleanName =
                                        String.trim inner

                                    isValid =
                                        not (String.isEmpty cleanName)
                                            && String.length cleanName
                                            <= 60
                                            && not (String.contains "{" inner)
                                            && not (String.contains "}" inner)
                                            && not (String.contains "\n" inner)

                                    val =
                                        if isValid then
                                            lookupValue cleanName

                                        else
                                            ""
                                in
                                if not (String.isEmpty val) then
                                    replaceAll rest (acc ++ prefix ++ val)

                                else
                                    replaceAll rest (acc ++ prefix ++ "{{" ++ inner ++ "}}")
        in
        replaceAll sc.prompt ""

    else if sc.requirement == RequireText then
        let
            val =
                Dict.get t.shortcutDefaultInputLabel inputs
                    |> Maybe.withDefault ""
                    |> String.trim

            base =
                String.trim sc.prompt
        in
        if String.isEmpty val then
            sc.prompt

        else if String.endsWith ":" base || String.endsWith "?" base then
            base ++ " " ++ val

        else
            base ++ "\n" ++ val

    else
        sc.prompt


missingShortcutInputs : I18n.Translations -> Shortcut -> Dict String String -> List String
missingShortcutInputs t sc inputs =
    shortcutInputFields t sc
        |> List.filter
            (\field ->
                Dict.get field inputs
                    |> Maybe.withDefault ""
                    |> String.trim
                    |> String.isEmpty
            )


isShortcutAttachmentSatisfied : ShortcutRequirement -> Model -> Bool
isShortcutAttachmentSatisfied req model =
    case req of
        RequireNone ->
            True

        RequireText ->
            True

        RequireAttachment ->
            hasAnyAttachment model

        RequireImage ->
            hasAnyImageAttachment model


isShortcutSatisfied : I18n.Translations -> Shortcut -> Model -> Bool
isShortcutSatisfied t sc model =
    isShortcutAttachmentSatisfied sc.requirement model
        && List.isEmpty (missingShortcutInputs t sc model.armedShortcutInputs)


armedShortcutBlockedReason : Model -> Maybe String
armedShortcutBlockedReason model =
    case model.armedShortcut of
        Nothing ->
            Nothing

        Just sc ->
            let
                t =
                    activeTranslations model

                missingInputs =
                    missingShortcutInputs t sc model.armedShortcutInputs
            in
            if not (List.isEmpty missingInputs) then
                Just (t.shortcutSendBlockedText missingInputs)

            else if not (isShortcutAttachmentSatisfied sc.requirement model) then
                case sc.requirement of
                    RequireAttachment ->
                        Just t.shortcutSendBlockedFile

                    RequireImage ->
                        Just t.shortcutSendBlockedImage

                    _ ->
                        Nothing

            else
                Nothing


updateShortcutModal : (ShortcutModalState -> ShortcutModalState) -> Model -> Model
updateShortcutModal fn model =
    { model | shortcutModal = Maybe.map fn model.shortcutModal }


updateBookmarkModal : (BookmarkModalState -> BookmarkModalState) -> Model -> Model
updateBookmarkModal fn model =
    { model | bookmarkModal = Maybe.map fn model.bookmarkModal }


splitCommaTags : String -> List String
splitCommaTags raw =
    raw
        |> String.split ","
        |> List.map String.trim
        |> List.filter (not << String.isEmpty)


extractUrlsFromText : String -> List String
extractUrlsFromText txt =
    let
        stripTrail ch s =
            if String.endsWith ch s then
                stripTrail ch (String.dropRight 1 s)

            else
                s

        stripLead ch s =
            if String.startsWith ch s then
                stripLead ch (String.dropLeft 1 s)

            else
                s

        clean tok =
            tok
                |> stripLead "("
                |> stripLead "["
                |> stripLead "<"
                |> stripLead "\""
                |> stripLead "'"
                |> stripTrail "."
                |> stripTrail ","
                |> stripTrail ";"
                |> stripTrail ")"
                |> stripTrail "]"
                |> stripTrail ">"
                |> stripTrail "\""
                |> stripTrail "'"
    in
    txt
        |> String.words
        |> List.map clean
        |> List.filter (\w -> String.startsWith "https://" w || String.startsWith "http://" w)


dedupeStrings : List String -> List String
dedupeStrings items =
    List.foldl
        (\item acc ->
            if List.member item acc then
                acc

            else
                acc ++ [ item ]
        )
        []
        items


extractConversationServiceUrls : Conversation -> List String
extractConversationServiceUrls conv =
    let
        toolUrls =
            conv.messages
                |> List.concatMap .toolCalls
                |> List.filter (\tc -> tc.name == "web_browse" || tc.name == "web_fetch")
                |> List.map (\tc -> String.trim (extractUrlArg tc.arguments))
                |> List.filter (\u -> String.startsWith "https://" u || String.startsWith "http://" u)

        msgUrls =
            conv.messages
                |> List.filter (\m -> m.role == UserRole || m.role == AssistantRole)
                |> List.concatMap (\m -> extractUrlsFromText m.content)
    in
    dedupeStrings (toolUrls ++ msgUrls)


canBookmarkConversation : Model -> Conversation -> Bool
canBookmarkConversation model conv =
    not (isBusy model)
        && not (List.isEmpty (extractConversationServiceUrls conv))


encodeBookmarkExtractRequest : Model -> Conversation -> String -> Encode.Value
encodeBookmarkExtractRequest model conv detectedUrl =
    let
        modelName =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "rkllm"

        targetLang =
            if model.settings.promptLanguage == "fi" then
                "Finnish"

            else if model.settings.promptLanguage == "en" then
                "English"

            else
                case activeLang model of
                    I18n.Fi ->
                        "Finnish (or match the chat language)"

                    I18n.En ->
                        "match the chat language"
    in
    Encode.object
        [ ( "model", Encode.string modelName )
        , ( "apiKey", Encode.string (effectiveApiKey model) )
        , ( "languageHint", Encode.string targetLang )
        , ( "detectedUrl", Encode.string detectedUrl )
        , ( "transcript", Encode.string (buildConversationSummaryForShortcut model conv) )
        ]


canCompressConversation : Model -> Conversation -> Bool
canCompressConversation model conv =
    not (isBusy model)
        && List.any (\m -> m.role == UserRole && not (String.isEmpty (String.trim m.content))) conv.messages
        && List.any (\m -> m.role == AssistantRole && m.batchId == Nothing && not (String.isEmpty (String.trim m.content))) conv.messages


inferConversationShortcutRequirement : Model -> Conversation -> ShortcutRequirement
inferConversationShortcutRequirement model conv =
    let
        hasImages =
            List.any (\m -> m.role == UserRole && (not (List.isEmpty m.images) || not (List.isEmpty m.photoRefs))) conv.messages

        usedDocTools =
            List.any
                (\m ->
                    List.any
                        (\tc -> tc.name == "read_document" || tc.name == "search_document")
                        m.toolCalls
                )
                conv.messages
    in
    if hasImages then
        RequireImage

    else if usedDocTools || not (List.isEmpty model.attachedFiles) then
        RequireAttachment

    else
        RequireNone


buildConversationSummaryForShortcut : Model -> Conversation -> String
buildConversationSummaryForShortcut model conv =
    let
        formatMsg m =
            case m.role of
                UserRole ->
                    let
                        imgNote =
                            if not (List.isEmpty m.images) || not (List.isEmpty m.photoRefs) then
                                " [attached " ++ String.fromInt (max (List.length m.images) (List.length m.photoRefs)) ++ " image(s)]"

                            else
                                ""
                    in
                    Just ("USER" ++ imgNote ++ ": " ++ String.left 1200 (String.trim m.content))

                AssistantRole ->
                    if m.batchId /= Nothing then
                        Nothing

                    else
                        let
                            toolsNote =
                                if List.isEmpty m.toolCalls then
                                    ""

                                else
                                    " [tools: " ++ String.join ", " (List.map .name m.toolCalls) ++ "]"

                            body =
                                String.left 1400 (String.trim m.content)
                        in
                        if String.isEmpty body && String.isEmpty toolsNote then
                            Nothing

                        else
                            Just ("ASSISTANT" ++ toolsNote ++ ": " ++ body)

                ToolRole ->
                    Nothing

        fileHeader =
            if List.isEmpty model.attachedFiles then
                ""

            else
                "ATTACHED FILES: "
                    ++ String.join ", " (List.map .name model.attachedFiles)
                    ++ "\n\n"

        serviceUrls =
            extractConversationServiceUrls conv

        serviceHeader =
            if List.isEmpty serviceUrls then
                ""

            else
                "VISITED SERVICE URLS: "
                    ++ String.join ", " (List.take 8 serviceUrls)
                    ++ "\n\n"

        transcript =
            conv.messages
                |> List.filterMap formatMsg
                |> String.join "\n\n"
    in
    String.left 6500 (fileHeader ++ serviceHeader ++ transcript)


encodeShortcutCompressRequest :
    Model
    -> Conversation
    -> ShortcutRequirement
    -> String
    -> String
    -> String
    -> Encode.Value
encodeShortcutCompressRequest model conv detectedReq currentTitle currentPrompt refineInstruction =
    let
        modelName =
            case model.health of
                HealthOk h ->
                    h.model

                _ ->
                    "rkllm"

        targetLang =
            if model.settings.promptLanguage == "fi" then
                "Finnish"

            else if model.settings.promptLanguage == "en" then
                "English"

            else
                case activeLang model of
                    I18n.Fi ->
                        "Finnish (or match the chat language)"

                    I18n.En ->
                        "match the chat language"

        summaryText =
            buildConversationSummaryForShortcut model conv

        refineSection =
            if String.isEmpty refineInstruction then
                ""

            else
                "\n\nCURRENT DRAFT SHORTCUT:\nTitle: "
                    ++ currentTitle
                    ++ "\nPrompt: "
                    ++ currentPrompt
                    ++ "\nRequirement: "
                    ++ shortcutRequirementToString detectedReq
                    ++ "\n\nUSER REFINEMENT REQUEST:\n"
                    ++ refineInstruction
    in
    let
        detectedServiceUrl =
            extractConversationServiceUrls conv
                |> List.head
                |> Maybe.withDefault ""
    in
    Encode.object
        [ ( "model", Encode.string modelName )
        , ( "apiKey", Encode.string (effectiveApiKey model) )
        , ( "languageHint", Encode.string targetLang )
        , ( "detectedRequirement", Encode.string (shortcutRequirementToString detectedReq) )
        , ( "detectedServiceUrl", Encode.string detectedServiceUrl )
        , ( "transcript", Encode.string (summaryText ++ refineSection) )
        ]


encodeShortcut : Shortcut -> Encode.Value
encodeShortcut sc =
    Encode.object
        ([ ( "id", Encode.string sc.id )
         , ( "title", Encode.string sc.title )
         , ( "prompt", Encode.string sc.prompt )
         , ( "requirement", Encode.string (shortcutRequirementToString sc.requirement) )
         ]
            ++ (case sc.capability of
                    Just cap ->
                        [ ( "capability", Encode.string cap ) ]

                    Nothing ->
                        []
               )
        )


shortcutDecoder : Decoder Shortcut
shortcutDecoder =
    Decode.map5 Shortcut
        (Decode.field "id" Decode.string)
        (Decode.field "title" Decode.string)
        (Decode.field "prompt" Decode.string)
        (optionalField "requirement" (Decode.map shortcutRequirementFromString Decode.string) RequireNone)
        (optionalField "capability" (Decode.nullable Decode.string) Nothing)


serverShortcutDecoder : Decoder ServerShortcut
serverShortcutDecoder =
    Decode.map7 ServerShortcut
        (Decode.field "id" Decode.string)
        (Decode.field "title" Decode.string)
        (Decode.field "prompt" Decode.string)
        (optionalField "requirement" (Decode.map shortcutRequirementFromString Decode.string) RequireNone)
        (optionalField "capability" (Decode.nullable Decode.string) Nothing)
        (optionalField "tags" (Decode.list Decode.string) [])
        (optionalField "use_count" Decode.int 0)


serverBookmarkDecoder : Decoder ServerBookmark
serverBookmarkDecoder =
    Decode.map6 ServerBookmark
        (Decode.field "id" Decode.string)
        (Decode.field "url" Decode.string)
        (Decode.field "title" Decode.string)
        (optionalField "description" Decode.string "")
        (optionalField "tags" (Decode.list Decode.string) [])
        (optionalField "use_count" Decode.int 0)


bookmarkExtractResultDecoder :
    Decoder
        { ok : Bool
        , url : String
        , title : String
        , description : String
        , tags : List String
        , error : Maybe String
        }
bookmarkExtractResultDecoder =
    Decode.map6
        (\ok url title description tags error ->
            { ok = ok
            , url = url
            , title = title
            , description = description
            , tags = tags
            , error = error
            }
        )
        (optionalField "ok" Decode.bool False)
        (optionalField "url" Decode.string "")
        (optionalField "title" Decode.string "")
        (optionalField "description" Decode.string "")
        (optionalField "tags" (Decode.list Decode.string) [])
        (optionalField "error" (Decode.nullable Decode.string) Nothing)


shortcutCompressResultDecoder :
    Decoder
        { ok : Bool
        , title : String
        , prompt : String
        , requirement : Maybe ShortcutRequirement
        , bookmarkUrl : String
        , bookmarkTitle : String
        , bookmarkDescription : String
        , bookmarkTags : List String
        , error : Maybe String
        }
shortcutCompressResultDecoder =
    Decode.succeed
        (\ok title prompt req bmUrl bmTitle bmDesc bmTags error ->
            { ok = ok
            , title = title
            , prompt = prompt
            , requirement = req
            , bookmarkUrl = bmUrl
            , bookmarkTitle = bmTitle
            , bookmarkDescription = bmDesc
            , bookmarkTags = bmTags
            , error = error
            }
        )
        |> andMap (optionalField "ok" Decode.bool False)
        |> andMap (optionalField "title" Decode.string "")
        |> andMap (optionalField "prompt" Decode.string "")
        |> andMap
            (optionalField "requirement"
                (Decode.nullable (Decode.map shortcutRequirementFromString Decode.string))
                Nothing
            )
        |> andMap (optionalField "bookmarkUrl" Decode.string "")
        |> andMap (optionalField "bookmarkTitle" Decode.string "")
        |> andMap (optionalField "bookmarkDescription" Decode.string "")
        |> andMap (optionalField "bookmarkTags" (Decode.list Decode.string) [])
        |> andMap (optionalField "error" (Decode.nullable Decode.string) Nothing)
