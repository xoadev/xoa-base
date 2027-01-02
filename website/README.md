# The website's checks

A XOA site imports this folder as Deno modules, by one commit of this repository. The site's
`deno.json` maps them, and its `deno.lock` holds their hashes, all of them after one build, since
the plugin imports every module:

```json
{
  "imports": { "xoa-web/": "https://raw.githubusercontent.com/xoadev/xoa-base/<sha>/website/" },
  "tasks": {
    "a11y": "echo \"import { a11y } from 'xoa-web/mod.ts'; await a11y()\" | deno run -A -",
    "browser": "echo \"import { installBrowser } from 'xoa-web/mod.ts'; await installBrowser()\" | deno run -A -"
  }
}
```

- Its `_config.ts` runs `site.use(xoa())`, imported from `xoa-web/mod.ts`. Every build then checks
  what it made (what, in `mod.ts`) and fails on any failure; while serving, it prints them. The
  plugin also gives the pages the `json` filter for their JSON-LD. A source the Content Security
  Policy needs beyond `'self'` and exact HTTPS origins, which the check refuses otherwise, is
  declared to it with its reason: `site.use(xoa({ csp: { "img-src": ["data:"] } }))`, for the blank
  tiles a map library writes.

- Its `_data.ts` reads the prose with `loadContent({ root, languages, defaultLanguage })` from
  `xoa-web/mod.ts`.

- `deno task a11y` checks the built site in a browser, which `deno task browser` installs once. What
  axe should leave out, because it is not the site's to fix, goes to `a11y()` as selectors with
  their reason, from a script the task runs instead of the line above:

  ```ts
  import { a11y } from "xoa-web/mod.ts";
  // The YouTube player's markup is Google's.
  await a11y("_site", { exclude: ['iframe[src^="https://www.youtube-nocookie.com/"]'] });
  ```

  A console error counts only when the site's own origin writes it: an embedded player's is not.

- The modules share the site's `lume/`, so the site's Lume is theirs too.

- Lume 3.2.5 names markdown-it 14.1.1, which has known vulnerabilities. Deno reads only the site's
  own `deno.json`, so each site moves it there, in its `imports`, and takes the line out with the
  Lume that names 14.3.3 or later: `"npm:markdown-it@14.1.1": "npm:markdown-it@14.3.3"`.

- Dependabot moves the site's own JSR and npm dependencies with its `deno` ecosystem over the site's
  folder, and the commit of `xoa-web/` with `github-actions`, through the workflows (the plugin
  fails a build whose `deno.json` is left behind). Lume comes from `deno.land/x`, which Dependabot
  does not read: it is moved by hand.

The project's `Makefile` includes `website/web.mk` as it includes the other `.mk` files (the
repository's README), with the site's folder in `WEB` above it when it is not `web`; its targets, in
`make help`. The project's `check` includes `web-check`, so its CI's `make -k check` runs the site's
checks. On XOA's runners Deno and the browser come from acaixa's catalog
(`PLAYWRIGHT_BROWSERS_PATH`); on another, `make web-browser` installs the browser first.

A stylesheet the site does not write (a library's, as published) goes in the site's
`.stylelintignore`, with its reason: Stylelint reads it and leaves the file out.

## The site's prose

`loadContent()` reads the prose of a site in this format, and the build fails where it is not
followed.

- **One Markdown file per page and language**, `_content/<code>/<page>.md`, so a person edits and
  translates a whole page as one text. Data and short labels (titles, button texts, table cells,
  URLs, dates) go in the front matter, under the key of their section; prose goes in the body, cut
  into sections by a `# <section>` line, and a section's repeated items (cards, steps) each under a
  `## <title> {#id}` line. Prose before the first section fails.
- **`<section>` and `id` are keys, not text**: the same in every language, never translated, in a
  lowercase slug (`# benefits`, `## Pide una clave {#key}`). A section's visible title is a label in
  its front matter; an item's title is the text of its `##`. Every item carries its id.
- **An item with no data, or one or two short fields** (a link target, an anchor, an eyebrow), stays
  in the page's body, its fields in the front matter under its id, `<section>.items.<id>`, never as
  a list matched by position. An id on one side without its pair, a repeated id or an item without
  one fails.
- **An item with more data than that** (projects with their links and tags, team members, notes)
  goes to a collection, one file per item and language, `_content/<code>/<collection>/<id>.md`: its
  front matter holds the data, its body the prose, and the items come in the order of their `order`
  field. A collection's files are named the same in every language.
- **The languages are compared with the default one**, by front matter key, by section, by item id
  and by collection file: what one language lacks or adds fails. What exists in some languages only,
  a page, a section or a collection, is declared to
  `loadContent({ only: { "home.videos": ["es"] } })` and must exist in exactly those.
- **Headings are read as Markdown reads them** (through Lume's markdown-it), so a `#` inside fenced
  code is not a section. A page has several `#` headings by design: xoa-base's `md-lint` turns MD025
  off for `_content/` through `MD_OPTIONS` (`lint/markdown.mk` shows how).
- **No HTML in Markdown**: the build fails on it. HTML for a case nothing else covers goes on its
  own line with `markdownlint-disable-line MD033` and its reason, which the check reads too.

The pages receive each language's tree as `c`: `c.<page>.<section>.body` and `.items`, and
`c.<collection>` as a list.
