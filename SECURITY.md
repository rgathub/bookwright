# Security policy

## Supported versions

Security fixes are made to the latest release and the `main` branch.

## Reporting a vulnerability

Please don't report security problems in a public issue.

Report them privately through GitHub instead: open the
[Security tab](https://github.com/rgathub/bookwright/security) and choose
**Report a vulnerability**. Include:

- What the problem is and what an attacker could do with it
- Steps or a file that reproduces it
- The Bookwright version and your operating system

You'll get a reply as soon as possible. Once a fix is released, the report can
be published as a GitHub security advisory, with credit to you if you'd like.

## What's in scope

Bookwright converts PDF files that may come from untrusted sources, so problems
such as these are in scope:

- A PDF that makes Bookwright write files outside the chosen output location
- A PDF that causes unexpected code execution
- A PDF that uses up memory or disk space far beyond its size, for example
  through compressed images

Problems in a dependency, such as PyMuPDF, EbookLib or EasyOCR, should be
reported to that project. If Bookwright uses the dependency in an unsafe way,
please report that here.
