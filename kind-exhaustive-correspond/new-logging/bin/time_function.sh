#!/bin/bash

function utc_time() {
    UTC=$(TZ=UTC date +"%Y-%m-%dT%H:%M:%S")
}

function utc_journalctl_format() {
    UTC_J_20min_ago=$(TZ=UTC date +"%Y-%m-%d %H:%M:%S" --date="20 minutes ago")
}

function cdt_time() {
    CDT=$(TZ=America/Guayaquil date +"%Y-%m-%dT%H:%M:%S")
}

function update_time() {
    UTC=$(TZ=UTC date +"%Y-%m-%dT%H:%M:%S")
    CDT=$(TZ=America/Guayaquil date +"%Y-%m-%dT%H:%M:%S")
}

utc_journalctl_format
update_time