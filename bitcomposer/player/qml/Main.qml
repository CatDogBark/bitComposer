/*
    bitComposer's window (2.0): an application with four screens, PLAY,
    WRITE, LIBRARY and SOUNDS, under one header that carries the bit
    family's lockup; SET and MIX open as panels over the current screen.

    The look is the pixel skin chosen on the 2.0 canvas (2026-10-30): a
    slate ground with console-grey panels, a one-pixel bevel inside every
    panel and button, a 2x2 dither in the fills, hard shadows, Silkscreen
    for titles, labels and buttons, JetBrains Mono for everything read as a
    sentence or a number, the pink bit as the one accent (and the family's
    mark in the tile), green only for ready and playing. Nothing sits on a
    fixed grid: the layout is fluid, the text is real text, the controls are
    real controls. Styling only, by decision.

    The plumbing is the 1.x window's: `backend` (bitcomposer/player/app.py)
    wraps the engine in-process, state is pushed, the compose settings
    become the flags GENERATE runs with (_buildSettingsFlags), the window's
    own settings are saved through backend.saveUi. Sizes are logical pixels;
    Ctrl +/- zooms the whole window, Ctrl 0 resets, and the zoom is kept.
*/
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: root
    visible: false          // shown by Component.onCompleted, at its starting size
    title: root.trackTitle ? root.trackTitle + "  ·  bitComposer" : "bitComposer"
    color: root.bg

    property bool startSettings: false
    property bool startMaster: false
    property bool still: false
    property bool startHidden: false
    property int startTab: -1                           // a screen to open on (--panels write|library|sounds), else the one remembered

    // ── Zoom ──
    property real ui: 1.0
    function setZoom(z) {
        var old = root.ui
        root.ui = Math.max(0.75, Math.min(2.0, Math.round(z * 20) / 20))
        if (root._sized) root.width = Math.min(Math.round(root.width * root.ui / old), root.availW)
        root._save()
    }
    Shortcut { sequences: ["Ctrl+=", "Ctrl++"]; onActivated: root.setZoom(root.ui + 0.1) }
    Shortcut { sequence: "Ctrl+-"; onActivated: root.setZoom(root.ui - 0.1) }
    Shortcut { sequence: "Ctrl+0"; onActivated: root.setZoom(1.0) }
    Shortcut { sequence: "Space"; onActivated: backend.playPause() }
    Shortcut { sequence: "Ctrl+1"; onActivated: root.tab = 0 }
    Shortcut { sequence: "Ctrl+2"; onActivated: root.tab = 1 }
    Shortcut { sequence: "Ctrl+3"; onActivated: root.tab = 2 }
    Shortcut { sequence: "Ctrl+4"; onActivated: root.tab = 3 }

    // ── Size: fit the screen ──
    readonly property real availW: backend.screenAvail[0] > 0 ? backend.screenAvail[0] : Screen.desktopAvailableWidth
    readonly property real availH: backend.screenAvail[1] > 0 ? backend.screenAvail[1] : Screen.desktopAvailableHeight
    readonly property real contentH: header.implicitHeight + popupColumn.implicitHeight + footer.implicitHeight + 48
    readonly property real maxH: Math.max(300, root.availH - 64)
    minimumWidth: Math.min(420, root.availW)
    minimumHeight: Math.min(300, root.maxH)
    width: Math.min(760, root.availW)
    height: root.maxH
    property real savedW: 0
    property real savedH: 0
    property bool _sized: false
    property bool _shown: false
    property double _sizedAt: 0
    function _start() {
        root.width = Math.min(root.savedW > 0 ? root.savedW : Math.round(760 * root.ui), root.availW)
        root.height = root.savedH > 0 ? Math.max(root.minimumHeight, Math.min(root.savedH, root.maxH)) : root.maxH
        root._sizedAt = Date.now()
        if (!root.startHidden) root.visible = true
    }
    function _fitOnce() {
        if (root._sized || !root.visible || root.visibility === Window.Minimized || popupColumn.implicitHeight < 50) return
        root._sized = true
        if (root.savedH <= 0)
            root.height = Math.max(root.minimumHeight, Math.min(root.contentH, root.maxH))
        root._sizedAt = Date.now()
        Qt.callLater(function() { root._shown = true })
    }
    onFrameSwapped: if (!root._sized && !settle.running) settle.start()
    onContentHChanged: if (!root._sized && root.visible) settle.restart()
    onVisibilityChanged: if (!root._sized && root.visibility !== Window.Minimized && root.visibility !== Window.Hidden) settle.restart()
    Timer { id: settle; interval: 150; onTriggered: { root._fitOnce(); if (root._sized) root._shown = true } }
    Timer { interval: 3000; running: true; onTriggered: if (root.visible && root.visibility !== Window.Minimized) root._fitOnce() }
    onMaxHChanged: if (root._sized && root.height > root.maxH) root.height = root.maxH
    onWidthChanged: root._noteSize()
    onHeightChanged: root._noteSize()
    function _noteSize() { if (root._sized && Date.now() - root._sizedAt > 1000) sizeSave.restart() }
    Timer { id: sizeSave; interval: 800; onTriggered: { root.savedW = root.width; root.savedH = root.height; root._save() } }

    // ── The screens ──
    property int tab: 0                                  // 0 PLAY, 1 WRITE, 2 LIBRARY, 3 SOUNDS
    onTabChanged: { if (root.tab !== 1) root.smallAsk = ""; root._save(); flick.contentY = 0 }   // a small vocabulary's warning is asked under WRITE: left, it is taken back
    property bool showSettings: false                    // SET, a panel over the screen
    property bool showMaster: false                      // MIX, the same
    property bool showPacks: false                       // the 1.x name for the library: setting it opens LIBRARY
    onShowPacksChanged: if (root.showPacks) root.tab = 2
    onShowSettingsChanged: if (root.showSettings && root._sized) reveal.show(settingsPanel)
    onShowMasterChanged: if (root.showMaster && root._sized) reveal.show(masterPanel)
    Timer {
        id: reveal
        interval: 40
        property Item target: null
        function show(item) { target = item; restart() }
        onTriggered: {
            if (!target) return
            var top = popupColumn.y + target.y - 8
            var bottom = popupColumn.y + target.y + target.height + 8
            var y = flick.contentY
            if (bottom > y + flick.height) y = bottom - flick.height
            if (top < y) y = top
            y = Math.max(0, Math.min(y, flick.contentHeight - flick.height))
            if (Math.abs(y - flick.contentY) > 1) { revealAnim.to = y; revealAnim.restart() }
        }
    }
    NumberAnimation { id: revealAnim; target: flick; property: "contentY"; duration: 180; easing.type: Easing.OutCubic }

    // ── State, from the engine ──
    property string playbackStatus: backend.state.status || "Stopped"
    property real trackPosition: backend.position
    property real trackDuration: backend.state.duration || 0
    property int trackChannels: backend.state.channels || 0
    property string trackTitle: backend.state.title || ""
    property string trackArtist: backend.state.artist || ""
    property string trackFormat: backend.state.format || ""
    property string trackFile: backend.state.file || ""
    property int trackPatterns: backend.state.patterns || 0
    property bool shuffleOn: !!backend.state.shuffle
    property int currentIndex: backend.state.currentIndex !== undefined ? backend.state.currentIndex : -1
    property var playlistInfo: backend.playlist
    property string trackMessage: backend.state.message || ""
    readonly property var trackDetails: backend.state.details || []      // what MORE opens: the message's lines about this song
    readonly property string trackFactsText: {                          // beside the title: key, tempo and form, or what the module is
        var f = backend.state.facts || []
        if (f.length) return f.join("  ·  ")
        return trackFormat !== "" ? trackFormat.toUpperCase() + " · " + trackChannels + " channels" : ""
    }
    property bool showDetails: false                                     // the deck's MORE
    property bool soundOpen: true                                        // PLAY's sections, open or folded to their heading
    property bool bandOpen: true
    property var songVoices: backend.state.voices || ({})
    property var songDrew: backend.state.drew || ({})
    readonly property string songReadout: {
        var d = songDrew; if (!d || !d.form) return ""
        var parts = []
        if (d.intro && d.intro !== "none") parts.push(d.intro.replace(/_/g, " ") + " intro")
        parts.push(d.form + " form")
        if (d.harmony) parts.push(d.harmony.replace(/_/g, " ") + " harmony")
        if (d.bass) { var b = d.bass.split("/"); parts.push(b[0] + " bass" + (b[1] ? " (" + b[1].replace(/_/g, " ") + ")" : "")) }
        if (d.echo) { if (d.echo === "off") parts.push("no echo"); else { var e = d.echo.split("/"); parts.push(e[0] + " echo" + (e[1] ? ", " + e[1] : "")) } }
        return parts.join("  ·  ")
    }
    function voiceLabel(i) {
        var r = String(layout[i] || ""), v = songVoices || {}
        var key = r === "melody" ? "melody" : r === "openhat" ? "open_hihat" : r
        var name = v[key]
        if (!name) return ""
        return String(name).replace(/^(bit|ffvi|mana|evm|mmx|snes|gen|chip)_/, "").replace(/_/g, " ")
    }
    property real volumeGain: backend.state.volume !== undefined ? backend.state.volume : 1.0
    property real stereoWidth: backend.state.width !== undefined ? backend.state.width : 1.0   // WIDTH: 1.0 the pans as written
    property bool levelOn: backend.state.level !== undefined ? backend.state.level : true      // LEVEL: every song at one common level
    // The loaded song's trim to that level, in words; empty where the level is off or the song has none.
    readonly property string levelTrimText: {
        var t = backend.state.levelTrim
        if (t === undefined || t === null) return ""
        if (Math.abs(t) < 0.05) return "  This song: left as it is."
        return "  This song: turned " + (t < 0 ? "down " : "up ") + Math.abs(t).toFixed(1) + " dB."
    }
    readonly property var levels: backend.levels                   // each channel's level while playing (about 0 to 1), else []
    readonly property bool liveLevels: playbackStatus === "Playing" && levels.length > 0
    function meterCells(ch, cells) {                               // live while playing, the channel's set volume otherwise
        if (liveLevels) return Math.round(cells * Math.min(1, levels[ch] || 0))
        return Math.round(cells * (channelVolumes[ch] || 0) / 64)
    }
    function kitCells(cells) {
        if (!liveLevels) return Math.round(cells * kitBus / 2)
        var top = 0
        for (var k = 0; k < kitChannels.length; k++) top = Math.max(top, levels[kitChannels[k]] || 0)
        return Math.round(cells * Math.min(1, top))
    }
    readonly property real maxGain: backend.maxGain
    property bool generating: !!backend.state.generating
    property bool autoGenerate: !!backend.state.autoGenerate
    property string packOpen: ""
    property string packVoice: ""
    property string packVoicePart: ""
    property string packConfirm: ""
    property string packRenaming: ""
    property string keptConfirm: ""                 // "kept:" and the game whose kept songs FORGET is asking about (a game may have no name)
    readonly property bool importBusy: !!backend.importState.busy
    // An import's stage with nothing to count (unpacking, the vocabularies):
    // its bar steps a cell a second, as an update's does.
    property int _impElapsed: 0
    Timer {
        interval: 1000; repeat: true; running: root.importBusy && !(backend.importState.bar >= 0)
        onRunningChanged: root._impElapsed = 0
        onTriggered: root._impElapsed += 1
    }
    readonly property bool gettingEmulator: backend.updatePurpose === "emulator"
    readonly property var builtinSounds: ["random", "chip", "genesis", "snes", "bit", "ffvi", "mana", "evermore", "megamanx"]   // Classic's
    readonly property var snesSets: ["bit", "ffvi", "mana", "evermore", "megamanx"]
    readonly property var packNames: backend.packs.map(function(p) { return p.name })
    readonly property var soundOptions: builtinSounds.concat(packNames)
    readonly property var partOrder: ["lead", "alt_lead", "harmony", "counter", "arp", "bass"]
    readonly property var kitPieces: ["kick", "snare", "hihat", "tom", "crash", "open_hihat", "rim"]
    function isLibraryPack(name) { return packNames.indexOf(name) >= 0 }
    // The sounds that come with a vocabulary: one of your games' own vocabulary brings that game's samples; your
    // library's brings each song the samples of the game its band is taken from (OWN: the library is counted over
    // every game, and a song from it is one game's song in its band); the default brings none, and plays on
    // bitComposer's own voices.
    readonly property string own: "each-game"           // PLAYED ON's value for "each song its own game's": no pack is named so (a hyphen)
    readonly property bool ownSounds: isOwn()
    // Asked as a function where a setting's change handler builds the flags: a handler can run before the property
    // above has followed the change, and the flags had named bitComposer's set for a library just picked.
    function isOwn() { return settSound === own && settVocabulary === "library" && packNames.length > 0 && !isLibraryPack(own) }
    function soundsWith(vocabulary) {
        if (vocabulary === "library") return packNames.length > 0 ? own : ""
        var n = vocabulary.indexOf("pack:") === 0 ? vocabulary.slice(5) : ""
        return isLibraryPack(n) ? n : ""
    }
    // WRITTEN FROM picked, here or in LIBRARY: PLAYED ON goes to the sounds that come with the vocabulary, so the panel
    // shows what the song will play on. A game's vocabulary lights its game; leaving it puts PLAYED ON back on
    // bitComposer's voices if it was still on that game. PLAYED ON can be changed after, either way.
    function writeFrom(vocabulary) {
        if (vocabulary === root.settVocabulary) return
        var comes = soundsWith(vocabulary), came = soundsWith(root.settVocabulary)
        if (comes !== "") root.settSound = comes
        else if (came !== "" && root.settSound === came) root.settSound = "random"
        root.settVocabulary = vocabulary
    }
    // A card or WRITE FROM IT pressed. A vocabulary with fewer songs behind it than the count asks for (not `ready`) is
    // offered all the same, behind a warning the listener accepts: its card says what to expect and waits for WRITE
    // FROM IT ANYWAY (smallAsk names the card that is asking). Picked once, it stays picked, saved with the settings;
    // picked again after another, it asks again.
    property string smallAsk: ""
    function askWriteFrom(vocabulary) {
        if (vocabulary === root.settVocabulary) { root.smallAsk = ""; return }
        var v = vocabularyOf(vocabulary)
        if (v && !v.ready) { root.smallAsk = vocabulary; return }
        root.smallAsk = ""
        writeFrom(vocabulary)
    }
    function acceptSmall() {
        var vocabulary = root.smallAsk
        root.smallAsk = ""
        if (vocabulary !== "" && vocabularyOf(vocabulary)) writeFrom(vocabulary)
    }
    onPackNamesChanged: {
        if (!root._loading && builtinSounds.indexOf(root.settSound) < 0 && !isLibraryPack(root.settSound) && !root.isOwn()) root.settSound = "random"
        if (root.packOpen !== "" && !isLibraryPack(root.packOpen)) root.packOpen = ""
    }
    // RENAME's SAVE: what used the pack's old name goes with it to the new one. Run here, not in the pack's panel: the
    // packs change inside backend.renamePack and the panel is made anew, so the panel's code after the call found no
    // `root` (a ReferenceError), and by then the handlers above had closed the pack in SOUNDS, PLAYED ON had gone back
    // to random and WRITTEN FROM to the default.
    function renamePackTo(old, n) {
        var used = root.settSound === old, opened = root.packOpen === old, writing = root.settVocabulary === "pack:" + old
        backend.renamePack(old, n)
        if (!isLibraryPack(n)) return                    // refused (the name taken, or not a pack's name): the footer says why
        if (opened) root.packOpen = n
        if (used) root.settSound = n
        if (writing && vocabularyOptions.indexOf("pack:" + n) >= 0) root.settVocabulary = "pack:" + n
    }
    function pickVoice(pack, voice, part) {
        root.packVoice = voice
        root.packVoicePart = part
        backend.previewVoice(pack, voice, part)
    }
    function shortVoice(v) { return v.length > 8 ? v.substring(0, 7) : v }
    function whyText(p, v) {
        var rows = p.why[v] || []
        if (!rows.length) return "no readings kept for it (the pack was not imported here)"
        return rows.map(function(r) { return r[0] + " in " + r[1] + (r[1] === 1 ? " song" : " songs") + " (" + r[2] + " notes)" }).join(", ")
    }
    function movesFor(p, v) { return (p.drums.indexOf(v) >= 0 ? kitPieces : partOrder).concat(["out"]) }
    function packOf(name) { for (var i = 0; i < backend.packs.length; i++) if (backend.packs[i].name === name) return backend.packs[i]; return null }
    function vocabularyOf(name) { for (var i = 0; i < vocabularies.length; i++) if (vocabularies[i].name === name) return vocabularies[i]; return null }
    property int settingsTab: 0  // Classic's options under WRITE: 0=COMPOSE, 1=DRUMS, 2=PARTS
    onSettingsTabChanged: root._save()

    // ── The skin's tokens ──
    readonly property color bg: "#15141a"
    readonly property color panel: "#1d1c24"
    readonly property color dither: "#22212a"
    readonly property color raised: "#2b2a33"
    readonly property color line: "#3a3946"
    readonly property color edge: "#5a5968"
    readonly property color bevelLight: "#8a8898"
    readonly property color bevelDark: "#0a0a0e"
    readonly property color textColor: "#e8e6f0"
    readonly property color text2: "#cfcde0"
    readonly property color dimText: "#a8a6b8"
    readonly property color accentPink: "#ff0055"
    readonly property color pinkLight: "#ff80aa"
    readonly property color pinkDark: "#99003a"
    readonly property color onFill: "#3d2232"      // a toggle that is on: slate warmed by the pink
    readonly property color accentGreen: "#5be37a"
    readonly property color warn: "#ffcc33"
    readonly property string mono: "JetBrains Mono"
    readonly property string pixel: "Silkscreen"
    // the family's lockup keeps its own colours
    // The brand (2026-10-30) is cut from the window's own material: the tile is a bevelled button face holding the
    // grid in slate, and the name is chrome brackets round a pixel BIT in the pink, then Composer in the mono.
    readonly property color brandFace: panel          // the tile's face, as a button's
    readonly property color brandUnlit: raised        // an unlit cell, a step above the face
    readonly property color brandLit: textColor       // a lit cell

    function dbusPlayPause() { backend.playPause() }
    function dbusStop() { backend.stop() }
    function dbusNext() { backend.next() }
    function dbusPrevious() { backend.previous() }
    function dbusToggleShuffle() { backend.toggleShuffle() }
    function dbusSetVolume(gain) { backend.setVolume(Math.max(0, Math.min(maxGain, gain))) }
    function dbusPlayIndex(idx) { backend.playIndex(idx) }

    // ── Mixer ──
    property var layout: backend.state.layout || []
    property var channelVolumes: []
    readonly property int channelCount: layout.length
    readonly property var dryChannels: { var a = []; for (var i = 0; i < layout.length; i++) if (String(layout[i]).indexOf("echo.") !== 0) a.push(i); return a }
    readonly property var echoChannels: { var a = []; for (var i = 0; i < layout.length; i++) if (String(layout[i]).indexOf("echo.") === 0) a.push(i); return a }
    readonly property var echoGroups: { var g = []; for (var i = 0; i < echoChannels.length; i++) { var r = String(layout[echoChannels[i]]).substring(5); if (g.indexOf(r) < 0) g.push(r) } return g }
    property var echoBase: []
    property real echoBus: 1.0
    readonly property var kitRoles: ["kick", "snare", "hihat", "tom", "crash", "openhat"]
    readonly property var kitChannels: { var a = []; for (var i = 0; i < dryChannels.length; i++) if (kitRoles.indexOf(String(layout[dryChannels[i]])) >= 0) a.push(dryChannels[i]); return a }
    readonly property var partChannels: { var a = []; for (var i = 0; i < dryChannels.length; i++) if (kitRoles.indexOf(String(layout[dryChannels[i]])) < 0) a.push(dryChannels[i]); return a }
    property var kitBase: []
    property real kitBus: 1.0
    property bool kitExpanded: false
    function setKitRatio(r) {
        kitBus = Math.max(0, Math.min(2, r))
        for (var k = 0; k < kitChannels.length; k++) {
            var ch = kitChannels[k]
            applyChannelVolume(ch, Math.max(0, Math.min(64, Math.round((kitBase[ch] || 0) * kitBus))))
        }
    }
    function _resetKitRatios() { kitBase = channelVolumes.slice(); kitBus = 1.0 }
    property var echoGroupRatio: ({})
    property bool echoExpanded: false
    readonly property var echoRows: echoChannels.length ? ["bus"].concat(echoExpanded ? echoGroups : []) : []
    readonly property bool _anyVoice: { for (var i = 0; i < dryChannels.length; i++) if (voiceLabel(dryChannels[i])) return true; return false }
    readonly property int mixLabelW: Math.round(110 * root.ui)
    readonly property int mixValueW: Math.round(34 * root.ui)
    function channelLabel(i) {
        var r = String(layout[i] || ""), n = 0
        if (r === "harmony") { for (var k = 0; k <= i; k++) if (layout[k] === "harmony") n++; return "harmony " + n }
        if (r === "openhat") return "open hat"
        if (r.indexOf("echo.") === 0) { for (var k2 = 0; k2 <= i; k2++) if (String(layout[k2]).indexOf("echo.") === 0) n++; return "echo " + n }
        return r
    }
    function channelColor(i) {   // 0 the line, 1 the harmony, 2 the kit
        var r = String(layout[i] || "")
        if (r === "melody" || r === "bass" || r === "arp") return 0
        if (kitRoles.indexOf(r) >= 0 || r.indexOf("drum") === 0) return 2
        return 1
    }
    function echoRatioOf(role) { return role === "bus" ? echoBus : (echoGroupRatio[role] !== undefined ? echoGroupRatio[role] : 1.0) }
    function setEchoRatio(role, r) {
        r = Math.max(0, Math.min(2, r))
        if (role === "bus") echoBus = r
        else { var m = echoGroupRatio; m[role] = r; echoGroupRatio = m; echoGroupRatioChanged() }
        for (var k = 0; k < echoChannels.length; k++) {
            var ch = echoChannels[k], g = echoRatioOf(String(layout[ch]).substring(5))
            applyChannelVolume(ch, Math.max(0, Math.min(64, Math.round((echoBase[ch] || 0) * echoBus * g))))
        }
    }
    function _resetEchoRatios() { echoBase = channelVolumes.slice(); echoBus = 1.0; echoGroupRatio = ({}); echoGroupRatioChanged(); _resetKitRatios() }
    // THE BAND's M and S. A row is its channels (a part's one, the kit's pieces); the backend keeps what is muted and
    // soloed, for the loaded song only, and silences each part's echo with it.
    readonly property var mutedChannels: backend.mutedChannels
    readonly property var soloChannels: backend.soloChannels
    function rowIn(list, chs) { return chs.length > 0 && list.indexOf(chs[0]) >= 0 }
    function rowHeard(chs) { return soloChannels.length > 0 ? rowIn(soloChannels, chs) : !rowIn(mutedChannels, chs) }
    function _rowToggled(list, chs) {
        var on = rowIn(list, chs), out = []
        for (var i = 0; i < list.length; i++) if (chs.indexOf(list[i]) < 0) out.push(list[i])
        return on ? out : out.concat(chs)
    }
    readonly property string bandSummary: {                              // the folded band's line: its parts, and what is silenced out of sight
        var rows = partChannels.length + (kitChannels.length ? 1 : 0), muted = 0, soloed = 0
        for (var i = 0; i < partChannels.length; i++) { if (rowIn(mutedChannels, [partChannels[i]])) muted++; if (rowIn(soloChannels, [partChannels[i]])) soloed++ }
        if (rowIn(mutedChannels, kitChannels)) muted++
        if (rowIn(soloChannels, kitChannels)) soloed++
        return rows + (rows === 1 ? " part" : " parts") + (soloed ? " · " + soloed + " soloed" : muted ? " · " + muted + " muted" : "")
    }
    function toggleMute(chs) { backend.setBand(_rowToggled(mutedChannels, chs), soloChannels) }
    function toggleSolo(chs) { backend.setBand(mutedChannels, _rowToggled(soloChannels, chs)) }
    function applyChannelVolume(channel, value) {
        if (channelVolumes[channel] === value) return
        channelVolumes[channel] = value
        channelVolumesChanged()
        backend.setChannelVolume(channel, value)
    }
    function _applyMasterToFile() {
        if (backend.applyMix()) _resetEchoRatios()
    }
    Connections {
        target: backend
        function onChannelVolumesChanged() { root.channelVolumes = backend.channelVolumes.slice(); root._resetEchoRatios() }
    }

    // ── Folder ──
    function shortDir() { return backend.state.shortDir || "" }
    function keepTrack(idx) { backend.keep(idx) }
    function rescan() { backend.rescan() }
    function openMusicDir() { backend.openFolder() }

    // ── Compose settings ──
    property string settTempo: "random"
    property string settEnergy: "random"
    property string settScale: "random"
    property string settSound: "random"
    property string settGenerator: "bitcomposer"    // GENERATE writes from a vocabulary (phase 6); "classic" is the 1.x generator
    property string settVocabulary: "default"       // what it writes from: the shipped vocabulary, your library, or one of your games
    property int savedRev: 1                        // how the saved settings read: from 1, PLAYED ON names what a game's vocabulary plays on (_load)
    property bool settCarryTheme: true                 // the player's performance (bitcomposer/performance.py): on by default
    property bool settBandReturns: true
    property string settSeed: ""                    // a seed names one song; blank draws one
    property var vocabularies: JSON.parse(backend.vocabularies())     // read again whenever the packs change: an import adds one
    Connections { target: backend; function onPacksChanged() { root.vocabularies = JSON.parse(backend.vocabularies()) } }
    // Every vocabulary here can be written from: a small one (not `ready`) behind its warning (askWriteFrom).
    readonly property var vocabularyOptions: vocabularies.map(function(v) { return v.name })
    onVocabularyOptionsChanged: {
        if (!root._loading && vocabularyOptions.indexOf(root.settVocabulary) < 0) root.settVocabulary = "default"
        if (root.smallAsk !== "" && vocabularyOptions.indexOf(root.smallAsk) < 0) root.smallAsk = ""
    }
    property string settDrumDensity: "random"
    property bool settDrumFills: true
    property string settDrumSwing: "random"
    property string settMelody: "random"
    property string settHarmonyVoicing: "random"
    property string settHarmonyMode: "random"
    property string settBassWeight: "random"
    property string settForm: "random"
    property string settEcho: "random"
    property string settEchoWet: "random"
    property string activePreset: ""
    property bool _applyingPreset: false
    property bool _loading: true
    function _onSettingChanged() {
        if (root._loading) return
        if (!_applyingPreset) activePreset = ""
        backend.setAutoFlags(_buildSettingsFlags().trim())
        root._save()
    }
    onSettGeneratorChanged: _onSettingChanged()
    onSettVocabularyChanged: _onSettingChanged()
    onSettCarryThemeChanged: _onSettingChanged()
    onSettBandReturnsChanged: _onSettingChanged()
    onSettSeedChanged: _onSettingChanged()
    onSettTempoChanged: _onSettingChanged()
    onSettEnergyChanged: _onSettingChanged()
    onSettScaleChanged: _onSettingChanged()
    onSettSoundChanged: _onSettingChanged()
    onSettDrumDensityChanged: _onSettingChanged()
    onSettDrumFillsChanged: _onSettingChanged()
    onSettDrumSwingChanged: _onSettingChanged()
    onSettMelodyChanged: _onSettingChanged()
    onSettHarmonyVoicingChanged: _onSettingChanged()
    onSettHarmonyModeChanged: _onSettingChanged()
    onSettBassWeightChanged: _onSettingChanged()
    onSettFormChanged: _onSettingChanged()
    onSettEchoChanged: _onSettingChanged()
    onSettEchoWetChanged: _onSettingChanged()
    onActivePresetChanged: root._save()

    readonly property var _savedKeys: ["savedRev", "settGenerator", "settVocabulary", "settCarryTheme", "settBandReturns", "settSeed", "settTempo", "settEnergy", "settScale", "settSound", "settDrumDensity", "settDrumFills",
        "settDrumSwing", "settMelody", "settHarmonyVoicing", "settHarmonyMode", "settBassWeight", "settForm",
        "settEcho", "settEchoWet", "activePreset", "settingsTab", "tab", "ui", "savedW", "savedH", "showDetails", "soundOpen", "bandOpen"]
    function _save() {
        if (root._loading) return
        var o = {}
        for (var i = 0; i < _savedKeys.length; i++) o[_savedKeys[i]] = root[_savedKeys[i]]
        backend.saveUi(JSON.stringify(o))
    }
    function _load() {
        var s = backend.loadUi(), gone = false
        if (s) {
            try {
                var o = JSON.parse(s)
                for (var i = 0; i < _savedKeys.length; i++) if (o[_savedKeys[i]] !== undefined) root[_savedKeys[i]] = o[_savedKeys[i]]
                // Settings saved before PLAYED ON said so: a game's vocabulary played on its game's samples with
                // BITCOMPOSER lit. The game is lit instead, so the songs play on what they did.
                if (o.savedRev === undefined && root.settGenerator !== "classic" && soundsWith(root.settVocabulary) !== "" && root.settVocabulary !== "library"
                    && !isLibraryPack(root.settSound))            // (the library's own sounds came later: settings saved with it played on bitComposer's, and stay)
                    root.settSound = soundsWith(root.settVocabulary)
                root.savedRev = 1
                // A game's vocabulary deleted or renamed since (outside the player, or with it closed): the default, as
                // onVocabularyOptionsChanged does while the window is open. Kept, every GENERATE and AUTO failed on it.
                gone = root.settVocabulary !== "default" && vocabularyOptions.indexOf(root.settVocabulary) < 0
                if (gone) root.settVocabulary = "default"
            } catch (e) {}
        }
        root._loading = false
        if (gone) { backend.setAutoFlags(_buildSettingsFlags().trim()); root._save() }   // and saved so, AUTO's flags too
    }

    function applyPreset(name) {
        var presets = {
            "FM DRIVE":     { tempo: "fast",   energy: "intense", scale: "minor",      sound: "genesis", drumDensity: "busy",   fills: true,  swing: "off",   melody: "phrased", voicing: "thin", mode: "stabs",    bass: "heavy",  form: "standard" },
            "GOTHIC":       { tempo: "medium", energy: "normal",  scale: "minor",      sound: "random",  drumDensity: "normal", fills: true,  swing: "off",   melody: "phrased", voicing: "full", mode: "sustain",  bass: "medium", form: "aaba" },
            "BOSS FIGHT":   { tempo: "fast",   energy: "intense", scale: "minor",      sound: "genesis", drumDensity: "busy",   fills: true,  swing: "off",   melody: "phrased", voicing: "full", mode: "rhythmic", bass: "heavy",  form: "standard" },
            "OVERWORLD":    { tempo: "medium", energy: "normal",  scale: "major",      sound: "snes",    drumDensity: "normal", fills: true,  swing: "light", melody: "phrased", voicing: "full", mode: "sustain",  bass: "medium", form: "aaba" },
            "CHILL WAVE":   { tempo: "slow",   energy: "chill",   scale: "pentatonic", sound: "snes",    drumDensity: "sparse", fills: false, swing: "light", melody: "simple",  voicing: "thin", mode: "sustain",  bass: "light",  form: "linear" },
            "DUNGEON":      { tempo: "slow",   energy: "chill",   scale: "minor",      sound: "random",  drumDensity: "sparse", fills: false, swing: "off",   melody: "simple",  voicing: "thin", mode: "sustain",  bass: "medium", form: "rondo" },
            "CREDITS":      { tempo: "slow",   energy: "chill",   scale: "major",      sound: "snes",    drumDensity: "sparse", fills: true,  swing: "light", melody: "phrased", voicing: "full", mode: "sustain",  bass: "light",  form: "aaba" },
            "FIGHT THEME":  { tempo: "fast",   energy: "intense", scale: "pentatonic", sound: "genesis", drumDensity: "busy",   fills: true,  swing: "off",   melody: "phrased", voicing: "thin", mode: "rhythmic", bass: "heavy",  form: "short" },
            "CYBER NOIR":   { tempo: "medium", energy: "normal",  scale: "minor",      sound: "genesis", drumDensity: "normal", fills: true,  swing: "heavy", melody: "simple",  voicing: "thin", mode: "stabs",    bass: "heavy",  form: "rondo" },
            "ANY":          { tempo: "random", energy: "random",  scale: "random",     sound: "random",  drumDensity: "random", fills: true,  swing: "random", melody: "random", voicing: "random", mode: "random", bass: "random", form: "random" }
        }
        var p = presets[name]
        if (!p) return
        root._applyingPreset = true
        root.settTempo = p.tempo
        root.settEnergy = p.energy
        root.settScale = p.scale
        root.settSound = p.sound
        root.settDrumDensity = p.drumDensity
        root.settDrumFills = p.fills
        root.settDrumSwing = p.swing
        root.settMelody = p.melody
        root.settHarmonyVoicing = p.voicing
        root.settHarmonyMode = p.mode
        root.settBassWeight = p.bass
        root.settForm = p.form
        root.activePreset = name
        root._applyingPreset = false
    }

    function _buildSettingsFlags() {
        var flags = ""
        if (settGenerator !== "classic") {                   // the writer: what it writes from, the sounds and the two switches; Classic's options do not apply
            if (settVocabulary !== "default") flags += " --vocabulary " + settVocabulary
            if (isLibraryPack(settSound)) flags += backend.packFlags(settSound)
            else if (isOwn()) flags += ""                                           // your library with no set named: each song on its own game's samples
            else if (soundsWith(settVocabulary) !== "") flags += " --pack bit"     // a game's vocabulary, and your library's, play on their games' samples unless a set is named: BITCOMPOSER names bitComposer's
            flags += settCarryTheme ? " --carry-theme" : " --no-carry-theme"       // the saved switch wins over the performance's default
            flags += settBandReturns ? " --band-returns" : " --no-band-returns"
            if (/^\d{1,9}$/.test(settSeed)) flags += " -s " + settSeed
            return flags
        }
        flags += " --classic"
        if (settTempo !== "random") flags += " --tempo " + settTempo
        if (settEnergy !== "random") flags += " --energy " + settEnergy
        if (settScale !== "random") flags += " --scale " + settScale
        if (builtinSounds.indexOf(settSound) > 0) flags += " --sound " + settSound      // one of your games is the writer's to play on: Classic takes the seed's pick
        if (settDrumDensity !== "random") flags += " --drum-density " + settDrumDensity
        if (!settDrumFills) flags += " --no-fills"
        if (settDrumSwing !== "random") flags += " --swing " + settDrumSwing
        if (settMelody !== "random") flags += " --melody " + settMelody
        if (settHarmonyVoicing !== "random") flags += " --harmony-voicing " + settHarmonyVoicing
        if (settHarmonyMode !== "random") flags += " --harmony-mode " + settHarmonyMode
        if (settBassWeight !== "random") flags += " --bass-weight " + settBassWeight
        if (settForm !== "random") flags += " --form " + settForm
        if (settEcho !== "random") flags += " --echo " + settEcho
        if (settEchoWet !== "random") flags += " --echo-wet " + settEchoWet
        return flags
    }

    function vocabularyLabel(name) { var v = vocabularyOf(name); return v ? v.label : name }
    function soundLabel(name) {
        if (name === "random" || name === "") return "the seed's pick"
        var p = packOf(name); if (p) return p.label
        return { bit: "bitComposer", ffvi: "FFVI", mana: "Mana", evermore: "Evermore", megamanx: "Mega Man X", chip: "chip", genesis: "Genesis", snes: "SNES" }[name] || name
    }
    function settingsSummary() {
        var prefix = ""
        if (autoGenerate)
            prefix = (playbackStatus === "Playing" ? "AUTO: the next song is written when this one ends" : "AUTO: written when playback stops") + "   |   "
        if (settGenerator !== "classic") {
            var parts = ["Written by bitComposer" + (settVocabulary !== "default" ? " from " + vocabularyLabel(settVocabulary) : "")]
            parts.push("on " + (isLibraryPack(settSound) ? soundLabel(settSound) + "'s sounds" : isOwn() ? "each song's own game's sounds" : settVocabulary !== "default" ? "bitComposer's own voices" : "its own sounds"))
            if (settCarryTheme) parts.push("carrying a theme")
            if (settBandReturns) parts.push("the band returning")
            if (/^\d{1,9}$/.test(settSeed)) parts.push("seed " + settSeed)
            return prefix + parts.join(", ")
        }
        if (activePreset && activePreset !== "ANY") return prefix + "Classic: " + activePreset
        var cp = ["Classic"]
        if (settTempo !== "random") cp.push(settTempo)
        if (settEnergy !== "random") cp.push(settEnergy)
        if (settScale !== "random") cp.push(settScale)
        if (settSound !== "random" && !isLibraryPack(settSound)) cp.push(settSound)
        if (settDrumDensity !== "random") cp.push(settDrumDensity + " drums")
        if (!settDrumFills) cp.push("no fills")
        if (settDrumSwing !== "random") cp.push(settDrumSwing + " swing")
        if (settMelody !== "random") cp.push(settMelody + " melody")
        if (settHarmonyVoicing !== "random") cp.push(settHarmonyVoicing + " harmony")
        if (settHarmonyMode !== "random") cp.push(settHarmonyMode)
        if (settBassWeight !== "random") cp.push(settBassWeight + " bass")
        if (settForm !== "random") cp.push(settForm + " form")
        if (settEcho !== "random") cp.push("echo " + settEcho)
        if (settEchoWet !== "random") cp.push(settEchoWet + " echo")
        return prefix + (cp.length > 1 ? cp.join("  ·  ") : "Classic  ·  everything left to chance")
    }

    // The seed as typed: the field applies it on Enter or when it loses focus, and the buttons take no focus, so a seed
    // typed and then WRITE AND PLAY wrote a song drawn at random.
    function _takeSeed() { if (seedField.text !== root.settSeed) root.settSeed = seedField.text }
    function generateTrack() {
        if (root.generating) return
        root._takeSeed()
        backend.generate(_buildSettingsFlags().trim())
    }
    property bool _autoDebounce: false
    Timer { id: autoDebounceTimer; interval: 500; onTriggered: root._autoDebounce = false }
    function toggleAutoGenerate() {
        if (root._autoDebounce) return
        root._autoDebounce = true
        autoDebounceTimer.restart()
        root._takeSeed()
        backend.setAutoGenerate(!root.autoGenerate, _buildSettingsFlags().trim())
    }

    function formatTime(secs) {
        var m = Math.floor(secs / 60)
        var s = Math.floor(secs % 60)
        return String(m).padStart(2, '0') + ":" + String(s).padStart(2, '0')
    }

    Component.onCompleted: {
        root._load()
        if (root.startTab >= 0) root.tab = root.startTab
        root.showSettings = root.startSettings
        root.showMaster = root.startMaster
        root.channelVolumes = backend.channelVolumes.slice()
        root._resetEchoRatios()
        root._start()
    }

    onClosing: function(close) {
        if (backend.trayAvailable) {
            close.accepted = false
            root.hide()
            backend.hiddenToTray()
        }
    }

    // ── The skin's pieces ──

    // A panel: two-pixel edge, a one-pixel bevel inside it, a hard shadow, a dithered fill.
    component Panel: Item {
        id: pnl
        property bool hot: false            // a pink edge
        property bool shadow: true
        property int pad: Math.round(14 * root.ui)
        default property alias content: pnlInner.data
        implicitWidth: Math.round(120 * root.ui)
        implicitHeight: pnlInner.childrenRect.height + 2 * pad + 4 + (shadow ? 6 : 0)
        Rectangle { visible: pnl.shadow; anchors.fill: frame; anchors.leftMargin: 6; anchors.topMargin: 6; color: "#000000" }
        Rectangle {
            id: frame
            anchors.fill: parent
            anchors.rightMargin: pnl.shadow ? 6 : 0
            anchors.bottomMargin: pnl.shadow ? 6 : 0
            color: root.panel
            border.width: 2
            border.color: pnl.hot ? root.accentPink : root.edge
            Dither { anchors.fill: parent; anchors.margins: 2 }
            Rectangle { x: 2; y: 2; width: parent.width - 4; height: 1; color: root.bevelLight }
            Rectangle { x: 2; y: 2; width: 1; height: parent.height - 4; color: root.bevelLight }
            Rectangle { x: 2; y: parent.height - 3; width: parent.width - 4; height: 1; color: root.bevelDark }
            Rectangle { x: parent.width - 3; y: 2; width: 1; height: parent.height - 4; color: root.bevelDark }
            Item { id: pnlInner; x: pnl.pad + 2; y: pnl.pad + 2; width: parent.width - 2 * (pnl.pad + 2) }
        }
    }

    // The 2x2 dither: a 4x4 tile of the panel's second tone, repeated.
    component Dither: Image {
        fillMode: Image.Tile
        smooth: false
        source: "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAYAAACp8Z5+AAAAF0lEQVR42mNQUtT6D8IMMIAhgFMCJgAAeJMLYTBnUoIAAAAASUVORK5CYII="
    }

    // A button: the panel's edge at small size, pressed it drops its label.
    component PButton: Item {
        id: pb
        property string text: ""
        property bool hot: false            // pink fill: the one thing to press
        property bool on: false             // a pressed-in state (a toggle that is on)
        property bool small: false
        property bool enabledLook: true
        property alias font: pbLabel.font
        signal clicked()
        implicitWidth: pbLabel.implicitWidth + Math.round((pb.small ? 16 : 24) * root.ui) + 4
        implicitHeight: Math.round((pb.small ? 24 : 36) * root.ui)
        opacity: enabledLook ? 1 : 0.45
        Rectangle { anchors.fill: face; anchors.leftMargin: 4; anchors.topMargin: 4; color: "#000000"; visible: !pbMouse.pressed }
        Rectangle {
            id: face
            anchors.fill: parent
            anchors.rightMargin: 4
            anchors.bottomMargin: 4
            anchors.leftMargin: pbMouse.pressed ? 2 : 0
            anchors.topMargin: pbMouse.pressed ? 2 : 0
            color: pb.hot ? root.accentPink : (pb.on ? root.onFill : root.raised)
            border.width: 2
            border.color: pb.hot || pb.on ? root.accentPink : (pbMouse.containsMouse ? root.bevelLight : root.edge)
            Rectangle { x: 2; y: 2; width: parent.width - 4; height: 1; color: pb.hot ? root.pinkLight : root.bevelLight; visible: !pbMouse.pressed && !pb.on }
            Rectangle { x: 2; y: 2; width: 1; height: parent.height - 4; color: pb.hot ? root.pinkLight : root.bevelLight; visible: !pbMouse.pressed && !pb.on }
            Rectangle { x: 2; y: parent.height - 3; width: parent.width - 4; height: 1; color: pb.hot ? root.pinkDark : root.bevelDark }
            Rectangle { x: parent.width - 3; y: 2; width: 1; height: parent.height - 4; color: pb.hot ? root.pinkDark : root.bevelDark }
            Text {
                id: pbLabel
                anchors.centerIn: parent
                anchors.verticalCenterOffset: pbMouse.pressed ? 1 : 0
                text: pb.text
                color: pb.hot ? root.bg : root.textColor
                font.family: root.pixel
                font.pixelSize: Math.round((pb.small ? 9 : 11) * root.ui)
                font.letterSpacing: 1
            }
        }
        MouseArea { id: pbMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: pb.clicked() }
    }

    // A sprite: rows of a glyph string, # lit, drawn on a pixel grid, never smoothed.
    component Sprite: Item {
        id: sp
        property var rows: []
        property color tint: root.textColor
        property int px: Math.max(1, Math.round(2 * root.ui))
        implicitWidth: (rows.length ? rows[0].length : 0) * px
        implicitHeight: rows.length * px
        Repeater {
            model: sp.rows.length
            Item {
                required property int index
                readonly property string row: sp.rows[index]
                y: index * sp.px
                Repeater {
                    model: row.length
                    Rectangle {
                        required property int index
                        x: index * sp.px
                        width: sp.px; height: sp.px
                        color: row.charAt(index) === "#" ? sp.tint : (row.charAt(index) === "P" ? root.accentPink : "transparent")
                    }
                }
            }
        }
    }
    readonly property var glyphs: ({
        play:    ["#.....", "##....", "###...", "####..", "###...", "##....", "#....."],
        pause:   ["##.##", "##.##", "##.##", "##.##", "##.##", "##.##", "##.##"],
        stop:    ["#####", "#####", "#####", "#####", "#####"],
        open:    ["#######", ".#####.", "..###..", "...#..."],
        shut:    ["#...", "##..", "###.", "####", "###.", "##..", "#..."],
        prev:    ["#...#.#", "#..##.#", "#.#####", "######.", "#.#####", "#..##.#", "#...#.#"],
        next:    ["#.#...#", "#.##..#", "#####.#", ".######", "#####.#", "#.##..#", "#.#...#"],
        shuffle: ["##...##", "..#.#..", "...#...", "..#.#..", "##...##"],
        kept:    ["#####", "#...#", "#.#.#", "#...#", "#####"],
        dot:     ["#####", "#...#", "#.#.#", "#...#", "#####"],
        cursor:  ["#.........", "##........", "###.......", "####......", "#####.....", "#####P....", "####......", "##.##.....", "...##.....", "....##...."]
    })

    // The family's lockup: the bit tile drawn like one of the window's buttons (a bevelled frame on the panel face,
    // the 5x5 grid in slate, bitComposer's level bars, the pink bit top-right) and the name as chrome brackets
    // round a pixel BIT in the pink, then Composer in the mono. The brackets are bevelLight and edge, flat: a label
    // has no drop shadow here. The pixel face is crisp at multiples of 8px, so BIT snaps to one.
    component Lockup: RowLayout {
        spacing: Math.round(10 * root.ui)
        Rectangle {
            id: tile
            readonly property int cell: Math.max(3, Math.round(5 * root.ui))
            Layout.preferredWidth: cell * 5 + 4 + Math.round(12 * root.ui)
            Layout.preferredHeight: Layout.preferredWidth
            radius: Math.max(1, Math.round(1 * root.ui))
            color: root.bevelLight                                   // the bevel: light top and left
            Rectangle { x: 1; y: 1; width: parent.width - 1; height: parent.height - 1; radius: tile.radius; color: root.bevelDark }   // dark bottom and right
            Rectangle { x: 1; y: 1; width: parent.width - 2; height: parent.height - 2; radius: tile.radius; color: root.brandFace }
            Grid {
                anchors.centerIn: parent
                columns: 5
                spacing: 1
                Repeater {
                    model: ["....P", "..#.#", ".##.#", "#####", "#####"].join("")
                    Rectangle {
                        required property string modelData
                        width: tile.cell; height: tile.cell
                        color: modelData === "#" ? root.brandLit : modelData === "P" ? root.accentPink : root.brandUnlit
                    }
                }
            }
        }
        Row {
            spacing: 0
            Text { id: lockupBracket; text: "["; color: root.bevelLight; font.family: root.mono; font.weight: Font.Bold; font.pixelSize: Math.round(16 * root.ui) }
            Text { text: "BIT"; color: root.accentPink; font.family: root.pixel; font.weight: Font.Bold; anchors.baseline: lockupBracket.baseline
                   font.pixelSize: Math.max(8, Math.round(16 * root.ui / 8) * 8) }
            Text { text: "]"; color: root.edge; font.family: root.mono; font.weight: Font.Bold; font.pixelSize: lockupBracket.font.pixelSize; anchors.baseline: lockupBracket.baseline }
            Text { text: "Composer"; color: root.textColor; font.family: root.mono; font.weight: Font.DemiBold; font.pixelSize: lockupBracket.font.pixelSize; anchors.baseline: lockupBracket.baseline }
        }
    }

    // A label in the pixel face.
    component PxLabel: Text {
        color: root.dimText
        font.family: root.pixel
        font.pixelSize: Math.round(9 * root.ui)
        font.letterSpacing: 1
    }
    // A sentence in the mono face.
    component Body: Text {
        color: root.text2
        font.family: root.mono
        font.pixelSize: Math.round(11 * root.ui)
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }

    // A row of choices: label on the left, buttons that wrap.
    component OptionRow: RowLayout {
        id: optRow
        property string label: ""
        property var options: []
        property var labels: ({})           // option -> what the button says (else the option, upper case)
        property string value: ""
        signal picked(string choice)
        Layout.fillWidth: true
        spacing: Math.round(10 * root.ui)
        PxLabel {
            Layout.preferredWidth: Math.round(72 * root.ui)
            Layout.alignment: Qt.AlignTop
            topPadding: Math.round(7 * root.ui)
            text: optRow.label
        }
        Flow {
            Layout.fillWidth: true
            spacing: Math.round(6 * root.ui)
            Repeater {
                model: optRow.options
                PButton {
                    required property string modelData
                    small: true
                    text: (optRow.labels[modelData] || modelData).toUpperCase()
                    on: optRow.value === modelData
                    onClicked: optRow.picked(modelData)
                }
            }
        }
    }

    // A small lit square: THE BAND's M and S, the deck's MORE.
    component Tog: Rectangle {
        id: tg
        property string text: ""
        property bool on: false
        property color tint: root.accentPink
        signal clicked()
        implicitWidth: Math.max(Math.round(18 * root.ui), tgLabel.implicitWidth + Math.round(10 * root.ui))
        implicitHeight: Math.round(14 * root.ui)
        color: tg.on ? tg.tint : root.raised
        border.width: 1
        border.color: tg.on ? tg.tint : (tgMouse.containsMouse ? root.bevelLight : root.edge)
        Text { id: tgLabel; anchors.centerIn: parent; text: tg.text; color: tg.on ? root.bg : (tgMouse.containsMouse ? root.textColor : root.dimText); font.family: root.mono; font.bold: true; font.pixelSize: Math.round(9 * root.ui) }
        MouseArea { id: tgMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: tg.clicked() }
    }

    // The position as a strip of blocks over the song; a click seeks.
    component PosStrip: Item {
        implicitHeight: Math.round(16 * root.ui)
        Rectangle { anchors.fill: parent; color: root.bg; border.width: 2; border.color: root.line }
        Row {
            id: psCells
            anchors.fill: parent
            anchors.margins: 4
            spacing: 2
            readonly property int cells: Math.max(8, Math.floor((width + 2) / (Math.round(8 * root.ui) + 2)))
            readonly property int lit: root.trackDuration > 0 ? Math.round(cells * Math.min(1, root.trackPosition / root.trackDuration)) : 0
            Repeater {
                model: psCells.cells
                Rectangle {
                    required property int index
                    width: (psCells.width - (psCells.cells - 1) * 2) / psCells.cells
                    height: psCells.height
                    color: index < psCells.lit ? root.accentPink : root.raised
                    Rectangle { x: 1; y: 1; width: parent.width - 2; height: 1; color: Qt.rgba(1, 1, 1, index < psCells.lit ? 0.35 : 0.08) }
                }
            }
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: root.trackDuration > 0 ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: function(mouse) { if (root.trackDuration > 0) backend.seek(Math.max(0, Math.min(1, mouse.x / width)) * root.trackDuration) }
        }
    }

    // A segmented meter: `on` of `cells` lit, stepped, never smooth.
    component Meter: Row {
        id: mt
        property int cells: 10
        property int on: 0
        property color tint: root.accentPink
        property int cellW: Math.round(10 * root.ui)
        spacing: 2
        height: Math.round(12 * root.ui)
        Repeater {
            model: mt.cells
            Rectangle {
                required property int index
                width: mt.cellW; height: mt.height
                color: index < mt.on ? mt.tint : root.raised
                Rectangle { x: 1; y: 1; width: parent.width - 2; height: 1; color: Qt.rgba(1, 1, 1, index < mt.on ? 0.35 : 0.08) }
            }
        }
    }

    // A fader: value 0..1, a pixel handle, live on drag.
    component Fader: Item {
        id: fader
        property real ratio: 0
        property color accent: root.accentPink
        property bool centreMark: false
        signal moved(real ratio)
        Layout.fillWidth: true
        implicitHeight: Math.round(18 * root.ui)
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width; height: Math.round(6 * root.ui)
            color: root.bg; border.width: 2; border.color: root.line
        }
        Rectangle {
            visible: fader.centreMark
            x: parent.width / 2; width: 2; height: Math.round(12 * root.ui)
            anchors.verticalCenter: parent.verticalCenter
            color: root.edge
        }
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            x: 2
            width: Math.max(0, (parent.width - 4) * Math.max(0, Math.min(1, fader.ratio))); height: Math.round(6 * root.ui) - 4
            color: fader.accent
        }
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            x: parent.width * Math.max(0, Math.min(1, fader.ratio)) - width / 2
            width: Math.round(10 * root.ui); height: Math.round(16 * root.ui)
            color: faderMouse.pressed ? root.line : root.raised
            border.width: 2; border.color: faderMouse.containsMouse || faderMouse.pressed ? fader.accent : root.edge
        }
        MouseArea {
            id: faderMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            preventStealing: true
            onPressed: function(mouse) { fader.moved(Math.max(0, Math.min(1, mouse.x / width))) }
            onPositionChanged: function(mouse) { if (pressed) fader.moved(Math.max(0, Math.min(1, mouse.x / width))) }
        }
    }

    // A pack's part (or its kit, or what is left out): its voices as buttons, each heard and picked with a click.
    component VoiceRow: RowLayout {
        id: voiceRow
        property string label: ""
        property string pack: ""
        property var items: []
        Layout.fillWidth: true
        spacing: Math.round(10 * root.ui)
        PxLabel {
            Layout.preferredWidth: Math.round(72 * root.ui)
            Layout.alignment: Qt.AlignTop
            topPadding: Math.round(7 * root.ui)
            text: voiceRow.label
        }
        Flow {
            Layout.fillWidth: true
            spacing: Math.round(6 * root.ui)
            Repeater {
                model: voiceRow.items
                PButton {
                    required property var modelData
                    small: true
                    text: modelData.text.toUpperCase()
                    on: root.packVoice === modelData.voice && root.packVoicePart === modelData.part
                    onClicked: root.pickVoice(voiceRow.pack, modelData.voice, modelData.part)
                }
            }
        }
    }

    // A screen's heading: a pixel label with a rule after it.
    component Heading: RowLayout {
        id: hd
        property string text: ""
        property string aside: ""
        property bool foldable: false       // a section that opens and closes on a click anywhere along its heading
        property bool open: true
        signal toggled()
        Layout.fillWidth: true
        spacing: Math.round(10 * root.ui)
        Sprite { visible: hd.foldable; rows: root.glyphs[hd.open ? "open" : "shut"]; tint: hdHover.hovered ? root.textColor : root.dimText; px: Math.max(1, Math.round(1.5 * root.ui)) }
        PxLabel { text: hd.text; color: hd.foldable && hdHover.hovered ? root.textColor : root.dimText; font.pixelSize: Math.round(10 * root.ui) }
        Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 2; color: root.line }
        Text { visible: hd.aside !== ""; text: hd.aside; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui) }
        HoverHandler { id: hdHover; enabled: hd.foldable; cursorShape: Qt.PointingHandCursor }
        TapHandler { enabled: hd.foldable; onTapped: hd.toggled() }
    }

    // ── The window ──
    ColumnLayout {
        anchors.fill: parent
        spacing: 0
        opacity: root._shown ? 1 : 0       // laid out, not seen, until the window has its size

        // ── Header: the lockup, the four screens, SET and MIX, the version ──
        Rectangle {
            id: header
            Layout.fillWidth: true
            implicitHeight: headerRow.implicitHeight + Math.round(20 * root.ui)
            color: root.panel
            Dither { anchors.fill: parent }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 2; color: root.line }
            RowLayout {
                id: headerRow
                anchors.fill: parent
                anchors.leftMargin: Math.round(16 * root.ui)
                anchors.rightMargin: Math.round(16 * root.ui)
                spacing: Math.round((backend.updateVersion !== "" ? 12 : 16) * root.ui)    // closer with UPDATE in it: see there
                Lockup {}
                Flow {
                    objectName: "tabs"
                    Layout.fillWidth: true
                    spacing: Math.round(8 * root.ui)
                    Repeater {
                        model: ["PLAY", "WRITE", "LIBRARY", "SOUNDS"]
                        PButton {
                            required property string modelData
                            required property int index
                            text: modelData
                            hot: root.tab === index
                            onClicked: root.tab = index
                        }
                    }
                }
                // UPDATE takes the version's room, names no version (the footer says which is out, and its screen which
                // it goes to) and keeps its word while the update runs (dimmed; its screen shows the progress), and the
                // header's items stand closer while it shows. With the version beside it and named on it, the header had
                // no room for the four screens at the window's starting width, and they wrapped to two rows.
                PButton {
                    objectName: "updateButton"
                    visible: backend.updateVersion !== ""
                    small: true
                    text: "UPDATE"
                    hot: !backend.updating
                    enabledLook: !backend.updating
                    onClicked: backend.applyUpdate()
                }
                PButton { small: true; text: "MIX"; on: root.showMaster; onClicked: root.showMaster = !root.showMaster }
                PButton { small: true; text: "SET"; on: root.showSettings; onClicked: root.showSettings = !root.showSettings }
                Text { visible: backend.updateVersion === ""; text: "v" + backend.version; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(9 * root.ui) }
            }
        }

        // ── The screen, scrolling when it does not fit ──
        Flickable {
            id: flick
            objectName: "scroll"
            Layout.fillWidth: true
            Layout.fillHeight: true
            readonly property bool needBar: contentHeight > height + 1
            contentWidth: width
            contentHeight: popupColumn.implicitHeight + Math.round(32 * root.ui)
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {
                id: vbar
                policy: flick.needBar ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                width: Math.round(10 * root.ui)
                contentItem: Rectangle { color: vbar.pressed ? root.accentPink : root.edge }
                background: Rectangle { color: root.bg }
            }

            ColumnLayout {
                id: popupColumn
                x: Math.round(16 * root.ui)
                y: Math.round(16 * root.ui)
                width: flick.width - vbar.width - Math.round(32 * root.ui)
                spacing: Math.round(16 * root.ui)

                // ── SET: the player, not the songs ──
                Panel {
                    id: settingsPanel
                    objectName: "settingsPanel"
                    Layout.fillWidth: true
                    visible: root.showSettings
                    ColumnLayout {
                        width: parent.width
                        spacing: Math.round(10 * root.ui)
                        Heading { text: "SET: THE PLAYER"; aside: "Ctrl +/- zooms the window, Ctrl 0 resets, Ctrl 1-4 pick a screen" }
                        // Level: the songs in a folder do not sit at one level (a written song's parts take theirs from its
                        // token's game song, and the game's own songs span fifteen decibels), so the player measures each
                        // song once and trims it at playback, beside GAIN; no file is changed (player/level.py).
                        OptionRow {
                            objectName: "levelRow"
                            label: "LEVEL"; options: ["on", "off"]; value: root.levelOn ? "on" : "off"
                            onPicked: function(c) { if ((c === "on") !== root.levelOn) backend.setLevel(c === "on") }
                        }
                        Body {
                            objectName: "levelBody"
                            text: (root.levelOn ? "Every song plays at one level, so a quiet song and a loud one sit side by side; GAIN sets how loud that is. The files are not changed."
                                                : "Each song plays at the level it was written at.") + root.levelTrimText
                        }
                        OptionRow {
                            visible: backend.autostartSupported
                            label: "LOGIN"; options: ["on", "off"]; value: backend.autostart ? "on" : "off"
                            onPicked: function(c) { if ((c === "on") !== backend.autostart) backend.setAutostart(c === "on") }
                        }
                        Body {
                            text: !backend.autostartSupported
                                ? "Start at login works from an installed copy (pipx or the installer), not from a checkout."
                                : backend.trayAvailable
                                ? "Start bitComposer when you log in: in the tray, not playing, so the media keys and the tray menu are there from the first minute."
                                : "Start bitComposer when you log in, in the background and not playing: the media keys work from the first minute."
                        }
                        OptionRow {
                            objectName: "trayNoteRow"
                            visible: backend.trayAvailable
                            label: "TRAY NOTE"; options: ["on", "off"]; value: backend.trayNote ? "on" : "off"
                            onPicked: function(c) { if ((c === "on") !== backend.trayNote) backend.setTrayNote(c === "on") }
                        }
                        Body {
                            visible: backend.trayAvailable
                            text: "Closing the window to the tray says so in a notification: whether the music plays on, and that Quit is in the tray's menu. Where the desktop shows no notifications, the footer says it."
                        }
                        OptionRow {
                            label: "UPDATES"; options: ["on", "off"]; value: backend.checkUpdates ? "on" : "off"
                            onPicked: function(c) { if ((c === "on") !== backend.checkUpdates) backend.setCheckUpdates(c === "on") }
                        }
                        Body { text: "At start the player asks GitHub's releases list whether a newer version exists, for the UPDATE button; nothing else is sent." }
                        Body {
                            objectName: "updateError"
                            visible: backend.checkUpdates && backend.updateError !== ""
                            color: root.warn
                            text: "Could not check for updates (" + backend.updateError + ")."
                        }
                        OptionRow {
                            visible: backend.checkUpdates
                            label: "CANDIDATES"; options: ["on", "off"]; value: backend.prereleases ? "on" : "off"
                            onPicked: function(c) { if ((c === "on") !== backend.prereleases) backend.setPrereleases(c === "on") }
                        }
                        Body { visible: backend.checkUpdates; text: "On: UPDATE offers release candidates too, the next version before it is out, for trying it." }
                        Body {
                            text: "Media keys: " + (backend.mediaKeys ? backend.mediaKeys : "not available here") + ".  "
                                + (backend.trayAvailable ? "Closing the window keeps the music going in the tray; quit from the tray menu."
                                                         : "Closing the window quits: this desktop has no system tray to keep it in.")
                        }
                        RowLayout { Layout.fillWidth: true; Item { Layout.fillWidth: true } PButton { small: true; text: "CLOSE"; onClicked: root.showSettings = false } }
                    }
                }

                // ── MIX: the channels of the song playing ──
                Panel {
                    id: masterPanel
                    objectName: "masterPanel"
                    Layout.fillWidth: true
                    visible: root.showMaster
                    ColumnLayout {
                        width: parent.width
                        spacing: Math.round(8 * root.ui)
                        Heading { text: "MIX: THE CHANNELS"; aside: root.channelCount ? root.channelCount + " channels" : "nothing loaded" }
                        Component {
                            id: channelRow
                            RowLayout {
                                required property int modelData
                                readonly property int ch: modelData
                                readonly property string voice: root.voiceLabel(ch)
                                readonly property color tint: root.channelColor(ch) === 2 ? root.text2 : root.accentPink
                                Layout.fillWidth: true
                                spacing: Math.round(8 * root.ui)
                                Column {
                                    Layout.preferredWidth: root.mixLabelW
                                    spacing: 0
                                    Text { width: parent.width; text: root.channelLabel(ch); color: root.textColor; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); horizontalAlignment: Text.AlignRight; elide: Text.ElideLeft }
                                    Text { width: parent.width; visible: voice !== ""; text: voice; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(9 * root.ui); horizontalAlignment: Text.AlignRight; elide: Text.ElideLeft }
                                }
                                Fader {
                                    ratio: (root.channelVolumes[ch] || 0) / 64
                                    accent: tint
                                    onMoved: function(r) { root.applyChannelVolume(ch, Math.round(r * 64)) }
                                }
                                Text { Layout.preferredWidth: root.mixValueW; text: root.channelVolumes[ch] !== undefined ? root.channelVolumes[ch] : ""; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); horizontalAlignment: Text.AlignRight }
                            }
                        }
                        Repeater { model: root.partChannels; delegate: channelRow }
                        RowLayout {
                            visible: root.kitChannels.length > 0
                            Layout.fillWidth: true
                            spacing: Math.round(8 * root.ui)
                            Text {
                                Layout.preferredWidth: root.mixLabelW
                                horizontalAlignment: Text.AlignRight
                                text: (root.kitExpanded ? "▾ " : "▸ ") + "the kit"
                                color: root.textColor; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui)
                                MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.kitExpanded = !root.kitExpanded }
                            }
                            Fader { ratio: root.kitBus / 2; accent: root.text2; centreMark: true; onMoved: function(r) { root.setKitRatio(Math.round(r * 2 * 20) / 20) } }
                            Text { Layout.preferredWidth: root.mixValueW; text: Math.round(root.kitBus * 100) + "%"; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); horizontalAlignment: Text.AlignRight }
                        }
                        Repeater { model: root.kitExpanded ? root.kitChannels : []; delegate: channelRow }
                        Repeater {
                            model: root.echoRows
                            delegate: RowLayout {
                                required property string modelData
                                readonly property bool isBus: modelData === "bus"
                                readonly property real ratio: root.echoRatioOf(modelData)
                                Layout.fillWidth: true
                                spacing: Math.round(8 * root.ui)
                                Text {
                                    Layout.preferredWidth: root.mixLabelW
                                    horizontalAlignment: Text.AlignRight
                                    text: isBus ? ((root.echoExpanded ? "▾ " : "▸ ") + "the echo") : ("echo of the " + modelData)
                                    color: isBus ? root.textColor : root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui)
                                    MouseArea { anchors.fill: parent; enabled: isBus; cursorShape: isBus ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: root.echoExpanded = !root.echoExpanded }
                                }
                                Fader { ratio: parent.ratio / 2; accent: root.text2; centreMark: true; onMoved: function(r) { root.setEchoRatio(modelData, Math.round(r * 2 * 20) / 20) } }
                                Text { Layout.preferredWidth: root.mixValueW; text: Math.round(parent.ratio * 100) + "%"; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); horizontalAlignment: Text.AlignRight }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Math.round(8 * root.ui)
                            Body { text: "The faders change the song playing; APPLY writes them into its file, so it plays this way from now on." }
                            PButton { visible: root.channelCount > 0; small: true; text: "APPLY TO THE FILE"; onClicked: root._applyMasterToFile() }
                            PButton { small: true; text: "CLOSE"; onClicked: root.showMaster = false }
                        }
                    }
                }

                // ══ PLAY ══
                ColumnLayout {
                    id: playColumn
                    visible: root.tab === 0
                    Layout.fillWidth: true
                    spacing: Math.round(16 * root.ui)

                    // The deck: the song playing, where it is in it and the transport, in one panel. The title's line carries
                    // the song's key, tempo and form; what else its message says opens with MORE.
                    Panel {
                        objectName: "deck"
                        Layout.fillWidth: true
                        pad: Math.round(12 * root.ui)
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(10 * root.ui)
                            RowLayout {
                                id: deckTitleRow
                                Layout.fillWidth: true
                                spacing: Math.round(10 * root.ui)
                                Sprite {
                                    id: deckGlyph
                                    visible: root.trackTitle !== ""
                                    rows: root.glyphs[root.playbackStatus === "Playing" ? "play" : root.playbackStatus === "Paused" ? "pause" : "stop"]
                                    tint: root.playbackStatus === "Playing" ? root.accentGreen : root.dimText
                                }
                                Text {
                                    objectName: "deckTitle"
                                    // the title takes the room it needs before the facts take any
                                    Layout.preferredWidth: Math.min(implicitWidth, Math.max(Math.round(80 * root.ui), deckTitleRow.width - deckGlyph.width - deckTime.width - deckMore.width - 4 * deckTitleRow.spacing))
                                    text: root.trackTitle || "Press GENERATE for a song"
                                    color: root.trackTitle ? root.textColor : root.dimText
                                    font.family: root.pixel; font.bold: true; font.pixelSize: Math.round(14 * root.ui); font.letterSpacing: 1
                                    elide: Text.ElideRight
                                }
                                Text {
                                    objectName: "deckFacts"
                                    Layout.fillWidth: true
                                    Layout.minimumWidth: 0
                                    text: root.trackFactsText
                                    color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui)
                                    elide: Text.ElideRight
                                }
                                Text { id: deckTime; visible: root.trackDuration > 0; text: root.formatTime(root.trackPosition) + " / " + root.formatTime(root.trackDuration); color: root.text2; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui) }
                                Tog { id: deckMore; objectName: "deckMore"; visible: root.trackTitle !== ""; text: root.showDetails ? "LESS" : "MORE"; on: root.showDetails; onClicked: { root.showDetails = !root.showDetails; root._save() } }
                            }
                            // The position sits between the transport and GENERATE while the row has room for it, and
                            // over the buttons, the panel wide, when it has not.
                            PosStrip { visible: !deckFlow.wide; Layout.fillWidth: true }
                            Flow {
                                id: deckFlow
                                Layout.fillWidth: true
                                spacing: Math.round(8 * root.ui)
                                readonly property real stripW: Math.floor(width - prevB.width - playB.width - stopB.width - nextB.width - shuffleB.width - (keepB.visible ? keepB.width + spacing : 0) - autoB.width - generateButton.width - 7 * spacing) - 1
                                readonly property bool wide: stripW >= Math.round(160 * root.ui)
                                PButton { id: prevB; text: ""; implicitWidth: Math.round(44 * root.ui); onClicked: root.dbusPrevious(); Sprite { anchors.centerIn: parent; anchors.horizontalCenterOffset: -2; anchors.verticalCenterOffset: -2; rows: root.glyphs.prev } }
                                PButton { id: playB; text: ""; implicitWidth: Math.round(60 * root.ui); onClicked: root.dbusPlayPause(); Sprite { anchors.centerIn: parent; anchors.horizontalCenterOffset: -2; anchors.verticalCenterOffset: -2; rows: root.glyphs[root.playbackStatus === "Playing" ? "pause" : "play"]; tint: root.playbackStatus === "Playing" ? root.accentGreen : root.textColor } }
                                PButton { id: stopB; text: ""; implicitWidth: Math.round(44 * root.ui); onClicked: root.dbusStop(); Sprite { anchors.centerIn: parent; anchors.horizontalCenterOffset: -2; anchors.verticalCenterOffset: -2; rows: root.glyphs.stop } }
                                PButton { id: nextB; text: ""; implicitWidth: Math.round(44 * root.ui); onClicked: root.dbusNext(); Sprite { anchors.centerIn: parent; anchors.horizontalCenterOffset: -2; anchors.verticalCenterOffset: -2; rows: root.glyphs.next } }
                                PButton { id: shuffleB; text: ""; implicitWidth: Math.round(44 * root.ui); on: root.shuffleOn; onClicked: root.dbusToggleShuffle(); Sprite { anchors.centerIn: parent; anchors.horizontalCenterOffset: -2; anchors.verticalCenterOffset: -2; rows: root.glyphs.shuffle; tint: root.shuffleOn ? root.accentPink : root.textColor } }
                                Item {
                                    visible: deckFlow.wide
                                    width: Math.max(0, deckFlow.stripW)
                                    height: prevB.height
                                    PosStrip { objectName: "deckPosition"; anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; anchors.verticalCenterOffset: -2 }
                                }
                                PButton {
                                    id: keepB
                                    visible: root.currentIndex >= 0 && root.currentIndex < root.playlistInfo.length && !!root.playlistInfo[root.currentIndex].auto
                                    text: "KEEP"
                                    onClicked: root.keepTrack(root.currentIndex)
                                }
                                PButton { id: autoB; text: root.autoGenerate ? "AUTO: ON" : "AUTO"; on: root.autoGenerate; onClicked: root.toggleAutoGenerate() }
                                PButton {
                                    id: generateButton
                                    objectName: "generate"
                                    text: root.generating ? "WRITING…" : "GENERATE"
                                    hot: !root.generating
                                    enabledLook: !root.generating
                                    font.pixelSize: Math.round(12 * root.ui)
                                    font.bold: true
                                    onClicked: root.generateTrack()
                                }
                            }
                            ColumnLayout {
                                objectName: "deckDetails"
                                visible: root.showDetails && root.trackTitle !== ""
                                Layout.fillWidth: true
                                spacing: Math.round(4 * root.ui)
                                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 1; color: root.line }
                                Repeater {
                                    model: root.trackDetails
                                    Body { required property var modelData; text: modelData; color: root.dimText }
                                }
                                Body { visible: root.songReadout !== ""; text: root.songReadout; color: root.dimText }
                                Body { visible: root.trackArtist !== "" && root.trackArtist !== "bitComposer"; text: "by " + root.trackArtist; color: root.dimText }
                                Body { visible: root.trackFormat !== ""; text: root.trackFormat.toUpperCase() + " · " + root.trackChannels + " channels · " + root.trackPatterns + " patterns"; color: root.dimText; font.pixelSize: Math.round(10 * root.ui) }
                            }
                        }
                    }
                    Body { text: root.settingsSummary(); color: root.dimText; font.pixelSize: Math.round(10 * root.ui) }

                    Heading {
                        objectName: "soundHeading"
                        text: "GAIN & WIDTH"
                        foldable: true
                        open: root.soundOpen
                        aside: root.soundOpen ? "" : "gain " + Math.round(root.volumeGain * 100) + "% · width " + Math.round(root.stereoWidth * 100) + "%"
                        onToggled: { root.soundOpen = !root.soundOpen; root._save() }
                    }
                    // Gain.
                    RowLayout {
                        visible: root.soundOpen
                        Layout.fillWidth: true
                        spacing: Math.round(10 * root.ui)
                        PxLabel { text: "GAIN"; Layout.preferredWidth: Math.round(72 * root.ui) }
                        Fader {
                            ratio: root.volumeGain / root.maxGain
                            accent: root.volumeGain > 1.0 ? root.warn : root.accentPink
                            centreMark: false
                            onMoved: function(r) { var g = Math.round(r * root.maxGain * 20) / 20; if (Math.abs(g - 1.0) < 0.06) g = 1.0; root.dbusSetVolume(g) }
                        }
                        Text {
                            Layout.preferredWidth: Math.round(44 * root.ui)
                            text: Math.round(root.volumeGain * 100) + "%"
                            color: root.volumeGain > 1.0 ? root.warn : root.textColor
                            font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); horizontalAlignment: Text.AlignRight
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: root.dbusSetVolume(1.0) }
                        }
                    }

                    // Width: libopenmpt's stereo separation at playback. 100 % plays each voice where its song puts it (a
                    // written song's voices sit where its token's FFVI song put them, round 84), less pulls every pan toward
                    // centre; the SNES pans by amplitude for a television, and a lead held at 0.25 all song sits far out on headphones.
                    RowLayout {
                        visible: root.soundOpen
                        Layout.fillWidth: true
                        spacing: Math.round(10 * root.ui)
                        PxLabel { text: "WIDTH"; Layout.preferredWidth: Math.round(72 * root.ui) }
                        Fader {
                            ratio: root.stereoWidth
                            accent: root.accentPink
                            centreMark: false
                            onMoved: function(r) { backend.setWidth(Math.round(r * 20) / 20) }
                        }
                        Text {
                            Layout.preferredWidth: Math.round(44 * root.ui)
                            text: Math.round(root.stereoWidth * 100) + "%"
                            color: root.textColor
                            font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); horizontalAlignment: Text.AlignRight
                            MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: backend.setWidth(1.0) }
                        }
                    }
                    RowLayout {
                        visible: root.soundOpen
                        Layout.fillWidth: true
                        spacing: Math.round(8 * root.ui)
                        Item { Layout.preferredWidth: Math.round(72 * root.ui) }
                        PButton { small: true; text: "SPEAKERS"; on: root.stereoWidth > 0.99; onClicked: backend.setWidth(1.0) }
                        PButton { small: true; text: "HEADPHONES"; on: Math.abs(root.stereoWidth - 0.6) < 0.01; onClicked: backend.setWidth(0.6) }
                        Body { text: root.stereoWidth > 0.99 ? "each voice where its song puts it" : "every pan pulled toward centre by " + Math.round((1 - root.stereoWidth) * 100) + "%"; color: root.dimText; font.pixelSize: Math.round(10 * root.ui) }
                    }

                    // The band, as the file names its channels.
                    Panel {
                        Layout.fillWidth: true
                        shadow: false
                        visible: root.partChannels.length > 0
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            Heading {
                                objectName: "bandHeading"
                                text: "THE BAND"
                                foldable: true
                                open: root.bandOpen
                                aside: !root.bandOpen ? root.bandSummary
                                     : backend.bandEchoOff ? "an older file: its echo is off while a part is silenced"
                                     : root.liveLevels ? "what each channel plays, as it plays; M mutes, S solos" : "each channel's volume; MIX changes them"
                                onToggled: { root.bandOpen = !root.bandOpen; root._save() }
                            }
                            Repeater {
                                model: root.bandOpen ? root.partChannels : []
                                RowLayout {
                                    required property int modelData
                                    readonly property int ch: modelData
                                    Layout.fillWidth: true
                                    spacing: Math.round(12 * root.ui)
                                    readonly property bool heard: root.rowHeard([ch])
                                    Text { Layout.preferredWidth: Math.round(120 * root.ui); text: root.channelLabel(ch); color: heard ? root.textColor : root.edge; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui); elide: Text.ElideRight }
                                    Tog { objectName: "bandMute" + ch; text: "M"; on: root.rowIn(root.mutedChannels, [ch]); onClicked: root.toggleMute([ch]) }
                                    Tog { objectName: "bandSolo" + ch; text: "S"; tint: root.accentGreen; on: root.rowIn(root.soloChannels, [ch]); onClicked: root.toggleSolo([ch]) }
                                    Meter { cells: 16; on: heard ? root.meterCells(ch, 16) : 0; tint: root.channelColor(ch) === 2 ? root.text2 : root.accentPink }
                                    Item { Layout.fillWidth: true }
                                    Text { text: root.voiceLabel(ch); color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); elide: Text.ElideRight }
                                }
                            }
                            RowLayout {
                                id: bandKit
                                visible: root.bandOpen && root.kitChannels.length > 0
                                Layout.fillWidth: true
                                spacing: Math.round(12 * root.ui)
                                readonly property bool heard: root.rowHeard(root.kitChannels)
                                Text { Layout.preferredWidth: Math.round(120 * root.ui); text: "the kit"; color: bandKit.heard ? root.textColor : root.edge; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui) }
                                Tog { objectName: "bandMuteKit"; text: "M"; on: root.rowIn(root.mutedChannels, root.kitChannels); onClicked: root.toggleMute(root.kitChannels) }
                                Tog { objectName: "bandSoloKit"; text: "S"; tint: root.accentGreen; on: root.rowIn(root.soloChannels, root.kitChannels); onClicked: root.toggleSolo(root.kitChannels) }
                                Meter { cells: 16; on: bandKit.heard ? root.kitCells(16) : 0; tint: root.text2 }
                                Item { Layout.fillWidth: true }
                                Text { text: root.kitChannels.length + " pieces"; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui) }
                            }
                        }
                    }

                    // The songs.
                    Panel {
                        id: songsPanel
                        Layout.fillWidth: true
                        shadow: false
                        pad: Math.round(10 * root.ui)
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Math.round(10 * root.ui)
                                PxLabel { text: "SONGS"; font.pixelSize: Math.round(10 * root.ui) }
                                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 2; color: root.line }
                                Text { text: root.playlistInfo.length + " songs · AUTO ones are pruned after " + backend.autogenMax; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(9 * root.ui) }
                                PButton { small: true; text: "REFRESH"; onClicked: root.rescan() }
                                PButton { small: true; text: "FOLDER"; onClicked: backend.chooseFolder() }
                            }
                            Text {
                                objectName: "musicDirLine"
                                Layout.fillWidth: true
                                // the folder in use; where it stands in for the one chosen (a drive not plugged in), says so
                                text: root.shortDir() + (backend.state.unreachableDir ? "  in place of " + backend.state.unreachableDir + ", which cannot be reached" : "") + "  ↗"
                                color: dirMouse.containsMouse ? root.accentPink : backend.state.unreachableDir ? root.warn : root.dimText
                                font.family: root.mono; font.pixelSize: Math.round(9 * root.ui); elide: Text.ElideMiddle
                                MouseArea { id: dirMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.openMusicDir() }
                            }
                            ListView {
                                id: playlistView
                                Layout.fillWidth: true
                                objectName: "songList"
                                // Until the window has its size the list is as tall as its songs, twelve at most, and the
                                // window fits that. From then on it takes what the window has left under it, never fewer than
                                // four rows: the songs scroll here, and the screen over them stays where it is.
                                readonly property real rowH: Math.round(30 * root.ui)
                                readonly property real room: flick.height - (popupColumn.y + playColumn.y + songsPanel.y + songsPanel.pad + 2 + y) - (songsPanel.pad + 2 + Math.round(16 * root.ui))
                                Layout.preferredHeight: root._sized ? Math.max(Math.min(contentHeight, 4 * rowH), Math.min(contentHeight, room)) : Math.min(contentHeight, 12 * rowH)
                                clip: true
                                interactive: contentHeight > height
                                boundsBehavior: Flickable.StopAtBounds
                                model: root.playlistInfo
                                ScrollBar.vertical: ScrollBar {
                                    id: listBar
                                    policy: playlistView.contentHeight > playlistView.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                                    width: Math.round(8 * root.ui)
                                    contentItem: Rectangle { color: root.edge }
                                }
                                Connections {
                                    target: root
                                    function onCurrentIndexChanged() {
                                        if (root.currentIndex >= 0 && root.currentIndex < playlistView.count)
                                            playlistView.positionViewAtIndex(root.currentIndex, ListView.Contain)
                                    }
                                }
                                delegate: Rectangle {
                                    required property var modelData
                                    required property int index
                                    readonly property bool current: index === root.currentIndex
                                    width: playlistView.width - (playlistView.contentHeight > playlistView.height + 1 ? listBar.width + 4 : 0)
                                    height: Math.round(30 * root.ui)
                                    color: current ? root.raised : (rowHover.hovered ? root.panel : "transparent")
                                    Rectangle { visible: current; width: 4; height: parent.height; color: root.accentPink }
                                    HoverHandler { id: rowHover }
                                    RowLayout {
                                        anchors.fill: parent
                                        anchors.leftMargin: Math.round(12 * root.ui)
                                        anchors.rightMargin: Math.round(8 * root.ui)
                                        spacing: Math.round(10 * root.ui)
                                        z: 1
                                        Sprite { rows: current && root.playbackStatus === "Playing" ? root.glyphs.play : root.glyphs.dot; tint: current ? root.accentPink : (modelData.auto ? root.line : root.accentGreen); px: Math.max(1, Math.round(1.5 * root.ui)) }
                                        Text { Layout.fillWidth: true; text: modelData.title; color: current ? root.textColor : root.text2; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui); elide: Text.ElideRight }
                                        PxLabel { visible: modelData.auto && !rowHover.hovered; text: "AUTO"; font.pixelSize: Math.round(8 * root.ui) }
                                        PButton { visible: modelData.auto && rowHover.hovered; small: true; text: "KEEP"; onClicked: root.keepTrack(index) }
                                    }
                                    MouseArea { anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.dbusPlayIndex(index) }
                                }
                            }
                            Body { visible: root.playlistInfo.length === 0; text: "No songs here yet. GENERATE writes one; AUTO keeps writing them." }
                        }
                    }
                }

                // ══ WRITE ══
                ColumnLayout {
                    visible: root.tab === 1
                    Layout.fillWidth: true
                    spacing: Math.round(16 * root.ui)

                    Heading { text: "1 · WRITTEN FROM"; aside: "a vocabulary is a soundtrack's way with music, counted from its songs" }
                    Flow {
                        Layout.fillWidth: true
                        spacing: Math.round(12 * root.ui)
                        Repeater {
                            model: root.settGenerator === "classic" ? [] : root.vocabularies
                            Panel {
                                id: card
                                objectName: "writtenFrom:" + modelData.name
                                required property var modelData
                                readonly property bool picked: root.settVocabulary === modelData.name
                                readonly property bool asking: root.smallAsk === modelData.name
                                hot: picked
                                pad: Math.round(12 * root.ui)
                                width: Math.round(250 * root.ui)
                                ColumnLayout {
                                    width: parent.width
                                    spacing: Math.round(4 * root.ui)
                                    PxLabel {
                                        text: modelData.kind === "shipped" ? "THE DEFAULT" : modelData.ready ? "YOURS · READY" : "YOURS · SMALL"
                                        color: modelData.kind === "shipped" ? root.accentPink : modelData.ready ? root.accentGreen : root.warn
                                    }
                                    Text { Layout.fillWidth: true; text: modelData.kind === "shipped" ? "bitComposer" : modelData.label; color: root.textColor; font.family: root.mono; font.bold: true; font.pixelSize: Math.round(14 * root.ui); elide: Text.ElideRight }
                                    Body {
                                        font.pixelSize: Math.round(9 * root.ui); color: root.dimText
                                        text: modelData.kind === "shipped" ? "its own vocabulary, as far as the writing has gone; the README says where it was learned"
                                            : modelData.kind === "library" ? modelData.songs + " songs of every game you have read, together" + (modelData.ready ? "" : " · under 40, a small vocabulary")
                                            : modelData.ready ? modelData.songs + " songs · its own sounds come with it"
                                            : modelData.songs + " songs · under 40, a small vocabulary · its own sounds come with it"
                                    }
                                    // The warning a small vocabulary is picked behind: shown on its card once pressed, until accepted or cancelled.
                                    Body {
                                        objectName: "smallSays:" + modelData.name
                                        visible: card.asking
                                        font.pixelSize: Math.round(9 * root.ui); color: root.warn
                                        text: "Only " + modelData.songs + (modelData.songs === 1 ? " song stands" : " songs stand") + " behind this vocabulary. Under 40 the songs written from it can come out thin, the drums most of all."
                                    }
                                    Flow {
                                        visible: card.asking
                                        Layout.fillWidth: true
                                        spacing: Math.round(8 * root.ui)
                                        PButton { objectName: "smallYes:" + modelData.name; small: true; hot: true; text: "WRITE FROM IT ANYWAY"; onClicked: root.acceptSmall() }
                                        PButton { objectName: "smallNo:" + modelData.name; small: true; text: "CANCEL"; onClicked: root.smallAsk = "" }
                                    }
                                }
                                // The whole card is the button. A panel's children go inside its padding, in an item with no height
                                // of its own, so the area is given the card as its parent: filling that item, it was 0 px tall
                                // and no card could be clicked.
                                // While the card asks, the area stands down so the two buttons under it take the press.
                                MouseArea { parent: card; anchors.fill: parent; enabled: !card.asking; cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: root.askWriteFrom(card.modelData.name) }
                            }
                        }
                        Panel {
                            visible: root.settGenerator === "classic"
                            hot: true
                            pad: Math.round(12 * root.ui)
                            width: Math.round(250 * root.ui)
                            ColumnLayout {
                                width: parent.width
                                spacing: Math.round(4 * root.ui)
                                PxLabel { text: "THE 1.X GENERATOR"; color: root.accentPink }
                                Text { text: "Classic"; color: root.textColor; font.family: root.mono; font.bold: true; font.pixelSize: Math.round(14 * root.ui) }
                                Body { font.pixelSize: Math.round(9 * root.ui); color: root.dimText; text: "no vocabulary; its own knobs below, the chip and Genesis sounds" }
                            }
                        }
                    }

                    // The writer's song: the two switches and the seed.
                    ColumnLayout {
                        visible: root.settGenerator !== "classic"
                        Layout.fillWidth: true
                        spacing: Math.round(16 * root.ui)
                        Heading { text: "2 · THE SONG" }
                        Panel {
                            Layout.fillWidth: true
                            shadow: false
                            ColumnLayout {
                                width: parent.width
                                spacing: Math.round(8 * root.ui)
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(12 * root.ui)
                                    PButton { small: true; text: root.settCarryTheme ? "ON" : "OFF"; on: root.settCarryTheme; implicitWidth: Math.round(56 * root.ui); onClicked: root.settCarryTheme = !root.settCarryTheme }
                                    Body { text: "<b>Carry a theme.</b> The tune's first phrase comes back later in the song. On by default: the games do it in two songs of five, and the player asks for it every time; off leaves it to the vocabulary's own rate."; textFormat: Text.StyledText }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(12 * root.ui)
                                    PButton { small: true; text: root.settBandReturns ? "ON" : "OFF"; on: root.settBandReturns; implicitWidth: Math.round(56 * root.ui); onClicked: root.settBandReturns = !root.settBandReturns }
                                    Body { text: "<b>The band returns with it.</b> Never the tune alone: the chords, the bass or the accompaniment come back too, in the song's own mix. On by default."; textFormat: Text.StyledText }
                                }
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(12 * root.ui)
                                    PxLabel { text: "SEED"; Layout.preferredWidth: Math.round(56 * root.ui) }
                                    TextField {
                                        id: seedField
                                        objectName: "seedField"
                                        Layout.preferredWidth: Math.round(120 * root.ui)
                                        text: root.settSeed
                                        maximumLength: 9
                                        validator: RegularExpressionValidator { regularExpression: /\d*/ }
                                        color: root.textColor
                                        font.family: root.mono
                                        font.pixelSize: Math.round(12 * root.ui)
                                        selectByMouse: true
                                        background: Rectangle { color: root.bg; border.width: 2; border.color: seedField.activeFocus ? root.accentPink : root.edge }
                                        onEditingFinished: root.settSeed = text
                                    }
                                    Body { text: "A seed names one song, here and on any machine; blank draws one." }
                                }
                            }
                        }
                    }

                    // The sounds it plays on.
                    Heading { text: (root.settGenerator !== "classic" ? "3" : "2") + " · PLAYED ON" }
                    Panel {
                        Layout.fillWidth: true
                        shadow: false
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            OptionRow {
                                objectName: "playedOnBuiltIn"
                                visible: root.settGenerator !== "classic"
                                label: "BUILT IN"
                                options: ["bit"]
                                labels: ({ bit: "BITCOMPOSER" })
                                value: root.isLibraryPack(root.settSound) || root.ownSounds ? "" : "bit"
                                onPicked: function(c) { root.settSound = "random" }
                            }
                            OptionRow {
                                visible: root.settGenerator === "classic"
                                label: "SOUND"
                                options: root.builtinSounds
                                value: root.isLibraryPack(root.settSound) ? "random" : root.settSound
                                onPicked: function(c) { root.settSound = c }
                            }
                            OptionRow {
                                visible: root.settGenerator !== "classic" && root.packNames.length > 0   // Classic plays its own sounds only
                                objectName: "playedOnGames"
                                label: "YOUR GAMES"
                                // written from your library, the first choice is each song's own game; then one game's sounds for every song
                                options: (root.settVocabulary === "library" ? [root.own] : []).concat(root.packNames)
                                labels: { var m = {}; m[root.own] = "EACH SONG'S OWN GAME"; for (var i = 0; i < backend.packs.length; i++) m[backend.packs[i].name] = backend.packs[i].label; return m }
                                value: root.ownSounds ? root.own : root.isLibraryPack(root.settSound) ? root.settSound : ""
                                onPicked: function(c) { root.settSound = (root.settSound === c) ? "random" : c }
                            }
                            Body {
                                color: root.dimText; font.pixelSize: Math.round(10 * root.ui)
                                text: root.settGenerator !== "classic"
                                    ? "BITCOMPOSER is its own voices: sounds synthesised here from short descriptions, one for each instrument the default vocabulary's songs play, so a part gets the instrument its song gave it. A game you have read lends its own samples instead. Writing from one of your games starts on that game's sounds, and writing from your library starts each song on the sounds of the game its band is taken from (EACH SONG'S OWN GAME; a song whose game is no longer here plays on bitComposer's voices); any of them can be picked here after. The chip, Genesis and styled SNES sets belong to Classic. The player's performance adds the echo and the vibrato as the vocabulary counted them, and plays the loop twice."
                                    : "Classic's sounds: the chip, the Genesis and the SNES sets. Classic plays its own sounds only; your games' sounds are for bitComposer's writing."
                            }
                        }
                    }

                    // Classic's own knobs.
                    ColumnLayout {
                        visible: root.settGenerator === "classic"
                        Layout.fillWidth: true
                        spacing: Math.round(12 * root.ui)
                        Heading { text: "3 · CLASSIC'S KNOBS" }
                        Panel {
                            Layout.fillWidth: true
                            shadow: false
                            ColumnLayout {
                                width: parent.width
                                spacing: Math.round(8 * root.ui)
                                OptionRow {
                                    label: "PRESET"
                                    options: ["FM DRIVE", "GOTHIC", "BOSS FIGHT", "OVERWORLD", "CHILL WAVE", "DUNGEON", "CREDITS", "FIGHT THEME", "CYBER NOIR", "ANY"]
                                    value: root.activePreset
                                    onPicked: function(c) { root.applyPreset(c) }
                                }
                                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 2; color: root.line }
                                OptionRow { label: "KNOBS"; options: ["compose", "drums", "parts"]; value: ["compose", "drums", "parts"][root.settingsTab]; onPicked: function(c) { root.settingsTab = ["compose", "drums", "parts"].indexOf(c) } }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(6 * root.ui)
                                    visible: root.settingsTab === 0
                                    OptionRow { label: "TEMPO"; options: ["random", "slow", "medium", "fast"]; value: root.settTempo; onPicked: function(c) { root.settTempo = c } }
                                    OptionRow { label: "ENERGY"; options: ["random", "chill", "normal", "intense"]; value: root.settEnergy; onPicked: function(c) { root.settEnergy = c } }
                                    OptionRow { label: "SCALE"; options: ["random", "minor", "major", "pentatonic"]; value: root.settScale; onPicked: function(c) { root.settScale = c } }
                                    OptionRow { label: "ECHO"; options: ["random", "on", "off"]; value: root.settEcho; onPicked: function(c) { root.settEcho = c } }
                                    OptionRow { label: "WET"; options: ["random", "light", "normal", "wet"]; value: root.settEchoWet; onPicked: function(c) { root.settEchoWet = c } }
                                    OptionRow { label: "BASS"; options: ["random", "heavy", "medium", "light"]; value: root.settBassWeight; onPicked: function(c) { root.settBassWeight = c } }
                                    OptionRow { label: "FORM"; options: ["random", "standard", "aaba", "rondo", "short", "linear"]; value: root.settForm; onPicked: function(c) { root.settForm = c } }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(6 * root.ui)
                                    visible: root.settingsTab === 1
                                    OptionRow { label: "DENSITY"; options: ["random", "sparse", "normal", "busy"]; value: root.settDrumDensity; onPicked: function(c) { root.settDrumDensity = c } }
                                    OptionRow { label: "FILLS"; options: ["on", "off"]; value: root.settDrumFills ? "on" : "off"; onPicked: function(c) { root.settDrumFills = (c === "on") } }
                                    OptionRow { label: "SWING"; options: ["random", "off", "light", "heavy"]; value: root.settDrumSwing; onPicked: function(c) { root.settDrumSwing = c } }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(6 * root.ui)
                                    visible: root.settingsTab === 2
                                    OptionRow { label: "MELODY"; options: ["random", "phrased", "simple"]; value: root.settMelody; onPicked: function(c) { root.settMelody = c } }
                                    Body {
                                        color: root.dimText; font.pixelSize: Math.round(10 * root.ui)
                                        text: root.settMelody === "phrased" ? "Motif-based melodies with phrase structure, contour shaping and chorus callbacks."
                                            : root.settMelody === "simple" ? "Random-walk melodies: simpler, less predictable."
                                            : "Phrased or simple, picked per song."
                                    }
                                    OptionRow { label: "VOICING"; options: ["random", "full", "thin"]; value: root.settHarmonyVoicing; onPicked: function(c) { root.settHarmonyVoicing = c } }
                                    OptionRow { label: "MODE"; options: ["random", "sustain", "stabs", "rhythmic"]; value: root.settHarmonyMode; onPicked: function(c) { root.settHarmonyMode = c } }
                                }
                            }
                        }
                    }

                    // The next song, and the button.
                    Panel {
                        Layout.fillWidth: true
                        hot: true
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            PxLabel { text: "THE NEXT SONG" }
                            Body { text: root.settingsSummary(); font.pixelSize: Math.round(12 * root.ui); color: root.textColor }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Math.round(10 * root.ui)
                                PButton { objectName: "writeAndPlay"; text: root.generating ? "WRITING…" : "WRITE AND PLAY"; hot: !root.generating; enabledLook: !root.generating; font.bold: true; font.pixelSize: Math.round(13 * root.ui); implicitHeight: Math.round(44 * root.ui); onClicked: root.generateTrack() }
                                PButton { text: root.autoGenerate ? "AUTO: ON" : "AUTO: OFF"; on: root.autoGenerate; implicitHeight: Math.round(44 * root.ui); onClicked: root.toggleAutoGenerate() }
                                Item { Layout.fillWidth: true }
                                PxLabel { text: "WRITER" }
                                PButton { small: true; text: "BITCOMPOSER"; on: root.settGenerator !== "classic"; onClicked: root.settGenerator = "bitcomposer" }
                                PButton { small: true; text: "CLASSIC (1.X)"; on: root.settGenerator === "classic"; onClicked: root.settGenerator = "classic" }
                            }
                        }
                    }
                }

                // ══ LIBRARY ══
                ColumnLayout {
                    id: packsPanel
                    visible: root.tab === 2
                    Layout.fillWidth: true
                    spacing: Math.round(16 * root.ui)

                    Heading {
                        text: "THE GAMES YOU HAVE READ"
                        aside: {
                            var lib = root.vocabularyOf("library"), n = backend.packs.length
                            return lib ? lib.songs + (lib.songs === 1 ? " song" : " songs") + " read in all" : (n ? n + (n === 1 ? " game" : " games") : "")
                        }
                    }

                    // Read a game: the drop zone's buttons.
                    Panel {
                        Layout.fillWidth: true
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Math.round(10 * root.ui)
                                PxLabel { text: "READ A GAME" }
                                Item { Layout.fillWidth: true }
                                PButton { text: "IMPORT"; hot: backend.canImport && !root.importBusy; enabledLook: backend.canImport && !root.importBusy; onClicked: if (backend.canImport && !root.importBusy) backend.importGame() }
                                PButton { text: "ADD A PACK"; onClicked: backend.addPack() }
                            }
                            Body { text: "IMPORT takes a game's SPC set: a folder of .spc files, a zip, or an .rsn, .rar or .7z. Each song runs through the SNES sound hardware's emulator and is read as music; then the game's vocabulary is counted beside its sounds, and the library's over everything you have read. A few minutes for a whole soundtrack; nothing leaves this machine. ADD brings in a pack someone exported." }
                            RowLayout {
                                visible: !backend.canImport
                                Layout.fillWidth: true
                                spacing: Math.round(10 * root.ui)
                                Body {
                                    color: root.warn
                                    text: backend.updateKind === "pipx"
                                        ? "IMPORT needs the SNES emulator, which this player can add from PyPI. ADD works without it."
                                        : backend.updateKind === "frozen"
                                        ? "IMPORT needs the SNES emulator, which this Windows build is missing: reinstall bitComposer from the latest installer."
                                        : backend.updateKind === "portable"
                                        ? "IMPORT needs the SNES emulator, which this Windows build is missing: get the latest zip from the release page."
                                        : "IMPORT needs the SNES emulator: pip install 'bitcomposer[import]' (on pipx: pipx install --force 'bitcomposer[import]')."
                                }
                                PButton { objectName: "getEmulator"; visible: backend.updateKind === "pipx"; text: "GET THE EMULATOR"; hot: !backend.updating; enabledLook: !backend.updating; onClicked: backend.getEmulator() }
                            }
                            // An import running: which stage it is at, and that stage's songs so far.
                            ColumnLayout {
                                visible: root.importBusy
                                Layout.fillWidth: true
                                spacing: Math.round(6 * root.ui)
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(10 * root.ui)
                                    PxLabel { text: "READING " + String(backend.importState.name || "").toUpperCase(); color: root.accentPink }
                                    Item { Layout.fillWidth: true }
                                    Text { objectName: "importCount"; text: backend.importState.total ? backend.importState.done + " of " + backend.importState.total + " songs" : ""; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui) }
                                    PButton { small: true; text: "STOP"; onClicked: backend.cancelImport() }
                                }
                                Meter { objectName: "importBar"; Layout.fillWidth: true; cells: 40; cellW: Math.max(4, Math.floor((width - 78) / 40)); on: backend.importState.bar >= 0 ? Math.round(40 * Math.min(1, backend.importState.bar)) : (root._impElapsed % 40) }
                                Body { objectName: "importStage"; color: root.dimText; font.pixelSize: Math.round(10 * root.ui); text: (backend.importState.step ? "step " + backend.importState.step + " of " + backend.importState.steps + ": " : "") + (backend.importState.stage ? backend.importState.stage + "…  " : "") + "a few minutes on a whole soundtrack; if you stop, the next import starts from the first song again" }
                            }
                            RowLayout {
                                visible: !!backend.importState.pendingAdd
                                Layout.fillWidth: true
                                spacing: Math.round(10 * root.ui)
                                Body { color: root.warn; text: "A pack named " + String(backend.importState.pendingAdd || "") + " is here already." }
                                PButton { small: true; text: "REPLACE IT"; hot: true; onClicked: backend.confirmReplace(true) }
                                PButton { objectName: "cancelAdd"; small: true; text: "CANCEL"; onClicked: backend.confirmReplace(false) }     // the add: the pack here stays as it is
                            }
                        }
                    }

                    Body { visible: backend.packs.length === 0 && !root.importBusy; text: "No games read yet. The default vocabulary writes without any; a game you read adds its own sounds and its own vocabulary." }

                    // Each game: its songs, its vocabulary, its sounds, and what you can do with it.
                    Repeater {
                        model: backend.packs
                        Panel {
                            id: packItem
                            required property var modelData
                            readonly property var p: modelData
                            readonly property var voc: root.vocabularyOf("pack:" + p.name)
                            readonly property bool inUse: root.settSound === p.name
                            Layout.fillWidth: true
                            shadow: false
                            pad: Math.round(12 * root.ui)
                            ColumnLayout {
                                width: parent.width
                                spacing: Math.round(8 * root.ui)
                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Math.round(12 * root.ui)
                                    Text { text: packItem.p.label; color: root.textColor; font.family: root.mono; font.bold: true; font.pixelSize: Math.round(13 * root.ui) }
                                    Text { text: (packItem.p.songs ? packItem.p.songs + " songs · " : "") + (packItem.p.moved !== undefined && packItem.p.moved !== null ? packItem.p.moved + " led by another voice · " : "") + packItem.p.samples + " samples" + (Object.keys(packItem.p.kit).length ? " · a kit of " + Object.keys(packItem.p.kit).length : ""); color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); elide: Text.ElideRight; Layout.fillWidth: true }
                                    PxLabel {
                                        text: packItem.voc ? (packItem.voc.ready ? "■ VOCABULARY READY" : "SMALL VOCABULARY · " + packItem.voc.songs + " OF 40 SONGS") : "NO VOCABULARY YET"
                                        color: packItem.voc ? (packItem.voc.ready ? root.accentGreen : root.warn) : root.dimText
                                    }
                                }
                                Flow {
                                    Layout.fillWidth: true
                                    spacing: Math.round(8 * root.ui)
                                    PButton { small: true; text: packItem.inUse ? "ITS SOUNDS IN USE" : "USE ITS SOUNDS"; on: packItem.inUse; onClicked: root.settSound = packItem.inUse ? "random" : packItem.p.name }
                                    PButton { small: true; text: "SOUNDS"; onClicked: { root.packOpen = packItem.p.name; root.packVoice = ""; root.tab = 3 } }
                                    PButton { objectName: "writeFromIt:" + packItem.p.name; small: true; visible: !!packItem.voc; text: root.settVocabulary === "pack:" + packItem.p.name ? "WRITING FROM IT" : "WRITE FROM IT"; on: root.settVocabulary === "pack:" + packItem.p.name; onClicked: { root.settGenerator = "bitcomposer"; root.askWriteFrom("pack:" + packItem.p.name); root.tab = 1 } }   // a small one asks on its card under WRITE
                                    PButton { small: true; text: "EXPORT"; onClicked: backend.exportPack(packItem.p.name) }
                                    // RENAME stays where it is while the name is edited, lit, so DELETE does not slide under the pointer
                                    // (a double click on RENAME asked to delete); the field takes the keys, its text selected.
                                    PButton {
                                        objectName: "rename:" + packItem.p.name
                                        small: true; text: "RENAME"; on: root.packRenaming === packItem.p.name
                                        onClicked: { root.packRenaming = packItem.p.name; root.packConfirm = ""; renameField.forceActiveFocus(); renameField.selectAll() }
                                    }
                                    PButton { objectName: "delete:" + packItem.p.name; small: true; visible: root.packConfirm !== packItem.p.name; text: "DELETE"; onClicked: { root.packConfirm = packItem.p.name; root.packRenaming = "" } }
                                    PxLabel { visible: root.packConfirm === packItem.p.name; text: "DELETE IT?"; color: root.accentPink; topPadding: Math.round(6 * root.ui) }
                                    PButton { objectName: "deleteYes:" + packItem.p.name; small: true; visible: root.packConfirm === packItem.p.name; text: "YES"; hot: true; onClicked: { var n = packItem.p.name; root.packConfirm = ""; if (root.packOpen === n) root.packOpen = ""; backend.deletePack(n) } }
                                    // Not lit as YES is: keeping the songs is the default. Dimmed while an import runs, whose worker is adding
                                    // songs to the readings (the backend says so and deletes nothing).
                                    PButton { objectName: "deleteSongs:" + packItem.p.name; small: true; visible: root.packConfirm === packItem.p.name; text: "YES, AND ITS SONGS"; enabledLook: !root.importBusy; onClicked: { var n = packItem.p.name; if (!root.importBusy) { root.packConfirm = ""; if (root.packOpen === n) root.packOpen = "" } backend.deletePackAndSongs(n) } }
                                    PButton { small: true; visible: root.packConfirm === packItem.p.name; text: "NO"; onClicked: root.packConfirm = "" }
                                }
                                Body {
                                    objectName: "deleteSays:" + packItem.p.name
                                    visible: root.packConfirm === packItem.p.name
                                    color: root.dimText; font.pixelSize: Math.round(10 * root.ui)
                                    text: "YES deletes its sounds and keeps its songs in your library, which goes on counting them. YES, AND ITS SONGS forgets the songs it was made from too (all but those another of your games was made from) and counts your library again."
                                }
                                RowLayout {
                                    visible: root.packRenaming === packItem.p.name
                                    Layout.fillWidth: true
                                    spacing: Math.round(8 * root.ui)
                                    TextField {
                                        id: renameField
                                        objectName: "renameField:" + packItem.p.name
                                        Layout.fillWidth: true
                                        text: packItem.p.name
                                        maximumLength: 24
                                        color: root.textColor
                                        font.family: root.mono
                                        font.pixelSize: Math.round(12 * root.ui)
                                        selectByMouse: true
                                        background: Rectangle { color: root.bg; border.width: 2; border.color: renameField.activeFocus ? root.accentPink : root.edge }
                                        onAccepted: saveRename.clicked()
                                    }
                                    PButton {
                                        id: saveRename
                                        objectName: "renameSave:" + packItem.p.name
                                        small: true; text: "SAVE"
                                        onClicked: {
                                            var n = renameField.text.trim().toLowerCase(), old = packItem.p.name
                                            root.packRenaming = ""
                                            if (n !== old) root.renamePackTo(old, n)    // last: this panel is made anew inside it
                                        }
                                    }
                                    PButton { small: true; text: "CANCEL"; onClicked: root.packRenaming = "" }
                                }
                            }
                        }
                    }

                    // The library's own vocabulary, over everything.
                    Panel {
                        Layout.fillWidth: true
                        shadow: false
                        visible: !!root.vocabularyOf("library")
                        pad: Math.round(12 * root.ui)
                        RowLayout {
                            width: parent.width
                            spacing: Math.round(12 * root.ui)
                            Text { text: "your library"; color: root.textColor; font.family: root.mono; font.bold: true; font.pixelSize: Math.round(13 * root.ui) }
                            Text { objectName: "librarySongs"; Layout.fillWidth: true; text: (root.vocabularyOf("library") ? root.vocabularyOf("library").songs : 0) + " songs of every game together" + (backend.libraryCounting ? " · counting again…" : ""); color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui) }
                            PxLabel { text: root.vocabularyOf("library") && root.vocabularyOf("library").ready ? "■ VOCABULARY READY" : "SMALL VOCABULARY · UNDER 40 SONGS"; color: root.vocabularyOf("library") && root.vocabularyOf("library").ready ? root.accentGreen : root.warn }
                            PButton { objectName: "writeFromIt:library"; small: true; visible: !!root.vocabularyOf("library"); text: root.settVocabulary === "library" ? "WRITING FROM IT" : "WRITE FROM IT"; on: root.settVocabulary === "library"; onClicked: { root.settGenerator = "bitcomposer"; root.askWriteFrom("library"); root.tab = 1 } }
                        }
                    }

                    // The songs an older version read: kept, and left out of every count until their game is imported again.
                    Panel {
                        objectName: "outdatedSongs"
                        Layout.fillWidth: true
                        shadow: false
                        visible: backend.outdatedSongs.length > 0
                        pad: Math.round(12 * root.ui)
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            PxLabel { text: "SONGS READ BY AN OLDER VERSION"; color: root.warn }
                            Body { color: root.dimText; font.pixelSize: Math.round(10 * root.ui); text: "An older bitComposer read these songs, and this one reads a song differently. They are left out when your library and a game's vocabulary are counted. IMPORT the game again to read them as this version does." }
                            Repeater {
                                model: backend.outdatedSongs
                                Text {
                                    required property var modelData
                                    objectName: "outdated:" + (modelData.game || "")
                                    text: (modelData.game || "a game with no name") + " · " + modelData.songs + (modelData.songs === 1 ? " song" : " songs")
                                    color: root.textColor; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui)
                                }
                            }
                        }
                    }

                    // The songs a DELETE kept, from games no pack has any more: still in your library until forgotten.
                    Panel {
                        objectName: "keptSongs"
                        Layout.fillWidth: true
                        shadow: false
                        visible: backend.keptSongs.length > 0
                        pad: Math.round(12 * root.ui)
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            PxLabel { text: "SONGS KEPT FROM DELETED GAMES" }
                            Body { color: root.dimText; font.pixelSize: Math.round(10 * root.ui); text: "A game deleted with YES keeps its songs, and your library goes on counting them. FORGET takes a game's out of it, and your library is counted again." }
                            Repeater {
                                model: backend.keptSongs
                                RowLayout {
                                    id: keptRow
                                    required property var modelData
                                    readonly property string game: modelData.game
                                    readonly property string key: "kept:" + modelData.game
                                    Layout.fillWidth: true
                                    spacing: Math.round(10 * root.ui)
                                    Text { text: (keptRow.game || "a game with no name") + ": " + keptRow.modelData.songs + (keptRow.modelData.songs === 1 ? " song" : " songs"); color: root.textColor; font.family: root.mono; font.pixelSize: Math.round(12 * root.ui); elide: Text.ElideRight; Layout.fillWidth: true }
                                    PButton { objectName: "forget:" + keptRow.game; small: true; visible: root.keptConfirm !== keptRow.key; text: "FORGET"; onClicked: root.keptConfirm = keptRow.key }
                                    PxLabel { visible: root.keptConfirm === keptRow.key; text: "FORGET THEM?"; color: root.accentPink }   // a row centres it: no padding, as in a Flow
                                    PButton { objectName: "forgetYes:" + keptRow.game; small: true; visible: root.keptConfirm === keptRow.key; text: "YES"; hot: !root.importBusy; enabledLook: !root.importBusy; onClicked: { var g = keptRow.game; if (!root.importBusy) root.keptConfirm = ""; backend.forgetSongs(g) } }
                                    PButton { small: true; visible: root.keptConfirm === keptRow.key; text: "NO"; onClicked: root.keptConfirm = "" }
                                }
                            }
                        }
                    }
                }

                // ══ SOUNDS ══
                ColumnLayout {
                    visible: root.tab === 3
                    Layout.fillWidth: true
                    spacing: Math.round(16 * root.ui)
                    readonly property var pack: root.packOf(root.packOpen)

                    Heading { text: "A SET OF SOUNDS"; aside: parent.pack ? parent.pack.samples + " samples · click one to hear it as the game plays it" : "" }
                    OptionRow {
                        visible: root.packNames.length > 0
                        label: "YOUR GAMES"
                        options: root.packNames
                        labels: { var m = {}; for (var i = 0; i < backend.packs.length; i++) m[backend.packs[i].name] = backend.packs[i].label; return m }
                        value: root.packOpen
                        onPicked: function(c) { root.packOpen = c; root.packVoice = ""; root.packConfirm = ""; root.packRenaming = "" }
                    }
                    Body { visible: root.packNames.length === 0; text: "No games read yet. The built-in sets (bitComposer's own, FFVI, Mana, Evermore, Mega Man X) are code and cannot be edited; a game you read under LIBRARY shows its samples here, by part, to hear and to move." }
                    Body { visible: root.packNames.length > 0 && !parent.pack; text: "Pick a game above. Each sample sits where the game played it most; move one when the reading got it wrong. A written song takes its samples from here by part." }

                    Panel {
                        Layout.fillWidth: true
                        visible: !!parent.pack
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(10 * root.ui)
                            readonly property var p: root.packOf(root.packOpen)
                            Repeater {
                                model: { var pk = root.packOf(root.packOpen); return pk ? root.partOrder.filter(function(k) { return pk.parts[k] && pk.parts[k].length > 0 }) : [] }
                                VoiceRow {
                                    required property string modelData
                                    label: modelData.replace("_", " ").toUpperCase()
                                    pack: root.packOpen
                                    items: root.packOf(root.packOpen).parts[modelData].map(function(v) { return { voice: v, part: modelData, text: root.shortVoice(v) } })
                                }
                            }
                            VoiceRow {
                                visible: !!parent.p && Object.keys(parent.p.kit).length > 0
                                label: "THE KIT"
                                pack: root.packOpen
                                items: { var pk = root.packOf(root.packOpen); return pk ? root.kitPieces.filter(function(k) { return pk.kit[k] !== undefined }).map(function(k) { return { voice: pk.kit[k], part: k, text: k.replace("_", " ") } }) : [] }
                            }
                            VoiceRow {
                                visible: !!parent.p && parent.p.out.length > 0
                                label: "LEFT OUT"
                                pack: root.packOpen
                                items: { var pk = root.packOf(root.packOpen); return pk ? pk.out.map(function(v) { return { voice: v, part: "out", text: root.shortVoice(v) } }) : [] }
                            }
                        }
                    }

                    // The sample picked: why it is where it is, and where else it can go.
                    Panel {
                        Layout.fillWidth: true
                        hot: true
                        visible: !!parent.pack && root.packVoice !== ""
                        ColumnLayout {
                            width: parent.width
                            spacing: Math.round(8 * root.ui)
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Math.round(12 * root.ui)
                                PxLabel { text: "SELECTED" }
                                Text { text: root.packVoice; color: root.textColor; font.family: root.mono; font.bold: true; font.pixelSize: Math.round(13 * root.ui) }
                                Text { text: root.packVoicePart.replace("_", " "); color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(11 * root.ui) }
                                Item { Layout.fillWidth: true }
                                PButton { small: true; text: "HEAR IT"; onClicked: backend.previewVoice(root.packOpen, root.packVoice, root.packVoicePart) }
                            }
                            Body { text: root.packOf(root.packOpen) ? root.whyText(root.packOf(root.packOpen), root.packVoice) : "" }
                            OptionRow {
                                label: "MOVE TO"
                                options: root.packOf(root.packOpen) ? root.movesFor(root.packOf(root.packOpen), root.packVoice) : []
                                value: root.packVoicePart
                                onPicked: function(c) {
                                    var name = root.packOpen, v = root.packVoice
                                    root.packVoicePart = c
                                    backend.movePack(name, v, c)
                                }
                            }
                            Body { color: root.dimText; font.pixelSize: Math.round(10 * root.ui); text: "A move takes effect on the next song written on this set; the game's reading is kept, so importing the game again starts the set fresh." }
                        }
                    }
                }
            }
        }

        // ── Footer: the last thing the engine said ──
        Rectangle {
            id: footer
            Layout.fillWidth: true
            implicitHeight: footerRow.implicitHeight + Math.round(12 * root.ui)
            color: root.panel
            Dither { anchors.fill: parent }
            Rectangle { width: parent.width; height: 2; color: root.line }
            RowLayout {
                id: footerRow
                anchors.fill: parent
                anchors.leftMargin: Math.round(16 * root.ui)
                anchors.rightMargin: Math.round(16 * root.ui)
                spacing: Math.round(12 * root.ui)
                Sprite { rows: root.glyphs.dot; tint: root.generating ? root.accentPink : root.accentGreen; px: Math.max(1, Math.round(1.5 * root.ui)) }
                Text { text: root.generating ? "writing" : root.importBusy ? "reading" : "ready"; color: root.generating ? root.accentPink : root.accentGreen; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui) }
                Text { Layout.fillWidth: true; text: backend.notice; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(10 * root.ui); elide: Text.ElideRight }
                Text { text: "SNES back end"; color: root.dimText; font.family: root.mono; font.pixelSize: Math.round(9 * root.ui) }
            }
        }
    }

    // ── The update screen ──
    // Over the whole window while an update is asked for, running, or has ended.
    property double _updStarted: 0
    property int _updElapsed: 0
    Connections {
        target: backend
        function onUpdateChanged() {
            if (backend.updateState === "running" && root._updStarted === 0) { root._updStarted = Date.now(); root._updElapsed = 0 }
            if (backend.updateState !== "running") root._updStarted = 0
        }
    }
    Timer {
        interval: 1000; repeat: true; running: backend.updateState === "running"
        onTriggered: root._updElapsed = Math.round((Date.now() - root._updStarted) / 1000)
    }

    Rectangle {
        id: updatePanel
        objectName: "updatePanel"
        anchors.fill: parent
        visible: backend.updateState !== ""
        color: root.bg
        z: 30
        MouseArea { anchors.fill: parent; hoverEnabled: true; preventStealing: true; onWheel: function(w) { w.accepted = true } }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Math.round(24 * root.ui)
            spacing: Math.round(12 * root.ui)

            RowLayout {
                Layout.fillWidth: true
                spacing: Math.round(12 * root.ui)
                Lockup {}
                PxLabel { text: root.gettingEmulator ? "THE SNES EMULATOR" : "UPDATE"; color: root.accentPink; font.pixelSize: Math.round(11 * root.ui) }
                Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 2; color: root.line }
            }
            Text {
                text: root.gettingEmulator ? "v" + backend.version + "  +  bitcomposer-emu" : "v" + backend.version + "  →  v" + backend.updateVersion
                color: root.textColor
                font.family: root.pixel
                font.pixelSize: Math.round(18 * root.ui)
                font.bold: true
            }
            Body {
                color: backend.updateState === "failed" ? root.warn : root.text2
                font.pixelSize: Math.round(12 * root.ui)
                text: {
                    var st = backend.updateState, kind = backend.updateKind
                    if (root.gettingEmulator) {
                        if (st === "confirm") return "pipx adds the SNES emulator from PyPI to this player, restarting it when it is in. IMPORT then reads a game's SPC files here."
                        if (st === "running") return "Getting the emulator…  " + root._updElapsed + " s"
                        if (st === "done") return "Done. Restarting…"
                        if (st === "failed") return "The emulator was not installed; the player is unchanged. The log says why."
                        return ""
                    }
                    if (st === "confirm") {
                        if (kind === "pipx") return "pipx reinstalls bitComposer at the new version (with Qt, a minute or so), then the player restarts. Your songs, packs and settings stay."
                        if (kind === "frozen") return "The new installer downloads here, then runs with its own window; this player closes when it starts. Your songs, packs and settings stay."
                        if (kind === "portable") return "This is the copy that runs without installing (the zip), so it is not updated here: the release page has the new zip, to put in this folder's place. Your songs, packs and settings stay."
                        return "This copy was not installed by pipx or the installer (a checkout, or a plain pip install), so it updates the way it was installed: see the release page."
                    }
                    if (st === "running") return (kind === "frozen" ? "Downloading the installer…" : "Updating…  " + root._updElapsed + " s")
                    if (st === "done") return kind === "pipx" ? "Updated. Restarting…" : "The installer is starting; this player closes now."
                    if (st === "failed") return "The update did not finish; the player is unchanged. The log says why; the release page has the installer and the notes."
                    return ""
                }
            }
            Meter {
                visible: backend.updateState === "running" || backend.updateState === "done"
                cells: 40
                cellW: Math.max(4, Math.floor((parent.width - 78) / 40))
                on: backend.updateState === "done" ? 40 : backend.updateProgress >= 0 ? Math.round(40 * Math.max(0, Math.min(1, backend.updateProgress))) : (root._updElapsed % 40)
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: backend.updateState !== "confirm"
                color: "#0a0a0e"
                border.width: 2
                border.color: root.line
                ListView {
                    id: updLog
                    objectName: "updateLog"
                    anchors.fill: parent
                    anchors.margins: Math.round(10 * root.ui)
                    clip: true
                    model: backend.updateLog
                    boundsBehavior: Flickable.StopAtBounds
                    onCountChanged: Qt.callLater(updLog.positionViewAtEnd)
                    ScrollBar.vertical: ScrollBar { policy: updLog.contentHeight > updLog.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff; contentItem: Rectangle { color: root.edge } }
                    delegate: Text {
                        required property string modelData
                        width: updLog.width - Math.round(10 * root.ui)
                        text: modelData
                        wrapMode: Text.WrapAnywhere
                        color: modelData.indexOf("$ ") === 0 ? root.accentPink
                             : /failed|error|exited with|not found|could not/i.test(modelData) ? root.warn
                             : root.text2
                        font.family: root.mono
                        font.pixelSize: Math.round(10 * root.ui)
                        lineHeight: 1.15
                    }
                }
            }
            Item { Layout.fillHeight: true; visible: backend.updateState === "confirm" }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Math.round(10 * root.ui)
                // The way out of a download (the Windows build's installer): STOP, then CLOSE. pipx runs to its end.
                PButton { objectName: "updateStop"; visible: backend.updateState === "running" && backend.updateKind === "frozen"; text: "STOP"; onClicked: backend.stopUpdate() }
                PButton { visible: backend.updateState === "confirm" || backend.updateState === "failed"; text: backend.updateState === "failed" ? "CLOSE" : "LATER"; onClicked: backend.closeUpdate() }
                // A copy that UPDATE cannot update (a checkout, the zip) is sent to the release page instead.
                PButton { objectName: "updatePage"; visible: backend.updateState === "failed" || (backend.updateState === "confirm" && (backend.updateKind === "other" || backend.updateKind === "portable")); text: root.gettingEmulator ? "BUILDING IT" : "RELEASE PAGE"; hot: backend.updateState === "confirm" && backend.updateKind === "portable"; onClicked: backend.openReleasePage() }
                PButton { objectName: "updateNow"; visible: backend.updateState === "confirm" && backend.updateKind !== "other" && backend.updateKind !== "portable"; text: root.gettingEmulator ? "GET IT" : "UPDATE NOW"; hot: true; onClicked: backend.confirmUpdate() }
            }
        }
    }
}
