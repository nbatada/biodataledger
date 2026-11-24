args <- commandArgs(trailingOnly = TRUE)
library(BioDataLedger)
request <- jsonlite::fromJSON(args[[2]], simplifyVector = FALSE)
project <- ProjectBundle$open(args[[1]])
figure <- project$get_figure(request$figure)
compact <- project$get_figure(request$figure, compact = TRUE)
info <- project$get_info(request$figure)
cat(jsonlite::toJSON(list(scope = project$get_data(ref = request$result)$scope,
                          normal = figure$figure_sources$rendering_details,
                          compact = compact$rendering_details,
                          info = info$rendering_inputs$items), auto_unbox = TRUE, null = 'null'))
