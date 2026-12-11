# Latest R package

[Download BioDataLedger for R (.tar.gz)](https://raw.githubusercontent.com/nbatada/biodataledger/main/latest/BioDataLedger.tar.gz)

Keep the downloaded file compressed. In a fresh R session, run the following and
select the downloaded `BioDataLedger.tar.gz` when prompted:

```r
install.packages(file.choose(), repos = NULL, type = "source")
library(BioDataLedger)
packageVersion("BioDataLedger")
```

This is version **0.23.0**. It includes exact checkpoint recovery, current-purpose lookup and rerunnable figures with declared plotting tables.
Local installation requires the package dependencies. [Source commit d434136](https://github.com/nbatada/biodataledger/commit/d434136dc8f6764e8355a7f5ad1b0fa906622315).

Archive SHA-256: `d2b3a814debc69da094cdaf59281bddd994688667c1900f7b8564a34e248d910`.
