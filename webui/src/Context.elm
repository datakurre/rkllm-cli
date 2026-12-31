module Context exposing (..)

import Codec exposing (attachedFilesSummary, encodeOpenAiToolCall)
import Dict exposing (Dict)
import Json.Encode as Encode
import State exposing (activeTranslations, effectiveApiKey, isBusy, serverCaps)
import Tools exposing (buildEnabledTools)
import Types exposing (..)


estimateMessageTokens : ChatMessage -> Int
estimateMessageTokens m =
    let
        tcChars =
            List.foldl (\tc acc -> acc + String.length tc.name + String.length tc.arguments + 16) 0 m.toolCalls

        textChars =
            String.length m.content + String.length m.reasoning + tcChars

        imgTokens =
            List.length m.images * 256
    in
    8 + (textChars // 4) + imgTokens


groupTurns : List ChatMessage -> List (List ChatMessage)
groupTurns messages =
    let
        step m acc =
            case ( m.role, acc ) of
                ( UserRole, _ ) ->
                    [ m ] :: acc

                ( _, [] ) ->
                    [ [ m ] ]

                ( _, cur :: rest ) ->
                    (m :: cur) :: rest
    in
    List.foldl step [] messages
        |> List.map List.reverse
        |> List.reverse


estimatePromptOverhead : Model -> Int
estimatePromptOverhead model =
    let
        sysBase =
            String.trim model.settings.systemPrompt

        dateNote =
            if String.isEmpty (String.trim model.currentDateLabel) then
                ""

            else
                "\n\nCurrent date: " ++ String.trim model.currentDateLabel ++ "."

        filesNote =
            attachedFilesSummary
                model.settings.enablePySandbox
                model.attachedFiles

        fullSys =
            String.trim (sysBase ++ dateNote ++ filesNote)

        sysToks =
            if String.isEmpty fullSys then
                0

            else
                8 + (String.length fullSys // 4)

        toolToks =
            List.length (buildEnabledTools model) * 120
    in
    32 + sysToks + toolToks


estimateDraftTokens : Model -> Int
estimateDraftTokens model =
    if isBusy model then
        0

    else
        let
            draftChars =
                String.length (String.trim model.draft)

            photoCount =
                List.length model.pendingPhotos
        in
        if draftChars == 0 && photoCount == 0 then
            0

        else
            8 + (draftChars // 4) + (photoCount * 256)


estimateConversationTokens : Model -> Conversation -> Int
estimateConversationTokens model conv =
    let
        findLastWithStats msgs =
            case msgs of
                [] ->
                    Nothing

                m :: rest ->
                    case findLastWithStats rest of
                        Just found ->
                            Just found

                        Nothing ->
                            case m.stats of
                                Just st ->
                                    if st.promptTokens + st.completionTokens > 0 then
                                        Just ( st.promptTokens + st.completionTokens, rest )

                                    else
                                        Nothing

                                Nothing ->
                                    Nothing

        draftToks =
            estimateDraftTokens model
    in
    case findLastWithStats conv.messages of
        Just ( baseTokens, afterMsgs ) ->
            baseTokens + List.sum (List.map estimateMessageTokens afterMsgs) + draftToks

        Nothing ->
            estimatePromptOverhead model + List.sum (List.map estimateMessageTokens conv.messages) + draftToks


compactTextHeadTail : Int -> Int -> String -> String
compactTextHeadTail headChars tailChars text =
    let
        totalLen =
            String.length text

        minKeep =
            headChars + tailChars + 48
    in
    if totalLen <= minKeep then
        text

    else
        let
            omitted =
                totalLen - headChars - tailChars
        in
        String.left headChars text
            ++ "\n...[compacted "
            ++ String.fromInt omitted
            ++ " chars]...\n"
            ++ String.right tailChars text


packMessagesToBudget :
    Int
    -> List ChatMessage
    -> { messages : List ChatMessage, compactedCount : Int, droppedCount : Int }
packMessagesToBudget budget messages =
    let
        sumTokens msgs =
            List.sum (List.map estimateMessageTokens msgs)

        stripTurnReasoning turn =
            List.foldr
                (\m ( accMsgs, accCount ) ->
                    if m.role == AssistantRole && not (String.isEmpty m.reasoning) then
                        ( { m | reasoning = "" } :: accMsgs, accCount + 1 )

                    else
                        ( m :: accMsgs, accCount )
                )
                ( [], 0 )
                turn

        compactTurnTools headChars tailChars turn =
            List.foldr
                (\m ( accMsgs, accCount ) ->
                    if m.role == ToolRole && String.length m.content > (headChars + tailChars + 48) then
                        ( { m | content = compactTextHeadTail headChars tailChars m.content } :: accMsgs
                        , accCount + 1
                        )

                    else
                        ( m :: accMsgs, accCount )
                )
                ( [], 0 )
                turn

        mapOlderTurns fn turns =
            let
                total =
                    List.length turns
            in
            List.indexedMap
                (\idx turn ->
                    if idx + 1 < total then
                        fn turn

                    else
                        ( turn, 0 )
                )
                turns
                |> List.foldr
                    (\( t, c ) ( accT, accC ) -> ( t :: accT, c + accC ))
                    ( [], 0 )
    in
    if sumTokens messages <= budget then
        { messages = messages, compactedCount = 0, droppedCount = 0 }

    else
        let
            turns1 =
                groupTurns messages

            -- Pass 1: strip reasoning from older turns
            ( turns2, reasoningCompacted ) =
                mapOlderTurns stripTurnReasoning turns1

            msgs2 =
                List.concat turns2
        in
        if sumTokens msgs2 <= budget then
            { messages = msgs2, compactedCount = reasoningCompacted, droppedCount = 0 }

        else
            let
                -- Pass 2: compact bulky tool outputs in older turns
                ( turns3, toolsCompacted ) =
                    mapOlderTurns (compactTurnTools 240 120) turns2

                msgs3 =
                    List.concat turns3
            in
            if sumTokens msgs3 <= budget then
                { messages = msgs3
                , compactedCount = reasoningCompacted + toolsCompacted
                , droppedCount = 0
                }

            else
                let
                    -- Pass 3: drop whole oldest turns until within budget (keeping latest turn)
                    ( keptMsgs, droppedCount ) =
                        trimMessagesToBudget budget msgs3
                in
                if sumTokens keptMsgs <= budget then
                    { messages = keptMsgs
                    , compactedCount = reasoningCompacted + toolsCompacted
                    , droppedCount = droppedCount
                    }

                else
                    let
                        -- Pass 4: last-resort compaction of older tool outputs inside the latest turn
                        latestLen =
                            List.length keptMsgs

                        ( finalMsgs, latestCompacted ) =
                            List.indexedMap
                                (\idx m ->
                                    if idx + 1 < latestLen && m.role == ToolRole && String.length m.content > 648 then
                                        ( { m | content = compactTextHeadTail 400 200 m.content }, 1 )

                                    else if idx + 1 < latestLen && m.role == AssistantRole && not (String.isEmpty m.reasoning) then
                                        ( { m | reasoning = "" }, 1 )

                                    else
                                        ( m, 0 )
                                )
                                keptMsgs
                                |> List.foldr
                                    (\( m, c ) ( accM, accC ) -> ( m :: accM, c + accC ))
                                    ( [], 0 )
                    in
                    { messages = finalMsgs
                    , compactedCount = reasoningCompacted + toolsCompacted + latestCompacted
                    , droppedCount = droppedCount
                    }


trimMessagesToBudget : Int -> List ChatMessage -> ( List ChatMessage, Int )
trimMessagesToBudget budget messages =
    let
        turns =
            groupTurns messages

        turnTokens t =
            List.sum (List.map estimateMessageTokens t)

        dropLoop remaining dropped =
            case remaining of
                [] ->
                    ( [], dropped )

                [ only ] ->
                    ( only, dropped )

                oldest :: rest ->
                    let
                        totalToks =
                            List.sum (List.map turnTokens remaining)
                    in
                    if totalToks <= budget then
                        ( List.concat remaining, dropped )

                    else
                        dropLoop rest (dropped + List.length oldest)
    in
    dropLoop turns 0


trimConversationInPlace : Int -> List ChatMessage -> ( List ChatMessage, Int )
trimConversationInPlace budget messages =
    let
        turns =
            groupTurns messages
    in
    case turns of
        [] ->
            ( [], 0 )

        [ only ] ->
            ( only, 0 )

        oldest :: rest ->
            -- Always drop at least the oldest turn when user clicks Trim, then continue until <= budget
            let
                ( kept, moreDropped ) =
                    trimMessagesToBudget budget (List.concat rest)
            in
            ( kept, List.length oldest + moreDropped )
