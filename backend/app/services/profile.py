"""Self-service contact phone only; not an SMS verification or login identifier."""

from sqlalchemy import func, update

from app.models import User
from app.repositories.access import AccessRepository
from app.services.access import AccessPolicy


def update_phone(access: AccessPolicy, phone: str):
    # WriteAccess already locks and validates the current active user. Never
    # accept a user ID, role, email or password from this request's body.
    session = access.repository.session
    if access.principal.phone != phone:
        session.execute(
            update(User)
            .where(User.user_id == access.principal.user_id)
            .values(phone=phone, updated_at=func.now())
            .execution_options(synchronize_session=False)
        )
    # Re-read scalar columns rather than returning the pre-update Principal.
    return AccessPolicy(AccessRepository(session), access.principal.user_id).profile()
