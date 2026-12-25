#!/usr/bin/env bash
# Tests for deploy/update.sh. Run: bash deploy/test_update.sh [test name ...]
#
# They need bash and git only. docker, flock and sleep are replaced by small fakes: the fake
# docker keeps the image tags and the running container as files. Every test gets its own
# sandbox with a bare "origin" repository and a clone of it as the server's folder.
set -euo pipefail

SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/update.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

IMAGE="ghcr.io/owner/bot"
PARALLEL_TESTS=6

export GIT_AUTHOR_NAME=test GIT_AUTHOR_EMAIL=test@example.invalid
export GIT_COMMITTER_NAME=test GIT_COMMITTER_EMAIL=test@example.invalid
export GIT_CONFIG_NOSYSTEM=1

# Write the fake programs into $SANDBOX/fakebin.
make_fakes() {
    cat > "$SANDBOX/fakebin/docker" <<'FAKE'
#!/usr/bin/env bash
# State: images/<id>, tags/<reference with / as %> with an id, running with an id. The file
# "crashes" lists the ids of images whose container restarts all the time.
cd "$SANDBOX"
printf '%s\n' "$*" >> calls.log
echo "private docker output" >&2
for word; do last="$word"; done
running=""
[[ ! -e running ]] || running="$(< running)"

# Set ID to the image id of a reference; an unknown reference gives an empty ID.
find_id() {
    ID=""
    if [[ "$1" == id-* ]]; then
        [[ ! -e "images/$1" ]] || ID="$1"
    elif [[ -e "tags/${1//\//%}" ]]; then
        ID="$(< "tags/${1//\//%}")"
    fi
}

case "$*" in
    "compose config --images") echo ghcr.io/owner/bot:latest ;;
    "exec jopae-bot python -c "*) [[ -n "$running" ]] && cat clock ;;
    "inspect --format {{.Image}} jopae-bot") [[ -n "$running" ]] && echo "$running" ;;
    "inspect --format {{.State.Running}} {{.State.StartedAt}} jopae-bot")
        started=0
        if [[ -e crashes && " $(< crashes) " == *" $running "* ]]; then
            started="$(($(cat restarts 2> /dev/null || echo 0) + 1))"
            echo "$started" > restarts
        fi
        echo "true $started" ;;
    "image inspect --format {{.Id}} "*) find_id "$last"; [[ -n "$ID" ]] && echo "$ID" ;;
    "pull --quiet "*)
        [[ ! -e pull_fails ]] || exit 1
        : > "images/id-${last##*:}"
        echo "id-${last##*:}" > "tags/${last//\//%}" ;;
    "tag "*) find_id "$2"; [[ -n "$ID" ]] && echo "$ID" > "tags/${last//\//%}" ;;
    "image rm id-"*) rm "images/$last"; echo "$last" >> deleted.log ;;
    "image rm "*) rm "tags/${last//\//%}" ;;
    "compose up -d --no-build") find_id ghcr.io/owner/bot:latest; echo "$ID" > running ;;
    "compose logs "*) echo "private container log" ;;
    *) echo "unexpected docker call: $*" >> unexpected.log; exit 1 ;;
esac
FAKE
    printf '#!/usr/bin/env bash\nexit 0\n' > "$SANDBOX/fakebin/flock"
    cat > "$SANDBOX/fakebin/sleep" <<'FAKE'
#!/usr/bin/env bash
echo "sleep $1" >> "$SANDBOX/calls.log"
[[ ! -e "$SANDBOX/lose_database" ]] || rm -f "$SANDBOX/server/subscriptions.db"
FAKE
    chmod +x "$SANDBOX/fakebin/"*
    # Never let a test reach the real docker.
    [[ "$(PATH="$SANDBOX/fakebin:$PATH" command -v docker)" == "$SANDBOX/fakebin/docker" ]] || exit 1
}

# Create the template of a sandbox: origin/main has the commits OLD and NEW, the server has
# OLD and runs it. The remotes are relative paths, so a copy of the template works alone.
make_template() {
    export SANDBOX="$WORK/template"
    mkdir -p "$SANDBOX/fakebin" "$SANDBOX/tags" "$SANDBOX/images" "$SANDBOX/home"
    make_fakes

    git init -q --bare -b main "$SANDBOX/origin.git"
    git clone -q "$SANDBOX/origin.git" "$SANDBOX/seed" 2> /dev/null
    git -C "$SANDBOX/seed" remote set-url origin ../origin.git
    mkdir "$SANDBOX/seed/deploy"
    cp "$SCRIPT" "$SANDBOX/seed/deploy/update.sh"
    printf '*.db\n' > "$SANDBOX/seed/.gitignore"
    printf 'version: old\n' > "$SANDBOX/seed/docker-compose.yml"
    git -C "$SANDBOX/seed" add .
    git -C "$SANDBOX/seed" commit -q -m old
    git -C "$SANDBOX/seed" push -q origin HEAD:main
    OLD="$(git -C "$SANDBOX/seed" rev-parse HEAD)"
    git clone -q -b main "$SANDBOX/origin.git" "$SANDBOX/server"
    git -C "$SANDBOX/server" remote set-url origin ../origin.git
    push_commit new
    NEW="$COMMIT"

    printf 'real subscribers' > "$SANDBOX/server/subscriptions.db"
    printf '12:00\n' > "$SANDBOX/clock"
    touch "$SANDBOX/images/id-$OLD"
    printf 'id-%s\n' "$OLD" | tee "$SANDBOX/tags/${IMAGE//\//%}:latest" > "$SANDBOX/running"
}

# Give the current test its own copy of the template.
make_sandbox() {
    SANDBOX="$WORK/sandbox.$CURRENT"
    cp -r "$WORK/template" "$SANDBOX"
    export SANDBOX HOME="$SANDBOX/home"
    unset SSH_ORIGINAL_COMMAND
}

# Push one more commit to origin/main and set COMMIT to its hash.
push_commit() {
    printf 'version: %s\n' "$1" > "$SANDBOX/seed/docker-compose.yml"
    git -C "$SANDBOX/seed" commit -q -a -m "$1"
    git -C "$SANDBOX/seed" push -q origin HEAD:main
    COMMIT="$(git -C "$SANDBOX/seed" rev-parse HEAD)"
}

# Run the server's copy of the script. Sets STATUS; the output goes to $SANDBOX/out.
run_update() {
    STATUS=0
    PATH="$SANDBOX/fakebin:$PATH" bash "$SANDBOX/server/deploy/update.sh" "$@" \
        > "$SANDBOX/out" 2>&1 || STATUS=$?
}

# Record a failed check in a file: the tests run where bash ignores "set -e".
fail() {
    printf 'FAIL %s: %s\n' "$CURRENT" "$*"
    sed 's/^/    /' "$SANDBOX/out" 2> /dev/null || true
    touch "$WORK/failed.$CURRENT"
}

expect_status() { [[ "$STATUS" == "$1" ]] || fail "exit status $STATUS, expected $1"; }
expect_output() { grep -qF -- "$1" "$SANDBOX/out" || fail "the output does not contain '$1'"; }

# Check that the clone is at the commit, its image runs and the subscribers are untouched.
expect_running() {
    local head
    head="$(git -C "$SANDBOX/server" rev-parse HEAD)"
    [[ "$head" == "$1" ]] || fail "the clone is at $head, expected $1"
    [[ "$(< "$SANDBOX/running")" == "id-$1" ]] || fail "$(< "$SANDBOX/running") runs, expected $1"
    [[ "$(< "$SANDBOX/tags/${IMAGE//\//%}:latest")" == "id-$1" ]] || fail "latest is not $1"
    [[ "$(cat "$SANDBOX/server/subscriptions.db")" == "real subscribers" ]] \
        || fail "the file with the subscribers was changed"
}

expect_not_started() {
    ! grep -qs '^compose up' "$SANDBOX/calls.log" || fail "the container was started again"
}

expect_previous() {
    [[ "$(cat "$SANDBOX/tags/${IMAGE//\//%}:previous" 2> /dev/null)" == "id-$1" ]] \
        || fail "the tag previous is not $1"
}

test_updates_to_the_commit() {
    make_sandbox
    run_update "$NEW"
    expect_status 0
    expect_output "done: ${NEW:0:7} runs"
    expect_running "$NEW"
    expect_previous "$OLD"
    [[ ! -e "$SANDBOX/tags/${IMAGE//\//%}:$NEW" ]] || fail "the tag of the commit was left"
    [[ ! -e "$SANDBOX/deleted.log" ]] || fail "an image was deleted"
}

test_takes_the_commit_from_ssh() {
    make_sandbox
    SSH_ORIGINAL_COMMAND="$NEW" run_update
    expect_status 0
    expect_running "$NEW"
}

test_refuses_anything_but_a_hash() {
    local text
    make_sandbox
    for text in "" "main" "$NEW; touch $SANDBOX/hacked" "--help" "${NEW:0:7}"; do
        SSH_ORIGINAL_COMMAND="$text" run_update
        expect_status 2
    done
    [[ ! -e "$SANDBOX/hacked" ]] || fail "the text was run as a command"
    [[ ! -e "$SANDBOX/calls.log" ]] || fail "docker was called"
    expect_running "$OLD"
}

test_refuses_a_commit_outside_main() {
    make_sandbox
    git -C "$SANDBOX/seed" switch -q -c other
    printf 'version: other\n' > "$SANDBOX/seed/docker-compose.yml"
    git -C "$SANDBOX/seed" commit -q -a -m other
    git -C "$SANDBOX/seed" push -q origin other
    run_update "$(git -C "$SANDBOX/seed" rev-parse HEAD)"
    expect_status 1
    expect_output "the commit is not on main"
    expect_not_started
    expect_running "$OLD"
}

test_refuses_a_clone_changed_by_hand() {
    make_sandbox
    printf 'version: by hand\n' > "$SANDBOX/server/docker-compose.yml"
    run_update "$NEW"
    expect_status 1
    expect_output "changed by hand"
    grep -q "by hand" "$SANDBOX/server/docker-compose.yml" || fail "the change was lost"
    expect_not_started
}

test_refuses_to_work_without_the_subscribers() {
    make_sandbox
    rm "$SANDBOX/server/subscriptions.db"
    run_update "$NEW"
    expect_status 1
    expect_output "subscriptions.db is not a file in the clone; nothing was changed"
    [[ ! -e "$SANDBOX/server/subscriptions.db" ]] || fail "the file was created"
    # This is what Docker leaves when the file was missing at a start.
    mkdir "$SANDBOX/server/subscriptions.db"
    run_update "$NEW"
    expect_status 1
    expect_output "subscriptions.db is not a file in the clone; nothing was changed"
    expect_not_started
    [[ "$(git -C "$SANDBOX/server" rev-parse HEAD)" == "$OLD" ]] || fail "the clone was moved"
}

test_does_not_start_when_the_subscribers_disappear() {
    make_sandbox
    printf '07:00\n' > "$SANDBOX/clock"
    touch "$SANDBOX/lose_database"
    run_update "$NEW"
    expect_status 1
    expect_output "subscriptions.db is not a file; the bot was not started"
    expect_not_started
}

test_skips_an_older_commit() {
    make_sandbox
    run_update "$NEW"
    run_update "$OLD"
    expect_status 0
    expect_output "nothing to do"
    expect_running "$NEW"
}

test_runs_the_same_commit_again() {
    make_sandbox
    run_update "$NEW"
    run_update "$NEW"
    expect_status 0
    expect_running "$NEW"
    expect_previous "$OLD"
    [[ ! -e "$SANDBOX/deleted.log" ]] || fail "an image was deleted"
}

test_keeps_two_versions_of_the_image() {
    make_sandbox
    run_update "$NEW"
    push_commit newest
    run_update "$COMMIT"
    expect_status 0
    expect_running "$COMMIT"
    expect_previous "$NEW"
    [[ "$(cat "$SANDBOX/deleted.log")" == "id-$OLD" ]] || fail "expected only $OLD to be deleted"
}

test_waits_until_the_morning_messages_are_out() {
    local time
    make_sandbox
    for time in 06:45 07:00 07:09; do
        rm -f "$SANDBOX/calls.log"
        printf '%s\n' "$time" > "$SANDBOX/clock"
        push_commit "at $time"
        run_update "$COMMIT"
        expect_status 0
        expect_output "the morning messages are due"
        expect_running "$COMMIT"
        # The first pause is the wait, and the start comes after it.
        case "$time" in 06:45) pause=1500 ;; 07:00) pause=600 ;; 07:09) pause=60 ;; esac
        [[ "$(grep -E '^(sleep|compose up)' "$SANDBOX/calls.log" | head -n 2)" \
            == "sleep $pause"$'\n'"compose up -d --no-build" ]] || fail "wrong order at $time"
    done
}

test_does_not_wait_at_another_time() {
    local time
    make_sandbox
    for time in 06:44 07:10 08:09 19:00 00:00; do
        printf '%s\n' "$time" > "$SANDBOX/clock"
        push_commit "at $time"
        run_update "$COMMIT"
        expect_status 0
        ! grep -q waiting "$SANDBOX/out" || fail "the script waited at $time"
    done
}

test_updates_a_bot_that_does_not_run() {
    make_sandbox
    printf '07:00\n' > "$SANDBOX/clock"
    rm "$SANDBOX/running"
    run_update "$NEW"
    expect_status 0
    expect_output "the bot does not run now"
    expect_running "$NEW"
}

test_failed_pull_does_not_touch_the_container() {
    make_sandbox
    touch "$SANDBOX/pull_fails"
    run_update "$NEW"
    expect_status 1
    expect_output "the running version was not touched"
    expect_not_started
    expect_running "$OLD"
}

test_goes_back_when_the_bot_restarts() {
    make_sandbox
    printf 'id-%s\n' "$NEW" > "$SANDBOX/crashes"
    run_update "$NEW"
    expect_status 1
    expect_output "the earlier version runs again"
    expect_running "$OLD"
    grep -q "private container log" "$HOME/jopae-bot-update.log" || fail "the logs were not saved"
}

test_says_when_the_rollback_fails_too() {
    make_sandbox
    printf 'id-%s id-%s\n' "$NEW" "$OLD" > "$SANDBOX/crashes"
    run_update "$NEW"
    expect_status 1
    expect_output "ROLLBACK FAILED"
}

test_updates_after_a_failed_update() {
    make_sandbox
    printf 'id-%s\n' "$NEW" > "$SANDBOX/crashes"
    run_update "$NEW"
    push_commit fixed
    run_update "$COMMIT"
    expect_status 0
    expect_running "$COMMIT"
    expect_previous "$OLD"
}

test_prints_nothing_private() {
    make_sandbox
    printf 'id-%s\n' "$NEW" > "$SANDBOX/crashes"
    run_update "$NEW"
    ! grep -q private "$SANDBOX/out" || fail "private text in the output"
    ! grep -qv '^\[update\] ' "$SANDBOX/out" || fail "a line that is not from the script"
}

test_goes_on_when_the_connection_closes() {
    make_sandbox
    PATH="$SANDBOX/fakebin:$PATH" bash "$SANDBOX/server/deploy/update.sh" "$NEW" 2>&1 | true
    expect_running "$NEW"
}

# Run one test and keep its output and result as files.
run_test() {
    if ("$CURRENT") > "$WORK/output.$CURRENT" 2>&1 && [[ ! -e "$WORK/failed.$CURRENT" ]]; then
        touch "$WORK/passed.$CURRENT"
    fi
}

make_template
tests="${*:-$(compgen -A function test_)}"
for CURRENT in $tests; do
    # Every test has its own sandbox, so several run at the same time.
    while (($(jobs -rp | wc -l) >= PARALLEL_TESTS)); do wait -n || true; done
    run_test &
done
wait

passed=0
failed=0
for CURRENT in $tests; do
    if [[ -e "$WORK/passed.$CURRENT" ]]; then
        passed=$((passed + 1))
    else
        failed=$((failed + 1))
        printf 'failed: %s\n' "$CURRENT"
        cat "$WORK/output.$CURRENT"
    fi
done
if compgen -G "$WORK/sandbox.*/unexpected.log" > /dev/null; then
    cat "$WORK"/sandbox.*/unexpected.log
    failed=$((failed + 1))
fi
printf '%d passed, %d failed\n' "$passed" "$failed"
((failed == 0))
