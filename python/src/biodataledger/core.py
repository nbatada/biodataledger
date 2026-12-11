"""Native, explicit project records; scientific computation stays with the caller."""
import copy
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import socket
import stat
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import urlsplit
import uuid
from collections import defaultdict
from datetime import datetime, timezone

from .design import validate_design, check_metadata, compact_design, summary_text

VERSION = "0.1.0"
DESIGN_VERSION = "0.2.0"
SCOPE_VERSION = "0.3.0"
CONTEXT_VERSION = "0.4.0"
_DEFAULT = object()
STATE_PATH = ".nb_project_bundle/project.json"
MAX_JSON = 20 * 1024 * 1024
PREFIXES = {"data": "DATA", "analysis": "ANA", "figure": "FIG", "decision": "DEC", "design": "DES"}
_TASK_REF_LIMIT = 8
_TASK_REF = re.compile(r"((?:" + "|".join(PREFIXES.values()) + r")-[0-9]{3,})@([1-9][0-9]{0,15})")
RECORD_KEYS = set("kind id revision name created_at locator role type sha256 size inputs analysis code method params details status foreign_refs".split())
STATE_KEYS = set("schema_version project state_revision last_transaction records current bindings history imported".split())
PROJECT_KEYS = set("id name purpose raw_dir metadata next_task questions authorities".split())
SCIENTIFIC_DECISION_KEY = "scientific_decision"
HELPER_KEY = "bl_helper"
ANALYSIS_PROTOCOL_KEY = "analysis_protocol"
SCIENTIFIC_DECISION_VERSION = "biodataledger-scientific-decision/1"
HELPER_VERSION = "biodataledger-helper/1"
HELPER_ORIGIN_VERSION = "biodataledger-helper-origin/1"
SCIENTIFIC_STATUSES = {"proposed", "provisional", "approved", "superseded"}


class BundleError(ValueError):
    """A rejected operation; caller edits and source files are preserved."""


def require(condition, message):
    if not condition:
        raise BundleError(message)


def _task_citation_lines(text):
    return [line[5:] for line in re.split(r"\r\n?|\n", text) if line.startswith("Refs:")]


def _task_ref_parts(mention):
    match = _TASK_REF.fullmatch(mention)
    if match is not None:
        revision = int(match[2])
        if revision <= 2**53 - 1:
            return match[1], revision
    return None


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fingerprint(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _file_stat_key(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _data_declaration(value):
    # R uses one JSON number representation for integers and integral doubles.
    if type(value) is float and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _data_declaration(child) for key, child in value.items()}
    if isinstance(value, list):
        return [_data_declaration(child) for child in value]
    return value


def digest_bytes(value):
    return hashlib.sha256(value).hexdigest()


def read_bounded(path, limit, message):
    """Read no more than limit+1 bytes and reject a concurrent file change."""
    path = Path(path); before = path.stat()
    require(before.st_size <= limit, message)
    with path.open("rb") as stream:
        raw = stream.read(min(before.st_size + 1, limit + 1))
    after = path.stat()
    require(len(raw) == before.st_size and (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns), message)
    return raw


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key: " + key)
        result[key] = value
    return result


def parse_json(raw):
    require(len(raw) <= MAX_JSON, "JSON exceeds 20 MiB limit")
    try:
        value = json.loads(raw, object_pairs_hook=unique_object,
                           parse_constant=lambda x: (_ for _ in ()).throw(BundleError("non-finite JSON number")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BundleError("malformed JSON: " + str(exc)) from exc
    validate_values(value)
    return value


def validate_values(value):
    if isinstance(value, dict):
        require(all(isinstance(k, str) for k in value), "object keys must be strings")
        for child in value.values():
            validate_values(child)
    elif isinstance(value, list):
        for child in value:
            validate_values(child)
    elif isinstance(value, bool) or value is None or isinstance(value, str):
        return
    elif type(value) is int:
        require(abs(value) <= 2**53 - 1, "integer outside exact JSON range; use a string")
    elif type(value) is float:
        require(math.isfinite(value) and abs(value) <= 2**53 - 1, "unsafe or non-finite number")
    else:
        raise BundleError("unsupported JSON value: " + type(value).__name__)


def safe_relative(value):
    require(isinstance(value, str) and value and "\\" not in value and ":" not in value,
            "unsafe relative path")
    require(not value.startswith("/") and all(ord(c) >= 32 for c in value), "unsafe relative path")
    parts = value.split("/")
    require(all(p not in ("", ".", "..") for p in parts), "unsafe relative path")
    return value


def locator_key(locator):
    return locator["kind"] + ":" + locator["value"]


def validate_locator(locator):
    require(isinstance(locator, dict) and set(locator) == {"kind", "value"}, "invalid locator")
    kind, value = locator["kind"], locator["value"]
    require(kind in ("project", "external", "uri") and isinstance(value, str) and value, "invalid locator")
    if kind == "project":
        safe_relative(value)
    elif kind == "external":
        require(Path(value).is_absolute() or re.match(r"^[A-Za-z]:[/\\]", value), "external locator must be absolute")
    else:
        require(bool(urlsplit(value).scheme), "URI needs a scheme")


def valid_uuid(value):
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        return False


def ref_key(ref):
    return ref["id"], ref["revision"]


def _provenance_label(rec, field, supported):
    declared = rec["details"].get("provenance")
    value = declared.get(field) if isinstance(declared, dict) else None
    return value if value in supported else "unknown"


def _execution_evidence():
    # This registry captures files and declarations, not the execution of analyses.
    return {"execution": "unknown", "execution_evidence": "not_captured",
            "missing": ["execution_evidence"]}


def _record_evidence(rec):
    declared = _provenance_label(rec, "analytical", ("declared",)) == "declared"
    missing = [key for key in ("inputs", "method", "params") if rec[key] is None]
    if not rec["code"]:
        missing.append("code")
    if not declared:
        missing.append("analytical_provenance")
    return {"input_relationships": "declared" if declared and rec["inputs"] is not None else "unknown",
            "code_relationships": "declared" if declared and rec["code"] else "unknown",
            "execution": "unknown", "execution_evidence": "not_captured",
            "missing": missing + ["execution_evidence"]}


def validate_record(rec, version):
    validate_values(rec)
    require(isinstance(rec, dict) and RECORD_KEYS <= set(rec) <= RECORD_KEYS | {"design", "scope", "input_mode", "preservation"}, "invalid record fields")
    require(rec["kind"] in PREFIXES, "invalid record kind")
    require(isinstance(rec["id"], str) and re.fullmatch(PREFIXES[rec["kind"]] + r"-\d{3,}", rec["id"]), "invalid record ID")
    require(type(rec["revision"]) is int and rec["revision"] >= 1, "invalid record revision")
    require(isinstance(rec["name"], str) and rec["name"] and isinstance(rec["created_at"], str), "record name/time required")
    require(rec["status"] in ("active", "superseded", "inactive"), "invalid record status")
    require(isinstance(rec["details"], dict) and isinstance(rec["foreign_refs"], list), "invalid details/foreign_refs")
    require(rec["params"] is None or isinstance(rec["params"], dict), "parameters must be object or null")
    require(rec["inputs"] is None or isinstance(rec["inputs"], list), "inputs must be array or null")
    require(isinstance(rec["code"], list), "code must be array")
    for field in ("role", "type", "method"):
        require(rec[field] is None or isinstance(rec[field], str), "invalid text field: " + field)
    if rec["locator"] is not None:
        validate_locator(rec["locator"])
    require(rec["sha256"] is None or bool(re.fullmatch(r"[0-9a-f]{64}", str(rec["sha256"]))), "invalid SHA256")
    require(rec["size"] is None or type(rec["size"]) is int and rec["size"] >= 0, "invalid file size")
    if rec["kind"] in ("data", "figure"):
        require(rec["locator"] is not None, "file record needs locator")
    if rec["kind"] == "figure":
        require(bool(rec["type"]) and rec["sha256"] is not None, "figure needs type and digest")
    if rec["kind"] == "data":
        require(bool(rec["role"]), "data role required")
    if rec["kind"] == "design":
        require(rec["id"] == "DES-001", "invalid design identity")
        validate_design(rec["details"], require)
    for code in rec["code"]:
        require(isinstance(code, dict) and set(code) == {"locator", "sha256", "snapshot"}, "invalid code entry")
        validate_locator(code["locator"])
        require(code["sha256"] is None or bool(re.fullmatch(r"[0-9a-f]{64}", str(code["sha256"]))), "invalid code digest")
        if code["snapshot"] is not None:
            require(isinstance(code["sha256"], str) and bool(re.fullmatch(r"[0-9a-f]{64}", code["sha256"])), "snapshot requires code digest")
            require(code["snapshot"] == ".nb_project_bundle/code/" + str(code["sha256"]), "invalid snapshot path")
    require(version != VERSION or "design" not in rec and rec["kind"] != "design", "design requires schema 0.2.0")
    require("scope" not in rec or version in (SCOPE_VERSION, CONTEXT_VERSION) and rec["kind"] == "data", "scope requires schema 0.3.0 DATA")
    require(rec["kind"] != "data" or "design" not in rec or version in (SCOPE_VERSION, CONTEXT_VERSION), "DATA design requires schema 0.3.0")
    if "input_mode" in rec:
        require(version == CONTEXT_VERSION and rec["kind"] in ("analysis", "figure") and rec["input_mode"] in ("separate", "combined"), "invalid input_mode")
        require(rec["analysis"] is None, "linked figure inherits input mode")
    if "preservation" in rec:
        value = rec["preservation"]
        require(version == CONTEXT_VERSION and rec["kind"] == "figure" and isinstance(value, dict) and set(value) == {"artifact_role", "source"}, "invalid preservation")
        require(value["artifact_role"] == "preserved_copy", "invalid artifact role")
        validate_locator(value["source"])
        require(rec["locator"]["kind"] == "project" and rec["locator"]["value"].startswith(".nb_project_bundle/outputs/"), "invalid preserved path")
    if "scope" in rec:
        from .scope import normalize_scope
        require(normalize_scope(rec["scope"], require) == rec["scope"], "scope must use canonical fields")
    from .renderer_guard import validate_receipt
    validate_receipt(rec, version)
    from .metadata import validate_record as validate_metadata_record
    validate_metadata_record(rec, require)
    validate_helper_record(rec)


def validate_helper_record(rec):
    """Validate the inert typed card at every existing record trust boundary."""
    if HELPER_KEY not in rec["details"]:
        return
    require(rec["kind"] == "decision", "helper descriptor requires DEC")
    require(set(rec["details"]) == {HELPER_KEY, "reason", "targets", "approval"}, "invalid helper details")
    require(rec["details"]["targets"] == [] and rec["details"]["approval"] == "not_authenticated", "invalid helper decision metadata")
    require(isinstance(rec["details"]["reason"], str) and rec["details"]["reason"].strip(), "helper reason required")
    require(len(rec["name"].encode("utf-8")) <= 256, "helper name exceeds 256 bytes")
    require(rec["locator"] is None and rec["inputs"] is None and rec["analysis"] is None, "helper is not a data input or analysis")
    value = rec["details"][HELPER_KEY]
    require(isinstance(value, dict) and set(value) == {"version", "language", "purpose", "contract", "tags", "location"}, "invalid helper descriptor")
    require(value["version"] == HELPER_VERSION and value["language"] in ("Python", "R"), "unsupported helper version/language")
    def text(value, size):
        return isinstance(value, str) and bool(value.strip()) and len(value.encode("utf-8")) <= size
    require(text(value["purpose"], 4096), "helper purpose must be text up to 4 KiB")
    contract = value["contract"]
    require(isinstance(contract, dict) and set(contract) == {"inputs", "parameters", "outputs", "example", "limitations"}, "invalid helper contract")
    require(all(text(v, 4096) for v in contract.values()), "helper contract fields must be text up to 4 KiB")
    tags = value["tags"]
    require(isinstance(tags, list) and len(tags) <= 20 and all(text(v, 256) for v in tags), "invalid helper tags")
    location = value["location"]
    require(isinstance(location, dict) and location.get("kind") in ("source", "package"), "invalid helper location")
    keys = {"kind", "function"} if location["kind"] == "source" else {"kind", "function", "package", "version"}
    require(set(location) == keys and all(text(v, 256) for v in location.values()), "invalid helper location fields")
    require(len(canonical(value)) <= 32 * 1024, "helper descriptor exceeds 32 KiB")
    if location["kind"] == "source":
        require(1 <= len(rec["code"]) <= 20 and all(c["sha256"] is not None for c in rec["code"]), "source helper requires 1..20 hashed source files")
        require(len({canonical(c["locator"]) for c in rec["code"]}) == len(rec["code"]), "duplicate helper source")
    else:
        require(rec["code"] == [], "package helper cannot contain source snapshots")
    for origin in rec["foreign_refs"]:
        if isinstance(origin, dict) and origin.get("kind") == "helper_origin":
            _validate_helper_origin(origin)


def _validate_helper_origin(origin):
    require(isinstance(origin, dict) and set(origin) == {"kind", "version", "relationship", "ref", "source_registry", "provenance"}, "invalid helper origin")
    require(origin["kind"] == "helper_origin" and origin["version"] == HELPER_ORIGIN_VERSION and origin["relationship"] == "derived_from", "invalid helper origin")
    ref = origin["ref"]
    require(isinstance(ref, dict) and set(ref) == {"project_id", "id", "revision"} and valid_uuid(ref["project_id"]) and isinstance(ref["id"], str) and re.fullmatch(r"DEC-\d{3,}", ref["id"]) and type(ref["revision"]) is int and ref["revision"] > 0, "invalid helper origin reference")
    snapshot = origin["source_registry"]
    require(isinstance(snapshot, dict) and set(snapshot) == {"revision", "sha256", "imported"} and type(snapshot["revision"]) is int and snapshot["revision"] > 0 and isinstance(snapshot["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", snapshot["sha256"]) and type(snapshot["imported"]) is bool, "invalid helper origin snapshot")
    require(origin["provenance"] in ("declared", "untrusted_imported_claim"), "invalid helper origin provenance")


def validate_links(rec, check_ref):
    for ref in rec["inputs"] or []:
        check_ref(ref, "data")
    if rec["analysis"] is not None:
        check_ref(rec["analysis"], "analysis")
    if "bl_helper_refs" in rec["details"]:
        refs = rec["details"]["bl_helper_refs"]
        require(rec["kind"] == "analysis" and isinstance(refs, list) and len(refs) <= 100, "helper_refs belong to analyses and must be a list of at most 100")
        for ref in refs:
            target = check_ref(ref, "decision")
            require(HELPER_KEY in target["details"], "helper_refs require typed helper decisions")
            validate_helper_record(target)
        require(len({ref_key(value) for value in refs}) == len(refs), "duplicate helper reference")
    for field, kind in (("parent", "data"), ("membership", "data"), ("clustering_run", "analysis")):
        if rec["details"].get(field) is not None:
            check_ref(rec["details"][field], kind)
    if rec["kind"] == "figure" and rec["analysis"] is not None:
        require("design" not in rec, "linked figure inherits its analysis design")
    if "design" in rec:
        require(rec["kind"] in ("data", "analysis", "figure"), "design context belongs to analyses or figures")
        if rec["design"] is not None:
            check_ref(rec["design"], "design")
    if rec["kind"] == "design":
        for ref in rec["details"]["context"]:
            check_ref(ref)
            require(check_ref(ref)["kind"] in ("data", "analysis"), "design context must reference data or analysis")
    if "scope" in rec:
        scope = rec["scope"]
        for field, kind in (("sample_manifest_ref", "data"), ("transformation_ref", "analysis")):
            if scope[field] is not None:
                check_ref(scope[field], kind)
        for ref in scope["evidence"]["source_refs"]:
            require(check_ref(ref)["kind"] in ("data", "analysis", "decision"), "scope source kind")
        report = scope["membership_evidence"]["report_ref"]
        if report is not None:
            check_ref(report, "data")
    from .metadata import validate_links as validate_metadata_links
    validate_metadata_links(rec, check_ref, require)


def validate_state(state):
    require(isinstance(state, dict) and set(state) == STATE_KEYS, "unexpected/missing state fields")
    # Each record validates its own values below; visit the other fields once.
    validate_values({key: value for key, value in state.items() if key != "records"})
    require(state["schema_version"] in (VERSION, DESIGN_VERSION, SCOPE_VERSION, CONTEXT_VERSION), "unsupported schema version")
    project = state["project"]
    require(isinstance(project, dict) and PROJECT_KEYS <= set(project) <= PROJECT_KEYS | {"design", "figure_policy", "bl_metadata_policy"}, "invalid project fields")
    if "figure_policy" in project:
        require(project["figure_policy"] == "approved_renderers_v1" and state["schema_version"] == CONTEXT_VERSION,
                "invalid figure_policy; approved_renderers_v1 requires schema 0.4.0")
    if "bl_metadata_policy" in project:
        require(project["bl_metadata_policy"] == "continuous_metadata_v1" and state["schema_version"] == CONTEXT_VERSION,
                "invalid bl_metadata_policy; continuous_metadata_v1 requires schema 0.4.0")
    require(valid_uuid(project["id"]) and isinstance(project["name"], str) and project["name"], "invalid project identity")
    require(valid_uuid(state["last_transaction"]), "invalid transaction ID")
    require(type(state["state_revision"]) is int and state["state_revision"] >= 1, "invalid state revision")
    require(type(state["imported"]) is bool, "invalid imported flag")
    for field in ("purpose", "next_task"):
        require(project[field] is None or isinstance(project[field], str), "invalid project text")
    for field in ("raw_dir", "metadata"):
        if project[field] is not None:
            validate_locator(project[field])
    require(isinstance(project["questions"], list) and isinstance(project["authorities"], list), "project arrays required")
    require(isinstance(state["records"], list) and isinstance(state["history"], list), "records/history must be arrays")
    require(isinstance(state["current"], dict) and isinstance(state["bindings"], dict), "current/bindings must be objects")
    for key, value in state["bindings"].items():
        require(isinstance(key, str) and ":" in key, "invalid binding key")
        # Rebinding external paths is explicit; archive import accepts only internal mappings.
        require(isinstance(value, str) and value, "invalid binding")
        if not Path(value).is_absolute():
            safe_relative(value)
    if state["schema_version"] == VERSION:
        require("design" not in project and all("design" not in r and r.get("kind") != "design" for r in state["records"]), "design requires schema 0.2.0")
    index = {}
    for rec in state["records"]:
        validate_record(rec, state["schema_version"])
        key = ref_key(rec)
        require(key not in index, "duplicate record revision")
        index[key] = rec
    if any("bl_metadata_table" in rec["details"] or "bl_metadata_bindings" in rec["details"] for rec in state["records"]):
        require(project.get("bl_metadata_policy") == "continuous_metadata_v1" and state["schema_version"] == CONTEXT_VERSION,
                "continuous metadata records require bl_metadata_policy and schema 0.4.0")
    def check_ref(ref, kind=None):
        require(isinstance(ref, dict) and set(ref) == {"project_id", "id", "revision"}, "invalid exact reference")
        require(ref["project_id"] == project["id"] and isinstance(ref["id"], str) and type(ref["revision"]) is int and ref["revision"] > 0, "foreign or invalid reference")
        require(ref_key(ref) in index, "dangling reference")
        require(kind is None or index[ref_key(ref)]["kind"] == kind, "wrong reference kind")
        return index[ref_key(ref)]
    for rec in state["records"]:
        validate_links(rec, check_ref)
    from .metadata import validate_graph as validate_metadata_graph
    validate_metadata_graph(state["records"], check_ref, require)
    if project.get("design") is not None:
        check_ref(project["design"], "design")
    for purpose, ref in state["current"].items():
        require(bool(purpose.strip()), "empty purpose")
        check_ref(ref, "data")
    for event in state["history"]:
        require(isinstance(event, dict) and set(event) == {"at", "action", "actor", "reason", "target", "transaction"}, "invalid history")
        require(all(isinstance(event[k], str) for k in ("at", "action", "actor")), "invalid history text")
        require(event["transaction"] is None or valid_uuid(event["transaction"]), "invalid event transaction")
        if event["target"] is not None:
            check_ref(event["target"])
    return state


def _state_bytes(state):
    raw = canonical(validate_state(state))
    require(len(raw) <= MAX_JSON, "state exceeds 20 MiB")
    return raw


def _atomic_state_bytes(path, raw):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".state-", delete=False) as out:
            temp = Path(out.name)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()
    return digest_bytes(raw)


def atomic_state(path, state):
    return _atomic_state_bytes(path, _state_bytes(state))


class ProjectBundle:
    """Small staged state object. Each mutator needs save() to commit."""

    def __init__(self, root, state, raw_digest):
        self.root = root
        self.state = state
        self._loaded_digest = raw_digest
        self._loaded_revision = state["state_revision"]
        self._dirty = False
        self._snapshots = {}
        self._reindex()
        self._mark_base()

    @classmethod
    def create(cls, name, project_dir, purpose=None, raw_dir=None, metadata=None):
        require(isinstance(name, str) and name.strip(), "name is required")
        root = Path(project_dir).expanduser().resolve()
        require(root.is_dir(), "explicit existing project directory required")
        state = {"schema_version": VERSION, "project": {"id": str(uuid.uuid4()), "name": name,
                 "purpose": purpose, "raw_dir": None, "metadata": None, "next_task": None,
                 "questions": [], "authorities": []}, "state_revision": 1,
                 "last_transaction": str(uuid.uuid4()), "records": [], "current": {}, "bindings": {},
                 "history": [], "imported": False}
        obj = cls(root, state, None)
        for key, value in (("raw_dir", raw_dir), ("metadata", metadata)):
            if value is not None:
                state["project"][key] = obj._locator(value)
        obj._event("create", transaction=state["last_transaction"])
        validate_state(state)
        folder = root / ".nb_project_bundle"
        require(not folder.exists() and not folder.is_symlink(), "project registry already exists")
        folder.mkdir()  # Exclusive creation, no overwrite or recursive project migration.
        obj._loaded_digest = atomic_state(root / STATE_PATH, state)
        obj._dirty = False
        obj._mark_base()
        return obj

    @classmethod
    def open(cls, project_dir):
        root = Path(project_dir).expanduser().resolve()
        path = root / STATE_PATH
        require(path.is_file() and not path.is_symlink(), "project registry missing or symlinked")
        require(path.parent.resolve() == root / ".nb_project_bundle", "registry escapes root")
        raw = read_bounded(path, MAX_JSON, "state exceeds 20 MiB or changed while opening")
        return cls(root, validate_state(parse_json(raw)), digest_bytes(raw))

    @property
    def unsaved(self):
        return self._dirty

    def _mark_base(self):
        self._base = (len(self.state["records"]), len(self.state["history"]),
                      copy.deepcopy({field: self.state[field] for field in ("project", "current", "bindings")}))

    def _rebase(self, disk):
        records, history, base = self._base
        stale = "stale state; concurrent edits conflict, reload and reconcile, edits retained"
        require(disk["state_revision"] > self._loaded_revision and disk["project"]["id"] == self.state["project"]["id"] and disk["imported"] == self.state["imported"]
                and len(disk["records"]) >= records and len(disk["history"]) >= history, stale)
        mine = self.state["records"][records:]
        taken = {ref_key(rec) for rec in disk["records"]}
        require(not any(ref_key(rec) in taken for rec in mine), stale)
        changed = mine or self.state["current"] != base["current"]
        for guard in ("figure_policy", "authorities"):
            require(not changed or disk["project"].get(guard) == base["project"].get(guard), stale + ": " + guard + " changed")
        same = lambda rec: (rec["role"], locator_key(rec["locator"]), rec["sha256"])
        fresh = {same(rec) for rec in disk["records"][records:] if rec["kind"] == "data" and rec["sha256"]}
        require(not any(rec["kind"] == "data" and rec["revision"] == 1 and same(rec) in fresh for rec in mine), stale + ": same file registered concurrently")
        trial = copy.deepcopy(disk)
        for field in base:
            for key in set(base[field]) | set(self.state[field]):
                old, new = base[field].get(key, _DEFAULT), self.state[field].get(key, _DEFAULT)
                if old != new:
                    require(trial[field].get(key, _DEFAULT) in (old, new), stale + ": " + field + " " + key)
                    if new is _DEFAULT:
                        trial[field].pop(key, None)
                    else:
                        trial[field][key] = copy.deepcopy(new)
        trial["records"] += copy.deepcopy(mine)
        trial["history"] += copy.deepcopy(self.state["history"][history:])
        order = (VERSION, DESIGN_VERSION, SCOPE_VERSION, CONTEXT_VERSION)
        trial["schema_version"] = max(trial["schema_version"], self.state["schema_version"], key=order.index)
        return trial

    def _reindex(self):
        self._timeline_cache = None
        self._lineage = None
        self._index = {}
        self._latest_index = {}
        self._kind_counts = {kind: 0 for kind in PREFIXES}
        self._next_ids = {kind: 0 for kind in PREFIXES}
        self._roles = defaultdict(set)
        for rec in self.state["records"]:
            self._index_record(rec)
        self._purposes = sorted(self.state["current"])
        from .results import LineageIndex
        self._lineage = LineageIndex(self)

    def _index_record(self, rec):
        self._index[ref_key(rec)] = rec
        self._next_ids[rec["kind"]] = max(self._next_ids[rec["kind"]], int(rec["id"].split("-")[1]))
        old = self._latest_index.get(rec["id"])
        if old is None or rec["revision"] > old["revision"]:
            if old is None:
                self._kind_counts[rec["kind"]] += 1
            elif old["kind"] == "data" and old["status"] == "active":
                self._roles[old["role"]].discard(old["id"])
            self._latest_index[rec["id"]] = rec
            if rec["kind"] == "data" and rec["status"] == "active":
                self._roles[rec["role"]].add(rec["id"])

        if self._lineage is not None:
            self._lineage.add(self, rec)

    def _locator(self, path):
        path = str(path)
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", path):
            return {"kind": "uri", "value": path}
        file = Path(path).expanduser()
        if not file.is_absolute():
            safe_relative(file.as_posix())
            require(not file.exists() or file.resolve() == (self.root / file).resolve(),
                    "ambiguous relative path: project-relative, but the working directory has a different file by this name; pass an absolute path")
            file = self.root / file
        file = file.resolve()
        try:
            relative = file.relative_to(self.root).as_posix()
            if relative == ".":
                return {"kind": "external", "value": str(file)}
            return {"kind": "project", "value": safe_relative(relative)}
        except ValueError:
            return {"kind": "external", "value": str(file)}

    def _resolve(self, locator, *, lexical=False):
        if locator is None:
            return None
        key = locator_key(locator)
        if key in self.state["bindings"]:
            value = self.state["bindings"][key]
            file = Path(value)
            return file if file.is_absolute() else self._internal(value, lexical=lexical)
        if locator["kind"] == "project":
            return self._internal(locator["value"], lexical=lexical)
        if locator["kind"] == "external" and not self.state["imported"]:
            file = Path(locator["value"])
            return file if not lexical or file.is_absolute() else None
        return None

    def _internal(self, value, *, lexical=False):
        path = self.root / safe_relative(value)
        if not lexical:
            require(os.path.commonpath([str(self.root), str(path.resolve())]) == str(self.root), "project path escapes root")
        return path

    def _ref(self, rec):
        return {"project_id": self.state["project"]["id"], "id": rec["id"], "revision": rec["revision"]}

    def _record(self, ref, kind=None):
        if isinstance(ref, str):
            match = re.fullmatch(r"((?:DATA|ANA|FIG|DEC|DES)-\d{3,})@([1-9]\d*)", ref)
            require(match is not None, "exact ID@revision required")
            ref = {"project_id": self.state["project"]["id"], "id": match[1], "revision": int(match[2])}
        require(isinstance(ref, dict) and set(ref) == {"project_id", "id", "revision"}, "exact reference required")
        require(ref["project_id"] == self.state["project"]["id"] and isinstance(ref["id"], str) and re.fullmatch(r"(?:DATA|ANA|FIG|DEC|DES)-\d{3,}", ref["id"]) and type(ref["revision"]) is int and ref["revision"] > 0, "wrong project/reference")
        rec = self._index.get(ref_key(ref))
        require(rec is not None, "missing exact record")
        require(kind is None or rec["kind"] == kind, "wrong record kind")
        return rec

    def _decision_refs(self, values, field):
        require(isinstance(values, list) and len(values) <= 100, field + " must be an array of at most 100 references")
        return [self._ref(self._record(value)) for value in values]

    def _scientific_descriptor(self, subjects, scientific_status, supporting, contradictory):
        require(isinstance(subjects, list) and 0 < len(subjects) <= 100, "subjects must be a nonempty array of at most 100 items")
        require(isinstance(scientific_status, str) and scientific_status in SCIENTIFIC_STATUSES, "invalid scientific_status")
        normalized, identities = [], set()
        for subject in subjects:
            require(isinstance(subject, dict) and set(subject) <= {"ref", "cluster_id", "annotation"} and "ref" in subject,
                    "invalid scientific decision subject")
            rec = self._record(subject["ref"])
            item = {"ref": self._ref(rec)}
            for field in ("cluster_id", "annotation"):
                if field in subject:
                    value = subject[field]
                    require(isinstance(value, str) and value, "invalid " + field)
                    item[field] = value
            if "cluster_id" in item:
                require(rec["kind"] in ("data", "analysis"), "cluster_id requires DATA or ANA subject")
            identity = (item["ref"]["id"], item["ref"]["revision"], item.get("cluster_id"))
            require(identity not in identities, "duplicate scientific decision subject")
            identities.add(identity)
            normalized.append(item)
        return {"version": SCIENTIFIC_DECISION_VERSION, "subjects": normalized,
                "scientific_status": scientific_status,
                "supporting": self._decision_refs([] if supporting is None else supporting, "supporting"),
                "contradictory": self._decision_refs([] if contradictory is None else contradictory, "contradictory")}

    def _read_scientific_descriptor(self, value):
        """Return a validated descriptor or an explicit unknown reason; never repair stored claims."""
        if value is None:
            return None, "legacy_untyped_decision"
        if not isinstance(value, dict) or value.get("version") != SCIENTIFIC_DECISION_VERSION:
            return None, "unsupported_scientific_decision"
        try:
            if set(value) != {"version", "subjects", "scientific_status", "supporting", "contradictory"}:
                raise BundleError("descriptor fields")
            normalized = self._scientific_descriptor(value["subjects"], value["scientific_status"],
                                                     value["supporting"], value["contradictory"])
            require(normalized == value, "descriptor is not canonical")
            return copy.deepcopy(normalized), None
        except BundleError:
            return None, "malformed_scientific_decision"

    def _scientific_decision_for_record(self, rec):
        if {"comparison_plan", "comparison_assessment"} & set(rec["details"]):
            return None, "comparison_is_not_scientific_decision"
        if ANALYSIS_PROTOCOL_KEY in rec["details"]:
            return None, "protocol_is_not_scientific_decision"
        scientific, issue = self._read_scientific_descriptor(rec["details"].get(SCIENTIFIC_DECISION_KEY))
        if scientific is None:
            return None, issue
        try:
            require(isinstance(rec["details"].get("reason"), str) and rec["details"]["reason"].strip(), "decision rationale missing")
            targets = self._decision_refs(rec["details"].get("targets"), "targets")
            require(targets == rec["details"]["targets"], "decision targets are not canonical")
            require(targets == [subject["ref"] for subject in scientific["subjects"]], "decision targets do not bind subjects")
            if "text" in rec["details"]:
                require(isinstance(rec["details"]["text"], str) and rec["details"]["text"] == rec["name"],
                        "decision text alias does not bind name")
            return scientific, None
        except BundleError:
            return None, "malformed_scientific_decision"

    def _helper_descriptor(self, *, language, purpose, contract, tags, source, package, version, function):
        require(language in ("Python", "R"), "language must be Python or R")
        require(isinstance(purpose, str) and purpose.strip(), "helper purpose required")
        require(isinstance(contract, dict) and set(contract) == {"inputs", "parameters", "outputs", "example", "limitations"}, "helper contract requires inputs, parameters, outputs, example, limitations")
        require(all(isinstance(value, str) and value.strip() for value in contract.values()), "helper contract fields must be nonempty text")
        require(isinstance(tags, list) and len(tags) <= 20 and all(isinstance(x, str) and x.strip() for x in tags), "helper tags must be up to 20 nonempty strings")
        require(bool(source) != bool(package), "provide exactly one of source or package")
        if source:
            require(isinstance(function, str) and function.strip(), "source helper function required")
            return {"version": HELPER_VERSION, "language": language, "purpose": purpose, "contract": copy.deepcopy(contract), "tags": list(tags), "location": {"kind": "source", "function": function}}
        require(all(isinstance(x, str) and x.strip() for x in (package, version, function)), "package, version and function required")
        return {"version": HELPER_VERSION, "language": language, "purpose": purpose, "contract": copy.deepcopy(contract), "tags": list(tags), "location": {"kind": "package", "package": package, "version": version, "function": function}}

    def _read_helper_descriptor(self, value):
        if not isinstance(value, dict) or value.get("version") != HELPER_VERSION:
            return None, "unsupported_helper"
        try:
            location = value.get("location", {})
            descriptor = self._helper_descriptor(language=value.get("language"), purpose=value.get("purpose"), contract=value.get("contract"), tags=value.get("tags"), source=location.get("kind") == "source", package=location.get("package"), version=location.get("version"), function=location.get("function"))
            require(descriptor == value, "helper descriptor is not canonical")
            return descriptor, None
        except BundleError:
            return None, "malformed_helper"

    def _helper_for_record(self, rec):
        if rec["kind"] != "decision" or HELPER_KEY not in rec["details"]:
            return None, "not_helper"
        try:
            validate_helper_record(rec)
            return copy.deepcopy(rec["details"][HELPER_KEY]), None
        except (BundleError, KeyError, TypeError):
            return None, "malformed_helper"

    def _event(self, action, target=None, reason=None, transaction=None):
        self._dirty = True
        self.state["history"].append({"at": now(), "action": action, "actor": "caller", "reason": reason,
                                      "target": copy.deepcopy(target), "transaction": transaction})

    def _new(self, kind, name):
        require(isinstance(name, str) and name.strip(), "record name required")
        reserved = self.root / ".nb_project_bundle" / "ids"
        reserved.mkdir(exist_ok=True)
        while True:
            self._next_ids[kind] += 1
            try:
                (reserved / ("%s-%03d" % (PREFIXES[kind], self._next_ids[kind]))).mkdir()
                break
            except FileExistsError:
                pass
        return {"kind": kind, "id": "%s-%03d" % (PREFIXES[kind], self._next_ids[kind]),
                "revision": 1, "name": name, "created_at": now(), "locator": None, "role": None,
                "type": None, "sha256": None, "size": None, "inputs": None, "analysis": None,
                "code": [], "method": None, "params": None, "details": {}, "status": "active", "foreign_refs": []}

    def _stage(self, rec, action="register", reason=None, version=None, context_check=True, capture_code=True):
        version = version or self.state["schema_version"]
        validate_record(rec, version)
        require(ref_key(rec) not in self._index, "duplicate record revision")
        def check_ref(ref, kind=None):
            require(isinstance(ref, dict), "exact reference object required; pass refs through the API")
            if ref == self._ref(rec):
                require(kind is None or rec["kind"] == kind, "wrong record kind")
                return rec
            return self._record(ref, kind)
        validate_links(rec, check_ref)
        if rec["kind"] == "figure":
            from .figure_sources import KEY, recognized, normalize
            value = rec["details"].get(KEY)
            if recognized(value):
                normalize(value, self, require, safe_relative)
        if context_check and rec["kind"] in ("analysis", "figure"):
            report = self._context_report(rec)
            require(report["status"] != "inconsistent", "SCOPE_CONFLICT: " + "; ".join(report["issues"]))
        from .results import KEY as RESULT_KEY, validate_result
        if RESULT_KEY in rec["details"]:
            validate_result(self, rec)
        snapshots = {}
        for code in rec["code"] if capture_code else ():
            dest = code["snapshot"]
            if dest and dest not in self._snapshots and not self._internal(dest).exists():
                source = self._resolve(code["locator"])
                require(source is not None and source.is_file() and source.stat().st_size <= 1024 * 1024, "code snapshot source missing or oversized")
                raw = read_bounded(source, 1024 * 1024, "code snapshot source missing, oversized, or changed during capture")
                require(digest_bytes(raw) == code["sha256"], "code changed during capture")
                snapshots[dest] = raw
        rec = copy.deepcopy(rec)
        self.state["records"].append(rec)
        self.state["schema_version"] = version
        self._index_record(rec)
        self._snapshots.update(snapshots)
        ref = self._ref(rec)
        self._event(action, ref, reason)
        return ref

    def _code(self, paths, snapshot=True):
        if paths is None:
            return []
        if isinstance(paths, (str, Path)):
            paths = [paths]
        require(isinstance(paths, (list, tuple)), "code must be path or list of paths")
        entries = []
        for file in paths:
            loc = self._locator(file)
            path = self._resolve(loc)
            require(path is not None and path.is_file(), "declared code file missing")
            require(not snapshot or path.stat().st_size <= 1024 * 1024,
                    "code exceeds 1 MiB snapshot limit; opt out explicitly")
            digest = fingerprint(path)
            relative = ".nb_project_bundle/code/" + digest if snapshot else None
            if snapshot:
                raw = read_bounded(path, 1024 * 1024, "code changed during capture")
                require(digest_bytes(raw) == digest, "code changed during capture")
            entries.append({"locator": loc, "sha256": digest, "snapshot": relative})
        return entries

    def register_data(self, path, role, name=None, hash=None, **details):
        return self._register_data(path, role, name, hash, details)

    def _register_data(self, path, role, name, hash, details, ensure_file=None):
        from .renderer_guard import reserve
        reserve(details)
        from .metadata import reserve as reserve_metadata
        reserve_metadata(details, require)
        from .results import KEY as RESULT_KEY
        require(RESULT_KEY not in details, "use register_result to declare a result")
        require("execution_receipt" not in details, "execution receipt is reserved for run_analysis")
        require(SCIENTIFIC_DECISION_KEY not in details, "scientific decision metadata is reserved")
        require(not ({"comparison_plan", "comparison_assessment"} & set(details)), "comparison metadata is reserved")
        require(ANALYSIS_PROTOCOL_KEY not in details, "analysis protocol metadata is reserved")
        require(isinstance(role, str) and role, "data role required")
        locator = self._locator(path)
        file = self._resolve(locator)
        require(locator["kind"] == "uri" or file is not None and file.exists(), "data path missing")
        rec = self._new("data", name or Path(str(path)).name)
        rec.update(locator=locator, role=role, details=copy.deepcopy(details))
        if hash is None:
            hash = file is not None and file.is_file()
        if ensure_file is not None:
            require(file is not None and file.resolve() == ensure_file, "ensure_data file path changed during capture")
            before = ensure_file.lstat()
            require(stat.S_ISREG(before.st_mode), "ensure_data requires an existing local regular file")
            rec["size"] = before.st_size
            rec["sha256"] = fingerprint(ensure_file)
            require(_file_stat_key(before) == _file_stat_key(ensure_file.lstat()), "FILE_CHANGED: ensure_data capture")
        elif file is not None and file.is_file():
            rec["size"] = file.stat().st_size
            rec["sha256"] = fingerprint(file) if hash else None
        require(not hash or rec["sha256"] is not None, "hashing requires a local regular file")
        rec["details"]["provenance"] = {"file": "captured" if hash else "unknown", "analytical": "declared"}
        return self._stage(rec)

    def find_data(self, path=None, filename=None, historical=False, limit=20, offset=0):
        """Page exact DATA locator matches from loaded metadata."""
        from .presentation import _limits, _page
        _limits(limit, offset)
        require(type(historical) is bool, "historical must be boolean")
        require((path is None) != (filename is None), "choose exactly one path or filename")
        if path is not None:
            require(isinstance(path, (str, Path)) and bool(str(path).strip()), "invalid data path")
            path = str(path)
        else:
            require(isinstance(filename, str) and filename.strip() and "/" not in filename
                    and filename not in (".", ".."), "filename must be a basename")

        def matches(locator):
            kind, value = locator["kind"], locator["value"]
            if path is not None:
                return path == value or kind == "project" and path == str(self.root / value)
            file_path = value
            if kind == "uri":
                file_path = re.sub(r"^[^:]+:(//[^/?#]*)?", "", file_path)
                file_path = re.split(r"[?#]", file_path, maxsplit=1)[0]
            return file_path.rstrip("/").rsplit("/", 1)[-1] == filename

        if historical:
            records = sorted((rec for rec in self.state["records"] if rec["kind"] == "data"), key=ref_key)
        else:
            records = (rec for rec in self._latest("data") if rec["status"] == "active")
        report = _page([rec for rec in records if matches(rec["locator"])], limit, offset)
        report["items"] = [{"ref": self._ref(rec), "locator": copy.deepcopy(rec["locator"]),
                            "role": rec["role"], "name": rec["name"], "status": rec["status"]}
                           for rec in report["items"]]
        return report

    def ensure_data(self, path, role, name=None, **details):
        """Register a plain local file with a digest, or strictly verify an exact retry."""
        from .metadata import BINDINGS_KEY, KEY as METADATA_KEY
        from .results import KEY as RESULT_KEY
        from .renderer_guard import KEY as RENDERER_KEY
        typed_details = {METADATA_KEY, BINDINGS_KEY, RESULT_KEY, RENDERER_KEY}
        flags = {"hash", "provenance", "scope", "design", "design_ref", "input_mode", "preservation", "artifact_role"}
        require(isinstance(path, (str, Path)) and bool(str(path).strip()), "ensure_data requires a local file path")
        require(isinstance(role, str) and role and role != METADATA_KEY, "ensure_data requires an ordinary DATA role")
        require(not (typed_details | flags) & details.keys(), "ensure_data does not accept typed declarations or hashing/provenance flags")
        validate_values(details)

        locator = self._locator(path)
        require(locator["kind"] != "uri", "ensure_data requires a local regular file")
        file = self.root / locator["value"]
        supplied = Path(os.path.abspath(self.root / Path(path).expanduser()))
        require(supplied == file, "ensure_data requires the real file path; symbolic-link aliases are unsupported")
        require(file.is_file(), "ensure_data requires an existing local regular file")
        resolved = self._resolve(locator)
        require(resolved is not None, "ensure_data cannot resolve the local file in this imported project")
        require(resolved.resolve() == file, "ensure_data cannot use a binding that points to a different path")
        name = file.name if name is None else name
        require(isinstance(name, str) and name.strip(), "record name required")

        candidates = []
        for record_id in self._roles.get(role, ()):
            rec = self._latest_index[record_id]
            if rec["locator"] == locator:
                candidates.append(rec)
            elif locator_key(rec["locator"]) in self.state["bindings"]:
                if self._resolve(rec["locator"], lexical=True).resolve() == file:
                    raise BundleError("ensure_data cannot use the destination of a different DATA binding")
        require(len(candidates) <= 1, "ensure_data has ambiguous active DATA matches for this file and role")
        if not candidates:
            require(not any(rec["kind"] == "data" and rec["role"] == role and rec["locator"] == locator
                            for rec in self.state["records"]),
                    "ensure_data found only historical or inactive DATA matches for this file and role")
            return self._register_data(file, role, name, True, details, ensure_file=file)

        rec = candidates[0]
        require(not typed_details & rec["details"].keys() and not {"scope", "design", "input_mode", "preservation"} & rec.keys()
                and not rec["code"] and not rec["foreign_refs"]
                and all(rec[field] is None for field in ("type", "inputs", "analysis", "method", "params")),
                "ensure_data can only retry plain DATA declarations")
        require(rec["sha256"] is not None, "MISSING_DIGEST: ensure_data requires a captured baseline")
        require(rec["size"] is not None, "MISSING_SIZE: ensure_data requires a captured baseline")
        declaration = {**details, "provenance": {"file": "captured", "analytical": "declared"}}
        require(rec["name"] == name and canonical(_data_declaration(rec["details"])) == canonical(_data_declaration(declaration)),
                "ensure_data declaration conflict: name, details or provenance differ")
        self._verify_file(rec, ensure_file=file)
        return self._ref(rec)

    def register_metadata(self, path, category, key_columns, *, authority, reason, ref=None,
                          links=None, required_columns=None, units=None, name=None, delimiter=","):
        """Capture a bounded CSV/TSV metadata table as a typed DATA revision."""
        from .metadata import register
        return register(self, path, category, key_columns, authority=authority, reason=reason,
                        ref=ref, links=links, required_columns=required_columns, units=units,
                        name=name, delimiter=delimiter)

    def get_metadata(self, ref, limit=20, offset=0):
        from .metadata import get
        return get(self, ref, limit, offset)

    def bind_metadata(self, ref, metadata_refs, reason):
        from .metadata import bind
        return bind(self, ref, metadata_refs, reason)

    def metadata_view(self, ref):
        from .metadata import public_view
        return public_view(self, ref)

    def check_metadata(self, ref, required_categories=None):
        from .metadata import check
        return check(self, ref, required_categories)

    def register_analysis(self, name, inputs, code=None, method=None, params=None, snapshot_code=True,
                          design_ref=_DEFAULT, input_mode="separate", helper_refs=None, **details):
        from .renderer_guard import reserve
        reserve(details)
        require("execution_receipt" not in details, "execution receipt is reserved for run_analysis")
        require(SCIENTIFIC_DECISION_KEY not in details, "scientific decision metadata is reserved")
        require(not ({"comparison_plan", "comparison_assessment"} & set(details)), "comparison metadata is reserved")
        require(ANALYSIS_PROTOCOL_KEY not in details, "analysis protocol metadata is reserved")
        require(HELPER_KEY not in details and "bl_helper_refs" not in details, "helper metadata is reserved")
        rec = self._new("analysis", name)
        require(inputs is None or isinstance(inputs, list), "inputs must be list or None")
        rec.update(inputs=None if inputs is None else [self._ref(self._record(x, "data")) for x in inputs],
                   code=self._code(code, snapshot_code), method=method, params=copy.deepcopy(params), details=copy.deepcopy(details))
        rec["details"]["provenance"] = {"file": "unknown", "analytical": "declared"}
        if helper_refs is not None:
            require(isinstance(helper_refs, list) and len(helper_refs) <= 100, "helper_refs must be an array of at most 100 references")
            refs = [self._ref(self._record(value, "decision")) for value in helper_refs]
            require(len({ref_key(value) for value in refs}) == len(refs), "duplicate helper reference")
            for value in refs:
                descriptor, issue = self._helper_for_record(self._record(value, "decision"))
                require(descriptor is not None, "helper_refs require usable exact helper decisions: " + str(issue))
            rec["details"]["bl_helper_refs"] = refs
        rec["design"] = self._select_design(design_ref)
        rec["input_mode"] = input_mode
        return self._stage(rec, version=CONTEXT_VERSION)

    def _figure_record(self, path, type, analysis=None, name=None, inputs=None, code=None, method=None, params=None,
                        snapshot_code=True, design_ref=_DEFAULT, input_mode=_DEFAULT, figure_sources=_DEFAULT, **details):
        from .renderer_guard import reserve
        reserve(details)
        require(not ({"preservation", "artifact_role"} & set(details)), "reserved preservation metadata")
        require("execution_receipt" not in details, "execution receipt is reserved for run_analysis")
        require(SCIENTIFIC_DECISION_KEY not in details, "scientific decision metadata is reserved")
        require(not ({"comparison_plan", "comparison_assessment"} & set(details)), "comparison metadata is reserved")
        require(ANALYSIS_PROTOCOL_KEY not in details, "analysis protocol metadata is reserved")
        locator = self._locator(path)
        file = self._resolve(locator)
        require(file is not None and file.is_file(), "figure must be an existing regular file")
        if analysis is not None:
            require(all(x is None for x in (inputs, code, method, params)) and design_ref is _DEFAULT and input_mode is _DEFAULT, "do not override inherited analysis fields")
        rec = self._new("figure", name or file.stem)
        rec.update(locator=locator, type=type, size=file.stat().st_size, sha256=fingerprint(file),
                   analysis=self._ref(self._record(analysis, "analysis")) if analysis is not None else None,
                   inputs=None if inputs is None else [self._ref(self._record(x, "data")) for x in inputs],
                   code=self._code(code, snapshot_code), method=method, params=copy.deepcopy(params), details=copy.deepcopy(details))
        if figure_sources is not _DEFAULT and figure_sources is not None:
            from .figure_sources import KEY, normalize
            rec["details"][KEY] = normalize(figure_sources, self, require, safe_relative)
        rec["details"]["format"] = file.suffix.lstrip(".").lower()
        rec["details"]["provenance"] = {"file": "captured", "analytical": "declared" if analysis or inputs or code else "unknown"}
        if analysis is None:
            rec["design"] = self._select_design(design_ref)
            rec["input_mode"] = "separate" if input_mode is _DEFAULT else input_mode
        return rec

    def register_figure(self, path, type, *args, **context):
        from .renderer_guard import refuse_direct
        refuse_direct(self)
        return self._stage(self._figure_record(path, type, *args, **context), version=CONTEXT_VERSION)

    def figure_policy(self):
        """Return the staged project figure policy; absent means unrestricted."""
        return self.state["project"].get("figure_policy", "unrestricted")

    def require_approved_figures(self, reason):
        """Stage enable-only ordinary API enforcement; save explicitly to persist."""
        from .renderer_guard import POLICY
        require(isinstance(reason, str) and reason.strip(), "figure policy reason required")
        if self.figure_policy() != POLICY:
            self.state["project"]["figure_policy"] = POLICY
            self.state["schema_version"] = CONTEXT_VERSION
            self._event("require_approved_figures", reason=reason)
        return POLICY

    def render_figure(self, renderer, *, data=None, plot_args=None, panels=None, analysis=None,
                      name=None, format="png", width=6, height=4, dpi=300):
        from .renderer_guard import render_figure
        return render_figure(self, renderer, data=data, plot_args=plot_args, panels=panels,
                             analysis=analysis, name=name, format=format, width=width, height=height, dpi=dpi)

    def _select_design(self, ref):
        if ref is _DEFAULT:
            ref = self.state["project"].get("design")
        return self._ref(self._record(ref, "design")) if ref is not None else None

    def _context_report(self, rec):
        """Check only exact declared metadata; no payloads or default reinterpretation."""
        if rec["kind"] == "figure" and rec["analysis"]:
            rec = self._record(rec["analysis"], "analysis")
        issues, unknown = [], []
        design_ref = rec.get("design")
        if design_ref is None:
            return {"status": "unknown", "issues": [], "unknown": ["design"]}
        design = self._record(design_ref, "design")["details"]
        inputs = [rec] if rec["kind"] == "data" else [self._record(x, "data") for x in rec["inputs"] or []]
        if not inputs:
            unknown.append("inputs")
        mode = rec.get("input_mode", "separate" if len(inputs) <= 1 else "unknown")
        if mode == "unknown":
            unknown.append("input_mode")
        scope_unknown = False
        union = set()
        for data in inputs:
            label = data["id"] + "@" + str(data["revision"])
            scope = data.get("scope") or {}
            condition = None
            if data.get("design"):
                condition = self._record(data["design"], "design")["details"]["condition"]
            if condition is None:
                unknown.append(label + " condition")
                scope_unknown = True
                continue
            if condition != design["condition"]:
                issues.append(label + " condition differs")
                continue
            values = scope.get("condition_values")
            if values is None:
                unknown.append(label + " condition_values")
                scope_unknown = True
                continue
            values = set(values)
            union.update(values)
            if not values <= set(design["levels"]):
                issues.append(label + " undeclared levels")
            if mode == "separate" and not set(design["selected_levels"]) <= values:
                issues.append(label + " selected levels absent")
        if mode in ("combined", "unknown") and inputs and not scope_unknown and not set(design["selected_levels"]) <= union:
            issues.append("combined selected levels absent")
        return {"status": "inconsistent" if issues else "unknown" if unknown else "consistent", "issues": issues, "unknown": unknown}

    def check_context(self, ref):
        rec = self._record(ref)
        require(rec["kind"] in ("data", "analysis", "figure"), "context requires data, analysis or figure")
        return self._context_report(rec)

    def resolve_figure(self, ref, *, verify):
        require(verify == "sha256", "verify='sha256' required")
        rec = self._record(ref, "figure")
        require(rec["status"] == "active", "INACTIVE")
        try:
            path, actual = self._verify_file(rec)
        except BundleError as exc:
            note = "preserved copy unavailable or changed" if rec.get("preservation") else "no preserved copy recorded"
            raise BundleError(str(exc) + "; " + note) from exc
        view = self.get_figure(ref)
        view.path, view.available, view.availability_checked = path, True, True
        view.verification = {"file_integrity": "match", "baseline_sha256": rec["sha256"], "observed_sha256": actual}
        return view

    def save_figure(self, source, type=None, ref=None, **context):
        """Copy an already saved figure; never execute plotting or copy DATA."""
        from .renderer_guard import refuse_direct
        refuse_direct(self)
        require(not ({"preservation", "artifact_role", "source"} & set(context)), "reserved preservation metadata")
        source_locator = self._locator(source)
        source_path = self._resolve(source_locator)
        require(source_path is not None and source_path.is_file(), "source must be an existing regular file")
        original = copy.deepcopy(self._record(ref, "figure")) if ref is not None else None
        if original is not None:
            require(not context, "revise saved context with update_record before saving a new copy")
        require(type is not None or original is not None, "figure type required")
        digest = fingerprint(source_path)
        base = self._internal(".nb_project_bundle/outputs")
        base.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="figure-", dir=base))
        dest = folder / source_path.name
        try:
            with source_path.open("rb") as inp, dest.open("xb") as out:
                shutil.copyfileobj(inp, out, length=1024 * 1024)
            require(fingerprint(dest) == digest and fingerprint(source_path) == digest, "source changed during copy")
            preservation = {"artifact_role": "preserved_copy", "source": source_locator}
            if original is None:
                # Build through ordinary registration, then attach reserved captured facts.
                rec = self._figure_record(dest, type, **context)
                rec["preservation"] = preservation
                return self._stage(rec, "save_figure", version=CONTEXT_VERSION)
            rec = original
            from .presentation import KEY as PRESENTATION_KEY
            rec["details"].pop(PRESENTATION_KEY, None)
            rec["details"]["format"] = dest.suffix.lstrip(".").lower()
            rec.update(revision=self._latest_index[rec["id"]]["revision"] + 1, created_at=now(),
                       locator=self._locator(dest), sha256=digest, size=dest.stat().st_size,
                       type=type or rec["type"], preservation=preservation)
            return self._stage(rec, "save_figure", version=CONTEXT_VERSION)
        except BaseException:
            shutil.rmtree(folder)
            raise

    def _verify_file(self, rec, max_bytes=None, ensure_file=None):
        label = rec["id"] + "@" + str(rec["revision"])
        def fail(code):
            raise BundleError(code + ": " + label)
        path = self._resolve(rec["locator"])
        if path is None:
            fail("UNRESOLVED")
        try:
            if ensure_file is not None:
                if path.resolve() != ensure_file:
                    fail("FILE_CHANGED")
                path = ensure_file
            stat_file = path.stat if ensure_file is None else path.lstat
            before = stat_file()
        except FileNotFoundError:
            fail("MISSING_FILE")
        except OSError:
            fail("UNUSABLE_FILE")
        if not stat.S_ISREG(before.st_mode):
            fail("UNUSABLE_FILE")
        if rec["size"] is not None and before.st_size != rec["size"]:
            fail("SIZE_MISMATCH")
        if max_bytes is not None and before.st_size > max_bytes:
            fail("MEMBERSHIP_EVIDENCE")
        if rec["sha256"] is None:
            fail("MISSING_DIGEST")
        try:
            actual = fingerprint(path)
            after = stat_file()
        except OSError:
            fail("UNUSABLE_FILE")
        if _file_stat_key(before) != _file_stat_key(after):
            fail("FILE_CHANGED")
        if actual != rec["sha256"]:
            fail("DIGEST_MISMATCH")
        return path, actual

    def _membership_report(self, rec, scope, check_membership):
        from .scope import validate_report, same_value
        label = rec["id"] + "@" + str(rec["revision"])
        def evidence_require(condition, detail):
            require(condition, "MEMBERSHIP_EVIDENCE: " + label + " " + detail)
        ev = scope["membership_evidence"]
        evidence_require(ev["status"] == "verification_recorded", "no recorded verification")
        report_rec = self._record(ev["report_ref"], "data")
        path, expected = self._verify_file(report_rec, MAX_JSON)
        # Check the bytes actually parsed as well as the streamed integrity result.
        raw = path.read_bytes()
        evidence_require(digest_bytes(raw) == expected, "report changed while reading")
        report = parse_json(raw)
        validate_report(report, evidence_require)
        membership_ref = rec["details"].get("membership")
        evidence_require(membership_ref is not None and membership_ref == report["membership_ref"], "membership binding mismatch")
        member = self._record(membership_ref, "data")
        evidence_require(rec["sha256"] is not None and report["subject_sha256"] == rec["sha256"], "subject binding mismatch")
        evidence_require(member["sha256"] is not None and report["membership_sha256"] == member["sha256"], "membership digest mismatch")
        evidence_require(report["result"] == "match", "comparison did not match")
        if report["checker"]["analysis_ref"] is not None:
            self._record(report["checker"]["analysis_ref"], "analysis")
        if check_membership:
            self._verify_file(member)
        checked = []
        for key, value in report.get("observed_scope", {}).items():
            if scope[key] is not None:
                require(same_value(key, scope[key], value), "SCOPE_CONFLICT: " + label + " " + key)
                checked.append(key)
        return sorted(checked)

    def set_data_scope(self, ref, scope, reason, design_ref=None):
        from .scope import normalize_scope
        require(isinstance(reason, str) and reason.strip(), "scope reason required")
        rec = copy.deepcopy(self._record(ref, "data"))
        scope = normalize_scope(scope, require)
        design_ref = self._ref(self._record(design_ref, "design")) if design_ref is not None else None
        if scope["membership_evidence"]["status"] == "verification_recorded":
            self._membership_report(rec, scope, False)
        rec.update(revision=self._latest_index[rec["id"]]["revision"] + 1,
                   created_at=now(), scope=scope, design=design_ref)
        return self._stage(rec, "set_data_scope", reason, version=CONTEXT_VERSION if self.state["schema_version"] == CONTEXT_VERSION else SCOPE_VERSION)

    def resolve_data(self, ref=None, purpose=None, *, verify, expected_scope=None, require_membership=False):
        from .scope import validate_expected, same_value
        require(verify == "sha256", "SELECTOR: explicit verify='sha256' required")
        require(type(require_membership) is bool, "SELECTOR: require_membership must be boolean")
        require((ref is not None) + (purpose is not None) == 1, "SELECTOR: exactly one ref or purpose required")
        if expected_scope is not None:
            validate_expected(expected_scope, require)
        if purpose is not None:
            require(isinstance(purpose, str) and purpose in self.state["current"], "NO_CURRENT: no selected dataset for purpose")
            ref = self.state["current"][purpose]
        try:
            rec = self._record(ref, "data")
        except BundleError as exc:
            raise BundleError("SELECTOR: " + str(exc)) from exc
        label = rec["id"] + "@" + str(rec["revision"])
        require(rec["status"] == "active", "INACTIVE: " + label)
        scope = rec.get("scope")
        for key, value in (expected_scope or {}).items():
            require(scope is not None and scope[key] is not None, "SCOPE_UNKNOWN: " + label + " " + key)
            require(same_value(key, scope[key], value), "SCOPE_CONFLICT: " + label + " " + key)
        if scope and scope["condition_values"] is not None and rec.get("design") is not None:
            design = self.get_design(rec["design"])
            values = set(scope["condition_values"])
            require(set(design["selected_levels"]) <= values <= set(design["levels"]), "SCOPE_CONFLICT: " + label + " condition_values")
        if require_membership:
            require(scope is not None and scope["membership_evidence"]["status"] == "verification_recorded", "MEMBERSHIP_EVIDENCE: " + label)
        path, actual = self._verify_file(rec)
        membership = scope["membership_evidence"]["status"] if scope else "unknown"
        checked = []
        if require_membership:
            require(scope is not None, "MEMBERSHIP_EVIDENCE: " + label)
            checked = self._membership_report(rec, scope, True)
            membership = "verified_against_recorded_evidence"
        elif membership == "verification_recorded":
            membership = "verification_recorded_not_rechecked"
        view = self.get_data(ref=self._ref(rec))
        view.available = True
        view.availability_checked = True
        view.verification = {"checked_at": now(), "baseline_sha256": rec["sha256"], "observed_sha256": actual,
                             "file_integrity": "match", "scope_basis": scope["evidence"]["basis"] if scope else "unknown",
                             "required_scope": "match" if expected_scope is not None else "not_requested",
                             "membership": membership, "verified_scope_fields": checked}
        return view

    def get_raw_dir(self):
        return self._resolve(self.state["project"]["raw_dir"])

    def get_metadata_path(self):
        return self._resolve(self.state["project"]["metadata"])

    def get_output_dir(self, kind):
        require(isinstance(kind, str) and re.fullmatch(r"[A-Za-z0-9_-]+", kind), "simple output kind required")
        return self._internal("results/" + kind)

    def _latest(self, kind=None):
        return [rec for key, rec in sorted(self._latest_index.items()) if kind is None or rec["kind"] == kind]

    def _view(self, rec, check_files=False):
        require(type(check_files) is bool, "check_files must be boolean")
        view = copy.deepcopy(rec)
        path = self._resolve(rec["locator"])
        view.update(ref=self._ref(rec), path=path, available=(path is not None and path.exists()) if check_files else None,
                    availability_checked=check_files, unsaved=self.unsaved)
        return SimpleNamespace(**view)

    def get_data(self, ref=None, role=None, purpose=None, check_files=False):
        require(sum(x is not None for x in (ref, role, purpose)) == 1, "choose exactly one data selector")
        if purpose is not None:
            require(purpose in self.state["current"], "no current dataset for purpose")
            ref = self.state["current"][purpose]
        if ref is None:
            matches = [self._latest_index[key] for key in self._roles.get(role, ())]
            require(len(matches) == 1, "missing or ambiguous data role")
            rec = matches[0]
        else:
            rec = self._record(ref, "data")
        view = self._view(rec, check_files)
        view.design_ref = copy.deepcopy(rec.get("design"))
        view.design = self.get_design(view.design_ref) if view.design_ref else None
        view.scope = copy.deepcopy(rec.get("scope"))
        from .results import describe_result
        view.result = describe_result(self, rec)
        return view

    def _figure_selector(self, ref=None, asset_id=None, path=None, revision=None):
        require(sum(x is not None for x in (ref, asset_id, path)) == 1, "choose one figure selector")
        require(revision is None or type(revision) is int and revision > 0, "invalid revision")
        if ref is not None:
            if isinstance(ref, str) and re.fullmatch(r"FIG-\d{3,}", ref):
                if revision is not None:
                    return self._record(ref + "@" + str(revision), "figure")
                matches = [rec for (key, rev), rec in self._index.items() if key == ref]
            else:
                rec = self._record(ref, "figure")
                require(revision is None or revision == rec["revision"], "conflicting revision")
                return rec
        elif asset_id is not None:
            from .figure_sources import KEY, recognized
            require(isinstance(asset_id, str) and asset_id.strip(), "invalid asset_id")
            matches = [rec for rec in self.state["records"] if rec["kind"] == "figure" and recognized(rec["details"].get(KEY)) and rec["details"][KEY].get("asset_id") == asset_id]
        else:
            require(isinstance(path, (str, Path)) and bool(str(path)), "invalid figure path")
            value = str(path)
            matches = []
            for rec in self.state["records"]:
                if rec["kind"] != "figure":
                    continue
                loc = rec["locator"]
                candidates = [loc["value"]]
                if loc["kind"] == "project":
                    candidates.append(str(self.root / loc["value"]))
                if value in candidates:
                    matches.append(rec)
        if revision is not None:
            matches = [rec for rec in matches if rec["revision"] == revision]
        require(len(matches) == 1, "missing or ambiguous figure selector; use an exact reference")
        return matches[0]

    def get_figure(self, ref=None, check_files=False, *, asset_id=None, path=None, revision=None, compact=False):
        require(type(compact) is bool, "compact must be boolean")
        rec = self._figure_selector(ref, asset_id, path, revision)
        view = self._view(rec, check_files)
        source = self._record(rec["analysis"], "analysis") if rec["analysis"] else rec
        for key in ("inputs", "code", "method", "params"):
            setattr(view, key, copy.deepcopy(source[key]))
        view.design_ref = copy.deepcopy(source.get("design"))
        view.design = self.get_design(view.design_ref) if view.design_ref else None
        view.input_mode = copy.deepcopy(source.get("input_mode"))
        view.analysis_details = copy.deepcopy(source["details"])
        # Analysis context has no figure file; its generic null file marker is not a figure gap.
        if isinstance(view.analysis_details.get("provenance"), dict):
            view.analysis_details["provenance"].pop("file", None)
        view.provenance = {"figure_file": _provenance_label(rec, "file", ("captured",)),
                           "analytical": _provenance_label(source, "analytical", ("declared",)),
                           "execution": "unknown"}
        view.evidence = _record_evidence(source)
        view.unknown = list(view.evidence["missing"])
        view.input_availability = [{"ref": x, "available": self.get_data(ref=x, check_files=check_files).available} for x in view.inputs or []]
        view.code_availability = []
        for code in view.code:
            snapshot = code["snapshot"]
            file = self._resolve({"kind": "project", "value": snapshot}) if snapshot else self._resolve(code["locator"])
            view.code_availability.append({"reference": copy.deepcopy(code), "path": file,
                                          "available": bool(snapshot in self._snapshots or file is not None and file.is_file()) if check_files else None})
        from .figure_sources import describe, compact as compact_report
        view.figure_sources = describe(self, rec, check_files, require, safe_relative)
        view.analytical_inputs = copy.deepcopy(view.inputs)
        view.rendering_inputs = copy.deepcopy(view.figure_sources["rendering_inputs"])
        view.rendering_relationship = view.figure_sources["relationship"]
        view.generating_code = copy.deepcopy(view.figure_sources["code"])
        view.dependencies = copy.deepcopy(view.figure_sources["dependency_details"])
        view.asset_id = view.figure_sources["asset_id"]
        return compact_report(view, canonical) if compact else view

    def read_figure_source(self, ref=None, *, asset_id=None, path=None, revision=None, code_ref=None):
        rec = self._figure_selector(ref, asset_id, path, revision)
        from .figure_sources import describe
        sources = describe(self, rec, False, require, safe_relative)
        require(not sources["contradictions"], "invalid figure_sources: " + "; ".join(sources["contradictions"]))
        source = sources["code"]
        candidates = sources["code_candidates"]
        if code_ref is not None:
            from .figure_sources import normalize
            selected = normalize({"generating_code": code_ref}, self, require, safe_relative)["generating_code"]
            allowed = candidates + ([source] if source else [])
            matches = [item for item in allowed if all(item["selector"][key] == selected[key] for key in ("record", "index", "sha256"))]
            require(bool(matches), "SOURCE_UNKNOWN: code selection does not belong to figure")
            source = matches[0]
        elif source is None:
            require(len(candidates) == 1, "SOURCE_UNKNOWN: select exact code when absent or ambiguous")
            source = candidates[0]
        require(source is not None, "SOURCE_UNKNOWN: generating code not declared")
        selector = source["selector"]
        require(selector["sha256"] is not None, "SOURCE_DIGEST_UNKNOWN")
        entry = self._record(selector["record"])["code"][selector["index"]]
        snapshot = entry["snapshot"]
        if snapshot in self._snapshots:
            content = self._snapshots[snapshot]
        else:
            locator = {"kind": "project", "value": snapshot} if snapshot else entry["locator"]
            file = self._resolve(locator)
            require(file is not None and file.is_file(), "SOURCE_MISSING: recorded source unavailable")
            require(file.stat().st_size <= 1024 * 1024, "SOURCE_OVERSIZED: source exceeds 1 MiB")
            with file.open("rb") as stream:
                content = stream.read(1024 * 1024 + 1)
        require(len(content) <= 1024 * 1024, "SOURCE_OVERSIZED: source exceeds 1 MiB")
        require(digest_bytes(content) == selector["sha256"], "SOURCE_DIGEST_MISMATCH")
        return {"content": bytes(content), "sha256": selector["sha256"], "code_ref": copy.deepcopy(selector),
                "snapshot": snapshot, "integrity": "match", "execution": "unknown", "execution_evidence": "not_captured"}

    def find_figures(self, query=None, type=None, limit=None, offset=0):
        require(limit is None or isinstance(limit, int) and not isinstance(limit, bool) and 1 <= limit <= 20, "limit must be an integer from 1 to 20")
        require(isinstance(offset, int) and not isinstance(offset, bool) and offset >= 0, "offset must be a nonnegative integer")
        require(limit is not None or offset == 0, "offset requires limit")
        tokens = (query or "").casefold().split()
        matches = []
        for rec in self._latest("figure"):
            if rec["status"] != "active" or type is not None and rec["type"] != type:
                continue
            if tokens:
                from .figure_sources import KEY, recognized
                sources = rec['details'].get(KEY)
                fields = [rec["name"], rec["type"], rec["details"].get("description"), rec['locator']['value'],
                          sources.get('asset_id') if recognized(sources) else None]
                if rec["analysis"] is not None:
                    analysis = self._record(rec["analysis"], "analysis")
                    fields.extend((analysis["name"], analysis["details"].get("description")))
                haystack = " ".join(value for value in fields if isinstance(value, str)).casefold()
                if not all(t in haystack for t in tokens):
                    continue
            matches.append(rec)
        if limit is None:
            return [self.get_figure(self._ref(rec)) for rec in matches]

        from .related_work import _clip

        items, position, text_clipped = [], offset, False
        while position < len(matches) and len(items) < limit:
            rec = matches[position]
            name, name_clipped = _clip(rec["name"], 128)
            figure_type, type_clipped = _clip(rec["type"], 64)
            item = {"ref": self._ref(rec), "name": name, "type": figure_type,
                    "analysis_ref": copy.deepcopy(rec["analysis"])}
            trial = {"items": items + [item], "matched": len(matches), "returned": len(items) + 1,
                     "offset": offset, "next_offset": position + 1 if position + 1 < len(matches) else None,
                     "omitted": len(matches) - len(items) - 1, "truncated": False}
            if len(canonical(trial)) > 4096:
                text_clipped = True
                if items:
                    break
                position += 1
                continue
            items.append(item)
            text_clipped = text_clipped or name_clipped or type_clipped
            position += 1
        report = {"items": items, "matched": len(matches), "returned": len(items), "offset": offset,
                  "next_offset": position if position < len(matches) else None,
                  "omitted": len(matches) - len(items),
                  "truncated": bool(text_clipped or len(matches) - len(items))}
        require(len(canonical(report)) <= 4096, "compact figure report exceeds byte limit")
        return report

    def find(self, query=None, limit=5):
        """Startup brief without a query; with one, the best matching data, script and params in one bounded answer."""
        from .lookup import find
        return find(self, query, limit)

    def set_current(self, ref, purpose, reason):
        require(not self.state["project"]["authorities"], "current selection governed by external authority")
        require(isinstance(purpose, str) and purpose.strip() and isinstance(reason, str) and reason.strip(), "purpose and reason required")
        rec = self._record(ref, "data")
        require(rec["status"] == "active", "current data must be active")
        self.state["current"][purpose] = self._ref(rec)
        self._purposes = sorted(self.state["current"])
        self._event("set_current", self._ref(rec), reason)
        return self._ref(rec)

    def update_record(self, ref, changes, reason):
        from .presentation import KEY as PRESENTATION_KEY, presentation_only_change
        require(isinstance(changes, dict) and isinstance(reason, str) and reason.strip(), "changes and reason required")
        rec = copy.deepcopy(self._record(ref))
        require(HELPER_KEY not in changes.get("details", {}), "use register_helper to create or revise helpers")
        if HELPER_KEY in rec["details"]:
            require(set(changes) == {"status"}, "typed helpers allow lifecycle status correction only")
        from .metadata import BINDINGS_KEY, KEY as METADATA_KEY, is_metadata
        if is_metadata(rec):
            require(set(changes) <= {"name", "status"}, "typed metadata tables allow name/status corrections only")
        if BINDINGS_KEY in rec["details"]:
            require("details" not in changes, "metadata bindings are dedicated-writer only")
        require(METADATA_KEY not in changes.get("details", {}) and BINDINGS_KEY not in changes.get("details", {}),
                "metadata descriptors/bindings are dedicated-writer only")
        from .renderer_guard import guard_update as guard_renderer_update
        guard_renderer_update(self, rec, changes)
        require(not ({"comparison_plan", "comparison_assessment"} & set(rec["details"])), "comparison revisions use dedicated writers")
        require(not ({"comparison_plan", "comparison_assessment"} & set(changes.get("details", {}))), "comparison metadata is reserved")
        require("execution_receipt" not in rec["details"], "execution runs are runner-managed")
        require(not ("details" in changes and isinstance(changes["details"], dict) and SCIENTIFIC_DECISION_KEY in changes["details"]),
                "scientific decision metadata is writer-managed")
        require(not ("details" in changes and isinstance(changes["details"], dict) and ANALYSIS_PROTOCOL_KEY in changes["details"]),
                "analysis protocol metadata is writer-managed")
        if rec["kind"] == "decision" and SCIENTIFIC_DECISION_KEY in rec["details"]:
            require(set(changes) == {"status"}, "typed scientific decisions allow lifecycle status correction only")
        require(ANALYSIS_PROTOCOL_KEY not in rec["details"], "use register_protocol to revise analysis protocols")
        from .results import guard_update
        guard_update(rec, changes)
        require(rec["kind"] != "design", "use set_design to revise experimental design")
        allowed = {"name", "status", "details", "method", "params", "inputs", "code", "foreign_refs", "path", "design_ref", "input_mode", "analysis", "figure_sources"}
        require(set(changes) <= allowed, "protected or unknown correction field")
        presentation_only = presentation_only_change(rec, changes)
        if rec.get("scope", {}).get("membership_evidence", {}).get("status") == "verification_recorded":
            require(not ({"path", "details"} & set(changes)) or presentation_only,
                    "clear membership evidence through set_data_scope before changing subject/bindings")
        require(not ({"preservation", "artifact_role", "execution_receipt"} & set(changes.get("details", {}))), "reserved metadata")
        if rec.get("preservation"):
            require("path" not in changes, "use save_figure to revise preserved bytes")
        if {"design_ref", "input_mode"} & set(changes):
            require(rec["kind"] in ("analysis", "figure"), "use set_data_scope for DATA design")
        if "analysis" in changes:
            require(not ({"inputs", "code", "method", "params", "design_ref", "input_mode"} & set(changes)), "do not override inherited analysis context")
        if rec["kind"] == "figure" and rec["analysis"] is not None:
            require(not ({"inputs", "code", "method", "params", "design_ref", "input_mode"} & set(changes)), "linked figure inherits analysis context")
        if changes.get("inputs") is not None:
            require(isinstance(changes["inputs"], list), "inputs must be list or None")
            changes = dict(changes, inputs=[self._ref(self._record(x, "data")) for x in changes["inputs"]])
        if "design_ref" in changes:
            rec["design"] = self._select_design(changes["design_ref"])
        if "analysis" in changes:
            require(rec["kind"] == "figure" and changes["analysis"] is not None, "exact figure analysis required")
            rec["analysis"] = self._ref(self._record(changes["analysis"], "analysis"))
            rec.pop("design", None)
            rec.pop("input_mode", None)
            rec.update(inputs=None, code=[], method=None, params=None)
        if "path" in changes:
            require(rec["kind"] in ("data", "figure"), "path correction requires file record")
            loc = self._locator(changes["path"])
            file = self._resolve(loc)
            require(file is not None and file.is_file(), "new revision file missing")
            rec.update(locator=loc, sha256=fingerprint(file), size=file.stat().st_size)
        rec.update(copy.deepcopy({k: v for k, v in changes.items() if k not in ("path", "design_ref", "analysis", "figure_sources")}))
        if "path" in changes:
            rec["details"].pop(PRESENTATION_KEY, None)
        if "figure_sources" in changes:
            require(rec["kind"] == "figure", "figure_sources requires a figure")
            from .figure_sources import KEY, normalize
            if changes["figure_sources"] is None:
                rec["details"].pop(KEY, None)
            else:
                rec["details"][KEY] = normalize(changes["figure_sources"], self, require, safe_relative)
        rec["revision"] = self._latest_index[rec["id"]]["revision"] + 1
        rec["created_at"] = now()
        # Lifecycle-only helper edits preserve existing snapshots, including imported bindings.
        return self._stage(rec, "update_record", reason, version=CONTEXT_VERSION if {"design_ref", "input_mode", "analysis"} & set(changes) else None,
                           context_check=bool({"inputs", "design_ref", "input_mode", "analysis"} & set(changes)),
                           capture_code=not presentation_only and HELPER_KEY not in rec["details"])

    def set_context(self, changes):
        allowed = {"purpose", "next_task", "questions", "authorities", "raw_dir", "metadata"}
        require(isinstance(changes, dict) and set(changes) <= allowed, "unknown/protected context field")
        project = copy.deepcopy(self.state["project"])
        for key, value in changes.items():
            project[key] = self._locator(value) if key in ("raw_dir", "metadata") and value is not None else copy.deepcopy(value)
        validate_values(project)
        for key in ("purpose", "next_task"):
            require(project[key] is None or isinstance(project[key], str), "invalid project text")
        for key in ("questions", "authorities"):
            require(isinstance(project[key], list), "project arrays required")
        for key in ("raw_dir", "metadata"):
            if project[key] is not None:
                validate_locator(project[key])
        if project != self.state["project"]:
            self.state["project"] = project
            self._event("set_context")

    def set_next_task(self, text, refs=None):
        """Stage task text with optional citations to exact local records."""
        self.set_context({"next_task": self._next_task_text(text, refs)})

    def _next_task_text(self, text, refs):
        require(isinstance(text, str) and text.strip(), "next task text required")
        try:
            text.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise BundleError("next task text must be valid UTF-8") from exc
        require("\0" not in text, "next task text must not contain NUL")
        require(not _task_citation_lines(text), "pass task citations through refs")
        refs = [] if refs is None else refs
        require(isinstance(refs, list) and len(refs) <= _TASK_REF_LIMIT, "refs must be a list of at most eight exact local references")
        mentions = []
        for ref in refs:
            if isinstance(ref, str):
                parts = _task_ref_parts(ref)
                require(parts is not None, "exact local reference required")
                ref = {"project_id": self.state["project"]["id"], "id": parts[0], "revision": parts[1]}
            record = self._record(ref)
            mention = f'{record["id"]}@{record["revision"]}'
            require(_task_ref_parts(mention) is not None, "exact local reference required")
            mentions.append(mention)
        if mentions:
            text += "\nRefs: " + ", ".join(mentions)
        return text

    def record_decision(self, text, reason, targets):
        require(isinstance(reason, str) and reason.strip() and isinstance(targets, list), "reason/targets required")
        rec = self._new("decision", text)
        rec["details"] = {"reason": reason, "targets": [self._ref(self._record(x)) for x in targets], "approval": "not_authenticated"}
        return self._stage(rec, "record_decision", reason)

    def register_helper(self, name, *, language, purpose, contract, source=None, package=None, version=None,
                        function=None, tags=None, ref=None, snapshot_code=True, reason=None):
        """Register an inert, versioned helper card; this never imports or runs code."""
        descriptor = self._helper_descriptor(language=language, purpose=purpose, contract=contract,
                                             tags=[] if tags is None else tags, source=source,
                                             package=package, version=version, function=function)
        if ref is None:
            rec = self._new("decision", name)
        else:
            old = self._record(ref, "decision")
            prior, issue = self._helper_for_record(old)
            require(prior is not None, "can only revise a usable helper: " + str(issue))
            require(old["revision"] == self._latest_index[old["id"]]["revision"], "helper revision must be current")
            rec = copy.deepcopy(old); rec["revision"] += 1; rec["created_at"] = now()
        rec["name"] = name
        rec["code"] = self._code(source, snapshot_code) if source else []
        require(not source or 1 <= len(rec["code"]) <= 20, "source helper requires 1..20 source files")
        rec["details"] = {"reason": reason or "registered reusable implementation choice", "targets": [],
                          "approval": "not_authenticated", HELPER_KEY: descriptor}
        return self._stage(rec, "register_helper", rec["details"]["reason"])

    def get_helper(self, ref, verify="none"):
        rec = self._record(ref, "decision"); descriptor, issue = self._helper_for_record(rec)
        require(descriptor is not None, "unavailable helper: " + str(issue))
        require(verify in ("none", "sha256", "snapshot", "identity"), "verify must be none, sha256, snapshot or identity")
        verification = {"requested": verify, "status": "not_checked", "files": []}
        if verify in ("sha256", "snapshot") and descriptor["location"]["kind"] == "source":
            files = []
            for code in rec["code"]:
                locator = code["locator"] if verify == "sha256" else ({"kind": "project", "value": code["snapshot"]} if code["snapshot"] else None)
                path = self._resolve(locator) if locator else None
                try:
                    status = "not_retained" if locator is None else ("missing" if path is None or not path.is_file() else ("match" if fingerprint(path) == code["sha256"] else "mismatch"))
                except OSError:
                    status = "unreadable"
                files.append({"locator": copy.deepcopy(locator), "path": str(path) if path is not None else None,
                              "sha256": code["sha256"], "status": status})
            status = "fail" if any(x["status"] in ("missing", "mismatch") for x in files) else ("unknown" if any(x["status"] in ("unreadable", "not_retained") for x in files) else "pass")
            verification = {"requested": verify, "status": status, "files": files,
                            "basis": "current_source" if verify == "sha256" else "retained_snapshot"}
        elif verify in ("sha256", "snapshot"):
            verification = {"requested": verify, "status": "unavailable", "files": [], "note": "package source bytes are not inspected"}
        elif verify == "identity":
            if descriptor["location"]["kind"] != "package" or descriptor["language"] != "Python":
                verification = {"requested": verify, "status": "unknown", "files": [], "note": "no native package metadata check for this helper"}
            else:
                from importlib import metadata
                try:
                    actual = metadata.version(descriptor["location"]["package"])
                    verification = {"requested": verify, "status": "qualified_match" if actual == descriptor["location"]["version"] else "mismatch", "files": [], "declared_version": descriptor["location"]["version"], "installed_version": actual, "note": "installed metadata only; source bytes and executed code are unverified"}
                except metadata.PackageNotFoundError:
                    verification = {"requested": verify, "status": "missing", "files": [], "note": "package metadata unavailable; nothing was imported"}
        return {"ref": self._ref(rec), "name": rec["name"], "record_status": rec["status"], "descriptor": copy.deepcopy(descriptor),
                "code": copy.deepcopy(rec["code"]), "verification": verification,
                "foreign_refs": copy.deepcopy(rec["foreign_refs"]), "approval": "not_authenticated", "execution": "unknown"}

    def _helper_cards(self, state, query, language, limit, source_project, token):
        """Search already-loaded metadata only; source code is deliberately not read."""
        from .related_work import _clip
        tokens = query.casefold().split()
        latest = {}
        for rec in state["records"]:
            if rec["kind"] == "decision" and (rec["id"] not in latest or rec["revision"] > latest[rec["id"]]["revision"]):
                latest[rec["id"]] = rec
        records = [latest[key] for key in sorted(latest)]
        inspected = matched = invalid = 0; cards = []
        # A temporary read-only facade preserves the existing descriptor validator.
        for rec in records[:100]:
            descriptor, issue = self._helper_for_record(rec)
            if issue == "not_helper":
                continue
            inspected += 1
            if descriptor is None:
                invalid += 1; continue
            if rec["status"] != "active" or language is not None and descriptor["language"] != language:
                continue
            text = " ".join([rec["name"], descriptor["purpose"], *descriptor["tags"]]).casefold()
            if all(word in text for word in tokens):
                matched += 1
                if len(cards) < limit:
                    fields = {"name": rec["name"], "purpose": descriptor["purpose"], "entry_point": descriptor["location"]["function"]}
                    shortened = [key for key, value in fields.items() if len(value.encode("utf-8")) > 256]
                    cards.append({"ref": {"project_id": state["project"]["id"], "id": rec["id"], "revision": rec["revision"]},
                                  **{key: _clip(value, 256)[0] for key, value in fields.items()}, "language": descriptor["language"],
                                  "location_kind": descriptor["location"]["kind"], "shortened_fields": shortened,
                                  "source_project": copy.deepcopy(source_project), "snapshot": copy.deepcopy(token)})
        return cards, {"scanned_latest_records": min(100, len(records)), "scanned_latest_helpers": inspected, "scan_limit": 100,
                       "matched": matched, "returned": len(cards), "invalid": invalid,
                       "incomplete": len(records) > 100 or matched > len(cards),
                       "scope": "first 100 latest DEC records in this ledger; metadata only"}

    def _foreign_helper_state(self, source):
        root = Path(source).expanduser().resolve()
        path = root / STATE_PATH
        require(path.is_file() and not path.is_symlink() and path.parent.resolve() == root / ".nb_project_bundle", "foreign project registry missing or unsafe")
        raw = read_bounded(path, MAX_JSON, "foreign registry exceeds 20 MiB limit or changed during capture")
        return root, validate_state(parse_json(raw)), digest_bytes(raw)

    def find_helpers(self, query, language=None, limit=5, sources=None):
        require(isinstance(query, str) and query.strip() and len(query.encode("utf-8")) <= 256, "query must be nonempty text up to 256 bytes")
        require(language is None or language in ("Python", "R"), "language must be Python or R")
        require(type(limit) is int and 1 <= limit <= 20, "limit must be 1..20")
        require(sources is None or isinstance(sources, (list, tuple)), "sources must be project roots")
        if sources is None:
            identity = {"id": self.state["project"]["id"], "name": self.state["project"]["name"], "location": str(self.root), "current": True, "unsaved": self.unsaved}
            token = {"revision": self.state["state_revision"], "sha256": self._loaded_digest or digest_bytes(canonical(self.state)), "imported": self.state["imported"]}
            cards, coverage = self._helper_cards(self.state, query, language, limit, identity, token)
            for card in cards:
                card.pop("source_project"); card.pop("snapshot")
            report = {"query": query, "helpers": cards, "registry_revision": self.state["state_revision"], "coverage": coverage, "unsaved": self.unsaved}
            while len(canonical(report)) > 16 * 1024 and cards:
                cards.pop(); report["coverage"].update(returned=len(cards), incomplete=True)
            return report
        raw_sources = [] if sources is None else list(sources)
        require(len(raw_sources) <= 7, "at most 8 projects including the current project")
        current_loc = str(self.root)
        current_identity = {"id": self.state["project"]["id"], "name": self.state["project"]["name"], "location": current_loc, "current": True, "unsaved": self.unsaved}
        current_token = {"revision": self.state["state_revision"], "sha256": self._loaded_digest or digest_bytes(canonical(self.state)), "imported": self.state["imported"]}
        cards, coverage = self._helper_cards(self.state, query, language, limit, current_identity, current_token)
        source_reports = [{"source_project": current_identity, "snapshot": current_token, "coverage": coverage, "status": "ok"}]
        seen_paths = {self.root}; identities = {self.state["project"]["id"]: current_token["sha256"]}; conflicts = set()
        for source in raw_sources:
            try:
                candidate_root = Path(source).expanduser().resolve()
                if candidate_root in seen_paths:
                    source_reports.append({"source": str(candidate_root), "status": "duplicate_path", "coverage": {"incomplete": True}}); continue
                root, state, sha = self._foreign_helper_state(candidate_root)
                if root in seen_paths:
                    source_reports.append({"source": str(root), "status": "duplicate_path", "coverage": {"incomplete": True}}); continue
                seen_paths.add(root)
                identity = {"id": state["project"]["id"], "name": state["project"]["name"], "location": str(root), "current": False, "unsaved": False}
                token = {"revision": state["state_revision"], "sha256": sha, "imported": state["imported"]}
                if identity["id"] in conflicts or identity["id"] in identities and identities[identity["id"]] != sha:
                    cards[:] = [card for card in cards if card["source_project"]["id"] != identity["id"]]
                    conflicts.add(identity["id"])
                    for prior in source_reports:
                        if prior.get("source_project", {}).get("id") == identity["id"]:
                            prior["status"] = "conflicting_project_id"; prior["coverage"]["incomplete"] = True
                    source_reports.append({"source_project": identity, "snapshot": token, "status": "conflicting_project_id", "coverage": {"incomplete": True}}); continue
                identities[identity["id"]] = sha
                found, foreign_coverage = self._helper_cards(state, query, language, limit, identity, token)
                cards.extend(found); source_reports.append({"source_project": identity, "snapshot": token, "coverage": foreign_coverage, "status": "ok"})
            except (BundleError, OSError, ValueError) as exc:
                source_reports.append({"source": str(source), "status": "unavailable", "error": str(exc), "coverage": {"incomplete": True}})
        report = {"query": query, "helpers": cards, "registry_revision": self.state["state_revision"], "coverage": coverage,
                  "sources": source_reports, "unsaved": self.unsaved}
        while len(canonical(report)) > 32 * 1024 and cards:
            cards.pop(); report["coverage"]["incomplete"] = True
        require(len(canonical(report)) <= 32 * 1024, "cross-project helper report exceeds 32 KiB; select fewer/shorter sources")
        def refresh_coverage():
            for source_report in source_reports:
                identity = source_report.get("source_project")
                if identity is not None:
                    actual = sum(card["source_project"]["id"] == identity["id"] and card["source_project"]["location"] == identity["location"] for card in cards)
                    prior_returned = source_report["coverage"].get("returned", actual)
                    source_report["coverage"]["returned"] = actual
                    if actual < prior_returned:
                        source_report["coverage"]["incomplete"] = True
            if any(source_report["status"] != "ok" or source_report["coverage"].get("incomplete") for source_report in source_reports):
                report["coverage"]["incomplete"] = True
        refresh_coverage()
        while len(canonical(report)) > 32 * 1024 and cards:
            cards.pop(); report["coverage"]["incomplete"] = True; refresh_coverage()
        require(len(canonical(report)) <= 32 * 1024, "cross-project helper report exceeds 32 KiB; select fewer/shorter sources")
        return report

    def register_helper_from(self, candidate):
        """Deliberately retain one exact foreign helper card without touching its project."""
        require(isinstance(candidate, dict) and {"ref", "source_project", "snapshot"} <= set(candidate), "foreign helper candidate required")
        source = candidate["source_project"]
        require(isinstance(source, dict) and source.get("current") is False and isinstance(source.get("location"), str), "candidate must be a foreign helper")
        ref, token = candidate["ref"], candidate["snapshot"]
        require(isinstance(ref, dict) and set(ref) == {"project_id", "id", "revision"}, "invalid candidate reference")
        require(isinstance(token, dict) and set(token) == {"revision", "sha256", "imported"}, "invalid candidate snapshot")
        root, state, sha = self._foreign_helper_state(source["location"])
        require(state["project"]["id"] == ref["project_id"] == source.get("id") and sha == token["sha256"] and state["state_revision"] == token["revision"] and state["imported"] == token["imported"], "source registry changed; refresh candidate")
        index = {(r["id"], r["revision"]): r for r in state["records"]}
        foreign = index.get((ref["id"], ref["revision"]))
        require(foreign is not None, "selected helper revision missing")
        descriptor, issue = self._helper_for_record(foreign); require(descriptor is not None and foreign["status"] == "active", "selected helper unavailable: " + str(issue))
        origin = {"kind": "helper_origin", "version": HELPER_ORIGIN_VERSION, "relationship": "derived_from", "ref": copy.deepcopy(ref),
                  "source_registry": copy.deepcopy(token), "provenance": "untrusted_imported_claim" if state["imported"] or any(isinstance(x, dict) and x.get("provenance") == "untrusted_imported_claim" for x in foreign["foreign_refs"]) else "declared"}
        _validate_helper_origin(origin)
        for local in self._latest("decision"):
            local_descriptor, _ = self._helper_for_record(local)
            if origin in local["foreign_refs"]:
                same_code = [entry["sha256"] for entry in local["code"]] == list(dict.fromkeys(entry["sha256"] for entry in foreign["code"]))
                if local_descriptor == descriptor and same_code and local["status"] == "active":
                    return self._ref(local)
                raise BundleError("conflicting local helper pin for this foreign origin")
        captured = {}; code = []; seen_digests = set()
        if descriptor["location"]["kind"] == "source":
            facade = ProjectBundle(root, state, sha)
            for entry in foreign["code"]:
                require(entry["snapshot"], "foreign source helper lacks retained snapshot")
                path = facade._resolve({"kind": "project", "value": entry["snapshot"]})
                require(path is not None and path.is_file(), "foreign helper snapshot missing or unsafe")
                raw = read_bounded(path, 1024 * 1024, "foreign helper snapshot oversized or changed during capture")
                require(digest_bytes(raw) == entry["sha256"], "foreign helper snapshot drift")
                dest = ".nb_project_bundle/code/" + entry["sha256"]
                captured[dest] = raw
                if entry["sha256"] not in seen_digests:
                    code.append({"locator": {"kind": "project", "value": dest}, "sha256": entry["sha256"], "snapshot": dest})
                    seen_digests.add(entry["sha256"])
        _, fresh_state, fresh_sha = self._foreign_helper_state(source["location"])
        require(fresh_sha == sha and fresh_state["project"]["id"] == ref["project_id"] and fresh_state["state_revision"] == token["revision"], "source registry changed during adoption")
        rec = self._new("decision", foreign["name"]); rec["code"] = code
        rec["details"] = {"reason": "deliberately adopted exact foreign helper", "targets": [], "approval": "not_authenticated", HELPER_KEY: copy.deepcopy(descriptor)}
        rec["foreign_refs"] = [origin]
        before = copy.deepcopy(self._snapshots)
        try:
            self._snapshots.update(captured)
            return self._stage(rec, "register_helper_from", rec["details"]["reason"], capture_code=True)
        except BaseException:
            self._snapshots = before
            raise

    def record_scientific_decision(self, text, reason, subjects, scientific_status, supporting=None, contradictory=None, ref=None):
        require(isinstance(text, str) and text.strip() and isinstance(reason, str) and reason.strip(),
                "decision text and reason required")
        descriptor = self._scientific_descriptor(subjects, scientific_status, supporting, contradictory)
        if ref is None:
            rec = self._new("decision", text)
        else:
            old = self._record(ref, "decision")
            require(HELPER_KEY not in old["details"], "cannot convert helper to scientific decision")
            require(not ({"comparison_plan", "comparison_assessment"} & set(old["details"])), "cannot convert comparison to scientific decision")
            require(old["revision"] == self._latest_index[old["id"]]["revision"], "scientific decision revision must be current")
            require(ANALYSIS_PROTOCOL_KEY not in old["details"], "cannot convert analysis protocol to scientific decision")
            prior, issue = self._scientific_decision_for_record(old)
            require(issue in (None, "legacy_untyped_decision"), "cannot revise unsupported or malformed scientific decision")
            if prior is not None:
                old_identities = [(x["ref"], x.get("cluster_id")) for x in prior["subjects"]]
                new_identities = [(x["ref"], x.get("cluster_id")) for x in descriptor["subjects"]]
                require(old_identities == new_identities, "scientific decision subjects are immutable")
            rec = copy.deepcopy(old)
            rec["revision"] = old["revision"] + 1
            rec["created_at"] = now()
        rec["name"] = text
        rec["details"] = copy.deepcopy(rec["details"])
        rec["details"].update({"reason": reason,
                               "text": text,
                               "targets": [copy.deepcopy(x["ref"]) for x in descriptor["subjects"]],
                               "approval": "not_authenticated",
                               SCIENTIFIC_DECISION_KEY: descriptor})
        return self._stage(rec, "record_scientific_decision", reason)

    def get_decision(self, ref):
        rec = self._record(ref, "decision")
        if HELPER_KEY in rec["details"]:
            _, helper_issue = self._helper_for_record(rec)
            return {"ref": self._ref(rec), "text": rec["name"], "reason": copy.deepcopy(rec["details"].get("reason")),
                    "targets": [], "record_status": rec["status"], "scientific": None,
                    "approval": "not_applicable", "unknown": ["helper_not_scientific_decision"] + ([helper_issue] if helper_issue else []),
                    "imported_claim": "untrusted_imported_claim" if self.state["imported"] else None}
        scientific, issue = self._scientific_decision_for_record(rec)
        unknown = [] if issue is None else [issue]
        if self.state["imported"]:
            unknown.append("untrusted_imported_claim")
        return {"ref": self._ref(rec), "text": rec["name"], "reason": copy.deepcopy(rec["details"].get("reason")),
                "targets": copy.deepcopy(rec["details"].get("targets", [])), "record_status": rec["status"],
                "scientific": scientific, "approval": "not_applicable" if {ANALYSIS_PROTOCOL_KEY, "comparison_plan", "comparison_assessment"} & set(rec["details"]) else "not_authenticated", "unknown": unknown,
                "imported_claim": "untrusted_imported_claim" if self.state["imported"] else None}

    def register_protocol(self, name, steps, reason, ref=None):
        from .protocol import register_protocol
        return register_protocol(self, name, steps, reason, ref)

    def get_protocol(self, ref):
        from .protocol import get_protocol
        return get_protocol(self, ref)

    def compare_protocol(self, ref, executions, approval_ref=None):
        from .protocol import compare_protocol
        return compare_protocol(self, ref, executions, approval_ref)

    def compare_sample_ids(self, expected_ids, observed_ids):
        """Read-only exact comparison of explicitly supplied sample/library IDs."""
        from .sample_ids import compare_sample_ids
        return compare_sample_ids(expected_ids, observed_ids)

    def rebind_external(self, ref, path, reason):
        require(isinstance(reason, str) and reason.strip(), "rebind reason required")
        rec = self._record(ref)
        require(rec["locator"] is not None and rec["locator"]["kind"] != "project", "only external locator may be rebound")
        file = Path(path).expanduser().resolve()
        require(file.is_file(), "rebind target missing")
        strict_figure = self.figure_policy() == "approved_renderers_v1" and rec["kind"] == "figure"
        if strict_figure:
            from .renderer_guard import MESSAGE
            require(rec["sha256"] is not None and rec["size"] is not None
                    and file.stat().st_size == rec["size"], MESSAGE + "; replacement needs matching recorded digest and size")
        if rec["sha256"]:
            require(fingerprint(file) == rec["sha256"],
                    MESSAGE + "; replacement digest mismatch" if strict_figure else "rebind digest mismatch")
        self.state["bindings"][locator_key(rec["locator"])] = str(file)
        self._event("rebind_external", self._ref(rec), reason)

    def set_design(self, condition, levels, selected_levels=None, reference_level=None, replicate=None,
                   selection_reason=None, metadata=None, context=None):
        """Stage a scientist-selected design revision; never subset data."""
        details = {"condition": condition, "levels": copy.deepcopy(levels),
                   "selected_levels": copy.deepcopy(levels if selected_levels is None else selected_levels),
                   "reference_level": reference_level, "replicate": replicate, "selection_reason": selection_reason,
                   "evidence_source": "scientist-declared", "metadata_check": None,
                   "context": copy.deepcopy([] if context is None else context)}
        validate_design(details, require)
        details["context"] = [self._ref(self._record(ref)) for ref in details["context"]]
        if metadata is not None:
            report = check_metadata(details, metadata, require)
            require(report["valid"], "metadata does not verify the declared design: " + str(report))
            details.update(evidence_source="metadata-verified", metadata_check=report)
        rec = self._new("design", "Experimental design")
        rec.update(id="DES-001", revision=self._latest_index.get("DES-001", {}).get("revision", 0) + 1, details=details)
        version = DESIGN_VERSION if self.state["schema_version"] == VERSION else self.state["schema_version"]
        ref = self._stage(rec, "set_design", selection_reason, version=version)
        self.state["project"]["design"] = copy.deepcopy(ref)
        return ref

    def get_design(self, ref=None):
        ref = self.state["project"].get("design") if ref is None else ref
        if ref is None:
            return None
        rec = self._record(ref, "design")
        return dict(copy.deepcopy(rec["details"]), ref=self._ref(rec))

    def get_condition(self):
        design = self.get_design()
        return design["condition"] if design else None

    def get_levels(self):
        design = self.get_design()
        return design["levels"] if design else None

    def get_selected_levels(self):
        design = self.get_design()
        return design["selected_levels"] if design else None

    def get_reference_level(self):
        design = self.get_design()
        return design["reference_level"] if design else None

    def get_replicate(self):
        design = self.get_design()
        return design["replicate"] if design else None

    def check_design_metadata(self, metadata, ref=None):
        design = self.get_design(ref)
        require(design is not None, "experimental design is not configured")
        return check_metadata(design, metadata, require)

    def get_design_summary(self):
        return compact_design(self.get_design())

    def get_analysis(self, ref):
        rec = self._record(ref, "analysis")
        view = self._view(rec)
        view.design_ref = copy.deepcopy(rec.get("design"))
        view.design = self.get_design(view.design_ref) if view.design_ref else None
        view.evidence = _record_evidence(rec)
        return view

    def summary(self):
        return {"project": copy.deepcopy(self.state["project"]), "state_revision": self.state["state_revision"],
                "unsaved": self.unsaved, "records": len(self.state["records"]), "current": copy.deepcopy(self.state["current"]),
                "next_task": self.state["project"]["next_task"], "design": self.get_design(),
                "counts": {kind: self._kind_counts[kind] for kind in ("data", "analysis", "figure")},
                "evidence": _execution_evidence()}

    def summary_text(self, purpose=None):
        from . import __version__

        inspection = (f"\nPackage version: {__version__}"
                      f"\nRegistry revision: {self.state['state_revision']}"
                      f"\nUnsaved changes: {'yes' if self.unsaved else 'no'}")
        counts = {kind: self._kind_counts[kind] for kind in ("data", "analysis", "figure")}
        evidence_text = "\nRegistration does not capture execution; inspect explicit run receipts."
        if purpose is None:
            return summary_text(self.state["project"], self.get_design(), counts) + inspection + evidence_text
        status = self.status(purpose=purpose)
        return ("BioDataLedger: " + status["project"]["name"] + "\nPurpose: " + status["purpose"]
                + "\n" + json.dumps(status.get("dataset"), ensure_ascii=False, indent=2) + inspection + evidence_text)


    def __repr__(self):
        from .presentation import project_overview
        return project_overview(self)

    def help(self):
        """Print common project inspection commands."""
        from .presentation import project_help
        print(project_help(self))

    def recent_figures(self, limit=3, structured=False):
        """Show the latest active figure records by UTC registration time."""
        from .presentation import recent_figures, recent_figure_lines
        require(type(limit) is int and 1 <= limit <= 20, "limit must be 1 to 20")
        require(type(structured) is bool, "structured must be boolean")
        report = recent_figures(self, limit)
        if structured:
            return report
        print("\n".join(["Recent figures by registration (UTC)", *recent_figure_lines(report),
                         "File availability not checked."]))

    def check(self, hashes=False):
        validate_state(self.state)
        report = []
        for rec in self.state["records"]:
            entries = []
            if rec["locator"] is not None:
                entries.append((rec["locator"], rec["sha256"], "file"))
            for code in rec["code"]:
                loc = {"kind": "project", "value": code["snapshot"]} if code["snapshot"] else code["locator"]
                entries.append((loc, code["sha256"], "code"))
            for loc, expected, role in entries:
                file = self._resolve(loc)
                status = "missing" if file is None or not file.exists() else "available"
                if loc["value"] in self._snapshots:
                    status = "staged"
                if hashes and file is not None and file.is_file() and expected:
                    status = "match" if fingerprint(file) == expected else "stale"
                report.append({"ref": self._ref(rec), "role": role, "locator": copy.deepcopy(loc),
                               "status": status, "fingerprint": "known" if expected else "unknown"})
        return report

    def resume(self):
        """Read the recorded task and its optional exact local citations from memory."""
        project = self.state["project"]
        task = project["next_task"]
        if task is not None and not task.strip():
            task = None
        lines = _task_citation_lines(task) if task is not None else []
        citations, omitted = [], 0
        citations_status = "uninterpreted" if lines else "absent"
        if len(lines) == 1:
            mentions = list(dict.fromkeys(token.strip(" \t") for token in lines[0].split(",")))
            keys = [_task_ref_parts(mention) for mention in mentions]
            if all(keys):
                citations_status = "interpreted"
                omitted = max(0, len(keys) - _TASK_REF_LIMIT)
                for mention, key in zip(mentions[:_TASK_REF_LIMIT], keys):
                    record = self._index.get(key)
                    citations.append({"mention": mention, "status": "found" if record is not None else "missing",
                                      "ref": self._ref(record) if record is not None else None})
        return {"project": {"id": project["id"], "name": project["name"]}, "purpose": project["purpose"],
                "next_task": task, "status": "recorded_task" if task is not None else "no_recorded_task",
                "registry_revision": self.state["state_revision"], "unsaved": self.unsaved,
                "citations_status": citations_status, "citations": citations, "citations_omitted": omitted}

    def status(self, compact=True, purpose=None, check_files=False):
        """Bounded metadata by default; availability checks are explicit."""
        require(compact is True, "use summary()/check() for detailed output")
        require(type(check_files) is bool, "check_files must be boolean")
        require(purpose is None or isinstance(purpose, str) and purpose.strip(), "purpose must be nonempty")
        clipped = False
        def text(value, limit):
            nonlocal clipped
            if value is None:
                return None
            clipped = clipped or len(value) > limit
            return value[:limit]
        def reference(ref):
            nonlocal clipped
            if len(ref["id"]) > 64:
                clipped = True
                return None
            return copy.deepcopy(ref)
        pointers = self.state["current"]
        purposes = self._purposes if purpose is None else ([purpose] if purpose in pointers else [])
        current = [{"purpose": text(key, 64), "ref": reference(pointers[key])} for key in purposes[:5]]
        missing, found, candidates = [], None, []
        if check_files:
            seen = set()
            records = [self._record(pointers[key], "data") for key in purposes]
            records += self._latest() if purpose is None else []
            for record in records:
                locators = [(record["locator"], "file")] if record["locator"] is not None else []
                locators += [({"kind": "project", "value": code["snapshot"]} if code["snapshot"] else code["locator"], "code") for code in record["code"]]
                for locator, role in locators:
                    key = locator_key(locator)
                    if key not in seen:
                        seen.add(key)
                        candidates.append((locator, role, self._ref(record)))
            found = 0
            for locator, role, ref in candidates[:100]:
                path = self._resolve(locator)
                if path is None or not path.exists():
                    found += 1
                    if len(missing) < 5:
                        missing.append({"ref": reference(ref), "role": role, "reason": "unresolved" if path is None else "missing"})
        from . import __version__

        result = {"package_version": __version__,
                  "project": {"id": self.state["project"]["id"], "name": text(self.state["project"]["name"], 80)},
                  "registry_revision": self.state["state_revision"], "current": current,
                  "active_question": None, "next_task": text(self.state["project"]["next_task"], 160),
                  "missing": {"checked": min(100, len(candidates)), "unchecked": max(0, len(candidates) - 100) if check_files else None,
                              "found": found, "items": missing}, "unsaved": self.unsaved,
                  "truncated": {"current": len(purposes) - len(current), "missing": found - len(missing) if check_files else 0, "text": False},
                  "counts": {kind: self._kind_counts[kind] for kind in ("data", "analysis", "figure")}, "availability_checked": check_files,
                  "evidence": _execution_evidence()}
        if purpose is not None:
            result.update(purpose=text(purpose, 64), dataset=None)
            if purpose in pointers:
                rec = self._record(pointers[purpose], "data")
                design_ref = rec.get("design")
                design = compact_design(self.get_design(design_ref)) if design_ref else None
                clipped = clipped or bool(design and design["truncated"])
                scope = None
                if "scope" in rec:
                    scope = {}
                    for key in ("condition_values", "assignment_inclusion"):
                        values = rec["scope"][key]
                        clipped = clipped or bool(values and len(values) > 5)
                        scope[key] = None if values is None else [text(x, 64) for x in values[:5]]
                    for key in ("observation_unit", "assay", "layer"):
                        scope[key] = text(rec["scope"][key], 64)
                    scope["evidence"] = rec["scope"]["evidence"]["basis"]
                    scope["membership_evidence"] = rec["scope"]["membership_evidence"]["status"]
                result["dataset"] = {"ref": reference(self._ref(rec)), "design_ref": reference(design_ref) if design_ref else None,
                                     "design": design, "scope": scope, "file_integrity": "not_checked"}
        result["truncated"]["text"] = clipped
        while len(canonical(result)) > 4096:
            if result["current"]:
                result["current"].pop()
                result["truncated"]["current"] += 1
            elif result["missing"]["items"]:
                result["missing"]["items"].pop()
                result["truncated"]["missing"] += 1
            elif result.get("dataset") is not None:
                result["dataset"] = None
                result["truncated"]["dataset"] = True
            else:
                raise BundleError("compact status exceeds its byte budget")
        return result

    def save(self, *, next_task=None, refs=None):
        """Commit pending edits, optionally staging a task with exact local citations."""
        require(next_task is not None or refs is None, "refs require next_task")
        if next_task is not None:
            self.set_next_task(next_task, refs)
        if not self._dirty:
            return {"state_revision": self._loaded_revision, "transaction": self.state["last_transaction"]}
        require(sys.platform != "win32", "Windows writes not qualified; use a tested local macOS runtime")
        folder = self.root / ".nb_project_bundle"
        lock = folder / "write.lock"
        deadline = time.monotonic() + 5
        while True:
            try:
                lock.mkdir()
                break
            except FileExistsError as exc:
                if time.monotonic() > deadline:
                    raise BundleError("writer lock held; inspect/recover deliberately") from exc
                time.sleep(0.05)
        try:
            (lock / "owner.json").write_bytes(canonical({"pid": os.getpid(), "host": socket.gethostname(), "at": now()}))
            raw = read_bounded(self.root / STATE_PATH, MAX_JSON, "state exceeds 20 MiB or changed while saving")
            # Matching bytes under the lock retain the revision validated on open.
            if not self.unsaved:
                return {"state_revision": self._loaded_revision, "transaction": self.state["last_transaction"]}
            if digest_bytes(raw) == self._loaded_digest:
                trial = copy.deepcopy(self.state)
            else:
                trial = self._rebase(validate_state(parse_json(raw)))
            trial["state_revision"] += 1
            trial["last_transaction"] = str(uuid.uuid4())
            for event in trial["history"]:
                if event["transaction"] is None:
                    event["transaction"] = trial["last_transaction"]
            serialized = _state_bytes(trial)
            for relative, content in self._snapshots.items():
                file = self._internal(relative)
                file.parent.mkdir(exist_ok=True)
                try:
                    with file.open("xb") as output:
                        output.write(content)
                        output.flush()
                        os.fsync(output.fileno())
                except FileExistsError:
                    require(fingerprint(file) == digest_bytes(content), "snapshot conflict")
            new_digest = _atomic_state_bytes(self.root / STATE_PATH, serialized)
            self.state = trial
            self._loaded_digest = new_digest
            self._loaded_revision = trial["state_revision"]
            self._dirty = False
            self._reindex()
            self._mark_base()
            self._snapshots.clear()
            return {"state_revision": trial["state_revision"], "transaction": trial["last_transaction"]}
        finally:
            owner = lock / "owner.json"
            if owner.exists():
                owner.unlink()
            lock.rmdir()

    def register_result(self, source, analysis_ref, ref=None, embedding=None, copy=False, hash=False,
                        observation_unit=_DEFAULT):
        from .results import register_result
        return register_result(self, source, analysis_ref, ref, embedding, copy, hash, observation_unit)

    def check_result(self, ref):
        from .results import check_result
        return check_result(self, ref)

    def run_analysis(self, analysis_ref, entry_point, outputs=[], seeds=None, verify_inputs=True, verify_code=True):
        from .execution import run_analysis
        return run_analysis(self, analysis_ref, entry_point, outputs, seeds, verify_inputs, verify_code)

    def checkpoint(self, step, objects=None, next_task=None, refs=None):
        from .checkpoint import checkpoint
        return checkpoint(self, step, objects, next_task, refs)

    def restore(self, namespace, *, checkpoint_id=None):
        """Restore the latest saved object of each name, or the objects saved together at one checkpoint."""
        from .checkpoint import restore
        return restore(self, namespace, checkpoint_id)

    def get_execution(self, ref):
        from .execution import get_execution
        return get_execution(self, ref)

    def execution_summary(self, ref):
        from .execution import execution_summary
        return execution_summary(self, ref)

    def dependencies(self, ref, direction, depth=1, limit=20):
        return self._lineage.query(self, ref, direction, depth, limit)

    def export_graph(self, ref=None, direction="upstream", depth=3, limit=100, format="dot", filters=None, offset=0,
                     style="detailed", lineage_roots=None):
        """Return bounded recorded graph metadata as DOT or a structured report."""
        from .graph import export_graph
        return export_graph(self, ref, direction, depth, limit, format, filters, offset, style, lineage_roots)

    def view(self, path=None, open_browser=True, limit=5000, preview_refs=None):
        """Write a private, read-only browser snapshot of loaded project metadata."""
        from .viewer import export_view
        return export_view(self, path, open_browser, limit, preview_refs)

    def related_work(self, input_ref=None, query=None, limit=5):
        from .related_work import related_work
        return related_work(self, input_ref, query, limit)

    def set_presentation(self, ref, *, primary_topic, description, generated_on, topics=_DEFAULT,
                         questions=_DEFAULT, uses=_DEFAULT, title=_DEFAULT, subtitle=_DEFAULT, reason):
        """Stage a presentation revision without changing the registered artifact."""
        from .presentation import set_presentation
        return set_presentation(self, ref, primary_topic=primary_topic, description=description,
                                generated_on=generated_on, topics=topics, questions=questions, uses=uses,
                                title=title, subtitle=subtitle, reason=reason)

    def output_name(self, ref):
        """Derive a filename from the recorded presentation and exact reference."""
        from .presentation import output_name
        return output_name(self, ref)

    def find_outputs(self, topic=None, question=None, query=None, kind=None, document_id=None,
                     limit=20, offset=0, historical=False):
        """Find retained outputs by recorded presentation metadata."""
        from .presentation import find_outputs
        return find_outputs(self, topic, question, query, kind, document_id, limit, offset, historical)

    def resolve_named_output(self, topic, description):
        """Verify one active latest DATA selected by exact presentation labels."""
        from .presentation import resolve_named_output
        return resolve_named_output(self, topic, description)

    def inspect_handoff(self, input_ref, output_ref):
        """Verify two exact DATA records and report recorded handoff evidence."""
        from .handoff import inspect_handoff
        return inspect_handoff(self, input_ref, output_ref)

    def get_info(self, ref, limit=20, offset=0):
        """Inspect exact recorded sources and immediate outputs without file checks."""
        from .presentation import get_info
        return get_info(self, ref, limit, offset)

    def export_named_output(self, ref, destination_dir):
        """Copy one exact output after verifying its bytes against the registered digest."""
        from .presentation import export_named_output
        return export_named_output(self, ref, destination_dir)

    def register_comparison_plan(self, name, mode, original, intended, criteria, reason, ref=None):
        from .comparison import register_comparison_plan
        return register_comparison_plan(self, name, mode, original, intended, criteria, reason, ref)

    def record_comparison_assessment(self, plan_ref, candidate, observations, reason, ref=None):
        from .comparison import record_comparison_assessment
        return record_comparison_assessment(self, plan_ref, candidate, observations, reason, ref)

    def get_comparison(self, ref, scientific_acceptance_ref=None):
        from .comparison import get_comparison
        return get_comparison(self, ref, scientific_acceptance_ref)

    def execution_history(self, analysis_ref=None, protocol_ref=None, limit=10, offset=0):
        from .chronology import execution_history
        return execution_history(self, analysis_ref, protocol_ref, limit, offset)

    def execution_history_summary(self, analysis_ref=None, protocol_ref=None, limit=10, offset=0):
        from .chronology import execution_history_summary
        return execution_history_summary(self, analysis_ref=analysis_ref, protocol_ref=protocol_ref, limit=limit, offset=offset)

    def timeline(self, view="registration", order="oldest", limit=10, cursor=None):
        from .chronology import timeline
        return timeline(self, view, order, limit, cursor)

    def timeline_summary(self, view="registration", order="oldest", limit=10, cursor=None):
        from .chronology import timeline_summary
        return timeline_summary(self.timeline(view, order, limit, cursor))

    def save_and_confirm(self, *, next_task=None, refs=None):
        """Commit all pending edits; a clean call reports no_changes, not freshness."""
        previous = self._loaded_revision
        if next_task is None and refs is None:
            result = self.save()
        else:
            result = self.save(next_task=next_task, refs=refs)
        written = result["state_revision"] != previous
        return {"status": "persisted" if written else "no_changes",
                "scope": "all_pending_changes",
                "previous_committed_revision": previous,
                "committed_revision": result["state_revision"],
                "transaction_id": result["transaction"],
                "registry_written": written}

    def preview_export(self, mode, include=None, exclude=None, redact=None):
        from .archives import preview_export
        return preview_export(self, mode, include, exclude, redact)

    def export_zip(self, plan, path):
        from .archives import export_zip
        return export_zip(self, plan, path)

    @classmethod
    def import_zip(cls, path, project_dir):
        from .archives import import_zip
        return import_zip(path, project_dir)
