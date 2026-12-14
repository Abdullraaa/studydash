import QtQuick
import qs.Commons

// The H page: every week of study since the first session, and the split
// by course.
//
// Same contract as the rest of the overlay: every number shown as text is a
// field of stats.json's `history`, written by `studydash collect`. The only
// arithmetic here is layout: bar heights, and how many weeks fit across.
// Weeks that do not fit are dropped from the view, oldest first, and the
// page says so; the data itself is untouched.
//
// Tone: a record, not a scoreboard. No streaks, no accent colour, nothing
// that celebrates.
Item {
  id: root

  property var history: null
  property color textColor: Color.foreground
  property color mutedColor: Color.muted
  property string fontFamily: Style.font.family

  readonly property var allWeeks: (root.history && root.history.weeks) ? root.history.weeks : []
  readonly property real targetWeekly: root.history ? Number(root.history.target_weekly) : 0

  function fmtWeek(w) {
    if (!w) return "—"
    return "week of " + String(w.week_start || "").slice(5) + "   ·   "
           + Number(w.hours).toFixed(1) + "h"
  }

  // An old stats.json, written before history existed.
  Column {
    anchors.centerIn: parent
    spacing: Style.spacing.md
    visible: !root.history

    Text {
      textFormat: Text.PlainText
      text: "no history yet"
      color: root.mutedColor
      font.family: root.fontFamily
      font.pixelSize: Style.font.title
      anchors.horizontalCenter: parent.horizontalCenter
    }

    Text {
      textFormat: Text.PlainText
      text: "run: studydash collect"
      color: root.mutedColor
      font.family: root.fontFamily
      font.pixelSize: Style.font.body
      anchors.horizontalCenter: parent.horizontalCenter
    }
  }

  // ------------------------------------------------------------- the bars
  ZoneCard {
    id: barsCard
    visible: !!root.history
    anchors.left: parent.left
    anchors.top: parent.top
    anchors.bottom: parent.bottom
    width: Math.round((root.width - Style.spacing.lg) * 0.66)

    Item {
      anchors.fill: parent

      Text {
        id: heading
        textFormat: Text.PlainText
        color: root.mutedColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.subtitle
        text: "study hours by week"
      }

      Text {
        anchors.right: parent.right
        anchors.baseline: heading.baseline
        visible: bars.hiddenCount > 0
        textFormat: Text.PlainText
        color: root.mutedColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        text: "showing last " + bars.shown.length + " of " + root.allWeeks.length + " weeks"
      }

      Text {
        anchors.centerIn: parent
        visible: root.allWeeks.length === 0
        textFormat: Text.PlainText
        color: root.mutedColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.title
        text: "no study sessions logged yet"
      }

      Item {
        id: bars
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: heading.bottom
        anchors.topMargin: Style.spacing.lg + Style.font.caption + Style.spacing.xxs
        anchors.bottom: parent.bottom
        visible: root.allWeeks.length > 0

        readonly property int gap: Style.spacing.sm
        readonly property int minBar: Style.space(14)

        // The target label lives in a gutter of its own, left of every bar,
        // so no value label can ever land on it - wherever the line sits.
        TextMetrics {
          id: targetMetrics
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          text: root.targetWeekly.toFixed(0) + "h target"
        }
        readonly property real gutter: root.targetWeekly > 0
                                       ? Math.ceil(targetMetrics.advanceWidth) + Style.spacing.md : 0
        readonly property real plotWidth: Math.max(0, width - gutter)

        readonly property int fit: Math.max(1, Math.floor((plotWidth + gap) / (minBar + gap)))
        readonly property var shown: root.allWeeks.slice(Math.max(0, root.allWeeks.length - fit))
        readonly property int hiddenCount: root.allWeeks.length - shown.length
        readonly property real barW: (plotWidth - gap * Math.max(0, shown.length - 1))
                                     / Math.max(1, shown.length)
        // Label every k-th week, counted back from the newest, so labels
        // never collide however many weeks are on screen.
        readonly property int labelEvery: Math.max(1, Math.ceil((Style.font.caption * 3.2 + gap)
                                                                / (barW + gap)))
        readonly property bool roomForValues: barW >= Style.font.caption * 2.2

        readonly property int labelHeight: Style.font.caption + Style.spacing.sm
        readonly property real plotHeight: Math.max(Style.space(40), height - labelHeight)
        // Above the tallest bar: its value, and "so far" if it is this week.
        readonly property int valueLine: Style.font.caption + Style.spacing.xxs
        readonly property real barArea: Math.max(Style.space(20), plotHeight - valueLine * 2)

        readonly property real scaleMax: {
          var top = root.targetWeekly
          for (var i = 0; i < shown.length; i++) {
            var h = Number(shown[i].hours)
            if (isFinite(h) && h > top) top = h
          }
          return top > 0 ? top : 1
        }

        readonly property real targetY: Math.round(plotHeight - (root.targetWeekly / scaleMax) * barArea)

        // A partial week is always at least an outline, even at 0h: an
        // invisible bar reads as a missing week, not an unfinished one.
        function barHeight(hours, partial) {
          var h = Number(hours)
          var floor = partial ? Style.space(2) : 0
          if (!isFinite(h) || h <= 0) return floor
          return Math.max(Style.space(2), Math.round((h / scaleMax) * barArea))
        }

        // Target line, behind the bars, starting where its label ends.
        Rectangle {
          visible: root.targetWeekly > 0
          x: bars.gutter - Math.round(bars.gap / 2)
          width: bars.width - x
          height: Math.max(1, Style.space(1))
          color: Util.alpha(root.mutedColor, 0.55)
          y: bars.targetY
        }

        Text {
          visible: root.targetWeekly > 0
          textFormat: Text.PlainText
          text: targetMetrics.text
          color: root.mutedColor
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          x: 0
          y: bars.targetY - Math.round(height / 2)
        }

        Repeater {
          model: bars.shown

          Item {
            required property var modelData
            required property int index

            readonly property bool partial: modelData.partial === true
            readonly property string courseStart: String(modelData.course_start || "")

            x: bars.gutter + index * (bars.barW + bars.gap)
            width: bars.barW
            height: bars.height

            // A full week is filled; the current, unfinished one is drawn
            // hollow so it does not read as a bad week.
            Rectangle {
              anchors.bottom: parent.bottom
              anchors.bottomMargin: bars.labelHeight
              anchors.left: parent.left
              anchors.right: parent.right
              height: bars.barHeight(parent.modelData.hours, parent.partial)
              radius: Style.cornerRadius
              color: parent.partial ? "transparent" : Util.alpha(root.textColor, 0.75)
              border.width: parent.partial ? Math.max(1, Style.space(1)) : 0
              border.color: Util.alpha(root.textColor, 0.6)
            }

            // Every week shows its value, 0 included: an empty week is a
            // fact to read, not a gap. This week adds "so far" under it.
            Text {
              visible: bars.roomForValues
              textFormat: Text.PlainText
              text: (Number(parent.modelData.hours) || 0).toFixed(1)
              color: root.mutedColor
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              anchors.horizontalCenter: parent.horizontalCenter
              anchors.bottom: parent.bottom
              anchors.bottomMargin: bars.labelHeight
                                    + bars.barHeight(parent.modelData.hours, parent.partial)
                                    + Style.spacing.xxs
                                    + (parent.partial ? bars.valueLine : 0)
            }

            Text {
              visible: bars.roomForValues && parent.partial
              textFormat: Text.PlainText
              text: "so far"
              color: Util.alpha(root.mutedColor, 0.7)
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              anchors.horizontalCenter: parent.horizontalCenter
              anchors.bottom: parent.bottom
              anchors.bottomMargin: bars.labelHeight
                                    + bars.barHeight(parent.modelData.hours, true)
                                    + Style.spacing.xxs
            }

            // Week label on the axis.
            Text {
              visible: (bars.shown.length - 1 - parent.index) % bars.labelEvery === 0
              textFormat: Text.PlainText
              text: String(parent.modelData.week_start || "").slice(5)
              color: root.mutedColor
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              anchors.horizontalCenter: parent.horizontalCenter
              anchors.bottom: parent.bottom
            }

            // A course begins this week: a tick on the axis, left of the bar,
            // with the course name above the plot.
            Rectangle {
              visible: parent.courseStart !== ""
              x: -Math.round(bars.gap / 2) - Math.max(1, Style.space(1))
              y: -(Style.font.caption + Style.spacing.xxs)
              width: Math.max(1, Style.space(2))
              height: bars.height + Style.font.caption + Style.spacing.xxs
              color: Util.alpha(root.mutedColor, 0.7)
            }

            Text {
              visible: parent.courseStart !== ""
              textFormat: Text.PlainText
              text: parent.courseStart
              color: root.mutedColor
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
              y: -(Style.font.caption + Style.spacing.xxs)
              elide: Text.ElideRight

              // Right of the mark when the name fits there; otherwise left
              // of it, ending at the mark, so a course starting in the newest
              // week is not cut off at the card's edge. Elided only if it
              // fits neither side.
              readonly property real mark: -Math.round(bars.gap / 2)
              readonly property real roomRight: bars.width - parent.x - mark - Style.spacing.xxs * 2
              readonly property real roomLeft: parent.x + mark - Style.spacing.xxs * 2
              readonly property bool onLeft: implicitWidth > roomRight && roomLeft > roomRight
              width: Math.max(0, Math.min(implicitWidth, onLeft ? roomLeft : roomRight))
              x: onLeft ? mark - Style.spacing.xxs - width : mark + Style.spacing.xxs * 2
              horizontalAlignment: onLeft ? Text.AlignRight : Text.AlignLeft
            }
          }
        }
      }
    }
  }

  // ------------------------------------------------------------ the summary
  ZoneCard {
    visible: !!root.history
    anchors.right: parent.right
    anchors.top: parent.top
    anchors.bottom: parent.bottom
    anchors.left: barsCard.right
    anchors.leftMargin: Style.spacing.lg

    Column {
      anchors.fill: parent
      spacing: Style.spacing.md

      Text {
        textFormat: Text.PlainText
        color: root.mutedColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.subtitle
        text: "summary"
      }

      Text {
        textFormat: Text.PlainText
        color: root.textColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.title
        text: root.history ? Number(root.history.total_hours).toFixed(1) + "h total" : ""
      }

      Repeater {
        model: [
          ["best", root.history ? root.history.best_week : null],
          ["worst", root.history ? root.history.worst_week : null]
        ]

        Column {
          required property var modelData
          width: parent.width
          spacing: Style.spacing.xxs

          Text {
            textFormat: Text.PlainText
            color: root.mutedColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            text: parent.modelData[0] + " full week"
          }

          Text {
            textFormat: Text.PlainText
            color: root.textColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            text: root.fmtWeek(parent.modelData[1])
          }
        }
      }

      Column {
        width: parent.width
        spacing: Style.spacing.xxs

        Text {
          textFormat: Text.PlainText
          color: root.mutedColor
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
          text: "on target (current " + root.targetWeekly.toFixed(0) + "h)"
        }

        Text {
          textFormat: Text.PlainText
          color: root.textColor
          font.family: root.fontFamily
          font.pixelSize: Style.font.body
          text: {
            var t = root.history ? root.history.weeks_on_target : null
            if (!t || Number(t.of) === 0) return "no full weeks yet"
            return t.hit + " of " + t.of + " full weeks"
          }
        }
      }

      Item { width: 1; height: Style.spacing.sm }

      Text {
        textFormat: Text.PlainText
        color: root.mutedColor
        font.family: root.fontFamily
        font.pixelSize: Style.font.caption
        text: "by course"
      }

      Repeater {
        model: (root.history && root.history.courses) ? root.history.courses : []

        Column {
          required property var modelData
          width: parent.width
          spacing: 0

          Text {
            width: parent.width
            textFormat: Text.PlainText
            color: root.textColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.body
            elide: Text.ElideRight
            text: String(parent.modelData.name || "")
          }

          Text {
            textFormat: Text.PlainText
            color: root.mutedColor
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
            text: Number(parent.modelData.hours).toFixed(1) + "h   ·   "
                  + parent.modelData.weeks + (Number(parent.modelData.weeks) === 1 ? " week" : " weeks")
                  + "   ·   " + (parent.modelData.start ? String(parent.modelData.start).slice(5) : "—")
                  + " – " + String(parent.modelData.end || "").slice(5)
          }
        }
      }
    }
  }
}
