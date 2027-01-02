module Tools exposing (..)

import Json.Decode as Decode exposing (Decoder)
import Json.Encode as Encode
import Ports exposing (executeTool)
import State exposing (enabledSearchServiceIds, optionalField)
import Types exposing (..)


toolCallSignature : ToolCall -> String
toolCallSignature tc =
    let
        normName =
            String.toLower (String.trim tc.name)
    in
    if normName == "web_fetch" then
        "web_fetch:" ++ String.trim (extractUrlArg tc.arguments)

    else if normName == "web_browse" then
        let
            u =
                String.trim (extractUrlArg tc.arguments)

            acts =
                String.join "|" (extractActionsSummary tc.arguments)
        in
        "web_browse:" ++ u ++ "::" ++ acts

    else if normName == "web_search" then
        let
            q =
                String.toLower (String.trim (extractQueryArg tc.arguments))

            tr =
                String.toLower (String.trim (extractStringFieldArg "time_range" tc.arguments))

            tp =
                String.toLower (String.trim (extractStringFieldArg "topic" tc.arguments))
        in
        if String.isEmpty tr && String.isEmpty tp then
            "web_search:" ++ q

        else
            "web_search:" ++ q ++ ":" ++ tr ++ ":" ++ tp

    else
        normName ++ ":" ++ String.trim tc.arguments


hasDuplicateToolCallInTurn : ToolCall -> Conversation -> Bool
hasDuplicateToolCallInTurn target conv =
    let
        targetSig =
            toolCallSignature target

        collectPriorCalls msgs acc =
            case msgs of
                [] ->
                    acc

                m :: rest ->
                    if m.role == UserRole then
                        acc

                    else if m.role == AssistantRole then
                        let
                            earlierCalls =
                                List.filter (\tc -> tc.id /= target.id) m.toolCalls
                        in
                        collectPriorCalls rest (earlierCalls ++ acc)

                    else
                        collectPriorCalls rest acc

        priorCalls =
            collectPriorCalls (List.reverse conv.messages) []
    in
    List.any (\tc -> toolCallSignature tc == targetSig) priorCalls


maxToolOutputChars : Model -> Int
maxToolOutputChars model =
    case model.health of
        HealthOk h ->
            if h.maxContextLen > 0 && h.maxContextLen <= 4096 then
                3500

            else if h.maxContextLen > 0 && h.maxContextLen <= 8192 then
                6000

            else
                8000

        _ ->
            8000


dispatchToolCall : Model -> ToolCall -> Cmd msg
dispatchToolCall model call =
    executeTool
        (Encode.object
            [ ( "callId", Encode.string call.id )
            , ( "name", Encode.string call.name )
            , ( "arguments", Encode.string call.arguments )
            , ( "apiKey", Encode.string model.settings.apiKey )
            , ( "maxOutputChars", Encode.int (maxToolOutputChars model) )
            , ( "availableTools", Encode.list Encode.string (buildEnabledToolNames model) )
            , ( "promptLanguage", Encode.string model.settings.promptLanguage )
            , ( "privateMode", Encode.string model.settings.privateMode )
            , ( "webSearchServices"
              , enabledSearchServiceIds model
                    |> Maybe.map (Encode.list Encode.string)
                    |> Maybe.withDefault Encode.null
              )
            , ( "files"
              , Encode.object
                    (List.map (\f -> ( f.name, Encode.string f.content )) model.attachedFiles)
              )
            ]
        )


buildEnabledToolNames : Model -> List String
buildEnabledToolNames model =
    let
        srv =
            case model.health of
                HealthOk h ->
                    { fetch = h.webFetch && not h.offline
                    , browser = h.webFetchBrowser && not h.offline
                    , search = h.webSearch && not h.offline
                    , py = h.pyodide
                    , serverPy = h.serverPyodide
                    , voikko = h.voikko
                    }

                _ ->
                    { fetch = True
                    , browser = False
                    , search = True
                    , py = True
                    , serverPy = False
                    , voikko = False
                    }
    in
    (if model.settings.enableWebFetch && srv.search && model.settings.privateMode == "off" then
        [ "web_search" ]

     else
        []
    )
        ++ (if model.settings.enableWebFetch && srv.fetch && model.settings.privateMode /= "no_web" then
                [ "web_fetch" ]

            else
                []
           )
        ++ (if model.settings.enableWebFetch && srv.fetch && srv.browser && model.settings.privateMode /= "no_web" then
                [ "web_browse" ]

            else
                []
           )
        ++ (if model.settings.enablePySandbox && srv.py then
                [ "run_python", "create_pdf" ]

            else
                []
           )
        ++ (if model.settings.enablePySandbox && srv.serverPy then
                [ "render_pdf" ]

            else
                []
           )
        ++ (if srv.voikko then
                [ "check_finnish" ]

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


extractQueryArg : String -> String
extractQueryArg rawArgs =
    Decode.decodeString (Decode.field "query" Decode.string) rawArgs
        |> Result.withDefault rawArgs


extractStringFieldArg : String -> String -> String
extractStringFieldArg fieldName rawArgs =
    Decode.decodeString (Decode.field fieldName Decode.string) rawArgs
        |> Result.withDefault ""


extractActionsSummary : String -> List String
extractActionsSummary rawArgs =
    let
        scalarStringDecoder : Decoder String
        scalarStringDecoder =
            Decode.oneOf
                [ Decode.string
                , Decode.int |> Decode.map String.fromInt
                , Decode.float |> Decode.map String.fromFloat
                , Decode.bool
                    |> Decode.map
                        (\b ->
                            if b then
                                "true"

                            else
                                "false"
                        )
                ]

        actionLineDecoder : Decoder String
        actionLineDecoder =
            Decode.map5
                (\atype target val key ms ->
                    let
                        t =
                            String.toLower (String.trim atype)

                        effectiveKey =
                            if String.isEmpty (String.trim key) then
                                val

                            else
                                key
                    in
                    case t of
                        "fill" ->
                            "fill \"" ++ target ++ "\" = \"" ++ val ++ "\""

                        "select" ->
                            "select \"" ++ target ++ "\" = \"" ++ val ++ "\""

                        "click" ->
                            "click \"" ++ target ++ "\""

                        "press" ->
                            if String.isEmpty target then
                                "press " ++ effectiveKey

                            else
                                "press " ++ effectiveKey ++ " on \"" ++ target ++ "\""

                        "wait" ->
                            "wait " ++ String.fromInt ms ++ "ms"

                        _ ->
                            t
                )
                (optionalField "type" Decode.string "")
                (optionalField "target" Decode.string "")
                (optionalField "value" scalarStringDecoder "")
                (optionalField "key" scalarStringDecoder "")
                (optionalField "ms" Decode.int 1000)
    in
    Decode.decodeString (Decode.field "actions" (Decode.list actionLineDecoder)) rawArgs
        |> Result.withDefault []


isSafePngDataUrl : String -> Bool
isSafePngDataUrl url =
    String.startsWith "data:image/png;base64," url


isSafeDataImageUrl : String -> Bool
isSafeDataImageUrl url =
    String.startsWith "data:image/png;base64," url
        || String.startsWith "data:image/jpeg;base64," url
        || String.startsWith "data:image/webp;base64," url


safeDataFileMimePrefixes : List String
safeDataFileMimePrefixes =
    [ "data:image/png;base64,"
    , "data:image/jpeg;base64,"
    , "data:image/webp;base64,"
    , "data:image/gif;base64,"
    , "data:text/csv;base64,"
    , "data:text/tab-separated-values;base64,"
    , "data:text/plain;base64,"
    , "data:application/json;base64,"
    , "data:application/pdf;base64,"
    , "data:application/vnd.openxmlformats-officedocument."
    , "data:application/vnd.oasis.opendocument."
    , "data:application/zip;base64,"
    , "data:application/octet-stream;base64,"
    ]


safeDownloadExtensions : List String
safeDownloadExtensions =
    [ ".png", ".jpg", ".jpeg", ".webp", ".gif", ".csv", ".tsv", ".txt", ".json", ".pdf", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".zip" ]


sanitizeDownloadFilename : String -> String
sanitizeDownloadFilename rawName =
    let
        isBidiOrControl c =
            let
                code =
                    Char.toCode c
            in
            code < 32
                || code == 127
                || (code >= 0x202A && code <= 0x202E)
                || (code >= 0x2066 && code <= 0x2069)
                || code == 0x200E
                || code == 0x200F

        cleaned =
            rawName
                |> String.trim
                |> String.filter (\c -> not (isBidiOrControl c) && c /= '/' && c /= '\\')

        lower =
            String.toLower cleaned
    in
    if List.any (\ext -> String.endsWith ext lower) safeDownloadExtensions then
        cleaned

    else
        ""


isSafeDataFileUrl : String -> Bool
isSafeDataFileUrl url =
    let
        lower =
            String.toLower (String.trim url)
    in
    String.contains ";base64," lower
        && List.any (\prefix -> String.startsWith prefix lower) safeDataFileMimePrefixes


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


buildEnabledTools : Model -> List Encode.Value
buildEnabledTools model =
    let
        srv =
            case model.health of
                HealthOk h ->
                    { fetch = h.webFetch && not h.offline
                    , browser = h.webFetchBrowser && not h.offline
                    , search = h.webSearch && not h.offline
                    , py = h.pyodide
                    , serverPy = h.serverPyodide
                    , voikko = h.voikko
                    }

                _ ->
                    { fetch = True
                    , browser = False
                    , search = True
                    , py = True
                    , serverPy = False
                    , voikko = False
                    }

        webSearchTool =
            if model.settings.enableWebFetch && srv.search && model.settings.privateMode == "off" then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_search" )
                            , ( "description", Encode.string "Search shared server service bookmarks first and then the public web, returning ranked titles, URLs, and snippets. Results marked [Bookmark] are saved preferred service URLs on this server—prefer them when interacting with that service. Use concise queries in the site/region's native language (and site:<domain> when targeting a specific domain). Search snippets are incomplete previews: for opening hours, menus, schedules, holiday exceptions, or prices, fetch the official primary URL with web_fetch and cite source URLs. Skip search and call web_fetch or web_browse directly if the user already named a specific domain or URL." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "query"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Concise search query." )
                                                    ]
                                              )
                                            , ( "max_results"
                                              , Encode.object
                                                    [ ( "type", Encode.string "integer" )
                                                    , ( "description", Encode.string "Number of results to return (1-10, default 5)." )
                                                    ]
                                              )
                                            , ( "time_range"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "enum", Encode.list Encode.string [ "day", "week", "month", "year" ] )
                                                    , ( "description", Encode.string "Optional recency filter (day, week, month, year)." )
                                                    ]
                                              )
                                            , ( "topic"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "enum", Encode.list Encode.string [ "general", "news" ] )
                                                    , ( "description", Encode.string "Optional search vertical (general or news)." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "query" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        privateSuffix =
            if model.settings.privateMode == "bookmarks" then
                " Private mode is active: only bookmarked addresses listed in the system prompt may be accessed."

            else
                ""

        webFetchDesc =
            (if srv.browser then
                "Fetch a public HTTP/HTTPS web page and return readable Markdown with preserved inline links [text](url) and [Navigation links] (automatically renders JS/SPA pages when needed). Use optional 'query' keywords to focus extraction on relevant sections of long pages. Always copy URLs verbatim from web_search results or page links. For interactive pages requiring clicking, typing, or form/timetable lookup, use web_browse instead."

             else
                "Fetch a public HTTP/HTTPS web page and return extracted readable text/Markdown with preserved links. Use optional 'query' keywords to focus extraction on relevant sections of long pages. Always copy URLs verbatim from web_search results or page links."
            )
                ++ privateSuffix

        webFetchTool =
            if model.settings.enableWebFetch && srv.fetch && model.settings.privateMode /= "no_web" then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_fetch" )
                            , ( "description", Encode.string webFetchDesc )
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
                                            , ( "query"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional topic keywords from the user's question (not generic words like 'article text') to focus extraction on long pages." )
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

        webBrowseTool =
            if model.settings.enableWebFetch && srv.fetch && srv.browser && model.settings.privateMode /= "no_web" then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "web_browse" )
                            , ( "description", Encode.string ("Open a public HTTP/HTTPS web page in headless Chromium, optionally run UI actions, and return readable Markdown plus [Interactive elements]. Each call starts a fresh page from url (stateless)—always include prior fill/click steps in the same actions array when clicking dropdown results. For autocomplete/dropdown search inputs (such as station or timetable lookups), run fill alone first to inspect dropdown options in [Interactive elements], then chain fill + click on the exact option text. Match target to the label/placeholder shown in [Interactive elements]." ++ privateSuffix) )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "url"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Public http:// or https:// URL to open in headless Chromium." )
                                                    ]
                                              )
                                            , ( "actions"
                                              , Encode.object
                                                    [ ( "type", Encode.string "array" )
                                                    , ( "description", Encode.string "Optional ordered UI steps (max 6) executed in headless Chromium after loading url: fill {type:'fill', target, value}, click {type:'click', target}, press {type:'press', key, target?}, select {type:'select', target, value}, wait {type:'wait', ms}. Match target to the label, placeholder, or link text shown in [Interactive elements]." )
                                                    , ( "items"
                                                      , Encode.object
                                                            [ ( "type", Encode.string "object" )
                                                            , ( "properties"
                                                              , Encode.object
                                                                    [ ( "type"
                                                                      , Encode.object
                                                                            [ ( "type", Encode.string "string" )
                                                                            , ( "enum", Encode.list Encode.string [ "fill", "click", "press", "select", "wait" ] )
                                                                            ]
                                                                      )
                                                                    , ( "target", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                                    , ( "value", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                                    , ( "key", Encode.object [ ( "type", Encode.string "string" ) ] )
                                                                    , ( "ms", Encode.object [ ( "type", Encode.string "integer" ) ] )
                                                                    ]
                                                              )
                                                            , ( "required", Encode.list Encode.string [ "type" ] )
                                                            ]
                                                      )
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
                            "Run Python inside an isolated Pyodide WebAssembly sandbox (no network, cache-only offline mode). Only Python standard library modules are currently cached (no third-party wheels). Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). Attached files are available in FILES[filename] and /files/<filename>."

                        else
                            "Run Python inside an isolated Pyodide WebAssembly sandbox (no network, cache-only offline mode). Available pre-cached packages: " ++ String.join ", " pkgs ++ ". Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). Attached files are available in FILES[filename] and /files/<filename>."

                    else if List.isEmpty pkgs then
                        "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile. Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

                    else
                        "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile; already cached for instant startup: " ++ String.join ", " pkgs ++ " (all other listed packages install automatically on demand). Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

                Nothing ->
                    "Run Python inside an isolated Pyodide WebAssembly sandbox (no network). Supports numpy, pandas, matplotlib (figures render inline), pillow, openpyxl, xlsxwriter, python-docx, python-pptx, pypdf, fpdf2, tabulate, markdown, csv, zipfile. Built-in helper markdown_to_pdf(text, filename='document.pdf', title='') creates downloadable PDFs in /output/ (works offline without extra packages; for converting text/Markdown/tables to PDF prefer the create_pdf tool). For .xlsx spreadsheets prefer openpyxl. Attached files are available in FILES[filename] and /files/<filename>. Files saved to the working directory (or /output/) are automatically offered to the user for download. After creating or modifying a file, read it back and print a short verification summary (e.g. sheet names, row/column count, or sample cells) before finishing."

        pyTool =
            if model.settings.enablePySandbox && srv.py then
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
                , Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "create_pdf" )
                            , ( "description", Encode.string "Convert Markdown, plain text, articles, summaries, or tables into a downloadable PDF file. Prefer this tool whenever the user asks to create, export, save, or print content as a PDF (fast, reliable, handles Unicode/Finnish text, headings, lists, tables, and code blocks automatically). For custom matplotlib charts embedded in a PDF, use run_python." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "content"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Markdown or plain text content to render into the PDF document." )
                                                    ]
                                              )
                                            , ( "filename"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional output filename ending in .pdf (default 'document.pdf')." )
                                                    ]
                                              )
                                            , ( "title"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional document title heading." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "content" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []

        renderPdfTools =
            if model.settings.enablePySandbox && srv.serverPy then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "render_pdf" )
                            , ( "description", Encode.string "Render self-contained HTML or Markdown content into a downloadable high-fidelity PDF via headless Chromium on the server. Ideal for formatted reports, tables, CSS-styled layouts, and printable documents." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "content"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "HTML or Markdown content to render into a PDF." )
                                                    ]
                                              )
                                            , ( "title"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional PDF document title." )
                                                    ]
                                              )
                                            , ( "filename"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Optional output filename ending in .pdf (default 'document.pdf')." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "content" ] )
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

        voikkoTools =
            if srv.voikko then
                [ Encode.object
                    [ ( "type", Encode.string "function" )
                    , ( "function"
                      , Encode.object
                            [ ( "name", Encode.string "check_finnish" )
                            , ( "description", Encode.string "Validate Finnish spelling and grammar using local libvoikko. Returns misspelled words with suggestions, grammar errors, and finnish_word_ratio." )
                            , ( "parameters"
                              , Encode.object
                                    [ ( "type", Encode.string "object" )
                                    , ( "properties"
                                      , Encode.object
                                            [ ( "text"
                                              , Encode.object
                                                    [ ( "type", Encode.string "string" )
                                                    , ( "description", Encode.string "Finnish text to validate." )
                                                    ]
                                              )
                                            , ( "check_grammar"
                                              , Encode.object
                                                    [ ( "type", Encode.string "boolean" )
                                                    , ( "description", Encode.string "Whether to run Finnish grammar checks in addition to spellchecking (default true)." )
                                                    ]
                                              )
                                            ]
                                      )
                                    , ( "required", Encode.list Encode.string [ "text" ] )
                                    ]
                              )
                            ]
                      )
                    ]
                ]

            else
                []
    in
    docTools ++ webSearchTool ++ webFetchTool ++ webBrowseTool ++ pyTool ++ renderPdfTools ++ voikkoTools


imageExtFromDataUrl : String -> String
imageExtFromDataUrl url =
    let
        lower =
            String.toLower url
    in
    if String.startsWith "data:image/png" lower then
        ".png"

    else if String.startsWith "data:image/webp" lower then
        ".webp"

    else
        ".jpg"
