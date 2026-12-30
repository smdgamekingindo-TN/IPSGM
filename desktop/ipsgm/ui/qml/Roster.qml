import QtQuick
import QtQuick.Controls.Basic

Rectangle {
    id: root
    property var sourceModel: null
    property var selection: null
    property var titles: []
    property bool workspace: false
    property bool multiple: true
    property var hiddenRows: []
    function resetRows() {
        grid.forceLayout()
        grid.contentY = grid.originY
    }
    property var hiddenColumns: []
    function refreshLayout() { Qt.callLater(grid.forceLayout) }
    readonly property var baseWidths: titles.map((name, index) => {
        if (hiddenColumns.includes(index)) return 0
        if (name === "Status") return 154
        if (/Receipt|Athletics events|Student$|Participant$|Fee$/.test(name)) return 170
        if (/Name|College|Team/.test(name)) return Math.max(158, name.length * 8 + 28)
        if (/PIN|Approval|Event|CFMS|Mobile|Payment/.test(name)) return 134
        return Math.max(78, name.length * 8 + 28)
    })
    property bool dark: false
    property bool motion: false
    readonly property bool student: titles.length === 10
    readonly property color ink: dark ? "#edf4ff" : "#172c48"
    readonly property color muted: dark ? "#b2c5e1" : "#586d89"
    readonly property color line: dark ? "#31405b" : "#e4eaf3"
    property int hoverRow: -1
    signal choose(int row, int column, bool control, bool shift)
    signal inspect(int row, int column)
    color: dark ? "#172337" : "white"

    property bool reordered: false
    function logical(i) {
        if (!reordered) return i
        if (student) return [0,1,2,7,8,9,3,4,5,6][i]
        return i === 2 ? titles.length-1 : i > 2 ? i-1 : i
    }
    readonly property real horizontalOffset: grid.contentX - grid.originX
    function scrollAcross(delta) {
        grid.cancelFlick()
        grid.contentX = grid.originX + Math.max(0, Math.min(grid.contentWidth-grid.width, horizontalOffset-delta))
    }
    function jumpToColumn(index) {
        for (let visual = 0; visual < titles.length; ++visual) {
            if (logical(visual) === index) {
                grid.positionViewAtColumn(visual, TableView.AlignLeft)
                return
            }
        }
    }
    function cellWidth(i) {
        i = logical(i)
        if (workspace) {
            const base = baseWidths[i] || 0
            if (!base) return 0
            const total = baseWidths.reduce((a,b) => a+b, 0)
            return Math.max(base, Math.floor(base * (width-12) / total))
        }
        const widths = student ? [128,156,166,122,116,105,70,132,132,118] : [200,260,105,200,125]
        const extra = Math.max(0, width-14-widths.reduce((a,b)=>a+b,0))
        return widths[i] + (i === 1 || i === (student ? 2 : 0) ? Math.floor(extra/2) : 0)
    }
    Rectangle {
        width: parent.width; height: 38
        color: root.dark ? "#243653" : "#e8effa"
        clip: true
        Row {
            id: headings
            x: grid.originX - grid.contentX
            Repeater {
                model: root.titles
                delegate: Text {
                    required property int index
                    required property string modelData
                    width: root.cellWidth(index); height: 38
                    leftPadding: 13; verticalAlignment: Text.AlignVCenter
                    font.pixelSize: 12; font.bold: true
                    color: root.muted; text: root.titles[root.logical(index)]
                }
            }
        }
    }
    TableView {
        id: grid
        contentWidth: headings.implicitWidth
        anchors.fill: parent; anchors.topMargin: 38
        bottomMargin: contentWidth > width ? 16 : 0
        clip: true
        model: root.sourceModel
        selectionModel: root.selection
        pointerNavigationEnabled: false
        selectionMode: root.multiple ? TableView.ExtendedSelection : TableView.SingleSelection
        selectionBehavior: TableView.SelectRows
        focus: true
        boundsBehavior: Flickable.StopAtBounds
        columnWidthProvider: i => root.cellWidth(i)
        rowHeightProvider: row => root.hiddenRows[row] ? 0 : 46
        onWidthChanged: Qt.callLater(forceLayout)
        onColumnsChanged: {
            if (!root.workspace && columns && !root.reordered && typeof moveColumn === "function") {
                Qt.callLater(function() {
                    if (!grid.columns || root.reordered) return
                    if (root.student) {
                        for (let i = 0; i < 3; ++i) grid.moveColumn(7+i, 3+i)
                    } else grid.moveColumn(grid.columns-1, 2)
                    root.reordered = true
                    grid.forceLayout()
                })
            }
        }
        ScrollBar.vertical: ScrollBar {}
        ScrollBar.horizontal: ScrollBar {
            height: 16
            padding: 3
            minimumSize: 0.08
            background: Rectangle { color: root.dark ? "#243653" : "#e8effa" }
            contentItem: Rectangle {
                radius: 5
                color: parent.pressed ? "#2563eb" : root.dark ? "#80abef" : "#6487bc"
            }
            policy: grid.contentWidth > grid.width ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
        }
        Keys.onReturnPressed: if (currentRow >= 0) root.choose(currentRow,currentColumn,false,false)
        delegate: Rectangle {
            id: cell
            required property int column
            required property int row
            required property var display
            required property bool selected
            readonly property bool badge: ["Approval","Status"].includes(root.titles[column])
            readonly property string tone: {
                if (["APPROVED","PAID","Valid","Allocated"].includes(display)) return "APPROVED"
                if (["PENDING","PARTIAL","Payment due"].includes(display)) return "PENDING"
                if (["REJECTED","Rejected","UNPAID","Void"].includes(display)) return "REJECTED"
                return "NEUTRAL"
            }
            readonly property bool identity: root.workspace ? /Name|Team|^Room$/.test(root.titles[column]) : column === (root.student ? 1 : 0)
            implicitHeight: 46; implicitWidth: 128
            color: selected ? (root.dark ? "#264777" : "#e0edff") :
                   root.hoverRow === row ? (root.dark ? "#203452" : "#f2f7ff") : root.color
            Behavior on color { enabled: root.motion; ColorAnimation { duration: 105 } }
            Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: root.line }
            Rectangle { visible: cell.column === 0 && cell.selected; width: 3; height: parent.height; color: "#337cef" }
            Rectangle {
                visible: cell.badge
                x: 12; width: parent.width - 24; height: 24; radius: 12; anchors.verticalCenter: parent.verticalCenter
                color: ({"APPROVED":"#d5f7eb","PENDING":"#fff0cf","REJECTED":"#ffe3eb"})[cell.tone] || "#e2e8f0"
            }
            Text {
                id: label
                x: 13; height: parent.height; width: cell.badge ? parent.width - 26 : parent.width-21
                verticalAlignment: Text.AlignVCenter
                horizontalAlignment: cell.badge ? Text.AlignHCenter : Text.AlignLeft
                font.pixelSize: cell.badge ? 11 : 13
                font.bold: cell.badge || cell.identity
                textFormat: Text.PlainText
                text: cell.display === 0 ? "0" : cell.display || "—"
                elide: Text.ElideRight
                color: cell.badge ? (({"APPROVED":"#08684e","PENDING":"#8c5400","REJECTED":"#9e2344"})[cell.tone] || "#344155")
                      : cell.identity ? root.ink : root.muted
            }
            HoverHandler {
                id: hover
                onHoveredChanged: {
                    if (hovered) root.hoverRow = cell.row
                    else if (root.hoverRow === cell.row) root.hoverRow = -1
                }
            }
            ToolTip.visible: hover.hovered && label.truncated
            ToolTip.text: label.text
            ToolTip.delay: 550
            MouseArea {
                anchors.fill: parent
                onClicked: point => {
                    grid.forceActiveFocus()
                    root.choose(cell.row,cell.column,!!(point.modifiers & Qt.ControlModifier),!!(point.modifiers & Qt.ShiftModifier))
                }
                onDoubleClicked: root.inspect(cell.row,cell.column)
            }
        }
    }
    Text {
        anchors.centerIn: parent
        visible: grid.rows === 0 || (root.hiddenRows.length === grid.rows && root.hiddenRows.every(Boolean))
        text: root.workspace ? "No entries for this selection" : "No matching entries. Check the filters or import a workbook."
        color: root.muted; font.pixelSize: 14
    }
}
