# Latest R package

[Download BioDataLedger for R (.tar.gz)](https://raw.githubusercontent.com/nbatada/biodataledger/main/latest/BioDataLedger.tar.gz)

Keep the downloaded file compressed. In a fresh R session, run the following and
select the downloaded `BioDataLedger.tar.gz` when prompted:

```r
install.packages(file.choose(), repos = NULL, type = "source")
library(BioDataLedger)
packageVersion("BioDataLedger")
```

This source build of **0.22.0** includes the normal-save and task-resume methods.
Local installation assumes the R dependencies are already installed.
[Source commit 17859a3](https://github.com/nbatada/biodataledger/commit/17859a3cd31742d1c2f6e09bb696e3b227b48934).

Archive SHA-256: `721ebc92435bb7fb4a54c2cc542b4204acddd3973f7fbe24c3da60b05b750b50`.
