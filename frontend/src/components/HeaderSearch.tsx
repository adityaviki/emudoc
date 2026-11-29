// The top bar's search box, the space between its switchers and its buttons on every page of the shell: the search of
// every project the member sees. On its page (pages/SearchPage.tsx) it is that page's box, searching as the words rest;
// anywhere else Enter opens that page with the words. A project's own search is its library's box
// (workspace/Library.tsx). In a project on a narrow screen it is an icon that opens the page, so the bar keeps the
// project's name.

import { Search } from 'lucide-react'
import { Link, useLocation, useMatch, useNavigate } from 'react-router'
import { useMediaQuery } from '../hooks.ts'
import { ALL_SEARCH, EMPTY_SEARCH_ALL, SEARCH_PATH, parseSearchAll, searchAllUrl } from '../search.ts'
import { SearchBox } from './SearchBox.tsx'

const LABEL = 'Search all projects'

export function HeaderSearch() {
  const location = useLocation()
  const navigate = useNavigate()
  const searching = location.pathname === SEARCH_PATH
  // Tailwind's `sm`, from which the bar has room for the box beside a project's name.
  const roomy = useMediaQuery('(min-width: 40rem)')
  const inProject = useMatch('/projects/:projectId/*') !== null

  if (inProject && !roomy) {
    return (
      <div role="search" aria-label="All projects" className="flex flex-1 justify-end">
        <Link
          to={SEARCH_PATH}
          title={LABEL}
          aria-label={LABEL}
          className="inline-flex size-8 shrink-0 items-center justify-center rounded-md text-muted transition hover:bg-sunken hover:text-ink"
        >
          <Search className="size-4" />
        </Link>
      </div>
    )
  }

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
