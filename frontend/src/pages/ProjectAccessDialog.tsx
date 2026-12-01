// Who sees a project: everyone in the organisation, or the members chosen, besides its owners
// and admins, who see every project (backend/app/access.py). Offered to whoever may change the
// project, in a dialog over the projects; what it lists and saves is projectAccess.ts.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useEffect, useId, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { ROLE_LABELS, api, organizations } from '../api.ts'
import type { Me, Member, Project, ProjectVisibility } from '../api.ts'
import { Button, Checkbox, Chip, IconButton, Loading, Notice, Radio } from '../components/ui.tsx'
import { accessChanged, accessRows, chosenIds } from '../projectAccess.ts'

/**
 * The choice of who sees the project, in a modal over the page for as long as it is mounted, as
 * `Confirm` is: the browser's own dialog, Escape closing it and the focus going back to the card's
 * button that opened it. `onClose` is called however it closed.
 */
export function ProjectAccessDialog({ project, me, onClose }: { project: Project; me: Me; onClose: () => void }) {
  const access = useQuery({ queryKey: ['project', project.id, 'access'], queryFn: () => api.projectAccess(project.id) })
  const members = useQuery({ queryKey: ['organization', 'members'], queryFn: organizations.members })
  const dialog = useRef<HTMLDialogElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const id = useId()

  useEffect(() => {
    const shown = dialog.current
    // Strict mode runs an effect twice, and a dialog already open stays as it is.
    if (!shown || shown.open) return
    shown.showModal()
    heading.current?.focus()
  }, [])

  const close = () => dialog.current?.close()

  return (
    <dialog
      ref={dialog}
      aria-labelledby={`${id}-title`}
      aria-describedby={`${id}-body`}
      onClose={onClose}
      className="m-auto w-lg max-w-[calc(100vw-32px)] rounded-xl border border-line bg-surface p-5 text-ink shadow-xl shadow-ink/8 backdrop:bg-scrim"
    >
      <div className="flex items-start justify-between gap-3">
        <h2 ref={heading} tabIndex={-1} id={`${id}-title`} className="font-semibold break-words">
          Who sees {project.name}
        </h2>
        <IconButton label="Close" onClick={close}>
          <X className="size-4" />
        </IconButton>
      </div>
      <p id={`${id}-body`} className="mt-1 mb-4 text-[13px] leading-relaxed text-muted">
        The owners and admins see every project; anyone not chosen for a private one finds no trace of it.
      </p>
      {(access.isPending || members.isPending) && <Loading />}
      {access.isError && <Notice tone="bad">{access.error.message}</Notice>}
      {members.isError && <Notice tone="bad">{members.error.message}</Notice>}
      {access.data && members.data && (
        <Choice project={project} me={me} visibility={access.data.visibility} chosen={access.data.user_ids} members={members.data} onDone={close} />
      )}
    </dialog>
  )
}

interface ChoiceProps {
  project: Project
  me: Me
  visibility: ProjectVisibility
  chosen: number[]
  members: Member[]
  /** Closes the dialog: Cancel, or the choice saved. */
  onDone: () => void
}

/** The choice itself, once the project's access and the organisation's members are known. */
function Choice({ project, me, visibility: saved, chosen: savedChosen, members, onDone }: ChoiceProps) {
  const queryClient = useQueryClient()
  const [visibility, setVisibility] = useState(saved)
  const [chosen, setChosen] = useState(() => new Set(savedChosen))
  const save = useMutation({
    mutationFn: () =>
      api.setProjectAccess(project.id, {
        visibility,
        user_ids: visibility === 'private' ? chosenIds(chosen, me) : [],
      }),
    onSuccess: (access) => {
      queryClient.setQueryData(['project', project.id, 'access'], access)
      void queryClient.invalidateQueries({ queryKey: ['projects'] })
      void queryClient.invalidateQueries({ queryKey: ['project', project.id], exact: true })
      onDone()
    },
  })

  function toggle(id: number, on: boolean) {
    setChosen((before) => {
      const after = new Set(before)
      if (on) after.add(id)
      else after.delete(id)
      return after
    })
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    // Nothing changed: no request, and no row in the audit log.
    if (accessChanged({ visibility: saved, user_ids: savedChosen }, visibility, chosen, me)) save.mutate()
    else onDone()
  }

  const name = `visibility-${project.id}`
  return (
    <form onSubmit={submit} className="space-y-4">
      <fieldset className="space-y-3">
        <legend className="sr-only">Who sees the project</legend>
        <Radio
          name={name}
          label="Everyone on the team"
          hint="Every member finds it; viewers read it and ask about it."
          checked={visibility === 'organization'}
          onChange={() => setVisibility('organization')}
        />
        <Radio
          name={name}
          label="Only the members chosen"
          hint="Besides the owners and admins. A viewer chosen reads it and asks about it."
          checked={visibility === 'private'}
          onChange={() => setVisibility('private')}
        />
      </fieldset>
      {visibility === 'private' && (
        <ul className="max-h-72 divide-y divide-line overflow-y-auto rounded-lg border border-line px-3">
          {accessRows(members, chosen, me).map(({ member, always, chosen: isChosen, held }) => {
            const label = (
              <span className="flex flex-wrap items-center gap-x-2">
                <span className="font-medium">{member.name || member.email}</span>
                {member.user_id === me.id && <Chip tone="accent">You</Chip>}
                <Chip>{ROLE_LABELS[member.role]}</Chip>
                {member.name && <span className="text-xs text-muted">{member.email}</span>}
              </span>
            )
            return (
              <li key={member.user_id} className="py-2">
                {always ? (
                  <div className="flex items-center gap-2.5 text-[13px]">
                    <span className="size-4 shrink-0" />
                    <span className="min-w-0 flex-1">{label}</span>
                    <span className="text-xs text-muted">Sees every project</span>
                  </div>
                ) : (
                  <Checkbox
                    label={label}
                    checked={isChosen}
                    disabled={held}
                    title={held ? 'You stay among its members: you would not see it otherwise.' : undefined}
                    onChange={(event) => toggle(member.user_id, event.target.checked)}
                  />
                )}
              </li>
            )
          })}
        </ul>
      )}
      {save.isError && <Notice tone="bad">{save.error.message}</Notice>}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" disabled={save.isPending}>
          Save
        </Button>
      </div>
    </form>
  )
}
