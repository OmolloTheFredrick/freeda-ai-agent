"""Load and validate the versioned Ihsan persona controlbook inventory.

The JSON inventory in ``docs/ihsan/controlbook`` is controlled configuration.
This loader does not mutate it and treats validation failures as control-plane
findings rather than silently repairing them.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def default_controlbook_root() -> Path:
    """The repository's controlled inventory directory."""
    return Path(__file__).resolve().parents[3] / "docs" / "ihsan" / "controlbook"


def _read_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path.name}: expected a JSON array")
    return [row for row in data if isinstance(row, dict)]


def _read_json_object(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected a JSON object")
    return data


def _index(rows: list[dict[str, Any]], label: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        rid = str(row.get("id") or "")
        if not rid:
            raise ValueError(f"{label}: row without id")
        if rid in out:
            raise ValueError(f"{label}: duplicate id {rid}")
        out[rid] = row
    return out


def consultation_target(row: Any) -> str:
    """The target id in either consultation shape used by the inventory."""
    if isinstance(row, dict):
        return str(row.get("consult") or row.get("persona") or "")
    return str(row or "")


@dataclass(frozen=True)
class Controlbook:
    """Indexed personas, skills and controlled-record definitions."""

    root: Path
    personas: dict[str, dict[str, Any]]
    skills: dict[str, dict[str, Any]]
    registers: dict[str, dict[str, Any]]
    lifecycles: dict[str, dict[str, Any]] | None = None
    users: dict[str, dict[str, Any]] | None = None

    @classmethod
    def load(cls, root: Path | str | None = None) -> "Controlbook":
        base = Path(root) if root else default_controlbook_root()
        lifecycle_path = base / "lifecycles.json"
        lifecycles = (_index(_read_json(lifecycle_path), "lifecycles")
                      if lifecycle_path.is_file() else {})
        users_path = base / "users.json"
        users = {}
        if users_path.is_file():
            users = {row["id"]: row for row in _read_json_object(users_path).get("users") or []}
        return cls(
            root=base,
            personas=_index(_read_json(base / "personas.json"), "personas"),
            skills=_index(_read_json(base / "skills.json"), "skills"),
            registers=_index(_read_json(base / "registers.json"), "registers"),
            lifecycles=lifecycles,
            users=users,
        )

    def schema_errors(self) -> list[str]:
        """JSON Schema errors, or one explicit note when jsonschema is absent."""
        try:
            import jsonschema
        except Exception:  # noqa: BLE001 - optional validation dependency
            return ["jsonschema-unavailable: structural validation only"]
        errors: list[str] = []
        schema_dir = self.root.parent / "schemas"
        for label, rows in (("persona", self.personas), ("skill", self.skills),
                            ("register", self.registers),
                            ("lifecycle", self.lifecycles or {})):
            schema_path = schema_dir / f"{label}.schema.json"
            if not schema_path.is_file():
                errors.append(f"{label}: missing schema {schema_path.name}")
                continue
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)
            for rid, row in rows.items():
                for error in jsonschema.Draft202012Validator(schema).iter_errors(row):
                    path = ".".join(str(part) for part in error.absolute_path)
                    errors.append(f"{label}:{rid}:{path or '<root>'}: {error.message}")

        authority_schema_path = schema_dir / "authority.schema.json"
        authority_path = self.root / "authority.json"
        if not authority_schema_path.is_file():
            errors.append("authority: missing schema authority.schema.json")
        elif not authority_path.is_file():
            errors.append("authority: missing controlled matrix authority.json")
        else:
            schema = json.loads(authority_schema_path.read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)
            matrix = _read_json_object(authority_path)
            for error in jsonschema.Draft202012Validator(schema).iter_errors(matrix):
                path = ".".join(str(part) for part in error.absolute_path)
                errors.append(f"authority:{path or '<root>'}: {error.message}")
            seen_actions: set[str] = set()
            for row in matrix.get("actions") or []:
                if not isinstance(row, dict):
                    continue
                action = str(row.get("action") or "")
                if action in seen_actions:
                    errors.append(f"authority:{action}: duplicate action row")
                seen_actions.add(action)
                level = row.get("level")
                if level == 3 and row.get("human_only") is not True:
                    errors.append(f"authority:{action}: level 3 row must be human_only")
                if level == 2 and not row.get("required_approver"):
                    errors.append(f"authority:{action}: level 2 row requires an approver")

        users_schema_path = schema_dir / "users.schema.json"
        users_path = self.root / "users.json"
        if users_path.is_file() and users_schema_path.is_file():
            schema = json.loads(users_schema_path.read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)
            matrix = _read_json_object(users_path)
            for error in jsonschema.Draft202012Validator(schema).iter_errors(matrix):
                path = ".".join(str(part) for part in error.absolute_path)
                errors.append(f"users:{path or '<root>'}: {error.message}")
            seen_ids: set[str] = set()
            for row in matrix.get("users") or []:
                rid = str(row.get("id") or "")
                if rid in seen_ids:
                    errors.append(f"users:{rid}: duplicate user row")
                seen_ids.add(rid)

        lifecycle_path = self.root / "lifecycles.json"
        if not lifecycle_path.is_file():
            errors.append("lifecycle: missing controlled definitions lifecycles.json")
        for lid, lifecycle in (self.lifecycles or {}).items():
            positions = [stage.get("position") for stage in lifecycle.get("stages") or []
                         if isinstance(stage, dict)]
            if positions != list(range(1, len(positions) + 1)):
                errors.append(f"lifecycle:{lid}: stage positions are not sequential from 1")
            keys = [str(stage.get("key") or "") for stage in lifecycle.get("stages") or []
                    if isinstance(stage, dict)]
            if len(keys) != len(set(keys)):
                errors.append(f"lifecycle:{lid}: duplicate stage key")

        parameters_schema_path = schema_dir / "parameter.schema.json"
        parameters_path = self.root / "parameters.json"
        if not parameters_schema_path.is_file():
            errors.append("parameter: missing schema parameter.schema.json")
        elif not parameters_path.is_file():
            errors.append("parameter: missing controlled parameters parameters.json")
        else:
            schema = json.loads(parameters_schema_path.read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)
            parameters = _read_json_object(parameters_path)
            for error in jsonschema.Draft202012Validator(schema).iter_errors(parameters):
                path = ".".join(str(part) for part in error.absolute_path)
                errors.append(f"parameter:{path or '<root>'}: {error.message}")
            seen_ids: set[str] = set()
            for row in parameters.get("parameters") or []:
                if not isinstance(row, dict):
                    continue
                pid = str(row.get("id") or "")
                if pid in seen_ids:
                    errors.append(f"parameter:{pid}: duplicate parameter row")
                seen_ids.add(pid)

        audit_schema_path = schema_dir / "audit-event.schema.json"
        if not audit_schema_path.is_file():
            errors.append("audit-event: missing schema audit-event.schema.json")
        else:
            schema = json.loads(audit_schema_path.read_text(encoding="utf-8"))
            jsonschema.Draft202012Validator.check_schema(schema)
        return errors

    def reference_errors(self) -> list[str]:
        """Referential integrity errors across the three controlled inventories."""
        errors: list[str] = []
        for persona in self.personas.values():
            pid = persona["id"]
            for sid in persona.get("skill_ids") or []:
                if sid not in self.skills:
                    errors.append(f"persona:{pid}: unknown skill {sid}")
            for rid in list(persona.get("owned_records") or []) + list(
                    persona.get("readable_records") or []):
                if rid not in self.registers:
                    errors.append(f"persona:{pid}: unknown controlled record {rid}")
            for row in persona.get("consultation_obligations") or []:
                target = consultation_target(row)
                if target in ("", "none"):
                    continue
        for skill in self.skills.values():
            sid = skill["id"]
            owner = str(skill.get("owner_persona") or "")
            if owner not in self.personas:
                errors.append(f"skill:{sid}: unknown owner persona {owner}")
            for row in skill.get("record_updates") or []:
                rid = row.get("register") if isinstance(row, dict) else str(row)
                if rid not in self.registers:
                    errors.append(f"skill:{sid}: unknown record update {rid}")
            for output in skill.get("outputs") or []:
                system = str(output.get("system_of_record") or "")
                if system and system not in self.registers:
                    errors.append(f"skill:{sid}: unknown output system {system}")
        for register in self.registers.values():
            rid = register["id"]
            owner = str(register.get("owner_persona") or "")
            if owner not in self.personas:
                errors.append(f"register:{rid}: unknown owner persona {owner}")
        for lid, lifecycle in (self.lifecycles or {}).items():
            target = str(lifecycle.get("applies_to_register") or "")
            if target not in self.registers:
                errors.append(f"lifecycle:{lid}: unknown applies_to_register {target}")
        return errors

    def validation_report(self) -> dict[str, Any]:
        """A controlbook validation summary suitable for the Phase 0 artifact."""
        schema_errors = self.schema_errors()
        reference_errors = self.reference_errors()
        return {
            "root": str(self.root),
            "counts": {
                "personas": len(self.personas),
                "skills": len(self.skills),
                "registers": len(self.registers),
                "lifecycles": len(self.lifecycles or {}),
            },
            "schema_errors": schema_errors,
            "reference_errors": reference_errors,
            "valid": not schema_errors and not reference_errors,
        }

    def authority_matrix(self) -> dict[str, Any]:
        """The controlled authority matrix beside the three inventory files."""
        return _read_json_object(self.root / "authority.json")

    def parameters(self) -> dict[str, Any]:
        """The controlled CEO-set operating parameters."""
        return _read_json_object(self.root / "parameters.json")

    def schema_path(self, name: str) -> Path:
        """Path to one controlled schema in the sibling schemas directory."""
        return self.root.parent / "schemas" / name

    def versions(self) -> dict[str, str]:
        """Configuration versions, keyed with the object type for audit citations."""
        out = {f"persona:{key}": str(row.get("version") or "")
               for key, row in self.personas.items()}
        out.update({f"skill:{key}": str(row.get("version") or "")
                    for key, row in self.skills.items()})
        out.update({f"register:{key}": str(row.get("version") or "")
                    for key, row in self.registers.items()})
        return out
