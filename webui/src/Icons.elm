module Icons exposing
    ( alertCircle
    , arrowDown
    , arrowUp
    , bookmark
    , braces
    , camera
    , check
    , chevronDown
    , chevronLeft
    , chevronRight
    , close
    , code
    , contextRing
    , copy
    , download
    , fileText
    , gitBranch
    , globe
    , helpCircle
    , info
    , lock
    , menu
    , messageSquare
    , mic
    , moreHorizontal
    , paperclip
    , pencil
    , pin
    , plus
    , radio
    , refresh
    , rotateCcw
    , search
    , shieldAlert
    , sliders
    , sparkles
    , squarePen
    , stopSquare
    , terminal
    , trash
    , volume2
    , wrench
    )

import Html exposing (Html)
import VirtualDom


svgNS : String
svgNS =
    "http://www.w3.org/2000/svg"


svgNode : String -> List (VirtualDom.Attribute msg) -> List (Html msg) -> Html msg
svgNode =
    VirtualDom.nodeNS svgNS


attr : String -> String -> VirtualDom.Attribute msg
attr =
    VirtualDom.attribute


icon : Int -> List (Html msg) -> Html msg
icon size children =
    let
        px =
            String.fromInt size
    in
    svgNode "svg"
        [ attr "class" "icon"
        , attr "width" px
        , attr "height" px
        , attr "viewBox" "0 0 24 24"
        , attr "fill" "none"
        , attr "stroke" "currentColor"
        , attr "stroke-width" "2"
        , attr "stroke-linecap" "round"
        , attr "stroke-linejoin" "round"
        , attr "aria-hidden" "true"
        ]
        children


path : String -> Html msg
path d =
    svgNode "path" [ attr "d" d ] []


circle : String -> String -> String -> Html msg
circle cx cy r =
    svgNode "circle" [ attr "cx" cx, attr "cy" cy, attr "r" r ] []


line : String -> String -> String -> String -> Html msg
line x1 y1 x2 y2 =
    svgNode "line" [ attr "x1" x1, attr "y1" y1, attr "x2" x2, attr "y2" y2 ] []


rect : String -> String -> String -> String -> String -> Html msg
rect x y w h rx =
    svgNode "rect" [ attr "x" x, attr "y" y, attr "width" w, attr "height" h, attr "rx" rx ] []


polyline : String -> Html msg
polyline points =
    svgNode "polyline" [ attr "points" points ] []


menu : Int -> Html msg
menu size =
    icon size
        [ line "4" "6" "20" "6"
        , line "4" "12" "20" "12"
        , line "4" "18" "20" "18"
        ]


close : Int -> Html msg
close size =
    icon size
        [ line "18" "6" "6" "18"
        , line "6" "6" "18" "18"
        ]


squarePen : Int -> Html msg
squarePen size =
    icon size
        [ path "M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"
        , path "M18.375 2.625a2.121 2.121 0 1 1 3 3L12 15l-4 1 1-4Z"
        ]


paperclip : Int -> Html msg
paperclip size =
    icon size
        [ path "m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"
        ]


camera : Int -> Html msg
camera size =
    icon size
        [ path "M14.5 4h-5L7 7H4a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V9a2 2 0 0 0-2-2h-3l-2.5-3z"
        , circle "12" "13" "3"
        ]


arrowDown : Int -> Html msg
arrowDown size =
    icon size
        [ path "M12 5v14"
        , path "m19 12-7 7-7-7"
        ]


arrowUp : Int -> Html msg
arrowUp size =
    icon size
        [ path "m5 12 7-7 7 7"
        , path "M12 19V5"
        ]


bookmark : Int -> Html msg
bookmark size =
    icon size
        [ path "m19 21-7-4-7 4V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v16z"
        ]


stopSquare : Int -> Html msg
stopSquare size =
    svgNode "svg"
        [ attr "class" "icon"
        , attr "width" (String.fromInt size)
        , attr "height" (String.fromInt size)
        , attr "viewBox" "0 0 24 24"
        , attr "fill" "currentColor"
        , attr "stroke" "none"
        , attr "aria-hidden" "true"
        ]
        [ rect "6" "6" "12" "12" "2.5" ]


sparkles : Int -> Html msg
sparkles size =
    icon size
        [ path "m12 3-1.912 5.813a2 2 0 0 1-1.275 1.275L3 12l5.813 1.912a2 2 0 0 1 1.275 1.275L12 21l1.912-5.813a2 2 0 0 1 1.275-1.275L21 12l-5.813-1.912a2 2 0 0 1-1.275-1.275L12 3Z"
        ]


globe : Int -> Html msg
globe size =
    icon size
        [ circle "12" "12" "10"
        , path "M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20"
        , path "M2 12h20"
        ]


gitBranch : Int -> Html msg
gitBranch size =
    icon size
        [ path "M6 3v12"
        , circle "18" "6" "3"
        , circle "6" "18" "3"
        , path "M18 9a9 9 0 0 1-9 9"
        ]


code : Int -> Html msg
code size =
    icon size
        [ polyline "16 18 22 12 16 6"
        , polyline "8 6 2 12 8 18"
        ]


terminal : Int -> Html msg
terminal size =
    icon size
        [ polyline "4 17 10 11 4 5"
        , line "12" "19" "20" "19"
        ]


messageSquare : Int -> Html msg
messageSquare size =
    icon size
        [ path "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"
        ]


sliders : Int -> Html msg
sliders size =
    icon size
        [ line "4" "21" "4" "14"
        , line "4" "10" "4" "3"
        , line "12" "21" "12" "12"
        , line "12" "8" "12" "3"
        , line "20" "21" "20" "16"
        , line "20" "12" "20" "3"
        , line "2" "14" "6" "14"
        , line "10" "8" "14" "8"
        , line "18" "16" "22" "16"
        ]


trash : Int -> Html msg
trash size =
    icon size
        [ path "M3 6h18"
        , path "M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"
        , path "M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"
        ]


download : Int -> Html msg
download size =
    icon size
        [ path "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"
        , polyline "7 10 12 15 17 10"
        , line "12" "15" "12" "3"
        ]


braces : Int -> Html msg
braces size =
    icon size
        [ path "M8 3H7a2 2 0 0 0-2 2v5a2 2 0 0 1-2 2 2 2 0 0 1 2 2v5c0 1.1.9 2 2 2h1"
        , path "M16 21h1a2 2 0 0 0 2-2v-5c0-1.1.9-2 2-2a2 2 0 0 1-2-2V5a2 2 0 0 0-2-2h-1"
        ]


rotateCcw : Int -> Html msg
rotateCcw size =
    icon size
        [ path "M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"
        , path "M3 3v5h5"
        ]


refresh : Int -> Html msg
refresh size =
    icon size
        [ path "M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8"
        , path "M21 3v5h-5"
        ]


copy : Int -> Html msg
copy size =
    icon size
        [ rect "9" "9" "13" "13" "2"
        , path "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"
        ]


check : Int -> Html msg
check size =
    icon size
        [ polyline "20 6 9 17 4 12"
        ]


wrench : Int -> Html msg
wrench size =
    icon size
        [ path "M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"
        ]


fileText : Int -> Html msg
fileText size =
    icon size
        [ path "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"
        , path "M14 2v4a2 2 0 0 0 2 2h4"
        , line "10" "9" "8" "9"
        , line "16" "13" "8" "13"
        , line "16" "17" "8" "17"
        ]


shieldAlert : Int -> Html msg
shieldAlert size =
    icon size
        [ path "M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"
        , line "12" "8" "12" "12"
        , line "12" "16" "12.01" "16"
        ]


lock : Int -> Html msg
lock size =
    icon size
        [ rect "3" "11" "18" "11" "2"
        , path "M7 11V7a5 5 0 0 1 10 0v4"
        ]


alertCircle : Int -> Html msg
alertCircle size =
    icon size
        [ circle "12" "12" "10"
        , line "12" "8" "12" "12"
        , line "12" "16" "12.01" "16"
        ]


info : Int -> Html msg
info size =
    icon size
        [ circle "12" "12" "10"
        , path "M12 16v-4"
        , path "M12 8h.01"
        ]


helpCircle : Int -> Html msg
helpCircle size =
    icon size
        [ circle "12" "12" "10"
        , path "M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"
        , path "M12 17h.01"
        ]


chevronDown : Int -> Html msg
chevronDown size =
    icon size
        [ polyline "6 9 12 15 18 9"
        ]


chevronLeft : Int -> Html msg
chevronLeft size =
    icon size
        [ polyline "15 18 9 12 15 6"
        ]


chevronRight : Int -> Html msg
chevronRight size =
    icon size
        [ polyline "9 18 15 12 9 6"
        ]


plus : Int -> Html msg
plus size =
    icon size
        [ line "12" "5" "12" "19"
        , line "5" "12" "19" "12"
        ]


pencil : Int -> Html msg
pencil size =
    icon size
        [ path "M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"
        , path "m15 5 4 4"
        ]


pin : Int -> Html msg
pin size =
    icon size
        [ path "M12 17v5"
        , path "M9 10.76a2 2 0 0 1-1.11 1.79l-1.78.9A2 2 0 0 0 5 15.24V16a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-.76a2 2 0 0 0-1.11-1.79l-1.78-.9A2 2 0 0 1 15 10.76V7a1 1 0 0 1 1-1 2 2 0 0 0 0-4H8a2 2 0 0 0 0 4 1 1 0 0 1 1 1z"
        ]


search : Int -> Html msg
search size =
    icon size
        [ circle "11" "11" "8"
        , path "m21 21-4.3-4.3"
        ]


mic : Int -> Html msg
mic size =
    icon size
        [ path "M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"
        , path "M19 10v2a7 7 0 0 1-14 0v-2"
        , line "12" "19" "12" "22"
        ]


moreHorizontal : Int -> Html msg
moreHorizontal size =
    svgNode "svg"
        [ attr "class" "icon"
        , attr "width" (String.fromInt size)
        , attr "height" (String.fromInt size)
        , attr "viewBox" "0 0 24 24"
        , attr "fill" "currentColor"
        , attr "stroke" "none"
        , attr "aria-hidden" "true"
        ]
        [ circle "5" "12" "1.75"
        , circle "12" "12" "1.75"
        , circle "19" "12" "1.75"
        ]


volume2 : Int -> Html msg
volume2 size =
    icon size
        [ path "M11 5 6 9H2v6h4l5 4V5Z"
        , path "M15.54 8.46a5 5 0 0 1 0 7.07"
        , path "M19.07 4.93a10 10 0 0 1 0 14.14"
        ]


radio : Int -> Html msg
radio size =
    icon size
        [ path "M4.9 19.1C1 15.2 1 8.8 4.9 4.9"
        , path "M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5"
        , path "M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5"
        , path "M19.1 4.9C23 8.8 23 15.1 19.1 19"
        , circle "12" "12" "2"
        ]


contextRing : Float -> String -> Html msg
contextRing ratio levelClass =
    let
        r =
            18.0

        circumference =
            2.0 * pi * r

        clamped =
            clamp 0.0 1.0 ratio

        dashOffset =
            circumference * (1.0 - clamped)

        progressClass =
            if String.isEmpty levelClass then
                "ctx-ring-progress"

            else
                "ctx-ring-progress " ++ levelClass
    in
    svgNode "svg"
        [ attr "class" "ctx-ring"
        , attr "width" "40"
        , attr "height" "40"
        , attr "viewBox" "0 0 40 40"
        , attr "aria-hidden" "true"
        ]
        [ svgNode "circle"
            [ attr "class" "ctx-ring-track"
            , attr "cx" "20"
            , attr "cy" "20"
            , attr "r" (String.fromFloat r)
            , attr "fill" "none"
            ]
            []
        , svgNode "circle"
            [ attr "class" progressClass
            , attr "cx" "20"
            , attr "cy" "20"
            , attr "r" (String.fromFloat r)
            , attr "fill" "none"
            , attr "stroke-dasharray" (String.fromFloat circumference)
            , attr "stroke-dashoffset" (String.fromFloat dashOffset)
            , attr "stroke-linecap" "round"
            , attr "transform" "rotate(-90 20 20)"
            ]
            []
        ]
