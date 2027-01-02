#!/usr/bin/env python3
"""From github.com/xoadev/xoa-base (vulnerabilities/check.py): change it here.

Looks for known vulnerabilities in the packages that CycloneDX SBOMs list, with osv-scanner and OSV's databases, which
are downloaded and compared on this machine: the list is sent to nobody. A component with `scope: excluded`, and what is
nested in it, is not shipped and is not looked at.

- High or critical fails: by the label of GitHub's advisory or, without one, a CVSS of 7 or more.
- Medium or low is said, and so is what RustSec calls `unmaintained`, `unsound` or `notice` and has no severity.
- With neither a severity nor such a category it fails: nobody has said that it is minor.

An exception is an [[IgnoredVulns]] of osv-scanner.toml, with the `id` of the vulnerability or an alias of it, a
`reason` and an `effectiveUntil`, all three demanded; once expired it counts no more. They are applied here, and
osv-scanner is given none.

Exits 1 when a finding fails, and 2, leaving no report, when the check could not be made: an SBOM with no package that
can be looked at, a database missing, an exception that lacks something.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from datetime import UTC, date, datetime, time
from pathlib import Path
from urllib.parse import unquote

GITHUB_LABELS = ["LOW", "MODERATE", "HIGH", "CRITICAL"]
RUSTSEC_CATEGORIES = {"unmaintained", "unsound", "notice"}


class CannotCheck(Exception):
    """The check could not be made, and why."""


def read_exceptions(path):
    """The exceptions of the file [path], each id with its reason and the moment it expires."""
    try:
        config = tomllib.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise CannotCheck(f"{path}: {error}") from error
    for override in config.get("PackageOverrides", []):
        if override.get("ignore") or override.get("vulnerability", {}).get("ignore"):
            raise CannotCheck(
                f"{path}: PackageOverrides ignores a whole package: except each vulnerability in IgnoredVulns"
            )
    exceptions = {}
    for entry in config.get("IgnoredVulns", []):
        name = entry.get("id")
        if not name:
            raise CannotCheck(f"{path}: an exception has no `id`")
        if not str(entry.get("reason", "")).strip():
            raise CannotCheck(f"{path}: the exception {name} has no `reason`")
        until = entry.get("effectiveUntil")
        if not isinstance(until, date):
            raise CannotCheck(
                f"{path}: the exception {name} has no date in `effectiveUntil`"
            )
        if not isinstance(until, datetime):
            until = datetime.combine(until, time())
        if until.tzinfo is None:
            until = until.replace(tzinfo=UTC)
        if name in exceptions:
            raise CannotCheck(f"{path}: the exception {name} is there twice")
        exceptions[name] = (entry["reason"], until)
    return exceptions


def shipped(components):
    """Each of [components] and of those nested in them, but the excluded."""
    for component in components or []:
        if component.get("scope") != "excluded":
            yield {
                key: value for key, value in component.items() if key != "components"
            }
            yield from shipped(component.get("components"))


def read_sbom(path):
    """The packages shipped that the SBOM [path] lists: a file it lists is not one."""
    try:
        sbom = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise CannotCheck(f"{path}: {error}") from error
    if not isinstance(sbom, dict) or sbom.get("bomFormat") != "CycloneDX":
        raise CannotCheck(f"{path}: not a CycloneDX SBOM in JSON")
    return [c for c in shipped(sbom.get("components")) if c.get("type") != "file"]


def package_key(purl):
    """What tells a package from another in its [purl], however it is written.

    >>> package_key("pkg:npm/%40demo/A_b@1.0.0?x=y") == package_key("pkg:npm/@demo/a-b@1.0.0")
    True
    """
    return unquote(re.split(r"[?#]", purl)[0]).lower().replace("_", "-")


def to_scan(component):
    """The [component] as osv-scanner needs it: it looks for the component's name, which an SBOM may write as a title.

    >>> to_scan({"name": "The A", "version": "1", "purl": "pkg:npm/%40demo/a@1"})
    {'type': 'library', 'name': 'a', 'version': '1', 'purl': 'pkg:npm/%40demo/a@1'}
    >>> to_scan({"name": "github.com/Demo/A", "purl": "pkg:golang/github.com/demo/a@v1"})
    {'type': 'library', 'name': 'github.com/Demo/A', 'version': '', 'purl': 'pkg:golang/github.com/demo/a@v1'}
    """
    path = re.sub(r"(?<!/)@[^@/]*$", "", re.split(r"[?#]", component["purl"])[0])
    full = unquote(path.partition("/")[2])
    name = component.get("name", "")
    if name.lower().replace(":", "/") not in (
        full.lower(),
        full.lower().rpartition("/")[2],
    ):
        name = full.rpartition("/")[2]
    return {
        "type": "library",
        "name": name,
        "version": component.get("version", ""),
        "purl": component["purl"],
    }


def scan(sboms, folder):
    """osv-scanner's packages of each of [sboms], lists of components, with the databases it downloads to [folder]."""
    files = []
    for number, components in enumerate(sboms):
        files.append(folder / f"{number}.cdx.json")
        sbom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1}
        sbom["components"] = [to_scan(c) for c in components if c.get("purl")]
        files[-1].write_text(json.dumps(sbom))
    # An empty configuration: what it ignored would not be told.
    config = folder / "osv-scanner.toml"
    config.touch()
    command = [
        "osv-scanner",
        "scan",
        "source",
        "--offline-vulnerabilities",
        "--download-offline-databases",
    ]
    command += [
        "--no-resolve",
        "--all-packages",
        "--all-vulns",
        "--format",
        "json",
        "--config",
        str(config),
    ]
    for file in files:
        command += ["--lockfile", str(file)]
    databases = folder / "databases"
    environment = os.environ | {"OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": str(databases)}
    run = subprocess.run(
        command,
        cwd=folder,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        results = json.loads(run.stdout)["results"] or []
    except (ValueError, KeyError) as error:
        raise CannotCheck(
            f"osv-scanner exited {run.returncode}:\n{run.stderr.strip()}"
        ) from error
    packages = [[] for _ in files]
    for result in results:
        packages[files.index(Path(result["source"]["path"]))] += result["packages"]

    # It exits 1 both for a finding and for a finding with a database missing: the databases that are there say which.
    found = {file.parent.name for file in databases.glob("*/*/all.zip")}
    needed = {
        ecosystem(p) for of_sbom in packages for p in of_sbom if can_be_looked_at(p)
    }
    if missing := sorted(needed - found):
        reasons = [
            line
            for line in run.stderr.splitlines()
            if line.startswith("could not load db")
        ]
        raise CannotCheck(
            "\n".join(
                [f"no database for {', '.join(missing)}", *dict.fromkeys(reasons)]
            )
        )
    if run.returncode not in (0, 1):
        raise CannotCheck(f"osv-scanner exited {run.returncode}:\n{run.stderr.strip()}")
    return packages


def ecosystem(package):
    """The [package]'s ecosystem as its database is called: Debian for Debian:12."""
    return package["package"]["ecosystem"].partition(":")[0]


def can_be_looked_at(package):
    """Whether osv-scanner compares [package], which needs an ecosystem it knows, a name and a version."""
    return all(
        package["package"].get(field) for field in ("ecosystem", "name", "version")
    )


def severity(vulnerabilities, score):
    """The level of [vulnerabilities], one under several names with that highest CVSS [score], and if it fails.

    >>> severity([{"id": "GHSA-1", "database_specific": {"severity": "MODERATE"}}], "9.8")
    ('medium', False)
    >>> severity([{"id": "PYSEC-1"}], "7.0"), severity([{"id": "PYSEC-1"}], "6.9")
    (('CVSS 7.0', True), ('CVSS 6.9', False))
    >>> severity([{"id": "RUSTSEC-1", "affected": [{"database_specific": {"informational": "unsound"}}]}], "")
    ('unsound', False)
    >>> severity([{"id": "MAL-1"}], "")
    ('no severity', True)
    """
    labels = [
        GITHUB_LABELS.index(label)
        for v in vulnerabilities
        if v["id"].startswith("GHSA-")
        and (label := str((v.get("database_specific") or {}).get("severity")).upper())
        in GITHUB_LABELS
    ]
    if labels:
        label = GITHUB_LABELS[max(labels)]
        return label.lower().replace("moderate", "medium"), label in (
            "HIGH",
            "CRITICAL",
        )
    if score:
        return f"CVSS {score}", float(score) >= 7
    categories = {
        (affected.get("database_specific") or {}).get("informational")
        for v in vulnerabilities
        if v["id"].startswith("RUSTSEC-")
        for affected in v.get("affected", [])
    }
    if known := sorted(RUSTSEC_CATEGORIES & categories):
        return known[0], False
    return "no severity", True


def fixes(vulnerabilities, package):
    """The versions of [package] that fix [vulnerabilities], the lowest first."""

    def same(name):
        return re.sub(r"[-_.]+", "-", name).lower()

    versions = {
        event["fixed"]
        for v in vulnerabilities
        for affected in v.get("affected", [])
        if same(affected.get("package", {}).get("name", ""))
        == same(package["package"]["name"])
        and affected["package"].get("ecosystem", "").partition(":")[0]
        == ecosystem(package)
        for versions_range in affected.get("ranges", [])
        if versions_range.get("type") != "GIT"
        for event in versions_range.get("events", [])
        if "fixed" in event
    }
    return sorted(versions, key=lambda v: ([int(n) for n in re.findall(r"\d+", v)], v))


def findings_of(package, exceptions, now):
    """The findings of a [package] of osv-scanner's, each vulnerability once whatever its names."""
    for group in package.get("groups", []):
        vulnerabilities = [
            v for v in package["vulnerabilities"] if v["id"] in group["ids"]
        ]
        level, fails = severity(vulnerabilities, group["max_severity"])
        # GitHub's advisory gives its name, then RustSec's.
        name = min(
            group["ids"],
            key=lambda i: (not i.startswith("GHSA-"), not i.startswith("RUSTSEC-"), i),
        )
        names = sorted({*group["ids"], *group["aliases"]})
        in_force = [i for i in names if i in exceptions and exceptions[i][1] > now]
        yield {
            "id": name,
            "aliases": [i for i in names if i != name],
            "ecosystem": package["package"]["ecosystem"],
            "package": package["package"]["name"],
            "version": package["package"]["version"],
            "severity": level,
            "result": "excepted" if in_force else "fails" if fails else "said",
            "fixed": fixes(vulnerabilities, package),
            "link": f"https://osv.dev/vulnerability/{name}",
        }


def counted(names):
    """How many times each of [names] is there, as text."""
    return ", ".join(
        f"{count} {name}" for name, count in sorted(Counter(names).items())
    )


def check(paths, config, report):
    """Says the findings of the SBOMs in [paths], leaves them in [report] and returns whether any fails."""
    now = datetime.now(UTC)
    exceptions = read_exceptions(config) if config else {}
    sboms = [read_sbom(path) for path in paths]
    with tempfile.TemporaryDirectory() as folder:
        packages = scan(sboms, Path(folder).resolve())
    for path, of_sbom in zip(paths, packages):
        if not any(map(can_be_looked_at, of_sbom)):
            raise CannotCheck(f"{path}: no package that can be looked at")

    every = [package for of_sbom in packages for package in of_sbom]
    looked = [p for p in every if can_be_looked_at(p)]
    seen = {package_key(p["package"].get("purl", "")) for p in looked}
    components = [component for sbom in sboms for component in sbom]
    unseen = {package_key(c["purl"]) for c in components if c.get("purl")} - seen
    nameless = {
        (c.get("name"), c.get("version")) for c in components if not c.get("purl")
    }

    findings = {}
    for package in looked:
        for finding in findings_of(package, exceptions, now):
            findings[
                tuple(finding[key] for key in ("ecosystem", "package", "version", "id"))
            ] = finding
    findings = [findings[key] for key in sorted(findings)]

    for finding in findings:
        fixed = (
            f"fixed in {' or '.join(finding['fixed'])}"
            if finding["fixed"]
            else "no version fixes it"
        )
        print(
            f"{finding['result']}: {finding['ecosystem']} {finding['package']} {finding['version']}: "
            f"{finding['id']} ({finding['severity']}), {fixed}: {finding['link']}"
        )
        for name in (finding["id"], *finding["aliases"]):
            if name in exceptions:
                reason, until = exceptions[name]
                state = "expired on" if until <= now else "until"
                print(f"  exception {name}, {state} {until:%Y-%m-%d}: {reason}")
    named = {
        name for finding in findings for name in (finding["id"], *finding["aliases"])
    }
    for name in sorted(exceptions.keys() - named):
        print(f"the exception {name} is for nothing found: take it out of {config}")
    ecosystems = {
        (p["package"]["ecosystem"], p["package"]["name"], p["package"]["version"])
        for p in looked
    }
    print(f"looked at: {counted(key[0] for key in ecosystems)}")
    if unseen or nameless:
        kinds = [
            f"pkg:{re.split('[:/]', key)[1]}"
            if key.startswith("pkg:")
            else "invalid purl"
            for key in unseen
        ]
        print(
            f"could not be looked at: {counted(kinds + ['without a purl'] * len(nameless))}"
        )

    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(findings, indent=2, ensure_ascii=False) + "\n")
    return any(finding["result"] == "fails" for finding in findings)


def main():
    parser = argparse.ArgumentParser(
        description="Known vulnerabilities in what CycloneDX SBOMs list"
    )
    parser.add_argument(
        "--config", default="", help="the osv-scanner.toml with the exceptions"
    )
    parser.add_argument(
        "--report",
        type=Path,
        required=True,
        help="where the findings are left, as JSON",
    )
    parser.add_argument("sboms", nargs="*")
    arguments = parser.parse_args()
    # The findings before the last line, which goes to standard error.
    sys.stdout.reconfigure(line_buffering=True)
    arguments.report.unlink(missing_ok=True)
    try:
        if not arguments.sboms:
            raise CannotCheck("no SBOM: VULNERABILITIES_SBOMS names them")
        if check(arguments.sboms, arguments.config, arguments.report):
            print("vulnerabilities: something fails, above", file=sys.stderr)
            return 1
    except CannotCheck as error:
        print(f"vulnerabilities: not checked: {error}", file=sys.stderr)
        return 2
    print("vulnerabilities: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
