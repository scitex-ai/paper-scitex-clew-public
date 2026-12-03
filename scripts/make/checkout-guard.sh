#!/usr/bin/env bash
# -*- coding: utf-8 -*-
# File: scripts/make/checkout-guard.sh
#
# Refuse a build of one checkout started from inside a DIFFERENT git
# worktree of the same repository.
#
# The Makefile resolves its root from its own location, so
# `make -f <A>/Makefile compile` run from worktree <B> builds <A>. When the
# invoker stands in <B> they almost certainly meant <B>; building <A>
# silently has twice compiled the wrong checkout. This guard makes that a
# loud error instead.
#
# Allowed: the cwd is inside <A> itself (any subdirectory), outside any git
# checkout, or inside an unrelated repository.
#
# Usage: checkout-guard.sh <ROOT of the Makefile> <invocation cwd>
# Exit:  0 allowed, 1 refused, 2 usage error.

set -euo pipefail

if [ $# -ne 2 ]; then
    echo "usage: $(basename "$0") <root> <cwd>" >&2
    exit 2
fi
root="$1"
cwd="$2"

toplevel() { git -C "$1" rev-parse --show-toplevel 2>/dev/null; }
common_dir() { git -C "$1" rev-parse --path-format=absolute --git-common-dir 2>/dev/null; }

root_top="$(toplevel "$root")" || {
    echo "[checkout-guard] REFUSED: $root is not inside a git checkout" >&2
    exit 1
}
# The cwd is outside any git checkout: nothing to confuse it with.
cwd_top="$(toplevel "$cwd")" || exit 0

[ "$cwd_top" = "$root_top" ] && exit 0

# Different checkouts: refuse only when both are worktrees of one repository.
if [ "$(common_dir "$cwd")" = "$(common_dir "$root")" ]; then
    {
        echo "[checkout-guard] REFUSED: this Makefile builds $root_top,"
        echo "[checkout-guard]   but the cwd is a different worktree: $cwd_top"
        echo "[checkout-guard]   Run 'make -C $cwd_top <target>' to build the worktree you are in,"
        echo "[checkout-guard]   or 'make -C $root_top <target>' to build this one."
    } >&2
    exit 1
fi
exit 0
