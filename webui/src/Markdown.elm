module Markdown exposing (Block(..), isSafeMarkdownLinkUrl, parseBlocks, renderMarkdown)

import Html exposing (Html, a, blockquote, br, button, code, del, div, em, h1, h2, h3, h4, hr, li, ol, p, pre, span, strong, table, tbody, td, text, th, thead, tr, ul)
import Html.Attributes as Attr
import Html.Events as Events
import I18n
import Icons
import Msg exposing (Msg(..))


type Block
    = CodeBlock String String
    | Heading Int String
    | TableBlock (List String) (List (List String))
    | BulletList (List String)
    | OrderedList (List String)
    | BlockQuote (List String)
    | HorizontalRule
    | Paragraph (List String)


renderMarkdown : I18n.Translations -> String -> Maybe String -> String -> List (Html Msg)
renderMarkdown t prefix copiedBlockId raw =
    if String.isEmpty raw then
        []

    else
        raw
            |> parseBlocks
            |> List.indexedMap (viewBlock t prefix copiedBlockId)


parseBlocks : String -> List Block
parseBlocks raw =
    raw
        |> String.replace "\r\n" "\n"
        |> String.split "\n"
        |> parseBlockLines []


parseBlockLines : List Block -> List String -> List Block
parseBlockLines acc remaining =
    case remaining of
        [] ->
            List.reverse acc

        line :: rest ->
            let
                trimmed =
                    String.trim line
            in
            if String.isEmpty trimmed then
                parseBlockLines acc rest

            else if String.startsWith "```" trimmed then
                let
                    lang =
                        String.dropLeft 3 trimmed |> String.trim

                    ( codeLines, afterFence ) =
                        takeUntilFence [] rest
                in
                parseBlockLines (CodeBlock lang (String.join "\n" codeLines) :: acc) afterFence

            else if isHorizontalRuleLine trimmed then
                parseBlockLines (HorizontalRule :: acc) rest

            else
                case parseHeadingLine trimmed of
                    Just ( level, headingText ) ->
                        parseBlockLines (Heading level headingText :: acc) rest

                    Nothing ->
                        case parseTableStart line rest of
                            Just ( headers, bodyRows, afterTable ) ->
                                parseBlockLines (TableBlock headers bodyRows :: acc) afterTable

                            Nothing ->
                                case stripBulletPrefix line of
                                    Just firstItem ->
                                        let
                                            ( moreItems, afterBullets ) =
                                                takeMatching stripBulletPrefix [] rest
                                        in
                                        parseBlockLines (BulletList (firstItem :: moreItems) :: acc) afterBullets

                                    Nothing ->
                                        case stripOrderedPrefix line of
                                            Just firstItem ->
                                                let
                                                    ( moreItems, afterOrdered ) =
                                                        takeMatching stripOrderedPrefix [] rest
                                                in
                                                parseBlockLines (OrderedList (firstItem :: moreItems) :: acc) afterOrdered

                                            Nothing ->
                                                case stripQuotePrefix line of
                                                    Just firstQuote ->
                                                        let
                                                            ( moreQuotes, afterQuotes ) =
                                                                takeMatching stripQuotePrefix [] rest
                                                        in
                                                        parseBlockLines (BlockQuote (firstQuote :: moreQuotes) :: acc) afterQuotes

                                                    Nothing ->
                                                        let
                                                            ( morePara, afterPara ) =
                                                                takeParagraphLines [] rest
                                                        in
                                                        parseBlockLines (Paragraph (line :: morePara) :: acc) afterPara


takeUntilFence : List String -> List String -> ( List String, List String )
takeUntilFence acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            if String.startsWith "```" (String.trim l) then
                ( List.reverse acc, rest )

            else
                takeUntilFence (l :: acc) rest


takeMatching : (String -> Maybe a) -> List a -> List String -> ( List a, List String )
takeMatching matcher acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            case matcher l of
                Just v ->
                    takeMatching matcher (v :: acc) rest

                Nothing ->
                    ( List.reverse acc, lines )


takeParagraphLines : List String -> List String -> ( List String, List String )
takeParagraphLines acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            let
                trimmed =
                    String.trim l
            in
            if
                String.isEmpty trimmed
                    || String.startsWith "```" trimmed
                    || isHorizontalRuleLine trimmed
                    || (parseHeadingLine trimmed /= Nothing)
                    || (parseTableStart l rest /= Nothing)
                    || (stripBulletPrefix l /= Nothing)
                    || (stripOrderedPrefix l /= Nothing)
                    || (stripQuotePrefix l /= Nothing)
            then
                ( List.reverse acc, lines )

            else
                takeParagraphLines (l :: acc) rest


isHorizontalRuleLine : String -> Bool
isHorizontalRuleLine trimmed =
    let
        compact =
            String.replace " " "" trimmed

        len =
            String.length compact
    in
    len >= 3
        && (String.all (\c -> c == '-') compact
                || String.all (\c -> c == '*') compact
                || String.all (\c -> c == '_') compact
           )


parseHeadingLine : String -> Maybe ( Int, String )
parseHeadingLine trimmed =
    let
        countHashes s n =
            if String.startsWith "#" s && n < 6 then
                countHashes (String.dropLeft 1 s) (n + 1)

            else
                ( n, s )

        ( level, afterHashes ) =
            countHashes trimmed 0
    in
    if level >= 1 && String.startsWith " " afterHashes then
        let
            titleText =
                String.trim afterHashes
        in
        if String.isEmpty titleText then
            Nothing

        else
            Just ( level, titleText )

    else
        Nothing


stripBulletPrefix : String -> Maybe String
stripBulletPrefix line =
    let
        t =
            String.trimLeft line
    in
    if String.startsWith "- " t || String.startsWith "* " t || String.startsWith "+ " t then
        Just (String.dropLeft 2 t)

    else
        Nothing


stripOrderedPrefix : String -> Maybe String
stripOrderedPrefix line =
    let
        t =
            String.trimLeft line

        digits =
            takeDigits t

        dLen =
            String.length digits
    in
    if dLen >= 1 && dLen <= 4 then
        let
            afterDigits =
                String.dropLeft dLen t
        in
        if String.startsWith ". " afterDigits || String.startsWith ") " afterDigits then
            Just (String.dropLeft 2 afterDigits)

        else
            Nothing

    else
        Nothing


takeDigits : String -> String
takeDigits s =
    s
        |> String.toList
        |> takeWhileList Char.isDigit
        |> String.fromList


takeWhileList : (a -> Bool) -> List a -> List a
takeWhileList pred xs =
    case xs of
        [] ->
            []

        x :: rest ->
            if pred x then
                x :: takeWhileList pred rest

            else
                []


stripQuotePrefix : String -> Maybe String
stripQuotePrefix line =
    let
        t =
            String.trimLeft line
    in
    if String.startsWith "> " t then
        Just (String.dropLeft 2 t)

    else if t == ">" then
        Just ""

    else
        Nothing


splitTableRow : String -> List String
splitTableRow line =
    let
        trimmed =
            String.trim line

        withoutLead =
            if String.startsWith "|" trimmed then
                String.dropLeft 1 trimmed

            else
                trimmed

        withoutTrail =
            if String.endsWith "|" withoutLead then
                String.dropRight 1 withoutLead

            else
                withoutLead
    in
    withoutTrail
        |> String.split "|"
        |> List.map String.trim


isTableSeparatorCell : String -> Bool
isTableSeparatorCell cell =
    let
        c =
            String.trim cell

        stripped =
            c
                |> (\s ->
                        if String.startsWith ":" s then
                            String.dropLeft 1 s

                        else
                            s
                   )
                |> (\s ->
                        if String.endsWith ":" s then
                            String.dropRight 1 s

                        else
                            s
                   )
    in
    String.length stripped >= 2 && String.all (\ch -> ch == '-') stripped


isTableSeparatorLine : String -> Bool
isTableSeparatorLine line =
    if not (String.contains "|" line) then
        False

    else
        let
            cells =
                splitTableRow line
        in
        not (List.isEmpty cells) && List.all isTableSeparatorCell cells


parseTableStart : String -> List String -> Maybe ( List String, List (List String), List String )
parseTableStart headerLine rest =
    if not (String.contains "|" headerLine) then
        Nothing

    else
        case rest of
            sepLine :: afterSep ->
                if isTableSeparatorLine sepLine then
                    let
                        headers =
                            splitTableRow headerLine

                        colCount =
                            List.length headers

                        ( bodyRows, remaining ) =
                            takeTableRows colCount [] afterSep
                    in
                    if colCount >= 1 then
                        Just ( headers, bodyRows, remaining )

                    else
                        Nothing

                else
                    Nothing

            [] ->
                Nothing


takeTableRows : Int -> List (List String) -> List String -> ( List (List String), List String )
takeTableRows colCount acc lines =
    case lines of
        [] ->
            ( List.reverse acc, [] )

        l :: rest ->
            let
                trimmed =
                    String.trim l
            in
            if String.isEmpty trimmed || not (String.contains "|" trimmed) || String.startsWith "```" trimmed then
                ( List.reverse acc, lines )

            else
                let
                    cells =
                        splitTableRow trimmed

                    padded =
                        if List.length cells >= colCount then
                            List.take colCount cells

                        else
                            cells ++ List.repeat (colCount - List.length cells) ""
                in
                takeTableRows colCount (padded :: acc) rest


viewBlock : I18n.Translations -> String -> Maybe String -> Int -> Block -> Html Msg
viewBlock t prefix copiedBlockId idx block =
    case block of
        CodeBlock lang content ->
            let
                blockId =
                    prefix ++ "-c" ++ String.fromInt idx

                labelText =
                    if String.isEmpty lang then
                        t.codeBlockFallback

                    else
                        lang

                isCopied =
                    copiedBlockId == Just blockId

                dlExt =
                    case String.toLower (String.trim lang) of
                        "python" ->
                            ".py"

                        "py" ->
                            ".py"

                        "javascript" ->
                            ".js"

                        "js" ->
                            ".js"

                        "typescript" ->
                            ".ts"

                        "ts" ->
                            ".ts"

                        "json" ->
                            ".json"

                        "csv" ->
                            ".csv"

                        "html" ->
                            ".html"

                        "css" ->
                            ".css"

                        "bash" ->
                            ".sh"

                        "sh" ->
                            ".sh"

                        "sql" ->
                            ".sql"

                        "markdown" ->
                            ".md"

                        "md" ->
                            ".md"

                        "yaml" ->
                            ".yaml"

                        "yml" ->
                            ".yml"

                        "toml" ->
                            ".toml"

                        "xml" ->
                            ".xml"

                        _ ->
                            ".txt"

                dlName =
                    "snippet-" ++ String.fromInt (idx + 1) ++ dlExt
            in
            div [ Attr.class "code-block" ]
                [ div [ Attr.class "code-header" ]
                    [ span [] [ text labelText ]
                    , div [ Attr.class "code-header-actions" ]
                        [ button
                            [ Attr.type_ "button"
                            , Attr.class "code-copy"
                            , Attr.title t.downloadCode
                            , Attr.attribute "aria-label" t.downloadCode
                            , Events.onClick (DownloadRawOutput dlName "text/plain;charset=utf-8" content)
                            ]
                            [ Icons.download 13 ]
                        , button
                            [ Attr.type_ "button"
                            , Attr.classList [ ( "code-copy", True ), ( "copied", isCopied ) ]
                            , Attr.title
                                (if isCopied then
                                    t.copied

                                 else
                                    t.copyCode
                                )
                            , Attr.attribute "aria-label"
                                (if isCopied then
                                    t.copied

                                 else
                                    t.copyCode
                                )
                            , Events.onClick (CopyCode blockId content)
                            ]
                            [ if isCopied then
                                Icons.check 13

                              else
                                Icons.copy 13
                            ]
                        ]
                    ]
                , pre [] [ code [] [ text content ] ]
                ]

        Heading level headingText ->
            case level of
                1 ->
                    h2 [ Attr.class "md-h1" ] (renderInline headingText)

                2 ->
                    h2 [ Attr.class "md-h2" ] (renderInline headingText)

                3 ->
                    h3 [ Attr.class "md-h3" ] (renderInline headingText)

                _ ->
                    h4 [ Attr.class "md-h4" ] (renderInline headingText)

        TableBlock headers rows ->
            div [ Attr.class "md-table-wrap" ]
                [ table [ Attr.class "md-table" ]
                    [ thead []
                        [ tr [] (List.map (\h -> th [] (renderInline h)) headers) ]
                    , tbody []
                        (List.map
                            (\r -> tr [] (List.map (\cell -> td [] (renderInline cell)) r))
                            rows
                        )
                    ]
                ]

        BulletList items ->
            ul [ Attr.class "md-ul" ]
                (List.map (\item -> li [] (renderInline item)) items)

        OrderedList items ->
            ol [ Attr.class "md-ol" ]
                (List.map (\item -> li [] (renderInline item)) items)

        BlockQuote lines ->
            blockquote [ Attr.class "md-quote" ]
                (renderMultilineInline lines)

        HorizontalRule ->
            hr [ Attr.class "md-hr" ] []

        Paragraph lines ->
            p [ Attr.class "md-p" ] (renderMultilineInline lines)


renderMultilineInline : List String -> List (Html Msg)
renderMultilineInline lines =
    lines
        |> List.map renderInline
        |> List.intersperse [ br [] [] ]
        |> List.concat


renderInline : String -> List (Html Msg)
renderInline str =
    str
        |> String.split "`"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ code [ Attr.class "inline-code" ] [ text segment ] ]

                else
                    renderLinks segment
            )
        |> List.concat


isSafeMarkdownLinkUrl : String -> Bool
isSafeMarkdownLinkUrl url =
    let
        trimmed =
            String.trim url

        lower =
            String.toLower trimmed

        hasControlOrSpace =
            String.any (\c -> Char.toCode c <= 32 || Char.toCode c == 127) trimmed
    in
    not hasControlOrSpace
        && (String.startsWith "https://" lower
                || String.startsWith "http://" lower
                || String.startsWith "mailto:" lower
           )


renderLinks : String -> List (Html Msg)
renderLinks str =
    case String.indexes "[" str of
        [] ->
            renderBold str

        openIdx :: _ ->
            let
                before =
                    String.left openIdx str

                afterOpen =
                    String.dropLeft (openIdx + 1) str
            in
            case String.indexes "](" afterOpen of
                [] ->
                    renderBold str

                midIdx :: _ ->
                    let
                        labelStr =
                            String.left midIdx afterOpen

                        afterMid =
                            String.dropLeft (midIdx + 2) afterOpen
                    in
                    case String.indexes ")" afterMid of
                        [] ->
                            renderBold str

                        closeIdx :: _ ->
                            let
                                urlStr =
                                    String.left closeIdx afterMid |> String.trim

                                restStr =
                                    String.dropLeft (closeIdx + 1) afterMid
                            in
                            if not (String.isEmpty labelStr) && isSafeMarkdownLinkUrl urlStr then
                                renderBold before
                                    ++ [ a
                                            [ Attr.class "md-link"
                                            , Attr.href urlStr
                                            , Attr.target "_blank"
                                            , Attr.rel "noopener noreferrer"
                                            ]
                                            (renderBold labelStr)
                                       ]
                                    ++ renderLinks restStr

                            else
                                renderBold (String.left (openIdx + 1) str) ++ renderLinks afterOpen


renderBold : String -> List (Html Msg)
renderBold str =
    str
        |> String.split "**"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ strong [] (renderStrike segment) ]

                else
                    renderStrike segment
            )
        |> List.concat


renderStrike : String -> List (Html Msg)
renderStrike str =
    str
        |> String.split "~~"
        |> List.indexedMap
            (\idx segment ->
                if modBy 2 idx == 1 then
                    [ del [] (renderItalic segment) ]

                else
                    renderItalic segment
            )
        |> List.concat


renderItalic : String -> List (Html Msg)
renderItalic str =
    let
        parts =
            String.split "*" str

        total =
            List.length parts
    in
    if total < 3 then
        [ text str ]

    else
        parts
            |> List.indexedMap
                (\idx segment ->
                    if modBy 2 idx == 1 && idx < total - 1 && not (String.isEmpty (String.trim segment)) && not (String.startsWith " " segment) && not (String.endsWith " " segment) then
                        em [] [ text segment ]

                    else if modBy 2 idx == 1 then
                        text ("*" ++ segment ++ (if idx < total - 1 then "*" else ""))

                    else
                        text segment
                )
