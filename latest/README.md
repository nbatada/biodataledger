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
Local installation requires the package dependencies. [Source commit f81df97](https://github.com/nbatada/biodataledger/commit/f81df97895a23015ffbffb0c83e8e57cfc284c12).

Archive SHA-256: `a645a2285a53ca8cff7936cf0af24410bc487fee0faf6a8443a7bdbf5af7a0e9`.
