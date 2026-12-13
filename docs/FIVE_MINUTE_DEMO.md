# Recover a saved result in five minutes

An agent or colleague can reopen a project and verify which saved table and run
are recorded behind an output, without trusting chat context. This walkthrough
uses two synthetic values, 2 and 4. It saves a total of 6, adds a newer table with
99, then recovers the earlier table linked to the saved figure.

Allow about five minutes after installation. This is a runnable demonstration,
not a timed adoption study or an independent restart trial. It saves files and
registry metadata; it does not restore arbitrary objects from RAM.

## Install once

Use a checkout containing these examples. From its root, choose Python or R.
No downloads or real data are used by the demonstration itself.

Python 3.9 or newer:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install ./python
```

The installation may download build tools. For an offline install, prepare those
tools or a wheel first. The core has no Python runtime dependencies.

Native R registry writes work on macOS and Linux. In R, install missing dependencies and
then the local package into your chosen library:

```r
install.packages(c("jsonlite", "digest", "zip", "uuid", "stringi"))
install.packages("r", repos = NULL, type = "source")
```

Alternatively, install the downloaded source tarball as described in the README.
Do not change an active analysis session just to try this example.

## Save, exit, reopen

Choose a new disposable directory whose parent exists. Run the two commands
separately; each starts a fresh process. Existing directories are refused on create.

Python:

```sh
.venv/bin/python examples/five_minute.py create /tmp/bdl-demo-python
.venv/bin/python examples/five_minute.py resume /tmp/bdl-demo-python
.venv/bin/bdl-resume --figure-table /tmp/bdl-demo-python
```

R:

```sh
Rscript --vanilla examples/five_minute.R create /tmp/bdl-demo-r
Rscript --vanilla examples/five_minute.R resume /tmp/bdl-demo-r
```

On Windows, use the environment's `Scripts` directory for Python commands; native
registry writes are not qualified there. Use a supported local filesystem.

The resume step checks the saved table revision is 1 and its total is 6. It
prints the next action, exact input/output references, file verification,
recorded execution outcome and retained producer source. The later table with
99 does not redirect the figure. The rendering link is explicitly declared by
the demo. Row units remain unknown because the run did not record them.

For a harmless integrity check, edit the total in this disposable project's
`table-v1.csv` from 6 to 8 and run resume again. It must refuse with
`DIGEST_MISMATCH`. Restore the exact original bytes to repeat the successful read;
do not replace the saved digest to make verification pass.

## What the evidence means

| A script and README can already do | BioDataLedger adds to this example |
| :--- | :--- |
| Save a table, figure, source code and a next-action note | Exact record revisions with a saved next task and figure-to-table lookup |
| Record hashes and a run-specific manifest | Built-in digest checks and revision-aware producer and receipt lookup |
| Rerun the sum and test that 2 + 4 = 6 | A retained execution receipt; the demo's assertions still check the expected result |
| Keep earlier outputs in separate files | Detect a changed referenced file; registration alone does not preserve every payload |

A well-maintained manifest can represent the same facts. BioDataLedger supplies
shared R/Python queries and consistency checks. Neither approach proves the
scientific question, model, labels or interpretation are valid. A successful
receipt reports execution; actual input consumption and scientific validity
remain unknown. A declared producer link is not proof that a particular program
produced particular bytes. Imported execution claims remain untrusted.

## Decide whether to adopt

Try a few ordinary handoffs against your existing script/README workflow. Check
whether another person can identify the exact saved revision, recover available
source, detect changed or missing files and name the next action without guessing.
Include registration, clarification and review effort, failures and corrections.
Have the scientist judge the output independently. Keep the simpler workflow if
the ledger does not reduce a recurring burden. No speed, accuracy or endorsement
claim follows from this walkthrough.
