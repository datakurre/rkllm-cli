module View exposing (view)

import Html exposing (Html, a, div, main_, text)
import Html.Attributes as Attr
import Html.Events as Events
import Msg exposing (Msg(..))
import State exposing (activeConversation, activeTranslations)
import Types exposing (..)
import View.Composer exposing (viewComposer)
import View.Messages exposing (viewMessages)
import View.Modals exposing (viewBookmarkModal, viewChatActionSheet, viewComposerToolsSheet, viewLightbox, viewMessageActionSheet, viewModelPickerSheet, viewRenameChatModal, viewShortcutModal, viewToast)
import View.Sidebar exposing (viewSidebar)
import View.Topbar exposing (viewQueuePanel, viewScrollToBottomButton, viewTopbar)


view : Model -> Html Msg
view model =
    let
        t =
            activeTranslations model

        conv =
            activeConversation model
    in
    div [ Attr.class "app" ]
        [ a [ Attr.href "#main-content", Attr.class "skip-link" ] [ text t.skipToMain ]
        , div
            [ Attr.id "sidebar-backdrop"
            , Attr.classList [ ( "backdrop", True ), ( "open", model.sidebarOpen ) ]
            , Attr.attribute "aria-hidden" "true"
            , Events.onClick CloseSidebar
            ]
            []
        , viewSidebar model
        , main_ [ Attr.id "main-content", Attr.tabindex -1, Attr.class "main" ]
            [ viewTopbar model
            , viewQueuePanel model
            , div [ Attr.class "messages-stage" ]
                [ viewMessages model conv
                , viewScrollToBottomButton model conv
                ]
            , viewComposer model
            ]
        , viewShortcutModal model
        , viewBookmarkModal model
        , viewModelPickerSheet model
        , viewMessageActionSheet model
        , viewLightbox model
        , viewComposerToolsSheet model
        , viewChatActionSheet model
        , viewRenameChatModal model
        , viewToast model
        ]
