// How the Administration page words its figures, as the maintenance commands print them
// (backend/app/maintenance.py): costs in the deployment's currency, spans of time, counts.

import type { AvailableModel, Cost, Job, ModelChoice, Worker } from '../api.ts'

/** An amount of millionths of the currency: to the cent, or to four places below a cent, as a cheap model's answer costs a tenth of one. */
export function amount(micros: number, currency: string): string {
  const places = micros > 0 && micros < 10_000 ? 4 : 2
  return `${(micros / 1_000_000).toLocaleString('en', { minimumFractionDigits: places, maximumFractionDigits: places })} ${currency}`
}

/** A cost as the `costs` command shows it: unpriced when tokens were recorded without a price, nothing when there were none to price. */
export function known(micros: number | null, tokens: number, currency: string): string {
  if (micros !== null) return amount(micros, currency)
  return tokens ? 'unpriced' : amount(0, currency)
}

export const tokensOf = (cost: Pick<Cost, 'input_tokens' | 'output_tokens'>) => cost.input_tokens + cost.output_tokens

/** The costliest day against the daily limit, as "1.20 EUR, 120 % of 1.00 EUR", or the day alone without a limit. */
export function topDay(cost: Cost, currency: string): string {
  if (cost.top_day_micros === null) return '—'
  const day = amount(cost.top_day_micros, currency)
  if (!cost.limit_micros) return day
  return `${day}, ${Math.floor((cost.top_day_micros * 100) / cost.limit_micros)} % of ${amount(cost.limit_micros, currency)}`
}

export const count = (value: number, one: string, many = `${one}s`) => `${value.toLocaleString('en')} ${value === 1 ? one : many}`

/** A span of seconds in the largest unit that reads well: 45 s, 12 min, 3 h 5 min, 2 days. */
export function span(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds))
  if (whole < 60) return `${whole} s`
  const minutes = Math.floor(whole / 60)
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`
  return count(Math.floor(hours / 24), 'day')
}

const seconds = (from: string, to: string) => (new Date(to).getTime() - new Date(from).getTime()) / 1000

/** A running job's lease as the `jobs` command words it: the time left, or how long ago it ran out, which is a worker that stopped. */
export function lease(job: Job, takenAt: string): string {
  if (!job.lease_until) return ''
  const left = seconds(takenAt, job.lease_until)
  return left >= 0 ? `${span(left)} left` : `ran out ${span(-left)} ago`
}

/** How long ago a moment was, from when the figures were taken. */
export const ago = (moment: string, takenAt: string) => `${span(seconds(moment, takenAt))} ago`

/** The version as the user menu shows it: seven digits of a commit's SHA, or the word a checkout runs as. */
export const release = (version: string) => (/^[0-9a-f]{40}$/.test(version) ? version.slice(0, 7) : version)

/** How a worker stands, as the `jobs` command words it: running, stopped by itself, or neither, a process that died or lost the database. */
export function workerStands(worker: Worker, takenAt: string): string {
  if (worker.running) return `running, seen ${ago(worker.last_seen_at, takenAt)}`
  if (worker.stopped_at) return `stopped ${ago(worker.stopped_at, takenAt)}`
  return `not seen for ${span(seconds(worker.last_seen_at, takenAt))}`
}

/** The work a model setting does, as the Models view names it. */
export function modelWork(choice: Pick<ModelChoice, 'role' | 'fallback'>): string {
  const work = choice.role === 'index' ? 'Reading the documents' : 'Answering'
  return choice.fallback ? `${work}, when that model cannot` : work
}

/** How many tokens a model reads at once, as a person says it: "1M tokens", "262k tokens". */
export function contextWords(tokens: number): string {
  if (tokens >= 1_000_000) return `${Number((tokens / 1_000_000).toFixed(1))}M tokens`
  if (tokens >= 1000) return `${Math.round(tokens / 1000)}k tokens`
  return `${tokens} tokens`
}

/** What the Models view's list shows beside a model's name: its maker's name, its price and how much it reads at once; nothing where none is known. */
export function offeredWords(model: AvailableModel, currency: string): string | undefined {
  const words = [model.label, model.price && `${currency} ${model.price} per million tokens`, model.context && `${contextWords(model.context)} of context`]
  return words.filter(Boolean).join(' · ') || undefined
}

/** Why the Models view says, before it is tried, that the model typed cannot do its row's work. */
export function ruledOutWords(why: string): string {
  return `By the app's table of models, read from models.dev, this model ${why}. Trying it shows whether it can.`
}

/**
 * A `provider:model` name split for the Models view's two fields: its provider, and the model as the
 * provider lists it. A name of no provider the view knows starts at the first of them.
 */
export function splitModel(name: string, providers: string[]): { provider: string; model: string } {
  const at = name.indexOf(':')
  const provider = at > 0 ? name.slice(0, at) : ''
  if (providers.includes(provider)) return { provider, model: name.slice(at + 1) }
  return { provider: providers[0] ?? '', model: '' }
}
