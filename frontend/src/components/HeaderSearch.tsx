// The top bar's search box, the space between its switchers and its buttons on every page of the shell but a project's:
// the search of every project the member sees. On its page (pages/SearchPage.tsx) it is that page's box, searching as
// the words rest; anywhere else Enter opens that page with the words. In a project the space stays empty, so that one
// box searches there: the library's (workspace/Library.tsx), the project's own.

import { useLocation, useMatch, useNavigate } from 'react-router'
import { ALL_SEARCH, EMPTY_SEARCH_ALL, SEARCH_PATH, parseSearchAll, searchAllUrl } from '../search.ts'
import { SearchBox } from './SearchBox.tsx'

const LABEL = 'Search all projects'

export function HeaderSearch() {
  const location = useLocation()
  const navigate = useNavigate()
  const searching = location.pathname === SEARCH_PATH
  const inProject = useMatch('/projects/:projectId/*') !== null

  // The space alone, which keeps the buttons at the bar's end.
  if (inProject) return <div className="flex-1" />

  return (
    <div role="search" aria-label="All projects" className="flex min-w-24 flex-1 justify-center">
      <SearchBox
        id={ALL_SEARCH}
        label={LABEL}
        placeholder={LABEL}
        query={searching ? parseSearchAll(new URLSearchParams(location.search)).q : ''}
        live={searching}
        // On the page, the words replace the search, its filter read from the address as it is now, not as it was
        // drawn: the words can rest twice before a render. Elsewhere, a search begun is a step of the history.
        onSearch={(q) =>
          searching
            ? navigate(searchAllUrl({ q, filter: parseSearchAll(new URLSearchParams(window.location.search)).filter }), { replace: true })
            : navigate(searchAllUrl({ q, filter: EMPTY_SEARCH_ALL }))
        }
        className="w-full max-w-md"
      />
    </div>
  )
}
