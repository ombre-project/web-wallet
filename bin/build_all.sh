#!/bin/sh

# check for emscripten
[ -z ${EMSDK} ] \
  && {
    echo "Missing EMSDK Environment variable.  Did you remember to run 'source /path/to/emsdk/emsdk_env.sh' ?"
    [ "$(basename $0)" = "bash" ] \
    || { 
      echo "Terminating..."
      exit 1
    }
  }

# Ombre: the core is the Ombre source folder in OMBRE_DIR, built natively already (its translations header)
[ -f "${OMBRE_DIR}/src/cryptonote_config.h" ] || { echo "Set OMBRE_DIR to an Ombre source folder, e.g. OMBRE_DIR=\$HOME/ombre"; exit 1; }
[ -f "${OMBRE_DIR}/tests/ombre/commit-3.16-check.py" ] || { echo "Ombre in ${OMBRE_DIR} is older than commit 3.16, whose wallet fixes this wallet needs"; exit 1; }
[ -f "${OMBRE_DIR}/build/release/translations/translation_files.h" ] || { echo "Build Ombre in ${OMBRE_DIR} first"; exit 1; }
export OMBRE_DIR

# Ombre: name a missing program now, not after minutes of building
for PROGRAM in emcc node npm cmake make perl python3 git; do
  command -v ${PROGRAM} > /dev/null || { echo "${PROGRAM} is not on PATH (emsdk_env.sh puts emcc there: source it last)"; exit 1; }
done

# install node modules as package-lock.json gives them
npm ci || exit 1

# build boost
./bin/build_boost_emscripten.sh || exit 1

# build openssl
./bin/build_openssl_emscripten.sh || exit 1

# build dist (wasm, commonjs , web worker)
./bin/build_dist.sh || exit 1

# Ombre: bundle the wallet page; bin/make_site.mjs makes a site of it
npm run build_site || exit 1

# Ombre: no browser tests; monero-ts's tests need monerod. The checks are in tests/ombre/.
