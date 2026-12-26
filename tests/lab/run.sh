#!/bin/sh
# End-to-end test on three isolated Docker networks. Removes everything it creates.
# Usage: tests/lab/run.sh IMAGE
set -u
image=${1:?image}
here=$(cd "$(dirname "$0")" && pwd)
clean() {
    docker rm -f gondor-lab-relay gondor-lab-tv gondor-lab-phone >/dev/null 2>&1
    docker network rm gondor-lab-1 gondor-lab-2 gondor-lab-3 >/dev/null 2>&1
}
trap clean EXIT
clean
for n in 1 2 3; do docker network create --internal --subnet 10.99.$n.0/24 gondor-lab-$n >/dev/null || exit 1; done
peer() { name=$1; net=$2; shift 2
    docker run --name "$name" --network gondor-lab-"$net" --ip "10.99.$net.20" -v "$here/peer.py:/peer.py:ro" \
        --entrypoint python3 $OPTS "$image" -B -u /peer.py "$@"; }
OPTS=-d peer gondor-lab-tv 3 tv 10.99.3.20 >/dev/null || exit 1
failures=0
search() { OPTS=--rm peer gondor-lab-phone "$1" phone "10.99.$1.20" "$2" || failures=$((failures + 1)); }
echo '--- without the relay'; search 1 0
docker create --name gondor-lab-relay --network gondor-lab-1 --ip 10.99.1.9 \
    --read-only --cap-drop ALL --security-opt no-new-privileges --memory 64m --pids-limit 16 \
    "$image" --clients 10.99.1.0/24 10.99.2.0/24 --devices 10.99.3.0/24 --verbose >/dev/null || exit 1
docker network connect --ip 10.99.2.9 gondor-lab-2 gondor-lab-relay
docker network connect --ip 10.99.3.9 gondor-lab-3 gondor-lab-relay
docker start gondor-lab-relay >/dev/null; sleep 1
echo '--- phone on network 1'; search 1 1
echo '--- phone on network 2'; search 2 1
docker top gondor-lab-relay -o user,pid,args
docker stats --no-stream --format 'memory {{.MemUsage}}' gondor-lab-relay
docker stop -t 5 gondor-lab-relay >/dev/null
echo "exit code after stop: $(docker inspect -f '{{.State.ExitCode}}' gondor-lab-relay)"
docker logs gondor-lab-relay 2>&1 | tail -"${LOG_LINES:-15}"
echo "failed searches: $failures"
exit "$failures"
