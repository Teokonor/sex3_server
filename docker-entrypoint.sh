#!/bin/sh
set -e

mkdir -p /srv/app/data /srv/app/replays
chown -R appuser:appuser /srv/app/data /srv/app/replays
exec gosu appuser "$@"
