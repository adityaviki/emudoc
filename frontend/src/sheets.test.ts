import { describe, expect, it } from 'vitest'
import type { Grid, SheetGrid } from './sheets.ts'
import { columnName, columnWidths, copiedHtml, copiedText, found, mergeAt, padded, rangeOf, rowsOf, sheetModel, spanOf, startsOf, styleOf, textAt, within } from './sheets.ts'

const sheet = (more: Partial<SheetGrid> = {}): SheetGrid => ({
  name: 'Invoices',
  hidden: false,
  columns: 3,
  widths: [null, null, null],
  default_width: null,
  frozen: 1,
  merges: [[4, 0, 4, 2]],
  hidden_rows: [2],
  rows: [
    [0, ['Date', 'Amount', 'Note'], 'ddd'],
    [1, ['04/03/2026', '1,234.50 €', 'says "paid"\tin full'], 'cca'],
    [2, ['hidden', '1'], ''],
    [4, ['Totals for March'], ''],
  ],
  ...more,
})

describe('the columns', () => {
  it('are named by letters as a spreadsheet names them', () => {
    expect([0, 1, 25, 26, 27, 51, 52, 701, 702].map(columnName)).toEqual(['A', 'B', 'Z', 'AA', 'AB', 'AZ', 'BA', 'ZZ', 'AAA'])
  })

  it('are as wide as the file says, a hidden one not at all', () => {
    const texts = { rows: [[0, ['Date', 'Amount', 'Note'], ''], [1, ['4/3/26', '1.00', 'x'], 'cca']] as SheetGrid['rows'] }
    expect(columnWidths(sheet({ ...texts, widths: [null, 40, 0], default_width: 10 }))).toEqual([75, 285, 0])
    expect(columnWidths(sheet({ ...texts, widths: [null, 40, 0] }))).toEqual([64, 285, 0])
  })

  it('are widened where a number or a date would not fit', () => {
    // '04/03/2026' is ten characters, the text 'Totals for March' left to run on or be cut.
    expect(columnWidths(sheet({ widths: [null, 40, 0] }))).toEqual([87, 285, 0])
  })

  it('are as wide as their text where the file says nothing', () => {
    expect(columnWidths(sheet())).toEqual([132, 87, 155])
  })

  it('go on past the sheet’s last, empty, to fill the view', () => {
    const model = sheetModel(sheet({ widths: [10, 10, 10] }))
    expect(model.starts).toEqual([0, 87, 174, 249])
    expect(padded(model, 400)).toEqual([0, 87, 174, 249, 313, 377, 441])
    expect(padded(model, 100)).toEqual(model.starts)
  })

  it('are found by where they start', () => {
    const starts = startsOf([10, 20, 30, 40])
    expect(starts).toEqual([0, 10, 30, 60, 100])
    expect(spanOf(starts, 0, 10)).toEqual([0, 0])
    expect(spanOf(starts, 15, 65)).toEqual([1, 3])
    expect(spanOf(starts, 15, 65, 1)).toEqual([0, 3])
    expect(spanOf(starts, 200, 300)).toEqual([3, 3])
    expect(spanOf([0], 0, 10)).toEqual([0, -1])
  })
})

describe('a cell', () => {
  it('reads its style from its letter', () => {
    expect(styleOf('a')).toEqual({ align: 'left', bold: false, italic: false })
    expect(styleOf('f')).toEqual({ align: 'right', bold: true, italic: false })
    expect(styleOf('h')).toEqual({ align: 'center', bold: false, italic: true })
    expect(styleOf('l')).toEqual({ align: 'right', bold: true, italic: true })
    expect(styleOf(undefined)).toEqual(styleOf('a'))
    expect(styleOf('z')).toEqual(styleOf('a'))
  })
})

describe('the rows', () => {
  it('shown leave the hidden ones out and keep the empty ones between', () => {
    const model = sheetModel(sheet())
    expect(model.shown).toEqual([0, 1, 3, 4])
    expect([...model.place]).toEqual([0, 1, -1, 2, 3])
    expect(model.frozen).toBe(1)
    expect(textAt(model, 3, 0)).toBe('Totals for March')
    expect(textAt(model, 2, 0)).toBe('')
    expect(mergeAt(model, 4, 1)).toEqual([4, 0, 4, 2])
    expect(mergeAt(model, 3, 1)).toBeUndefined()
  })

  it('of a passage are its blocks’ in the sheet of the first', () => {
    const grid: Grid = {
      sheets: [sheet(), sheet({ name: 'Other' })],
      spans: [
        [0, 0, 0, 0],
        [1, 0, 0, 200],
        [2, 0, 201, 300],
        [3, 1, 0, 0],
      ],
    }
    expect(rowsOf(grid, { start: 1, end: 3 })).toEqual({ sheet: 0, first: 0, last: 300 })
    expect(rowsOf(grid, { start: 2, end: 4 })).toEqual({ sheet: 0, first: 201, last: 300 })
    expect(rowsOf(grid, { start: 3, end: 4 })).toEqual({ sheet: 1, first: 0, last: 0 })
    expect(rowsOf(grid, { start: 9, end: 10 })).toBeNull()
    expect(rowsOf(grid, null)).toBeNull()
  })
})

describe('the cells chosen', () => {
  const model = sheetModel(sheet())
  const range = rangeOf({ row: 1, column: 2 }, { row: 0, column: 1 })

  it('make a range whichever corner came first', () => {
    expect(range).toEqual({ top: 0, bottom: 1, left: 1, right: 2 })
    expect(within(range, 1, 1)).toBe(true)
    expect(within(range, 1, 0)).toBe(false)
    expect(within(null, 0, 0)).toBe(false)
  })

  it('copy as a spreadsheet pastes them, a cell with a tab or a quote quoted', () => {
    expect(copiedText(model, range)).toBe('Amount\tNote\n1,234.50 €\t"says ""paid""\tin full"')
  })

  it('copy as a table, its text escaped', () => {
    expect(copiedHtml(model, rangeOf({ row: 0, column: 0 }, { row: 0, column: 1 }))).toBe('<table><tr><td>Date</td><td>Amount</td></tr></table>')
    const tagged = sheetModel(sheet({ rows: [[0, ['<b>&'], '']] }))
    expect(copiedHtml(tagged, rangeOf({ row: 0, column: 0 }, { row: 0, column: 0 }))).toBe('<table><tr><td>&lt;b&gt;&amp;</td></tr></table>')
  })
})

describe('finding', () => {
  it('lists the cells that hold the words, row by row, case ignored', () => {
    const model = sheetModel(sheet())
    expect(found(model, 'A')).toEqual([
      { row: 0, column: 0 },
      { row: 0, column: 1 },
      { row: 1, column: 2 },
      { row: 3, column: 0 },
    ])
    expect(found(model, '  ')).toEqual([])
    expect(found(model, 'hidden')).toEqual([])
  })
})
