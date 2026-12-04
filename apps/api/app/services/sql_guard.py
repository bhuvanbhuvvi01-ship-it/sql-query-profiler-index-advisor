"""Static checks that keep the profiler from ever modifying a target database."""

import hashlib
import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from app.core.errors import bad_request

MAX_SQL_LENGTH = 50_000

# Statements that must never appear anywhere in an analysed query (including CTEs).
_FORBIDDEN = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Command,
    exp.Grant,
    exp.Into,  # SELECT ... INTO creates a table
)

# Functions with side effects or that read the server filesystem / sleep.
_FORBIDDEN_FUNCTIONS = re.compile(
    r"\b(pg_sleep\w*|pg_terminate_backend|pg_cancel_backend|pg_read_file|pg_read_binary_file|pg_ls_dir|lo_import|lo_export|dblink\w*|set_config|nextval|setval|pg_advisory\w*)\s*\(",
    re.IGNORECASE,
)


def parse_select(sql: str) -> exp.Query:
    """Returns the parsed statement if it is exactly one read-only SELECT; raises 400 otherwise."""
    text = sql.strip().rstrip(";").strip()
    if not text:
        raise bad_request("Query is empty")
    if len(text) > MAX_SQL_LENGTH:
        raise bad_request(f"Query is longer than {MAX_SQL_LENGTH} characters")
    try:
        statements = [s for s in sqlglot.parse(text, read="postgres") if s is not None]
    except ParseError as exc:
        raise bad_request(f"Could not parse SQL: {str(exc).splitlines()[0]}") from exc
    if len(statements) != 1:
        raise bad_request("Submit exactly one statement")
    tree = statements[0]
    if not isinstance(tree, exp.Query):
        raise bad_request("Only SELECT queries can be profiled")
    for node in tree.walk():
        if isinstance(node, _FORBIDDEN):
            raise bad_request("Only read-only SELECT queries can be profiled")
        if isinstance(node, exp.Lock):
            raise bad_request("SELECT ... FOR UPDATE/SHARE takes locks and cannot be profiled")
    if _FORBIDDEN_FUNCTIONS.search(text):
        raise bad_request("The query calls a function that is not allowed in the profiler")
    return tree


_LITERALS = [
    (re.compile(r"'(?:[^']|'')*'"), "?"),  # string literals
    (re.compile(r"\b\d+(?:\.\d+)?\b"), "?"),  # numbers
    (re.compile(r"\$\d+"), "?"),  # bind parameters
    (re.compile(r"\bin\s*\(\s*\?(?:\s*,\s*\?)*\s*\)", re.IGNORECASE), "IN (?)"),  # IN lists of any length
    (re.compile(r"\s+"), " "),
]


def normalize(sql: str) -> str:
    """Replaces literals with ? so queries that differ only by values group together."""
    text = re.sub(r"--[^\n]*", " ", sql)
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    for pattern, repl in _LITERALS:
        text = pattern.sub(repl, text)
    return text.strip().rstrip(";").strip()


def fingerprint(sql: str) -> str:
    return hashlib.sha256(normalize(sql).lower().encode()).hexdigest()[:16]
