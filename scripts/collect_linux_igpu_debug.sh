#!/usr/bin/env bash
set -u

timestamp="$(date +%Y%m%d-%H%M%S)"
out_dir="${IGPU_DEBUG_DIR:-"$PWD/igpu-linux-debug-$timestamp"}"

mkdir -p "$out_dir"/{commands,debugfs,edid,sysfs}

log() {
  printf '%s\n' "$*"
}

run_cmd() {
  local name="$1"
  shift
  {
    printf '$'
    printf ' %q' "$@"
    printf '\n\n'
    "$@"
  } >"$out_dir/commands/$name.txt" 2>&1 || true
}

run_shell() {
  local name="$1"
  local command="$2"
  {
    printf '$ %s\n\n' "$command"
    bash -lc "$command"
  } >"$out_dir/commands/$name.txt" 2>&1 || true
}

log "Writing Linux iGPU debug output to: $out_dir"

if [ "$(id -u)" != "0" ]; then
  {
    echo "This script was not run as root."
    echo "Run with sudo for dmesg and /sys/kernel/debug/dri/i915_display_info."
  } | tee "$out_dir/root-warning.txt" >/dev/null
fi

run_cmd uname uname -a
run_cmd date date
run_cmd hostnamectl hostnamectl
run_cmd lscpu lscpu
run_cmd lsblk lsblk -f
run_cmd proc_cmdline cat /proc/cmdline
run_cmd lspci lspci -nn
run_shell lspci_igpu 'lspci -nnvv -s 00:02.0'
run_shell lsmod_i915 'lsmod | grep -E "^i915|^drm|^video"'
run_shell dmesg_i915 'dmesg | grep -Ei "i915|drm|edid|hdmi|displayport|display|dp aux|firmware" | tail -n 400'

if command -v modetest >/dev/null 2>&1; then
  run_cmd modetest_connectors modetest -M i915 -c
  run_cmd modetest_properties modetest -M i915 -p
fi

if command -v drm_info >/dev/null 2>&1; then
  run_cmd drm_info drm_info
fi

if command -v xrandr >/dev/null 2>&1; then
  run_cmd xrandr_verbose xrandr --verbose
fi

summary="$out_dir/connector-summary.txt"
: >"$summary"

for connector in /sys/class/drm/card*-*; do
  [ -d "$connector" ] || continue
  name="${connector##*/}"
  connector_dir="$out_dir/sysfs/$name"
  mkdir -p "$connector_dir"

  status="$(cat "$connector/status" 2>/dev/null || echo unknown)"
  enabled="$(cat "$connector/enabled" 2>/dev/null || echo unknown)"

  {
    printf '%s\n' "$name"
    printf '  status: %s\n' "$status"
    printf '  enabled: %s\n' "$enabled"
    printf '  path: %s\n' "$connector"
    printf '  modes:'
    if [ -r "$connector/modes" ]; then
      tr '\n' ' ' <"$connector/modes"
    fi
    printf '\n'
  } >>"$summary"

  for item in status enabled modes dpms; do
    [ -e "$connector/$item" ] && cp "$connector/$item" "$connector_dir/$item" 2>/dev/null || true
  done

  if [ -s "$connector/edid" ]; then
    cp "$connector/edid" "$out_dir/edid/$name.bin" 2>/dev/null || true
    sha256sum "$connector/edid" >>"$out_dir/edid/sha256sums.txt" 2>/dev/null || true
    if command -v edid-decode >/dev/null 2>&1; then
      edid-decode "$connector/edid" >"$out_dir/edid/$name.txt" 2>&1 || true
    elif command -v xxd >/dev/null 2>&1; then
      xxd "$connector/edid" >"$out_dir/edid/$name.hex" 2>/dev/null || true
    fi
  else
    printf '  edid: missing or empty\n' >>"$summary"
  fi

  printf '\n' >>"$summary"
done

if [ "$(id -u)" = "0" ] && ! mountpoint -q /sys/kernel/debug; then
  mount -t debugfs debugfs /sys/kernel/debug 2>/dev/null || true
fi

if [ -d /sys/kernel/debug/dri ]; then
  for dri_dir in /sys/kernel/debug/dri/*; do
    [ -d "$dri_dir" ] || continue
    name="${dri_dir##*/}"
    target="$out_dir/debugfs/dri-$name"
    mkdir -p "$target"
    for item in \
      name \
      i915_capabilities \
      i915_display_info \
      i915_frequency_info \
      i915_guc_info \
      i915_runtime_pm_status \
      i915_wedged; do
      [ -r "$dri_dir/$item" ] && cp "$dri_dir/$item" "$target/$item" 2>/dev/null || true
    done
  done
fi

log "Done. Copy this folder back to the flash drive if it is not already there:"
log "$out_dir"
