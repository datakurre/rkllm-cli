module I18n.Fi exposing (translations)

import I18n.Types exposing (SkippedFileReason(..), Translations)


plural : Int -> String -> String -> String
plural n one many =
    if n == 1 then
        String.fromInt n ++ " " ++ one

    else
        String.fromInt n ++ " " ++ many


translations : Translations
translations =
    { skipToMain = "Siirry pääsisältöön"
    , dismiss = "Sulje"
    , dismissError = "Sulje virheilmoitus"
    , dismissNotice = "Sulje ilmoitus"
    , dismissUndo = "Sulje kumoaminen"
    , closeMenu = "Sulje valikko"
    , menuAndSettings = "Valikko ja asetukset"
    , menuSections = "Valikon osiot"
    , openMenuAndSettings = "Avaa valikko ja asetukset"
    , chatsToolsSettings = "Keskustelut, työkalut ja asetukset"
    , newChat = "Uusi keskustelu"
    , chats = "Keskustelut"
    , settings = "Asetukset"
    , delete = "Poista"
    , deleteChat = "Poista keskustelu"
    , deleteNamed = \name -> "Poista " ++ name
    , undo = "Kumoa"
    , deletedChatNotice = \title -> "Poistettiin \"" ++ title ++ "\""
    , forkedChatNotice = "Haaroitettiin keskustelu uuteen keskusteluun"
    , forkChatName = \title -> title ++ " (haara)"
    , refresh = "Päivitä"
    , refreshServerStatus = "Päivitä palvelimen tila"
    , thinking = "Pohdi"
    , thinkingTooltip = "Lähetä enable_thinking pyynnöissä (poista käytöstä säästääksesi kontekstia)"
    , web = "Verkko"
    , webTooltip = "Ota käyttöön SSRF-suojattu web_fetch-työkalu (vain HTTP)"
    , webTooltipBrowser = "Ota käyttöön SSRF-suojatut web_fetch- ja web_browse-työkalut"
    , webTooltipSearch = "Ota käyttöön SSRF-suojatut web_search- ja web_fetch-työkalut"
    , webTooltipSearchBrowser = "Ota käyttöön SSRF-suojatut web_search-, web_fetch- ja vuorovaikutteinen web_browse-työkalut"
    , privateModeShort = "Yksityinen"
    , privateModeTitle = "Yksityisyystila"
    , privateModeOffShort = "Pois"
    , privateModeBookmarksShort = "Kirjanmerkit"
    , privateModeNoWebShort = "Ei verkkoa"
    , privateModeOffHint = "Normaali: verkkohaku ja -nouto noudattavat Verkko-asetusta"
    , privateModeBookmarksHint = "Vain kirjanmerkit: poistaa web_searchin; verkkopyynnöt sallitaan vain tallennettuihin kirjanmerkkeihin"
    , privateModeNoWebHint = "Ei verkkoa: poistaa kaikki verkkohaku-, nouto- ja selaintyökalut käytöstä"
    , privateModeCycleHint = "Vaihda napsauttamalla: Pois → Kirjanmerkit → Ei verkkoa"
    , pythonLabel = "Koodi"
    , pythonTooltip = "Ota käyttöön eristetty Pyodide Python WASM -hiekkalaatikko"
    , docsChip = "Asiakirjat"
    , visionChip = "Näkö"
    , exportMarkdownTitle = "Vie keskustelu Markdown-tiedostona"
    , exportMarkdownAria = "Vie Markdown"
    , exportJsonTitle = "Vie keskustelu ja loki JSON-tiedostona (API-avain piilotettu)"
    , exportJsonAria = "Vie JSON"
    , clearKvTitle = "Tyhjennä NPU KV-välimuisti"
    , clearKvAria = "Tyhjennä NPU KV-välimuisti"
    , connectingToRkllm = "Yhdistetään RKLLM:ään…"
    , ctxSummary =
        \maxCtx tmpl ckpt ->
            "Konteksti "
                ++ String.fromInt maxCtx
                ++ " · "
                ++ tmpl
                ++ (if ckpt then
                        " · tark."

                    else
                        ""
                   )
    , healthDisconnected = "Yhteys katkennut"
    , healthOffline = "Ei yhteyttä"
    , connecting = "Yhdistetään…"
    , serverUnreachableOffline = "Palvelimeen ei saada yhteyttä (offline-tila) — yritä uudelleen napsauttamalla"
    , switchingModelDot =
        \modelName offline ->
            modelName
                ++ " · Vaihdetaan mallia (+10 s lataus)"
                ++ (if offline then
                        " · Ei verkkoyhteyttä"

                    else
                        ""
                   )
    , busyDot =
        \modelName offline ->
            modelName
                ++ " · Varattu"
                ++ (if offline then
                        " · Ei verkkoyhteyttä"

                    else
                        ""
                   )
                ++ " (päivitä napsauttamalla)"
    , readyDot =
        \modelName offline ->
            modelName
                ++ " · Valmis"
                ++ (if offline then
                        " · Ei verkkoyhteyttä"

                    else
                        ""
                   )
                ++ " (päivitä napsauttamalla)"
    , backgroundGenInProgress = "Taustagenerointi käynnissä"
    , openChatsAria = "Avoimet keskustelut"
    , generationInProgressTitle = "Generointi tai työkalukutsu käynnissä"
    , inProgressSr = " (käynnissä)"
    , closeTabTitle = "Sulje välilehti (keskustelu säilyy sivupalkissa)"
    , closeTabAria = \title -> "Sulje välilehti " ++ title
    , batchesNavLabel =
        \count ->
            if count > 0 then
                "Eräajot · " ++ String.fromInt count

            else
                "Eräajot"
    , batchesNavTooltip = "Palvelinpuolen offline-eräajot"
    , estimatedContextTooltip =
        \used maxCtx pct ->
            "Arvioitu kontekstin käyttö: "
                ++ String.fromInt used
                ++ " / "
                ++ String.fromInt maxCtx
                ++ " tokenia ("
                ++ String.fromInt pct
                ++ " %)"
    , queuePillTokens = \n -> String.fromInt n ++ " tok"
    , queuePillPrefill = \dur -> "Esitäyttö " ++ dur
    , queuePillVision = "Näkö"
    , queuePillLoading = "Ladataan…"
    , queuePillBusy = \dur -> "Varattu " ++ dur
    , queuePillBusyShort = "Varattu"
    , queuePillDepth = \depth activeShort -> "J:" ++ String.fromInt depth ++ " · " ++ activeShort
    , queuePillEmpty = "Jono: 0"
    , showQueueTooltip = "Näytä reaaliaikaisen NPU-jonon tiedot"
    , queuePanelAria = "NPU-jonon tiedot"
    , queuePanelTitle = \waiting -> "NPU-jono (" ++ String.fromInt waiting ++ " jonossa)"
    , refreshQueue = "Päivitä jono"
    , closeQueuePanel = "Sulje jonopaneeli"
    , queueIdle = "NPU on tällä hetkellä vapaa."
    , queueEmpty = "Jonossa ei ole odottavia pyyntöjä."
    , queueWaitingItem = \kind modelName dur -> kind ++ " · " ++ modelName ++ " · odottanut " ++ dur
    , queueSrcAsync = "tausta"
    , queueSrcClient = "asiakas"
    , formatPhase =
        \phase ->
            case phase of
                "prefill" ->
                    "Esitäyttö"

                "generate" ->
                    "Generoidaan"

                "vision" ->
                    "Näkö"

                "switching_model" ->
                    "Ladataan mallia"

                "model_switch" ->
                    "Mallin vaihto"

                "prompt_cache_save" ->
                    "Välimuistin tallennus"

                "kv_cache_clear" ->
                    "KV-tyhjennys"

                _ ->
                    phase
    , formatQueueKind =
        \kind ->
            case kind of
                "chat" ->
                    "keskustelu"

                "completions" ->
                    "täydennys"

                "batch" ->
                    "eräajo"

                _ ->
                    kind
    , activeChatModel = "Aktiivinen keskustelumalli"
    , activeModel = "Aktiivinen malli"
    , selectChatModelAria = "Valitse aktiivinen keskustelumalli"
    , switchChatModelTitle = "Vaihda aktiivinen RKLLM-malli vuorovaikutteiseen keskusteluun"
    , optionLoadingSuffix = " (ladataan…)"
    , optionBatchOnlySuffix = " (vain eräajo)"
    , hiddenBatchOnlyHint = \n -> plural n "vain eräajoon tarkoitettu malli" "vain eräajoon tarkoitettua mallia" ++ " piilotettu keskustelusta — valittavissa Eräajot-näkymässä."
    , allowAllTools = "Salli kaikki työkalukutsut"
    , allowAllToolsTooltip = "Suorita käytössä olevat työkalukutsut automaattisesti ilman vahvistusta (poista käytöstä tarkistaaksesi haut, osoitteet ja toiminnot ensin)"
    , autoTrimContext = "Rajaa kontekstia automaattisesti"
    , autoTrimContextTooltip = "Pudota vanhimmat vuorot lähtevistä pyynnöistä automaattisesti lähestyttäessä mallin kontekstirajaa"
    , systemPrompt = "Järjestelmäkehote"
    , temperature = "Lämpötila"
    , maxTokens = "Enimmäistokenit"
    , autoPlaceholder = "Autom."
    , settingsBasic = "Perusasetukset"
    , settingsAdvanced = "Lisäasetukset"
    , settingHelpAria = \lbl -> "Lisätietoja: " ++ lbl
    , helpModel = "Valitsee keskustelussa käytettävän paikallisen NPU-tekoälymallin. Vaihtaminen purkaa nykyisen mallin ja lataa valitun muistiin. Suuremmat mallit voivat vastata laadukkaammin, kun taas pienemmät mallit ovat nopeampia."
    , helpSystemPrompt = "Pysyvä ohjeistus, joka lähetetään jokaisen pyynnön alussa ohjaamaan avustajan roolia, sävyä, muotoilua tai sääntöjä. Muutokset vaikuttavat uusiin lähettämiisi viesteihin."
    , helpLanguage = "Valitsee sovelluksen valikoiden, painikkeiden ja tekstien kielen (Autom. seuraa selainta). Vastauskielen ohjaamiseen käytä viestikentän vieressä olevaa Auto / FI / EN -valitsinta."
    , helpTheme = "Vaihtaa käyttöliittymän vaalean ja tumman teeman välillä tai Autom.-tilassa seuraa laitteen asetusta. Vain ulkoasu — ei vaikuta mallin vastauksiin."
    , helpAllowAllTools = "Käytössä ollessaan (oletus) valitut työkalut, kuten verkkohaku ja -nouto, suoritetaan automaattisesti. Pois päältä kysyy vahvistuksesi ennen verkkohakua tai sivun noutamista/käyttöä."
    , webSearchServicesLabel = "Hakupalvelut"
    , helpWebSearchServices = "Ota käyttöön, poista käytöstä tai järjestä web_search-haun käyttämät hakupalvelut. Palvelin kokeilee käytössä olevia palveluja ylhäältä alas ja ohittaa estetyt."
    , webSearchServicesReset = "Palauta"
    , webSearchServiceMoveUp = "Siirrä ylös"
    , webSearchServiceMoveDown = "Siirrä alas"
    , webSearchServicesAllDisabled = "Kaikki verkkohakupalvelut on poistettu käytöstä; haku käyttää vain tallennettuja kirjanmerkkejä."
    , webSearchServiceKindBrowser = "Selain"
    , webSearchServiceKindApi = "API"
    , webSearchServiceKindHttp = "HTTP"
    , helpAutoTrimContext = "Kun pitkä keskustelu lähestyy mallin kontekstirajaa, vanhemmat työkalutulosteet, ajatteluketjut ja varhaisimmat viestit tiivistetään tai jätetään pois lähtevistä pyynnöistä, jotta keskustelu jatkuu virheittä. Koko historia säilyy näkyvissä paikallisesti."
    , helpTemperature = "Säätää sanavalintojen satunnaisuutta (0–2). Pienemmät arvot (esim. 0,0–0,3) tekevät vastauksista tarkempia ja toistettavampia; suuremmat arvot (esim. 0,8–1,2) lisäävät vaihtelevuutta ja luovuutta. Jätä tyhjäksi mallin oletusta varten."
    , helpMaxTokens = "Rajoittaa yhden vastauksen enimmäispituutta tokeneina, mukaan lukien ajattelutokenit. Pienempi arvo pitää vastaukset lyhyempinä ja nopeampina; suurempi sallii pidemmät vastaukset kontekstirajan puitteissa. Jätä tyhjäksi automaattista rajaa varten."
    , thinkingBudget = "Pohdintabudjetti"
    , helpThinkingBudget = "Rajoittaa päättelytokeneita vuoroa kohden, kun Pohdi on käytössä. Rajan täyttyessä malli lopettaa päättelyn ja kirjoittaa heti vastauksen tai työkalukutsun. Valitse Rajaton poistaaksesi rajan."
    , thinkingBudgetAuto = "Rajaton"
    , helpApiKey = "Palvelimen vaatima jaettu Bearer-avain keskustelun, mallinvaihdon, työkalujen, puhesyötteen ja eräajojen valtuuttamiseen. Tallennetaan paikallisesti tähän selaimeen."
    , themeLabel = "Teema"
    , themeAuto = "Autom."
    , themeLight = "Vaalea"
    , themeDark = "Tumma"
    , languageLabel = "Kieli"
    , languageAuto = "Autom."
    , languageEn = "English"
    , languageFi = "Suomi"
    , apiKey = "API-avain"
    , apiKeyPlaceholder = "Bearer-tunniste"
    , rememberApiKey = "Muista API-avain istuntojen välillä"
    , helpRememberApiKey = "Oletuksena API-avain säilytetään vain tämän välilehden istunnon ajan. Ota tämä käyttöön, jos haluat tallentaa sen selaimen muistiin uudelleenkäynnistysten yli."
    , approvalHostLabel = "Palvelin:"
    , approvalIdnWarning = "Kansainvälinen verkkotunnus (IDN / punycode) — tarkista osoite huolellisesti"
    , contextBannerText =
        \pct usedStr maxStr autoTrim ->
            "Konteksti "
                ++ String.fromInt pct
                ++ " % täynnä ("
                ++ usedStr
                ++ " / "
                ++ maxStr
                ++ " tok)"
                ++ (if autoTrim then
                        " · autom. rajaus päällä"

                    else
                        ""
                   )
    , trimOldest = "Poista vanhimmat"
    , chatMessagesAria = "Keskusteluviestit"
    , webFetchApprovalAria = "Verkkotyökalun vahvistus"
    , approveWebFetch = "Sallitaanko web_fetch?"
    , approveWebBrowse = "Sallitaanko web_browse?"
    , approveWebSearch = "Sallitaanko web_search?"
    , deny = "Estä"
    , allow = "Salli"
    , emptySubtitle = "Paikallinen keskustelu · avaa valikko työkaluille ja asetuksille"
    , ctxChip = \maxCtx -> String.fromInt maxCtx ++ " kont."
    , shortcutsHeading = "Pikakomennot"
    , shortcutNewBtn = "Uusi"
    , shortcutEditModeBtn = "Muokkaa"
    , shortcutDoneEditingBtn = "Valmis"
    , shortcutBrowseCatalogBtn = "Luettelo"
    , shortcutCatalogHeading = "Jaettu luettelo"
    , shortcutCatalogSearchPlaceholder = "Hae jaettuja pikakomentoja suorittaaksesi tai kiinnittääksesi…"
    , shortcutCatalogEmpty = "Jaettu pikakomentoluettelo on tyhjä. Luo pikakomento tai tallenna keskustelu lisätäksesi."
    , shortcutCatalogNoMatches = "Jaetusta luettelosta ei löytynyt hakua vastaavia pikakomentoja."
    , shortcutCatalogPinAria = \title -> "Kiinnitä " ++ title ++ " aloitussivulle"
    , shortcutCatalogUnpinAria = \title -> "Irrota " ++ title ++ " aloitussivulta"
    , shortcutUnpinAria = \title -> "Irrota pikakomento " ++ title
    , shortcutPinnedNotice = \title -> "Kiinnitettiin \"" ++ title ++ "\" aloitussivulle"
    , shortcutUnpinnedNotice = "Poistettu kiinnitetyistä pikakomennoista"
    , shortcutDeletedNotice = \title -> "Poistettiin pikakomento \"" ++ title ++ "\""
    , shortcutSaveFailed = "Pikakomennon tallennus palvelimen luetteloon epäonnistui."
    , shortcutDeleteFailed = "Pikakomennon poisto palvelimen luettelosta epäonnistui."
    , shortcutTagsField = "Avainsanat"
    , shortcutTagsPlaceholder = "Pilkulla eroteltuna, esim. matka, talous, tiivistelmä"
    , shortcutPinOnSaveLabel = "Kiinnitä aloitussivulle"
    , shortcutReqNone = "Ei vaatimusta"
    , shortcutReqText = "Teksti"
    , shortcutReqAttachment = "Tiedosto"
    , shortcutReqImage = "Kuva"
    , shortcutInputsCount = \n -> String.fromInt n ++ " syötettä"
    , shortcutDefaultInputLabel = "Syöte"
    , shortcutBadgeFile = "Vaatii tiedoston"
    , shortcutBadgeImage = "Vaatii kuvan"
    , shortcutNeedsVisionHint = "Vaatii kuvamallin"
    , shortcutArmedTextHint = \title -> "Täytä syötteet pikakomentoa \"" ++ title ++ "\" varten"
    , shortcutArmedFileHint = \title -> "Liitä tiedosto pikakomentoa \"" ++ title ++ "\" varten"
    , shortcutArmedImageHint = \title -> "Liitä kuva pikakomentoa \"" ++ title ++ "\" varten"
    , shortcutArmedReadyHint = \title -> "Valmis ajamaan \"" ++ title ++ "\""
    , shortcutAttachFileBtn = "Liitä tiedosto"
    , shortcutAttachImageBtn = "Lisää kuva"
    , shortcutRunBtn = "Suorita"
    , shortcutDismissArmedAria = "Poista pikakomennon vaatimus"
    , shortcutSendBlockedText = \missing -> "Täytä " ++ String.join ", " missing ++ " tämän pikakomennon lähettämiseksi"
    , shortcutSendBlockedFile = "Liitä ensin tiedosto tämän pikakomennon lähettämiseksi"
    , shortcutSendBlockedImage = "Liitä ensin kuva tämän pikakomennon lähettämiseksi"
    , shortcutMoveEarlier = "Siirrä aiemmaksi"
    , shortcutMoveLater = "Siirrä myöhemmäksi"
    , shortcutEditTitle = "Muokkaa pikakomentoa"
    , shortcutCreateTitle = "Uusi pikakomento"
    , shortcutCompressTitle = "Tallenna keskustelu pikakomentona"
    , shortcutTitleField = "Otsikko"
    , shortcutTitlePlaceholder = "Lyhyt nimi, esim. Junan aikataulu"
    , shortcutPromptField = "Kehote"
    , shortcutPromptPlaceholder = "Uudelleenkäytettävä ohje… esim. Hae junan {{Juna}} reaaliaikainen aikataulu"
    , shortcutPlaceholdersHint = "Vinkki: käytä kehotteessa {{Nimi}}-paikkamerkkejä tekstisyötteille (esim. {{Juna}}, {{Asema}})."
    , shortcutDetectedInputs = \fields -> "Tekstisyötteet: " ++ String.join ", " fields
    , shortcutInputPlaceholder = \field -> "Syötä " ++ field ++ "…"
    , shortcutVoiceInputAria = \field -> "Sanele " ++ field
    , shortcutRequirementField = "Vaadittu syöte"
    , shortcutSaveBtn = "Tallenna pikakomento"
    , shortcutCancelBtn = "Peruuta"
    , shortcutDeleteAria = \title -> "Poista pikakomento " ++ title
    , shortcutEditAria = \title -> "Muokkaa pikakomentoa " ++ title
    , saveAsShortcutBtn = "Tallenna pikakomentona"
    , saveAsShortcutTitle = "Tiivistä tämä valmis keskustelu uudelleenkäytettäväksi pikakomentoksi mallin avulla"
    , shortcutCompressingNotice = "Tiivistetään keskustelua uudelleenkäytettäväksi pikakomentoksi…"
    , shortcutRefinePlaceholder = "Valinnainen tarkennusohje (esim. tulosta CSV-muodossa)…"
    , shortcutRefineBtn = "Tarkenna mallilla"
    , shortcutCompressFailed = "Pikakomennon luonti mallilla epäonnistui — voit muokata ja tallentaa sen käsin."
    , shortcutSavedNotice = \title -> "Tallennettu pikakomento \"" ++ title ++ "\""
    , shortcutEmptyListHint = "Ei kiinnitettyjä pikakomentoja vielä. Hae yllä olevasta jaetusta luettelosta suorittaaksesi tai kiinnittääksesi, tai luo uusi."
    , shortcutBrowseEmptyBtn = "Selaa luetteloa"
    , attachedPhotoAlt = "Liitetty kuva"
    , chartOutputAlt = "Kaaviotuloste"
    , toolFallbackName = "työkalu"
    , toolOkBadge = "ok"
    , toolErrorBadge = "virhe"
    , toolCallBadge = "kutsu"
    , jobOfflineBanner = "Ei yhteyttä — jatketaan palvelimella (yhdistetään uudelleen…)"
    , jobSubmittingBanner = "Lähetetään palvelimelle…"
    , jobQueuedBanner =
        \maybePos depth ->
            let
                posText =
                    case maybePos of
                        Just pos ->
                            if pos > 0 then
                                "#"
                                    ++ String.fromInt pos
                                    ++ (if depth > 0 then
                                            " / " ++ String.fromInt (max pos depth)

                                        else
                                            ""
                                       )

                            else
                                "seuraavana"

                        Nothing ->
                            if depth > 0 then
                                String.fromInt depth ++ " jonossa"

                            else
                                "odottaa"
            in
            "Jonossa (" ++ posText ++ ") · Voit sulkea välilehden tai siirtyä offline-tilaan"
    , jobSwitchingModelBanner = "Ladataan mallia NPU:lle · Voit siirtyä offline-tilaan"
    , jobVisionBanner = "Koodataan kuvia NPU:lla · Voit siirtyä offline-tilaan"
    , jobPrefillBanner = "Esitäytetään kehotetta NPU:lla · Voit siirtyä offline-tilaan"
    , thinkingNow = "Ajattelee…"
    , reasoningLabel = "Päättely"
    , statsCached = \n -> " (" ++ String.fromInt n ++ " välimuistista)"
    , statsTokens = \p cachedPart c tps -> String.fromInt p ++ cachedPart ++ "→" ++ String.fromInt c ++ " tok" ++ tps
    , statsTps = \v -> " · " ++ v ++ " tok/s"
    , statsPrefill = \v -> " · esitäyttö " ++ v ++ " s"
    , statsQueue = \v -> " · jono " ++ v ++ " s"
    , codeBlockFallback = "koodi"
    , copied = "Kopioitu"
    , copyCode = "Kopioi koodi"
    , removeFile = "Poista tiedosto"
    , removePhoto = "Poista kuva"
    , removeNamed = \name -> "Poista " ++ name
    , attachFileTitle = "Liitä PDF, Office (DOCX/PPTX/XLSX/ODT/ODS/ODP), CSV-, JSON- tai tekstitiedosto"
    , attachFileAria = "Liitä tiedosto"
    , attachPhotoTitle = "Ota valokuva tai valitse kuva"
    , attachPhotoAria = "Liitä kuva"
    , voiceIdleTitle = "Äänitä puhetta (tai valitse äänitiedosto) litteroitavaksi keskusteluun"
    , voiceIdleAria = "Puhesyöte"
    , voiceRecordingTitle = "Lopeta äänitys ja litteroi"
    , voiceRecordingAria = "Lopeta äänitys"
    , voiceTranscribingTitle = "Litteroidaan ääntä…"
    , voiceTranscribingAria = "Litteroidaan ääntä"
    , messageInputAria = "Viestikenttä"
    , queueNextPlaceholder = "Lisää seuraava kehote jonoon…"
    , messagePlaceholder = "Viesti…"
    , promptLangAutoShort = "Auto"
    , promptLangLabel = "Kehotteen ja vastauksen kieli"
    , promptLangTooltip = "Kehotteen ja vastauksen kieli (Auto seuraa viestisi kieltä)"
    , contextHintSuffix = \usedStr maxStr pct -> " · Konteksti: " ++ usedStr ++ " / " ++ maxStr ++ " tok (" ++ String.fromInt pct ++ " %)"
    , stopTitle = "Pysäytä"
    , stopAria = "Pysäytä generointi"
    , sendTitle = "Lähetä"
    , sendAria = "Lähetä viesti"
    , queueNextTitle = "Lisää seuraava kehote jonoon (Enter)"
    , queueNextAria = "Lisää seuraava kehote jonoon"
    , defaultPhotoPrompt = "Kuvaile tämä kuva."
    , queuedPromptsAria = "Jonossa olevat kehotteet"
    , queuedNextBadge = "Seuraava"
    , queuedPhotoCount = \n -> "[" ++ plural n "kuva" "kuvaa" ++ "]"
    , editQueuedInputAria = "Muokkaa jonossa olevaa kehotetta"
    , saveEditTitle = "Tallenna muokkaus"
    , saveQueuedAria = "Tallenna jonossa oleva kehote"
    , cancelEdit = "Peruuta muokkaus"
    , moveUpTitle = "Siirrä ylemmäs jonossa"
    , moveUpAria = "Siirrä jonossa olevaa kehotetta ylemmäs"
    , moveDownTitle = "Siirrä alemmas jonossa"
    , moveDownAria = "Siirrä jonossa olevaa kehotetta alemmas"
    , forceSendTitle = "Lähetä nyt (pysäytä nykyinen ja lähetä)"
    , forceSendAria = "Pakota jonossa olevan kehotteen lähetys"
    , editQueuedLabel = "Muokkaa jonossa olevaa kehotetta"
    , removeQueuedLabel = "Poista jonossa oleva kehote"
    , loadingModelOnNpu = \m -> "Ladataan mallia " ++ m ++ " NPU:lle…"
    , switchedToModel = \m -> "Vaihdettiin malliin " ++ m ++ "."
    , failedSwitchModel = "NPU-mallin vaihto epäonnistui. Tarkista API-avain tai palvelinloki."
    , cancelled = "Peruutettu."
    , cancellingJob = "Peruutetaan työtä…"
    , toolStopped = "Työkalun suoritus pysäytetty."
    , generationStopped = "Generointi pysäytetty."
    , stoppingToSendQueued = "Pysäytetään nykyinen generointi jonossa olevan kehotteen lähettämiseksi…"
    , maxToolRoundsReached = \n -> "Työkalukierrosten enimmäismäärä (" ++ String.fromInt n ++ ") saavutettu."
    , stoppedRepeatedToolErrors = \n -> "Pysäytetty " ++ String.fromInt n ++ " identtisen työkaluvirheen jälkeen."
    , runningToolName = \name -> "Suoritetaan " ++ name ++ "…"
    , waitingWebFetchApproval = "Odotetaan web_fetch-vahvistusta…"
    , waitingWebBrowseApproval = "Odotetaan web_browse-vahvistusta…"
    , waitingWebSearchApproval = "Odotetaan web_search-vahvistusta…"
    , fetchingUrl = \u -> "Haetaan " ++ u ++ "…"
    , browsingUrl = \u -> "Selataan " ++ u ++ "…"
    , searchingWeb = \q -> "Haetaan verkosta \"" ++ q ++ "\"…"
    , runningPythonSandbox = "Suoritetaan Python WASM -hiekkalaatikossa…"
    , creatingPdf = "Luodaan PDF-tiedostoa…"
    , readingAttachedDoc = "Luetaan liitettyä asiakirjaa…"
    , searchingAttachedDoc = "Haetaan liitetystä asiakirjasta…"
    , runningGenericTool = \name -> "Suoritetaan työkalua " ++ name ++ "…"
    , attachedLocalFiles = \n -> "Liitettiin " ++ plural n "paikallinen tiedosto" "paikallista tiedostoa" ++ " selaimen WASM-analyysiin."
    , skippedAttachments =
        \items ->
            let
                prefix =
                    if List.length items == 1 then
                        "Ohitettu liite: "

                    else
                        "Ohitetut liitteet: "
            in
            prefix ++ String.join ", " items
    , formatSkippedFile =
        \fname reason ->
            case reason of
                SkippedLegacyExt ext ->
                    fname ++ " (vanha ." ++ ext ++ " — muunna muotoon ." ++ ext ++ "x tai .pdf)"

                SkippedTooLargeMb mb ->
                    fname ++ " (> " ++ String.fromInt mb ++ " Mt)"

                SkippedParseError detail ->
                    if String.isEmpty detail then
                        fname ++ " (jäsennysvirhe)"

                    else
                        fname ++ " (" ++ detail ++ ")"

                SkippedReadError ->
                    fname

                SkippedRaw raw ->
                    raw
    , visionUnavailableError = "Palvelin on käynnissä ilman --vision-model-asetusta; kuvasyöte ei ole käytettävissä."
    , attachedPhotosNotice = \n -> "Liitettiin " ++ plural n "kuva" "kuvaa" ++ " kuvantunnistukseen."
    , nothingOlderToTrim = "Ei vanhempia viestejä rajattavaksi — vain viimeisin vuoro on jäljellä."
    , trimmedOlderMessages = \n -> "Poistettiin " ++ plural n "vanhempi viesti" "vanhempaa viestiä" ++ " kontekstin vapauttamiseksi."
    , contextPackedCompacted = \n -> "Konteksti tiivistetty: tiivistettiin " ++ plural n "viesti" "viestiä" ++ " konteksti-ikkunaan sopivaksi."
    , contextPackedTrimmed = \n -> "Konteksti tiivistetty: poistettiin " ++ plural n "vanhempi viesti" "vanhempaa viestiä" ++ " konteksti-ikkunaan sopivaksi."
    , contextPackedBoth = \c d -> "Konteksti tiivistetty: tiivistettiin " ++ String.fromInt c ++ " ja poistettiin " ++ plural d "vanhempi viesti" "vanhempaa viestiä" ++ " konteksti-ikkunaan sopivaksi."
    , clearingKvCache = "Tyhjennetään NPU KV-välimuistia…"
    , kvCacheCleared = "NPU KV-välimuisti tyhjennetty."
    , failedClearKvCache = "NPU KV-välimuistin tyhjennys epäonnistui."
    , downloadedTranscript = \fmt -> "Keskustelu ladattu (." ++ fmt ++ ")."
    , backgroundChatFallback = "taustakeskustelu"
    , toolCallReadyIn = \title -> "Työkalukutsu valmis keskustelussa \"" ++ title ++ "\"."
    , replyReadyIn = \title -> "Vastaus valmis keskustelussa \"" ++ title ++ "\"."
    , backgroundJobFailed = "Taustatyö epäonnistui."
    , backgroundJobExpired = "Taustatyö vanheni tai palvelin käynnistyi uudelleen ennen valmistumista."
    , queuedNextPromptNotice = "Seuraava kehote lisätty jonoon."
    , voiceTranscribingStart = "Litteroidaan puhesyötettä…"
    , voiceRecordingNotice = "Äänitetään puhetta… pysäytä napsauttamalla pysäytyskuvaketta."
    , voiceTranscribingAudio = "Litteroidaan ääntä…"
    , voiceNoSpeech = "Äänessä ei havaittu puhetta."
    , voiceTranscribedNotice = "Ääni litteroitu viestikenttään."
    , voiceFailedDefault = "Äänen litterointi epäonnistui."
    , errNetwork = "Verkkovirhe"
    , errStreamUnavailable = "Suoratoistovastaus ei ole käytettävissä"
    , errJobFailed = "Työ epäonnistui"
    , errMissingJobId = "Palvelin ei palauttanut työn tunnistetta."
    , errJobSubmitNetwork = "Verkkovirhe työn lähetyksessä"
    , errMicRequiresHttps = "Mikrofonin äänitys vaatii HTTPS-yhteyden (suojattu konteksti)."
    , errMicPermissionDenied = "Mikrofonin käyttöoikeus evättiin."
    , errBatchListFailed = \status -> "Eräajojen lataus epäonnistui (HTTP " ++ String.fromInt status ++ ")"
    , errBatchUploadFailed = \idx detail -> "Kohteen " ++ String.fromInt idx ++ " lähetys epäonnistui: " ++ detail
    , errBatchStartFailed = \detail -> "Eräajon käynnistys epäonnistui: " ++ detail
    , errBatchFailedDefault = "Eräajotoiminto epäonnistui."
    , batchFallbackTitle = "Eräajo"
    , batchStartedNotice = "Eräajo lähetetty ja käynnistetty palvelimella. Voit sulkea sivun tai siirtyä offline-tilaan turvallisesti."
    , batchStartedShortNotice = "Eräajo käynnistetty palvelimella."
    , batchDeletedNotice = "Eräajo poistettu palvelimelta."
    , batchExportedNotice = \fname -> "Viety tiedosto " ++ fname
    , batchDownloadingExport = \fmt -> "Ladataan eräajon vientiä (" ++ fmt ++ ")…"
    , batchNeedUrlError = "Liitä vähintään yksi URL-osoite (yksi riviä kohden) URL-koosteen käynnistämiseksi."
    , batchNeedFileError = "Valitse vähintään yksi tiedosto ennen eräajon käynnistämistä."
    , batchPresetLabel =
        \preset ->
            case preset of
                "describe_images" ->
                    "Kuvaile kuvat (Näkö)"

                "summarize_docs" ->
                    "Tiivistä asiakirjat"

                "extract_table" ->
                    "Poimi rakenteinen taulukko"

                "url_digest" ->
                    "URL-kooste (Verkkohaku)"

                "transcribe_audio" ->
                    "Litteroi ääni (ASR)"

                "radio_program" ->
                    "Retro AM-radiolähetys"

                _ ->
                    "Mukautettu kehote-eräajo"
    , batchPresetOption =
        \preset ->
            case preset of
                "describe_images" ->
                    "Kuvaile kuvat (Näkö → EXIF / XMP / CSV)"

                "summarize_docs" ->
                    "Tiivistä asiakirjat (PDF / Office / Teksti)"

                "extract_table" ->
                    "Poimi rakenteinen taulukko (Kuitit / Lomakkeet → CSV)"

                "url_digest" ->
                    "URL-kooste (Hae ja tiivistä linkit)"

                "transcribe_audio" ->
                    "Litteroi ääni (ASR)"

                "radio_program" ->
                    "Retro AM-radiolähetys (1950–60-luku → Ogg)"

                _ ->
                    "Mukautettu kehote tiedostokohtaisesti"
    , batchStatusLabel =
        \status ->
            case status of
                "queued" ->
                    "jonossa"

                "running" ->
                    "käynnissä"

                "paused" ->
                    "tauolla"

                "completed" ->
                    "valmis"

                "failed" ->
                    "epäonnistui"

                "cancelled" ->
                    "peruutettu"

                "uploading" ->
                    "lähetetään"

                _ ->
                    status
    , batchReduceStatusLabel =
        \status ->
            case status of
                "pending" ->
                    "odottaa"

                "running" ->
                    "käynnissä"

                "completed" ->
                    "valmis"

                "failed" ->
                    "epäonnistui"

                "none" ->
                    "ei käytössä"

                _ ->
                    status
    , batchTagBatchOnly = "vain eräajo"
    , batchTagVision = "näkö"
    , batchTagAudio = "ääni"
    , batchNewTitle = "Uusi offline-eräajo"
    , batchNewSubtitle = "Lähetetään NVMe-jonoon; suoritetaan myös offline-tilassa"
    , batchPresetField = "Esiasetus"
    , batchModelField = "Malli (sisältää vain eräajoon tarkoitetut mallit)"
    , batchDefaultServerModel = "Palvelimen oletusmalli"
    , batchAsrParakeetReady = "ASR-taustajärjestelmä valmis: Parakeet TDT 0.6B v3 (sherpa-onnx CPU + Silero VAD, automaattinen kielentunnistus suomelle, englannille ja 23 muulle eurooppalaiselle kielelle). Lähetä WAV/MP3/M4A/OGG/Opus/FLAC/WebM-tiedostoja."
    , batchAsrGenericReady = \backend -> "ASR-taustajärjestelmä valmis: " ++ backend ++ ". Lähetä WAV/MP3/M4A/OGG/Opus/FLAC/WebM-tiedostoja."
    , batchAsrNotConfigured = "ASR-taustajärjestelmää ei ole määritetty. Aseta asr_model_dir (Parakeet TDT 0.6B v3), audio_model (.rknn) tai asr_command tiedostossa rkllm.toml."
    , batchTitleField = "Otsikko (valinnainen)"
    , batchTitlePlaceholder = "esim. Lomakuvat / laskut"
    , batchLanguageField = "Kehotteen kieli"
    , batchLanguageCustomOption = "Muu…"
    , batchLanguageCustomPlaceholder = "esim. sv"
    , batchTtlField = "Automaattinen poisto (TTL)"
    , batchTtl24h = "24 tuntia"
    , batchTtl3d = "3 päivää (72 t)"
    , batchTtl7d = "7 päivää (168 t)"
    , batchTtl14d = "14 päivää (336 t)"
    , batchSchemaField = "JSON / CSV -sarakkeet (pilkulla erotettuna)"
    , batchPromptField = "Mukautetut kohdekohtaiset ohjeet (valinnainen)"
    , batchPromptPlaceholder = "Jätä tyhjäksi käyttääksesi esiasetuksen oletusta"
    , batchReduceField = "Lopullinen yhteenvetokehote (Reduce, valinnainen)"
    , batchReducePlaceholder = "esim. Yhdistä kaikki tiivistelmät yhdeksi johdon yhteenvedoksi ja nosta 5 pääkohtaa"
    , batchUrlsField = "URL-osoitteet (yksi riviä kohden)"
    , batchFilesField = "Tiedostot"
    , batchChooseFiles = "Valitse tiedostot…"
    , batchClearFiles = \n -> "Tyhjennä (" ++ String.fromInt n ++ ")"
    , batchNoFilesSelected = "Ei valittuja tiedostoja."
    , batchMoreFiles = \n -> "…ja " ++ plural n "muu tiedosto" "muuta tiedostoa"
    , batchDeleteInputsLabel = "Poista lähetetyt syötetiedostot palvelimelta heti kohteen valmistuttua"
    , batchUploadingBtn = \done total -> "Lähetetään " ++ String.fromInt done ++ " / " ++ String.fromInt total ++ "…"
    , batchUploadStartBtn = "Lataa ja käynnistä eräajo"
    , batchQueueTitle = "Palvelimen eräajojono"
    , batchNvmeCache = \used maxStr -> " · NVMe-välimuisti: " ++ used ++ " / " ++ maxStr
    , batchLoadingList = "Ladataan eräajoja…"
    , batchEmptyList = "Palvelimella ei ole vielä eräajoja. Liitä tiedostoja keskustelussa aloittaaksesi."
    , batchFailedCountSuffix = \n -> " (" ++ String.fromInt n ++ " epäonnistui)"
    , batchCloseDetails = "Sulje tiedot"
    , batchProgressSummary =
        \c ->
            String.fromInt c.completed
                ++ " valmis, "
                ++ String.fromInt c.running
                ++ " käynnissä, "
                ++ String.fromInt c.queued
                ++ " jonossa, "
                ++ String.fromInt c.failed
                ++ " epäonnistui"
    , batchPause = "Tauko"
    , batchResume = "Jatka"
    , batchCancel = "Peruuta"
    , batchRetryFailed = "Yritä uudelleen"
    , batchExportPrefix = "Vie:"
    , batchReduceHeading = "Yhteenvetosynteesi (Reduce)"
    , batchReduceFailedHeading = "Yhteenvetosynteesi epäonnistui"
    , batchReduceStatusLine = \st -> "Yhteenvetosynteesin tila: " ++ st
    , batchesTab = "Eräajot"
    , modeChat = "Keskustelu"
    , modeBatch = "Eräajo"
    , modeChatDisabledReason = "Valitut tiedostot vaativat palvelimen eräajon"
    , batchMoreOptions = "Lisää"
    , batchFewerOptions = "Vähemmän"
    , batchComposerPlaceholder = "Valinnainen ohje kohdetta kohden…"
    , batchStartBtnTitle = "Lähetä tiedostot ja käynnistä eräajo"
    , batchUrlHint = \n -> String.fromInt n ++ " URL-osoitetta havaittu"
    , parallelChatQueueWarning =
        \n ->
            if n == 1 then
                "Toinen keskustelu on käynnissä NPU:lla — rinnakkainen keskustelu jää jonoon ja tyhjentää KV-välimuistin."

            else
                String.fromInt n ++ " muuta keskustelua on käynnissä NPU:lla — rinnakkainen keskustelu jää jonoon ja tyhjentää KV-välimuistin."
    , batchRunUrlsBtn = "Aja URL-eräajo"
    , batchImagesZipBtn = "Kuvat ZIP"
    , batchImagesZipTitle = "Lataa alkuperäiset kuvat päivitetyillä EXIF/XMP-metatiedoilla"
    , downloadWithMetadataBtn = "Lataa metatiedoilla"
    , downloadWithMetadataTitle = "Lataa alkuperäinen kuva päivitetyillä EXIF/XMP-metatiedoilla"
    , metadataUnsupportedHint = \fmt -> "Muoto " ++ String.toUpper fmt ++ " ei tue upotettuja metatietoja — käytä XMP ZIP -vientiä"
    , metadataDeletedInputHint = "Alkuperäinen tiedosto poistettiin valmistumisen yhteydessä"
    , metadataExiftoolHint = "Asenna exiftool palvelimelle tämän muodon metatietojen kirjoittamiseksi"
    , batchDeleteInputsHint = "Estää alkuperäisten kuvien lataamisen päivitetyillä metatiedoilla"
    , batchExpiredMissing = "Tämä eräajo on vanhentunut (TTL) tai poistettu palvelimelta."
    , batchLoadingCard = "Ladataan eräajon tilaa…"
    , batchItemsHeading = \n -> plural n "kohde" "kohdetta"
    , batchSubmittedSummary = \presetLabel count -> "Eräajo: " ++ presetLabel ++ " · " ++ plural count "kohde" "kohdetta"
    , copyMarkdown = "Kopioi Markdown"
    , copyRaw = "Kopioi"
    , downloadMarkdown = "Lataa .md"
    , stoppedBadge = "Pysäytetty"
    , retry = "Yritä uudelleen"
    , retryTitle = "Palaa tähän kehotteeseen ja lähetä se uudelleen"
    , retryAssistantTitle = "Suorita tämä avustajan vuoro uudelleen tästä"
    , retryToolTitle = "Suorita uudelleen tästä työkalukutsusta"
    , fork = "Haaroita"
    , forkTitle = "Haaroita keskustelu tämän viestin jälkeen uuteen keskusteluun"
    , bookmarkServiceBtn = "Lisää kirjanmerkki"
    , bookmarkServiceTitle = "Tallenna keskustelun pääverkkopalvelu jaettuihin palvelimen kirjanmerkkeihin"
    , bookmarksSectionTitle = "Jaetut kirjanmerkit"
    , bookmarksSectionHint = "Tallennetut verkkopalvelut jaetaan kaikkien käyttäjien kesken ja priorisoidaan web_search-haussa."
    , bookmarksAddBtn = "Lisää kirjanmerkki"
    , bookmarksSearchPlaceholder = "Hae jaettuja kirjanmerkkejä…"
    , bookmarksEmpty = "Ei jaettuja kirjanmerkkejä vielä."
    , bookmarkCreateTitle = "Lisää jaettu kirjanmerkki"
    , bookmarkEditTitle = "Muokkaa jaettua kirjanmerkkiä"
    , bookmarkExtractTitle = "Tallenna pääpalvelu kirjanmerkiksi"
    , bookmarkExtractingNotice = "Tunnistetaan pääverkkopalvelua keskustelusta…"
    , bookmarkExtractFailed = "Palvelun tietojen automaattinen tunnistus epäonnistui; täytä tiedot käsin."
    , bookmarkUrlField = "Palvelun osoite (URL)"
    , bookmarkUrlPlaceholder = "https://esimerkki.fi"
    , bookmarkTitleField = "Palvelun nimi"
    , bookmarkTitlePlaceholder = "esim. VR Junien aikataulut"
    , bookmarkDescField = "Kuvaus (hakua varten)"
    , bookmarkDescPlaceholder = "Mitä palvelulla tehdään ja milloin web_searchin tulee ehdottaa sitä"
    , bookmarkTagsField = "Tunnisteet (pilkulla eroteltuna)"
    , bookmarkTagsPlaceholder = "junat, aikataulu, suomi"
    , bookmarkSaveBtn = "Tallenna kirjanmerkki"
    , bookmarkSavedNotice = \title -> "Tallennettiin jaettu kirjanmerkki \"" ++ title ++ "\""
    , bookmarkDeletedNotice = \title -> "Poistettiin kirjanmerkki \"" ++ title ++ "\""
    , bookmarkSaveFailed = "Kirjanmerkin tallennus epäonnistui. Tarkista että URL on julkinen http(s)-osoite."
    , shortcutAlsoBookmarkLabel = "Tallenna myös pääpalvelu kirjanmerkiksi (jaettu)"
    , shortcutAlsoBookmarkHint = "Tallentaa osoitteen jaettuihin kirjanmerkkeihin, jotta web_search priorisoi sen kaikille."
    , downloadRaw = "Lataa"
    , downloadImage = "Lataa kuva"
    , downloadOriginal = "Lataa alkuperäinen"
    , downloadCode = "Lataa koodi"
    , voicePttIdleTitle = "Pidä pohjassa puhuaksesi ja lähetä automaattisesti"
    , voicePttIdleAria = "Pidä mikrofonipainiketta pohjassa puhuaksesi ja lähetä automaattisesti"
    , voicePttRecordingNotice = "Nauhoitetaan… vapauta mikrofoni litterointia ja lähetystä varten"
    , speakBtn = "Lue ääneen"
    , stopSpeakingBtn = "Pysäytä"
    , speakingNotice = "Puhutaan…"
    , autoReadbackLabel = "Lue vastaukset automaattisesti"
    , helpAutoReadback = "Toistaa avustajan vastaukset automaattisesti ääneen niiden valmistuttua, kun palvelimen puhesynteesi (TTS) on käytössä."
    , retroRadioBtn = "Retroradio"
    , retroRadioRendering = "Luodaan AM-lähetystä…"
    , retroRadioDownload = "Lataa lähetys"
    , batchAudioZipBtn = "Ääni-ZIP"
    , downloadAudioBtn = "Lataa ääni"
    , exportMdTitlePrefix = "RKLLM-keskusteluloki"
    , exportMdUntitled = "Nimetön"
    , exportMdExported = "Viety"
    , exportMdConversationId = "Keskustelutunniste"
    , exportMdServer = "Palvelin"
    , exportMdTemplate = "malli"
    , exportMdCapabilities = "Palvelimen ominaisuudet"
    , exportMdNone = "(ei mitään)"
    , exportMdSettings = "Asetukset"
    , exportMdDefault = "oletus"
    , exportMdAuto = "autom."
    , exportMdConfirm = "vahvistus"
    , exportMdErrorBanner = "Aktiivinen virheilmoitus"
    , exportMdSystemPrompt = "Järjestelmäkehote"
    , exportMdAttachedFiles = "Liitetyt paikalliset tiedostot"
    , exportMdBytes = "tavua"
    , exportMdMessages = "Viestit"
    , exportMdUser = "Käyttäjä"
    , exportMdAssistant = "Avustaja"
    , exportMdTool = "Työkalu"
    , exportMdPhotosAttached = "liitettyä kuvaa"
    , exportMdChartsRendered = "renderöityä kaaviokuvaa"
    , exportMdReasoning = "Päättely"
    , exportMdToolCall = "Työkalukutsu"
    , exportMdStats = "Tilastot"
    , exportMdPrompt = "kehote"
    , exportMdCached = "välimuistista"
    , exportMdGen = "vastaus"
    , exportMdPrefill = "esitäyttö"
    , exportMdQueue = "jono"
    , exportMdClientLog = "Asiakkaan tapahtumaloki"
    , scrollToBottomLabel = "Vieritä loppuun"
    , editMessage = "Muokkaa"
    , editMessageTitle = "Muokkaa ja lähetä uudelleen"
    , saveAndSendBtn = "Tallenna ja lähetä"
    , copyMessageTitle = "Kopioi viesti"
    , moreActionsTitle = "Lisää toimintoja"
    , messageActionsHeading = "Viestin toiminnot"
    , zoomImageAria = "Näytä kuva täysikokoisena"
    , closeImageAria = "Sulje kuvanäkymä"
    , chooseModelTitle = "Vaihda malli"
    , modelsSheetHeading = "Mallit"
    , modelVisionBadge = "Kuva"
    , modelAudioBadge = "Ääni"
    , modelActiveBadge = "Aktiivinen"
    , composerToolsTitle = "Liitteet ja työkalut"
    , composerToolsHeading = "Liitteet ja työkalut"
    , composerAttachFilesBtn = "Liitä tiedostoja"
    , composerAttachPhotosBtn = "Lisää kuva"
    , composerToolsSection = "Työkalut"
    , toggleOn = "Päällä"
    , toggleOff = "Pois"
    , searchChatsPlaceholder = "Hae keskusteluja…"
    , clearSearchAria = "Tyhjennä haku"
    , noMatchingChats = "Ei vastaavia keskusteluja"
    , chatGroupPinned = "Kiinnitetyt"
    , chatGroupToday = "Tänään"
    , chatGroupYesterday = "Eilen"
    , chatGroupLast7Days = "Viimeiset 7 päivää"
    , chatGroupOlder = "Vanhemmat"
    , chatActionsTitle = "Keskustelun asetukset"
    , pinChatBtn = "Kiinnitä keskustelu"
    , unpinChatBtn = "Poista kiinnitys"
    , renameChatBtn = "Nimeä uudelleen"
    , renameChatHeading = "Nimeä keskustelu uudelleen"
    , renameChatPlaceholder = "Keskustelun otsikko"
    , chatPinnedToast = "Keskustelu kiinnitetty"
    , chatUnpinnedToast = "Kiinnitys poistettu"
    , chatRenamedToast = "Keskustelu nimetty uudelleen"
    , copiedToast = "Kopioitu leikepöydälle"
    , thinkingForLabel = \secs -> "Ajatellaan… " ++ String.fromInt secs ++ " s"
    , thoughtForLabel = \secs -> "Ajatteli " ++ String.fromInt secs ++ " s"
    }
