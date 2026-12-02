#!/bin/sh
# Entrypoint of the Camel container.
#
# Camel writes every run's evidence under ./evidence (payloads/ and events/). That folder is a bind mount
# from the host, and a host folder can belong to ANY uid (or to root, when Docker had to create it), while Camel
# runs as the image's non-root user "ubuntu" (uid 1000). If that user cannot write there, every employee sync
# fails at stage SOURCE_GET (the first evidence write) and the log says "Structured event write failed".
# So: start as root, make the evidence folder writable for "ubuntu", then drop privileges and run Camel.
set -eu

EVID="${CAMEL_EVIDENCE_DIR:-/app/evidence}"
RUN_USER=ubuntu

if [ "$(id -u)" = "0" ]; then
  mkdir -p "$EVID"
  # Give the folder to the runtime user and open the permissions so the host user can still read and delete the
  # evidence (reset between runs). Each step is best effort: NFS or rootless Docker may refuse the chown.
  chown -R "$RUN_USER:$RUN_USER" "$EVID" 2>/dev/null || true
  chmod -R a+rwX "$EVID" 2>/dev/null || true
  # The jar cache volume is created by Docker as root when the image has no such folder.
  [ -d /home/$RUN_USER/.m2 ] && { chown "$RUN_USER:$RUN_USER" /home/$RUN_USER/.m2 2>/dev/null || true; }
  umask 000   # files Camel creates stay readable and deletable by the host user (reset between runs)
  export HOME=/home/$RUN_USER
  if ! setpriv --reuid="$RUN_USER" --regid="$RUN_USER" --init-groups \
       sh -c ': > "$1/.write-test" && rm -f "$1/.write-test"' sh "$EVID"; then
    echo "ERROR: $EVID is not writable by '$RUN_USER' even after fixing permissions." >&2
    echo "       Check that the host folder mounted at $EVID is not on a read-only or root-squashed file system." >&2
    exit 1
  fi
  exec setpriv --reuid="$RUN_USER" --regid="$RUN_USER" --init-groups camel "$@"
fi

# Already running as a non-root user (docker run --user ...): only check, then start.
if ! ( : > "$EVID/.write-test" && rm -f "$EVID/.write-test" ) 2>/dev/null; then
  echo "ERROR: $EVID is not writable by uid $(id -u). Run the container as root (default) or fix the host folder's permissions." >&2
  exit 1
fi
exec camel "$@"
