import QtQuick
import qs.Commons

// Zone 3 — the three most overdue rooms, and what has gone cold.
//
// Deliberately inert. There is no button here, and there must never be one:
// clearing a review means redoing the practical or answering the room's
// questions cold, which is a `studydash review <room>` call made after doing
// the work — not a click made while looking at this screen.
Item {
  id: root

  property var due: []
  property int dueCount: 0
  property var coldTopics: []
  property int coldDays: 90
  // Due items untouched for coldDays or more; decided in Python.
  property int coldDueCount: 0
  property color textColor: Color.foreground
  property color mutedColor: Color.muted
  property color overdueColor: Color.urgent

  readonly property var shown: root.due.slice(0, 3)
  readonly property int hiddenCount: Math.max(0, root.dueCount - root.shown.length)

  Column {
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.top: parent.top
    spacing: Style.spacing.md

    Repeater {
      model: root.shown

      Row {
        required property var modelData
        width: parent.width
        spacing: Style.spacing.md

        Text {
          textFormat: Text.PlainText
          text: String(parent.modelData.room || "")
          color: root.textColor
          font.family: Style.font.family
          font.pixelSize: Style.font.title
          elide: Text.ElideRight
          width: Math.max(0, parent.width - intervalLabel.width - overdueLabel.width
                             - Style.spacing.md * 2)
        }

        Text {
          id: intervalLabel
          textFormat: Text.PlainText
          // Which review this is, not its interval: "7d" beside "71d
          // overdue" read as two durations. The numbers come from Python.
          text: parent.modelData.stage
                ? "rev " + parent.modelData.stage + "/" + parent.modelData.stages
                : String(parent.modelData.interval || "")
          color: root.mutedColor
          font.family: Style.font.family
          font.pixelSize: Style.font.title
        }

        Text {
          id: overdueLabel
          textFormat: Text.PlainText
          // 0 means due today, not "0 days late" — say so rather than
          // printing a number that reads like nothing is wrong.
          // A due item gone cold says so: past coldDays the number of days
          // late matters less than the fact that it has been forgotten.
          text: parent.modelData.cold === true
                ? "cold"
                : Number(parent.modelData.overdue_days) > 0
                  ? Number(parent.modelData.overdue_days) + "d late"
                  : "due today"
          color: (parent.modelData.cold === true || Number(parent.modelData.overdue_days) > 0)
                 ? root.overdueColor : root.mutedColor
          font.family: Style.font.family
          font.pixelSize: Style.font.title
        }
      }
    }

    Text {
      visible: root.hiddenCount > 0
      textFormat: Text.PlainText
      text: "+" + root.hiddenCount + " more due"
      color: root.mutedColor
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }

    // Only three rows are shown, so the count is what carries the signal.
    Text {
      visible: root.coldDueCount > 0
      textFormat: Text.PlainText
      text: root.coldDueCount + " due items untouched " + root.coldDays + "d+"
      color: root.mutedColor
      font.family: Style.font.family
      font.pixelSize: Style.font.body
    }

    // Not a celebration. Not a streak. Just the fact.
    Text {
      visible: root.dueCount === 0
      textFormat: Text.PlainText
      text: "nothing due"
      color: root.mutedColor
      font.family: Style.font.family
      font.pixelSize: Style.font.title
    }

    Text {
      visible: root.coldTopics.length > 0
      textFormat: Text.PlainText
      // Count first: with many names the list is cut off, and the number
      // is what must be seen. The list is sorted longest-untouched first.
      text: root.coldTopics.length + " gone cold (" + root.coldDays + "d+): "
            + root.coldTopics.join(", ")
      color: root.mutedColor
      font.family: Style.font.family
      font.pixelSize: Style.font.body
      width: parent.width
      wrapMode: Text.WordWrap
      elide: Text.ElideRight
      maximumLineCount: 2
    }
  }
}
