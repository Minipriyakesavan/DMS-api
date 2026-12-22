"""Seed initial roles, permissions, and admin user."""
from __future__ import annotations
import asyncio
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import settings
from app.core.security import get_password_hash
from app.database import AsyncSessionLocal
from app.models.user import Permission, Role, RolePermission, User, UserRole


PERMISSIONS = [
    ("documents:read", "documents", "Read documents and search"),
    ("documents:upload", "documents", "Upload new documents"),
    ("documents:delete", "documents", "Delete documents"),
    ("documents:manage", "documents", "Manage all documents (admin)"),
    ("users:manage", "users", "Create, update, deactivate users"),
    ("roles:manage", "roles", "Create and manage roles and permissions"),
    ("queries:create", "queries", "Submit RAG queries"),
    ("admin:access", "admin", "Access admin dashboard and system config"),
    ("analytics:view", "analytics", "View analytics dashboard"),
    ("audit:view", "audit", "View and export audit logs"),
]

ROLES = {
    "superadmin": (True, list(range(len(PERMISSIONS)))),
    "admin": (True, [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]),
    "document_manager": (False, [0, 1, 2, 3, 6]),
    "editor": (False, [0, 1, 6]),
    "viewer": (False, [0, 6]),
}


async def seed():
    async with AsyncSessionLocal() as db:
        from sqlalchemy import select

        perm_objects = []
        for code, category, description in PERMISSIONS:
            result = await db.execute(select(Permission).where(Permission.code == code))
            p = result.scalar_one_or_none()
            if not p:
                p = Permission(code=code, category=category, description=description)
                db.add(p)
                await db.flush()
            perm_objects.append(p)

        role_objects = {}
        for role_name, (is_system, perm_indices) in ROLES.items():
            result = await db.execute(select(Role).where(Role.name == role_name))
            role = result.scalar_one_or_none()
            if not role:
                role = Role(name=role_name, is_system=is_system,
                            description=f"System role: {role_name}")
                db.add(role)
                await db.flush()

            for i in perm_indices:
                p = perm_objects[i]
                existing = await db.execute(
                    select(RolePermission).where(
                        RolePermission.role_id == role.id,
                        RolePermission.permission_id == p.id
                    )
                )
                if not existing.scalar_one_or_none():
                    db.add(RolePermission(role_id=role.id, permission_id=p.id))
            role_objects[role_name] = role

        if settings.admin_email and settings.admin_password:
            result = await db.execute(select(User).where(User.email == settings.admin_email))
            admin = result.scalar_one_or_none()
            if not admin:
                admin = User(
                    email=settings.admin_email,
                    full_name=settings.admin_full_name,
                    hashed_password=get_password_hash(settings.admin_password),
                    is_superadmin=True,
                    is_active=True,
                )
                db.add(admin)
                await db.flush()
                superadmin_role = role_objects.get("superadmin")
                if superadmin_role:
                    db.add(UserRole(user_id=admin.id, role_id=superadmin_role.id))
                print(f"Admin user created: {settings.admin_email}")
            else:
                print(f"Admin user already exists: {settings.admin_email}")

        await db.commit()
        print("Seed complete.")


if __name__ == "__main__":
    asyncio.run(seed())