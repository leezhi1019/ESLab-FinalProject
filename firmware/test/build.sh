#!/bin/sh
# Host (Mac / PC) builds of the firmware hit detector.
#   sh build.sh          build ./replay and ./test_hit_detect, then run the tests
set -e
cd "$(dirname "$0")"
INC=-I../AirTaiko/Core/Inc
SRC=../AirTaiko/Core/Src/hit_detect.c
cc -O2 -Wall -Wextra $INC -o replay replay.c $SRC -lm
cc -O2 -Wall -Wextra $INC -o test_hit_detect test_hit_detect.c $SRC -lm
./test_hit_detect
