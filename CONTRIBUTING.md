# Contributing to Bookwright

Thanks for helping. Bug reports, fixes, documentation and new features are all
welcome. For a large change, please open an issue first so we can agree on the
approach before you spend time on it.

Everyone taking part is expected to follow the
[code of conduct](CODE_OF_CONDUCT.md).

## Triaging issues

You can help without writing code by triaging issues: reproducing bug reports,
or asking for missing details such as version numbers or steps to reproduce.
An easy way to start is to [subscribe to Bookwright on CodeTriage](https://codetriage.com/rgathub/bookwright),
which emails you an open issue now and then.

## Reporting a bug

Open an [issue](https://github.com/rgathub/bookwright/issues) and include:

- The command or Python code you ran, and the full error or wrong output
- Your operating system, Python version and Bookwright version
- The output of `pdf-to-epub --preflight`, if OCR is involved

Please don't attach PDFs you don't have the right to share, such as published
books. A page or two you made yourself that shows the problem is best.

To report a security problem, follow [SECURITY.md](SECURITY.md) instead of
opening a public issue.

## Setting up

You need Python 3.11 or newer.

```powershell
git clone https://github.com/rgathub/bookwright.git
cd bookwright
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

On Linux or macOS, activate the environment with `source .venv/bin/activate`.

The tests don't need OCR. To work on OCR, also install
`requirements-cpu.txt`, or `requirements.txt` for an NVIDIA GPU, as described in
the [README](README.md#setup).

## Making a change

1. Create a branch from `main`.
2. Write a test that fails without your change, then make it pass.
3. Run the whole test suite:

   ```powershell
   python -m unittest discover -s tests -v
   ```

   To run one test file, use `python -m unittest tests.test_cbz -v`.

4. Check the code with [Ruff](https://docs.astral.sh/ruff/), and fix what it reports:

   ```powershell
   python -m pip install ruff==0.17.8
   python -m ruff check .
   ```

   `python -m ruff check --fix .` fixes many problems for you.

5. Update the README if you change how a command or option behaves.
6. Open a pull request that explains what changed and why, and how you checked it.

GitHub Actions runs Ruff and the tests, and builds the package, for every pull
request.

## Guidelines

- **Tests:** use the standard `unittest` runner. Tests must run without OCR
  packages or a GPU, and should build the PDFs they need with PyMuPDF rather
  than adding PDF files to the repository.
- **Optional dependencies:** EasyOCR, PyTorch and tqdm are optional. Import them
  only where they're used, so Bookwright still works without them.
- **Output files:** conversions write to a temporary file and replace the output
  only when it is complete. Keep this behavior when changing conversion code.
- **Paths:** Bookwright is tested on Windows and Linux. Use `pathlib` and don't
  assume a path separator or letter case.
- **General rules:** don't add rules that only suit one particular book.
- **Library API:** keep existing option names and defaults in
  `ConversionOptions` working, or explain in the pull request why they must change.

## License

By contributing, you agree that your contribution is licensed under the
project's [MIT License](LICENSE).
