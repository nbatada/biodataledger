# BioDataLedger

BioDataLedger gives a fresh R or Python session the evidence behind a saved result. Ask an agent “Which table did this figure use?” and it can follow the figure to the exact recorded table revision, check the file and report what each row represents when that was recorded. The same links survive a change of agent or a restart.

With the updated Python client, run `bdl-find` in the project directory for its current data, or `bdl-find PCA cohort B` for the exact data, script and params of that analysis in one call ([details](docs/FIND.md)). `bdl-resume` reads its saved next task.

[Five-minute demo](docs/FIVE_MINUTE_DEMO.md) · [Resume a project in a fresh chat](docs/RESUMING.md) · [Rerun a figure with a changed parameter](docs/RECIPES.md) · [Trace a figure in one session](docs/agent/USAGE.md#trace-a-figures-plotting-table) · [Inspect an interrupted analysis](docs/agent/USAGE.md#inspect-a-restart-handoff)

## Install

**[Download the R package (0.23.0 .tar.gz)](https://raw.githubusercontent.com/nbatada/biodataledger/main/latest/BioDataLedger.tar.gz)**. Keep the file compressed. In a fresh R session, run:

```r
install.packages(file.choose(), repos = NULL, type = "source")
library(BioDataLedger)
```

Select the downloaded file when prompted. This assumes the R dependencies are installed. R registry writes work on macOS and Linux. [Upgrade an existing project](docs/UPDATING.md).

## Try it

When you keep a result, register its input and analysis. For a figure, also record
the table passed to the plotting code. Save once. A later session can then follow
that figure's links even if a newer table has the same name.
[Follow the R or Python walkthrough](examples/README.md).

## Start a ticket on your analysis machine

To install the Python client and optional ticket timer, run this in the terminal on the machine doing the analysis:

```bash
python -m pip install --force-reinstall --no-deps "git+https://github.com/nbatada/biodataledger.git@f81df97895a23015ffbffb0c83e8e57cfc284c12#subdirectory=python"
```

At dispatch, start one log and pass its path to the implementer:

```bash
mkdir -p "$HOME/bdl-ticket-pilot"
bdl-pilot start --path "$HOME/bdl-ticket-pilot/T001.json" --ticket T001 --arm bdl
```

The timer works with Rscript or Python on macOS and Linux. [Copy the agent prompt and track the ticket through review](docs/TICKET_PILOT.md).

[Agent guide](docs/agent/USAGE.md) · [Reusable functions](docs/HELPERS.md) · [Script library](docs/SCRIPT_LIBRARY.md) · [Share a result](docs/SHARING.md) · [API reference](docs/API.md)
