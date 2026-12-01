import { useQueryClient } from '@tanstack/react-query'
import {
  Camera,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  FileUp,
  Folder as FolderIcon,
  FolderInput,
  FolderLock,
  FolderPlus,
  FolderSync,
  FolderUp,
  Folders,
  GitCompareArrows,
  ListChecks,
  Mail,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  RefreshCw,
  ScrollText,
  Star,
  StarOff,
  Trash2,
  Upload,
  WifiOff,
  X,
} from 'lucide-react'
import { createElement, Fragment, useEffect, useId, useRef, useState } from 'react'
import type { DragEvent, FocusEvent, KeyboardEvent, MouseEvent, ReactNode, RefObject } from 'react'
import {
  ACCEPTED_EXTENSIONS,
  ACCEPTED_TYPES_LABEL,
  mayChange,
  SCOPE_DOCUMENTS,
} from '../api.ts'
import type { Document, Folder, ListingPlace, ScopeIn, UploadItem } from '../api.ts'
import { useMe } from '../auth.ts'
import { startChat } from '../chat.ts'
import { ErrorBoundary } from '../components/ErrorBoundary.tsx'
import { StatusIcon } from '../components/IndexingStatus.tsx'
import type { MenuItem } from '../components/Menu.tsx'
import { SearchBox } from '../components/SearchBox.tsx'
import { Confirm } from '../components/Confirm.tsx'
import { Button, EmptyState, IconButton, Notice, SectionBar, SelectField, Spinner } from '../components/ui.tsx'
import { RenameInput } from '../components/RenameInput.tsx'
import { useContextMenu } from '../components/useContextMenu.tsx'
import { uploadCutOff, uploadWaiting } from '../connection.ts'
import { libraryPlace } from '../failures.ts'
import { MY_FILES_TOGGLE, PROJECT_FILES_TOGGLE, cursorAfter, projectTree } from '../focus.ts'
import { useFolderTree, useFolders, useLocalStorage, useOnline, useStatus } from '../hooks.ts'
import type { FolderTree } from '../hooks.ts'
import { partlyIndexedWords, restHeld, scanPassed, unfinishedStages } from '../indexing.ts'
import {
  EMPTY_FILTER,
  SORT_NAMES,
  allNamed,
  emptyPlaceWords,
  narrows,
  noNameWords,
  placeName,
  placeOf,
} from '../library.ts'
import { MY_FILES, NO_MY_FILES, noMyFileNameWords, ownDeletionQuestion } from '../myFiles.ts'
import { SUMMARY_QUESTION, comparisonQuestion } from '../scopes.ts'
import { LIBRARY_SEARCH, librarySearchPlaceholder } from '../search.ts'
import { MAX_CHOSEN } from '../selection.ts'
import { askHeld } from '../status.ts'
import { VERSION_EXTENSIONS } from '../versions.ts'
import { describeChange } from './changes.ts'
import { chosenFolder, droppedEntries, readEntries } from './dropped.ts'
import { photoName } from './uploads.ts'
import { ConnectorsView } from './Connectors.tsx'
import { MailboxView } from './Mailbox.tsx'
import { CopyDialog } from './MyFiles.tsx'
import { fileKind, originalFileItem } from './files.ts'
import { BY_NAME, growing, hasMore, listed, nameOf, placeKey, showMore, useListings } from './listing.ts'
import type { Arrangement, Listing } from './listing.ts'
import { useLibraryMutations } from './mutations.ts'
import type { LibraryMutations } from './mutations.ts'
import { useDocumentMarks, useFavorites } from './organizing.ts'
import { PlaceBar, Seen } from './Places.tsx'
import { SearchResults } from './SearchResults.tsx'
import { useWorkspace } from './state.ts'
import { TrashView } from './Trash.tsx'
import { UploadPanel } from './UploadPanel.tsx'
import { UploadStopped, isAbort, uploadStopped } from './uploads.ts'

type Item = { kind: 'folder'; folder: Folder } | { kind: 'file'; document: Document }

const itemKey = (item: Item) => (item.kind === 'folder' ? `f:${item.folder.id}` : `d:${item.document.id}`)
const itemName = (item: Item) => (item.kind === 'folder' ? item.folder.name : item.document.filename)
const parentOf = (item: Item) => (item.kind === 'folder' ? item.folder.parent_id : item.document.folder_id)

/** An item in the order it is shown, with how far below the shown folder it sits. */
interface Entry {
  item: Item
  depth: number
}

/**
 * The line after a place's files that is not one: while its first page comes, when it has
 * more to show, or when it could not be listed.
 */
interface Gap {
  gap: 'loading' | 'more' | 'failed'
  place: ListingPlace
  depth: number
}

type Line = Entry | Gap

const isEntry = (line: Line): line is Entry => 'item' in line

// Internal drags carry the selected items under this type; drags from the desktop carry Files.
const ITEMS_TYPE = 'application/x-emudoc-items'
interface DragPayload {
  folderIds: number[]
  documentIds: number[]
  /** Whether they are the member's own, from My files: dropped among the project's files they are copied, and back. */
  mine: boolean
}
// What is being dragged, while it is: dataTransfer data cannot be read until the drop, only its types.
type DragRef = RefObject<DragPayload | null>

const hasItems = (event: DragEvent) => event.dataTransfer.types.includes(ITEMS_TYPE)
const hasFiles = (event: DragEvent) => event.dataTransfer.types.includes('Files')
// What a drop of files onto the sample project's folders says (backend/app/sample, SAMPLE_UPLOADS).
const SAMPLE_UPLOADS = 'This is the sample project, which holds Emudoc’s sample documents alone. Create a project of your own to upload yours.'
// What a browser without the entries API hands over for a dropped folder: an empty, typeless file.
const NO_FOLDER_DROPS = 'This browser cannot upload a folder dropped on the page: use “Upload a folder”.'

/** How a drop or a picker hands the library what to upload into a folder. */
type Uploads = (transfer: DataTransfer, targetId: number | null) => void

// The folders left open in the tree, per project, and in the tree of the member's own My files.
const treeKey = (projectId: number) => `emudoc.tree-open.${projectId}`
const ownTreeKey = (projectId: number) => `emudoc.my-folders-open.${projectId}`
const isIdList = (value: unknown): value is number[] =>
  Array.isArray(value) && value.every((id) => typeof id === 'number')
// The order the member chose last, in this browser.
const ARRANGEMENT_KEY = 'emudoc.library-order'
const isArrangement = (value: unknown): value is Arrangement =>
  typeof value === 'object' &&
  value !== null &&
  SORT_NAMES.includes((value as Arrangement).sort) &&
  ['asc', 'desc'].includes((value as Arrangement).order)
// Which of the member's My files and the project's files are open under the search, in this browser for every project.
interface OpenSections {
  mine: boolean
  project: boolean
}
const SECTIONS_KEY = 'emudoc.library-sections'
const BOTH_OPEN: OpenSections = { mine: true, project: true }
const isOpenSections = (value: unknown): value is OpenSections =>
  typeof value === 'object' &&
  value !== null &&
  typeof (value as OpenSections).mine === 'boolean' &&
  typeof (value as OpenSections).project === 'boolean'

/**
 * The file manager: the member's own My files and a folder of the project's, each the same listing, and the project's
 * search in their place, the files whose names hold its words first, the member's own apart above the project's, and
 * the passages it finds below them. A viewer reads and searches the project's files; uploading, folders, renaming,
 * moving, deleting and indexing them again are offered only to a role the server lets change them. The member's own are
 * theirs to change whatever their role, deleted for good once asked; a file crosses between the two by a copy alone.
 */
export function Library() {
  const workspace = useWorkspace()
  const { tree, project } = workspace
  const { folderId, search } = workspace.url.library
  const folders = useFolders(project.id)
  const ownFolders = useFolders(project.id, true)
  const ownTree = useFolderTree(ownFolders.data)
  const mutations = useLibraryMutations()
  const { upload } = mutations
  // Offline, TanStack Query holds the upload until the browser is back; one cut off on its way
  // keeps the files it did not send, to send again, and one stopped says what did not go in.
  const waiting = upload.isPaused ? uploadWaiting(upload.variables?.items.length ?? 0) : null
  const stopped = upload.error instanceof UploadStopped ? upload.error : null
  const cutOff = stopped && uploadCutOff(stopped.error, stopped.unsent.length)
  const stoppedByMember = stopped && isAbort(stopped.error) ? uploadStopped(stopped.unsent.length) : null
  const me = useMe()
  const changes = mayChange(me.role)
  // The sample project takes no uploads: it is the app's own (backend/app/sample).
  const uploads = changes && !project.sample
  const health = useStatus()
  // Email in and connected folders need a service of the deployment's, without which they are not offered.
  const mail = health.data?.email_in === true
  const connectors = health.data?.connectors === true
  const fileInput = useRef<HTMLInputElement>(null)
  const folderInput = useRef<HTMLInputElement>(null)
  const photoInput = useRef<HTMLInputElement>(null)
  const versionInput = useRef<HTMLInputElement>(null)
  // The document whose new version the file picker is choosing.
  const versionOf = useRef<Document | null>(null)
  // My files' own pickers, and the folder of theirs what they choose goes into, null for the top.
  const ownFileInput = useRef<HTMLInputElement>(null)
  const ownFolderInput = useRef<HTMLInputElement>(null)
  const ownTarget = useRef<number | null>(null)
  const dragging = useRef<DragPayload | null>(null)
  const [creating, setCreating] = useState(false)
  // The folder of the member's own a new folder is being named in, null for the top of My files; undefined for none.
  const [creatingOwn, setCreatingOwn] = useState<number | null | undefined>(undefined)
  const [overPane, setOverPane] = useState(false)
  const [overOwn, setOverOwn] = useState(false)

  // A folder that no longer exists falls back to the root.
  const folderMissing = folders.isSuccess && folderId != null && !tree.byId.has(folderId)
  useEffect(() => {
    if (folderMissing) workspace.goToFolder(null, { replace: true })
  }, [folderMissing, workspace])

  const current = folderId == null ? null : tree.byId.get(folderId)
  const currentName = current?.name ?? project.name
  const folderName = (id: number | null | undefined) => tree.byId.get(id ?? -1)?.name ?? project.name
  const ownFolderName = (id: number | null | undefined) => ownTree.byId.get(id ?? -1)?.name ?? MY_FILES
  const { followed } = mutations

  // The member's favourites or recent ones, each across the project's folders, or the files whose
  // names hold the search's words, every folder's or those of one of those; else the folder's tree.
  const place: ListingPlace = placeOf(workspace.url.library) ?? { folder: folderId }
  const flat = !('folder' in place)
  const [arrangement, setArrangement] = useLocalStorage<Arrangement>(ARRANGEMENT_KEY, BY_NAME, isArrangement)
  const [sections, setSections] = useLocalStorage<OpenSections>(SECTIONS_KEY, BOTH_OPEN, isOpenSections)
  const projectBody = useId()
  const ownBody = useId()
  // A folder, a place, a search or a page of the project's files opened from elsewhere (a document's path, the trash's
  // way back) is shown, never left behind a closed heading.
  const shownPlace = useRef(JSON.stringify(workspace.url.library))
  useEffect(() => {
    const place = JSON.stringify(workspace.url.library)
    if (shownPlace.current === place) return
    shownPlace.current = place
    setSections((current) => (current.project ? current : { ...current, project: true }))
  }, [workspace.url.library, setSections])

  // What adds to the folder shown, for whoever may change the project's files: the heading's "More actions" and a
  // right-click on the listing's empty space offer it (the owner's word of 2026-11-27 took "Select all", "Expand all" and
  // "Collapse all" off it: Ctrl+A on the tree still selects everything). A flat place holds no folder of its own to make
  // one in, and the sample project takes no uploads. A new folder is named in the listing, opened if it was closed. Made
  // as a menu opens, since its items reach the pickers.
  const barMenu = useContextMenu()
  const adds = changes && !flat
  function addingMenu(): MenuItem[] {
    if (!adds) return []
    const newFolder: MenuItem = {
      label: 'New folder',
      icon: FolderPlus,
      onSelect: () => {
        setSections((current) => (current.project ? current : { ...current, project: true }))
        setCreating(true)
      },
    }
    if (!uploads) return [newFolder]
    return [
      newFolder,
      { label: 'Upload files', icon: Upload, onSelect: () => fileInput.current?.click() },
      { label: 'Upload a folder', icon: FolderUp, onSelect: () => folderInput.current?.click() },
    ]
  }

  // Into the project's folder, or with `mine` into the member's own My files, which the sample project takes too.
  function uploadItems(items: UploadItem[], targetId: number | null, unread: string[] = [], mine = false) {
    const refusal = project.sample && !mine ? SAMPLE_UPLOADS : mutations.startUpload(items, targetId, unread, mine)
    if (refusal) mutations.setNotice(refusal)
  }

  // A drop's folders are read through before anything is sent, each file with the folders it is in.
  function uploadDropped(transfer: DataTransfer, targetId: number | null, mine = false) {
    const entries = droppedEntries(transfer)
    if (entries) {
      void readEntries(entries).then(({ items, unread }) => uploadItems(items, targetId, unread, mine))
      return
    }
    const files = [...transfer.files]
    const accepted = files.filter((file) => file.size > 0 || file.type !== '')
    if (accepted.length < files.length) mutations.setNotice(NO_FOLDER_DROPS)
    if (accepted.length) uploadItems(accepted.map((file) => ({ file, folder: '' })), targetId, [], mine)
  }
  const uploadOwn: Uploads = (transfer, targetId) => uploadDropped(transfer, targetId, true)

  // What adds to the member's own My files, whatever their role: their heading's "More actions", a right-click on its empty
  // space, and a folder of theirs' menu, into that folder. A new folder is named in the listing, opened if it was closed.
  const ownBarMenu = useContextMenu()
  function ownAddingMenu(parentId: number | null = null): MenuItem[] {
    return [
      {
        label: 'New folder',
        icon: FolderPlus,
        onSelect: () => {
          setSections((current) => (current.mine ? current : { ...current, mine: true }))
          setCreatingOwn(parentId)
        },
      },
      {
        label: 'Upload files',
        icon: Upload,
        onSelect: () => {
          ownTarget.current = parentId
          ownFileInput.current?.click()
        },
      },
      {
        label: 'Upload a folder',
        icon: FolderUp,
        onSelect: () => {
          ownTarget.current = parentId
          ownFolderInput.current?.click()
        },
      },
    ]
  }

  /** A copy across: the project's documents into the member's My files, or theirs into the project's, an editor's. */
  function copyAcross(payload: DragPayload, folderId: number | null) {
    const across = { ids: payload.documentIds, folderId }
    if (payload.mine) mutations.copyOut.mutate(across)
    else mutations.copyIn.mutate(across)
  }

  // The partly indexed documents are indexed in full in one go, once the services their rest
  // needs are back: the model for those without summaries and facts, the embeddings for all.
  const partly = project.partly_indexed_count
  const partlyHeld = restHeld(project.unenriched_count ? ['enrich', 'embed'] : ['embed'], health.data)

  if (workspace.url.library.trash) return <TrashView />
  if (workspace.url.library.mail && mail) return <MailboxView />
  if (workspace.url.library.connectors && connectors) return <ConnectorsView />
  // The files of the whole project a search finds are no place of their own: "All files", pressed, says where they are.
  const placeLabel = flat && !allNamed(place) ? placeName(place) : null
  const searchResults = search && (
    // Passages that break leave the files above them, and the box.
    <ErrorBoundary part="library" resetKey={JSON.stringify(search)}>
      <SearchResults search={search} />
    </ErrorBoundary>
  )
  // What both sides' listings share: the mutations, the drag, both trees, and the role's say over the project's files.
  const shared = {
    arrangement,
    mutations,
    dragging,
    onDragChange: (payload: DragPayload | null) => {
      dragging.current = payload
    },
    ownTree,
    editor: changes,
    onCopyAcross: copyAcross,
    onPickVersion: (document: Document) => {
      versionOf.current = document
      versionInput.current?.click()
    },
  }
  // The member's own, whatever their role: a viewer keeps, changes and deletes their own as anyone does.
  const own = {
    ...shared,
    mine: true,
    tree: ownTree,
    changes: true,
    versions: true,
    creating: creatingOwn !== undefined,
    creatingParent: creatingOwn ?? null,
    onCreatingChange: (on: boolean) => {
      if (!on) setCreatingOwn(undefined)
    },
    onUploadDropped: uploadOwn,
    backgroundMenu: () => ownAddingMenu(),
    folderMenu: ownAddingMenu,
    onPickFiles: () => {
      ownTarget.current = null
      ownFileInput.current?.click()
    },
    onPickFolder: () => {
      ownTarget.current = null
      ownFolderInput.current?.click()
    },
  }
  // A search with words across the project finds the member's own files by name too, apart above the project's: the
  // favourites and the recent documents, which list the member's own among the project's, keep their own.
  const myFilesFound = search?.q && allNamed(place) && (
    // My files that break leave the project's files and the passages.
    <ErrorBoundary part="library">
      {/* A search's space offers nothing to add, as the project's listing's in a search does not. */}
      <Listing key={`mine:${search.q}`} {...own} place={{ name: search.q, mine: true }} heading={MY_FILES} embedded backgroundMenu={() => []} />
    </ErrorBoundary>
  )
  return (
    <div
      className="relative flex h-full min-h-0 flex-col bg-page"
      onDragOver={(event) => {
        if (!uploads || !hasFiles(event)) return
        event.preventDefault()
        event.dataTransfer.dropEffect = 'copy'
        setOverPane(true)
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOverPane(false)
      }}
      onDrop={(event) => {
        setOverPane(false)
        if (!uploads || !hasFiles(event)) return
        event.preventDefault()
        uploadDropped(event.dataTransfer, folderId)
      }}
    >
      <div className="@container shrink-0 border-b border-line bg-surface">
        {/* What it shows and how, then the project's search; where in the project's files it is, the bar over them says, and
            uploading is the project files' menu's (their heading's "More actions", or a right-click on the listing), the
            empty library's buttons' or a drop's. */}
        <div className="flex flex-col gap-2 px-3 py-2.5">
        <PlaceBar
          place={place}
          arrangement={arrangement}
          onArrange={setArrangement}
          onPlace={(chosen) => ('folder' in chosen ? workspace.goToFolder(null) : workspace.showPlace(chosen))}
          onTrash={workspace.showTrash}
        />
        {/* A search begun is a step of the history, its words changed as they rest are not. */}
        <div role="search">
          <SearchBox
            id={LIBRARY_SEARCH}
            label="Search the project"
            placeholder={librarySearchPlaceholder(search != null && narrows(search.filter))}
            query={search?.q ?? ''}
            onSearch={(q) => workspace.showSearch({ q, filter: search?.filter ?? EMPTY_FILTER }, { replace: search != null })}
            className="w-full"
          />
        </div>
        </div>
      </div>

      <div className="shrink-0 space-y-2 empty:hidden px-3 pt-2">
        {mutations.notice && (
          <Notice tone="bad">
            <div className="flex items-start justify-between gap-3">
              <span>{mutations.notice}</span>
              <IconButton label="Dismiss" onClick={() => mutations.setNotice(null)} className="p-0.5!">
                <X className="size-3.5" />
              </IconButton>
            </div>
          </Notice>
        )}
        {waiting && <Notice tone="info">{waiting}</Notice>}
        <UploadPanel
          progress={mutations.uploadProgress}
          into={upload.variables?.mine ? ownFolderName(upload.variables.folderId) : folderName(upload.variables?.folderId)}
          onStop={mutations.stopUpload}
          followed={followed && { uploads: followed.uploads, into: folderName(followed.folderId) }}
          onDismiss={mutations.clearFollowed}
        />
        {stoppedByMember && (
          <Notice tone="info">
            <div className="flex items-start justify-between gap-3">
              <span>{stoppedByMember}</span>
              <IconButton label="Dismiss" onClick={() => upload.reset()} className="p-0.5!">
                <X className="size-3.5" />
              </IconButton>
            </div>
          </Notice>
        )}
        {cutOff && (
          <Notice tone="bad">
            <div className="flex items-start justify-between gap-3">
              <span>{cutOff}</span>
              <span className="flex shrink-0 items-center gap-1">
                <Button
                  variant="ghost"
                  className="h-6 px-2"
                  onClick={() => upload.variables && upload.mutate({ ...upload.variables, items: stopped.unsent, resent: true })}
                >
                  Upload again
                </Button>
                <IconButton label="Dismiss" onClick={() => upload.reset()} className="p-0.5!">
                  <X className="size-3.5" />
                </IconButton>
              </span>
            </div>
          </Notice>
        )}
        {mutations.last && (
          <Notice tone="info">
            <div className="flex items-center justify-between gap-3">
              <span>{describeChange(mutations.last)}</span>
              <span className="flex shrink-0 items-center gap-1">
                <Button
                  variant="ghost"
                  className="h-6 px-2"
                  disabled={mutations.undo.isPending}
                  onClick={() => mutations.last && mutations.undo.mutate(mutations.last)}
                >
                  Undo
                </Button>
                <IconButton label="Dismiss" onClick={mutations.clearLast} className="p-0.5!">
                  <X className="size-3.5" />
                </IconButton>
              </span>
            </div>
          </Notice>
        )}
        {mutations.rejected.length > 0 && (
          <Notice>
            <div className="flex items-start justify-between gap-3">
              <ul>
                {mutations.rejected.map((file) => (
                  <li key={file.filename}>
                    <span className="font-medium">{file.filename}</span>: {file.reason}
                  </li>
                ))}
              </ul>
              <IconButton label="Dismiss" onClick={mutations.clearRejected} className="p-0.5!">
                <X className="size-3.5" />
              </IconButton>
            </div>
          </Notice>
        )}
        {changes && partly > 0 && (
          <Notice tone="info">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <p>{partlyIndexedWords(partly, project.unenriched_count)}</p>
                {partlyHeld && <p className="mt-0.5 text-xs text-muted">{partlyHeld}</p>}
              </div>
              <Button
                icon={<ListChecks className="size-4" />}
                // The notice goes once they are queued: the keyboard goes on from the tree.
                onClick={() =>
                  mutations.indexProjectRest.mutate(undefined, {
                    onSuccess: () => projectTree()?.focus(),
                  })
                }
                disabled={mutations.indexProjectRest.isPending || partlyHeld != null}
              >
                Index the rest
              </Button>
            </div>
          </Notice>
        )}
      </div>

      {/* Under the search, the member's own files, then the project's files, each opened and closed by its heading; a search
          shows what it finds alone, of each apart. Open, the project's files take the rest of the pane and My files at most
          a third of it, scrolling past it; closed, My files take what they need. A drop on My files, its heading or its
          empty space, goes into its top: files from the computer uploaded, the project's documents copied, their own
          moved. My files that break leave the project's files. */}
      {!search && (
        <ErrorBoundary part="library">
          <section
            aria-labelledby={MY_FILES_TOGGLE}
            className={`flex min-h-0 flex-col ${sections.project ? 'max-h-[35%]' : ''} ${overOwn ? 'bg-accent-soft/40' : ''}`}
            onDragOver={(event) => {
              const items = hasItems(event) && canDropItems(ownTree, null, dragging.current, true, true)
              if (!items && !hasFiles(event)) return
              event.preventDefault()
              event.stopPropagation()
              // Their own moved to the top, the project's copied there.
              event.dataTransfer.dropEffect = items && dragging.current?.mine ? 'move' : 'copy'
              setOverPane(false)
              setOverOwn(true)
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setOverOwn(false)
            }}
            onDrop={(event) => {
              setOverOwn(false)
              if (hasItems(event)) {
                const payload = JSON.parse(event.dataTransfer.getData(ITEMS_TYPE)) as DragPayload
                if (!canDropItems(ownTree, null, payload, true, true)) return
                event.preventDefault()
                event.stopPropagation()
                if (payload.mine) mutations.moveItems.mutate({ ...payload, targetId: null })
                else copyAcross(payload, null)
              } else if (hasFiles(event)) {
                event.preventDefault()
                event.stopPropagation()
                uploadOwn(event.dataTransfer, null)
              }
            }}
          >
            <SectionBar
              id={MY_FILES_TOGGLE}
              controls={ownBody}
              open={sections.mine}
              onToggle={() => setSections((current) => ({ ...current, mine: !current.mine }))}
              icon={<FolderLock />}
              title={MY_FILES}
              onMenu={(element) => ownBarMenu.openAt(element, ownAddingMenu())}
              menuOpen={ownBarMenu.isOpen}
            />
            {ownBarMenu.element}
            {/* Closed, the listing stays, hidden, as the project's does. */}
            <div id={ownBody} hidden={!sections.mine} className="flex min-h-0 flex-1 flex-col">
              <Listing {...own} place={{ folder: null, mine: true }} />
            </div>
          </section>
        </ErrorBoundary>
      )}
      {!search && (
        <SectionBar
          id={PROJECT_FILES_TOGGLE}
          controls={projectBody}
          open={sections.project}
          onToggle={() => setSections((current) => ({ ...current, project: !current.project }))}
          icon={<Folders />}
          title="Project files"
          onMenu={adds ? (element) => barMenu.openAt(element, addingMenu()) : undefined}
          menuOpen={barMenu.isOpen}
          trail={
            <Breadcrumb
              folderId={allNamed(place) ? null : folderId}
              placeLabel={placeLabel}
              mutations={mutations}
              dragging={dragging}
              onUpload={uploads ? (transfer, targetId) => uploadDropped(transfer, targetId) : null}
              onCopyAcross={copyAcross}
            />
          }
        >
          {mail && (
            <Button
              variant="ghost"
              icon={<Mail className="size-4" />}
              onClick={workspace.showMailbox}
              title="Email in: the project’s address, whose mail becomes its documents"
              aria-label="Email in"
              className="h-7 px-1.5"
            />
          )}
          {connectors && (
            <Button
              variant="ghost"
              icon={<FolderSync className="size-4" />}
              onClick={workspace.showConnectors}
              title="Connected folders: folders of Google Drive, Dropbox or OneDrive the project keeps in step with"
              aria-label="Connected folders"
              className="h-7 px-1.5"
            />
          )}
          {/* A phone or a tablet keeps a button for uploading, and its camera, beside "More actions". */}
          {uploads && (
            <Button
              variant="ghost"
              icon={upload.isPaused ? <WifiOff className="size-4" /> : upload.isPending ? <Spinner /> : <Upload className="size-4" />}
              onClick={() => fileInput.current?.click()}
              disabled={upload.isPending}
              title={waiting ?? ACCEPTED_TYPES_LABEL}
              aria-label={upload.isPaused ? 'Waiting for the connection' : upload.isPending ? 'Uploading…' : 'Upload'}
              className="h-7 px-1.5 pointer-fine:hidden"
            />
          )}
          {uploads && (
            <Button
              variant="ghost"
              icon={<Camera className="size-4" />}
              onClick={() => photoInput.current?.click()}
              disabled={upload.isPending}
              title="Take a photo of a page"
              aria-label="Take a photo"
              className="h-7 px-1.5 pointer-fine:hidden"
            />
          )}
        </SectionBar>
      )}
      {barMenu.element}
      {/* Closed, the listing stays, hidden: its selection and its folders' pages are there as it opens again. */}
      <div
        id={projectBody}
        hidden={!search && !sections.project}
        className="flex min-h-0 flex-1 flex-col"
      >
        {/* A folder or a search that breaks leaves the path and the search's box, from which another opens. */}
        <ErrorBoundary part="library" resetKey={libraryPlace(workspace.url.library)}>
          {search && !search.q ? (
            // A search without words, narrowed already: what narrows it, waiting for the words.
            <div className="min-h-0 flex-1 overflow-y-auto p-2">{searchResults}</div>
          ) : (
            <Listing
              key={`${placeKey(place)}:${nameOf(place) ?? ''}`}
              {...shared}
              place={place}
              tree={tree}
              before={myFilesFound || undefined}
              heading={search ? (allNamed(place) ? 'Project files' : placeName(place)) : undefined}
              after={searchResults || undefined}
              creating={creating}
              onCreatingChange={setCreating}
              changes={changes}
              onUploadDropped={(transfer, targetId) => uploadDropped(transfer, targetId)}
              backgroundMenu={addingMenu}
              onPickFiles={() => fileInput.current?.click()}
              onPickFolder={() => folderInput.current?.click()}
              // The project's documents take no new version in the sample project, the member's own do.
              versions={uploads}
            />
          )}
        </ErrorBoundary>
      </div>

      {uploads && (
        <>
          <input
            ref={fileInput}
            type="file"
            name="files"
            multiple
            hidden
            accept={ACCEPTED_EXTENSIONS.join(',')}
            onChange={(event) => {
              const files = [...(event.target.files ?? [])]
              if (files.length) uploadItems(files.map((file) => ({ file, folder: '' })), folderId)
              event.target.value = ''
            }}
          />
          {/* A folder's files, each with its path from the folder chosen, which the browser asks the member to allow. */}
          <input
            ref={(input) => {
              folderInput.current = input
              if (input) input.webkitdirectory = true
            }}
            type="file"
            name="folder"
            hidden
            onChange={(event) => {
              const files = [...(event.target.files ?? [])]
              if (files.length) uploadItems(chosenFolder(files), folderId)
              event.target.value = ''
            }}
          />
          {/* The camera that faces away, which a phone opens at once; the photo is read by the model as a scan. */}
          <input
            ref={photoInput}
            type="file"
            name="photo"
            hidden
            accept="image/*"
            capture="environment"
            onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) uploadItems([{ file: new File([file], photoName(file, new Date()), { type: file.type }), folder: '' }], folderId)
              event.target.value = ''
            }}
          />
        </>
      )}
      {/* A document's new file, chosen from its menu (backend/app/versions.py): the project's for an editor, the member's
          own for anyone. */}
      <input
        ref={versionInput}
        type="file"
        name="version"
        hidden
        accept={VERSION_EXTENSIONS.join(',')}
        onChange={(event) => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file && versionOf.current) mutations.uploadVersion(versionOf.current, file)
        }}
      />
      {/* What goes into the member's own My files, whatever their role, into the folder its menu was opened on. */}
      <input
        ref={ownFileInput}
        type="file"
        name="my-files"
        multiple
        hidden
        accept={ACCEPTED_EXTENSIONS.join(',')}
        onChange={(event) => {
          const files = [...(event.target.files ?? [])]
          if (files.length) uploadItems(files.map((file) => ({ file, folder: '' })), ownTarget.current, [], true)
          event.target.value = ''
        }}
      />
      <input
        ref={(input) => {
          ownFolderInput.current = input
          if (input) input.webkitdirectory = true
        }}
        type="file"
        name="my-folder"
        hidden
        onChange={(event) => {
          const files = [...(event.target.files ?? [])]
          if (files.length) uploadItems(chosenFolder(files), ownTarget.current, [], true)
          event.target.value = ''
        }}
      />

      {workspace.draggingFiles && overPane && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center bg-page/80 p-4 backdrop-blur-xs">
          <div className="rounded-xl border-2 border-dashed border-accent/60 bg-surface px-8 py-6 text-center text-sm shadow-lg shadow-ink/5">
            <div className="mx-auto mb-3 flex size-10 items-center justify-center rounded-full bg-accent-soft text-accent">
              <Upload className="size-5" />
            </div>
            Drop to upload into <span className="font-semibold">{currentName}</span>
            <p className="mt-0.5 text-xs text-muted">or onto a folder</p>
          </div>
        </div>
      )}
    </div>
  )
}

interface BreadcrumbProps {
  folderId: number | null
  /** The name of a place that is not a folder, the path's one part; null for a folder's. */
  placeLabel: string | null
  mutations: LibraryMutations
  dragging: DragRef
  /** Null for a role that may not change the library: then the path takes no drops. */
  onUpload: Uploads | null
  /** A file of My files dropped on a part, copied into that folder. */
  onCopyAcross: (payload: DragPayload, folderId: number | null) => void
}

/**
 * The path to the current folder after the heading "Project files", nothing at the top. Each part opens that folder and
 * takes drops into it.
 */
function Breadcrumb({ folderId, placeLabel, mutations, dragging, onUpload, onCopyAcross }: BreadcrumbProps) {
  const workspace = useWorkspace()
  // After the heading "Project files", the folders down to the one shown, or the place shown, where nothing is dropped
  // (-1 is no folder's id); nothing at the top, whose way back is "All files" above (the owner's word of 2026-11-27).
  const crumbs: { id: number; name: string }[] =
    placeLabel === null ? workspace.tree.pathTo(folderId).map((folder) => ({ id: folder.id, name: folder.name })) : [{ id: -1, name: placeLabel }]
  const [over, setOver] = useState<number | 'none'>('none')
  if (!crumbs.length) return null

  return (
    <nav aria-label="Folder path" className="flex min-w-0 items-center gap-0.5 text-[13px]">
      {crumbs.map((crumb, index) => {
        const last = index === crumbs.length - 1
        return (
          <Fragment key={crumb.id}>
            <ChevronRight aria-hidden className="size-3.5 shrink-0 text-muted/60" />
            <button
              type="button"
              title={crumb.name}
              disabled={last}
              onClick={() => workspace.goToFolder(crumb.id)}
              onDragOver={(event) => {
                if (last || !onUpload) return
                if (hasItems(event) && !canDropItems(workspace.tree, crumb.id, dragging.current, false, true)) return
                if (!hasItems(event) && !hasFiles(event)) return
                event.preventDefault()
                event.stopPropagation()
                event.dataTransfer.dropEffect = hasItems(event) && !dragging.current?.mine ? 'move' : 'copy'
                setOver(crumb.id)
              }}
              onDragLeave={() => setOver('none')}
              onDrop={(event) => {
                setOver('none')
                if (last || !onUpload) return
                event.preventDefault()
                event.stopPropagation()
                if (hasItems(event)) {
                  const payload = JSON.parse(event.dataTransfer.getData(ITEMS_TYPE)) as DragPayload
                  if (payload.mine) onCopyAcross(payload, crumb.id)
                  else mutations.moveItems.mutate({ ...payload, targetId: crumb.id })
                } else if (hasFiles(event)) {
                  onUpload(event.dataTransfer, crumb.id)
                }
              }}
              // When the path does not fit, the folders above give way before the current one. The factor
              // is large enough that the current one does not lose even a fraction of a pixel, which
              // would already cost it an ellipsis.
              className={`h-6.5 max-w-48 truncate rounded-md px-1.5 transition ${
                last ? 'font-semibold text-ink' : 'min-w-7 shrink-100000 text-muted hover:bg-sunken hover:text-ink'
              } ${over !== 'none' && over === crumb.id ? 'bg-accent-soft text-accent ring-1 ring-accent' : ''}`}
            >
              {crumb.name}
            </button>
          </Fragment>
        )
      })}
    </nav>
  )
}

/**
 * Whether the items being dragged may land in this folder, of the member's own My files with `mine`: moved within one
 * side, or copied across, files alone, where `copies` says the side takes them (the project's, an editor's).
 */
function canDropItems(tree: FolderTree, targetId: number | null, payload: DragPayload | null, mine = false, copies = true): boolean {
  if (!payload) return false
  const { folderIds, documentIds } = payload
  if (payload.mine !== mine) return copies && folderIds.length === 0 && documentIds.length > 0
  // A folder cannot go inside itself or any folder below it.
  if (targetId != null && folderIds.some((id) => tree.subtree(id).has(targetId))) return false
  // Nothing to do when every item is already in the target.
  const alreadyThere =
    folderIds.every((id) => tree.byId.get(id)?.parent_id === targetId) &&
    documentIds.every((id) => documentsParent.get(id) === targetId)
  return !alreadyThere
}
// The folder each document is in, kept current by the Listing for the drop checks above.
const documentsParent = new Map<number, number | null>()

interface ListingProps {
  /** A folder, shown as a tree of it and the folders in it; or a place across the project's folders, shown flat. */
  place: ListingPlace
  /** Whether it lists the member's own My files, whose folders `tree` is then, rather than the project's files. */
  mine?: boolean
  /** The folders of the side it lists. */
  tree: FolderTree
  /** The member's own folders, for where a file of theirs a place of the project's lists is. */
  ownTree: FolderTree
  arrangement: Arrangement
  creating: boolean
  /** The folder a new folder is named in, the one shown by default. */
  creatingParent?: number | null
  onCreatingChange: (creating: boolean) => void
  mutations: LibraryMutations
  /** Whether the side may be changed: the project's by a role the server lets change it, the member's own by them always. */
  changes: boolean
  /** Whether the role may change the project's files, which a copy into them needs. */
  editor: boolean
  dragging: DragRef
  onDragChange: (payload: DragPayload | null) => void
  onUploadDropped: Uploads
  /** Files dropped from the other side, copied into a folder of this one. */
  onCopyAcross: (payload: DragPayload, folderId: number | null) => void
  /** What a right-click on the empty space offers: what adds to the folder shown, as the heading's "More actions" does. */
  backgroundMenu: () => MenuItem[]
  /** What adds into a folder of the member's own, from its menu. */
  folderMenu?: (folderId: number) => MenuItem[]
  onPickFiles: () => void
  onPickFolder: () => void
  /** Choose a file to give the document as its new version. */
  onPickVersion: (document: Document) => void
  /** Whether the project's documents take new versions here: not in the sample project; the member's own always do. */
  versions: boolean
  /** Drawn inside a search's scroller, its heading, rows and selection in its flow, rather than in a scroller of its own. */
  embedded?: boolean
  /**
   * A search's, in one scroller: the files of My files it found above, what the project's files whose names hold its
   * words are headed by, and its passages below them.
   */
  before?: ReactNode
  heading?: string
  after?: ReactNode
}

/**
 * The folders and files in one place, with selection, renaming, drag and drop and a menu: the project's, or the member's
 * own My files (`mine`), which the same listing serves, their folders opening in place and their files deleted for good
 * once asked. A file dragged to the other side is copied there.
 */
function Listing({
  place,
  mine = false,
  tree,
  ownTree,
  arrangement,
  creating,
  creatingParent,
  onCreatingChange,
  mutations,
  changes,
  editor,
  dragging,
  onDragChange,
  onUploadDropped,
  onCopyAcross,
  backgroundMenu,
  folderMenu,
  onPickFiles,
  onPickFolder,
  onPickVersion,
  versions,
  embedded = false,
  before,
  heading,
  after,
}: ListingProps) {
  const workspace = useWorkspace()
  const queryClient = useQueryClient()
  // Whether a partly indexed document's rest can run now (`restHeld`), and a question be asked.
  const health = useStatus()
  const online = useOnline()
  const asking = !online || askHeld(health.data) !== null
  const { project } = workspace
  const [openFolders, setOpenFolders] = useLocalStorage<number[]>(mine ? ownTreeKey(project.id) : treeKey(project.id), [], isIdList)
  const marks = useDocumentMarks(project.id, (error) => mutations.setNotice(error.message))
  const favorites = useFavorites(project.id)
  const flat = !('folder' in place)
  const folderId = 'folder' in place ? place.folder : null
  // A flat place has no folders to open.
  const openSet = flat ? new Set<number>() : new Set(openFolders)
  // A folder of this side, as a place to list.
  const side = (id: number | null): ListingPlace => (mine ? { folder: id, mine: true } : { folder: id })
  // Each folder the tree shows open is listed by itself, a page at a time; a flat place is one listing.
  const listedPlaces: ListingPlace[] = flat ? [place] : foldersShown(tree, folderId, openSet).map(side)
  const listingResults = useListings(project.id, listedPlaces, arrangement)
  const listings = new Map(listedPlaces.map((listedPlace, index) => [placeKey(listedPlace), listingResults[index]]))
  const lines = flat ? flatLines(place, listings.get(placeKey(place))) : treeLines(tree, listings, folderId, openSet, side)
  const entries = lines.filter(isEntry)
  const items = entries.map((entry) => entry.item)
  const keys = items.map(itemKey)
  useEffect(() => {
    for (const item of items) if (item.kind === 'file') documentsParent.set(item.document.id, item.document.folder_id)
  }, [items])

  const [selected, setSelected] = useState<Set<string>>(new Set())
  const [anchor, setAnchor] = useState<string | null>(null)
  const [cursor, setCursor] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [dropTarget, setDropTarget] = useState<string | null>(null)
  // What "Move to…" moves while its dialog asks where, what a deletion of the member's own asks about, and the file of
  // theirs "Copy to project files…" asks where to copy.
  const [moving, setMoving] = useState<Item[] | null>(null)
  const [deleting, setDeleting] = useState<Item[] | null>(null)
  const [copying, setCopying] = useState<Document | null>(null)
  // The item whose own menu was opened last, marked while a menu is open in place of being selected.
  const [menuFor, setMenuFor] = useState<string | null>(null)
  const menu = useContextMenu()
  const list = useRef<HTMLDivElement>(null)
  // A closed folder held under a drag opens after a moment, so the drag can go deeper.
  const expandTimer = useRef<{ id: number; timer: number } | null>(null)

  // Selection cannot outlive the items it points at.
  const present = new Set(keys)
  const liveSelected = new Set([...selected].filter((key) => present.has(key)))
  const selectedItems = items.filter((item) => liveSelected.has(itemKey(item)))

  useEffect(() => {
    if (cursor) list.current?.querySelector(`[data-key="${CSS.escape(cursor)}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [cursor])

  useEffect(
    () => () => {
      if (expandTimer.current) window.clearTimeout(expandTimer.current.timer)
    },
    [],
  )

  /**
   * Where a click or an arrow puts the cursor, and what it selects: Shift everything from the anchor, Ctrl (⌘) the item
   * in or out, and nothing held nothing, the selection staying as it was (the owner's word of 2026-11-05: an item is
   * selected by its box, or by a click or key with Ctrl or Shift, never by a plain click).
   */
  function select(key: string, event?: { ctrlKey: boolean; metaKey: boolean; shiftKey: boolean }) {
    setCursor(key)
    if (event?.shiftKey) {
      const from = anchor && present.has(anchor) ? anchor : key
      if (from === key) setAnchor(key)
      const [first, last] = [keys.indexOf(from), keys.indexOf(key)].sort((a, b) => a - b)
      setSelected(new Set(keys.slice(first, last + 1)))
      return
    }
    setAnchor(key)
    if (event?.ctrlKey || event?.metaKey) {
      setSelected((current) => {
        const next = new Set(current)
        if (next.has(key)) next.delete(key)
        else next.add(key)
        return next
      })
    }
  }

  // An item of the member's own: every one of My files, and a file of theirs a place of the project's lists among its own.
  const isOwn = (item: Item) => mine || (item.kind === 'file' && item.document.private)
  // The folders an item may go into, and their top's name.
  const treeOf = (own: boolean) => (own ? ownTree : tree)
  const topOf = (own: boolean) => (own ? MY_FILES : project.name)

  // A folder of the project's opens as the place shown; one of the member's own opens in place, in its tree.
  function open(item: Item) {
    if (item.kind === 'folder') {
      if (mine) setExpanded(item.folder.id, true)
      else workspace.goToFolder(item.folder.id)
    } else workspace.openDocument(item.document.id)
  }

  /** The folder a document of a flat place is in, by its path, to say where it is: a file of the member's own in My files. */
  function whereOf(document: Document): string {
    const path = treeOf(document.private).pathTo(document.folder_id).map((folder) => folder.name)
    if (document.private) return mine && path.length ? path.join(' / ') : [MY_FILES, ...path].join(' / ')
    return path.length ? path.join(' / ') : project.name
  }

  function setExpanded(id: number, expanded: boolean) {
    // Closing a folder over the cursor moves the cursor up to it.
    const at = cursor ? items[keys.indexOf(cursor)] : undefined
    const parent = at && parentOf(at)
    if (!expanded && parent != null && tree.subtree(id).has(parent)) setCursor(`f:${id}`)
    setOpenFolders((current) => (expanded ? [...new Set([...current, id])] : current.filter((open) => open !== id)))
  }

  /** A folder opens in place in the tree; a file opens in the middle pane. */
  function activate(item: Item) {
    if (item.kind === 'folder') setExpanded(item.folder.id, !openSet.has(item.folder.id))
    else open(item)
  }

  /**
   * Put the items in the project's trash, from which the library offers to take them back; the member's own are deleted
   * for good, so the page asks first.
   */
  function remove(chosen: Item[]) {
    const targets = outermost(chosen, tree)
    if (!targets.length) return
    if (targets.some(isOwn)) setDeleting(targets)
    else discard(targets)
  }

  /** The items gone: the member's own for good, the project's into its trash. */
  function discard(targets: Item[]) {
    const folderIds = (of: Item[]) => of.flatMap((item) => (item.kind === 'folder' ? [item.folder.id] : []))
    const documentIds = (of: Item[]) => of.flatMap((item) => (item.kind === 'file' ? [item.document.id] : []))
    const below = new Set(folderIds(targets).flatMap((id) => [...tree.subtree(id)]))
    const inFolders = items.flatMap((i) => (i.kind === 'file' && i.document.folder_id != null && below.has(i.document.folder_id) ? [i.document.id] : []))
    const own = targets.filter(isOwn)
    const theirs = targets.filter((item) => !isOwn(item))
    if (own.length) mutations.deleteOwn.mutate({ folderIds: folderIds(own), documentIds: documentIds(own), inFolders })
    if (theirs.length) {
      mutations.trashItems.mutate({ folderIds: folderIds(theirs), documentIds: documentIds(theirs), inFolders, names: theirs.map(itemName) })
    }
    unselect(targets)
    leaving(targets)
  }

  /** Take the items out of the selection, the rest of it staying as it was: a file's own menu acts beside it. */
  function unselect(chosen: Item[]) {
    const gone = new Set(chosen.map(itemKey))
    setSelected((current) => new Set([...current].filter((key) => !gone.has(key))))
  }

  /**
   * The cursor goes to the row after the last one leaving the listing with the items, else before
   * the first, and the keyboard stays in the listing, wherever the change was asked from.
   */
  function leaving(targets: Item[]) {
    const below = new Set(targets.flatMap((item) => (item.kind === 'folder' ? [...tree.subtree(item.folder.id)] : [])))
    const inside = (item: Item) => {
      const parent = parentOf(item)
      return parent != null && below.has(parent)
    }
    setCursor(cursorAfter(keys, new Set(items.filter((item) => targets.includes(item) || inside(item)).map(itemKey))))
    list.current?.focus()
  }

  /** Move the items into a folder chosen from a list, as a drag does, which the library offers to undo. */
  function move(chosen: Item[], targetId: number | null) {
    const targets = outermost(chosen, tree)
    mutations.moveItems.mutate({ ...payloadOf(targets, targets.every(isOwn)), targetId })
    unselect(chosen)
    leaving(targets)
  }

  function commitRename(item: Item, value: string) {
    setRenaming(null)
    const name = value.trim()
    if (!name || name === itemName(item)) return
    if (name.includes('/')) {
      mutations.setNotice("A name cannot contain '/'.")
      return
    }
    if (item.kind === 'folder') mutations.renameFolder.mutate({ id: item.folder.id, name })
    else mutations.renameDocument.mutate({ id: item.document.id, filename: name })
  }

  /** A new chat about what was chosen, its first question asked at once when there is one. */
  function askAbout(scope: ScopeIn, question?: string) {
    if (question === undefined) {
      workspace.openChat('new', { about: scope })
      return
    }
    startChat(queryClient, project.id, scope, question).then(
      (chatId) => workspace.openChat(chatId),
      (error: Error) => mutations.setNotice(`Could not start a chat: ${error.message}`),
    )
  }

  /** What chats can be had about the items: about a folder or its summary, a document, or files chosen together, two compared. */
  function askingMenu(targets: Item[]): MenuItem[] {
    const files = targets.flatMap((item) => (item.kind === 'file' ? [item.document] : []))
    if (targets.length === 1 && targets[0].kind === 'folder') {
      const folder = { folder_id: targets[0].folder.id }
      return [
        { label: 'Ask about this folder', icon: MessageSquare, onSelect: () => askAbout(folder) },
        { label: 'Summarise this folder', icon: ScrollText, disabled: asking, onSelect: () => askAbout(folder, SUMMARY_QUESTION) },
      ]
    }
    if (files.length !== targets.length || files.length > SCOPE_DOCUMENTS) return []
    const chosen = { document_ids: files.map((document) => document.id) }
    if (files.length === 1) return [{ label: 'Ask about this document', icon: MessageSquare, onSelect: () => askAbout(chosen) }]
    return [
      { label: `Ask about these ${files.length} documents`, icon: MessageSquare, onSelect: () => askAbout(chosen) },
      ...(files.length === 2
        ? [
            {
              label: 'Compare the two documents',
              icon: GitCompareArrows,
              disabled: asking,
              onSelect: () => askAbout(chosen, comparisonQuestion(files[0].filename, files[1].filename)),
            },
          ]
        : []),
    ]
  }

  /**
   * What whoever may change the project does to several files at once (backend/app/selection.py), a page of them at
   * most: indexing them again or the rest of the partly indexed, and an export of them alone.
   */
  function chosenMenu(targets: Item[]): MenuItem[] {
    const files = targets.flatMap((item) => (item.kind === 'file' ? [item.document] : []))
    if (!(changes || targets.every(isOwn)) || files.length !== targets.length) return []
    if (files.length > MAX_CHOSEN) {
      return [{ label: `Choose at most ${MAX_CHOSEN} files to index or export them together`, disabled: true, onSelect: () => {} }]
    }
    const ids = files.map((document) => document.id)
    const partly = files.filter((document) => unfinishedStages(document).length > 0)
    const missing = [...new Set(partly.flatMap(unfinishedStages))]
    return [
      {
        label: `Index ${files.length} documents again`,
        icon: RefreshCw,
        disabled: files.every((document) => document.status === 'processing'),
        onSelect: () => mutations.reprocessMany.mutate({ ids, rest: false }),
      },
      ...(partly.length
        ? [
            {
              label: `Index the rest of ${partly.length === 1 ? '1 document' : `${partly.length} documents`}`,
              icon: ListChecks,
              disabled: restHeld(missing, health.data) != null,
              onSelect: () => mutations.reprocessMany.mutate({ ids, rest: true }),
            },
          ]
        : []),
      // The project's export leaves the member's own out, as it leaves out everything only they see.
      ...(files.some((document) => document.private)
        ? []
        : [{ label: `Export ${files.length} documents`, icon: Download, onSelect: () => mutations.exportChosen.mutate(ids) }]),
    ]
  }

  /** "Copy to My files": the project's documents copied into the top of the member's own, to work on alone. */
  function copyInItem(files: Document[]): MenuItem[] {
    if (!files.length || files.some((document) => document.private)) return []
    return [
      {
        label: files.length === 1 ? 'Copy to My files' : `Copy ${files.length} documents to My files`,
        icon: Copy,
        disabled: !files.every(servable),
        onSelect: () => mutations.copyIn.mutate({ ids: files.map((document) => document.id), folderId: null }),
      },
    ]
  }

  /** What can be done to the items; for several at once, a chat about them and what the role may change. */
  function itemsMenu(targets: Item[]): MenuItem[] {
    // The member's own are theirs to change whatever their role; the project's and theirs are never moved together.
    const own = targets.every(isOwn)
    const changing = own || (changes && !targets.some(isOwn))
    // Moving is what a drag does, for the keyboard, and for a pointer that cannot drag.
    const moveTo: MenuItem = {
      label: targets.length > 1 ? `Move ${targets.length} items to…` : 'Move to…',
      icon: FolderInput,
      disabled: placesFor(treeOf(own), topOf(own), payloadOf(outermost(targets, tree), own)).length === 0,
      onSelect: () => setMoving(targets),
    }
    const asked = askingMenu(targets)
    if (targets.length > 1) {
      const changed: MenuItem[] = changing ? [moveTo, { label: `Delete ${targets.length} items`, icon: Trash2, danger: true, onSelect: () => remove(targets) }] : []
      // The project's documents chosen together copy into My files whatever the role.
      const files = targets.flatMap((target) => (target.kind === 'file' ? [target.document] : []))
      const copies = files.length === targets.length ? copyInItem(files) : []
      const groups = [asked, chosenMenu(targets), copies, changed].filter((group) => group.length > 0)
      return groups.flatMap((group, index): MenuItem[] => (index > 0 ? ['separator', ...group] : group))
    }
    const [item] = targets
    const rename: MenuItem = { label: 'Rename', icon: Pencil, shortcut: 'F2', onSelect: () => setRenaming(itemKey(item)) }
    const del: MenuItem = { label: 'Delete', icon: Trash2, shortcut: 'Del', danger: true, onSelect: () => remove([item]) }
    if (item.kind === 'folder') {
      // A folder of the member's own takes what adds to it from its menu, as their heading's does.
      const adding = mine && folderMenu ? ['separator' as const, ...folderMenu(item.folder.id)] : []
      return [
        { label: 'Open', onSelect: () => open(item) },
        ...asked,
        ...adding,
        ...(changing ? ['separator' as const, rename, moveTo, 'separator' as const, del] : []),
      ]
    }
    const starred = favorites.has(item.document.id)
    const reading: MenuItem[] = [
      { label: 'Open', onSelect: () => open(item) },
      originalFileItem(item.document),
      ...asked,
      // Each reader's own, a viewer's too.
      {
        label: starred ? 'Remove from favourites' : 'Add to favourites',
        icon: starred ? StarOff : Star,
        onSelect: () => marks.star.mutate({ id: item.document.id, starred: !starred }),
      },
    ]
    if (!changing) return [...reading, ...copyInItem([item.document])]
    const unfinished = unfinishedStages(item.document)
    // A partly indexed document runs what it went without, once the services for it are back.
    const rest: MenuItem[] = unfinished.length
      ? [
          {
            label: 'Index the rest',
            icon: ListChecks,
            disabled: restHeld(unfinished, health.data) != null,
            onSelect: () => mutations.indexRest.mutate(item.document),
          },
        ]
      : []
    // The member's own takes one while it is read, the read taking the new file; the project's waits.
    const version: MenuItem[] =
      own || versions
        ? [
            {
              label: 'Upload a new version…',
              icon: FileUp,
              disabled: !own && item.document.status === 'processing',
              onSelect: () => onPickVersion(item.document),
            },
          ]
        : []
    // A file crosses by a copy: the project's into My files, any role's; the member's own into the project's, an editor's.
    const copy: MenuItem[] = own
      ? editor && !project.sample
        ? [{ label: 'Copy to project files…', icon: Copy, disabled: !servable(item.document), onSelect: () => setCopying(item.document) }]
        : []
      : copyInItem([item.document])
    return [
      ...reading,
      rename,
      moveTo,
      ...version,
      ...copy,
      ...rest,
      {
        // On a quarantined document this scans it again, for signatures that have changed.
        label: 'Index again',
        icon: RefreshCw,
        disabled: item.document.status === 'processing',
        onSelect: () => mutations.reprocess.mutate(item.document.id),
      },
      'separator',
      del,
    ]
  }

  function onContextMenu(event: MouseEvent, item?: Item) {
    if (!item) {
      // Nothing to offer, the browser's own menu.
      const offered = backgroundMenu()
      if (!offered.length) return
      setMenuFor(null)
      menu.open(event, offered)
      return
    }
    // Opening a menu leaves the selection as it is (the owner's word of 2026-11-05): a selected item offers what the
    // selection does together, any other item what it does alone.
    const key = itemKey(item)
    const targets = liveSelected.has(key) ? selectedItems : [item]
    const offered = itemsMenu(targets)
    if (!offered.length) return
    setMenuFor(key)
    menu.open(event, offered)
  }

  function onKeyDown(event: KeyboardEvent) {
    // The listing's own keys, not a row's button's: Enter there runs the button.
    if (renaming || creating || event.target !== event.currentTarget) return
    const index = cursor ? keys.indexOf(cursor) : -1
    const item = items[index] as Item | undefined
    const moveTo = (next: number) => {
      if (!keys.length) return
      event.preventDefault()
      // The arrows move the cursor alone, Space then selecting what it reached; with Shift they select as they go.
      select(keys[Math.max(0, Math.min(keys.length - 1, next))], { ctrlKey: false, metaKey: false, shiftKey: event.shiftKey })
    }
    switch (event.key) {
      case 'ArrowDown':
        return moveTo(index < 0 ? 0 : index + 1)
      case 'ArrowUp':
        if (event.altKey) {
          event.preventDefault()
          return goUp()
        }
        return moveTo(index < 0 ? 0 : index - 1)
      case 'ArrowRight':
        // Open a closed folder, or step into an open one.
        if (item?.kind === 'folder') {
          event.preventDefault()
          if (!openSet.has(item.folder.id)) setExpanded(item.folder.id, true)
          else if ((entries[index + 1]?.depth ?? 0) > entries[index].depth) moveTo(index + 1)
        }
        return
      case 'ArrowLeft':
        // Close an open folder, or step out to the folder holding the item.
        if (item) {
          event.preventDefault()
          const parent = parentOf(item)
          if (item.kind === 'folder' && openSet.has(item.folder.id)) setExpanded(item.folder.id, false)
          else if (!flat && parent != null && parent !== folderId) moveTo(keys.indexOf(`f:${parent}`))
        }
        return
      case 'Home':
        return moveTo(0)
      case 'End':
        return moveTo(keys.length - 1)
      case 'Enter':
        if (item) {
          event.preventDefault()
          activate(item)
        }
        return
      case ' ':
        // The cursor's item into the selection or out of it, as its box does; with Shift, everything from the last one.
        if (item) {
          event.preventDefault()
          select(keys[index], { ctrlKey: true, metaKey: false, shiftKey: event.shiftKey })
        }
        return
      case 'Backspace':
        event.preventDefault()
        return goUp()
      case 'F2':
        // The item the cursor is on, selected or not.
        if (item && (changes || isOwn(item))) {
          event.preventDefault()
          setRenaming(keys[index])
        }
        return
      case 'Delete': {
        // The selection, else the item the cursor is on.
        const targets = selectedItems.length ? selectedItems : item ? [item] : []
        if (!(changes || targets.every(isOwn))) return
        event.preventDefault()
        return remove(targets)
      }
      case 'Escape':
        setSelected(new Set())
        return
      case 'a':
        if (event.ctrlKey || event.metaKey) {
          event.preventDefault()
          setSelected(new Set(keys))
        }
        return
    }
  }

  // Up from the project's folder shown to the one holding it; My files shows its top alone.
  function goUp() {
    const current = folderId == null || mine ? null : tree.byId.get(folderId)
    if (current) workspace.goToFolder(current.parent_id)
  }

  function onDragStart(event: DragEvent, item: Item) {
    const key = itemKey(item)
    // A folder carries its contents, so anything selected inside a dragged folder stays where it is.
    const dragged = outermost(liveSelected.has(key) ? selectedItems : [item], tree)
    setCursor(key)
    const payload = payloadOf(dragged, mine)
    onDragChange(payload)
    event.dataTransfer.setData(ITEMS_TYPE, JSON.stringify(payload))
    // Moved within its side, copied to the other.
    event.dataTransfer.effectAllowed = 'copyMove'
  }

  function cancelExpand() {
    if (expandTimer.current) window.clearTimeout(expandTimer.current.timer)
    expandTimer.current = null
  }

  function onFolderDragOver(event: DragEvent, folder: Folder) {
    if (hasItems(event)) {
      if (!canDropItems(tree, folder.id, dragging.current, mine, mine || editor)) return
      event.dataTransfer.dropEffect = dragging.current?.mine === mine ? 'move' : 'copy'
    } else if (hasFiles(event)) {
      event.dataTransfer.dropEffect = 'copy'
    } else {
      return
    }
    event.preventDefault()
    event.stopPropagation()
    setDropTarget(`f:${folder.id}`)
    if (!openSet.has(folder.id) && expandTimer.current?.id !== folder.id) {
      cancelExpand()
      const timer = window.setTimeout(() => {
        expandTimer.current = null
        setOpenFolders((current) => [...new Set([...current, folder.id])])
      }, 600)
      expandTimer.current = { id: folder.id, timer }
    }
  }

  function onFolderDrop(event: DragEvent, folder: Folder) {
    setDropTarget(null)
    cancelExpand()
    if (hasItems(event)) {
      event.preventDefault()
      event.stopPropagation()
      const payload = JSON.parse(event.dataTransfer.getData(ITEMS_TYPE)) as DragPayload
      if (!canDropItems(tree, folder.id, payload, mine, mine || editor)) return
      if (payload.mine !== mine) onCopyAcross(payload, folder.id)
      else mutations.moveItems.mutate({ ...payload, targetId: folder.id })
    } else if (hasFiles(event)) {
      event.preventDefault()
      event.stopPropagation()
      onUploadDropped(event.dataTransfer, folder.id)
    }
  }

  const loaded = lines.length === 0 && listingResults.every((result) => !result.isPending)
  const empty = loaded && !creating
  const name = nameOf(place)
  const emptyState = empty &&
    // A search's files say so in a line, leaving the room to its passages below; an empty side, in a dashed box under its
    // heading, so that it is not taken for one closed.
    (name != null && (after !== undefined || embedded) ? (
      <p className="px-2 py-1.5 text-[13px] text-muted">{mine ? noMyFileNameWords(name) : noNameWords({ ...place, name })}</p>
    ) : mine ? (
      // A line in a dashed box, so that My files, which sit above the project's, take little room while they hold nothing.
      <p className="flex items-center gap-2 rounded-md border border-dashed border-line px-3 py-2 text-[13px] text-muted">
        <FolderLock aria-hidden className="size-4 shrink-0" />
        {NO_MY_FILES}
      </p>
    ) : flat ? (
      <EmptyState icon={<FolderIcon />} title={emptyPlaceWords(place).title} framed>
        {emptyPlaceWords(place).body}
      </EmptyState>
    ) : (
      <EmptyState icon={<FolderIcon />} title={folderId == null ? 'This library is empty' : 'This folder is empty'} framed>
        {changes ? (
          <>
            Upload files or drop them here. Each one is parsed, outlined and indexed in the background.
            <br />
            {ACCEPTED_TYPES_LABEL}.
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              <Button variant="primary" icon={<Upload className="size-4" />} onClick={onPickFiles}>
                Upload files
              </Button>
              <Button icon={<FolderUp className="size-4" />} onClick={onPickFolder}>
                Upload a folder
              </Button>
            </div>
          </>
        ) : (
          'Nothing has been uploaded here yet. Your role is viewer, so the files a member uploads show here for you to read and ask about.'
        )}
      </EmptyState>
    ))
  const ghost = creating && (
    <GhostFolderRow
      onCommit={(name) => {
        onCreatingChange(false)
        const trimmed = name.trim()
        if (!trimmed) return
        if (trimmed.includes('/')) {
          mutations.setNotice("A name cannot contain '/'.")
          return
        }
        const parentId = creatingParent === undefined ? folderId : creatingParent
        mutations.createFolder.mutate({ name: trimmed, parentId, ...(mine ? { mine } : {}) })
        if (parentId != null) setExpanded(parentId, true)
      }}
      onCancel={() => onCreatingChange(false)}
    />
  )
  const gapOf = (line: Gap) => {
    const held = listings.get(placeKey(line.place))
    return (
      <GapRow
        key={`gap:${placeKey(line.place) ?? 'root'}`}
        gap={line}
        busy={growing(held?.data)}
        onMore={() => showMore(queryClient, project.id, line.place, arrangement)}
        onRetry={() => held?.refetch()}
      />
    )
  }
  const propsOf = (item: Item, depth: number): RowProps => {
    const key = itemKey(item)
    const changing = changes || isOwn(item)
    return {
      item,
      id: rowId(key, mine),
      depth,
      expanded: item.kind === 'folder' && openSet.has(item.folder.id),
      selected: liveSelected.has(key),
      selecting: liveSelected.size > 0,
      isCursor: cursor === key,
      renaming: renaming === key,
      // A flat place holds no folder to drag a file into; a file of either side is dragged to the other to copy it.
      movable: changing && !flat,
      dropping: dropTarget === key,
      favorite: item.kind === 'file' && favorites.has(item.document.id),
      where: flat && item.kind === 'file' ? whereOf(item.document) : undefined,
      // A plain click opens the item (a file in the middle pane, a folder in place; the owner's word of 2026-11-05) and
      // puts the cursor on it; with Ctrl or Shift it selects instead. A double-click's second click opens nothing again,
      // so a folder does not close as it opened.
      onClick: (event) => {
        select(key, event)
        if (event.detail <= 1 && !event.ctrlKey && !event.metaKey && !event.shiftKey) activate(item)
      },
      // The box adds the item to the selection or takes it out, as Ctrl and a click do; Shift reaches it from the last one.
      onCheck: (event) => select(key, { ctrlKey: true, metaKey: false, shiftKey: event.shiftKey }),
      onToggle: () => item.kind === 'folder' && setExpanded(item.folder.id, !openSet.has(item.folder.id)),
      onContextMenu: (event) => onContextMenu(event, item),
      menuOpen: menu.element != null && menuFor === key,
      onMenuButton: (element) => {
        setMenuFor(key)
        menu.openAt(element, itemsMenu([item]))
      },
      onRename: (value) => commitRename(item, value),
      onCancelRename: () => setRenaming(null),
      onDragStart: (event) => onDragStart(event, item),
      onDragEnd: () => {
        onDragChange(null)
        setDropTarget(null)
        cancelExpand()
      },
      onDragOver: changing && item.kind === 'folder' ? (event) => onFolderDragOver(event, item.folder) : undefined,
      onDragLeave: (event) => {
        if (event.currentTarget.contains(event.relatedTarget as Node | null)) return
        if (dropTarget === key) setDropTarget(null)
        if (item.kind === 'folder' && expandTimer.current?.id === item.folder.id) cancelExpand()
      },
      onDrop: changing && item.kind === 'folder' ? (event) => onFolderDrop(event, item.folder) : undefined,
      folderCount: item.kind === 'folder' ? (tree.children.get(item.folder.id)?.length ?? 0) + item.folder.document_count : undefined,
    }
  }
  // The listing is one stop of the keyboard, its cursor the row a screen reader reads out; busy while a page of it comes,
  // when its line says so in a row's place.
  const keyboard = {
    ref: list,
    'aria-label': mine ? MY_FILES : 'Files',
    'aria-busy': lines.some((line) => !isEntry(line) && line.gap === 'loading') || undefined,
    'aria-multiselectable': true,
    'aria-activedescendant': cursor && present.has(cursor) ? rowId(cursor, mine) : undefined,
    tabIndex: 0,
    // Tabbed into without a cursor, the cursor starts on the first row; a click puts it on its own.
    onFocus: (event: FocusEvent<HTMLDivElement>) => {
      const tabbed = event.target === event.currentTarget && event.currentTarget.matches(':focus-visible')
      if (tabbed && !(cursor && present.has(cursor)) && keys.length) setCursor(keys[0])
    },
    onKeyDown,
  }
  // A click on the empty space keeps the selection, as does the click there that closes a menu (the owner's word of
  // 2026-11-05): Esc and Clear selection let it go, the boxes and the keys held change it. A file of My files dropped on
  // the project's empty space is copied into the folder shown, for an editor; My files' own section takes the drops on
  // its top (Library).
  const takesCopies = !mine && !flat && editor && !project.sample
  const background = {
    onContextMenu: (event: MouseEvent) => onContextMenu(event),
    onDragOver: (event: DragEvent) => {
      if (!takesCopies || !hasItems(event) || !dragging.current?.mine) return
      if (!canDropItems(tree, folderId, dragging.current, false, true)) return
      event.preventDefault()
      event.dataTransfer.dropEffect = 'copy'
    },
    onDrop: (event: DragEvent) => {
      if (!takesCopies || !hasItems(event)) return
      const payload = JSON.parse(event.dataTransfer.getData(ITEMS_TYPE)) as DragPayload
      if (!payload.mine || !canDropItems(tree, folderId, payload, false, true)) return
      event.preventDefault()
      event.stopPropagation()
      onCopyAcross(payload, folderId)
    },
  }
  // What the items selected together offer, from the bar under the listing as from the menu of one of them.
  const selectionMenu = liveSelected.size ? itemsMenu(selectedItems) : []
  const treeRows = lines.map((line) => (isEntry(line) ? <Row key={itemKey(line.item)} {...propsOf(line.item, line.depth)} /> : gapOf(line)))
  const movingOwn = moving != null && moving.every(isOwn)
  return (
    <>
      {embedded ? (
        // A search's files of My files, in the search's one scroller above the project's.
        <div {...background}>
          {heading && (
            <ListingHeading id={mine ? MY_FILES_TOGGLE : undefined}>{heading}</ListingHeading>
          )}
          {emptyState}
          {lines.length > 0 && (
            <div {...keyboard} role="tree" className="group/list outline-none">
              {treeRows}
            </div>
          )}
          {menu.element}
        </div>
      ) : after === undefined && emptyState ? (
        // Nothing to list: the box says so where the tree would be, a tree holding its rows alone (axe's
        // aria-required-children), and the right-click on it offers what adds here. My files' line is cut short rather
        // than scrolled, a scroller needing something to focus (axe's scrollable-region-focusable).
        <div {...background} className={`min-h-0 flex-1 p-2 ${mine ? 'overflow-hidden' : 'overflow-y-auto'}`}>
          {emptyState}
          {menu.element}
        </div>
      ) : after === undefined ? (
        <div {...keyboard} {...background} role="tree" className="group/list min-h-0 flex-1 overflow-y-auto p-2 outline-none">
          {ghost}
          {treeRows}
          {menu.element}
        </div>
      ) : (
        // A search's files, My files' and the project's, and its passages scroll together; the tree holds its rows alone.
        <div {...background} className="min-h-0 flex-1 overflow-y-auto p-2">
          {before}
          {heading && <ListingHeading>{heading}</ListingHeading>}
          {emptyState}
          {lines.length > 0 && (
            <div {...keyboard} role="tree" className="group/list outline-none">
              {treeRows}
            </div>
          )}
          {menu.element}
          {after}
        </div>
      )}
      {/* Under the listing, so that it shifts no item the next click aims at; its Actions the one button that stands out. */}
      {liveSelected.size > 0 && (
        <div className="flex shrink-0 items-center gap-2 border-t border-line bg-surface px-3 py-2 text-[13px]">
          <p className="min-w-0 flex-1 truncate font-medium">{liveSelected.size} selected</p>
          <Button
            variant="ghost"
            className="h-7 px-2"
            // The bar goes with the selection: the keyboard goes on from the listing.
            onClick={() => {
              setSelected(new Set())
              list.current?.focus()
            }}
          >
            Clear selection
          </Button>
          {selectionMenu.length > 0 && (
            <Button
              variant="primary"
              className="h-7 pr-2"
              aria-haspopup="menu"
              onClick={(event) => {
                setMenuFor(null)
                menu.openAt(event.currentTarget, selectionMenu)
              }}
            >
              Actions
              <ChevronDown className="size-4" />
            </Button>
          )}
        </div>
      )}
      {moving && (
        <MoveDialog
          items={moving}
          places={placesFor(treeOf(movingOwn), topOf(movingOwn), payloadOf(outermost(moving, tree), movingOwn))}
          onMove={(targetId) => move(moving, targetId)}
          onClose={() => setMoving(null)}
        />
      )}
      {deleting && (
        <Confirm
          {...ownDeletionQuestion(deleting.map(itemName), deleting.filter((item) => item.kind === 'folder').length)}
          onConfirm={() => discard(deleting)}
          onClose={() => setDeleting(null)}
        />
      )}
      {copying && (
        <CopyDialog
          file={copying}
          onCopy={(choice) =>
            mutations.copyOut.mutate(
              choice.asVersion ? { ids: [copying.id], folderId: null, asVersion: true } : { ids: [copying.id], folderId: choice.folderId },
            )
          }
          onClose={() => setCopying(null)}
        />
      )}
    </>
  )
}

/** Whether a file may be copied: its malware scan passed it, and it was never flagged. */
const servable = (document: Document) => scanPassed(document) && document.status !== 'quarantined'

/**
 * The heading of a search's project files, above them as My files' is above its own and the passages' above theirs.
 * My files' carries the id its section's heading has, focused once what held the focus is deleted.
 */
function ListingHeading({ children, id }: { children: string; id?: string }) {
  return (
    <h2 id={id} tabIndex={id ? -1 : undefined} className="px-2 pb-1.5 text-xs font-semibold text-muted outline-none">
      {children}
    </h2>
  )
}

interface MoveDialogProps {
  items: Item[]
  places: Place[]
  onMove: (targetId: number | null) => void
  onClose: () => void
}

/** Asks where items go, from the folders they may go into, and moves them there. */
function MoveDialog({ items, places, onMove, onClose }: MoveDialogProps) {
  const [target, setTarget] = useState(places[0]?.id ?? null)
  const one = items.length === 1
  return (
    <Confirm
      title={one ? `Move “${itemName(items[0])}”` : `Move ${items.length} items`}
      body={`Choose the folder ${one ? 'it goes' : 'they go'} into. The library then offers to undo the move.`}
      action="Move"
      danger={false}
      onConfirm={() => onMove(target)}
      onClose={onClose}
    >
      <SelectField
        label="Folder"
        data-autofocus
        value={target ?? ''}
        onChange={(event) => setTarget(event.target.value ? Number(event.target.value) : null)}
      >
        {places.map((place) => (
          <option key={place.id ?? ''} value={place.id ?? ''}>
            {place.label}
          </option>
        ))}
      </SelectField>
    </Confirm>
  )
}

/** A folder items may be moved into, or the top of the library (`id` null), named by its path. */
interface Place {
  id: number | null
  label: string
}

/**
 * Where the items may go, in the library's order: its top and every folder, but the one they are
 * all in already, and a folder among them or inside one.
 */
function placesFor(tree: FolderTree, top: string, payload: DragPayload): Place[] {
  const found: Place[] = [{ id: null, label: top }]
  const visit = (parentId: number | null, path: string[]) => {
    for (const folder of tree.children.get(parentId) ?? []) {
      found.push({ id: folder.id, label: [...path, folder.name].join(' / ') })
      visit(folder.id, [...path, folder.name])
    }
  }
  visit(null, [top])
  return found.filter((place) => canDropItems(tree, place.id, payload))
}

/** What a drag or a move carries: the folders and files, the folders taking what is in them, and which side they are of. */
function payloadOf(items: Item[], mine: boolean): DragPayload {
  return {
    folderIds: items.flatMap((item) => (item.kind === 'folder' ? [item.folder.id] : [])),
    documentIds: items.flatMap((item) => (item.kind === 'file' ? [item.document.id] : [])),
    mine,
  }
}

interface ListingResult {
  data: Listing | undefined
  isPending: boolean
  isError: boolean
}

/** The folders whose files the tree shows: the shown one, and each open one below it with files of its own. */
function foldersShown(tree: FolderTree, rootId: number | null, open: Set<number>): (number | null)[] {
  const shown: (number | null)[] = [rootId]
  const visit = (folderId: number | null) => {
    for (const folder of tree.children.get(folderId) ?? []) {
      if (!open.has(folder.id)) continue
      if (folder.document_count > 0) shown.push(folder.id)
      visit(folder.id)
    }
  }
  visit(rootId)
  return shown
}

/**
 * The lines under a folder as the tree shows them: each open folder followed by its contents,
 * the subfolders by name and then the files in the order the server lists them.
 */
function treeLines(
  tree: FolderTree,
  listings: Map<number | string | null, ListingResult>,
  rootId: number | null,
  open: Set<number>,
  side: (folderId: number | null) => ListingPlace,
): Line[] {
  const lines: Line[] = []
  const visit = (folderId: number | null, depth: number) => {
    for (const folder of tree.children.get(folderId) ?? []) {
      lines.push({ item: { kind: 'folder', folder }, depth })
      if (open.has(folder.id)) visit(folder.id, depth + 1)
    }
    const place = side(folderId)
    lines.push(...listingLines(place, listings.get(placeKey(place)), depth))
  }
  visit(rootId, 0)
  return lines
}

/** The lines of a place that is not a folder: its documents, wherever they are, and the gap after them. */
function flatLines(place: ListingPlace, listing: ListingResult | undefined): Line[] {
  return listingLines(place, listing, 0)
}

function listingLines(place: ListingPlace, listing: ListingResult | undefined, depth: number): Line[] {
  if (!listing) return []
  const lines: Line[] = listed(listing.data).map((document) => ({ item: { kind: 'file', document }, depth }))
  if (listing.isPending) lines.push({ gap: 'loading', place, depth })
  else if (listing.isError && !listing.data) lines.push({ gap: 'failed', place, depth })
  else if (hasMore(listing.data)) lines.push({ gap: 'more', place, depth })
  return lines
}

/** The items not inside a folder that is itself among them; acting on a folder covers what it holds. */
function outermost(items: Item[], tree: FolderTree): Item[] {
  const folderIds = new Set(items.flatMap((item) => (item.kind === 'folder' ? [item.folder.id] : [])))
  return items.filter((item) => !tree.pathTo(parentOf(item)).some((folder) => folderIds.has(folder.id)))
}

/** A row's id, which the listing names as the one its cursor is on; My files' apart, since a place may list one of them too. */
function rowId(key: string, mine = false): string {
  return `library-${mine ? 'mine-' : ''}${key.replace(':', '-')}`
}

interface RowProps {
  item: Item
  id: string
  /** How far below the shown folder the item sits, which is how far it is indented. */
  depth: number
  /** Whether the reader starred the file. */
  favorite: boolean
  /** In a place across the project's folders, the folder a file is in, by its path. */
  where?: string
  /** Whether a folder shows its contents. */
  expanded: boolean
  selected: boolean
  /** Whether anything is selected, when every item shows its box. */
  selecting: boolean
  /** Whether the item's own menu is open, which marks it as hover does without selecting it. */
  menuOpen: boolean
  isCursor: boolean
  renaming: boolean
  /** Whether the item may be dragged into another folder. */
  movable: boolean
  dropping: boolean
  folderCount?: number
  onClick: (event: MouseEvent) => void
  onCheck: (event: MouseEvent) => void
  onToggle: () => void
  onContextMenu: (event: MouseEvent) => void
  onMenuButton: (element: HTMLElement) => void
  onRename: (value: string) => void
  onCancelRename: () => void
  onDragStart: (event: DragEvent) => void
  onDragEnd: () => void
  onDragOver?: (event: DragEvent) => void
  onDragLeave: (event: DragEvent) => void
  onDrop?: (event: DragEvent) => void
}

function ItemIcon({ item, className }: { item: Item; className: string }) {
  if (item.kind === 'folder') return <FolderIcon className={`${className} fill-accent/15 text-accent`} />
  const kind = fileKind(item.document)
  return createElement(kind.icon, { className: `${className} ${kind.color}`, 'aria-label': kind.label })
}

/**
 * What describes a file's row, by the ids of what says it: its state as the status icon gives it, its star and
 * where it is, rather than all it holds.
 */
function describedBy(id: string, props: RowProps): string | undefined {
  if (props.item.kind === 'folder') return undefined
  return [`${id}-status`, props.favorite && `${id}-star`, props.where && `${id}-where`].filter(Boolean).join(' ')
}

/** A star on a file the reader made a favourite, read out as one in its description (a `hidden` word, which a description still reads). */
function FavoriteMark({ id }: { id: string }) {
  return (
    <span className="ml-1.5 flex shrink-0">
      <Star aria-hidden className="size-3.5 fill-warn text-warn" />
      <span id={id} hidden>
        Favourite
      </span>
    </span>
  )
}

/** Where a file of a place across the folders is, for the eye beside its name and for its description apart. */
function Where({ id, where, className = '' }: { id: string; where: string; className?: string }) {
  return (
    <>
      <Seen text={`in ${where}`} className={`text-[11px] text-muted ${className}`} />
      <span id={id} hidden>
        in {where}
      </span>
    </>
  )
}

function Row(props: RowProps) {
  const { item, id, depth, expanded, selected, selecting, menuOpen, isCursor, renaming, movable, dropping, folderCount } = props
  const name = itemName(item)

  const handlers = {
    role: 'treeitem' as const,
    id,
    // Its name, and for a file what describes it.
    'aria-label': name,
    'aria-describedby': describedBy(id, props),
    'aria-selected': selected,
    'data-key': itemKey(item),
    draggable: movable && !renaming,
    onClick: (event: MouseEvent) => {
      event.stopPropagation()
      if (!renaming) props.onClick(event)
    },
    onContextMenu: props.onContextMenu,
    onDragStart: props.onDragStart,
    onDragEnd: props.onDragEnd,
    onDragOver: props.onDragOver,
    onDragLeave: props.onDragLeave,
    onDrop: props.onDrop,
  }
  // The keyboard cursor is only marked while the keyboard is in the listing. The rows touch, so a ring is drawn inside its
  // row: outside, the next row's hover or selection would paint over its lower edge.
  const state = `${selected ? 'bg-accent-soft' : menuOpen ? 'bg-sunken' : 'hover:bg-sunken'} ${
    isCursor ? 'group-focus/list:ring-1 group-focus/list:ring-accent/50 group-focus/list:ring-inset' : ''
  } ${dropping ? 'bg-accent-soft ring-2 ring-accent ring-inset' : ''}`
  const rename = (
    <RenameInput value={name} isFile={item.kind === 'file'} onCommit={props.onRename} onCancel={props.onCancelRename} />
  )
  const menuButton = (
    <IconButton
      label="More actions"
      // Tab goes from the listing to the actions of the row its cursor is on, not through every row's.
      tabIndex={isCursor ? 0 : -1}
      className={`size-6! shrink-0 ${selected || menuOpen ? '' : 'opacity-0 group-hover:opacity-100 focus-visible:opacity-100'}`}
      onClick={(event) => {
        event.stopPropagation()
        props.onMenuButton(event.currentTarget)
      }}
    >
      <MoreHorizontal className="size-4" />
    </IconButton>
  )

  const folder = item.kind === 'folder'
  return (
    <div
      {...handlers}
      aria-level={depth + 1}
      aria-expanded={folder ? expanded : undefined}
      className={`group flex h-7 items-center rounded-md pr-0.5 pl-1.5 text-[13px] transition-colors select-none ${state}`}
    >
      <SelectBox selected={selected} shown={selecting} onCheck={props.onCheck} className="-ml-1" />
      {/* A guide line for each level above, under the chevron of the folder it belongs to. */}
      {Array.from({ length: depth }, (_, level) => (
        <span
          key={level}
          aria-hidden
          className="relative w-4 shrink-0 self-stretch before:absolute before:inset-y-0 before:left-1/2 before:border-l before:border-line"
        />
      ))}
      {folder && (folderCount ?? 0) > 0 ? (
        <button
          type="button"
          tabIndex={-1}
          aria-label={expanded ? 'Collapse' : 'Expand'}
          onClick={(event) => {
            event.stopPropagation()
            props.onToggle()
          }}
          onDoubleClick={(event) => event.stopPropagation()}
          className="flex size-4 shrink-0 items-center justify-center rounded-sm text-muted transition hover:text-ink"
        >
          <ChevronRight className={`size-3.5 transition-transform ${expanded ? 'rotate-90' : ''}`} />
        </button>
      ) : (
        <span className="w-4 shrink-0" />
      )}
      <ItemIcon item={item} className="ml-1 size-4 shrink-0" />
      <div className="ml-2 min-w-0 flex-1">
        {renaming ? (
          rename
        ) : (
          <p className="truncate" title={item.kind === 'file' ? (item.document.title ?? name) : name}>
            {name}
            {props.where && <Where id={`${id}-where`} where={props.where} className="ml-1.5" />}
          </p>
        )}
      </div>
      {props.favorite && <FavoriteMark id={`${id}-star`} />}
      {item.kind === 'file' && (
        <span className="ml-2 flex">
          <StatusIcon id={`${id}-status`} document={item.document} />
        </span>
      )}
      <span className="ml-1 flex">{menuButton}</span>
    </div>
  )
}

/**
 * The box that puts an item into the selection or takes it out without a key held, on a touch screen too: shown on
 * hover, on every item while anything is selected, and always where the pointer is a finger. The listing's
 * `aria-selected` says the same to a screen reader, and Space does it from the keyboard, so the box is the pointer's
 * alone, never a stop of Tab.
 */
function SelectBox(props: { selected: boolean; shown: boolean; onCheck: (event: MouseEvent) => void; className?: string }) {
  const { selected, shown, className = '' } = props
  return (
    <span
      aria-hidden
      title={selected ? 'Unselect' : 'Select'}
      onClick={(event) => {
        event.stopPropagation()
        props.onCheck(event)
      }}
      onDoubleClick={(event) => event.stopPropagation()}
      className={`flex size-6 shrink-0 cursor-pointer items-center justify-center ${
        shown ? '' : 'opacity-0 group-hover:opacity-100 pointer-coarse:opacity-100'
      } ${className}`}
    >
      <span
        className={`flex size-3.5 items-center justify-center rounded-[3px] border transition-colors ${
          selected ? 'border-accent bg-accent text-accent-ink' : 'border-muted bg-surface'
        }`}
      >
        {selected && <Check className="size-3" strokeWidth={3} />}
      </span>
    </span>
  )
}

interface GapRowProps {
  gap: Gap
  busy: boolean
  onMore: () => void
  onRetry: () => void
}

/** The line at the end of a folder's files: a spinner while they come, the way to the next page, or to try again. */
function GapRow({ gap, busy, onMore, onRetry }: GapRowProps) {
  const button = 'rounded px-1.5 py-0.5 text-accent transition hover:bg-accent-soft disabled:text-muted'
  return (
    <div className="flex h-7 items-center pl-1.5 text-[13px] text-muted">
      {Array.from({ length: gap.depth }, (_, level) => (
        <span
          key={level}
          aria-hidden
          className="relative w-4 shrink-0 self-stretch before:absolute before:inset-y-0 before:left-1/2 before:border-l before:border-line"
        />
      ))}
      <span className="w-4 shrink-0" />
      <span className="ml-1 flex items-center gap-2">
        {gap.gap === 'loading' ? (
          <>
            {/* The words say it: a named spinner would be an image among the tree's rows, which a tree may not hold. */}
            <span aria-hidden className="inline-flex">
              <Spinner />
            </span>
            Loading files…
          </>
        ) : gap.gap === 'failed' ? (
          <>
            These files could not be listed.
            <button type="button" className={button} onClick={onRetry}>
              Try again
            </button>
          </>
        ) : (
          <button type="button" className={button} onClick={onMore} disabled={busy}>
            {busy ? 'Loading more files…' : 'Show more files'}
          </button>
        )}
      </span>
    </div>
  )
}

interface GhostFolderRowProps {
  onCommit: (name: string) => void
  onCancel: () => void
}

/** The folder being created, in the place it will appear once named. */
function GhostFolderRow({ onCommit, onCancel }: GhostFolderRowProps) {
  return (
    <div className="flex h-7 items-center rounded-md bg-accent-soft pr-0.5 pl-1.5 text-[13px]">
      <span className="w-4 shrink-0" />
      <FolderIcon className="ml-1 size-4 shrink-0 fill-accent/15 text-accent" />
      <div className="ml-2 min-w-0 flex-1">
        <RenameInput value="New folder" isFile={false} onCommit={onCommit} onCancel={onCancel} />
      </div>
    </div>
  )
}
