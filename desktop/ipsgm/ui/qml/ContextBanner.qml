import QtQuick

Rectangle {
    id: banner
    property string heading
    property string detail
    property bool motion: false
    property bool dark: false
    radius: 12
    clip: true
    gradient: Gradient {
        orientation: Gradient.Horizontal
        GradientStop { position: 0; color: banner.dark ? "#0c1830" : "#143568" }
        GradientStop { position: 1; color: banner.dark ? "#15425b" : "#166987" }
    }
    Repeater {
        model: 5
        Rectangle {
            required property int index
            width: 122 + index * 24; height: width; radius: width/2
            x: banner.width - radius - 12; y: banner.height - radius + 18
            border.color: "#3674e2da"; color: "transparent"
        }
    }
    Text {
        x: 18; y: 13; width: parent.width - 36
        text: banner.heading; elide: Text.ElideRight
        color: "white"; font.pixelSize: 20; font.bold: true
    }
    Text {
        x: 18; y: 44; width: parent.width - 36
        text: banner.detail; elide: Text.ElideRight
        color: "#a8f3ed"; font.pixelSize: 13; font.weight: Font.DemiBold
        onTextChanged: if (banner.motion) reveal.restart()
        NumberAnimation on opacity {
            id: reveal; running: false; from: 0.35; to: 1; duration: 180
        }
    }
}
