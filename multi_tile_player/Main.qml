pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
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
    readonly property alias transportSeekSeconds: seekSeconds.draftText
    readonly property bool transportPickerOpen: filterHistory.popup.visible || startMode.popup.visible
    onClosing: settings.close_all()

    header: ToolBar {
      implicitHeight: toolbarContents.implicitHeight + 8
      ColumnLayout {
        id: toolbarContents
        anchors.fill: parent
        anchors.leftMargin: 8
        anchors.rightMargin: 8
        anchors.topMargin: 4
        anchors.bottomMargin: 4
        RowLayout {
            KeyboardButton {
                id: settingsButton
                objectName: "settingsButton"
                text: "設定"
                Accessible.name: "設定"
                checkable: true
            }
            KeyboardButton {
                objectName: "openButton"
                text: "開く"
                enabled: !root.settings.opening && !root.grid.busy
                         && root.grid.occupied < tileGrid.gridColumns * tileGrid.gridRows
                         && root.settings.values.video_folder.trim().length > 0
                         && root.settings.filter_valid(filterSetting.draftText)
                onClicked: {
                    if (root.settings.open_tiles(filterSetting.draftText))
                        filterSetting.resetDraft()
                }
            }
            KeyboardButton {
                objectName: "allSeekBack"
                text: "⏪"
                accessibleLabel: "秒戻し"
                hint: "秒戻し（←）"
                Layout.preferredWidth: 42
                enabled: root.grid.occupied > 0 && root.settings.seconds_valid(seekSeconds.draftText)
                onClicked: root.grid.seek_all(seekSeconds.draftText, -1)
            }
            KeyboardButton {
                objectName: "allPlayPause"
                text: "⏯"
                accessibleLabel: "全て再生／一時停止"
                hint: "全て再生／一時停止（Space）"
                Layout.preferredWidth: 42
                enabled: root.grid.occupied > 0
                onClicked: root.grid.toggle_all()
            }
            KeyboardButton {
                objectName: "allSeekForward"
                text: "⏩"
                accessibleLabel: "秒送り"
                hint: "秒送り（→）"
                Layout.preferredWidth: 42
                enabled: root.grid.occupied > 0 && root.settings.seconds_valid(seekSeconds.draftText)
                onClicked: root.grid.seek_all(seekSeconds.draftText, 1)
            }
            KeyboardButton {
                objectName: "endAllButton"
                text: "全て終了"
                onClicked: root.settings.close_all()
            }
            Item { Layout.fillWidth: true }
        }
        RowLayout {
            SettingField {
                id: seekSeconds
                key: "seek_seconds"
                caption: "移動秒数"
                fieldName: "seekSecondsField"
                stepPrefix: "seekSeconds"
                Layout.fillWidth: false
            }
            SettingField {
                id: wheelSeconds
                key: "wheel_seconds"
                caption: "ホイール秒数"
                fieldName: "wheelSecondsField"
                stepPrefix: "wheelSeconds"
                Layout.fillWidth: false
            }
            Label {
                objectName: "candidateStatus"
                text: [root.grid.transportMessage, root.grid.message, root.settings.candidateStatus]
                      .filter(message => message.length > 0).join(" ／ ")
                elide: Text.ElideRight
                Layout.fillWidth: root.settings.error.length === 0
                visible: root.settings.error.length === 0
                HoverHandler { id: statusHover }
                ToolTip.visible: statusHover.hovered && truncated
                ToolTip.text: text
            }
            Label {
                text: root.settings.error
                color: "#b12c24"
                visible: root.settings.error.length > 0
                Layout.fillWidth: visible
                elide: Text.ElideRight
                Accessible.role: Accessible.AlertMessage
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
        readonly property real tileWidth: width / gridColumns
        readonly property real tileHeight: height / gridRows

        Repeater {
            objectName: "tileRepeater"
            // Avoid allocating more tiles than the display can distinguish.
            model: tileGrid.tileWidth >= 3 && tileGrid.tileHeight >= 3
                   ? tileGrid.gridRows * tileGrid.gridColumns : 0
            delegate: Rectangle {
                required property int index
                objectName: "tile_" + index
                x: (index % tileGrid.gridColumns) * tileGrid.tileWidth
                y: Math.floor(index / tileGrid.gridColumns) * tileGrid.tileHeight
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
                x: (slotNumber % tileGrid.gridColumns) * tileGrid.tileWidth
                y: Math.floor(slotNumber / tileGrid.gridColumns) * tileGrid.tileHeight
                width: tileGrid.tileWidth
                height: tileGrid.tileHeight
                visible: assignedTile.tileController.state !== "empty" && width >= 3 && height >= 3
                color: "black"
                clip: true
                activeFocusOnTab: true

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
                        assignedTile.forceActiveFocus()
                        assignedTile.tileController.toggle()
                    }
                    onWheel: function(event) {
                        const point = Qt.point(event.x, event.y)
                        if (controls.contains(controls.mapFromItem(tileInput, point))
                            || positionSlider.contains(positionSlider.mapFromItem(tileInput, point))) {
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
                Row {
                    id: controls
                    anchors.right: parent.right
                    anchors.top: parent.top
                    spacing: 2
                    KeyboardButton {
                        objectName: "tilePlayPause_" + assignedTile.slotNumber
                        text: assignedTile.tileController.state === "playing" ? "一時停止" : "再生"
                        enabled: ["playing", "paused", "ended"].includes(assignedTile.tileController.state)
                        onClicked: assignedTile.tileController.toggle()
                    }
                    KeyboardButton {
                        objectName: "tileClose_" + assignedTile.slotNumber
                        text: "閉じる"
                        onClicked: root.grid.close_tile(assignedTile.slotNumber)
                    }
                }
                Slider {
                    id: positionSlider
                    objectName: "tileSeek_" + assignedTile.slotNumber
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: Math.max(16, implicitHeight)
                    to: Math.max(1, assignedTile.tileController.durationMs)
                    enabled: assignedTile.tileController.durationMs > 0 && ["playing", "paused", "ended"].includes(assignedTile.tileController.state)
                    live: false
                    Accessible.name: "再生位置"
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

    Pane {
        id: panel
        objectName: "settingsPanel"
        visible: settingsButton.checked
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: Math.min(parent.width, 340)

        ScrollView {
            anchors.fill: parent
            contentWidth: availableWidth

            ColumnLayout {
                width: parent.width
                spacing: 8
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
                ComboBox {
                    id: startMode
                    readonly property bool localTransportKeys: true
                    objectName: "startModeField"
                    Accessible.name: "開始モード"
                    Layout.fillWidth: true
                    model: ["ランダム", "先頭から N 分後", "末尾の N 分前"]
                    readonly property var modes: ["random", "from_start", "from_end"]
                    currentIndex: modes.indexOf(root.settings.values.start_mode)
                    onActivated: function(index) {
                        root.settings.update("start_mode", modes[index])
                        currentIndex = Qt.binding(function() {
                            return startMode.modes.indexOf(root.settings.values.start_mode)
                        })
                    }
                }
                SettingField {
                    key: "minutes"
                    caption: "N（分）"
                    fieldName: "minutesField"
                    enabled: root.settings.values.start_mode !== "random"
                }
                CheckBox {
                    id: showSeekBars
                    readonly property bool localTransportKeys: true
                    objectName: "showSeekBarsCheck"
                    text: "シークバー表示"
                    checked: root.settings.values.show_seek_bars
                    onToggled: {
                        root.settings.update("show_seek_bars", checked)
                        checked = Qt.binding(function() { return root.settings.values.show_seek_bars })
                    }
                }
            }
        }
    }

    component KeyboardButton: Button {
        id: keyButton
        property string accessibleLabel: text
        property string hint: ""
        Accessible.name: accessibleLabel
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

    component SettingField: ColumnLayout {
        id: setting
        required property string key
        required property string caption
        required property string fieldName
        property bool commitOnReturn: false
        property string stepPrefix: ""
        readonly property alias draftText: field.text
        function setDraft(value: string): void {
            field.text = value
            field.edited = true
        }
        function resetDraft(): void {
            field.edited = false
            field.text = Qt.binding(function() { return field.savedText })
        }
        Layout.fillWidth: true
        spacing: 2

        Label { text: setting.caption }
        RowLayout {
          Layout.fillWidth: true
          spacing: 2
          TextField {
            id: field
            readonly property bool localTransportKeys: true
            objectName: setting.fieldName
            Accessible.name: setting.caption
            Layout.fillWidth: true
            Layout.preferredWidth: setting.stepPrefix ? 50 : implicitWidth
            readonly property string savedText: root.settings.values[setting.key]
            property bool edited: false
            text: savedText

            function commit(): void {
                if (root.settings.update(setting.key, text) || !setting.commitOnReturn)
                    setting.resetDraft()
            }

            onTextEdited: edited = true
            onAccepted: {
                if (setting.commitOnReturn)
                    commit()
            }
            onEditingFinished: {
                if (!setting.commitOnReturn && edited)
                    commit()
            }
          }
          KeyboardButton {
              objectName: setting.stepPrefix + "Up"
              visible: setting.stepPrefix.length > 0
              text: "▲"
              accessibleLabel: setting.caption + "を5秒増やす"
              Layout.preferredWidth: 28
              onClicked: {
                  if (root.settings.step_seconds(setting.key, field.text, 1))
                      setting.resetDraft()
              }
          }
          KeyboardButton {
              objectName: setting.stepPrefix + "Down"
              visible: setting.stepPrefix.length > 0
              text: "▼"
              accessibleLabel: setting.caption + "を5秒減らす"
              Layout.preferredWidth: 28
              onClicked: {
                  if (root.settings.step_seconds(setting.key, field.text, -1))
                      setting.resetDraft()
              }
          }
        }
    }
}
