// A spreadsheet drawn as a grid, read only: its sheets as tabs, each cell written as the spreadsheet shows it
// (backend/app/parsing/sheet.py), with the column letters and the row numbers, the sheet's widths, merged cells and
// frozen rows. Cells are chosen by the mouse or the keyboard and copied as a spreadsheet pastes them; a search
// finds a cell by its text; the rows of a cited passage are marked. Only the rows and columns in sight are drawn,
// so a sheet of a hundred thousand rows scrolls as one of ten. The document tab shows a member's
// (workspace/DocumentTab.tsx), and a share link's page its visitor's (shared/SharedPage.tsx).

import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ClipboardEvent, KeyboardEvent, MouseEvent, ReactNode } from 'react'
import { flushSync } from 'react-dom'
import { Search } from 'lucide-react'
import { api } from '../api.ts'
import type { Block } from '../api.ts'
import type { Cell, Grid, SheetModel } from '../sheets.ts'
import { HEADER_HEIGHT, ROW_HEIGHT, columnName, copiedHtml, copiedText, found, padded, rangeOf, rowsOf, sheetModel, spanOf, styleOf, textAt, within } from '../sheets.ts'
import { SheetView } from './DocumentViews.tsx'
import type { BlockFocus } from './DocumentViews.tsx'
import { Loading } from './ui.tsx'

/** Rows and pixels of columns drawn beyond the view each way, so a scroll shows no gap before the next draw. */
const EXTRA_ROWS = 12
const EXTRA_COLUMNS = 2
/** Empty columns a cell's text may run on into, past the ones in sight. */
const SPILL = 6

interface SheetPaneProps {
  /** The grid's path (`sheetsPath`, `sharedSheetsPath`), and what changes when the document is read again. */
  path: string
  version: string | number
  label: string
  /** The document's blocks, shown as tables where it has no grid: a workbook indexed before grids were kept. */
  blocks: Block[]
  focus: BlockFocus | null
}

/** A spreadsheet's grid once it comes, or its tables where its parse kept none. */
export function SheetPane({ path, version, label, blocks, focus }: SheetPaneProps) {
  const grid = useQuery({ queryKey: ['sheets', path, version], queryFn: () => api.sheets(path) })
  if (grid.isPending) return <Loading />
  if (grid.isError || !grid.data.sheets.length) return <SheetView label={label} blocks={blocks} focus={focus} />
  return <SheetGrid grid={grid.data} label={label} focus={focus} />
}

interface Marked {
  first: number
  last: number
}

function SheetGrid({ grid, label, focus }: { grid: Grid; label: string; focus: BlockFocus | null }) {
  const marked = rowsOf(grid, focus)
  const markedKey = marked ? `${marked.sheet}:${marked.first}:${marked.last}` : ''
  const [selected, setSelected] = useState(marked?.sheet ?? 0)
  // A new passage brings its sheet to the front; the member may then switch sheets freely.
  const [lastMarked, setLastMarked] = useState(markedKey)
  if (markedKey !== lastMarked) {
    setLastMarked(markedKey)
    if (marked) setSelected(marked.sheet)
  }
  const index = Math.min(selected, grid.sheets.length - 1)
  const sheet = grid.sheets[index]
  const model = useMemo(() => sheetModel(sheet), [sheet])

  const [search, setSearch] = useState({ words: '', hit: 0 })
  const hits = useMemo(() => found(model, search.words), [model, search.words])
  const hit = hits.length ? hits[((search.hit % hits.length) + hits.length) % hits.length] : null
  const step = (by: number) => setSearch((now) => ({ ...now, hit: now.hit + by }))
  const status = !search.words.trim() ? '' : hits.length ? `${(((search.hit % hits.length) + hits.length) % hits.length) + 1} of ${hits.length}` : 'No cells match'

  return (
    <div className="flex min-h-0 flex-1 flex-col print:block">
      <div className="flex shrink-0 items-center gap-2 border-b border-line bg-surface px-3 py-1.5 text-[13px] print:hidden">
        {grid.sheets.length > 1 && (
          <div role="group" aria-label="Sheets" className="no-scrollbar flex min-w-0 flex-1 gap-1 overflow-x-auto">
            {grid.sheets.map((item, at) => (
              <button
                key={at}
                type="button"
                aria-pressed={at === index}
                onClick={() => {
                  setSelected(at)
                  setSearch((now) => ({ ...now, hit: 0 }))
                }}
                className={`h-7 shrink-0 rounded-md px-2.5 transition ${at === index ? 'bg-sunken font-medium text-ink' : 'text-muted hover:bg-sunken/60 hover:text-ink'}`}
              >
                {item.name}
                {item.hidden && ' (hidden)'}
              </button>
            ))}
          </div>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-2">
          <span role="status" className="text-[12px] text-muted">
            {status}
          </span>
          <label className="relative flex items-center">
            <Search className="pointer-events-none absolute left-2 size-3.5 text-muted" aria-hidden />
            <input
              type="search"
              aria-label="Find in the sheet"
              placeholder="Find in the sheet"
              value={search.words}
              onChange={(event) => setSearch({ words: event.target.value, hit: 0 })}
              onKeyDown={(event) => {
                if (event.key === 'Enter') {
                  event.preventDefault()
                  step(event.shiftKey ? -1 : 1)
                }
              }}
              className="field h-7 w-44 py-0 pr-2 pl-7 text-[13px] placeholder:text-muted"
            />
          </label>
        </div>
      </div>
      <SheetBody
        key={index}
        model={model}
        label={grid.sheets.length > 1 ? `${label}, sheet ${sheet.name}` : label}
        title={grid.sheets.length > 1 ? sheet.name : null}
        marked={marked?.sheet === index ? marked : null}
        target={hit}
      />
    </div>
  )
}

interface SheetBodyProps {
  model: SheetModel
  label: string
  /** The sheet's name above its cells when printed, where there are several. */
  title: string | null
  marked: Marked | null
  /** The cell the search is at, chosen and brought into sight. */
  target: Cell | null
}

function SheetBody({ model, label, title, marked, target }: SheetBodyProps) {
  const scroller = useRef<HTMLDivElement>(null)
  const id = useId()
  const printing = usePrinting()
  const [view, setView] = useState({ top: 0, left: 0, width: 1200, height: 800 })
  const [anchor, setAnchor] = useState<Cell | null>(null)
  const [cursor, setCursor] = useState<Cell | null>(null)
  const dragging = useRef(false)
  // The cell to bring into sight after the next draw: the keyboard's and the search's, never the mouse's.
  const [follow, setFollow] = useState<Cell | null>(null)
  const [lastTarget, setLastTarget] = useState(target)
  if (target !== lastTarget) {
    setLastTarget(target)
    if (target) {
      setAnchor(target)
      setCursor(target)
      setFollow(target)
    }
  }

  const rowCount = model.shown.length
  const lastRow = model.shown[rowCount - 1] ?? 0
  const rowHeaderWidth = Math.max(40, String(lastRow + 1).length * 8 + 16)
  const stuck = HEADER_HEIGHT + model.frozen * ROW_HEIGHT
  // The sheet's columns, then empty ones to fill the view, which a cell's text may run on into.
  const starts = useMemo(() => padded(model, view.width - rowHeaderWidth), [model, view.width, rowHeaderWidth])
  const columns = starts.length - 1
  const width = rowHeaderWidth + starts[columns]
  const height = stuck + (rowCount - model.frozen) * ROW_HEIGHT
  const range = anchor && cursor ? rangeOf(anchor, cursor) : null

  useLayoutEffect(() => {
    const element = scroller.current
    if (!element) return
    const measure = () => setView((now) => ({ ...now, width: element.clientWidth, height: element.clientHeight }))
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    const stop = () => {
      dragging.current = false
    }
    window.addEventListener('mouseup', stop)
    return () => window.removeEventListener('mouseup', stop)
  }, [])

  // A cited passage's rows are brought to the top as they are marked.
  const markedFirst = marked ? model.place[marked.first] ?? -1 : -1
  useLayoutEffect(() => {
    const element = scroller.current
    if (element && markedFirst >= model.frozen) element.scrollTop = Math.max(0, (markedFirst - model.frozen - 1) * ROW_HEIGHT)
  }, [markedFirst, model.frozen])

  useLayoutEffect(() => {
    const element = scroller.current
    if (!element || !follow) return
    if (follow.row >= model.frozen) {
      const top = stuck + (follow.row - model.frozen) * ROW_HEIGHT
      if (top < element.scrollTop + stuck) element.scrollTop = top - stuck
      else if (top + ROW_HEIGHT > element.scrollTop + element.clientHeight) element.scrollTop = top + ROW_HEIGHT - element.clientHeight
    }
    const left = rowHeaderWidth + starts[follow.column]
    const right = rowHeaderWidth + starts[follow.column + 1]
    if (left < element.scrollLeft + rowHeaderWidth) element.scrollLeft = left - rowHeaderWidth
    else if (right > element.scrollLeft + element.clientWidth) element.scrollLeft = right - element.clientWidth
    setFollow(null)
  }, [follow, model, starts, stuck, rowHeaderWidth])

  // What is in sight: the frozen rows always, the others by the scroll, and every merged range that reaches into it.
  const firstRow = Math.max(model.frozen, model.frozen + Math.floor(view.top / ROW_HEIGHT) - EXTRA_ROWS)
  const lastShownRow = Math.min(rowCount - 1, model.frozen + Math.ceil(view.height / ROW_HEIGHT) + Math.floor(view.top / ROW_HEIGHT) + EXTRA_ROWS)
  const [firstColumn, lastColumn] = spanOf(starts, view.left, view.left + view.width - rowHeaderWidth, EXTRA_COLUMNS)
  const sheetTop = model.shown[firstRow] ?? 0
  const sheetBottom = model.shown[lastShownRow] ?? lastRow
  const merges = useMemo(() => mergesIn(model), [model])
  const reaching = merges.filter(
    (merge) =>
      merge.right >= firstColumn &&
      merge.left <= lastColumn &&
      ((merge.bottom >= sheetTop && merge.top <= sheetBottom) || merge.top < (model.shown[model.frozen] ?? 0)),
  )
  const covered = new Set<string>()
  for (const merge of reaching) {
    for (let row = merge.row; row < merge.row + merge.rows; row++) {
      for (let column = merge.left; column <= merge.right; column++) {
        if (row !== merge.row || column !== merge.left) covered.add(`${row}:${column}`)
      }
    }
  }
  const origins = new Map(reaching.map((merge) => [`${merge.row}:${merge.left}`, merge]))
  const drawn = new Set<number>()
  for (let row = 0; row < model.frozen; row++) drawn.add(row)
  for (let row = firstRow; row <= lastShownRow; row++) drawn.add(row)
  for (const merge of reaching) drawn.add(merge.row)
  const cursorDrawn = cursor != null && drawn.has(cursor.row) && cursor.column >= firstColumn && cursor.column <= lastColumn

  const cellAt = (target: EventTarget): Cell | null => {
    const element = (target as HTMLElement).closest<HTMLElement>('[data-cell]')
    if (!element) return null
    const [row, column] = element.dataset.cell!.split(':').map(Number)
    return { row, column }
  }
  const choose = (from: Cell, to: Cell, follows = false) => {
    setAnchor(from)
    setCursor(to)
    if (follows) setFollow(to)
  }
  const last = { row: rowCount - 1, column: model.columns - 1 }

  const onMouseDown = (event: MouseEvent) => {
    if (event.button !== 0) return
    const element = event.target as HTMLElement
    // The cells are chosen, never their text: the copy is the cells'.
    event.preventDefault()
    scroller.current?.focus({ preventScroll: true })
    const header = element.closest<HTMLElement>('[data-head]')
    if (header) {
      const [kind, at] = header.dataset.head!.split(':')
      if (kind === 'all') choose({ row: 0, column: 0 }, last)
      else if (kind === 'column') choose({ row: 0, column: Number(at) }, { row: last.row, column: Number(at) })
      else choose({ row: Number(at), column: 0 }, { row: Number(at), column: last.column })
      return
    }
    const cell = cellAt(element)
    if (!cell) return
    if (event.shiftKey && anchor) setCursor(cell)
    else choose(cell, cell)
    dragging.current = true
  }
  const onMouseMove = (event: MouseEvent) => {
    if (!dragging.current || event.buttons !== 1) return
    const cell = cellAt(event.target)
    if (cell && (cell.row !== cursor?.row || cell.column !== cursor?.column)) setCursor(cell)
  }
  const onKeyDown = (event: KeyboardEvent) => {
    const command = event.ctrlKey || event.metaKey
    if (command && event.key.toLowerCase() === 'a') {
      event.preventDefault()
      choose({ row: 0, column: 0 }, last)
      return
    }
    if (event.key === 'Escape' && range) {
      event.stopPropagation()
      setAnchor(null)
      setCursor(null)
      return
    }
    const page = Math.max(1, Math.floor((view.height - stuck) / ROW_HEIGHT) - 1)
    const at = cursor ?? { row: 0, column: 0 }
    const moves: Record<string, Cell> = {
      ArrowUp: { row: command ? 0 : at.row - 1, column: at.column },
      ArrowDown: { row: command ? last.row : at.row + 1, column: at.column },
      ArrowLeft: { row: at.row, column: command ? 0 : at.column - 1 },
      ArrowRight: { row: at.row, column: command ? last.column : at.column + 1 },
      PageUp: { row: at.row - page, column: at.column },
      PageDown: { row: at.row + page, column: at.column },
      Home: command ? { row: 0, column: 0 } : { row: at.row, column: 0 },
      End: command ? last : { row: at.row, column: last.column },
    }
    const moved = moves[event.key]
    if (!moved) return
    event.preventDefault()
    const to = { row: clamp(moved.row, 0, last.row), column: clamp(moved.column, 0, last.column) }
    if (event.shiftKey && anchor) {
      setCursor(to)
      setFollow(to)
    } else choose(to, to, true)
  }
  const onCopy = (event: ClipboardEvent) => {
    if (!range) return
    event.preventDefault()
    event.clipboardData.setData('text/plain', copiedText(model, range))
    event.clipboardData.setData('text/html', copiedHtml(model, range))
  }

  const row = (shown: number, stuckRow: boolean): ReactNode => {
    const sheetRow = model.shown[shown]
    const cells = model.cells.get(sheetRow)
    const isMarked = marked != null && sheetRow >= marked.first && sheetRow <= marked.last
    const rowChosen = range != null && shown >= range.top && shown <= range.bottom
    const order: number[] = []
    for (const merge of reaching) if (merge.row === shown && merge.left < firstColumn) order.push(merge.left)
    for (let column = firstColumn; column <= lastColumn; column++) order.push(column)
    const drawnCells: ReactNode[] = []
    let spilledTo = -1
    for (const column of order) {
      const key = `${shown}:${column}`
      if (covered.has(key) || column <= spilledTo) continue
      const text = cells?.[0][column] ?? ''
      const style = styleOf(cells?.[1][column])
      const merge = origins.get(key)
      let end = merge ? merge.right : column
      // Text runs on over the empty cells to its right, as a spreadsheet lets it.
      if (!merge && text && style.align === 'left') {
        while (end + 1 < columns && end + 1 <= lastColumn + SPILL && !(cells?.[0][end + 1] ?? '') && !covered.has(`${shown}:${end + 1}`) && !origins.has(`${shown}:${end + 1}`)) end++
        if (end > column) spilledTo = end
      }
      const chosen = within(range, shown, column)
      const isCursor = cursor?.row === shown && cursor.column === column
      drawnCells.push(
        <div
          key={column}
          role="gridcell"
          aria-colindex={column + 2}
          aria-selected={chosen}
          id={isCursor ? `${id}-cursor` : undefined}
          data-cell={key}
          title={text.length > 12 ? text : undefined}
          className={`absolute top-0 truncate border-r border-b border-line px-1.5 leading-[23px] ${style.align === 'right' ? 'text-right' : style.align === 'center' ? 'text-center' : ''} ${style.bold ? 'font-semibold' : ''} ${style.italic ? 'italic' : ''} ${chosen ? 'bg-accent/15' : isMarked ? 'bg-mark/60' : merge || end > column ? 'bg-surface' : ''} ${merge || end > column ? 'z-[1]' : ''} ${isCursor ? 'outline-2 -outline-offset-2 outline-accent' : ''}`}
          style={{
            left: rowHeaderWidth + starts[column],
            width: starts[end + 1] - starts[column],
            height: (merge ? merge.rows : 1) * ROW_HEIGHT,
          }}
        >
          {text}
        </div>,
      )
    }
    return (
      <div
        key={shown}
        role="row"
        aria-rowindex={shown + 2}
        className={stuckRow ? 'relative' : 'absolute left-0'}
        style={{ top: stuckRow ? undefined : (shown - model.frozen) * ROW_HEIGHT, height: ROW_HEIGHT, width }}
      >
        <div
          role="rowheader"
          aria-colindex={1}
          data-head={`row:${shown}`}
          className={`sticky left-0 z-[2] border-r border-b border-line pr-2 text-right leading-[23px] tabular-nums select-none ${rowChosen ? 'bg-accent/20 text-ink' : 'bg-sunken text-muted'} ${isMarked ? 'font-semibold text-ink' : ''}`}
          style={{ width: rowHeaderWidth, height: ROW_HEIGHT }}
        >
          {sheetRow + 1}
        </div>
        {drawnCells}
      </div>
    )
  }

  const letters: ReactNode[] = []
  for (let column = firstColumn; column <= lastColumn; column++) {
    const chosen = range != null && column >= range.left && column <= range.right
    letters.push(
      <div
        key={column}
        role="columnheader"
        aria-colindex={column + 2}
        data-head={`column:${column}`}
        className={`absolute top-0 border-r border-b border-line text-center leading-[23px] select-none ${chosen ? 'bg-accent/20 text-ink' : 'bg-sunken text-muted'}`}
        style={{ left: rowHeaderWidth + starts[column], width: starts[column + 1] - starts[column], height: HEADER_HEIGHT }}
      >
        {columnName(column)}
      </div>,
    )
  }

  return (
    <>
      <div
        ref={scroller}
        role="grid"
        aria-label={label}
        aria-rowcount={rowCount + 1}
        aria-colcount={model.columns + 1}
        aria-multiselectable
        aria-readonly
        aria-activedescendant={cursorDrawn ? `${id}-cursor` : undefined}
        tabIndex={0}
        onScroll={(event) => {
          const element = event.currentTarget
          setView((now) => ({ ...now, top: element.scrollTop, left: element.scrollLeft }))
        }}
        onMouseDown={onMouseDown}
        onMouseMove={onMouseMove}
        onKeyDown={onKeyDown}
        onCopy={onCopy}
        className="relative min-h-0 flex-1 overflow-auto bg-surface text-[13px] text-ink focus-visible:-outline-offset-2! print:hidden"
      >
        <div className="relative" style={{ width, height }}>
          <div role="rowgroup" className={`sticky top-0 z-20 bg-surface ${model.frozen ? 'shadow-[0_2px_0_0_var(--color-line)]' : ''}`} style={{ width }}>
            <div role="row" aria-rowindex={1} className="relative" style={{ height: HEADER_HEIGHT, width }}>
              <div
                role="columnheader"
                aria-colindex={1}
                aria-label="Row"
                data-head="all"
                title="Choose every cell"
                className="sticky left-0 z-[3] border-r border-b border-line bg-sunken"
                style={{ width: rowHeaderWidth, height: HEADER_HEIGHT }}
              />
              {letters}
            </div>
            {Array.from({ length: model.frozen }, (_, shown) => row(shown, true))}
          </div>
          <div className="relative" style={{ height: (rowCount - model.frozen) * ROW_HEIGHT }}>
            {[...drawn].filter((shown) => shown >= model.frozen).map((shown) => row(shown, false))}
          </div>
        </div>
      </div>
      {printing && <PrintedSheet model={model} title={title} />}
    </>
  )
}

/** A merged range among the shown rows: where it starts, how many shown rows it covers, its columns. */
interface ShownMerge {
  row: number
  rows: number
  top: number
  bottom: number
  left: number
  right: number
}

function mergesIn(model: SheetModel): ShownMerge[] {
  const merges: ShownMerge[] = []
  for (const [top, left, bottom, right] of model.merges) {
    if (top >= model.place.length || left >= model.columns) continue
    let first = -1
    let last = -1
    for (let row = top; row <= Math.min(bottom, model.place.length - 1); row++) {
      if (model.place[row] < 0) continue
      if (first < 0) first = model.place[row]
      last = model.place[row]
    }
    if (first < 0) continue
    merges.push({ row: first, rows: last - first + 1, top, bottom, left, right: Math.min(right, model.columns - 1) })
  }
  return merges
}

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value))

/** Whether the page is being printed: from `beforeprint`, drawn before the browser lays the page out, to `afterprint`. */
function usePrinting(): boolean {
  const [printing, setPrinting] = useState(false)
  useEffect(() => {
    const start = () => flushSync(() => setPrinting(true))
    const end = () => setPrinting(false)
    window.addEventListener('beforeprint', start)
    window.addEventListener('afterprint', end)
    return () => {
      window.removeEventListener('beforeprint', start)
      window.removeEventListener('afterprint', end)
    }
  }, [])
  return printing
}

/** The sheet as a plain table, every row, for the printer, which a grid that draws what is in sight would cut short. */
function PrintedSheet({ model, title }: { model: SheetModel; title: string | null }) {
  return (
    <div className="hidden print:block">
      {title && <p className="mb-3 text-base font-semibold tracking-tight">{title}</p>}
      <table className="w-full border-collapse text-[11px]">
        <tbody>
          {model.shown.map((sheetRow, shown) => (
            <tr key={sheetRow} className="break-inside-avoid">
              {Array.from({ length: model.columns }, (_, column) => {
                const style = styleOf(model.cells.get(sheetRow)?.[1][column])
                return (
                  <td key={column} className={`border border-line px-1 py-0.5 ${style.align === 'right' ? 'text-right' : style.align === 'center' ? 'text-center' : ''} ${style.bold ? 'font-semibold' : ''}`}>
                    {textAt(model, shown, column)}
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
