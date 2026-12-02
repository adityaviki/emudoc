// Shown instead of the app to a member an admin removed: the account stays, with no access, until an
// admin invites its address again, whose link brings it back (backend/app/api/deps.py). Signing
// out is all it can do here.

import type { Outsider } from '../api.ts'
import { useSignOut } from '../auth.ts'
import { Logo } from '../components/Logo.tsx'
import { ThemeToggle } from '../components/ThemeToggle.tsx'
import { Button } from '../components/ui.tsx'
import { AuthCard } from './shared.tsx'

export function NoAccess({ me }: { me: Outsider }) {
  const signOut = useSignOut()

  return (
    <div className="flex min-h-dvh flex-col">
      <div className="flex justify-end p-3">
        <ThemeToggle />
      </div>
      <main className="flex flex-1 flex-col items-center px-4 pt-6 pb-16 sm:pt-12">
        <div className="mb-6 flex items-center gap-2 text-lg font-semibold tracking-tight">
          <Logo className="size-7" />
          Emudoc
        </div>
        <AuthCard
          title="You no longer have access"
          intro={
            <>
              An admin removed the account <span className="font-medium text-ink">{me.email}</span> from this Emudoc. Ask an
              admin to invite you again. The invitation’s link brings you back, signed in as you are now.
            </>
          }
        >
          <Button className="w-full justify-center" onClick={signOut}>
            Sign out
          </Button>
        </AuthCard>
      </main>
    </div>
  )
}
