#!/bin/bash -eu
# Builds the fuzz targets in fuzz/ into $OUT. ClusterFuzzLite runs this inside
# the image built from the Dockerfile next to it.

# The release build's hash-pinned packages include everything Bookwright needs.
python3 -m pip install --require-hashes -r .github/release/requirements.txt
python3 -m pip install --no-deps --no-build-isolation .

for fuzzer in fuzz/*_fuzzer.py; do
  compile_python_fuzzer "$fuzzer"
done

python3 fuzz/make_seeds.py "$OUT"
