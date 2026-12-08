#!/usr/bin/env python3
"""Policy for every MCP tool call (plan F5-08): an allowlist per role and environment, checked before the tool runs.

Without a policy file every tool is allowed: that is the local stdio server of one person, as before. With
`EV_KB_POLICY=path/to/policy.yaml` the server loads the file at start and refuses to start if it is invalid:

    environment: staging              # this deployment; must be one of `environments`
    role: engineer                    # the caller's role until identity comes from the gateway (F2-11, D-07)
    roles:
      engineer: {allow: ["ev_*"], deny: ["ev_confidential_check"]}
      viewer:   {allow: ["ev_search", "ev_cite", "ev_route"]}
    environments:
      staging:    {}
      production: {deny: ["ev_system_*"]}

A call is allowed only when a pattern of `roles[role].allow` matches the tool name and no pattern of
`roles[role].deny` or `environments[environment].deny` does (fnmatch patterns, matched against the whole name). A role
or environment that the file does not define allows nothing: the policy fails closed. `EV_KB_ROLE` and `EV_KB_ENV`
override `role` and `environment` (one deployment, several clients).

A refusal is the tool result: `code` POLICY_BLOCKED (the envelope sets status `denied`) and the reason. Each refusal is
logged as one JSON line (time, tool, role, environment, reason; never the arguments, which may hold identifiers) to
stderr, and to `EV_KB_POLICY_LOG` if set. stdout is not used: it carries the MCP protocol.
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

KEYS = {"environment", "role", "roles", "environments"}
RULE_KEYS = {"allow", "deny"}


class PolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    role: str | None = None
    environment: str | None = None


@dataclass
class Policy:
    role: str | None = None
    environment: str | None = None
    roles: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    environments: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    source: str | None = None                 # the file; None means no policy (allow all)
    log_path: str | None = None

    def check(self, tool: str) -> Decision:
        if self.source is None:
            return Decision(True, "no policy file: local server, every tool allowed")
        role, env = self.role, self.environment
        if role not in self.roles:
            return Decision(False, f"role {role!r} is not defined in the policy", role, env)
        if env not in self.environments:
            return Decision(False, f"environment {env!r} is not defined in the policy", role, env)
        r, e = self.roles[role], self.environments[env]
        for where, pats in ((f"role {role}", r.get("deny", [])), (f"environment {env}", e.get("deny", []))):
            hit = next((p for p in pats if fnmatch.fnmatchcase(tool, p)), None)
            if hit:
                return Decision(False, f"{tool} is denied for {where} (pattern {hit!r})", role, env)
        hit = next((p for p in r.get("allow", []) if fnmatch.fnmatchcase(tool, p)), None)
        if hit is None:
            return Decision(False, f"{tool} is not on the allowlist of role {role}", role, env)
        return Decision(True, f"allowed for role {role} by {hit!r} in environment {env}", role, env)

    def refuse(self, tool: str, decision: Decision) -> dict[str, Any]:
        entry = {"time": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "event": "tool_call_refused",
                 "tool": tool, "role": decision.role, "environment": decision.environment, "reason": decision.reason}
        line = json.dumps(entry, ensure_ascii=False)
        print(line, file=sys.stderr, flush=True)
        if self.log_path:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return {"error": f"refused by the tool policy: {decision.reason}", "code": "POLICY_BLOCKED",
                "policy": {"role": decision.role, "environment": decision.environment, "reason": decision.reason}}


def _rules(name: str, value: Any) -> dict[str, list[str]]:
    if value is None:
        return {}
    if not isinstance(value, dict) or set(value) - RULE_KEYS:
        raise PolicyError(f"{name}: a mapping with only {sorted(RULE_KEYS)}")
    out = {}
    for k, pats in value.items():
        if not isinstance(pats, list) or not all(isinstance(p, str) and p.strip() for p in pats):
            raise PolicyError(f"{name}.{k}: a list of tool name patterns")
        out[k] = [p.strip() for p in pats]
    return out


def parse(data: Any, source: str = "<policy>") -> Policy:
    if not isinstance(data, dict):
        raise PolicyError("the policy is a mapping")
    extra = set(data) - KEYS
    if extra:
        raise PolicyError(f"unknown keys {sorted(extra)}; allowed: {sorted(KEYS)}")
    roles = data.get("roles") or {}
    envs = data.get("environments") or {}
    if not isinstance(roles, dict) or not roles:
        raise PolicyError("roles: at least one role")
    if not isinstance(envs, dict) or not envs:
        raise PolicyError("environments: at least one environment")
    p = Policy(role=data.get("role"), environment=data.get("environment"),
               roles={str(k): _rules(f"roles.{k}", v) for k, v in roles.items()},
               environments={str(k): _rules(f"environments.{k}", v) for k, v in envs.items()}, source=source)
    for k, v in p.environments.items():
        if "allow" in v:
            raise PolicyError(f"environments.{k}: only `deny`; what a caller may use is decided by the role")
    return p


def load(environ: dict[str, str] | None = None) -> Policy:
    env = os.environ if environ is None else environ
    path = env.get("EV_KB_POLICY")
    if not path:
        return Policy()
    text = Path(path).read_text(encoding="utf-8")
    if path.endswith(".json"):
        data = json.loads(text)
    else:
        import yaml
        data = yaml.safe_load(text)
    p = parse(data, path)
    p.role = env.get("EV_KB_ROLE") or p.role
    p.environment = env.get("EV_KB_ENV") or p.environment
    p.log_path = env.get("EV_KB_POLICY_LOG")
    if p.role not in p.roles:
        raise PolicyError(f"role {p.role!r} is not defined in {path}")
    if p.environment not in p.environments:
        raise PolicyError(f"environment {p.environment!r} is not defined in {path}")
    return p


def main(argv: list[str] | None = None) -> int:
    """`python tools/ev_policy.py TOOL...`: the decision for each tool under the policy of the environment."""
    try:
        p = load()
    except (PolicyError, OSError, ValueError) as exc:
        print(f"invalid policy: {exc}", file=sys.stderr)
        return 2
    for tool in (argv if argv is not None else sys.argv[1:]):
        d = p.check(tool)
        print(f"{'ALLOWED' if d.allowed else 'REFUSED'}  {tool}: {d.reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
