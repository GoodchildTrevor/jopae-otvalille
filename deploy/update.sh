#!/usr/bin/env bash
# Update the bot on the server to one commit that GitHub Actions has tested and built.
#
# Usage: deploy/update.sh <full commit hash>
#
# The job "deploy" of .github/workflows/image.yml calls it over SSH. The key of that job has
#   restrict,command="<path of this file>"
# in ~/.ssh/authorized_keys, so sshd runs this script whatever the client sends. The text the
# client sent arrives in SSH_ORIGINAL_COMMAND and must be the hash of a commit on origin/main.
#
# Steps: move the clone to the commit, pull the image of that commit, start it, check that it
# keeps running. When a step fails, the clone and the image go back to the ones from before.
#
# subscriptions.db holds the real subscribers. This script only checks that the file is there.
#
# The logs of GitHub Actions are public in a public repository. So this script prints only
# its own short lines; the output of git and docker goes to LOG_FILE on the server.
#
# The whole body is one block, so bash reads the file to the end before it runs anything:
# the update itself can change this file.
{
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
BRANCH="main"
# The container_name in docker-compose.yml.
CONTAINER="jopae-bot"
DATABASE="subscriptions.db"
LOG_FILE="$HOME/jopae-bot-update.log"
LOCK_WAIT_SECONDS=600
START_TIMEOUT_SECONDS=120
# A bot that crashes at its start is restarted by Docker within this time.
SETTLE_SECONDS=30
# No restart in this time of the day, in minutes after midnight in the timezone of the bot.
# The messages go out at 07:00. A failed update needs up to 5 minutes to go back, and the
# requests for one message can take more than a minute.
NO_RESTART_FROM=$((6 * 60 + 45))
NO_RESTART_TO=$((7 * 60 + 10))
# Prints the time of the bot. It reads the timezone the same way as jopae_tg_bot.py.
CLOCK='import datetime, os, pytz
zone = pytz.timezone(os.getenv("TIMEZONE", "UTC"))
print(datetime.datetime.now(zone).strftime("%H:%M"))'

# Nobody can type a password here: a clone that needs a login must fail at once.
export GIT_TERMINAL_PROMPT=0

# Commit of the clone and image of the container before the update.
BEFORE=""
PREVIOUS_ID=""
# Image name from docker-compose.yml, without the tag.
IMAGE=""
# Becomes "yes" when "latest" may already point to the new image.
IMAGE_CHANGED=""

# Print one line for the caller and keep it in the log. A lost connection must not stop a
# started update, so a failed write is ignored.
say() {
    printf '[update] %s\n' "$*" 2> /dev/null || true
    printf '%s [update] %s\n' "$(date '+%F %T')" "$*" >> "$LOG_FILE"
}

die() {
    say "ERROR: $*"
    exit 1
}

# Run a command with its output in the log file only.
run() {
    "$@" >> "$LOG_FILE" 2>&1
}

# Refuse a clone that is not a plain copy of the branch: the update would mix with the
# changes made by hand, and a rollback would delete them.
check_clone() {
    [[ "$(git symbolic-ref --quiet --short HEAD)" == "$BRANCH" ]] \
        || die "the clone is not on the branch $BRANCH"
    git diff --quiet && git diff --cached --quiet \
        || die "tracked files of the clone were changed by hand; revert the changes first"
}

# The jobs of the bot live only in its memory, so a restart at 07:00 loses the message of
# that day. Wait until the messages are out.
wait_for_messages() {
    local time now
    time="$(docker exec "$CONTAINER" python -c "$CLOCK")" || time=""
    if [[ ! "$time" =~ ^([0-9]{2}):([0-9]{2})$ ]]; then
        say "the bot does not run now, so no message can be lost"
        return 0
    fi
    now=$((10#${BASH_REMATCH[1]} * 60 + 10#${BASH_REMATCH[2]}))
    if ((now >= NO_RESTART_FROM && now < NO_RESTART_TO)); then
        say "the morning messages are due; waiting $((NO_RESTART_TO - now)) minutes"
        sleep "$(((NO_RESTART_TO - now) * 60))"
    fi
}

# Print whether the container runs and since when. Every restart changes the second value.
container_state() {
    docker inspect --format '{{.State.Running}} {{.State.StartedAt}}' "$CONTAINER"
}

# Start the local "latest" image and check that the container does not stop or restart.
start_bot() {
    local first second
    # Docker would create a folder with this name, and the bot would lose its subscribers.
    [[ -f "$DATABASE" ]] || {
        say "$DATABASE is not a file; the bot was not started"
        return 1
    }
    run timeout --kill-after=10 "$START_TIMEOUT_SECONDS" docker compose up -d --no-build || return 1
    first="$(container_state)" || return 1
    sleep "$SETTLE_SECONDS"
    second="$(container_state)" || return 1
    [[ "$first" == "true "* && "$first" == "$second" ]]
}

# Bring the clone and the container to the commit. The caller tests the result, and bash
# ignores "set -e" in that case, so every step returns its failure itself.
# :param 1: commit hash
apply_update() {
    local commit="$1" name
    run git merge --ff-only "$commit" || {
        say "the clone cannot be fast-forwarded to the commit"
        return 1
    }
    name="$(docker compose config --images)" || name=""
    [[ "$name" == ghcr.io/*:latest ]] || {
        say "docker compose cannot read its files, or the image is not ghcr.io/...:latest"
        return 1
    }
    IMAGE="${name%:latest}"
    PREVIOUS_ID="$(docker inspect --format '{{.Image}}' "$CONTAINER")" || PREVIOUS_ID=""

    run docker pull --quiet "$IMAGE:$commit" || {
        say "cannot pull the image of the commit"
        return 1
    }
    wait_for_messages
    # The container keeps using "latest", so "docker compose up -d" by hand starts the same
    # version later, for example after a change in .env.
    IMAGE_CHANGED="yes"
    run docker tag "$IMAGE:$commit" "$IMAGE:latest" || return 1
    say "starting the new version"
    start_bot || {
        say "the new version did not start or did not keep running"
        return 1
    }
}

# Return the clone and the container to the version from before the update.
roll_back() {
    run git reset --hard "$BEFORE" || {
        say "ROLLBACK FAILED: the clone could not be reset"
        return 1
    }
    if [[ -z "$IMAGE_CHANGED" ]]; then
        say "the running version was not touched"
        return 0
    fi
    # The container of the failed version is replaced now, so keep its last lines.
    run docker compose logs --no-color --timestamps --tail 200 || true
    [[ -n "$PREVIOUS_ID" ]] || {
        say "ROLLBACK FAILED: there is no earlier image to go back to"
        return 1
    }
    run docker tag "$PREVIOUS_ID" "$IMAGE:latest" && start_bot || {
        say "ROLLBACK FAILED: the earlier version does not run either; the bot may be down"
        return 1
    }
    say "the earlier version runs again"
}

# Keep the replaced image under the tag "previous" and delete the one that had this tag, so
# the disk holds two versions. Only images of the bot are touched, by their exact id.
tidy_images() {
    local new stale
    new="$(docker image inspect --format '{{.Id}}' "$IMAGE:latest")"
    [[ -n "$PREVIOUS_ID" && "$PREVIOUS_ID" != "$new" ]] || return 0
    stale="$(docker image inspect --format '{{.Id}}' "$IMAGE:previous")" || stale=""
    run docker tag "$PREVIOUS_ID" "$IMAGE:previous"
    if [[ -n "$stale" && "$stale" != "$PREVIOUS_ID" && "$stale" != "$new" ]]; then
        run docker image rm "$stale" || say "an old image could not be deleted; see the log"
    fi
}

main() {
    local commit="${1:-${SSH_ORIGINAL_COMMAND:-}}" result=0
    if [[ ! "$commit" =~ ^[0-9a-f]{40}$ ]]; then
        printf '[update] ERROR: expected a full commit hash\n' >&2
        exit 2
    fi

    cd "$REPO_DIR"
    exec 9> "$(git rev-parse --git-dir)/jopae-bot-update.lock"
    flock -w "$LOCK_WAIT_SECONDS" 9 || die "another update is still running"

    [[ ! -e "$LOG_FILE" ]] || mv -f "$LOG_FILE" "$LOG_FILE.1"
    install -m 600 /dev/null "$LOG_FILE"
    # From here on every error message of a command goes to the log, never to the caller.
    exec 2>> "$LOG_FILE"

    say "updating to ${commit:0:7}"
    [[ -f "$DATABASE" ]] || die "$DATABASE is not a file in the clone; nothing was changed"
    check_clone
    run git fetch origin "$BRANCH" || die "cannot fetch $BRANCH from origin"
    git merge-base --is-ancestor "$commit" FETCH_HEAD || die "the commit is not on $BRANCH"
    BEFORE="$(git rev-parse HEAD)"
    if [[ "$commit" != "$BEFORE" ]] && git merge-base --is-ancestor "$commit" "$BEFORE"; then
        say "the server already has the newer commit ${BEFORE:0:7}; nothing to do"
        exit 0
    fi

    if apply_update "$commit"; then
        tidy_images || true
        say "done: ${commit:0:7} runs"
    else
        result=1
        say "going back to ${BEFORE:0:7}"
        roll_back || true
        say "FAILED: ${commit:0:7} is not running; details: $(basename "$LOG_FILE") on the server"
    fi
    # Only this name goes; an image in use stays under "latest".
    [[ -z "$IMAGE" ]] || run docker image rm "$IMAGE:$commit" || true
    exit "$result"
}

# A closed SSH connection (a cancelled job) must not stop the update half-way.
trap '' HUP PIPE
main "$@" < /dev/null
exit
}
