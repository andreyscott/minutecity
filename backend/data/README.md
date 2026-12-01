# OSM data

Every `*.pbf` file in this directory is a **region** the API can analyse. Its
coverage is read from the PBF header (or from a
`name_minLon,minLat_maxLon,maxLat.osm.pbf` file name), and each request is
served from the smallest region that covers it. `GET /regions` lists them.

To add a city, download an extract and drop it in here, e.g.:

    curl -L https://download.geofabrik.de/europe/great-britain/england/greater-london-latest.osm.pbf          -o data/greater-london-latest.osm.pbf

Smaller files parse faster: a city-sized extract from https://extract.bbbike.org/
(or `osmium extract`) is much quicker than a whole country or state.

Parsed areas are cached in `OSM_CACHE_DIR` (default `cache/`). Pre-build the
cache for the preset cities with:

    python -m scripts.build_cache
