// A member's own files in a project, their My files (backend/app/my_files.py): documents only they see, which the
// library lists, opens and changes as the project's (workspace/Library.tsx). What is said of them alone lives here: what
// says a document is theirs, what a deletion for good asks, and what a copy across to the project's files or into
// their own asks and says once it is made.

import type { Question } from './components/Confirm.tsx'
import type { Document } from './api.ts'

/** The member's own files, as the library's section, a move's top and a search's heading name them. */
export const MY_FILES = 'My files'

/** Said on an open document of the member's own, whose tab sits among the project's documents'. */
export const MY_FILE_NOTE = 'In My files: only you see it.'

/** Said where nothing is in the member's own My files yet. */
export const NO_MY_FILES = 'No files yet'

/** What a search's line says when no name of the member's own holds its words. */
export const noMyFileNameWords = (words: string) => `No file’s name in My files holds “${words.trim()}”.`

const counted = (n: number, one: string) => `${n} ${one}${n === 1 ? '' : 's'}`

/**
 * What the confirmation of deleting the member's own asks, since nothing brings them back: they are deleted for good,
 * with their versions and whatever the folders hold, never put in the project's trash, which the members share.
 */
export function ownDeletionQuestion(names: string[], folders: number): Question {
  if (names.length === 1) {
    const what = folders ? 'this folder and what it holds' : 'this file and its versions'
    return {
      title: `Delete “${names[0]}”?`,
      body: `It is in your My files, so it is deleted for good: nobody can bring back ${what}.`,
      action: 'Delete for good',
    }
  }
  return {
    title: `Delete ${names.length} items?`,
    body: `They are in your My files, so they are deleted for good: nobody can bring back these ${counted(names.length, 'item')}, their versions or what their folders hold.`,
    action: 'Delete for good',
  }
}

/** What a copy into the project's files does, said before it is made. */
export const COPY_WORDS = 'Its newest version becomes a document every member of the project sees, read and indexed as any upload. Your file stays here.'

/** What "Copy to project files…" asks, with where the copy goes chosen under it. */
export function copyQuestion(document: Pick<Document, 'filename'>): Question {
  return { title: `Copy “${document.filename}” to project files?`, body: COPY_WORDS, action: 'Copy' }
}

/** What the page says once a file was copied to the project's files: a new document, or the next version of the one it came from. */
export function copiedWords(document: Document, asVersion: boolean): string {
  return asVersion
    ? `“${document.filename}” in project files is now version ${document.version}. Its new file is being read.`
    : `“${document.filename}” is in project files now, being read. Your file stays here.`
}

/** What the library says once files of the member's own were copied into the project's, by its menu or a drag. */
export function copiedOutWords(made: Document[], asVersion = false): string {
  if (made.length === 1) return copiedWords(made[0], asVersion)
  return `${made.length} files are in project files now, being read. Yours stay in My files.`
}

/** What the library says once documents of the project's were copied into the member's My files, to work on alone. */
export function copiedInWords(made: Document[]): string {
  if (made.length === 1) return `A copy of “${made[0].filename}” is in your My files now, for you alone. The project’s stays as it is.`
  return `Copies of ${made.length} documents are in your My files now, for you alone. The project’s stay as they are.`
}
