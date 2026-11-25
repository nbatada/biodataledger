args <- commandArgs(trailingOnly = TRUE)
library(BioDataLedger)
project <- ProjectBundle$open(args[[1]])
if (identical(args[[2]], 'resume')) {
  report <- project$resume()
} else {
  request <- jsonlite::fromJSON(args[[2]], simplifyVector = FALSE)
  report <- project$inspect_handoff(request$input_ref, request$output_ref)
}
cat(jsonlite::toJSON(report, auto_unbox = TRUE, null = 'null'))
