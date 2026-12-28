module I18n exposing
    ( DefaultShortcutSpec
    , Lang(..)
    , Translations
    , formatBytes
    , formatDurationShort
    , formatOneDecimal
    , formatTokensCompact
    , langCode
    , resolveLang
    , translations
    )

import I18n.En as En
import I18n.Fi as Fi
import I18n.Types


type alias DefaultShortcutSpec =
    I18n.Types.DefaultShortcutSpec


type alias Translations =
    I18n.Types.Translations


type Lang
    = En
    | Fi


langCode : Lang -> String
langCode lang =
    case lang of
        En ->
            "en"

        Fi ->
            "fi"


resolveLang : List String -> String -> Lang
resolveLang browserLanguages pref =
    case String.toLower (String.trim pref) of
        "fi" ->
            Fi

        "en" ->
            En

        _ ->
            resolveFromBrowser browserLanguages


resolveFromBrowser : List String -> Lang
resolveFromBrowser langs =
    case langs of
        [] ->
            En

        tag :: rest ->
            let
                lower =
                    String.toLower (String.trim tag)
            in
            if lower == "fi" || String.startsWith "fi-" lower || String.startsWith "fi_" lower then
                Fi

            else if lower == "en" || String.startsWith "en-" lower || String.startsWith "en_" lower then
                En

            else
                resolveFromBrowser rest


translations : Lang -> Translations
translations lang =
    case lang of
        En ->
            En.translations

        Fi ->
            Fi.translations


decimalSep : Lang -> String
decimalSep lang =
    case lang of
        En ->
            "."

        Fi ->
            ","


formatOneDecimal : Lang -> Float -> String
formatOneDecimal lang value =
    let
        tenths =
            round (value * 10)

        sign =
            if tenths < 0 then
                "-"

            else
                ""

        absTenths =
            abs tenths

        whole =
            absTenths // 10

        frac =
            modBy 10 absTenths
    in
    sign ++ String.fromInt whole ++ decimalSep lang ++ String.fromInt frac


formatTwoDecimals : Lang -> Float -> String
formatTwoDecimals lang value =
    let
        hundredths =
            round (value * 100)

        sign =
            if hundredths < 0 then
                "-"

            else
                ""

        absH =
            abs hundredths

        whole =
            absH // 100

        frac =
            modBy 100 absH

        fracStr =
            if frac < 10 then
                "0" ++ String.fromInt frac

            else
                String.fromInt frac
    in
    sign ++ String.fromInt whole ++ decimalSep lang ++ fracStr


formatBytes : Lang -> Int -> String
formatBytes lang n =
    let
        units =
            case lang of
                En ->
                    { b = " B", kb = " KB", mb = " MB", gb = " GB" }

                Fi ->
                    { b = " t", kb = " kt", mb = " Mt", gb = " Gt" }
    in
    if n < 1024 then
        String.fromInt n ++ units.b

    else if n < 1024 * 1024 then
        String.fromInt (max 1 (n // 1024)) ++ units.kb

    else if n < 1024 * 1024 * 1024 then
        formatOneDecimal lang (toFloat n / (1024 * 1024)) ++ units.mb

    else
        formatTwoDecimals lang (toFloat n / (1024 * 1024 * 1024)) ++ units.gb


formatTokensCompact : Lang -> Int -> String
formatTokensCompact lang n =
    if n >= 1000 then
        let
            tenths =
                n // 100

            whole =
                tenths // 10

            rem =
                modBy 10 tenths
        in
        if rem == 0 then
            String.fromInt whole ++ "k"

        else
            String.fromInt whole ++ decimalSep lang ++ String.fromInt rem ++ "k"

    else
        String.fromInt n


formatDurationShort : Lang -> Float -> String
formatDurationShort lang ms =
    let
        totalSecs =
            max 0 (round (ms / 1000.0))
    in
    case lang of
        En ->
            if totalSecs < 60 then
                String.fromInt totalSecs ++ "s"

            else
                String.fromInt (totalSecs // 60) ++ "m" ++ String.fromInt (modBy 60 totalSecs) ++ "s"

        Fi ->
            if totalSecs < 60 then
                String.fromInt totalSecs ++ " s"

            else
                String.fromInt (totalSecs // 60) ++ " min " ++ String.fromInt (modBy 60 totalSecs) ++ " s"
