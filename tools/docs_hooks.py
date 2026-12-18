"""MkDocs hooks for the documentation site (see mkdocs.yml).

The site is built from the Markdown files people already read on GitHub, so nothing is written twice:

- A page may include another file, or one section of it, with a line of its own:
      <!-- include: ../CONTRIBUTING.md -->
      <!-- include: ../README.md#how-it-compares -->
  The section form takes the text under the heading with that slug, up to the next heading of the same or a higher level,
  without the heading itself (the including page gives its own).
- Text between <!-- github-only --> and <!-- /github-only --> is dropped from the site; stub pages use it to point GitHub
  readers at the file the site renders in its place.
- Relative links are resolved against the file they were written in. A link to a file the site renders becomes a link to that
  page; a link to anything else in the repository (code, results, LICENSE) becomes a link to the file on GitHub.
"""
import os
import re

REPO = 'https://github.com/1509Chamma/lobpack'          # links to files the site does not render point here
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # the repository's root folder
DOCS = 'docs'                                                   # the site's docs_dir, relative to ROOT (see mkdocs.yml)
# root files the site renders as pages of its own (repository path -> page under docs/)
ROOT_PAGES = {'README.md': 'index.md', 'CONTRIBUTING.md': 'contributing.md', 'PROOFS.md': 'proofs.md',
              'CHANGELOG.md': 'changelog.md'}

_INCLUDE = re.compile(r'^<!-- include: (\S+?)(?:#([\w-]+))? -->[ \t]*$', re.M)      # groups: path, section slug
_GITHUB_ONLY = re.compile(r'<!-- github-only -->.*?<!-- /github-only -->\n?', re.S)
_FENCE = re.compile(r'^(```|~~~)')                              # opens or closes a code block
_MD_LINK = re.compile(r'(\]\()([^)\s]+)((?:\s+"[^"]*")?\))')        # groups: "](", target, optional title and ")"
_HTML_LINK = re.compile(r'((?:href|src)=")([^"]+)(")')        # groups: attribute, target, closing quote
_HEADING = re.compile(r'^(#{1,6})\s+(.*?)\s*#*\s*$')           # groups: the #s (the level), the heading's text
_URL_SCHEME = re.compile(r'^[a-z][a-z0-9+.-]*:', re.I)          # http:, mailto: and the like: links left as they are
_FOLDER_PAGES = ('README.md', 'index.md')                       # the page a link to a folder of docs lands on


def _slug(text):
    """The anchor slug MkDocs gives a heading: lower case, markup and punctuation dropped, spaces as hyphens."""
    text = re.sub(r'[`*_]', '', text).strip().lower()
    return re.sub(r'[\s]+', '-', re.sub(r'[^\w\s-]', '', text))


def _section(text, slug, where):
    """The body of the section of `text` whose heading has `slug`, up to the next heading of the same or a higher level.

    Headings inside code blocks are ignored. `where` names the file in the error raised when no heading has the slug.
    """
    lines = text.splitlines(keepends=True)
    start = level = None
    out = []
    in_code = False
    for line in lines:
        if _FENCE.match(line):
            in_code = not in_code
        h = None if in_code else _HEADING.match(line)
        if start is None:
            if h and _slug(h.group(2)) == slug:
                start, level = True, len(h.group(1))
            continue
        if h and len(h.group(1)) <= level:
            break
        out.append(line)
    if start is None:
        raise ValueError('%s: no heading with the slug %r' % (where, slug))
    return ''.join(out).strip('\n') + '\n'


def _resolve(target, src_dir, page_dir, files):
    """A link written in the file at repository folder src_dir, rewritten for the page at docs folder page_dir."""
    if _URL_SCHEME.match(target) or target.startswith(('#', '/')):
        return target
    path, _, anchor = target.partition('#')
    if not path:
        return target
    repo_path = os.path.normpath(os.path.join(src_dir, path)).replace(os.sep, '/')
    if repo_path.startswith('..'):
        return target
    in_docs = repo_path[len(DOCS) + 1:] if repo_path.startswith(DOCS + '/') else None
    if in_docs and os.path.isdir(os.path.join(ROOT, repo_path)):      # a folder of docs: its README or index page
        in_docs = next((in_docs + '/' + n for n in _FOLDER_PAGES if files.get_file_from_path(in_docs + '/' + n)), None)
    if repo_path in ROOT_PAGES:
        site_path = ROOT_PAGES[repo_path]
    elif in_docs and files.get_file_from_path(in_docs) is not None:
        site_path = in_docs
    else:
        kind = 'tree' if os.path.isdir(os.path.join(ROOT, repo_path)) else 'blob'
        return '%s/%s/main/%s%s' % (REPO, kind, repo_path, '#' + anchor if anchor else '')
    rel = os.path.relpath(site_path, page_dir or '.').replace(os.sep, '/')
    return rel + ('#' + anchor if anchor else '')


def _rewrite_links(text, src_dir, page_dir, files):
    """Every Markdown and HTML link in `text` outside code blocks, rewritten by `_resolve`."""
    out = []
    in_code = False
    for line in text.splitlines(keepends=True):
        if _FENCE.match(line.lstrip()):
            in_code = not in_code
        if not in_code:
            fix = lambda m: m.group(1) + _resolve(m.group(2), src_dir, page_dir, files) + m.group(3)  # noqa: E731
            line = _HTML_LINK.sub(fix, _MD_LINK.sub(fix, line))
        out.append(line)
    return ''.join(out)


def on_page_markdown(markdown, page, config, files, **kwargs):
    """MkDocs hook: expand includes, drop GitHub-only text and rewrite links on one page before it is rendered.

    Parameters
    ----------
    markdown : str
        The page's Markdown as written.
    page : mkdocs.structure.pages.Page
        The page being built; its source path decides how relative links resolve.
    config : mkdocs.config.defaults.MkDocsConfig
        The site's configuration (unused).
    files : mkdocs.structure.files.Files
        Every file of the site, to tell links to rendered pages from links to the rest of the repository.
    **kwargs
        Anything later versions of MkDocs pass (unused).

    Returns
    -------
    str
        The Markdown to render.

    Raises
    ------
    FileNotFoundError
        If an include names a file that does not exist.
    ValueError
        If an include names a section that the file does not have.
    """
    page_dir = os.path.dirname(page.file.src_uri)
    own_dir = os.path.join(DOCS, page_dir) if page_dir else DOCS
    markdown = _GITHUB_ONLY.sub('', markdown)
    parts = []
    pos = 0
    for m in _INCLUDE.finditer(markdown):
        parts.append(_rewrite_links(markdown[pos:m.start()], own_dir, page_dir, files))
        repo_path = os.path.normpath(os.path.join(own_dir, m.group(1)))
        with open(os.path.join(ROOT, repo_path), encoding='utf-8') as fh:
            text = fh.read()
        if m.group(2):
            text = _section(text, m.group(2), repo_path)
        parts.append(_rewrite_links(text, os.path.dirname(repo_path), page_dir, files))
        pos = m.end()
    parts.append(_rewrite_links(markdown[pos:], own_dir, page_dir, files))
    return ''.join(parts)
