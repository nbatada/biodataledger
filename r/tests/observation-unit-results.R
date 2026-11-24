local({
  library(BioDataLedger)
  root <- tempfile('observation-unit-'); dir.create(root)
  on.exit(unlink(root, recursive = TRUE), add = TRUE)
  writeLines(c('sample,value', 'S1,1'), file.path(root, 'table.csv'))
  writeLines('<svg/>', file.path(root, 'plot.svg'))
  project <- ProjectBundle$create('Synthetic observation units', root)
  source <- project$register_data('table.csv', 'input', hash = TRUE)
  source <- project$set_data_scope(source, list(observation_unit = 'cell', assay = 'RNA'), 'Synthetic source scope')
  analysis <- project$register_analysis('plot table', list(source))
  result <- project$register_result(source, analysis, hash = TRUE, observation_unit = 'sample')
  scope <- project$get_data(ref = result)$scope
  stopifnot(identical(scope$observation_unit, 'sample'), identical(scope$transformation_ref, analysis), is.null(scope$assay))
  figure <- project$register_figure('plot.svg', 'plot', analysis = analysis,
                                    figure_sources = list(rendering_inputs = list(result), relationship = 'declared'))
  normal <- project$get_figure(figure)$figure_sources$rendering_details[[1]]
  compact <- project$get_figure(figure, compact = TRUE)$rendering_details[[1]]
  info <- project$get_info(figure)$rendering_inputs$items[[1]]
  stopifnot(identical(normal$ref, result), identical(normal$name, 'table.csv'),
            identical(normal$observation_unit, 'sample'), identical(normal$observation_unit_status, 'recorded'),
            identical(compact$observation_unit, 'sample'), identical(info$observation_unit, 'sample'))
  inherited <- project$register_result(source, analysis, hash = TRUE)
  explicit <- project$register_result(source, analysis, ref = inherited, hash = TRUE, observation_unit = 'sample')
  rerun <- project$register_result('table.csv', analysis, ref = explicit, hash = TRUE)
  stopifnot(identical(project$get_data(ref = inherited)$scope$observation_unit, 'cell'),
            is.null(project$get_data(ref = rerun)$scope$observation_unit))
})
