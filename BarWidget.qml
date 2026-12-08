import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "Model.js" as Model

BarWidget {
  id: root
  moduleName: "daankrol.parcels"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // The CLI that owns the parcel list; it ships in this plugin's bin/.
  readonly property string script: decodeURIComponent(String(Qt.resolvedUrl("bin/parcels")).replace(/^file:\/\//, ""))
  readonly property string statusPath: (Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state")) + "/omarchy-parcels/parcels.json"

  // Set from outside (omarchy agent look --set preview={...}) to show a state.
  property var preview: null
  readonly property var doc: Model.parse(preview ? JSON.stringify(preview) : statusFile.text)
  readonly property var parcels: doc.parcels
  readonly property var summary: Model.summary(parcels)
  // On the way first, then the recently delivered as history.
  readonly property var activeParcels: parcels.filter(function(p) { return p.state !== "delivered" })
  readonly property var deliveredParcels: Model.delivered(parcels)
  readonly property var orderedParcels: activeParcels.concat(deliveredParcels)
  property bool showHistory: false
  readonly property bool busy: commandProc.running || doc.syncing

  property bool popupOpen: false
  property string expandedCode: ""
  property string commandError: ""
  property var queue: []
  property date clock: new Date()

  function close() { popupOpen = false }

  function run(args) {
    if (commandProc.running) { queue = queue.concat([args]); return }
    commandError = ""
    commandProc.command = ["/usr/bin/python3", root.script].concat(args)
    commandProc.running = true
  }

  function sync() { if (!busy) run(["sync", "--quiet"]) }

  function addCode(text) {
    var code = Model.normalizeCode(text)
    if (code === "") { commandError = strings.t("add.invalid"); return false }
    run(["add", code])
    return true
  }

  function openUrl(url) {
    if (/^https:\/\//.test(url)) Qt.openUrlExternally(url)
  }

  function etaText(parcel) {
    var e = Model.eta(parcel, root.clock)
    if (!e) return ""
    var locale = Qt.locale(Commons.I18n.formatLocale)
    var day = e.day === "today" ? strings.t("eta.today")
      : e.day === "tomorrow" ? strings.t("eta.tomorrow")
      : e.from.toLocaleDateString(locale, "ddd d MMM")
    if (!e.hasTime) return day
    var from = e.from.toLocaleTimeString(locale, "HH:mm")
    if (!e.to) return strings.t("eta.dayAt").arg(day).arg(from)
    return strings.t("eta.dayWindow").arg(day).arg(from).arg(e.to.toLocaleTimeString(locale, "HH:mm"))
  }

  function stateText(parcel) {
    return parcel.trackable ? strings.t("state." + parcel.state) : strings.t("state.linkOnly")
  }

  function stateColor(state) {
    if (state === "exception") return Commons.Color.urgent
    if (state === "out_for_delivery" || state === "ready_for_pickup") return Commons.Color.accent
    if (state === "delivered") return Commons.Color.muted
    return Commons.Color.popups.text
  }

  function eventTime(iso) {
    if (!iso) return ""
    var d = new Date(iso)
    return d.toLocaleDateString(Qt.locale(Commons.I18n.formatLocale), "d MMM") + " "
      + d.toLocaleTimeString(Qt.locale(Commons.I18n.formatLocale), "HH:mm")
  }

  readonly property string tooltip: {
    if (summary.active === 0) return strings.t("tooltip.none")
    var lines = [strings.tn("tooltip.active", summary.active).arg(Commons.I18n.formatNumber(summary.active))]
    if (summary.lead) {
      var lead = summary.lead
      var when = etaText(lead)
      lines.push((lead.label || lead.code) + " · " + stateText(lead) + (when ? " · " + when : ""))
    }
    return lines.join("\n")
  }

  // omarchy-shell daankrol.parcels toggle | sync
  ShellIpc {
    target: "daankrol.parcels"
    function toggle(): void { root.popupOpen = !root.popupOpen }
    function sync(): void { root.sync() }
  }

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }
  Commons.WatchedFile { id: statusFile; path: root.statusPath }

  Process {
    id: commandProc
    stderr: StdioCollector { id: commandStderr }
    onExited: function(exitCode) {
      if (exitCode !== 0) {
        var lines = String(commandStderr.text || "").trim().split("\n")
        root.commandError = Model.str(lines[lines.length - 1], 200) || strings.t("error.command")
      }
      if (root.queue.length > 0) {
        var next = root.queue[0]
        root.queue = root.queue.slice(1)
        root.run(next)
      }
    }
  }

  // Keeps "today"/"tomorrow" right while the popup is open; idle otherwise.
  Timer {
    interval: 60000
    running: root.popupOpen
    repeat: true
    onTriggered: root.clock = new Date()
  }

  onPopupOpenChanged: {
    if (!popupOpen) return
    clock = new Date()
    if (Model.minutesSince(doc.synced, clock) > 10) sync()
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.summary.active > 0
      ? Model.barGlyph(root.summary) + " " + Commons.I18n.formatNumber(root.summary.active)
      : Model.barGlyph(root.summary)
    dimmed: root.summary.active === 0
    active: root.summary.problems > 0 || root.summary.outForDelivery > 0
    activeColor: root.summary.problems > 0 ? Commons.Color.urgent : Commons.Color.accent
    tooltipText: root.popupOpen ? "" : root.tooltip
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.MiddleButton) root.sync()
      else if (mouseButton === Qt.RightButton && root.summary.lead) root.openUrl(root.summary.lead.url)
      else root.popupOpen = !root.popupOpen
    }
  }

  component Label: Text {
    textFormat: Text.PlainText
    color: Commons.Color.popups.text
    font.family: Style.font.family
    font.pixelSize: Style.font.body
    elide: Text.ElideRight
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(380))
    contentHeight: popup.fittedContentHeight(column.implicitHeight, Style.space(620))

    Flickable {
      id: listFlick
      anchors.fill: parent
      contentHeight: column.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      flickableDirection: Flickable.VerticalFlick
      interactive: contentHeight > height

      // Qt's own wheel handling moves a few pixels per notch; the shell's
      // panels scroll by rows, at the user's touchpad speed.
      WheelScroll {
        flickable: listFlick
        stepHeight: Style.space(56)
      }

      Column {
        id: column
        width: parent.width
        spacing: Style.space(8)

        // Header: title, last sync, refresh.
        Item {
          width: parent.width
          height: Math.max(title.implicitHeight, refreshButton.implicitHeight)

          Column {
            anchors.left: parent.left
            anchors.right: refreshButton.left
            anchors.verticalCenter: parent.verticalCenter
            Label {
              id: title
              width: parent.width
              text: strings.t("title")
              font.pixelSize: Style.font.subtitle
              font.bold: true
            }
            Label {
              width: parent.width
              visible: text !== ""
              color: Commons.Color.muted
              font.pixelSize: Style.font.caption
              text: root.busy ? strings.t("syncing")
                : root.doc.synced ? strings.t("synced").arg(root.eventTime(root.doc.synced)) : ""
            }
          }

          Button {
            id: refreshButton
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            iconText: "\u{F0450}"
            iconSpinning: root.busy
            tooltipText: strings.t("refresh")
            onClicked: root.sync()
          }
        }

        Label {
          width: parent.width
          visible: root.activeParcels.length === 0
          color: Commons.Color.muted
          wrapMode: Text.WordWrap
          text: strings.t("empty")
        }

        Repeater {
          model: root.orderedParcels

          delegate: Column {
            id: row
            required property var modelData
            required property int index
            readonly property var parcel: modelData
            readonly property bool expanded: root.expandedCode === parcel.code
            readonly property bool isHistory: index >= root.activeParcels.length
            width: column.width
            spacing: Style.space(4)

            // "Recently delivered", above the first delivered parcel; folds the history.
            BorderSurface {
              visible: row.index === root.activeParcels.length
              width: parent.width
              height: historyHeader.implicitHeight + Style.space(10)
              radius: Style.spacing.labelGap
              color: historyMouse.containsMouse ? Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent"

              MouseArea {
                id: historyMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.showHistory = !root.showHistory
              }
              Label {
                id: historyHeader
                x: Style.space(6)
                width: parent.width - Style.space(12)
                anchors.verticalCenter: parent.verticalCenter
                color: Commons.Color.muted
                font.pixelSize: Style.font.bodySmall
                text: (root.showHistory ? "\u{F0140}" : "\u{F0142}") + "  "
                  + strings.t("history").arg(Commons.I18n.formatNumber(root.deliveredParcels.length))
              }
            }

            BorderSurface {
              visible: !row.isHistory || root.showHistory
              width: parent.width
              height: rowContent.implicitHeight + Style.space(12)
              radius: Style.spacing.labelGap
              color: rowMouse.containsMouse || row.expanded
                ? Style.normalFillFor(Commons.Color.popups.text, Commons.Color.accent) : "transparent"

              MouseArea {
                id: rowMouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: root.expandedCode = row.expanded ? "" : row.parcel.code
              }

              Row {
                id: rowContent
                x: Style.space(6)
                width: parent.width - Style.space(12)
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(8)

                Label {
                  id: glyph
                  anchors.verticalCenter: parent.verticalCenter
                  width: Style.space(18)
                  horizontalAlignment: Text.AlignHCenter
                  text: Model.GLYPHS[row.parcel.state]
                  color: root.stateColor(row.parcel.state)
                  font.pixelSize: Style.font.subtitle
                  elide: Text.ElideNone
                }

                Column {
                  width: parent.width - glyph.width - parent.spacing
                  spacing: Style.space(1)

                  Label {
                    width: parent.width
                    text: row.parcel.label || row.parcel.code
                    font.bold: true
                  }
                  Label {
                    width: parent.width
                    font.pixelSize: Style.font.bodySmall
                    color: root.stateColor(row.parcel.state)
                    text: {
                      var when = root.etaText(row.parcel)
                      var parts = [row.parcel.carrierName, root.stateText(row.parcel)]
                      if (when) parts.push(when)
                      if (row.parcel.state === "delivered" && row.parcel.deliveredAt)
                        parts.push(new Date(row.parcel.deliveredAt).toLocaleDateString(Qt.locale(Commons.I18n.formatLocale), "ddd d MMM"))
                      return parts.join(" · ")
                    }
                  }
                  Label {
                    width: parent.width
                    visible: text !== ""
                    font.pixelSize: Style.font.caption
                    color: Commons.Color.muted
                    text: row.parcel.trackable ? (row.parcel.statusText || row.parcel.error) : ""
                  }
                }
              }
            }

            // Expanded: the timeline and actions.
            Column {
              visible: row.expanded && (!row.isHistory || root.showHistory)
              x: Style.space(32)
              width: parent.width - Style.space(32)
              spacing: Style.space(3)

              Repeater {
                model: row.expanded ? row.parcel.events.slice(-8).reverse() : []
                delegate: Row {
                  required property var modelData
                  width: parent ? parent.width : 0
                  spacing: Style.space(8)
                  Label {
                    id: when
                    width: Style.space(78)
                    font.pixelSize: Style.font.caption
                    color: Commons.Color.muted
                    text: root.eventTime(modelData.time)
                  }
                  Label {
                    width: parent.width - when.width - parent.spacing
                    font.pixelSize: Style.font.caption
                    wrapMode: Text.WordWrap
                    elide: Text.ElideNone
                    text: modelData.text + (modelData.location ? " · " + modelData.location : "")
                  }
                }
              }

              Label {
                width: parent.width
                font.pixelSize: Style.font.caption
                color: Commons.Color.muted
                text: row.parcel.code + (row.parcel.source.indexOf("mail:") === 0
                  ? " · " + strings.t("fromMail").arg(row.parcel.source.slice(5)) : "")
              }

              Row {
                spacing: Style.space(4)
                Button {
                  iconText: "\u{F03CC}"
                  text: strings.t("open").arg(row.parcel.carrierName)
                  fontSize: Style.font.bodySmall
                  bordered: true
                  visible: row.parcel.url !== ""
                  onClicked: { root.openUrl(row.parcel.url); root.close() }
                }
                Button {
                  iconText: "\u{F05E0}"
                  text: strings.t("markDelivered")
                  fontSize: Style.font.bodySmall
                  bordered: true
                  visible: !row.parcel.trackable && row.parcel.state !== "delivered"
                  onClicked: { root.expandedCode = ""; root.run(["delivered", row.parcel.code]) }
                }
                Button {
                  iconText: "\u{F0A7A}"
                  text: strings.t("remove")
                  fontSize: Style.font.bodySmall
                  bordered: true
                  onClicked: { root.expandedCode = ""; root.run(["remove", row.parcel.code]) }
                }
              }
            }
          }
        }

        // Mail accounts that failed on the last sync.
        Repeater {
          model: root.doc.errors
          delegate: Label {
            required property var modelData
            width: column.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            font.pixelSize: Style.font.caption
            color: Commons.Color.urgent
            text: "\u{F01F0} " + modelData.account + ": " + modelData.error
          }
        }

        Label {
          width: parent.width
          visible: root.commandError !== ""
          wrapMode: Text.WordWrap
          elide: Text.ElideNone
          font.pixelSize: Style.font.caption
          color: Commons.Color.urgent
          text: root.commandError
        }

        // Add a code by hand.
        Row {
          width: parent.width
          spacing: Style.space(6)

          TextField {
            id: codeField
            width: parent.width - addButton.width - parent.spacing
            placeholderText: strings.t("add.placeholder")
            font.family: Style.font.family
            font.pixelSize: Style.font.body
            onAccepted: if (root.addCode(text)) text = ""
          }
          Button {
            id: addButton
            anchors.verticalCenter: codeField.verticalCenter
            iconText: "\u{F0415}"
            tooltipText: strings.t("add.button")
            bordered: true
            onClicked: if (root.addCode(codeField.text)) codeField.text = ""
          }
        }
      }
    }
  }
}
