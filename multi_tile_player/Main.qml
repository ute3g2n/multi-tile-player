pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtMultimedia

ApplicationWindow {
    id: root
    objectName: "mainWindow"
    visible: true
    width: 1000
    height: 680
    minimumWidth: 360
    minimumHeight: 300
    title: "Multi-Tile Player"
    color: "#10151a"
    required property var settings
    required property var grid
    required property var presentation
    property bool barPinned: false
    property bool operationBarOpen: false
    property bool touchControls: presentation.touchAvailable
    readonly property bool keepBarOpen: barPinned || settingsButton.checked
                                       || edgeHover.hovered || barHover.hovered
                                       || (presentation.keyboardNavigation
                                           && (toolbarFocus.activeFocus || keyboardEntry.activeFocus))
                                       || transportPickerOpen
    readonly property alias transportSeekSeconds: seekSeconds.draftText
    readonly property bool transportPickerOpen: filterHistory.popup.visible
                                                || startMode.popup.visible || toolbarMode.popup.visible
    onKeepBarOpenChanged: {
        if (keepBarOpen) {
            hideBar.stop()
            operationBarOpen = true
        } else {
            hideBar.restart()
        }
    }
    palette.window: "#10141e"
    palette.base: "#101624"
    palette.text: "#e5eaf6"
    palette.windowText: "#e5eaf6"
    palette.button: "#272d3c"
    palette.buttonText: "#e5eaf6"
    palette.midlight: "#acb8cf"
    palette.mid: "#455270"
    palette.highlight: "#c7ef92"
    palette.highlightedText: "#172310"
    onClosing: settings.close_all()

    Item {
        id: topEdge
        anchors.left: parent.left
        anchors.right: parent.right
        height: 8
        z: 4
        HoverHandler {
            id: edgeHover
            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad | PointerDevice.Stylus
        }
    }

    Item {
        id: keyboardEntry
        objectName: "toolbarKeyboardEntry"
        width: 1
        height: 1
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: "操作バー"
        readonly property bool localTransportKeys: true
        Keys.onReturnPressed: root.togglePinnedBar()
        Keys.onEnterPressed: root.togglePinnedBar()
        Keys.onSpacePressed: root.togglePinnedBar()
    }

    function togglePinnedBar(): void {
        barPinned = !barPinned
        if (!barPinned)
            settingsButton.checked = false
    }

    KeyboardButton {
        id: reveal
        objectName: "revealControls"
        z: 5
        anchors.top: root.operationBarOpen ? undefined : parent.top
        anchors.bottom: root.operationBarOpen ? parent.bottom : undefined
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.margins: 4
        text: "操作バー"
        visible: root.touchControls || keyboardEntry.activeFocus
        activeFocusOnTab: false
        onClicked: root.togglePinnedBar()
    }

    Timer {
        id: hideBar
        interval: 160
        onTriggered: root.operationBarOpen = false
    }

    FocusScope {
        id: toolbarFocus
        z: 3
        anchors.left: parent.left
        anchors.right: parent.right
        height: operationBar.height
        y: root.operationBarOpen ? 0 : -height
        visible: root.operationBarOpen

        ToolBar {
            id: operationBar
            objectName: "operationBar"
            width: parent.width
            height: barFlow.implicitHeight + 8
            background: Rectangle {
                color: "#b00b0f18"
                border.color: "#526481"
            }
            HoverHandler {
                id: barHover
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad | PointerDevice.Stylus
            }

            Flow {
                id: barFlow
                x: 8
                y: 4
                width: Math.max(0, parent.width - 16)
                spacing: 6

                Row {
                    spacing: 5
                    Label {
                        text: "開始モード"
                        anchors.verticalCenter: parent.verticalCenter
                        color: root.palette.midlight
                        font.pixelSize: 12
                    }
                    StartModePicker { id: toolbarMode; objectName: "toolbarStartMode" }
                    SettingField {
                        id: toolbarMinutes
                        key: "minutes"
                        caption: "N（分）"
                        fieldName: "toolbarMinutesField"
                        inlineCaption: true
                        inputWidth: 45
                        enabled: root.settings.values.start_mode !== "random"
                    }
                }
                Row {
                    spacing: 5
                    KeyboardButton {
                        objectName: "openButton"
                        text: "開く"
                        primary: true
                        enabled: !root.settings.opening && !root.grid.busy
                                 && root.grid.occupied < tileGrid.gridColumns * tileGrid.gridRows
                                 && root.settings.values.video_folder.trim().length > 0
                                 && root.settings.filter_valid(filterSetting.draftText)
                        onClicked: {
                            if (!toolbarMinutes.commitDraft() || !panelMinutes.commitDraft())
                                return
                            if (root.settings.open_tiles(filterSetting.draftText))
                                filterSetting.resetDraft()
                        }
                    }
                    KeyboardButton {
                        objectName: "allSeekBack"
                        text: "◀◀"
                        accessibleLabel: "秒戻し"
                        hint: "秒戻し（←）"
                        enabled: root.grid.occupied > 0 && root.settings.seconds_valid(seekSeconds.draftText)
                        onClicked: root.grid.seek_all(seekSeconds.draftText, -1)
                    }
                    KeyboardButton {
                        objectName: "allPlayPause"
                        text: "▶Ⅱ"
                        accessibleLabel: "全て再生／一時停止"
                        hint: "全て再生／一時停止（Space）"
                        enabled: root.grid.occupied > 0
                        onClicked: root.grid.toggle_all()
                    }
                    KeyboardButton {
                        objectName: "allSeekForward"
                        text: "▶▶"
                        accessibleLabel: "秒送り"
                        hint: "秒送り（→）"
                        enabled: root.grid.occupied > 0 && root.settings.seconds_valid(seekSeconds.draftText)
                        onClicked: root.grid.seek_all(seekSeconds.draftText, 1)
                    }
                    KeyboardButton {
                        objectName: "endAllButton"
                        text: "全て終了"
                        onClicked: root.presentation.end_all()
                    }
                }
                Row {
                    spacing: 6
                    SettingField {
                        id: seekSeconds
                        key: "seek_seconds"
                        caption: "移動秒数"
                        fieldName: "seekSecondsField"
                        stepPrefix: "seekSeconds"
                        inlineCaption: true
                        inputWidth: 48
                    }
                    SettingField {
                        id: wheelSeconds
                        key: "wheel_seconds"
                        caption: "ホイール秒数"
                        fieldName: "wheelSecondsField"
                        stepPrefix: "wheelSeconds"
                        inlineCaption: true
                        inputWidth: 48
                    }
                }
                Row {
                    spacing: 5
                    CheckBox {
                        id: showSeekBars
                        objectName: "showSeekBarsCheck"
                        text: "シークバー表示"
                        Accessible.name: text
                        readonly property bool localTransportKeys: true
                        checked: root.settings.values.show_seek_bars
                        onToggled: {
                            root.settings.update("show_seek_bars", checked)
                            checked = Qt.binding(function() { return root.settings.values.show_seek_bars })
                        }
                    }
                    KeyboardButton {
                        id: settingsButton
                        objectName: "settingsButton"
                        text: "設定"
                        checkable: true
                    }
                    KeyboardButton {
                        objectName: "fullscreenButton"
                        text: root.presentation.fullScreen ? "全画面を終了" : "全画面"
                        enabled: !root.presentation.taskbarPending
                        onClicked: root.presentation.toggle_fullscreen()
                    }
                }
                Label {
                    objectName: "candidateStatus"
                    text: [root.grid.transportMessage, root.grid.message, root.settings.candidateStatus]
                          .filter(message => message.length > 0).join(" ／ ")
                    width: Math.min(implicitWidth, barFlow.width)
                    color: root.palette.midlight
                    elide: Text.ElideRight
                    visible: text.length > 0
                    HoverHandler { id: statusHover }
                    ToolTip.visible: statusHover.hovered && truncated
                    ToolTip.text: text
                }
            }
        }
    }

    Item {
        id: tileGrid
        objectName: "tileGrid"
        anchors.fill: parent
        readonly property real gridColumns: Number(root.settings.values.cols)
        readonly property real gridRows: Number(root.settings.values.rows)
        readonly property real gap: 2
        readonly property real tileWidth: (width - (gridColumns - 1) * gap) / gridColumns
        readonly property real tileHeight: (height - (gridRows - 1) * gap) / gridRows

        Repeater {
            objectName: "tileRepeater"
            // Avoid allocating more tiles than the display can distinguish.
            model: tileGrid.tileWidth >= 3 && tileGrid.tileHeight >= 3
                   ? tileGrid.gridRows * tileGrid.gridColumns : 0
            delegate: Rectangle {
                required property int index
                objectName: "tile_" + index
                x: (index % tileGrid.gridColumns) * (tileGrid.tileWidth + tileGrid.gap)
                y: Math.floor(index / tileGrid.gridColumns) * (tileGrid.tileHeight + tileGrid.gap)
                width: tileGrid.tileWidth
                height: tileGrid.tileHeight
                color: "#151c23"
                border.color: "#303a45"
            }
        }
        Repeater {
            model: root.grid
            delegate: Rectangle {
                id: assignedTile
                required property int slotNumber
                required property var tileController
                objectName: "playbackTile_" + slotNumber
                x: (slotNumber % tileGrid.gridColumns) * (tileGrid.tileWidth + tileGrid.gap)
                y: Math.floor(slotNumber / tileGrid.gridColumns) * (tileGrid.tileHeight + tileGrid.gap)
                width: tileGrid.tileWidth
                height: tileGrid.tileHeight
                visible: assignedTile.tileController.state !== "empty" && width >= 3 && height >= 3
                color: "black"
                clip: true
                activeFocusOnTab: true
                readonly property bool keyboardInTile: root.presentation.keyboardNavigation
                    && (activeFocus || positionSlider.activeFocus || closeTileButton.activeFocus)
                readonly property bool localControls: tileHover.hovered || keyboardInTile || root.touchControls
                HoverHandler {
                    id: tileHover
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad | PointerDevice.Stylus
                }

                VideoOutput {
                    id: tileVideo
                    objectName: "tileVideoOutput_" + assignedTile.slotNumber
                    anchors.fill: parent
                    visible: assignedTile.tileController.frameVisible
                    fillMode: VideoOutput.PreserveAspectFit
                    endOfStreamPolicy: VideoOutput.KeepLastFrame
                    Component.onCompleted: root.grid.attach(assignedTile.tileController, tileVideo)
                }
                MouseArea {
                    id: tileInput
                    objectName: "tileInput_" + assignedTile.slotNumber
                    anchors.fill: parent
                    acceptedButtons: Qt.LeftButton
                    onClicked: {
                        assignedTile.forceActiveFocus(Qt.MouseFocusReason)
                        assignedTile.tileController.toggle()
                    }
                    onWheel: function(event) {
                        const point = Qt.point(event.x, event.y)
                        if ((controls.visible && controls.contains(controls.mapFromItem(tileInput, point)))
                            || (tileInfo.visible && tileInfo.contains(tileInfo.mapFromItem(tileInput, point)))) {
                            event.accepted = false
                            return
                        }
                        const angle = event.inverted ? -event.angleDelta.y : event.angleDelta.y
                        event.accepted = root.grid.wheel_tile(assignedTile.slotNumber, angle, wheelSeconds.draftText)
                    }
                }
                Label {
                    anchors.top: parent.top
                    anchors.left: parent.left
                    anchors.right: controls.left
                    anchors.margins: 4
                    text: assignedTile.tileController.message || (assignedTile.tileController.state === "loading" ? "読み込み中…" : "")
                    wrapMode: Text.Wrap
                    color: "white"
                }
                Item {
                    id: controls
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 6
                    width: closeTileButton.width
                    height: closeTileButton.height
                    visible: assignedTile.localControls
                    KeyboardButton {
                        id: closeTileButton
                        objectName: "tileClose_" + assignedTile.slotNumber
                        text: "×"
                        accessibleLabel: "動画を閉じる"
                        onClicked: root.grid.close_tile(assignedTile.slotNumber)
                    }
                }
                Rectangle {
                    id: tileInfo
                    objectName: "tileInfo_" + assignedTile.slotNumber
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: timeRow.height + positionSlider.height + 2
                    color: "#dc0b101b"
                    visible: root.settings.values.show_seek_bars || assignedTile.localControls
                    RowLayout {
                        id: timeRow
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.margins: 6
                        spacing: 6
                        Label {
                            objectName: "tileFileName_" + assignedTile.slotNumber
                            text: assignedTile.tileController.name
                            font.pixelSize: 11
                            elide: Text.ElideRight
                            Layout.fillWidth: true
                            color: root.palette.midlight
                        }
                        Label {
                            objectName: "tileTime_" + assignedTile.slotNumber
                            text: root.formatTime(assignedTile.tileController.positionMs) + " / "
                                  + root.formatTime(assignedTile.tileController.durationMs)
                            font.pixelSize: 11
                            color: root.palette.midlight
                        }
                    }
                  Slider {
                    id: positionSlider
                    objectName: "tileSeek_" + assignedTile.slotNumber
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 14
                    to: Math.max(1, assignedTile.tileController.durationMs)
                    enabled: assignedTile.tileController.durationMs > 0 && ["playing", "paused", "ended"].includes(assignedTile.tileController.state)
                    live: false
                    Accessible.name: "再生位置"
                    background: Rectangle {
                        x: positionSlider.leftPadding
                        y: positionSlider.topPadding + (positionSlider.availableHeight - height) / 2
                        width: positionSlider.availableWidth
                        height: 2
                        color: "#68728b"
                        Rectangle {
                            width: positionSlider.visualPosition * parent.width
                            height: parent.height
                            color: root.palette.highlight
                        }
                    }
                    handle: Rectangle {
                        x: positionSlider.leftPadding + positionSlider.visualPosition
                           * (positionSlider.availableWidth - width)
                        y: positionSlider.topPadding + (positionSlider.availableHeight - height) / 2
                        implicitWidth: 9
                        implicitHeight: 9
                        radius: width / 2
                        color: root.palette.highlight
                    }
                    property real valueBeforePress: 0
                    function submitSeek(): void {
                        if (!root.grid.seek_tile(assignedTile.slotNumber, value))
                            value = assignedTile.tileController.positionMs
                    }
                    onPressedChanged: {
                        if (pressed)
                            valueBeforePress = value
                        else if (value !== valueBeforePress)
                            submitSeek()
                        else
                            value = assignedTile.tileController.positionMs
                    }
                    onMoved: {
                        if (!pressed)
                            submitSeek()
                    }
                    Connections {
                        target: assignedTile.tileController
                        function onPositionChanged() {
                            if (!positionSlider.pressed)
                                positionSlider.value = assignedTile.tileController.positionMs
                        }
                    }
                }
                }
            }
        }
    }

    Pane {
        id: panel
        objectName: "settingsPanel"
        visible: settingsButton.checked
        z: 4
        anchors.right: parent.right
        anchors.top: toolbarFocus.bottom
        anchors.rightMargin: 8
        anchors.topMargin: 6
        width: Math.min(parent.width - 16, 330)
        height: Math.min(panelContents.implicitHeight + panelHeader.implicitHeight + 2 * padding + 6,
                         620, Math.max(0, parent.height - toolbarFocus.height - 14))
        padding: 10
        background: Rectangle {
            radius: 9
            color: "#ee151b28"
            border.color: root.palette.mid
        }

        RowLayout {
            id: panelHeader
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            Label { text: "設定"; font.bold: true; Layout.fillWidth: true }
            KeyboardButton {
                objectName: "closeSettings"
                text: "×"
                accessibleLabel: "設定を閉じる"
                onClicked: settingsButton.checked = false
            }
        }
        ScrollView {
            id: settingsScroll
            objectName: "settingsScroll"
            anchors.top: panelHeader.bottom
            anchors.topMargin: 6
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            contentWidth: availableWidth
            contentHeight: panelContents.implicitHeight
            Connections {
                target: root
                function onActiveFocusItemChanged() {
                    const focus = root.activeFocusItem
                    let ancestor = focus
                    while (ancestor && ancestor !== panelContents)
                        ancestor = ancestor.parent
                    if (!panel.visible || !ancestor || !focus)
                        return
                    const flickable = settingsScroll.contentItem as Flickable
                    const y = focus.mapToItem(panelContents, 0, 0).y
                    if (y < flickable.contentY)
                        flickable.contentY = y
                    else if (y + focus.height > flickable.contentY + settingsScroll.availableHeight)
                        flickable.contentY = y + focus.height - settingsScroll.availableHeight
                }
            }

            ColumnLayout {
                id: panelContents
                width: settingsScroll.availableWidth
                spacing: 8
                Label {
                    objectName: "displayArea"
                    Accessible.name: "表示領域の実ピクセル数"
                    text: "表示領域  " + root.presentation.pixelWidth + " × " + root.presentation.pixelHeight + " px"
                    color: root.palette.midlight
                }
                Label {
                    objectName: "tileCount"
                    text: "使用中 " + root.grid.occupied + " / " + (tileGrid.gridColumns * tileGrid.gridRows) + " 枠"
                    color: root.palette.midlight
                }
                SettingField {
                    key: "video_folder"
                    caption: "動画フォルダー"
                    fieldName: "folderField"
                }
                SettingField {
                    id: filterSetting
                    key: "filter_text"
                    caption: "名前の絞り込み"
                    fieldName: "filterField"
                    commitOnReturn: true
                }
                RowLayout {
                    KeyboardButton {
                        objectName: "hashPreset"
                        text: "#"
                        onClicked: filterSetting.setDraft("#")
                    }
                    KeyboardButton {
                        objectName: "plusPreset"
                        text: "+++"
                        onClicked: filterSetting.setDraft("\\+\\+\\+")
                    }
                    KeyboardButton {
                        objectName: "eitherPreset"
                        text: "# または +++"
                        onClicked: filterSetting.setDraft("#|\\+\\+\\+")
                    }
                }
                ComboBox {
                    id: filterHistory
                    readonly property bool localTransportKeys: true
                    objectName: "filterHistory"
                    Accessible.name: "絞り込み履歴"
                    Layout.fillWidth: true
                    model: root.settings.values.filter_history
                    currentIndex: -1
                    displayText: "絞り込み履歴"
                    enabled: count > 0
                    onActivated: function(index) {
                        filterSetting.setDraft(textAt(index))
                        currentIndex = -1
                    }
                }
                SettingField {
                    key: "cols"
                    caption: "列数"
                    fieldName: "columnsField"
                    enabled: root.grid.occupied === 0
                }
                SettingField {
                    key: "rows"
                    caption: "行数"
                    fieldName: "rowsField"
                    enabled: root.grid.occupied === 0
                }
                Label { text: "開始モード" }
                StartModePicker {
                    id: startMode
                    objectName: "startModeField"
                    Layout.fillWidth: true
                }
                SettingField {
                    id: panelMinutes
                    key: "minutes"
                    caption: "N（分）"
                    fieldName: "minutesField"
                    enabled: root.settings.values.start_mode !== "random"
                }
            }
        }
    }

    Rectangle {
        z: 6
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: 8
        width: Math.min(parent.width - 16, errorText.implicitWidth + 16)
        height: errorText.height + 10
        visible: errorText.text.length > 0
        radius: 6
        border.color: root.palette.mid
        color: "#f2161b28"
        Label {
            id: errorText
            objectName: "applicationMessage"
            x: 8
            y: 5
            width: parent.width - 16
            text: root.presentation.taskbarError || root.settings.error
                  || root.grid.transportMessage || root.grid.message
            wrapMode: Text.Wrap
            color: "#ffaeaa"
            Accessible.role: Accessible.AlertMessage
        }
    }

    function formatTime(ms: real): string {
        const seconds = Math.max(0, Math.floor(ms / 1000))
        return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
            .map(value => String(value).padStart(2, "0")).join(":")
    }

    component StartModePicker: ComboBox {
        id: modePicker
        implicitHeight: 30
        readonly property bool localTransportKeys: true
        readonly property var modes: ["random", "from_start", "from_end"]
        Accessible.name: "開始モード"
        model: ["ランダム", "先頭から N 分後", "末尾の N 分前"]
        currentIndex: modes.indexOf(root.settings.values.start_mode)
        onActivated: function(index) {
            root.settings.update("start_mode", modes[index])
            currentIndex = Qt.binding(function() {
                return modePicker.modes.indexOf(root.settings.values.start_mode)
            })
        }
    }

    component KeyboardButton: Button {
        id: keyButton
        property string accessibleLabel: text
        property string hint: ""
        property bool primary: false
        implicitHeight: 30
        padding: 6
        Accessible.name: accessibleLabel
        background: Rectangle {
            implicitWidth: 28
            radius: 6
            color: keyButton.primary ? (keyButton.enabled ? root.palette.highlight : "#384637")
                   : (keyButton.hovered || keyButton.checked ? "#384156" : root.palette.button)
            border.color: keyButton.visualFocus ? root.palette.highlight : root.palette.mid
        }
        contentItem: Text {
            text: keyButton.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            color: keyButton.primary && keyButton.enabled ? root.palette.highlightedText : root.palette.buttonText
            opacity: keyButton.enabled ? 1 : 0.55
            font.weight: Font.DemiBold
        }
        ToolTip.text: hint
        ToolTip.visible: hint.length > 0 && (hovered || activeFocus)
        Keys.onReturnPressed: function(event) {
            if (!event.isAutoRepeat)
                keyButton.click()
        }
        Keys.onEnterPressed: function(event) {
            if (!event.isAutoRepeat)
                keyButton.click()
        }
    }

    component SettingField: GridLayout {
        id: setting
        required property string key
        required property string caption
        required property string fieldName
        property bool commitOnReturn: false
        property string stepPrefix: ""
        property int inputWidth: 0
        property bool inlineCaption: false
        readonly property alias draftText: field.text
        function commitDraft(): bool {
            if (!enabled || !field.edited)
                return true
            const saved = root.settings.update(key, field.text)
            if (saved || !commitOnReturn)
                resetDraft()
            return saved
        }
        function setDraft(value: string): void {
            field.text = value
            field.edited = true
        }
        function resetDraft(): void {
            field.edited = false
            field.text = Qt.binding(function() { return field.savedText })
        }
        Layout.fillWidth: true
        columns: inlineCaption ? 2 : 1
        columnSpacing: 4
        rowSpacing: 2

        Label { text: setting.caption; color: root.palette.midlight; font.pixelSize: 12 }
        RowLayout {
          Layout.fillWidth: true
          spacing: 2
          TextField {
            id: field
            readonly property bool localTransportKeys: true
            objectName: setting.fieldName
            Accessible.name: setting.caption
            Layout.fillWidth: true
            Layout.preferredWidth: setting.inputWidth || implicitWidth
            Layout.preferredHeight: 30
            readonly property string savedText: root.settings.values[setting.key]
            property bool edited: false
            text: savedText

            onTextEdited: edited = true
            onAccepted: {
                if (setting.commitOnReturn)
                    setting.commitDraft()
            }
            onEditingFinished: {
                if (!setting.commitOnReturn && edited)
                    setting.commitDraft()
            }
          }
          ColumnLayout {
              visible: setting.stepPrefix.length > 0
              spacing: 1
           KeyboardButton {
              objectName: setting.stepPrefix + "Up"
              text: "▲"
              accessibleLabel: setting.caption + "を5秒増やす"
              Layout.preferredWidth: 23
              Layout.preferredHeight: 15
              padding: 1
              onClicked: {
                  if (root.settings.step_seconds(setting.key, field.text, 1))
                      setting.resetDraft()
              }
           }
           KeyboardButton {
              objectName: setting.stepPrefix + "Down"
              text: "▼"
              accessibleLabel: setting.caption + "を5秒減らす"
              Layout.preferredWidth: 23
              Layout.preferredHeight: 15
              padding: 1
              onClicked: {
                  if (root.settings.step_seconds(setting.key, field.text, -1))
                      setting.resetDraft()
              }
           }
          }
        }
    }
}
