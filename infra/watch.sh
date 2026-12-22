#!/bin/bash
# Sends two numbers to CloudWatch: how many alerts are on, and how full the data disk is. If this
# fails, no number arrives, and CloudWatch warns us about that too.
set -euo pipefail

send() {
  aws cloudwatch put-metric-data --namespace Tillkeeper --metric-name "$1" --value "$2"
}

send DiskUsed "$(df --output=pcent /data | tail -1 | tr -dc 0-9)"
send AlertsFiring "$(curl -sf http://127.0.0.1:9090/api/v1/alerts |
  jq '[.data.alerts[] | select(.state == "firing")] | length')"
