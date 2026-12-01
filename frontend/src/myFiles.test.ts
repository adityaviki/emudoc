import { describe, expect, it } from 'vitest'
import type { Document } from './api.ts'
import { copiedInWords, copiedOutWords, copiedWords, copyQuestion, noMyFileNameWords, ownDeletionQuestion } from './myFiles.ts'

const document = (fields: Partial<Document> = {}): Document => ({
  id: 7,
  project_id: 1,
  folder_id: null,
  filename: 'Dispute.docx',
  mime_type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  size_bytes: 2048,
  status: 'queued',
  stages: {},
  error: null,
  page_count: null,
  title: null,
  doc_type: null,
  doc_date: null,
  language: null,
  read_title: null,
  read_doc_type: null,
  read_doc_date: null,
  read_language: null,
  edited_details: [],
  summary: null,
  usage: {},
  created_at: '2026-11-12T09:30:00Z',
  version: 1,
  view_state: null,
  view_error: null,
  private: false,
  origin_document_id: null,
  ...fields,
})

describe('deleting the member’s own', () => {
  it('asks first, since they are deleted for good rather than put in the project’s trash', () => {
    expect(ownDeletionQuestion(['Dispute.docx'], 0)).toEqual({
      title: 'Delete “Dispute.docx”?',
      body: 'It is in your My files, so it is deleted for good: nobody can bring back this file and its versions.',
      action: 'Delete for good',
    })
    expect(ownDeletionQuestion(['Letters'], 1).body).toBe(
      'It is in your My files, so it is deleted for good: nobody can bring back this folder and what it holds.',
    )
    const several = ownDeletionQuestion(['Letters', 'Dispute.docx'], 1)
    expect(several.title).toBe('Delete 2 items?')
    expect(several.body).toContain('these 2 items')
  })
})

describe('a copy across', () => {
  it('asks before a file of My files goes to the project’s files, and says what came of it', () => {
    expect(copyQuestion(document()).title).toBe('Copy “Dispute.docx” to project files?')
    const copied = document({ id: 9, private: false, version: 3 })
    expect(copiedWords(copied, true)).toBe('“Dispute.docx” in project files is now version 3. Its new file is being read.')
    expect(copiedOutWords([copied])).toBe('“Dispute.docx” is in project files now, being read. Your file stays here.')
    expect(copiedOutWords([copied], true)).toBe(copiedWords(copied, true))
    expect(copiedOutWords([copied, document({ id: 10, filename: 'Memo.docx' })])).toBe(
      '2 files are in project files now, being read. Yours stay in My files.',
    )
  })

  it('says a document of the project’s copied into My files is the member’s alone', () => {
    expect(copiedInWords([document({ private: true })])).toBe(
      'A copy of “Dispute.docx” is in your My files now, for you alone. The project’s stays as it is.',
    )
    expect(copiedInWords([document(), document({ id: 8 })])).toBe(
      'Copies of 2 documents are in your My files now, for you alone. The project’s stay as they are.',
    )
  })
})

describe('a search of My files', () => {
  it('says when no name of the member’s own holds its words', () => {
    expect(noMyFileNameWords('  invoice ')).toBe('No file’s name in My files holds “invoice”.')
  })
})
