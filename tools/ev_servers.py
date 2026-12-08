#!/usr/bin/env python3
"""Tool groups by permission (plan F5-00, docs/specs/03-mcp-and-agent.md section 5): one process can publish all tools
or only one group, so a client gets only the set it needs and a deployment can give each group its own role and
network access.

  ev-knowledge  knowledge, processes, sources, documents (files and the knowledge index)
  ev-system     read-only catalog of company systems (`ev_system_*`)
  ev-audit      audit runs and findings (`ev_audit_*`)
  all           every tool (the default, as before the split)

The module has no dependency on the MCP SDK, so the spec test can read the groups without it.
"""
from __future__ import annotations

import fnmatch

GROUPS = {"ev-system": ("ev_system_*",), "ev-audit": ("ev_audit_*",)}     # every other tool is ev-knowledge
DEFAULT_GROUP = "ev-knowledge"
SERVERS = ("all", DEFAULT_GROUP, *GROUPS)
INSTRUCTIONS = {
    "ev-system": ("Read-only catalog of company system repositories: components, API endpoints, database tables (structure "
                  "only), redacted configuration keys and inferred dependencies, each pinned to a commit. Dependencies "
                  "and impact are machine-generated proposals with evidence; say so when you use them."),
    "ev-audit": ("State of audit runs. Runs are created and processed by the audit worker and completed by a reviewer; "
                 "these tools only read. A finding is a proposal until a reviewer decides it."),
}


def group_of(tool: str) -> str:
    for group, patterns in GROUPS.items():
        if any(fnmatch.fnmatchcase(tool, p) for p in patterns):
            return group
    return DEFAULT_GROUP


def select(tools: list[str], server: str) -> list[str]:
    if server not in SERVERS:
        raise ValueError(f"unknown server {server!r}; one of {', '.join(SERVERS)}")
    return list(tools) if server == "all" else [t for t in tools if group_of(t) == server]
