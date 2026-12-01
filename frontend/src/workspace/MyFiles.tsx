import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState } from 'react'
import type { Document } from '../api.ts'
import { Confirm } from '../components/Confirm.tsx'
import { SelectField } from '../components/ui.tsx'
import { folderChoices } from '../library.ts'
import { copyQuestion } from '../myFiles.ts'
import { documentQuery } from './listing.ts'
import { useWorkspace } from './state.ts'

/** Where a copy of a file of My files goes in the project's files: the next version of its origin, or a new document in a folder (null the top). */
export type CopyChoice = { asVersion: true } | { asVersion: false; folderId: number | null }

/**
 * The document of the project's library a file of the member's own was copied from, while it is there to take the copy
 * back as its next version: one gone or in the trash answers 404, and is no origin.
 */
function useOrigin(file: Document): Document | undefined {
  const queryClient = useQueryClient()
  const { project } = useWorkspace()
  const id = file.origin_document_id
  const origin = useQuery({ ...documentQuery(queryClient, project.id, id ?? -1), enabled: id != null, retry: false })
  return id != null && origin.data && !origin.data.private ? origin.data : undefined
}

/**
 * "Copy to project files…" of a file of My files, from its row or its tab: asked in a dialog, where the copy goes chosen in
 * it, as a new version of the document it was copied from while that is in the library, else as a new document in a
 * folder of the project's. What came of it, the caller says.
 */
export function CopyDialog({ file, onCopy, onClose }: { file: Document; onCopy: (choice: CopyChoice) => void; onClose: () => void }) {
  const { folders } = useWorkspace()
  const origin = useOrigin(file)
  const id = useId()
  const [folder, setFolder] = useState('')
  // As a new version once the origin is known, until the member chooses otherwise.
  const [chosen, setChosen] = useState<boolean | null>(null)
  const asVersion = origin != null && (chosen ?? true)
  return (
    <Confirm
      {...copyQuestion(file)}
      danger={false}
      onConfirm={() => onCopy(asVersion ? { asVersion: true } : { asVersion: false, folderId: folder ? Number(folder) : null })}
      onClose={onClose}
    >
      <div className="space-y-2">
        {origin && (
          <fieldset className="space-y-1 text-[13px]">
            <legend className="sr-only">As what</legend>
            <label className="flex items-center gap-2">
              <input type="radio" name={`${id}-as`} checked={asVersion} onChange={() => setChosen(true)} />
              As a new version of “{origin.filename}”
            </label>
            <label className="flex items-center gap-2">
              <input type="radio" name={`${id}-as`} checked={!asVersion} onChange={() => setChosen(false)} />
              As a new document
            </label>
          </fieldset>
        )}
        {!asVersion && (
          <SelectField label="Folder" data-autofocus value={folder} onChange={(event) => setFolder(event.target.value)}>
            <option value="">All files, at the top</option>
            {folderChoices(folders).map((choice) => (
              <option key={choice.id} value={choice.id}>
                {choice.label}
              </option>
            ))}
          </SelectField>
        )}
      </div>
    </Confirm>
  )
}
