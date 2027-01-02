#!/usr/bin/env python3
"""From github.com/xoadev/xoa-base (vulnerabilities/check.py): change it here.

Looks for known vulnerabilities in the packages that CycloneDX SBOMs list, with osv-scanner and OSV's databases, which
are downloaded and compared on this machine: the list is sent to nobody. A package is what its purl says. A component
with `scope: excluded`, and what is nested in it, is not shipped and is not looked at.

- High or critical fails: by the label of GitHub's advisory or, without one, a CVSS of 7 or more.
- Medium or low is said, and so is what RustSec calls `unmaintained`, `unsound` or `notice` and has no severity.
- With neither a severity nor such a category it fails: nobody has said that it is minor.
- In a package of Debian's only what its release has a fix for fails (`debian_fails`): the rest is said, by package. An
  advisory of its security team's (DSA, DLA) has the severity of the CVEs it names, and is said when it names none.

An exception is an [[IgnoredVulns]] of osv-scanner.toml, with the `id` of the vulnerability or an alias of it, a
`reason` and an `effectiveUntil`, all three demanded, and it counts through that day, in UTC. They are applied here, and
osv-scanner is given none.

A package of Debian's is compared by its source package, which its advisories are about, and with those of its release
alone. A release that is not known, or whose vulnerabilities without a fix OSV does not have, stops the check.

It looks at the ecosystems of ECOSYSTEMS. What is of another one that may have advisories stops the check, rather than
pass unseen, and so do a purl or a version that are not understood; what is of NOT_LOOKED_AT, or has no purl or no
version at all, is counted and said. osv-scanner drops in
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
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, unquote

# Those that osv-scanner compares: it takes for 0, or for something else, what it cannot read.
SEMVER = r"v?\d+(\.\d+){0,2}([-+][0-9A-Za-z.+-]*)?"
# Any text has its place in Maven's order, but for the names that stand for another version.
MAVEN = r"(?!(latest|release|snapshot|unknown|unspecified)$)[\w.+-]+"
DEBIAN = r"(\d+:)?\d[\w.+~-]*"
# The releases that a purl may say by their name.
DEBIAN_RELEASES = {"bookworm": "12", "trixie": "13", "forky": "14"}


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
    "deb": Ecosystem(
        "Debian",
        DEBIAN,
        "pkg:deb/debian/openssl@3.0.14-1~deb12u1?arch=source&distro=debian-12",
        "DSA-5764-1",
    ),
    "maven": Ecosystem(
        "Maven",
        MAVEN,
        "pkg:maven/org.apache.logging.log4j/log4j-core@2.14.1",
        "GHSA-jfh8-c2jp-5v3q",
    ),
    "npm": Ecosystem("npm", SEMVER, "pkg:npm/lodash@4.17.15", "GHSA-35jh-r3h4-6jhm"),
    "pub": Ecosystem("Pub", SEMVER, "pkg:pub/http@0.13.2", "GHSA-4rgh-jx4f-qfcq"),
    "swift": Ecosystem(
        "SwiftURL",
        SEMVER,
        "pkg:swift/github.com/apple/swift-nio-http2@1.19.1",
        "GHSA-w3f6-pc54-gfw7",
    ),
}
# What is in no ecosystem of OSV's, and GitHub's repositories, where it has advisories of some actions.
NOT_LOOKED_AT = {"docker", "generic", "github", "oci"}
# What is added to the severity of what Debian says that has no effect on its package.
UNIMPORTANT = ", unimportant to Debian"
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
    # Of Debian: its advisories are on one.
    release: str = ""

    @property
    def ecosystem(self):
        """Its ecosystem in OSV's advisories."""
        name = ECOSYSTEMS[self.type].name
        return f"{name}:{self.release}" if self.release else name

    @property
    def full_name(self):
        """Its name in OSV's advisories."""
        if self.type == "deb":
            return self.name
        separator = ":" if self.type == "maven" else "/"
        return separator.join(filter(None, (self.namespace, self.name)))

    @property
    def key(self):
        """What tells it from another in osv-scanner's answer."""
        return self.ecosystem, folded(self.type, self.full_name), self.version

    @property
    def component(self):
        """It in an SBOM for osv-scanner, which goes by the component's name, and not by the purl's."""
        path = "/".join(
            quote(part, safe="/") for part in (self.namespace, self.name) if part
        )
        purl = f"pkg:{self.type}/{path}@{quote(self.version, safe='')}"
        if self.release:
            purl += f"?arch=source&distro=debian-{self.release}"
        return {
            "type": "library",
            "name": self.name,
            "version": self.version,
            "purl": purl,
        }


def folded(kind, name):
    """The [name] of a package, of that [kind] of purl, as its registry tells it from the others.

    >>> folded("npm", "A_b.c"), folded("cargo", "A_b"), folded("swift", "github.com/A/b_c")
    ('A_b.c', 'a-b', 'github.com/a/b_c')
    """
    if kind == "cargo":
        return name.lower().replace("_", "-")
    return name.lower() if kind == "swift" else name


def split_purl(purl):
    """The type of [purl] and its namespace, name and version, or None when it is not one.

    >>> split_purl("pkg:npm/%40demo/a@1.0.0%2Bb?x=y#z"), split_purl("PKG://NPM/@demo/a")
    (('npm', '@demo', 'a', '1.0.0+b'), ('npm', '@demo', 'a', ''))
    >>> split_purl("pkg:npm/%40demo%2Fa@1.0.0"), split_purl("npm/a@1")
    (('npm', '@demo', 'a', '1.0.0'), None)
    """
    match = re.fullmatch(
        r"pkg:/*([a-z][a-z0-9.+-]*)/+([^?#]+)([?#].*)?", purl, re.IGNORECASE | re.DOTALL
    )
    if not match:
        return None
    # The version's @ is the last one, and not a scope's, which goes after a / or first.
    path, version = re.fullmatch(
        r"(.*?)(?:(?<=[^/])@([^@]*))?", match[2], re.DOTALL
    ).groups()
    path = re.sub("/+", "/", unquote(path)).strip("/")
    namespace, _, name = path.rpartition("/")
    return match[1].lower(), namespace, name, unquote(version or "")


def qualifiers(purl):
    """Those of [purl], by name.

    >>> qualifiers("pkg:deb/debian/a@1?arch=amd64&upstream=b%401%2B2#c")
    {'arch': 'amd64', 'upstream': 'b@1+2'}
    """
    query = purl.partition("#")[0].partition("?")[2]
    pairs = (field.partition("=") for field in query.split("&") if field)
    return {key.lower(): unquote(value) for key, _, value in pairs}


def debian_source(purl, namespace, name, version):
    """The source package, in its release of Debian, of the package [name] that [purl] says.

    >>> libc = "pkg:deb/debian/libc6@2.36-9?arch=amd64&upstream=glibc&distro=debian-12.5"
    >>> debian_source(libc, "debian", "libc6", "2.36-9")
    Package(type='deb', namespace='debian', name='glibc', version='2.36-9', release='12')
    >>> perl = "pkg:deb/debian/perl@5.36.0-7+b1?distro=bookworm&upstream=perl%405.36.0-7"
    >>> debian_source(perl, "debian", "perl", "5.36.0-7+b1").version
    '5.36.0-7'
    """
    if namespace.lower() != "debian":
        raise CannotCheck(f"{purl}: of {namespace or 'no distribution'}, not of Debian")
    said = qualifiers(purl)
    distro = said.get("distro", "").lower().removeprefix("debian-")
    # A point release's advisories are its release's.
    numbered = re.fullmatch(r"(\d+)(\.\d+)*", distro, re.ASCII)
    release = numbered[1] if numbered else DEBIAN_RELEASES.get(distro)
    if not release:
        raise CannotCheck(f"{purl}: its release of Debian is not known")
    source, _, source_version = said.get("upstream", "").partition("@")
    source, version = source or name, source_version or version
    if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", source):
        raise CannotCheck(f"{purl}: not the name of a package of Debian")
    return Package("deb", "debian", source, version, release)


def package_of(component):
    """The package of the SBOM's [component] or, in text, why it is not looked at.

    >>> package_of({"name": "The A", "version": "2", "purl": "pkg:npm/%40demo/a@1.0.0"})
    Package(type='npm', namespace='@demo', name='a', version='1.0.0', release='')
    >>> package_of({"version": "v1.2-rc.1", "purl": "pkg:cargo/a"}).version, package_of({"purl": "pkg:npm/a"})
    ('1.2.0-rc.1', 'npm without a version')
    >>> package_of({"purl": "pkg:swift/github.com/Demo/A.git@1.0.0"}).full_name
    'github.com/demo/a'
    >>> package_of({"purl": "pkg:swift/github.com/demo/a@" + "4a" * 20})
    'SwiftURL without a version'
    >>> package_of({"purl": "pkg:npm/a@latest"})
    Traceback (most recent call last):
    check.CannotCheck: pkg:npm/a@latest: its version is not understood: latest
    """
    purl = component.get("purl")
    if not purl:
        return "without a purl"
    parts = split_purl(purl)
    if not parts:
        raise CannotCheck(f"{purl}: not a purl")
    kind, namespace, name, version = parts
    if kind in NOT_LOOKED_AT:
        return f"pkg:{kind}"
    if kind not in ECOSYSTEMS:
        raise CannotCheck(
            f"pkg:{kind}: not supported yet, and may have advisories: {purl}"
        )
    version = version or component.get("version") or ""
    if kind == "deb":
        package = debian_source(purl, namespace, name, version)
        if not package.version:
            return "Debian without a version"
        if not re.fullmatch(DEBIAN, package.version, re.ASCII):
            raise CannotCheck(
                f"{purl}: its version is not understood: {package.version}"
            )
        return package
    namespaces = {
        "npm": r"(@[\w.~-]+)?",
        "maven": r"[\w.-]+",
        "swift": r"[\w.-]+(:\d+)?(/[\w.~-]+)+",
    }
    if not (
        re.fullmatch(namespaces.get(kind, ""), namespace, re.ASCII)
        and re.fullmatch(r"[\w.~!'()*-]+", name, re.ASCII)
    ):
        raise CannotCheck(f"{purl}: not the name of a package of {kind}")
    if kind == "pub":
        # Its registry has them in lower case alone.
        name = name.lower()
    if kind == "swift":
        # A repository's address, which is the same in any case and with its .git or without it.
        namespace, name = namespace.lower(), name.lower().removesuffix(".git")
        # What is pinned to a branch or a commit has the commit's hash, which no advisory's range can be compared with.
        if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", version):
            version = ""
    if not version:
        return f"{ECOSYSTEMS[kind].name} without a version"
    if not re.fullmatch(ECOSYSTEMS[kind].version, version, re.ASCII | re.IGNORECASE):
        raise CannotCheck(f"{purl}: its version is not understood: {version}")
    if ECOSYSTEMS[kind].version == SEMVER:
        # Whole, as the lists of versions of some advisories have it.
        numbers, rest = re.fullmatch(r"v?([\d.]+)(.*)", version, re.IGNORECASE).groups()
        version = ".".join([*numbers.split("."), "0", "0"][:3]) + rest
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
        for field in ("purl", "version"):
            if not isinstance(component.get(field) or "", str):
                raise CannotCheck(f"{path}: a component's `{field}` is not text")
        if component.get("scope") != "excluded":
            yield component
            yield from shipped(component.get("components", []), path)


def read_sbom(path):
    """The packages that the SBOM [path] ships, why each other component is not looked at and which packages have no source.

    These are Debian's, when the SBOM says the source of none: one that says some leaves out those of the same name.
    """
    try:
        sbom = json.loads(Path(path).read_text())
    except (OSError, ValueError) as error:
        raise CannotCheck(f"{path}: {error}") from error
    if not isinstance(sbom, dict) or sbom.get("bomFormat") != "CycloneDX":
        raise CannotCheck(f"{path}: not a CycloneDX SBOM in JSON")
    packages, others, wrong = set(), {}, {}
    says_sources = False
    for component in shipped(sbom.get("components", []), path):
        try:
            package = package_of(component)
        except CannotCheck as error:
            wrong[str(error)] = None
            continue
        if isinstance(package, Package):
            packages.add(package)
            said = qualifiers(component["purl"])
            says_sources |= package.type == "deb" and (
                bool(said.get("upstream")) or said.get("arch") == "source"
            )
        # A file is not a package, unless it has a purl.
        elif component.get("purl") or component.get("type") != "file":
            which = component.get("purl") or json.dumps(
                [component.get("name"), component.get("version")]
            )
            others[which] = package
    if wrong:
        raise CannotCheck(f"{path}: {len(wrong)} packages cannot be looked at", wrong)
    if not packages:
        raise CannotCheck(f"{path}: no package that can be looked at")
    debian = {p for p in packages if p.type == "deb"}
    return packages, others, set() if says_sources else debian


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
    names = {ECOSYSTEMS[p.type].name for of_one in sboms for p in of_one}
    if missing := sorted(names - found):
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
            kind = split_purl(package["purl"])[0]
            name = folded(kind, package["name"])
            answer[package["ecosystem"], name, package["version"]] = entry
    for packages, answer in zip(sboms, answers, strict=True):
        if lost := sorted(p for p in packages if p.key not in answer):
            names = ", ".join(f"{p.full_name} {p.version}" for p in lost)
            raise CannotCheck(f"osv-scanner says nothing of {names}")
    return answers


@contextmanager
def reading(path):
    """Any error while the database [path] is read is that it is damaged."""
    try:
        yield
    except Exception as error:
        raise CannotCheck(
            f"the database for {path.parent.name} is damaged: {error!r}"
        ) from error


def fold_names(path, kind):
    """Leaves the names of the database [path], of packages of [kind], folded: osv-scanner takes them as written."""
    with reading(path):
        with zipfile.ZipFile(path) as archive:
            advisories = {
                e.filename: json.loads(archive.read(e)) for e in archive.infolist()
            }
        for advisory in advisories.values():
            for affected in advisory.get("affected") or []:
                if package := affected.get("package"):
                    package["name"] = folded(kind, package["name"])
    with zipfile.ZipFile(path, "w") as archive:
        for name, advisory in advisories.items():
            archive.writestr(name, json.dumps(advisory))


def read_database(path, packages, known):
    """The advisories in force, in the database [path], on [packages], all of one type, or [known]; every one is read."""
    on = {p.key[:2] for p in {*packages, known}}
    advisories, unfixed = [], set()
    with reading(path), zipfile.ZipFile(path) as archive:
        for entry in archive.infolist():
            # Reading one checks its CRC.
            advisory = json.loads(archive.read(entry))
            if not isinstance(advisory["id"], str):
                raise TypeError(f"{entry.filename} has no id")
            if advisory.get("withdrawn"):
                continue
            named = [a.get("package", {}) for a in advisory.get("affected") or []]
            if advisory["id"].startswith("DEBIAN-"):
                unfixed.update(p.get("ecosystem") for p in named)
            if on & {
                (p.get("ecosystem"), folded(known.type, p.get("name", "")))
                for p in named
            }:
                advisories.append(advisory)
    # Of an old release OSV only keeps what was fixed: a package with no fix would pass for a clean one.
    if known.type == "deb" and (
        old := sorted({p.ecosystem for p in packages} - unfixed)
    ):
        raise CannotCheck(
            f"OSV does not have the vulnerabilities without a fix of {', '.join(old)}"
        )
    return advisories


def read_by_osv_scanner(advisories, releases, folder):
    """The highest CVSS, or "", of each of [advisories], by type of purl: osv-scanner must have read every one.

    Each goes in a database made for this, whole and affecting a package of its own besides; of Debian's, one in each of
    [releases], which so are known to osv-scanner.
    """
    probes = {}
    namespaces = {"deb": "debian", "maven": "xoa-base", "swift": "xoa-base"}
    for kind, of_kind in advisories.items():
        name = ECOSYSTEMS[kind].name
        path = folder / "databases" / "osv-scalibr" / name / "all.zip"
        path.parent.mkdir(parents=True)
        with zipfile.ZipFile(path, "w") as archive:
            for number, advisory in enumerate(of_kind):
                affected = [*advisory["affected"]]
                for release in releases if kind == "deb" else [""]:
                    probe = Package(
                        kind,
                        namespaces.get(kind, ""),
                        f"xoa-base-probe-{number}",
                        "1.0.0",
                        release,
                    )
                    probes[probe] = advisory["id"]
                    package = {"ecosystem": probe.ecosystem, "name": probe.full_name}
                    affected.append({"package": package, "versions": [probe.version]})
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
    """osv-scanner's answer on [packages], the highest CVSS of each advisory that may be in it and those that say no version."""
    kinds = {package.type for package in packages}
    known = {kind: package_of({"purl": ECOSYSTEMS[kind].known}) for kind in kinds}
    databases = folder / "databases"
    download = True
    if "swift" in kinds:
        # Downloaded apart, to be changed before the comparison; the rest too, which a second download would undo.
        osv_scanner([set(known.values())], folder, databases, download)
        download = False
        [path] = databases.glob(f"*/{ECOSYSTEMS['swift'].name}/all.zip")
        fold_names(path, "swift")
    safeguard, answer = osv_scanner(
        [set(known.values()), packages], folder, databases, download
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
        of_kind = {p for p in packages if p.type == kind}
        advisories[kind] = read_database(path, of_kind, known[kind])
    probes = folder / "probes"
    probes.mkdir()
    releases = sorted({p.release for p in packages if p.release})
    return (
        answer,
        read_by_osv_scanner(advisories, releases, probes),
        without_versions(advisories, packages),
    )


def link(advisory):
    """The page of the [advisory] with that id."""
    return f"https://osv.dev/vulnerability/{quote(advisory)}"


def affected_by(advisory, package):
    """What [advisory] says of [package], whichever its version."""
    for affected in advisory.get("affected") or []:
        on = affected.get("package", {})
        if on.get("ecosystem") == package.ecosystem and package.key[1] == folded(
            package.type, on.get("name", "")
        ):
            yield affected


def without_versions(advisories, packages):
    """The [advisories], by type of purl, that are on one of [packages] and do not say which versions: none matches."""
    found = sorted(
        {
            (package.ecosystem, package.full_name, advisory["id"])
            for package in packages
            for advisory in advisories[package.type]
            for affected in affected_by(advisory, package)
            if not affected.get("versions")
            and not any(
                r.get("events") and r.get("type") != "GIT"
                for r in affected.get("ranges") or []
            )
        }
    )
    return [
        {"id": i, "ecosystem": ecosystem, "package": name, "link": link(i)}
        for ecosystem, name, i in found
    ]


def covered(advisories, exceptions):
    """The ids of those of [advisories], all in one group, that [exceptions], ids too, cover.

    An exception covers the advisory it names with its aliases, and any other on the same vulnerability; not one that
    joins it to another, with a second CVE, a second advisory of GitHub's or one of [advisories] that is not covered.

    >>> a = {"id": "GHSA-a", "aliases": ["CVE-1"]}
    >>> b = {"id": "GHSA-b", "aliases": ["CVE-2"]}
    >>> both = {"id": "PYSEC-1", "aliases": ["CVE-1", "CVE-2"]}
    >>> sorted(covered([a, b, both], {"CVE-1"})), sorted(covered([a, b, both], {"CVE-1", "GHSA-b"}))
    (['GHSA-a'], ['GHSA-a', 'GHSA-b', 'PYSEC-1'])
    >>> sorted(covered([a, {"id": "PYSEC-2", "aliases": ["GHSA-a"]}], {"CVE-1"}))
    ['GHSA-a', 'PYSEC-2']
    >>> joins = {"id": "PYSEC-9", "aliases": ["CVE-1", "GHSA-b"]}
    >>> covered([joins, b], {"CVE-1"}), covered([joins, b], {"PYSEC-9"})
    (set(), {'PYSEC-9'})
    """

    def of_kinds(names, like):
        kinds = {name.partition("-")[0] for name in like}
        return {name for name in names if name.partition("-")[0] in kinds}

    own = {a["id"]: {a["id"], *(a.get("aliases") or [])} for a in advisories}
    excepted = set(exceptions) & set().union(*own.values())
    names = excepted.union(*(own[i] for i in excepted if i in own))
    ids = excepted & own.keys()
    # Each one on what is covered already makes its id known to the next.
    while more := [
        i
        for i in sorted(own.keys() - ids)
        if own[i] & names and of_kinds(own[i] - {i}, names) <= names
    ]:
        ids.add(more[0])
        names.add(more[0])
    while joined := {i for i in ids - excepted if (own[i] & own.keys()) - ids}:
        ids -= joined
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
    """The versions of [package] that fix [advisories], the lowest first.

    Of every range, one that its version is not in too; of Debian's, no advisory has more than one for a release.
    """
    versions = {
        event["fixed"]
        for a in advisories
        for affected in affected_by(a, package)
        for versions_range in affected.get("ranges", [])
        if versions_range.get("type") != "GIT"
        for event in versions_range.get("events", [])
        if "fixed" in event
    }
    return sorted(versions, key=lambda v: ([int(n) for n in re.findall(r"\d+", v)], v))


def debian_fails(fails, fixed):
    """Whether a finding in a package of Debian's fails: [fails] is what its severity says, and [fixed] its release's fixes.

    What Debian has not fixed would stop every release of an image, with nothing that the project can do. It starts to
    fail the day there is a fix.
    """
    return fails and bool(fixed)


def debian_groups(package, entry, scores):
    """The groups of advisories in osv-scanner's [entry] on [package], of Debian's, each with its CVSS.

    An advisory of the security team's is there for what it adds: the CVEs it names whose own records are not in [entry],
    or are with no fix. It has the highest of their [scores], "" when one has none, and None when it names no CVE.
    """
    advisories = entry.get("vulnerabilities") or []
    fixed = {a["id"] for a in advisories if fixes([a], package)}
    for advisory in advisories:
        cves = [u for u in advisory.get("upstream") or [] if u.startswith("CVE-")]
        score = scores[advisory["id"]] if cves else None
        if not advisory["id"].startswith("DEBIAN-") and cves:
            cves = [cve for cve in cves if f"DEBIAN-{cve}" not in fixed]
            if not cves:
                continue
            of_cves = [scores.get(f"DEBIAN-{cve}", "") for cve in cves]
            score = max(of_cves, key=float) if all(of_cves) else ""
        # So that an exception may name the CVE.
        aliases = sorted({*(advisory.get("aliases") or []), *cves})
        yield [advisory | {"aliases": aliases}], score


def findings_of(package, entry, scores, in_force):
    """The findings of [package] in osv-scanner's [entry]: each vulnerability once, whatever its names.

    What the exceptions [in_force] cover of one goes apart from what they do not.
    """
    if package.type == "deb":
        groups = debian_groups(package, entry, scores)
    else:
        groups = (
            ([v for v in entry["vulnerabilities"] if v["id"] in group["ids"]], None)
            for group in entry.get("groups") or []
        )
    for advisories, score in groups:
        excepted = covered(advisories, in_force)
        for is_excepted in (True, False):
            part = [a for a in advisories if (a["id"] in excepted) == is_excepted]
            if not part:
                continue
            fixed = fixes(part, package)
            if package.type != "deb":
                score = max(
                    (scores[a["id"]] for a in part), key=lambda s: float(s or -1)
                )
                level, fails = severity(part, score)
            elif score is None:
                level, fails = "names no vulnerability", False
            else:
                level, fails = severity(part, score)
                fails = debian_fails(fails, fixed)
                if all(
                    (a.get("ecosystem_specific") or {}).get("urgency") == "unimportant"
                    for advisory in part
                    for a in affected_by(advisory, package)
                ):
                    level += UNIMPORTANT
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
                "fixed": fixed,
                "link": link(name),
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


def say_unfixed(findings):
    """Says the [findings] that Debian has no fix for, a line for each package, those with the highest CVSS first.

    What Debian says is unimportant is counted apart, or its CVSS would hide the others'.
    """
    packages = {}
    for finding in findings:
        which = finding["ecosystem"], finding["package"], finding["version"]
        packages.setdefault(which, []).append(finding["severity"])
    lines = []
    for (ecosystem, name, version), levels in packages.items():
        important = [level for level in levels if not level.endswith(UNIMPORTANT)]
        scores = [
            float(level.removeprefix("CVSS "))
            for level in important
            if level.startswith("CVSS ")
        ]
        unscored, unimportant = (
            len(important) - len(scores),
            len(levels) - len(important),
        )
        parts = [
            f"the highest of CVSS {max(scores)}" if scores else "",
            f"{unscored} with no severity" if unscored else "",
            f"{unimportant} unimportant to Debian" if unimportant else "",
        ]
        text = (
            f"said: {ecosystem} {name} {version}: {len(levels)} with no fix: {', '.join(filter(None, parts))}: "
            f"https://security-tracker.debian.org/tracker/source-package/{quote(name)}"
        )
        lines.append((-max(scores, default=0), text))
    for _, text in sorted(lines):
        say(text)


def check(paths, config, report):
    """Says the findings of the SBOMs in [paths], leaves them in [report] and returns whether any fails."""
    now = datetime.now(UTC)
    exceptions = read_exceptions(config) if config else {}
    in_force = {i for i, (_, until) in exceptions.items() if not expired(until, now)}
    packages, others, sourceless = set(), {}, set()
    for path in paths:
        of_one, others_of_one, sourceless_of_one = read_sbom(path)
        packages |= of_one
        sourceless |= sourceless_of_one
        others |= others_of_one
    with tempfile.TemporaryDirectory() as folder:
        answer, scores, not_compared = scan(packages, Path(folder).resolve())

    findings = sorted(
        (
            finding
            for package in packages
            for finding in findings_of(package, answer[package.key], scores, in_force)
        ),
        key=lambda f: (f["ecosystem"], f["package"], f["version"], f["id"]),
    )
    unfixed = [
        f
        for f in findings
        if f["ecosystem"].startswith("Debian:")
        and f["result"] == "said"
        and not f["fixed"]
        and not exceptions.keys() & {f["id"], *f["aliases"]}
    ]
    say_unfixed(unfixed)
    for finding in findings:
        if finding not in unfixed:
            say_finding(finding, exceptions, in_force)
    for advisory in not_compared:
        say(
            f"not compared: {advisory['ecosystem']} {advisory['package']}: {advisory['id']} "
            f"does not say which versions it affects: {advisory['link']}"
        )
    named = {name for f in findings for name in (f["id"], *f["aliases"])}
    for name in sorted(exceptions.keys() - named):
        say(f"the exception {name} is for nothing found: take it out of {config}")
    say(f"looked at: {counted(package.ecosystem for package in packages)}")
    if sourceless:
        names = ", ".join(f"{p.name} {p.version}" for p in sorted(sourceless))
        say(
            f"looked for by their own name, as their SBOM says no source package, and not found if it is "
            f"another: {len(sourceless)} of Debian: {names}"
        )
    if others:
        say(f"could not be looked at: {counted(others.values())}")

    report.parent.mkdir(parents=True, exist_ok=True)
    left = {"findings": findings, "not_compared": not_compared}
    report.write_text(json.dumps(left, indent=2) + "\n")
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
