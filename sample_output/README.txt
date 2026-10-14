Sample output — SITE-A, 1 m calculation grid, Revit surfaces meshed at 10 m,
3 m working-area setback (the sample drawing has no excavation layer).

  results.json                       everything the UI or an API would render
  cutfill_report.xlsx                the report. Two tabs carry the soil-wise volume:
                                       "Volume by level and soil"  — site totals per level
                                       "Volume by block and soil"  — the same columns per 1 m block
                                     This sample was written with --block-sheet-max-rows 20000 to
                                     keep the file small; a full run writes all block rows.
  grid/volumes_by_level_and_soil.csv the soil-wise excavation quantity
  grid/grid_soil_profile.csv.gz      every 1 m block on the plot, soil volumes
  grid/grid_volumes_B*.csv.gz        every block in the footprint, per level
  revit/                             IFC, points files, LandXML, pyRevit script
  figures/                           plan, sections, volume chart, confidence map
  surfaces/                          existing ground as XYZ and ESRI ASCII grid
