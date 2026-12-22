#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Manual on-device test. No input media, network or production outputs.
set -eu
if [ "$#" != 1 ] || [ "$1" != --hardware ]; then
    echo "Usage: sh test-hevc.sh --hardware (opens the Venus encoder)" >&2
    exit 2
fi
for tool in ffmpeg ffprobe timeout awk; do
    command -v "$tool" >/dev/null || exit 2
done
umask 077
work=$(mktemp -d "${TMPDIR:-/tmp}/venus.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
trap 'exit 1' HUP INT TERM
(
    cd "$work"
    source='testsrc2=size=1920x1080:rate=25:duration=10'
    # Venus needs aligned NV12 input. Signal the visible height in the SPS.
    # Move the separate header one tick earlier to avoid a duplicate DTS.
    if ! timeout -s KILL 45 ffmpeg -nostdin -hide_banner -xerror -f lavfi -i "$source" \
        -pix_fmt nv12 -c:v hevc_v4l2m2m -num_output_buffers 6 -num_capture_buffers 6 \
        -vf pad=1920:1088:0:0 -fps_mode passthrough -enc_time_base 1:90000 \
        -bsf:v 'setts=ts=TS-not(N),hevc_metadata=crop_bottom=8' \
        -b:v 4500k -g 50 -f mpegts video.ts 2>encode.log; then
        tail -n 15 encode.log >&2
        exit 1
    fi
    grep -F 'Using device /dev/video' encode.log
    grep -F "driver 'qcom-venus'" encode.log
    ffmpeg -nostdin -v error -xerror -i video.ts -map 0:v -c copy movie.mkv
    ffprobe -v error -select_streams v -count_frames \
        -show_entries stream=codec_name,width,height,nb_read_frames -of csv=p=0 movie.mkv >result
    cat result
    grep -qx 'hevc,1920,1080,250' result
    ffprobe -v error -select_streams v -show_entries packet=pts_time -of csv=p=0 movie.mkv >pts
    awk '$1 !~ /^[0-9]+[.][0-9]+$/ || int($1*1000+0.5)!=(NR-1)*40 {exit 1}
         END {if (NR!=250) exit 1}' pts
    ffmpeg -nostdin -v error -xerror -i movie.mkv -f lavfi -i "$source" \
        -filter_complex 'psnr=stats_file=quality:shortest=1' -f null -
    awk '{for (i=1;i<=NF;i++) if ($i ~ /^psnr_avg:/) {
             split($i,a,":"); sum+=a[2]; n++
         }}
         END {if (n!=250 || NR!=250 || sum/n<25) exit 1
              printf "250 frames decoded, 40 ms spacing, mean frame PSNR %.2f dB\n",sum/n}' quality
)
