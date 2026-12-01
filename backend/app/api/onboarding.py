"""The first steps the projects page lists for the organisation, and the account's choice
about them (app/onboarding.py): the list is the organisation's, read for the role the member has
in it; hiding it is the user's, for every organisation. The choice is not the organisation's
business, so it is not audited."""

from datetime import UTC, datetime

from fastapi import APIRouter

from app.api.auth import me_out
from app.api.deps import AccountDep, SessionDep
from app.onboarding import first_steps
from app.schemas import MeOut, OnboardingIn, OnboardingOut, OnboardingStepOut

router = APIRouter(tags=["onboarding"])


@router.get("/organization/onboarding", response_model=OnboardingOut)
def onboarding(account: AccountDep, session: SessionDep):
    """The organisation's first steps that the member's role is offered, and which are taken."""
    return OnboardingOut(
        steps=[
            OnboardingStepOut(key=step.key, done=step.done)
            for step in first_steps(session, account)
        ]
    )


@router.patch("/auth/onboarding", response_model=MeOut)
def choose_onboarding(body: OnboardingIn, account: AccountDep, session: SessionDep):
    """Hide the list of first steps or show it again. A choice already made keeps the moment
    it was made."""
    user = account.user
    chosen = body.checklist_hidden
    if chosen is not None and chosen != (user.checklist_hidden_at is not None):
        user.checklist_hidden_at = datetime.now(UTC) if chosen else None
    session.commit()
    return me_out(session, account)
