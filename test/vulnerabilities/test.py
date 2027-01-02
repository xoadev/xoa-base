#!/usr/bin/env python3
"""The cases of vulnerabilities/check.py, run as a project runs them, with `make vulnerabilities-check`.

osv-scanner downloads its databases, made up here, through a proxy of this test's that stands for their host and lets
nothing else out: a case fails if anything else is asked for, which is how the list of packages would leave.
"""

import functools
import http.server
import io
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar

HOST = "osv-vulnerabilities.storage.googleapis.com:443"
CRITICAL = {"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}


def advisory(name, ecosystem, package, aliases=(), fixed="2.0.0", **more):
    """An advisory [name] of [package], fixed in [fixed] or, without one, not fixed; [more] goes in it, but `informational` and `urgency`, in what it affects."""
    events = [{"introduced": "0"}, *([{"fixed": fixed}] if fixed else [])]
    affected = {
        "package": {"ecosystem": ecosystem, "name": package},
        "ranges": [{"type": "ECOSYSTEM", "events": events}],
    }
    if "urgency" in more:
        affected["ecosystem_specific"] = {"urgency": more.pop("urgency")}
    if "informational" in more:
        affected["database_specific"] = {"informational": more.pop("informational")}
    return {
        "id": name,
        "modified": "2026-01-01T00:00:00Z",
        "aliases": list(aliases),
        "affected": [affected],
        **more,
    }


def labelled(label):
    return {"database_specific": {"severity": label}}


def debian(name, package="demo", release="12", fixed="2.0-1", **more):
    """An advisory of Debian's: a CVE, which names itself, or one of its security team's, on the CVEs of `upstream`."""
    if name.startswith("DEBIAN-"):
        more["upstream"] = [name.removeprefix("DEBIAN-")]
    return advisory(name, f"Debian:{release}", package, fixed=fixed, **more)


def both(cve, *ons):
    """One advisory on what each of [ons], of the same [cve], affects."""
    return cve | {"affected": [affected for on in ons for affected in on["affected"]]}


LOW = {"type": "CVSS_V3", "score": "CVSS:3.1/AV:L/AC:H/PR:H/UI:R/S:U/C:L/I:N/A:N"}
LOG4J = "org.apache.logging.log4j:log4j-core"
# The first of each is the real one that check.py must find before it says anything.
DATABASES = {
    "npm": [
        advisory(
            "GHSA-35jh-r3h4-6jhm", "npm", "lodash", fixed="4.17.21", **labelled("HIGH")
        ),
        advisory(
            "GHSA-high-high-high",
            "npm",
            "@demo/high",
            ["CVE-2026-0001"],
            **labelled("HIGH"),
        ),
        advisory(
            "GHSA-medi-medi-medi",
            "npm",
            "medium",
            severity=[CRITICAL],
            **labelled("MODERATE"),
        ),
        advisory("DEMO-2026-0001", "npm", "scored", severity=[CRITICAL]),
        advisory("MAL-2026-0001", "npm", "unlabelled"),
        advisory("DEMO-2026-0004", "npm", "dotted.name", severity=[CRITICAL]),
        # Without what it affects being said.
        advisory("DEMO-2026-0005", "npm", "vague")
        | {"affected": [{"package": {"ecosystem": "npm", "name": "vague"}}]},
        # One that is on the first and names the second, which is of another CVE.
        advisory(
            "PYSEC-2026-0009", "npm", "named", ["CVE-2026-0021", "GHSA-nnnn-nnnn-nnnn"]
        ),
        advisory(
            "GHSA-nnnn-nnnn-nnnn",
            "npm",
            "named",
            ["CVE-2026-0022"],
            **labelled("CRITICAL"),
        ),
        # One that joins two vulnerabilities.
        advisory(
            "GHSA-aaaa-aaaa-aaaa", "npm", "joined", ["CVE-2026-0011"], **labelled("LOW")
        ),
        advisory(
            "GHSA-bbbb-bbbb-bbbb",
            "npm",
            "joined",
            ["CVE-2026-0012"],
            **labelled("CRITICAL"),
        ),
        advisory("DEMO-2026-0002", "npm", "joined", ["CVE-2026-0011", "CVE-2026-0012"]),
        advisory(
            "DEMO-2026-0003",
            "npm",
            "forged",
            fixed="2.0.0\n::error::forged",
            severity=[CRITICAL],
        ),
    ],
    "crates.io": [
        advisory("RUSTSEC-2020-0071", "crates.io", "time", fixed="0.2.23"),
        advisory("RUSTSEC-2026-0001", "crates.io", "old", informational="unmaintained"),
        advisory("RUSTSEC-2026-0002", "crates.io", "holed"),
    ],
    "Maven": [
        advisory(
            "GHSA-jfh8-c2jp-5v3q",
            "Maven",
            LOG4J,
            fixed="2.15.0",
            **labelled("CRITICAL"),
        ),
        advisory(
            "DEMO-2026-0006",
            "Maven",
            "demo:train",
            fixed="Greenwich.RELEASE",
            severity=[CRITICAL],
        ),
    ],
    "Pub": [
        advisory(
            "GHSA-4rgh-jx4f-qfcq", "Pub", "http", fixed="0.13.3", **labelled("MODERATE")
        ),
        advisory("DEMO-2026-0007", "Pub", "lowx", severity=[CRITICAL]),
    ],
    "Debian": [
        debian(
            "DSA-5764-1",
            "openssl",
            fixed="3.0.14-1~deb12u2",
            upstream=["CVE-2024-6119", "DEBIAN-CVE-2024-6119"],
        ),
        debian("DEBIAN-CVE-2026-0101", severity=[CRITICAL]),
        # Counted with the CVE it names.
        debian("DSA-9001-1", upstream=["CVE-2026-0101", "DEBIAN-CVE-2026-0101"]),
        debian("DEBIAN-CVE-2026-0102", "unfixed", fixed=None, severity=[CRITICAL]),
        debian("DEBIAN-CVE-2026-0103", "unfixed", fixed=None),
        debian("DEBIAN-CVE-2026-0109", "unfixed", fixed=None, severity=[LOW]),
        debian(
            "DEBIAN-CVE-2026-0110",
            "trifle",
            fixed=None,
            severity=[CRITICAL],
            urgency="unimportant",
        ),
        debian("DEBIAN-CVE-2026-0104", "unscored"),
        # Fixed in a release and not in the other.
        both(
            debian("DEBIAN-CVE-2026-0105", "halfway", severity=[CRITICAL]),
            debian("DEBIAN-CVE-2026-0105", "halfway"),
            debian("DEBIAN-CVE-2026-0105", "halfway", "13", fixed=None),
        ),
        # Of the security team's alone: its CVEs say that they do not affect the version.
        debian("DEBIAN-CVE-2026-0106", "team", fixed="0.1-1", severity=[CRITICAL]),
        debian("DSA-9002-1", "team", upstream=["CVE-2026-0106"]),
        debian("DEBIAN-CVE-2026-0107", "minor", fixed="0.1-1", severity=[LOW]),
        debian("DLA-9003-1", "minor", upstream=["CVE-2026-0107"]),
        # Of two CVEs, the worse one is not in the answer.
        debian("DEBIAN-CVE-2026-0112", "pair", severity=[LOW]),
        debian("DEBIAN-CVE-2026-0113", "pair", fixed="0.1-1", severity=[CRITICAL]),
        debian("DSA-9007-1", "pair", upstream=["CVE-2026-0112", "CVE-2026-0113"]),
        # Its CVE's own record has no fix.
        debian("DEBIAN-CVE-2026-0114", "late", fixed=None, severity=[CRITICAL]),
        debian("DSA-9008-1", "late", upstream=["CVE-2026-0114"]),
        debian("DLA-9004-1", "unheard", upstream=["CVE-2026-0108"]),
        debian("DLA-9005-1", "data"),
        debian("DLA-9006-1", "demo", "11"),
    ],
    "SwiftURL": [
        advisory(
            "GHSA-w3f6-pc54-gfw7",
            "SwiftURL",
            "github.com/apple/swift-nio-http2",
            fixed="1.19.2",
            **labelled("HIGH"),
        ),
        advisory(
            "DEMO-2026-0008",
            "SwiftURL",
            "github.com/Demo/Kit",
            severity=[CRITICAL],
        ),
    ],
}


def component(kind, name, version="1.0.0", **more):
    return {
        "type": "library",
        "name": name,
        "version": version,
        "purl": f"pkg:{kind}/{name.replace('@', '%40')}@{version}",
        **more,
    }


def deb(name, version="1.0-1", distro="debian-12", upstream=""):
    """A package of Debian's, with the source package [upstream] when it is another."""
    purl = f"pkg:deb/debian/{name}@{version}?arch=amd64&distro={distro}"
    purl += f"&upstream={upstream}" if upstream else ""
    return {"type": "library", "name": name, "version": version, "purl": purl}


# The ways that an SBOM says a source package: one tool's has the first, another's the second, and sbomer's both.
SOURCE = deb("demo") | {
    "purl": "pkg:deb/debian/demo@1.0-1?arch=source&distro=debian-12"
}
BINARY = deb("libdemo1", "3:9.0-1", upstream="demo%401.0-1")
HIGH = component("npm", "@demo/high")
MEDIUM = component("npm", "medium")
OLD = component("cargo", "old")
CLEAN = component("npm", "clean")
JOINED = component("npm", "joined")
TODAY = datetime.now(UTC).date()


def exception(**fields):
    lines = [
        f"{key} = {value if key == 'effectiveUntil' else json.dumps(value)}"
        for key, value in fields.items()
    ]
    return "\n".join(["[[IgnoredVulns]]", *lines, ""])


def excepted(name, until="2999-01-01"):
    return exception(id=name, reason="not called", effectiveUntil=until)


def archive(*entries):
    """A database with [entries], an advisory or the text of one."""
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as made:
        for number, entry in enumerate(entries):
            text = entry if isinstance(entry, str) else json.dumps(entry)
            made.writestr(f"{number}.json", text)
    return content.getvalue()


def npm(content):
    return {"databases": {"npm": content}}


# A byte of the first advisory, stored as it is, changed.
DAMAGED = archive(*DATABASES["npm"]).replace(b"GHSA-35jh", b"GHSA-35jj", 1)
# As if OSV's format had grown: osv-scanner drops an advisory with a field it does not know.
NEWER = archive(DATABASES["npm"][0], DATABASES["npm"][1] | {"new_field": 1})

PASSES, FINDS, CANNOT = "passes", "finds", "cannot check"

# What each case is given, how it ends and what it must say.
CASES = {
    "high": (
        {"sboms": [[HIGH]]},
        FINDS,
        "GHSA-high-high-high (high), fixed in 2.0.0: https://osv.dev/",
    ),
    "high by its CVSS": (
        {"sboms": [[component("npm", "scored")]]},
        FINDS,
        "DEMO-2026-0001 (CVSS 9.8)",
    ),
    "no severity": (
        {"sboms": [[component("npm", "unlabelled")]]},
        FINDS,
        "MAL-2026-0001 (no severity)",
    ),
    "no severity nor category in RustSec": (
        {"sboms": [[component("cargo", "holed")]]},
        FINDS,
        "fails: crates.io holed 1.0.0: RUSTSEC-2026-0002",
    ),
    "Maven": (
        {
            "sboms": [
                [
                    {
                        "group": "org.apache.logging.log4j",
                        "name": "log4j-core",
                        "purl": "pkg:maven/org.apache.logging.log4j/log4j-core@2.14.0?type=jar",
                    }
                ]
            ]
        },
        FINDS,
        f"fails: Maven {LOG4J} 2.14.0: GHSA-jfh8-c2jp-5v3q (critical)",
    ),
    "Pub": (
        {"sboms": [[component("pub", "http", "0.13.0")]]},
        PASSES,
        "said: Pub http 0.13.0: GHSA-4rgh-jx4f-qfcq (medium)",
    ),
    "Swift": (
        {"sboms": [[component("swift", "github.com/apple/swift-nio-http2", "1.19.0")]]},
        FINDS,
        "fails: SwiftURL github.com/apple/swift-nio-http2 1.19.0: GHSA-w3f6-pc54-gfw7 (high), fixed in 1.19.2",
    ),
    "Swift, fixed, with another ecosystem": (
        {
            "sboms": [
                [CLEAN, component("swift", "github.com/apple/swift-nio-http2", "1.20")]
            ]
        },
        PASSES,
        "looked at: 1 SwiftURL, 1 npm\nvulnerabilities: OK",
    ),
    "a Swift repository in another case and with its .git": (
        {"sboms": [[component("swift", "github.com/demo/KIT.git", "v1.0.0")]]},
        FINDS,
        "fails: SwiftURL github.com/demo/kit 1.0.0: DEMO-2026-0008 (CVSS 9.8), fixed in 2.0.0",
    ),
    "a Swift package at a commit": (
        {"sboms": [[CLEAN, component("swift", "github.com/demo/kit", "4a" * 20)]]},
        PASSES,
        "could not be looked at: 1 SwiftURL without a version",
    ),
    "a Swift package by its name alone": (
        {"sboms": [[CLEAN, component("swift", "kit")]]},
        CANNOT,
        "| pkg:swift/kit@1.0.0: not the name of a package of swift",
    ),
    "no database for Swift": (
        {"sboms": [[component("swift", "github.com/demo/kit")]], "databases": {}},
        CANNOT,
        "no database for SwiftURL",
    ),
    "a damaged database for Swift": (
        {
            "sboms": [[component("swift", "github.com/demo/kit")]],
            "databases": {"SwiftURL": archive(DATABASES["SwiftURL"][0], "{")},
        },
        CANNOT,
        "the database for SwiftURL is damaged",
    ),
    "high in the second SBOM": (
        {"sboms": [[CLEAN], [HIGH]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "high nested in another": (
        {"sboms": [[CLEAN | {"components": [HIGH]}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "high under a title": (
        {"sboms": [[HIGH | {"name": "The High One"}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "high in a group and with a short name": (
        {"sboms": [[HIGH | {"group": "@demo", "name": "high"}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "high under its name in another case": (
        {"sboms": [[component("npm", "scored") | {"name": "Scored"}]]},
        FINDS,
        "fails: npm scored 1.0.0",
    ),
    "high in a file with a purl": (
        {"sboms": [[HIGH | {"type": "file"}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "two npm packages whose names only differ in a separator": (
        {
            "sboms": [
                [
                    component("npm", "dotted.name"),
                    component("npm", "dotted_name"),
                    component("npm", "dotted-name"),
                ]
            ]
        },
        FINDS,
        "fails: npm dotted.name 1.0.0: DEMO-2026-0004 (CVSS 9.8)",
    ),
    "a separator of crates.io": (
        {"sboms": [[component("cargo", "ho-led"), component("cargo", "Holed")]]},
        FINDS,
        "fails: crates.io Holed 1.0.0: RUSTSEC-2026-0002",
    ),
    "a purl with its scope's slash encoded": (
        {"sboms": [[HIGH | {"purl": "pkg:npm/%40demo%2Fhigh@1.0.0"}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "a purl in capitals": (
        {"sboms": [[HIGH | {"purl": "PKG:NPM/%40demo/high@1.0.0"}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "Debian in capitals": (
        {"sboms": [[deb("demo") | {"purl": "PKG:DEB/Debian/demo@1.0-1?distro=12"}]]},
        FINDS,
        "fails: Debian:12 demo 1.0-1: DEBIAN-CVE-2026-0101",
    ),
    "not a purl": (
        {"sboms": [[CLEAN, HIGH | {"purl": "npm/@demo/high@1.0.0"}]]},
        CANNOT,
        "| npm/@demo/high@1.0.0: not a purl",
    ),
    "a purl with no name of npm's": (
        {"sboms": [[CLEAN, component("npm", "demo/high")]]},
        CANNOT,
        "| pkg:npm/demo/high@1.0.0: not the name of a package of npm",
    ),
    "a version with a v": (
        {"sboms": [[component("npm", "@demo/high", "v1.0.0")]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "a short version": (
        {"sboms": [[component("npm", "@demo/high", "1.0")]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "a version in words": (
        {
            "sboms": [
                [{"name": "train", "purl": "pkg:maven/demo/train@Finchley.RELEASE"}]
            ]
        },
        FINDS,
        "fails: Maven demo:train Finchley.RELEASE: DEMO-2026-0006",
    ),
    "a version in its own field": (
        {"sboms": [[HIGH | {"purl": "pkg:npm/%40demo/high"}]]},
        FINDS,
        "fails: npm @demo/high 1.0.0",
    ),
    "a name of Pub in capitals": (
        {"sboms": [[component("pub", "LowX")]]},
        FINDS,
        "fails: Pub lowx 1.0.0: DEMO-2026-0007 (CVSS 9.8)",
    ),
    "versions of Maven that are none": (
        {
            "sboms": [
                [
                    CLEAN,
                    component("maven", "demo/train", "unknown"),
                    component("maven", "demo/train", "SNAPSHOT"),
                ]
            ]
        },
        CANNOT,
        "0.json: 2 packages cannot be looked at",
    ),
    "a version that is not understood": (
        {"sboms": [[CLEAN, component("npm", "@demo/high", "latest")]]},
        CANNOT,
        "its version is not understood: latest",
    ),
    "exception of one that names another": (
        {"sboms": [[component("npm", "named")]], "config": excepted("CVE-2026-0021")},
        FINDS,
        "fails: npm named 1.0.0: GHSA-nnnn-nnnn-nnnn (critical)",
    ),
    "an advisory that says no version": (
        {"sboms": [[component("npm", "vague")]]},
        PASSES,
        "not compared: npm vague: DEMO-2026-0005 does not say which versions",
    ),
    "Debian, with the advisory of its security team": (
        {"sboms": [[CLEAN, deb("demo")]]},
        FINDS,
        (
            "fails: Debian:12 demo 1.0-1: DEBIAN-CVE-2026-0101 (CVSS 9.8), fixed in 2.0-1: "
            "https://osv.dev/vulnerability/DEBIAN-CVE-2026-0101\nlooked at: 1 Debian:12, 1 npm\n"
        ),
    ),
    "Debian, fixed": (
        {"sboms": [[deb("demo", "2.0-1")]]},
        PASSES,
        "looked at: 1 Debian:12\nlooked for by their own name",
    ),
    **{
        f"Debian's source package, {case}": (
            {"sboms": [components]},
            FINDS,
            (
                "fails: Debian:12 demo 1.0-1: DEBIAN-CVE-2026-0101 (CVSS 9.8), fixed in 2.0-1: "
                "https://osv.dev/vulnerability/DEBIAN-CVE-2026-0101\nlooked at: 1 Debian:12\n"
            ),
        )
        for case, components in {
            "by `upstream`": [BINARY, deb("libdemo2", upstream="demo")],
            "as a component": [SOURCE],
            "in both ways": [SOURCE, BINARY, deb("demo")],
        }.items()
    },
    "Debian with no fix": (
        {"sboms": [[deb("unfixed"), deb("libunfixed1", upstream="unfixed")]]},
        PASSES,
        (
            "said: Debian:12 unfixed 1.0-1: 3 with no fix: the highest of CVSS 9.8, 1 with no severity: "
            "https://security-tracker.debian.org/tracker/source-package/unfixed\nlooked at: 1 "
        ),
    ),
    "Debian with no fix and unimportant, after the others": (
        {"sboms": [[deb("trifle"), deb("unfixed")]]},
        PASSES,
        (
            "source-package/unfixed\nsaid: Debian:12 trifle 1.0-1: 1 with no fix: 1 unimportant to Debian: "
            "https://security-tracker.debian.org/"
        ),
    ),
    "Debian with no fix and excepted": (
        {"sboms": [[deb("unfixed")]], "config": excepted("CVE-2026-0102")},
        PASSES,
        "excepted: Debian:12 unfixed 1.0-1: DEBIAN-CVE-2026-0102",
    ),
    "Debian with no severity": (
        {"sboms": [[deb("unscored")]]},
        FINDS,
        "fails: Debian:12 unscored 1.0-1: DEBIAN-CVE-2026-0104 (no severity)",
    ),
    "a CVE fixed in this release of Debian": (
        {"sboms": [[deb("halfway")]]},
        FINDS,
        "fails: Debian:12 halfway 1.0-1: DEBIAN-CVE-2026-0105 (CVSS 9.8), fixed in 2.0-1",
    ),
    "a CVE fixed in another release of Debian": (
        {"sboms": [[deb("halfway", distro="trixie")]]},
        PASSES,
        "said: Debian:13 halfway 1.0-1: 1 with no fix: the highest of CVSS 9.8",
    ),
    "Debian's security team, by its CVE's severity": (
        {"sboms": [[deb("team"), deb("minor")]]},
        FINDS,
        (
            "said: Debian:12 minor 1.0-1: DLA-9003-1 (CVSS 1.8), fixed in 2.0-1: "
            "https://osv.dev/vulnerability/DLA-9003-1\nfails: Debian:12 team 1.0-1: DSA-9002-1 (CVSS 9.8)"
        ),
    ),
    "Debian's security team, on a worse CVE besides": (
        {"sboms": [[deb("pair")]]},
        FINDS,
        "fails: Debian:12 pair 1.0-1: DSA-9007-1 (CVSS 9.8), fixed in 2.0-1",
    ),
    "exception of the CVE that Debian's security team adds": (
        {"sboms": [[deb("pair")]], "config": excepted("CVE-2026-0113")},
        PASSES,
        "excepted: Debian:12 pair 1.0-1: DSA-9007-1 (CVSS 9.8)",
    ),
    "Debian's security team, with the fix that its CVE does not have": (
        {"sboms": [[deb("late")]]},
        FINDS,
        "fails: Debian:12 late 1.0-1: DSA-9008-1 (CVSS 9.8), fixed in 2.0-1",
    ),
    "Debian's security team, on a CVE that is not there": (
        {"sboms": [[deb("unheard")]]},
        FINDS,
        "fails: Debian:12 unheard 1.0-1: DLA-9004-1 (no severity)",
    ),
    "Debian's security team, on no CVE": (
        {"sboms": [[deb("data")]]},
        PASSES,
        "said: Debian:12 data 1.0-1: DLA-9005-1 (names no vulnerability), fixed in 2.0-1",
    ),
    "exception of a CVE in Debian": (
        {"sboms": [[deb("demo")]], "config": excepted("CVE-2026-0101")},
        PASSES,
        "excepted: Debian:12 demo 1.0-1: DEBIAN-CVE-2026-0101",
    ),
    "Debian without source packages, in one SBOM of two": (
        {"sboms": [[deb("libdemo1"), deb("apt", "2.0")], [BINARY, deb("tzdata")]]},
        FINDS,
        "and not found if it is another: 2 of Debian: apt 2.0, libdemo1 1.0-1\n",
    ),
    "Debian with the source packages of another name alone": (
        {"sboms": [[deb("libclean1", upstream="clean"), deb("tzdata")]]},
        PASSES,
        "looked at: 2 Debian:12\nvulnerabilities: OK",
    ),
    "two releases of Debian": (
        {"sboms": [[SOURCE], [deb("demo", distro="trixie")]]},
        FINDS,
        "looked at: 1 Debian:12, 1 Debian:13\n",
    ),
    "a point release of Debian": (
        {"sboms": [[deb("demo", distro="debian-12.13")]]},
        FINDS,
        "fails: Debian:12 demo 1.0-1",
    ),
    "Debian without its release": (
        {"sboms": [[CLEAN, component("deb", "debian/demo", "1.0-1")]]},
        CANNOT,
        "| pkg:deb/debian/demo@1.0-1: its release of Debian is not known",
    ),
    "an old release of Debian": (
        {"sboms": [[deb("clean", distro="debian-11")]]},
        CANNOT,
        "OSV does not have the vulnerabilities without a fix of Debian:11",
    ),
    "a release of Debian that is not there": (
        {"sboms": [[deb("demo"), deb("demo", distro="debian-99")]]},
        CANNOT,
        "OSV does not have the vulnerabilities without a fix of Debian:99",
    ),
    "a version that is not Debian's": (
        {"sboms": [[deb("demo", "latest")]]},
        CANNOT,
        "its version is not understood: latest",
    ),
    "Ubuntu": (
        {"sboms": [[CLEAN, component("deb", "ubuntu/demo", "1.0-1")]]},
        CANNOT,
        "| pkg:deb/ubuntu/demo@1.0-1: of ubuntu, not of Debian",
    ),
    "PyPI": (
        {"sboms": [[CLEAN, component("pypi", "demo", "1.0.0+cu118")]]},
        CANNOT,
        "| pkg:pypi: not supported yet",
    ),
    "Alpine and Go": (
        {
            "sboms": [
                [
                    component("apk", "alpine/libssl3"),
                    component("golang", "example.com/demo"),
                ]
            ]
        },
        CANNOT,
        "0.json: 2 packages cannot be looked at",
    ),
    "expired exception": (
        {"sboms": [[HIGH]], "config": excepted("GHSA-high-high-high", "2026-01-01")},
        FINDS,
        "exception GHSA-high-high-high, expired after 2026-01-01: not called",
    ),
    "exception of yesterday": (
        {
            "sboms": [[HIGH]],
            "config": excepted("GHSA-high-high-high", TODAY - timedelta(days=1)),
        },
        FINDS,
        "fails: npm @demo/high",
    ),
    "exception without a reason": (
        {
            "sboms": [[CLEAN]],
            "config": exception(id="GHSA-high-high-high", effectiveUntil="2999-01-01"),
        },
        CANNOT,
        "the exception GHSA-high-high-high has no `reason`",
    ),
    "exception without a date": (
        {
            "sboms": [[CLEAN]],
            "config": exception(id="GHSA-high-high-high", reason="not called"),
        },
        CANNOT,
        "the exception GHSA-high-high-high has no date in `effectiveUntil`",
    ),
    "exception of one of two joined": (
        {"sboms": [[JOINED]], "config": excepted("CVE-2026-0011")},
        FINDS,
        "fails: npm joined 1.0.0: GHSA-bbbb-bbbb-bbbb (critical)",
    ),
    "a whole package ignored": (
        {
            "sboms": [[HIGH]],
            "config": '[[PackageOverrides]]\nname = "@demo/high"\nignore = true\n',
        },
        CANNOT,
        "PackageOverrides ignores a whole package",
    ),
    "exceptions of another shape": (
        {"sboms": [[HIGH]], "config": 'IgnoredVulns = ["GHSA-high-high-high"]\n'},
        CANNOT,
        "IgnoredVulns is not a list of tables",
    ),
    "no database": (
        {"sboms": [[HIGH]], "databases": {}},
        CANNOT,
        "no database for npm",
    ),
    "one database of two missing": (
        {"sboms": [[HIGH, OLD]], "databases": {"npm": archive(*DATABASES["npm"])}},
        CANNOT,
        "no database for crates.io",
    ),
    "empty database": (
        {"sboms": [[HIGH]], **npm(archive())},
        CANNOT,
        "osv-scanner does not find GHSA-35jh-r3h4-6jhm",
    ),
    "damaged database": ({"sboms": [[CLEAN]], **npm(DAMAGED)}, CANNOT, "not checked"),
    "an advisory of the database that is not JSON": (
        {"sboms": [[HIGH]], **npm(archive(DATABASES["npm"][0], "{"))},
        CANNOT,
        "the database for npm is damaged",
    ),
    "an advisory that osv-scanner does not understand": (
        {"sboms": [[HIGH]], **npm(NEWER)},
        CANNOT,
        "osv-scanner does not understand GHSA-high-high-high",
    ),
    "a known advisory that is not found": (
        {"sboms": [[CLEAN]], **npm(archive(*DATABASES["npm"][1:]))},
        CANNOT,
        "osv-scanner does not find GHSA-35jh-r3h4-6jhm in pkg:npm/lodash@4.17.15",
    ),
    "no package that can be looked at": (
        {"sboms": [[component("generic", "thing"), {"type": "library", "name": "x"}]]},
        CANNOT,
        "0.json: no package that can be looked at",
    ),
    "one SBOM of two with no package": (
        {"sboms": [[CLEAN], []]},
        CANNOT,
        "1.json: no package that can be looked at",
    ),
    "components of another shape": (
        {"sboms": [{"npm": "1.0.0"}]},
        CANNOT,
        "0.json: `components` is not a list",
    ),
    "a component of another shape": (
        {"sboms": [["npm"]]},
        CANNOT,
        "0.json: a component is not an object",
    ),
    "no SBOM": ({"sboms": []}, CANNOT, "no SBOM"),
    "a line break in an advisory": (
        {"sboms": [[component("npm", "forged")]]},
        FINDS,
        "fixed in 2.0.0\\n::error::forged:",
    ),
    "a line break in an exception": (
        {
            "sboms": [[CLEAN]],
            "config": exception(id="x\n::error::forged", reason="not called"),
        },
        CANNOT,
        "the exception x\\n::error::forged has no date",
    ),
    "high in an excluded component": (
        {"sboms": [[HIGH | {"scope": "excluded"}, CLEAN]]},
        PASSES,
        "looked at: 1 npm\nvulnerabilities: OK",
    ),
    "unmaintained": (
        {"sboms": [[OLD]]},
        PASSES,
        "said: crates.io old 1.0.0: RUSTSEC-2026-0001 (unmaintained)",
    ),
    # GitHub's label counts before the CVSS.
    "medium": (
        {"sboms": [[MEDIUM]]},
        PASSES,
        "said: npm medium 1.0.0: GHSA-medi-medi-medi (medium)",
    ),
    "exception by an alias": (
        {"sboms": [[HIGH]], "config": excepted("CVE-2026-0001")},
        PASSES,
        "exception CVE-2026-0001, until 2999-01-01: not called",
    ),
    "exception of today": (
        {"sboms": [[HIGH]], "config": excepted("GHSA-high-high-high", TODAY)},
        PASSES,
        "excepted: npm @demo/high",
    ),
    "exceptions of two joined": (
        {
            "sboms": [[JOINED]],
            "config": excepted("CVE-2026-0011") + excepted("CVE-2026-0012"),
        },
        PASSES,
        "excepted: npm joined 1.0.0: GHSA-aaaa-aaaa-aaaa (critical)",
    ),
    "what was looked at": (
        {
            "sboms": [
                [
                    *(CLEAN, MEDIUM, OLD),
                    component("generic", "thing"),
                    component("github", "demo/high"),
                    {"name": "high", "purl": "pkg:npm/high"},
                    {"type": "library", "name": "bare"},
                    {"type": "file", "name": "/bare"},
                ]
            ]
        },
        PASSES,
        (
            "looked at: 1 crates.io, 2 npm\n"
            "could not be looked at: 1 npm without a version, 1 pkg:generic, 1 pkg:github, 1 without a purl"
        ),
    ),
}


class Proxy(http.server.BaseHTTPRequestHandler):
    """A proxy that answers as the databases' host, with those in `served`, and refuses and notes any other."""

    served: ClassVar = {}
    refused = ()

    def __init__(self, tls, *arguments):
        self.tls = tls
        super().__init__(*arguments)

    def do_CONNECT(self):
        if self.path != HOST:
            Proxy.refused += (self.path,)
            return self.send_error(403)
        self.send_response(200)
        self.end_headers()
        self.connection = self.tls.wrap_socket(self.connection, server_side=True)
        self.rfile = self.connection.makefile("rb")
        self.wfile = self.connection.makefile("wb", buffering=0)
        self.close_connection = False

    def do_GET(self):
        self.close_connection = True
        name = self.path.strip("/").removesuffix("/all.zip")
        if name not in self.served:
            return self.send_error(404)
        content = self.served[name]
        self.send_response(200)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


def run(folder, environment, sboms, config="", databases=None):
    """`make vulnerabilities-check` over [sboms] in [folder]: how it ends, what it says and its report."""
    if databases is None:
        databases = {name: archive(*entries) for name, entries in DATABASES.items()}
    Proxy.served, Proxy.refused = databases, ()
    paths = [folder / f"{number}.json" for number in range(len(sboms))]
    for path, components in zip(paths, sboms):
        path.write_text(
            json.dumps(
                {
                    "bomFormat": "CycloneDX",
                    "specVersion": "1.6",
                    "components": components,
                }
            )
        )
    exceptions, report = folder / "osv-scanner.toml", folder / "report.json"
    exceptions.write_text(config)
    command = [
        "make",
        "--no-print-directory",
        "vulnerabilities-check",
        f"VULNERABILITIES_REPORT={report}",
    ]
    command += [
        f"VULNERABILITIES_CONFIG={exceptions}",
        f"VULNERABILITIES_SBOMS={' '.join(map(str, paths))}",
    ]
    done = subprocess.run(
        command,
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if Proxy.refused:
        sys.exit(f"vulnerabilities: it asked for {Proxy.refused}")
    left = report.read_bytes() if report.exists() else None
    ends = PASSES if done.returncode == 0 else FINDS if left else CANNOT
    return ends, done.stdout, left


def main():
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        certificate, key = folder / "certificate.pem", folder / "key.pem"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=test",
            ]
            + [
                "-addext",
                f"subjectAltName=DNS:{HOST.partition(':')[0]}",
                "-keyout",
                key,
                "-out",
                certificate,
            ],
            check=True,
            capture_output=True,
        )
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(certificate, key)
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Proxy, tls)
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        proxy = f"http://127.0.0.1:{server.server_port}"
        environment = {
            k: v
            for k, v in os.environ.items()
            if k.lower() not in ("no_proxy", "all_proxy")
        }
        environment |= {
            k: proxy for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
        }
        environment["SSL_CERT_FILE"] = str(certificate)

        for case, (given, expected, says) in CASES.items():
            ends, said, _ = run(folder, environment, **given)
            if ends != expected or says not in said:
                sys.exit(f"vulnerabilities: {case}: {ends}, saying:\n{said}")
            if "error of its own" in said or "\n::" in f"\n{said}":
                sys.exit(f"vulnerabilities: {case}: it must not say:\n{said}")

        everything = [
            HIGH,
            MEDIUM,
            OLD,
            component("npm", "scored"),
            component("cargo", "holed"),
            component("npm", "vague"),
        ]
        *_, one = run(folder, environment, [everything])
        *_, other = run(folder, environment, [everything[::-1], everything])
        if one != other:
            sys.exit("vulnerabilities: the same findings gave another file")
        ids = {
            key: [e["id"] for e in entries] for key, entries in json.loads(one).items()
        }
        if len(ids["findings"]) != 5 or ids["not_compared"] != ["DEMO-2026-0005"]:
            sys.exit(f"vulnerabilities: the report holds {ids}")
    print("vulnerabilities: every case OK")


if __name__ == "__main__":
    main()
