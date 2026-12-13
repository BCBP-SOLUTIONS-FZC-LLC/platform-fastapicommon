import pytest

from fastapicommon.context import CurrentUser, RequestContext, request_context_scope
from fastapicommon.exceptions import ForbiddenException
from fastapicommon.rbac import RequireAllRoles, RequireAnyRole, RequireRole


def _context_with_roles(*roles: str) -> RequestContext:
    return RequestContext(
        request_id="r1", correlation_id="c1", user=CurrentUser(user_id="u1", roles=roles)
    )


def test_require_role_passes_when_present() -> None:
    with request_context_scope(_context_with_roles("tenant_admin")):
        RequireRole("tenant_admin")()


def test_require_role_raises_when_missing() -> None:
    with request_context_scope(_context_with_roles("viewer")), pytest.raises(ForbiddenException):
        RequireRole("tenant_admin")()


def test_require_any_role_passes_when_one_present() -> None:
    with request_context_scope(_context_with_roles("operator")):
        RequireAnyRole("operator", "admin")()


def test_require_any_role_raises_when_none_present() -> None:
    with request_context_scope(_context_with_roles("viewer")), pytest.raises(ForbiddenException):
        RequireAnyRole("operator", "admin")()


def test_require_all_roles_passes_when_all_present() -> None:
    with request_context_scope(_context_with_roles("a", "b")):
        RequireAllRoles("a", "b")()


def test_require_all_roles_raises_when_missing_one() -> None:
    with request_context_scope(_context_with_roles("a")), pytest.raises(ForbiddenException):
        RequireAllRoles("a", "b")()


@pytest.mark.parametrize(
    "dependency",
    [
        RequireRole("admin-secret"),
        RequireAnyRole("admin-secret", "x"),
        RequireAllRoles("admin-secret"),
    ],
)
def test_forbidden_detail_is_gincommons_fixed_sentence_and_names_no_role(
    dependency: object,
) -> None:
    """Regression: OQ-8 — the 403 detail used to name the missing role(s)."""
    with (
        request_context_scope(_context_with_roles("viewer")),
        pytest.raises(ForbiddenException) as info,
    ):
        dependency()  # type: ignore[operator]
    assert info.value.message == "The identity is not allowed to perform this operation."
    assert "admin-secret" not in info.value.message


@pytest.mark.parametrize(
    "dependency", [RequireRole("admin"), RequireAnyRole("admin"), RequireAllRoles("admin")]
)
def test_roles_without_a_verified_user_are_unauthenticated_not_authorised(
    dependency: object,
) -> None:
    """Regression: a request carrying only ``x-tenant-roles: admin`` (no ``x-user-id``) kept its
    roles and passed the role dependencies, though the request is anonymous."""
    from fastapicommon.exceptions import UnauthorizedException

    anonymous_with_roles = RequestContext(
        request_id="r1", correlation_id="c1", user=CurrentUser(user_id=None, roles=("admin",))
    )
    with request_context_scope(anonymous_with_roles), pytest.raises(UnauthorizedException):
        dependency()  # type: ignore[operator]
