#!/bin/sh
set -eu
cd "$(dirname "$0")/../backend/src"
out=$(mktemp -d .checks.XXXXXX)
trap 'rm -rf "$out"' EXIT
java -m jdk.compiler/com.sun.tools.javac.Main -source 17 -target 17 -d "$out" main/java/dev/bankflow/Ledger.java test/java/dev/bankflow/LedgerChecks.java
java -cp "$out" dev.bankflow.LedgerChecks
