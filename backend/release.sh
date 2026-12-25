#!/bin/sh
# Runs before each deploy goes live; a failure keeps the old version serving.
set -eu
: "${HOSTED_COPY:?set it only where the database is a hosted copy}"

alembic upgrade head
python -m src.cli load-approved --file approved/knowledge-base.json --replace
