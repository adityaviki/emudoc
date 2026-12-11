// The Models view: the models that index the documents and answer, and the providers' keys, chosen
// here where the server's settings leave them (backend/app/choices.py), every process taking a
// change within seconds without a restart. A model is held to what production refuses and tried as
// the `models` command tries it before it is kept (backend/app/api/admin.py); a setting the server
// names wins and shows as locked. Each row's list offers the models the app's table of models does
// not rule out of its work (backend/app/catalogue.py), and says so of one typed that it does. A key is
// kept encrypted and never shown again.

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useState } from 'react'
import { admin } from '../api.ts'
import type { ModelChoice, ModelsChosen, ProviderKey } from '../api.ts'
import { Confirm } from '../components/Confirm.tsx'
import { Button, Checkbox, Chip, InputField, Loading, Notice, Section, SelectField } from '../components/ui.tsx'
import { formatDateTime } from '../format.ts'
import { modelWork, offeredWords, ruledOutWords, splitModel } from './words.ts'
import { Heading } from './Table.tsx'

export function ModelsView() {
  const models = useQuery({ queryKey: ['admin', 'models'], queryFn: admin.models })
  return (
    <>
      <Heading title="Models" command="models">
        The models that read the documents and answer questions, and the keys of their providers. A model chosen here is tried first,
        as the command tries it, and every process takes it within seconds; one the server's settings name stays theirs.
      </Heading>
      {models.isPending ? (
        <Loading />
      ) : models.isError ? (
        <Notice tone="bad">{models.error.message}</Notice>
      ) : (
        <div className="space-y-4">
          {models.data.model_problem && <Notice tone="bad">{models.data.model_problem}</Notice>}
          <Section
            title="Models"
            description={`Trying a model asks it what the app asks, a few thousand tokens. Each fallback is asked when its model cannot answer; best another provider's.${models.data.capped ? ' DAILY_SPEND_CAP is set, so a model needs a price.' : ''}`}
          >
            <ul className="divide-y divide-line">
              {models.data.models.map((choice) => (
                <ModelRow key={choice.variable} choice={choice} providers={models.data.providers} currency={models.data.currency} />
              ))}
            </ul>
          </Section>
          <Section
            title="Providers' keys"
            description="A key given here is kept encrypted, used while the server's environment holds none for its provider, and never shown again."
          >
            <ul className="divide-y divide-line">
              {models.data.keys.map((key) => (
                <KeyRow key={key.provider} given={key} />
              ))}
            </ul>
          </Section>
        </div>
      )}
    </>
  )
}

/** Keeps what a change answered as the view's, and has the Services view asked again. */
function useKept() {
  const queryClient = useQueryClient()
  return (chosen: ModelsChosen) => {
    queryClient.setQueryData(['admin', 'models'], chosen)
    void queryClient.invalidateQueries({ queryKey: ['admin', 'services'] })
  }
}

function ModelRow({ choice, providers, currency }: { choice: ModelChoice; providers: string[]; currency: string }) {
  const kept = useKept()
  const listId = useId()
  const [current] = useState(() => splitModel(choice.name, providers))
  const [provider, setProvider] = useState(current.provider)
  const [model, setModel] = useState(current.model)
  const listed = useQuery({
    queryKey: ['admin', 'available', provider],
    queryFn: () => admin.available(provider),
    enabled: !choice.locked,
    staleTime: 5 * 60_000,
  })
  const choose = useMutation({
    mutationFn: (name: string) => admin.chooseModel(choice.variable, name),
    onSuccess: kept,
  })
  const name = model.trim() ? `${provider}:${model.trim().replace(new RegExp(`^${provider}:`), '')}` : ''
  const offered = listed.data?.models.filter((each) => !each.unfit[choice.role]) ?? []
  const ruledOut = listed.data?.models.find((each) => each.name === name)?.unfit[choice.role]
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-[13px]">
        <span className="font-medium">{modelWork(choice)}</span>
        <code className="text-xs text-muted">{choice.variable}</code>
        <span className="font-mono text-xs">{choice.name || 'none'}</span>
        {choice.locked && <Chip>set by the server's settings</Chip>}
      </div>
      <p className="mt-0.5 text-xs text-muted">
        {choice.price
          ? `${currency} ${choice.price} per million tokens in/out${choice.price_from_table ? ", by the app's table of prices" : ', by MODEL_PRICES'}`
          : choice.name
            ? 'No price: what it answers costs nothing known.'
            : choice.fallback
              ? 'None: while its model cannot answer, this work stops.'
              : 'None chosen: this work waits for one.'}
        {choice.chosen_by && ` Chosen by ${choice.chosen_by}${choice.chosen_at ? ` on ${formatDateTime(choice.chosen_at)}` : ''}.`}
      </p>
      {!choice.locked && (
        <form
          className="mt-2 flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (name) choose.mutate(name)
          }}
        >
          <SelectField label="Provider" value={provider} onChange={(event) => setProvider(event.target.value)} className="w-40">
            {providers.map((each) => (
              <option key={each} value={each}>
                {each}
              </option>
            ))}
          </SelectField>
          <InputField
            label="Model"
            value={model}
            onChange={(event) => setModel(event.target.value)}
            list={listId}
            placeholder="as its provider lists it"
            autoComplete="off"
            spellCheck={false}
            className="min-w-56 flex-1"
          />
          <datalist id={listId}>
            {offered.map((each) => (
              <option key={each.name} value={each.name.slice(provider.length + 1)} label={offeredWords(each, currency)} />
            ))}
          </datalist>
          <Button type="submit" variant="primary" disabled={!name || name === choice.name || choose.isPending}>
            {choose.isPending ? 'Trying it…' : 'Try and keep'}
          </Button>
          {choice.fallback && choice.name && (
            <Button type="button" onClick={() => choose.mutate('')} disabled={choose.isPending}>
              Make it none
            </Button>
          )}
        </form>
      )}
      {listed.data?.error && <p className="mt-1 text-xs text-muted">{listed.data.error}</p>}
      {ruledOut && <p className="mt-1 text-xs text-muted">{ruledOutWords(ruledOut)}</p>}
      {choose.isError && (
        <div className="mt-2">
          <Notice tone="bad">{choose.error.message}</Notice>
        </div>
      )}
    </li>
  )
}

function KeyRow({ given }: { given: ProviderKey }) {
  const kept = useKept()
  const [key, setKey] = useState('')
  const [paidTier, setPaidTier] = useState(given.paid_tier)
  const [removing, setRemoving] = useState(false)
  const save = useMutation({
    mutationFn: () => admin.giveKey(given.provider, key, paidTier),
    onSuccess: (chosen) => {
      setKey('')
      kept(chosen)
    },
  })
  const remove = useMutation({ mutationFn: () => admin.removeKey(given.provider), onSuccess: kept })
  return (
    <li className="py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-[13px]">
        <span className="font-medium">{given.provider}</span>
        <code className="text-xs text-muted">{given.variable}</code>
        {given.locked && <Chip>in the server's environment</Chip>}
      </div>
      <p className="mt-0.5 text-xs text-muted">
        {given.locked
          ? `The server's ${given.variable} is used, which wins over a key given here.`
          : given.given
            ? `Given${given.given_by ? ` by ${given.given_by}` : ''}${given.given_at ? ` on ${formatDateTime(given.given_at)}` : ''}.`
            : 'None: its models cannot be asked.'}
      </p>
      {!given.locked && (
        <form
          className="mt-2 flex flex-wrap items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (key.trim()) save.mutate()
          }}
        >
          <InputField
            label={given.given ? 'A new key' : 'Key'}
            type="password"
            value={key}
            onChange={(event) => setKey(event.target.value)}
            autoComplete="off"
            spellCheck={false}
            className="min-w-56 flex-1"
          />
          <Button type="submit" variant="primary" disabled={!key.trim() || save.isPending}>
            Keep the key
          </Button>
          {given.given && (
            <Button type="button" variant="danger" onClick={() => setRemoving(true)} disabled={remove.isPending}>
              Remove it
            </Button>
          )}
          {given.provider === 'google' && (
            <Checkbox
              label="Billing is on for this key's Google Cloud project, so Google trains on nothing it is sent (GOOGLE_PAID_TIER)"
              checked={paidTier}
              disabled={given.paid_tier_locked}
              onChange={(event) => setPaidTier(event.target.checked)}
              className="basis-full"
            />
          )}
        </form>
      )}
      {(save.isError || remove.isError) && (
        <div className="mt-2">
          <Notice tone="bad">{(save.error ?? remove.error)?.message}</Notice>
        </div>
      )}
      {removing && (
        <Confirm
          title={`Remove the ${given.provider} key?`}
          body={`Its models are asked without it from a few seconds on, and fail until a key is given again here or in the server's ${given.variable}.`}
          action="Remove it"
          onConfirm={() => remove.mutate()}
          onClose={() => setRemoving(false)}
        />
      )}
    </li>
  )
}
