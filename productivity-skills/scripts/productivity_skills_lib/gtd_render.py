"""Shared parts of the GTD renderers gtd_sql.py and gtd_decision_sql.py: the GTD binding, strict JSON, UUIDs,
prepared request files, the payload digest check of a write, and the project links of a page."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import uuid

BINDING = "~/.config/cc-toolkit/gtd.json"
# A new UUID of a prepared request (issue #703): prepare replaces the placeholder with a new UUID.
PLACEHOLDER = re.compile(r"new:[A-Za-z0-9_-]{1,40}")
# One call of a write function. The renderer supplies UUIDs, hex, and base64 only. The call runs the function only
# when the payload has the SHA-256 digest of the rendered payload (issue #790), so a copy that changes or drops part
# of the payload saves nothing. The mismatch error depends on the payload: PostgreSQL casts a constant at parse
# time, and so would fail a good call too.
WRITE_CALL = ("SELECT CASE WHEN sha256(p.payload) = decode('{digest}', 'hex')\n"
              "    THEN {call}\n"
              "    ELSE to_jsonb(('payload digest mismatch; nothing was saved; sent payload sha256 ' "
              "|| encode(sha256(p.payload), 'hex'))::int)\n"
              "END AS result FROM (SELECT decode('{payload}', 'base64') AS payload) AS p;\n")


class PrepareError(ValueError):
    """An input error of prepare or read whose text holds no private data, so main prints it."""


class ValidationError(PrepareError):
    """A public validation reason with the original CLI error type."""

    def __init__(self, reason):
        super().__init__(f"invalid input (ValueError): {reason}")


def validate_fields(value, label, required, optional=()):
    if not isinstance(value, dict):
        raise ValidationError(f"{label} must be an object")
    unknown = value.keys() - required - set(optional)
    missing = required - value.keys()
    problems = []
    if unknown:
        # JSON keys can contain arbitrary text, including line breaks.
        names = [key if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", key) else "<redacted>"
                 for key in sorted(unknown)]
        problems.append(f"unsupported {label} fields: " + ", ".join(names))
    if missing:
        problems.append(f"missing {label} fields: " + ", ".join(sorted(missing)))
    if problems:
        raise ValidationError("; ".join(problems))


def validate_operations(request, fields, optional=None):
    optional = optional or {}
    validate_fields(request, "request", {"request_id", "operations"})
    request["request_id"] = identifier(request["request_id"], "request_id")
    operations = request["operations"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= 20:
        raise ValidationError("request requires 1 through 20 operations")
    for operation in operations:
        if not isinstance(operation, dict):
            raise ValidationError("operation must be an object")
        if "op" not in operation:
            possible = set().union(*fields.values(), *optional.values())
            validate_fields(operation, "operation", {"op"}, possible)
        name = operation["op"]
        if not isinstance(name, str) or name not in fields:
            raise ValidationError("unsupported operation in op")
        validate_fields(operation, "operation", fields[name], optional.get(name, ()))
    return operations


def object_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError("duplicate JSON key")
        result[key] = value
    return result


def reject_constant(value):
    raise ValidationError("nonfinite JSON number")


def load_json(path):
    return json.loads(Path(path).expanduser().read_text(encoding="utf-8"),
                      object_pairs_hook=object_pairs, parse_constant=reject_constant)


def identifier(value, field="id"):
    if isinstance(value, str):
        try:
            return str(uuid.UUID(value))
        except ValueError:
            pass
    raise ValidationError(f"{field} must be a UUID")


def load_binding(path):
    """Return the project reference and the owner UUID of the GTD binding at `path`."""
    config = load_json(path)
    if not isinstance(config, dict) or set(config) != {"project_id", "owner_id"}:
        raise ValidationError("config requires project_id and owner_id only")
    project = config["project_id"]
    if not isinstance(project, str) or not project or any(c.isspace() or ord(c) < 32 for c in project):
        raise ValidationError("invalid project_id")
    return project, identifier(config["owner_id"], "owner_id")


def fill_placeholders(operations, ids, keys):
    """Return the operations with each placeholder in a field of `keys` replaced by its UUID in `ids`."""
    return [{**operation, **{key: ids[operation[key]] for key in keys
                             if isinstance(operation.get(key), str) and operation[key].startswith("new:")}}
            for operation in operations]


def check_request_path(path):
    """Refuse a request file path where the project-lead hook allows no write (ADR 0007, issue #703):
    a name without .json, the folder of the GTD binding, or a Git work tree. A folder that cannot be
    checked counts as refused."""
    folder = Path(os.path.realpath(Path(path).expanduser().parent))
    try:
        in_binding_folder = os.path.samefile(folder, Path(BINDING).expanduser().parent)
    except FileNotFoundError:
        in_binding_folder = False
    if not str(path).endswith(".json") or in_binding_folder:
        raise PrepareError("the request file must be a .json file outside the folder of the GTD binding")
    for parent in (folder, *folder.parents):
        try:
            os.lstat(parent / ".git")
        except FileNotFoundError:
            continue
        except OSError:
            pass
        raise PrepareError("the request file must be outside every Git work tree")


def prepare(path, text, validate, creates, keys, reuses=()):
    """Make a request from the operations in `text`, write it to the new file `path`, and return it.

    `validate` checks a request. Each operation named in `creates` makes a new UUID, so its id is a placeholder; an
    operation named in `reuses` makes one only when its id is a placeholder. A placeholder can stand in each field
    of `keys`."""
    operations = json.loads(text, object_pairs_hook=object_pairs, parse_constant=reject_constant)
    if not isinstance(operations, list) or not all(isinstance(operation, dict) for operation in operations):
        raise ValidationError("operations must be a list of objects")
    names = " or ".join(creates + reuses)
    made_at = [number for number, operation in enumerate(operations)
               if ("id" in operation and operation.get("op") in creates)
               or (operation.get("op") in reuses and str(operation.get("id")).startswith("new:"))]
    labels = [operations[number].get("id") for number in made_at]
    if (not all(isinstance(label, str) and PLACEHOLDER.fullmatch(label) for label in labels)
            or len(set(labels)) != len(labels)):
        raise PrepareError(f"each {names} needs its own new:<label> id, such as new:1")
    for operation in operations:
        for key in keys:
            value = operation.get(key)
            if isinstance(value, str) and value.startswith("new:") and value not in labels:
                if not PLACEHOLDER.fullmatch(value):
                    raise ValidationError(f"invalid {key} placeholder")
                raise ValidationError(f"{key} placeholder names no {names} of this request")
    check_request_path(path)
    ids = {label: str(uuid.uuid4()) for label in labels}
    request = validate({"request_id": str(uuid.uuid4()), "operations": fill_placeholders(operations, ids, keys)})
    try:
        descriptor = os.open(Path(path).expanduser(), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        # A retry: the placeholders take the UUIDs that the file holds at their positions.
        try:
            saved = validate(load_json(path))
            made = [saved["operations"][number]["id"] for number in made_at]
            same = validate({
                "request_id": saved["request_id"],
                "operations": fill_placeholders(operations, dict(zip(labels, made)), keys)}) == saved
        except (OSError, ValueError, LookupError, TypeError):
            same = False
        if not same:
            raise PrepareError("the file holds another request or other data; use a new request file") from None
        return saved
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(request) + "\n")
    return request


def links_query(owner, actions):
    return f"""SELECT COALESCE(jsonb_agg(jsonb_build_object(
        'action_id', l.action_id, 'project_id', l.project_id, 'project_title', p.data->>'title',
        'project_is_completed', p.data->'is_completed', 'project_deleted_at', p.deleted_at
    ) ORDER BY l.action_id, l.project_id), '[]'::jsonb)
    FROM public.gtd_links AS l
    JOIN public.gtd_items AS a ON a.owner_id = l.owner_id AND a.id = l.action_id
    JOIN public.gtd_items AS p ON p.owner_id = l.owner_id AND p.id = l.project_id
    WHERE l.owner_id = '{owner}'::uuid AND l.deleted_at IS NULL
        AND a.data->>'kind' = 'action' AND p.data->>'kind' = 'project'
        AND l.action_id IN ({actions})"""


def write_query(call, payload):
    """Return the SQL that runs `call` only when the sent payload has the SHA-256 digest of `payload`."""
    return WRITE_CALL.format(call=call, digest=hashlib.sha256(payload).hexdigest(),
                             payload=base64.b64encode(payload).decode("ascii"))
