# Teliv — Enterprise Big Data Reconciliation & Data Quality Platform
# Copyright (c) 2026 Teliv by Karthick N. All rights reserved.

from typing import Final

ALL_PERMISSIONS: Final[list[str]] = [
    "users.manage",
    "users.create_project_scope",
    "roles.manage",
    "connections.manage",
    "connections.map",
    "tests.crud",
    "tests.execute",
    "suites.schedule",
    "analytics.view_global",
    "analytics.view_project",
    "reports.export",
]

DEFAULT_ROLE_DEFINITIONS: Final[list[dict]] = [
    {
        "name": "Superadmin",
        "description": "Full platform control across all projects, roles, users, and security settings.",
        "is_system": True,
        "permissions": {perm: True for perm in ALL_PERMISSIONS},
    },
    {
        "name": "Project Manager",
        "description": "Manage users within assigned projects, execute & schedule tests, and view project analytics.",
        "is_system": True,
        "permissions": {
            "users.manage": False,
            "users.create_project_scope": True,
            "roles.manage": False,
            "connections.manage": False,
            "connections.map": True,
            "tests.crud": False,
            "tests.execute": True,
            "suites.schedule": True,
            "analytics.view_global": False,
            "analytics.view_project": True,
            "reports.export": True,
        },
    },
    {
        "name": "Test Lead",
        "description": "Full connection, test, suite, and schedule management within assigned projects.",
        "is_system": True,
        "permissions": {
            "users.manage": False,
            "users.create_project_scope": False,
            "roles.manage": False,
            "connections.manage": True,
            "connections.map": True,
            "tests.crud": True,
            "tests.execute": True,
            "suites.schedule": True,
            "analytics.view_global": False,
            "analytics.view_project": True,
            "reports.export": True,
        },
    },
    {
        "name": "Tester",
        "description": "Full CRUD on test cases and execution within assigned projects.",
        "is_system": True,
        "permissions": {
            "users.manage": False,
            "users.create_project_scope": False,
            "roles.manage": False,
            "connections.manage": False,
            "connections.map": False,
            "tests.crud": True,
            "tests.execute": True,
            "suites.schedule": False,
            "analytics.view_global": False,
            "analytics.view_project": True,
            "reports.export": True,
        },
    },
]
