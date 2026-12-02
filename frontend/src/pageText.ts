// A drawn page's text laid over its image (backend/app/parsing/render.py, `text`), so that it selects, copies and
// is found as it reads: each run, a line or a table's cell, a span at its place, its glyphs stretched across to the
// run's width as pdf.js stretches its own.

import type { PageText } from './api.ts'

/** The font the layer lays its runs in (`.page-runs` in index.css), the one they are measured in. */
export const LAYER_FONT = 'sans-serif'
/** The size runs are measured at, in pixels: a run's width grows with its font size, so one size serves for all. */
export const MEASURED_AT = 100

/** A run as the layer places it: its box in percent of the page, its font size in percent of the page's width (cqw). */
export interface LaidRun {
  left: number
  top: number
  height: number
  fontSize: number
  /** How much wider than the font draws it the run is on the page, for `scaleX`. */
  stretch: number
  text: string
  eol: boolean
}

/** How wide `text` is in the layer's font at MEASURED_AT pixels. */
export type Measure = (text: string) => number

/**
 * The runs of a page's text as the layer places them. A run's font size is its height, so its line is as tall as the
 * run; its stretch makes the text the font draws, `width` at MEASURED_AT, as wide as the run, at any size the page is
 * shown at, since both grow with the page.
 */
export function layRuns(page: PageText, measure: Measure): LaidRun[] {
  if (!page.size) return []
  const [width, height] = page.size
  return page.runs.map(([x0, top, x1, bottom, text, eol]) => {
    const size = bottom - top
    const drawn = (measure(text) * size) / MEASURED_AT
    return {
      left: (x0 / width) * 100,
      top: (top / height) * 100,
      height: (size / height) * 100,
      fontSize: (size / width) * 100,
      stretch: drawn > 0 ? (x1 - x0) / drawn : 1,
      text,
      eol,
    }
  })
}

let canvas: CanvasRenderingContext2D | null | undefined

/** Measures by a canvas in the layer's font, made once; 0 where the browser gives no canvas, which leaves runs unstretched. */
export const canvasMeasure: Measure = (text) => {
  if (canvas === undefined) {
    canvas = globalThis.document?.createElement('canvas').getContext('2d') ?? null
    if (canvas) canvas.font = `${MEASURED_AT}px ${LAYER_FONT}`
  }
  return canvas ? canvas.measureText(text).width : 0
}
