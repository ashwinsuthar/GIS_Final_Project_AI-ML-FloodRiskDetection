// Earth Engine Code Editor visual cross-check for the December 2026 screening inputs.
// Export to a separate input folder: GRD is distinct from the RTC training product.
var aoi = ee.Geometry.Rectangle([77.44, 12.82, 77.80, 13.16], null, false);
var crs = "EPSG:32643";
var grid = [30, 0, 0, 0, -30, 0];
var s1 = ee
  .ImageCollection("COPERNICUS/S1_GRD")
  .filterBounds(aoi)
  .filter(ee.Filter.eq("instrumentMode", "IW"))
  .filter(ee.Filter.eq("relativeOrbitNumber_start", 165))
  .filter(ee.Filter.listContains("transmitterReceiverPolarisation", "VH"));
function scene(date) {
  var start = ee.Date(date);
  var set = s1.filterDate(start, start.advance(1, "day"));
  print("Radar acquisitions on " + date, set.size());
  return set.mosaic();
}
function power(image, band) {
  return ee.Image(10).pow(image.select(band).divide(10));
}
var before = scene("2026-11-14");
var optSet = ee
  .ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
  .filterBounds(aoi)
  .filterDate("2026-11-23", "2026-11-24")
  .filter(ee.Filter.eq("MGRS_TILE", "43PGQ"));
print("Optical acquisitions", optSet.size());
var optical = optSet.mosaic();
var bands = {
  vv: power(before, "VV"),
  vh: power(before, "VH"),
  SCL: optical.select("SCL"),
};
["B03", "B04", "B08", "B11"].forEach(function (name) {
  var band = { B03: "B3", B04: "B4", B08: "B8", B11: "B11" }[name];
  // Restore the source DN convention consumed by the common feature extractor.
  bands[name] = optical.select(band).add(1000);
});
Object.keys(bands).forEach(function (name) {
  Export.image.toDrive({
    image: bands[name].float().unmask(-9999),
    description: "atlas_" + name,
    fileNamePrefix: name,
    folder: "BengaluruAtlas",
    region: aoi,
    crs: crs,
    crsTransform: grid,
    maxPixels: 1e9,
    fileFormat: "GeoTIFF",
    formatOptions: { noData: -9999, cloudOptimized: true },
  });
});
Map.centerObject(aoi, 10);
Map.addLayer(
  optical,
  { bands: ["B4", "B3", "B2"], min: 0, max: 3000 },
  "November optical",
);
Map.addLayer(
  before.select("VV"),
  { min: -24, max: 0 },
  "November VV (dB)",
  false,
);
