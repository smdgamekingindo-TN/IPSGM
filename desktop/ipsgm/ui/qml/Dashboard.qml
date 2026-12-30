import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Rectangle {
    id: page
    width: 1360; height: 860
    property var preferences: ({theme: "light", animations: true, meet_level: "Regional", meet_year: 2026})
    readonly property bool dark: preferences.theme === "dark"
    readonly property bool motion: preferences.animations
    readonly property color surface: dark ? "#172337" : "#ffffff"
    readonly property color ink: dark ? "#eef4ff" : "#162540"
    readonly property color muted: dark ? "#acc0d9" : "#596b84"
    readonly property color rule: dark ? "#2c3d55" : "#e1e7ef"
    readonly property color tint: dark ? "#233956" : "#edf4ff"
    readonly property color accent: dark ? "#91baff" : "#2458c8"
    readonly property string season: preferences.meet_year + "–" + String(preferences.meet_year+1).slice(-2)
    property bool busy: false
    property bool loaded: false
    property var totals: [0,0,0,0]
    property var rows: []
    property bool collapsed: width < 1090
    property int sortColumn: 1
    property bool descending: false
    readonly property int collegeId: directory.currentIndex >= 0 && rows[directory.currentIndex] ? rows[directory.currentIndex].id : 0
    signal actionRequested(string name)
    signal filterRequested(string query, string group, int column, bool reverse)
    color: dark ? "#0d1626" : "#f3f6fb"

    function refilter() {
        debounce.stop()
        const key = collegeId
        filterRequested(search.text, group.currentText, sortColumn, descending)
        directory.currentIndex = key ? rows.findIndex(row => row.id === key) : -1
    }
    function resetFilters() {
        search.clear()
        group.currentIndex = 0
        refilter()
    }
    function icon(name, color) {
        return "image://icons/" + name + "/" + String(color).replace("#","")
    }
    Timer { id: debounce; interval: 110; onTriggered: page.refilter() }
    Shortcut { sequence: "Ctrl+F"; onActivated: { search.forceActiveFocus(); search.selectAll() } }
    Shortcut { sequence: "Ctrl+N"; onActivated: page.actionRequested("add") }
    Shortcut { sequence: "F1"; onActivated: page.actionRequested("help") }
    Shortcut { sequence: "F5"; onActivated: page.actionRequested("refresh") }

    component Copy: Text {
        textFormat: Text.PlainText
        font.pixelSize: 14
        color: page.ink
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    component Action: Button {
        id: button
        property bool primary: false
        property bool danger: false
        property string glyph: ""
        property string hint: ""
        property string command: ""
        implicitHeight: 37
        horizontalPadding: 14
        hoverEnabled: true
        Accessible.name: hint || text
        ToolTip.visible: hovered && hint !== ""
        ToolTip.text: hint
        ToolTip.delay: 450
        scale: down ? 0.96 : 1
        Behavior on scale { enabled: page.motion; NumberAnimation { duration: 110 } }
        onClicked: if (command) page.actionRequested(command)
        contentItem: Row {
            spacing: 7
            Image {
                visible: !!button.glyph
                width: 18; height: 18
                source: visible ? page.icon(button.glyph, page.ink) : ""
                anchors.verticalCenter: parent.verticalCenter
                smooth: true
            }
            Copy {
                visible: !!button.text
                text: button.text
                font.pixelSize: 13; font.weight: Font.DemiBold
                color: button.primary ? "white" : button.danger ? (page.dark ? "#ffa9ba" : "#ba344c") : page.ink
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        background: Rectangle {
            radius: 9
            color: button.primary ? (button.hovered ? "#1746b6" : "#265ee0") : button.hovered ? page.tint : page.surface
            border.color: button.visualFocus ? page.accent : button.primary ? "transparent" : page.rule
            Behavior on color { enabled: page.motion; ColorAnimation { duration: 125 } }
        }
    }

    Rectangle {
        id: rail
        width: page.collapsed || page.width < 875 ? 76 : 220
        height: parent.height
        clip: true
        color: "#0c1b33"
        Behavior on width { enabled: page.motion; NumberAnimation { duration: 270; easing.type: Easing.OutCubic } }
        Image {
            x: 23; y: 25; width: 30; height: 30
            source: page.icon("trophy","#67ebca")
        }
        Copy {
            x: 65; y: 24; text: "IPSGM"; color: "white"
            font.pixelSize: 24; font.bold: true; font.letterSpacing: 1
            opacity: nav.opacityForLabels
        }
        Column {
            id: nav
            x: 13; y: page.height < 590 ? 58 : 84; width: rail.width-26
            property real opacityForLabels: Math.max(0,(rail.width-150)/70)
            spacing: page.height < 785 ? 2 : 5
            Repeater {
                model: [
                    ["Overview","overview","home"], ["REGISTRATION"],
                    ["Students","person","students"], ["Staff","badge","staff"], ["MEET DAY"],
                    ["Event selection","list","events"], ["Chest numbers","number","chest"],
                    ["Room allocation","bed","rooms"], ["Points & results","points","results"],
                    ["Fee calculator","calculator","fees"], ["SYSTEM"],
                    ["Database","backup","database"], ["Settings","settings","settings"],
                    ["Getting started","help","help"]
                ]
                delegate: Item {
                    id: link
                    required property var modelData
                    readonly property bool heading: modelData.length === 1
                    readonly property bool active: modelData[2] === "home"
                    width: nav.width; height: heading ? (page.height < 590 ? 0 : page.height < 785 ? 21 : 34) : (page.height < 590 ? Math.max(24, (page.height-122)/11) : page.height < 785 ? 36 : 43)
                    Copy {
                        visible: link.heading
                        x: 14; anchors.bottom: parent.bottom; anchors.bottomMargin: 4
                        font.pixelSize: 10; font.letterSpacing: 1.5; font.bold: true
                        color: "#8ca4c5"; opacity: nav.opacityForLabels
                        text: link.modelData[0]
                    }
                    AbstractButton {
                        id: navButton
                        objectName: link.heading ? "" : link.modelData[2]
                        anchors.fill: parent
                        visible: !link.heading
                        hoverEnabled: true
                        Accessible.name: link.modelData[0]
                        ToolTip.visible: hovered && page.collapsed
                        ToolTip.text: link.modelData[0]
                        onClicked: {
                            if (link.active) { page.resetFilters(); directory.positionViewAtBeginning() }
                            else page.actionRequested(link.modelData[2])
                        }
                        background: Rectangle {
                            radius: 9
                            color: link.active ? "#23426a" : navButton.hovered || navButton.visualFocus ? "#192f4f" : "transparent"
                            Behavior on color { enabled: page.motion; ColorAnimation { duration: 130 } }
                        }
                        Image {
                            x: 15; width: 20; height: 20; anchors.verticalCenter: parent.verticalCenter
                            source: link.heading ? "" : page.icon(link.modelData[1],link.active ? "#7af2d4" : "#b9cdea")
                        }
                        Copy {
                            x: navButton.hovered ? 51 : 48
                            Behavior on x { enabled: page.motion; NumberAnimation { duration: 130 } }
                            anchors.verticalCenter: parent.verticalCenter
                            color: link.active ? "white" : "#deebff"
                            text: link.modelData[0]; opacity: nav.opacityForLabels
                            font.weight: link.active ? Font.Bold : Font.Medium
                        }
                    }
                }
            }
        }
        Rectangle {
            visible: page.height >= 590; width: 8; height: 8; radius: 4; color: "#52dfb6"
            x: 30; y: rail.height-34
            Copy { x: 18; anchors.verticalCenter: parent.verticalCenter; color: "#acc2df"
                text: "Local database"; font.pixelSize: 12; opacity: nav.opacityForLabels }
        }
    }

    ColumnLayout {
        id: body
        anchors { left: rail.right; right: parent.right; top: parent.top; bottom: parent.bottom; margins: page.height < 785 ? 15 : 25 }
        spacing: page.height < 785 ? 12 : 18
        readonly property bool narrow: width < 935
        RowLayout {
            Layout.fillWidth: true; spacing: 10
            Action {
                visible: page.width >= 875; objectName: "toggleRail"; glyph: "menu"; horizontalPadding: 10
                hint: page.collapsed ? "Expand sidebar" : "Collapse sidebar"
                onClicked: page.collapsed = !page.collapsed
            }
            Copy { visible: page.width >= 875; text: "Dashboard"; font.pixelSize: 21; font.bold: true; Layout.leftMargin: 4 }
            Item { Layout.fillWidth: true }
            Action { command: "refresh"; glyph: "refresh"; hint: "Refresh  ·  F5"; text: page.busy ? "Loading…" : "Refresh" }
            Action { command: "add"; primary: true; text: "+  Add college"; hint: "Add college  ·  Ctrl+N" }
        }
        Rectangle {
            id: hero
            visible: page.height >= 555
            clip: true
            Layout.fillWidth: true; Layout.preferredHeight: page.height < 785 ? 108 : 148
            radius: 17
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "#122f66" }
                GradientStop { position: 0.62; color: "#244fc6" }
                GradientStop { position: 1; color: "#3475ec" }
            }
            Image {
                anchors.right: parent.right; anchors.rightMargin: 0
                height: parent.height; width: Math.min(parent.width-345,height*4.8)
                source: "Track.svg"; sourceSize.width: 1500; sourceSize.height: 320
                transform: Translate {
                    x: page.motion && !page.loaded ? 55 : 0
                    Behavior on x { enabled: page.motion; NumberAnimation { duration: 650; easing.type: Easing.OutCubic } }
                }
                opacity: page.loaded ? 1 : 0
                Behavior on opacity { enabled: page.motion; NumberAnimation { duration: 520 } }
            }
            Column {
                x: 26; anchors.verticalCenter: parent.verticalCenter; spacing: page.height < 785 ? 4 : 8
                Copy { text: page.preferences.meet_level.toUpperCase() + "    /    " + page.season
                    color: "#82f5d1"; font.pixelSize: 12; font.bold: true; font.letterSpacing: 1.6 }
                Copy { text: "Meet overview"; font.pixelSize: page.height < 785 ? 27 : 34; font.bold: true; color: "white" }
                Copy { text: "Inter Polytechnic Sports & Games Meet"; color: "#deebff"; font.pixelSize: 15 }
            }
        }
        RowLayout {
            Layout.fillWidth: true; spacing: 13
            Repeater {
                model: [
                    ["Colleges","college","#225ad3","#e5efff","home"],
                    ["Students","person","#087e69","#d9f8ef","students"],
                    ["Staff","badge","#7843c5","#f0e7ff","staff"],
                    ["Chest numbers","number","#b45b0e","#fff0d8","chest"]
                ]
                delegate: AbstractButton {
                    id: metric
                    required property int index
                    required property var modelData
                    objectName: "metric"+index
                    property real reveal: page.loaded || !page.motion ? 1 : 0
                    opacity: 0.35 + reveal*0.65
                    transform: Translate { y: 14*(1-metric.reveal) }
                    Behavior on reveal {
                        enabled: page.motion
                        SequentialAnimation {
                            PauseAnimation { duration: metric.index*45 }
                            NumberAnimation { duration: 300; easing.type: Easing.OutCubic }
                        }
                    }
                    Layout.fillWidth: true; Layout.preferredWidth: 1
                    Layout.preferredHeight: page.height < 785 ? 75 : 94
                    hoverEnabled: true
                    Accessible.name: modelData[0] + " " + page.totals[index]
                    onClicked: if (index === 0) search.forceActiveFocus(); else page.actionRequested(modelData[4])
                    background: Rectangle {
                        radius: 14; color: page.surface
                        border.color: metric.hovered || metric.visualFocus ? page.accent : page.rule
                        Behavior on border.color { enabled: page.motion; ColorAnimation { duration: 160 } }
                    }
                    Rectangle {
                        visible: body.width >= 753
                        x: body.narrow ? 11 : 18
                        anchors.verticalCenter: parent.verticalCenter
                        height: body.narrow ? 34 : 43; width: height
                        radius: 12; color: metric.modelData[3]
                        scale: metric.hovered ? 1.12 : 1
                        Behavior on scale { enabled: page.motion; NumberAnimation { duration: 190; easing.type: Easing.OutCubic } }
                        Image { anchors.centerIn: parent; width: 22; height: 22; source: page.icon(metric.modelData[1],metric.modelData[2]) }
                    }
                    Column {
                        x: body.width < 753 ? 12 : body.narrow ? 54 : 76; spacing: 3
                        anchors.verticalCenter: parent.verticalCenter
                        Copy { text: metric.modelData[0]; color: page.muted; font.pixelSize: body.width < 590 ? 10 : body.narrow ? 12 : 13 }
                        Copy {
                            font.pixelSize: 25; font.bold: true
                            text: page.loaded ? Number(page.totals[metric.index]).toLocaleString(Qt.locale("en_IN"),"f",0) : "—"
                            opacity: page.loaded ? 1 : 0.6
                            Behavior on opacity { enabled: page.motion; NumberAnimation { duration: 200 } }
                        }
                    }
                }
            }
        }
        Rectangle {
            id: panel
            Layout.fillWidth: true; Layout.fillHeight: true
            color: page.surface; border.color: page.rule; radius: 15
            readonly property var fields: ["code","name","students","staff","total","rooms","contact","phone"]
            readonly property var headings: ["Code","College","Students","Staff","Total",page.preferences.meet_level+" rooms","Coordinator","Phone"]
            function cellWidth(col) {
                const fixed = width < 720 ? [57,0,78,50,50,0,0,0] : [72,0,90,64,64,132,145,115]
                return col === 1 ? width - 38 - fixed.reduce((a,b) => a+b,0) + (width >= 720 && width < 1030 ? 260 : 0) : fixed[col]
            }
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 1; spacing: 0
                RowLayout {
                    Layout.fillWidth: true
                    Layout.margins: 16; spacing: 10
                    Copy { visible: panel.width > 585; text: "College directory"; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
                    TextField {
                        id: search
                        objectName: "search"
                        Layout.preferredWidth: Math.min(panel.width*0.39,365); Layout.preferredHeight: 36
                        placeholderText: "Find a college, room or contact"
                        leftPadding: 35; rightPadding: 26; font.pixelSize: 13
                        color: page.ink; placeholderTextColor: page.muted
                        Accessible.name: "Search colleges"
                        onTextEdited: debounce.restart()
                        Keys.onEscapePressed: page.resetFilters()
                        background: Rectangle {
                            color: page.surface; radius: 8; border.color: search.activeFocus ? page.accent : page.rule
                        }
                        Image { x: 10; anchors.verticalCenter: parent.verticalCenter; width: 17; height: 17; source: page.icon("search",page.muted) }
                        ToolButton {
                            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                            width: 26; height: 32; text: "×"; visible: !!search.text
                            Accessible.name: "Clear search"
                            onClicked: { search.clear(); page.refilter() }
                        }
                    }
                    ComboBox {
                        id: group
                        objectName: "group"
                        Layout.preferredWidth: 147; Layout.preferredHeight: 36
                        model: ["All colleges","No rooms","No students"]
                        onActivated: page.refilter()
                        indicator: Copy {
                            x: group.width-26; height: group.height; text: "⌄"
                            color: page.muted; font.pixelSize: 17
                        }
                        font.pixelSize: 13
                        palette.text: page.ink; palette.buttonText: page.ink
                        palette.window: page.surface; palette.base: page.surface
                        background: Rectangle {
                            color: page.surface; radius: 8; border.color: group.activeFocus ? page.accent : page.rule
                        }
                    }
                }
                Rectangle {
                    Layout.fillWidth: true; Layout.preferredHeight: 37
                    color: page.color
                    Row {
                        x: 17; height: parent.height
                        Repeater {
                            model: panel.headings
                            delegate: AbstractButton {
                                id: heading
                                required property int index
                                required property string modelData
                                objectName: "sort" + index
                                width: panel.cellWidth(index); height: parent.height
                                visible: index < (panel.width < 720 ? 5 : 6) || panel.width >= 1030
                                hoverEnabled: true
                                Accessible.name: "Sort by "+modelData
                                contentItem: Copy {
                                    text: heading.modelData + (heading.index === page.sortColumn ? (page.descending ? " ↓" : " ↑") : "")
                                    color: heading.hovered || heading.index === page.sortColumn || heading.visualFocus ? page.accent : page.muted
                                    font.pixelSize: 12; font.weight: Font.DemiBold
                                }
                                onClicked: {
                                    page.descending = page.sortColumn === index && !page.descending
                                    page.sortColumn = index
                                    page.refilter()
                                }
                            }
                        }
                    }
                }
                ListView {
                    id: directory
                    objectName: "directory"
                    Layout.fillHeight: true; Layout.fillWidth: true
                    clip: true; model: page.rows
                    currentIndex: -1
                    boundsBehavior: Flickable.StopAtBounds
                    highlightMoveDuration: page.motion ? 140 : 0
                    ScrollBar.vertical: ScrollBar {}
                    populate: Transition {
                        enabled: page.motion
                        NumberAnimation { property: "opacity"; from: 0.25; to: 1; duration: 185 }
                    }
                    Keys.onReturnPressed: if (page.collegeId) page.actionRequested("participants")
                    delegate: Rectangle {
                        id: record
                        required property int index
                        required property var modelData
                        width: directory.width; height: 48
                        color: ListView.isCurrentItem ? page.tint : hover.hovered ? page.color : page.surface
                        Behavior on color { enabled: page.motion; ColorAnimation { duration: 100 } }
                        Accessible.role: Accessible.ListItem
                        Accessible.name: modelData.code + " " + modelData.name
                        Rectangle { width: 3; height: parent.height; visible: record.ListView.isCurrentItem; color: page.accent }
                        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: page.rule }
                        Row {
                            x: 17; height: parent.height
                            Repeater {
                                model: panel.fields
                                delegate: Item {
                                    required property int index
                                    required property string modelData
                                    width: panel.cellWidth(index); height: parent.height
                                    visible: index < (panel.width < 720 ? 5 : 6) || panel.width >= 1030
                                    Rectangle {
                                        anchors.verticalCenter: parent.verticalCenter
                                        visible: parent.index === 0; radius: 6
                                        width: Math.min(parent.width-7,cell.implicitWidth+16); height: 25
                                        color: page.tint
                                    }
                                    Copy {
                                        id: cell
                                        x: parent.index === 0 ? 8 : 0
                                        width: parent.width-12; height: parent.height
                                        property var value: record.modelData[parent.modelData]
                                        text: value === "" ? (parent.index === 5 ? "Unassigned" : "—") : String(value)
                                        font.pixelSize: parent.index === 0 ? 12 : 13
                                        font.weight: parent.index < 2 || parent.index === 4 ? Font.DemiBold : Font.Normal
                                        color: parent.index === 0 ? page.accent : value === "" ? page.muted : page.ink
                                    }
                                }
                            }
                        }
                        HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
                        ToolTip.visible: hover.hovered
                        ToolTip.delay: 800
                        ToolTip.text: [modelData.name,modelData.rooms,modelData.contact,modelData.phone].filter(Boolean).join("  ·  ")
                        TapHandler {
                            onTapped: { directory.currentIndex = record.index; directory.forceActiveFocus() }
                            onDoubleTapped: page.actionRequested("participants")
                        }
                    }
                    Column {
                        anchors.centerIn: parent; spacing: 10; visible: !directory.count
                        Copy {
                            anchors.horizontalCenter: parent.horizontalCenter
                            color: page.muted
                            text: page.busy ? "Loading colleges…" : !page.loaded ? "Refresh to retry" :
                                  page.totals[0] ? "No colleges match your filters" : "Add a college or import a student workbook to begin."
                        }
                        Action {
                            anchors.horizontalCenter: parent.horizontalCenter
                            visible: page.loaded && !page.busy
                            text: page.totals[0] ? "Clear filters" : "Open students"
                            onClicked: if (page.totals[0]) page.resetFilters(); else page.actionRequested("students")
                        }
                    }
                }
                Rectangle { Layout.fillWidth: true; height: 1; color: page.rule }
                RowLayout {
                    Layout.fillWidth: true; Layout.leftMargin: 17; Layout.rightMargin: 14
                    Layout.preferredHeight: 57; spacing: 8
                    Copy {
                        Layout.fillWidth: true; color: page.muted; font.pixelSize: 13
                        text: directory.count+" of "+page.totals[0]+" colleges" + (page.collegeId || !directory.count ? "" : "    ·    Double-click a college to view participants")
                    }
                    Row {
                        id: rowActions
                        spacing: 8
                        visible: opacity > 0
                        enabled: !!page.collegeId
                        opacity: enabled ? 1 : 0
                        transform: Translate { y: (1-rowActions.opacity)*8 }
                        Behavior on opacity { enabled: page.motion; NumberAnimation { duration: 150 } }
                        Action { text: "Delete"; danger: true; command: "delete" }
                        Action { text: "Edit college"; command: "edit" }
                        Action { text: "Participants"; primary: true; command: "participants" }
                    }
                }
            }
        }
    }
}
