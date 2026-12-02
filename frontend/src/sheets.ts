/**
 * A spreadsheet's grid, as its parse kept it (backend/app/parsing/sheet.py, `GET /api/documents/{id}/sheets`): its
 * sheets with each cell written as the spreadsheet shows it, and which rows each of the document's blocks came from.
 * What the grid on the page (components/SheetGrid.tsx) needs worked out of it: the columns' widths, the rows shown,
 * the cells chosen and their copy, the cells a search finds and the rows a cited passage covers.
 */

export interface SheetGrid {
  name: string
  hidden: boolean
  columns: number
  /** Each column's width in Excel's characters, 0 for a hidden one, null for the sheet's default. */
  widths: (number | null)[]
  default_width: number | null
  /** The rows frozen at the top, which stay in sight as the sheet scrolls. */
  frozen: number
  /** Cells merged into one: first row, first column, last row, last column, from 0. */
  merges: [number, number, number, number][]
  hidden_rows: number[]
  /** The rows that hold a cell: the row's number from 0, its cells' text, their styles a letter each (or ''). */
  rows: [number, string[], string][]
}

export interface Grid {
  sheets: SheetGrid[]
  /** Block ordinal, sheet, first row and last row. */
  spans: [number, number, number, number][]
}

/** The pixel sizes of the grid: a row, the column letters' row, and a character of Excel's widths (Calibri's digit). */
export const ROW_HEIGHT = 24
export const HEADER_HEIGHT = 24
const CHAR_WIDTH = 7
/** A character of the grid's own text, which is wider than Calibri's, and a cell's padding. */
const TEXT_WIDTH = 7.5
const PADDING = 12
/** Excel's default width, in characters, for a sheet that names none. */
const DEFAULT_WIDTH = 8.43
/** A column whose width the file does not give is as wide as its text, within these. */
const AUTO_WIDTH = { min: 64, max: 320 }

/** A column's letters: 0 is A, 25 Z, 26 AA. */
export function columnName(index: number): string {
  let name = ''
  for (let n = index + 1; n > 0; n = Math.floor((n - 1) / 26)) {
    name = String.fromCharCode(65 + ((n - 1) % 26)) + name
  }
  return name
}

export interface CellStyle {
  align: 'left' | 'center' | 'right'
  bold: boolean
  italic: boolean
}

const ALIGNS = ['left', 'center', 'right'] as const

/** A cell's style from its letter (`style_code` in backend/app/parsing/sheet.py): a to c plain, then bold, italic, both. */
export function styleOf(code: string | undefined): CellStyle {
  const n = code ? code.charCodeAt(0) - 97 : 0
  if (!(n >= 0 && n < 12)) return { align: 'left', bold: false, italic: false }
  return { align: ALIGNS[n % 3], bold: n % 6 >= 3, italic: n >= 6 }
}

/** A sheet made ready to draw: the rows shown (none hidden) and where each sheet row is among them, the cells by row, the columns' widths and where each starts. */
export interface SheetModel {
  /** The sheet row each shown row is, in order. */
  shown: number[]
  /** Where a sheet row is among the shown rows, -1 for a hidden one. */
  place: Int32Array
  cells: Map<number, [string[], string]>
  widths: number[]
  /** Where each column starts, and the last entry where the last ends. */
  starts: number[]
  /** The width of an empty column past the sheet's last, drawn to fill the view. */
  blank: number
  /** The shown rows frozen at the top. */
  frozen: number
  merges: [number, number, number, number][]
  columns: number
}

export function sheetModel(sheet: SheetGrid): SheetModel {
  const cells = new Map<number, [string[], string]>()
  for (const [row, texts, styles] of sheet.rows) cells.set(row, [texts, styles])
  const last = sheet.rows.length ? sheet.rows[sheet.rows.length - 1][0] : -1
  const hidden = new Set(sheet.hidden_rows)
  const place = new Int32Array(last + 1).fill(-1)
  const shown: number[] = []
  let frozen = 0
  for (let row = 0; row <= last; row++) {
    if (hidden.has(row)) continue
    place[row] = shown.length
    shown.push(row)
    if (row < sheet.frozen) frozen++
  }
  const widths = columnWidths(sheet)
  const blank = excelPixels(sheet.default_width ?? DEFAULT_WIDTH)
  return { shown, place, cells, widths, starts: startsOf(widths), blank, frozen, merges: sheet.merges, columns: sheet.columns }
}

const excelPixels = (characters: number) => Math.round(characters * CHAR_WIDTH + 5)
const fitted = (length: number) => Math.min(AUTO_WIDTH.max, Math.max(AUTO_WIDTH.min, Math.round(length * TEXT_WIDTH + PADDING)))

/**
 * Each column's width in pixels: as the file gives it in characters, widened where a number or a date would not fit
 * (Excel shows #### there, in a narrower font than the grid's), or where the file gives no width at all (a CSV
 * file, a workbook a program wrote) as wide as the column's text, within AUTO_WIDTH.
 */
export function columnWidths(sheet: SheetGrid): number[] {
  const given = sheet.default_width != null || sheet.widths.some((width) => width != null)
  const longest = new Array<number>(sheet.columns).fill(0)
  // A number's, a date's, a truth value's: whatever is not set to the left.
  const figures = new Array<number>(sheet.columns).fill(0)
  // Every row, which takes a few milliseconds for a hundred thousand: a long figure far down is cut as much as one at the top.
  for (const [, texts, styles] of sheet.rows) {
    texts.forEach((text, column) => {
      longest[column] = Math.max(longest[column], text.length)
      if (styleOf(styles[column]).align !== 'left') figures[column] = Math.max(figures[column], text.length)
    })
  }
  return longest.map((length, column) => {
    if (!given) return fitted(length)
    const width = sheet.widths[column]
    if (width === 0) return 0
    const pixels = excelPixels(width ?? sheet.default_width ?? DEFAULT_WIDTH)
    return figures[column] ? Math.max(pixels, fitted(figures[column])) : pixels
  })
}

/** Where the columns start with empty ones after the sheet's last until they reach `width`, as a spreadsheet fills its window. */
export function padded(model: SheetModel, width: number): number[] {
  const starts = [...model.starts]
  while (starts[starts.length - 1] < width && model.blank > 0) starts.push(starts[starts.length - 1] + model.blank)
  return starts
}

export function startsOf(sizes: number[]): number[] {
  const starts = [0]
  for (const size of sizes) starts.push(starts[starts.length - 1] + size)
  return starts
}

/** The first and last index whose span [starts[i], starts[i + 1]) meets [from, to), widened by `extra` each way. */
export function spanOf(starts: number[], from: number, to: number, extra = 0): [number, number] {
  const count = starts.length - 1
  if (count <= 0) return [0, -1]
  const at = (x: number) => {
    let low = 0
    let high = count - 1
    while (low < high) {
      const middle = (low + high + 1) >> 1
      if (starts[middle] <= x) low = middle
      else high = middle - 1
    }
    return low
  }
  return [Math.max(0, at(from) - extra), Math.min(count - 1, at(Math.max(from, to - 1)) + extra)]
}

/** A cell by its place among the shown rows and its column. */
export interface Cell {
  row: number
  column: number
}

export interface Range {
  top: number
  left: number
  bottom: number
  right: number
}

export const rangeOf = (anchor: Cell, focus: Cell): Range => ({
  top: Math.min(anchor.row, focus.row),
  bottom: Math.max(anchor.row, focus.row),
  left: Math.min(anchor.column, focus.column),
  right: Math.max(anchor.column, focus.column),
})

export const within = (range: Range | null, row: number, column: number) =>
  range != null && row >= range.top && row <= range.bottom && column >= range.left && column <= range.right

/** The text of the cell at a shown row and a column. */
export function textAt(model: SheetModel, row: number, column: number): string {
  return model.cells.get(model.shown[row])?.[0][column] ?? ''
}

/** The merged range a cell begins, or the one it lies under, by its sheet row. */
export function mergeAt(model: SheetModel, sheetRow: number, column: number) {
  return model.merges.find(([top, left, bottom, right]) => sheetRow >= top && sheetRow <= bottom && column >= left && column <= right)
}

function chosen(model: SheetModel, range: Range): string[][] {
  const rows: string[][] = []
  for (let row = range.top; row <= range.bottom; row++) {
    const cells: string[] = []
    for (let column = range.left; column <= range.right; column++) cells.push(textAt(model, row, column))
    rows.push(cells)
  }
  return rows
}

/** The chosen cells as a spreadsheet takes them pasted: a tab between cells, a line a row, a cell holding either quoted. */
export function copiedText(model: SheetModel, range: Range): string {
  const quoted = (text: string) => (/[\t\n"]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text)
  return chosen(model, range)
    .map((cells) => cells.map(quoted).join('\t'))
    .join('\n')
}

/** The chosen cells as a table, which a spreadsheet or a document pasted into keeps as cells. */
export function copiedHtml(model: SheetModel, range: Range): string {
  const escaped = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
  const rows = chosen(model, range).map((cells) => `<tr>${cells.map((text) => `<td>${escaped(text)}</td>`).join('')}</tr>`)
  return `<table>${rows.join('')}</table>`
}

/** The cells whose text holds the words, row by row, case ignored. */
export function found(model: SheetModel, words: string): Cell[] {
  const wanted = words.trim().toLocaleLowerCase()
  if (!wanted) return []
  const cells: Cell[] = []
  model.shown.forEach((sheetRow, row) => {
    model.cells.get(sheetRow)?.[0].forEach((text, column) => {
      if (text.toLocaleLowerCase().includes(wanted)) cells.push({ row, column })
    })
  })
  return cells
}

/** The sheet and the rows of the blocks from `start` to `end` (exclusive), as their spans say: the first block's sheet. */
export function rowsOf(grid: Grid, focus: { start: number; end: number } | null): { sheet: number; first: number; last: number } | null {
  if (!focus) return null
  const spans = grid.spans.filter(([ordinal]) => ordinal >= focus.start && ordinal < focus.end)
  if (!spans.length) return null
  const sheet = spans[0][1]
  const mine = spans.filter((span) => span[1] === sheet)
  return { sheet, first: Math.min(...mine.map((span) => span[2])), last: Math.max(...mine.map((span) => span[3])) }
}
