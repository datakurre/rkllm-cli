module View.Common exposing (conversationMessageMeta, onEnterSend, onPlainEnter, onQueuedEditKeyDown)

import Html
import Html.Events as Events
import Json.Decode as Decode
import Msg exposing (Msg(..))
import Shortcuts exposing (canBookmarkConversation, canCompressConversation)
import State exposing (canSwitchChat)
import Types exposing (..)


conversationMessageMeta : Model -> Conversation -> { canInteract : Bool, canSaveShortcut : Bool, canBookmarkService : Bool, lastCompletedAssistantId : Maybe Int, prevWritablePhotosAt : Int -> List ChatPhotoRef }
conversationMessageMeta model conv =
    let
        writableFormats =
            case model.health of
                HealthOk h ->
                    h.imageMetadata.writableFormats

                _ ->
                    defaultImageMetadataCaps.writableFormats

        canInteract =
            canSwitchChat model
                && conv.pendingJob == Nothing
                && model.runningTool == Nothing
                && model.pendingApproval == Nothing

        msgList =
            conv.messages

        lastCompletedAssistantId =
            msgList
                |> List.filter (\msg -> msg.role == AssistantRole && msg.batchId == Nothing && not (String.isEmpty (String.trim msg.content)))
                |> List.reverse
                |> List.head
                |> Maybe.map .id

        prevMsgAt i =
            if i <= 0 then
                Nothing

            else
                msgList |> List.drop (i - 1) |> List.head

        prevWritablePhotosAt idx =
            case prevMsgAt idx of
                Just prevM ->
                    if prevM.role == UserRole && not (List.isEmpty prevM.photoRefs) then
                        List.filter (\pr -> List.member (String.toLower pr.format) writableFormats) prevM.photoRefs

                    else
                        []

                Nothing ->
                    []
    in
    { canInteract = canInteract
    , canSaveShortcut = canCompressConversation model conv
    , canBookmarkService = canBookmarkConversation model conv
    , lastCompletedAssistantId = lastCompletedAssistantId
    , prevWritablePhotosAt = prevWritablePhotosAt
    }


onQueuedEditKeyDown : Html.Attribute Msg
onQueuedEditKeyDown =
    Events.preventDefaultOn "keydown"
        (Decode.field "key" Decode.string
            |> Decode.map
                (\key ->
                    if key == "Enter" then
                        ( SaveEditQueuedPrompt, True )

                    else if key == "Escape" then
                        ( CancelEditQueuedPrompt, True )

                    else
                        ( NoOp, False )
                )
        )


onPlainEnter : Msg -> Html.Attribute Msg
onPlainEnter msg =
    Events.preventDefaultOn "keydown"
        (Decode.map5
            (\key shift ctrl meta alt ->
                if key == "Enter" && not shift && not ctrl && not meta && not alt then
                    ( msg, True )

                else
                    ( NoOp, False )
            )
            (Decode.field "key" Decode.string)
            (Decode.field "shiftKey" Decode.bool)
            (Decode.field "ctrlKey" Decode.bool)
            (Decode.field "metaKey" Decode.bool)
            (Decode.field "altKey" Decode.bool)
        )


onEnterSend : Msg -> Html.Attribute Msg
onEnterSend msg =
    Events.preventDefaultOn "keydown"
        (Decode.map5
            (\key shift ctrl meta alt ->
                if key == "Enter" && (shift || ctrl || meta || alt) then
                    ( msg, True )

                else
                    ( NoOp, False )
            )
            (Decode.field "key" Decode.string)
            (Decode.field "shiftKey" Decode.bool)
            (Decode.field "ctrlKey" Decode.bool)
            (Decode.field "metaKey" Decode.bool)
            (Decode.field "altKey" Decode.bool)
        )
