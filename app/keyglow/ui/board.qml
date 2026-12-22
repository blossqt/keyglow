// Keyglow's keyboard preview as a Qt Quick scene (the GPU variant of ui/board.py's Board).
// Everything geometric comes from Python (Board's own unit()/key_rect()/shapes, so the layout matches
// the raster board exactly); colours arrive once per frame as one flat list in `b.lit`.
// Only core QtQuick + QtQuick.Shapes are used (no QtQuick.Controls, no Qt5Compat, no ShaderEffect).
import QtQuick
import QtQuick.Shapes

Item {
    id: root
    // b is the QuickBoard's backend object (context property): geometry + state + b.lit colours.
    readonly property real u: b.unit
    readonly property real glowR: b.glow * u

    // dim: the whole picture at 0.35 opacity (the raster board sets 0.35 on every draw; Qt Quick
    // multiplies it into each child, which is the same thing).
    Item {
        anchors.fill: parent
        opacity: b.dim ? 0.35 : 1.0

        // --- the edge lights' glow: a radial gradient per light, under the case
        Repeater {
            model: b.edgeModel
            Shape {
                required property int index
                required property color glow
                required property color glowOff
                required property bool on
                visible: on
                x: b.edge[2 * index] - root.glowR
                y: b.edge[2 * index + 1] - root.glowR
                width: root.glowR * 2
                height: width
                preferredRendererType: Shape.GeometryRenderer
                ShapePath {
                    strokeColor: "transparent"
                    fillGradient: RadialGradient {
                        centerX: root.glowR; centerY: root.glowR
                        centerRadius: root.glowR
                        focalX: centerX; focalY: centerY
                        GradientStop { position: 0; color: glow }
                        GradientStop { position: 1; color: glowOff }
                    }
                    PathAngleArc {
                        centerX: root.glowR; centerY: root.glowR
                        radiusX: root.glowR; radiusY: root.glowR
                        startAngle: 0; sweepAngle: 360
                    }
                }
            }
        }

        // --- the case
        Rectangle {
            x: b.caseRect[0]; y: b.caseRect[1]; width: b.caseRect[2]; height: b.caseRect[3]
            radius: 0.32 * root.u
            color: b.dark ? "#26272c" : "#2f3036"
            border.color: Qt.rgba(1, 1, 1, 30 / 255)
            border.width: 1
            antialiasing: true
        }

        // --- the lights along the case's rim
        Repeater {
            model: b.edgeModel
            Rectangle {
                required property int index
                required property color dot
                required property bool on
                visible: on
                width: 0.18 * root.u; height: width; radius: width / 2
                x: b.edge[2 * index] - width / 2
                y: b.edge[2 * index + 1] - width / 2
                color: dot
                antialiasing: true
            }
        }

        // --- the keys
        Repeater {
            model: b.keyModel
            Item {
                id: key
                required property int index
                required property color halo
                required property color cap
                required property color face
                required property color shine
                required property bool lit
                readonly property real kx: b.keys[8 * index]
                readonly property real ky: b.keys[8 * index + 1]
                readonly property real kw: b.keys[8 * index + 2]
                readonly property real kh: b.keys[8 * index + 3]
                // (the colour arithmetic lives in Python: cap = #1b1c20 * 0.58 + LED * 0.42, top = cap * 1.08 + 4,
                //  so a frame is a handful of QColor role updates, not hundreds of JS binding re-evaluations)

                // the LED's light spilling round the cap
                Rectangle {
                    visible: key.lit
                    x: key.kx - 0.04 * root.u; y: key.ky - 0.04 * root.u
                    width: key.kw + 0.08 * root.u; height: key.kh + 0.08 * root.u
                    radius: 0.14 * root.u
                    color: key.halo
                    antialiasing: true
                }
                // the cap, with its dark rim
                Rectangle {
                    x: key.kx; y: key.ky; width: key.kw; height: key.kh
                    radius: 0.1 * root.u
                    color: key.cap
                    border.color: Qt.rgba(0, 0, 0, 90 / 255)
                    border.width: 1
                    antialiasing: true
                }
                // the top
                Rectangle {
                    x: key.kx + 0.08 * root.u; y: key.ky + 0.06 * root.u
                    width: key.kw - 0.16 * root.u; height: key.kh - 0.22 * root.u
                    radius: 0.08 * root.u
                    color: key.face
                    antialiasing: true
                }
                Text {
                    x: b.keys[8 * key.index + 4]; y: b.keys[8 * key.index + 5]
                    text: b.labels[key.index]
                    color: key.shine
                    font.family: b.fontFamily
                    font.pixelSize: b.fontPx
                    textFormat: Text.PlainText
                }
                // picked: the accent ring
                Rectangle {
                    visible: b.picked[key.index] === 1
                    x: key.kx - 0.02 * root.u; y: key.ky - 0.02 * root.u
                    width: key.kw + 0.04 * root.u; height: key.kh + 0.04 * root.u
                    radius: 0.12 * root.u
                    color: "transparent"
                    border.color: b.accent
                    border.width: Math.max(2, 0.05 * root.u)
                    antialiasing: true
                }
            }
        }

        // --- the drag-select box
        Rectangle {
            visible: b.drag[4] === 1
            x: b.drag[0]; y: b.drag[1]; width: b.drag[2]; height: b.drag[3]
            radius: 4
            color: Qt.rgba(b.accent.r, b.accent.g, b.accent.b, 40 / 255)
            border.color: b.accent
            border.width: 1
        }
    }
}
