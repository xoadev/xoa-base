#!/usr/bin/env python3
"""From github.com/xoadev/xoa-base (vulnerabilities/check.py): change it here.

Looks for known vulnerabilities in the packages that CycloneDX SBOMs list, with osv-scanner and OSV's databases, which
are downloaded and compared on this machine: the list is sent to nobody. A package is what its purl says. A component
with `scope: excluded`, and what is nested in it, is not shipped and is not looked at.

- High or critical fails: by the label of GitHub's advisory or, without one, a CVSS of 7 or more.
- Medium or low is said, and so is what RustSec calls `unmaintained`, `unsound` or `notice` and has no severity.
- With neither a severity nor such a category it fails: nobody has said that it is minor.

An exception is an [[IgnoredVulns]] of osv-scanner.toml, with the `id` of the vulnerability or an alias of it, a
`reason` and an `effectiveUntil`, all three demanded, and it counts through that day, in UTC. They are applied here, and
osv-scanner is given none.

It looks at the ecosystems of ECOSYSTEMS. What is of another one that may have advisories stops the check, rather than
pass unseen; what has none (NO_ADVISORIES), or has no purl or no version, is counted and said. osv-scanner drops in
silence what it does not understand, so nothing it says is taken until a known vulnerability of each ecosystem is found
in the same run, and until it has shown that it reads every advisory on the packages looked at.

Exits 1 when a finding fails, and 2, leaving no report, when the check could not be made.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import traceback
import zipfile
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, unquote

SEMVER = r"\d+\.\d+\.\d+([-+][0-9A-Za-z.+-]*)?"


class Ecosystem(NamedTuple):
    """One that is looked at: its name in OSV, its versions and a package with a vulnerability that must be found."""

    name: str
    version: str
    known: str
    advisory: str


# By the type of its purls.
ECOSYSTEMS = {
    "cargo": Ecosystem(
        "crates.io", SEMVER, "pkg:cargo/time@0.1.42", "RUSTSEC-2020-0071"
    ),
    "maven": Ecosystem(
        "Maven",
        r"[\w.+-]*\d[\w.+-]*",
        "pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1",
        "GHSA-jfh8-c2jp-5v3q",
    ),
    "npm": Ecosystem("npm", SEMVER, "pkg:npm/lodash@4.17.15", "GHSA-35jh-r3h4-6jhm"),
    "pub": Ecosystem("Pub", SEMVER, "pkg:pub/http@0.13.2", "GHSA-4rgh-jx4f-qfcq"),
    "pypi": Ecosystem(
        "PyPI", r"v?\d[\w.+!-]*", "pkg:pypi/pyyaml@5.3", "GHSA-8q59-q68h-6hv4"
    ),
}
NO_ADVISORIES = {"docker", "generic", "github", "oci"}
GITHUB_LABELS = ["LOW", "MODERATE", "HIGH", "CRITICAL"]
RUSTSEC_CATEGORIES = {"unmaintained", "unsound", "notice"}


class CannotCheck(Exception):
    """The check could not be made: why, and the lines that explain it."""

    def __init__(self, why, details=()):
        super().__init__(why)
        self.details = details


def say(text, file=None):
    r"""Prints [text] in one line whatever it holds, so that nothing from an SBOM or a database is a command to GitHub.

    >>> say("1.0\n::error::x ##[error]y")
    1.0\n::error::x ## [error]y
    """
    line = "".join(
        c if c.isprintable() else c.encode("unicode_escape").decode() for c in text
    )
    print(line.replace("##[", "## ["), file=file)


class Package(NamedTuple):
    """A package of one of ECOSYSTEMS, as its purl says it."""

    type: str
    namespace: str
    name: str
    version: str

    @property
    def ecosystem(self):
        return ECOSYSTEMS[self.type].name

    @property
    def full_name(self):
        """Its name in OSV's advisories."""
        separator = ":" if self.type == "maven" else "/"
        return separator.join(filter(None, (self.namespace, self.name)))

    @property
    def key(self):
        """What tells it from another in osv-scanner's answer."""
        return self.ecosystem, folded(self.full_name), self.version

    @property
    def component(self):
        """It in an SBOM for osv-scanner, which goes by the component's name, and not by the purl's."""
        path = "/".join(
            quote(part, safe="") for part in (self.namespace, self.name) if part
        )
        purl = f"pkg:{self.type}/{path}@{quote(self.version, safe='')}"
        return {
            "type": "library",
            "name": self.name,
            "version": self.version,
            "purl": purl,
        }


def folded(name):
    """The [name] of a package whatever its case and separators, which PyPI takes as the same."""
    return re.sub(r"[-_.]+", "-", name).lower()


def split_purl(purl):
    """The type, namespace, name and version of [purl], or None when it is not one.

    >>> split_purl("pkg:npm/%40demo/a@1.0.0%2Bb?x=y#z"), split_purl("pkg:npm/@demo/a")
    (('npm', '@demo', 'a', '1.0.0+b'), ('npm', '@demo', 'a', ''))
    >>> split_purl("npm/a@1"), split_purl("pkg:npm/@1")
    (None, None)
    """
    # The version's @ is not a scope's, which a / goes before.
    match = re.fullmatch(
        r"pkg:/*([A-Za-z][A-Za-z0-9.+-]*)/+([^?#]*?)((?<!/)@[^?#]*)?([?#].*)?",
        purl,
        re.DOTALL,
    )
    if not match:
        return None
    path, version = match[2].strip("/"), match[3] or ""
    # Of several, the last one: an unencoded scope's is before the name.
    if "@" in version[1:]:
        before, _, version = version.rpartition("@")
        path, version = path + before, f"@{version}"
    namespace, _, name = path.rpartition("/")
    if not name or name.startswith("@"):
        return None
    return match[1].lower(), unquote(namespace), unquote(name), unquote(version[1:])


def package_of(component):
    """The package of the SBOM's [component] or, in text, why it is not looked at.

    >>> package_of({"name": "The A", "version": "2", "purl": "pkg:npm/%40demo/a@1.0.0"})
    Package(type='npm', namespace='@demo', name='a', version='1.0.0')
    >>> package_of({"name": "a", "purl": "pkg:npm/a@latest"}), package_of({"name": "a", "purl": "pkg:npm/b/a@1.0.0"})
    ('npm without a version', 'with an invalid purl')
    """
    if not component.get("purl"):
        return "without a purl"
    parts = split_purl(component["purl"])
    if not parts:
        return "with an invalid purl"
    kind, namespace, name, version = parts
    if kind not in ECOSYSTEMS:
        return f"pkg:{kind}"
    namespaces = {"npm": r"(@[\w.~-]+)?", "maven": r"[\w.-]+"}
    if not re.fullmatch(namespaces.get(kind, ""), namespace, re.ASCII):
        return "with an invalid purl"
    if not re.fullmatch(r"[\w.~!'()*-]+", name, re.ASCII):
        return "with an invalid purl"
    if not re.fullmatch(ECOSYSTEMS[kind].version, version, re.ASCII):
        return f"{ECOSYSTEMS[kind].name} without a version"
    return Package(kind, namespace, name, version)


def tables(config, key, path):
    """The tables [[key]] of [config], which is the file [path]."""
    entries = config.get(key, [])
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise CannotCheck(f"{path}: {key} is not a list of tables: [[{key}]]")
    return entries


def read_exceptions(path):
    """The exceptions of the file [path], each id with its reason and its last day or moment."""
    try:
        config = tomllib.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise CannotCheck(f"{path}: {error}") from error
    for override in tables(config, "PackageOverrides", path):
        if override.get("ignore") or override.get("vulnerability"):
            raise CannotCheck(
                f"{path}: PackageOverrides ignores a whole package: except each vulnerability in IgnoredVulns"
            )
    exceptions = {}
    for entry in tables(config, "IgnoredVulns", path):
        name, reason, until = map(entry.get, ("id", "reason", "effectiveUntil"))
        if not isinstance(name, str) or not name:
            raise CannotCheck(f"{path}: an exception has no `id`")
        if not isinstance(reason, str) or not reason.strip():
            raise CannotCheck(f"{path}: the exception {name} has no `reason`")
        if not isinstance(until, date):
            raise CannotCheck(
                f"{path}: the exception {name} has no date in `effectiveUntil`"
            )
        if name in exceptions:
            raise CannotCheck(f"{path}: the exception {name} is there twice")
        exceptions[name] = (reason, until)
    return exceptions


def expired(until, now):
    """Whether [until], a day that counts whole or a moment, in UTC unless it says another zone, is past at [now].

    >>> now = datetime(2027, 1, 2, 9, tzinfo=UTC)
    >>> expired(date(2027, 1, 2), now), expired(date(2027, 1, 1), now), expired(datetime(2027, 1, 2, 8), now)
    (False, True, True)
    """
    if not isinstance(until, datetime):
        return until < now.date()
    return (until if until.tzinfo else until.replace(tzinfo=UTC)) <= now


def shipped(components, path):
    """Each of [components], of the SBOM [path], and of those nested in them, but the excluded."""
    if not isinstance(components, list):
        raise CannotCheck(f"{path}: `components` is not a list")
    for component in components:
        if not isinstance(component, dict):
            raise CannotCheck(f"{path}: a component is not an object")
        if not isinstance(component.get("purl", ""), str):
            raise CannotCheck(f"{path}: a component's `purl` is not text")
        if component.get("scope") != "excluded":
            yield component
            yield from shipped(component.get("components", []), path)


def read_sbom(path):
    """The packages that the SBOM [path] ships, and why each other component is not looked at."""
    try:
        sbom = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise CannotCheck(f"{path}: {error}") from error
    if not isinstance(sbom, dict) or sbom.get("bomFormat") != "CycloneDX":
        raise CannotCheck(f"{path}: not a CycloneDX SBOM in JSON")
    packages, others = set(), {}
    for component in shipped(sbom.get("components", []), path):
        package = package_of(component)
        if isinstance(package, Package):
            packages.add(package)
        # A file is not a package, unless it has a purl.
        elif component.get("purl") or component.get("type") != "file":
            which = component.get("purl") or json.dumps(
                [component.get("name"), component.get("version")]
            )
            others[which] = package
    unsupported = {
        why
        for why in others.values()
        if why.startswith("pkg:") and why.removeprefix("pkg:") not in NO_ADVISORIES
    }
    if unsupported:
        raise CannotCheck(
            f"{path}: {', '.join(sorted(unsupported))}: not supported yet, and may have advisories"
        )
    if not packages:
        raise CannotCheck(f"{path}: no package that can be looked at")
    return packages, others


def osv_scanner(sboms, folder, databases, download):
    """What osv-scanner says of each of [sboms], sets of packages, by package: the advisories it is in, grouped."""
    files = []
    for number, packages in enumerate(sboms):
        files.append(folder / f"{number}.cdx.json")
        sbom = {"bomFormat": "CycloneDX", "specVersion": "1.6", "version": 1}
        sbom["components"] = [package.component for package in sorted(packages)]
        files[-1].write_text(json.dumps(sbom))
    # An empty configuration: what it ignored would not be told.
    config = folder / "osv-scanner.toml"
    config.touch()
    command = ["osv-scanner", "scan", "source", "--offline-vulnerabilities"]
    command += ["--download-offline-databases"] if download else []
    command += ["--no-resolve", "--all-packages", "--all-vulns", "--format", "json"]
    command += ["--config", str(config)]
    for file in files:
        command += ["--lockfile", str(file)]
    run = subprocess.run(
        command,
        cwd=folder,
        env=os.environ | {"OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": str(databases)},
        capture_output=True,
        text=True,
        check=False,
    )
    # It exits 1 both for a finding and for a finding with a database missing: the databases that are there say which.
    found = {file.parent.name for file in databases.glob("*/*/all.zip")}
    if missing := sorted({p.ecosystem for of_one in sboms for p in of_one} - found):
        raise CannotCheck(
            f"no database for {', '.join(missing)}", run.stderr.splitlines()
        )
    failed = CannotCheck(
        f"osv-scanner exited {run.returncode}", run.stderr.splitlines()
    )
    if run.returncode not in (0, 1):
        raise failed
    try:
        results = json.loads(run.stdout)["results"] or []
    except (ValueError, KeyError) as error:
        raise failed from error
    answers = [{} for _ in files]
    for result in results:
        answer = answers[files.index(Path(result["source"]["path"]))]
        for entry in result["packages"]:
            package = entry["package"]
            key = package["ecosystem"], folded(package["name"]), package["version"]
            answer[key] = entry
    for packages, answer in zip(sboms, answers, strict=True):
        if lost := sorted(p for p in packages if p.key not in answer):
            names = ", ".join(f"{p.full_name} {p.version}" for p in lost)
            raise CannotCheck(f"osv-scanner says nothing of {names}")
    return answers


def read_database(path, names):
    """The advisories in force, in the database [path], on packages with [names], folded; every one is read."""
    advisories = []
    try:
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                # Reading one checks its CRC.
                advisory = json.loads(archive.read(entry))
                if not isinstance(advisory["id"], str):
                    raise TypeError(f"{entry.filename} has no id")
                affected = advisory.get("affected") or []
                on = {folded(a.get("package", {}).get("name", "")) for a in affected}
                if on & names and not advisory.get("withdrawn"):
                    advisories.append(advisory)
    except Exception as error:
        raise CannotCheck(
            f"the database for {path.parent.name} is damaged: {error!r}"
        ) from error
    return advisories


def read_by_osv_scanner(advisories, folder):
    """The highest CVSS, or "", of each of [advisories], by type of purl: osv-scanner must have read every one.

    Each goes in a database made for this, whole and affecting a package of its own besides.
    """
    probes = {}
    for kind, of_kind in advisories.items():
        name = ECOSYSTEMS[kind].name
        path = folder / "databases" / "osv-scalibr" / name / "all.zip"
        path.parent.mkdir(parents=True)
        with zipfile.ZipFile(path, "w") as archive:
            for number, advisory in enumerate(of_kind):
                namespace = "xoa-base" if kind == "maven" else ""
                probe = Package(kind, namespace, f"xoa-base-probe-{number}", "1.0.0")
                probes[probe] = advisory["id"]
                package = {"ecosystem": name, "name": probe.full_name}
                affected = [
                    *advisory["affected"],
                    {"package": package, "versions": [probe.version]},
                ]
                archive.writestr(
                    f"{number}.json", json.dumps(advisory | {"affected": affected})
                )
    [answer] = osv_scanner([set(probes)], folder, folder / "databases", download=False)
    scores = {}
    for probe, advisory in probes.items():
        groups = answer[probe.key].get("groups") or []
        if advisory not in [i for group in groups for i in group["ids"]]:
            raise CannotCheck(f"osv-scanner does not understand {advisory}")
        scores[advisory] = groups[0]["max_severity"]
    return scores


def scan(packages, folder):
    """osv-scanner's answer on [packages], and the highest CVSS of each advisory that may be in it."""
    kinds = {package.type for package in packages}
    known = {kind: package_of({"purl": ECOSYSTEMS[kind].known}) for kind in kinds}
    databases = folder / "databases"
    safeguard, answer = osv_scanner(
        [set(known.values()), packages], folder, databases, download=True
    )
    for kind, package in known.items():
        groups = safeguard[package.key].get("groups") or []
        if ECOSYSTEMS[kind].advisory not in [i for g in groups for i in g["ids"]]:
            raise CannotCheck(
                f"osv-scanner does not find {ECOSYSTEMS[kind].advisory} in {ECOSYSTEMS[kind].known}"
            )
    advisories = {}
    for kind in sorted(kinds):
        [path] = databases.glob(f"*/{ECOSYSTEMS[kind].name}/all.zip")
        names = {folded(p.full_name) for p in packages if p.type == kind}
        advisories[kind] = read_database(path, names | {folded(known[kind].full_name)})
    probes = folder / "probes"
    probes.mkdir()
    return answer, read_by_osv_scanner(advisories, probes)


def covered(advisories, exceptions):
    """The ids of those of [advisories], all in one group, that [exceptions], ids too, cover.

    An exception covers the advisory it names with its aliases, and any other on the same vulnerability; not one that
    joins it to another, with a second CVE or a second advisory of GitHub's.

    >>> a = {"id": "GHSA-a", "aliases": ["CVE-1"]}
    >>> b = {"id": "GHSA-b", "aliases": ["CVE-2"]}
    >>> both = {"id": "PYSEC-1", "aliases": ["CVE-1", "CVE-2"]}
    >>> sorted(covered([a, b, both], {"CVE-1"})), sorted(covered([a, b, both], {"CVE-1", "GHSA-b"}))
    (['GHSA-a'], ['GHSA-a', 'GHSA-b', 'PYSEC-1'])
    >>> sorted(covered([a, {"id": "PYSEC-2", "aliases": ["GHSA-a"]}], {"CVE-1"}))
    ['GHSA-a', 'PYSEC-2']
    """

    def kind(name):
        return name.partition("-")[0]

    names, ids = set(exceptions), set()
    while True:
        for advisory in advisories:
            own = {advisory["id"], *advisory.get("aliases", [])}
            kinds = {kind(name) for name in own & names}
            others = {name for name in own - names if kind(name) in kinds}
            is_covered = advisory["id"] in names or (kinds and not others)
            if is_covered and advisory["id"] not in ids:
                ids.add(advisory["id"])
                names |= own
                break
        else:
            return ids


def severity(advisories, score):
    """The level of [advisories], on one vulnerability with that highest CVSS [score], and whether it fails.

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
        for a in advisories
        if a["id"].startswith("GHSA-")
        and (label := (a.get("database_specific") or {}).get("severity"))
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
        for a in advisories
        if a["id"].startswith("RUSTSEC-")
        for affected in a.get("affected", [])
    }
    if known := sorted(RUSTSEC_CATEGORIES & categories):
        return known[0], False
    return "no severity", True


def fixes(advisories, package):
    """The versions of [package] that fix [advisories], the lowest first."""
    versions = {
        event["fixed"]
        for a in advisories
        for affected in a.get("affected", [])
        if affected.get("package", {}).get("ecosystem") == package.ecosystem
        and folded(affected["package"]["name"]) == folded(package.full_name)
        for versions_range in affected.get("ranges", [])
        if versions_range.get("type") != "GIT"
        for event in versions_range.get("events", [])
        if "fixed" in event
    }
    return sorted(versions, key=lambda v: ([int(n) for n in re.findall(r"\d+", v)], v))


def findings_of(package, entry, scores, in_force):
    """The findings of [package] in osv-scanner's [entry]: each vulnerability once, whatever its names.

    What the exceptions [in_force] cover of one goes apart from what they do not.
    """
    for group in entry.get("groups") or []:
        advisories = [v for v in entry["vulnerabilities"] if v["id"] in group["ids"]]
        excepted = covered(advisories, in_force)
        for is_excepted in (True, False):
            part = [a for a in advisories if (a["id"] in excepted) == is_excepted]
            if not part:
                continue
            level, fails = severity(
                part, max((scores[a["id"]] for a in part), key=lambda s: float(s or -1))
            )
            names = {name for a in part for name in (a["id"], *a.get("aliases", []))}
            # GitHub's advisory gives its name, then RustSec's.
            name = min(
                (a["id"] for a in part),
                key=lambda i: (not i.startswith("GHSA-"), not i.startswith("RUST"), i),
            )
            yield {
                "id": name,
                "aliases": sorted(names - {name}),
                "ecosystem": package.ecosystem,
                "package": package.full_name,
                "version": package.version,
                "severity": level,
                "result": "excepted" if is_excepted else "fails" if fails else "said",
                "fixed": fixes(part, package),
                "link": f"https://osv.dev/vulnerability/{quote(name)}",
            }


def counted(names):
    """How many times each of [names] is there, as text."""
    return ", ".join(
        f"{count} {name}" for name, count in sorted(Counter(names).items())
    )


def say_finding(finding, exceptions, in_force):
    """Says the [finding], and the [exceptions] that name it, those not [in_force] too."""
    fixed = " or ".join(finding["fixed"])
    say(
        f"{finding['result']}: {finding['ecosystem']} {finding['package']} {finding['version']}: "
        f"{finding['id']} ({finding['severity']}), "
        f"{f'fixed in {fixed}' if fixed else 'no version fixes it'}: {finding['link']}"
    )
    for name in (finding["id"], *finding["aliases"]):
        if name in exceptions:
            reason, until = exceptions[name]
            state = f"until {until}" if name in in_force else f"expired after {until}"
            if name in in_force and finding["result"] != "excepted":
                state += ", does not cover all that this is"
            say(f"  exception {name}, {state}: {reason}")


def check(paths, config, report):
    """Says the findings of the SBOMs in [paths], leaves them in [report] and returns whether any fails."""
    now = datetime.now(UTC)
    exceptions = read_exceptions(config) if config else {}
    in_force = {i for i, (_, until) in exceptions.items() if not expired(until, now)}
    packages, others = set(), {}
    for path in paths:
        of_one, others_of_one = read_sbom(path)
        packages |= of_one
        others |= others_of_one
    with tempfile.TemporaryDirectory() as folder:
        answer, scores = scan(packages, Path(folder).resolve())

    findings = sorted(
        (
            finding
            for package in packages
            for finding in findings_of(package, answer[package.key], scores, in_force)
        ),
        key=lambda f: (f["ecosystem"], f["package"], f["version"], f["id"]),
    )
    for finding in findings:
        say_finding(finding, exceptions, in_force)
    named = {name for f in findings for name in (f["id"], *f["aliases"])}
    for name in sorted(exceptions.keys() - named):
        say(f"the exception {name} is for nothing found: take it out of {config}")
    say(f"looked at: {counted(package.ecosystem for package in packages)}")
    if others:
        say(f"could not be looked at: {counted(others.values())}")

    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(findings, indent=2) + "\n")
    return any(finding["result"] == "fails" for finding in findings)


def main():
    parser = argparse.ArgumentParser(
        description="Known vulnerabilities in what CycloneDX SBOMs list"
    )
    parser.add_argument(
        "--config", default="", help="the osv-scanner.toml with the exceptions"
    )
    parser.add_argument(
        "--report", type=Path, required=True, help="where the findings are left"
    )
    parser.add_argument("sboms", nargs="*")
    arguments = parser.parse_args()
    # The findings before the last line, which goes to standard error.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        arguments.report.unlink(missing_ok=True)
        if not arguments.sboms:
            raise CannotCheck("no SBOM: VULNERABILITIES_SBOMS names them")
        fails = check(arguments.sboms, arguments.config, arguments.report)
    # Any error at all: Python would exit 1, which is a finding's.
    except Exception as error:  # noqa: BLE001
        known = isinstance(error, CannotCheck)
        why = str(error) if known else f"an error of its own, {error!r}"
        say(f"vulnerabilities: not checked: {why}", file=sys.stderr)
        for line in error.details if known else traceback.format_exc().splitlines():
            say(f"| {line}", file=sys.stderr)
        return 2
    if fails:
        say("vulnerabilities: something fails, above", file=sys.stderr)
        return 1
    say("vulnerabilities: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
