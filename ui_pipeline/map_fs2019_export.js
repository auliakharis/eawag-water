// Run in https://code.earthengine.google.com/ with an Earth Engine enabled account.
// Use the task's Run button; download the GeoTIFF and save the printed provenance JSON.
var asset = 'projects/malariaatlasproject/assets/accessibility/friction_surface/2019_v5_1_walking_only';
var friction = ee.Image(asset).select('friction');
var projection = friction.projection().getInfo();
// Includes every existing African region (including remote islands) plus a generous halo.
var bounds = [-27, -49, 66, 40];
print('Save as 2019_v5_1_walking_only.json', JSON.stringify({
  asset: asset, band: 'friction', units: 'min/m', crs: projection.crs,
  transform: projection.transform, export_bounds: bounds
}));
Export.image.toDrive({
  image: friction.toFloat().unmask({value: -9999, sameFootprint: false}),
  description: 'MAP_FS2019_Africa_walking_only',
  fileNamePrefix: '2019_v5_1_walking_only',
  region: ee.Geometry.Rectangle(bounds, 'EPSG:4326', false),
  crs: projection.crs,
  crsTransform: projection.transform,
  fileFormat: 'GeoTIFF',
  formatOptions: {cloudOptimized: true, noData: -9999},
  maxPixels: 1e9,
  fileDimensions: 16384
});
