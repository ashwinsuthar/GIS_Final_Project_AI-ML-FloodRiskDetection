\set ON_ERROR_STOP on
BEGIN;
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE SCHEMA IF NOT EXISTS atlas;
CREATE TABLE IF NOT EXISTS atlas.study (
    run text PRIMARY KEY,
    report jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS atlas.feature (
    run text NOT NULL REFERENCES atlas.study(run),
    layer text NOT NULL,
    fid bigint NOT NULL,
    properties jsonb NOT NULL,
    geom geometry(Geometry,32643) NOT NULL,
    PRIMARY KEY (run, layer, fid)
);
CREATE INDEX IF NOT EXISTS feature_geom ON atlas.feature USING gist(geom);
SELECT pg_read_file('/study/current.json')::jsonb->>'run' AS run \gset
INSERT INTO atlas.study
SELECT :'run',pg_read_file('/study/'||:'run'||'/report.json')::jsonb
ON CONFLICT (run) DO NOTHING;
INSERT INTO atlas.feature
SELECT :'run', layer, fid, feature->'properties',
       ST_Transform(ST_SetSRID(ST_GeomFromGeoJSON(feature->'geometry'),4326),32643)
FROM unnest(ARRAY['roads','buildings','waterways','wards','inventory','exposed_roads','exposed_buildings']) AS layers(layer)
CROSS JOIN LATERAL jsonb_array_elements(
    pg_read_file('/study/'||:'run'||'/'||layer||'.geojson')::jsonb->'features'
) WITH ORDINALITY AS elements(feature,fid)
ON CONFLICT (run,layer,fid) DO NOTHING;
COMMIT;
SELECT layer, count(*) AS feature_count FROM atlas.feature WHERE run=:'run' GROUP BY layer ORDER BY layer;
