from typing import Any

from open_webui.config import DEFAULT_USER_PERMISSIONS
from open_webui.local_policy import OFFLINE_DENIED_PERMISSIONS, offline_permissions
from open_webui.models.access_grants import (
    has_anyone_read_access_grant,
    has_public_read_access_grant,
    has_public_write_access_grant,
    has_user_access_grant,
    strip_anyone_access_grants,
    strip_user_access_grants,
)
from open_webui.models.groups import Groups
from open_webui.models.users import UserModel
from sqlalchemy.ext.asyncio import AsyncSession


async def get_permissions(
    user_id: str,
    default_permissions: dict[str, Any] | None,
    db: AsyncSession | None = None,
) -> dict[str, Any]:
    """Groups add explicit grants to a fresh copy of the server's known flags."""
    permissions = offline_permissions(default_permissions, defaults=DEFAULT_USER_PERMISSIONS)
    for group in await Groups.get_groups_by_member_id(user_id, db=db):
        for section, grants in offline_permissions(group.permissions).items():
            for flag, allowed in grants.items():
                if allowed and flag in permissions.get(section, {}):
                    permissions[section][flag] = True
    return permissions


async def has_permission(
    user_id: str,
    permission_key: str,
    default_permissions: dict[str, Any] | None = None,
    db: AsyncSession | None = None,
) -> bool:
    """Use the same decision for an individual check as for the session response."""
    section, _, flag = permission_key.partition('.')
    if permission_key in OFFLINE_DENIED_PERMISSIONS or flag not in DEFAULT_USER_PERMISSIONS.get(section, {}):
        return False
    permissions = await get_permissions(user_id, default_permissions, db=db)
    return permissions[section][flag]


async def has_access(
    user_id: str,
    permission: str = 'read',
    access_grants: list | None = None,
    user_group_ids: set[str] | None = None,
    db: AsyncSession | None = None,
) -> bool:
    """
    Check if a user has the specified permission using an in-memory access_grants list.

    Used for config-driven resources (arena models, tool servers) that store
    access control as JSON config rather than in the access_grant DB table.

    Semantics:
    - None or []  → private (owner-only, deny all)
    - [{"principal_type": "user", "principal_id": "*", "permission": "read"}] → public read
    - Specific grants → check user/group membership
    """
    if not access_grants:
        return False

    if user_group_ids is None:
        user_groups = await Groups.get_groups_by_member_id(user_id, db=db)
        user_group_ids = {group.id for group in user_groups}

    for grant in access_grants:
        if not isinstance(grant, dict):
            continue
        if grant.get('permission') != permission:
            continue
        principal_type = grant.get('principal_type')
        principal_id = grant.get('principal_id')
        if principal_type == 'user' and (principal_id == '*' or principal_id == user_id):
            return True
        if principal_type == 'group' and user_group_ids and principal_id in user_group_ids:
            return True

    return False


async def has_connection_access(
    user: UserModel,
    connection: dict,
    user_group_ids: set[str] | None = None,
) -> bool:
    """
    Check if a user can access a server connection (tool server, terminal, etc.)
    based on ``config.access_grants`` within the connection dict.

    - Admin with BYPASS_ADMIN_ACCESS_CONTROL → always allowed
    - Missing, None, or empty access_grants → private, admin-only
    - access_grants has entries → delegates to ``has_access``
    """
    from open_webui.config import BYPASS_ADMIN_ACCESS_CONTROL

    if user.role == 'admin' and BYPASS_ADMIN_ACCESS_CONTROL:
        return True

    access_grants = (connection.get('config') or {}).get('access_grants', [])
    if not access_grants:
        # No grants configured → private, admin-only: admins must keep access
        # to connections only they can configure, even when they do not bypass
        # access control globally.
        return user.role == 'admin'

    if user_group_ids is None:
        user_group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id)}

    return await has_access(user.id, 'read', access_grants, user_group_ids)


def migrate_access_control(data: dict, ac_key: str = 'access_control', grants_key: str = 'access_grants') -> None:
    """
    Auto-migrate a config dict in-place from legacy access_control dict to access_grants list.

    If `grants_key` already exists, does nothing.
    If `ac_key` exists (old format), converts it and stores as `grants_key`, then removes `ac_key`.
    """
    if grants_key in data:
        return

    access_control = data.get(ac_key)
    if access_control is None and ac_key not in data:
        return

    grants: list[dict[str, str]] = []
    if access_control and isinstance(access_control, dict):
        for perm in ['read', 'write']:
            perm_data = access_control.get(perm, {})
            if not perm_data:
                continue
            for group_id in perm_data.get('group_ids', []):
                grants.append(
                    {
                        'principal_type': 'group',
                        'principal_id': group_id,
                        'permission': perm,
                    }
                )
            for uid in perm_data.get('user_ids', []):
                grants.append(
                    {
                        'principal_type': 'user',
                        'principal_id': uid,
                        'permission': perm,
                    }
                )

    data[grants_key] = grants
    data.pop(ac_key, None)


async def filter_allowed_access_grants(
    default_permissions: dict[str, Any],
    user_id: str,
    user_role: str,
    access_grants: list,
    public_permission_key: str,
    anyone_permission_key: str | None = None,
    db: AsyncSession | None = None,
) -> list:
    """
    Checks if the user has the required permissions to grant access to a resource.
    Returns the filtered list of access grants if permissions are missing.
    """
    if not access_grants:
        return access_grants

    if has_anyone_read_access_grant(access_grants) and (
        not anyone_permission_key
        or (
            user_role != 'admin'
            and not await has_permission(
                user_id,
                anyone_permission_key,
                default_permissions,
                db=db,
            )
        )
    ):
        access_grants = strip_anyone_access_grants(access_grants)

    if user_role == 'admin':
        return access_grants

    # Check if user can share publicly
    if (
        has_public_read_access_grant(access_grants) or has_public_write_access_grant(access_grants)
    ) and not await has_permission(
        user_id,
        public_permission_key,
        default_permissions,
        db=db,
    ):
        access_grants = [
            grant
            for grant in access_grants
            if not (
                (grant.get('principal_type') if isinstance(grant, dict) else getattr(grant, 'principal_type', None))
                == 'user'
                and (grant.get('principal_id') if isinstance(grant, dict) else getattr(grant, 'principal_id', None))
                == '*'
            )
        ]

    # Strip individual user sharing if user lacks permission
    if has_user_access_grant(access_grants) and not await has_permission(
        user_id,
        'access_grants.allow_users',
        default_permissions,
        db=db,
    ):
        access_grants = strip_user_access_grants(access_grants)

    if any(
        (grant.get('principal_type') if isinstance(grant, dict) else getattr(grant, 'principal_type', None)) == 'group'
        for grant in access_grants
    ) and not await has_permission(
        user_id,
        'access_grants.allow_groups',
        default_permissions,
        db=db,
    ):
        access_grants = [
            grant
            for grant in access_grants
            if (grant.get('principal_type') if isinstance(grant, dict) else getattr(grant, 'principal_type', None))
            != 'group'
        ]

    return access_grants


async def has_base_model_access(
    user_id: str,
    model_info,
    *,
    user_role: str | None = None,
    user_group_ids: set[str] | None = None,
    db=None,
) -> bool:
    """
    Walk the ``base_model_id`` chain and verify the caller has read access
    at every hop.

    A base model without a ``model`` table row is admin-only, matching how
    unregistered models are treated for direct use (``get_filtered_models``
    hides them from non-admins and ``check_model_access`` rejects them), so
    a shared preset cannot be used to reach a base model the caller could
    not use directly.  Returns ``False`` the moment any hop denies access.
    """
    from open_webui.models.access_grants import AccessGrants
    from open_webui.models.models import Models

    base_model_id = getattr(model_info, 'base_model_id', None)
    seen = {model_info.id}
    while base_model_id and base_model_id not in seen:
        seen.add(base_model_id)
        base_model_info = await Models.get_model_by_id(base_model_id, db=db)
        if base_model_info is None:
            return user_role == 'admin'
        if not (
            user_id == base_model_info.user_id
            or await AccessGrants.has_access(
                user_id=user_id,
                resource_type='model',
                resource_id=base_model_info.id,
                permission='read',
                user_group_ids=user_group_ids,
                db=db,
            )
        ):
            return False
        base_model_id = getattr(base_model_info, 'base_model_id', None)
    return True


async def check_model_access(
    user: UserModel,
    model_info,
    bypass_filter: bool = False,
) -> None:
    """
    Enforce per-model read access for the given user.

    Raises HTTPException(403) if the user is not authorized.
    Does nothing if bypass_filter is True.

    Args:
        user: The authenticated user.
        model_info: The model record from await Models.get_model_by_id(),
                    or None if the model is not registered.
        bypass_filter: If True, skip all access checks (used by
                       internal callers and BYPASS_MODEL_ACCESS_CONTROL).
    """
    from fastapi import HTTPException

    if bypass_filter:
        return

    if model_info:
        # Enforce for every non-admin role (including pending); never fail open.
        if user.role != 'admin':
            from open_webui.models.access_grants import AccessGrants

            user_group_ids = {group.id for group in await Groups.get_groups_by_member_id(user.id)}
            if not (
                user.id == model_info.user_id
                or await AccessGrants.has_access(
                    user_id=user.id,
                    resource_type='model',
                    resource_id=model_info.id,
                    permission='read',
                    user_group_ids=user_group_ids,
                )
            ):
                raise HTTPException(status_code=403, detail='Model not found')

            # Enforce access on chained base models
            if not await has_base_model_access(user.id, model_info, user_role=user.role, user_group_ids=user_group_ids):
                raise HTTPException(status_code=403, detail='Model not found')
    else:
        if user.role != 'admin':
            raise HTTPException(status_code=403, detail='Model not found')
