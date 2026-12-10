#!/bin/sh
set -eu
trap 'exit 0' TERM INT

copy_secrets() {
  chmod 2770 /config-rw
  for file in /config-ro/*; do
    if [ -f "$file" ]; then
      target="/config-rw/$(basename "$file")"
      cp -L "$file" "$target"
      chmod 0660 "$target"
    fi
  done
}

copy_secrets
touch /config-rw/.ready
alive=0
failures=0
boot_time=0
while true; do
  sleep 2 &
  wait "$!" 2>/dev/null || true
  if wget -q -O /dev/null -T 2 http://127.0.0.1:8090/actuator/health/liveness 2>/dev/null; then
    failures=0
    boot_time=0
    if [ "$alive" -eq 0 ]; then
      rm -f /config-rw/* 2>/dev/null || true
      alive=1
    fi
  elif [ "$alive" -eq 1 ]; then
    failures=$((failures + 1))
    if ! nc -z 127.0.0.1 8090 2>/dev/null || [ "$failures" -ge 3 ]; then
      copy_secrets
      alive=0
      failures=0
      boot_time=0
    fi
  else
    boot_time=$((boot_time + 2))
    if [ "$boot_time" -ge 150 ] && [ ! -f /config-rw/InternalSecret ]; then
      copy_secrets
      boot_time=0
    fi
  fi
done
