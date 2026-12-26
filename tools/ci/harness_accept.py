"""Verify a merged books PR, its deployment and optional installed template release."""
import argparse
import base64
from collections import Counter
from difflib import SequenceMatcher
import hashlib
from html.entities import html5
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tomllib
from urllib.parse import quote, urlencode, urlsplit

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from tbook import mathrender, pandoc
from tbook.mdscan import (
    Div, Text, _escaped, _table_cols, _table_head_cols, hidden_spans, parse_blocks, refdef, scan_blocks,
)
from tbook.model import FORMAL
from tbook.summary import SummaryError, parse_summary


FROZEN_LOCK = "trureturing.lock.json"
NAMED_ENTITY = re.compile(r"&([A-Za-z][A-Za-z0-9]*;)")
INLINE_HEADING_SYNTAX = re.compile(r"[\\`*_~\[\]<>^{}$]|&#")
SIMPLE_HEADING_ID = re.compile(r"[ \t]+\{#([A-Za-z][A-Za-z0-9_-]*)\}[ \t]*$")
RAW_HTML = re.compile(r"<(?:/?[A-Za-z][A-Za-z0-9-]*(?:>|[ \t\r\n/][^<>]*>)|[!?])")
GITHUB_REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*/(?:\.github|[A-Za-z0-9][A-Za-z0-9_.-]*)")


def gh_json(endpoint):
    return json.loads(subprocess.check_output(["gh", "api", endpoint]))


def valid_check_names(names):
    return isinstance(names, list) and all(
        isinstance(name, str) and name.strip() and
        not any(ord(char) < 32 or 127 <= ord(char) < 160 for char in name)
        for name in names
    )


def acceptance_binding():
    policy_path = Path(".chrono-harness/pr-policy.json")
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    origin = subprocess.check_output(["git", "remote", "get-url", "origin"], text=True).strip()
    if "://" not in origin:
        authority, separator, path = origin.partition(":")
        origin = f"ssh://{authority}/{path}" if separator else ""
    url = urlsplit(origin)
    repo = url.path.rstrip("/").removesuffix(".git").lstrip("/")
    if (url.scheme not in {"http", "https", "git", "ssh"} or
            (url.hostname != "github.com" and (url.scheme, url.hostname) != ("ssh", "ssh.github.com")) or
            url.query or url.fragment or not GITHUB_REPOSITORY.fullmatch(repo)):
        raise ValueError("cannot resolve the GitHub repository from the origin remote")
    repository = gh_json(f"repos/{repo}")
    if repository["full_name"].lower() != repo.lower():
        raise ValueError("GitHub repository no longer matches the origin remote")
    repo, branch = repository["full_name"], repository["default_branch"]
    checks = policy["required_checks"]
    scoped = policy.get("additional_required_checks_by_repository", {})
    if not valid_check_names(checks) or not isinstance(scoped, dict):
        raise ValueError(f"{policy_path}: invalid required checks")
    names = set()
    for name, additional in scoped.items():
        if not GITHUB_REPOSITORY.fullmatch(name) or name.lower() in names or not valid_check_names(additional):
            raise ValueError(f"{policy_path}: invalid checks for {name}")
        names.add(name.lower())
        if name.lower() == repo.lower():
            checks = checks + additional
    return repo, branch, checks


def judge(operation, evidence):
    subprocess.run(["chrono-host-release", operation], input=json.dumps(evidence), text=True, check=True)


def file_at(repo, sha, path):
    blob = gh_json(f"repos/{repo}/contents/{path}?ref={sha}")
    return base64.b64decode(blob["content"])


def push_run(repo, branch, sha, workflow):
    query = urlencode({"branch": branch, "head_sha": sha, "event": "push", "per_page": 1})
    runs = gh_json(f"repos/{repo}/actions/workflows/{workflow}/runs?{query}")["workflow_runs"]
    if not runs:
        raise ValueError(f"{repo}: missing {workflow} push for {sha}")
    return runs[0]


def run_jobs(repo, run):
    url = f"repos/{repo}/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs"
    # Large sharded runs can return 502 when GitHub includes 100 jobs and their steps on a page.
    pages = json.loads(subprocess.check_output(["gh", "api", "--paginate", "--slurp", url + "?per_page=30"]))
    return [job for page in pages for job in page["jobs"]]


def verify_run(repo, branch, sha, workflow, job, step, *, coverage=False, run_id=None):
    if run_id is None:
        run = push_run(repo, branch, sha, workflow)
    else:
        run = gh_json(f"repos/{repo}/actions/runs/{run_id}")
        if run["id"] != run_id:
            raise ValueError(f"{repo}: GitHub returned a different run for {run_id}")
    judge("template-run-v1", dict(repository=repo, branch=branch, sha=sha, workflow=workflow, run=run))
    jobs = run_jobs(repo, run)
    judge("template-acceptance-v1", dict(sha=sha, jobs=jobs, required_jobs=[job], step=step))
    if coverage:
        judge("template-acceptance-v1", dict(sha=sha, jobs=jobs, required_jobs=["Confirm deployment coverage"],
                                             step="Record successful deployment coverage"))
    return run["html_url"] + f"/attempts/{run['run_attempt']}"


def failed_only_at_pages_deployment(repo, sha, run):
    if run["status"] != "completed" or run["conclusion"] != "failure":
        return False
    failures = {"Deploy": "Deploy to GitHub Pages",
                "Confirm deployment coverage": "Require planned assembly and deployment"}
    jobs = run_jobs(repo, run)
    if any(job["head_sha"] != sha or job["status"] != "completed" for job in jobs):
        return False
    failed_jobs = [job for job in jobs if job["conclusion"] not in {"success", "skipped"}]
    if Counter(job["name"] for job in failed_jobs) != Counter(failures.keys()):
        return False
    if [job["conclusion"] for job in jobs if job["name"] == "Build the site"] != ["success"]:
        return False
    return all(job["conclusion"] == "failure" and
               [(step["name"], step["conclusion"]) for step in job["steps"]
                if step["conclusion"] not in {"success", "skipped"}] == [(failures[job["name"]], "failure")]
               for job in failed_jobs)


def _records_covered(changed, matching):
    return 0 < changed and matching == changed


def covers_frozen_declaration_changes(landed, deployed):
    def lock_at(sha):
        return json.loads(subprocess.check_output(["git", "show", f"{sha}:{FROZEN_LOCK}"]))

    before, merged, live = (lock_at(sha) for sha in (landed + "^1", landed, deployed))
    fields = {"schema", "repo", "branch", "commit", "pinned_at", "declarations"}
    for lock in (before, merged, live):
        if not isinstance(lock, dict) or set(lock) - fields:
            return False
        if lock.get("schema") != "trureturing-books.lock.v1" or not isinstance(lock.get("declarations"), dict):
            return False
        if not isinstance(lock.get("commit"), str) or not re.fullmatch(r"[0-9a-f]{40}", lock["commit"]):
            return False

    repo = merged.get("repo")
    branch = merged.get("branch")
    if not isinstance(repo, str) or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        return False
    if not isinstance(branch, str) or not branch:
        return False
    if any(lock.get("repo") != repo or lock.get("branch") != branch for lock in (before, live)):
        return False
    previous, accepted, published = (lock["declarations"] for lock in (before, merged, live))
    absent = object()
    changed = {gid for gid in previous.keys() | accepted.keys()
               if previous.get(gid, absent) != accepted.get(gid, absent)}
    matching = sum(published.get(gid, absent) == accepted.get(gid, absent) for gid in changed)
    if not _records_covered(len(changed), matching):
        return False

    pins = (before["commit"], merged["commit"], live["commit"])
    for earlier, later in zip(pins, pins[1:]):
        if earlier != later and gh_json(
            f"repos/{repo}/compare/{earlier}...{later}?per_page=1"
        )["status"] != "ahead":
            return False
    return True


def _written_proof_citation(old, accepted):
    written = {"status", "proof", "doi", "repository", "source", "request"}
    return (
        old.classes == accepted.classes
        and old.attrs.id == accepted.attrs.id
        and old.attrs.get("status") == "written-proof"
        and not old.attrs.get("lean")
        and bool(accepted.attrs.get("lean"))
        and not (written & accepted.attrs.kv.keys())
        and {k: v for k, v in old.attrs.kv.items() if k not in written}
        == {k: v for k, v in accepted.attrs.kv.items() if k != "lean"}
    )


def covers_lean_citations(before, landed, deployed):
    """Recognize replacements of written-proof attribution by frozen Lean citations."""
    def environments(text):
        return [node for node in parse_blocks(text)
                if isinstance(node, Div) and node.end and node.attrs.id
                and any(kind in FORMAL for kind in node.classes)]

    old_lines, accepted_lines, live_lines = (text.split("\n") for text in (before, landed, deployed))
    if len(old_lines) != len(accepted_lines):
        return False
    changed = [line for line, (old, new) in enumerate(zip(old_lines, accepted_lines), start=1)
               if old != new]
    if not changed:
        return False

    old_at = {node.start: node for node in environments(before)}
    accepted_at = {node.start: node for node in environments(landed)}
    live = environments(deployed)
    for line in changed:
        old, accepted = old_at.get(line), accepted_at.get(line)
        if old is None or accepted is None or old.end != accepted.end:
            return False
        if not _written_proof_citation(old, accepted):
            return False
        matches = [node for node in live if node.attrs.id == accepted.attrs.id]
        if len(matches) != 1:
            return False
        actual = matches[0]
        if live_lines[actual.start - 1:actual.end] != accepted_lines[line - 1:accepted.end]:
            return False
    return True



def covers_citation_with_proof_rewrite(before, landed, deployed):
    """Require the complete adopted theorem and rewritten proof through its next heading."""
    def structure(text):
        lines = text.split("\n")
        nodes = parse_blocks(text)
        divs = [node for node in nodes if isinstance(node, Div) and node.end and node.attrs.id]
        text_lines = {node.start - 1 + i for node in nodes if isinstance(node, Text)
                      for i in range(len(node.lines))}
        headings = [h.index for h in pandoc.find_headings(text) if h.index in text_lines]
        return lines, divs, headings

    def unique_div(divs, identifier):
        matches = [node for node in divs if node.attrs.id == identifier]
        return matches[0] if len(matches) == 1 else None

    old_lines, old_divs, old_headings = structure(before)
    accepted_lines, accepted_divs, accepted_headings = structure(landed)
    live_lines, live_divs, live_headings = structure(deployed)
    for old in old_divs:
        proof_id = old.attrs.get("proof")
        if not proof_id or not any(kind in FORMAL for kind in old.classes):
            continue
        accepted = unique_div(accepted_divs, old.attrs.id)
        actual = unique_div(live_divs, old.attrs.id)
        if accepted is None or actual is None or not _written_proof_citation(old, accepted):
            continue
        if old_lines[old.start:old.end] != accepted_lines[accepted.start:accepted.end]:
            continue

        proof, adopted, rendered = (
            unique_div(divs, proof_id) for divs in (old_divs, accepted_divs, live_divs)
        )
        pairs = ((old, proof, old_lines), (accepted, adopted, accepted_lines),
                 (actual, rendered, live_lines))
        if any(box is None or "proof" not in box.classes or box.start <= theorem.end
               or any(line.strip() for line in lines[theorem.end:box.start - 1])
               for theorem, box, lines in pairs):
            continue

        boundary = next((i for i in old_headings if i >= proof.end), None)
        if boundary is None or any(line.strip() for line in old_lines[proof.end:boundary]):
            continue
        boundary_line = old_lines[boundary]
        ends = [
            [i for i in headings if lines[i] == boundary_line]
            for lines, headings in ((old_lines, old_headings), (accepted_lines, accepted_headings),
                                    (live_lines, live_headings))
        ]
        if any(len(matches) != 1 for matches in ends):
            continue
        accepted_end, live_end = ends[1][0], ends[2][0]
        if accepted_end < adopted.end or live_end < rendered.end:
            continue
        old_start, accepted_start, live_start = old.start - 1, accepted.start - 1, actual.start - 1
        if (old_lines[:old_start] == accepted_lines[:accepted_start]
                and old_lines[boundary:] == accepted_lines[accepted_end:]
                and accepted_lines[accepted_start:accepted_end + 1] == live_lines[live_start:live_end + 1]):
            return True
    return False

def _simple_reference_definition(line):
    """Recognize a complete, title-free CommonMark definition using the manuscript scanner."""
    definition = refdef(line)
    if definition is None or definition["rest"].strip():
        return False
    # The manuscript matcher also permits unfinished titles and approximate destinations.
    return (re.fullmatch(r" {0,3}\[[A-Za-z0-9_-]{1,999}\]:[ \t]*", definition["lead"]) is not None
            and re.fullmatch(r"[^<>()\\\s\x00-\x1f\x7f]+", definition["url"]) is not None)


def covers_prose_edits(before, landed, deployed):
    """Check exact one-line prose paragraphs between unchanged, unique anchors.

    The chapter scanner excludes fenced code, comments and fenced div contents. Each
    affected paragraph must have a blank line on both sides, and remain under the
    same heading. A later ordinary paragraph may occur between the retained lines.
    The next ATX heading can anchor an edit at the end of a section.
    """
    def prose_context(text, lines):
        # The publisher reads with universal newlines. Keep the Git source lines
        # for identities and comparisons, even when analyzing CRLF Markdown.
        source = text.replace("\r\n", "\n")
        if "\r" in source:
            return {}, {}
        chapter = source.split("\n")
        # Raw HTML blocks are outside the manuscript scanner's paragraph model.
        if any(re.match(r"^\s*<(?:/?[A-Za-z]|[!?])", line) for line in chapter):
            return {}, {}
        scan = scan_blocks(chapter)
        nodes = parse_blocks(scan)
        contexts = {}
        boundaries = {}
        headings = {}
        occurrences = Counter()
        heading_ids = Counter()
        explicit_ids = set()
        automatic_ids = set()

        def enter_heading(level, title, source_lines, explicit_id=""):
            # Pages uses mdBook 0.5.4 (pulldown-cmark 0.13.4), which decodes semicolon-terminated
            # named entities in heading text. Require plain heading titles so that
            # unmodelled inline syntax cannot alias another heading.
            if INLINE_HEADING_SYNTAX.search(title):
                return False
            # Smart punctuation turns every literal run of 2+ hyphens into en/em
            # dashes, all discarded by the mdBook slug filter. A single hyphen
            # survives. Quotes and ellipses are discarded even in ASCII form.
            # Normalize the source runs before decoding literal entity text.
            shown = re.sub(r"-{2,}", "—", title)
            shown = NAMED_ENTITY.sub(lambda m: html5.get(m[1], m[0]), shown)
            if INLINE_HEADING_SYNTAX.search(shown):
                return False
            for key in tuple(headings):
                if key >= level:
                    del headings[key]
            # Count equivalent headings before comparing the exact Git lines.
            slug = explicit_id or next(iter(pandoc.heading_slugs(shown)), "")
            heading_ids[slug] += 1
            if not explicit_id:
                automatic = slug
                suffix = 1
                while automatic in automatic_ids:
                    automatic = f"{slug}-{suffix}"
                    suffix += 1
                automatic_ids.add(automatic)
            headings[level] = (slug, source_lines if slug else None)
            occurrences[tuple(key for key, _ in headings.values())] += 1
            return True

        for node in nodes:
            if not isinstance(node, Text):
                continue
            for i, (line, carry, cont) in enumerate(zip(node.lines, node.carry, node.cont),
                                                    node.start - 1):
                if carry != (False, False) or cont or scan.contained[i]:
                    continue
                heading = pandoc.parse_heading(line)
                if heading:
                    level, title, attrs = heading
                    explicit_id = ""
                    if attrs is not None:
                        suffix = SIMPLE_HEADING_ID.search(line)
                        if (suffix is None or attrs.id != suffix[1]
                                or not title or pandoc.CLOSING_HASHES_RE.search(line[:suffix.start()])):
                            return {}, {}
                        explicit_id = attrs.id
                        explicit_ids.add(explicit_id)
                    if not enter_heading(level, title, (lines[i],), explicit_id):
                        return {}, {}
                    boundaries[i] = tuple(headings.values())
                    continue
                start = scan.setext.get(i)
                if start is not None:
                    if chapter[start].lstrip().startswith("["):
                        # pulldown-cmark consumes leading link definitions before
                        # looking for a Setext paragraph. With only definitions
                        # before three or more hyphens, it emits a thematic break.
                        if line.lstrip().startswith("---") and all(
                            _simple_reference_definition(part) for part in chapter[start:i]
                        ):
                            continue
                        # Keep the exact file requirement for unresolved definition syntax.
                        return {}, {}
                    level = 1 if line.lstrip().startswith("=") else 2
                    title = " ".join(part.strip() for part in chapter[start:i])
                    # Multiline titles can make a path ambiguous, but cannot prove coverage.
                    simple = (start == i - 1 and start >= node.start - 1
                              and not pandoc.NOT_PARAGRAPH_RE.match(chapter[start])
                              and scan.carry[start] == (False, False))
                    if not enter_heading(level, title, tuple(lines[start:i + 1]) if simple else None):
                        return {}, {}
                    continue
                if (line and line[0].isalpha() and not RAW_HTML.search(line) and "{{#" not in line
                        and i > 0 and i + 1 < len(lines)
                        and not lines[i - 1].strip() and not lines[i + 1].strip()):
                    contexts[i] = tuple(headings.values())
        # Other containers can contribute HTML anchors outside the tracked
        # heading tree. Keep explicit-ID coverage to chapters with plain headings.
        if explicit_ids and (
            explicit_ids & automatic_ids
            or any(heading_ids[ident] != 1 or ident.startswith(("fn-", "fr-")) for ident in explicit_ids)
            or RAW_HTML.search(source)
            or any(isinstance(node, Div) for node in nodes)
            or pandoc.contained_headings(source)
        ):
            return {}, {}

        def unique_contexts(entries):
            result = {}
            for i, context in entries.items():
                slugs = tuple(slug for slug, _ in context)
                identity = tuple(raw for _, raw in context)
                if None not in identity and all(occurrences[slugs[:n]] == 1 for n in range(1, len(slugs) + 1)):
                    result[i] = identity
            return result

        return unique_contexts(contexts), unique_contexts(boundaries)

    old, accepted, live = (text.split("\n") for text in (before, landed, deployed))
    (old_context, old_headings), (accepted_context, accepted_headings), (live_context, live_headings) = (
        prose_context(text, lines)
        for text, lines in ((before, old), (landed, accepted), (deployed, live))
    )
    old_counts, accepted_counts, live_counts = map(Counter, (old, accepted, live))
    live_positions = {line: i for i, line in enumerate(live) if live_counts[line] == 1}

    def span(lines, start, end):
        left, right = start - 1, end
        while left >= 0 and not lines[left].strip():
            left -= 1
        while right < len(lines) and not lines[right].strip():
            right += 1
        return left, right

    changed = False
    last_end = -1
    for tag, i, j, k, m in SequenceMatcher(None, old, accepted, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete" or not any(line.strip() for line in accepted[k:m]):
            return False
        changed = True
        old_left, old_right = span(old, i, j)
        left, right = span(accepted, k, m)
        if (old_left not in old_context or left not in accepted_context
                or right == len(accepted) or old_right == len(old)
                or old[old_left] != accepted[left] or old[old_right] != accepted[right]):
            return False
        anchors = (accepted[left], accepted[right])
        if any(old_counts[line] != 1 or accepted_counts[line] != 1 or live_counts[line] != 1
               for line in anchors):
            return False
        live_left, live_right = (live_positions[line] for line in anchors)
        if live_left < last_end or live_left >= live_right:
            return False
        last_end = live_right
        context = accepted_context[left]
        right_heading = accepted_headings.get(right)
        if right_heading is None:
            if any(contexts.get(index) != context for contexts, index in (
                (old_context, old_right), (accepted_context, right)
            )):
                return False
        elif old_headings.get(old_right) != right_heading or live_headings.get(live_right) != right_heading:
            return False

        previous = live_left
        for line in accepted[left + 1:right]:
            if not line.strip():
                continue
            position = live_positions.get(line, -1)
            if accepted_counts[line] != 1 or not previous < position < live_right:
                return False
            previous = position
        live_end = live_right
        right_context = live_context.get(live_right)
        if right_heading is None and right_context != context:
            if right_context is None or right_context[:len(context)] != context:
                return False
            # A later subsection can start after the last retained paragraph and
            # contain the old right anchor. It must stay inside the original section.
            live_end = previous + 1
            for n in range(live_end, live_right + 1):
                if live[n].strip():
                    location = live_context.get(n, live_headings.get(n))
                    if location is None or location[:len(context)] != context:
                        return False

        for lines, contexts, first, last in (
            (old, old_context, old_left, old_right),
            (accepted, accepted_context, left, right),
            (live, live_context, live_left, live_end),
        ):
            if any(contexts.get(n) != context for n in range(first, last) if lines[n].strip()):
                return False
        for line in old[i:j]:
            if line.strip() and line not in accepted[k:m] and live_counts[line]:
                return False
    return changed


def covers_proof_block_edits(before, landed, deployed):
    """Require every edited proof to appear verbatim in the deployed chapter."""
    def proofs_and_surroundings(text):
        lines = text.splitlines(keepends=True)
        # The manuscript scanner cannot determine the scope of raw HTML wrappers.
        standalone_anchor = r'\s*<a id="[A-Za-z0-9_.:-]+"></a>\s*'
        if any(re.match(r"^\s*<(?:/?[A-Za-z]|[!?])", line)
               and not re.fullmatch(standalone_anchor, line) for line in lines):
            return None
        proofs = {}
        surroundings = []
        cursor = 0
        for block in parse_blocks(text):
            if not isinstance(block, Div) or "proof" not in block.classes:
                continue
            proof_id = block.attrs.id
            if not proof_id:
                continue
            if not block.end or proof_id in proofs:
                return None
            opening = block.start - 1
            surroundings.append(lines[cursor:opening])
            proofs[proof_id] = lines[opening:block.end]
            cursor = block.end
        surroundings.append(lines[cursor:])
        return proofs, surroundings

    revisions = [proofs_and_surroundings(text) for text in (before, landed, deployed)]
    if any(revision is None for revision in revisions):
        return False
    (old, old_surroundings), (accepted, accepted_surroundings), (live, _) = revisions
    if tuple(old) != tuple(accepted) or old_surroundings != accepted_surroundings:
        return False
    edited = [proof_id for proof_id in accepted if accepted[proof_id] != old[proof_id]]
    return bool(edited) and all(live.get(proof_id) == accepted[proof_id] for proof_id in edited)


def summary_entries(text):
    summary = parse_summary(Path("SUMMARY.md"), text=text)
    entries, parents, paths = [], [], set()
    for chapter in summary.chapters:
        if chapter.path is None:
            raise ValueError("draft chapter has no path")
        path = PurePosixPath(chapter.path).as_posix()
        if path != chapter.path or path in paths:
            raise ValueError("ambiguous summary path")
        paths.add(path)
        del parents[chapter.depth:]
        entries.append((path, chapter.title_md, chapter.part, chapter.section, tuple(parents)))
        parents.append(path)
    return summary.title, entries


def is_subsequence(expected, actual):
    entries = iter(actual)
    return all(any(entry == wanted for entry in entries) for wanted in expected)


def covers_summary_additions(before, landed, deployed):
    try:
        titles, entries = zip(*(summary_entries(text) for text in (before, landed, deployed)))
    except (SummaryError, ValueError):
        return False
    old, accepted, live = entries
    return (len(set(titles)) == 1 and len(old) < len(accepted)
            and is_subsequence(old, accepted) and is_subsequence(accepted, live))


def filemap_rows(text):
    filemap = json.loads(text)
    rows = {}
    for row in filemap.pop("files"):
        path = row["path"]
        if path in rows or not isinstance(path, str) or PurePosixPath(path).as_posix() != path:
            raise ValueError("ambiguous FileMap path")
        rows[path] = json.dumps(row, sort_keys=True)
    return json.dumps(filemap, sort_keys=True), rows


def covers_filemap_additions(before, landed, deployed):
    try:
        config, rows = zip(*(filemap_rows(text) for text in (before, landed, deployed)))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    old, accepted, live = rows
    return len(set(config)) == 1 and old.items() < accepted.items() <= live.items()


TABLE_LINK = re.compile(
    r" · \[([^\[\]\\<>`*_~&!|$\x00-\x1f]+)\]"
    r"\(((?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+\.md#[A-Za-z][A-Za-z0-9_-]*)\)"
)
TABLE_DELIMITER = re.compile(r"\|(?:[ \t]*:?-+:?[ \t]*\|){2,}")
TABLE_INLINE_HTML = re.compile(r'<br>|<a id="[A-Za-z][A-Za-z0-9_-]*"></a>')


def _appended_table_links(previous, following, columns, mask):
    if not previous.endswith(" |") or not following.endswith(" |"):
        return False
    stem = previous[:-2]
    if not following.startswith(stem):
        return False
    if _table_cols(previous) != columns or _table_cols(following) != columns:
        return False
    suffix = following[len(stem):-2]
    links = tuple(TABLE_LINK.finditer(suffix))
    if not links or "".join(link[0] for link in links) != suffix:
        return False
    if any(mask[len(stem) + link.start() + len(" · ")] for link in links):
        return False
    targets = {link[2] for link in links}
    if len(targets) != len(links) or any(f"]({target})" in stem for target in targets):
        return False

    last_separator = max(index for index, char in enumerate(stem) if char == "|" and not _escaped(stem, index))
    original_cell = stem[last_separator + 1:].replace("<br>", "")
    if RAW_HTML.search(original_cell) or _escaped(following, len(stem)):
        return False
    if original_cell.count("[") != original_cell.count("]"):
        return False
    return not any(stop > len(stem) for _, stop in hidden_spans(following))


def covers_table_link_appends(before, landed, deployed):
    """Allow passive chapter links appended to the last cell of a stable pipe table."""
    original, accepted, current = (text.split("\n") for text in (before, landed, deployed))
    if not len(original) == len(accepted) == len(current) or original == accepted:
        return False
    if "\r" in before:
        return False
    scan = scan_blocks(original)
    # Raw HTML outside the table can still contain it. Check tag locations in the
    # original source so that removing a safe tag cannot change inline-code parsing.
    if any("\n" in tag[0] for tag in mathrender.TAG_RE.finditer(before)):
        return False
    for line, hidden, carry in zip(original, scan.hidden, scan.carry):
        if hidden:
            continue
        tags = list(RAW_HTML.finditer(line))
        if not tags:
            continue
        permitted = hidden_spans(line, carry) + [match.span() for match in TABLE_INLINE_HTML.finditer(line)]
        if any(not any(start <= tag.start() and tag.end() <= stop for start, stop in permitted) for tag in tags):
            return False
    nodes = parse_blocks(scan)
    remarks = [node for node in nodes if isinstance(node, Div) and node.end and node.classes == ["remark"]]
    visible = nodes + [child for remark in remarks for child in remark.children]
    text_lines = {
        index
        for node in visible
        if isinstance(node, Text)
        for index in range(node.start - 1, node.start - 1 + len(node.lines))
        if not scan.contained[index] and not any(scan.carry[index]) and not scan.cont[index]
    }
    changes = {
        index for index, lines in enumerate(zip(original, accepted, current))
        if lines[0] != lines[1] or lines[1] != lines[2]
    }
    masks = []
    for source, lines in ((landed, accepted), (deployed, current)):
        mask, _ = mathrender._mask(source)
        offset, rows = 0, []
        for line in lines:
            rows.append(mask[offset:offset + len(line)])
            offset += len(line) + 1
        masks.append(rows)
    for delimiter, line in enumerate(original):
        header = delimiter - 1
        if delimiter < 2 or header not in text_lines or delimiter not in text_lines:
            continue
        if original[header - 1].strip() or not TABLE_DELIMITER.fullmatch(line):
            continue
        columns = _table_head_cols(line)
        if columns < 2 or not original[header].startswith("|") or _table_cols(original[header]) != columns:
            continue
        end = delimiter + 1
        while end in text_lines and original[end].startswith("|"):
            end += 1
        rows = range(delimiter + 1, end)
        edited = changes.intersection(rows)
        if not edited:
            continue
        if original.count(original[header]) != 1:
            return False
        keys = Counter(original[index].split("|", 2)[1].strip() for index in rows)
        for index in edited:
            key = original[index].split("|", 2)[1].strip()
            if not key or key.endswith("\\") or keys[key] != 1:
                return False
            steps = ((original[index], accepted[index], masks[0][index]),
                     (accepted[index], current[index], masks[1][index]))
            if any(old != new and not _appended_table_links(old, new, columns, mask)
                   for old, new, mask in steps):
                return False
        changes.difference_update(edited)
    if changes:
        return False

    def math_trace(source):
        spans, notes = mathrender.find_math(source)
        located = [
            (span.line, span.start - source.rfind("\n", 0, span.start),
             span.tex, span.display, span.block, span.prefix)
            for span in spans
        ]
        return located, notes

    return math_trace(before) == math_trace(landed) == math_trace(deployed)


def covers_chapter_changes(landed, deployed, path):
    revisions = (landed + "^1", landed, deployed)
    try:
        texts = [subprocess.check_output(["git", "show", f"{rev}:{path}"]).decode("utf-8")
                 for rev in revisions]
    except (UnicodeDecodeError, subprocess.CalledProcessError):
        return False
    if path.endswith("/SUMMARY.md"):
        return covers_summary_additions(*texts)
    if path.startswith(".chrono-harness/"):
        return covers_filemap_additions(*texts)
    return (
        covers_table_link_appends(*texts)
        or covers_lean_citations(*texts)
        or covers_citation_with_proof_rewrite(*texts)
        or covers_prose_edits(*texts)
        or covers_proof_block_edits(*texts)
    )


def verify_covering_tree(landed, deployed, *, release=False):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", deployed):
        raise ValueError("--pages-sha requires the full commit SHA from the Pages run")
    ancestry = subprocess.run(["git", "merge-base", "--is-ancestor", landed, deployed])
    if ancestry.returncode:
        raise ValueError(f"cannot verify {deployed} is a descendant of {landed} in local history")

    def changed_paths(base, head):
        raw = subprocess.check_output(["git", "diff", "--no-renames", "--name-only", "-z", base, head, "--"])
        return set(raw.split(b"\0")) - {b""}

    required = changed_paths(landed + "^1", landed)
    if release:
        required.update({b"template.toml", b"template-manifest.json"})
    modified = required & changed_paths(landed, deployed)
    if not release:
        for path in sorted(modified):
            name = path.decode(errors="surrogateescape")
            if (re.fullmatch(r"books/[^/]+/[^/]+/[^/]+\.md", name)
                    or re.fullmatch(r"\.chrono-harness/(?:FILEMAP|filemap\.[a-zA-Z0-9_.-]+)\.json", name)):
                if covers_chapter_changes(landed, deployed, name):
                    modified.remove(path)
        lock = FROZEN_LOCK.encode()
        if modified == {lock} and covers_frozen_declaration_changes(landed, deployed):
            modified.remove(lock)
    if modified:
        names = ", ".join(name.decode(errors="backslashreplace") for name in sorted(modified))
        raise ValueError(f"deployed tree differs on files changed by the PR: {names}")


def verify_release(consumer, sha, tag):
    config = tomllib.loads(file_at(consumer, sha, "template.toml").decode())["template"]
    upstream, version = config["repo"], config["version"]
    if tag != config.get("tag_prefix", "v") + version:
        raise ValueError(f"{consumer}@{sha} has template {version}, requested {tag}")
    ref = quote(tag, safe="")
    release = gh_json(f"repos/{upstream}/releases/tags/{ref}")
    source_sha = gh_json(f"repos/{upstream}/commits/{ref}")["sha"]
    manifest = file_at(upstream, source_sha, "template-manifest.json")
    if manifest != file_at(consumer, sha, "template-manifest.json"):
        raise ValueError("installed template manifest differs from the release")
    raw = subprocess.check_output(["gh", "release", "download", tag, "--repo", upstream,
                                   "--pattern", "build-cache.json", "--output", "-"])
    assets = {"build-cache.json": "sha256:" + hashlib.sha256(raw).hexdigest()}
    for row in json.loads(raw)["entries"]:
        assets[row["asset"]] = "sha256:" + row["sha256"]
    judge("template-release-v1", dict(release=release, tag=tag, draft=False,
                                      prerelease="-" in version, assets=assets))
    return dict(url=release["html_url"], sha=source_sha, assets=len(assets), version=version)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pr", type=int)
    group.add_argument("--landed", help="verify the landed file checks on a tagged commit before release")
    parser.add_argument("--release", help="also verify the release installed at the merged PR")
    parser.add_argument("--pages-sha", help="a deployed mainline descendant covering the landed changes")
    parser.add_argument("--pages-run", type=int, help="the GitHub Actions run that deployed the Pages commit")
    args = parser.parse_args()
    if args.pages_run is not None and args.pages_run <= 0:
        parser.error("--pages-run requires a positive GitHub Actions run ID")
    repo, branch, checks = acceptance_binding()
    if args.landed:
        if args.release or args.pages_sha or args.pages_run is not None:
            parser.error("--release, --pages-sha, and --pages-run require --pr")
        print(verify_run(repo, branch, args.landed, "file-checks.yml", "check", "Require native result and assigned shard jobs"))
        return
    pr = gh_json(f"repos/{repo}/pulls/{args.pr}")
    if not pr["merged"] or pr["base"]["ref"] != branch or pr["base"]["repo"]["full_name"] != repo:
        raise ValueError(f"PR #{args.pr} has not landed on {repo}/{branch}")
    sha = pr["merge_commit_sha"]
    result = {"pr": pr["html_url"], "head": pr["head"]["sha"], "landed": sha}
    if "check" in checks:
        result["file_checks"] = verify_run(repo, branch, sha, "file-checks.yml", "check", "Require native result and assigned shard jobs")
    deployed = args.pages_sha or sha
    recovered_deploy_failure = False
    if deployed != sha or args.pages_run is not None:
        original = push_run(repo, branch, sha, "pages.yml")
        if original["conclusion"] not in {"cancelled", "success"}:
            recovered_deploy_failure = not args.release and failed_only_at_pages_deployment(repo, sha, original)
            if not recovered_deploy_failure:
                raise ValueError(f"original Pages run is {original['status']}/{original['conclusion']}: {original['html_url']}")
        if deployed != sha:
            verify_covering_tree(sha, deployed, release=bool(args.release))
        result["original_pages"] = {"url": original["html_url"], "conclusion": original["conclusion"]}
    result["pages_sha"] = deployed
    result["pages"] = verify_run(repo, branch, deployed, "pages.yml", "Deploy", "Deploy to GitHub Pages",
                                 coverage=recovered_deploy_failure, run_id=args.pages_run)
    if args.release:
        result["release"] = verify_release(repo, sha, args.release)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
