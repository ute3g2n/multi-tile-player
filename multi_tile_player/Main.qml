pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs
import QtQuick.Layouts
import QtMultimedia
import QtQuick.Shapes

ApplicationWindow {
    id: root
    objectName: "mainWindow"
    visible: true
    width: 1000
    height: 680
    minimumWidth: 360
    minimumHeight: 300
    title: "Multi-Tile Player"
    color: "#0a0c0f"
    required property var settings
    required property var grid
    required property var presentation
    property bool barPinned: false
    property bool operationBarOpen: false
    property bool touchControls: presentation.touchAvailable
    readonly property bool openingVideos: settings.opening || grid.busy
    readonly property string moveStatusText: "移動中"
    readonly property bool operationBarPinned: barPinned || settings.values.show_operation_bar
    readonly property bool keepBarOpen: operationBarPinned || settingsButton.checked || openChoices.visible
                                       || openingVideos || grid.moving
                                       || edgeHover.hovered || barHover.hovered
                                       || (presentation.keyboardNavigation
                                           && (toolbarFocus.activeFocus || keyboardEntry.activeFocus))
                                       || transportPickerOpen
    readonly property alias transportSeekSeconds: seekSeconds.draftText
    readonly property bool transportPickerOpen: filterHistory.popup.visible
                                                || startMode.popup.visible || toolbarMode.popup.visible
                                                || videoFolderDialog.visible
    readonly property color controlSurface: "#4d090e15"
    readonly property color controlHover: "#a6111820"
    readonly property color controlLine: "#30ffffff"
    readonly property color overlayText: "#f1f4f8"
    onKeepBarOpenChanged: {
        if (keepBarOpen) {
            hideBar.stop()
            operationBarOpen = true
        } else {
            hideBar.restart()
        }
    }
    palette.window: "#0a0c0f"
    palette.base: "#101315"
    palette.text: "#f4f6f7"
    palette.windowText: "#f4f6f7"
    palette.button: "#24292e"
    palette.buttonText: "#f4f6f7"
    palette.midlight: "#abb2b8"
    palette.mid: "#35ffffff"
    palette.highlight: "#83efce"
    palette.highlightedText: "#0e211e"
    onClosing: settings.close_all()
    onActiveChanged: {
        if (!active)
            openChoices.close()
    }
    Component.onCompleted: {
        if (keepBarOpen)
            operationBarOpen = true
    }

    FolderDialog {
        id: videoFolderDialog
        objectName: "videoFolderDialog"
        title: "動画フォルダーを選択"
        parentWindow: root
        onAccepted: {
            if (root.settings.select_video_folder(selectedFolder))
                folderSetting.resetDraft()
        }
    }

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
        visible: !root.settings.values.show_operation_bar && (root.touchControls || keyboardEntry.activeFocus)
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
            height: barFlow.implicitHeight + 16
            background: Rectangle {
                color: "#70060a10"
                gradient: Gradient {
                    GradientStop { position: 0; color: "#70060a10" }
                    GradientStop { position: 0.55; color: "#48060a10" }
                    GradientStop { position: 1; color: "#00060a10" }
                }
            }
            HoverHandler {
                id: barHover
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad | PointerDevice.Stylus
            }

            Flow {
                id: barFlow
                x: 12
                y: 8
                width: Math.max(0, parent.width - 24)
                spacing: 6

                Row {
                    id: brand
                    visible: barFlow.width >= 1300
                    height: 44
                    spacing: 8
                    Grid {
                        anchors.verticalCenter: parent.verticalCenter
                        columns: 2
                        spacing: 2
                        rotation: -8
                        Repeater {
                            model: 4
                            Rectangle {
                                required property int index
                                width: 10
                                height: 10
                                radius: 3
                                color: index === 0 || index === 3 ? root.palette.highlight : "#46bba5"
                            }
                        }
                    }
                    Label {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "Multi-Tile Player"
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }
                }

                ControlGroup {
                    id: startControls
                    StartModePicker { id: toolbarMode; objectName: "toolbarStartMode"; compact: true }
                    SettingField {
                        id: toolbarMinutes
                        key: "minutes"
                        caption: "開始位置（分）"
                        shortCaption: "分"
                        fieldName: "toolbarMinutesField"
                        inlineCaption: true
                        captionAfter: true
                        compact: true
                        inputWidth: 32
                        opacity: enabled ? 1 : 0
                        enabled: root.settings.values.start_mode !== "random"
                    }
                }
                ControlGroup {
                    id: launchControls
                    KeyboardButton {
                        id: moveButton
                        objectName: "moveToStartButton"
                        readonly property bool randomMode: root.settings.values.start_mode === "random"
                        text: root.grid.moving ? root.moveStatusText : "移動"
                        implicitWidth: Math.max(implicitContentWidth, movingText.width) + leftPadding + rightPadding
                        compact: true
                        grouped: true
                        accessibleLabel: root.grid.moving ? root.moveStatusText : "開いている動画を指定の開始位置へ移動"
                        hint: "指定の開始位置へ移動して一時停止"
                        enabled: !root.grid.moving && !root.openingVideos && root.grid.hasReadyTiles
                                 && (randomMode || (root.settings.minutes_valid(toolbarMinutes.draftText)
                                     && (!settingsButton.checked || root.settings.minutes_valid(panelMinutes.draftText))))
                        TextMetrics {
                            id: movingText
                            font: moveButton.contentItem.font
                            text: root.moveStatusText
                        }
                        onClicked: {
                            if (randomMode || (toolbarMinutes.commitDraft() && panelMinutes.commitDraft()))
                                root.grid.request_move(root.settings.values.start_mode, toolbarMinutes.draftText)
                        }
                    }
                    KeyboardButton {
                        id: openButton
                        objectName: "openButton"
                        text: root.openingVideos ? loadingText.text : "開く"
                        accessibleLabel: root.openingVideos ? "読み込み中" : "開く"
                        implicitWidth: Math.max(implicitContentWidth, loadingText.width) + leftPadding + rightPadding
                        primary: canFillVacancies || hasOpenChoices
                        compact: true
                        grouped: true
                        hoverEnabled: true
                        readonly property bool ready: !root.openingVideos && !root.grid.moving
                        readonly property bool validSettings: root.settings.values.video_folder.trim().length > 0
                                                              && root.settings.filter_valid(filterSetting.draftText)
                        readonly property bool canFillVacancies: ready && validSettings
                            && root.grid.occupied < tileGrid.gridColumns * tileGrid.gridRows
                        readonly property bool hasOpenChoices: ready && root.grid.hasReadyTiles
                        enabled: canFillVacancies || hasOpenChoices
                        TextMetrics {
                            id: loadingText
                            font: openButton.contentItem.font
                            text: "読込中"
                        }
                        function openVideos(reopen: bool): void {
                            if (reopen ? !hasOpenChoices || !validSettings : !canFillVacancies)
                                return
                            openChoices.close()
                            if (!toolbarMinutes.commitDraft() || !panelMinutes.commitDraft())
                                return
                            if (reopen)
                                root.settings.request_reopen(filterSetting.draftText)
                            else if (root.settings.open_tiles(filterSetting.draftText))
                                filterSetting.resetDraft()
                        }
                        Connections {
                            target: root.settings
                            function onReopenSucceeded(): void { filterSetting.resetDraft() }
                        }
                        onClicked: openVideos(false)
                        onHoveredChanged: {
                            if (hovered && hasOpenChoices)
                                openChoices.open()
                            else if (openChoices.visible)
                                openMenuDismiss.restart()
                        }
                        onHasOpenChoicesChanged: {
                            if (!hasOpenChoices)
                                openChoices.close()
                        }
                        Keys.onDownPressed: {
                            if (hasOpenChoices) {
                                openChoices.open()
                                if (openMissingMenuItem.enabled)
                                    openMissingMenuItem.forceActiveFocus(Qt.TabFocusReason)
                                else if (reopenAllMenuItem.enabled)
                                    reopenAllMenuItem.forceActiveFocus(Qt.TabFocusReason)
                            }
                        }

                        Popup {
                            id: openChoices
                            y: openButton.height
                            width: 150
                            margins: 8
                            padding: 0
                            closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                            background: Rectangle {
                                radius: 8
                                color: "#fa191d20"
                                border.color: root.controlLine
                            }
                            contentItem: Item {
                                readonly property bool localTransportKeys: true
                                implicitHeight: menuButtons.implicitHeight + 8
                                MouseArea { anchors.fill: parent }
                                HoverHandler {
                                    id: openChoiceHover
                                    onHoveredChanged: {
                                        if (hovered)
                                            openMenuDismiss.stop()
                                        else
                                            openMenuDismiss.restart()
                                    }
                                }
                                ColumnLayout {
                                    id: menuButtons
                                    anchors.fill: parent
                                    anchors.margins: 4
                                    spacing: 2
                                    KeyboardButton {
                                        id: openMissingMenuItem
                                        objectName: "openMissingMenuItem"
                                        text: "不足分を開く"
                                        compact: true
                                        grouped: true
                                        Layout.fillWidth: true
                                        enabled: openButton.canFillVacancies
                                        onClicked: openButton.openVideos(false)
                                    }
                                    KeyboardButton {
                                        id: reopenAllMenuItem
                                        objectName: "reopenAllMenuItem"
                                        text: "全て開き直す"
                                        compact: true
                                        grouped: true
                                        Layout.fillWidth: true
                                        enabled: openButton.hasOpenChoices && openButton.validSettings
                                        onClicked: openButton.openVideos(true)
                                    }
                                }
                            }
                            Timer {
                                id: openMenuDismiss
                                interval: 180
                                onTriggered: {
                                    if (!openButton.hovered && !openChoiceHover.hovered && !openChoices.activeFocus)
                                        openChoices.close()
                                }
                            }
                        }
                    }
                    KeyboardButton {
                        objectName: "endAllButton"
                        text: "全て終了"
                        compact: true
                        grouped: true
                        onClicked: root.presentation.end_all()
                    }
                }
                Item {
                    readonly property real leftWidth: brand.width + startControls.width + launchControls.width
                    readonly property real rightWidth: timingControls.width + viewControls.width
                    readonly property real available: barFlow.width - leftWidth - rightWidth
                                                      - transportControls.width - 7 * barFlow.spacing
                    width: Math.min(available, (barFlow.width - transportControls.width) / 2
                                    - leftWidth - 4 * barFlow.spacing)
                    height: 1
                    visible: brand.visible && width >= 8
                }
                ControlGroup {
                    id: transportControls
                    KeyboardButton {
                        objectName: "allSeekBack"
                        text: "◀◀"
                        compact: true
                        grouped: true
                        accessibleLabel: "秒戻し"
                        hint: "秒戻し（←）"
                        enabled: !root.grid.moving && root.grid.occupied > 0
                                 && root.settings.seconds_valid(seekSeconds.draftText)
                        onClicked: root.grid.seek_all(seekSeconds.draftText, -1)
                    }
                    KeyboardButton {
                        objectName: "allPlayPause"
                        text: root.grid.anyPlaying ? "Ⅱ" : "▶"
                        roundAccent: true
                        compact: true
                        grouped: true
                        accessibleLabel: "全て再生／一時停止"
                        hint: "全て再生／一時停止（Space）"
                        enabled: !root.grid.moving && root.grid.occupied > 0
                        onClicked: root.grid.toggle_all()
                    }
                    KeyboardButton {
                        objectName: "allSeekForward"
                        text: "▶▶"
                        compact: true
                        grouped: true
                        accessibleLabel: "秒送り"
                        hint: "秒送り（→）"
                        enabled: !root.grid.moving && root.grid.occupied > 0
                                 && root.settings.seconds_valid(seekSeconds.draftText)
                        onClicked: root.grid.seek_all(seekSeconds.draftText, 1)
                    }
                }
                Item {
                    width: barFlow.width - (brand.width + startControls.width + launchControls.width
                           + transportControls.width + timingControls.width + viewControls.width
                           + 7 * barFlow.spacing) - (transportControls.x - launchControls.x
                           - launchControls.width - 2 * barFlow.spacing)
                    height: 1
                    visible: brand.visible && width >= 8
                }
                ControlGroup {
                    id: timingControls
                    SettingField {
                        id: seekSeconds
                        key: "seek_seconds"
                        caption: "移動秒数"
                        fieldName: "seekSecondsField"
                        stepPrefix: "seekSeconds"
                        inlineCaption: true
                        compact: true
                        inputWidth: 32
                    }
                    SettingField {
                        id: wheelSeconds
                        key: "wheel_seconds"
                        caption: "ホイール秒数"
                        fieldName: "wheelSecondsField"
                        stepPrefix: "wheelSeconds"
                        inlineCaption: true
                        compact: true
                        inputWidth: 32
                    }
                }
                Item {
                    width: barFlow.width - startControls.width - launchControls.width - transportControls.width
                           - timingControls.width - viewControls.width - 5 * barFlow.spacing
                    height: 1
                    visible: barFlow.width < 1276 && width >= 8
                }
                ControlGroup {
                    id: viewControls
                    ToolbarCheckBox {
                        objectName: "showOperationBarCheck"
                        text: "バー常時表示"
                        Accessible.name: "上部バーを常時表示"
                        checked: root.settings.values.show_operation_bar
                        onToggled: {
                            if (root.settings.update("show_operation_bar", checked))
                                root.barPinned = false
                            checked = Qt.binding(function() { return root.settings.values.show_operation_bar })
                        }
                    }
                    ToolbarCheckBox {
                        id: showSeekBars
                        objectName: "showSeekBarsCheck"
                        text: "シークバー"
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
                        compact: true
                        grouped: true
                        checkable: true
                    }
                    KeyboardButton {
                        objectName: "fullscreenButton"
                        text: "⛶"
                        accessibleLabel: root.presentation.fullScreen ? "全画面を終了" : "全画面"
                        hint: accessibleLabel
                        labelSize: 18
                        compact: true
                        grouped: true
                        enabled: !root.presentation.taskbarPending
                        onClicked: root.presentation.toggle_fullscreen()
                    }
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
        readonly property real gap: width < 630 ? 4 : 8
        readonly property real cornerRadius: Math.min(12, tileWidth / 2, tileHeight / 2)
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
                color: "#131619"
                radius: tileGrid.cornerRadius
                border.color: "#13ffffff"
            }
        }
        Repeater {
            model: root.grid
            delegate: Rectangle {
                id: assignedTile
                required property int slotNumber
                required property var tileController
                required property bool openingPending
                required property bool openingQueued
                required property bool movingPending
                required property bool movingQueued
                objectName: "playbackTile_" + slotNumber
                x: (slotNumber % tileGrid.gridColumns) * (tileGrid.tileWidth + tileGrid.gap)
                y: Math.floor(slotNumber / tileGrid.gridColumns) * (tileGrid.tileHeight + tileGrid.gap)
                width: tileGrid.tileWidth
                height: tileGrid.tileHeight
                visible: (openingPending || tileController.state !== "empty") && width >= 3 && height >= 3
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
                    enabled: !assignedTile.openingPending && !assignedTile.movingPending
                    acceptedButtons: Qt.LeftButton
                    onClicked: function(mouse) {
                        const point = Qt.point(mouse.x, mouse.y)
                        if (tileInfo.visible && tileInfo.contains(tileInfo.mapFromItem(tileInput, point)))
                            return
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
                    text: assignedTile.tileController.message
                    wrapMode: Text.Wrap
                    color: "white"
                }
                TileLoading {
                    indicatorName: "tileLoading_" + assignedTile.slotNumber
                    queued: assignedTile.openingQueued
                    visible: assignedTile.openingPending && !root.settings.reopenPreview
                }
                Rectangle {
                    anchors.fill: parent
                    color: "#55000000"
                    visible: assignedTile.movingPending

                    TileLoading {
                        indicatorName: "tileMoveLoading_" + assignedTile.slotNumber
                        queued: assignedTile.movingQueued
                        activeText: root.moveStatusText
                    }
                }
                Item {
                    id: controls
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 6
                    readonly property bool barStaysOpen: root.operationBarPinned || root.touchControls || root.grid.moving
                        || settingsButton.checked || root.presentation.keyboardNavigation || root.transportPickerOpen
                    anchors.topMargin: root.operationBarOpen && barStaysOpen
                        ? Math.max(6, Math.min(assignedTile.height - height - tileInfo.height - 6,
                                               toolbarFocus.height - assignedTile.y + 6))
                        : 6
                    width: closeTileButton.width
                    height: closeTileButton.height
                    visible: assignedTile.localControls
                    KeyboardButton {
                        id: closeTileButton
                        objectName: "tileClose_" + assignedTile.slotNumber
                        text: "×"
                        compact: true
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
                    readonly property int seekRailHeight: 15
                    height: timeRow.height + seekRailHeight + 3
                    color: "#b8020609"
                    clip: true
                    gradient: Gradient {
                        GradientStop { position: 0; color: "#00060a10" }
                        GradientStop { position: 0.35; color: "#79020609" }
                        GradientStop { position: 1; color: tileInfo.color }
                    }
                    visible: root.settings.values.show_seek_bars || assignedTile.localControls
                    RowLayout {
                        id: timeRow
                        readonly property bool showTitle: width >= tileTime.implicitWidth + 38
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        anchors.topMargin: 2
                        spacing: 6
                        Label {
                            objectName: "tileFileName_" + assignedTile.slotNumber
                            text: assignedTile.tileController.name
                            font.pixelSize: assignedTile.width >= 300 ? 14 : 11
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                            visible: timeRow.showTitle
                            Layout.fillWidth: true
                            color: "#e2e9f1"
                        }
                        Label {
                            id: tileTime
                            objectName: "tileTime_" + assignedTile.slotNumber
                            readonly property string currentTime: root.formatTime(assignedTile.tileController.positionMs)
                            readonly property string totalTime: root.formatTime(assignedTile.tileController.durationMs)
                            text: timeRow.width >= 103 ? currentTime + " / " + totalTime : currentTime
                            Accessible.name: currentTime + " / " + totalTime
                            elide: Text.ElideRight
                            Layout.fillWidth: !timeRow.showTitle
                            Layout.minimumWidth: 0
                            Layout.maximumWidth: Math.max(0, timeRow.width)
                            horizontalAlignment: Text.AlignRight
                            font.family: "Consolas"
                            font.pixelSize: 12
                            color: root.overlayText
                        }
                    }
                  Slider {
                    id: positionSlider
                    objectName: "tileSeek_" + assignedTile.slotNumber
                    anchors.fill: parent
                    topPadding: padding + parent.height - tileInfo.seekRailHeight
                    leftPadding: 8
                    rightPadding: 8
                    hoverEnabled: true
                    to: Math.max(1, assignedTile.tileController.durationMs)
                    enabled: !assignedTile.movingPending && assignedTile.tileController.durationMs > 0
                             && ["playing", "paused", "ended"].includes(assignedTile.tileController.state)
                    live: false
                    Accessible.name: "再生位置"
                    background: Rectangle {
                        x: positionSlider.leftPadding
                        y: positionSlider.topPadding + (positionSlider.availableHeight - height) / 2
                        width: positionSlider.availableWidth
                        height: assignedTile.width >= 300 ? 3 : 2
                        radius: height / 2
                        color: positionSlider.hovered || positionSlider.visualFocus ? "#a9ffffff" : "#45ffffff"
                        Rectangle {
                            width: positionSlider.visualPosition * parent.width
                            height: parent.height
                            radius: 1
                            color: positionSlider.hovered || positionSlider.visualFocus ? root.palette.highlight : "#db83efce"
                        }
                    }
                    handle: Rectangle {
                        x: positionSlider.leftPadding + positionSlider.visualPosition
                           * (positionSlider.availableWidth - width)
                        y: positionSlider.topPadding + (positionSlider.availableHeight - height) / 2
                        implicitWidth: positionSlider.hovered || positionSlider.pressed || positionSlider.visualFocus ? 9 : 6
                        implicitHeight: implicitWidth
                        visible: positionSlider.hovered || positionSlider.pressed || positionSlider.visualFocus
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
                Shape {
                    anchors.fill: parent
                    ShapePath {
                        fillRule: ShapePath.OddEvenFill
                        fillColor: root.color
                        strokeWidth: -1
                        PathSvg {
                            path: {
                                const w = assignedTile.width
                                const h = assignedTile.height
                                const r = tileGrid.cornerRadius
                                return `M 0 0 H ${w} V ${h} H 0 Z
                                        M ${r} 0 H ${w-r} Q ${w} 0 ${w} ${r}
                                        V ${h-r} Q ${w} ${h} ${w-r} ${h}
                                        H ${r} Q 0 ${h} 0 ${h-r} V ${r} Q 0 0 ${r} 0 Z`
                            }
                        }
                    }
                }
            }
        }
    }

    Item {
        anchors.fill: tileGrid
        visible: root.settings.reopenPreview
        z: tileGrid.z + 1

        Repeater {
            model: root.settings.reopenPreview && tileGrid.tileWidth >= 3 && tileGrid.tileHeight >= 3
                   ? tileGrid.gridRows * tileGrid.gridColumns : 0
            delegate: Rectangle {
                required property int index
                x: (index % tileGrid.gridColumns) * (tileGrid.tileWidth + tileGrid.gap)
                y: Math.floor(index / tileGrid.gridColumns) * (tileGrid.tileHeight + tileGrid.gap)
                width: tileGrid.tileWidth
                height: tileGrid.tileHeight
                color: "#99131619"
                radius: tileGrid.cornerRadius

                MouseArea { anchors.fill: parent }

                TileLoading { indicatorName: "reopenLoading_" + index }
            }
        }
    }

    component TileLoading: Column {
        id: loading
        required property string indicatorName
        property bool queued: false
        property string activeText: "読み込み中"
        readonly property string status: queued ? "順番待ち" : activeText
        anchors.centerIn: parent
        spacing: 4
        BusyIndicator {
            id: spinner
            objectName: loading.indicatorName
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.min(32, loading.parent.width, loading.parent.height)
            height: width
            padding: 0
            running: loading.visible
            Accessible.name: loading.status
            contentItem: Item {
                id: wheel
                RotationAnimator on rotation {
                    from: 0
                    to: 360
                    duration: 1000
                    loops: Animation.Infinite
                    running: spinner.running
                }
                Repeater {
                    model: 8
                    Rectangle {
                        required property int index
                        readonly property real angle: index * Math.PI / 4
                        x: (wheel.width - width) / 2 + wheel.width * 0.34 * Math.cos(angle)
                        y: (wheel.height - height) / 2 + wheel.height * 0.34 * Math.sin(angle)
                        width: wheel.width / 7
                        height: width
                        radius: width / 2
                        color: root.palette.highlight
                        opacity: (index + 2) / 9
                    }
                }
            }
        }
        Label {
            objectName: loading.indicatorName + "_status"
            anchors.horizontalCenter: parent.horizontalCenter
            visible: loading.parent.width >= 88 && loading.parent.height >= 62
            text: loading.status
            color: root.palette.windowText
            font.pixelSize: 11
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
        width: Math.min(parent.width - 24, 330)
        height: Math.min(panelContents.implicitHeight + panelHeader.implicitHeight + 2 * padding + 6,
                         620, Math.max(0, parent.height - toolbarFocus.height - 14))
        padding: 10
        background: Rectangle {
            radius: 9
            color: "#f7171a1e"
            border.color: root.palette.mid
        }

        RowLayout {
            id: panelHeader
            anchors.top: parent.top
            anchors.left: parent.left
            anchors.right: parent.right
            Label { text: "設定"; font.pixelSize: 16; font.bold: true; Layout.fillWidth: true }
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
                RowLayout {
                    Layout.fillWidth: true
                    SettingField {
                        id: folderSetting
                        key: "video_folder"
                        caption: "動画フォルダー"
                        fieldName: "folderField"
                    }
                    KeyboardButton {
                        objectName: "browseVideoFolder"
                        text: "参照…"
                        accessibleLabel: "動画フォルダーを選択"
                        Layout.alignment: Qt.AlignBottom
                        onClicked: {
                            videoFolderDialog.currentFolder = root.settings.video_folder_location()
                            videoFolderDialog.open()
                        }
                    }
                }
                Label {
                    objectName: "scanIssues"
                    text: root.settings.candidateStatus
                    visible: text.length > 0
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: root.palette.midlight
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
        width: Math.min(parent.width - 24, errorText.implicitWidth + 16)
        height: errorText.height + 10
        visible: errorText.text.length > 0
        radius: 6
        border.color: root.palette.mid
        color: "#f2171a1e"
        Label {
            id: errorText
            objectName: "applicationMessage"
            x: 8
            y: 5
            width: parent.width - 24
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

    component ControlGroup: Control {
        id: controlGroup
        default property alias controls: controlRow.data
        leftPadding: 3
        rightPadding: 3
        implicitWidth: controlRow.implicitWidth + leftPadding + rightPadding
        implicitHeight: 44
        contentItem: RowLayout { id: controlRow; spacing: 5 }
    }

    component StartModePicker: ComboBox {
        id: modePicker
        property bool compact: false
        implicitHeight: 30
        readonly property bool localTransportKeys: true
        readonly property var modes: ["random", "from_start", "from_end"]
        Accessible.name: "開始モード"
        model: ["ランダム", "先頭から N 分後", "末尾の N 分前"]
        currentIndex: modes.indexOf(root.settings.values.start_mode)
        displayText: compact ? (["ランダム", "先頭から", "末尾から"][Math.max(0, currentIndex)]) : currentText
        popup.width: Math.max(modePicker.width, 155)
        font.pixelSize: compact ? 12 : 14
        popup.padding: 4
        popup.background: Rectangle {
            radius: 8
            color: "#fa191d20"
            border.color: root.controlLine
        }
        delegate: ItemDelegate {
            id: modeOption
            required property int index
            required property string modelData
            text: modelData
            width: modePicker.popup.availableWidth
            implicitHeight: 30
            leftPadding: 9
            highlighted: modePicker.highlightedIndex === index
            contentItem: Text {
                text: modeOption.text
                color: modeOption.index === modePicker.currentIndex ? root.palette.highlight : root.overlayText
                font.pixelSize: 12
                verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle {
                radius: 5
                color: modeOption.highlighted ? root.controlHover : "transparent"
            }
        }
        indicator: Text {
            x: modePicker.width - width - 9
            y: (modePicker.height - height) / 2
            text: "▾"
            color: root.overlayText
            font.pixelSize: 13
        }
        background: Rectangle {
            implicitWidth: modePicker.compact ? 80 : 140
            radius: 9
            color: modePicker.hovered ? root.controlHover : root.controlSurface
            border.color: modePicker.visualFocus ? root.palette.highlight
                        : root.controlLine
        }
        onActivated: function(index) {
            root.settings.update("start_mode", modes[index])
            currentIndex = Qt.binding(function() {
                return modePicker.modes.indexOf(root.settings.values.start_mode)
            })
        }
    }

    component ToolbarCheckBox: CheckBox {
        id: toolbarCheck
        implicitHeight: 30
        leftPadding: 4
        rightPadding: 4
        spacing: 6
        Accessible.name: text
        readonly property bool localTransportKeys: true
        indicator: Rectangle {
            x: toolbarCheck.leftPadding
            y: (toolbarCheck.height - height) / 2
            implicitWidth: 26
            implicitHeight: 15
            radius: height / 2
            color: toolbarCheck.checked ? root.palette.highlight : "#42494f"
            border.color: toolbarCheck.visualFocus ? "white" : "transparent"
            Rectangle {
                x: toolbarCheck.checked ? parent.width - width - 3 : 3
                anchors.verticalCenter: parent.verticalCenter
                width: 9
                height: width
                radius: width / 2
                color: toolbarCheck.checked ? root.palette.highlightedText : "white"
                Behavior on x { NumberAnimation { duration: 120 } }
            }
        }
        contentItem: Text {
            text: toolbarCheck.text
            leftPadding: toolbarCheck.indicator.width + toolbarCheck.spacing
            color: root.overlayText
            font.pixelSize: 12
            verticalAlignment: Text.AlignVCenter
        }
    }

    component KeyboardButton: Button {
        id: keyButton
        property string accessibleLabel: text
        property string hint: ""
        property bool primary: false
        property bool roundAccent: false
        property bool compact: false
        property bool grouped: false
        property int labelSize: roundAccent ? 18 : compact ? 12 : 14
        implicitHeight: roundAccent ? 44 : 36
        implicitWidth: roundAccent ? 44 : implicitContentWidth + leftPadding + rightPadding
        padding: 6
        Accessible.name: accessibleLabel
        background: Rectangle {
            implicitWidth: 28
            radius: keyButton.roundAccent ? width / 2 : 9
            color: keyButton.roundAccent ? (keyButton.enabled ? root.palette.highlight : "#4583efce")
                   : keyButton.primary && keyButton.enabled ? "#d9edf5f4"
                   : keyButton.hovered || keyButton.checked ? root.controlHover : root.controlSurface
            border.color: keyButton.visualFocus ? root.palette.highlight
                        : keyButton.grouped ? "transparent" : keyButton.compact ? root.controlLine : root.palette.mid
        }
        contentItem: Text {
            text: keyButton.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            color: (keyButton.primary || keyButton.roundAccent) && keyButton.enabled
                   ? root.palette.highlightedText : root.palette.buttonText
            opacity: keyButton.enabled ? 1 : 0.55
            font.pixelSize: keyButton.labelSize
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
        property bool compact: false
        property bool captionAfter: false
        property string shortCaption: caption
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

        Label {
            text: setting.shortCaption
            Layout.column: setting.captionAfter ? 1 : 0
            Layout.row: 0
            color: setting.compact ? root.overlayText : root.palette.midlight
            font.pixelSize: 12
        }
        RowLayout {
          Layout.fillWidth: true
          Layout.column: setting.captionAfter || !setting.inlineCaption ? 0 : 1
          Layout.row: setting.inlineCaption ? 0 : 1
          spacing: 2
          TextField {
            id: field
            readonly property bool localTransportKeys: true
            objectName: setting.fieldName
            Accessible.name: setting.caption
            Layout.fillWidth: true
            Layout.preferredWidth: setting.inputWidth || implicitWidth
            Layout.preferredHeight: 30
            horizontalAlignment: setting.compact ? Text.AlignHCenter : Text.AlignLeft
            leftPadding: setting.compact ? 4 : 6
            rightPadding: setting.compact ? 4 : 6
            font.pixelSize: setting.compact ? 12 : 14
            background: Rectangle {
                radius: 6
                color: setting.compact ? "#6a00060e" : root.palette.base
                border.color: field.activeFocus ? root.palette.highlight : root.controlLine
            }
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
              spacing: setting.compact ? 0 : 1
           KeyboardButton {
              objectName: setting.stepPrefix + "Up"
              text: "▲"
              accessibleLabel: setting.caption + "を5秒増やす"
              Layout.preferredWidth: setting.compact ? 19 : 23
              Layout.preferredHeight: 15
              compact: setting.compact
              grouped: setting.compact
              labelSize: setting.compact ? 10 : 14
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
              Layout.preferredWidth: setting.compact ? 19 : 23
              Layout.preferredHeight: 15
              compact: setting.compact
              grouped: setting.compact
              labelSize: setting.compact ? 10 : 14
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
