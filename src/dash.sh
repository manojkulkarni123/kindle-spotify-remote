#!/bin/sh
# start | stop | test : the dashboard server on this Kindle
D=/mnt/us/kindle-dash
P=$D/py
T=/tmp/kindle-dash
mkdir -p $T
alive() { [ -f $T/pid ] && grep -q run.py "/proc/$(cat $T/pid)/cmdline" 2>/dev/null; }
setup() {
  z=$(date +%z)
  [ "$z" = "+0000" ] && [ -f $D/tz ] && z=$(cat $D/tz)
  r=${z#?}; h=${r%??}; m=${r#??}
  case "$z" in +*) o=- ;; *) o=+ ;; esac
  export TZ="<$z>$o$h:$m"
  export PYTHONHOME=$P MALLOC_ARENA_MAX=2 PYTHONOPTIMIZE=1
  for c in /mnt/us/koreader/data/ca-bundle.crt /etc/ssl/certs/ca-certificates.crt /etc/ssl/cert.pem; do
    [ -f $c ] && export SSL_CERT_FILE=$c && break
  done
  cd $D/server || exit 1
}
run() { $P/lib/runtime/ld-linux-armhf.so.3 --library-path $P/lib/runtime:$P/lib/external $P/bin/python3 run.py "$@"; }
case "$1" in
  start)
    alive && exit 0
    setup
    exec </dev/null >$T/log 2>&1
    nice -n 5 $P/lib/runtime/ld-linux-armhf.so.3 --library-path $P/lib/runtime:$P/lib/external $P/bin/python3 run.py &
    echo $! >$T/pid ;;
  stop)
    alive && kill "$(cat $T/pid)"
    iptables -D INPUT -p tcp --dport 8788 -j ACCEPT 2>/dev/null
    rm -rf $T/pid $T/img $T/studio $T/spin-* ;;
  test) setup; run --selftest ;;
esac
