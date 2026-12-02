import { describe, expect, it } from 'vitest'
import type { PageText } from './api.ts'
import { MEASURED_AT, layRuns } from './pageText.ts'

// Every character half as wide as the font is tall, as a stand-in for the canvas.
const halfEm = (text: string) => text.length * MEASURED_AT * 0.5

describe('layRuns', () => {
  it('places a run in percent of the page and stretches its text to its width', () => {
    const page: PageText = {
      size: [600, 800],
      runs: [
        [60, 80, 260, 100, 'Consulting', false],
        [300, 80, 360, 100, 'EUR', true],
      ],
    }
    const [first, second] = layRuns(page, halfEm)
    expect(first).toEqual({ left: 10, top: 10, height: 2.5, fontSize: (20 / 600) * 100, stretch: 2, text: 'Consulting', eol: false })
    // Three characters at 20 points are 30 wide; the run is 60.
    expect(second.stretch).toBe(2)
    expect(second.eol).toBe(true)
  })

  it('places and stretches a run the same on a page twice as large', () => {
    const small = layRuns({ size: [300, 400], runs: [[10, 10, 110, 22, 'Master Services Agreement', true]] }, halfEm)[0]
    const large = layRuns({ size: [600, 800], runs: [[20, 20, 220, 44, 'Master Services Agreement', true]] }, halfEm)[0]
    // 25 characters at 12 points are 150 wide; the run is 100.
    expect(small.stretch).toBeCloseTo(100 / 150)
    expect(large).toEqual(small)
  })

  it('leaves a run unstretched where nothing measures it, and lays nothing for a scan', () => {
    expect(layRuns({ size: [600, 800], runs: [[0, 0, 100, 10, 'Total', true]] }, () => 0)[0].stretch).toBe(1)
    expect(layRuns({ size: null, runs: [] }, halfEm)).toEqual([])
  })
})
