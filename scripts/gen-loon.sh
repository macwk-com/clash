#!/bin/sh
# 兼容旧命令和 --refresh-devtools / --refresh-adult
exec sh "$(dirname "$0")/build.sh" "$@"
