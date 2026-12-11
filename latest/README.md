# Latest R package

[Download BioDataLedger for R (.tar.gz)](https://raw.githubusercontent.com/nbatada/biodataledger/main/latest/BioDataLedger.tar.gz)

Keep the downloaded file compressed. In a fresh R session, run the following and
select the downloaded `BioDataLedger.tar.gz` when prompted:

```r
install.packages(file.choose(), repos = NULL, type = "source")
library(BioDataLedger)
packageVersion("BioDataLedger")
```

This is version **0.23.0**. It includes checkpoint recovery that shows the step behind each object, current-purpose lookup and rerunnable figures with declared plotting tables.
Local installation requires the package dependencies. [Source commit 0f8b183](https://github.com/nbatada/biodataledger/commit/0f8b183eda923f9e59f2b5073b2df6f024402d78).

Archive SHA-256: `85034aec315843cd7671241331d8244c691022fd9c2eb7290cff7a86da409a44`.
