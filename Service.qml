import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// A BlueZ agent with a dialog in the shell. It stays out of the way until a
// device actually asks for a PIN, a passkey or a code confirmation, so the
// stock Bluetooth panel keeps its one-click pairing for Just Works devices.
Item {
  id: root

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  readonly property string scriptDir: Qt.resolvedUrl("scripts").toString().replace(/^file:\/\//, "")

  property var request: null
  readonly property bool dialogVisible: request !== null
  readonly property string mode: request ? (request.mode || "") : ""
  readonly property string deviceLabel: request
    ? (request.device || request.address || "") : ""

  function clear() {
    request = null
    if (pinInput) pinInput.text = ""
    displayTimer.stop()
  }

  function respond(action, value) {
    if (!request) return
    if (mode === "display") { clear(); return }
    agent.write(JSON.stringify({ id: request.id, action: action, value: value || "" }) + "\n")
    clear()
  }

  function submit() {
    if (mode === "pin" || mode === "passkey") {
      var value = pinInput.text.trim()
      if (value !== "") respond("submit", value)
    } else if (mode === "confirm") {
      respond("submit", "")
    } else if (mode === "display") {
      clear()
    }
  }

  function cancel() { respond("cancel", "") }

  function promptText() {
    if (mode === "pin") return strings.t("pairing.enterPin")
    if (mode === "passkey") return strings.t("pairing.enterPasskey")
    if (mode === "confirm") return strings.t("pairing.confirmCode")
    return strings.t("pairing.displayCode")
  }

  function actionText() {
    if (mode === "confirm") return strings.t("pairing.confirm")
    return strings.t("pairing.ok")
  }

  function focusInput() {
    if (mode === "pin" || mode === "passkey") pinInput.forceActiveFocus()
    else keyCatcher.forceActiveFocus()
  }

  Process {
    id: agent
    command: ["python3", root.scriptDir + "/bluetooth-agent.py"]
    running: true
    stdinEnabled: true
    stdout: SplitParser {
      onRead: function(line) {
        var message
        try { message = JSON.parse(line) } catch (e) { return }
        if (!message || typeof message !== "object") return

        if (message.type === "request") {
          // Never let a burst of concurrent BlueZ requests replace an active
          // pairing prompt. Informational displays cannot displace it either.
          let active = root.request
          if (active && active.id !== message.id && active.mode !== "display") return
          root.request = message
          pinInput.text = ""
          if (message.mode === "display") displayTimer.restart()
          Qt.callLater(root.focusInput)
        } else if (message.type === "done" && root.request && root.request.id === message.id) {
          root.clear()
        }
      }
    }
    onExited: {
      root.clear()
      restartTimer.start()
    }
  }

  Timer {
    id: restartTimer
    interval: 3000
    repeat: false
    onTriggered: agent.running = true
  }

  // DisplayPasskey / DisplayPinCode are informational: BlueZ does not wait
  // for an answer, so the code banner simply goes away on its own.
  Timer {
    id: displayTimer
    interval: 12000
    repeat: false
    onTriggered: root.clear()
  }

  PanelWindow {
    id: window
    visible: root.dialogVisible
    anchors { top: true; bottom: true; left: true; right: true }
    color: "transparent"
    WlrLayershell.namespace: "t7-bluetooth-pairing"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
    exclusionMode: ExclusionMode.Ignore

    Rectangle {
      anchors.fill: parent
      color: Util.alpha(Commons.Color.background, 0.72)
    }

    MouseArea {
      anchors.fill: parent
      onClicked: root.focusInput()
    }

    Item {
      id: keyCatcher
      anchors.fill: parent
      focus: root.dialogVisible
      Keys.priority: Keys.BeforeItem
      Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape) {
          root.cancel()
          event.accepted = true
        } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
          root.submit()
          event.accepted = true
        }
      }
    }

    BorderSurface {
      id: card
      width: Math.min(Style.space(390), window.width - Style.space(32))
      height: card.contentTopInset + card.contentBottomInset + inner.implicitHeight + Style.space(8)
      anchors.centerIn: parent
      color: Commons.Color.background
      borderSpec: Border.flat(Commons.Color.accent, Math.max(1, Style.space(2)))
      radius: Style.cornerRadius
      padding: Style.space(20)

      MouseArea { anchors.fill: parent; onClicked: root.focusInput() }

      Item {
        id: inner
        anchors.left: card.left
        anchors.right: card.right
        anchors.top: card.top
        anchors.leftMargin: card.contentLeftInset
        anchors.rightMargin: card.contentRightInset
        anchors.topMargin: card.contentTopInset
        implicitWidth: column.implicitWidth
        implicitHeight: column.implicitHeight

        Column {
          id: column
          width: parent.width
          spacing: Style.space(10)

          Text {
            textFormat: Text.PlainText
            text: strings.t("pairing.title")
            color: Commons.Color.foreground
            font.family: Style.font.family
            font.pixelSize: Style.font.title
            font.bold: true
            elide: Text.ElideRight
            width: parent.width
          }

          Text {
            visible: root.deviceLabel !== ""
            textFormat: Text.PlainText
            text: root.deviceLabel
            color: Commons.Color.accent
            font.family: Style.font.family
            font.pixelSize: Style.font.body
            elide: Text.ElideMiddle
            width: parent.width
          }

          Text {
            textFormat: Text.PlainText
            text: root.promptText()
            color: Util.alpha(Commons.Color.foreground, 0.7)
            font.family: Style.font.family
            font.pixelSize: Style.font.bodySmall
            wrapMode: Text.WordWrap
            width: parent.width
          }

          TextInput {
            id: pinInput
            visible: root.mode === "pin" || root.mode === "passkey"
            height: visible ? Style.space(42) : 0
            width: parent.width
            maximumLength: root.mode === "passkey" ? 6 : 16
            inputMethodHints: root.mode === "passkey" ? Qt.ImhDigitsOnly : Qt.ImhNone
            echoMode: TextInput.Password
            passwordCharacter: "\u2022"
            selectionColor: Util.alpha(Commons.Color.accent, 0.45)
            selectedTextColor: Commons.Color.foreground
            font.family: Style.font.family
            font.pixelSize: Style.font.heading
            color: Commons.Color.foreground
            cursorVisible: activeFocus
            onAccepted: root.submit()
          }

          Text {
            visible: root.mode === "confirm" || root.mode === "display"
            textFormat: Text.PlainText
            text: root.request && root.request.code ? root.request.code : ""
            color: Commons.Color.accent
            font.family: Style.font.family
            font.pixelSize: Style.font.display
            font.bold: true
            font.letterSpacing: 3
            horizontalAlignment: Text.AlignHCenter
            width: parent.width
          }

          Row {
            anchors.right: parent.right
            spacing: Style.space(10)

            Button {
              visible: root.mode !== "display"
              text: strings.t("pairing.cancel")
              bordered: true
              foreground: Commons.Color.foreground
              accent: Commons.Color.accent
              fontFamily: Style.font.family
              fontSize: Style.font.bodySmall
              onClicked: root.cancel()
            }

            Button {
              text: root.actionText()
              bordered: true
              foreground: Commons.Color.foreground
              accent: Commons.Color.accent
              fontFamily: Style.font.family
              fontSize: Style.font.bodySmall
              onClicked: root.submit()
            }
          }
        }
      }
    }
  }
}
