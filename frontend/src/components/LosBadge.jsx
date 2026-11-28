import './LosBadge.css'

// A level-of-service grade, A to F, as a small colored square.
// The colors run like traffic colors, from green (A, free flow) to dark red (F, breakdown).
//
//   grade   'A' to 'F'. Leave it out when there is no grade: the badge
//           then shows a dash instead of a misleading letter.
//   label   text read out by screen readers (optional)
function LosBadge({ grade, label, className = '' }) {
  const known = GRADES.includes(grade)

  return (
    <span
      className={`los-badge ${known ? `los-badge-${grade.toLowerCase()}` : 'los-badge-none'} ${className}`}
      title={known ? `Level of service ${grade}` : 'Level of service unavailable'}
      aria-label={label ?? (known ? `Level of service ${grade}` : 'Level of service unavailable')}
    >
      {known ? grade : '–'}
    </span>
  )
}

export const GRADES = ['A', 'B', 'C', 'D', 'E', 'F']

// What each grade means. A signalized intersection's grade comes from its control delay alone
// (HCM), so the names describe the delay. In pairs they give the three levels of the Current
// Traffic timeline: A-B low, C-D moderate, E-F high delay
export const LOS_NAMES = {
  A: 'Very low delay',
  B: 'Low delay',
  C: 'Moderate delay',
  D: 'Considerable delay',
  E: 'High delay',
  F: 'Excessive delay',
}

export default LosBadge