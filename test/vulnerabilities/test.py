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
from pathlib import Path

HOST = "osv-vulnerabilities.storage.googleapis.com:443"
CRITICAL = {"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"}


def advisory(name, ecosystem, package, aliases=(), **more):
    """An advisory [name] of [package], fixed in 2.0.0; [more] goes in it, but `informational`, in what it affects."""
    affected = {
        "package": {"ecosystem": ecosystem, "name": package},
        "ranges": [
            {"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "2.0.0"}]}
        ],
    }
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


DATABASES = {
    "npm": [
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
    ],
    "crates.io": [
        advisory("RUSTSEC-2026-0001", "crates.io", "old", informational="unmaintained"),
        advisory("RUSTSEC-2026-0002", "crates.io", "holed"),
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


HIGH = component("npm", "@demo/high")
MEDIUM = component("npm", "medium")
OLD = component("cargo", "old")
CLEAN = component("npm", "clean")


def exception(**fields):
    lines = [
        f"{key} = {value if key == 'effectiveUntil' else json.dumps(value)}"
        for key, value in fields.items()
    ]
    return "\n".join(["[[IgnoredVulns]]", *lines, ""])


# What each case is given, whether it passes, and what it must say.
CASES = {
    "high": {
        "sboms": [[HIGH]],
        "passes": False,
        "says": "GHSA-high-high-high (high), fixed in 2.0.0: https://osv.dev/",
    },
    "high by its CVSS": {
        "sboms": [[component("npm", "scored")]],
        "passes": False,
        "says": "DEMO-2026-0001 (CVSS 9.8)",
    },
    "no severity": {
        "sboms": [[component("npm", "unlabelled")]],
        "passes": False,
        "says": "MAL-2026-0001 (no severity)",
    },
    "no severity nor category in RustSec": {
        "sboms": [[component("cargo", "holed")]],
        "passes": False,
        "says": "fails: crates.io holed 1.0.0: RUSTSEC-2026-0002",
    },
    "high in the second SBOM": {
        "sboms": [[CLEAN], [HIGH]],
        "passes": False,
        "says": "fails: npm @demo/high 1.0.0",
    },
    "high nested in another": {
        "sboms": [[CLEAN | {"components": [HIGH]}]],
        "passes": False,
        "says": "fails: npm @demo/high 1.0.0",
    },
    "high under a title": {
        "sboms": [[HIGH | {"name": "The High One"}]],
        "passes": False,
        "says": "fails: npm @demo/high 1.0.0",
    },
    "expired exception": {
        "sboms": [[HIGH]],
        "config": exception(
            id="GHSA-high-high-high", reason="not called", effectiveUntil="2026-01-01"
        ),
        "passes": False,
        "says": "exception GHSA-high-high-high, expired on 2026-01-01: not called",
    },
    "exception without a reason": {
        "sboms": [[CLEAN]],
        "config": exception(id="GHSA-high-high-high", effectiveUntil="2999-01-01"),
        "passes": False,
        "says": "the exception GHSA-high-high-high has no `reason`",
    },
    "exception without a date": {
        "sboms": [[CLEAN]],
        "config": exception(id="GHSA-high-high-high", reason="not called"),
        "passes": False,
        "says": "the exception GHSA-high-high-high has no date in `effectiveUntil`",
    },
    "a whole package ignored": {
        "sboms": [[HIGH]],
        "config": '[[PackageOverrides]]\nname = "@demo/high"\nignore = true\n',
        "passes": False,
        "says": "PackageOverrides ignores a whole package",
    },
    "no database": {
        "sboms": [[HIGH]],
        "databases": [],
        "passes": False,
        "says": "no database for npm",
    },
    "one database of two missing": {
        "sboms": [[HIGH, OLD]],
        "databases": ["npm"],
        "passes": False,
        "says": "no database for crates.io",
    },
    "no package that can be looked at": {
        "sboms": [[component("generic", "thing"), {"type": "library", "name": "bare"}]],
        "passes": False,
        "says": "0.json: no package that can be looked at",
    },
    "one SBOM of two with no package": {
        "sboms": [[CLEAN], []],
        "passes": False,
        "says": "1.json: no package that can be looked at",
    },
    "no SBOM": {"sboms": [], "passes": False, "says": "no SBOM"},
    "high in an excluded component": {
        "sboms": [[HIGH | {"scope": "excluded"}, CLEAN]],
        "passes": True,
        "says": "looked at: 1 npm\nvulnerabilities: OK",
    },
    "unmaintained": {
        "sboms": [[OLD]],
        "passes": True,
        "says": "said: crates.io old 1.0.0: RUSTSEC-2026-0001 (unmaintained)",
    },
    # GitHub's label counts before the CVSS.
    "medium": {
        "sboms": [[MEDIUM]],
        "passes": True,
        "says": "said: npm medium 1.0.0: GHSA-medi-medi-medi (medium)",
    },
    "exception by an alias": {
        "sboms": [[HIGH]],
        "config": exception(
            id="CVE-2026-0001", reason="not called", effectiveUntil="2999-01-01"
        ),
        "passes": True,
        "says": "exception CVE-2026-0001, until 2999-01-01: not called",
    },
    "what was looked at": {
        "sboms": [
            [
                CLEAN,
                MEDIUM,
                OLD,
                component("generic", "thing"),
                {"type": "library", "name": "bare"},
            ]
        ],
        "passes": True,
        "says": "looked at: 1 crates.io, 2 npm\ncould not be looked at: 1 pkg:generic, 1 without a purl",
    },
}


class Proxy(http.server.BaseHTTPRequestHandler):
    """A proxy that answers as the databases' host, with those in `served`, and refuses and notes any other."""

    served = ()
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
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            for entry in DATABASES[name]:
                archive.writestr(f"{entry['id']}.json", json.dumps(entry))
        self.send_response(200)
        self.send_header("Content-Length", str(content.tell()))
        self.end_headers()
        self.wfile.write(content.getvalue())

    def log_message(self, *_):
        pass


def run(folder, environment, sboms, config="", databases=tuple(DATABASES)):
    """`make vulnerabilities-check` over [sboms] in [folder]: whether it passes, what it says and its report."""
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
    return (
        done.returncode == 0,
        done.stdout,
        report.read_bytes() if report.exists() else None,
    )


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

        for case, given in CASES.items():
            passes, says = given.pop("passes"), given.pop("says")
            passed, said, report = run(folder, environment, **given)
            if passed != passes or says not in said:
                sys.exit(
                    f"vulnerabilities: {case}: {'passed' if passed else 'failed'}, saying:\n{said}"
                )
            if (report is None) != ("not checked" in said):
                sys.exit(
                    f"vulnerabilities: {case}: a report is left when, and only when, the check was made"
                )

        everything = [
            HIGH,
            MEDIUM,
            OLD,
            component("npm", "scored"),
            component("cargo", "holed"),
        ]
        *_, one = run(folder, environment, [everything])
        *_, other = run(folder, environment, [everything[::-1], everything])
        if one != other or len(json.loads(one)) != len(everything):
            sys.exit("vulnerabilities: the same findings gave another file")
    print("vulnerabilities: every case OK")


if __name__ == "__main__":
    main()
