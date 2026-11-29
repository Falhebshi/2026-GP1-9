import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import './InfoTip.css'

// A small "i" button next to a heading or value, with a short explanation that is shown only
// when asked for, instead of a box that always takes space.
//
//   label     what the button is for, read by screen readers, e.g. "About the sample run"
//   open      "hover"  the text shows while the pointer is on the button or the text, and while
//                      the button has keyboard focus
//             "click"  the text shows when the button is clicked, and hides on a second click,
//                      a click outside or Escape
//   align     "start"  the text box lines up with the button's left edge
//             "end"    with its right edge, for buttons near the right of the screen
//
// The text between <InfoTip> and </InfoTip> is the explanation; several separate points go in
// <span className="info-tip-point"> each, which shows them as a short bulleted list. Warnings
// and errors the user must see at once stay in a Notice; this is for explanations a user may
// want to read.
function InfoTip({ label = 'More information', open: mode = 'hover', align = 'start', children }) {
  const [shown, setShown] = useState(false)
  const [place, setPlace] = useState(null) // where the box goes in the window, in px
  const rootRef = useRef(null)
  const boxRef = useRef(null)
  const hideTimer = useRef(null)
  const id = useId()

  // Escape closes it; for "click", so does a click anywhere outside
  useEffect(() => {
    if (!shown) return undefined
    const onKey = (event) => {
      if (event.key === 'Escape') setShown(false)
    }
    const onClick = (event) => {
      if (!rootRef.current?.contains(event.target)) setShown(false)
    }
    document.addEventListener('keydown', onKey)
    if (mode === 'click') document.addEventListener('mousedown', onClick)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.removeEventListener('mousedown', onClick)
    }
  }, [shown, mode])

  useEffect(() => () => clearTimeout(hideTimer.current), [])

  // The box is placed in the window itself (position: fixed), not inside the card, so a card or
  // column that scrolls cannot cut it off. It goes under the button, moves back inside the window
  // near its edges, and goes above the button when there is no room below.
  const placeBox = useCallback(() => {
    const button = rootRef.current?.querySelector('.info-tip-button')
    const box = boxRef.current
    if (!button || !box) return
    const anchor = button.getBoundingClientRect()
    const { width, height } = box.getBoundingClientRect()
    const windowWidth = document.documentElement.clientWidth
    const windowHeight = document.documentElement.clientHeight
    let left = align === 'end' ? anchor.right + 4 - width : anchor.left - 4
    left = Math.max(EDGE_PX, Math.min(left, windowWidth - EDGE_PX - width))
    let top = anchor.bottom + GAP_PX
    if (top + height > windowHeight - EDGE_PX && anchor.top - GAP_PX - height >= EDGE_PX) {
      top = anchor.top - GAP_PX - height
    }
    setPlace({ left, top })
  }, [align])

  useLayoutEffect(() => {
    if (!shown) {
      setPlace(null)
      return undefined
    }
    placeBox()
    // Any scroll, of the page or of a column, closes the box: otherwise it would stay on screen
    // after its button has scrolled out of view, even on top of the navigation bar
    const close = () => setShown(false)
    window.addEventListener('scroll', close, true)
    window.addEventListener('resize', placeBox)
    return () => {
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', placeBox)
    }
  }, [shown, placeBox])

  // Hover: a short delay before hiding, so the pointer can move from the button to the text
  const show = () => {
    clearTimeout(hideTimer.current)
    setShown(true)
  }
  const hideSoon = () => {
    clearTimeout(hideTimer.current)
    hideTimer.current = setTimeout(() => setShown(false), 150)
  }
  const hover =
    mode === 'hover'
      ? { onMouseEnter: show, onMouseLeave: hideSoon, onFocus: show, onBlur: hideSoon }
      : {}

  return (
    <span className="info-tip" ref={rootRef} {...hover}>
      <button
        type="button"
        className={`info-tip-button${shown ? ' info-tip-button-open' : ''}`}
        aria-label={label}
        aria-expanded={mode === 'click' ? shown : undefined}
        aria-describedby={mode === 'hover' && shown ? id : undefined}
        aria-controls={mode === 'click' ? id : undefined}
        onClick={mode === 'click' ? () => setShown((value) => !value) : undefined}
      >
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
          <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" strokeWidth="1.4" />
          <path d="M8 7v4.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
          <circle cx="8" cy="4.8" r="0.95" fill="currentColor" />
        </svg>
      </button>
      {shown && (
        <span
          ref={boxRef}
          id={id}
          style={place ? { left: place.left, top: place.top } : { visibility: 'hidden' }}
          role={mode === 'hover' ? 'tooltip' : 'dialog'}
          aria-label={mode === 'click' ? label : undefined}
          className="info-tip-box"
        >
          {children}
        </span>
      )}
    </span>
  )
}

// How close the box may come to the edge of the window, and its distance from the button
const EDGE_PX = 8
const GAP_PX = 6

export default InfoTip
