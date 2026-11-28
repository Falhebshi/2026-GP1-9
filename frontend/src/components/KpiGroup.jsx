import InfoTip from './InfoTip'
import { kpiNotes } from '../utils/kpiNotes'
import './KpiGroup.css'

// A group of KpiTiles with what they share said once instead of on every tile: what the
// changes are compared with and how the values were measured. The two sentences sit behind a
// small info button above the tiles, so they do not take space all the time.
//
//   compared    e.g. "the 15 minutes before" gives "Changes compared with the 15 minutes before"
//   results     the KpiResults shown, for the method line
//               ("All simulated except v/c ratio (HCM)")
//   showNotes   false when the page shows the sentences itself (utils/kpiNotes.js), e.g. in
//               its card header
//   heading     a short line above the tiles with the info button next to it, e.g. "Over the
//               whole period". Without it the button sits in the top right corner of the last tile
//   children    the tiles
function KpiGroup({ compared, results = [], showNotes = true, heading, children }) {
  const notes = kpiNotes(compared, results)
  const info = (
    <InfoTip label="About these values" align={heading ? 'start' : 'end'}>
      {notes.join('. ')}.
    </InfoTip>
  )

  return (
    <div className="kpi-group">
      {heading && (
        <div className="kpi-group-heading">
          <span>{heading}</span>
          {showNotes && notes.length > 0 && info}
        </div>
      )}
      {!heading && showNotes && notes.length > 0 && (
        <div className="kpi-group-info">{info}</div>
      )}
      {children}
    </div>
  )
}

export default KpiGroup
